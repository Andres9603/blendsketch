"""L4 integration with Blender and the compiled sketch_core from this source."""
from pathlib import Path
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import hierarchy as h
from blender_addon.curve_history import source

ctx, k, ops = bpy.context, h.KERNEL, bpy.ops.sketch_mode


def run():
    assert ctx.scene.sketch_snaps.selection_shape == 'BOX'
    root = h.create_sketch_group_object(ctx, "Root", k.create_context())
    obj = h.create_sketch_group_object(ctx, "Diameter", k.create_context(), parent_obj=root)
    assert h.enter_sketch_context(ctx, obj)
    cid = h.ensure_sketch_context(obj)
    token = source(obj, cid, kind="circle", center=[1,2,0], direction=[1,0,0],
                   normal=[0,0,1], two_point=True, polygon=False)
    assert ops.draw_circle(operation_source=token, two_point=True, diameter=2, segments=16) == {'FINISHED'}
    assert k.context_stats(cid) == (16,16,1)
    assert any((v.co-Vector((1,2,0))).length < 1e-5 for v in obj.data.vertices)
    assert any((v.co-Vector((3,2,0))).length < 1e-5 for v in obj.data.vertices)
    raw = bytes(k.serialize_context(cid))
    targets = k.stroke_targets(cid, False, False, [])
    assert len(targets) == 17 and len(k.stroke_targets(cid, True, False, [])) == 16
    assert len(k.stroke_targets(cid, True, False, [([2.1,0,0],[1,0,0])])) == 7
    assert bytes(k.serialize_context(cid)) == raw
    assert h.exit_sketch_context(ctx)
    assert obj.select_get()
    assert ops.flip_planes(axis='X', linked=True, plane_offset=2.) == {'FINISHED'}
    linked = ctx.active_object
    assert linked != obj and linked.data == obj.data and linked.parent == root
    assert h.ensure_sketch_context(linked) == cid
    assert bytes(k.serialize_context(cid)) == raw
    assert h.get_effective_world_matrix(linked).to_3x3().determinant() < 0
    assert ops.flip_planes(axis='X', linked=False, copy_mode=True) == {'FINISHED'}
    assert ctx.active_object.data != obj.data
    assert bytes(k.serialize_context(cid)) == raw
    print("PASS L4 diameter, stroke candidates, clipped controls, linked and independent Mirror")


addon.register()
try:
    run()
finally:
    addon.unregister()
