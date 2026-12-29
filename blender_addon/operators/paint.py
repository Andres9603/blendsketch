"""Materiales, cuentagotas y pintura de superficies."""
import bpy
from bpy_extras import view3d_utils
from mathutils import Vector

from ..hierarchy import (
    KERNEL,
    create_principled_sketch_material,
    ensure_default_sketch_material,
    ensure_material_slot_on_object,
    ensure_sketch_context,
    get_active_paint_material,
    get_editing_context_object,
    get_effective_world_matrix,
    get_or_create_preset_material,
    is_sketch_group,
    is_sketch_group_locked,
    paint_preview_rgb,
    set_active_paint_material,
    set_group_default_material,
    sync_rust_to_blender_mesh,
)
from ..viewport_overlay import (
    _build_box_corners_world,
    _is_viewport_xray_active,
    set_overlay_cursor,
)
from .snap import _pick_level_child_group, build_face_highlight_batches, pick_viewport_face


# =============================================================================
# 20. FASE E (v1.6.0): PAINT BUCKET (`SKM8`), SECTION PLANE EN VIVO, COMPONENTES Y COTAS 3D
# =============================================================================
def build_paint_hover_batches(context, mx: float, my: float, alt_eyedropper: bool = False):
    """Resalta la cara, superficie curva o `SketchGroup` cerrado bajo el cursor para `Paint Bucket`."""
    set_overlay_cursor(context, mx, my, tool_key="EYEDROPPER" if alt_eyedropper else "PAINT", badge="")
    edit_obj = get_editing_context_object(context)
    is_xray = _is_viewport_xray_active(context)

    if edit_obj is not None:
        picked, _, cid = pick_viewport_face(context, mx, my, obj=edit_obj)
        if picked is not None:
            info = KERNEL.inspect_multi_push_pull(int(cid), "NORMALS", int(picked.face_id), float(picked.normal_sign), not is_xray)
            if info is not None and len(info[3]) >= 2:
                mc = paint_preview_rgb(context)
                obj_m = get_effective_world_matrix(edit_obj)
                return [([obj_m @ Vector(p) for p in info[3]], (mc[0], mc[1], mc[2], 0.96), 3.0)]
            return build_face_highlight_batches(picked)

    hit_grp, _ = _pick_level_child_group(context, mx, my, edit_obj)
    if hit_grp is not None:
        corners = _build_box_corners_world(hit_grp, pad_ratio=0.015, min_pad=0.015)
        box_l = [
            corners[0], corners[1], corners[1], corners[2], corners[2], corners[3], corners[3], corners[0],
            corners[4], corners[5], corners[5], corners[6], corners[6], corners[7], corners[7], corners[4],
            corners[0], corners[4], corners[1], corners[5], corners[2], corners[6], corners[3], corners[7],
        ]
        return [(box_l, (1.0, 0.76, 0.22, 0.92), 2.2)]
    return []


class SKETCH_OT_select_paint_preset(bpy.types.Operator):
    """Selecciona un material arquitectónico predefinido para el Bote de Pintura (`Paint Bucket`)"""

    bl_idname = "sketch_mode.select_paint_preset"
    bl_label = "Seleccionar Material Preset"
    bl_options = {'REGISTER', 'UNDO'}

    preset: bpy.props.StringProperty(default="LADRILLO")

    def execute(self, context):
        code = self.preset.strip().upper()
        if code == "DEFAULT":
            mat = ensure_default_sketch_material()
        else:
            mat = get_or_create_preset_material(code)
        set_active_paint_material(context, mat)
        if context.area is not None:
            context.area.tag_redraw()
        return {'FINISHED'}


class SKETCH_OT_create_paint_material(bpy.types.Operator):
    """Crea un nuevo material arquitectónico con color/rugosidad/metalicidad y lo activa en el Bote de Pintura"""

    bl_idname = "sketch_mode.create_paint_material"
    bl_label = "Nuevo Material BlendSketch"
    bl_options = {'REGISTER', 'UNDO'}

    mat_name: bpy.props.StringProperty(name="Nombre", default="Sketch_Material")
    color: bpy.props.FloatVectorProperty(
        name="Color Base",
        subtype='COLOR',
        size=4,
        min=0.0,
        max=1.0,
        default=(0.76, 0.42, 0.24, 1.0),
    )
    roughness: bpy.props.FloatProperty(name="Rugosidad", min=0.0, max=1.0, default=0.72)
    metallic: bpy.props.FloatProperty(name="Metálico", min=0.0, max=1.0, default=0.0)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        clean_name = (self.mat_name or "Sketch_Material").strip()
        base_name = clean_name
        idx = 1
        while bpy.data.materials.get(clean_name) is not None:
            clean_name = f"{base_name}_{idx:02d}"
            idx += 1
        mat = create_principled_sketch_material(
            clean_name,
            (float(self.color[0]), float(self.color[1]), float(self.color[2]), float(self.color[3])),
            roughness=float(self.roughness),
            metallic=float(self.metallic),
        )
        set_active_paint_material(context, mat)
        self.report({'INFO'}, f"Material '{mat.name}' creado y activado")
        return {'FINISHED'}


class SKETCH_OT_paint_bucket(bpy.types.Operator):
    """Bote de Pintura (`Paint Bucket` — Atajo K): Clic pinta cara o superficie curva, Alt muestrea (Cuentagotas), Ctrl pinta caras conectadas, Shift reemplaza material similar"""

    bl_idname = "sketch_mode.paint_bucket"
    bl_label = "Sketch Paint Bucket"
    bl_options = {'REGISTER', 'UNDO'}

    action_mode: bpy.props.EnumProperty(
        name="Modo de Pintado",
        items=[
            ('SURFACE', "Cara / Superficie Curva", "Pinta la cara o toda la superficie curva suavizada"),
            ('FACET', "Faceta Individual", "Pinta únicamente el polígono individual"),
            ('CONNECTED', "Conectadas con Mismo Material (Ctrl)", "Inunda todas las caras vecinas que tengan el mismo material"),
            ('REPLACE_ALL', "Reemplazar Mismo Material en Grupo (Shift)", "Reemplaza ese material en todo el Grupo abierto"),
            ('SAMPLE', "Cuentagotas (Alt)", "Toma el material de la cara bajo el cursor"),
        ],
        default='SURFACE',
    )

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        mat = get_active_paint_material(context)
        if edit_obj is not None:
            cid = int(ensure_sketch_context(edit_obj))
            sel_f, _sel_e = KERNEL.get_selection_snapshot(cid)
            if not sel_f:
                self.report({'INFO'}, "Selecciona caras o haz clic directo sobre una cara con Paint Bucket")
                return {'CANCELLED'}
            slot_idx = ensure_material_slot_on_object(edit_obj, mat)
            total = 0
            for fid in sel_f:
                total += int(KERNEL.paint_faces(cid, int(fid), int(slot_idx), "FACET_ONLY"))
            if total > 0:
                sync_rust_to_blender_mesh(edit_obj, cid)
                return {'FINISHED'}
            return {'CANCELLED'}

        act = context.active_object
        if is_sketch_group(act) and not is_sketch_group_locked(act):
            set_group_default_material(act, mat)
            return {'FINISHED'}
        return {'CANCELLED'}

    def _sample_material_at(self, context, mx: float, my: float) -> bool:
        picked, hit_obj, cid = pick_viewport_face(context, mx, my, allow_closed_reference=True)
        if picked is not None and hit_obj is not None and hit_obj.data is not None:
            slot_idx = int(KERNEL.get_face_material(int(cid), int(picked.face_id)))
            mats = hit_obj.data.materials
            sampled = None
            if 0 <= slot_idx < len(mats) and mats[slot_idx] is not None:
                sampled = mats[slot_idx]
            elif len(mats) > 0 and mats[0] is not None:
                sampled = mats[0]
            else:
                sampled = ensure_default_sketch_material()
            set_active_paint_material(context, sampled)
            self.report({'INFO'}, f"Cuentagotas: material activo '{sampled.name}'")
            if context.area is not None:
                context.area.tag_redraw()
            return True
        return False

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)

        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        if event.alt or self.action_mode == 'SAMPLE':
            set_overlay_cursor(context, mx, my, tool_key="EYEDROPPER", badge="")
            ok = self._sample_material_at(context, mx, my)
            return {'FINISHED'} if ok else {'CANCELLED'}

        mat = get_active_paint_material(context)
        edit_obj = get_editing_context_object(context)
        is_xray = _is_viewport_xray_active(context)

        if edit_obj is not None:
            cid = int(ensure_sketch_context(edit_obj))
            picked, _, _ = pick_viewport_face(context, mx, my, obj=edit_obj, ctx_id=cid)
            hit_child, child_t = _pick_level_child_group(context, mx, my, edit_obj)
            face_t = float('inf')
            if picked is not None and context.region is not None and context.region_data is not None:
                ro = view3d_utils.region_2d_to_origin_3d(context.region, context.region_data, (mx, my))
                rd = view3d_utils.region_2d_to_vector_3d(context.region, context.region_data, (mx, my)).normalized()
                face_t = max((Vector(picked.hit_world) - ro).dot(rd), 1e-4)

            if hit_child is not None and (picked is None or child_t < face_t - 1e-3):
                if is_sketch_group_locked(hit_child):
                    self.report({'WARNING'}, f"'{hit_child.name}' está bloqueado")
                    return {'CANCELLED'}
                set_group_default_material(hit_child, mat)
                if context.area is not None:
                    context.area.tag_redraw()
                return {'FINISHED'}

            if picked is not None:
                slot_idx = ensure_material_slot_on_object(edit_obj, mat)
                if event.shift:
                    rust_mode = "REPLACE_ALL_SAME_MAT"
                elif event.ctrl:
                    rust_mode = "CONNECTED_SAME_MAT"
                elif is_xray:
                    rust_mode = "FACET_ONLY"
                else:
                    rust_mode = "SINGLE_OR_SURFACE"

                painted = KERNEL.paint_faces(cid, int(picked.face_id), int(slot_idx), rust_mode)
                if painted > 0:
                    sync_rust_to_blender_mesh(edit_obj, cid)
                    if context.area is not None:
                        context.area.tag_redraw()
                    return {'FINISHED'}

        hit_root, _ = _pick_level_child_group(context, mx, my, edit_obj)
        if hit_root is not None:
            if is_sketch_group_locked(hit_root):
                self.report({'WARNING'}, f"'{hit_root.name}' está bloqueado")
                return {'CANCELLED'}
            set_group_default_material(hit_root, mat)
            if context.area is not None:
                context.area.tag_redraw()
            return {'FINISHED'}

        self.report({'INFO'}, "Haz clic sobre una cara o Grupo Sketch para pintar (Alt+Clic para Cuentagotas)")
        return {'CANCELLED'}
