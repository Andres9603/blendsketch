"""Prueba de integración con el bucle de eventos de Blender. Usar solo en el perfil temporal de QA."""
import os
from pathlib import Path
from types import SimpleNamespace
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


def run():
    bpy.data.objects['Cube'].hide_set(True)
    obj = group("Edge")
    h.enter_sketch_context(ctx, obj)
    kernel.select_all(h.ensure_sketch_context(obj), True)
    h.save_edit_history(ctx)
    bpy.ops.ed.undo_push(message="Edge")
    event("MOUSEMOVE","NOTHING")
    yield
    key("G")
    yield
    key("LEFT_CTRL")
    key("X")
    window.event_simulate(type="MOUSEMOVE", value="NOTHING",
                          x=region.x + region.width//2 + 220, y=region.y + region.height//2)
    yield
    key("TWO")
    key("RET")
    yield
    def state():
        obj = bpy.data.objects["Edge"]
        xs = sorted({round(v.co.x, 3) for v in obj.data.vertices})
        print("EDGE", xs, overlay.OVERLAY_STATE.typed_buffer,
              [op.bl_idname for op in window.modal_operators], flush=True)
        return xs
    assert state() == [0, 2]
    event("PLUS", "PRESS", shift=True, unicode="*")
    event("PLUS", "RELEASE", shift=True)
    key("FIVE")
    key("RET")
    yield
    assert state() == [0,2,4,6,8,10]
    key("NUMPAD_SLASH")
    key("NUMPAD_5")
    key("NUMPAD_ENTER")
    yield
    assert state() == [0,.4,.8,1.2,1.6,2]
    key("THREE")
    key("X")
    key("RET")
    yield
    assert state() == [0,2,4,6]
    key("NUMPAD_ASTERIX")
    key("FIVE")
    key("RET")
    yield
    assert state() == [0,2,4,6,8,10]
    key("Z",ctrl=True)
    yield
    assert state() == [0]
    key("Z",ctrl=True,shift=True)
    yield
    assert state() == [0,2,4,6,8,10]
    h.exit_all_sketch_contexts(ctx)
    parent = group("Mouse")
    h.enter_sketch_context(ctx, parent)
    kernel.select_all(h.ensure_sketch_context(parent), True)
    h.save_edit_history(ctx)
    bpy.ops.ed.undo_push(message="Mouse")
    key("M")
    yield
    assert h.get_current_view3d_tool_id(ctx) == 'sketch_mode.move_array_tool'
    key("LEFTMOUSE")
    yield
    key("LEFT_CTRL")
    key("X")
    x, y = region.x+region.width//2+170, region.y+region.height//2
    window.event_simulate(type="MOUSEMOVE", value="NOTHING", x=x, y=y)
    yield
    for value in ("PRESS","RELEASE"):
        window.event_simulate(type="LEFTMOUSE", value=value, x=x, y=y)
    yield
    assert len(parent.data.edges)==2
    assert overlay.OVERLAY_STATE.measurement[0] == "Serie"
    event("PLUS", "PRESS", shift=True, unicode="*")
    event("PLUS", "RELEASE", shift=True)
    key("FIVE")
    yield
    assert overlay._measure_content(overlay.OVERLAY_STATE, 'LIVE') == ("Serie", "*5", True)
    key("RET")
    yield
    assert len(parent.data.edges)==6
    key("G")
    yield
    assert overlay.OVERLAY_STATE.modal_active and not overlay.OVERLAY_STATE.typed_buffer
    assert overlay.OVERLAY_STATE.cursor_badge != "+"
    key("ESC")
    yield
    assert len(parent.data.edges)==6
    kernel.select_all(h.ensure_sketch_context(parent),True)
    key("G")
    yield
    key("LEFT_CTRL")
    key("X")
    window.event_simulate(type="MOUSEMOVE",value="NOTHING",x=x,y=y)
    yield
    for name in ("FIVE","ZERO","C","M","RET"):
        key(name)
    yield
    assert len(parent.data.edges)==12, len(parent.data.edges)
    key("RET")
    yield
    print("M click + CTRL + *5 + fresh G + 50cm PASS",flush=True)
    h.exit_all_sketch_contexts(ctx)
    for letter in "AB":
        parent = group(letter)
        group("Child"+letter, parent)
    select("A", "B")
    bpy.ops.ed.undo_push(message="Roots")
    yield
    key("DEL")
    yield
    print("ROOT DELETE", list(bpy.data.objects.keys()), [op.bl_idname for op in window.modal_operators], flush=True)
    names = {"A","B","ChildA","ChildB"}
    assert not names.intersection(bpy.data.objects.keys())
    key("Z",ctrl=True)
    yield
    assert names.issubset(bpy.data.objects.keys())
    assert bpy.data.objects["ChildA"].parent == bpy.data.objects["A"]
    key("Z",ctrl=True,shift=True)
    yield
    assert not names.intersection(bpy.data.objects.keys())
    parent = group("Parent")
    h.enter_sketch_context(ctx, parent)
    for letter in "CDE":
        item = group(letter, parent)
        group("Child"+letter, item)
    bpy.data.objects["ChildE"]["sketch_locked"] = True
    select("C","D","E")
    bpy.ops.ed.undo_push(message="Children")
    yield
    for shortcut in ("DEL","X"):
        key(shortcut)
        yield
        assert not {"C","D","ChildC","ChildD"}.intersection(bpy.data.objects.keys())
        assert bpy.data.objects["ChildE"].parent == bpy.data.objects["E"]
        key("Z",ctrl=True)
        yield
        assert bpy.data.objects["ChildC"].parent == bpy.data.objects["C"]
        assert set(o.name for o in ctx.selected_objects) == {"C","D","E"}
    print("ROOTS + NESTED + LOCK + UNDO PASS",flush=True)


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
