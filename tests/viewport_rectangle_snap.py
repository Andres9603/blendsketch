"""Test K11 preview and committed vertices with window-local input in a disposable profile."""
import os
from pathlib import Path
import traceback

import bpy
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
    print("WINDOW", window.x, window.y, window.width, window.height, flush=True)
    bpy.data.objects["Cube"].hide_set(True)
    cid = kernel.create_context()
    obj = h.create_sketch_group_object(ctx, "K11", cid)
    h.enter_sketch_context(ctx, obj)
    ctx.preferences.view.smooth_view = 0
    bpy.ops.view3d.view_axis(type='TOP')
    rv = area.spaces.active.region_3d
    rv.view_location = (0,0,0)
    rv.view_distance = 9.
    area.tag_redraw()
    yield
    yield
    state = overlay.OVERLAY_STATE
    settings = ctx.scene.sketch_snaps
    center = (region.x + region.width//2, region.y + region.height//2)
    tip = (center[0]+120,center[1]+70)
    from bpy_extras.view3d_utils import region_2d_to_location_3d, location_3d_to_region_2d
    from bl_ext.user_default.sketch_mode_core.operators import snap

    def point(xy, z):
        result = region_2d_to_location_3d(region, rv, (xy[0]-region.x, xy[1]-region.y), Vector((0,0,z)))
        result.z = z
        return result

    def location(p):
        xy = location_3d_to_region_2d(region, rv, p)
        return (round(xy.x + region.x), round(xy.y + region.y))

    def expect(xy, kind="NONE"):
        assert state.modal_active and state.hover_visible
        actual = location(state.current_pt)
        print("CORNER", actual, state.snap_kind, state.label, round(state.current_pt.z,5), flush=True)
        assert abs(state.current_pt.z-1) < 1.e-5
        assert actual == xy and state.snap_kind == kind, (actual, xy, kind)

    start = (center[0]-120, center[1]-110)
    end = (start[0]+240, start[1]+150)
    ref = (start[0]+190, start[1]+135)
    back, guide = kernel.create_context(), kernel.create_context()
    rear = h.create_sketch_group_object(ctx, "Back", back)
    reference = h.create_sketch_group_object(ctx, "Same plane", guide)
    kernel.add_polyline(cid, [[-8,-8,1],[8,-8,1],[8,8,1],[-8,8,1]], True)
    kernel.add_polyline(back, [list(point(start,0)), list(point(end,0))], False)
    kernel.add_polyline(guide, [list(point(ref,1)), list(point((ref[0],ref[1]+50),1))], False)
    for group, group_id in [(rear, back), (reference, guide), (obj, cid)]:
        h.sync_rust_to_blender_mesh(group, group_id)
    ctx.view_layer.update()
    h.enter_sketch_context(ctx, obj)
    yield
    yield
    move(center)
    key("B", center)
    yield
    move(start)
    yield
    yield
    xy = (start[0]-region.x,start[1]-region.y)
    generic = snap.solve_drawing_snap(ctx,*xy,obj=obj)
    hover = snap.solve_drawing_snap(ctx,*xy,obj=obj,rectangle=True)
    print("FIRST", generic.snap_kind, list(generic.world_pos), hover.snap_kind, list(hover.world_pos), flush=True)
    assert generic.snap_kind == 'ENDPOINT' and abs(generic.world_pos[2]) < 1.e-5
    assert hover.snap_kind == 'ON_FACE' and abs(hover.world_pos[2]-1) < 1.e-5
    key("LEFTMOUSE", start)
    yield
    move(end)
    yield
    expect(end)
    assert location(state.extra_3d_batches[0][0][0]) == start
    near = (ref[0]+4, ref[1]-1)
    far = (ref[0]+9, ref[1]-1)
    move(far)
    yield
    expect(far)
    move(near)
    yield
    expect(ref, 'ENDPOINT')
    event("LEFT_ALT","PRESS",near,alt=True)
    yield
    expect(near)
    event("LEFT_ALT","RELEASE",near)
    yield
    expect(ref,'ENDPOINT')
    settings.rectangle_snap_px = 0
    move((near[0]-1,near[1]))
    yield
    expect((near[0]-1,near[1]))
    settings.rectangle_snap_px = 6
    wide = (start[0]+211,start[1]+205)
    move(wide)
    yield
    expect(wide)
    event("LEFT_CTRL", "PRESS", wide, ctrl=True)
    yield
    a, _, b, _ = state.extra_3d_batches[0][0][::2]
    assert location((a+b)*.5) == start and location(b) == wide
    event("LEFT_CTRL", "RELEASE", wide)
    yield
    key("LEFT_CTRL", wide)
    yield
    assert state.label != 'Cuadrado'
    event('LEFT_SHIFT','PRESS',wide,shift=True)
    yield
    expect((start[0]+211,start[1]+211))
    assert state.label == 'Cuadrado'
    event('LEFT_SHIFT','RELEASE',wide)
    yield
    expect(wide)
    almost = (start[0]+210,start[1]+208)
    move(almost)
    yield
    assert state.label=='Cuadrado', state.label
    event("LEFT_ALT","PRESS",almost,alt=True)
    yield
    expect(almost)
    event("LEFT_ALT","RELEASE",almost)
    yield
    move(end)
    yield
    expect(end)
    corners = list(state.extra_3d_batches[0][0][::2])
    key("LEFTMOUSE",end)
    yield
    yield
    assert not state.modal_active
    vertices = [obj.matrix_world @ v.co for v in obj.data.vertices]
    for corner in corners:
        assert any((v-corner).length < 1.e-5 for v in vertices), (corner, vertices)
    assert all(abs(v.z-1)<1.e-5 for v in vertices)
    print("PASS K11 rectangle support, rear magnets, radius, Alt, Shift, bounded square and commit", flush=True)


    # At an angle, projecting an off-plane candidate orthogonally used to
    # displace the corner by many screen pixels even at zero mouse distance.
    from mathutils import Euler
    rv.view_rotation = Euler((.77,0.,.27)).to_quaternion()
    rv.view_perspective = 'PERSP'
    rv.view_location = (0.,0.,1.)
    area.tag_redraw()
    yield
    yield
    a = (center[0]-95, center[1]+65)
    b = (center[0]+130, center[1]+113)

    def at_depth(mouse,z):
        pt = snap.intersect_ray_plane(ctx,mouse[0]-region.x,mouse[1]-region.y,
                                      Vector((0,0,z)),Vector((0,0,1)))
        assert pt is not None
        return pt

    behind = [at_depth(mouse,-2) for mouse in (a,b)]
    kernel.add_polyline(back,[list(v) for v in behind],False)
    h.sync_rust_to_blender_mesh(rear,back)
    ctx.view_layer.update()
    yield
    yield
    before = bytes(kernel.serialize_context(cid))
    move(a)
    yield
    event('LEFTMOUSE','PRESS',a)
    yield
    move(b)
    yield
    expect(b)
    p0 = state.extra_3d_batches[0][0][0]
    assert (p0-at_depth(a,1)).length < 1.e-4, p0
    assert (state.current_pt-at_depth(b,1)).length < 1.e-4
    key('ESC',b)
    event('LEFTMOUSE','RELEASE',b)
    yield
    assert not state.modal_active and bytes(kernel.serialize_context(cid)) == before
    print("PASS K11 perspective, occluded endpoints, drag and Esc",flush=True)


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
