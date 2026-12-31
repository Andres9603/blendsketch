"""Test K7 preview and committed vertices with window-local input in a disposable profile."""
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
    obj = h.create_sketch_group_object(ctx, "K7", cid)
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
    def check_mesh(points):
        vertices = [obj.matrix_world @ v.co for v in obj.data.vertices]
        for p in points:
            assert any((p-v).length < 1e-5 for v in vertices), (p, vertices)

    move(center)
    yield
    key("B", center)
    yield
    key("LEFTMOUSE", center)
    yield
    move(tip)
    yield
    for code in ("TWO","COMMA","FIVE","SEMI_COLON","ONE","COMMA","TWO"):
        key(code, tip)
    yield
    assert state.typed_buffer == "2,5;1,2", state.typed_buffer
    points = state.extra_3d_batches[0][0]
    assert abs((points[1]-points[0]).length - 2.5) < 1e-5
    assert abs((points[3]-points[2]).length - 1.2) < 1e-5
    key("SEMI_COLON",tip)
    yield
    key("RET",tip)
    yield
    key("LEFTMOUSE",tip)
    yield
    assert state.measure_error and not state.extra_3d_batches
    assert kernel.context_stats(cid) == (0,0,0)
    key("BACK_SPACE",tip)
    yield
    key("LEFTMOUSE",tip)
    yield
    yield
    assert kernel.context_stats(cid) == (4,4,1)
    check_mesh(points)
    print("PASS K7 rectangle, decimal commas, invalid Enter and click, correction", flush=True)

    left = (center[0]-195,center[1]-95)
    end = (left[0]+110,left[1]+45)
    move(left)
    yield
    key("C",left)
    yield
    key("LEFTMOUSE",left)
    yield
    move(end)
    yield
    old = settings.polygon_sides
    key("TWO",end)
    key("P",end)
    yield
    key("RET",end)
    yield
    assert state.measure_error and settings.polygon_sides == old
    key("BACK_SPACE",end)
    key("BACK_SPACE",end)
    key("EIGHT",end)
    key("P",end)
    yield
    assert len(state.extra_3d_batches[0][0]) == 16
    assert settings.polygon_sides == old
    key("LEFTMOUSE",end)
    yield
    assert settings.polygon_sides == 8 and state.modal_active
    for code in ("FIVE","ZERO","C","M"):
        key(code,end)
    yield
    points = state.extra_3d_batches[0][0]
    assert len(points)==16 and abs((points[0]-points[7]).length-1.) < 1e-5
    key("LEFTMOUSE",end)
    yield
    yield
    assert kernel.context_stats(cid) == (12,12,2), kernel.context_stats(cid)
    check_mesh(points)
    print("PASS K7 octagon, preview before settings, invalid sides, radius 50 cm",flush=True)

    move(center)
    yield
    key("L",center)
    yield
    key("LEFTMOUSE",center)
    yield
    end = (center[0]-105,center[1]+72)
    move(end)
    yield
    for code in ("FIVE","ZERO","C"):
        key(code,end)
    yield
    assert state.measure_error
    key("M",end)
    yield
    assert abs((state.current_pt-state.start_pt).length-0.5) < 1e-5
    end = (center[0]-40,center[1]+115)
    move(end)
    yield
    assert abs((state.current_pt-state.start_pt).length-0.5) < 1e-5
    expected = state.current_pt.copy()
    key("LEFTMOUSE",end)
    yield
    yield
    check_mesh([expected])
    key("ESC",end)
    yield
    assert not state.measure_error and not state.typed_buffer
    print("PASS K7 line, units, rotation and exact endpoint", flush=True)


    start = (center[0]+170,center[1]-90)
    end = (start[0]+65,start[1]+25)
    move(start)
    yield
    key("C",start)
    yield
    key("LEFTMOUSE",start)
    yield
    move(end)
    yield
    for code in ("TWO","FOUR","S","RET"):
        key(code,end)
    yield
    assert settings.circle_segments == 24 and state.modal_active
    before = kernel.context_stats(cid)
    key("ZERO",end)
    key("RET",end)
    yield
    assert state.measure_error and kernel.context_stats(cid) == before
    for code in ("BACK_SPACE","TWO","FIVE","C","M"):
        key(code,end)
    yield
    points = state.extra_3d_batches[0][0]
    assert len(points)==48 and abs((points[0]-points[23]).length-0.5) < 1e-5
    key("RET",end)
    yield
    yield
    assert not state.modal_active and kernel.context_stats(cid)[0] == before[0]+24
    check_mesh(points)
    print("PASS K7 circle, 24s, zero rejection and radius 25 cm via Enter", flush=True)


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
