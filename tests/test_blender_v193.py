"""Updating a child must not reuse the parent's stale evaluated matrix after Undo."""
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import hierarchy as h
from blender_addon.transform_history import capture_transform


def assert_matrix(actual, expected):
    assert max(abs(a-b) for row, ref in zip(actual, expected)
               for a, b in zip(row, ref)) < 1e-5, (actual, expected)


def run():
    ctx, k = bpy.context, h.KERNEL
    parent = h.create_sketch_group_object(ctx, "Parent193", k.create_context())
    h.enter_sketch_context(ctx, parent)
    cid = k.create_context()
    k.add_polyline(cid, [[-1,-1,0],[1,-1,0],[1,1,0],[-1,1,0]], True)
    k.push_pull(cid, 1, 2.)
    child = h.create_sketch_group_object(ctx, "Child193", cid, parent_obj=parent)
    child.matrix_parent_inverse = Matrix.Translation((0.5,-0.2,0))
    ctx.view_layer.update()
    # As during F9, the parent's channels are restored before the depsgraph is evaluated.
    parent.location = (3,2,1)
    parent.rotation_euler.z = .38
    original = h.get_effective_world_matrix(child)
    assert abs(parent.matrix_world.to_euler().z) < 1e-5
    h.set_object_world_matrix(child, original)
    assert_matrix(h.get_effective_world_matrix(child), original)
    token = capture_transform(child, False, center=[0,0,1], half=[1,1,1], grip=[1,0,0])
    assert bpy.ops.sketch_mode.scale_cage(operation_source=token, factor=2) == {'FINISHED'}
    ctx.view_layer.update()
    expected = original @ Matrix.Translation((1,0,0)) @ Matrix.Diagonal((2,1,1,1))
    assert_matrix(child.matrix_world, expected)
    assert_matrix(h.get_effective_world_matrix(child), expected)
    assert (child.matrix_world @ Vector((-1,0,1)) - original @ Vector((-1,0,1))).length < 1e-5


addon.register()
try:
    run()
finally:
    addon.unregister()
print("V1.9.3 ROTATED PARENT PASSED")
