"""Test L1 with window-local input in a disposable profile."""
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
    from bl_ext.user_default import sketch_mode_core as addon
    from bl_ui.space_toolsystem_toolbar import VIEW3D_PT_tools_active as panel
    print("WINDOW", window.x, window.y, window.width, window.height, flush=True)
    center = (region.x + region.width//2, region.y + region.height//2)
    tip = (center[0]+105, center[1]+70)
    ctx.preferences.view.smooth_view = 0
    bpy.ops.view3d.view_axis(type='TOP')
    move(center)
    yield

    def check_bar(inside):
        ids = set()
        for entry in panel.tools_from_context(ctx):
            for item in (entry if type(entry) is tuple else (entry,)):
                ids.add(getattr(item, 'idname', None))
        primitives = addon._NATIVE_ADD_TOOLS.intersection(ids)
        assert primitives == (set() if inside else addon._NATIVE_ADD_TOOLS), primitives
        assert all(t.bl_idname in ids for t, _ in addon.TOOLS)
        assert bpy.ops.sketch_mode.shortcut_action.poll() == inside

    def select(obj):
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        ctx.view_layer.objects.active = obj

    check_bar(False)
    native = h.get_current_view3d_tool_id(ctx)
    key('RET', center)
    yield
    assert h.get_editing_context_object() is None
    bpy.data.objects["Cube"].hide_set(True)
    cid = kernel.create_context()
    root = h.create_sketch_group_object(ctx, "L1", cid)
    child = h.create_sketch_group_object(ctx, "Nested", kernel.create_context(), parent_obj=root)
    select(root)
    root["sketch_locked"] = True
    yield
    key('NUMPAD_ENTER', center)
    yield
    assert h.get_editing_context_object() is None
    root["sketch_locked"] = False
    key('RET', center)
    yield
    yield
    assert h.get_editing_context_object() == root
    check_bar(True)
    print("PASS L1 Enter, native and locked selection, toolbar", flush=True)

    for button, shift, alt, tool in (
        ('X', False, True, 'eraser'), ('E', False, False, 'push_pull'),
        ('F', False, False, 'offset'), ('M', True, False, 'flip'),
        ('R', True, False, 'rotate'), ('S', False, True, 'follow_me'),
        ('S', True, True, 'section'), ('X', True, True, 'axes'),
        ('B', False, False, 'rectangle'),
    ):
        key(button, center, shift=shift, alt=alt)
        yield
        active = h.get_current_view3d_tool_id(ctx)
        assert active == 'sketch_mode.' + tool + '_tool', (button, shift, alt, active)
    key("LEFTMOUSE", center)
    yield
    move(tip)
    yield
    assert overlay.OVERLAY_STATE.modal_active
    for code in ("TWO", "SEMI_COLON", "ONE"):
        key(code, tip)
    yield
    key("RET", tip)
    yield
    yield
    assert kernel.context_stats(cid) == (4,4,1), kernel.context_stats(cid)
    assert h.get_editing_context_object() == root
    print("PASS L1 shortcuts and typed rectangle commit", flush=True)
    key('E', center, alt=True)
    yield
    key('FOUR', center)
    yield
    assert h.get_current_view3d_tool_id(ctx) == "sketch_mode.push_pull_tool"
    key("SPACE", center)
    yield
    select(child)
    yield
    key('NUMPAD_ENTER', center)
    yield
    assert h.get_editing_context_object() == child
    key('RET', center)
    yield
    assert h.get_editing_context_object() == child
    key("ESC", center)
    yield
    assert h.get_editing_context_object() == root
    check_bar(True)
    key("ESC", center)
    yield
    assert h.get_editing_context_object() is None
    check_bar(False)
    assert h.get_current_view3d_tool_id(ctx) == native
    print("PASS L1 Alt+E, nested Numpad Enter, Esc and native tool restore", flush=True)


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
