"""Test work planes with window-local input in a disposable profile."""
import os
from pathlib import Path
import traceback

import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector
from bl_ext.user_default.sketch_mode_core import hierarchy as h, viewport_overlay as overlay

profile = Path(os.environ["BLENDER_USER_RESOURCES"]).resolve()
assert (profile / ".blendsketch-qa").is_file()
assert Path(h.__file__).resolve().is_relative_to(profile)
assert not bpy.app.background and not bpy.data.filepath
ctx = bpy.context
kernel = h.KERNEL
window = ctx.window_manager.windows[0]
area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
region = next(r for r in area.regions if r.type == 'WINDOW')


def event(kind, value, xy, **mods):
    window.event_simulate(type=kind, value=value, x=round(xy[0]), y=round(xy[1]), **mods)


def key(kind, xy, **mods):
    event(kind, "PRESS", xy, **mods)
    mods.pop("unicode", None)
    event(kind, "RELEASE", xy, **mods)


def move(xy):
    event("MOUSEMOVE", "NOTHING", xy)


def run():
    from bl_ext.user_default.sketch_mode_core import workplane as wp
    print("WINDOW", window.x, window.y, window.width, window.height, flush=True)
    bpy.data.objects["Cube"].hide_set(True)
    assert not bpy.ops.sketch_mode.work_plane.poll()
    mesh = bpy.data.meshes.new("Inclined")
    mesh.from_pydata([(-2,-1,.5),(2,-1,.5),(2,1,1.5),(-2,1,1.5)],[],[(0,1,2,3)])
    mesh.update()
    native = bpy.data.objects.new("Roof",mesh)
    ctx.collection.objects.link(native)
    cid = kernel.create_context()
    obj = h.create_sketch_group_object(ctx, "K4", cid)
    h.enter_sketch_context(ctx, obj)
    ctx.preferences.view.smooth_view = 0
    bpy.ops.view3d.view_axis(type='TOP')
    rv = area.spaces.active.region_3d
    rv.view_location = (0,0,0)
    rv.view_distance = 10.
    state = overlay.OVERLAY_STATE
    area.tag_redraw()
    yield
    yield
    center = (region.x + region.width//2, region.y + region.height//2)
    def offset(x,y):
        return center[0]+x,center[1]+y
    def check_plane():
        verts = [obj.matrix_world @ v.co for v in obj.data.vertices]
        assert verts and all(abs(p.z-1-p.y*.5)<.0001 for p in verts), verts
    move(center)
    yield
    key('W',center,shift=True)
    yield
    print("PICK FACE", state.picking_plane, len(state.extra_3d_batches),flush=True)
    assert state.picking_plane and len(state.extra_3d_batches)==5
    key('R',center)
    yield
    key('LEFTMOUSE',center)
    yield
    plane = wp.current(obj)
    print("PLANE", plane, flush=True)
    assert plane and plane.label.endswith("Roof") and abs(plane[1].x)<.00001
    assert abs(plane[3].dot(Vector((0,-.5,1)).normalized()))>.99999
    assert not state.modal_active and kernel.context_stats(cid)==(0,0,0)
    # Cancel must leave the previous plane untouched.
    key('TAB',center)
    yield
    key('ONE',center)
    yield
    assert state.picking_plane
    key('X',center)
    yield
    key('ESC',center)
    yield
    assert wp.current(obj)==plane
    # Native face can be hidden after sampling. The locked frame is independent.
    native.hide_set(True)
    key("B",center)
    yield
    a = offset(-123,-83)
    move(a)
    yield
    key("LEFTMOUSE",a)
    yield
    assert state.modal_active
    for digit in ("TWO","COMMA","ONE","RET"):
        key(digit,a)
        yield
    print("RECT",kernel.context_stats(cid),flush=True)
    assert kernel.context_stats(cid)==(4,4,1)
    check_plane()
    lengths = sorted((obj.data.vertices[e.vertices[0]].co-obj.data.vertices[e.vertices[1]].co).length for e in obj.data.edges)
    assert all(abs(x-y)<1.e-4 for x,y in zip(lengths,[1,1,2,2])), lengths
    b = offset(120,40)
    key("C",b)
    yield
    move(b)
    yield
    key("LEFTMOUSE",b)
    yield
    key("ONE",b)
    key("RET",b)
    yield
    print("CIRCLE",kernel.context_stats(cid),flush=True)
    assert kernel.context_stats(cid)[2]==2
    check_plane()
    key("L",center)
    yield
    a,b = offset(5,70),offset(45,117)
    move(a)
    yield
    key("LEFTMOUSE",a)
    yield
    move(b)
    yield
    key("X",b)
    yield
    assert state.axis==1 and abs((state.current_pt-state.start_pt).x)<.0001
    key("LEFTMOUSE",b)
    yield
    key("ESC",b)
    yield
    check_plane()
    assert wp.current(obj)==plane
    # Pick a CAD face after releasing and check the three-point workflow.
    key("W",center,shift=True)
    yield
    key("BACK_SPACE",center)
    yield
    assert wp.current(obj) is None
    corners = [obj.matrix_world @ v.co for v in list(obj.data.vertices)[:4]]
    def pixel(p):
        xy=location_3d_to_region_2d(region,rv,p)
        return (region.x+round(xy.x),region.y+round(xy.y))
    mid=pixel(sum(corners,Vector())/4)
    move(mid)
    yield
    key("W",mid,shift=True)
    yield
    key("LEFTMOUSE",mid)
    yield
    print("CAD",wp.current(obj),flush=True)
    assert wp.current(obj) and abs(wp.current(obj)[3].dot(plane[3]))>.9999
    key("W",mid,shift=True)
    yield
    key("T",mid)
    yield
    for p in corners[:3]:
        move(pixel(p))
        yield
        key("LEFTMOUSE",pixel(p))
        yield
    f=wp.current(obj)
    print("THREE",f,flush=True)
    assert f and f.label=="Tres puntos" and abs(f[3].dot(plane[3]))>.9999
    assert (f.hit_world-corners[0]).length<.0001
    key("W",mid,shift=True)
    yield
    key("Z",mid)
    yield
    key("RET",mid)
    yield
    assert wp.current(obj).normal_world.z>.99999
    h.exit_all_sketch_contexts(ctx)
    assert wp.current(obj) is None
    assert not bpy.ops.sketch_mode.work_plane.poll()
    print("PASS K4 Shift+W, Tab, native and CAD face, rotate, cancel, exact rectangle, circle, line, axes, three points and release",flush=True)


steps = run()


def tick():
    try:
        with ctx.temp_override(window=window, area=area, region=region):
            next(steps)
        return 0.27
    except StopIteration:
        print("BLENDSKETCH VIEWPORT PASS", flush=True)
    except Exception:
        traceback.print_exc()
        print("BLENDSKETCH VIEWPORT FAIL", flush=True)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(tick, first_interval=1.0)
