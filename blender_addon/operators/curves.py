"""Círculos, polígonos y arcos."""
import math
import bpy
from bpy_extras import view3d_utils
from mathutils import Vector

from ..curve_history import apply_curve, commit_curve, replay
from ..workplane import current as drawing_plane
from ..hierarchy import (
    KERNEL,
    ensure_sketch_context,
    get_or_create_sketch_object,
    get_working_axes_world,
    peek_sketch_object,
)
from ..viewport_overlay import (
    AXIS_COLORS,
    OVERLAY_STATE,
    build_dashed_3d_segments,
    build_protractor_3d_batches,
    loop_to_line_pairs,
)
from .input import (
    DIGIT_KEY_MAP,
    NAVIGATION_EVENTS,
    _axis_code_from_key_event,
    drawing_length,
    parse_vcb_length_meters,
    vcb_length_char_from_event,
)
from .snap import (
    _remove_if_newly_created_empty,
    intersect_ray_plane,
    drawing_face as pick_viewport_face,
    solve_drawing_snap as solve_viewport_snap,
    update_overlay_from_snap,
)


def arc_measure(buf, angle=False):
    """Return (value, segments, error). A segment command never commits an arc."""
    if not buf:
        return None, None, ""
    if buf.endswith('s'):
        n = int(buf[:-1]) if len(buf) <= 4 and buf[:-1].isdigit() else 0
        return (None,n,"") if 3 <= n <= 128 else (None,None,"Usa de 3 a 128 segmentos")
    if angle:
        try:
            degrees = float(buf.removesuffix("°"))
        except ValueError:
            degrees = 0.
        if 1e-4 < abs(math.radians(degrees)) <= math.tau:
            return math.radians(degrees), None, ""
        return None, None, "Revisa el barrido (±360°)"
    length = drawing_length(buf)
    return length, None, "" if length else "Revisa la medida"


def arc_input_preview(op, angle=False):
    value, segments, error = arc_measure(op.typed_buffer, angle)
    OVERLAY_STATE.typed_buffer = op.typed_buffer
    OVERLAY_STATE.measure_error = error
    OVERLAY_STATE.extra_3d_batches = []
    OVERLAY_STATE.extra_2d_markers = []
    OVERLAY_STATE.current_pt = None
    OVERLAY_STATE.hover_visible = False
    return value, segments


def arc_segment_command(op, context, refresh):
    _, n, error = arc_measure(op.typed_buffer)
    if op.typed_buffer.endswith('s') and not error:
        context.scene.sketch_snaps.arc_segments = n
        op.typed_buffer = ""
        refresh(context, *op.last_mouse)
        return True
    return False



# =============================================================================
# 5. SKETCH TWO-POINT ARC (Cuerda + Flecha/Bulge + Inferencia de Semicírculo)
# =============================================================================
class SKETCH_OT_draw_arc(bpy.types.Operator):
    """Dibuja un arco de 2 puntos + curvatura con inferencia automática de Semicírculo"""

    bl_idname = "sketch_mode.draw_arc"
    bl_label = "2-Point Arc"
    bl_options = {'REGISTER', 'UNDO'}

    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    radius: bpy.props.FloatProperty(name="Radio", unit='LENGTH', precision=6, options={'SKIP_SAVE'})
    segments: bpy.props.IntProperty(name="Segmentos", default=12, min=3, max=128, options={'SKIP_SAVE'})

    def execute(self, context):
        return replay(self, context, apply_curve)

    def _refresh_step1_chord(self, context, mx: float, my: float):
        eff_ax = self.chord_locked_axis if self.chord_locked_axis != 0 else self.shift_locked_axis
        res = solve_viewport_snap(
            context, mx, my,
            obj=self.obj, ctx_id=self.ctx_id,
            start_pt=self.p1,
            locked_axis=eff_ax,
        )
        self.last_snap = res
        OVERLAY_STATE.extra_3d_batches = []
        pt = update_overlay_from_snap(
            res, start_pt=self.p1,
            axis_locked=(eff_ax != 0),
            typed_buffer=self.typed_buffer, typed_prompt="Cuerda (m)",
        )
        length, _ = arc_input_preview(self)
        if pt is None or (pt-self.p1).length < 1e-6:
            self.p2 = self.p1.copy()
            if length:
                OVERLAY_STATE.measure_error = "Marca la dirección"
            return
        self.p2 = self.p1 + (pt-self.p1).normalized()*length if length else pt
        if length:
            OVERLAY_STATE.snap_kind, OVERLAY_STATE.label = "NONE", ""
        if not OVERLAY_STATE.measure_error:
            OVERLAY_STATE.current_pt = self.p2
            OVERLAY_STATE.hover_visible = True
        if context.area is not None:
            c_len = (self.p2 - self.p1).length
            OVERLAY_STATE.measurement = ("Cuerda", f"{c_len:.4f} m")
            axis_names = {0: "Libre", 1: "X (Rojo)", 2: "Y (Verde)", 3: "Z (Azul)"}
            context.area.header_text_set(
                f"Arco (Paso 1/2: Cuerda) | Longitud: {c_len:.4f} m | Eje: {axis_names.get(eff_ax, 'Libre')} | "
                f"[X/Y/Z o Flechas]: Eje | Clic o [Medida+Enter]"
            )

    def _refresh_step2_bulge(self, context, mx: float, my: float):
        length, count = arc_input_preview(self)
        self.arc_world_pts = []
        if OVERLAY_STATE.measure_error:
            return
        cursor_pt = intersect_ray_plane(context, mx, my, self.p1, self.plane_normal)
        if cursor_pt is None:
            OVERLAY_STATE.measure_error = "Revisa el plano"
            return
        self.cursor_plane_pt = cursor_pt
        segs = count or int(context.scene.sketch_snaps.arc_segments)
        if length:
            mid = (self.p1+self.p2)*.5
            normal = self.plane_normal.cross(self.p2-self.p1).normalized()
            exact = mid + normal * math.copysign(length, (cursor_pt-mid).dot(normal))
            # Numeric input bypasses the automatic semicircle snap.
            exact_arc = KERNEL.preview_three_point_arc(list(self.p1), list(exact), list(self.p2), segs)
            if not exact_arc:
                OVERLAY_STATE.measure_error = "Revisa la flecha"
                return
            pts, origin, radius = exact_arc
            res = pts, False, radius, origin
        else:
            res = KERNEL.preview_arc(list(self.p1),list(self.p2),list(cursor_pt),list(self.plane_normal),segs)
        if res is None:
            return


        arc_raw, is_semi, radius, center_opt = res
        self.arc_radius, self.arc_center_raw = radius, center_opt
        self.arc_world_pts = [Vector(p) for p in arc_raw]
        self.arc_center_world = Vector(center_opt) if center_opt is not None else None
        mid = (self.p1 + self.p2) * 0.5
        normal = self.plane_normal.cross(self.p2-self.p1).normalized()
        height = length if length else ((self.p2-self.p1).length*.5 if is_semi else abs((cursor_pt-mid).dot(normal)))
        apex = mid + normal * math.copysign(height,(cursor_pt-mid).dot(normal))
        bulge_len = height

        arc_col = (1.0, 0.85, 0.20, 1.0) if is_semi else (0.15, 0.90, 0.95, 1.0)
        batches = [
            (loop_to_line_pairs(self.arc_world_pts, closed=False), arc_col, 2.8),
            (build_dashed_3d_segments(self.p1, self.p2), (0.75, 0.75, 0.80, 0.55), 1.4),
            (build_dashed_3d_segments(mid, apex), (0.90, 0.90, 0.35, 0.75), 1.5),
        ]

        OVERLAY_STATE.hover_visible = True
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = apex
        OVERLAY_STATE.snap_kind = "ORIGIN" if is_semi else "MIDPOINT"
        OVERLAY_STATE.label = "Semicírculo" if is_semi else ""
        OVERLAY_STATE.typed_prompt = "Flecha / Segmentos(Ns)"
        OVERLAY_STATE.measurement = ("Flecha", f"{bulge_len:.4f} m · {segs} seg.")
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.extra_3d_batches = batches

        if context.area is not None:
            semi_txt = " [Semicírculo 180°]" if is_semi else ""
            context.area.header_text_set(
                f"Arco (Paso 2/2: Curvatura) | Flecha: {bulge_len:.4f} m | Radio: {radius:.4f} m | "
                f"Segs: {segs}{semi_txt} | [X/Y/Z]: Plano | [Ej: 0.8 o 24s + Enter]"
            )

    def _commit_arc(self, context) -> bool:
        if len(self.arc_world_pts) < 2:
            return False
        if self.arc_center_world is None:
            return commit_curve(self, context, kind="line", start=list(self.p1), end=list(self.p2))
        self.radius = self.arc_radius
        self.segments = len(self.arc_world_pts) - 1
        return commit_curve(self, context, kind="chord", start=list(self.p1), end=list(self.p2),
                            via=list(self.arc_world_pts[len(self.arc_world_pts)//2]),
                            center=self.arc_center_raw)

    def draw(self, context):
        if self.radius > 0.:
            self.layout.prop(self, "radius")
            self.layout.prop(self, "segments")
        else:
            self.layout.label(text="Cuerda recta")

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}
        existing = peek_sketch_object(context)
        self._created_new_obj = existing is None

        picked, _, _ = pick_viewport_face(
            context, event.mouse_region_x, event.mouse_region_y, obj=existing, allow_closed_reference=True
        )
        pre_snap = solve_viewport_snap(
            context, event.mouse_region_x, event.mouse_region_y,
            obj=existing,
            ctx_id=ensure_sketch_context(existing) if existing is not None else 0,
        )
        if pre_snap is None or not pre_snap.valid:
            return {'CANCELLED'}

        self.p1 = Vector(pre_snap.world_pos)
        self.obj, self.ctx_id = get_or_create_sketch_object(context, origin_hint=self.p1)
        self.p2 = self.p1.copy()
        self.plane_normal = (
            Vector(picked.normal_world).normalized()
            if picked is not None
            else Vector((0.0, 0.0, 1.0))
        )
        self.step = 1
        self.chord_locked_axis = 0
        self.shift_locked_axis = 0
        self.last_snap = pre_snap
        self.arc_world_pts = []
        self.arc_center_world = None
        self.cursor_plane_pt = self.p1.copy()
        self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        self.typed_buffer = ""

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        self._refresh_step1_chord(context, *self.last_mouse)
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

        if event.type in {'LEFT_SHIFT', 'RIGHT_SHIFT'} and self.step == 1:
            if event.value == 'PRESS' and self.chord_locked_axis == 0:
                if self.last_snap is not None and self.last_snap.axis in (1, 2, 3):
                    self.shift_locked_axis = self.last_snap.axis
            elif event.value == 'RELEASE':
                self.shift_locked_axis = 0
            self._refresh_step1_chord(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        ax_code = _axis_code_from_key_event(event)
        if ax_code is not None and drawing_plane(self.obj):
            if self.step == 2:
                return {'RUNNING_MODAL'}
            if ax_code == 3:
                ax_code = 0
        if ax_code is not None:
            if self.step == 1:
                self.chord_locked_axis = 0 if self.chord_locked_axis == ax_code else ax_code
                self._refresh_step1_chord(context, *self.last_mouse)
            else:
                cand_n = (
                    Vector((1.0, 0.0, 0.0))
                    if ax_code == 1
                    else (Vector((0.0, 1.0, 0.0)) if ax_code == 2 else Vector((0.0, 0.0, 1.0)))
                )
                chord_dir = (self.p2 - self.p1).normalized()
                if abs(chord_dir.dot(cand_n)) < 0.98:
                    self.plane_normal = cand_n
                    self._refresh_step2_bulge(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'S' and self.typed_buffer and self.typed_buffer.isdigit():
            self.typed_buffer += 's'
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            if self.step == 1:
                self._refresh_step1_chord(context, *self.last_mouse)
            else:
                self._refresh_step2_bulge(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        arc_ch = vcb_length_char_from_event(event, self.typed_buffer, allow_negative=False)
        if arc_ch is not None:
            self.typed_buffer += arc_ch
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            if self.step == 1:
                self._refresh_step1_chord(context, *self.last_mouse)
            else:
                self._refresh_step2_bulge(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        refresh = self._refresh_step1_chord if self.step == 1 else self._refresh_step2_bulge
        if event.type == 'BACK_SPACE' and event.value == 'PRESS':
            self.typed_buffer = self.typed_buffer[:-1]
            refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}
        if event.type == 'MOUSEMOVE' or (event.type == 'LEFTMOUSE' and event.value == 'PRESS'):
            self.last_mouse = (float(event.mouse_region_x),float(event.mouse_region_y))
            refresh(context,*self.last_mouse)
        if event.value == 'PRESS' and event.type in {'LEFTMOUSE','RET','NUMPAD_ENTER'}:
            if arc_segment_command(self,context,refresh) or OVERLAY_STATE.measure_error:
                return {'RUNNING_MODAL'}
            if self.step == 1:
                if (self.p2-self.p1).length > 1e-5:
                    self._enter_step2(context)
            elif self._commit_arc(context):
                self._cleanup(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._cleanup(context)
            _remove_if_newly_created_empty(self)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def _enter_step2(self, context):
        # Si la cuerda es vertical, asegurar una normal de plano perpendicular válida
        chord_dir = (self.p2 - self.p1).normalized()
        if abs(chord_dir.dot(self.plane_normal)) > 0.98:
            self.plane_normal = Vector((0.0, 1.0, 0.0)) if abs(chord_dir.y) < 0.9 else Vector((1.0, 0.0, 0.0))
        self.step = 2
        self.typed_buffer = ""
        self._refresh_step2_bulge(context, *self.last_mouse)

    def cancel(self, context):
        self._cleanup(context)

    def _cleanup(self, context):
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()


# =============================================================================
# 8. SKETCH CIRCLE & POLYGON (Centro + Radio, X/Y/Z, Ns / Np, Centro en Imán y Cilindros SOFT)
# =============================================================================
class SKETCH_OT_draw_circle(bpy.types.Operator):
    """Dibuja Círculos (cilindros suaves al extruir) o Polígonos regulares (aristas duras, tecla P o Np)"""

    bl_idname = "sketch_mode.draw_circle"
    bl_label = "Circle"
    two_point: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})
    start_polygon: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})
    bl_options = {'REGISTER', 'UNDO'}

    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    radius: bpy.props.FloatProperty(name="Radio", unit='LENGTH', precision=6, options={'SKIP_SAVE'})
    segments: bpy.props.IntProperty(name="Segmentos", default=12, min=3, max=256, options={'SKIP_SAVE'})

    diameter: bpy.props.FloatProperty(name="Diámetro", unit='LENGTH', precision=6, options={'SKIP_SAVE'})

    def draw(self, context):
        self.layout.prop(self, "diameter" if self.two_point else "radius")
        self.layout.prop(self, "segments")

    def execute(self, context):
        if self.two_point:
            self.radius = self.diameter * .5
        return replay(self, context, apply_curve)

    def _set_principal_plane(self, code: int):
        _ow, xw, yw, zw, _ = get_working_axes_world(bpy.context, getattr(self, "obj", None))
        self.plane_code = code
        if code == 1:
            self.plane_normal = xw
        elif code == 2:
            self.plane_normal = yw
        else:
            self.plane_normal = zw

    def _radius_direction(self):
        rel = self.last_target_pt - self.center_pt
        direction = rel - self.plane_normal * rel.dot(self.plane_normal)
        if direction.length <= 1e-6:
            ref = Vector((1, 0, 0)) if abs(self.plane_normal.x) < .9 else Vector((0, 1, 0))
            direction = self.plane_normal.cross(ref)
        return direction.normalized()

    def _refresh(self, context, mx: float, my: float):
        snap = solve_viewport_snap(context, mx, my, obj=self.obj, ctx_id=self.ctx_id)
        target = None
        snap_kind = "NONE"
        label = ""

        if snap is not None and snap.valid and snap.snap_kind not in ("NONE", "ON_FACE", "AXIS"):
            raw = Vector(snap.world_pos)
            target = raw - self.plane_normal * (raw - self.center_pt).dot(self.plane_normal)
            snap_kind = snap.snap_kind
            label = snap.label
        else:
            target = intersect_ray_plane(context, mx, my, self.center_pt, self.plane_normal)

        if target is not None:
            self.last_target_pt = target
        raw = self.typed_buffer
        OVERLAY_STATE.typed_buffer = raw
        OVERLAY_STATE.measure_error = ""
        measure = "Diámetro" if self.two_point else "Radio"
        OVERLAY_STATE.measurement = (measure, "")
        OVERLAY_STATE.extra_3d_batches = []
        OVERLAY_STATE.hover_visible = False
        OVERLAY_STATE.current_pt = None
        self.circle_world_pts = []
        self.current_radius = 0.
        self.pending_segments = None
        segs = self.segments
        distance = None
        if raw.endswith(('s', 'p')) and raw[:-1].isdigit():
            if len(raw) > 5 or not 3 <= int(raw[:-1]) <= 256:
                OVERLAY_STATE.measure_error = "Usa de 3 a 256"
                return
            self.pending_segments = segs = int(raw[:-1])
        elif raw:
            distance = drawing_length(raw)
            if distance is None:
                OVERLAY_STATE.measure_error = "Revisa el diámetro" if self.two_point else "Revisa el radio"
                return
            target = self.center_pt + self._radius_direction() * distance
            snap_kind, label = "NONE", ""
        if target is None:
            return
        # Keep the first click immutable across plane changes, numeric input and F9.
        center = self.center_pt.lerp(target, .5) if self.two_point else self.center_pt
        res = KERNEL.preview_circle(
            list(center),
            [float(target.x), float(target.y), float(target.z)],
            [float(self.plane_normal.x), float(self.plane_normal.y), float(self.plane_normal.z)],
            int(segs),
        )
        if res is None:
            return

        pts_raw, radius = res
        self.circle_world_pts = [Vector(p) for p in pts_raw]
        self.current_radius = float(radius) if distance is None else distance / (2 if self.two_point else 1)
        size = self.current_radius * (2 if self.two_point else 1)

        col = AXIS_COLORS.get(self.plane_code, (0.45, 0.52, 1.0, 1.0))
        batches = [
            (loop_to_line_pairs(self.circle_world_pts, closed=True), col, 2.7),
            (build_dashed_3d_segments(self.center_pt, self.circle_world_pts[0]), (0.95, 0.90, 0.35, 0.85), 1.5),
        ]

        OVERLAY_STATE.hover_visible = True
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = self.circle_world_pts[0]
        OVERLAY_STATE.snap_kind = snap_kind
        OVERLAY_STATE.label = label
        OVERLAY_STATE.typed_prompt = measure + " / Ns / Np"
        OVERLAY_STATE.measurement = (measure, f"{size:.4f} m · {segs} lados")
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.extra_3d_batches = batches

        if context.area is not None:
            mode_str = "Polígono (Aristas Duras)" if self.polygon_mode else "Círculo (Suave)"
            r_txt = f"{self.typed_buffer}_" if self.typed_buffer else f"{size:.4f} m"
            if drawing_plane(self.obj):
                context.area.header_text_set(f"{mode_str} · Plano fijo    {measure} {r_txt}    Lados {segs}    P Círculo/Polígono")
                return
            context.area.header_text_set(
                f"{mode_str} | {measure}: {r_txt} | Lados: {segs} | "
                f"[X/Y/Z]: Plano | [P]: Círculo/Polígono | [Ej: 1.5 o 24s o 6p + Enter]"
            )

    def _accept_circle(self, context):
        if OVERLAY_STATE.measure_error:
            self.report({'WARNING'}, OVERLAY_STATE.measure_error)
            return {'RUNNING_MODAL'}
        if self.pending_segments is not None:
            self.segments = self.pending_segments
            self.polygon_mode = self.typed_buffer.endswith('p')
            settings = context.scene.sketch_snaps
            if self.polygon_mode:
                settings.polygon_sides = self.segments
            else:
                settings.circle_segments = self.segments
            self.typed_buffer = ""
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}
        if len(self.circle_world_pts) < 3:
            return {'RUNNING_MODAL'}
        self.radius = self.current_radius
        self.diameter = self.current_radius * 2
        if commit_curve(self, context, kind="circle", center=list(self.center_pt), two_point=self.two_point,
                        normal=list(self.plane_normal), direction=list(self._radius_direction()),
                        polygon=self.polygon_mode):
            self._cleanup(context)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}
        existing = peek_sketch_object(context)
        self._created_new_obj = existing is None

        picked, _, _ = pick_viewport_face(
            context, event.mouse_region_x, event.mouse_region_y, obj=existing, allow_closed_reference=True
        )
        pre_snap = solve_viewport_snap(
            context, event.mouse_region_x, event.mouse_region_y,
            obj=existing,
            ctx_id=ensure_sketch_context(existing) if existing is not None else 0,
        )
        if pre_snap is None or not pre_snap.valid:
            return {'CANCELLED'}

        self.center_pt = Vector(pre_snap.world_pos)
        self.obj, self.ctx_id = get_or_create_sketch_object(context, origin_hint=self.center_pt)
        plane = drawing_plane(existing)
        self.last_target_pt = self.center_pt + (plane.basis_u_world if plane else Vector((1.0, 0.0, 0.0)))
        self.press_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        self.last_mouse = self.press_mouse
        self.polygon_mode = self.start_polygon
        snaps = getattr(context.scene, "sketch_snaps", None)
        self.segments = int(getattr(snaps, "polygon_sides", 6) if self.start_polygon
                            else getattr(snaps, "circle_segments", 24))

        if picked is not None:
            self.plane_code = 0
            self.plane_normal = Vector(picked.normal_world).normalized()
        else:
            view_dir = view3d_utils.region_2d_to_vector_3d(context.region, context.region_data, self.press_mouse).normalized()
            if abs(view_dir.z) < 0.25:
                self._set_principal_plane(1 if abs(view_dir.x) > abs(view_dir.y) else 2)
            else:
                self._set_principal_plane(3)

        self.circle_world_pts = []
        self.current_radius = 0.0
        self.typed_buffer = ""

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        OVERLAY_STATE.measurement = ("Radio", "")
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

        ax_code = _axis_code_from_key_event(event)
        if ax_code is not None and drawing_plane(self.obj):
            self.report({'INFO'}, "Plano fijo. Usa Shift W al terminar para cambiarlo")
            return {'RUNNING_MODAL'}
        if ax_code is not None:
            self._set_principal_plane(ax_code)
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'P' and not self.typed_buffer:
            self.polygon_mode = not self.polygon_mode
            settings = context.scene.sketch_snaps
            self.segments = settings.polygon_sides if self.polygon_mode else settings.circle_segments
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'S', 'P'} and self.typed_buffer and self.typed_buffer.isdigit():
            self.typed_buffer += ('s' if event.type == 'S' else 'p')
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        circ_ch = vcb_length_char_from_event(event, self.typed_buffer, allow_negative=False)
        if circ_ch is not None:
            self.typed_buffer += circ_ch
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'BACK_SPACE':
            if self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'}:
            if self.typed_buffer:
                return self._accept_circle(context)
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            drag_px = math.hypot(event.mouse_region_x - self.press_mouse[0], event.mouse_region_y - self.press_mouse[1])
            if drag_px >= 10.0:
                self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
                self._refresh(context, *self.last_mouse)
                return self._accept_circle(context)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            # Only the initial press can start a drag. Never confirm twice on release.
            self.press_mouse = self.last_mouse
            self._refresh(context, *self.last_mouse)
            return self._accept_circle(context)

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


class SKETCH_OT_draw_arc_center(bpy.types.Operator):
    """Arco por Centro, Inicio y Ángulo / Sector Circular Pie (Alt+Clic en Arco; tecla P alterna Sector Pie)"""

    bl_idname = "sketch_mode.draw_arc_center"
    bl_label = "Arco por Centro / Sector (Pie)"
    bl_options = {'REGISTER', 'UNDO'}

    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    radius: bpy.props.FloatProperty(name="Radio", unit='LENGTH', precision=6, options={'SKIP_SAVE'})
    segments: bpy.props.IntProperty(name="Segmentos", default=12, min=3, max=256, options={'SKIP_SAVE'})

    def execute(self, context):
        return replay(self, context, apply_curve)

    sweep: bpy.props.FloatProperty(name="Barrido", subtype='ANGLE', min=-math.tau, max=math.tau, options={'SKIP_SAVE'})
    pie_close: bpy.props.BoolProperty(name="Cerrar Sector (Pie)", default=False)

    def _set_plane_code(self, code: int):
        self.plane_code = code
        self.plane_normal = (
            Vector((1.0, 0.0, 0.0)) if code == 1 else (Vector((0.0, 1.0, 0.0)) if code == 2 else Vector((0.0, 0.0, 1.0)))
        )

    def _refresh(self, context, mx: float, my: float):
        val, count = arc_input_preview(self, self.step == 2)
        segs = count or int(context.scene.sketch_snaps.arc_segments)
        if OVERLAY_STATE.measure_error:
            return
        if self.step == 1:
            snap = solve_viewport_snap(context, mx, my, obj=self.obj, ctx_id=self.ctx_id)
            if snap is not None and snap.valid and snap.snap_kind not in ("NONE", "ON_FACE", "AXIS"):
                raw = Vector(snap.world_pos)
                target = raw - self.plane_normal * (raw - self.center_pt).dot(self.plane_normal)
            else:
                target = intersect_ray_plane(context, mx, my, self.center_pt, self.plane_normal)
            if target is None or (target-self.center_pt).length <= 1e-5:
                if not val:
                    return
                target = self.start_pt
            direction = target-self.center_pt
            direction -= self.plane_normal * direction.dot(self.plane_normal)
            if direction.length <= 1e-6:
                OVERLAY_STATE.measure_error = "Marca la dirección"
                return
            self.start_pt = self.center_pt + direction.normalized()*val if val else target
            rad = (self.start_pt - self.center_pt).length
            batches = build_protractor_3d_batches(
                self.center_pt, self.plane_normal, ref_u=(self.start_pt - self.center_pt).normalized(),
                radius=rad, plane_code=self.plane_code,
            )
            batches.append(([self.center_pt, self.start_pt], (1.0, 0.86, 0.20, 1.0), 2.4))
            OVERLAY_STATE.hover_visible = True
            OVERLAY_STATE.current_pt = self.start_pt
            OVERLAY_STATE.typed_prompt = "Radio (m)"
            OVERLAY_STATE.measurement = ("Radio", f"{rad:.4f} m")
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            OVERLAY_STATE.extra_3d_batches = batches
            if context.area is not None:
                context.area.header_text_set(
                    f"Arco por Centro (Paso 1/2: Radio) | Radio: {rad:.4f} m | "
                    f"[X/Y/Z]: Plano | [P]: Sector Pie ({'SÍ' if self.pie_close else 'NO'}) | [Ej: 50cm + Enter]"
                )
            return

        target = intersect_ray_plane(context, mx, my, self.center_pt, self.plane_normal)
        if target is None:
            target = self.center_pt
        u = (self.start_pt - self.center_pt).normalized()
        v = self.plane_normal.cross(u).normalized()
        d = target - self.center_pt
        if d.length <= 1e-5 and val is None:
            self.sweep_rad = 0.
            return
        ang = math.atan2(d.dot(v), d.dot(u))
        # Imán suave cada 15° si está a menos de 1.8°
        snap_15 = round(math.degrees(ang) / 15.0) * 15.0
        if abs(math.degrees(ang) - snap_15) <= 1.8 and abs(snap_15) > 0.1:
            ang = math.radians(snap_15)
        self.sweep_rad = val if val is not None else ang

        rad = (self.start_pt - self.center_pt).length
        res = KERNEL.preview_center_arc(
            [float(self.center_pt.x), float(self.center_pt.y), float(self.center_pt.z)],
            [float(self.start_pt.x), float(self.start_pt.y), float(self.start_pt.z)],
            [float(self.plane_normal.x), float(self.plane_normal.y), float(self.plane_normal.z)],
            float(self.sweep_rad),
            segs,
            bool(self.pie_close),
        )
        batches = build_protractor_3d_batches(
            self.center_pt, self.plane_normal, ref_u=u, radius=rad, plane_code=self.plane_code, sweep_angle_rad=self.sweep_rad
        )
        if res is not None:
            pts_w = [Vector(p) for p in res[0]]
            batches.append((loop_to_line_pairs(pts_w, closed=bool(self.pie_close)), (0.16, 0.94, 0.98, 1.0), 3.0))
        OVERLAY_STATE.hover_visible = False
        OVERLAY_STATE.typed_prompt = "Ángulo (°) / Ns"
        OVERLAY_STATE.measurement = ("Ángulo", f"{math.degrees(self.sweep_rad):.2f}° · {segs} seg.")
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.extra_3d_batches = batches
        if context.area is not None:
            mode_n = "Sector Circular (Pie)" if self.pie_close else "Arco por Centro"
            context.area.header_text_set(
                f"{mode_n} | Ángulo: {math.degrees(self.sweep_rad):.1f}° | Radio: {rad:.4f} m | Segs: {segs} | "
                f"[P]: Alternar Sector Pie | [Ej: 90 o 24s + Enter]"
            )

    def _commit(self, context) -> bool:
        if abs(self.sweep_rad) <= 1e-4:
            return False
        delta = self.start_pt - self.center_pt
        self.radius = delta.length
        self.sweep = self.sweep_rad
        self.segments = int(context.scene.sketch_snaps.arc_segments)
        return commit_curve(self, context, kind="center", center=list(self.center_pt),
                            direction=list(delta.normalized()), normal=list(self.plane_normal))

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

        self.center_pt = Vector(pre_snap.world_pos)
        plane = drawing_plane(existing)
        self.start_pt = self.center_pt + (plane.basis_u_world if plane else Vector((1.0, 0.0, 0.0)))
        self.obj, self.ctx_id = get_or_create_sketch_object(context, origin_hint=self.center_pt)
        if picked is not None:
            self.plane_code = 0
            self.plane_normal = Vector(picked.normal_world).normalized()
        else:
            self._set_plane_code(3)
        self.step = 1
        self.sweep_rad = 0.0
        self.typed_buffer = ""
        self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        OVERLAY_STATE.measurement = ("Radio", "")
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

        if event.value == 'PRESS' and event.type == 'P' and not (event.ctrl or event.alt):
            self.pie_close = not self.pie_close
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if self.step == 1:
            ax = _axis_code_from_key_event(event)
            if ax is not None and drawing_plane(self.obj):
                return {'RUNNING_MODAL'}
            if ax is not None:
                self._set_plane_code(ax)
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}

        # The first step accepts CAD lengths. Sweep angles remain signed degrees.
        ch = None
        if event.value == 'PRESS' and event.type == 'S' and self.typed_buffer.isdigit():
            ch = 's'
        elif self.step == 1:
            ch = vcb_length_char_from_event(event, self.typed_buffer)
        elif event.value == 'PRESS':
            ch = '°' if getattr(event,'unicode','') == '°' else ('.' if event.type == 'COMMA' else DIGIT_KEY_MAP.get(event.type))
        if ch is not None:
            self.typed_buffer += ch
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            self._refresh(context,*self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'BACK_SPACE':
            if self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                self._refresh(context,*self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE' or (event.type == 'LEFTMOUSE' and event.value == 'PRESS'):
            self.last_mouse = (float(event.mouse_region_x),float(event.mouse_region_y))
            self._refresh(context,*self.last_mouse)
        if event.value == 'PRESS' and event.type in {'RET','NUMPAD_ENTER','LEFTMOUSE'}:
            val, _, error = arc_measure(self.typed_buffer, self.step == 2)
            if error:
                self.report({'WARNING'},error)
                return {'RUNNING_MODAL'}
            if arc_segment_command(self,context,self._refresh) or OVERLAY_STATE.measure_error:
                return {'RUNNING_MODAL'}
            if self.step == 1:
                direction = self.start_pt-self.center_pt
                if direction.length > 1e-6:
                    if val:
                        self.start_pt = self.center_pt + direction.normalized()*val
                    self.step = 2
                    self.typed_buffer = ""
                    self._refresh(context,*self.last_mouse)
            else:
                if val is not None:
                    self.sweep_rad = val
                if self._commit(context):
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


class SKETCH_OT_draw_arc_3pt(bpy.types.Operator):
    """Arco exacto pasando por 3 Puntos 3D (Inicio -> Punto Intermedio -> Fin; Shift+Alt+Clic en Arco)"""

    bl_idname = "sketch_mode.draw_arc_3pt"
    bl_label = "Arco de 3 Puntos"
    bl_options = {'REGISTER', 'UNDO'}

    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    radius: bpy.props.FloatProperty(name="Radio", unit='LENGTH', precision=6, options={'SKIP_SAVE'})
    segments: bpy.props.IntProperty(name="Segmentos", default=12, min=3, max=256, options={'SKIP_SAVE'})

    def execute(self, context):
        return replay(self, context, apply_curve)

    def _refresh(self, context, mx: float, my: float):
        val, count = arc_input_preview(self)
        self.result = None
        segs = count or int(context.scene.sketch_snaps.arc_segments)
        if OVERLAY_STATE.measure_error:
            return
        snap = solve_viewport_snap(
            context, mx, my, obj=self.obj, ctx_id=self.ctx_id,
            start_pt=self.p1 if self.step == 1 else self.p2,
        )
        pt = update_overlay_from_snap(snap, start_pt=self.p1 if self.step == 1 else self.p2)
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        if pt is None:
            return
        if self.step == 1:
            self.p2 = pt
            OVERLAY_STATE.extra_3d_batches = []
            if context.area is not None:
                context.area.header_text_set("Arco 3 Puntos (Paso 1/2: Punto de Paso Intermedio) | Haz clic en el 2º punto del arco")
            return

        self.p3 = pt
        res = KERNEL.preview_three_point_arc(
            [float(self.p1.x), float(self.p1.y), float(self.p1.z)],
            [float(self.p2.x), float(self.p2.y), float(self.p2.z)],
            [float(self.p3.x), float(self.p3.y), float(self.p3.z)],
            segs,
        )
        if val and res:
            try:
                pts, center = KERNEL.preview_radius_arc(list(self.p1),list(self.p3),list(self.p2),res[1],val,segs)
                res = (pts,center,val)
            except ValueError:
                OVERLAY_STATE.measure_error = "Radio menor que media cuerda"
                return
        self.result = res
        if not res:
            OVERLAY_STATE.measure_error = "Revisa los tres puntos"
        OVERLAY_STATE.measurement = ("Radio", f"{res[2]:.4f} m" if res else "")
        batches = []
        rad = 0.0
        if res is not None:
            pts_w = [Vector(p) for p in res[0]]
            center_w = Vector(res[1])
            rad = float(res[2])
            batches.append((loop_to_line_pairs(pts_w, closed=False), (0.16, 0.94, 0.98, 1.0), 2.9))
            batches.append((build_dashed_3d_segments(center_w, self.p1), (0.85, 0.85, 0.40, 0.7), 1.4))
            batches.append((build_dashed_3d_segments(center_w, self.p3), (0.85, 0.85, 0.40, 0.7), 1.4))
            OVERLAY_STATE.extra_2d_markers = [
                (self.p2, "CIRCLE", (1.0, 0.86, 0.20, 1.0), 5.5),
                (center_w, "CROSS", (1.0, 0.86, 0.20, 0.95), 6.0),
            ]
        OVERLAY_STATE.extra_3d_batches = batches
        if context.area is not None:
            context.area.header_text_set(
                f"Arco 3 Puntos (Paso 2/2: Punto Final) | Radio: {rad:.4f} m | Segs: {segs} | Haz clic para confirmar"
            )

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
        self.p3 = self.p1.copy()
        self.obj, self.ctx_id = get_or_create_sketch_object(context, origin_hint=self.p1)
        self.step = 1
        self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        self.typed_buffer = ""

        OVERLAY_STATE.clear()
        OVERLAY_STATE.track_measurement(context,event)
        OVERLAY_STATE.modal_active = True
        self._refresh(context, *self.last_mouse)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS or (event.alt and event.type == 'Z'):
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            OVERLAY_STATE.track_measurement(context,event)
        if self.step == 2:
            ch = ('s' if event.value == 'PRESS' and event.type == 'S' and self.typed_buffer.isdigit()
                  else vcb_length_char_from_event(event,self.typed_buffer,False))
            if ch or (event.type=='BACK_SPACE' and event.value=='PRESS'):
                self.typed_buffer = self.typed_buffer+ch if ch else self.typed_buffer[:-1]
                self._refresh(context,*self.last_mouse)
                return {'RUNNING_MODAL'}
        if event.type == 'MOUSEMOVE' or (event.type=='LEFTMOUSE' and event.value=='PRESS'):
            self.last_mouse = (float(event.mouse_region_x),float(event.mouse_region_y))
            self._refresh(context,*self.last_mouse)
        if event.type in {'LEFTMOUSE','RET','NUMPAD_ENTER'} and event.value=='PRESS':
            if arc_segment_command(self,context,self._refresh) or OVERLAY_STATE.measure_error:
                return {'RUNNING_MODAL'}
            if self.step == 1:
                if (self.p2-self.p1).length > 1e-5:
                    self.step = 2
                    self._refresh(context,*self.last_mouse)
            elif self.result:
                self.segments = int(context.scene.sketch_snaps.arc_segments)
                result = self.result
                self.radius = result[2]
                if commit_curve(self, context, kind="chord", start=list(self.p1), end=list(self.p3),
                                via=list(self.p2), center=result[1]):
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
