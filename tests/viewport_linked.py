"""Prueba de integración con el bucle de eventos de Blender. Usar solo en el perfil temporal de QA."""
import os
from pathlib import Path
import sys
import traceback

import bpy

from bl_ext.user_default.sketch_mode_core import hierarchy as h, viewport_overlay as overlay

PROFILE = Path(os.environ["BLENDER_USER_RESOURCES"]).resolve()
assert (PROFILE / ".blendsketch-qa").is_file()
assert Path(h.__file__).resolve().is_relative_to(PROFILE)
assert not bpy.app.background and not bpy.data.filepath
ctx = bpy.context
kernel = h.KERNEL
window = ctx.window_manager.windows[0]
area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
region = next(r for r in area.regions if r.type == 'WINDOW')


def event(kind, value, **mods):
    return window.event_simulate(type=kind, value=value, x=region.x + region.width // 2,
                                 y=region.y + region.height // 2, **mods)


def key(name, **mods):
    event(name, "PRESS", **mods)
    event(name, "RELEASE", **mods)


def group(name, parent=None):
    cid = kernel.create_context()
    kernel.add_polyline(cid, [(0,0,0),(0,1,0)], False)
    return h.create_sketch_group_object(ctx, name, cid, parent_obj=parent)


def select(*names):
    for obj in list(ctx.selected_objects):
        obj.select_set(False)
    for name in names:
        obj = bpy.data.objects[name]
        obj.select_set(True)
        ctx.view_layer.objects.active = obj
    h.save_edit_history(ctx)


def capture(name):
    directory = os.getenv("BS_QA_CAPTURES")
    if directory:
        path = Path(directory) / (name + ".png")
        bpy.ops.screen.screenshot_area(filepath=str(path))


def run():
    engine = os.getenv("BS_QA_ENGINE")
    if engine:
        sys.path.insert(0, engine)
        import sketch_engine
        sketch_engine.register()
        area.spaces.active.shading.sketch_engine_mode = "SKETCH_ENGINE"
        print("Sketch-Engine", sketch_engine.bl_info["version"], flush=True)
        yield
    bpy.data.objects['Cube'].hide_set(True)
    root = group("Root")
    h.enter_sketch_context(ctx, root)
    a = group("A", root)
    cid = h.ensure_sketch_context(a)
    kernel.add_polyline(cid, [(0,1,0),(1,1,0),(1,0,0),(0,0,0)], False)
    kernel.push_pull(cid, 1, 1., False)
    h.sync_rust_to_blender_mesh(a,cid)
    group("Sub", a).location.y = 1.5
    b = group("B", root)
    b.location.x = -3
    select("A")
    bpy.ops.ed.undo_push(message="Start")
    event("MOUSEMOVE", "NOTHING")
    yield
    state = overlay.OVERLAY_STATE
    def drag():
        key("X")
        window.event_simulate(type="MOUSEMOVE", value="NOTHING",
                              x=region.x + region.width//2 + 210, y=region.y + region.height//2)
    def counts():
        return len(bpy.data.objects), len(bpy.data.meshes)
    before = counts()
    key("G")
    yield
    drag()
    yield
    key("LEFT_CTRL")
    yield
    assert state.cursor_badge == "+" and state.move_preview, state.cursor_badge
    assert len(state.move_preview[0]) == 2 and all(i[2] for i in state.move_preview[0])
    assert a.location.length < 1e-5 and before == counts()
    capture("copy")
    event("LEFT_ALT", "PRESS", alt=True)
    key("Z", alt=True)
    event("LEFT_ALT", "RELEASE")
    yield
    assert state.cursor_badge == "+"
    key("LEFT_ALT")
    key("TWO")
    yield
    assert state.cursor_badge == "L" and abs(state.move_preview[1].length - 2) < 1e-5
    assert before == counts()
    capture("linked-xray")
    key("LEFT_CTRL")
    yield
    assert state.cursor_badge == "+"
    key("ESC")
    yield
    assert before == counts() and not state.move_preview and a.location.length < 1e-5
    print("PASS Ctrl / Alt+Z / Alt / Ctrl / Esc, cached nested preview", flush=True)
    area.spaces.active.region_3d.view_perspective = 'ORTHO'
    key("Z", alt=True)
    yield
    key("G")
    yield
    key("LEFT_ALT")
    drag()
    key("TWO")
    yield
    capture("linked")
    delta = state.move_preview[1].copy()
    key("RET")
    yield
    capture("placed")
    assert not state.move_preview and counts() == (before[0]+2,before[1])
    inst, = [o for o in root.children if o not in (a,b)]
    assert inst.data == a.data and inst.children[0].data == a.children[0].data
    assert (inst.matrix_world.translation - a.matrix_world.translation - delta).length < 1e-5
    key("NUMPAD_ASTERIX")
    key("THREE")
    key("RET")
    yield
    capture("series")
    assert len(root.children) == 5 and sum(o.data == a.data for o in root.children) == 4
    key("RET")
    yield
    op = ctx.window_manager.operators[-1]
    assert op.properties.linked
    op.properties.array_count = 4
    op.properties.array_mode = 'DIV'
    assert bpy.ops.ed.undo_redo("EXEC_DEFAULT", True) == {'FINISHED'}
    yield
    assert sum(o.data == bpy.data.objects["A"].data for o in bpy.data.objects["Root"].children) == 5
    print("PASS F9 linked /4",flush=True)
    key("Z", ctrl=True)
    yield
    assert counts() == before, (counts(),before)
    key("Z", ctrl=True, shift=True)
    yield
    assert len(bpy.data.objects["Root"].children) == 6
    print("PASS linked *3, preview position, undo and redo", flush=True)
    select("B","A")
    key("D", alt=True)
    yield
    assert state.cursor_badge == "L" and len(state.move_preview[0]) == 3
    drag()
    key("FOUR")
    key("RET")
    yield
    key("RET")
    yield
    assert len(bpy.data.objects["Root"].children) == 8
    print("PASS Alt+D multi",flush=True)
    select("B","A")
    bpy.ops.ed.undo_push(message="Link")
    key("L", ctrl=True)
    yield
    key("DOWN_ARROW")
    key("RET")
    yield
    def linked():
        return bpy.data.objects["A"].data == bpy.data.objects["B"].data
    assert linked()
    key("Z", ctrl=True)
    yield
    assert not linked()
    key("Z", ctrl=True, shift=True)
    yield
    assert linked()
    print("PASS Ctrl+L popup, undo and redo",flush=True)
    parent = bpy.data.objects["Root"]
    select("Root")
    kernel.select_all(h.ensure_sketch_context(parent), True)
    key("G")
    yield
    key("LEFT_ALT")
    yield
    assert state.modal_active and not state.move_preview and state.cursor_badge not in ("L","+")
    key("LEFT_CTRL")
    drag()
    key("TWO")
    yield
    assert state.cursor_badge == "+" and state.extra_3d_batches
    capture("edge")
    key("ESC")
    yield
    assert not state.modal_active and len(parent.data.edges) == 1
    print("PASS loose edge, Alt ignored, Ctrl and cancel",flush=True)
    # Check a real CAD face, then a large native child with the light preview.
    kernel.clear_all_selections()
    a = bpy.data.objects["A"]
    h.enter_sketch_context(ctx, a)
    cid = h.ensure_sketch_context(a)
    kernel.select_at_click(cid, "FACE", 1, 1, False)
    assert kernel.selection_counts(cid)[0] == 1
    yield
    key("G")
    yield
    key("LEFT_CTRL")
    drag()
    key("FOUR")
    yield
    assert state.extra_3d_batches and not state.move_preview
    capture("face")
    key("ESC")
    yield
    kernel.clear_all_selections()
    h.exit_sketch_context(ctx)
    yield
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=230, y_subdivisions=230)
    grid = ctx.active_object
    grid.parent = a
    assert len(grid.data.edges) > 100000
    select("A")
    ctx.view_layer.update()
    before = counts()
    yield
    from time import perf_counter
    from statistics import median
    from bl_ext.user_default.sketch_mode_core.operators.transform import SKETCH_OT_move_array
    refresh = SKETCH_OT_move_array._refresh_dragging
    samples = {True: [], False: []}
    def timed(op, *args):
        t = perf_counter()
        refresh(op, *args)
        samples[op.copy_mode].append((perf_counter()-t)*1000)
    SKETCH_OT_move_array._refresh_dragging = timed
    try:
        key("G")
        yield
        for copy_mode in (False, True):
            if copy_mode:
                key("LEFT_CTRL")
                yield
            for i in range(8):
                window.event_simulate(type="MOUSEMOVE", value="NOTHING",
                                      x=region.x + region.width//2 + 112 + i*12,
                                      y=region.y + region.height//2)
                yield
                assert before == counts()
                if copy_mode:
                    assert all(item[2] for item in state.move_preview[0])
                    assert any(item[0] == grid for item in state.move_preview[0])
        print("DENSE",len(grid.data.edges),"Move / Ctrl median ms",
              [round(median(samples[c]),3) for c in (False, True)],flush=True)
        capture("dense")
        key("ESC")
        yield
        assert not state.move_preview and counts() == before
    finally:
        SKETCH_OT_move_array._refresh_dragging = refresh
    if engine:
        area.spaces.active.shading.sketch_engine_mode = 'WORKBENCH'
        sketch_engine.unregister()


steps = run()


def tick():
    try:
        with ctx.temp_override(window=window, area=area, region=region):
            next(steps)
        return 0.25
    except StopIteration:
        print("BLENDSKETCH VIEWPORT PASS", flush=True)
    except Exception:
        traceback.print_exc()
        print("BLENDSKETCH VIEWPORT FAIL", flush=True)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(tick, first_interval=1.0)
