"""Planos de corte y creación de grupos a partir de secciones."""
import bpy
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from ..hierarchy import (
    KERNEL,
    compute_hierarchy_local_bounds,
    create_sketch_group_object,
    ensure_sketch_context,
    get_editing_context_object,
    get_effective_world_matrix,
    get_section_plane_world_ray,
    get_working_axes_world,
    is_descendant_of,
    is_sketch_group,
    is_sketch_object,
    is_sketch_section_plane,
    refresh_all_section_clipped_meshes,
    set_object_world_matrix,
    sync_rust_to_blender_mesh,
)
from ..viewport_overlay import OVERLAY_STATE, loop_to_line_pairs, set_overlay_cursor
from .input import NAVIGATION_EVENTS
from .snap import pick_viewport_face, solve_viewport_snap


# -----------------------------------------------------------------------------
# E2. SECTION PLANE (Planos de Corte Arquitectónicos en Vivo + Slice 2D en f64)
# -----------------------------------------------------------------------------
def _compute_section_preview_frame(context, mx: float, my: float, locked_axis: int = 0) -> tuple[Vector, Vector, float]:
    """Calcula `(centro_mundo, normal_corte_hacia_interior, semitamaño)` para posicionar un `Section Plane`."""
    edit_obj = get_editing_context_object(context)
    ow, xw, yw, zw, _ = get_working_axes_world(context, edit_obj)

    ref_bounds_obj = edit_obj if edit_obj is not None else context.active_object
    half_size = 2.2
    if is_sketch_group(ref_bounds_obj):
        bg = compute_hierarchy_local_bounds(ref_bounds_obj)
        if bg is not None:
            ext = bg[1] - bg[0]
            half_size = max(0.8, min(25.0, max(ext.x, ext.y, ext.z) * 0.72))

    snap = solve_viewport_snap(context, mx, my)
    picked, _, _ = pick_viewport_face(context, mx, my, allow_closed_reference=True)

    if locked_axis in (1, 2, 3):
        axis_n = (xw, yw, zw)[locked_axis - 1]
        # Apuntar hacia adentro (alejándose de la cámara) para cortar el frente hacia el interior del edificio
        if context.region is not None and context.region_data is not None:
            vd = view3d_utils.region_2d_to_vector_3d(context.region, context.region_data, (mx, my)).normalized()
            if axis_n.dot(vd) < 0.0:
                axis_n = -axis_n
        center = Vector(snap.world_pos) if (snap is not None and snap.valid) else ow
        return center, axis_n, half_size

    if picked is not None:
        fn = Vector(picked.normal_world).normalized()
        # `picked.normal_world` mira hacia la cámara -> `-fn` mira hacia el interior conservado detrás del muro!
        return Vector(picked.hit_world), -fn, half_size

    center = Vector(snap.world_pos) if (snap is not None and snap.valid) else ow
    # Por defecto en espacio vacío: corte de planta arquitectónica horizontal mirando hacia abajo (`-Z` conserva el piso inferior)
    return center, -zw, half_size


def build_section_hover_batches(context, mx: float, my: float, locked_axis: int = 0):
    set_overlay_cursor(context, mx, my, tool_key="SECTION", badge="")
    pw, nw, half_s = _compute_section_preview_frame(context, mx, my, locked_axis=locked_axis)
    ref = Vector((0.0, 0.0, 1.0)) if abs(nw.z) < 0.9 else Vector((1.0, 0.0, 0.0))
    ux = ref.cross(nw).normalized()
    vy = nw.cross(ux).normalized()
    c_pts = [
        pw - ux * half_s - vy * half_s,
        pw + ux * half_s - vy * half_s,
        pw + ux * half_s + vy * half_s,
        pw - ux * half_s + vy * half_s,
    ]
    lines = loop_to_line_pairs(c_pts, closed=True)
    arr_l = half_s * 0.28
    hd = arr_l * 0.36
    for cp in c_pts:
        tip = cp + nw * arr_l
        lines.extend([cp, tip, tip, tip - nw * hd + ux * (hd * 0.55), tip, tip - nw * hd - ux * (hd * 0.55)])
    return [(lines, (1.0, 0.54, 0.14, 0.96), 2.5)]


def create_section_plane_object(context, center_w: Vector, normal_kept_w: Vector, half_size: float = 2.2, parent_group=None):
    """Crea un objeto `SketchSectionPlane` activo orientado con su `+Z` hacia el semiespacio conservado `normal_kept_w`."""
    zw = normal_kept_w.normalized()
    if zw.length < 0.5:
        zw = Vector((0.0, 0.0, -1.0))
    ref = Vector((0.0, 0.0, 1.0)) if abs(zw.z) < 0.9 else Vector((1.0, 0.0, 0.0))
    xw = ref.cross(zw).normalized()
    yw = zw.cross(xw).normalized()

    sec_obj = bpy.data.objects.new("SketchSectionPlane", None)
    sec_obj.empty_display_type = 'PLAIN_AXES'
    sec_obj.empty_display_size = 0.02
    sec_obj["is_sketch_section_plane"] = True
    sec_obj["section_active"] = True
    sec_obj["section_reversed"] = False
    sec_obj["section_size"] = float(max(0.6, half_size))

    if parent_group is not None and parent_group.users_collection:
        for col in parent_group.users_collection:
            col.objects.link(sec_obj)
    else:
        context.collection.objects.link(sec_obj)

    # Desactivar otros planos previos del mismo ámbito para evitar cortes cruzados accidentales (como en SketchUp)
    for other in bpy.data.objects:
        if other != sec_obj and is_sketch_section_plane(other) and other.parent == parent_group:
            other["section_active"] = False

    mat_w = Matrix((
        (xw.x, yw.x, zw.x, center_w.x),
        (xw.y, yw.y, zw.y, center_w.y),
        (xw.z, yw.z, zw.z, center_w.z),
        (0.0, 0.0, 0.0, 1.0),
    ))
    if parent_group is not None:
        sec_obj.parent = parent_group
        sec_obj.matrix_parent_inverse = Matrix.Identity(4)
    set_object_world_matrix(sec_obj, mat_w)
    refresh_all_section_clipped_meshes()
    return sec_obj


class SKETCH_OT_place_section_plane(bpy.types.Operator):
    """Coloca un Plano de Corte Arquitectónico en vivo (`Section Plane` — Shift+Alt+S): apunta a una cara o bloquea X/Y/Z y haz clic"""

    bl_idname = "sketch_mode.place_section_plane"
    bl_label = "Colocar Section Plane"
    bl_options = {'REGISTER', 'UNDO'}

    location: bpy.props.FloatVectorProperty(name="Posición", size=3, default=(0.0, 0.0, 1.2))
    normal: bpy.props.FloatVectorProperty(name="Dirección Conservada", size=3, default=(0.0, 0.0, -1.0))
    size: bpy.props.FloatProperty(name="Tamaño", default=2.4, min=0.5, max=100.0)

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        sec = create_section_plane_object(
            context,
            Vector(self.location),
            Vector(self.normal),
            half_size=float(self.size),
            parent_group=edit_obj,
        )
        if edit_obj is None:
            for s in list(context.selected_objects):
                s.select_set(False)
            sec.select_set(True)
            context.view_layer.objects.active = sec
        return {'FINISHED'}

    def _refresh(self, context, mx: float, my: float):
        pw, nw, hs = _compute_section_preview_frame(context, mx, my, locked_axis=self.locked_axis)
        self.cur_center = pw
        self.cur_normal = nw
        self.cur_size = hs
        OVERLAY_STATE.extra_3d_batches = build_section_hover_batches(context, mx, my, locked_axis=self.locked_axis)
        if context.area is not None:
            ax_txt = {0: "Auto (Cara / Planta -Z)", 1: "Rojo (X)", 2: "Verde (Y)", 3: "Planta Azul (Z)"}.get(self.locked_axis, "Auto")
            context.area.header_text_set(
                f"Section Plane | Orientación: {ax_txt} | [Clic]: Colocar Corte en Vivo | [X/Y/Z o Flechas]: Bloquear Plano | [Esc]: Cancelar"
            )

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)
        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        self.locked_axis = 0
        self.last_mouse = (mx, my)
        pw, nw, hs = _compute_section_preview_frame(context, mx, my, locked_axis=0)
        # Si fue invocado por Clic Izquierdo desde `SKETCH_TOOL_section` en la barra T, colocar al instante!
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.location = (float(pw.x), float(pw.y), float(pw.z))
            self.normal = (float(nw.x), float(nw.y), float(nw.z))
            self.size = float(hs)
            return self.execute(context)

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        self._refresh(context, mx, my)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS:
            return {'PASS_THROUGH'}
        if event.value == 'PRESS':
            ax_map = {'X': 1, 'RIGHT_ARROW': 1, 'Y': 2, 'LEFT_ARROW': 2, 'Z': 3, 'UP_ARROW': 3}
            if event.type in ax_map and not event.alt:
                code = ax_map[event.type]
                self.locked_axis = 0 if self.locked_axis == code else code
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh(context, *self.last_mouse)
            self.location = (float(self.cur_center.x), float(self.cur_center.y), float(self.cur_center.z))
            self.normal = (float(self.cur_normal.x), float(self.cur_normal.y), float(self.cur_normal.z))
            self.size = float(self.cur_size)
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


def _find_target_section_plane(context, name_hint: str = ""):
    if name_hint:
        o = bpy.data.objects.get(name_hint)
        if is_sketch_section_plane(o):
            return o
    act = getattr(context, "active_object", None)
    if is_sketch_section_plane(act):
        return act
    edit_obj = get_editing_context_object(context)
    candidates = [o for o in bpy.data.objects if is_sketch_section_plane(o) and o.parent == edit_obj]
    if not candidates:
        candidates = [o for o in bpy.data.objects if is_sketch_section_plane(o)]
    for c in candidates:
        if bool(c.get("section_active", True)):
            return c
    return candidates[0] if candidates else None


class SKETCH_OT_section_action(bpy.types.Operator):
    """Gestiona un `SketchSectionPlane` (Activar/Desactivar, Invertir Dirección, Desplazar o Eliminar)"""

    bl_idname = "sketch_mode.section_action"
    bl_label = "Acción de Section Plane"
    bl_options = {'REGISTER', 'UNDO'}

    action: bpy.props.EnumProperty(
        items=[
            ('TOGGLE_ACTIVE', "Activar / Desactivar Corte", ""),
            ('REVERSE', "Invertir Dirección de Corte", ""),
            ('NUDGE_FWD', "Avanzar Corte +0.25m", ""),
            ('NUDGE_BACK', "Retroceder Corte -0.25m", ""),
            ('DELETE', "Eliminar Section Plane", ""),
        ],
        default='TOGGLE_ACTIVE',
    )
    target_name: bpy.props.StringProperty(default="")

    def execute(self, context):
        sec = _find_target_section_plane(context, self.target_name)
        if sec is None:
            self.report({'INFO'}, "No hay ningún Section Plane en la escena")
            return {'CANCELLED'}

        if self.action == 'TOGGLE_ACTIVE':
            new_state = not bool(sec.get("section_active", True))
            sec["section_active"] = new_state
            if new_state:
                for other in bpy.data.objects:
                    if other != sec and is_sketch_section_plane(other) and other.parent == sec.parent:
                        other["section_active"] = False
        elif self.action == 'REVERSE':
            sec["section_reversed"] = not bool(sec.get("section_reversed", False))
        elif self.action in ('NUDGE_FWD', 'NUDGE_BACK'):
            step = 0.25 if self.action == 'NUDGE_FWD' else -0.25
            _pw, nw = get_section_plane_world_ray(sec)
            mw = get_effective_world_matrix(sec).copy()
            mw.translation = mw.translation + nw * step
            set_object_world_matrix(sec, mw)
        elif self.action == 'DELETE':
            bpy.data.objects.remove(sec, do_unlink=True)

        refresh_all_section_clipped_meshes()
        if context.area is not None:
            context.area.tag_redraw()
        return {'FINISHED'}


class SKETCH_OT_create_group_from_slice(bpy.types.Operator):
    """Extrae en `f64` la intersección 2D exacta del `Section Plane` contra todos los `SketchGroups` visibles creando un nuevo `SketchGroup` (*Create Group from Slice*)"""

    bl_idname = "sketch_mode.create_group_from_slice"
    bl_label = "Crear Grupo desde Corte (Slice 2D)"
    bl_options = {'REGISTER', 'UNDO'}

    target_name: bpy.props.StringProperty(default="")

    def execute(self, context):
        sec = _find_target_section_plane(context, self.target_name)
        if sec is None:
            self.report({'WARNING'}, "Crea o selecciona un Section Plane primero")
            return {'CANCELLED'}

        pw, nw = get_section_plane_world_ray(sec)
        scope_parent = sec.parent if (sec.parent is not None and is_sketch_group(sec.parent)) else None

        world_segments: list[tuple[Vector, Vector]] = []
        for obj in bpy.data.objects:
            if not is_sketch_object(obj) or obj.hide_get():
                continue
            if scope_parent is not None and not is_descendant_of(obj, scope_parent):
                continue
            cid = ensure_sketch_context(obj)
            om = get_effective_world_matrix(obj)
            inv_om = om.inverted_safe()
            pl = inv_om @ pw
            nl = (om.to_3x3().transposed() @ nw).normalized()
            if nl.length < 0.5:
                continue
            segs_loc = KERNEL.slice_by_plane(int(cid), [float(pl.x), float(pl.y), float(pl.z)], [float(nl.x), float(nl.y), float(nl.z)])
            for sa, sb in segs_loc:
                wa = om @ Vector(sa)
                wb = om @ Vector(sb)
                if (wa - wb).length > 1e-6:
                    world_segments.append((wa, wb))

        if not world_segments:
            self.report({'INFO'}, "El Section Plane no intersecta ninguna geometría en su posición actual")
            return {'CANCELLED'}

        slice_cid = KERNEL.create_context()
        for wa, wb in world_segments:
            ra = wa - pw
            rb = wb - pw
            KERNEL.add_segment(slice_cid, [float(ra.x), float(ra.y), float(ra.z)], [float(rb.x), float(rb.y), float(rb.z)])
        KERNEL.heal_collinear(slice_cid)

        parent_ctx = get_editing_context_object(context)
        eff_parent = parent_ctx if parent_ctx is not None else scope_parent
        slice_grp = create_sketch_group_object(
            context,
            "SectionSlice",
            slice_cid,
            world_location=pw,
            parent_obj=eff_parent,
        )
        sync_rust_to_blender_mesh(slice_grp, slice_cid)

        if parent_ctx is None:
            for s in list(context.selected_objects):
                s.select_set(False)
            slice_grp.select_set(True)
            context.view_layer.objects.active = slice_grp

        self.report({'INFO'}, f"Section Slice creado: '{slice_grp.name}' ({len(world_segments)} segmentos 2D en f64)")
        return {'FINISHED'}
