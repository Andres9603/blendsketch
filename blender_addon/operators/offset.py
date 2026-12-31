"""Equidistancia de caras y cadenas de aristas."""
import math
import time
import bpy
from mathutils import Vector

from ..hierarchy import (
    KERNEL,
    ensure_sketch_context,
    get_effective_world_matrix,
    is_sketch_group,
    sync_rust_to_blender_mesh,
)
from ..edit_history import capture_source, resolve_source, rollback_source
from ..viewport_overlay import OVERLAY_STATE, loop_to_line_pairs
from .input import NAVIGATION_EVENTS, signed_vcb_length, vcb_length_char_from_event
from .snap import (
    _find_editable_sketch_targets,
    _raycast_scene_sketch_object,
    intersect_ray_plane,
    pick_viewport_face,
)


_LAST_OFFSET_DIST: float | None = None


def _offset_plane_scale(obj, normal_local=None) -> float:
    """Factor de escala efectivo en el plano del offset para convertir metros mundiales a locales."""
    mat3 = get_effective_world_matrix(obj).to_3x3()
    if normal_local is not None:
        n = Vector(normal_local)
        if n.length > 1e-8:
            n = n.normalized()
            ref = Vector((1.0, 0.0, 0.0)) if abs(n.x) < 0.9 else Vector((0.0, 1.0, 0.0))
            u = n.cross(ref).normalized()
            v = n.cross(u).normalized()
            s = math.sqrt(0.5 * ((mat3 @ u).length_squared + (mat3 @ v).length_squared))
            if s > 1e-8 and math.isfinite(s):
                return float(s)
    sc = mat3.to_scale()
    s = (abs(sc.x) + abs(sc.y) + abs(sc.z)) / 3.0
    return float(s) if (s > 1e-8 and math.isfinite(s)) else 1.0


def find_active_selection_offset_target(context):
    """Si algún objeto editable tiene aristas o caras seleccionadas válidas para Offset,
    devuelve `(obj, ctx_id, SelectionOffsetFrame)`; de lo contrario `(None, 0, None)`.
    """
    candidates = _find_editable_sketch_targets(context)
    if not candidates:
        return None, 0, None

    active = getattr(context, "active_object", None)
    if active in candidates:
        candidates = [active] + [c for c in candidates if c != active]

    for cand in candidates:
        cid = ensure_sketch_context(cand)
        f_cnt, e_cnt = KERNEL.selection_counts(cid)
        if f_cnt == 0 and e_cnt == 0:
            continue
        frame = KERNEL.selection_offset_frame(cid)
        if frame is not None:
            return cand, cid, frame
    return None, 0, None


# =============================================================================
# 4. SKETCH OFFSET (Desfase equidistante de Selección de aristas/caras o cara bajo cursor)
# =============================================================================
class SKETCH_OT_offset_face(bpy.types.Operator):
    """Desfasa las aristas/caras seleccionadas con Select, o la cara bajo el cursor si no hay selección"""

    bl_idname = "sketch_mode.offset_face"
    bl_label = "Offset"
    bl_options = {'REGISTER', 'UNDO'}

    distance: bpy.props.FloatProperty(name="Distancia (m)", default=0.1)
    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        global _LAST_OFFSET_DIST
        if not self.operation_source or abs(self.distance) <= 1e-6 or not math.isfinite(self.distance):
            return {'CANCELLED'}
        try:
            obj, cid, raw, revision, selection, params = resolve_source(context, self.operation_source)
            scale = _offset_plane_scale(obj, params.get("normal_local"))
            local_dist = float(self.distance) / scale
            try:
                if params["selection_mode"]:
                    count = KERNEL.apply_selection_offset(cid, params["cursor"], local_dist)
                    if not count:
                        raise ValueError("El Offset no produjo cambios")
                else:
                    KERNEL.apply_offset(cid, params["face"], local_dist)
            except (ValueError, RuntimeError):
                rollback_source(cid, raw, revision, selection)
                raise
            sync_rust_to_blender_mesh(obj, cid)
            _LAST_OFFSET_DIST = float(self.distance)
            return {'FINISHED'}
        except (ValueError, RuntimeError, KeyError) as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}

    def _parse_typed_override(self) -> float | None:
        val, err = signed_vcb_length(self.typed_buffer)
        return val if (val is not None and not err) else None

    def _signed_cursor_offset(self, pt_world: Vector) -> float:
        # Encontrar la distancia mínima al borde exterior y determinar si `pt_world` está dentro o fuera
        min_d = float('inf')
        n = len(self.outer_world)
        for i in range(n):
            a = self.outer_world[i]
            b = self.outer_world[(i + 1) % n]
            ab = b - a
            l2 = ab.length_squared
            t = max(0.0, min(1.0, (pt_world - a).dot(ab) / l2)) if l2 > 1e-12 else 0.0
            d = (pt_world - (a + ab * t)).length
            if d < min_d:
                min_d = d

        # Test raycast 2D sobre el plano de la cara para saber si está adentro (`< 0`) o afuera (`> 0`)
        origin = self.outer_world[0]
        px = (pt_world - origin).dot(self.u_world)
        py = (pt_world - origin).dot(self.v_world)
        inside = False
        for i in range(n):
            ax = (self.outer_world[i] - origin).dot(self.u_world)
            ay = (self.outer_world[i] - origin).dot(self.v_world)
            bx = (self.outer_world[(i + 1) % n] - origin).dot(self.u_world)
            by = (self.outer_world[(i + 1) % n] - origin).dot(self.v_world)
            if (ay > py) != (by > py):
                x_ix = ax + (py - ay) * (bx - ax) / (by - ay)
                if px < x_ix:
                    inside = not inside
        return -min_d if inside else min_d

    def _refresh(self, context, mx: float, my: float):
        pt = intersect_ray_plane(context, mx, my, self.hit_origin, self.normal_world)
        mat = get_effective_world_matrix(self.obj)
        scale = _offset_plane_scale(self.obj, getattr(self, "normal_local", None))
        self.plane_scale = scale

        OVERLAY_STATE.measure_error = ""
        OVERLAY_STATE.typed_prompt = "Offset (m)"
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        self.effective_offset = None
        self.preview_valid = False

        typed_val, typed_err = signed_vcb_length(self.typed_buffer) if self.typed_buffer else (None, "")

        if self.use_selection_mode:
            if pt is not None:
                c_loc = mat.inverted_safe() @ pt
                self.last_cursor_local = [float(c_loc.x), float(c_loc.y), float(c_loc.z)]

            batches = [
                (loop_to_line_pairs(ch, closed=False), (1.0, 0.80, 0.18, 0.72), 2.0)
                for ch in self.source_world_chains
            ]
            if self.typed_buffer and typed_err:
                OVERLAY_STATE.measure_error = typed_err
                OVERLAY_STATE.hover_visible = False
                OVERLAY_STATE.start_pt = None
                OVERLAY_STATE.current_pt = None
                OVERLAY_STATE.snap_kind = "NONE"
                OVERLAY_STATE.label = ""
                OVERLAY_STATE.measurement = ("Offset", "")
                OVERLAY_STATE.extra_3d_batches = batches
                if context.area is not None:
                    context.area.header_text_set(
                        f"Offset de Selección | Distancia: {self.typed_buffer}_ ({typed_err}) | [Retroceso] para corregir"
                    )
                return

            override_local = (typed_val / scale) if self.typed_buffer else None
            res = KERNEL.preview_selection_offset(self.ctx_id, self.last_cursor_local, override_local)
            if res is not None:
                polylines_local, abs_dist_local = res
                world_abs = float(abs_dist_local) * scale
                self.current_offset = world_abs
                self.effective_offset = float(typed_val) if self.typed_buffer else world_abs
                self.preview_valid = True
                for pts_local, is_closed in polylines_local:
                    pts_world = [mat @ Vector(p) for p in pts_local]
                    batches.append(
                        (loop_to_line_pairs(pts_world, closed=bool(is_closed)), (0.15, 0.92, 0.98, 0.98), 2.8)
                    )
                OVERLAY_STATE.measurement = ("Offset", f"{abs(self.effective_offset):.4f} m")
            else:
                self.current_offset = 0.0
                if self.typed_buffer:
                    OVERLAY_STATE.measure_error = "Distancia excesiva"
                OVERLAY_STATE.measurement = ("Offset", "")

            OVERLAY_STATE.hover_visible = pt is not None
            OVERLAY_STATE.start_pt = None
            OVERLAY_STATE.current_pt = pt
            OVERLAY_STATE.snap_kind = "NONE"
            OVERLAY_STATE.label = "Selección"
            OVERLAY_STATE.extra_3d_batches = batches

            if context.area is not None:
                if self.typed_buffer:
                    d_txt = f"{self.typed_buffer}_" + (f" ({OVERLAY_STATE.measure_error})" if OVERLAY_STATE.measure_error else "")
                elif self.preview_valid and self.effective_offset is not None:
                    d_txt = f"{abs(self.effective_offset):.4f} m"
                else:
                    d_txt = "Inválido"
                context.area.header_text_set(
                    f"Offset de Selección | Distancia: {d_txt} | Mueve el mouse al lado deseado o escribe medida + Enter"
                )
            return

        batches = [(loop_to_line_pairs(self.outer_world, closed=True), (1.0, 0.80, 0.18, 0.55), 1.6)]
        if pt is not None:
            signed_d = self._signed_cursor_offset(pt)
            self.last_cursor_signed = signed_d
            self.current_offset = signed_d
        else:
            signed_d = getattr(self, "last_cursor_signed", -0.10)

        if self.typed_buffer and typed_err:
            OVERLAY_STATE.measure_error = typed_err
            OVERLAY_STATE.hover_visible = False
            OVERLAY_STATE.start_pt = None
            OVERLAY_STATE.current_pt = None
            OVERLAY_STATE.snap_kind = "NONE"
            OVERLAY_STATE.label = ""
            OVERLAY_STATE.measurement = ("Offset", "")
            OVERLAY_STATE.extra_3d_batches = batches
            if context.area is not None:
                context.area.header_text_set(
                    f"Offset | Espesor: {self.typed_buffer}_ ({typed_err}) | [Retroceso] para corregir"
                )
            return

        if self.typed_buffer:
            sign = -1.0 if self.typed_buffer.lstrip().startswith('-') else (-1.0 if signed_d < 0.0 else 1.0)
            effective_d = abs(typed_val) * sign
        else:
            if pt is None:
                OVERLAY_STATE.hover_visible = False
                OVERLAY_STATE.current_pt = None
                OVERLAY_STATE.label = ""
                OVERLAY_STATE.measurement = ("Offset", "")
                OVERLAY_STATE.extra_3d_batches = batches
                return
            effective_d = signed_d

        preview_loops = KERNEL.preview_offset_loops(self.ctx_id, int(self.face_id), float(effective_d / scale))
        if preview_loops:
            self.effective_offset = float(effective_d)
            self.preview_valid = True
            for lp in preview_loops:
                preview_world = [mat @ Vector(p) for p in lp]
                batches.append((loop_to_line_pairs(preview_world, closed=True), (0.15, 0.92, 0.98, 0.98), 2.8))
            OVERLAY_STATE.label = "Interior" if effective_d < 0 else "Exterior"
            OVERLAY_STATE.measurement = ("Offset", f"{abs(effective_d):.4f} m")
        else:
            if self.typed_buffer:
                OVERLAY_STATE.measure_error = "Distancia excesiva"
            OVERLAY_STATE.label = ""
            OVERLAY_STATE.measurement = ("Offset", "")

        OVERLAY_STATE.hover_visible = pt is not None
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = pt
        OVERLAY_STATE.snap_kind = "NONE"
        OVERLAY_STATE.extra_3d_batches = batches

        if context.area is not None:
            if self.typed_buffer:
                d_txt = f"{self.typed_buffer}_" + (f" ({OVERLAY_STATE.measure_error})" if OVERLAY_STATE.measure_error else "")
            elif self.preview_valid and self.effective_offset is not None:
                d_txt = f"{abs(self.effective_offset):.4f} m ({OVERLAY_STATE.label})"
            else:
                d_txt = "Inválido"
            context.area.header_text_set(
                f"Offset | Espesor: {d_txt} | [Ej: 0.15 + Enter]: Espesor exacto de muro/marco"
            )

    def _accept(self, context):
        if self.typed_buffer and OVERLAY_STATE.measure_error:
            self.report({'WARNING'}, OVERLAY_STATE.measure_error)
            return {'RUNNING_MODAL'}
        if not getattr(self, "preview_valid", False) or self.effective_offset is None or abs(self.effective_offset) <= 1e-6:
            if self.typed_buffer:
                OVERLAY_STATE.measure_error = "Distancia excesiva"
                self.report({'WARNING'}, "No se pudo calcular el Offset")
            return {'RUNNING_MODAL'}
        if self._commit(context, self.effective_offset):
            self._cleanup(context)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}

    def _commit(self, context, override_val: float | None = None) -> bool:
        self.ctx_id = ensure_sketch_context(self.obj)
        self.distance = float(override_val if override_val is not None else self.current_offset)
        if abs(self.distance) <= 1e-6:
            return False
        self.operation_source = capture_source(
            self.obj, self.ctx_id, selection_mode=self.use_selection_mode,
            face=int(self.face_id),
            cursor=list(self.last_cursor_local) if self.use_selection_mode else None,
            normal_local=list(getattr(self, "normal_local", (0.0, 0.0, 1.0))),
        )
        return self.execute(context) == {'FINISHED'}

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}

        self.operation_source = ""
        # 1. Priorizar siempre las aristas o caras preseleccionadas con `Select`
        sel_obj, sel_cid, frame = find_active_selection_offset_target(context)
        if frame is not None and sel_obj is not None:
            self.use_selection_mode = True
            self.obj = sel_obj
            self.ctx_id = sel_cid
            self.face_id = 0
            mat = get_effective_world_matrix(sel_obj)
            self.normal_local = Vector(frame.normal_local).normalized()
            self.plane_scale = _offset_plane_scale(sel_obj, self.normal_local)
            self.hit_origin = mat @ Vector(frame.origin_local)
            n_world = mat.to_3x3() @ Vector(frame.normal_local)
            self.normal_world = n_world.normalized() if n_world.length > 1e-8 else Vector((0.0, 0.0, 1.0))
            self.source_world_chains = [[mat @ Vector(p) for p in ch] for ch in frame.source_polylines]

            pt = intersect_ray_plane(context, event.mouse_region_x, event.mouse_region_y, self.hit_origin, self.normal_world)
            if pt is not None:
                c_loc = mat.inverted_safe() @ pt
                self.last_cursor_local = [float(c_loc.x), float(c_loc.y), float(c_loc.z)]
            else:
                self.last_cursor_local = list(frame.origin_local)

            self.press_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self.last_mouse = self.press_mouse
            self.current_offset = 0.0
            self.effective_offset = None
            self.preview_valid = False
            self.last_cursor_signed = -0.10
            self.invoke_time = time.perf_counter()
            self.typed_buffer = ""

            OVERLAY_STATE.clear()
            OVERLAY_STATE.modal_active = True
            OVERLAY_STATE.track_measurement(context, event)
            self._refresh(context, *self.last_mouse)
            context.window_manager.modal_handler_add(self)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        # 2. Si no hay selección activa, hacer Offset de la cara cerrada bajo el cursor
        self.use_selection_mode = False
        picked, obj, ctx_id = pick_viewport_face(context, event.mouse_region_x, event.mouse_region_y)
        if picked is None or obj is None:
            hit_grp, _ = _raycast_scene_sketch_object(context, event.mouse_region_x, event.mouse_region_y)
            if hit_grp is not None and is_sketch_group(hit_grp):
                self.report(
                    {'INFO'},
                    f"'{hit_grp.name}' es un Grupo cerrado: usa Select (Doble Clic) o el botón 'Editar' para modificarlo",
                )
            else:
                self.report(
                    {'INFO'},
                    "Selecciona aristas/caras con Select o haz clic sobre una cara cerrada para usar Offset",
                )
            return {'CANCELLED'}

        self.obj = obj
        self.ctx_id = ctx_id
        self.face_id = int(picked.face_id)
        self.hit_origin = Vector(picked.hit_world)
        self.normal_world = Vector(picked.normal_world).normalized()
        obj_mat = get_effective_world_matrix(obj)
        n_loc = obj_mat.inverted_safe().to_3x3() @ self.normal_world
        self.normal_local = n_loc.normalized() if n_loc.length > 1e-8 else Vector((0.0, 0.0, 1.0))
        self.plane_scale = _offset_plane_scale(obj, self.normal_local)
        self.u_world = Vector(picked.basis_u_world).normalized()
        self.v_world = Vector(picked.basis_v_world).normalized()
        self.outer_world = [Vector(p) for p in picked.outer_world]

        self.press_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        self.last_mouse = self.press_mouse
        self.current_offset = -0.10
        self.effective_offset = None
        self.preview_valid = False
        self.last_cursor_signed = -0.10
        self.typed_buffer = ""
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

        off_ch = vcb_length_char_from_event(event, self.typed_buffer, allow_negative=True)
        if off_ch is not None:
            self.typed_buffer += off_ch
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
                and not self.use_selection_mode
                and drag_px <= 8.0
                and (time.perf_counter() - getattr(self, "invoke_time", 0.0)) <= 0.42
                and _LAST_OFFSET_DIST is not None
            ):
                if self._commit(context, _LAST_OFFSET_DIST):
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
        self.effective_offset = None
        self.preview_valid = False
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()
