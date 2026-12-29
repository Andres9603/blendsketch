"""Inspector y controles de la fase F. Las operaciones geométricas viven en Rust."""
import json

import bpy
from mathutils import Vector

from . import hierarchy as h
from .curve_history import replay, source
from .modal_tools import _mat4_to_cols_array, get_group_solid_summary, parse_vcb_length_meters, vcb_length_char_from_event
from .viewport_overlay import OVERLAY_STATE

STYLES = "sketch_dimension_styles"
UNITS = {"m": 1.0, "cm": 100.0, "mm": 1000.0, "in": 1 / .0254, "ft": 1 / .3048}


def styles(mesh, count):
    try:
        raw = json.loads(mesh.get(STYLES, "[]"))
    except (TypeError, ValueError):
        raw = []
    result = []
    for i in range(count):
        item = raw[i] if isinstance(raw, list) and i < len(raw) else {}
        if not isinstance(item, dict):
            item = {}
        unit = str(item.get("unit", "m"))
        decimals = item.get("decimals", 3)
        result.append(dict(text=str(item.get("text", "")), unit=unit if unit in UNITS else "m",
                           decimals=decimals if type(decimals) is int and 0 <= decimals <= 6 else 3))
    return result


def dimension_label(length, style):
    unit = style["unit"]
    value = f"{length * UNITS[unit]:.{style['decimals']}f} {unit}"
    return style["text"].replace("<>", value) or value


def matrix(obj):
    return _mat4_to_cols_array(h.get_effective_world_matrix(obj))


def target(context):
    obj = h.get_editing_context_object(context)
    return obj, h.ensure_sketch_context(obj)


class EditOnly:
    @classmethod
    def poll(cls, context):
        obj = h.get_editing_context_object(context)
        return obj is not None and not h.is_sketch_group_locked(obj)


class SKETCH_OT_resize_entity(EditOnly, bpy.types.Operator):
    bl_idname = "sketch_mode.resize_entity"
    bl_label = "Editar medida"
    bl_options = {'REGISTER', 'UNDO'}

    value: bpy.props.FloatProperty(name="Longitud (m)", min=0.000001, precision=6)
    segments: bpy.props.IntProperty(name="Segmentos", min=0, max=512, default=0)
    curve: bpy.props.BoolProperty(options={'HIDDEN'})
    by_length: bpy.props.BoolProperty(options={'HIDDEN'})

    def invoke(self, context, event):
        obj, cid = target(context)
        length, _, _, arc, editable = h.KERNEL.entity_info(cid, matrix(obj))
        if not editable:
            return {'CANCELLED'}
        self.curve = bool(arc)
        self.value = arc[0] if arc and not self.by_length else length
        self.segments = arc[1] if arc else 0
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        self.layout.prop(self, "value", text="Radio (m)" if self.curve and not self.by_length else "Longitud (m)")
        if self.curve:
            self.layout.prop(self, "segments")

    def execute(self, context):
        obj, cid = target(context)
        try:
            h.KERNEL.resize_entity(cid, matrix(obj), self.value, self.segments, self.by_length)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        h.sync_rust_to_blender_mesh(obj, cid)
        return {'FINISHED'}


class SKETCH_OT_bevel_edges(EditOnly, bpy.types.Operator):
    """Una arista prismática o varias independientes. Un segmento bisela y varios redondean"""
    bl_idname = "sketch_mode.bevel_edges"
    bl_label = "Bisel / Redondeo"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    size: bpy.props.FloatProperty(name="Ancho o radio (m)", default=.05, min=.000001, precision=6)
    segments: bpy.props.IntProperty(name="Segmentos", default=1, min=1, max=64)

    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def draw(self, context):
        self.layout.prop(self, "size", text="Radio (m)" if self.segments > 1 else "Ancho (m)")
        self.layout.prop(self, "segments")

    def _apply(self, obj, cid, params):
        h.KERNEL.bevel_edges(cid, matrix(obj), self.size, self.segments, False)

    def execute(self, context):
        if not self.operation_source:
            obj, cid = target(context)
            self.operation_source = source(obj, cid)
        return replay(self, context, type(self)._apply)

    def _preview(self, context):
        obj, cid = target(context)
        value = parse_vcb_length_meters(self.buf) if self.buf else self.size
        label = "Radio" if self.segments > 1 else "Ancho"
        msg = f"{label} {self.buf or f'{self.size:g} m'}  |  {self.segments}s  |  Escribe 6s para redondear · Enter aplica · Esc cancela"
        OVERLAY_STATE.extra_3d_batches = []
        if value and value > 0:
            try:
                lines = h.KERNEL.bevel_edges(cid, matrix(obj), value, self.segments, True)
                world = h.get_effective_world_matrix(obj)
                OVERLAY_STATE.extra_3d_batches = [([world @ Vector(p) for p in lines], (1., .64, .06, 1.), 2.5)]
            except ValueError as exc:
                msg = f"{label} {self.buf}  |  {exc}  |  Esc cancela"
        context.area.header_text_set(msg)
        context.area.tag_redraw()

    def invoke(self, context, event):
        if not context.area or context.area.type != 'VIEW_3D' or OVERLAY_STATE.modal_active:
            return {'CANCELLED'}
        obj, cid = target(context)
        self.operation_source = source(obj, cid)
        self.token = (obj.as_pointer(), cid, h.KERNEL.context_revision(cid), h.KERNEL.get_selection_snapshot(cid))
        self.buf = ""
        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        self._preview(context)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        OVERLAY_STATE.clear()
        if context.area:
            context.area.header_text_set(None)
            context.area.tag_redraw()

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'} or not self.poll(context) or not context.area:
            self.cancel(context)
            return {'CANCELLED'}
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}
        if event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        obj, cid = target(context)
        if self.token != (obj.as_pointer(), cid, h.KERNEL.context_revision(cid), h.KERNEL.get_selection_snapshot(cid)):
            self.cancel(context)
            return {'CANCELLED'}
        if event.type == 'S' and self.buf.isdigit() and 1 <= int(self.buf) <= 64:
            self.segments = int(self.buf)
            self.buf = ""
        elif event.type == 'BACK_SPACE':
            self.buf = self.buf[:-1]
        elif event.type in {'RET', 'NUMPAD_ENTER'}:
            value = parse_vcb_length_meters(self.buf) if self.buf else self.size
            if not value or value <= 0 or not OVERLAY_STATE.extra_3d_batches:
                self.report({'WARNING'}, "Revisa la selección y la medida del bisel")
                return {'RUNNING_MODAL'}
            self.size = value
            self.cancel(context)
            return self.execute(context)
        else:
            ch = vcb_length_char_from_event(event, self.buf, False)
            if not ch or len(self.buf) >= 40:
                return {'RUNNING_MODAL'}
            self.buf += ch
        self._preview(context)
        return {'RUNNING_MODAL'}


class SKETCH_OT_edit_dimension(EditOnly, bpy.types.Operator):
    bl_idname = "sketch_mode.edit_dimension"
    bl_label = "Editar cota"
    bl_options = {'UNDO'}

    index: bpy.props.IntProperty(min=0, options={'HIDDEN'})
    action: bpy.props.EnumProperty(items=[('EDIT', "Editar", ""), ('SELECT', "Seleccionar", ""),
                                          ('DELETE', "Borrar", "")], options={'HIDDEN'})
    offset: bpy.props.FloatVectorProperty(name="Separación local", subtype='TRANSLATION', precision=5)
    text: bpy.props.StringProperty(name="Texto", description="Vacío para medir, usa <> para insertar la medida")
    unit: bpy.props.EnumProperty(name="Unidad", items=[(k, k, "") for k in UNITS])
    decimals: bpy.props.IntProperty(name="Decimales", default=3, min=0, max=6)

    def invoke(self, context, event):
        if self.action != 'EDIT':
            return self.execute(context)
        obj, cid = target(context)
        dims = h.KERNEL.export_dimensions(cid)
        if self.index >= len(dims):
            return {'CANCELLED'}
        self.offset = dims[self.index][2]
        for key, value in styles(obj.data, len(dims))[self.index].items():
            setattr(self, key, value)
        return context.window_manager.invoke_props_dialog(self, width=330)

    def draw(self, context):
        for prop in ("offset", "text", "unit", "decimals"):
            self.layout.prop(self, prop)
        self.layout.label(text="Ejemplo de texto  ·  Altura <>")

    def execute(self, context):
        obj, cid = target(context)
        dims = h.KERNEL.export_dimensions(cid)
        if self.index >= len(dims):
            return {'CANCELLED'}
        selected = self.index
        if self.action != 'SELECT':
            data = styles(obj.data, len(dims))
            if self.action == 'DELETE':
                h.KERNEL.remove_dimension(cid, self.index)
                data.pop(self.index)
                selected = -1
            else:
                h.KERNEL.move_dimension(cid, self.index, self.offset)
                data[self.index] = dict(text=self.text, unit=self.unit, decimals=self.decimals)
            obj.data[STYLES] = json.dumps(data, ensure_ascii=False)
            h.sync_rust_to_blender_mesh(obj, cid)
        obj.data["sketch_dimension_selected"] = selected
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}


ENTITY_CLASSES = (SKETCH_OT_resize_entity, SKETCH_OT_bevel_edges, SKETCH_OT_edit_dimension)


def draw_entity_info(layout, context, obj):
    box = layout.box()
    box.label(text="Entity Info", icon='INFO')
    cid = h.ensure_sketch_context(obj)
    faces, edges = h.KERNEL.get_selection_snapshot(cid)
    length, area, slots, arc, editable = h.KERNEL.entity_info(cid, matrix(obj))
    if edges:
        box.label(text=f"Longitud  {length:.5f} m")
        if arc:
            box.label(text=f"Radio  {arc[0]:.5f} m  ·  {arc[1]} segmentos")
        if editable:
            row = box.row(align=True)
            row.operator("sketch_mode.resize_entity", text="Editar longitud").by_length = True
            if arc:
                row.operator("sketch_mode.resize_entity", text="Radio y segmentos").by_length = False
        if not arc:
            box.operator("sketch_mode.bevel_edges", icon='MOD_BEVEL')
    if faces:
        box.label(text=f"Área  {area:.5f} m²  ·  {len(faces)} caras")
        slot = slots[0] if len(slots) == 1 else 0
        mat = obj.data.materials[slot] if 0 < slot < len(obj.data.materials) else None
        box.label(text="Material  " + ("Varios" if len(slots) > 1 else mat.name if mat else "Sin pintar"))
        row = box.row(align=True)
        row.prop(context.scene.sketch_snaps, "active_paint_material", text="")
        row.operator_context = 'EXEC_DEFAULT'
        row.operator("sketch_mode.paint_bucket", text="Aplicar")
    if not edges and not faces:
        box.label(text="Selecciona una arista o cara")
    summary = get_group_solid_summary(obj)
    solid, volume, _ = summary
    if solid:
        box.label(text=f"Volumen del grupo  {volume:.5f} m³")
    box.prop(context.scene.sketch_snaps, "inspect_normals", toggle=True, icon='NORMALS_FACE')
    dims = h.KERNEL.export_dimensions(cid)
    if dims:
        box.label(text=f"Cotas  ·  {len(dims)}")
        for i, style in enumerate(styles(obj.data, len(dims))):
            row = box.row(align=True)
            active = obj.data.get("sketch_dimension_selected", -1) == i
            for action, icon, text in [('SELECT', 'DRIVER_DISTANCE', style["text"] or f"Cota {i + 1}"),
                                       ('EDIT', 'GREASEPENCIL', ''), ('DELETE', 'X', '')]:
                op = row.operator("sketch_mode.edit_dimension", text=text, icon=icon, depress=active and action == 'SELECT')
                op.index = i
                op.action = action
    return summary
