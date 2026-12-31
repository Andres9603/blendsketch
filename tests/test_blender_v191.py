"""F9 transforms on geometry, linked data and nested groups (Blender background)."""
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import hierarchy as h
from blender_addon.transform_history import capture_transform

ctx, ops, k = bpy.context, bpy.ops.sketch_mode, h.KERNEL
ok, cancel = {'FINISHED'}, {'CANCELLED'}


def rectangle(name, parent=None):
    cid = k.create_context()
    k.add_polyline(cid, [(1,0,0), (3,0,0), (3,1,0), (1,1,0)], True)
    return h.create_sketch_group_object(ctx, name, cid, parent_obj=parent)


def bounds(name, lo, hi):
    obj = bpy.data.objects[name]
    actual = k.graph_bounds(h.ensure_sketch_context(obj))
    assert all((Vector(a)-Vector(b)).length < 1e-5 for a,b in zip(actual,(lo,hi))), actual
    assert not obj.data.validate()


def undo():
    bpy.ops.ed.undo_push(message="Reajuste")
    assert bpy.ops.ed.undo() == ok


def geometry():
    obj = rectangle("Geometry")
    linked = h.make_component_instance(ctx, obj)
    linked.name = "Linked"
    h.enter_sketch_context(ctx, obj)
    cid = h.ensure_sketch_context(obj)
    k.select_all(cid, True)
    h.save_edit_history(ctx)
    move = capture_transform(obj, True, base=[4,5,6], pick=None)
    scale = capture_transform(obj, True)
    cage = capture_transform(obj, True, center=[2,.5,0], half=[1,.5,0], grip=[1,0,0])
    bpy.ops.ed.undo_push(message="Original")
    for dist in (1., 2., -3.):
        assert ops.move_array(operation_source=move, displacement=(dist,0,0)) == ok
        bounds("Geometry", (1+dist,0,0), (3+dist,1,0))
        bounds("Linked", (1+dist,0,0), (3+dist,1,0))
        assert ops.move_array(operation_source=move, displacement=(1,0,0)) == cancel
        undo()
    assert ops.move_array(operation_source=move, displacement=(9,0,0), copy_mode=True,
                          array_count=3, array_mode='DIV') == ok
    bounds("Geometry",(1,0,0),(12,1,0))
    assert len(bpy.data.objects["Geometry"].data.vertices) == 16
    undo()
    for angle, axis, lo, hi in [
        (math.pi/2,(0,0,2),(1,0,0),(2,2,0)),
        (math.pi,(0,0,1),(1,0,0),(3,1,0)),
        (math.pi/2,(1,0,0),(1,.5,-.5),(3,.5,.5)),
    ]:
        pivot = (2,.5,0) if axis != (0,0,2) else (1.5,.5,0)
        assert ops.rotate_array(operation_source=scale, angle=angle, pivot=pivot, rotation_axis=axis) == ok
        bounds("Geometry", lo, hi)
        undo()
    assert ops.rotate_array(operation_source=scale, angle=math.pi/2, pivot=(0,0,0),
                            copy_mode=True, array_count=3, array_mode='MUL') == ok
    bounds("Geometry",(-3,-3,0),(3,3,0))
    undo()
    for factor in (2.,3.,.5):
        assert ops.scale_selection(operation_source=scale, factor=factor, axis_mode='X', pivot=(2,.5,0)) == ok
        bounds("Geometry",(2-factor,0,0),(2+factor,1,0))
        undo()
    assert ops.scale_selection(operation_source=scale, factor=2, axis_mode='CUSTOM',
                               direction=(0,1,0), pivot=(2,.5,0)) == ok
    bounds("Geometry",(1,-.5,0),(3,1.5,0))
    undo()
    assert ops.scale_cage(operation_source=cage, factor=2) == ok
    bounds("Geometry",(1,0,0),(5,1,0))
    undo()
    assert ops.scale_cage(operation_source=cage, factor=3, center_pivot=True, shift_held=True) == ok
    bounds("Geometry",(-1,-1,0),(5,2,0))
    undo()
    assert ops.scale_selection(operation_source=scale, factor=0, axis_mode='UNIFORME', pivot=(2,.5,1)) == ok
    bounds("Geometry",(1,0,1),(3,1,1))
    undo()
    assert ops.rotate_array(operation_source=scale, angle=1, rotation_axis=(0,0,0)) == cancel
    bounds("Geometry",(1,0,0),(3,1,0))
    h.exit_all_sketch_contexts(ctx)


def groups():
    parent = rectangle("Parent")
    h.enter_sketch_context(ctx, parent)
    child = rectangle("Nested", parent)
    h.set_object_world_matrix(parent, Matrix.Translation((10,2,0)) @ Matrix.Rotation(math.pi/2,4,'Z'))
    h.set_object_world_matrix(child, Matrix.Translation((12,2,0)))
    rectangle("Inner", child)
    ctx.view_layer.update()
    token = capture_transform(child, False, base=[0,0,0], pick=None)
    bpy.ops.ed.undo_push(message="Subgrupo")
    for mode, count, step in [('MUL',3,6.), ('DIV',2,3.)]:
        assert ops.move_array(operation_source=token, displacement=(6,0,0), copy_mode=True,
                              array_count=count, array_mode=mode) == ok
        original = bpy.data.objects["Nested"]
        siblings = sorted(original.parent.children, key=lambda o:o.matrix_world.translation.x)
        assert len(siblings)==count+1
        for i, item in enumerate(siblings):
            assert (item.data == original.data) == (i == 0) and len(item.children)==1
            assert (item.children[0].data == original.children[0].data) == (i == 0)
            assert (item.matrix_world.translation - Vector((12+step*i,2,0))).length < 1e-5
        undo()
    assert ops.rotate_array(operation_source=token, pivot=(10,2,0), rotation_axis=(0,0,1),
                            angle=math.pi, copy_mode=True, array_count=2, array_mode='DIV') == ok
    places = {tuple(round(x,4) for x in o.matrix_world.translation) for o in bpy.data.objects["Parent"].children}
    assert len({o.data for o in bpy.data.objects["Parent"].children}) == 3
    assert places == {(12,2,0),(10,4,0),(8,2,0)}, places
    undo()
    assert ops.scale_selection(operation_source=token, factor=2, pivot=(10,2,0), axis_mode='X') == ok
    assert abs(bpy.data.objects["Nested"].matrix_world.translation.x - 14) < 1e-5
    assert ops.scale_selection(operation_source=token, factor=3) == cancel
    undo()
    h.exit_all_sketch_contexts(ctx)
    assert ops.move_array(operation_source=token, displacement=(1,0,0)) == cancel


addon.register()
try:
    geometry()
    groups()
finally:
    addon.unregister()
print("V1.9.1 F9 geometry, nested groups, shared meshes and arrays PASSED")
