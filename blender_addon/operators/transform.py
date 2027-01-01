"""Mover y rotar con copias y matrices de repetición."""
import json
import math

import bpy
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from . import quick
from ..transform_history import capture_transform, replay_transform, draw_array
from ..hierarchy import (
    KERNEL,
    compute_hierarchy_local_bounds,
    delete_sketch_group_hierarchy,
    ensure_sketch_context,
    get_editing_context_object,
    get_effective_world_matrix,
    get_working_axes_world,
    is_sketch_group,
    is_sketch_group_locked,
    is_sketch_object,
    copy_group_tree,
    selected_move_groups,
    refresh_scene_attenuation,
    set_object_world_matrix,
    sync_rust_to_blender_mesh,
    save_edit_history,
)
from ..viewport_overlay import (
    OVERLAY_STATE,
    move_preview_sources,
    get_active_sketch_tool_id,
    build_dashed_3d_segments,
    build_protractor_3d_batches,
    set_overlay_cursor,
)
from .input import (
    DIGIT_KEY_MAP,
    NAVIGATION_EVENTS,
    _axis_code_from_key_event,
    signed_vcb_angle_rad,
    signed_vcb_length,
    vcb_length_char_from_event,
)
from .snap import (
    _find_editable_sketch_targets,
    _mat4_to_cols_array,
    _pick_level_child_group,
    compute_direction_lock_from_state,
    intersect_ray_plane,
    pick_viewport_face,
    solve_viewport_snap,
    update_overlay_from_snap,
)


# =============================================================================
# 7. SKETCH MOVE / COPY ARRAY (Mover, Copia Independiente y Matrices *N / /N en vivo)
# =============================================================================
def _array_char(event):
    if getattr(event, "ctrl", False) or getattr(event, "alt", False) or getattr(event, "oskey", False):
        return None
    # Prefer the character produced by the keyboard layout (e.g. Shift++
    # on a Latin American keyboard). Simulated events may lack Unicode.
    char = getattr(event, "unicode", "")
    if char in ("*", "/", "x", "X"):
        return char.lower()
    if event.type == "NUMPAD_ASTERIX" or (event.shift and event.type == "EIGHT" and not char):
        return "*"
    if event.type in {"SLASH", "NUMPAD_SLASH"}:
        return "/"
    if event.type == "X":
        return "x"
    return None


def is_array_input(raw: str) -> bool:
    """Distingue comandos de serie (*N, N*, xN, Nx, /N) de distancias o fracciones (1/2\")."""
    s = raw.strip().lower()
    return bool(s) and (s[0] in ('*', '/', 'x') or s[-1] in ('*', 'x'))


def parse_array_expression(expr: str) -> tuple[str, int] | None:
    """Interpreta `*5`, `5*`, `x5`, `5x` -> `('MUL', 5)` o `/4` -> `('DIV', 4)`."""
    s = expr.strip().lower()
    if not s:
        return None
    if s.startswith('*') or s.startswith('x'):
        try:
            n = int(s[1:])
            return ('MUL', n) if n >= 1 else None
        except ValueError:
            return None
    if s.endswith('*') or s.endswith('x'):
        try:
            n = int(s[:-1])
            return ('MUL', n) if n >= 1 else None
        except ValueError:
            return None
    if s.startswith('/'):
        try:
            n = int(s[1:])
            return ('DIV', n) if n >= 1 else None
        except ValueError:
            return None
    return None


def generate_array_instances(context, source_obj, base_matrix: Matrix, delta_world: Vector, mode: str, count: int, *, linked=False):
    """Genera `count` copias independientes o vinculadas multiplicativas (`*N`) o divisivas (`/N`)."""
    created = []
    if count < 1 or delta_world.length <= 1e-7:
        return created
    try:
        for i in range(1, count + 1):
            factor = float(i) if mode == 'MUL' else (float(i) / float(count))
            mat = base_matrix.copy()
            mat.translation = base_matrix.translation + delta_world * factor
            created.append(copy_group_tree(context, source_obj, mat, linked=linked))
        context.view_layer.update()
    except Exception:
        for obj in created:
            delete_sketch_group_hierarchy(obj)
        raise
    return created


class SKETCH_OT_move_array(bpy.types.Operator):
    """Mueve o copia Aristas, Caras y Grupos con imán CAD (atajo G), bloqueo X/Y/Z y matrices en vivo (*N / /N)"""

    bl_idname = "sketch_mode.move_array"
    bl_label = "Move / Array"
    bl_options = {'REGISTER', 'UNDO'}


    slide_paths: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    slide_factor: bpy.props.FloatProperty(name="Deslizamiento", min=0., max=1., options={'SKIP_SAVE'})
    displacement: bpy.props.FloatVectorProperty(name="Desplazamiento", subtype='TRANSLATION', unit='LENGTH')
    linked: bpy.props.BoolProperty(name="Instancia vinculada", options={'SKIP_SAVE'})
    group_mode: bpy.props.BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    vertex_only: bpy.props.BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})

    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    copy_mode: bpy.props.BoolProperty(name="Copiar", options={'SKIP_SAVE'})
    array_count: bpy.props.IntProperty(name="Copias", default=1, min=1, soft_max=50, options={'SKIP_SAVE'})
    array_mode: bpy.props.EnumProperty(name="Distribución", items=[
        ('MUL', "Multiplicar (*N)", "Repetir el paso indicado"),
        ('DIV', "Dividir (/N)", "Distribuir copias hasta el destino indicado"),
    ], options={'SKIP_SAVE'})

    def execute(self, context):
        return replay_transform(self, context)

    def draw(self, context):
        if self.slide_paths:
            self.layout.prop(self, "slide_factor")
            return
        self.layout.prop(self, "displacement")
        if not self.vertex_only:
            draw_array(self, self.layout)
            if self.group_mode and self.copy_mode:
                self.layout.prop(self, "linked")

    def _replay(self, context, params):
        if self.slide_paths:
            if not self.element_mode:
                raise ValueError("Solo se desliza geometría editable")
            self._commit_slide()
            return
        self.group_mode = not self.element_mode
        if self.linked and self.element_mode:
            raise ValueError("Las instancias requieren un grupo cerrado")
        self.base_pt = Vector(params["base"])
        self.auto_picked_kind = params["pick"]
        self.committed_delta = Vector(self.displacement)
        if not all(map(math.isfinite, self.committed_delta)) or self.committed_delta.length <= 1e-7:
            raise ValueError("Indica un desplazamiento distinto de cero")
        self._rebuild_placed_copies(context)

    def _world_delta_to_local(self, delta_world: Vector) -> list[float]:
        inv_m = self.orig_matrix.inverted_safe()
        d_loc = inv_m.to_3x3() @ delta_world
        return [float(d_loc.x), float(d_loc.y), float(d_loc.z)]

    def _clear_spawned_instances(self):
        for inst in self.spawned_instances:
            if inst is not None and inst.name in bpy.data.objects:
                delete_sketch_group_hierarchy(inst)
        self.spawned_instances.clear()

    def _restore_original_state(self, context):
        if self.element_mode:
            if self.element_modified:
                KERNEL.restore_context(self.ctx_id, self.orig_blob, self.orig_rev)
                KERNEL.restore_selection_snapshot(
                    self.ctx_id,
                    self.orig_sel_faces,
                    self.orig_sel_edges,
                    getattr(self, "orig_sel_verts", []),
                )
                sync_rust_to_blender_mesh(self.target_obj, self.ctx_id)
                self.element_modified = False
            if self.auto_selected_temp:
                KERNEL.clear_selection(self.ctx_id)
        else:
            self._clear_spawned_instances()
            if getattr(self, "target_obj", None) is not None:
                for obj, original in self.move_groups:
                    set_object_world_matrix(obj, original)
                if context.view_layer is not None:
                    context.view_layer.update()

    def _rebuild_placed_copies(self, context):
        self.displacement = self.committed_delta
        if self.element_mode:
            KERNEL.restore_context(self.ctx_id, self.orig_blob, self.orig_rev)
            KERNEL.restore_selection_snapshot(
                self.ctx_id,
                self.orig_sel_faces,
                self.orig_sel_edges,
                getattr(self, "orig_sel_verts", []),
            )
            eff_copy = bool(self.copy_mode) and getattr(self, "auto_picked_kind", None) != "VERTEX"
            if not eff_copy:
                deltas_loc = [self._world_delta_to_local(self.committed_delta)]
                KERNEL.apply_move_selection(self.ctx_id, deltas_loc, False)
            else:
                deltas_loc = []
                for i in range(1, self.array_count + 1):
                    factor = float(i) if self.array_mode == 'MUL' else (float(i) / float(self.array_count))
                    deltas_loc.append(self._world_delta_to_local(self.committed_delta * factor))
                KERNEL.apply_move_selection(self.ctx_id, deltas_loc, True)
            sync_rust_to_blender_mesh(self.target_obj, self.ctx_id)
            self.element_modified = True
            OVERLAY_STATE.extra_3d_batches = []
            return

        self._clear_spawned_instances()
        OVERLAY_STATE.move_preview = None
        OVERLAY_STATE.extra_3d_batches = []
        for obj, original in self.move_groups:
            mat = original.copy()
            if not self.copy_mode:
                mat.translation += self.committed_delta
            set_object_world_matrix(obj, mat)
        context.view_layer.update()
        if self.copy_mode:
            try:
                for obj, original in self.move_groups:
                    self.spawned_instances.extend(generate_array_instances(
                        context, obj, original, self.committed_delta, self.array_mode,
                        self.array_count, linked=self.linked))
            except Exception:
                self._clear_spawned_instances()
                raise
            refresh_scene_attenuation(context)

    def _effective_lock_state(self) -> tuple[int, Vector | None]:
        if self.locked_axis != 0:
            return self.locked_axis, self.locked_custom_dir
        return self.shift_locked_axis, self.shift_custom_dir

    def _effective_locked_axis(self) -> int:
        return self._effective_lock_state()[0]

    def _refresh_dragging(self, context, mx: float, my: float):
        eff_ax, eff_cdir = self._effective_lock_state()
        OVERLAY_STATE.measure_error = ""
        self.pending_array = None
        self.preview_delta = None
        if getattr(self, "free_grab", False):
            _, xw, yw, zw, _ = get_working_axes_world(context, self.target_obj)
            delta = quick.grab_delta(context, self.press_mouse, (mx,my), self.base_pt,
                                     eff_ax, (xw,yw,zw), eff_cdir)
            self.current_pt = self.base_pt + delta
            OVERLAY_STATE.start_pt = self.base_pt
            OVERLAY_STATE.current_pt = self.current_pt
            OVERLAY_STATE.hover_visible = True
            OVERLAY_STATE.snap_kind = "NONE"
            OVERLAY_STATE.axis_locked = bool(eff_ax)
            OVERLAY_STATE.locked_axis_code = eff_ax
            OVERLAY_STATE.typed_prompt = "Distancia"
        else:
            res = solve_viewport_snap(
                context, mx, my,
                start_pt=self.base_pt,
                locked_axis=eff_ax,
                custom_axis_dir=eff_cdir,
            )
            self.last_snap = res
            pt = update_overlay_from_snap(
                res,
                start_pt=self.base_pt,
                axis_locked=(eff_ax != 0),
                typed_buffer=self.typed_buffer,
                typed_prompt="Distancia / *N / /N",
                custom_axis_vec=eff_cdir,
                locked_axis_code=eff_ax,
            )
            _ow, xw, yw, zw, _ = get_working_axes_world(context, self.target_obj)
            if pt is not None:
                self.current_pt = pt
            else:
                if eff_ax in (-1, -2, -3):
                    p_norm = {-1: xw, -2: yw, -3: zw}[eff_ax]
                    pt_sky = intersect_ray_plane(context, mx, my, self.base_pt, p_norm)
                else:
                    view_dir = view3d_utils.region_2d_to_vector_3d(
                        context.region, context.region_data, (mx, my)
                    ).normalized()
                    pt_sky = intersect_ray_plane(context, mx, my, self.base_pt, view_dir)
                    if pt_sky is not None and eff_ax in (1, 2, 3, 4):
                        ax_v = (
                            eff_cdir.normalized()
                            if (eff_ax == 4 and eff_cdir is not None and eff_cdir.length > 1e-6)
                            else (xw, yw, zw)[eff_ax - 1]
                        )
                        if ax_v.length > 0.5:
                            pt_sky = self.base_pt + ax_v * (pt_sky - self.base_pt).dot(ax_v)
                if pt_sky is not None:
                    self.current_pt = pt_sky
                    OVERLAY_STATE.hover_visible = True
                    OVERLAY_STATE.start_pt = self.base_pt.copy()
                    OVERLAY_STATE.current_pt = pt_sky
                    OVERLAY_STATE.axis_locked = eff_ax != 0
                    OVERLAY_STATE.locked_axis_code = int(eff_ax)

        mouse_delta = (
            (self.current_pt - self.base_pt)
            if getattr(self, "pointer_moved", True)
            else Vector((0.0, 0.0, 0.0))
        )
        delta = None
        if not self.typed_buffer:
            delta = mouse_delta
        elif is_array_input(self.typed_buffer):
            if self.vertex_only:
                OVERLAY_STATE.measure_error = "No admite series"
            else:
                arr = parse_array_expression(self.typed_buffer)
                if arr is None:
                    OVERLAY_STATE.measure_error = "Usa *N o /N"
                elif mouse_delta.length <= 1e-6:
                    OVERLAY_STATE.measure_error = "Marca la dirección"
                else:
                    self.pending_array = arr
                    delta = mouse_delta
        else:
            distance, err = signed_vcb_length(self.typed_buffer)
            if err:
                OVERLAY_STATE.measure_error = err
            else:
                if mouse_delta.length > 1e-7:
                    dir_vec = mouse_delta.normalized()
                elif eff_ax in (1, 2, 3):
                    dir_vec = (xw, yw, zw)[eff_ax - 1]
                elif eff_ax == 4 and eff_cdir is not None and eff_cdir.length > 1e-6:
                    dir_vec = eff_cdir.normalized()
                else:
                    dir_vec = None
                if dir_vec is None:
                    OVERLAY_STATE.measure_error = "Marca la dirección"
                else:
                    delta = dir_vec * distance
                    exact_pt = self.base_pt + delta
                    if self.current_pt is None or (exact_pt - self.current_pt).length > 1e-6:
                        OVERLAY_STATE.snap_kind = "NONE"
                        OVERLAY_STATE.label = ""
                        OVERLAY_STATE.has_guide_pt = OVERLAY_STATE.has_guide_pt2 = False
                    OVERLAY_STATE.hover_visible = True
                    OVERLAY_STATE.start_pt = self.base_pt.copy()
                    OVERLAY_STATE.current_pt = exact_pt
                    OVERLAY_STATE.axis_locked = eff_ax != 0
                    OVERLAY_STATE.locked_axis_code = int(eff_ax)

        OVERLAY_STATE.typed_buffer = self.typed_buffer
        self.preview_delta = delta
        OVERLAY_STATE.move_preview = None

        if delta is None:
            OVERLAY_STATE.current_pt = None
            OVERLAY_STATE.snap_kind = "NONE"
            OVERLAY_STATE.label = ""
            OVERLAY_STATE.has_guide_pt = OVERLAY_STATE.has_guide_pt2 = False
            OVERLAY_STATE.extra_3d_batches = []
            OVERLAY_STATE.measurement = ("Distancia", "")
            if not self.element_mode and self.live_move:
                for obj, original in self.move_groups:
                    set_object_world_matrix(obj, original)
                self.live_move = False
        else:
            OVERLAY_STATE.measurement = ("Distancia", f"{delta.length:.4f} m")
            if self.element_mode:
                eff_copy = bool(self.copy_mode or self.pending_array is not None) and getattr(self, "auto_picked_kind", None) != "VERTEX"
                d_loc = self._world_delta_to_local(delta)
                pts_loc = KERNEL.preview_move_selection(self.ctx_id, d_loc, eff_copy)
                pts_world = [self.orig_matrix @ Vector(p) for p in pts_loc]
                preview_col = (0.18, 0.92, 0.98, 0.98) if eff_copy else (1.0, 0.82, 0.18, 0.98)
                OVERLAY_STATE.extra_3d_batches = [(pts_world, preview_col, 2.8)] if len(pts_world) >= 2 else []
            elif self.copy_mode or self.pending_array is not None:
                if self.live_move:
                    for obj, original in self.move_groups:
                        set_object_world_matrix(obj, original)
                    self.live_move = False
                if self.preview_sources is None:
                    self.preview_sources = move_preview_sources(self.move_groups)
                color = (0.72, 0.24, 1.0, 0.95) if self.linked else (0.04, 0.78, 1.0, 0.95)
                OVERLAY_STATE.move_preview = (self.preview_sources, delta, color)
                OVERLAY_STATE.extra_3d_batches = [
                    (build_dashed_3d_segments(self.base_pt, self.base_pt + delta), color, 2.0)
                ]
            else:
                for obj, original in self.move_groups:
                    mat = original.copy()
                    mat.translation += delta
                    set_object_world_matrix(obj, mat)
                self.live_move = True
                OVERLAY_STATE.extra_3d_batches = []

        if context.area is not None:
            axis_names = {
                0: "Libre",
                1: "X (Rojo)",
                2: "Y (Verde)",
                3: "Z (Azul)",
                4: "Diagonal/Arista (Magenta)",
                -1: "Plano Y+Z (Shift+X)",
                -2: "Plano X+Z (Shift+Y)",
                -3: "Plano X+Y (Shift+Z)",
            }
            kind_labels = {"VERTEX": "Vértice", "EDGE": "Arista", "FACE": "Cara"}
            if self.element_mode:
                target_kind = kind_labels.get(getattr(self, "auto_picked_kind", None), "Aristas/Caras")
            else:
                target_kind = f"Grupo '{self.target_obj.name}'"
            eff_copy_hdr = bool(self.copy_mode or self.pending_array is not None) and getattr(self, "auto_picked_kind", None) != "VERTEX"
            badge = "L" if self.linked else "+" if eff_copy_hdr else ""
            set_overlay_cursor(context, mx, my, tool_key="MOVE", badge=badge)
            mode_txt = "INSTANCIA" if self.linked else "COPIAR" if eff_copy_hdr else "MOVER"
            if len(self.move_groups) > 1:
                target_kind = f"{len(self.move_groups)} grupos"
            hints = "Ctrl/C Copiar" if self.element_mode else "Ctrl/C Copiar · Alt Instancia"
            if getattr(self, "free_grab", False):
                hints = "G Deslizar · B Punto base · " + hints
            dist_txt = f"{self.typed_buffer}_" if self.typed_buffer else f"{(delta.length if delta is not None else 0.0):.4f} m"
            context.area.header_text_set(
                f"{mode_txt} · {target_kind} · {dist_txt} · {axis_names.get(eff_ax, 'Libre')}  |  "
                f"{hints}  |  XYZ Eje · Shift+XYZ Plano · ↓ Diagonal · Medida+Enter"
            )

    def _accept_drag(self, context):
        if self.typed_buffer and OVERLAY_STATE.measure_error:
            self.report({'WARNING'}, OVERLAY_STATE.measure_error)
            return {'RUNNING_MODAL'}
        if self.preview_delta is None or self.preview_delta.length <= 1e-6:
            return {'RUNNING_MODAL'}
        if self.pending_array is not None:
            self.copy_mode = True
            self.array_mode, self.array_count = self.pending_array
        self.committed_delta = self.preview_delta.copy()
        self.typed_buffer = ""
        OVERLAY_STATE.typed_buffer = ""
        OVERLAY_STATE.measure_error = ""
        self.pending_array = None
        self._rebuild_placed_copies(context)
        if self.copy_mode:
            self.phase = "POST_ARRAY"
            self._update_post_array_header(context)
            return {'RUNNING_MODAL'}
        self._cleanup(context)
        return {'FINISHED'}

    def _accept_post_array(self, context, finish_on_apply: bool):
        if not self.typed_buffer:
            self._cleanup(context)
            return {'FINISHED'}
        arr = parse_array_expression(self.typed_buffer)
        if arr is None:
            OVERLAY_STATE.measure_error = "Usa *N o /N"
            self.report({'WARNING'}, "Escribe *5, 5x o /5 para ajustar la serie")
            self._update_post_array_header(context)
            return {'RUNNING_MODAL'}
        self.array_mode, self.array_count = arr
        self.typed_buffer = ""
        OVERLAY_STATE.typed_buffer = ""
        OVERLAY_STATE.measure_error = ""
        self._rebuild_placed_copies(context)
        if finish_on_apply:
            self._cleanup(context)
            return {'FINISHED'}
        self._update_post_array_header(context)
        return {'RUNNING_MODAL'}

    def _update_post_array_header(self, context):
        if context.area is None:
            return
        OVERLAY_STATE.typed_prompt = "Array (*N o /N)"
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.measure_error = ""
        if self.typed_buffer and parse_array_expression(self.typed_buffer) is None:
            OVERLAY_STATE.measure_error = "Usa *N o /N"
        sym = f"*{self.array_count}" if self.array_mode == 'MUL' else f"/{self.array_count}"
        OVERLAY_STATE.measurement = ("Serie", sym)
        n_copies = self.array_count if self.element_mode else len(self.spawned_instances)
        kind = "instancias" if self.linked else "copias"
        buf_txt = f" | Entrada: {self.typed_buffer}_" if self.typed_buffer else ""
        context.area.header_text_set(
            f"Array Activo ({sym} = {n_copies} {kind}){buf_txt} | "
            f"Escribe *5 o /4 + Enter para ajustar copias en vivo | [Clic / Esc]: Confirmar"
        )

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}

        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        edit_obj = get_editing_context_object(context)
        self.element_mode = False
        self.auto_selected_temp = False
        self.auto_picked_kind = None
        auto_picked_anchor_world = None
        self.element_modified = False
        self.ctx_id = 0
        self.orig_sel_verts = []
        target = None

        # 1. Prioridad máxima: si ya hay aristas o caras seleccionadas con Select, mover esa selección!
        groups = []
        self.owner_edit = edit_obj
        self.owner_tool = get_active_sketch_tool_id(context)
        self.alt_pending = False
        self.live_move = False
        self.preview_sources = None
        editable_cands = _find_editable_sketch_targets(context)
        act = context.active_object
        if act in editable_cands:
            editable_cands = [act] + [c for c in editable_cands if c != act]

        for cand in editable_cands:
            cid = ensure_sketch_context(cand)
            f_cnt, e_cnt = KERNEL.selection_counts(cid)
            if f_cnt > 0 or e_cnt > 0 or KERNEL.get_selected_vertices(cid):
                if not f_cnt and not e_cnt:
                    self.auto_picked_kind = "VERTEX"
                self.element_mode = True
                target = cand
                self.ctx_id = int(cid)
                break

        if target is None and edit_obj and context.scene.sketch_snaps.edit_vertices:
            self.report({'INFO'}, "Selecciona los vértices que quieres mover")
            return {'CANCELLED'}

        # 2. Si ya había un Subgrupo/Grupo cerrado seleccionado en el nivel actual, mover ese Grupo
        if self.linked and target is not None:
            self.report({'WARNING'}, "Las instancias requieren grupos cerrados sin aristas o caras seleccionadas")
            return {'CANCELLED'}
        if self.linked or (target is None and edit_obj and is_sketch_group(act)
                           and act != edit_obj and act.select_get() and act.parent == edit_obj):
            try:
                groups = selected_move_groups(context)
            except ValueError as err:
                self.report({'WARNING'}, str(err))
                return {'CANCELLED'}
            target = groups[0]
        if target is None:
            if is_sketch_group(act) and act != edit_obj and act.parent == edit_obj and act.select_get():
                target = act
                self.element_mode = False

        # 3. Sin preselección (estilo SketchUp): Vértice -> Arista -> Cara -> Subgrupo cerrado bajo el cursor!
        if target is None:
            hit_grp, grp_t = _pick_level_child_group(context, mx, my, edit_obj)

            region = context.region
            rv3d = context.region_data
            origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
            direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my)).normalized()
            orig_arr = [float(origin.x), float(origin.y), float(origin.z)]
            dir_arr = [float(direction.x), float(direction.y), float(direction.z)]
            vp_cols = _mat4_to_cols_array(rv3d.perspective_matrix)
            vp_size = [float(region.width), float(region.height)]

            elem_hit = None
            elem_t = float('inf')
            for cand in editable_cands:
                cid = ensure_sketch_context(cand)
                cand_mat = get_effective_world_matrix(cand)
                mat_cols = _mat4_to_cols_array(cand_mat)
                k, eid, pt_loc = KERNEL.pick_move_target_at(
                    int(cid), orig_arr, dir_arr, vp_cols, mat_cols, vp_size, [mx, my], 16.0, 12.0
                )
                if k in ("VERTEX", "EDGE", "FACE"):
                    hit_w = cand_mat @ Vector(pt_loc)
                    t_c = max((hit_w - origin).dot(direction), 1e-4)
                    if t_c < elem_t:
                        elem_t = t_c
                        elem_hit = (cand, int(cid), k, int(eid), hit_w)

            grp_wins = (
                hit_grp is not None
                and (
                    elem_hit is None
                    or (grp_t + 1e-3 < elem_t if elem_hit[2] == "VERTEX" else grp_t <= elem_t + 1e-3)
                )
            )
            if grp_wins:
                target = hit_grp
                self.element_mode = False
            elif elem_hit is not None:
                cand_obj, cid, k, eid, hit_w = elem_hit
                KERNEL.clear_all_selections()
                KERNEL.select_at_click(cid, k, eid, 1, False, None, context.scene.sketch_snaps.edit_hidden)
                self.element_mode = True
                self.auto_selected_temp = True
                self.auto_picked_kind = k
                auto_picked_anchor_world = hit_w
                target = cand_obj
                self.ctx_id = cid
            elif is_sketch_group(act) and act != edit_obj and act.parent == edit_obj:
                target = act
                self.element_mode = False

        if not is_sketch_object(target):
            self.report(
                {'INFO'},
                "Apunta a un vértice, arista, cara o Grupo (o selecciónalos con Select) y usa G o clic para mover",
            )
            return {'CANCELLED'}
        if not self.element_mode and is_sketch_group_locked(target):
            self.report({'WARNING'}, f"'{target.name}' está bloqueado (Clic Derecho -> Desbloquear Grupo)")
            return {'CANCELLED'}

        for sel in list(context.selected_objects):
            if sel != target and sel not in groups:
                sel.select_set(False)
        target.select_set(True)
        context.view_layer.objects.active = target

        self.target_obj = target
        self.orig_matrix = get_effective_world_matrix(target)
        self.group_mode = not self.element_mode
        self.move_groups = [(obj, get_effective_world_matrix(obj)) for obj in groups or [target]]

        pre_snap = solve_viewport_snap(context, mx, my)
        if self.auto_picked_kind == "VERTEX" and auto_picked_anchor_world is not None:
            self.base_pt = auto_picked_anchor_world.copy()
        elif pre_snap is not None and pre_snap.valid:
            self.base_pt = Vector(pre_snap.world_pos)
        else:
            if self.element_mode:
                cent = KERNEL.selection_centroid(self.ctx_id)
                anchor_w = self.orig_matrix @ Vector(cent if cent is not None else (0.0, 0.0, 0.0))
            else:
                anchor_w = self.orig_matrix.translation.copy()
            view_dir = view3d_utils.region_2d_to_vector_3d(context.region, context.region_data, (mx, my)).normalized()
            pt_plane = intersect_ray_plane(context, mx, my, anchor_w, view_dir)
            self.base_pt = pt_plane if pt_plane is not None else anchor_w

        self.vertex_only = self.auto_picked_kind == "VERTEX"
        self.operation_source = capture_transform(
            target, self.element_mode, self.auto_selected_temp, operator=self,
            base=list(self.base_pt), pick=self.auto_picked_kind,
            others=[capture_transform(obj, False) for obj in groups[1:]],
        )
        self.current_pt = self.base_pt.copy()
        self.preview_delta = None
        self.pending_array = None
        self.committed_delta = Vector((0.0, 0.0, 0.0))
        self.copy_mode = not self.vertex_only and (self.linked or bool(event.ctrl))
        self.locked_axis = 0
        self.locked_custom_dir = None
        self.shift_locked_axis = 0
        self.shift_custom_dir = None
        self.last_snap = pre_snap
        self.phase = "DRAGGING"
        self.array_mode = 'MUL'
        self.array_count = 1
        self.spawned_instances = []
        self.typed_buffer = ""
        self.press_mouse = (mx, my)
        self.last_mouse = (mx, my)
        self.pointer_moved = False
        self.invoked_by_key = event.type != 'LEFTMOUSE'
        self.free_grab = self.invoked_by_key and not self.linked
        self.picking_base = False
        self.slide = None
        self.slide_paths = ""
        if self.free_grab:
            centroid = KERNEL.selection_centroid(self.ctx_id) if self.element_mode else None
            self.base_pt = self.orig_matrix @ Vector(centroid if centroid is not None else (0.,0.,0.))
            self.current_pt = self.base_pt.copy()

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        self._refresh_dragging(context, *self.last_mouse)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _commit_slide(self):
        paths = [tuple(path) for path in json.loads(self.slide_paths)]
        KERNEL.apply_slide(self.ctx_id, paths, float(self.slide_factor))
        self.element_modified = True
        sync_rust_to_blender_mesh(self.target_obj, self.ctx_id)

    def _quick_event(self, context, event):
        if event.type in {'ESC','RIGHTMOUSE'}:
            return None
        if quick.pressed(event, 'G') and self.slide is None and not self.picking_base:
            if not self.element_mode:
                self.report({'INFO'}, "Entra al grupo y selecciona vértices o aristas")
                return quick.RUN
            try:
                self.slide = quick.Slide(context, self.orig_matrix, KERNEL.slide_rails(self.ctx_id),
                                         self.last_mouse, KERNEL.slide_edges(self.ctx_id))
            except ValueError as error:
                self.report({'INFO'}, str(error))
                return quick.RUN
            self.copy_mode = False
            self.typed_buffer = ''
            OVERLAY_STATE.move_preview = None
            OVERLAY_STATE.hover_visible = False
        if self.slide is not None:
            slide = self.slide
            if event.type in {'MOUSEMOVE','LEFTMOUSE'}:
                self.last_mouse = (event.mouse_region_x, event.mouse_region_y)
            if event.value == 'PRESS':
                ch = '.' if event.type == 'COMMA' else DIGIT_KEY_MAP.get(event.type)
                if ch and ch != '-':
                    slide.text += ch
                elif event.type == 'BACK_SPACE':
                    slide.text = slide.text[:-1]
            slide.refresh(context, self.last_mouse)
            if event.type in {'RET','NUMPAD_ENTER','LEFTMOUSE'} and event.value == 'PRESS' and slide.factor:
                self.slide_paths = json.dumps(slide.paths)
                self.slide_factor = slide.factor
                try:
                    self._commit_slide()
                except ValueError as exc:
                    self.report({'WARNING'}, str(exc))
                    return quick.RUN
                self._cleanup(context)
                return {'FINISHED'}
            return quick.RUN
        if quick.pressed(event, 'B'):
            if not self.element_mode:
                for obj, original in self.move_groups:
                    set_object_world_matrix(obj, original)
                self.live_move = False
            self.picking_base = True
            self.typed_buffer = ""
        if self.picking_base:
            if event.type in {'MOUSEMOVE','LEFTMOUSE'}:
                self.last_mouse = (event.mouse_region_x, event.mouse_region_y)
            pt = quick.point(context, self.last_mouse, self.base_pt)
            quick.guide(context, pt, "Mover · Elige el punto base")
            if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
                self.base_pt = self.current_pt = pt
                source = json.loads(self.operation_source)
                source["parameters"]["base"] = list(pt)
                self.operation_source = json.dumps(source, separators=(",",":"))
                self.press_mouse = self.last_mouse
                self.pointer_moved = self.picking_base = self.free_grab = False
                self._refresh_dragging(context, *self.last_mouse)
            return quick.RUN
        return None

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            OVERLAY_STATE.track_measurement(context, event)
        if context.area is not None:
            context.area.tag_redraw()
        if (get_editing_context_object(context) != self.owner_edit
                or get_active_sketch_tool_id(context) != self.owner_tool):
            self.cancel(context)
            return {'CANCELLED'} if self.phase == "DRAGGING" else {'FINISHED'}
        if self.phase == "DRAGGING" and self.invoked_by_key and event.type not in NAVIGATION_EVENTS:
            result = self._quick_event(context, event)
            if result is not None:
                return result
        # Only a standalone Alt tap toggles linking. Alt+D's key-up, Alt+Z
        # and navigation gestures must leave the current mode untouched.
        if self.phase == "DRAGGING" and event.type in {'LEFT_ALT', 'RIGHT_ALT'}:
            if event.value == 'PRESS' and not event.is_repeat:
                self.alt_pending = not (event.ctrl or event.shift or event.oskey)
            elif event.value == 'RELEASE' and self.alt_pending:
                self.alt_pending = False
                if self.element_mode:
                    self.report({'INFO'}, "Para crear una instancia, selecciona un grupo cerrado")
                else:
                    self.linked = not self.linked
                    self.copy_mode = self.linked
                    self._refresh_dragging(context, *self.last_mouse)
            return {'RUNNING_MODAL'}
        if event.type in NAVIGATION_EVENTS or event.value == 'PRESS':
            self.alt_pending = False
        if event.type in NAVIGATION_EVENTS or (event.alt and event.type in {'Z','LEFTMOUSE','RIGHTMOUSE'}):
            return {'PASS_THROUGH'}

        if self.phase == "POST_ARRAY" and event.value == 'PRESS':
            # End the operation before the next tool, F9 or Undo sees the event.
            if (event.type in {'F9', 'DEL', 'SPACE'}
                    or (len(event.type) == 1 and event.type.isalpha() and event.type != 'X'
                        and _array_char(event) is None)):
                self._cleanup(context)
                return {'FINISHED', 'PASS_THROUGH'}

        if event.type in {'LEFT_SHIFT', 'RIGHT_SHIFT'} and self.phase == "DRAGGING":
            if self.free_grab:
                return quick.RUN
            if event.value == 'PRESS' and self.locked_axis == 0:
                ax_s, dir_s = compute_direction_lock_from_state(self.last_snap, self.base_pt, self.current_pt)
                self.shift_locked_axis = ax_s
                self.shift_custom_dir = dir_s
            elif event.value == 'RELEASE':
                self.shift_locked_axis = 0
                self.shift_custom_dir = None
            self._refresh_dragging(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if (
            event.value == 'PRESS'
            and event.type == 'DOWN_ARROW'
            and self.phase == "DRAGGING"
            and not (event.alt or event.ctrl or event.oskey)
        ):
            if self.locked_axis == 4:
                self.locked_axis = 0
                self.locked_custom_dir = None
            else:
                ax_d, dir_d = compute_direction_lock_from_state(self.last_snap, self.base_pt, self.current_pt)
                self.locked_axis = ax_d
                self.locked_custom_dir = dir_d
            self._refresh_dragging(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        # Alternar Mover <-> Copia con Ctrl o tecla C
        if (event.value == 'PRESS' and self.phase == "DRAGGING" and not event.is_repeat
                and (event.type in {'LEFT_CTRL', 'RIGHT_CTRL'} or (event.type == 'C' and not self.typed_buffer))):
            self.copy_mode = not self.vertex_only and (self.linked or not self.copy_mode)
            self.linked = False
            self._refresh_dragging(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        # Bloqueo de ejes con X, Y, Z, Flechas o Shift+X/Y/Z planar durante el arrastre (si no escribe `5x`)
        if self.phase == "DRAGGING" and not (event.type == 'X' and not event.shift and self.typed_buffer.isdigit()):
            ax = _axis_code_from_key_event(event, allow_plane_lock=True)
            if ax is not None:
                if self.locked_axis == ax:
                    self.locked_axis = 0
                    self.locked_custom_dir = None
                else:
                    self.locked_axis = ax
                    self.locked_custom_dir = None
                self.shift_locked_axis = 0
                self.shift_custom_dir = None
                self._refresh_dragging(context, *self.last_mouse)
                return {'RUNNING_MODAL'}

        # Captura de dígitos, unidades VCB (`m`, `cm`, `mm`, `'`, `"`) y operadores de Array (`*`, `x`, `/`)
        if event.value == 'PRESS':
            ch = _array_char(event)
            if self.phase == "POST_ARRAY" and ch is None:
                ch = DIGIT_KEY_MAP.get(event.type)
            elif ch is None:
                ch = vcb_length_char_from_event(event, self.typed_buffer, allow_negative=True)

            if ch is not None:
                self.typed_buffer += ch
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                if self.phase == "DRAGGING":
                    self._refresh_dragging(context, *self.last_mouse)
                else:
                    self._update_post_array_header(context)
                return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'BACK_SPACE':
            if self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                if self.phase == "DRAGGING":
                    self._refresh_dragging(context, *self.last_mouse)
                else:
                    self._update_post_array_header(context)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'}:
            if self.phase == "DRAGGING":
                self._refresh_dragging(context, *self.last_mouse)
                return self._accept_drag(context)
            return self._accept_post_array(context, finish_on_apply=False)

        if event.type == 'MOUSEMOVE' and self.phase == "DRAGGING":
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            if math.hypot(self.last_mouse[0] - self.press_mouse[0], self.last_mouse[1] - self.press_mouse[1]) >= 2.0:
                self.pointer_moved = True
            self._refresh_dragging(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and self.phase == "DRAGGING" and not self.invoked_by_key:
            drag_px = math.hypot(event.mouse_region_x - self.press_mouse[0], event.mouse_region_y - self.press_mouse[1])
            if drag_px >= 10.0:
                self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
                self._refresh_dragging(context, *self.last_mouse)
                return self._accept_drag(context)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if self.phase == "DRAGGING":
                self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
                if not self.free_grab:
                    self.press_mouse = self.last_mouse
                else:
                    self.pointer_moved = True
                self._refresh_dragging(context, *self.last_mouse)
                return self._accept_drag(context)
            return self._accept_post_array(context, finish_on_apply=True)

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            if self.phase == "POST_ARRAY":
                self._cleanup(context)
                return {'FINISHED'}
            self._restore_original_state(context)
            self._cleanup(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        if getattr(self, "phase", "DRAGGING") == "DRAGGING":
            self._restore_original_state(context)
        self._cleanup(context)

    def _cleanup(self, context):
        self.typed_buffer = ""
        self.pending_array = None
        self.preview_delta = None
        if getattr(self, "auto_selected_temp", False) and getattr(self, "ctx_id", 0) > 0:
            KERNEL.clear_selection(self.ctx_id)
        save_edit_history(context)
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()


# =============================================================================
# 10. SKETCH ROTATE / PROTRACTOR 3D (Transportador CAD + Copia Ctrl + Matriz Radial *N / /N)
# =============================================================================
def parse_rotate_char(event, current_buf: str, post_array: bool = False) -> str | None:
    """Extrae un carácter válido para ángulos, pendientes (1:12, 25%) o series (*N, /N)."""
    if event.value != 'PRESS' or getattr(event, "ctrl", False) or getattr(event, "alt", False) or getattr(event, "oskey", False):
        return None
    ch = _array_char(event)
    if ch is not None:
        return ch
    if post_array:
        d = DIGIT_KEY_MAP.get(event.type)
        return d if (d and d.isdigit()) else None
    uni = getattr(event, "unicode", "")
    if uni == ':' or (event.type == 'SEMI_COLON' and event.shift and not uni):
        return ':'
    if uni == '%' or (event.type == 'FIVE' and event.shift and not uni):
        return '%'
    if uni == '°':
        return '°'
    if event.type == 'COMMA':
        return '.'
    if event.type in DIGIT_KEY_MAP:
        if event.type == 'EIGHT' and event.shift:
            return None
        d = DIGIT_KEY_MAP[event.type]
        if d == '-' and current_buf:
            return None
        return d
    return None


class SKETCH_OT_rotate_array(bpy.types.Operator):
    """Rota o copia radialmente Aristas, Caras y Grupos con Transportador 3D (atajos Shift+R y R, X/Y/Z y *N o /N)"""

    bl_idname = "sketch_mode.rotate_array"
    bl_label = "Rotate / Radial Array"
    bl_options = {'REGISTER', 'UNDO'}


    from_protractor: bpy.props.BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    angle: bpy.props.FloatProperty(name="Ángulo", subtype='ANGLE', unit='ROTATION')
    rotation_axis: bpy.props.FloatVectorProperty(name="Eje mundial", default=(0., 0., 1.))
    pivot: bpy.props.FloatVectorProperty(name="Pivote mundial", subtype='TRANSLATION', unit='LENGTH')

    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    vertex_only: bpy.props.BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    copy_mode: bpy.props.BoolProperty(name="Copiar", options={'SKIP_SAVE'})
    array_count: bpy.props.IntProperty(name="Copias", default=1, min=1, soft_max=50, options={'SKIP_SAVE'})
    array_mode: bpy.props.EnumProperty(name="Distribución", items=[
        ('MUL', "Multiplicar (*N)", "Repetir el paso indicado"),
        ('DIV', "Dividir (/N)", "Distribuir copias hasta el destino indicado"),
    ], options={'SKIP_SAVE'})

    def execute(self, context):
        return replay_transform(self, context)

    def draw(self, context):
        self.layout.prop(self, "angle")
        self.layout.prop(self, "rotation_axis")
        self.layout.prop(self, "pivot")
        if not self.vertex_only:
            draw_array(self, self.layout)

    def _replay(self, context, params):
        if self.element_mode and self.orig_sel_verts:
            self.copy_mode = False
        self.axis_world = Vector(self.rotation_axis)
        self.center_pt = Vector(self.pivot)
        self.committed_angle_rad = self.angle
        if (not all(map(math.isfinite, (*self.center_pt, *self.axis_world, self.angle)))
                or self.axis_world.length < 1e-7 or abs(self.angle) <= 1e-7):
            raise ValueError("Indica un eje válido y un ángulo distinto de cero")
        self.axis_world.normalize()
        self._rebuild_placed_rotations(context)

    def _set_axis_plane(self, code: int):
        _ow, xw, yw, zw, _ = get_working_axes_world(bpy.context, getattr(self, "target_obj", None))
        self.plane_code = code
        if code == 1:
            self.axis_world = xw
        elif code == 2:
            self.axis_world = yw
        else:
            self.axis_world = zw

    def _protractor_world_radius(self, context) -> float:
        region = context.region
        rv3d = context.region_data
        if region is None or rv3d is None:
            return 0.85
        p2d = view3d_utils.location_3d_to_region_2d(region, rv3d, self.center_pt)
        if p2d is None:
            return 0.85
        p_off = view3d_utils.region_2d_to_location_3d(region, rv3d, (p2d.x + 68.0, p2d.y), self.center_pt)
        return max(0.15, min(25.0, (p_off - self.center_pt).length))

    def _clear_spawned_instances(self):
        for inst in self.spawned_instances:
            if inst is not None and inst.name in bpy.data.objects:
                delete_sketch_group_hierarchy(inst)
        self.spawned_instances.clear()

    def _restore_original_state(self, context):
        if self.element_mode:
            if self.element_modified:
                KERNEL.restore_context(self.ctx_id, self.orig_blob, self.orig_rev)
                KERNEL.restore_selection_snapshot(self.ctx_id, self.orig_sel_faces, self.orig_sel_edges, getattr(self, "orig_sel_verts", []))
                sync_rust_to_blender_mesh(self.target_obj, self.ctx_id)
                self.element_modified = False
            if self.auto_selected_temp:
                KERNEL.clear_selection(self.ctx_id)
        else:
            self._clear_spawned_instances()
            if getattr(self, "target_obj", None) is not None:
                set_object_world_matrix(self.target_obj, self.orig_matrix)
                if context.view_layer is not None:
                    context.view_layer.update()

    def _rotation_basis(self):
        matrix = self.orig_matrix.to_3x3()
        if abs(matrix.determinant()) < 1e-15:
            return None
        return [float(x) for col in matrix.col for x in col]

    def _rotation_world_matrix(self, angle_rad: float) -> Matrix:
        rot_m = Matrix.Rotation(angle_rad, 4, self.axis_world)
        t_to = Matrix.Translation(self.center_pt)
        t_back = Matrix.Translation(-self.center_pt)
        return t_to @ rot_m @ t_back

    def _rotated_object_matrix(self, angle_rad: float) -> Matrix:
        return self._rotation_world_matrix(angle_rad) @ self.orig_matrix

    def _rebuild_placed_rotations(self, context):
        self.angle = self.committed_angle_rad
        self.rotation_axis = self.axis_world
        self.pivot = self.center_pt
        OVERLAY_STATE.move_preview = None
        if self.element_mode:
            KERNEL.restore_context(self.ctx_id, self.orig_blob, self.orig_rev)
            KERNEL.restore_selection_snapshot(self.ctx_id, self.orig_sel_faces, self.orig_sel_edges, getattr(self, "orig_sel_verts", []))
            inv = self.orig_matrix.inverted_safe()
            c_loc = inv @ self.center_pt
            ax_loc = (inv.to_3x3() @ self.axis_world).normalized()
            c_arr = [float(c_loc.x), float(c_loc.y), float(c_loc.z)]
            ax_arr = [float(ax_loc.x), float(ax_loc.y), float(ax_loc.z)]

            if not self.copy_mode:
                KERNEL.apply_rotate_selection(self.ctx_id, c_arr, ax_arr, [float(self.committed_angle_rad)], False, self._rotation_basis())
            else:
                angles = [
                    float(self.committed_angle_rad * (float(i) if self.array_mode == 'MUL' else (float(i) / float(self.array_count))))
                    for i in range(1, self.array_count + 1)
                ]
                KERNEL.apply_rotate_selection(self.ctx_id, c_arr, ax_arr, angles, True, self._rotation_basis())
            sync_rust_to_blender_mesh(self.target_obj, self.ctx_id)
            self.element_modified = True
            OVERLAY_STATE.extra_3d_batches = []
            return

        self._clear_spawned_instances()
        if not self.copy_mode:
            set_object_world_matrix(self.target_obj, self._rotated_object_matrix(self.committed_angle_rad))
            if context.view_layer is not None:
                context.view_layer.update()
            return

        set_object_world_matrix(self.target_obj, self.orig_matrix.copy())
        for i in range(1, self.array_count + 1):
            factor = float(i) if self.array_mode == 'MUL' else (float(i) / float(self.array_count))
            mat_i = self._rotated_object_matrix(self.committed_angle_rad * factor)
            inst = copy_group_tree(context, self.target_obj, world_matrix=mat_i)
            self.spawned_instances.append(inst)
        context.view_layer.update()
        refresh_scene_attenuation(context)

    def _refresh_step1_arm(self, context, mx: float, my: float):
        pt, exact = quick.arm(context, self.center_pt, self.axis_world, (mx,my))
        self.arm_valid = (pt - self.center_pt).length > 1e-5
        if self.arm_valid:
            self.ref_arm_dir = (pt - self.center_pt).normalized()

        rad_vis = self._protractor_world_radius(context)
        batches = build_protractor_3d_batches(
            self.center_pt, self.axis_world, ref_u=self.ref_arm_dir, radius=rad_vis, plane_code=self.plane_code
        )
        arm_end = pt if pt is not None else (self.center_pt + self.ref_arm_dir * rad_vis)
        batches.append(([self.center_pt, arm_end], (1.0, 0.88, 0.25, 0.95), 2.4))

        OVERLAY_STATE.hover_visible = True
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = arm_end
        OVERLAY_STATE.snap_kind = "ENDPOINT" if exact else "NONE"
        OVERLAY_STATE.label = "Brazo 0°"
        OVERLAY_STATE.extra_3d_batches = batches

        if context.area is not None:
            context.area.header_text_set(
                "Rotar (Paso 1/2: Brazo Base 0°) | Haz clic para fijar la dirección base | [X/Y/Z]: Cambiar Eje de Giro"
            )

    def _refresh_step2_rotate(self, context, mx: float, my: float):
        if self.trackball:
            self.axis_world, ang = quick.trackball(context.region_data, self.track_origin, (mx,my))
            if self.axis_world.length < 1e-6:
                self.axis_world = self.view_axis.copy()
            self.ref_arm_dir = self.axis_world.orthogonal().normalized()
        elif self.quick_rotate:
            ang = quick.screen_angle(context, self.center_pt, self.rotation_origin, (mx,my))
            if self.axis_world.dot(self.view_axis) < 0:
                ang = -ang
        else:
            pt, exact = quick.arm(context, self.center_pt, self.axis_world, (mx,my))
            cur_dir = (pt - self.center_pt).normalized()
            ang = math.atan2(cur_dir.dot(self.axis_world.cross(self.ref_arm_dir)),
                             cur_dir.dot(self.ref_arm_dir))
            if not exact and not self.reference_rotation:
                deg = math.degrees(ang)
                nearest_15 = round(deg / 15.) * 15.
                if abs(deg - nearest_15) <= 1.8:
                    ang = math.radians(nearest_15)
        self.mouse_angle_rad = ang
        if abs(ang) > 1e-6:
            self.last_angle_sign = math.copysign(1., ang)

        OVERLAY_STATE.measure_error = ""
        OVERLAY_STATE.move_preview = None
        OVERLAY_STATE.typed_prompt = "Ángulo (°) / *N / /N"
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        self.pending_array = None
        self.effective_angle_rad = None

        mouse_ang = getattr(self, "mouse_angle_rad", 0.0)
        eff_ang = None
        if not self.typed_buffer:
            eff_ang = mouse_ang
        elif is_array_input(self.typed_buffer):
            if self.vertex_only:
                OVERLAY_STATE.measure_error = "No admite series"
            else:
                arr = parse_array_expression(self.typed_buffer)
                if arr is None:
                    OVERLAY_STATE.measure_error = "Usa *N o /N"
                elif abs(mouse_ang) <= 1e-6:
                    OVERLAY_STATE.measure_error = "Indica el ángulo"
                else:
                    self.pending_array = arr
                    eff_ang = mouse_ang
        else:
            ang_rad, err = signed_vcb_angle_rad(self.typed_buffer)
            if err:
                OVERLAY_STATE.measure_error = err
            else:
                mouse_sign = -1.0 if mouse_ang < -1e-6 else (1.0 if mouse_ang > 1e-6 else getattr(self, "last_angle_sign", 1.0))
                if (self.quick_rotate and self.plane_code and not self.copy_mode
                        and not any(mark in self.typed_buffer for mark in (":","%"))):
                    eff_ang = ang_rad
                else:
                    eff_ang = -abs(ang_rad) if self.typed_buffer.lstrip().startswith('-') else abs(ang_rad)*mouse_sign

        self.effective_angle_rad = eff_ang
        self.current_angle_rad = eff_ang if eff_ang is not None else mouse_ang

        rad_vis = self._protractor_world_radius(context)
        batches = build_protractor_3d_batches(
            self.center_pt,
            self.axis_world,
            ref_u=self.ref_arm_dir,
            radius=rad_vis,
            plane_code=self.plane_code,
            sweep_angle_rad=eff_ang if eff_ang is not None else 0.0,
        )

        eff_copy = bool(self.copy_mode or self.pending_array is not None) and not self.vertex_only
        if eff_ang is None:
            if not self.element_mode:
                set_object_world_matrix(self.target_obj, self.orig_matrix.copy())
                self.live_rotate = False
            OVERLAY_STATE.label = ""
            OVERLAY_STATE.measurement = ("Ángulo", "")
        else:
            if self.element_mode:
                inv = self.orig_matrix.inverted_safe()
                c_loc = inv @ self.center_pt
                ax_loc = (inv.to_3x3() @ self.axis_world).normalized()
                pts_loc = KERNEL.preview_rotate_selection(
                    self.ctx_id,
                    [float(c_loc.x), float(c_loc.y), float(c_loc.z)],
                    [float(ax_loc.x), float(ax_loc.y), float(ax_loc.z)],
                    float(eff_ang),
                    bool(eff_copy),
                    self._rotation_basis(),
                )
                if len(pts_loc) >= 2:
                    pts_w = [self.orig_matrix @ Vector(p) for p in pts_loc]
                    p_col = (0.18, 0.92, 0.98, 0.98) if eff_copy else (1.0, 0.82, 0.18, 0.98)
                    batches.append((pts_w, p_col, 2.8))
            elif eff_copy:
                set_object_world_matrix(self.target_obj, self.orig_matrix.copy())
                self.live_rotate = False
                if self.preview_sources is None:
                    self.preview_sources = move_preview_sources([(self.target_obj, self.orig_matrix)])
                OVERLAY_STATE.move_preview = (
                    self.preview_sources,
                    self._rotation_world_matrix(eff_ang),
                    (0.04, 0.78, 1.0, 0.95),
                )
            else:
                set_object_world_matrix(self.target_obj, self._rotated_object_matrix(eff_ang))
                self.live_rotate = True
            OVERLAY_STATE.label = f"{math.degrees(eff_ang):.1f}°"
            OVERLAY_STATE.measurement = ("Ángulo", f"{math.degrees(eff_ang):.2f}°")

        OVERLAY_STATE.hover_visible = True
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = self.center_pt
        OVERLAY_STATE.snap_kind = "CENTER"
        OVERLAY_STATE.extra_3d_batches = batches
        set_overlay_cursor(context, mx, my, tool_key="ROTATE", badge="+" if eff_copy else "")

        if context.area is not None:
            mode_txt = "COPIA RADIAL" if eff_copy else "ROTAR"
            if self.trackball:
                mode_txt = "TRACKBALL"
            elif self.quick_rotate:
                mode_txt += " · R Trackball · B Referencia"
            if self.plane_code:
                mode_txt += " · " + " XYZ"[self.plane_code]
            if self.typed_buffer:
                err_txt = f" ({OVERLAY_STATE.measure_error})" if OVERLAY_STATE.measure_error else ""
                ang_txt = f"{self.typed_buffer}_{err_txt}"
            else:
                ang_txt = f"{math.degrees(eff_ang if eff_ang is not None else 0.0):.2f}°"
            context.area.header_text_set(
                f"Rotar [{mode_txt}] | Ángulo: {ang_txt} | [Ctrl/C]: Copiar | [Ej: 45 + Enter] y luego [*5 o /4 + Enter]"
            )

    def _accept_step2(self, context):
        if self.typed_buffer and OVERLAY_STATE.measure_error:
            self.report({'WARNING'}, OVERLAY_STATE.measure_error)
            return {'RUNNING_MODAL'}
        if self.effective_angle_rad is None or abs(self.effective_angle_rad) <= 1e-6:
            return {'RUNNING_MODAL'}
        if self.pending_array is not None:
            self.copy_mode = True
            self.array_mode, self.array_count = self.pending_array
        self.committed_angle_rad = float(self.effective_angle_rad)
        self.typed_buffer = ""
        OVERLAY_STATE.typed_buffer = ""
        OVERLAY_STATE.measure_error = ""
        OVERLAY_STATE.move_preview = None
        self.pending_array = None
        self._rebuild_placed_rotations(context)
        if self.copy_mode:
            self.step = 3
            self._update_post_array_header(context)
            return {'RUNNING_MODAL'}
        self._cleanup(context)
        return {'FINISHED'}

    def _accept_step3(self, context, finish_on_apply: bool):
        if not self.typed_buffer:
            self._cleanup(context)
            return {'FINISHED'}
        arr = parse_array_expression(self.typed_buffer)
        if arr is None:
            OVERLAY_STATE.measure_error = "Usa *N o /N"
            self.report({'WARNING'}, "Escribe *6, 6x o /4 para ajustar la matriz radial")
            self._update_post_array_header(context)
            return {'RUNNING_MODAL'}
        self.array_mode, self.array_count = arr
        self.typed_buffer = ""
        OVERLAY_STATE.typed_buffer = ""
        OVERLAY_STATE.measure_error = ""
        self._rebuild_placed_rotations(context)
        if finish_on_apply:
            self._cleanup(context)
            return {'FINISHED'}
        self._update_post_array_header(context)
        return {'RUNNING_MODAL'}

    def _update_post_array_header(self, context):
        if context.area is None:
            return
        OVERLAY_STATE.typed_prompt = "Matriz Radial (*N o /N)"
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.measure_error = ""
        OVERLAY_STATE.move_preview = None
        if self.typed_buffer and parse_array_expression(self.typed_buffer) is None:
            OVERLAY_STATE.measure_error = "Usa *N o /N"
        sym = f"*{self.array_count}" if self.array_mode == 'MUL' else f"/{self.array_count}"
        OVERLAY_STATE.measurement = ("Serie", sym)
        n_copies = self.array_count if self.element_mode else len(self.spawned_instances)
        buf_txt = f" | Entrada: {self.typed_buffer}_" if self.typed_buffer else ""
        context.area.header_text_set(
            f"Matriz Radial Activa ({sym} = {n_copies} copias){buf_txt} | "
            f"Escribe *6 o /4 + Enter para ajustar en vivo | [Clic / Esc]: Confirmar"
        )

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}

        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        edit_obj = get_editing_context_object(context)
        self.element_mode = False
        self.auto_selected_temp = False
        self.element_modified = False
        self.ctx_id = 0
        target = None

        editable_cands = _find_editable_sketch_targets(context)
        act = context.active_object
        if act in editable_cands:
            editable_cands = [act] + [c for c in editable_cands if c != act]

        for cand in editable_cands:
            cid = ensure_sketch_context(cand)
            if KERNEL.selection_counts(cid) != (0, 0) or KERNEL.get_selected_vertices(cid):
                self.element_mode = True
                target = cand
                self.ctx_id = int(cid)
                break

        self.vertex_only = bool(self.element_mode and KERNEL.get_selected_vertices(self.ctx_id))
        if target is None and edit_obj and context.scene.sketch_snaps.edit_vertices:
            self.report({'INFO'}, "Selecciona los vértices que quieres rotar")
            return {'CANCELLED'}

        if target is None and is_sketch_group(act) and act != edit_obj and act.parent == edit_obj and act.select_get():
            target = act
            self.element_mode = False

        if target is None:
            hit_grp, grp_t = _pick_level_child_group(context, mx, my, edit_obj)
            region, rv3d = context.region, context.region_data
            origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
            direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my)).normalized()
            orig_arr = [float(origin.x), float(origin.y), float(origin.z)]
            dir_arr = [float(direction.x), float(direction.y), float(direction.z)]
            vp_cols = _mat4_to_cols_array(rv3d.perspective_matrix)
            vp_size = [float(region.width), float(region.height)]

            elem_hit = None
            elem_t = float('inf')
            for cand in editable_cands:
                cid = ensure_sketch_context(cand)
                mat_cols = _mat4_to_cols_array(get_effective_world_matrix(cand))
                k, eid = KERNEL.pick_element_at(int(cid), orig_arr, dir_arr, vp_cols, mat_cols, vp_size, [mx, my], 12.0, context.scene.sketch_snaps.edit_hidden)
                if k in ("EDGE", "FACE"):
                    pf = KERNEL.pick_face(int(cid), orig_arr, dir_arr, mat_cols)
                    t_c = (
                        max((Vector(pf.hit_world) - origin).dot(direction), 1e-4)
                        if pf is not None
                        else max((get_effective_world_matrix(cand).translation - origin).dot(direction), 1e-4)
                    )
                    if t_c < elem_t:
                        elem_t = t_c
                        elem_hit = (cand, int(cid), k, int(eid))

            if hit_grp is not None and (elem_hit is None or grp_t <= elem_t + 1e-3):
                target = hit_grp
            elif elem_hit is not None:
                cand_obj, cid, k, eid = elem_hit
                KERNEL.clear_all_selections()
                KERNEL.select_at_click(cid, k, eid, 1, False, None, context.scene.sketch_snaps.edit_hidden)
                self.element_mode = True
                self.auto_selected_temp = True
                target = cand_obj
                self.ctx_id = cid

        if not is_sketch_object(target):
            self.report({'INFO'}, "Selecciona aristas, caras o un Grupo primero (o apunta sobre ellos) para usar Rotar")
            return {'CANCELLED'}

        if not self.element_mode and is_sketch_group_locked(target):
            self.report({'WARNING'}, "El grupo está bloqueado")
            return {'CANCELLED'}
        for sel in list(context.selected_objects):
            if sel != target:
                sel.select_set(False)
        target.select_set(True)
        context.view_layer.objects.active = target

        self.target_obj = target
        self.orig_matrix = get_effective_world_matrix(target)

        initial_axis = _axis_code_from_key_event(event) if self.from_protractor else None
        invoked_by_key = not self.from_protractor and event.type != 'LEFTMOUSE'
        self.quick_rotate = invoked_by_key
        self.reference_rotation = False
        self.trackball = False
        self.rotation_origin = (mx, my)
        self.view_axis = context.region_data.view_matrix.to_3x3().row[2].normalized()
        self.arm_valid = False
        if invoked_by_key:
            # Modo Rotar Rápido estilo Blender (`R`): pivota sobre el centroide de la selección y rota en vivo!
            if self.element_mode:
                cent = KERNEL.selection_centroid(self.ctx_id)
                self.center_pt = self.orig_matrix @ Vector(cent if cent is not None else (0.0, 0.0, 0.0))
            else:
                b_loc = compute_hierarchy_local_bounds(target)
                if b_loc is not None:
                    self.center_pt = self.orig_matrix @ ((b_loc[0] + b_loc[1]) * 0.5)
                else:
                    self.center_pt = self.orig_matrix.translation.copy()
            self.plane_code = 0
            self.axis_world = self.view_axis.copy()
        else:
            face, _, _ = pick_viewport_face(context, mx, my, allow_closed_reference=True)
            self.center_pt = quick.point(context, (mx,my), context.region_data.view_location, face=face)
            if initial_axis:
                self._set_axis_plane(initial_axis)
            elif face is not None:
                self.plane_code = 0
                self.axis_world = Vector(face.normal_world).normalized()
            else:
                self._set_axis_plane(3)

        fallback = Vector((1.0, 0.0, 0.0)) if abs(self.axis_world.x) < 0.9 else Vector((0.0, 1.0, 0.0))
        self.ref_arm_dir = (fallback - self.axis_world * fallback.dot(self.axis_world)).normalized()
        if invoked_by_key:
            pt_init = intersect_ray_plane(context, mx, my, self.center_pt, self.axis_world)
            if pt_init is not None and (pt_init - self.center_pt).length > 1e-4:
                arm_init = pt_init - self.center_pt
                arm_init = arm_init - self.axis_world * arm_init.dot(self.axis_world)
                if arm_init.length > 1e-4:
                    self.ref_arm_dir = arm_init.normalized()

        self.operation_source = capture_transform(target, self.element_mode, self.auto_selected_temp, operator=self)
        self.current_angle_rad = 0.0
        self.mouse_angle_rad = 0.0
        self.effective_angle_rad = 0.0
        self.last_angle_sign = 1.0
        self.committed_angle_rad = 0.0
        self.pending_array = None
        self.preview_sources = None
        self.live_rotate = False
        self.copy_mode = not self.vertex_only and bool(event.ctrl)
        self.step = 2 if invoked_by_key else (0 if initial_axis else 1)
        self.array_mode = 'MUL'
        self.array_count = 1
        self.spawned_instances = []
        self.typed_buffer = ""
        self.last_mouse = (mx, my)

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        if self.step == 0:
            quick.guide(context, self.center_pt, "Rotar · Elige el centro")
        elif self.step == 2:
            self._refresh_step2_rotate(context, *self.last_mouse)
        else:
            self._refresh_step1_arm(context, *self.last_mouse)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            OVERLAY_STATE.track_measurement(context, event)
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS or (event.alt and event.type == 'Z'):
            return {'PASS_THROUGH'}

        if self.step != 3 and quick.pressed(event, 'B'):
            if not self.element_mode:
                set_object_world_matrix(self.target_obj, self.orig_matrix)
                self.live_rotate = False
            self.step = 0
            self.typed_buffer = ""
            self.quick_rotate = self.trackball = False
            self.reference_rotation = True
            if not self.plane_code:
                self.axis_world = self.view_axis.copy()
        if self.step == 0 and event.type not in {'ESC', 'RIGHTMOUSE'}:
            axis = _axis_code_from_key_event(event)
            if axis:
                self._set_axis_plane(axis)
            self.last_mouse = (event.mouse_region_x, event.mouse_region_y)
            pivot = quick.point(context, self.last_mouse, self.center_pt)
            quick.guide(context, pivot, "Rotar · Centro · " + (" XYZ"[self.plane_code] if self.plane_code else "Vista"))
            if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
                self.center_pt = pivot
                self.ref_arm_dir = self.axis_world.orthogonal().normalized()
                self.step = 1
                self._refresh_step1_arm(context, *self.last_mouse)
            return quick.RUN

        if self.step == 2 and self.quick_rotate and quick.pressed(event, 'R'):
            self.trackball = not self.trackball
            self.track_origin = self.last_mouse
            self.rotation_origin = self.last_mouse
            self.typed_buffer = ""
            self.axis_world = self.view_axis.copy()
            self.plane_code = 0
            self._refresh_step2_rotate(context, *self.last_mouse)
            return quick.RUN

        if self.step == 3 and event.value == 'PRESS':
            # End the operation before the next tool, F9 or Undo sees the event.
            if (event.type in {'F9', 'DEL', 'SPACE'}
                    or (len(event.type) == 1 and event.type.isalpha() and event.type != 'X'
                        and _array_char(event) is None)):
                self._cleanup(context)
                return {'FINISHED', 'PASS_THROUGH'}

        if (event.value == 'PRESS' and self.step == 2 and not getattr(event, "is_repeat", False)
                and (event.type in {'LEFT_CTRL', 'RIGHT_CTRL'} or (event.type == 'C' and not self.typed_buffer))):
            self.copy_mode = not self.vertex_only and not self.copy_mode
            self._refresh_step2_rotate(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if self.step in (1, 2) and not (event.type == 'X' and self.copy_mode and self.typed_buffer.isdigit()):
            ax = _axis_code_from_key_event(event)
            if ax is not None:
                self.trackball = False
                if self.quick_rotate and self.plane_code == ax:
                    self.plane_code = 0
                    self.axis_world = self.view_axis.copy()
                else:
                    self._set_axis_plane(ax)
                fallback = Vector((1.0, 0.0, 0.0)) if abs(self.axis_world.x) < 0.9 else Vector((0.0, 1.0, 0.0))
                if abs(self.ref_arm_dir.dot(self.axis_world)) > 0.95:
                    self.ref_arm_dir = (fallback - self.axis_world * fallback.dot(self.axis_world)).normalized()
                else:
                    self.ref_arm_dir = (self.ref_arm_dir - self.axis_world * self.ref_arm_dir.dot(self.axis_world)).normalized()
                if self.step == 1:
                    self._refresh_step1_arm(context, *self.last_mouse)
                else:
                    self._refresh_step2_rotate(context, *self.last_mouse)
                return {'RUNNING_MODAL'}

        if self.step in (2, 3) and event.value == 'PRESS':
            ch = parse_rotate_char(event, self.typed_buffer, post_array=(self.step == 3))
            if ch is not None:
                self.typed_buffer += ch
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                if self.step == 3:
                    self._update_post_array_header(context)
                else:
                    self._refresh_step2_rotate(context, *self.last_mouse)
                return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'BACK_SPACE':
            if self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                if self.step == 3:
                    self._update_post_array_header(context)
                elif self.step == 2:
                    self._refresh_step2_rotate(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'}:
            if self.step == 2:
                self._refresh_step2_rotate(context, *self.last_mouse)
                return self._accept_step2(context)
            if self.step == 3:
                return self._accept_step3(context, finish_on_apply=False)
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            if self.step == 1:
                self._refresh_step1_arm(context, *self.last_mouse)
            elif self.step == 2:
                self._refresh_step2_rotate(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            if self.step == 1:
                self._refresh_step1_arm(context, *self.last_mouse)
                if not self.arm_valid:
                    self.report({'INFO'}, "Marca un punto distinto del centro en el plano de giro")
                    return quick.RUN
                self.step = 2
                self._refresh_step2_rotate(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            if self.step == 2:
                self._refresh_step2_rotate(context, *self.last_mouse)
                return self._accept_step2(context)
            return self._accept_step3(context, finish_on_apply=True)

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            if self.step == 3:
                self._cleanup(context)
                return {'FINISHED'}
            self._restore_original_state(context)
            self._cleanup(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        if getattr(self, "step", 1) in (1, 2):
            self._restore_original_state(context)
        self._cleanup(context)

    def _cleanup(self, context):
        self.typed_buffer = ""
        self.pending_array = None
        self.preview_sources = None
        self.effective_angle_rad = 0.0
        if self.auto_selected_temp:
            KERNEL.clear_selection(self.ctx_id)
        save_edit_history(context)
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()
