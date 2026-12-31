"""Líneas, rectángulos y dibujo a mano alzada."""
import math
import bpy
from bpy_extras import view3d_utils
from mathutils import Vector

from ..workplane import current as drawing_plane
from ..hierarchy import (
    KERNEL,
    ensure_sketch_context,
    get_editing_context_object,
    get_effective_world_matrix,
    get_or_create_sketch_object,
    get_working_axes_world,
    peek_sketch_object,
    set_view3d_tool_safe,
    sync_rust_to_blender_mesh,
)
from ..shortcuts import match_modal_tool_shortcut
from ..viewport_overlay import (
    AXIS_COLORS,
    OVERLAY_STATE,
    build_dashed_3d_segments,
    build_protractor_3d_batches,
    loop_to_line_pairs,
)
from .input import (
    parse_vcb_angle_or_slope_rad,
    DIGIT_KEY_MAP,
    NAVIGATION_EVENTS,
    _axis_code_from_key_event,
    drawing_length, rectangle_character, rectangle_lengths,
    vcb_length_char_from_event,
)
from .snap import (
    _remove_if_newly_created_empty,
    compute_direction_lock_from_state,
    intersect_ray_plane,
    drawing_face as pick_viewport_face,
    solve_drawing_snap as solve_viewport_snap,
    update_overlay_from_snap,
)


# =============================================================================
# 1. SKETCH LINE (Lápiz encadenado con imán, ejes y VCB)
# =============================================================================
class SKETCH_OT_draw_line(bpy.types.Operator):
    """Dibuja aristas con imán CAD, ejes X/Y/Z, entrada numérica y geometría pegajosa"""

    bl_idname = "sketch_mode.draw_line"
    bl_label = "Line"
    bl_options = {'REGISTER', 'UNDO'}

    def _effective_lock_state(self) -> tuple[int, Vector | None]:
        if self.hard_locked_axis != 0:
            return self.hard_locked_axis, self.hard_custom_dir
        return self.shift_locked_axis, self.shift_custom_dir

    def _effective_locked_axis(self) -> int:
        return self._effective_lock_state()[0]

    def _refresh_snap(self, context, mx: float, my: float):
        locked, cdir = self._effective_lock_state()
        res = solve_viewport_snap(
            context, mx, my,
            obj=self.obj, ctx_id=self.ctx_id,
            start_pt=self.start_pt, locked_axis=locked,
            custom_axis_dir=cdir,
        )
        self.last_snap = res
        OVERLAY_STATE.extra_3d_batches = []
        pt = update_overlay_from_snap(
            res,
            start_pt=self.start_pt,
            axis_locked=(locked != 0),
            typed_buffer=self.typed_buffer,
            typed_prompt="Longitud (m)",
            custom_axis_vec=cdir,
            locked_axis_code=locked,
        )
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.measure_error = ""
        self.exact_end = None
        if pt is not None:
            self.current_pt = pt
        if self.typed_buffer:
            distance = drawing_length(self.typed_buffer)
            if distance is None:
                OVERLAY_STATE.measure_error = "Revisa la longitud"
            elif pt is None or (pt - self.start_pt).length <= 1e-7:
                OVERLAY_STATE.measure_error = "Marca la dirección"
            else:
                self.exact_end = self.start_pt + (pt - self.start_pt).normalized() * distance
                if (self.exact_end - pt).length > 1e-6:
                    OVERLAY_STATE.snap_kind = "NONE"
                    OVERLAY_STATE.label = ""
                    OVERLAY_STATE.has_guide_pt = OVERLAY_STATE.has_guide_pt2 = False
            OVERLAY_STATE.current_pt = self.exact_end
        self._update_header(context)

    def _accept_length(self, context):
        if self.exact_end is None:
            self.report({'WARNING'}, OVERLAY_STATE.measure_error or "Revisa la longitud")
            return {'RUNNING_MODAL'}
        closed = (self.last_snap.hit_existing_vertex
                  and (self.exact_end - self.current_pt).length <= 1e-6)
        if self._commit_segment(self.exact_end):
            if closed:
                self._cleanup(context)
                return {'FINISHED'}
            self._refresh_snap(context, *self.last_mouse)
        return {'RUNNING_MODAL'}

    def _update_header(self, context):
        if context.area is None:
            return
        length = (self.current_pt - self.start_pt).length if (self.current_pt and self.start_pt) else 0.0
        OVERLAY_STATE.measurement = ("Longitud", f"{length:.4f} m")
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
        lock_str = axis_names.get(self._effective_locked_axis(), "Libre")
        vcb_str = f"{self.typed_buffer}_" if self.typed_buffer else f"{length:.4f} m"
        if drawing_plane(self.obj):
            context.area.header_text_set(f"Lápiz · Plano fijo   {vcb_str}    {lock_str}   X/Y Eje   Z Libre en plano   Shift Dirección")
            return
        snap_str = f" | {OVERLAY_STATE.label}" if OVERLAY_STATE.label else ""
        context.area.header_text_set(
            f"Lápiz | Longitud: {vcb_str} | Eje: {lock_str}{snap_str} | "
            f"[X/Y/Z]: Eje | [Shift+X/Y/Z]: Plano | [Shift o ↓]: Diagonal/Arista | [Medida+Enter]"
        )

    def _commit_segment(self, target_pt: Vector) -> bool:
        if (target_pt - self.start_pt).length <= 1e-6:
            return False
        self.ctx_id = ensure_sketch_context(self.obj)
        inv_matrix = get_effective_world_matrix(self.obj).inverted_safe()
        p1_local = inv_matrix @ self.start_pt
        p2_local = inv_matrix @ target_pt

        KERNEL.add_segment(
            self.ctx_id,
            [float(p1_local.x), float(p1_local.y), float(p1_local.z)],
            [float(p2_local.x), float(p2_local.y), float(p2_local.z)],
        )
        sync_rust_to_blender_mesh(self.obj, self.ctx_id)

        self.start_pt = target_pt.copy()
        self.current_pt = target_pt.copy()
        self.segments_drawn += 1
        self.typed_buffer = ""
        self.hard_locked_axis = 0
        self.hard_custom_dir = None
        self.shift_locked_axis = 0
        self.shift_custom_dir = None
        return True

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}
        existing = peek_sketch_object(context)
        self._created_new_obj = existing is None

        pre_snap = solve_viewport_snap(
            context, event.mouse_region_x, event.mouse_region_y,
            obj=existing,
            ctx_id=ensure_sketch_context(existing) if existing is not None else 0,
        )
        if pre_snap is None or not pre_snap.valid:
            self.report({'WARNING'}, "Apunta hacia el plano de trabajo o geometría existente")
            return {'CANCELLED'}

        start_vec = Vector(pre_snap.world_pos)
        self.obj, self.ctx_id = get_or_create_sketch_object(context, origin_hint=start_vec)
        self.start_pt = start_vec
        self.current_pt = start_vec.copy()
        self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        self.last_snap = pre_snap
        self.segments_drawn = 0
        self.hard_locked_axis = 0
        self.hard_custom_dir = None
        self.shift_locked_axis = 0
        self.shift_custom_dir = None
        self.typed_buffer = ""

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        update_overlay_from_snap(pre_snap, start_pt=self.start_pt)
        self._update_header(context)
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

        if event.type in {'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            if event.value == 'PRESS' and self.hard_locked_axis == 0:
                ax_s, dir_s = compute_direction_lock_from_state(self.last_snap, self.start_pt, self.current_pt)
                self.shift_locked_axis = ax_s
                self.shift_custom_dir = dir_s
            elif event.value == 'RELEASE':
                self.shift_locked_axis = 0
                self.shift_custom_dir = None
            self._refresh_snap(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'DOWN_ARROW' and not (event.alt or event.ctrl or event.oskey):
            if self.hard_locked_axis == 4:
                self.hard_locked_axis = 0
                self.hard_custom_dir = None
            else:
                ax_d, dir_d = compute_direction_lock_from_state(self.last_snap, self.start_pt, self.current_pt)
                self.hard_locked_axis = ax_d
                self.hard_custom_dir = dir_d
            self._refresh_snap(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        target_ax = _axis_code_from_key_event(event, allow_plane_lock=True)
        if drawing_plane(self.obj):
            target_ax = {-1: 2, -2: 1, -3: 0, 3: 0}.get(target_ax, target_ax)
        if target_ax is not None:
            if self.hard_locked_axis == target_ax:
                self.hard_locked_axis = 0
                self.hard_custom_dir = None
            else:
                self.hard_locked_axis = target_ax
                self.hard_custom_dir = None
            self.shift_locked_axis = 0
            self.shift_custom_dir = None
            self._refresh_snap(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if not self.typed_buffer:
            sw_tool = match_modal_tool_shortcut(context, event, only_select=False)
            if sw_tool is not None:
                self._cleanup(context)
                if self.segments_drawn == 0:
                    _remove_if_newly_created_empty(self, context)
                if get_editing_context_object(context) is not None:
                    set_view3d_tool_safe(context, sw_tool)
                return {'FINISHED'} if self.segments_drawn > 0 else {'CANCELLED'}

        vcb_ch = vcb_length_char_from_event(event, self.typed_buffer, allow_negative=False)
        if vcb_ch is not None:
            self.typed_buffer += vcb_ch
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            self._refresh_snap(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'BACK_SPACE':
            if self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                self._refresh_snap(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'}:
            if self.typed_buffer:
                return self._accept_length(context)
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh_snap(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh_snap(context, *self.last_mouse)
            if self.typed_buffer:
                return self._accept_length(context)
            closed_on_vertex = bool(self.last_snap and self.last_snap.hit_existing_vertex)
            if self.last_snap and self.last_snap.valid and self.current_pt is not None and self._commit_segment(self.current_pt):
                if closed_on_vertex:
                    self._cleanup(context)
                    return {'FINISHED'}
                self._refresh_snap(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            if event.type == 'ESC' and self.typed_buffer:
                self.typed_buffer = ""
                OVERLAY_STATE.typed_buffer = ""
                self._refresh_snap(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            self._cleanup(context)
            if self.segments_drawn == 0:
                _remove_if_newly_created_empty(self, context)
                return {'CANCELLED'}
            return {'FINISHED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._cleanup(context)

    def _cleanup(self, context):
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()


# =============================================================================
# 2. SKETCH RECTANGLE (Planos XY/XZ/YZ o sobre caras 3D, Cuadrado y VCB "ancho,alto")
# =============================================================================
class SKETCH_OT_draw_rectangle(bpy.types.Operator):
    """Dibuja rectángulos en planos principales o sobre caras 3D existentes con inferencia de cuadrado"""

    bl_idname = "sketch_mode.draw_rectangle"
    bl_label = "Rectangle"
    bl_options = {'REGISTER', 'UNDO'}

    def _set_principal_plane(self, plane_code: int):
        # 3 = XY (normal Z, Azul), 2 = XZ (normal Y, Verde), 1 = YZ (normal X, Rojo) alineados a Sketch Axes
        _ow, xw, yw, zw, _ = get_working_axes_world(bpy.context, getattr(self, "obj", None))
        self.plane_code = plane_code
        if plane_code == 1:
            self.u_axis = yw
            self.v_axis = zw
            self.plane_normal = xw
        elif plane_code == 2:
            self.u_axis = xw
            self.v_axis = zw
            self.plane_normal = yw
        else:
            self.u_axis = xw
            self.v_axis = yw
            self.plane_normal = zw

    def _compute_corners(self, w: float, h: float):
        u, v = self.u_axis * w, self.v_axis * h
        origin = self.p1 - (u + v) * .5 if self.from_center else self.p1
        return [origin, origin + u, origin + u + v, origin + v]

    def _refresh(self, context, mx: float, my: float):
        OVERLAY_STATE.extra_2d_markers = []
        # The kernel ranks only candidates in the established drawing plane.
        # Never project an unrelated rear vertex onto this face.
        snap = solve_viewport_snap(
            context, mx, my, obj=self.obj, ctx_id=self.ctx_id, rectangle=True,
            rectangle_plane=(self.p1, self.plane_normal), free_corner=self.free_corner,
        )
        target = Vector(snap.world_pos) if snap is not None and snap.valid else None
        magnet = target is not None and snap.snap_kind not in {"NONE", "ON_FACE", "PLANE"}
        label = snap.label if magnet else ""
        snap_kind = snap.snap_kind if magnet else "NONE"

        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.measure_error = ""
        if target is None:
            OVERLAY_STATE.measurement = ("Ancho × alto", "")
            OVERLAY_STATE.current_pt = None
            self.corners = []
            self.width_val = self.height_val = 0.
            OVERLAY_STATE.extra_3d_batches = []
            OVERLAY_STATE.hover_visible = False
            if self.typed_buffer:
                OVERLAY_STATE.measure_error = "Indica el plano"
            return

        rel = target - self.p1
        w = rel.dot(self.u_axis)
        h = rel.dot(self.v_axis)

        # A percentage alone can move a large rectangle many pixels. Bound
        # automatic square inference in screen space, including perspective.
        is_square = False
        settings = context.scene.sketch_snaps
        max_dim = max(abs(w), abs(h))
        side = max_dim if self.force_square else (abs(w) + abs(h)) * .5
        sw, sh = math.copysign(side, w), math.copysign(side, h)
        if self.force_square:
            is_square = True
            snap_kind = "NONE"
        elif (not self.typed_buffer and not self.free_corner and not magnet
              and settings.snap_axis and settings.rectangle_snap_px > 0
              and max_dim > 1.e-4 and abs(abs(w)-abs(h)) <= max_dim * .035):
            square = self.p1 + self.u_axis * sw + self.v_axis * sh
            px = view3d_utils.location_3d_to_region_2d(context.region, context.region_data, square)
            limit = min(2., settings.rectangle_snap_px / 3.)
            is_square = px is not None and math.hypot(px.x-mx, px.y-my) <= limit
        if is_square:
            w, h = sw, sh
            label = "Cuadrado"

        if self.typed_buffer:
            pair = rectangle_lengths(self.typed_buffer)
            if pair is None:
                OVERLAY_STATE.measure_error = "Revisa los lados"
                OVERLAY_STATE.extra_3d_batches = []
                OVERLAY_STATE.hover_visible = False
                OVERLAY_STATE.current_pt = None
                self.width_val = self.height_val = 0.
                self.corners = []
                context.area.header_text_set("Rectángulo · Completa los lados (2,150cm o 2,5;1,2) · Retroceso para corregir")
                return
            w = math.copysign(pair[0], rel.dot(self.u_axis) or 1.)
            h = math.copysign(pair[1], rel.dot(self.v_axis) or 1.)
            is_square = abs(pair[0] - pair[1]) < 1e-7
            label = "Cuadrado" if is_square else ""
            snap_kind = "NONE"
        elif self.from_center:
            # The pointer specifies half extents. Typed lengths are always full dimensions.
            w, h = 2*w, 2*h
        self.width_val = w
        self.height_val = h
        corners = self._compute_corners(w, h)
        self.corners = corners

        col = AXIS_COLORS.get(self.plane_code, (0.45, 0.52, 1.0, 1.0))
        batches = [(loop_to_line_pairs(corners, closed=True), col, 2.6)]
        if is_square:
            batches.append((build_dashed_3d_segments(corners[0], corners[2]), (1.0, 0.85, 0.25, 0.85), 1.6))

        OVERLAY_STATE.hover_visible = True
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.extra_2d_markers = [(self.p1, "CROSS", col, 6.)] if self.from_center else []
        OVERLAY_STATE.current_pt = corners[2]
        OVERLAY_STATE.snap_kind = snap_kind
        OVERLAY_STATE.label = label
        OVERLAY_STATE.typed_prompt = "Ancho,Alto (m)"
        OVERLAY_STATE.measurement = ("Ancho × alto", f"{abs(w):.4f} × {abs(h):.4f} m")
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.extra_3d_batches = batches

        if context.area is not None:
            plane_names = {0: "Cara 3D", 1: "YZ (Eje X Rojo)", 2: "XZ (Eje Y Verde)", 3: "XY (Eje Z Azul)"}
            dims_txt = (
                f"{self.typed_buffer}_"
                if self.typed_buffer
                else f"{abs(w):.4f} m × {abs(h):.4f} m"
            )
            sq_txt = " [Cuadrado]" if is_square else ""
            hint = "Centro" if self.from_center else "Ctrl Centro"
            hint += " · Sin imanes" if self.free_corner or not settings.rectangle_snap_px else " · Alt Libre"
            if drawing_plane(self.obj):
                context.area.header_text_set(f"Rectángulo · Plano fijo   {dims_txt}{sq_txt}    {hint}    Shift Cuadrado    Ancho,alto + Enter")
                return
            context.area.header_text_set(
                f"Rectángulo | {dims_txt}{sq_txt} | {hint} | Plano: {plane_names.get(self.plane_code, 'XY')} | "
                f"[X/Y/Z o Flechas]: Bloquear Plano | [Shift]: Cuadrado | [Ej: 4,3 + Enter]"
            )

    def _accept_rectangle(self, context):
        if self.typed_buffer and OVERLAY_STATE.measure_error:
            self.report({'WARNING'}, "Completa ambas medidas o corrige la entrada con Retroceso")
        elif self._commit_rectangle(self.width_val, self.height_val):
            self._cleanup(context)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}

    def _commit_rectangle(self, w: float, h: float) -> bool:
        if abs(w) <= 1e-6 or abs(h) <= 1e-6:
            return False
        self.ctx_id = ensure_sketch_context(self.obj)
        inv = get_effective_world_matrix(self.obj).inverted_safe()
        corners_local = [[float((inv @ c).x), float((inv @ c).y), float((inv @ c).z)] for c in self._compute_corners(w, h)]
        KERNEL.add_polyline(self.ctx_id, corners_local, True)
        sync_rust_to_blender_mesh(self.obj, self.ctx_id)
        return True

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}
        existing = peek_sketch_object(context)
        self._created_new_obj = existing is None

        self.from_center = bool(event.ctrl)
        self.free_corner = False
        fixed = drawing_plane(existing)
        pre_snap = solve_viewport_snap(
            context, event.mouse_region_x, event.mouse_region_y,
            obj=existing, ctx_id=ensure_sketch_context(existing) if existing is not None else 0,
            rectangle=True, free_corner=self.free_corner,
        )
        if pre_snap is None or not pre_snap.valid:
            return {'CANCELLED'}

        self.p1 = Vector(pre_snap.world_pos)
        self.obj, self.ctx_id = get_or_create_sketch_object(context, origin_hint=self.p1)
        self.press_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        self.last_mouse = self.press_mouse
        self.force_square = bool(event.shift)
        self.initial_face_plane = None

        axes = pre_snap.rectangle_axes
        if fixed is not None or axes is not None:
            self.plane_code = 0
            if fixed is not None:
                axes = (fixed.basis_u_world, fixed.basis_v_world, fixed.normal_world)
            self.u_axis, self.v_axis, self.plane_normal = map(Vector, axes)
            self.initial_face_plane = (
                self.plane_normal.copy(),
                self.u_axis.copy(),
                self.v_axis.copy(),
            )
        else:
            view_dir = view3d_utils.region_2d_to_vector_3d(
                context.region, context.region_data, self.press_mouse
            ).normalized()
            if abs(view_dir.z) < 0.25:
                self._set_principal_plane(1 if abs(view_dir.x) > abs(view_dir.y) else 2)
            else:
                self._set_principal_plane(3)

        self.width_val = 0.0
        self.height_val = 0.0
        self.corners = []
        self.typed_buffer = ""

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

        if event.type in {'LEFT_CTRL', 'RIGHT_CTRL'}:
            if event.value == 'PRESS' and not getattr(event, 'is_repeat', False):
                self.from_center = not self.from_center
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}
        if event.type in {'LEFT_ALT', 'RIGHT_ALT'}:
            self.free_corner = event.value == 'PRESS'
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}
        if event.type in {'MOUSEMOVE', 'LEFTMOUSE'}:
            self.free_corner = bool(event.alt)

        if event.type in {'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self.force_square = event.value == 'PRESS'
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        code = _axis_code_from_key_event(event)
        if code is not None and drawing_plane(self.obj):
            self.report({'INFO'}, "Plano fijo. Usa Shift W al terminar para cambiarlo")
            return {'RUNNING_MODAL'}
        if code is not None:
            if self.plane_code == code and self.initial_face_plane is not None:
                self.plane_code = 0
                self.plane_normal, self.u_axis, self.v_axis = (
                    self.initial_face_plane[0].copy(),
                    self.initial_face_plane[1].copy(),
                    self.initial_face_plane[2].copy(),
                )
            else:
                self._set_principal_plane(code)
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        rect_ch = rectangle_character(event, self.typed_buffer)
        if rect_ch is not None:
            self.typed_buffer += rect_ch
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
            if self.typed_buffer:
                return self._accept_rectangle(context)
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        # Soporta tanto Clic-Mover-Clic como Clic-Arrastrar-Soltar
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            drag_px = math.hypot(event.mouse_region_x - self.press_mouse[0], event.mouse_region_y - self.press_mouse[1])
            if drag_px >= 10.0:
                self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
                self._refresh(context, *self.last_mouse)
                return self._accept_rectangle(context)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            # Only the initial press can start a drag. Never confirm twice on release.
            self.press_mouse = self.last_mouse
            self._refresh(context, *self.last_mouse)
            return self._accept_rectangle(context)

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._cleanup(context)
            _remove_if_newly_created_empty(self)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._cleanup(context)

    def _cleanup(self, context):
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()


# =============================================================================
# 15. FASE A4: RECTÁNGULO ROTADO (3 PUNTOS), ARCOS CENTRO/PIE Y 3 PUNTOS, Y MANO ALZADA
# =============================================================================
class SKETCH_OT_draw_rotated_rectangle(bpy.types.Operator):
    """Rectángulo Rotado de 3 Puntos (Alt+Clic en Rectángulo): Base P1->P2 en cualquier ángulo + Ancho e Inclinación 3D"""

    bl_idname = "sketch_mode.draw_rotated_rectangle"
    bl_label = "Rectángulo Rotado (3 Puntos)"
    bl_options = {'REGISTER', 'UNDO'}

    def _invalid_input(self, context, message):
        OVERLAY_STATE.measure_error = message
        OVERLAY_STATE.current_pt = None
        if context.area:
            context.area.header_text_set(f"Rectángulo rotado · {message} · Retroceso para corregir")

    def _refresh(self, context, mx: float, my: float):
        OVERLAY_STATE.measure_error = ""
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.extra_3d_batches = []
        self.corners = []
        if self.step == 1:
            snap = solve_viewport_snap(context, mx, my, obj=self.obj, ctx_id=self.ctx_id, start_pt=self.p1, locked_axis=self.locked_axis)
            pt = update_overlay_from_snap(
                snap, start_pt=self.p1, axis_locked=(self.locked_axis != 0),
                typed_buffer=self.typed_buffer, typed_prompt="Largo Base (m)", locked_axis_code=self.locked_axis,
            )
            self.p2 = pt if pt is not None else self.p1.copy()
            if self.typed_buffer:
                length = drawing_length(self.typed_buffer)
                direction = self.p2-self.p1
                if not length or direction.length < 1e-6:
                    self._invalid_input(context, "Revisa la base" if not length else "Marca la dirección")
                    return
                self.p2 = self.p1+direction.normalized()*length
                OVERLAY_STATE.current_pt = self.p2
                OVERLAY_STATE.snap_kind,OVERLAY_STATE.label = "NONE",""
            OVERLAY_STATE.measurement = ("Base", f"{(self.p2 - self.p1).length:.4f} m")
            OVERLAY_STATE.extra_3d_batches = []
            if context.area is not None:
                context.area.header_text_set(
                    f"Rectángulo Rotado (Paso 1/2: Línea Base) | Largo: {(self.p2 - self.p1).length:.4f} m | "
                    f"[X/Y/Z]: Bloquear Eje Base | [Medida+Enter]"
                )
            return

        base_vec = self.p2 - self.p1
        base_len = base_vec.length
        if base_len <= 1e-6:
            return
        u_dir = base_vec / base_len

        snap = solve_viewport_snap(context, mx, my, obj=self.obj, ctx_id=self.ctx_id)
        plane = drawing_plane(self.obj)
        if plane and (not snap or not snap.valid):
            self.corners = []
            return
        if snap is not None and snap.valid and (plane or snap.snap_kind not in ("NONE", "AXIS")):
            pt3 = Vector(snap.world_pos)
            OVERLAY_STATE.hover_visible = True
            OVERLAY_STATE.current_pt = pt3
            OVERLAY_STATE.snap_kind = snap.snap_kind
            OVERLAY_STATE.label = snap.label
        else:
            ref_n = Vector((0.0, 0.0, 1.0)) if abs(u_dir.z) < 0.92 else Vector((0.0, 1.0, 0.0))
            plane_n = (ref_n - u_dir * ref_n.dot(u_dir)).normalized()
            if plane_n.length < 0.5:
                plane_n = Vector((0.0, 0.0, 1.0))
            pt3 = intersect_ray_plane(context, mx, my, self.p2, plane_n)
            OVERLAY_STATE.hover_visible = False
            if pt3 is None:
                return

        rel = pt3 - self.p1
        perp = rel - u_dir * rel.dot(u_dir)
        width = perp.length
        horiz_ref = Vector((0.,0.,1.)).cross(u_dir)
        if horiz_ref.length < 1e-4:
            horiz_ref = Vector((0.,1.,0.)).cross(u_dir)
        horiz_v = horiz_ref.normalized()
        up_n = u_dir.cross(horiz_v).normalized()
        if width <= 1e-6 and not self.typed_buffer:
            return
        v_dir = perp.normalized() if width > 1e-6 else horiz_v
        if plane:
            ortho = plane.normal_world.cross(u_dir).normalized()
            v_dir = -ortho if ortho.dot(perp)<0 else ortho
        if self.typed_buffer:
            raw = self.typed_buffer
            fields = raw.split(';' if ';' in raw else ',')
            width = drawing_length(fields[0])
            angle = parse_vcb_angle_or_slope_rad(fields[1]) if len(fields)==2 else None
            if not width or len(fields)>2 or (len(fields)==2 and angle is None):
                self._invalid_input(context, "Revisa ancho y ángulo")
                return
            if angle is not None:
                if plane:
                    self._invalid_input(context, "Plano fijo. Solo ancho")
                    return
                v_dir = horiz_v*math.cos(angle)+up_n*math.sin(angle)
            OVERLAY_STATE.current_pt = self.p2+v_dir*width
            OVERLAY_STATE.snap_kind,OVERLAY_STATE.label = "NONE",""
        self.v_dir = v_dir
        self.width_val = width
        tilt_rad = math.atan2(v_dir.dot(up_n),v_dir.dot(horiz_v))
        self.tilt_deg = math.degrees(tilt_rad)

        c0 = self.p1
        c1 = self.p2
        c2 = self.p2 + v_dir * width
        c3 = self.p1 + v_dir * width
        self.corners = [c0, c1, c2, c3]

        batches = [(loop_to_line_pairs(self.corners, closed=True), (0.98, 0.78, 0.18, 1.0), 2.7)]
        batches.extend(
            build_protractor_3d_batches(
                self.p1, u_dir, ref_u=horiz_v, radius=min(max(base_len * 0.35, 0.25), 4.0), plane_code=0, sweep_angle_rad=tilt_rad
            )
        )
        OVERLAY_STATE.typed_prompt = "Ancho" if plane else "Ancho[,Ángulo°]"
        OVERLAY_STATE.measurement = ("Ancho", f"{width:.4f} m" if plane else f"{width:.4f} m · {self.tilt_deg:.1f}°")
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.extra_3d_batches = batches

        if context.area is not None:
            context.area.header_text_set(
                f"Rectángulo Rotado (Paso 2/2: Ancho e Inclinación) | Base: {base_len:.4f} m × Ancho: {width:.4f} m | "
                f"Ángulo: {self.tilt_deg:.1f}° | [Ej: 2.5 o 2.5,45 + Enter]"
            )

    def _commit_corners(self, corners: list[Vector]) -> bool:
        if len(corners) != 4:
            return False
        self.ctx_id = ensure_sketch_context(self.obj)
        inv = get_effective_world_matrix(self.obj).inverted_safe()
        pts_loc = [[float((inv @ c).x), float((inv @ c).y), float((inv @ c).z)] for c in corners]
        KERNEL.add_polyline(self.ctx_id, pts_loc, True)
        sync_rust_to_blender_mesh(self.obj, self.ctx_id)
        return True

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}
        existing = peek_sketch_object(context)
        self._created_new_obj = existing is None
        pre_snap = solve_viewport_snap(
            context, event.mouse_region_x, event.mouse_region_y,
            obj=existing, ctx_id=ensure_sketch_context(existing) if existing is not None else 0,
        )
        if pre_snap is None or not pre_snap.valid:
            return {'CANCELLED'}

        self.p1 = Vector(pre_snap.world_pos)
        self.p2 = self.p1.copy()
        self.obj, self.ctx_id = get_or_create_sketch_object(context, origin_hint=self.p1)
        self.step = 1
        self.locked_axis = 0
        self.v_dir = Vector((0.0, 1.0, 0.0))
        self.width_val = 0.0
        self.tilt_deg = 0.0
        self.corners = []
        self.typed_buffer = ""
        self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))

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

        if self.step == 1:
            ax = _axis_code_from_key_event(event, allow_plane_lock=True)
            if drawing_plane(self.obj):
                ax = {-1: 2, -2: 1, -3: 0, 3: 0}.get(ax, ax)
            if ax is not None:
                self.locked_axis = 0 if self.locked_axis == ax else ax
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}

        ch = (vcb_length_char_from_event(event,self.typed_buffer,False) if self.step==1
              else rectangle_character(event,self.typed_buffer))
        if event.value=='PRESS' and self.step==2 and any(x in self.typed_buffer for x in ',;'):
            if event.type in {'MINUS','NUMPAD_MINUS'}:
                ch = '-'
            elif getattr(event,"unicode","")=="°":
                ch = "°"
        if ch is not None:
            self.typed_buffer += ch
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'BACK_SPACE':
            if self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                self._refresh(context,*self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type=='MOUSEMOVE' or (event.type=='LEFTMOUSE' and event.value=='PRESS'):
            self.last_mouse = (float(event.mouse_region_x),float(event.mouse_region_y))
            self._refresh(context,*self.last_mouse)
        if event.type in {'LEFTMOUSE','RET','NUMPAD_ENTER'} and event.value=='PRESS':
            if OVERLAY_STATE.measure_error:
                return {'RUNNING_MODAL'}
            if self.step == 1:
                if (self.p2 - self.p1).length > 1e-5:
                    self.step = 2
                    self.typed_buffer = ""
                    self._refresh(context, *self.last_mouse)
            else:
                if len(self.corners) == 4 and self._commit_corners(self.corners):
                    self._cleanup(context)
                    return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._cleanup(context)
            _remove_if_newly_created_empty(self, context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._cleanup(context)
        _remove_if_newly_created_empty(self, context)

    def _cleanup(self, context):
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()


class SKETCH_OT_draw_freehand(bpy.types.Operator):
    """Trazo a Mano Alzada coplanar con simplificación Ramer-Douglas-Peucker (Alt+Arrastrar en Línea)"""

    bl_idname = "sketch_mode.draw_freehand"
    bl_label = "Mano Alzada (Freehand)"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}
        existing = peek_sketch_object(context)
        self._created_new_obj = existing is None
        picked, _, _ = pick_viewport_face(context, event.mouse_region_x, event.mouse_region_y, obj=existing, allow_closed_reference=True)
        pre_snap = solve_viewport_snap(
            context, event.mouse_region_x, event.mouse_region_y,
            obj=existing, ctx_id=ensure_sketch_context(existing) if existing is not None else 0,
        )
        if pre_snap is None or not pre_snap.valid:
            return {'CANCELLED'}

        start_w = Vector(pre_snap.world_pos)
        self.obj, self.ctx_id = get_or_create_sketch_object(context, origin_hint=start_w)
        self.plane_normal = Vector(picked.normal_world).normalized() if picked is not None else Vector((0.0, 0.0, 1.0))
        self.raw_pts = [start_w]
        self.close_snap = False

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS:
            return {'PASS_THROUGH'}

        if event.type == 'MOUSEMOVE':
            mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
            pt = intersect_ray_plane(context, mx, my, self.raw_pts[0], self.plane_normal)
            if pt is not None and (pt - self.raw_pts[-1]).length >= 0.025:
                self.raw_pts.append(pt)
                self.close_snap = len(self.raw_pts) >= 6 and (pt - self.raw_pts[0]).length <= 0.12
                OVERLAY_STATE.extra_3d_batches = [
                    (loop_to_line_pairs(self.raw_pts, closed=self.close_snap), (0.18, 0.95, 0.62, 1.0), 2.7)
                ]
                if context.area is not None:
                    c_txt = " [Cerrar Cara]" if self.close_snap else ""
                    context.area.header_text_set(
                        f"Mano Alzada (Freehand) | Muestras: {len(self.raw_pts)}{c_txt} | [Soltar Clic]: Confirmar | [Esc]: Cancelar"
                    )
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            if len(self.raw_pts) >= 2:
                inv = get_effective_world_matrix(self.obj).inverted_safe()
                loc_in = [[float((inv @ p).x), float((inv @ p).y), float((inv @ p).z)] for p in self.raw_pts]
                simp = KERNEL.simplify_freehand(loc_in, 0.018)
                if len(simp) >= 2:
                    KERNEL.add_polyline(self.ctx_id, simp, bool(self.close_snap and len(simp) >= 3))
                    sync_rust_to_blender_mesh(self.obj, self.ctx_id)
                    self._cleanup(context)
                    return {'FINISHED'}
            self._cleanup(context)
            _remove_if_newly_created_empty(self, context)
            return {'CANCELLED'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._cleanup(context)
            _remove_if_newly_created_empty(self, context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._cleanup(context)
        _remove_if_newly_created_empty(self, context)

    def _cleanup(self, context):
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()
