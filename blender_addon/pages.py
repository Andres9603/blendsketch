"""Páginas de presentación y etiquetas de visibilidad del Viewport."""
import bpy
from mathutils import Matrix, Quaternion

from . import hierarchy as h


class SketchPageObject(bpy.types.PropertyGroup):
    target: bpy.props.PointerProperty(type=bpy.types.Object)
    hidden: bpy.props.BoolProperty()
    active: bpy.props.BoolProperty()
    reversed: bpy.props.BoolProperty()
    transform: bpy.props.FloatVectorProperty(size=16)


class SketchPage(bpy.types.PropertyGroup):
    objects: bpy.props.CollectionProperty(type=SketchPageObject)
    camera: bpy.props.PointerProperty(type=bpy.types.Object)
    camera_matrix: bpy.props.FloatVectorProperty(size=16)
    camera_type: bpy.props.StringProperty()
    lens: bpy.props.FloatProperty()
    ortho: bpy.props.FloatProperty()
    shift: bpy.props.FloatVectorProperty(size=2)
    projection: bpy.props.StringProperty()
    rotation: bpy.props.FloatVectorProperty(size=4)
    position: bpy.props.FloatVectorProperty(size=3)
    distance: bpy.props.FloatProperty()
    view_lens: bpy.props.FloatProperty()
    zoom: bpy.props.FloatProperty()
    offset: bpy.props.FloatVectorProperty(size=2)
    cuts: bpy.props.BoolProperty()
    style: bpy.props.StringProperty()
    edges: bpy.props.BoolProperty()


def flatten(matrix):
    return [v for row in matrix for v in row]


def matrix(values):
    return Matrix([values[i:i + 4] for i in range(0, 16, 4)])


def view(context):
    if context.area and context.area.type == 'VIEW_3D':
        return context.space_data.region_3d
    return None


def capture(context, page):
    scene = context.scene
    settings = scene.sketch_snaps
    page.objects.clear()
    page.cuts = settings.enable_section_cuts
    page.style = settings.cad_style
    page.edges = settings.show_cad_edges
    page.camera = cam = scene.camera
    if cam:
        page.camera_matrix = flatten(cam.matrix_basis)
        page.camera_type = cam.data.type
        page.lens, page.ortho = cam.data.lens, cam.data.ortho_scale
        page.shift = (cam.data.shift_x, cam.data.shift_y)
    rv = view(context)
    page.projection = rv.view_perspective if rv else ""
    if rv:
        page.rotation = rv.view_rotation
        page.position = rv.view_location
        page.distance = rv.view_distance
        page.view_lens = context.space_data.lens
        page.zoom, page.offset = rv.view_camera_zoom, rv.view_camera_offset
    for obj in context.view_layer.objects:
        if not (h.is_sketch_group(obj) or h.is_sketch_section_plane(obj)):
            continue
        state = page.objects.add()
        state.target = obj
        state.hidden = obj.hide_get()
        if h.is_sketch_section_plane(obj):
            state.active = obj.get("section_active", True)
            state.reversed = obj.get("section_reversed", False)
            state.transform = flatten(obj.matrix_basis)


def restore(context, page):
    scene = context.scene
    settings = scene.sketch_snaps
    cam = page.camera
    if cam and cam.name in scene.objects and cam.type == 'CAMERA':
        scene.camera = cam
        if cam.is_editable and cam.data.is_editable:
            cam.matrix_basis = matrix(page.camera_matrix)
            cam.data.type = page.camera_type
            cam.data.lens, cam.data.ortho_scale = page.lens, page.ortho
            cam.data.shift_x, cam.data.shift_y = page.shift
    rv = view(context)
    if rv and page.projection:
        rv.view_perspective = page.projection if page.projection != 'CAMERA' or cam else 'PERSP'
        rv.view_rotation = Quaternion(page.rotation)
        rv.view_location = page.position
        rv.view_distance = page.distance
        context.space_data.lens = page.view_lens
        rv.view_camera_zoom, rv.view_camera_offset = page.zoom, page.offset
    # Un plano nuevo no estaba activo cuando se guardó esta vista.
    recorded = {state.target for state in page.objects if state.target}
    for obj in context.view_layer.objects:
        if h.is_sketch_section_plane(obj) and obj not in recorded and obj.is_editable:
            obj["section_active"] = False
    for state in page.objects:
        obj = state.target
        if not obj or obj.name not in context.view_layer.objects:
            continue
        if h.is_sketch_section_plane(obj) and obj.is_editable:
            obj["section_active"] = state.active
            obj["section_reversed"] = state.reversed
            obj.matrix_basis = matrix(state.transform)
        obj.hide_set(state.hidden)
    settings.cad_style, settings.show_cad_edges = page.style, page.edges
    settings.enable_section_cuts = page.cuts
    context.view_layer.update()
    h.refresh_all_section_clipped_meshes()


class SKETCH_OT_page(bpy.types.Operator):
    """Guardar o recuperar la vista, cámara, visibilidad de grupos, estilo y cortes"""
    bl_idname = "sketch_mode.page"
    bl_label = "Página de presentación"
    bl_options = {'UNDO'}

    action: bpy.props.EnumProperty(items=[(v, v, "") for v in ('SAVE', 'SHOW', 'UPDATE', 'DELETE')], options={'HIDDEN'})
    index: bpy.props.IntProperty(min=0, options={'HIDDEN'})
    title: bpy.props.StringProperty(name="Nombre", maxlen=60)

    def invoke(self, context, event):
        if self.action == 'SAVE':
            self.title = f"Página {len(context.scene.sketch_pages) + 1}"
            return context.window_manager.invoke_props_dialog(self)
        return self.execute(context)

    def execute(self, context):
        pages = context.scene.sketch_pages
        if self.action != 'SAVE' and self.index >= len(pages):
            return {'CANCELLED'}
        if self.action == 'DELETE':
            pages.remove(self.index)
        elif context.scene.sketch_snaps.hide_rest_of_model and h.get_editing_context_object(context):
            self.report({'WARNING'}, "Desactiva Aislar antes de usar páginas")
            return {'CANCELLED'}
        elif self.action == 'SAVE':
            if not self.title.strip() or self.title.strip() in pages:
                self.report({'WARNING'}, "Usa un nombre de página único")
                return {'CANCELLED'}
            page = pages.add()
            page.name = self.title.strip()
            capture(context, page)
        elif self.action == 'UPDATE':
            capture(context, pages[self.index])
        else:
            page = pages[self.index]
            editing = h.get_editing_context_object(context)
            if any(s.hidden and h.is_descendant_of(editing, s.target) for s in page.objects):
                self.report({'WARNING'}, "Sal del grupo antes de ocultarlo con esta página")
                return {'CANCELLED'}
            restore(context, page)
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}


def tag_groups(context):
    result = {}
    for obj in context.view_layer.objects:
        name = obj.get("sketch_tag")
        if h.is_sketch_group(obj) and isinstance(name, str) and name:
            result.setdefault(name, []).append(obj)
    return result


class SKETCH_OT_tag(bpy.types.Operator):
    """Asignar una etiqueta a los grupos seleccionados o alternar su visibilidad en la capa actual"""
    bl_idname = "sketch_mode.tag"
    bl_label = "Etiqueta de grupo"
    bl_options = {'UNDO'}

    name: bpy.props.StringProperty(name="Etiqueta", maxlen=60)
    toggle: bpy.props.BoolProperty(options={'HIDDEN'})

    def invoke(self, context, event):
        if self.toggle:
            return self.execute(context)
        obj = context.active_object
        self.name = obj.get("sketch_tag", "") if h.is_sketch_group(obj) else ""
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        self.layout.prop(self, "name")
        self.layout.label(text="Deja el campo vacío para quitar la etiqueta")

    def execute(self, context):
        editing = h.get_editing_context_object(context)
        if self.toggle:
            groups = tag_groups(context).get(self.name, [])
            if not groups or (editing and context.scene.sketch_snaps.hide_rest_of_model):
                return {'CANCELLED'}
            hide = any(not g.hide_get() for g in groups)
            if hide and any(h.is_descendant_of(editing, g) for g in groups):
                self.report({'WARNING'}, "Sal del grupo antes de ocultarlo")
                return {'CANCELLED'}
            for group in groups:
                group.hide_set(hide)
        else:
            groups = [o for o in context.selected_objects if h.is_sketch_group(o)]
            if not groups and editing:
                groups = [editing]
            if not groups or any(h.is_sketch_group_locked(o) or not o.is_editable for o in groups):
                self.report({'WARNING'}, "Selecciona grupos editables")
                return {'CANCELLED'}
            for group in groups:
                group["sketch_tag"] = self.name.strip()
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}


def draw_pages(layout, context):
    box = layout.box()
    row = box.row(align=True)
    row.operator("sketch_mode.page", text="Guardar vista", icon='BOOKMARKS')
    row.operator("sketch_mode.tag", text="Asignar tag", icon='OUTLINER_COLLECTION')
    for name, groups in sorted(tag_groups(context).items()):
        hidden = all(obj.hide_get() for obj in groups)
        op = box.operator("sketch_mode.tag", text=f"{name}  ·  {len(groups)}", icon='HIDE_ON' if hidden else 'HIDE_OFF')
        op.name, op.toggle = name, True
    for i, page in enumerate(context.scene.sketch_pages):
        row = box.row(align=True)
        for action, icon, label in [('SHOW', 'VIEW_CAMERA', page.name), ('UPDATE', 'FILE_REFRESH', ''), ('DELETE', 'X', '')]:
            op = row.operator("sketch_mode.page", icon=icon, text=label)
            op.action, op.index = action, i


PAGE_CLASSES = (SketchPageObject, SketchPage, SKETCH_OT_page, SKETCH_OT_tag)
