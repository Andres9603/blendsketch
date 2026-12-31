"""Selección CAD, borrado y previsualización del borrador."""
import math
import time
import bpy
from bpy_extras import view3d_utils
from mathutils import Vector

from ..hierarchy import (
    KERNEL, displayed_clip_planes,
    delete_sketch_group_hierarchy,
    ensure_sketch_context,
    enter_sketch_context,
    exit_sketch_context,
    get_editing_context_object,
    get_effective_world_matrix,
    is_sketch_group,
    is_sketch_group_locked,
    is_sketch_section_plane,
    sync_rust_to_blender_mesh,
    save_edit_history,
)
from ..viewport_overlay import (
    OVERLAY_STATE,
    _build_box_corners_world,
    _is_viewport_xray_active,
    control_visibility_test,
    build_dashed_3d_segments,
    set_overlay_cursor,
)
from .. import construction as construct
from .input import NAVIGATION_EVENTS
from .snap import _find_editable_sketch_targets, _mat4_to_cols_array, _pick_level_child_group


# =============================================================================
# 0. SKETCH SELECT (Clic, Shift/Ctrl/Ctrl+Shift, Doble/Triple Clic, Superficies Curvas, Curvas Soldadas, Caja)
# =============================================================================
_SELECT_CLICK_STATE = {"time": 0.0, "x": -9999.0, "y": -9999.0, "count": 0}


def _sel_mode_from_modifiers(ctrl: bool, shift: bool) -> str:
    if ctrl and shift:
        return "SUBTRACT"
    if ctrl:
        return "ADD"
    if shift:
        return "TOGGLE"
    return "REPLACE"


class SKETCH_OT_select(bpy.types.Operator):
    """Selecciona caras/aristas o Grupos del nivel actual (Clic, Shift+Clic, Doble/Triple Clic, Caja) y entra/sale de Grupos"""

    bl_idname = "sketch_mode.select"
    bl_label = "Select"
    bl_options = {'REGISTER', 'UNDO'}

    @staticmethod
    def _controls(context, obj, vp, size, a, b, radius, mode):
        cid = ensure_sketch_context(obj)
        KERNEL.select_control_vertices(
            cid, vp, _mat4_to_cols_array(get_effective_world_matrix(obj)), size,
            a, b, radius, mode, displayed_clip_planes(obj),
            None if mode in {'ALL', 'NONE', 'INVERT'} else control_visibility_test(context, obj),
        )
        for other in list(context.selected_objects):
            if other != obj:
                other.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj

    def _handle_point_click(self, context, mx: float, my: float, click_count: int, sel_mode: str):
        region = context.region
        rv3d = context.region_data
        if region is None or rv3d is None:
            return

        is_xray = _is_viewport_xray_active(context) or context.scene.sketch_snaps.edit_hidden
        edit_obj = get_editing_context_object(context)
        origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
        direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my)).normalized()
        orig_arr = [float(origin.x), float(origin.y), float(origin.z)]
        dir_arr = [float(direction.x), float(direction.y), float(direction.z)]
        vp_cols = _mat4_to_cols_array(rv3d.perspective_matrix)
        vp_size = [float(region.width), float(region.height)]

        if edit_obj and context.scene.sketch_snaps.edit_vertices:
            self._controls(context, edit_obj, vp_cols, vp_size, [mx, my], [mx, my],
                           9.0 * context.preferences.system.ui_scale, sel_mode)
            return

        aid = construct.pick(context, mx, my)
        had_guides = False
        if edit_obj is not None:
            guides = KERNEL.export_guides(ensure_sketch_context(edit_obj))
            had_guides = bool(construct.selected_guides(context, edit_obj, guides))
        if sel_mode == "REPLACE" and not aid:
            construct.clear_selection(context)
        if aid is not None:
            kind, obj, index = aid
            if sel_mode == "REPLACE":
                KERNEL.clear_all_selections()
                construct.clear_selection(context)
                for selected in list(context.selected_objects):
                    selected.select_set(False)
            if kind == "SECTION":
                obj.select_set(sel_mode in {"REPLACE", "ADD"} or (sel_mode == "TOGGLE" and not obj.select_get()))
            else:
                construct.select_guide(context, obj, guides, int(kind == "GUIDE_POINT"), index, sel_mode)
                obj.select_set(True)
            if obj.select_get():
                context.view_layer.objects.active = obj
            return

        # 1. Evaluar tanto los Subgrupos cerrados hijos de `edit_obj` como la geometría suelta editable de `edit_obj`
        hit_child_grp, grp_t = _pick_level_child_group(context, mx, my, edit_obj)

        editable_targets = _find_editable_sketch_targets(context)
        picked_target = None
        picked_kind = "NONE"
        picked_id = 0
        elem_t = float('inf')

        for cand in editable_targets:
            cid = ensure_sketch_context(cand)
            mat_cols = _mat4_to_cols_array(get_effective_world_matrix(cand))
            k, eid = KERNEL.pick_element_at(
                int(cid),
                orig_arr,
                dir_arr,
                vp_cols,
                mat_cols,
                vp_size,
                [float(mx), float(my)],
                10.0,
                bool(is_xray),
            )
            if k in {"EDGE", "FACE"}:
                t_cand = float('inf')
                picked_f = KERNEL.pick_face(int(cid), orig_arr, dir_arr, mat_cols)
                if picked_f is not None:
                    t_cand = max((Vector(picked_f.hit_world) - origin).dot(direction), 1e-4)
                else:
                    t_cand = max((get_effective_world_matrix(cand).translation - origin).dot(direction), 1e-4)

                if t_cand < elem_t:
                    elem_t = t_cand
                    picked_target = (cand, cid)
                    picked_kind = k
                    picked_id = int(eid)

        # Los objetos nativos conservan su selección como objetos Blender.
        if edit_obj is not None and any(not is_sketch_group(ch) and not is_sketch_section_plane(ch) for ch in edit_obj.children):
            hit, loc, _, _, obj, _ = context.scene.ray_cast(context.evaluated_depsgraph_get(), origin, direction)
            if (hit and obj is not None and obj.parent == edit_obj and not is_sketch_group(obj)
                    and not is_sketch_section_plane(obj) and obj.visible_get() and not obj.hide_select
                    and (loc - origin).dot(direction) <= min(elem_t, grp_t) + 1e-3):
                if sel_mode == "REPLACE":
                    KERNEL.clear_all_selections()
                    for selected in list(context.selected_objects):
                        selected.select_set(False)
                obj.select_set(sel_mode in {"REPLACE", "ADD"} or (sel_mode == "TOGGLE" and not obj.select_get()))
                if obj.select_get():
                    context.view_layer.objects.active = obj
                return

        # Si el clic dio sobre un Grupo cerrado del nivel actual (con tolerancia coplanar de 1mm a favor del subgrupo)
        if hit_child_grp is not None and (picked_target is None or grp_t <= elem_t + 1e-3):
            if click_count >= 2 and sel_mode == "REPLACE":
                if is_sketch_group_locked(hit_child_grp):
                    self.report({'INFO'}, f"'{hit_child_grp.name}' está bloqueado (Clic Derecho -> Desbloquear Grupo)")
                    return
                enter_sketch_context(context, hit_child_grp)
                return
            if sel_mode == "REPLACE":
                KERNEL.clear_all_selections()
                for sel in list(context.selected_objects):
                    sel.select_set(False)
                hit_child_grp.select_set(True)
            elif sel_mode == "ADD":
                hit_child_grp.select_set(True)
            elif sel_mode == "SUBTRACT":
                hit_child_grp.select_set(False)
            else:
                hit_child_grp.select_set(not hit_child_grp.select_get())
            if hit_child_grp.select_get():
                context.view_layer.objects.active = hit_child_grp
            return

        # 2. Clic sobre cara, superficie curva, arista o curva soldada editable del nivel actual
        if picked_target is not None:
            cand_obj, cid = picked_target
            if sel_mode == "REPLACE":
                KERNEL.clear_all_selections()
                for sel in list(context.selected_objects):
                    if sel != cand_obj:
                        sel.select_set(False)
            cand_obj.select_set(True)
            context.view_layer.objects.active = cand_obj
            KERNEL.select_at_click(
                int(cid),
                picked_kind,
                int(picked_id),
                int(click_count),
                sel_mode != "REPLACE",
                sel_mode,
                bool(is_xray),
            )
            return

        # 3. Clic en el espacio vacío (o sobre geometría externa fuera del grupo abierto)
        if sel_mode == "REPLACE":
            had_level_sel = had_guides
            for cand in editable_targets:
                cid = ensure_sketch_context(cand)
                if KERNEL.selection_counts(cid) != (0, 0):
                    had_level_sel = True
                KERNEL.clear_selection(cid)

            # Comprobar si había algún Subgrupo hijo seleccionado dentro del nivel actual
            for sel in list(context.selected_objects):
                if sel != edit_obj:
                    if sel.parent == edit_obj:
                        had_level_sel = True
                    sel.select_set(False)

            if edit_obj is not None:
                if not had_level_sel or click_count >= 2:
                    exit_sketch_context(context)
                else:
                    edit_obj.select_set(True)
                    context.view_layer.objects.active = edit_obj

    def _handle_box_select(self, context, x0: float, y0: float, x1: float, y1: float, sel_mode: str):
        region = context.region
        rv3d = context.region_data
        if region is None or rv3d is None:
            return

        is_xray = _is_viewport_xray_active(context) or context.scene.sketch_snaps.edit_hidden
        edit_obj = get_editing_context_object(context)
        if sel_mode == "REPLACE":
            construct.clear_selection(context)
        is_crossing = x1 < x0
        mn = [float(min(x0, x1)), float(min(y0, y1))]
        mx = [float(max(x0, x1)), float(max(y0, y1))]
        vp_cols = _mat4_to_cols_array(rv3d.perspective_matrix)
        vp_size = [float(region.width), float(region.height)]

        if edit_obj and context.scene.sketch_snaps.edit_vertices:
            self._controls(context, edit_obj, vp_cols, vp_size, mn, mx, 0., sel_mode)
            return

        editable_targets = _find_editable_sketch_targets(context)
        if sel_mode == "REPLACE":
            KERNEL.clear_all_selections()
            for sel in list(context.selected_objects):
                if sel != edit_obj:
                    sel.select_set(False)

        for cand in editable_targets:
            cid = ensure_sketch_context(cand)
            f_cnt, e_cnt = KERNEL.select_in_box(
                int(cid),
                vp_cols,
                _mat4_to_cols_array(get_effective_world_matrix(cand)),
                vp_size,
                mn,
                mx,
                bool(is_crossing),
                sel_mode != "REPLACE",
                sel_mode,
                bool(is_xray),
            )
            if f_cnt > 0 or e_cnt > 0:
                cand.select_set(True)
                context.view_layer.objects.active = cand

        # Seleccionar también Grupos cerrados del nivel actual (`grp.parent == edit_obj`) dentro/cruzando la caja 2D
        if context.view_layer is not None:
            for grp in context.view_layer.objects:
                if not grp.visible_get() or not is_sketch_group(grp) or grp == edit_obj or grp.parent != edit_obj:
                    continue
                corners = _build_box_corners_world(grp, pad_ratio=0.0, min_pad=0.001)
                pts_2d = [view3d_utils.location_3d_to_region_2d(region, rv3d, c) for c in corners]
                if any(p is None for p in pts_2d):
                    continue
                xs = [float(p.x) for p in pts_2d]
                ys = [float(p.y) for p in pts_2d]
                if not is_crossing:
                    hit_box = min(xs) >= mn[0] and max(xs) <= mx[0] and min(ys) >= mn[1] and max(ys) <= mx[1]
                else:
                    hit_box = max(xs) >= mn[0] and min(xs) <= mx[0] and max(ys) >= mn[1] and min(ys) <= mx[1]
                if hit_box:
                    if sel_mode in ("REPLACE", "ADD"):
                        grp.select_set(True)
                    elif sel_mode == "SUBTRACT":
                        grp.select_set(False)
                    else:
                        grp.select_set(not grp.select_get())
                    if grp.select_get():
                        context.view_layer.objects.active = grp

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}

        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        self.stroke = None
        shape = context.scene.sketch_snaps.selection_shape
        if shape != 'BOX':
            from ..stroke_selection import Stroke
            self.stroke = Stroke(context, shape, (mx, my), event)
            OVERLAY_STATE.modal_active = True
            context.window_manager.modal_handler_add(self)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        now = time.perf_counter()
        if (
            now - _SELECT_CLICK_STATE["time"] <= 0.38
            and math.hypot(mx - _SELECT_CLICK_STATE["x"], my - _SELECT_CLICK_STATE["y"]) <= 8.0
        ):
            _SELECT_CLICK_STATE["count"] = min(_SELECT_CLICK_STATE["count"] + 1, 3)
        else:
            _SELECT_CLICK_STATE["count"] = 1
        _SELECT_CLICK_STATE["time"] = now
        _SELECT_CLICK_STATE["x"] = mx
        _SELECT_CLICK_STATE["y"] = my

        self.press_pos = (mx, my)
        self.curr_pos = (mx, my)
        self.click_count = int(_SELECT_CLICK_STATE["count"])
        self.sel_mode = _sel_mode_from_modifiers(bool(event.ctrl), bool(event.shift))
        self.is_dragging_box = False

        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.hover_visible = False
        OVERLAY_STATE.select_box_2d = None
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if context.area is not None:
            context.area.tag_redraw()

        if self.stroke is not None:
            status = self.stroke.handle(context, event)
            if status != {'RUNNING_MODAL'}:
                self._cleanup(context)
            return status

        if event.type in {'LEFT_CTRL', 'RIGHT_CTRL', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self.sel_mode = _sel_mode_from_modifiers(bool(event.ctrl), bool(event.shift))
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
            self.curr_pos = (mx, my)
            self.sel_mode = _sel_mode_from_modifiers(bool(event.ctrl), bool(event.shift))
            if math.hypot(mx - self.press_pos[0], my - self.press_pos[1]) >= 5.0:
                self.is_dragging_box = True
                is_cross = mx < self.press_pos[0]
                OVERLAY_STATE.select_box_2d = (
                    self.press_pos[0],
                    self.press_pos[1],
                    mx,
                    my,
                    is_cross,
                )
                if context.area is not None:
                    mode_str = "Cruce (Toca = Selecciona)" if is_cross else "Ventana (Dentro = Selecciona)"
                    mod_badges = {
                        "REPLACE": "",
                        "TOGGLE": " [Shift: Alternar ±]",
                        "ADD": " [Ctrl: Sumar +]",
                        "SUBTRACT": " [Ctrl+Shift: Restar -]",
                    }
                    context.area.header_text_set(f"Select | Caja de {mode_str}{mod_badges.get(self.sel_mode, '')}")
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
            self.sel_mode = _sel_mode_from_modifiers(bool(event.ctrl), bool(event.shift))
            if self.is_dragging_box:
                self._handle_box_select(context, self.press_pos[0], self.press_pos[1], mx, my, self.sel_mode)
            else:
                self._handle_point_click(context, mx, my, self.click_count, self.sel_mode)
            save_edit_history(context)
            self._cleanup(context)
            return {'FINISHED'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._cleanup(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        if getattr(self, "stroke", None) is not None:
            self.stroke.restore(context)
        self._cleanup(context)

    def _cleanup(self, context):
        OVERLAY_STATE.select_lasso = []
        OVERLAY_STATE.extra_screen_markers = []
        OVERLAY_STATE.modal_active = False
        OVERLAY_STATE.select_box_2d = None
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()


def _deletion_tree(root):
    # Snapshot before deleting anything. Never orphan a protected child.
    nodes = [root]
    for obj in nodes:
        if (is_sketch_group_locked(obj) or obj.library or obj.override_library):
            return None
        nodes.extend(obj.children)
    return nodes


class SKETCH_OT_delete_roots(bpy.types.Operator):
    """Borrar los grupos cerrados seleccionados con sus hijos"""
    bl_idname = "sketch_mode.delete_roots"
    bl_label = "Borrar grupos y su contenido"
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        return (context.area is not None and context.area.type == 'VIEW_3D'
                and context.mode == 'OBJECT' and get_editing_context_object(context) is None
                and any(is_sketch_group(o) and o.parent is None
                        and (o.children or is_sketch_group_locked(o))
                        for o in context.selected_objects))

    def invoke(self, context, event):
        if event.type == 'X':
            return context.window_manager.invoke_confirm(self, event)
        return self.execute(context)

    def execute(self, context):
        # Blender's default Delete unparents unselected children. Expand only
        # CAD roots, then let Blender handle scene links and mixed selections.
        selected = list(context.selected_objects)
        targets = set(selected)
        for root in selected:
            if not is_sketch_group(root) or root.parent is not None:
                continue
            tree = _deletion_tree(root)
            if tree is None or any(obj.name not in context.scene.objects or len(obj.users_scene) > 1 for obj in tree):
                self.report({'WARNING'}, f"Se conserva el grupo protegido '{root.name}'")
                targets.difference_update([root, *root.children_recursive])
            else:
                targets.update(tree)
        if not targets:
            return {'CANCELLED'}
        with context.temp_override(selected_objects=list(targets)):
            return bpy.ops.object.delete(use_global=False, confirm=False)


class SKETCH_OT_delete_selected(bpy.types.Operator):
    """Borra las caras/aristas seleccionadas o los Grupos/Subgrupos seleccionados del nivel actual (Supr / X)"""

    bl_idname = "sketch_mode.delete_selected"
    bl_label = "Borrar Selección Sketch"
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        return (context.mode == 'OBJECT' and (context.area is None or context.area.type == 'VIEW_3D')
                and get_editing_context_object(context) is not None)

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        if edit_obj is None or is_sketch_group_locked(edit_obj):
            return {'CANCELLED'}
        cid = ensure_sketch_context(edit_obj)
        deleted_any = any(KERNEL.selection_counts(cid)) or bool(KERNEL.get_selected_vertices(cid))
        if deleted_any:
            KERNEL.delete_selected(cid)
            sync_rust_to_blender_mesh(edit_obj, cid)

        guides = KERNEL.export_guides(cid)
        selected = construct.selected_guides(context, edit_obj, guides)
        if selected:
            changed = KERNEL.apply_eraser_action(cid, "ERASE", [],
                                                 sorted(i for k,i in selected if k == 0),
                                                 sorted(i for k,i in selected if k == 1))
            if changed:
                sync_rust_to_blender_mesh(edit_obj, cid)
                deleted_any = True
        construct.clear_selection(context)
        if construct.remove_sections(context, list(context.selected_objects)):
            deleted_any = True

        # Borrar también cualquier Grupo/Subgrupo cerrado seleccionado en el nivel actual (salvo si está Bloqueado)
        sel_groups = [
            o for o in list(context.selected_objects)
            if not context.scene.sketch_snaps.edit_vertices and is_sketch_group(o) and o != edit_obj and o.parent == edit_obj
        ]
        if sel_groups:
            for grp in sel_groups:
                tree = _deletion_tree(grp)
                if tree is None or any(len(node.users_scene) > 1 for node in tree):
                    self.report({'WARNING'}, f"Se conserva '{grp.name}' por protección o uso en otra escena")
                    continue
                if grp.name in bpy.data.objects:
                    delete_sketch_group_hierarchy(grp)
                    deleted_any = True
            if deleted_any:
                edit_obj.select_set(True)
                context.view_layer.objects.active = edit_obj

        if deleted_any:
            save_edit_history(context)
            if context.view_layer is not None:
                context.view_layer.update()
            if context.area is not None:
                context.area.tag_redraw()
            return {'FINISHED'}

        return {'CANCELLED'}


# =============================================================================
# 12. SKETCH ERASER (Borrador Alt+X: Borrar, Ctrl Suavizar SOFT, Shift Ocultar, Ctrl+Shift Mostrar)
# =============================================================================
def _eraser_mode_and_color(ctrl: bool, shift: bool):
    if ctrl and shift:
        return "UNSOFTEN_UNHIDE", (0.18, 0.96, 0.45, 1.0), "Endurecer / Mostrar (Ctrl+Shift)"
    if ctrl:
        return "SOFTEN", (0.18, 0.90, 1.0, 1.0), "Suavizar / Alisar (Ctrl)"
    if shift:
        return "HIDE", (1.0, 0.72, 0.18, 1.0), "Ocultar Arista (Shift)"
    return "ERASE", (1.0, 0.24, 0.22, 1.0), "Borrar Aristas y Guías"


def _pick_eraser_at_px(context, edit_obj, ctx_id: int, mx: float, my: float, mode: str, tol_px: float = 13.0):
    region, rv3d = context.region, context.region_data
    if region is None or rv3d is None or edit_obj is None:
        return "NONE", 0
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my)).normalized()
    vp_cols = _mat4_to_cols_array(rv3d.perspective_matrix)
    mat_cols = _mat4_to_cols_array(get_effective_world_matrix(edit_obj))
    is_xray = _is_viewport_xray_active(context)
    inc_hs = (mode == "UNSOFTEN_UNHIDE") or is_xray or context.scene.sketch_snaps.edit_hidden
    check_guides = mode == "ERASE"
    return KERNEL.pick_eraser_target_at(
        int(ctx_id),
        [float(origin.x), float(origin.y), float(origin.z)],
        [float(direction.x), float(direction.y), float(direction.z)],
        vp_cols,
        mat_cols,
        [float(region.width), float(region.height)],
        [float(mx), float(my)],
        float(tol_px),
        bool(inc_hs),
        bool(is_xray or mode == "UNSOFTEN_UNHIDE"),
        bool(check_guides),
    )


def build_eraser_hover_preview(context, mx: float, my: float, ctrl: bool = False, shift: bool = False):
    """Dibuja el anillo del Borrador y resalta la arista o guía bajo el cursor antes de hacer clic."""
    mode, col, _ = _eraser_mode_and_color(ctrl, shift)
    e_badge = "~" if mode == "SOFTEN" else ("H" if mode == "HIDE" else ("+" if mode == "UNSOFTEN_UNHIDE" else ""))
    set_overlay_cursor(context, mx, my, tool_key="ERASER", badge=e_badge)
    OVERLAY_STATE.hover_visible = False
    OVERLAY_STATE.start_pt = None
    OVERLAY_STATE.current_pt = None
    OVERLAY_STATE.show_hidden_geometry = mode == "UNSOFTEN_UNHIDE"
    OVERLAY_STATE.extra_2d_markers = []
    OVERLAY_STATE.extra_screen_markers = [(mx, my, "CIRCLE", col, 8.5)]

    edit_obj = get_editing_context_object(context)
    if edit_obj is None:
        OVERLAY_STATE.extra_3d_batches = []
        return
    cid = ensure_sketch_context(edit_obj)
    kind, elem_id = _pick_eraser_at_px(context, edit_obj, cid, mx, my, mode, tol_px=13.0)
    batches = []
    aid = construct.pick(context, mx, my, guides=False) if mode == "ERASE" else None
    if aid:
        batches.append(([p for pair in construct.section_lines(aid[1])[1] for p in pair], col, 3.5))
        OVERLAY_STATE.extra_3d_batches = batches
        return
    obj_mat = get_effective_world_matrix(edit_obj)
    if kind == "EDGE":
        pairs = KERNEL.get_edges_line_pairs(cid, [int(elem_id)])
        if len(pairs) >= 2:
            batches.append(([obj_mat @ Vector(p) for p in pairs], col, 3.6))
    elif kind == "GUIDE_LINE":
        g_lines, _ = KERNEL.export_guides(cid)
        if int(elem_id) < len(g_lines):
            orig_loc, dir_loc = g_lines[int(elem_id)]
            go_w = obj_mat @ Vector(orig_loc)
            gd_w = (obj_mat.to_3x3() @ Vector(dir_loc)).normalized()
            batches.append((build_dashed_3d_segments(go_w - gd_w * 25.0, go_w + gd_w * 25.0), col, 2.8))
    elif kind == "GUIDE_POINT":
        _, g_pts = KERNEL.export_guides(cid)
        if int(elem_id) < len(g_pts):
            pw = obj_mat @ Vector(g_pts[int(elem_id)][0])
            OVERLAY_STATE.extra_2d_markers = [(pw, "CROSS", col, 7.5)]
    OVERLAY_STATE.extra_3d_batches = batches


class SKETCH_OT_eraser(bpy.types.Operator):
    """Borrador estilo SketchUp (Alt+X): arrastra para borrar aristas/guías, Ctrl suaviza, Shift oculta, Ctrl+Shift muestra"""

    bl_idname = "sketch_mode.eraser"
    bl_label = "Eraser"
    bl_options = {'REGISTER', 'UNDO'}

    def _sweep_segment(self, context, x0: float, y0: float, x1: float, y1: float, ctrl: bool, shift: bool):
        mode, _, _ = _eraser_mode_and_color(ctrl, shift)
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(1, min(12, int(dist / 6.0) + 1))
        live_dirty = False

        for i in range(steps + 1):
            t = i / float(steps)
            sx = x0 + (x1 - x0) * t
            sy = y0 + (y1 - y0) * t
            aid = construct.pick(context, sx, sy, guides=False) if mode == "ERASE" else None
            if aid:
                self.queued_sections.add(aid[1])
                continue
            kind, elem_id = _pick_eraser_at_px(context, self.edit_obj, self.ctx_id, sx, sy, mode, tol_px=13.5)
            if kind == "EDGE":
                eid = int(elem_id)
                if mode == "ERASE":
                    if eid not in self.queued_edges_set:
                        self.queued_edges_set.add(eid)
                        self.queued_edges.append(eid)
                else:
                    changed = KERNEL.apply_eraser_action(self.ctx_id, mode, [eid], [], [])
                    if changed > 0:
                        self.any_live_modified = True
                        live_dirty = True
            elif mode == "ERASE" and kind == "GUIDE_LINE":
                gidx = int(elem_id)
                if gidx not in self.queued_guide_lines:
                    self.queued_guide_lines.append(gidx)
            elif mode == "ERASE" and kind == "GUIDE_POINT":
                pidx = int(elem_id)
                if pidx not in self.queued_guide_points:
                    self.queued_guide_points.append(pidx)

        if live_dirty:
            sync_rust_to_blender_mesh(self.edit_obj, self.ctx_id)

    def _update_visuals(self, context, mx: float, my: float, ctrl: bool, shift: bool):
        mode, col, mode_label = _eraser_mode_and_color(ctrl, shift)
        e_badge = "~" if mode == "SOFTEN" else ("H" if mode == "HIDE" else ("+" if mode == "UNSOFTEN_UNHIDE" else ""))
        set_overlay_cursor(context, mx, my, tool_key="ERASER", badge=e_badge)
        OVERLAY_STATE.hover_visible = False
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = None
        OVERLAY_STATE.show_hidden_geometry = mode == "UNSOFTEN_UNHIDE"
        OVERLAY_STATE.extra_screen_markers = [(mx, my, "CIRCLE", col, 9.2)]
        OVERLAY_STATE.extra_2d_markers = []

        batches = []
        for obj in self.queued_sections:
            batches.append(([p for pair in construct.section_lines(obj)[1] for p in pair], (1., .22, .2, 1.), 3.5))
        obj_mat = get_effective_world_matrix(self.edit_obj)
        if self.queued_edges:
            pairs = KERNEL.get_edges_line_pairs(self.ctx_id, self.queued_edges)
            if len(pairs) >= 2:
                batches.append(([obj_mat @ Vector(p) for p in pairs], (1.0, 0.22, 0.20, 1.0), 3.8))
        if self.queued_guide_lines or self.queued_guide_points:
            g_lines, g_pts = KERNEL.export_guides(self.ctx_id)
            for gl_idx in self.queued_guide_lines:
                if gl_idx < len(g_lines):
                    orig_loc, dir_loc = g_lines[gl_idx]
                    go_w = obj_mat @ Vector(orig_loc)
                    gd_w = (obj_mat.to_3x3() @ Vector(dir_loc)).normalized()
                    batches.append((build_dashed_3d_segments(go_w - gd_w * 25.0, go_w + gd_w * 25.0), (1.0, 0.22, 0.20, 1.0), 3.0))
            for gp_idx in self.queued_guide_points:
                if gp_idx < len(g_pts):
                    pw = obj_mat @ Vector(g_pts[gp_idx][0])
                    OVERLAY_STATE.extra_2d_markers.append((pw, "CROSS", (1.0, 0.22, 0.20, 1.0), 7.8))
        OVERLAY_STATE.extra_3d_batches = batches

        if context.area is not None:
            q_total = len(self.queued_edges) + len(self.queued_guide_lines) + len(self.queued_guide_points)
            q_str = f" | Marcadas: {q_total}" if mode == "ERASE" else ""
            context.area.header_text_set(
                f"Borrador [{mode_label}]{q_str} | "
                f"[Arrastrar]: Borrar | [Ctrl]: Suavizar | [Shift]: Ocultar | [Ctrl+Shift]: Mostrar/Endurecer | [Esc]: Cancelar"
            )

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}
        edit_obj = get_editing_context_object(context)
        if edit_obj is None:
            aid = construct.pick(context, event.mouse_region_x, event.mouse_region_y, guides=False) if not (event.ctrl or event.shift) else None
            if aid and construct.remove_sections(context, [aid[1]]):
                return {'FINISHED'}
            self.report({'INFO'}, "Haz doble clic en un SketchGroup para usar el Borrador (Alt+X)")
            return {'CANCELLED'}

        self.edit_obj = edit_obj
        self.ctx_id = ensure_sketch_context(edit_obj)
        self.orig_blob = bytes(KERNEL.serialize_context(self.ctx_id))
        self.orig_rev = int(KERNEL.context_revision(self.ctx_id) or 1)
        self.queued_sections = set()
        self.queued_edges = []
        self.queued_edges_set = set()
        self.queued_guide_lines = []
        self.queued_guide_points = []
        construct.clear_selection(context)
        self.any_live_modified = False

        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        self.last_mouse = (mx, my)

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        self._sweep_segment(context, mx, my, mx, my, bool(event.ctrl), bool(event.shift))
        self._update_visuals(context, mx, my, bool(event.ctrl), bool(event.shift))

        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS or (event.alt and event.type == 'Z'):
            return {'PASS_THROUGH'}

        if event.type in {'LEFT_CTRL', 'RIGHT_CTRL', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self._update_visuals(context, self.last_mouse[0], self.last_mouse[1], bool(event.ctrl), bool(event.shift))
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
            self._sweep_segment(
                context, self.last_mouse[0], self.last_mouse[1], mx, my, bool(event.ctrl), bool(event.shift)
            )
            self.last_mouse = (mx, my)
            self._update_visuals(context, mx, my, bool(event.ctrl), bool(event.shift))
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            committed = self.any_live_modified
            if self.queued_edges or self.queued_guide_lines or self.queued_guide_points:
                changed = KERNEL.apply_eraser_action(
                    self.ctx_id,
                    "ERASE",
                    self.queued_edges,
                    self.queued_guide_lines,
                    self.queued_guide_points,
                )
                if changed > 0:
                    sync_rust_to_blender_mesh(self.edit_obj, self.ctx_id)
                    committed = True
            committed = bool(construct.remove_sections(context, self.queued_sections)) or committed
            self._cleanup(context)
            return {'FINISHED'} if committed else {'CANCELLED'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            if self.any_live_modified:
                KERNEL.restore_context(self.ctx_id, self.orig_blob, self.orig_rev)
                sync_rust_to_blender_mesh(self.edit_obj, self.ctx_id)
            self._cleanup(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        if getattr(self, "any_live_modified", False):
            KERNEL.restore_context(self.ctx_id, self.orig_blob, self.orig_rev)
            sync_rust_to_blender_mesh(self.edit_obj, self.ctx_id)
        self._cleanup(context)

    def _cleanup(self, context):
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()


# =============================================================================
# 16. SELECCIÓN AVANZADA, SOLDAR/EXPLOTAR CURVAS, PASTE IN PLACE, LOCK Y VISIBILIDAD (v1.2.0)
# =============================================================================
class SKETCH_OT_select_action(bpy.types.Operator):
    """Acciones de selección estilo SketchUp dentro del Grupo abierto (Ctrl+A, Ctrl+T, Ctrl+Shift+I, Conectados)"""

    bl_idname = "sketch_mode.select_action"
    bl_label = "Acción de Selección Sketch"
    bl_options = {'REGISTER', 'UNDO'}

    action: bpy.props.EnumProperty(
        name="Acción",
        items=[
            ('ALL', "Seleccionar Todo (Ctrl+A)", "Selecciona todas las caras, aristas y subgrupos del nivel actual"),
            ('NONE', "Deseleccionar Todo (Ctrl+T)", "Limpia la selección sin salir del Grupo"),
            ('INVERT', "Invertir Selección (Ctrl+Shift+I)", "Invierte la selección del Grupo actual"),
            ('BOUNDING_EDGES', "Aristas de Contorno", "Añade las aristas perimetrales de las caras seleccionadas"),
            ('CONNECTED_FACES', "Caras Conectadas", "Expande a las caras conectadas a la selección"),
            ('ALL_CONNECTED', "Todo lo Conectado", "Expande a toda la geometría conectada (Triple Clic)"),
        ],
        default='ALL',
    )

    @classmethod
    def poll(cls, context):
        return (get_editing_context_object(context) is not None
                and (bpy.app.background or (context.area is not None and context.area.type == 'VIEW_3D')))

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        if edit_obj is None:
            return {'CANCELLED'}
        cid = ensure_sketch_context(edit_obj)
        is_xray = _is_viewport_xray_active(context) or context.scene.sketch_snaps.edit_hidden

        if context.scene.sketch_snaps.edit_vertices:
            if self.action == 'ALL_CONNECTED':
                from ..vertex_selection import SKETCH_OT_vertex_selection, select
                if SKETCH_OT_vertex_selection.poll(context):
                    return select(self, context, 'LINKED')
                return {'CANCELLED'}
            if self.action not in {'ALL', 'NONE', 'INVERT'}:
                return {'CANCELLED'}
            SKETCH_OT_select._controls(context, edit_obj, [0.] * 16, [0., 0.],
                                       [0., 0.], [0., 0.], 0., self.action)
        elif self.action == 'ALL':
            KERNEL.select_all(int(cid), bool(is_xray))
            if context.view_layer is not None:
                for o in context.view_layer.objects:
                    if o.visible_get() and is_sketch_group(o) and o != edit_obj and o.parent == edit_obj:
                        o.select_set(True)
        elif self.action == 'NONE':
            construct.clear_selection(context)
            KERNEL.clear_selection(int(cid))
            for o in list(context.selected_objects):
                if o != edit_obj:
                    o.select_set(False)
            edit_obj.select_set(True)
            context.view_layer.objects.active = edit_obj
        elif self.action == 'INVERT':
            KERNEL.invert_selection(int(cid), bool(is_xray))
            if context.view_layer is not None:
                for o in context.view_layer.objects:
                    if o.visible_get() and is_sketch_group(o) and o != edit_obj and o.parent == edit_obj:
                        o.select_set(not o.select_get())
        else:
            KERNEL.select_connected(int(cid), self.action)

        save_edit_history(context)
        if context.area is not None:
            context.area.tag_redraw()
        return {'FINISHED'}
