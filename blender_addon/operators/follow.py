"""Ruta y previsualización de Sígueme."""
import math
import bpy
from bpy_extras import view3d_utils
from mathutils import Vector

from ..hierarchy import (
    KERNEL,
    ensure_sketch_context,
    get_effective_world_matrix,
    sync_rust_to_blender_mesh,
    save_edit_history,
)
from ..viewport_overlay import OVERLAY_STATE
from .snap import (
    _find_editable_sketch_targets,
    _mat4_to_cols_array,
    build_face_highlight_batches,
    check_and_consume_double_click,
    pick_viewport_face,
    solve_viewport_snap,
)


def find_active_follow_me_path_target(context):
    """Si algún objeto editable tiene un recorrido continuo válido preseleccionado (aristas o 1 cara),
    devuelve `(obj, ctx_id, path_lines_local, is_closed, source_face_id)`; de lo contrario `(None, 0, None, False, None)`.
    """
    candidates = _find_editable_sketch_targets(context)
    if not candidates:
        return None, 0, None, False, None

    active = getattr(context, "active_object", None)
    if active in candidates:
        candidates = [active] + [c for c in candidates if c != active]

    for cand in candidates:
        cid = ensure_sketch_context(cand)
        f_cnt, e_cnt = KERNEL.selection_counts(cid)
        if f_cnt == 0 and e_cnt == 0:
            continue
        path_info = KERNEL.selection_follow_me_path(cid)
        if path_info is not None:
            p_lines, is_closed, src_fid = path_info
            return cand, cid, p_lines, bool(is_closed), src_fid
    return None, 0, None, False, None


def build_follow_me_hover_batches(context, mx: float, my: float):
    """Construye los lotes GPU en vivo al pasar el cursor con la herramienta `Sketch Follow Me`:
    resalta el recorrido preseleccionado (naranja), la cara de perfil candidata (dorado) y el sólido 3D resultante (cian).
    """
    batches = []
    p_obj, p_cid, p_lines_loc, _, src_fid = find_active_follow_me_path_target(context)
    if p_obj is not None and p_lines_loc:
        mat_w = get_effective_world_matrix(p_obj)
        path_world = [mat_w @ Vector(p) for p in p_lines_loc]
        batches.append((path_world, (1.0, 0.52, 0.10, 0.98), 3.5))

        picked, _, _ = pick_viewport_face(context, mx, my, obj=p_obj)
        if picked is not None and (src_fid is None or int(picked.face_id) != int(src_fid)):
            batches.extend(build_face_highlight_batches(picked, color=(1.0, 0.84, 0.18, 0.98), width=3.2))
            swept_loc = KERNEL.preview_follow_me_selection(int(p_cid), int(picked.face_id))
            if swept_loc:
                swept_world = [mat_w @ Vector(p) for p in swept_loc]
                batches.append((swept_world, (0.15, 0.92, 0.98, 0.90), 2.1))
        return batches

    picked, _, _ = pick_viewport_face(context, mx, my)
    if picked is not None:
        batches.extend(build_face_highlight_batches(picked))
    return batches


# =============================================================================
# 10. SKETCH FOLLOW ME / SÍGUEME (Recorrido Preseleccionado, Interactivo y Alt+Cara)
# =============================================================================
class SKETCH_OT_follow_me(bpy.types.Operator):
    """Barre una cara de Perfil 2D a lo largo de un recorrido 3D con ingletes exactos, revolución y biseles XOR"""

    bl_idname = "sketch_mode.follow_me"
    bl_label = "Sketch Follow Me (Sígueme)"
    bl_options = {'REGISTER', 'UNDO'}

    def _refresh_step0_pick_profile(self, context, mx: float, my: float):
        OVERLAY_STATE.hover_visible = False
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = None
        OVERLAY_STATE.extra_3d_batches = build_follow_me_hover_batches(context, mx, my)
        if context.area is not None:
            if self.has_preselected_path:
                kind_txt = "cerrado" if self.preselected_closed else "abierto"
                context.area.header_text_set(
                    f"Sígueme (Recorrido {kind_txt} listo) | Haz clic en la cara de Perfil a extruir | "
                    f"[Backspace]: Cambiar a trazado manual | [Esc]: Cancelar"
                )
            else:
                context.area.header_text_set(
                    "Sígueme (Paso 1/2: Elegir Perfil) | Haz clic en la cara de Perfil a barrer "
                    "(o selecciona antes las aristas/cara del camino)"
                )
            context.area.tag_redraw()

    def _refresh_step1_interactive_trace(self, context, mx: float, my: float, alt_held: bool):
        region = context.region
        rv3d = context.region_data
        if region is None or rv3d is None or self.obj is None:
            return

        origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
        direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my)).normalized()
        orig_arr = [float(origin.x), float(origin.y), float(origin.z)]
        dir_arr = [float(direction.x), float(direction.y), float(direction.z)]
        vp_cols = _mat4_to_cols_array(rv3d.perspective_matrix)
        mat_world = get_effective_world_matrix(self.obj)
        mat_cols = _mat4_to_cols_array(mat_world)
        inv_world = mat_world.inverted_safe()
        vp_size = [float(region.width), float(region.height)]

        hovered_edge_id = None
        hovered_face_id = None

        k, elem_id = KERNEL.pick_element_at(
            int(self.ctx_id), orig_arr, dir_arr, vp_cols, mat_cols, vp_size, [float(mx), float(my)], 24.0
        )
        if k == "EDGE":
            hovered_edge_id = int(elem_id)
        elif k == "FACE":
            hovered_face_id = int(elem_id)

        if alt_held:
            picked_f, _, _ = pick_viewport_face(context, mx, my, obj=self.obj)
            if picked_f is not None and int(picked_f.face_id) != int(self.profile_face_id):
                hovered_face_id = int(picked_f.face_id)

        snap_res = solve_viewport_snap(
            context, mx, my, obj=self.obj, ctx_id=self.ctx_id, start_pt=None, locked_axis=0
        )
        if snap_res is not None and snap_res.valid:
            c_loc = inv_world @ Vector(snap_res.world_pos)
        else:
            c_loc = inv_world @ (origin + direction * 5.0)
        cursor_local = [float(c_loc.x), float(c_loc.y), float(c_loc.z)]

        next_vids, next_closed, path_loc, swept_loc = KERNEL.step_follow_me_interactive(
            int(self.ctx_id),
            int(self.profile_face_id),
            list(self.traced_vids),
            bool(self.traced_closed),
            hovered_edge_id,
            hovered_face_id,
            bool(alt_held),
            cursor_local,
        )
        self.traced_vids = list(next_vids)
        self.traced_closed = bool(next_closed)
        self.has_valid_preview = len(swept_loc) > 0

        batches = list(self.profile_highlight)
        if path_loc:
            batches.append(([mat_world @ Vector(p) for p in path_loc], (1.0, 0.48, 0.10, 1.0), 3.6))
        if swept_loc:
            batches.append(([mat_world @ Vector(p) for p in swept_loc], (0.15, 0.92, 0.98, 0.92), 2.2))

        OVERLAY_STATE.hover_visible = False
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = None
        OVERLAY_STATE.extra_3d_batches = batches

        if context.area is not None:
            seg_cnt = len(self.traced_vids) if self.traced_closed else max(0, len(self.traced_vids) - 1)
            loop_txt = " [Bucle Cerrado]" if self.traced_closed else ""
            alt_txt = " [Alt: Contorno de Cara]" if alt_held else " | Mantén [Alt] sobre una cara para recorrer todo su borde"
            context.area.header_text_set(
                f"Sígueme (Arrastra por las aristas) | Tramos: {seg_cnt}{loop_txt}{alt_txt} | "
                f"[Backspace]: Deshacer tramo | Clic/Enter: Confirmar"
            )
            context.area.tag_redraw()

    def _commit_preselected(self, context, profile_fid: int) -> bool:
        try:
            KERNEL.apply_follow_me_selection(int(self.ctx_id), int(profile_fid))
        except ValueError as err:
            self.report({'WARNING'}, str(err))
            return False
        sync_rust_to_blender_mesh(self.obj, self.ctx_id)
        return True

    def _commit_interactive(self, context) -> bool:
        if len(self.traced_vids) < (3 if self.traced_closed else 2):
            return False
        try:
            KERNEL.apply_follow_me_interactive(
                int(self.ctx_id),
                int(self.profile_face_id),
                list(self.traced_vids),
                bool(self.traced_closed),
            )
        except ValueError as err:
            self.report({'WARNING'}, str(err))
            return False
        sync_rust_to_blender_mesh(self.obj, self.ctx_id)
        return True

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}

        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        if event.type == 'LEFTMOUSE' and check_and_consume_double_click(context, mx, my):
            return {'FINISHED'}

        self.last_mouse = (mx, my)
        self.press_mouse = (mx, my)
        self.traced_vids = []
        self.traced_closed = False
        self.has_valid_preview = False
        self.profile_face_id = 0
        self.profile_highlight = []

        p_obj, p_cid, _, p_closed, src_fid = find_active_follow_me_path_target(context)
        self.has_preselected_path = p_obj is not None
        self.preselected_closed = bool(p_closed)
        self.preselected_source_fid = src_fid

        # 1. Si se invocó con clic izquierdo desde la herramienta del panel T:
        if event.type == 'LEFTMOUSE':
            if self.has_preselected_path:
                self.obj = p_obj
                self.ctx_id = int(p_cid)
                picked, _, _ = pick_viewport_face(context, mx, my, obj=p_obj)
                if picked is not None and (src_fid is None or int(picked.face_id) != int(src_fid)):
                    if self._commit_preselected(context, int(picked.face_id)):
                        OVERLAY_STATE.clear()
                        context.area.tag_redraw()
                        return {'FINISHED'}
                # Si hizo clic fuera del perfil teniendo camino seleccionado, entrar a paso 0 para que elija el perfil
                self.step = 0
                OVERLAY_STATE.modal_active = True
                context.window_manager.modal_handler_add(self)
                self._refresh_step0_pick_profile(context, mx, my)
                return {'RUNNING_MODAL'}

            # Sin camino preseleccionado: el primer clic elige la cara de Perfil e inicia el trazado interactivo
            picked, f_obj, f_cid = pick_viewport_face(context, mx, my)
            if picked is None or f_obj is None:
                return {'CANCELLED'}
            self.obj = f_obj
            self.ctx_id = int(f_cid)
            self.profile_face_id = int(picked.face_id)
            self.profile_highlight = build_face_highlight_batches(
                picked, color=(1.0, 0.84, 0.18, 1.0), width=3.2
            )
            self.step = 1
            OVERLAY_STATE.modal_active = True
            context.window_manager.modal_handler_add(self)
            self._refresh_step1_interactive_trace(context, mx, my, bool(event.alt))
            return {'RUNNING_MODAL'}

        # 2. Invocado mediante atajo de teclado `F`: entrar a paso 0 (elegir cara de Perfil con preview en vivo)
        if self.has_preselected_path:
            self.obj = p_obj
            self.ctx_id = int(p_cid)
        else:
            self.obj = None
            self.ctx_id = 0
        self.step = 0
        OVERLAY_STATE.modal_active = True
        context.window_manager.modal_handler_add(self)
        self._refresh_step0_pick_profile(context, mx, my)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if context.area is not None:
            context.area.tag_redraw()

        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} or (
            event.type == 'Z' and event.alt
        ):
            return {'PASS_THROUGH'}

        if event.type in {'LEFT_ALT', 'RIGHT_ALT'} and self.step == 1:
            alt_now = event.value in {'PRESS', 'REPEAT'} or bool(event.alt)
            if event.value == 'RELEASE':
                alt_now = False
            self._refresh_step1_interactive_trace(context, *self.last_mouse, alt_now)
            return {'RUNNING_MODAL'}

        if event.type == 'BACK_SPACE' and event.value == 'PRESS':
            if self.step == 0 and self.has_preselected_path:
                KERNEL.clear_selection(int(self.ctx_id))
                save_edit_history(context)
                self.has_preselected_path = False
                self._refresh_step0_pick_profile(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            if self.step == 1 and self.traced_vids:
                if self.traced_closed:
                    self.traced_closed = False
                else:
                    self.traced_vids.pop()
                self._refresh_step1_interactive_trace(context, *self.last_mouse, bool(event.alt))
                return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            if self.step == 0:
                self._refresh_step0_pick_profile(context, *self.last_mouse)
            else:
                self._refresh_step1_interactive_trace(context, *self.last_mouse, bool(event.alt))
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            # Soportar también Presionar-Arrastrar-Soltar cuando el usuario ya trazó un camino válido
            if self.step == 1 and self.has_valid_preview:
                drag_px = math.hypot(
                    float(event.mouse_region_x) - self.press_mouse[0],
                    float(event.mouse_region_y) - self.press_mouse[1],
                )
                if drag_px > 18.0:
                    if self._commit_interactive(context):
                        self._cleanup(context)
                        return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
            self.last_mouse = (mx, my)
            if self.step == 0:
                if self.has_preselected_path:
                    picked, _, _ = pick_viewport_face(context, mx, my, obj=self.obj)
                    if picked is not None and (
                        self.preselected_source_fid is None
                        or int(picked.face_id) != int(self.preselected_source_fid)
                    ):
                        if self._commit_preselected(context, int(picked.face_id)):
                            self._cleanup(context)
                            return {'FINISHED'}
                    return {'RUNNING_MODAL'}

                picked, f_obj, f_cid = pick_viewport_face(context, mx, my)
                if picked is not None and f_obj is not None:
                    self.obj = f_obj
                    self.ctx_id = int(f_cid)
                    self.profile_face_id = int(picked.face_id)
                    self.profile_highlight = build_face_highlight_batches(
                        picked, color=(1.0, 0.84, 0.18, 1.0), width=3.2
                    )
                    self.press_mouse = (mx, my)
                    self.step = 1
                    self._refresh_step1_interactive_trace(context, mx, my, bool(event.alt))
                return {'RUNNING_MODAL'}

            # step == 1: segundo clic confirma el barrido interactivo
            self._refresh_step1_interactive_trace(context, mx, my, bool(event.alt))
            if self._commit_interactive(context):
                self._cleanup(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            if self.step == 1 and self._commit_interactive(context):
                self._cleanup(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._cleanup(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._cleanup(context)

    def _cleanup(self, context):
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()
