"""Mover y rotar con copias y matrices de repetición."""
import math
import bpy
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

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
    make_component_instance,
    refresh_scene_attenuation,
    set_object_world_matrix,
    sync_rust_to_blender_mesh,
    save_edit_history,
)
from ..viewport_overlay import (
    OVERLAY_STATE,
    build_dashed_3d_segments,
    build_protractor_3d_batches,
    set_overlay_cursor,
)
from .input import (
    DIGIT_KEY_MAP,
    NAVIGATION_EVENTS,
    _axis_code_from_key_event,
    parse_vcb_angle_or_slope_rad,
    parse_vcb_length_meters,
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
# 7. SKETCH MOVE / COPY ARRAY (Mover, Copia Vinculada y Matrices *N / /N en vivo)
# =============================================================================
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


def generate_array_instances(context, source_obj, base_matrix: Matrix, delta_world: Vector, mode: str, count: int):
    """Genera `count` instancias vinculadas (`Alt+D`) multiplicativas (`*N`) o divisivas (`/N`)."""
    created = []
    if count < 1 or delta_world.length <= 1e-7:
        return created
    for i in range(1, count + 1):
        factor = float(i) if mode == 'MUL' else (float(i) / float(count))
        mat = base_matrix.copy()
        mat.translation = base_matrix.translation + delta_world * factor
        inst = make_component_instance(context, source_obj, world_matrix=mat)
        created.append(inst)
    return created


class SKETCH_OT_move_array(bpy.types.Operator):
    """Mueve o copia Aristas, Caras y Grupos con imán CAD (atajo G), bloqueo X/Y/Z y matrices en vivo (*N / /N)"""

    bl_idname = "sketch_mode.move_array"
    bl_label = "Sketch Move / Array"
    bl_options = {'REGISTER', 'UNDO'}


    displacement: bpy.props.FloatVectorProperty(name="Desplazamiento", subtype='TRANSLATION', unit='LENGTH')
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
        self.layout.prop(self, "displacement")
        if not self.vertex_only:
            draw_array(self, self.layout)

    def _replay(self, context, params):
        self.base_pt = Vector(params["base"])
        self.auto_picked_kind = params["pick"]
        self.committed_delta = Vector(self.displacement)
        if not all(map(math.isfinite, self.committed_delta)) or self.committed_delta.length <= 1e-7:
            raise ValueError("Indica un desplazamiento distinto de cero")
        self._rebuild_placed_copies(context)

    def _world_delta_to_local(self, delta_world: Vector) -> list[float]:
        inv_m = self.orig_matrix.inverted_safe()
        d_loc = (inv_m @ (self.base_pt + delta_world)) - (inv_m @ self.base_pt)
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
                set_object_world_matrix(self.target_obj, self.orig_matrix)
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
        if not self.copy_mode:
            mat = self.orig_matrix.copy()
            mat.translation = self.orig_matrix.translation + self.committed_delta
            set_object_world_matrix(self.target_obj, mat)
            if context.view_layer is not None:
                context.view_layer.update()
            return

        # Restaurar original y generar las copias vinculadas según `array_mode` y `array_count`
        set_object_world_matrix(self.target_obj, self.orig_matrix.copy())
        self.spawned_instances = generate_array_instances(
            context,
            self.target_obj,
            self.orig_matrix,
            self.committed_delta,
            self.array_mode,
            self.array_count,
        )
        refresh_scene_attenuation(context)

    def _effective_lock_state(self) -> tuple[int, Vector | None]:
        if self.locked_axis != 0:
            return self.locked_axis, self.locked_custom_dir
        return self.shift_locked_axis, self.shift_custom_dir

    def _effective_locked_axis(self) -> int:
        return self._effective_lock_state()[0]

    def _refresh_dragging(self, context, mx: float, my: float):
        eff_ax, eff_cdir = self._effective_lock_state()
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
        if pt is not None:
            self.current_pt = pt
        else:
            if eff_ax in (-1, -2, -3):
                p_norm = {
                    -1: Vector((1.0, 0.0, 0.0)),
                    -2: Vector((0.0, 1.0, 0.0)),
                    -3: Vector((0.0, 0.0, 1.0)),
                }[eff_ax]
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
                        else Vector((
                            1.0 if eff_ax == 1 else 0.0,
                            1.0 if eff_ax == 2 else 0.0,
                            1.0 if eff_ax == 3 else 0.0,
                        ))
                    )
                    if ax_v.length > 0.5:
                        pt_sky = self.base_pt + ax_v * (pt_sky - self.base_pt).dot(ax_v)
            if pt_sky is not None:
                self.current_pt = pt_sky
                OVERLAY_STATE.start_pt = self.base_pt.copy()
                OVERLAY_STATE.current_pt = pt_sky
                OVERLAY_STATE.axis_locked = eff_ax != 0
                OVERLAY_STATE.locked_axis_code = int(eff_ax)

        delta = self.current_pt - self.base_pt

        if self.element_mode:
            eff_copy = bool(self.copy_mode) and getattr(self, "auto_picked_kind", None) != "VERTEX"
            d_loc = self._world_delta_to_local(delta)
            pts_loc = KERNEL.preview_move_selection(self.ctx_id, d_loc, eff_copy)
            pts_world = [self.orig_matrix @ Vector(p) for p in pts_loc]
            preview_col = (0.18, 0.92, 0.98, 0.98) if eff_copy else (1.0, 0.82, 0.18, 0.98)
            OVERLAY_STATE.extra_3d_batches = [(pts_world, preview_col, 2.8)] if len(pts_world) >= 2 else []
        elif self.copy_mode:
            set_object_world_matrix(self.target_obj, self.orig_matrix.copy())
            OVERLAY_STATE.extra_3d_batches = [
                (build_dashed_3d_segments(self.base_pt, self.current_pt), (0.20, 0.90, 1.0, 0.9), 2.0)
            ]
        else:
            mat = self.orig_matrix.copy()
            mat.translation = self.orig_matrix.translation + delta
            set_object_world_matrix(self.target_obj, mat)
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
            eff_copy_hdr = bool(self.copy_mode) and getattr(self, "auto_picked_kind", None) != "VERTEX"
            set_overlay_cursor(context, mx, my, tool_key="MOVE", badge="+" if eff_copy_hdr else "")
            mode_txt = "COPIAR" if eff_copy_hdr else "MOVER"
            context.area.header_text_set(
                f"Move [{mode_txt} {target_kind}] | Dist: {delta.length:.4f} m | Eje: {axis_names.get(eff_ax, 'Libre')} | "
                f"[X/Y/Z]: Eje | [Shift+X/Y/Z]: Plano | [Shift o ↓]: Diagonal/Arista | [Ctrl/C]: Copiar | [Medida+Enter]"
            )

    def _update_post_array_header(self, context):
        if context.area is None:
            return
        OVERLAY_STATE.typed_prompt = "Array (*N o /N)"
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        sym = f"*{self.array_count}" if self.array_mode == 'MUL' else f"/{self.array_count}"
        n_copies = self.array_count if self.element_mode else len(self.spawned_instances)
        buf_txt = f" | Entrada: {self.typed_buffer}_" if self.typed_buffer else ""
        context.area.header_text_set(
            f"Array Activo ({sym} = {n_copies} copias){buf_txt} | "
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

        # 1. Prioridad máxima: si ya hay aristas o caras seleccionadas con Sketch Select, mover esa selección!
        editable_cands = _find_editable_sketch_targets(context)
        act = context.active_object
        if act in editable_cands:
            editable_cands = [act] + [c for c in editable_cands if c != act]

        for cand in editable_cands:
            cid = ensure_sketch_context(cand)
            f_cnt, e_cnt = KERNEL.selection_counts(cid)
            if f_cnt > 0 or e_cnt > 0:
                self.element_mode = True
                target = cand
                self.ctx_id = int(cid)
                break

        # 2. Si ya había un Subgrupo/Grupo cerrado seleccionado en el nivel actual, mover ese Grupo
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
                KERNEL.select_at_click(cid, k, eid, 1, False)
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
                "Apunta a un vértice, arista, cara o Grupo (o selecciónalos con Sketch Select) y usa G o clic para mover",
            )
            return {'CANCELLED'}
        if not self.element_mode and is_sketch_group_locked(target):
            self.report({'WARNING'}, f"'{target.name}' está bloqueado (Clic Derecho -> Desbloquear Grupo)")
            return {'CANCELLED'}

        for sel in list(context.selected_objects):
            if sel != target:
                sel.select_set(False)
        target.select_set(True)
        context.view_layer.objects.active = target

        self.target_obj = target
        self.orig_matrix = get_effective_world_matrix(target)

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
        )
        self.current_pt = self.base_pt.copy()
        self.committed_delta = Vector((0.0, 0.0, 0.0))
        self.copy_mode = bool(event.ctrl)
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
        self.invoked_by_key = event.type != 'LEFTMOUSE'

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        self._refresh_dragging(context, *self.last_mouse)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS or (event.alt and event.type == 'Z'):
            return {'PASS_THROUGH'}

        if event.type in {'LEFT_SHIFT', 'RIGHT_SHIFT'} and self.phase == "DRAGGING":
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
        if event.value == 'PRESS' and event.type in {'LEFT_CTRL', 'RIGHT_CTRL', 'C'} and self.phase == "DRAGGING":
            self.copy_mode = not self.copy_mode
            self._refresh_dragging(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        # Bloqueo de ejes con X, Y, Z, Flechas o Shift+X/Y/Z planar durante el arrastre (si no escribe `5x`)
        if self.phase == "DRAGGING" and not (event.type == 'X' and not event.shift and self.typed_buffer):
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
        array_chars = {'NUMPAD_ASTERIX': '*', 'EIGHT': '*', 'X': 'x', 'SLASH': '/', 'NUMPAD_SLASH': '/'}
        if event.value == 'PRESS':
            ch = None
            if event.type in {'NUMPAD_ASTERIX', 'X'}:
                ch = array_chars[event.type]
            elif event.type in {'SLASH', 'NUMPAD_SLASH'} and not self.typed_buffer:
                ch = '/'
            elif event.type == 'EIGHT' and event.shift:
                ch = '*'
            else:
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
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'}:
            if self.typed_buffer:
                buf = self.typed_buffer.strip()
                self.typed_buffer = ""
                arr_parsed = parse_array_expression(buf)
                if arr_parsed is not None:
                    self.copy_mode = True
                    self.array_mode, self.array_count = arr_parsed
                    if self.phase == "DRAGGING":
                        delta = self.current_pt - self.base_pt
                        if delta.length <= 1e-6:
                            return {'RUNNING_MODAL'}
                        self.committed_delta = delta
                        self.phase = "POST_ARRAY"
                    self._rebuild_placed_copies(context)
                    self._update_post_array_header(context)
                    return {'RUNNING_MODAL'}

                if self.phase == "DRAGGING":
                    dist_val = parse_vcb_length_meters(buf)
                    if dist_val is None:
                        return {'RUNNING_MODAL'}
                    direction = self.current_pt - self.base_pt
                    if abs(dist_val) > 1e-6 and direction.length > 1e-7:
                        self.committed_delta = direction.normalized() * dist_val
                        self._rebuild_placed_copies(context)
                        if self.copy_mode:
                            self.phase = "POST_ARRAY"
                            self._update_post_array_header(context)
                            return {'RUNNING_MODAL'}
                        self._cleanup(context)
                        return {'FINISHED'}
            elif self.phase == "POST_ARRAY":
                self._cleanup(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE' and self.phase == "DRAGGING":
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh_dragging(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and self.phase == "DRAGGING" and not self.invoked_by_key:
            drag_px = math.hypot(event.mouse_region_x - self.press_mouse[0], event.mouse_region_y - self.press_mouse[1])
            if drag_px >= 10.0:
                self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
                self._refresh_dragging(context, *self.last_mouse)
                delta = self.current_pt - self.base_pt
                if delta.length > 1e-6:
                    self.committed_delta = delta
                    self._rebuild_placed_copies(context)
                    if self.copy_mode:
                        self.phase = "POST_ARRAY"
                        self._update_post_array_header(context)
                        return {'RUNNING_MODAL'}
                    self._cleanup(context)
                    return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if self.phase == "DRAGGING":
                self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
                self._refresh_dragging(context, *self.last_mouse)
                delta = self.current_pt - self.base_pt
                if delta.length > 1e-6:
                    self.committed_delta = delta
                    self._rebuild_placed_copies(context)
                    if self.copy_mode:
                        self.phase = "POST_ARRAY"
                        self._update_post_array_header(context)
                        return {'RUNNING_MODAL'}
                    self._cleanup(context)
                    return {'FINISHED'}
            else:
                self._cleanup(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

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
class SKETCH_OT_rotate_array(bpy.types.Operator):
    """Rota o copia radialmente Aristas, Caras y Grupos con Transportador 3D (atajos Q/R, X/Y/Z y *N o /N)"""

    bl_idname = "sketch_mode.rotate_array"
    bl_label = "Sketch Rotate / Radial Array"
    bl_options = {'REGISTER', 'UNDO'}


    angle: bpy.props.FloatProperty(name="Ángulo", subtype='ANGLE', unit='ROTATION')
    rotation_axis: bpy.props.FloatVectorProperty(name="Eje mundial", default=(0., 0., 1.))
    pivot: bpy.props.FloatVectorProperty(name="Pivote mundial", subtype='TRANSLATION', unit='LENGTH')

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
        self.layout.prop(self, "angle")
        self.layout.prop(self, "rotation_axis")
        self.layout.prop(self, "pivot")
        draw_array(self, self.layout)

    def _replay(self, context, params):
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

    def _rotated_object_matrix(self, angle_rad: float) -> Matrix:
        rot_m = Matrix.Rotation(angle_rad, 4, self.axis_world)
        t_to = Matrix.Translation(self.center_pt)
        t_back = Matrix.Translation(-self.center_pt)
        return t_to @ rot_m @ t_back @ self.orig_matrix

    def _rebuild_placed_rotations(self, context):
        self.angle = self.committed_angle_rad
        self.rotation_axis = self.axis_world
        self.pivot = self.center_pt
        if self.element_mode:
            KERNEL.restore_context(self.ctx_id, self.orig_blob, self.orig_rev)
            KERNEL.restore_selection_snapshot(self.ctx_id, self.orig_sel_faces, self.orig_sel_edges, getattr(self, "orig_sel_verts", []))
            inv = self.orig_matrix.inverted_safe()
            c_loc = inv @ self.center_pt
            ax_loc = (inv.to_3x3() @ self.axis_world).normalized()
            c_arr = [float(c_loc.x), float(c_loc.y), float(c_loc.z)]
            ax_arr = [float(ax_loc.x), float(ax_loc.y), float(ax_loc.z)]

            if not self.copy_mode:
                KERNEL.apply_rotate_selection(self.ctx_id, c_arr, ax_arr, [float(self.committed_angle_rad)], False)
            else:
                angles = [
                    float(self.committed_angle_rad * (float(i) if self.array_mode == 'MUL' else (float(i) / float(self.array_count))))
                    for i in range(1, self.array_count + 1)
                ]
                KERNEL.apply_rotate_selection(self.ctx_id, c_arr, ax_arr, angles, True)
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
            inst = make_component_instance(context, self.target_obj, world_matrix=mat_i)
            self.spawned_instances.append(inst)
        refresh_scene_attenuation(context)

    def _refresh_step1_arm(self, context, mx: float, my: float):
        snap = solve_viewport_snap(context, mx, my)
        pt = None
        if snap is not None and snap.valid and snap.snap_kind not in ("NONE", "ON_FACE", "AXIS"):
            raw = Vector(snap.world_pos)
            pt = raw - self.axis_world * (raw - self.center_pt).dot(self.axis_world)
        else:
            pt = intersect_ray_plane(context, mx, my, self.center_pt, self.axis_world)

        if pt is not None and (pt - self.center_pt).length > 1e-5:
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
        OVERLAY_STATE.snap_kind = snap.snap_kind if (snap and snap.valid) else "NONE"
        OVERLAY_STATE.label = "Brazo 0°"
        OVERLAY_STATE.extra_3d_batches = batches

        if context.area is not None:
            context.area.header_text_set(
                "Rotar (Paso 1/2: Brazo Base 0°) | Haz clic para fijar la dirección base | [X/Y/Z]: Cambiar Eje de Giro"
            )

    def _refresh_step2_rotate(self, context, mx: float, my: float):
        snap = solve_viewport_snap(context, mx, my)
        snapped_exact = False
        if snap is not None and snap.valid and snap.snap_kind not in ("NONE", "ON_FACE", "AXIS"):
            raw = Vector(snap.world_pos)
            pt = raw - self.axis_world * (raw - self.center_pt).dot(self.axis_world)
            snapped_exact = True
        else:
            pt = intersect_ray_plane(context, mx, my, self.center_pt, self.axis_world)

        if pt is not None and (pt - self.center_pt).length > 1e-5:
            cur_dir = (pt - self.center_pt).normalized()
            v_ortho = self.axis_world.cross(self.ref_arm_dir).normalized()
            ang = math.atan2(cur_dir.dot(v_ortho), cur_dir.dot(self.ref_arm_dir))
            # Imán angular cada 15° si no está enganchado a un vértice exacto
            if not snapped_exact:
                deg = math.degrees(ang)
                nearest_15 = round(deg / 15.0) * 15.0
                if abs(deg - nearest_15) <= 1.8:
                    ang = math.radians(nearest_15)
            self.current_angle_rad = ang

        rad_vis = self._protractor_world_radius(context)
        batches = build_protractor_3d_batches(
            self.center_pt,
            self.axis_world,
            ref_u=self.ref_arm_dir,
            radius=rad_vis,
            plane_code=self.plane_code,
            sweep_angle_rad=self.current_angle_rad,
        )

        if self.element_mode:
            inv = self.orig_matrix.inverted_safe()
            c_loc = inv @ self.center_pt
            ax_loc = (inv.to_3x3() @ self.axis_world).normalized()
            pts_loc = KERNEL.preview_rotate_selection(
                self.ctx_id,
                [float(c_loc.x), float(c_loc.y), float(c_loc.z)],
                [float(ax_loc.x), float(ax_loc.y), float(ax_loc.z)],
                float(self.current_angle_rad),
                bool(self.copy_mode),
            )
            if len(pts_loc) >= 2:
                pts_w = [self.orig_matrix @ Vector(p) for p in pts_loc]
                p_col = (0.18, 0.92, 0.98, 0.98) if self.copy_mode else (1.0, 0.82, 0.18, 0.98)
                batches.append((pts_w, p_col, 2.8))
        elif self.copy_mode:
            set_object_world_matrix(self.target_obj, self.orig_matrix.copy())
        else:
            set_object_world_matrix(self.target_obj, self._rotated_object_matrix(self.current_angle_rad))

        OVERLAY_STATE.hover_visible = True
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = self.center_pt
        OVERLAY_STATE.snap_kind = "CENTER"
        OVERLAY_STATE.label = f"{math.degrees(self.current_angle_rad):.1f}°"
        OVERLAY_STATE.typed_prompt = "Ángulo (°) / *N / /N"
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.extra_3d_batches = batches
        set_overlay_cursor(context, mx, my, tool_key="ROTATE", badge="+" if self.copy_mode else "")

        if context.area is not None:
            mode_txt = "COPIA RADIAL" if self.copy_mode else "ROTAR"
            ang_txt = f"{self.typed_buffer}_°" if self.typed_buffer else f"{math.degrees(self.current_angle_rad):.2f}°"
            context.area.header_text_set(
                f"Rotar [{mode_txt}] | Ángulo: {ang_txt} | [Ctrl/C]: Copiar | [Ej: 45 + Enter] y luego [*5 o /4 + Enter]"
            )

    def _update_post_array_header(self, context):
        if context.area is None:
            return
        OVERLAY_STATE.typed_prompt = "Matriz Radial (*N o /N)"
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        sym = f"*{self.array_count}" if self.array_mode == 'MUL' else f"/{self.array_count}"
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
            if KERNEL.selection_counts(cid) != (0, 0):
                self.element_mode = True
                target = cand
                self.ctx_id = int(cid)
                break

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
                k, eid = KERNEL.pick_element_at(int(cid), orig_arr, dir_arr, vp_cols, mat_cols, vp_size, [mx, my], 12.0)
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
                KERNEL.select_at_click(cid, k, eid, 1, False)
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

        invoked_by_key = event.type != 'LEFTMOUSE'
        picked_face, _, _ = pick_viewport_face(context, mx, my)
        pre_snap = solve_viewport_snap(context, mx, my)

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
            view_fwd = (context.region_data.view_matrix.inverted_safe().to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
            self.plane_code = 0
            self.axis_world = view_fwd if view_fwd.length > 0.5 else Vector((0.0, 0.0, 1.0))
        else:
            if pre_snap is not None and pre_snap.valid:
                self.center_pt = Vector(pre_snap.world_pos)
            elif self.element_mode:
                cent = KERNEL.selection_centroid(self.ctx_id)
                self.center_pt = self.orig_matrix @ Vector(cent if cent is not None else (0.0, 0.0, 0.0))
            else:
                self.center_pt = self.orig_matrix.translation.copy()

            if picked_face is not None:
                self.plane_code = 0
                self.axis_world = Vector(picked_face.normal_world).normalized()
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
        self.committed_angle_rad = 0.0
        self.copy_mode = bool(event.ctrl)
        self.step = 2 if invoked_by_key else 1
        self.array_mode = 'MUL'
        self.array_count = 1
        self.spawned_instances = []
        self.typed_buffer = ""
        self.last_mouse = (mx, my)

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        if self.step == 2:
            self._refresh_step2_rotate(context, *self.last_mouse)
        else:
            self._refresh_step1_arm(context, *self.last_mouse)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS or (event.alt and event.type == 'Z'):
            return {'PASS_THROUGH'}

        if event.value == 'PRESS' and event.type in {'LEFT_CTRL', 'RIGHT_CTRL', 'C'} and self.step == 2:
            self.copy_mode = not self.copy_mode
            self._refresh_step2_rotate(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if self.step in (1, 2) and not (event.type == 'X' and self.typed_buffer):
            ax = _axis_code_from_key_event(event)
            if ax is not None:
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
            array_chars = {'NUMPAD_ASTERIX': '*', 'EIGHT': '*', 'X': 'x', 'SLASH': '/', 'NUMPAD_SLASH': '/'}
            ch = None
            if event.type in {'NUMPAD_ASTERIX', 'X', 'SLASH', 'NUMPAD_SLASH'}:
                ch = array_chars[event.type]
            elif event.type == 'EIGHT' and event.shift:
                ch = '*'
            elif event.type == 'SEMI_COLON' and event.shift:
                ch = ':'
            elif event.type == 'FIVE' and event.shift:
                ch = '%'
            elif event.type in DIGIT_KEY_MAP or event.type == 'COMMA':
                ch = '.' if event.type == 'COMMA' else DIGIT_KEY_MAP[event.type]

            if ch is not None:
                if ch == '-' and self.typed_buffer:
                    return {'RUNNING_MODAL'}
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
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'}:
            if self.typed_buffer:
                buf = self.typed_buffer.strip()
                self.typed_buffer = ""
                OVERLAY_STATE.typed_buffer = ""
                arr_parsed = parse_array_expression(buf)
                if arr_parsed is not None:
                    self.copy_mode = True
                    self.array_mode, self.array_count = arr_parsed
                    if self.step == 2:
                        if abs(self.current_angle_rad) <= 1e-6:
                            return {'RUNNING_MODAL'}
                        self.committed_angle_rad = self.current_angle_rad
                        self.step = 3
                    self._rebuild_placed_rotations(context)
                    self._update_post_array_header(context)
                    return {'RUNNING_MODAL'}

                if self.step == 2:
                    ang_rad = parse_vcb_angle_or_slope_rad(buf)
                    if ang_rad is None:
                        return {'RUNNING_MODAL'}
                    if not buf.startswith('-') and self.current_angle_rad < 0.0:
                        ang_rad = -abs(ang_rad)
                    if abs(ang_rad) > 1e-6:
                        self.committed_angle_rad = ang_rad
                        self._rebuild_placed_rotations(context)
                        if self.copy_mode:
                            self.step = 3
                            self._update_post_array_header(context)
                            return {'RUNNING_MODAL'}
                        self._cleanup(context)
                        return {'FINISHED'}
            elif self.step == 3:
                self._cleanup(context)
                return {'FINISHED'}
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
                self.step = 2
                self._refresh_step2_rotate(context, *self.last_mouse)
            elif self.step == 2:
                self._refresh_step2_rotate(context, *self.last_mouse)
                if abs(self.current_angle_rad) > 1e-6:
                    self.committed_angle_rad = self.current_angle_rad
                    self._rebuild_placed_rotations(context)
                    if self.copy_mode:
                        self.step = 3
                        self._update_post_array_header(context)
                        return {'RUNNING_MODAL'}
                    self._cleanup(context)
                    return {'FINISHED'}
            else:
                self._cleanup(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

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
        if self.auto_selected_temp:
            KERNEL.clear_selection(self.ctx_id)
        save_edit_history(context)
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()
