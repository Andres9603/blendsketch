"""K5. Commands restricted to the control points of the open group."""
import bpy
from . import hierarchy as h, workplane
from .operators.snap import _mat4_to_cols_array


ACTIONS = (
    ('MENU', "Selección de vértices", "Mostrar las operaciones de selección"),
    ('GROW', "Ampliar un paso", "Añadir los vecinos inmediatos por arista"),
    ('SHRINK', "Reducir un paso", "Retirar los puntos del borde de la selección y los aislados"),
    ('LINKED', "Seleccionar conectados", "Seguir las aristas desde cada punto seleccionado"),
    ('PATH', "Camino más corto", "Unir dos puntos por las aristas de menor longitud total en el mundo"),
    ('LEVEL', "Misma altura", "Seleccionar puntos a la altura Z global de un vértice, con tolerancia de 0,1 mm"),
    ('PLANE', "Sobre el plano de trabajo", "Usar el plano activo con tolerancia de 0,1 mm"),
)


def select(operator, context, action):
    obj = h.get_editing_context_object(context)
    cid = h.ensure_sketch_context(obj)
    matrix = h.get_effective_world_matrix(obj)
    if action == 'PLANE':
        plane = workplane.current(obj)
        if plane is None:
            operator.report({'WARNING'}, "Activa un plano de trabajo primero")
            return {'CANCELLED'}
        matrix = plane.matrix().inverted() @ matrix
    try:
        count = h.KERNEL.expand_controls(
            cid, _mat4_to_cols_array(matrix), action,
            h.displayed_clip_planes(obj), context.scene.sketch_snaps.edit_hidden)
    except ValueError as error:
        operator.report({'WARNING'}, str(error))
        return {'CANCELLED'}
    h.save_edit_history(context)
    context.area.tag_redraw()
    operator.report({'INFO'}, f"Vértices seleccionados · {count}")
    return {'FINISHED'}


class SKETCH_OT_vertex_selection(bpy.types.Operator):
    bl_idname = "sketch_mode.vertex_selection"
    bl_label = "Selección de vértices"
    bl_options = {'UNDO'}

    action: bpy.props.EnumProperty(items=ACTIONS, default='MENU')

    @classmethod
    def description(cls, context, properties):
        return next(tip for key, _, tip in ACTIONS if key == properties.action)

    @classmethod
    def poll(cls, context):
        from .shortcuts import can_draw_in_group
        return can_draw_in_group(context) and context.scene.sketch_snaps.edit_vertices

    def execute(self, context):
        if self.action == 'MENU':
            bpy.ops.wm.call_menu(name=VIEW3D_MT_sketch_vertices.bl_idname)
            return {'CANCELLED'}
        return select(self, context, self.action)


class VIEW3D_MT_sketch_vertices(bpy.types.Menu):
    bl_idname = "VIEW3D_MT_sketch_vertices"
    bl_options = {'SEARCH_ON_KEY_PRESS'}
    bl_label = "Selección de vértices"

    def draw(self, context):
        obj = h.get_editing_context_object(context)
        if obj is None:
            return
        n = len(h.KERNEL.get_selected_vertices(h.ensure_sketch_context(obj)))
        layout = self.layout
        layout.label(text=f"Vértices seleccionados · {n}", icon='VERTEXSEL')
        icons = ('ADD', 'REMOVE', 'LINKED', 'TRACKING', 'EMPTY_SINGLE_ARROW', 'ORIENTATION_LOCAL')
        for (key, label, _), icon in zip(ACTIONS[1:], icons):
            if key == 'LEVEL':
                layout.separator()
            row = layout.row()
            if key == 'PLANE':
                row.enabled = workplane.current(obj) is not None
                if not row.enabled:
                    label += " (activa un plano)"
            elif key in {'PATH', 'LEVEL'}:
                row.enabled = n == (2 if key == 'PATH' else 1)
                if not row.enabled:
                    label += " (elige dos puntos)" if key == 'PATH' else " (elige un punto)"
            else:
                row.enabled = n > 0
            row.operator(SKETCH_OT_vertex_selection.bl_idname, text=label, icon=icon).action = key
        layout.separator()
        for key, label in (('ALL', "Seleccionar todo"), ('INVERT', "Invertir"), ('NONE', "Deseleccionar todo")):
            layout.operator("sketch_mode.select_action", text=label).action = key
