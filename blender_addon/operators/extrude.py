"""Push/Pull clásico y múltiple con una distancia de repetición compartida."""
import math
import time
import bpy
from mathutils import Vector

from ..hierarchy import (
    KERNEL,
    ensure_sketch_context,
    get_editing_context_object,
    get_effective_world_matrix,
    get_working_axes_world,
    is_sketch_group,
    sync_rust_to_blender_mesh,
)
from ..edit_history import capture_source, resolve_source, rollback_source
from ..viewport_overlay import (
    AXIS_COLORS,
    OVERLAY_STATE,
    _is_viewport_xray_active,
    loop_to_line_pairs,
    set_overlay_cursor,
)
from .input import NAVIGATION_EVENTS, signed_vcb_length, vcb_length_char_from_event
from . import snap as snap_state
from .snap import (
    _raycast_scene_sketch_object,
    closest_param_on_line_from_mouse,
    pick_viewport_face,
    solve_viewport_snap,
)


# Memoria de la última distancia de Push/Pull para repetir al instante con Doble Clic (estilo SketchUp)
_LAST_PUSH_PULL_DIST: float | None = None


# =============================================================================
# 3. SKETCH PUSH / PULL (Extrusión inteligente + Apertura limpia de vanos)
# =============================================================================
class SKETCH_OT_push_pull(bpy.types.Operator):
    """Extruye caras planas a lo largo de su normal y abre vanos automáticamente al tocar la cara opuesta"""

    bl_idname = "sketch_mode.push_pull"
    bl_label = "Push/Pull"
    bl_options = {'REGISTER', 'UNDO'}

    distance: bpy.props.FloatProperty(name="Distancia (m)", default=0.25, unit='LENGTH')
    create_new_face: bpy.props.BoolProperty(name="Conservar Base (+)", default=False)
    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        global _LAST_PUSH_PULL_DIST
        if abs(self.distance) <= 1e-6 or not math.isfinite(self.distance):
            return {'CANCELLED'}
        try:
            if not self.operation_source:
                obj = get_editing_context_object(context)
                if obj is None:
                    raise ValueError("Entra a un SketchGroup")
                cid = ensure_sketch_context(obj)
                faces, _ = KERNEL.get_selection_snapshot(cid)
                if len(faces) != 1:
                    raise ValueError("Selecciona una cara para Push/Pull")
                info = KERNEL.inspect_multi_push_pull(cid, "NORMALS", faces[0], 1.0, False)
                if info is None:
                    raise ValueError("Cara no válida")
                direction = (get_effective_world_matrix(obj).to_3x3() @ Vector(info[2])).normalized()
                self.operation_source = capture_source(obj, cid, face=faces[0], sign=1.0, direction=list(direction))
            obj, cid, raw, revision, selection, params = resolve_source(context, self.operation_source)
            try:
                inv = get_effective_world_matrix(obj).inverted_safe().to_3x3()
                local_mag = (inv @ (Vector(params["direction"]) * self.distance)).length
                signed = math.copysign(local_mag, self.distance) * params["sign"]
                KERNEL.push_pull(cid, params["face"], signed, self.create_new_face)
            except (ValueError, RuntimeError):
                rollback_source(cid, raw, revision, selection)
                raise
            sync_rust_to_blender_mesh(obj, cid)
            _LAST_PUSH_PULL_DIST = float(self.distance)
            return {'FINISHED'}
        except (ValueError, RuntimeError, KeyError) as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}

    def _refresh(self, context, mx: float, my: float):
        # 1. Solo usar imanes explícitos puntuales/aristas (`ENDPOINT`, `MIDPOINT`, `ON_EDGE`),
        #    evitando que `ON_FACE` sobre muros perpendiculares haga saltar la distancia!
        snap = solve_viewport_snap(context, mx, my, obj=self.obj, ctx_id=self.ctx_id)
        dist = None
        ref_label = ""
        snap_kind = "NONE"

        if snap is not None and snap.valid and snap.snap_kind in ("ENDPOINT", "MIDPOINT", "ON_EDGE"):
            snap_pt = Vector(snap.world_pos)
            cand_dist = (snap_pt - self.hit_origin).dot(self.normal_world)
            if abs(cand_dist) > 1e-4:
                dist = cand_dist
                ref_label = f"Ref: {snap.label}"
                snap_kind = snap.snap_kind
        elif snap is not None and snap.valid and snap.snap_kind == "ON_FACE":
            # Solo aceptar `ON_FACE` si la cara apuntada es PARALELA a la cara empujada (ej. cara trasera de muro)
            picked_ref, _, _ = pick_viewport_face(context, mx, my, obj=self.obj, ctx_id=self.ctx_id)
            if picked_ref is not None and abs(Vector(picked_ref.normal_world).dot(self.normal_world)) > 0.99:
                cand_dist = (Vector(snap.world_pos) - self.hit_origin).dot(self.normal_world)
                if abs(cand_dist) > 1e-4:
                    dist = cand_dist
                    ref_label = "Cara Opuesta"
                    snap_kind = "ON_FACE"

        if dist is None:
            s = closest_param_on_line_from_mouse(context, mx, my, self.hit_origin, self.normal_world)
            dist = s if s is not None else self.current_dist

            # Imán magnético automático al espesor exacto de caras opuestas paralelas (abrir vano sin orbitar detrás!)
            for opp_d in self.opposing_distances:
                tol = max(abs(opp_d) * 0.18, 0.03)
                if abs(dist - opp_d) <= tol:
                    dist = opp_d
                    ref_label = f"Abrir Vano ({opp_d:+.3f} m)"
                    snap_kind = "ON_FACE"
                    break

        self.current_dist = float(dist)
        if dist < -1e-6:
            self.last_sign = -1.0
        elif dist > 1e-6:
            self.last_sign = 1.0

        OVERLAY_STATE.measure_error = ""
        OVERLAY_STATE.typed_prompt = "Extrusión (m)"
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        set_overlay_cursor(context, mx, my, tool_key="PUSH_PULL", badge="+" if getattr(self, "create_new_face", False) else "")

        if self.typed_buffer:
            val, err = signed_vcb_length(self.typed_buffer)
            if err:
                OVERLAY_STATE.measure_error = err
                self.effective_dist = None
                OVERLAY_STATE.hover_visible = False
                OVERLAY_STATE.start_pt = None
                OVERLAY_STATE.current_pt = None
                OVERLAY_STATE.snap_kind = "NONE"
                OVERLAY_STATE.label = ""
                OVERLAY_STATE.measurement = ("Extrusión", "")
                OVERLAY_STATE.extra_3d_batches = [
                    (loop_to_line_pairs(lp, closed=True), (1.0, 0.82, 0.20, 0.55), 1.6)
                    for lp in [self.outer_world] + self.holes_world
                ]
                if context.area is not None:
                    plus_txt = " [+ Nueva Cara]" if getattr(self, "create_new_face", False) else ""
                    context.area.header_text_set(
                        f"Push/Pull{plus_txt} | Distancia: {self.typed_buffer}_ ({err}) | [Retroceso] para corregir"
                    )
                return
            drag_sign = -1.0 if self.current_dist < -1e-6 else (1.0 if self.current_dist > 1e-6 else getattr(self, "last_sign", 1.0))
            effective_dist = -abs(val) if self.typed_buffer.lstrip().startswith('-') else (abs(val) * drag_sign)
            if abs(effective_dist - self.current_dist) > 1e-6:
                snap_kind = "NONE"
                ref_label = ""
                for opp_d in self.opposing_distances:
                    if abs(effective_dist - opp_d) <= 1e-4:
                        ref_label = f"Abrir Vano ({opp_d:+.3f} m)"
                        snap_kind = "ON_FACE"
                        break
        else:
            effective_dist = self.current_dist

        self.effective_dist = float(effective_dist)
        offset_vec = self.normal_world * self.effective_dist

        preview_col = (1.0, 0.52, 0.12, 0.98) if snap_kind == "ON_FACE" else (0.20, 0.90, 1.0, 0.95)
        batches = []
        for loop_pts in [self.outer_world] + self.holes_world:
            moved_pts = [p + offset_vec for p in loop_pts]
            batches.append((loop_to_line_pairs(moved_pts, closed=True), preview_col, 2.8))
            batches.append((loop_to_line_pairs(loop_pts, closed=True), (1.0, 0.82, 0.20, 0.55), 1.6))
            side_lines = []
            for p_src, p_dst in zip(loop_pts, moved_pts):
                side_lines.extend([p_src, p_dst])
            batches.append((side_lines, preview_col, 2.0))

        OVERLAY_STATE.hover_visible = True
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = self.hit_origin + offset_vec
        OVERLAY_STATE.snap_kind = snap_kind
        OVERLAY_STATE.label = ref_label
        OVERLAY_STATE.measurement = ("Extrusión", f"{self.effective_dist:+.4f} m")
        OVERLAY_STATE.extra_3d_batches = batches

        if context.area is not None:
            d_txt = f"{self.typed_buffer}_" if self.typed_buffer else f"{self.effective_dist:+.4f} m"
            ref_txt = f" [{ref_label}]" if ref_label else ""
            plus_txt = " [+ Nueva Cara]" if getattr(self, "create_new_face", False) else ""
            rep_txt = f" | [Doble Clic]: Repetir ({_LAST_PUSH_PULL_DIST:+.3f}m)" if _LAST_PUSH_PULL_DIST is not None else ""
            context.area.header_text_set(
                f"Push/Pull{plus_txt} | Distancia: {d_txt}{ref_txt} | [Ctrl]: +Nueva Cara{rep_txt} | [Número+Enter]"
            )

    def _accept(self, context):
        if self.typed_buffer and OVERLAY_STATE.measure_error:
            self.report({'WARNING'}, OVERLAY_STATE.measure_error)
            return {'RUNNING_MODAL'}
        if self.effective_dist is None or abs(self.effective_dist) <= 1e-6:
            return {'RUNNING_MODAL'}
        if self._commit(context, self.effective_dist):
            self._cleanup(context)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}

    def _commit(self, context, world_dist: float) -> bool:
        if abs(world_dist) <= 1e-6:
            return False
        self.ctx_id = ensure_sketch_context(self.obj)
        self.distance = world_dist
        self.operation_source = capture_source(
            self.obj, self.ctx_id, face=self.face_id,
            sign=self.normal_sign, direction=list(self.normal_world),
        )
        return self.execute(context) == {'FINISHED'}

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}
        picked, obj, ctx_id = pick_viewport_face(context, event.mouse_region_x, event.mouse_region_y)
        if picked is None or obj is None:
            hit_grp, _ = _raycast_scene_sketch_object(context, event.mouse_region_x, event.mouse_region_y)
            if hit_grp is not None and is_sketch_group(hit_grp):
                self.report(
                    {'INFO'},
                    f"'{hit_grp.name}' es un Grupo cerrado: usa Select (Doble Clic) o el botón 'Editar' para modificarlo",
                )
            else:
                self.report({'INFO'}, "Haz clic sobre una cara cerrada para usar Push/Pull")
            return {'CANCELLED'}

        self.operation_source = ""
        self.obj = obj
        self.ctx_id = ctx_id
        self.face_id = int(picked.face_id)
        self.hit_origin = Vector(picked.hit_world)
        self.normal_world = Vector(picked.normal_world).normalized()
        self.normal_sign = float(picked.normal_sign)
        self.outer_world = [Vector(p) for p in picked.outer_world]
        self.holes_world = [[Vector(p) for p in h] for h in picked.holes_world]
        self.opposing_distances = [float(d) for d in picked.opposing_world_distances]

        self.press_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        self.last_mouse = self.press_mouse
        self.current_dist = 0.0
        self.effective_dist = 0.0
        self.last_sign = 1.0
        self.typed_buffer = ""
        self.create_new_face = bool(event.ctrl)
        self.invoke_time = time.perf_counter()

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        self._refresh(context, *self.last_mouse)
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

        if event.type in {'LEFT_CTRL', 'RIGHT_CTRL'} and event.value == 'PRESS' and not getattr(event, "is_repeat", False):
            self.create_new_face = not self.create_new_face
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        pp_ch = vcb_length_char_from_event(event, self.typed_buffer, allow_negative=True)
        if pp_ch is not None:
            self.typed_buffer += pp_ch
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'BACK_SPACE':
            if self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'}:
            self._refresh(context, *self.last_mouse)
            return self._accept(context)

        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            drag_px = math.hypot(event.mouse_region_x - self.press_mouse[0], event.mouse_region_y - self.press_mouse[1])
            if drag_px >= 10.0:
                self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
                self._refresh(context, *self.last_mouse)
                return self._accept(context)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            drag_px = math.hypot(event.mouse_region_x - self.press_mouse[0], event.mouse_region_y - self.press_mouse[1])
            if (
                not self.typed_buffer
                and drag_px <= 8.0
                and (time.perf_counter() - getattr(self, "invoke_time", 0.0)) <= 0.42
                and _LAST_PUSH_PULL_DIST is not None
            ):
                if self._commit(context, _LAST_PUSH_PULL_DIST):
                    self._cleanup(context)
                    return {'FINISHED'}
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self.press_mouse = self.last_mouse
            self._refresh(context, *self.last_mouse)
            return self._accept(context)

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._cleanup(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._cleanup(context)

    def _cleanup(self, context):
        self.typed_buffer = ""
        self.effective_dist = 0.0
        self.last_sign = 1.0
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()


# =============================================================================
# 19. FASE D3 (v1.5.0): SUITE MULTI-PUSH/PULL (NORMALES / INDIVIDUAL / VECTORIAL)
# =============================================================================
_MULTI_PP_CURSOR_KEYS = {
    "NORMALS": "PUSH_PULL_NORMALS",
    "INDIVIDUAL": "PUSH_PULL_INDIVIDUAL",
    "VECTOR": "PUSH_PULL_VECTOR",
}


_MULTI_PP_COLORS = {
    "NORMALS": (0.18, 0.96, 0.68, 0.96),
    "INDIVIDUAL": (1.0, 0.76, 0.18, 0.96),
    "VECTOR": (0.92, 0.36, 0.98, 0.96),
}


def _multi_push_pull_local_params(obj_mat, mode: str, direction_world: Vector, world_dist: float):
    """Convierte distancia mundial y dirección en parámetros locales idénticos para vista previa y confirmación."""
    inv = obj_mat.inverted_safe().to_3x3()
    local_mag = (inv @ (direction_world * world_dist)).length
    local_signed = math.copysign(local_mag, world_dist)
    vec_dir_loc = None
    if mode == 'VECTOR':
        vd = (inv @ direction_world).normalized()
        vec_dir_loc = [float(vd.x), float(vd.y), float(vd.z)] if vd.length > 0.5 else [0.0, 0.0, 1.0]
    return local_signed, vec_dir_loc


def build_multi_push_pull_hover_batches(context, mx: float, my: float, mode: str = "NORMALS"):
    """Construye los lotes 3D de pre-clic para `Push/Pull por Normales`, `Individual` y `Vectorial`."""
    set_overlay_cursor(context, mx, my, tool_key=_MULTI_PP_CURSOR_KEYS.get(mode, "PUSH_PULL_NORMALS"), badge="")
    edit_obj = get_editing_context_object(context)
    if edit_obj is None:
        return []

    cid = int(ensure_sketch_context(edit_obj))
    is_xray = _is_viewport_xray_active(context)
    picked, _, _ = pick_viewport_face(context, mx, my, obj=edit_obj, ctx_id=cid)
    seed_fid = int(picked.face_id) if picked is not None else None
    seed_sign = float(picked.normal_sign) if picked is not None else 1.0

    sel_f, _ = KERNEL.selection_counts(cid)
    if sel_f == 0 and seed_fid is None:
        return []

    info = KERNEL.inspect_multi_push_pull(
        cid,
        mode,
        seed_fid,
        seed_sign,
        not is_xray,
    )
    if info is None:
        return []

    _f_cnt, orig_l, norm_l, hi_lines_l = info
    if len(hi_lines_l) < 2:
        return []

    obj_m = get_effective_world_matrix(edit_obj)
    col = _MULTI_PP_COLORS.get(mode, (0.20, 0.94, 0.72, 0.96))
    pts_w = [obj_m @ Vector(p) for p in hi_lines_l]
    batches = [(pts_w, col, 3.0)]

    ow = obj_m @ Vector(orig_l)
    nw = (obj_m.to_3x3() @ Vector(norm_l)).normalized()
    if nw.length > 0.5:
        tip = ow + nw * 0.45
        batches.append(([ow, tip], (1.0, 0.92, 0.30, 0.95), 2.4))
    return batches


class SKETCH_OT_multi_push_pull(bpy.types.Operator):
    """Extrusión avanzada Multi-Push/Pull inspirada en Blender + SketchUp: Por Normales/Curvas (Offset Even), Individual por Cara, y Vectorial/Eje Libre"""

    bl_idname = "sketch_mode.multi_push_pull"
    bl_label = "Multi-Push/Pull"
    bl_options = {'REGISTER', 'UNDO'}

    mode: bpy.props.EnumProperty(
        name="Modo Push/Pull",
        items=[
            ('NORMALS', "Por Normales / Curvas", "Extruye múltiples caras o superficies curvas a lo largo de sus normales (con Espesor Uniforme)"),
            ('INDIVIDUAL', "Individual (Por Cara)", "Extruye cada cara seleccionada de forma independiente según su propia normal"),
            ('VECTOR', "Vectorial / Eje Libre", "Extruye un conjunto de caras en una dirección libre o eje X/Y/Z con imán CAD"),
        ],
        default='NORMALS',
    )
    distance: bpy.props.FloatProperty(
        name="Distancia (m)",
        default=0.25,
    )
    offset_even: bpy.props.BoolProperty(
        name="Espesor uniforme",
        description="Compensa automáticamente las esquinas en ángulo para mantener espesor perpendicular exacto (tecla Alt)",
        default=True,
    )
    keep_original: bpy.props.BoolProperty(
        name="Conservar base",
        description="Conserva la cara o superficie original creando espesor sólido o tabique nuevo (tecla Ctrl)",
        default=False,
    )

    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        global _LAST_PUSH_PULL_DIST
        if abs(self.distance) <= 1e-6 or not math.isfinite(self.distance):
            return {'CANCELLED'}
        try:
            if not self.operation_source:
                obj = get_editing_context_object(context)
                if obj is None:
                    raise ValueError("Entra a un SketchGroup para usar Multi-Push/Pull")
                cid = ensure_sketch_context(obj)
                if not KERNEL.selection_counts(cid)[0]:
                    raise ValueError("Selecciona una o más caras primero")
                info = KERNEL.inspect_multi_push_pull(cid, self.mode, None, 1.0, True)
                if info is None:
                    raise ValueError("No hay caras válidas para extruir")
                direction = (get_effective_world_matrix(obj).to_3x3() @ Vector(info[2])).normalized()
                self.operation_source = capture_source(obj, cid, seed=None, sign=1.0, smooth=True, direction=list(direction))
            obj, cid, raw, revision, selection, params = resolve_source(context, self.operation_source)
            try:
                info = KERNEL.inspect_multi_push_pull(cid, self.mode, params["seed"], params["sign"], params["smooth"])
                if info is None:
                    raise ValueError("No hay caras válidas en la selección original")
                mat = get_effective_world_matrix(obj)
                direction = Vector(params["direction"]) if self.mode == 'VECTOR' else (mat.to_3x3() @ Vector(info[2])).normalized()
                signed, vector = _multi_push_pull_local_params(mat, self.mode, direction, self.distance)
                count = KERNEL.apply_multi_push_pull(cid, self.mode, signed, params["seed"], params["sign"],
                    vector, self.offset_even, self.keep_original, params["smooth"])
                if not count:
                    raise ValueError("La extrusión no produjo cambios")
            except (ValueError, RuntimeError):
                rollback_source(cid, raw, revision, selection)
                raise
            sync_rust_to_blender_mesh(obj, cid)
            _LAST_PUSH_PULL_DIST = float(self.distance)
            return {'FINISHED'}
        except (ValueError, RuntimeError, KeyError) as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}

    def _current_vector_world(self, context) -> Vector:
        if self.mode != 'VECTOR':
            return self.avg_normal_world
        if self.locked_axis in (1, 2, 3):
            _ow, xw, yw, zw, _ = get_working_axes_world(context, self.obj)
            return (xw, yw, zw)[self.locked_axis - 1]
        if self.locked_axis == 4 and self.custom_dir_world is not None and self.custom_dir_world.length > 0.5:
            return self.custom_dir_world
        return self.free_vec_world

    def _refresh(self, context, mx: float, my: float):
        snap = solve_viewport_snap(context, mx, my, obj=self.obj, ctx_id=self.ctx_id)
        dist = None
        ref_label = ""
        snap_kind = "NONE"

        if self.mode == 'VECTOR' and self.locked_axis == 0 and snap is not None and snap.valid and snap.snap_kind in ("ENDPOINT", "MIDPOINT", "INTERSECTION", "GUIDE_POINT"):
            delta_w = Vector(snap.world_pos) - self.hit_origin
            if delta_w.length > 1e-4:
                self.free_vec_world = delta_w.normalized()
                dist = delta_w.length
                ref_label = f"Vector -> {snap.label}"
                snap_kind = snap.snap_kind

        active_dir_w = self._current_vector_world(context)
        if dist is None and snap is not None and snap.valid and snap.snap_kind in ("ENDPOINT", "MIDPOINT", "ON_EDGE", "INTERSECTION", "GUIDE_POINT"):
            cand_d = (Vector(snap.world_pos) - self.hit_origin).dot(active_dir_w)
            if abs(cand_d) > 1e-4:
                dist = cand_d
                ref_label = f"Ref: {snap.label}"
                snap_kind = snap.snap_kind

        if dist is None:
            s = closest_param_on_line_from_mouse(context, mx, my, self.hit_origin, active_dir_w)
            dist = s if s is not None else self.current_dist

        self.current_dist = float(dist)
        if dist < -1e-6:
            self.last_sign = -1.0
        elif dist > 1e-6:
            self.last_sign = 1.0

        OVERLAY_STATE.measure_error = ""
        OVERLAY_STATE.typed_prompt = f"Extrusión [{self.mode}]"
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        badge = "+" if self.keep_original else ("E" if (self.mode == 'NORMALS' and self.offset_even) else "")
        set_overlay_cursor(context, mx, my, tool_key=_MULTI_PP_CURSOR_KEYS.get(self.mode, "PUSH_PULL_NORMALS"), badge=badge)

        if self.typed_buffer:
            val, err = signed_vcb_length(self.typed_buffer)
            if err:
                OVERLAY_STATE.measure_error = err
                self.effective_dist = None
                OVERLAY_STATE.hover_visible = False
                OVERLAY_STATE.start_pt = None
                OVERLAY_STATE.current_pt = None
                OVERLAY_STATE.snap_kind = "NONE"
                OVERLAY_STATE.label = ""
                OVERLAY_STATE.measurement = ("Extrusión", "")
                base_hi = getattr(self, "base_highlight_world", [])
                OVERLAY_STATE.extra_3d_batches = [(base_hi, (1.0, 0.84, 0.22, 0.55), 1.6)] if len(base_hi) >= 2 else []
                if context.area is not None:
                    plus_txt = " [+ Conservar Base]" if self.keep_original else ""
                    context.area.header_text_set(
                        f"Push/Pull {self.mode} ({self.face_count} caras){plus_txt} | Dist: {self.typed_buffer}_ ({err}) | [Retroceso] para corregir"
                    )
                return
            drag_sign = -1.0 if self.current_dist < -1e-6 else (1.0 if self.current_dist > 1e-6 else getattr(self, "last_sign", 1.0))
            effective_dist = -abs(val) if self.typed_buffer.lstrip().startswith('-') else (abs(val) * drag_sign)
            if abs(effective_dist - self.current_dist) > 1e-6:
                snap_kind = "NONE"
                ref_label = ""
        else:
            effective_dist = self.current_dist

        self.effective_dist = float(effective_dist)
        local_signed, vec_dir_loc = _multi_push_pull_local_params(
            self.obj_mat, self.mode, active_dir_w, self.effective_dist
        )

        top_l, side_l, base_l = KERNEL.preview_multi_push_pull(
            int(self.ctx_id),
            self.mode,
            float(local_signed),
            self.seed_face_id,
            float(self.seed_normal_sign),
            vec_dir_loc,
            bool(self.offset_even),
            bool(self.expand_smooth),
        )

        col_main = _MULTI_PP_COLORS.get(self.mode, (0.20, 0.94, 0.72, 0.96))
        batches = []
        if len(base_l) >= 2:
            batches.append(([self.obj_mat @ Vector(p) for p in base_l], (1.0, 0.84, 0.22, 0.55), 1.6))
        if len(side_l) >= 2:
            batches.append(([self.obj_mat @ Vector(p) for p in side_l], col_main, 2.0))
        if len(top_l) >= 2:
            batches.append(([self.obj_mat @ Vector(p) for p in top_l], col_main, 2.8))

        if self.mode == 'VECTOR' and self.locked_axis in (1, 2, 3, 4):
            ax_col = AXIS_COLORS.get(self.locked_axis, (0.95, 0.28, 0.88, 1.0))
            batches.append(([self.hit_origin - active_dir_w * 15.0, self.hit_origin + active_dir_w * 15.0], ax_col, 1.8))

        OVERLAY_STATE.hover_visible = True
        OVERLAY_STATE.start_pt = self.hit_origin if self.mode == 'VECTOR' else None
        OVERLAY_STATE.current_pt = self.hit_origin + active_dir_w * self.effective_dist
        OVERLAY_STATE.snap_kind = snap_kind
        OVERLAY_STATE.label = ref_label
        OVERLAY_STATE.measurement = ("Extrusión", f"{self.effective_dist:+.4f} m")
        OVERLAY_STATE.extra_3d_batches = batches

        if context.area is not None:
            mode_names = {
                'NORMALS': f"Por Normales ({'Espesor Uniforme' if self.offset_even else 'Normal Simple'})",
                'INDIVIDUAL': "Individual (Cada Cara)",
                'VECTOR': "Vectorial / Eje Libre",
            }
            d_txt = f"{self.typed_buffer}_" if self.typed_buffer else f"{self.effective_dist:+.4f} m"
            plus_txt = " [+ Conservar Base]" if self.keep_original else ""
            extra_hint = " | [Alt]: Espesor Uniforme" if self.mode == 'NORMALS' else (" | [X/Y/Z o Flechas]: Eje" if self.mode == 'VECTOR' else "")
            context.area.header_text_set(
                f"Push/Pull {mode_names.get(self.mode, self.mode)} ({self.face_count} caras){plus_txt} | Dist: {d_txt} | "
                f"[Ctrl]: +Base{extra_hint} | [Tab]: Cambiar Modo | [Medida+Enter]"
            )

    def _accept(self, context):
        if self.typed_buffer and OVERLAY_STATE.measure_error:
            self.report({'WARNING'}, OVERLAY_STATE.measure_error)
            return {'RUNNING_MODAL'}
        if self.effective_dist is None or abs(self.effective_dist) <= 1e-6:
            return {'RUNNING_MODAL'}
        if self._commit(context, self.effective_dist):
            self._cleanup(context)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}

    def _commit(self, context, world_dist: float) -> bool:
        if abs(world_dist) <= 1e-6:
            return False
        self.ctx_id = ensure_sketch_context(self.obj)
        self.distance = world_dist
        self.operation_source = capture_source(
            self.obj, self.ctx_id, seed=self.seed_face_id,
            sign=self.seed_normal_sign, smooth=self.expand_smooth,
            direction=list(self._current_vector_world(context)),
        )
        return self.execute(context) == {'FINISHED'}

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)

        if not self.properties.is_property_set("mode"):
            from ..viewport_overlay import get_active_sketch_tool_id
            tid = get_active_sketch_tool_id(context)
            if tid == "sketch_mode.push_pull_individual_tool":
                self.mode = 'INDIVIDUAL'
            elif tid == "sketch_mode.push_pull_vector_tool":
                self.mode = 'VECTOR'
            elif tid == "sketch_mode.push_pull_normals_tool":
                self.mode = 'NORMALS'

        edit_obj = get_editing_context_object(context)
        if edit_obj is None:
            hit_grp, _ = _raycast_scene_sketch_object(context, event.mouse_region_x, event.mouse_region_y)
            if hit_grp is not None and is_sketch_group(hit_grp):
                self.report({'INFO'}, f"'{hit_grp.name}' está cerrado: haz Doble Clic para entrar y usar Multi-Push/Pull")
            else:
                self.report({'INFO'}, "Entra a un SketchGroup (Doble Clic) para usar Multi-Push/Pull")
            return {'CANCELLED'}

        cid = int(ensure_sketch_context(edit_obj))
        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        self.expand_smooth = not _is_viewport_xray_active(context)
        picked, _, _ = pick_viewport_face(context, mx, my, obj=edit_obj, ctx_id=cid)

        sel_f, _ = KERNEL.selection_counts(cid)
        if picked is None and sel_f == 0:
            self.report({'INFO'}, "Haz clic sobre una cara/superficie curva o preselecciona varias caras")
            return {'CANCELLED'}

        self.operation_source = ""
        self.obj = edit_obj
        self.ctx_id = cid
        self.obj_mat = get_effective_world_matrix(edit_obj).copy()
        self.seed_face_id = int(picked.face_id) if picked is not None else None
        self.seed_normal_sign = float(picked.normal_sign) if picked is not None else 1.0

        info = KERNEL.inspect_multi_push_pull(
            cid,
            self.mode,
            self.seed_face_id,
            self.seed_normal_sign,
            bool(self.expand_smooth),
        )
        if info is None:
            self.report({'INFO'}, "No se encontraron caras válidas para extruir")
            return {'CANCELLED'}

        f_cnt, orig_l, norm_l, _hi = info
        self.face_count = int(f_cnt)
        self.base_highlight_world = [self.obj_mat @ Vector(p) for p in _hi]
        self.hit_origin = Vector(picked.hit_world) if picked is not None else (self.obj_mat @ Vector(orig_l))
        avg_nw = (self.obj_mat.to_3x3() @ Vector(norm_l)).normalized()
        if avg_nw.length < 0.5:
            avg_nw = Vector(picked.normal_world).normalized() if picked is not None else Vector((0.0, 0.0, 1.0))
        self.avg_normal_world = avg_nw
        self.free_vec_world = avg_nw.copy()
        self.locked_axis = 0
        self.custom_dir_world = None

        self.press_mouse = (mx, my)
        self.last_mouse = (mx, my)
        self.current_dist = 0.0
        self.effective_dist = 0.0
        self.last_sign = 1.0
        self.alt_pending = False
        self.typed_buffer = ""
        self.keep_original = bool(event.ctrl)
        self.invoke_time = time.perf_counter()

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        self._refresh(context, *self.last_mouse)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            OVERLAY_STATE.track_measurement(context, event)
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS or (event.alt and event.type == 'Z'):
            self.alt_pending = False
            return {'PASS_THROUGH'}

        if event.type in {'LEFT_ALT', 'RIGHT_ALT'} and self.mode == 'NORMALS':
            if event.value == 'PRESS' and not getattr(event, "is_repeat", False):
                self.alt_pending = not (event.ctrl or event.shift or event.oskey)
            elif event.value == 'RELEASE' and getattr(self, "alt_pending", False):
                self.alt_pending = False
                self.offset_even = not self.offset_even
                self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS':
            self.alt_pending = False

        if event.value == 'PRESS' and event.type in {'LEFT_CTRL', 'RIGHT_CTRL'} and not getattr(event, "is_repeat", False):
            self.keep_original = not self.keep_original
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'TAB':
            cycle = ('NORMALS', 'INDIVIDUAL', 'VECTOR')
            nxt = cycle[(cycle.index(self.mode) + 1) % len(cycle)]
            self.mode = nxt
            info = KERNEL.inspect_multi_push_pull(
                self.ctx_id,
                self.mode,
                self.seed_face_id,
                self.seed_normal_sign,
                bool(self.expand_smooth),
            )
            if info is not None:
                self.face_count = int(info[0])
                self.base_highlight_world = [self.obj_mat @ Vector(p) for p in info[3]]
                avg_nw = (self.obj_mat.to_3x3() @ Vector(info[2])).normalized()
                if avg_nw.length >= 0.5:
                    self.avg_normal_world = avg_nw
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if self.mode == 'VECTOR' and event.value == 'PRESS' and not (event.alt or event.ctrl or event.oskey):
            ax_map = {'X': 1, 'RIGHT_ARROW': 1, 'Y': 2, 'LEFT_ARROW': 2, 'Z': 3, 'UP_ARROW': 3}
            if event.type in ax_map:
                code = ax_map[event.type]
                self.locked_axis = 0 if self.locked_axis == code else code
                self.free_vec_world = self.avg_normal_world.copy()
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            if event.type == 'DOWN_ARROW' and snap_state._LAST_TOUCHED_EDGE_DIR is not None:
                if self.locked_axis == 4:
                    self.locked_axis = 0
                    self.custom_dir_world = None
                else:
                    self.locked_axis = 4
                    self.custom_dir_world = snap_state._LAST_TOUCHED_EDGE_DIR.copy()
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}

        pp_ch = vcb_length_char_from_event(event, self.typed_buffer, allow_negative=True)
        if pp_ch is not None:
            self.typed_buffer += pp_ch
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'BACK_SPACE':
            if self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'}:
            self._refresh(context, *self.last_mouse)
            return self._accept(context)

        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            drag_px = math.hypot(event.mouse_region_x - self.press_mouse[0], event.mouse_region_y - self.press_mouse[1])
            if drag_px >= 10.0:
                self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
                self._refresh(context, *self.last_mouse)
                return self._accept(context)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            drag_px = math.hypot(event.mouse_region_x - self.press_mouse[0], event.mouse_region_y - self.press_mouse[1])
            if (
                not self.typed_buffer
                and drag_px <= 8.0
                and (time.perf_counter() - getattr(self, "invoke_time", 0.0)) <= 0.42
                and _LAST_PUSH_PULL_DIST is not None
            ):
                if self._commit(context, _LAST_PUSH_PULL_DIST):
                    self._cleanup(context)
                    return {'FINISHED'}
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self.press_mouse = self.last_mouse
            self._refresh(context, *self.last_mouse)
            return self._accept(context)

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._cleanup(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._cleanup(context)

    def _cleanup(self, context):
        self.typed_buffer = ""
        self.effective_dist = 0.0
        self.last_sign = 1.0
        self.alt_pending = False
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()
