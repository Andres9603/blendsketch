"""Test K6 measurements with window-local input in a disposable profile."""
import os
from pathlib import Path
import traceback

import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector
from bl_ext.user_default.sketch_mode_core import hierarchy as h, viewport_overlay as overlay
from bl_ext.user_default.sketch_mode_core.operators import scale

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
    obj = h.create_sketch_group_object(ctx, "K6", cid)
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
    drawn = []
    position = overlay._measure_position
    def capture(bounds, mouse, size, ui):
        pos = position(bounds, mouse, size, ui)
        if pos:
            drawn.append((mouse, overlay._measure_content(state, settings.measure_display), pos))
        return pos
    overlay._measure_position = capture

    def expect(xy, title, value=None):
        assert drawn, (title, state.measure_cursor, state.measurement, state.typed_buffer)
        mouse, content, pos = drawn[-1]
        print('K6', mouse, content, pos, flush=True)
        assert tuple(mouse) == (xy[0]-region.x, xy[1]-region.y)
        assert content[0] == title
        if value is None:
            assert content[1] and not content[2]
        else:
            assert content[1:] == (value,True)
        drawn.clear()

    move(center)
    yield
    key('B',center)
    yield
    key('LEFTMOUSE',center)
    yield
    move(tip)
    yield
    yield
    expect(tip, "Ancho × alto")
    key("TWO",tip)
    yield
    expect(tip,"Ancho","2")
    for code in ("COMMA","ONE","FIVE","ZERO","C","M"):
        key(code,tip)
    yield
    expect(tip,"Alto","2,150cm")
    key('BACK_SPACE',tip)
    yield
    expect(tip,"Revisa los lados","2,150c")
    key('M',tip)
    edge = (region.x+region.width-42,region.y+35)
    move(edge)
    yield
    yield
    expect(edge,"Alto","2,150cm")
    key('RET',edge)
    yield
    yield
    low, high = kernel.context_bounds(cid)
    dims = sorted(round(b-a,4) for a,b in zip(low,high))
    assert dims == [0.,1.5,2.], dims
    assert not state.modal_active and state.measure_cursor is None
    saved = bytes(kernel.serialize_context(cid))
    settings.measure_display = 'TYPED'
    move(center)
    key("L",center)
    yield
    key("LEFTMOUSE",center)
    yield
    move(tip)
    yield
    assert state.modal_active and not drawn, drawn
    for code in ("FIVE","ZERO","C","M"):
        key(code,tip)
    yield
    expect(tip,"Longitud","50cm")
    key('ESC',tip)
    yield
    assert state.modal_active and not state.typed_buffer and not drawn
    key('ESC',tip)
    yield
    assert not state.modal_active and bytes(kernel.serialize_context(cid)) == saved
    settings.measure_display = 'LIVE'
    move(center)
    key('C',center)
    yield
    key('LEFTMOUSE',center)
    yield
    move(tip)
    yield
    expect(tip,"Radio")
    key('TWO',tip)
    key('FOUR',tip)
    key('S',tip)
    yield
    expect(tip,"Segmentos","24s")
    key('RET',tip)
    yield
    expect(tip,"Radio")
    key('ESC',tip)
    yield
    assert not state.modal_active and not state.typed_buffer
    # Test a tool whose preview is independent of snapping and a keyboard transform.
    kernel.push_pull(cid, 1, 1.)
    kernel.select_all(cid, True)
    faces, edges = kernel.get_selection_snapshot(cid)
    assert len(faces) == 6
    kernel.restore_selection_snapshot(cid, [], edges[:1], [])
    h.sync_rust_to_blender_mesh(obj, cid)
    h.save_edit_history(ctx)
    assert h.set_view3d_tool_safe(ctx, "sketch_mode.bevel_tool")
    move(center)
    yield
    before = bytes(kernel.serialize_context(cid))
    key("LEFTMOUSE", center)
    yield
    for code in ("SIX", "S", "TWO", "C", "M"):
        key(code, center)
    yield
    expect(center, "Radio", "2cm")
    move(tip)
    yield
    expect(tip, "Radio", "2cm")
    key("ESC", tip)
    yield
    assert not state.modal_active and bytes(kernel.serialize_context(cid)) == before
    h.set_view3d_tool_safe(ctx, "sketch_mode.select_tool")
    kernel.select_all(cid, True)
    h.save_edit_history(ctx)
    yield
    key("S", tip)
    yield
    key("ZERO", tip)
    yield
    expect(tip, "Escala", "0")
    key("ESC", tip)
    yield
    assert not state.modal_active and bytes(kernel.serialize_context(cid)) == before
    print("PASS K6 Bevel 6s, 2cm, scale zero and cancel",flush=True)
    overlay._measure_position = position
    print("PASS K6 cursor, rectangle 2 x 1.5 m, units, backspace, segments, typed only, Esc", flush=True)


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
