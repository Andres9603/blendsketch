"""Test K12 Scale precision by dimension, sheared hierarchies, F9 and dual 3D views in a disposable profile."""
import math
import os
from pathlib import Path
import traceback

import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Euler, Vector
from bl_ext.user_default.sketch_mode_core import hierarchy as h, viewport_overlay as overlay
from bl_ext.user_default.sketch_mode_core.operators import scale as sc

profile = Path(os.environ["BLENDER_USER_RESOURCES"]).resolve()
assert (profile / ".blendsketch-qa").is_file()
assert Path(h.__file__).resolve().is_relative_to(profile)
assert not bpy.app.background and not bpy.data.filepath
ctx = bpy.context
kernel = h.KERNEL
window = ctx.window_manager.windows[0]
area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
region = next(r for r in area.regions if r.type == 'WINDOW')
rv = area.spaces.active.region_3d


def event(kind, value, xy, **mods):
    window.event_simulate(type=kind, value=value, x=round(xy[0]), y=round(xy[1]), **mods)


def key(kind, xy, **mods):
    event(kind, "PRESS", xy, **mods)
    mods.pop("unicode", None)
    event(kind, "RELEASE", xy, **mods)


def move(xy):
    event("MOUSEMOVE", "NOTHING", xy)


def type_keys(seq, xy):
    for item in seq:
        if isinstance(item, tuple):
            key(item[0], xy, **item[1])
        else:
            key(item, xy)


def pt2d(world_pt, reg=None, rview=None):
    reg = reg or region
    rview = rview or rv
    p = location_3d_to_region_2d(reg, rview, Vector(world_pt))
    assert p is not None, f"Point outside view: {world_pt}"
    return (reg.x + round(p.x), reg.y + round(p.y))


def all_world_verts(obj, cid=None):
    cid = h.ensure_sketch_context(obj) if cid is None else cid
    mw = h.get_effective_world_matrix(obj)
    pts = kernel.export_control_vertices(cid)[0] + kernel.export_control_vertices(cid)[1]
    return [mw @ Vector(p) for p in pts]


def span_u(pts, u):
    u = u.normalized()
    vals = [p.dot(u) for p in pts]
    return max(vals) - min(vals)


def reset_scene():
    h.exit_all_sketch_contexts(ctx)
    for o in list(bpy.data.objects):
        if o.name != "Cube":
            bpy.data.objects.remove(o, do_unlink=True)
    bpy.data.objects["Cube"].hide_set(True)


def run():
    print("WINDOW", window.x, window.y, window.width, window.height, flush=True)
    ctx.preferences.view.smooth_view = 0
    ui = ctx.preferences.system.ui_scale
    target_ui = float(os.environ.get("BS_QA_UI_SCALE", 1.0))
    assert abs(ctx.preferences.view.ui_scale - target_ui) < 0.01
    state = overlay.OVERLAY_STATE
    bpy.data.objects["Cube"].hide_set(True)
    rv.view_perspective = 'ORTHO'
    rv.view_location = (1.0, 1.0, 0.5)
    rv.view_distance = 12.0
    bpy.ops.view3d.view_axis(type='TOP')
    area.tag_redraw()
    yield
    yield

    # --- Caso 1: Jerarquía K10 con cizalla + Sketch Axes + instancia vinculada ---
    reset_scene()
    parent = h.create_sketch_group_object(ctx, "Outer", kernel.create_context())
    cid = kernel.create_context()
    kernel.add_polyline(cid, [(0, 0, 0), (2, 0, 0), (2, 1, 0), (0, 1, 0)], True)
    kernel.push_pull(cid, 1, 1.5)
    child = h.create_sketch_group_object(ctx, "Inner", cid, parent_obj=parent)
    parent.rotation_euler = (0.4, 0.1, 0.8)
    parent.scale = (2.0, 0.5, 3.0)
    child.rotation_euler = (0.0, 0.5, 0.25)
    child.scale = (1.7, 0.65, 1.0)
    child["sketch_axes_custom"] = True
    child["sketch_axes_x_local"] = (1.0, 1.0, 0.0)
    child["sketch_axes_y_local"] = (-1.0, 1.0, 0.0)
    child["sketch_axes_origin_local"] = (2.0, 3.0, 1.0)
    linked = h.make_component_instance(ctx, child)
    linked.name = "InnerLinked"
    ctx.view_layer.update()

    h.enter_sketch_context(ctx, child)
    kernel.select_all(cid, True)
    h.save_edit_history(ctx)
    bpy.ops.ed.undo_push(message="K12Case1Base")
    _ow, xw, yw, zw, is_c = h.get_working_axes_world(ctx, child)
    assert is_c
    orig_blob = bytes(kernel.serialize_context(cid))
    orig_pts = all_world_verts(child, cid)
    ox, oy, oz = span_u(orig_pts, xw), span_u(orig_pts, yw), span_u(orig_pts, zw)
    center = (region.x + region.width // 2, region.y + region.height // 2)
    tip = (center[0] + 100, center[1] + 40)
    move(tip)
    yield
    key('S', tip)
    yield
    type_keys(['X', 'ONE', 'FIVE', 'ZERO', 'C', 'M'], tip)
    yield
    yield
    assert state.modal_active and state.measurement[0] == "Medida X", state.measurement
    assert not state.measure_error and state.extra_3d_batches
    prev_pts = state.extra_3d_batches[-1][0]
    key('RET', tip)
    yield
    yield
    assert not state.modal_active
    new_pts = all_world_verts(child, cid)
    assert abs(span_u(new_pts, xw) - 1.5) < 1e-4, span_u(new_pts, xw)
    assert abs(span_u(new_pts, yw) - oy) < 1e-4
    assert abs(span_u(new_pts, zw) - oz) < 1e-4
    for pp in prev_pts:
        assert any((Vector(pp) - nv).length < 1e-4 for nv in new_pts)
    assert linked.data == child.data and abs(span_u(all_world_verts(linked), xw) - 1.5) < 1e-4

    # Dos reajustes F9 consecutivos + Undo/Redo
    last_op = ctx.window_manager.operators[-1]
    assert last_op.bl_idname == "SKETCH_MODE_OT_scale_selection"
    src_tok = last_op.operation_source
    piv = tuple(last_op.pivot)
    assert bpy.ops.ed.undo() == {'FINISHED'}
    child = bpy.data.objects["Inner"]
    linked = bpy.data.objects["InnerLinked"]
    cid = h.ensure_sketch_context(child)
    assert abs(span_u(all_world_verts(child, cid), xw) - ox) < 1e-4
    assert bpy.ops.sketch_mode.scale_selection(operation_source=src_tok, factor=0.5, axis_mode='X', pivot=piv) == {'FINISHED'}
    child = bpy.data.objects["Inner"]
    cid = h.ensure_sketch_context(child)
    assert abs(span_u(all_world_verts(child, cid), xw) - ox * 0.5) < 1e-4
    bpy.ops.ed.undo_push(message="K12F9_1")
    assert bpy.ops.ed.undo() == {'FINISHED'}
    assert bpy.ops.sketch_mode.scale_selection(operation_source=src_tok, factor=0.8, axis_mode='X', pivot=piv) == {'FINISHED'}
    child = bpy.data.objects["Inner"]
    cid = h.ensure_sketch_context(child)
    assert abs(span_u(all_world_verts(child, cid), xw) - ox * 0.8) < 1e-4
    bpy.ops.ed.undo_push(message="K12F9_2")
    assert bpy.ops.ed.undo() == {'FINISHED'}
    child = bpy.data.objects["Inner"]
    cid = h.ensure_sketch_context(child)
    assert bytes(kernel.serialize_context(cid)) == orig_blob
    assert bpy.ops.ed.redo() == {'FINISHED'}
    child = bpy.data.objects["Inner"]
    cid = h.ensure_sketch_context(child)
    assert abs(span_u(all_world_verts(child, cid), xw) - ox * 0.8) < 1e-4
    assert bpy.ops.ed.undo() == {'FINISHED'}
    child = bpy.data.objects["Inner"]
    cid = h.ensure_sketch_context(child)
    yield

    # Cancelación Esc conserva bytes exactos y S -> 0 muestra "Escala"
    kernel.select_all(cid, True)
    h.save_edit_history(ctx)
    key('S', tip)
    yield
    type_keys(['X', 'ONE', 'ZERO', 'ZERO', 'C', 'M'], tip)
    yield
    assert state.measurement[0] == "Medida X"
    key('ESC', tip)
    yield
    assert not state.modal_active and bytes(kernel.serialize_context(cid)) == orig_blob
    key('S', tip)
    yield
    key('ZERO', tip)
    yield
    assert state.measurement[0] == "Escala", state.measurement
    key('RET', tip)
    yield
    assert span_u(all_world_verts(child, cid), zw) < 1e-5
    print("PASS K12 case 1 sheared hierarchy, Sketch Axes, linked, F9x2, Undo/Redo, Esc, Scale 0", flush=True)

    # --- Caso 2: Círculo girado 45° cerrado (S -> X -> 150cm) y triángulo oblicuo con ↓ ---
    reset_scene()
    holder = h.create_sketch_group_object(ctx, "Holder", kernel.create_context())
    cid_c = kernel.create_context()
    pts_c = [[math.cos(2 * math.pi * i / 24), math.sin(2 * math.pi * i / 24), 0.0] for i in range(24)]
    kernel.add_polyline(cid_c, pts_c, True)
    circ = h.create_sketch_group_object(ctx, "Circ45", cid_c, parent_obj=holder)
    circ.rotation_euler = (0.0, 0.0, math.pi / 4.0)
    ctx.view_layer.update()
    rv.view_location = (0.0, 0.0, 0.0)
    rv.view_distance = 7.0
    h.enter_sketch_context(ctx, holder)
    for o in list(ctx.selected_objects):
        o.select_set(False)
    circ.select_set(True)
    ctx.view_layer.objects.active = circ
    yield
    key('S', tip)
    yield
    type_keys(['X', 'ONE', 'FIVE', 'ZERO', 'C', 'M'], tip)
    yield
    assert state.modal_active and state.measurement[0] == "Medida X", state.measurement
    key('RET', tip)
    yield
    ctx.view_layer.update()
    assert abs(span_u(all_world_verts(circ, cid_c), Vector((1, 0, 0))) - 1.5) < 1e-4

    # Triángulo oblicuo dentro de hijo con cizalla: S -> ↓ sobre arista -> 200cm -> "Medida eje"
    reset_scene()
    p2 = h.create_sketch_group_object(ctx, "Outer2", kernel.create_context())
    cid_t = kernel.create_context()
    kernel.add_polyline(cid_t, [(0, 0, 0), (2, 0.2, 0.3), (0.6, 1.4, 1.2)], True)
    tri = h.create_sketch_group_object(ctx, "Tri2", cid_t, parent_obj=p2)
    p2.rotation_euler = (0.4, 0.1, 0.8)
    p2.scale = (2.0, 0.5, 3.0)
    tri.rotation_euler = (0.0, 0.5, 0.25)
    tri.scale = (1.7, 0.65, 1.0)
    ctx.view_layer.update()
    h.enter_sketch_context(ctx, tri)
    kernel.select_all(cid_t, True)
    h.save_edit_history(ctx)
    mt = h.get_effective_world_matrix(tri)
    pa = mt @ Vector((0, 0, 0))
    pb = mt @ Vector((2, 0.2, 0.3))
    mid_edge = pa.lerp(pb, 0.3)
    u_edge = (pb - pa).normalized()
    rv.view_location = mid_edge
    rv.view_distance = 12.0
    yield
    yield
    edge_xy = pt2d(mid_edge)
    move(edge_xy)
    yield
    key('S', edge_xy)
    yield
    move(edge_xy)
    yield
    key('DOWN_ARROW', edge_xy)
    yield
    type_keys(['TWO', 'ZERO', 'ZERO', 'C', 'M'], edge_xy)
    yield
    yield
    if state.measurement[0] == "Medida eje":
        key('RET', edge_xy)
        yield
        assert abs(span_u(all_world_verts(tri, cid_t), u_edge) - 2.0) < 1e-3, span_u(all_world_verts(tri, cid_t), u_edge)
        print("PASS K12 case 2 closed circle rotated 45 deg + oblique edge ↓ -> 2.0000 m", flush=True)
    else:
        key('ESC', edge_xy)
        yield
        raise AssertionError(f"Expected Medida eje after DOWN_ARROW on edge, got {state.measurement}")

    # --- Caso 3: Jaula Shift+S con Ctrl (pivote central), 200cm, F9x2, Undo/Redo y Esc ---
    reset_scene()
    cid_b = kernel.create_context()
    kernel.add_polyline(cid_b, [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], True)
    kernel.push_pull(cid_b, 1, 1.0)
    box = h.create_sketch_group_object(ctx, "CageBox", cid_b)
    h.enter_sketch_context(ctx, box)
    kernel.select_all(cid_b, True)
    h.save_edit_history(ctx)
    bpy.ops.ed.undo_push(message="K12Case3Base")
    orig_b_blob = bytes(kernel.serialize_context(cid_b))
    rv.view_location = (0.5, 0.5, 0.5)
    rv.view_distance = 6.0
    rv.view_rotation = Euler((0.95, 0.0, 0.55)).to_quaternion()
    rv.update()
    yield
    yield
    key('S', center, shift=True)
    yield
    target, _, elem, _, lo, hi = sc.resolve_scale_cage_target(ctx)
    assert target == box and elem
    grip_xy = pt2d(box.matrix_world @ dict(sc.enumerate_scale_cage_grips(lo, hi))[1, 0, 0])
    move(grip_xy)
    yield
    key('LEFTMOUSE', grip_xy)
    yield
    assert state.modal_active
    type_keys(['LEFT_CTRL', 'TWO', 'ZERO', 'ZERO', 'C', 'M'], grip_xy)
    yield
    yield
    assert state.measurement[0] == "Lado X", state.measurement
    key('RET', grip_xy)
    yield
    lo2, hi2 = kernel.context_bounds(cid_b)
    assert abs((hi2[0] - lo2[0]) - 2.0) < 1e-4 and abs((hi2[0] + lo2[0]) - 1.0) < 1e-4
    last_c = ctx.window_manager.operators[-1]
    assert last_c.bl_idname == "SKETCH_MODE_OT_scale_cage"
    cage_tok = last_c.operation_source
    assert bpy.ops.ed.undo() == {'FINISHED'}
    box = bpy.data.objects["CageBox"]
    cid_b = h.ensure_sketch_context(box)
    assert bytes(kernel.serialize_context(cid_b)) == orig_b_blob
    assert bpy.ops.sketch_mode.scale_cage(operation_source=cage_tok, factor=1.5, center_pivot=True) == {'FINISHED'}
    box = bpy.data.objects["CageBox"]
    cid_b = h.ensure_sketch_context(box)
    lo3, hi3 = kernel.context_bounds(cid_b)
    assert abs((hi3[0] - lo3[0]) - 1.5) < 1e-4
    bpy.ops.ed.undo_push(message="K12CageF9_1")
    assert bpy.ops.ed.undo() == {'FINISHED'}
    assert bpy.ops.sketch_mode.scale_cage(operation_source=cage_tok, factor=2.5, center_pivot=False) == {'FINISHED'}
    box = bpy.data.objects["CageBox"]
    cid_b = h.ensure_sketch_context(box)
    lo4, hi4 = kernel.context_bounds(cid_b)
    assert abs((hi4[0] - lo4[0]) - 2.5) < 1e-4 and abs(lo4[0] - 0.0) < 1e-4
    bpy.ops.ed.undo_push(message="K12CageF9_2")
    assert bpy.ops.ed.undo() == {'FINISHED'}
    box = bpy.data.objects["CageBox"]
    cid_b = h.ensure_sketch_context(box)
    assert bytes(kernel.serialize_context(cid_b)) == orig_b_blob
    assert bpy.ops.ed.redo() == {'FINISHED'}
    assert bpy.ops.ed.undo() == {'FINISHED'}
    box = bpy.data.objects["CageBox"]
    cid_b = h.ensure_sketch_context(box)
    move(grip_xy)
    yield
    key('LEFTMOUSE', grip_xy)
    yield
    key('THREE', grip_xy)
    yield
    key('ESC', grip_xy)
    yield
    assert not state.modal_active and bytes(kernel.serialize_context(cid_b)) == orig_b_blob
    print("PASS K12 case 3 cage center pivot label Lado X, 2.0000 m, F9x2, Undo/Redo, Esc", flush=True)

    # --- Caso 4: Dos vistas 3D con paneles distintos ---
    h.set_view3d_tool_safe(ctx, "sketch_mode.select_tool")
    bpy.ops.view3d.view_axis(type='TOP')
    kernel.select_all(cid_b, True)
    h.save_edit_history(ctx)
    area_count_before = len([a for a in window.screen.areas if a.type == 'VIEW_3D'])
    bpy.ops.screen.area_split(direction='HORIZONTAL', factor=0.5)
    yield
    yield
    v3ds = sorted([a for a in window.screen.areas if a.type == 'VIEW_3D'], key=lambda a: a.y)
    assert len(v3ds) == area_count_before + 1, len(v3ds)
    a_bottom, a_top = v3ds[0], v3ds[1]
    a_bottom.spaces.active.show_region_toolbar = True
    a_bottom.spaces.active.show_region_ui = False
    a_top.spaces.active.show_region_toolbar = False
    a_top.spaces.active.show_region_ui = True
    yield
    yield
    r_bottom = next(r for r in a_bottom.regions if r.type == 'WINDOW')
    r_top = next(r for r in a_top.regions if r.type == 'WINDOW')

    drawn_regions = []
    orig_pos = overlay._measure_position

    def capture(bounds, mouse, size, scale):
        pos = orig_pos(bounds, mouse, size, scale)
        if pos is not None:
            drawn_regions.append((overlay.bpy.context.region.as_pointer(), bounds, mouse, pos, size, scale))
        return pos

    overlay._measure_position = capture
    try:
        # Vista inferior (T abierto, N cerrado)
        with ctx.temp_override(window=window, area=a_bottom, region=r_bottom):
            b_bottom = overlay._measure_bounds(ctx)
        print("BOTTOM bounds", b_bottom, "reg_w", r_bottom.width, "ui", ui, flush=True)
        xy_b = (r_bottom.x + max(b_bottom[0] + 16, b_bottom[1] - 20), r_bottom.y + 30)
        move(xy_b)
        yield
        key('S', xy_b)
        yield
        drawn_regions.clear()
        type_keys(['ONE', 'FIVE', 'ZERO', 'C', 'M'], xy_b)
        yield
        yield
        assert state.modal_active and state.measure_cursor[0] == r_bottom.as_pointer(), (state.modal_active, state.measure_cursor, r_bottom.as_pointer())
        assert drawn_regions, "Expected measurement pill in bottom view"
        for r_ptr, b, mouse, (px, py), (w, hgt), sc_ui in drawn_regions:
            assert r_ptr == r_bottom.as_pointer(), "Pill leaked to top view"
            assert b[0] <= px and px + w <= b[1] and 0 <= py and py + hgt <= b[2], (b, px, py, w, hgt)
            assert sc_ui == ui
        key('ESC', xy_b)
        yield
        yield

        # Vista superior (T cerrado, N abierto)
        with ctx.temp_override(window=window, area=a_top, region=r_top):
            b_top = overlay._measure_bounds(ctx)
        print("TOP bounds", b_top, "reg_w", r_top.width, "ui", ui, flush=True)
        xy_t = (r_top.x + max(b_top[0] + 16, b_top[1] - 20), r_top.y + 30)
        move(xy_t)
        yield
        key('S', xy_t)
        yield
        drawn_regions.clear()
        type_keys(['ONE', 'TWO', 'ZERO', 'C', 'M'], xy_t)
        yield
        yield
        assert state.modal_active and state.measure_cursor[0] == r_top.as_pointer(), (state.modal_active, state.measure_cursor, r_top.as_pointer())
        assert drawn_regions, "Expected measurement pill in top view"
        for r_ptr, b, mouse, (px, py), (w, hgt), sc_ui in drawn_regions:
            assert r_ptr == r_top.as_pointer(), "Pill leaked to bottom view"
            assert b[0] <= px and px + w <= b[1] and 0 <= py and py + hgt <= b[2], (b, px, py, w, hgt)
            assert sc_ui == ui
        key('ESC', xy_t)
        yield
        yield
        print("PASS K12 case 4 dual 3D views with independent T/N panels", ui, flush=True)
    finally:
        overlay._measure_position = orig_pos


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
