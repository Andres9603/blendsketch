"""Test K5 with window-local input in a disposable profile."""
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
    obj = h.create_sketch_group_object(ctx, "K5", cid)
    h.enter_sketch_context(ctx, obj)
    name = obj.name
    kernel.add_polyline(cid, [[0,0,0],[1,0,0],[1,1,0],[0,1,0]], True)
    kernel.push_pull(cid,1,2.,False)
    h.sync_rust_to_blender_mesh(obj, cid)
    raw = bytes(kernel.serialize_context(cid))
    center = (region.x + region.width//2, region.y + region.height//2)
    move(center)
    yield
    yield
    key('TAB',center)
    yield
    key('FOUR',center)
    yield
    yield
    assert ctx.scene.sketch_snaps.edit_vertices
    kernel.restore_selection_snapshot(cid,[],[],[0])
    h.save_edit_history(ctx)
    bpy.ops.ed.undo_push(message="One vertex")
    yield
    def check(n):
        current = h.ensure_sketch_context(bpy.data.objects[name])
        assert bytes(kernel.serialize_context(current)) == raw
        pts = kernel.get_selected_vertices(current)
        print("POINTS", pts, flush=True)
        assert len(pts) == n and 0 in pts
    check(1)
    key('NUMPAD_PLUS',center,ctrl=True)
    yield
    yield
    check(4)
    key('Z',center,ctrl=True)
    yield
    yield
    check(1)
    key('Z',center,ctrl=True,shift=True)
    yield
    yield
    check(4)
    key('NUMPAD_MINUS',center,ctrl=True)
    yield
    yield
    check(1)
    opened = []
    def mark_open(self, context):
        opened.append(True)
    menu = bpy.types.VIEW3D_MT_sketch_vertices
    menu.append(mark_open)
    key('V',center)
    yield
    yield
    menu.remove(mark_open)
    assert opened, "V did not open the menu"
    key('ESC',center)
    yield
    check(1)
    assert ctx.scene.sketch_snaps.edit_vertices
    print("PASS K5 Tab, grow, undo/redo, shrink, V and Esc", flush=True)
    key('V', center)
    yield
    for letter in 'ampliar':
        key(letter.upper(), center, unicode=letter)
        yield
    key('RET', center)
    yield
    yield
    check(4)
    print("PASS K10 V search and apply Ampliar un paso", flush=True)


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
