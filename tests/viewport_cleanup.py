"""Test Clean Up with window-local input in a disposable profile."""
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


def fixture(k, cid):
    for x in (0., .0004):
        k.add_polyline(cid, [[x,0,0],[x,3,0]], False)
    k.add_polyline(cid, [[1,0,0],[4,0,0],[4,3,0],[1,3,0],[1,.0008,0]], False)
    k.add_polyline(cid, [[5,0,0],[5.001,0,0],[5,.001,0]], True)
    k.add_polyline(cid, [[5,2,0],[6,2,0],[6,3,0],[5,3,0]], True)


def run():
    print("WINDOW", window.x, window.y, window.width, window.height, flush=True)
    bpy.data.objects["Cube"].hide_set(True)
    assert not bpy.ops.sketch_mode.clean_up.poll()
    cid = kernel.create_context()
    obj = h.create_sketch_group_object(ctx, "K3", cid)
    h.enter_sketch_context(ctx, obj)
    name = obj.name
    ctx.preferences.view.smooth_view = 0
    bpy.ops.view3d.view_axis(type='TOP')
    rv = area.spaces.active.region_3d
    rv.view_location = (3,2,0)
    rv.view_distance = 11.
    fixture(kernel,cid)
    kernel.restore_selection_snapshot(cid,[],[0,1],[])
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
    bpy.ops.ed.undo_push(message="Before cleanup")
    move(center)
    yield

    def report():
        return " / ".join(msg for msg, color in state.cleanup_feedback)

    key('C', center, alt=True)
    yield
    print("ALT C", report(), flush=True)
    assert state.modal_active and "Selección" in report()
    assert len(state.extra_3d_batches) == 1
    key('RET', center)
    yield
    assert state.modal_active
    key('D', center)
    yield
    assert "Aplicar 1 corrección" in report()
    key('S', center)
    yield
    assert "Grupo abierto" in report() and "Aplicar" not in report()
    assert len(state.extra_3d_batches) == 3
    for digit in ('ZERO','COMMA','FIVE'):
        key(digit, center)
        yield
    assert len(state.extra_3d_batches) == 2 and "0.5 mm" in report()
    key('ESC', center)
    yield
    assert not state.modal_active and not state.cleanup_feedback
    assert raw == bytes(kernel.serialize_context(cid)) and selection == kernel.get_selection_snapshot(cid)
    assert rev == kernel.context_revision(cid)
    key('TAB', center)
    yield
    key('NINE', center)
    yield
    print("TAB", report(), flush=True)
    assert state.modal_active and "Selección" in report()
    for toggle in ('S','D','F','G','M'):
        key(toggle, center)
        yield
    print("READY", report(), flush=True)
    assert "Aplicar 3 correcciones" in report()
    assert raw == bytes(kernel.serialize_context(cid))
    key('RET', center)
    yield
    assert not state.modal_active and kernel.context_stats(cid) == (14,13,1)
    assert kernel.get_selection_snapshot(cid) == ([], [0])
    key('Z', center, ctrl=True)
    yield
    yield
    cid = h.ensure_sketch_context(bpy.data.objects[name])
    print("UNDO", kernel.context_stats(cid), kernel.get_selection_snapshot(cid), flush=True)
    assert bytes(kernel.serialize_context(cid)) == raw and selection == kernel.get_selection_snapshot(cid)
    key('Z', center, ctrl=True, shift=True)
    yield
    yield
    cid = h.ensure_sketch_context(bpy.data.objects[name])
    assert kernel.context_stats(cid) == (14,13,1)
    assert kernel.get_selection_snapshot(cid) == ([], [0])
    print("PASS K3 Alt+C, Tab, explicit consent, selection, mm, cancel, apply, undo and redo", flush=True)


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
