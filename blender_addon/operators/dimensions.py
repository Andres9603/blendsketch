"""Creación y limpieza de cotas arquitectónicas."""
import bpy
from mathutils import Vector

from ..hierarchy import (
    KERNEL,
    ensure_sketch_context,
    get_editing_context_object,
    get_effective_world_matrix,
    get_or_create_sketch_object,
    get_working_axes_world,
    is_sketch_object,
    sync_rust_to_blender_mesh,
)
from ..viewport_overlay import OVERLAY_STATE, set_overlay_cursor
from .input import NAVIGATION_EVENTS, parse_vcb_length_meters, vcb_length_char_from_event
from .snap import intersect_ray_plane, solve_viewport_snap, update_overlay_from_snap


class SKETCH_OT_clear_dimensions(bpy.types.Operator):
    """Elimina todas las Cotas 3D (`Dimensions`) del Grupo actual o de la escena"""

    bl_idname = "sketch_mode.clear_dimensions"
    bl_label = "Borrar Cotas 3D"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        removed = 0
        targets = [edit_obj] if edit_obj is not None else [o for o in bpy.data.objects if is_sketch_object(o)]
        for obj in targets:
            if obj is None:
                continue
            cid = ensure_sketch_context(obj)
            n = KERNEL.clear_dimensions(int(cid))
            for key in ("sketch_dimension_styles", "sketch_dimension_selected"):
                if key in obj.data:
                    del obj.data[key]
            if n > 0:
                removed += int(n)
                sync_rust_to_blender_mesh(obj, cid)
        if context.area is not None:
            context.area.tag_redraw()
        self.report({'INFO'}, f"{removed} cota(s) 3D eliminada(s)")
        return {'FINISHED'}


class SKETCH_OT_add_dimension(bpy.types.Operator):
    """Cotas Arquitectónicas 3D (`Dimensions` — Alt+Shift+D): 3 clics (Punto 1 -> Punto 2 -> Separación de Cota o medida VCB + Enter)"""

    bl_idname = "sketch_mode.add_dimension"
    bl_label = "Acotar Distancia 3D (Dimension)"
    bl_options = {'REGISTER', 'UNDO'}

    p1: bpy.props.FloatVectorProperty(size=3, default=(0.0, 0.0, 0.0))
    p2: bpy.props.FloatVectorProperty(size=3, default=(1.0, 0.0, 0.0))
    offset_vec: bpy.props.FloatVectorProperty(size=3, default=(0.0, 0.4, 0.0))

    def execute(self, context):
        grp, cid = get_or_create_sketch_object(context, origin_hint=Vector(self.p1))
        inv_m = get_effective_world_matrix(grp).inverted_safe()
        p1_l = inv_m @ Vector(self.p1)
        p2_l = inv_m @ Vector(self.p2)
        off_l = inv_m.to_3x3() @ Vector(self.offset_vec)
        KERNEL.add_dimension(
            int(cid),
            [float(p1_l.x), float(p1_l.y), float(p1_l.z)],
            [float(p2_l.x), float(p2_l.y), float(p2_l.z)],
            [float(off_l.x), float(off_l.y), float(off_l.z)],
        )
        sync_rust_to_blender_mesh(grp, cid)
        if context.area is not None:
            context.area.tag_redraw()
        return {'FINISHED'}

    def _refresh(self, context, mx: float, my: float):
        set_overlay_cursor(context, mx, my, tool_key="DIMENSION", badge="")
        snap = solve_viewport_snap(context, mx, my, start_pt=self.pt1_w if self.step == 1 else None)
        cur_w = Vector(snap.world_pos) if (snap is not None and snap.valid) else Vector((0.0, 0.0, 0.0))

        if self.step == 0:
            self.pt1_w = cur_w
            if snap is not None and snap.valid:
                update_overlay_from_snap(snap, start_pt=None, axis_locked=False, typed_buffer="")
            OVERLAY_STATE.extra_3d_batches = []
            if context.area is not None:
                context.area.header_text_set("Dimensions (Paso 1/3): Haz clic en el 1er punto de la Cota")
            return

        if self.step == 1:
            self.pt2_w = cur_w
            if snap is not None and snap.valid:
                update_overlay_from_snap(snap, start_pt=self.pt1_w, axis_locked=False, typed_buffer="")
            span = (self.pt2_w - self.pt1_w).length
            OVERLAY_STATE.extra_3d_batches = [([self.pt1_w, self.pt2_w], (1.0, 0.88, 0.24, 0.95), 2.4)]
            if context.area is not None:
                context.area.header_text_set(
                    f"Dimensions (Paso 2/3): Haz clic en el 2do punto | Medida: {span:.4f} m"
                )
            return

        # Paso 2: separar perpendicularmente la línea de cota respecto a `pt1_w .. pt2_w`
        seg = self.pt2_w - self.pt1_w
        seg_len = seg.length
        seg_u = seg / max(seg_len, 1e-6)
        mid = (self.pt1_w + self.pt2_w) * 0.5

        if context.region is not None and context.region_data is not None:
            view_fwd = (context.region_data.view_matrix.inverted_safe().to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
            plane_pt = intersect_ray_plane(context, mx, my, mid, view_fwd)
            cand_pt = plane_pt if plane_pt is not None else cur_w
        else:
            cand_pt = cur_w

        raw_off = cand_pt - self.pt1_w
        perp_off = raw_off - seg_u * raw_off.dot(seg_u)
        if perp_off.length <= 1e-5:
            _ow, _xw, yw, zw, _ = get_working_axes_world(context)
            fallback = zw if abs(seg_u.dot(zw)) < 0.9 else yw
            perp_off = (fallback - seg_u * fallback.dot(seg_u)).normalized() * 0.35
        self.cur_offset_w = perp_off

        d1 = self.pt1_w + perp_off
        d2 = self.pt2_w + perp_off
        off_u = perp_off.normalized()
        tick = (seg_u + off_u).normalized() * min(0.11, max(seg_len * 0.035, 0.045))
        prev_lines = [
            self.pt1_w, d1 + off_u * 0.06,
            self.pt2_w, d2 + off_u * 0.06,
            d1, d2,
            d1 - tick, d1 + tick,
            d2 - tick, d2 + tick,
        ]
        OVERLAY_STATE.hover_visible = True
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = (d1 + d2) * 0.5
        OVERLAY_STATE.snap_kind = "MIDPOINT"
        OVERLAY_STATE.label = f"{seg_len:.3f} m"
        OVERLAY_STATE.typed_prompt = "Separación Cota"
        OVERLAY_STATE.measurement = ("Separación", f"{perp_off.length:.4f} m")
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.extra_3d_batches = [(prev_lines, (1.0, 0.88, 0.24, 0.98), 2.2)]
        if context.area is not None:
            context.area.header_text_set(
                f"Dimensions (Paso 3/3): Cota = {seg_len:.3f} m | Desfase: {perp_off.length:.3f} m | [Clic o Desfase+Enter]: Fijar Cota"
            )

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)
        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        self.step = 0
        self.pt1_w = Vector((0.0, 0.0, 0.0))
        self.pt2_w = Vector((1.0, 0.0, 0.0))
        self.cur_offset_w = Vector((0.0, 0.4, 0.0))
        self.typed_buffer = ""
        self.last_mouse = (mx, my)

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        self._refresh(context, mx, my)
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.step = 1
            self._refresh(context, mx, my)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            OVERLAY_STATE.track_measurement(context, event)
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS:
            return {'PASS_THROUGH'}

        if self.step == 2:
            ch = vcb_length_char_from_event(event, self.typed_buffer, allow_negative=True)
            if ch is not None:
                self.typed_buffer += ch
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            if event.value == 'PRESS' and event.type == 'BACK_SPACE' and self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            if event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'} and self.typed_buffer:
                val = parse_vcb_length_meters(self.typed_buffer)
                if val is not None and self.cur_offset_w.length > 1e-6:
                    self.p1 = tuple(self.pt1_w)
                    self.p2 = tuple(self.pt2_w)
                    self.offset_vec = tuple(self.cur_offset_w.normalized() * val)
                    res = self.execute(context)
                    self._cleanup(context)
                    return res
                self.typed_buffer = ""
                OVERLAY_STATE.typed_buffer = ""
                return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh(context, *self.last_mouse)
            if self.step == 0:
                self.step = 1
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            if self.step == 1:
                if (self.pt2_w - self.pt1_w).length <= 1e-5:
                    return {'RUNNING_MODAL'}
                self.step = 2
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            self.p1 = tuple(self.pt1_w)
            self.p2 = tuple(self.pt2_w)
            self.offset_vec = tuple(self.cur_offset_w)
            res = self.execute(context)
            self._cleanup(context)
            return res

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
