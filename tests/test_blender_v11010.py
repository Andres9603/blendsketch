"""K10. Panel bounds, active menus, modifiers, nested group exits and native tools."""
from pathlib import Path
from types import SimpleNamespace as NS
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import hierarchy as h, viewport_overlay as hud, shortcuts
from blender_addon.operators.input import rectangle_character


def layout_checks():
    bounds = (190, 830, 570)
    region = NS(width=1100, height=570)
    for ui in (.8, 1., 1.25, 1.5, 1.875, 2.):
        for x in (174, 191, 395, 550, 828, 892):
            for y in (2, 30, 75, 199, 515, 568):
                cx, cy = hud._cursor_icon_center(region, x, y, bounds, ui)
                assert 190 + 17*ui <= cx <= 830 - 17*ui
                assert 17*ui <= cy <= 570 - 17*ui
                w, ht = 220*ui, 46*ui
                a, b = hud._measure_position(bounds, (x,y), (w,ht), ui)
                assert a >= 190 and a+w <= 830 and b >= 0 and b+ht <= 570
                assert not (a <= x <= a+w and b <= y <= b+ht)
                assert a+w <= cx-15*ui or a >= cx+15*ui or b+ht <= cy-15*ui or b >= cy+15*ui
    assert hud._measure_position((0,500,80),(200,52),(180,28),1.) == (240,46)
    assert hud._fit_text("123456789cm", 5, len, tail=True) == "…89cm"
    assert hud._fit_text("Revisa la base", 7, len) == "Revisa…"
    assert hud._fit_text("ABC", 0, len) == ""
    state = hud.OverlayState()
    state.modal_active, state.measure_cursor = True, (12, 55, 77)
    state.measurement, state.typed_buffer = ("Ancho", ""), "1.5;45"
    assert hud._measure_content(state, 'TYPED') == ("Ángulo", "1.5;45", True)
    for kind, char, expected in (("COMMA",";",";"), ("NUMPAD_PERIOD",",","."), ("SEMI_COLON",";",";")):
        event = NS(value='PRESS', type=kind, unicode=char, ctrl=False, alt=False, oskey=False, shift=True)
        assert rectangle_character(event, "2") == expected
    print("PASS K10 cursor, diagnostics, suffixes, keypad and Latin separators")


def group_checks(ctx):
    assert h.set_view3d_tool_safe(ctx, "builtin.move")
    parent, child = [h.create_sketch_group_object(ctx, name, h.KERNEL.create_context())
                     for name in ("Outer", "Inner")]
    child.parent = parent
    parent.rotation_euler = (.4, .1, .8)
    parent.scale = (2., .5, 3.)
    child.rotation_euler = (0., .5, .25)
    child.scale = (1.7, .65, 1.)
    child["sketch_axes_custom"] = True
    child["sketch_axes_x_local"] = (1., 1., 0.)
    child["sketch_axes_y_local"] = (-1., 1., 0.)
    child["sketch_axes_origin_local"] = (2., 3., 1.)
    ctx.view_layer.update()
    assert h.enter_sketch_context(ctx, child)
    origin, x, y, z, custom = h.get_working_axes_world(ctx)
    assert custom and (origin-child.matrix_world @ Vector((2.,3.,1.))).length < 1e-5
    assert (x-(child.matrix_world.to_3x3() @ Vector((1.,1.,0.))).normalized()).length < 1e-5
    assert abs(x.dot(y)) < 1e-5 and (x.cross(y)-z).length < 1e-5
    hud.set_overlay_cursor(ctx, 20, 20, "MOVE", "+")
    hud.set_overlay_cursor(ctx, 20, 20, "LINE")
    assert not hud.OVERLAY_STATE.cursor_badge
    assert bpy.ops.sketch_mode.choose_drawing(shape='circle') == {'FINISHED'}
    entries = []

    def record(op, **props):
        result = NS(**props)
        if op == "sketch_mode.choose_drawing":
            entries.append(result)
        return result

    layout = NS(operator=record, label=lambda **kw: None, separator=lambda: None)
    shortcuts.VIEW3D_MT_sketch_add.draw(NS(layout=layout, bl_idname="test"), ctx)
    assert {item.shape for item in entries if item.depress} == {"circle"}
    assert {item.shape for item in entries} == set(shortcuts._DRAW_ENTRIES)
    hud.OVERLAY_STATE.modal_active = True
    assert not shortcuts.can_draw_in_group(ctx)
    assert bpy.ops.sketch_mode.shortcut_action(slot_id="edit_menu") == {'PASS_THROUGH'}
    hud.OVERLAY_STATE.modal_active = False
    assert h.exit_sketch_context(ctx)
    assert h.get_editing_context_object(ctx) == parent and not hud.OVERLAY_STATE.cursor_tool_key
    hud.set_overlay_cursor(ctx, 20, 20, "MOVE", "+")
    h.exit_all_sketch_contexts(ctx)
    assert h.get_current_view3d_tool_id(ctx) == "builtin.move"
    assert not hud.OVERLAY_STATE.cursor_badge and not bpy.ops.sketch_mode.shortcut_action.poll()
    print("PASS K10 nested groups, axes, menu highlight, tool changes and exit")


addon.register()
try:
    layout_checks()
    area = next(a for a in bpy.context.screen.areas if a.type == "VIEW_3D")
    region = next(r for r in area.regions if r.type == "WINDOW")
    with bpy.context.temp_override(area=area, region=region):
        group_checks(bpy.context)
finally:
    addon.unregister()
