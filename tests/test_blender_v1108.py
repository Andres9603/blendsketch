"""K8. Precision, unified validation, preview/apply parity, F9 and Undo for transforms."""
import math
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import hierarchy as h, viewport_overlay as hud
from blender_addon.edit_history import capture_source
from blender_addon.transform_history import capture_transform
from blender_addon.operators.extrude import _multi_push_pull_local_params
from blender_addon.operators.input import (
    parse_vcb_angle_or_slope_rad,
    parse_vcb_length_meters,
    signed_vcb_angle_rad,
    signed_vcb_length,
)
from blender_addon.operators.offset import _offset_plane_scale
from blender_addon.operators.transform import _array_char, is_array_input, parse_rotate_char

ctx = bpy.context
k = h.KERNEL
ops = bpy.ops.sketch_mode
ok, cancel = {'FINISHED'}, {'CANCELLED'}


def new_group(name, parent=None, loop=None):
    cid = k.create_context()
    if loop is not None:
        k.add_polyline(cid, loop, True)
    return h.create_sketch_group_object(ctx, name, cid, parent_obj=parent)


def select_only(*objs):
    for o in list(ctx.selected_objects):
        o.select_set(False)
    for o in objs:
        o.select_set(True)
        ctx.view_layer.objects.active = o


def world_verts(obj):
    return [obj.matrix_world @ v.co for v in obj.data.vertices]


def mesh_verts(cid):
    raw = k.export_mesh(cid)[0]
    return [Vector(raw[i:i + 3]) for i in range(0, len(raw), 3)]


def assert_points_present(pts, target_verts, tol=1e-4, msg=""):
    tv = [Vector(v) for v in target_verts]
    for p in pts:
        pv = Vector(p)
        assert any((pv - v).length <= tol for v in tv), (msg, pv, tv[:12])


def check_parsers_and_helpers():
    assert abs(parse_vcb_length_meters("50cm") - 0.5) < 1e-12
    assert abs(parse_vcb_length_meters("-50cm") + 0.5) < 1e-12
    assert abs(parse_vcb_length_meters('1/2"') - 0.0127) < 1e-12
    assert abs(parse_vcb_length_meters("5' 6\"") - (5 * 0.3048 + 6 * 0.0254)) < 1e-12
    for bad in ("--5", "+-5", '"', "'", "50c", "-", ".", "", "1e999", "2/0"):
        assert parse_vcb_length_meters(bad) is None, bad

    assert signed_vcb_length("") == (None, "")
    assert signed_vcb_length("50cm") == (0.5, "")
    assert signed_vcb_length("-50cm") == (-0.5, "")
    assert signed_vcb_length("0") == (None, "Distancia distinta de cero")
    assert signed_vcb_length("-0") == (None, "Distancia distinta de cero")
    for bad in ("50c", "--5", '"', "9" * 80):
        assert signed_vcb_length(bad) == (None, "Revisa la distancia"), bad

    assert abs(parse_vcb_angle_or_slope_rad("45") - math.pi / 4) < 1e-12
    assert abs(parse_vcb_angle_or_slope_rad("-90") + math.pi / 2) < 1e-12
    assert abs(parse_vcb_angle_or_slope_rad("180") - math.pi) < 1e-12
    assert abs(parse_vcb_angle_or_slope_rad("1:12") - math.atan2(1.0, 12.0)) < 1e-12
    assert abs(parse_vcb_angle_or_slope_rad("25%") - math.atan(0.25)) < 1e-12
    assert abs(parse_vcb_angle_or_slope_rad("45°") - math.pi / 4) < 1e-12
    for bad in ("1:", "1:0", "1:2-3", "%", "", "1e309", "abc"):
        assert parse_vcb_angle_or_slope_rad(bad) is None, bad

    assert signed_vcb_angle_rad("") == (None, "")
    assert signed_vcb_angle_rad("0°") == (None, "Ángulo distinto de cero")
    assert signed_vcb_angle_rad("1:") == (None, "Revisa el ángulo")
    assert signed_vcb_angle_rad("1e10") == (None, "Revisa el ángulo")

    for arr in ("*5", "5*", "x5", "5x", "/5", "*", "/"):
        assert is_array_input(arr), arr
    for non_arr in ("50cm", "-50cm", '1/2"', '3-1/2"', "", "1.5"):
        assert not is_array_input(non_arr), non_arr

    ev = lambda t, u="", sh=False, ct=False, al=False, os=False: NS(
        value='PRESS', type=t, unicode=u, shift=sh, ctrl=ct, alt=al, oskey=os
    )
    assert parse_rotate_char(ev("PERIOD", ":", True), "1") == ":"
    assert parse_rotate_char(ev("FIVE", "%", True), "25") == "%"
    assert parse_rotate_char(ev("PLUS", "*", True), "3") == "*"
    assert parse_rotate_char(ev("SEVEN", "/", True), "") == "/"
    assert parse_rotate_char(ev("ZERO", "°", True), "45") == "°"
    assert parse_rotate_char(ev("COMMA", ","), "1") == "."
    assert parse_rotate_char(ev("MINUS", "-"), "") == "-"
    assert parse_rotate_char(ev("MINUS", "-"), "4") is None
    assert parse_rotate_char(ev("EIGHT", "", True), "") == "*"
    assert parse_rotate_char(ev("EIGHT", "(", True), "") is None
    assert parse_rotate_char(ev("FIVE", "5"), "*", post_array=True) == "5"
    assert parse_rotate_char(ev("PERIOD", ":"), "*", post_array=True) is None
    assert parse_rotate_char(ev("FIVE", "5", ct=True), "") is None
    assert _array_char(ev("X", "x", ct=True)) is None
    assert _array_char(ev("X", "x", al=True)) is None

    state = hud.OverlayState()
    state.modal_active = True
    state.track_measurement(NS(region=NS(type='WINDOW', as_pointer=lambda: 1)), NS(mouse_region_x=50, mouse_region_y=50))
    for title in ("Distancia", "Ángulo", "Serie"):
        state.measurement = (title, "")
        for raw in ("5x", "5*", "*5", "/4"):
            state.typed_buffer = raw
            assert hud._measure_content(state, 'LIVE') == ("Serie", raw, True)
    state.measurement = ("Distancia", "")
    state.typed_buffer = "50cm"
    assert hud._measure_content(state, 'LIVE') == ("Distancia", "50cm", True)

    s_obj = new_group("ScaleProbe")
    assert abs(_offset_plane_scale(s_obj, (0, 0, 1)) - 1.0) < 1e-9
    s_obj.scale = (2.0, 2.0, 2.0)
    assert abs(_offset_plane_scale(s_obj, (0, 0, 1)) - 2.0) < 1e-9
    s_obj.scale = (2.0, 4.0, 1.0)
    assert abs(_offset_plane_scale(s_obj, (0, 0, 1)) - math.sqrt(10.0)) < 1e-9
    assert abs(_offset_plane_scale(s_obj, (1, 0, 0)) - math.sqrt(8.5)) < 1e-9

    mat = Matrix.Translation((1, 2, 3)) @ Matrix.Rotation(0.4, 4, 'Z') @ Matrix.Diagonal((2.0, 2.0, 3.0, 1.0))
    for d in (0.5, -0.5):
        ls, vloc = _multi_push_pull_local_params(mat, 'VECTOR', Vector((0, 0, 1)), d)
        assert abs(ls - d / 3.0) < 1e-6 and abs(vloc[2] - 1.0) < 1e-6, (ls, vloc, d)
        ls_n, vloc_n = _multi_push_pull_local_params(mat, 'NORMALS', Vector((1, 0, 0)), d)
        assert abs(ls_n - d / 2.0) < 1e-6 and vloc_n is None, (ls_n, vloc_n, d)
    print("PASS K8 parsers, suffix series, plane scale and local params")


def check_kernel_preview_apply_parity():
    cid = k.create_context()
    k.add_polyline(cid, [(0, 0, 0), (4, 0, 0), (4, 4, 0), (0, 4, 0)], True)
    k.add_polyline(cid, [(1.5, 1.5, 0), (2.5, 1.5, 0), (2.5, 2.5, 0), (1.5, 2.5, 0)], True)
    hole_id = k.pick_face(cid, [2.0, 2.0, 3.0], [0, 0, -1], addon.modal_tools._mat4_to_cols_array(Matrix.Identity(4))).face_id
    k.restore_selection_snapshot(cid, [hole_id], [], [])
    k.delete_selected(cid)
    outer_id = k.pick_face(cid, [0.5, 0.5, 3.0], [0, 0, -1], addon.modal_tools._mat4_to_cols_array(Matrix.Identity(4))).face_id
    before = bytes(k.serialize_context(cid))
    assert k.preview_offset_loops(cid, outer_id, -3.0) == []
    try:
        k.apply_offset(cid, outer_id, -3.0)
        raise AssertionError("Debió rechazar offset imposible")
    except ValueError:
        pass
    assert bytes(k.serialize_context(cid)) == before

    for dist in (-0.2, 0.2):
        cid_t = k.deserialize_context(before)
        loops = k.preview_offset_loops(cid_t, outer_id, dist)
        assert loops
        k.apply_offset(cid_t, outer_id, dist)
        verts = mesh_verts(cid_t)
        for lp in loops:
            assert_points_present(lp, verts, tol=1e-5, msg=f"offset {dist}")
        assert k.pick_face(cid_t, [2.0, 2.0, 3.0], [0, 0, -1], addon.modal_tools._mat4_to_cols_array(Matrix.Identity(4))) is None

    cube = k.create_context()
    k.add_polyline(cube, [(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0)], True)
    k.push_pull(cube, 1, 2.0, False)
    ident = addon.modal_tools._mat4_to_cols_array(Matrix.Identity(4))
    top = k.pick_face(cube, [1, 1, 5], [0, 0, -1], ident).face_id
    front = k.pick_face(cube, [1, -5, 1], [0, 1, 0], ident).face_id
    cube_bytes = bytes(k.serialize_context(cube))
    cases = [
        ("NORMALS", True, None),
        ("NORMALS", False, None),
        ("INDIVIDUAL", False, None),
        ("VECTOR", False, [1.0, 0.0, 0.0]),
    ]
    for mode, even, vec in cases:
        for dist in (0.5, -0.5):
            c_case = k.deserialize_context(cube_bytes)
            k.restore_selection_snapshot(c_case, [top, front], [], [])
            top_lines, _, _ = k.preview_multi_push_pull(c_case, mode, dist, top, 1.0, vec, even, True)
            assert top_lines
            cnt = k.apply_multi_push_pull(c_case, mode, dist, top, 1.0, vec, even, False, True)
            assert cnt == 2
            verts = mesh_verts(c_case)
            assert_points_present(top_lines, verts, tol=1e-5, msg=f"{mode} even={even} dist={dist}")
    print("PASS K8 kernel preview/apply parity for Offset with hole and Multi-Push/Pull")


def check_headless_operators():
    root = new_group("K8Root", loop=[(0, 0, 0), (2, 0, 0), (2, 1, 0), (0, 1, 0)])
    h.enter_sketch_context(ctx, root)
    child = new_group("K8Child", parent=root, loop=[(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)])
    native_kid = bpy.data.objects["Cube"].copy()
    native_kid.data = bpy.data.objects["Cube"].data.copy()
    ctx.collection.objects.link(native_kid)
    native_kid.parent = child
    ctx.view_layer.update()

    # Sibling native mesh must be rejected by Move group selection.
    sibling = bpy.data.objects["Cube"].copy()
    sibling.data = bpy.data.objects["Cube"].data.copy()
    ctx.collection.objects.link(sibling)
    select_only(child, sibling)
    try:
        h.selected_move_groups(ctx)
        raise AssertionError("No debió aceptar hermano nativo")
    except ValueError:
        pass
    bpy.data.objects.remove(sibling, do_unlink=True)

    # Move + arrays + F9 + native child preservation.
    select_only(child)
    tok_move = capture_transform(child, False, base=[0, 0, 0], pick=None)
    bpy.ops.ed.undo_push(message="MoveBase")
    assert ops.move_array(operation_source=tok_move, displacement=(0.5, 0, 0)) == ok
    assert abs(bpy.data.objects["K8Child"].matrix_world.translation.x - 0.5) < 1e-5
    bpy.ops.ed.undo_push(message="Move05")
    assert bpy.ops.ed.undo() == ok
    assert ops.move_array(operation_source=tok_move, displacement=(-0.5, 0, 0), copy_mode=True, array_count=5, array_mode='MUL') == ok
    assert len(bpy.data.objects["K8Root"].children) == 6
    assert all(len(c.children) == 1 for c in bpy.data.objects["K8Root"].children)
    bpy.ops.ed.undo_push(message="MoveArr")
    assert bpy.ops.ed.undo() == ok
    assert ops.move_array(operation_source=tok_move, displacement=(2.5, 0, 0), copy_mode=True, linked=True, array_count=5, array_mode='DIV') == ok
    orig_data = bpy.data.objects["K8Child"].data
    assert sum(c.data == orig_data for c in bpy.data.objects["K8Root"].children) == 6
    bpy.ops.ed.undo_push(message="MoveDiv")
    assert bpy.ops.ed.undo() == ok

    # Rotate 45, -90, 180, 1:12 and radial array on transformed nested group.
    root = bpy.data.objects["K8Root"]
    root.rotation_euler.z = 0.3
    root.location = (3, -2, 1)
    ctx.view_layer.update()
    child = bpy.data.objects["K8Child"]
    tok_rot = capture_transform(child, False)
    bpy.ops.ed.undo_push(message="RotBase")
    for ang in (math.pi / 4, -math.pi / 2, math.pi, math.atan2(1.0, 12.0)):
        assert ops.rotate_array(operation_source=tok_rot, angle=ang, rotation_axis=(0, 0, 1), pivot=(3, -2, 1)) == ok
        bpy.ops.ed.undo_push(message="RotStep")
        assert bpy.ops.ed.undo() == ok
    assert ops.rotate_array(operation_source=tok_rot, angle=math.pi / 2, rotation_axis=(0, 0, 1), pivot=(3, -2, 1),
                            copy_mode=True, array_count=3, array_mode='MUL') == ok
    assert len(bpy.data.objects["K8Root"].children) == 4
    bpy.ops.ed.undo_push(message="RotMul")
    assert bpy.ops.ed.undo() == ok
    h.exit_all_sketch_contexts(ctx)

    # Offset scaled 2x + linked + impossible distance + hole + open chain.
    off_obj = new_group("K8Off", loop=[(0, 0, 0), (4, 0, 0), (4, 4, 0), (0, 4, 0)])
    off_obj.scale = (2.0, 2.0, 2.0)
    off_linked = h.make_component_instance(ctx, off_obj)
    off_linked.name = "K8OffLinked"
    h.enter_sketch_context(ctx, off_obj)
    off_cid = h.ensure_sketch_context(off_obj)
    ctx.view_layer.update()
    tok_off = capture_source(off_obj, off_cid, selection_mode=False, face=1, cursor=None, normal_local=[0, 0, 1])
    before_off = bytes(k.serialize_context(off_cid))
    bpy.ops.ed.undo_push(message="OffBase")
    assert ops.offset_face(distance=-10.0, operation_source=tok_off) == cancel
    assert bytes(k.serialize_context(off_cid)) == before_off
    assert ops.offset_face(distance=-0.4, operation_source=tok_off) == ok
    assert off_obj.data == bpy.data.objects["K8OffLinked"].data
    # 0.4 m world on 2x scaled 4x4 m (8x8 m world) -> 0.2 m local -> vertices at 0.2, 3.8.
    wv = world_verts(off_obj)
    assert any(abs(v.x - 0.4) < 1e-4 and abs(v.y - 0.4) < 1e-4 for v in wv), wv
    bpy.ops.ed.undo_push(message="Off04")
    assert bpy.ops.ed.undo() == ok
    off_obj = bpy.data.objects["K8Off"]
    off_cid = h.ensure_sketch_context(off_obj)
    k.select_all(off_cid, True)
    # Remove one edge to make an open 3-edge chain.
    _, edges = k.get_selection_snapshot(off_cid)
    k.restore_selection_snapshot(off_cid, [], edges[:3], [])
    tok_chain = capture_source(off_obj, off_cid, selection_mode=True, face=0, cursor=[2.0, 2.0, 0.0], normal_local=[0, 0, 1])
    assert ops.offset_face(distance=0.4, operation_source=tok_chain) == ok
    assert not off_obj.data.validate()
    h.exit_all_sketch_contexts(ctx)

    # Multi-Push/Pull on scaled/rotated box with linked instance.
    pp_obj = new_group("K8PP", loop=[(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0)])
    pp_obj.rotation_euler.z = 0.35
    pp_obj.scale = (1.5, 1.5, 2.0)
    pp_cid = h.ensure_sketch_context(pp_obj)
    k.push_pull(pp_cid, 1, 2.0, False)
    h.sync_rust_to_blender_mesh(pp_obj, pp_cid)
    pp_link = h.make_component_instance(ctx, pp_obj)
    pp_link.name = "K8PPLink"
    h.enter_sketch_context(ctx, pp_obj)
    ctx.view_layer.update()
    mat_cols = addon.modal_tools._mat4_to_cols_array(pp_obj.matrix_world)
    top_w = pp_obj.matrix_world @ Vector((1, 1, 2))
    top_n = (pp_obj.matrix_world.to_3x3() @ Vector((0, 0, 1))).normalized()
    pf = k.pick_face(pp_cid, list(top_w + top_n * 2), list(-top_n), mat_cols)
    k.restore_selection_snapshot(pp_cid, [pf.face_id], [], [])
    tok_pp = capture_source(pp_obj, pp_cid, seed=pf.face_id, sign=1.0, smooth=True, direction=list(top_n))
    bpy.ops.ed.undo_push(message="PPBase")
    assert ops.multi_push_pull(mode='VECTOR', distance=0.5, operation_source=tok_pp) == ok
    assert pp_obj.data == bpy.data.objects["K8PPLink"].data
    top_z_world = max(v.z for v in world_verts(pp_obj))
    assert abs(top_z_world - 4.5) < 1e-4, top_z_world
    bpy.ops.ed.undo_push(message="PP05")
    assert bpy.ops.ed.undo() == ok
    pp_obj = bpy.data.objects["K8PP"]
    assert ops.multi_push_pull(mode='VECTOR', distance=-0.5, operation_source=tok_pp) == ok
    top_z_world = max(v.z for v in world_verts(pp_obj))
    assert abs(top_z_world - 4.0) < 1e-4 and min(v.z for v in world_verts(pp_obj)) < 1e-4, top_z_world
    h.exit_all_sketch_contexts(ctx)
    print("PASS K8 headless Move, Rotate, Offset, Multi-Push/Pull, F9, Undo/Redo, linked and native checks")


addon.register()
try:
    check_parsers_and_helpers()
    check_kernel_preview_apply_parity()
    check_headless_operators()
finally:
    addon.unregister()
print("V1.10.8 PASSED")
