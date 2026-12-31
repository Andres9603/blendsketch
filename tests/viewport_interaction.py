"""Test K10 measurements with window-local input in a disposable profile."""
import os
from pathlib import Path
import traceback

import bpy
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
    obj = h.create_sketch_group_object(ctx, "K10", cid)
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
    ui = ctx.preferences.system.ui_scale
    target = float(os.environ.get("BS_QA_UI_SCALE", 1.))
    print("UI", ui, "target", target, flush=True)
    assert abs(ctx.preferences.view.ui_scale-target) < .01
    boxes, icons, labels = [], [], []
    original = overlay._measure_position
    draw_icon = overlay._draw_tool_cursor_icon_geometry
    text = overlay.blf.draw

    def capture(bounds, mouse, size, scale):
        pos = original(bounds, mouse, size, scale)
        if pos:
            boxes.append((bounds, pos, size, scale))
        return pos

    def cursor(x, y, tool, badge):
        icons.append((x-region.x, y-region.y, tool, badge))
        draw_icon(x, y, tool, badge)

    def record(font, value):
        labels.append(value)
        return text(font, value)

    overlay._measure_position = capture
    overlay._draw_tool_cursor_icon_geometry = cursor
    overlay.blf.draw = record
    settings.measure_display = 'CLASSIC'
    move(center)
    yield
    key('B', center)
    yield
    key('LEFTMOUSE', center)
    yield
    move(tip)
    yield
    assert not boxes
    for keycode in ('NUMPAD_2','NUMPAD_PERIOD','NUMPAD_5'):
        key(keycode, tip)
    key('COMMA', tip, shift=True, unicode=';')
    key('NUMPAD_1', tip)
    key('C', tip)
    yield
    yield
    print("Partial", state.typed_buffer, state.measure_error, labels[-8:], flush=True)
    assert state.typed_buffer == "2.5;1c" and state.measure_error == "Revisa los lados"
    assert boxes and state.measure_error in labels and state.typed_buffer in labels
    labels.clear()
    key('M', tip)
    yield
    yield
    assert not state.measure_error and '2.5;1cm' in labels
    assert 'Alto' in labels
    settings.measure_display = 'TYPED'
    area.spaces.active.show_region_ui = True
    yield
    yield
    left, right, top = overlay._measure_bounds(ctx)
    print("Bounds", left, right, top, "region", region.width, flush=True)
    assert right < region.width or region.width < window.width * .65
    for x in (left+12, right-12):
        for y in (20, top-20):
            boxes.clear()
            icons.clear()
            xy = (region.x+x, region.y+y)
            move(xy)
            yield
            yield
            assert boxes, (xy, state.measure_cursor)
            bounds, (a,b), (w,hgt), scale = boxes[-1]
            assert scale == ui and left <= a and a+w <= right and b >= 0 and b+hgt <= top
            assert not (a <= x <= a+w and b <= y <= b+hgt)
            assert icons, xy
            cx, cy, tool, _ = icons[-1]
            assert tool == 'RECTANGLE' and abs(cx-x) <= 21*ui and abs(cy-y) <= 21*ui
            assert left+16*ui <= cx <= right-16*ui and 16*ui <= cy <= top-16*ui
            assert a+w <= cx-15*ui or a >= cx+15*ui or b+hgt <= cy-15*ui or b >= cy+15*ui
            print('Bounds OK', xy, boxes[-1], icons[-1:], flush=True)
    key('ESC', xy)
    yield
    yield
    assert not state.modal_active and kernel.context_stats(cid) == (0,0,0)
    overlay._measure_position = original
    overlay._draw_tool_cursor_icon_geometry = draw_icon
    overlay.blf.draw = text
    area.spaces.active.show_region_ui = False
    yield
    yield
    move(center)
    key('ESC', center)
    yield
    yield
    assert h.get_editing_context_object(ctx) is None
    assert not bpy.ops.sketch_mode.shortcut_action.poll() and not bpy.ops.sketch_mode.choose_drawing.poll()
    assert not h.get_current_view3d_tool_id(ctx).startswith("sketch_mode.")
    key("TAB", center)
    yield
    yield
    assert ctx.mode == 'EDIT_MESH', ctx.mode
    key("TAB", center)
    yield
    yield
    assert ctx.mode == 'OBJECT'
    print("PASS K10 classic error, semicolon, numpad, side panels, cancellation, native Tab", ui, flush=True)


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
