"""I6c. Repetición desde el estado de Undo, incluyendo raíces nuevas y mallas vinculadas."""
from pathlib import Path
import math
import sys
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import hierarchy as h, entity_info
from blender_addon.curve_history import source

ctx, k, ops = bpy.context, h.KERNEL, bpy.ops.sketch_mode
ok, cancel = {'FINISHED'}, {'CANCELLED'}
circle = dict(kind="circle", center=[0,0,0], direction=[0,1,0], normal=[0,0,1])


def setup(name):
    h.exit_all_sketch_contexts(ctx)
    obj = h.create_sketch_group_object(ctx, name, k.create_context())
    h.enter_sketch_context(ctx, obj)
    return obj, h.ensure_sketch_context(obj)


def undo(name):
    bpy.ops.ed.undo_push(message="Resultado")
    assert bpy.ops.ed.undo() == ok
    obj = bpy.data.objects[name]
    return obj, h.ensure_sketch_context(obj)


def points(obj):
    assert not obj.data.validate()
    return sorted(tuple(round(v, 5) for v in vert.co) for vert in obj.data.vertices)


def circles():
    for polygon in (False, True):
        obj, cid = setup("Polygon" if polygon else "Circle")
        name = obj.name
        linked = h.make_component_instance(ctx, obj).name
        token = source(obj, cid, **circle, polygon=polygon)
        bpy.ops.ed.undo_push(message="Base")
        for radius, segments in ((1,12),(2,24),(3,16),(3,16)):
            assert ops.draw_circle(operation_source=token, radius=radius, segments=segments) == ok
            assert k.context_stats(cid) == (segments,segments,1)
            assert obj.data == bpy.data.objects[linked].data
            assert (0,radius,0) in points(obj)
            assert all(abs(v.co.length-radius)<1e-5 for v in obj.data.vertices)
            # Direct insertion also checks the serialized smooth/hard curve flags.
            direct = k.create_context()
            ring = k.preview_circle([0,0,0], [0,radius,0], [0,0,1], segments)[0]
            k.add_curve_polyline(direct, [list(Vector(v)) for v in ring], True, [0,0,0], not polygon)
            assert bytes(k.serialize_context(direct)) == bytes(k.serialize_context(cid))
            k.restore_selection_snapshot(cid, [], [1])
            curve = k.entity_info(cid, entity_info.matrix(obj))[3]
            assert curve and curve[1] == segments, curve
            before = bytes(k.serialize_context(cid))
            assert ops.draw_circle(operation_source=token, radius=5) == cancel
            assert before == bytes(k.serialize_context(cid))
            obj, cid = undo(name)
            assert k.context_stats(cid)==(0,0,0)
        obj.location.x += 1
        assert ops.draw_circle(operation_source=token, radius=1) == cancel
        obj.location.x -= 1
        setup("Other")
        assert ops.draw_circle(operation_source=token, radius=1) == cancel


def arcs():
    for op in (ops.draw_arc, ops.draw_arc_3pt):
        for side in (1,-1):
            obj, cid = setup("Arc")
            name = obj.name
            token = source(obj,cid,kind="chord",start=[-1,0,0],end=[1,0,0],
                           via=[0,side,0],center=[0,0,0])
            bpy.ops.ed.undo_push(message="Arco")
            original = bytes(k.serialize_context(cid))
            assert op(operation_source=token,radius=.9,segments=8)==cancel
            assert bytes(k.serialize_context(cid))==original
            for radius, segments in ((1,8),(2,12),(3,16)):
                assert op(operation_source=token,radius=radius,segments=segments)==ok
                pts=points(obj)
                assert len(pts)==segments+1 and (-1,0,0) in pts and (1,0,0) in pts
                assert all(y*side>=0 for x,y,z in pts)
                assert abs(max(abs(y) for x,y,z in pts) - (radius-math.sqrt(radius**2-1))) < 1e-5
                height = side * (radius - math.sqrt(radius**2 - 1))
                expected = k.preview_three_point_arc([-1,0,0], [0,height,0], [1,0,0], segments)[0]
                for x,y,z in expected:
                    assert min(math.dist((x,y,z), pt) for pt in pts) < 1e-5
                obj,cid=undo(name)
    obj,cid=setup("Sector")
    token=source(obj,cid,kind="center",center=[0,0,0],normal=[0,0,-1],direction=[1,0,0])
    bpy.ops.ed.undo_push(message="Centro")
    for sweep, pie, stats in [(math.pi/2,False,(13,12,0)),(-math.pi/2,True,(14,14,1)),(math.tau,True,(12,12,1))]:
        assert ops.draw_arc_center(operation_source=token,radius=2,segments=12,sweep=sweep,pie_close=pie)==ok
        assert k.context_stats(cid)==stats,k.context_stats(cid)
        if abs(sweep)<math.tau:
            assert (0,-2 if sweep>0 else 2,0) in points(obj)
        obj,cid=undo("Sector")


def bevel():
    obj,cid=setup("Prism")
    k.add_polyline(cid, [[0,0,0],[2,0,0],[2,1,0],[0,1,0]], True)
    k.push_pull(cid,1,1.)
    h.sync_rust_to_blender_mesh(obj,cid)
    k.restore_selection_snapshot(cid,[],[1])
    h.save_edit_history(ctx)
    token=source(obj,cid)
    before=bytes(k.serialize_context(cid))
    bpy.ops.ed.undo_push(message="Prisma")
    for seg in (1,4,8):
        k.clear_selection(cid)
        assert ops.bevel_edges(operation_source=token,size=.1,segments=seg)==ok
        assert k.context_stats(cid)[2]==6+seg
        final=points(obj)
        obj,cid=undo("Prism")
        assert bytes(k.serialize_context(cid))==before
    assert ops.bevel_edges(operation_source=token,size=5,segments=4)==cancel
    assert bytes(k.serialize_context(cid))==before
    assert ops.bevel_edges(size=.1,segments=8)==ok
    assert points(obj)==final
    obj,cid=undo("Prism")
    assert bpy.ops.ed.redo()==ok
    assert points(bpy.data.objects["Prism"])==final


def first_stroke():
    h.exit_all_sketch_contexts(ctx)
    bpy.ops.ed.undo_push(message="Escena")
    obj,cid=h.get_or_create_sketch_object(ctx,origin_hint=Vector((0,0,0)))
    token=source(obj,cid,fresh=True,**circle)
    assert ops.draw_circle(operation_source=token,radius=1,segments=6)==ok
    bpy.ops.ed.undo_push(message="Primera figura")
    assert bpy.ops.ed.undo()==ok
    assert h.get_editing_context_object(ctx) is None
    assert ops.draw_circle(operation_source=token,radius=2,segments=16)==ok
    obj=h.get_editing_context_object(ctx)
    assert len(points(obj))==16 and (0,2,0) in points(obj)


addon.register()
try:
    circles()
    arcs()
    bevel()
    first_stroke()
finally:
    addon.unregister()
print("I6c V1.9.2 PASSED")
