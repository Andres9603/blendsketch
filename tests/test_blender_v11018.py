"""L5. Run in a disposable Blender profile. Append -- --stub for RNA-only QA."""
import sys
import types
import tempfile
from pathlib import Path

import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
stub = '--stub' in sys.argv
if stub:
    from unittest.mock import MagicMock
    module = types.ModuleType('blender_addon.sketch_core')
    module.SketchKernel = MagicMock
    sys.modules[module.__name__] = module
import blender_addon as addon
from blender_addon import hierarchy as h, conversion as cv, construction

ctx, k, ops = bpy.context, h.KERNEL, bpy.ops.sketch_mode
if stub:
    k.kernel_uid.return_value = 65
    k.context_revision.return_value = 1
    k.import_blender_mesh.side_effect = iter(range(1, 100))
    k.serialize_context.return_value = b'whole'
    k.deserialize_context.return_value = 200
    k.export_mesh_ex.return_value = (
        [0.,0.,0., 2.,0.,0., 2.,2.,0., 0.,2.,0.],
        [0,1, 1,2, 2,3, 3,0, 0,2], [0,0,0,0,2],
        [0,1,2, 0,2,3], [0,1,4, 4,2,3], [1,1], [1,1],
        [0.,0.,1.,0.,1.,1.,0.,0.,1.,1.,0.,1.])


def make(name, warped=False):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(0,0,0),(2,0,0),(2,2,int(warped)),(0,2,0)], [], [(0,1,2,3)])
    mesh.update()
    mesh.materials.append(bpy.data.materials.new('Base'))
    mesh.materials.append(bpy.data.materials.new('Tile'))
    mesh.polygons[0].material_index = 1
    mesh.uv_layers.new(name="Original")
    obj = bpy.data.objects.new(name, mesh)
    ctx.collection.objects.link(obj)
    obj['sketch_private_note'] = 'keep'
    return obj


def select(*objs):
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs:
        o.select_set(True)
    ctx.view_layer.objects.active = objs[0]


def native(o):
    assert not h.is_sketch_object(o)
    assert not any(key in block for key in cv.CAD_KEYS for block in (o, o.data))
    assert not any(o.data.attributes.get(n) for n in cv.ATTRS)
    assert not o.show_wire and o.display_type == 'TEXTURED'
    assert o['sketch_private_note'] == 'keep'


def run():
    a = make('Source')
    a.location = (4,2,1)
    a.scale = (2,3,1)
    mat = a.data.materials[1]
    b, outside = a.copy(), a.copy()
    ctx.collection.objects.link(b)
    ctx.collection.objects.link(outside)
    old = a.data
    select(a, b)
    assert ops.convert_to_blendsketch() == {'FINISHED'}
    assert a.data == b.data and outside.data == old != a.data
    assert not h.is_sketch_object(outside)
    assert a.data.materials[1] == mat and a.data.uv_layers.get("Original")
    assert a.data.polygons[0].material_index == 1 and a["sketch_blob"] == b.data["sketch_blob"]
    assert a['sketch_obj_uid'] != b['sketch_obj_uid']
    cid = h.ensure_sketch_context(a)
    if not stub:
        assert k.context_stats(cid) == (4,4,1)
        assert k.export_mesh_ex(cid, None)[6] == [1,1]
    select(a)
    assert ops.convert_to_blender() == {'FINISHED'}
    native(a)
    assert h.is_sketch_object(b) and a.data != b.data
    assert a.data.materials[1] == mat and tuple(a.location) == (4,2,1)
    print("PASS L5 partial selection, shared data, transforms, UV, materials")

    smooth = make('Smooth', True)
    smooth.data.polygons[0].use_smooth = True
    cv.convert([smooth], True)
    assert sum(x.value for x in smooth.data.attributes["sketch_edge_flags"].data) == 1
    cv.convert([smooth], False)
    next(e for e in smooth.data.edges if not e.is_loose and
         abs(e.vertices[0]-e.vertices[1]) == 2).use_edge_sharp = True
    cv.convert([smooth], True)
    assert sum(x.value for x in smooth.data.attributes["sketch_edge_flags"].data) == 0
    cv.convert([smooth], False)
    print("PASS L5 smooth internal edge, hard boundary and explicit sharp edge")

    warped = make('Warped', True)
    cv.convert([warped], True)
    assert len(warped.data.polygons) == 2
    assert sum(x.value for x in warped.data.attributes["sketch_edge_flags"].data) == 0
    warped.parent = b
    locked = make('Shapes')
    locked.shape_key_add(name='Basis')
    try:
        cv.convert([a, locked], True)
        raise AssertionError("Expected shape key protection")
    except ValueError:
        native(a)
    conflict = make('Conflict')
    conflict.data.attributes.new("sketch_edge_flags", 'INT', 'EDGE')
    prior, n = a.data, len(bpy.data.meshes)
    try:
        cv.convert([a, conflict], True)
        raise AssertionError("Expected attribute conflict")
    except ValueError:
        assert a.data == prior and n == len(bpy.data.meshes)
        native(a)
    print("PASS L5 warped n-gon, shape keys, atomic failure")

    cut = bpy.data.objects.new('Section', None)
    ctx.collection.objects.link(cut)
    cut.parent = b
    cut['is_sketch_section_plane'] = True
    cut['section_active'] = False
    construction.sync_measures(b, [((0,0,0),(1,0,0),(0,1,0))])
    select(b)
    # Even if a section hides the entire group, a missing graph must never
    # replace the full CAD model with an empty native mesh.
    blob = b.data['sketch_blob']
    del b.data['sketch_blob']
    del b['sketch_blob']
    b['blendsketch_section_clipped'] = True
    try:
        cv.convert([b], False)
        raise AssertionError("Expected a missing graph to fail")
    except ValueError:
        assert h.is_sketch_object(b) and len(b.data.vertices) == 4
    b.data['sketch_blob'] = b['sketch_blob'] = blob
    b.data.clear_geometry()
    b['blendsketch_section_clipped'] = True
    assert ops.convert_to_blender() == {'FINISHED'}
    native(b)
    native(warped)
    assert warped.parent == b and list(b.children) == [warped]
    assert len(b.data.vertices) == 4 and len(b.data.polygons) == 1
    assert b.data.materials[1] == mat and b.data.polygons[0].material_index == 1
    assert len(b.data.edges) == 4
    if stub:
        k.export_mesh_ex.assert_called_with(200, None)
    print("PASS L5 uncut export, diagonal removal, hierarchy and helpers")

    select(a)
    assert ops.convert_to_blendsketch() == {'FINISHED'}
    addon.unregister()
    assert h.is_sketch_object(a), "Reload must preserve CAD"
    addon.register()
    addon.__addon_enabled__ = True
    a.show_wire = True
    a.display_type = 'WIRE'
    assert bpy.ops.preferences.addon_disable(module=addon.__name__) == {'FINISHED'}
    native(a)
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(a.data)
    for v in bm.verts:
        v.co.z += 3
    bmesh.update_edit_mesh(a.data)
    bpy.ops.object.mode_set(mode='OBJECT')
    name = a.name
    with tempfile.TemporaryDirectory() as tmp:
        saved = str(Path(tmp) / "native.blend")
        bpy.ops.wm.save_as_mainfile(filepath=saved)
        addon.register()
        bpy.ops.wm.open_mainfile(filepath=saved)
    a = bpy.data.objects[name]
    native(a)
    assert all(v.co.z == 3 for v in a.data.vertices)
    print("PASS L5 reload vs Preferences disable, native Edit Mode, save, reactivation and reload",
          "(stub)" if stub else "(Rust)")


addon.register()
try:
    run()
finally:
    if hasattr(bpy.types.Scene, 'sketch_snaps'):
        addon.unregister()
