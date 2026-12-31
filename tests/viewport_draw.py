"""Test the add menu with window-local input in a disposable profile."""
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
    from bl_ext.user_default.sketch_mode_core import shortcuts as keys
    print("WINDOW", window.x, window.y, window.width, window.height, flush=True)
    bpy.data.objects["Cube"].hide_set(True)
    assert not bpy.ops.sketch_mode.choose_drawing.poll()
    cid = kernel.create_context()
    obj = h.create_sketch_group_object(ctx, "Menu", cid)
    h.enter_sketch_context(ctx, obj)
    ctx.preferences.view.smooth_view = 0
    bpy.ops.view3d.view_axis(type='TOP')
    rv = area.spaces.active.region_3d
    rv.view_location = (0,0,0)
    rv.view_distance = 10.
    area.tag_redraw()
    yield
    yield
    center = (region.x + region.width//2, region.y + region.height//2)
    bpy.ops.ed.undo_push(message="Start drawing")
    move(center)
    yield
    def search(word, tool):
        key("A", center, shift=True)
        yield
        for letter in word:
            key(letter.upper(), center, unicode=letter)
            yield
        key("RET", center)
        yield
        yield
        print("SEARCH", word, h.get_current_view3d_tool_id(ctx), list(keys._RECENT_DRAWINGS), flush=True)
        assert h.get_current_view3d_tool_id(ctx) == 'sketch_mode.' + tool + '_tool'
        assert not overlay.OVERLAY_STATE.modal_active
    key("A", center, shift=True)
    yield
    key("ESC", center)
    yield
    assert not keys._RECENT_DRAWINGS
    yield from search('plano', 'rectangle')
    yield from search('circulo', 'circle')
    yield from search('arco', 'arc')
    yield from search('circle', 'circle')
    yield from search('rotado', 'rotated_rectangle')
    yield from search('center', 'arc_center')
    yield from search('diametro', 'circle_2pt')
    yield from search('polygon', 'circle')
    assert kernel.context_stats(cid) == (0,0,0)
    key("LEFTMOUSE", center)
    yield
    assert overlay.OVERLAY_STATE.modal_active
    assert ctx.scene.sketch_snaps.polygon_sides == 6
    key("EIGHT", center)
    key("P", center)
    key("RET", center)
    yield
    assert ctx.scene.sketch_snaps.polygon_sides == 8
    assert ctx.scene.sketch_snaps.circle_segments == 24
    key("ONE", center)
    key("RET", center)
    yield
    print("POLYGON", kernel.context_stats(cid), flush=True)
    assert kernel.context_stats(cid) == (8,8,1)
    assert len(keys._RECENT_DRAWINGS) == 3
    key("TAB", center)
    yield
    key("FOUR", center)
    yield
    yield
    assert ctx.scene.sketch_snaps.edit_vertices
    key("A", center, ctrl=True)
    yield
    assert len(kernel.get_selected_vertices(cid)) == 8
    key("S", center)
    yield
    key("ZERO", center)
    key("RET", center)
    yield
    assert kernel.context_stats(cid) == (8,8,1)
    key("TAB", center)
    yield
    key("SIX", center)
    yield
    assert ctx.scene.sketch_snaps.edit_hidden and not ctx.scene.sketch_snaps.edit_vertices
    h.exit_all_sketch_contexts(ctx)
    assert not bpy.ops.sketch_mode.choose_drawing.poll()
    # After leaving CAD, Shift+A must reach the native Add menu again.
    yield
    key("A", center, shift=True)
    yield
    for letter in "cube":
        key(letter.upper(), center, unicode=letter)
        yield
    key("RET", center)
    yield
    assert ctx.active_object.type == 'MESH' and ctx.active_object.name.startswith("Cube.")
    print("PASS Add, Esc, search, polygon, Tab, controls, scale, hidden geometry and native Shift+A", flush=True)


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
