"""Texto CAD en un subgrupo y anotaciones vinculadas a la malla del grupo."""
import json
import math

import bpy
from mathutils import Vector

from . import hierarchy as h
from .entity_info import EditOnly
from .modal_tools import NAVIGATION_EVENTS, solve_viewport_snap, update_overlay_from_snap
from .viewport_overlay import OVERLAY_STATE

LEADERS = "sketch_leaders"


def leaders(mesh):
    try:
        raw = json.loads(mesh.get(LEADERS, "[]"))
        return [entry for entry in raw if isinstance(entry, dict)
                and isinstance(entry.get("text"), str)
                and all(isinstance(entry.get(key), list) and len(entry[key]) == 3
                        and all(type(x) in (float, int) and math.isfinite(x) for x in entry[key])
                        for key in ("anchor", "tip"))]
    except (TypeError, ValueError, OverflowError):
        return []


class SKETCH_OT_text_3d(EditOnly, bpy.types.Operator):
    """Crear un subgrupo CAD en el cursor 3D, con los ejes locales del grupo abierto"""
    bl_idname = "sketch_mode.text_3d"
    bl_label = "Texto 3D"
    # Retener la API de scripts anteriores sin exponer otra herramienta de texto.
    bl_options = {'INTERNAL', 'UNDO'}

    text: bpy.props.StringProperty(name="Texto", default="Acceso", maxlen=64)
    height: bpy.props.FloatProperty(name="Altura local (m)", min=.005, default=.20, precision=4)
    depth: bpy.props.FloatProperty(name="Relieve local (m)", min=0, default=.02, precision=4)
    plane: bpy.props.EnumProperty(name="Plano", items=[("XY", "Planta XY", ""), ("XZ", "Frente XZ", ""),
                                                      ("YZ", "Lateral YZ", "")], default='XZ')
    bold: bpy.props.BoolProperty(name="Negrita", default=True)
    origin: bpy.props.FloatVectorProperty(name="Origen mundial", subtype='TRANSLATION', precision=4)

    def invoke(self, context, event):
        self.origin = context.scene.cursor.location
        return context.window_manager.invoke_props_dialog(self, width=345)

    def execute(self, context):
        parent = h.get_editing_context_object(context)
        try:
            cid = h.KERNEL.text_context(self.text, self.height, self.depth, self.plane, self.bold)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        group = h.create_sketch_group_object(context, "Texto · " + self.text.strip(), cid,
                                             parent_obj=parent, world_location=Vector(self.origin))
        group["sketch_text_source"] = self.text
        return {'FINISHED'}


class SKETCH_OT_leader(EditOnly, bpy.types.Operator):
    """Marca el punto de referencia y luego la posición de la etiqueta"""
    bl_idname = "sketch_mode.leader"
    bl_label = "Etiqueta con guía"
    bl_options = {'UNDO', 'BLOCKING'}

    action: bpy.props.EnumProperty(items=[("ADD", "Añadir", ""), ("EDIT", "Editar", ""),
                                         ("DELETE", "Borrar", "")], options={'HIDDEN'})
    index: bpy.props.IntProperty(min=0, options={'HIDDEN'})
    text: bpy.props.StringProperty(name="Texto", maxlen=160)
    anchor: bpy.props.FloatVectorProperty(name="Referencia local", subtype='TRANSLATION', precision=4)
    tip: bpy.props.FloatVectorProperty(name="Etiqueta local", subtype='TRANSLATION', precision=4)

    def execute(self, context):
        mesh = h.get_editing_context_object(context).data
        items = leaders(mesh)
        if self.action != 'ADD' and self.index >= len(items):
            return {'CANCELLED'}
        if self.action == 'DELETE':
            items.pop(self.index)
        else:
            if not self.text.strip() or tuple(self.anchor) == tuple(self.tip):
                self.report({'WARNING'}, "Escribe una etiqueta y elige dos puntos diferentes")
                return {'CANCELLED'}
            item = dict(text=self.text.strip(), anchor=list(self.anchor), tip=list(self.tip))
            if self.action == 'ADD':
                items.append(item)
            else:
                items[self.index] = item
        mesh[LEADERS] = json.dumps(items, ensure_ascii=False)
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}

    def invoke(self, context, event):
        obj = h.get_editing_context_object(context)
        if self.action == 'DELETE':
            return self.execute(context)
        if self.action == 'EDIT':
            items = leaders(obj.data)
            if self.index >= len(items):
                return {'CANCELLED'}
            for name, value in items[self.index].items():
                if name in ('anchor', 'tip', 'text'):
                    setattr(self, name, value)
            return context.window_manager.invoke_props_dialog(self, width=350)
        if not context.region_data or OVERLAY_STATE.modal_active:
            return {'CANCELLED'}
        self.text = self.text.strip() or context.scene.sketch_snaps.leader_text.strip()
        if not self.text:
            self.report({'WARNING'}, "Escribe primero el texto de la etiqueta")
            return {'CANCELLED'}
        self.owner = obj.as_pointer()
        self.start = None
        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        context.area.header_text_set("Etiqueta · Marca la referencia con un clic · Esc cancela")
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        OVERLAY_STATE.clear()
        if context.area:
            context.area.header_text_set(None)
            context.area.tag_redraw()

    def modal(self, context, event):
        obj = h.get_editing_context_object(context)
        if (not context.area or not self.poll(context) or obj.as_pointer() != self.owner
                or event.type in {'ESC', 'RIGHTMOUSE'}):
            self.cancel(context)
            return {'CANCELLED'}
        if event.type in NAVIGATION_EVENTS:
            return {'PASS_THROUGH'}
        if event.type not in {'MOUSEMOVE', 'LEFTMOUSE'}:
            return {'RUNNING_MODAL'}
        snap = solve_viewport_snap(context, event.mouse_region_x, event.mouse_region_y, start_pt=self.start)
        if not snap or not snap.valid:
            return {'RUNNING_MODAL'}
        point = Vector(snap.world_pos)
        update_overlay_from_snap(snap, start_pt=self.start, axis_locked=False, typed_buffer="")
        context.area.tag_redraw()
        if self.start is not None:
            OVERLAY_STATE.extra_3d_batches = [([self.start, point], (1., .7, .08, 1.), 2.)]
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if self.start is None:
                self.start = point
                context.area.header_text_set(f"Etiqueta · {self.text} · Clic para colocar · Esc cancela")
            elif self.start != point:
                inverse = h.get_effective_world_matrix(obj).inverted_safe()
                self.anchor, self.tip = inverse @ self.start, inverse @ point
                self.cancel(context)
                return self.execute(context)
        return {'RUNNING_MODAL'}


def draw_annotations(box, context, group):
    settings = context.scene.sketch_snaps
    row = box.row(align=True)
    row.prop(settings, "show_leaders", text="Etiquetas", toggle=True)
    row = box.row(align=True)
    row.prop(settings, "leader_text", text="")
    row.operator_context = 'INVOKE_REGION_WIN'
    row.operator("sketch_mode.leader", text="Colocar", icon='PINNED')
    for i, item in enumerate(leaders(group.data)):
        row = box.row(align=True)
        op = row.operator("sketch_mode.leader", text=item["text"], icon='GREASEPENCIL')
        op.action, op.index = 'EDIT', i
        op = row.operator("sketch_mode.leader", text="", icon='X')
        op.action, op.index = 'DELETE', i


ANNOTATION_CLASSES = (SKETCH_OT_text_3d, SKETCH_OT_leader)
