"""Explicit, staged transitions between native meshes and the CAD graph."""
import base64
from collections import defaultdict
import sys

import bmesh
import bpy
from . import hierarchy as h
from .construction import is_measure, clear_selection

# Use an allowlist. User properties and Sketch-Engine settings must survive.
CAD_KEYS = """
is_sketch_model is_sketch_group is_sketch_mesh is_sketch_component
sketch_blob sketch_ctx_id sketch_rev sketch_kernel_uid sketch_obj_uid
sketch_component_def sketch_component_desc sketch_locked sketch_group_material
sketch_axes_custom sketch_axes_origin_local sketch_axes_x_local sketch_axes_y_local
sketch_dimension_selected sketch_dimension_styles sketch_leaders sketch_text_source
sketch_tag sketch_user_hidden blendsketch_section_clipped
""".split()
SCENE_KEYS = """
sketch_edit_history sketch_selected_guides blendsketch_edit_active
blendsketch_edit_group blendsketch_fade_enabled blendsketch_fade_strength
""".split()
ATTRS = ("sketch_edge_flags", "sketch_face_id")


def explicit_disable():
    """Only Preferences disable. Blender also unregisters on reload and exit."""
    caller = sys._getframe(1).f_back
    if caller is None:
        return False
    args = caller.f_locals
    return (caller.f_globals.get('__name__') == 'addon_utils'
            and caller.f_code.co_name == 'disable'
            and args.get('module_name') == __package__
            and args.get('default_set') is True
            and not args.get('refresh_handled', False))


def strip(owner, keys):
    for key in keys:
        if key in owner:
            del owner[key]


def _remove_attrs(mesh):
    for name in ATTRS:
        attr = mesh.attributes.get(name)
        if attr is not None:
            mesh.attributes.remove(attr)


def _planarize(mesh):
    """Only triangulate warped polygons. Leave all planar n-gons intact."""
    warped = [p.index for p in mesh.polygons if len(p.vertices) > 3 and any(
        abs((mesh.vertices[i].co - mesh.vertices[p.vertices[0]].co).dot(p.normal)) > 1e-5
        for i in p.vertices)]
    if not warped:
        return
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        bm.faces.ensure_lookup_table()
        bmesh.ops.triangulate(bm, faces=[bm.faces[i] for i in warped])
        bm.to_mesh(mesh)
        mesh.update()
    finally:
        bm.free()


def _import(mesh):
    if any(mesh.attributes.get(name) is not None for name in ATTRS):
        raise ValueError("Ya existen atributos reservados de BlendSketch")
    _planarize(mesh)
    # A smooth face does not soften a boundary, a sharp edge or a flat neighbour.
    uses = [0] * len(mesh.edges)
    smooth = [not edge.use_edge_sharp for edge in mesh.edges]
    polygons = []
    for face in mesh.polygons:
        polygons.append((list(face.vertices), face.material_index))
        for li in face.loop_indices:
            e = mesh.loops[li].edge_index
            uses[e] += 1
            smooth[e] &= face.use_smooth
    edges = [(e.vertices[0], e.vertices[1], smooth[e.index] and uses[e.index] == 2)
             for e in mesh.edges]
    # Keep Blender's original loops, UV layers and material slots until a CAD edit.
    for name, domain, values in (
        (ATTRS[0], 'EDGE', [int(e[2]) for e in edges]),
        (ATTRS[1], 'FACE', list(range(1, len(polygons)+1))),
    ):
        if values:
            attr = mesh.attributes.new(name, 'INT', domain)
            attr.data.foreach_set('value', values)
    return h.KERNEL.import_blender_mesh([tuple(v.co) for v in mesh.vertices], edges, polygons)


def _join_triangles(mesh):
    """Dissolve only generated diagonals inside a single simple CAD face."""
    flags = mesh.attributes.get(ATTRS[0])
    if not flags or not any(x.value & 2 for x in flags.data):
        return
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        ef = bm.edges.layers.int.get(ATTRS[0])
        fid = bm.faces.layers.int.get(ATTRS[1])
        if ef is None or fid is None:
            return
        counts = defaultdict(int)
        candidates = defaultdict(list)
        for face in bm.faces:
            counts[face[fid]] += 1
        for edge in bm.edges:
            if edge[ef] & 2 and edge.is_manifold:
                a, b = edge.link_faces
                if a[fid] == b[fid] and a.material_index == b.material_index:
                    candidates[a[fid]].append(edge)
        # A triangulated disk has F - 1 internal edges. Keep faces with holes
        # triangulated as Blender polygons cannot represent interior loops.
        edges = [e for key, group in candidates.items() if len(group) == counts[key]-1
                 for e in group]
        if edges:
            bmesh.ops.dissolve_edges(bm, edges=edges, use_verts=False)
            bm.to_mesh(mesh)
            mesh.update()
    finally:
        bm.free()


def _native(mesh, objects):
    source = objects[0]
    if any(o.get('blendsketch_section_clipped') for o in objects) or (
            source.data.as_pointer() in h._SECTION_CLIPS_BY_MESH):
        blob = source.data.get("sketch_blob") or source.get("sketch_blob")
        if not blob:
            raise ValueError("No se puede recuperar el modelo sin corte")
        # Never overwrite another instance's live (possibly clipped) mesh.
        cid = h.KERNEL.deserialize_context(base64.b64decode(blob, validate=True))
        try:
            h.write_mesh_buffers(mesh, cid, None)
        finally:
            h.KERNEL.discard_context(cid)
    _join_triangles(mesh)
    _remove_attrs(mesh)
    strip(mesh, CAD_KEYS)


def _retire_helper(obj):
    if not obj.is_editable or obj.type != 'EMPTY':
        return
    if obj.children or obj.animation_data or obj.constraints:
        strip(obj, ('is_sketch_measure', 'sketch_measure_index', 'is_sketch_section_plane',
                    'section_active', 'section_reversed', 'section_size'))
        obj.hide_select = False
    else:
        bpy.data.objects.remove(obj, do_unlink=True)


def convert(objects, to_cad):
    """Prepare every result before changing any original object or shared mesh."""
    groups = defaultdict(list)
    for obj in dict.fromkeys(objects):
        if obj.type != 'MESH' or h.is_sketch_object(obj) == to_cad:
            continue
        if not obj.is_editable or obj.override_library or obj.mode != 'OBJECT' or obj.data.is_editmode:
            raise ValueError(f"{obj.name} requiere una copia local editable en modo Objeto")
        if to_cad and any(key in block for block in (obj, obj.data) for key in CAD_KEYS):
            raise ValueError(f"{obj.name} ya tiene propiedades reservadas de BlendSketch")
        if to_cad and obj.data.shape_keys:
            raise ValueError(f"{obj.name} tiene claves de forma. Convierte una copia sin ellas")
        groups[obj.data].append(obj)
    if not groups:
        return 0
    prepared = {}
    contexts = {}
    assigned = []
    try:
        for original, peers in groups.items():
            result = original.copy()
            result.use_fake_user = False
            prepared[original] = result
            if to_cad:
                cid = _import(result)
                contexts[original] = cid
                blob = base64.b64encode(bytes(h.KERNEL.serialize_context(cid))).decode('ascii')
                result["sketch_blob"] = blob
            else:
                _native(result, peers)
        for original, peers in groups.items():
            for obj in peers:
                obj.data = prepared[original]
                assigned.append((obj, original))
        if to_cad:
            for original, peers in groups.items():
                cid = contexts[original]
                for obj in peers:
                    h._write_sync_metadata(obj, cid, h.KERNEL.kernel_uid(),
                                           h.KERNEL.context_revision(cid) or 1,
                                           obj.data["sketch_blob"])
                    h._ensure_group_uid(obj)
    except Exception:
        for obj, original in reversed(assigned):
            obj.data = original
            if to_cad:
                strip(obj, CAD_KEYS)
        for result in prepared.values():
            if not result.users:
                bpy.data.meshes.remove(result)
        for cid in contexts.values():
            h.KERNEL.discard_context(cid)
            h._CTX_BLOBS.pop(cid, None)
        raise

    for original, peers in groups.items():
        result = prepared[original]
        for obj in peers:
            obj.show_wire = False
            obj.show_all_edges = False
            if obj.display_type in {'WIRE', 'BOUNDS'}:
                obj.display_type = 'TEXTURED'
            if not to_cad:
                strip(obj, CAD_KEYS)
                for child in list(obj.children):
                    if is_measure(child) or h.is_sketch_section_plane(child):
                        _retire_helper(child)
        if not original.users:
            name = original.name
            key = original.as_pointer()
            h._SECTION_CLIPS_BY_MESH.pop(key, None)
            h._SECTION_CONFLICTS.pop(key, None)
            if not to_cad:
                cid = original.get("sketch_ctx_id")
                if (original.get("sketch_kernel_uid") == h.KERNEL.kernel_uid()
                        and h._CTX_MESH_OWNER.get(cid) == name):
                    h._CTX_MESH_OWNER.pop(cid, None)
                    h._CTX_BLOBS.pop(cid, None)
                    h.KERNEL.discard_context(cid)
            bpy.data.meshes.remove(original)
            result.name = name
        if to_cad:
            h._CTX_MESH_OWNER[contexts[original]] = result.name
    return len(assigned)


def disable_scene():
    """Restore whole meshes even when the current display is clipped."""
    batches = defaultdict(list)
    for obj in bpy.data.objects:
        if h.is_sketch_object(obj) and obj.is_editable and not obj.override_library:
            batches[obj.data].append(obj)
    if any(obj.mode != 'OBJECT' for peers in batches.values() for obj in peers) and bpy.ops.object.mode_set.poll():
        bpy.ops.object.mode_set(mode='OBJECT')
    failures = []
    for peers in batches.values():
        try:
            convert(peers, False)
        except Exception as exc:
            failures.append(f"{peers[0].name} ({exc})")
    if not failures:
        for obj in list(bpy.data.objects):
            if is_measure(obj) or h.is_sketch_section_plane(obj):
                _retire_helper(obj)
        for scene in bpy.data.scenes:
            if scene.is_editable:
                strip(scene, SCENE_KEYS)
    return failures


def _targets(context, to_cad):
    selected = [o for o in context.selected_objects if o.type == 'MESH'
                and h.is_sketch_object(o) != to_cad]
    if to_cad:
        return selected
    return list(dict.fromkeys(o for root in selected for o in h.iter_sketch_group_subtree(root)))


class _Convert:
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and any(
            o.type == 'MESH' and h.is_sketch_object(o) != cls.to_cad for o in context.selected_objects)

    def execute(self, context):
        objects = _targets(context, self.to_cad)
        if not objects:
            return {'CANCELLED'}
        if h.get_editing_context_object(context):
            h.exit_all_sketch_contexts(context)
        try:
            count = convert(objects, self.to_cad)
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        clear_selection(context)
        h.save_edit_history(context)
        self.report({'INFO'}, "Se convirtió un objeto" if count == 1 else f"Se convirtieron {count} objetos")
        return {'FINISHED'}


class SKETCH_OT_to_blender(_Convert, bpy.types.Operator):
    """Retira datos CAD, guías y cotas del grupo y sus subgrupos. Conserva la malla completa"""
    bl_idname = "sketch_mode.convert_to_blender"
    bl_label = "Convert to Blender Object"
    to_cad = False

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title="Convertir grupo y subgrupos a mallas",
            message="Se eliminarán el historial CAD, las guías, las cotas y los cortes propios.",
            confirm_text="Convertir")


class SKETCH_OT_to_blendsketch(_Convert, bpy.types.Operator):
    """Convierte la malla base en un grupo editable, sin aplicar modificadores"""
    bl_idname = "sketch_mode.convert_to_blendsketch"
    bl_label = "Convert to BlendSketch"
    to_cad = True


def draw_conversion(menu, context):
    if context.mode == 'OBJECT' and any(o.type == 'MESH' for o in context.selected_objects):
        menu.layout.separator()
        conversion_buttons(menu.layout, context)


def conversion_buttons(layout, context):
    for cls, icon in ((SKETCH_OT_to_blendsketch, 'OUTLINER_OB_MESH'), (SKETCH_OT_to_blender, 'MESH_DATA')):
        if cls.poll(context):
            row = layout.row()
            row.operator_context = 'INVOKE_DEFAULT'
            row.operator(cls.bl_idname, icon=icon)


CONVERSION_CLASSES = (SKETCH_OT_to_blender, SKETCH_OT_to_blendsketch)
