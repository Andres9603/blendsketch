"""Test Make Face with window-local input in a disposable profile."""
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
    assert not bpy.ops.sketch_mode.make_faces.poll()
    cid = kernel.create_context()
    obj = h.create_sketch_group_object(ctx, "K2", cid)
    h.enter_sketch_context(ctx, obj)
    name = obj.name
    ctx.preferences.view.smooth_view = 0
    bpy.ops.view3d.view_axis(type='TOP')
    rv = area.spaces.active.region_3d
    rv.view_location = (3,2,0)
    rv.view_distance = 12.
    for a, b in [(0,4),(1,2)]:
        kernel.add_polyline(cid, [[a,a,0],[b,a,0],[b,b,0],[a,b,0]], True)
    kernel.select_all(cid, True)
    kernel.restore_selection_snapshot(cid, kernel.get_selection_snapshot(cid)[0], [], [])
    kernel.delete_selected(cid)
    kernel.add_polyline(cid, [[5,0,0],[7,0,0],[7,2,0],[5,2,0],[5,.0008,0]], False)
    kernel.select_all(cid, True)
    h.sync_rust_to_blender_mesh(obj, cid)
    h.save_edit_history(ctx)
    raw = bytes(kernel.serialize_context(cid))
    selection = kernel.get_selection_snapshot(cid)
    rev = kernel.context_revision(cid)
    state = overlay.OVERLAY_STATE
    area.tag_redraw()
    yield
    yield
    center = (region.x + region.width//2, region.y + region.height//2)
    bpy.ops.ed.undo_push(message="Start K2")
    move(center)
    yield
    key('F', center, alt=True)
    yield
    print("ALT F", state.face_feedback, flush=True)
    assert state.modal_active and state.extra_3d_tris and len(state.extra_2d_markers) == 2
    assert len(state.extra_3d_batches) == 2
    key('H', center)
    yield
    assert len(state.extra_3d_batches) == 1
    key('C', center)
    yield
    assert state.extra_2d_markers[0][1] == 'DIAMOND'
    for digit in ('ZERO','COMMA','FIVE'):
        key(digit, center)
        yield
    assert state.extra_2d_markers[0][1] == 'CIRCLE'
    for digit in ('BACK_SPACE', 'BACK_SPACE', 'BACK_SPACE', 'ONE', 'ZERO', 'ONE'):
        key(digit, center)
        yield
    assert not state.extra_3d_tris and '100 mm' in state.face_feedback[0][0]
    key('RET', center)
    yield
    assert state.modal_active
    key('ESC', center)
    yield
    assert not state.modal_active and not state.face_feedback
    assert raw == bytes(kernel.serialize_context(cid)) and selection == kernel.get_selection_snapshot(cid)
    assert rev == kernel.context_revision(cid)
    key('TAB', center)
    yield
    key('SEVEN', center)
    yield
    print("TAB", state.face_feedback, flush=True)
    assert state.modal_active and len(state.extra_3d_batches) == 2
    key('C', center)
    yield
    key('RET', center)
    yield
    print("APPLY", kernel.context_stats(cid), flush=True)
    assert not state.modal_active and kernel.context_stats(cid) == (13,13,2)
    assert kernel.selection_counts(cid)[0] == 2
    assert abs(sum(poly.area for poly in obj.data.polygons) - 19.) < .00001
    key('Z', center, ctrl=True)
    yield
    yield
    restored = bpy.data.objects[name]
    cid = h.ensure_sketch_context(restored)
    print("UNDO", kernel.context_stats(cid), kernel.get_selection_snapshot(cid), flush=True)
    assert bytes(kernel.serialize_context(cid)) == raw and selection == kernel.get_selection_snapshot(cid)
    assert not restored.data.polygons
    key('Z', center, ctrl=True, shift=True)
    yield
    yield
    cid = h.ensure_sketch_context(bpy.data.objects[name])
    assert kernel.context_stats(cid) == (13,13,2) and kernel.selection_counts(cid)[0] == 2
    print("PASS K2 Alt+F, Tab, cancel, gaps, holes, numeric entry, apply, undo and redo", flush=True)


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
