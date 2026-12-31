"""K4. Work plane lifecycle in an isolated factory scene."""
from pathlib import Path
import sys
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import shortcuts as keys, hierarchy as h

ctx = bpy.context
k = h.KERNEL
ops = bpy.ops.sketch_mode


from mathutils import Matrix, Vector
from blender_addon import workplane as wp


def run():
    assert not ops.work_plane.poll()
    assert keys.get_shortcut_binding("work_plane") == ("W", False, True, False, True)
    obj, cid = h.get_or_create_sketch_object(ctx)
    assert ops.work_plane.poll()
    obj.matrix_world = Matrix.Rotation(.6, 4, 'Z') @ Matrix.Diagonal(Vector((2.,.4,1.3,1.)))
    ctx.view_layer.update()
    k.add_polyline(cid, [[-1,-1,0],[1,-1,0],[1,1,0],[-1,1,0]],True)
    k.select_all(cid, True)
    h.sync_rust_to_blender_mesh(obj, cid)
    old = bytes(k.serialize_context(cid)), k.get_selection_snapshot(cid), k.context_revision(cid)
    axes = h.get_working_axes_matrix(ctx, obj)
    o = Vector((.2,.5,1.))
    u = Vector((1,0,.5))
    v = Vector((0,1,.1))
    assert wp.frame(o,u,u*3,"Invalid") is None
    f = wp.frame(o,u,v,"Test")
    wp.activate(obj, f)
    p = wp.current(obj)
    assert all((p[i]-f[i]).length < 1.e-5 for i in range(4))
    assert abs(wp.turn(p,1)[1].dot(p[1])) < 1.e-6
    assert (wp.turn(p,4)[1]-p[1]).length < 1.e-6
    assert axes == h.get_working_axes_matrix(ctx,obj)
    assert old == (bytes(k.serialize_context(cid)), k.get_selection_snapshot(cid), k.context_revision(cid))
    other = h.make_component_instance(ctx,obj)
    assert wp.current(other) is None
    obj.location += Vector((4.,3.,2.))
    ctx.view_layer.update()
    assert (wp.current(obj)[0]-o-Vector((4,3,2))).length < 1.e-5
    h.exit_sketch_context(ctx)
    assert wp.current(obj) is None
    assert not ops.work_plane.poll()
    print("PASS K4 temporary frame, scale, rotation, instances, axes, scope and SKM8")


addon.register()
try:
    area = next(a for a in ctx.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with ctx.temp_override(area=area, region=region):
        run()
finally:
    addon.unregister()
