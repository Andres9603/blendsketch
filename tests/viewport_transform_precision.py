"""Test K8 interactive precision for Move, Push/Pull, Offset and Rotate in a disposable profile."""
import math
import os
from pathlib import Path
import traceback

import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Euler, Vector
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
rv = area.spaces.active.region_3d


def event(kind, value, xy, **mods):
    window.event_simulate(type=kind, value=value, x=round(xy[0]), y=round(xy[1]), **mods)


def key(kind, xy, **mods):
    event(kind, "PRESS", xy, **mods)
    mods.pop("unicode", None)
    event(kind, "RELEASE", xy, **mods)


def move(xy):
    event("MOUSEMOVE", "NOTHING", xy)


def pt2d(world_pt):
    p = location_3d_to_region_2d(region, rv, Vector(world_pt))
    assert p is not None, f"Point outside view: {world_pt}"
    return (region.x + round(p.x), region.y + round(p.y))


def world_verts(obj):
    return [obj.matrix_world @ v.co for v in obj.data.vertices]


def assert_preview_in_mesh(preview_pts, obj, tol=1e-4, msg=""):
    verts = world_verts(obj)
    for p in preview_pts:
        pv = Vector(p)
        assert any((pv - v).length <= tol for v in verts), (msg, pv, verts[:12])


def type_keys(seq, xy):
    for item in seq:
        if isinstance(item, tuple):
            key(item[0], xy, **item[1])
        else:
            key(item, xy)


def reset_scene_objs():
    h.exit_all_sketch_contexts(ctx)
    for o in list(bpy.data.objects):
        if o.name != "Cube":
            bpy.data.objects.remove(o, do_unlink=True)
    bpy.data.objects["Cube"].hide_set(True)


def run():
    print("WINDOW", window.x, window.y, window.width, window.height, flush=True)
    ctx.preferences.view.smooth_view = 0
    state = overlay.OVERLAY_STATE
    bpy.data.objects["Cube"].hide_set(True)
    rv.view_perspective = 'ORTHO'
    rv.view_location = (1.0, 1.0, 0.0)
    rv.view_distance = 10.0
    bpy.ops.view3d.view_axis(type='TOP')
    area.tag_redraw()
    yield
    yield

    # 1. MOVE + ARRAYS + LINKED INSTANCE + ESC
    cid = kernel.create_context()
    kernel.add_polyline(cid, [(0, 0, 0), (2, 0, 0), (2, 1, 0), (0, 1, 0)], True)
    m_obj = h.create_sketch_group_object(ctx, "MoveGrp", cid)
    h.enter_sketch_context(ctx, m_obj)
    kernel.select_all(cid, True)
    h.save_edit_history(ctx)
    bpy.ops.ed.undo_push(message="MoveStart")
    base_xy = pt2d((0, 0, 0))
    right_xy = (base_xy[0] + 120, base_xy[1])
    before_m = bytes(kernel.serialize_context(cid))

    move(base_xy)
    yield
    key("G", base_xy)
    yield
    type_keys(("FIVE", "ZERO", "C", "M"), base_xy)
    yield
    assert state.measure_error == "Marca la dirección" and not state.extra_3d_batches, state.measure_error
    key("RET", base_xy)
    yield
    key("LEFTMOUSE", base_xy)
    yield
    assert state.modal_active and bytes(kernel.serialize_context(cid)) == before_m

    key("X", base_xy)
    yield
    assert not state.measure_error and state.extra_3d_batches
    key("BACK_SPACE", base_xy)
    yield
    assert state.typed_buffer == "50c" and state.measure_error == "Revisa la distancia"
    key("RET", base_xy)
    yield
    key("LEFTMOUSE", base_xy)
    yield
    assert state.modal_active and state.typed_buffer == "50c" and bytes(kernel.serialize_context(cid)) == before_m

    key("M", base_xy)
    yield
    assert not state.measure_error
    prev_m = [Vector(p) for p in state.extra_3d_batches[0][0]]
    key("LEFTMOUSE", base_xy)
    yield
    assert not state.modal_active
    assert_preview_in_mesh(prev_m, m_obj, msg="Move 50cm click")
    assert abs(min(v.x for v in world_verts(m_obj)) - 0.5) < 1e-4
    key("Z", base_xy, ctrl=True)
    yield
    m_obj = bpy.data.objects["MoveGrp"]
    cid = h.ensure_sketch_context(m_obj)
    assert abs(min(v.x for v in world_verts(m_obj))) < 1e-4

    # -50cm via Enter
    kernel.select_all(cid, True)
    move(base_xy)
    yield
    key("G", base_xy)
    yield
    key("X", base_xy)
    move(right_xy)
    type_keys(("MINUS", "FIVE", "ZERO", "C", "M"), right_xy)
    yield
    prev_neg = [Vector(p) for p in state.extra_3d_batches[0][0]]
    key("RET", right_xy)
    yield
    assert not state.modal_active
    assert_preview_in_mesh(prev_neg, m_obj, msg="Move -50cm Enter")
    assert abs(min(v.x for v in world_verts(m_obj)) + 0.5) < 1e-4
    key("Z", right_xy, ctrl=True)
    yield
    m_obj = bpy.data.objects["MoveGrp"]
    cid = h.ensure_sketch_context(m_obj)

    # Ctrl copy + 50cm + click -> POST_ARRAY with empty buffer -> *0 kept -> *5 -> /5 -> Undo/Redo
    kernel.select_all(cid, True)
    move(base_xy)
    yield
    key("G", base_xy)
    yield
    key("LEFT_CTRL", base_xy)
    key("X", base_xy)
    move(right_xy)
    type_keys(("FIVE", "ZERO", "C", "M"), right_xy)
    yield
    key("LEFTMOUSE", right_xy)
    yield
    assert state.modal_active and state.typed_buffer == "" and state.measurement[0] == "Serie"
    type_keys(("NUMPAD_ASTERIX", "ZERO", "RET"), right_xy)
    yield
    assert state.measure_error == "Usa *N o /N" and state.typed_buffer == "*0"
    type_keys(("BACK_SPACE", "FIVE", "RET"), right_xy)
    yield
    xs = sorted({round(v.co.x, 3) for v in m_obj.data.vertices})
    assert xs[-1] == 4.5, xs
    type_keys(("NUMPAD_SLASH", "FIVE", "NUMPAD_ENTER"), right_xy)
    yield
    xs = sorted({round(v.co.x, 3) for v in m_obj.data.vertices})
    assert 0.1 in xs and 2.5 in xs, xs
    key("RET", right_xy)
    yield
    assert not state.modal_active
    key("Z", right_xy, ctrl=True)
    yield
    assert len(bpy.data.objects["MoveGrp"].data.vertices) == 4
    key("Z", right_xy, ctrl=True, shift=True)
    yield
    assert len(bpy.data.objects["MoveGrp"].data.vertices) > 4
    key("Z", right_xy, ctrl=True)
    yield
    m_obj = bpy.data.objects["MoveGrp"]
    cid = h.ensure_sketch_context(m_obj)

    # Alt linked instance preview + native child + Esc
    sub_cid = kernel.create_context()
    kernel.add_polyline(sub_cid, [(0, 2, 0), (1, 2, 0), (1, 3, 0), (0, 3, 0)], True)
    m_child = h.create_sketch_group_object(ctx, "MoveChild", sub_cid, parent_obj=m_obj)
    nat = bpy.data.objects["Cube"].copy()
    nat.data = bpy.data.objects["Cube"].data.copy()
    nat.hide_set(False)
    ctx.collection.objects.link(nat)
    nat.parent = m_child
    ctx.view_layer.update()
    kernel.clear_all_selections()
    for o in list(ctx.selected_objects):
        o.select_set(False)
    m_child.select_set(True)
    ctx.view_layer.objects.active = m_child
    before_cnt = len(bpy.data.objects)
    key("G", base_xy)
    yield
    key("LEFT_ALT", base_xy)
    key("X", base_xy)
    move(right_xy)
    key("TWO", right_xy)
    yield
    assert state.cursor_badge == "L" and state.move_preview and len(bpy.data.objects) == before_cnt
    key("ESC", right_xy)
    yield
    assert not state.modal_active and not state.move_preview and len(bpy.data.objects) == before_cnt
    print("PASS K8 Viewport Move, direction guard, error, click/Enter, *0/*5//5, Alt Esc", flush=True)

    # 2. PUSH/PULL CLASSIC & MULTI-PUSH/PULL
    reset_scene_objs()
    cid = kernel.create_context()
    kernel.add_polyline(cid, [(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0)], True)
    pp_obj = h.create_sketch_group_object(ctx, "PPGrp", cid)
    h.enter_sketch_context(ctx, pp_obj)
    rv.view_location = (1.0, 1.0, 0.5)
    rv.view_distance = 10.0
    rv.view_rotation = Euler((1.0, 0.0, 0.65)).to_quaternion()
    bpy.ops.ed.undo_push(message="PPStart")
    yield
    yield
    face_xy = pt2d((1.0, 1.0, 0.0))
    up_xy = (face_xy[0], face_xy[1] + 50)
    before_pp = bytes(kernel.serialize_context(cid))
    h.set_view3d_tool_safe(ctx, "sketch_mode.push_pull_tool")
    move(face_xy)
    yield
    key("LEFTMOUSE", face_xy)
    yield
    move(up_xy)
    type_keys(("FIVE", "ZERO", "C"), up_xy)
    yield
    assert state.measure_error == "Revisa la distancia"
    key("RET", up_xy)
    yield
    key("LEFTMOUSE", up_xy)
    yield
    assert state.modal_active and bytes(kernel.serialize_context(cid)) == before_pp
    key("M", up_xy)
    yield
    prev_pp = [Vector(p) for p in state.extra_3d_batches[0][0]]
    key("LEFTMOUSE", up_xy)
    yield
    assert not state.modal_active
    assert_preview_in_mesh(prev_pp, pp_obj, msg="Push/Pull 50cm click")
    assert abs(max(v.z for v in world_verts(pp_obj)) - 0.5) < 1e-4, world_verts(pp_obj)

    top_xy = pt2d((1.0, 1.0, 0.5))
    move(top_xy)
    yield
    key("LEFTMOUSE", top_xy)
    yield
    type_keys(("MINUS", "TWO", "ZERO", "C", "M"), top_xy)
    yield
    prev_pp_n = [Vector(p) for p in state.extra_3d_batches[0][0]]
    key("RET", top_xy)
    yield
    assert not state.modal_active
    assert_preview_in_mesh(prev_pp_n, pp_obj, msg="Push/Pull -20cm Enter")
    assert abs(max(v.z for v in world_verts(pp_obj)) - 0.3) < 1e-4, world_verts(pp_obj)

    # Multi-Push/Pull on rotated & scaled box with linked instance
    reset_scene_objs()
    cid = kernel.create_context()
    kernel.add_polyline(cid, [(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0)], True)
    kernel.push_pull(cid, 1, 2.0, False)
    mpp_obj = h.create_sketch_group_object(ctx, "MPPGrp", cid)
    mpp_obj.rotation_euler.z = 0.35
    mpp_obj.scale = (1.2, 1.2, 1.5)
    mpp_link = h.make_component_instance(ctx, mpp_obj)
    mpp_link.name = "MPPLink"
    h.enter_sketch_context(ctx, mpp_obj)
    ctx.view_layer.update()
    mc = [float(mpp_obj.matrix_world[r][c]) for c in range(4) for r in range(4)]
    top_w = mpp_obj.matrix_world @ Vector((1, 1, 2))
    front_w = mpp_obj.matrix_world @ Vector((1, 0, 1))
    top_n = (mpp_obj.matrix_world.to_3x3() @ Vector((0, 0, 1))).normalized()
    front_n = (mpp_obj.matrix_world.to_3x3() @ Vector((0, -1, 0))).normalized()
    top_fid = kernel.pick_face(cid, list(top_w + top_n * 2), list(-top_n), mc).face_id
    front_fid = kernel.pick_face(cid, list(front_w + front_n * 2), list(-front_n), mc).face_id
    kernel.restore_selection_snapshot(cid, [top_fid, front_fid], [], [])
    h.save_edit_history(ctx)
    before_mpp = bytes(kernel.serialize_context(cid))
    bpy.ops.ed.undo_push(message="MPPStart")

    rv.view_location = tuple(mpp_obj.matrix_world @ Vector((1, 1, 1)))
    rv.view_distance = 12.0
    rv.view_rotation = Euler((1.05, 0.0, 0.45)).to_quaternion()
    yield
    yield
    seed_xy = pt2d(top_w)
    h.set_view3d_tool_safe(ctx, "sketch_mode.push_pull_normals_tool")
    move(seed_xy)
    yield
    key("LEFTMOUSE", seed_xy)
    yield
    op_mpp = window.modal_operators[0]
    assert op_mpp.offset_even is True
    key("LEFT_ALT", seed_xy)
    yield
    assert op_mpp.offset_even is False
    event("LEFT_ALT", "PRESS", seed_xy, alt=True)
    key("Z", seed_xy, alt=True)
    event("LEFT_ALT", "RELEASE", seed_xy)
    yield
    assert op_mpp.offset_even is False
    key("LEFT_ALT", seed_xy)
    yield
    assert op_mpp.offset_even is True
    type_keys(("FIVE", "ZERO", "C", "M"), seed_xy)
    yield
    key("ESC", seed_xy)
    yield
    assert not state.modal_active and bytes(kernel.serialize_context(cid)) == before_mpp

    # TAB -> INDIVIDUAL -> VECTOR + X lock after typing 50cm + F9 -0.5 + Undo/Redo
    key("LEFTMOUSE", seed_xy)
    yield
    key("TAB", seed_xy)
    yield
    key("TAB", seed_xy)
    yield
    type_keys(("FIVE", "ZERO", "C", "M"), seed_xy)
    yield
    key("X", seed_xy)
    yield
    prev_vec = [Vector(p) for p in state.extra_3d_batches[-2][0]]
    key("RET", seed_xy)
    yield
    assert not state.modal_active
    assert_preview_in_mesh(prev_vec, mpp_obj, msg="Multi-PP VECTOR X 50cm")
    assert mpp_obj.data == bpy.data.objects["MPPLink"].data
    last_op = ctx.window_manager.operators[-1]
    last_op.properties.distance = -0.5
    assert bpy.ops.ed.undo_redo("EXEC_DEFAULT", True) == {'FINISHED'}
    yield
    mpp_obj = bpy.data.objects["MPPGrp"]
    assert min(v.x for v in world_verts(mpp_obj)) < -0.1
    key("Z", seed_xy, ctrl=True)
    yield
    assert bytes(kernel.serialize_context(h.ensure_sketch_context(bpy.data.objects["MPPGrp"]))) == before_mpp
    print("PASS K8 Viewport Push/Pull classic & Multi-Push/Pull (Alt/Alt+Z/TAB/X/F9/linked/Esc)", flush=True)

    # 3. OFFSET (face with hole, impossible dist, interior/exterior, double-click guard, open chain, linked)
    reset_scene_objs()
    cid = kernel.create_context()
    kernel.add_polyline(cid, [(0, 0, 0), (4, 0, 0), (4, 4, 0), (0, 4, 0)], True)
    kernel.add_polyline(cid, [(1.5, 1.5, 0), (2.5, 1.5, 0), (2.5, 2.5, 0), (1.5, 2.5, 0)], True)
    ident = [1.0 if i % 5 == 0 else 0.0 for i in range(16)]
    hole_id = kernel.pick_face(cid, [2.0, 2.0, 3.0], [0, 0, -1], ident).face_id
    kernel.restore_selection_snapshot(cid, [hole_id], [], [])
    kernel.delete_selected(cid)
    off_obj = h.create_sketch_group_object(ctx, "OffGrp", cid)
    off_link = h.make_component_instance(ctx, off_obj)
    off_link.name = "OffLink"
    h.enter_sketch_context(ctx, off_obj)
    rv.view_location = (2.0, 2.0, 0.0)
    rv.view_distance = 12.0
    bpy.ops.view3d.view_axis(type='TOP')
    bpy.ops.ed.undo_push(message="OffStart")
    yield
    yield
    before_off = bytes(kernel.serialize_context(cid))
    in_xy = pt2d((0.6, 0.6, 0.0))
    out_xy = pt2d((4.6, 2.0, 0.0))
    h.set_view3d_tool_safe(ctx, "sketch_mode.offset_tool")
    move(in_xy)
    yield
    key("LEFTMOUSE", in_xy)
    yield
    type_keys(("TWO", "ZERO", "C"), in_xy)
    yield
    assert state.measure_error == "Revisa la distancia"
    key("RET", in_xy)
    yield
    key("LEFTMOUSE", in_xy)
    yield
    assert state.modal_active and bytes(kernel.serialize_context(cid)) == before_off
    type_keys(("BACK_SPACE", "BACK_SPACE", "BACK_SPACE", "FIVE", "M"), in_xy)
    yield
    assert state.measure_error == "Distancia excesiva"
    key("RET", in_xy)
    yield
    assert state.modal_active and bytes(kernel.serialize_context(cid)) == before_off
    type_keys(("BACK_SPACE", "BACK_SPACE", "TWO", "ZERO", "C", "M"), in_xy)
    yield
    assert not state.measure_error
    prev_off = [Vector(p) for p in state.extra_3d_batches[-1][0]]
    key("LEFTMOUSE", in_xy)
    yield
    assert not state.modal_active
    assert_preview_in_mesh(prev_off, off_obj, msg="Offset 20cm interior click")
    assert kernel.pick_face(cid, [2.0, 2.0, 3.0], [0, 0, -1], ident) is None
    assert off_obj.data == bpy.data.objects["OffLink"].data
    last_op = ctx.window_manager.operators[-1]
    last_op.properties.distance = -0.3
    assert bpy.ops.ed.undo_redo("EXEC_DEFAULT", True) == {'FINISHED'}
    yield
    off_obj = bpy.data.objects["OffGrp"]
    cid = h.ensure_sketch_context(off_obj)
    assert any(abs(v.x - 0.3) < 1e-4 and abs(v.y - 0.3) < 1e-4 for v in world_verts(off_obj))

    # Exterior 20cm via Enter
    move(in_xy)
    yield
    key("LEFTMOUSE", in_xy)
    yield
    move(out_xy)
    type_keys(("TWO", "ZERO", "C", "M"), out_xy)
    yield
    assert state.label == "Exterior"
    prev_ext = [Vector(p) for p in state.extra_3d_batches[-1][0]]
    key("RET", out_xy)
    yield
    assert not state.modal_active
    assert_preview_in_mesh(prev_ext, off_obj, msg="Offset 20cm exterior Enter")

    # Double-click repeat guard when typed_buffer non-empty
    before_guard = bytes(kernel.serialize_context(cid))
    key("LEFTMOUSE", in_xy)
    yield
    type_keys(("TWO", "ZERO", "C", "LEFTMOUSE"), in_xy)
    yield
    assert state.modal_active and state.measure_error == "Revisa la distancia"
    assert bytes(kernel.serialize_context(cid)) == before_guard
    key("ESC", in_xy)
    yield
    assert not state.modal_active and bytes(kernel.serialize_context(cid)) == before_guard

    # Open 3-edge chain offset
    reset_scene_objs()
    cid = kernel.create_context()
    kernel.add_polyline(cid, [(0, 0, 0), (0, 2, 0), (2, 2, 0), (2, 0, 0)], False)
    ch_obj = h.create_sketch_group_object(ctx, "ChainGrp", cid)
    h.enter_sketch_context(ctx, ch_obj)
    kernel.select_all(cid, True)
    h.save_edit_history(ctx)
    rv.view_location = (1.0, 1.0, 0.0)
    rv.view_distance = 8.0
    bpy.ops.view3d.view_axis(type='TOP')
    yield
    yield
    cur_xy = pt2d((1.0, 1.0, 0.0))
    h.set_view3d_tool_safe(ctx, "sketch_mode.offset_tool")
    move(cur_xy)
    yield
    key("LEFTMOUSE", cur_xy)
    yield
    type_keys(("TWO", "ZERO", "C", "M"), cur_xy)
    yield
    prev_ch = [Vector(p) for p in state.extra_3d_batches[-1][0]]
    key("RET", cur_xy)
    yield
    assert not state.modal_active
    assert_preview_in_mesh(prev_ch, ch_obj, msg="Offset open chain 20cm")
    print("PASS K8 Viewport Offset (hole, 20c, impossible, exterior, guard, chain, F9, linked)", flush=True)

    # 4. ROTATE (element 1:12, 45 click, -90, 180; nested group copy cyan preview + *0/*3//3 + F9 + Esc)
    reset_scene_objs()
    r_root = h.create_sketch_group_object(ctx, "RotRoot", kernel.create_context())
    r_root.location = (1.0, 0.5, 0.0)
    r_root.rotation_euler.z = 0.25
    h.enter_sketch_context(ctx, r_root)
    scid = kernel.create_context()
    kernel.add_polyline(scid, [(0, 0, 0), (2, 0, 0), (2, 1, 0), (0, 1, 0)], True)
    r_sub = h.create_sketch_group_object(ctx, "RotSub", scid, parent_obj=r_root)
    ctx.view_layer.update()
    rv.view_location = tuple(r_sub.matrix_world @ Vector((1, 0.5, 0)))
    rv.view_distance = 10.0
    bpy.ops.view3d.view_axis(type='TOP')
    yield
    yield

    h.enter_sketch_context(ctx, r_sub)
    kernel.select_all(scid, True)
    h.save_edit_history(ctx)
    bpy.ops.ed.undo_push(message="RotElemStart")
    c_xy = pt2d(r_sub.matrix_world @ Vector((1, 0.5, 0)))
    arm_xy = (c_xy[0] + 100, c_xy[1] + 50)
    before_r = bytes(kernel.serialize_context(scid))

    key("R", c_xy)
    yield
    key("Z", c_xy)
    move(arm_xy)
    yield
    type_keys(("ONE", ("SEMI_COLON", {"shift": True, "unicode": ":"})), arm_xy)
    yield
    assert state.measure_error == "Revisa el ángulo"
    key("RET", arm_xy)
    yield
    assert state.modal_active and bytes(kernel.serialize_context(scid)) == before_r
    type_keys(("ONE", "TWO"), arm_xy)
    yield
    op_rot = window.modal_operators[0]
    exp_deg = math.copysign(math.degrees(math.atan2(1, 12)), op_rot.mouse_angle_rad or 1.0)
    assert not state.measure_error and abs(float(state.measurement[1].rstrip("°")) - exp_deg) < 0.05, (state.measurement, exp_deg)
    prev_r = [Vector(p) for p in state.extra_3d_batches[-1][0]]
    key("RET", arm_xy)
    yield
    assert not state.modal_active
    assert_preview_in_mesh(prev_r, r_sub, msg="Rotate 1:12 Enter")
    key("Z", arm_xy, ctrl=True)
    yield
    r_sub = bpy.data.objects["RotSub"]
    scid = h.ensure_sketch_context(r_sub)

    for seq, use_click in (
        (("ZERO",), None),
        (("FOUR", "FIVE"), True),
        (("MINUS", "NINE", "ZERO"), False),
        (("ONE", "EIGHT", "ZERO"), False),
    ):
        kernel.select_all(scid, True)
        key("R", c_xy)
        yield
        key("Z", c_xy)
        move(arm_xy)
        type_keys(seq, arm_xy)
        yield
        if use_click is None:
            assert state.measure_error == "Ángulo distinto de cero"
            key("BACK_SPACE", arm_xy)
            type_keys(("THREE", "ZERO"), arm_xy)
            yield
            assert not state.measure_error
            key("ESC", arm_xy)
            yield
            continue
        prev_r = [Vector(p) for p in state.extra_3d_batches[-1][0]]
        if use_click:
            key("LEFTMOUSE", arm_xy)
        else:
            key("RET", arm_xy)
        yield
        assert not state.modal_active
        assert_preview_in_mesh(prev_r, r_sub, msg=f"Rotate {seq}")
        key("Z", arm_xy, ctrl=True)
        yield
        r_sub = bpy.data.objects["RotSub"]
        scid = h.ensure_sketch_context(r_sub)

    # Nested group copy preview + radial array *0/*3//3 + F9 + Esc
    h.exit_sketch_context(ctx)
    r_root = bpy.data.objects["RotRoot"]
    r_sub = bpy.data.objects["RotSub"]
    for o in list(ctx.selected_objects):
        o.select_set(False)
    r_sub.select_set(True)
    ctx.view_layer.objects.active = r_sub
    orig_mat = r_sub.matrix_world.copy()
    bpy.ops.ed.undo_push(message="RotGrpStart")
    key("R", c_xy)
    yield
    key("Z", c_xy)
    key("LEFT_CTRL", c_xy)
    move(arm_xy)
    type_keys(("FOUR", "FIVE"), arm_xy)
    yield
    assert state.cursor_badge == "+" and state.move_preview is not None
    assert (r_sub.matrix_world.to_translation() - orig_mat.to_translation()).length < 1e-5
    key("ESC", arm_xy)
    yield
    assert not state.modal_active and not state.move_preview and len(r_root.children) == 1

    key("R", c_xy)
    yield
    key("Z", c_xy)
    key("LEFT_CTRL", c_xy)
    move(arm_xy)
    type_keys(("FOUR", "FIVE"), arm_xy)
    yield
    key("LEFTMOUSE", arm_xy)
    yield
    assert state.modal_active and state.typed_buffer == "" and len(r_root.children) == 2
    type_keys(("NUMPAD_ASTERIX", "ZERO", "RET"), arm_xy)
    yield
    assert state.measure_error == "Usa *N o /N" and state.typed_buffer == "*0"
    type_keys(("BACK_SPACE", "THREE", "RET"), arm_xy)
    yield
    assert len(r_root.children) == 4
    type_keys(("NUMPAD_SLASH", "THREE", "NUMPAD_ENTER"), arm_xy)
    yield
    assert len(r_root.children) == 4
    key("RET", arm_xy)
    yield
    assert not state.modal_active
    op_r = ctx.window_manager.operators[-1]
    op_r.properties.array_count = 4
    op_r.properties.array_mode = 'MUL'
    assert bpy.ops.ed.undo_redo("EXEC_DEFAULT", True) == {'FINISHED'}
    yield
    assert len(bpy.data.objects["RotRoot"].children) == 5
    key("Z", arm_xy, ctrl=True)
    yield
    assert len(bpy.data.objects["RotRoot"].children) == 1
    key("Z", arm_xy, ctrl=True, shift=True)
    yield
    assert len(bpy.data.objects["RotRoot"].children) == 5
    print("PASS K8 Viewport Rotate (1:12, 45, -90, 180, 0 err, cyan preview, *0/*3//3, F9, Esc, Undo/Redo)", flush=True)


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
