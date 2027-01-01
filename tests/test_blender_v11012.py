"""K12: Scale precision by dimension, sheared hierarchies, Sketch Axes, F9 and linked instances."""
import math
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import hierarchy as h, viewport_overlay as overlay
from blender_addon.operators import scale as sc
from blender_addon.operators.input import parse_scale_or_length_vcb
from blender_addon.transform_history import capture_transform

ctx, ops, k = bpy.context, bpy.ops.sketch_mode, h.KERNEL
OK, CANCEL = {'FINISHED'}, {'CANCELLED'}


def clear_scene():
    h.exit_all_sketch_contexts(ctx)
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)


def all_world_verts(obj, cid=None):
    cid = h.ensure_sketch_context(obj) if cid is None else cid
    mw = h.get_effective_world_matrix(obj)
    pts = k.export_control_vertices(cid)[0] + k.export_control_vertices(cid)[1]
    return [mw @ Vector(p) for p in pts]


def span_u(pts, u):
    u = u.normalized()
    vals = [p.dot(u) for p in pts]
    return max(vals) - min(vals)


def make_k10_hierarchy(with_linked=False, with_oblique=False):
    clear_scene()
    parent = h.create_sketch_group_object(ctx, "Outer", k.create_context())
    cid = k.create_context()
    k.add_polyline(cid, [(0, 0, 0), (2, 0, 0), (2, 1, 0), (0, 1, 0)], True)
    k.push_pull(cid, 1, 1.5)
    child = h.create_sketch_group_object(ctx, "Inner", cid, parent_obj=parent)
    parent.rotation_euler = (0.4, 0.1, 0.8)
    parent.scale = (2.0, 0.5, 3.0)
    child.rotation_euler = (0.0, 0.5, 0.25)
    child.scale = (1.7, 0.65, 1.0)
    child["sketch_axes_custom"] = True
    child["sketch_axes_x_local"] = (1.0, 1.0, 0.0)
    child["sketch_axes_y_local"] = (-1.0, 1.0, 0.0)
    child["sketch_axes_origin_local"] = (2.0, 3.0, 1.0)
    linked = None
    if with_linked:
        linked = h.make_component_instance(ctx, child)
        linked.name = "InnerLinked"
    oblique = None
    if with_oblique:
        cid2 = k.create_context()
        k.add_polyline(cid2, [(0, 0, 0), (2, 0.2, 0.3), (0.6, 1.4, 1.2)], True)
        oblique = h.create_sketch_group_object(ctx, "Tri", cid2, parent_obj=parent)
        oblique.rotation_euler = (0.0, 0.5, 0.25)
        oblique.scale = (1.7, 0.65, 1.0)
    ctx.view_layer.update()
    return parent, child, cid, linked, oblique


def make_scale_op_harness(obj, cid, element_mode, axis_mode, *, custom_dir=None, frame=None):
    mat = h.get_effective_world_matrix(obj)
    if element_mode:
        cent = k.selection_centroid(cid)
        piv = mat @ Vector(cent if cent is not None else (0, 0, 0))
        if frame is not None:
            lengths = sc.measure_scale_target_spans(obj, cid, True, mat, frame)
        else:
            b = k.selection_bounds(cid)
            sp = Vector(b[1]) - Vector(b[0])
            lengths = [(mat.to_3x3().col[i] * sp[i]).length for i in range(3)]
    else:
        bl = h.compute_hierarchy_local_bounds(obj)
        piv = mat @ ((bl[0] + bl[1]) * 0.5)
        dirs = frame if frame is not None else (Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1)))
        lengths = sc.measure_scale_target_spans(obj, cid, False, mat, dirs)
    op = sc.SKETCH_OT_scale_selection
    dummy = NS(
        target_obj=obj,
        ctx_id=cid,
        element_mode=element_mode,
        auto_selected_temp=False,
        element_modified=False,
        group_mesh_modified=False,
        orig_matrix=mat.copy(),
        orig_blob=bytes(k.serialize_context(cid)),
        orig_rev=k.context_revision(cid),
        orig_sel_faces=k.get_selection_snapshot(cid)[0],
        orig_sel_edges=k.get_selection_snapshot(cid)[1],
        orig_sel_verts=k.get_selected_vertices(cid),
        pivot_world=piv,
        pivot=piv,
        direction=custom_dir if custom_dir is not None else Vector((1, 0, 0)),
        axis_mode=axis_mode,
        custom_dir_world=custom_dir,
        scale_frame_world=frame,
        span_lengths=lengths,
        pivot_px=Vector((0, 0)),
        init_dist_px=100.0,
        initial_radial=Vector((100.,0.)),
        reference_end=None,
        typed_buffer="",
        factor=1.0,
        current_factor=1.0,
        ref_span_world=1.0,
        _custom_span_cache=None,
        report=lambda level, msg: setattr(dummy, "last_report", (set(level), msg)),
        last_report=None,
    )
    dummy._build_scale_vectors = lambda f: op._build_scale_vectors(dummy, f)
    dummy._resolve_reference_span = lambda: op._resolve_reference_span(dummy)
    dummy._closed_group_scale_mode = lambda f: op._closed_group_scale_mode(dummy, f)
    dummy._apply_group_matrix_scale = lambda c, f: op._apply_group_matrix_scale(dummy, c, f)
    dummy._commit_scale = lambda c, f: op._commit_scale(dummy, c, f)
    dummy._restore_original_state = lambda c: op._restore_original_state(dummy, c)
    return dummy


def check_box_vs_vertices():
    parent, child, cid, _, tri = make_k10_hierarchy(with_oblique=True)
    m_tri = h.get_effective_world_matrix(tri)
    cid_tri = h.ensure_sketch_context(tri)
    k.select_all(cid_tri, True)
    wpts_tri = all_world_verts(tri, cid_tri)
    u_e1 = (m_tri @ Vector((2, 0.2, 0.3)) - m_tri @ Vector((0, 0, 0))).normalized()
    u_e2 = (m_tri @ Vector((0.6, 1.4, 1.2)) - m_tri @ Vector((0, 0, 0))).normalized()
    u_n = u_e1.cross(u_e2).normalized()
    spans_tri = sc.measure_scale_target_spans(tri, cid_tri, True, m_tri, [u_e1, u_e2, u_n, Vector((1, 0, 0))])
    # Comparar contra AABB inflado
    b_tri = k.selection_bounds(cid_tri)
    sp_tri = Vector(b_tri[1]) - Vector(b_tri[0])
    sv_tri = [m_tri.to_3x3().col[i] * sp_tri[i] for i in range(3)]
    for i, u in enumerate((u_e1, u_e2, u_n, Vector((1, 0, 0)))):
        assert abs(spans_tri[i] - span_u(wpts_tri, u)) < 1e-5, (i, spans_tri[i], span_u(wpts_tri, u))
        box_proj = sum(abs(v.dot(u)) for v in sv_tri)
        assert box_proj > spans_tri[i] + 0.5, (i, box_proj, spans_tri[i])
    assert spans_tri[2] < 1e-6

    # Círculo girado 45°: diámetro real 2.0 vs AABB 2.8284
    cid_c = k.create_context()
    pts_c = [[math.cos(2 * math.pi * i / 24), math.sin(2 * math.pi * i / 24), 0.0] for i in range(24)]
    k.add_polyline(cid_c, pts_c, True)
    circ = h.create_sketch_group_object(ctx, "Circle45", cid_c)
    circ.rotation_euler = (0.0, 0.0, math.pi / 4.0)
    ctx.view_layer.update()
    sp_c = sc.measure_scale_target_spans(circ, cid_c, False, h.get_effective_world_matrix(circ), [Vector((1, 0, 0))])
    assert abs(sp_c[0] - 2.0) < 1e-4, sp_c

    # Padre cerrado con hijo círculo girado 45°: compute_hierarchy_local_bounds no infla AABB
    holder = h.create_sketch_group_object(ctx, "Holder", k.create_context())
    circ.parent = holder
    ctx.view_layer.update()
    hb = h.compute_hierarchy_local_bounds(holder)
    assert abs((hb[1].x - hb[0].x) - 2.0) < 1e-4, hb

    # Padre Outer con hijos girados (Inner + Tri)
    all_outer_pts = all_world_verts(child, cid) + wpts_tri
    op_spans = sc.measure_scale_target_spans(
        parent,
        h.ensure_sketch_context(parent),
        False,
        h.get_effective_world_matrix(parent),
        [Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))],
    )
    for i, u in enumerate((Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1)))):
        assert abs(op_spans[i] - span_u(all_outer_pts, u)) < 1e-5
    print("PASS K12 box vs vertices measured (oblique, circle 45, closed parent hierarchy)")


def check_element_scaling_and_labels():
    _, child, cid, linked, tri = make_k10_hierarchy(with_linked=True, with_oblique=True)
    h.enter_sketch_context(ctx, child)
    k.select_all(cid, True)
    _ow, xw, yw, zw, is_custom = h.get_working_axes_world(ctx, child)
    assert is_custom
    frame = (xw, yw, zw)
    orig_blob = bytes(k.serialize_context(cid))
    orig_rev = k.context_revision(cid)
    orig_pts = all_world_verts(child, cid)
    ox, oy, oz = span_u(orig_pts, xw), span_u(orig_pts, yw), span_u(orig_pts, zw)
    m_diag = (h.get_effective_world_matrix(child) @ Vector((2, 1, 0)) - h.get_effective_world_matrix(child) @ Vector((0, 0, 0))).normalized()
    od = span_u(orig_pts, m_diag)

    # Preview == commit para X (1.5m), XY (2m), UNIFORME (3m), CUSTOM (1.8m), -1 y 0
    cases = [
        ("X", "150cm", None, "Medida X", (1.5, oy, oz)),
        ("XY", "2m", None, "Mayor XY (X)", (2.0, oy * (2.0 / ox), oz)),
        ("UNIFORME", "3m", None, "Mayor (X)", (3.0, oy * (3.0 / ox), oz * (3.0 / ox))),
        ("CUSTOM", "1.8m", m_diag, "Medida eje", None),
        ("X", "-1", None, "Escala", (ox, oy, oz)),
        ("UNIFORME", "0", None, "Escala", (ox, oy, 0.0)),
        ("X", "0", None, "Escala", (0.0, oy, oz)),
        ("CUSTOM", "0", m_diag, "Escala", None),
        ("UNIFORME", "2", None, "Escala", (ox * 2.0, oy * 2.0, oz * 2.0)),
    ]
    area = next(a for a in ctx.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with ctx.temp_override(area=area, region=region):
        for axis_mode, buf, cdir, expect_label, expect_xyz in cases:
            k.restore_context(cid, orig_blob, orig_rev)
            k.select_all(cid, True)
            h.sync_rust_to_blender_mesh(child, cid)
            d = make_scale_op_harness(child, cid, True, axis_mode, custom_dir=cdir, frame=frame)
            d.typed_buffer = buf
            overlay.OVERLAY_STATE.clear()
            sc.SKETCH_OT_scale_selection._refresh_scale(d, ctx, 200.0, 200.0)
            assert overlay.OVERLAY_STATE.measurement[0] == expect_label, (axis_mode, buf, overlay.OVERLAY_STATE.measurement)
            assert not overlay.OVERLAY_STATE.measure_error, (axis_mode, buf, overlay.OVERLAY_STATE.measure_error)
            factor = parse_scale_or_length_vcb(buf, d.ref_span_world)
            s_xyz, c_loc = d._build_scale_vectors(factor)
            lin = sc.scale_local_linear_cols(d.orig_matrix, s_xyz, cdir if axis_mode == "CUSTOM" else None, frame)
            piv_loc = d.orig_matrix.inverted_safe() @ d.pivot_world
            prev_pts = [d.orig_matrix @ Vector(p) for p in k.preview_scale_selection(cid, list(piv_loc), s_xyz, c_loc, False, linear_local=lin)]
            assert d._commit_scale(ctx, factor)
            new_pts = all_world_verts(child, cid)
            assert not child.data.validate()
            for pp in prev_pts:
                assert any((pp - nv).length < 1e-4 for nv in new_pts), (axis_mode, buf, pp)
            if expect_xyz is not None:
                got = (span_u(new_pts, xw), span_u(new_pts, yw), span_u(new_pts, zw))
                assert all(abs(a - b) < 1e-4 for a, b in zip(got, expect_xyz)), (axis_mode, buf, got, expect_xyz)
            elif buf == "1.8m":
                assert abs(span_u(new_pts, m_diag) - 1.8) < 1e-4
            elif buf == "0":
                assert span_u(new_pts, m_diag) < 1e-5
            # Instancia vinculada sincronizada
            assert linked.data == child.data
            # Cancelación restaura bytes exactos
            d._restore_original_state(ctx)
            assert bytes(k.serialize_context(cid)) == orig_blob

        # Triángulo oblicuo: error explícito "Sin extensión en este eje" en su normal
        h.enter_sketch_context(ctx, tri)
        cid_tri = h.ensure_sketch_context(tri)
        k.select_all(cid_tri, True)
        mt = h.get_effective_world_matrix(tri)
        un = (mt @ Vector((2, 0.2, 0.3)) - mt @ Vector((0, 0, 0))).cross(mt @ Vector((0.6, 1.4, 1.2)) - mt @ Vector((0, 0, 0))).normalized()
        dt = make_scale_op_harness(tri, cid_tri, True, "CUSTOM", custom_dir=un, frame=None)
        dt.typed_buffer = "1m"
        overlay.OVERLAY_STATE.clear()
        sc.SKETCH_OT_scale_selection._refresh_scale(dt, ctx, 200.0, 200.0)
        assert overlay.OVERLAY_STATE.measure_error == "Sin extensión en este eje", overlay.OVERLAY_STATE.measure_error
    print("PASS K12 element scaling (CUSTOM, Sketch Axes, 0, -1, oblique zero span, preview==apply, labels)")


def check_closed_groups_partial_and_f9():
    parent, child, cid, linked, _ = make_k10_hierarchy(with_linked=True)
    # 1. Edición dentro de instancia vinculada + dos reajustes F9 + Undo/Redo + Esc
    h.enter_sketch_context(ctx, child)
    k.select_all(cid, True)
    _ow, xw, yw, zw, _ = h.get_working_axes_world(ctx, child)
    frame = (xw, yw, zw)
    orig_blob = bytes(k.serialize_context(cid))
    orig_pts = all_world_verts(child, cid)
    ox, oy, oz = span_u(orig_pts, xw), span_u(orig_pts, yw), span_u(orig_pts, zw)
    piv = h.get_effective_world_matrix(child) @ Vector(k.selection_centroid(cid))
    h.save_edit_history(ctx)
    token = capture_transform(child, True, scale_frame=[list(v) for v in frame])
    bpy.ops.ed.undo_push(message="K12Base")
    assert ops.scale_selection(operation_source=token, factor=0.6, axis_mode='X', pivot=piv) == OK
    assert abs(span_u(all_world_verts(child, cid), xw) - ox * 0.6) < 1e-4
    assert abs(span_u(all_world_verts(linked, h.ensure_sketch_context(linked)), xw) - ox * 0.6) < 1e-4
    bpy.ops.ed.undo_push(message="F9_1")
    assert bpy.ops.ed.undo() == OK
    # Segundo reajuste F9 desde el mismo token original
    assert ops.scale_selection(operation_source=token, factor=1.25, axis_mode='X', pivot=piv) == OK
    child = bpy.data.objects["Inner"]
    linked = bpy.data.objects["InnerLinked"]
    cid = h.ensure_sketch_context(child)
    p_after = all_world_verts(child, cid)
    assert abs(span_u(p_after, xw) - ox * 1.25) < 1e-4
    assert abs(span_u(p_after, yw) - oy) < 1e-4
    assert abs(span_u(p_after, zw) - oz) < 1e-4
    assert linked.data == child.data
    bpy.ops.ed.undo_push(message="F9_2")
    assert bpy.ops.ed.undo() == OK
    child = bpy.data.objects["Inner"]
    cid = h.ensure_sketch_context(child)
    assert bytes(k.serialize_context(cid)) == orig_blob
    assert bpy.ops.ed.redo() == OK
    child = bpy.data.objects["Inner"]
    cid = h.ensure_sketch_context(child)
    assert abs(span_u(all_world_verts(child, cid), xw) - ox * 1.25) < 1e-4
    assert bpy.ops.ed.undo() == OK
    parent = bpy.data.objects["Outer"]
    child = bpy.data.objects["Inner"]
    linked = bpy.data.objects["InnerLinked"]
    cid = h.ensure_sketch_context(child)

    # 2. Selección parcial (una cara)
    k.clear_selection(cid)
    k.select_all(cid, True)
    faces, _ = k.get_selection_snapshot(cid)
    k.clear_selection(cid)
    k.select_at_click(cid, "FACE", faces[0], 1, False)
    assert k.selection_counts(cid)[0] == 1
    assert sc.measure_scale_target_spans(child, cid, True, h.get_effective_world_matrix(child), [xw])[0] > 0.0

    # 3. Grupo cerrado bajo padre con Sketch Axes:
    #    - instancia compartida (users == 2): X oblicuo se bloquea con aviso; UNIFORME a 2.5 m escala limpio.
    #    - hoja única (users == 1): X oblicuo hornea en Rust a 2.5000 m exactos + F9x2 + Undo/Redo + Esc.
    h.exit_sketch_context(ctx)
    parent["sketch_axes_custom"] = True
    parent["sketch_axes_x_local"] = (1.0, 1.0, 0.0)
    parent["sketch_axes_y_local"] = (-1.0, 1.0, 0.0)
    ctx.view_layer.update()
    _owp, xwp, ywp, zwp, _ = h.get_working_axes_world(ctx, parent)
    pframe = (xwp, ywp, zwp)
    orig_shared_blob = bytes(k.serialize_context(cid))
    orig_shared_mat = h.get_effective_world_matrix(child).copy()
    dc_shared = make_scale_op_harness(child, cid, False, "X", frame=pframe)
    assert not dc_shared._commit_scale(ctx, 2.5 / dc_shared.span_lengths[0])
    assert dc_shared.last_report is not None and "Hacer único" in dc_shared.last_report[1]
    assert bytes(k.serialize_context(cid)) == orig_shared_blob
    assert max(abs(h.get_effective_world_matrix(child)[r][c] - orig_shared_mat[r][c]) for r in range(4) for c in range(4)) < 1e-6

    orig_linked_span = max(span_u(all_world_verts(linked), a) for a in pframe)
    dc_unif = make_scale_op_harness(child, cid, False, "UNIFORME", frame=pframe)
    ref_u, _, _ = dc_unif._resolve_reference_span()
    assert dc_unif._commit_scale(ctx, 2.5 / ref_u)
    assert abs(max(span_u(all_world_verts(child, cid), a) for a in pframe) - 2.5) < 1e-4
    assert abs(max(span_u(all_world_verts(linked), a) for a in pframe) - orig_linked_span) < 1e-4
    dc_unif._restore_original_state(ctx)

    # Ahora separar instancia (hoja única) y probar bake exacto + preview/restore + F9x2 + Undo/Redo
    h.enter_sketch_context(ctx, parent)
    bpy.data.objects.remove(linked, do_unlink=True)
    ctx.view_layer.update()
    assert child.data.users == 1
    orig_leaf_blob = bytes(k.serialize_context(cid))
    orig_leaf_mat = h.get_effective_world_matrix(child).copy()
    dc_leaf = make_scale_op_harness(child, cid, False, "X", frame=pframe)
    assert dc_leaf._closed_group_scale_mode(2.5 / dc_leaf.span_lengths[0])[0] == 'BAKE'
    assert dc_leaf._commit_scale(ctx, 2.5 / dc_leaf.span_lengths[0]) and dc_leaf.group_mesh_modified
    assert abs(span_u(all_world_verts(child, cid), xwp) - 2.5) < 1e-4
    assert max(abs(h.get_effective_world_matrix(child)[r][c] - orig_leaf_mat[r][c]) for r in range(4) for c in range(4)) < 1e-6
    dc_leaf._restore_original_state(ctx)
    assert bytes(k.serialize_context(cid)) == orig_leaf_blob

    tok_bake = capture_transform(child, False, scale_frame=[list(v) for v in pframe])
    orig_leaf_x = span_u(all_world_verts(child, cid), xwp)
    piv_leaf = h.get_effective_world_matrix(child) @ ((h.compute_hierarchy_local_bounds(child)[0] + h.compute_hierarchy_local_bounds(child)[1]) * 0.5)
    bpy.ops.ed.undo_push(message="BakeBase")
    assert ops.scale_selection(operation_source=tok_bake, factor=2.5 / orig_leaf_x, axis_mode='X', pivot=piv_leaf) == OK
    child = bpy.data.objects["Inner"]
    cid = h.ensure_sketch_context(child)
    assert abs(span_u(all_world_verts(child, cid), xwp) - 2.5) < 1e-4
    bpy.ops.ed.undo_push(message="BakeF9_1")
    assert bpy.ops.ed.undo() == OK
    assert ops.scale_selection(operation_source=tok_bake, factor=1.8 / orig_leaf_x, axis_mode='X', pivot=piv_leaf) == OK
    child = bpy.data.objects["Inner"]
    cid = h.ensure_sketch_context(child)
    assert abs(span_u(all_world_verts(child, cid), xwp) - 1.8) < 1e-4
    bpy.ops.ed.undo_push(message="BakeF9_2")
    assert bpy.ops.ed.undo() == OK
    child = bpy.data.objects["Inner"]
    cid = h.ensure_sketch_context(child)
    assert bytes(k.serialize_context(cid)) == orig_leaf_blob
    assert bpy.ops.ed.redo() == OK
    child = bpy.data.objects["Inner"]
    cid = h.ensure_sketch_context(child)
    assert abs(span_u(all_world_verts(child, cid), xwp) - 1.8) < 1e-4
    assert bpy.ops.ed.undo() == OK
    parent = bpy.data.objects["Outer"]
    child = bpy.data.objects["Inner"]
    cid = h.ensure_sketch_context(child)

    # 4. Grupo cerrado con factor 0 avisa si tiene hijos o es compartido; hoja única sí aplana
    linked_tmp = h.make_component_instance(ctx, child)
    d0_shared = make_scale_op_harness(child, cid, False, "UNIFORME")
    assert not d0_shared._commit_scale(ctx, 0.0)
    assert d0_shared.last_report is not None and "Hacer único" in d0_shared.last_report[1]
    bpy.data.objects.remove(linked_tmp, do_unlink=True)

    # Padre girado Outer con hijo: UNIFORME a 3.0m OK; X no uniforme bloqueado
    h.exit_sketch_context(ctx)
    parent["sketch_axes_custom"] = False
    ctx.view_layer.update()
    dp_block = make_scale_op_harness(parent, h.ensure_sketch_context(parent), False, "X")
    assert not dp_block._commit_scale(ctx, 3.0 / dp_block.span_lengths[0])
    assert dp_block.last_report is not None and "Hacer único" in dp_block.last_report[1]
    dp_unif = make_scale_op_harness(parent, h.ensure_sketch_context(parent), False, "UNIFORME")
    ref_p, _, _ = dp_unif._resolve_reference_span()
    assert dp_unif._commit_scale(ctx, 3.0 / ref_p)
    ctx.view_layer.update()
    p_verts = all_world_verts(child, cid)
    max_p = max(span_u(p_verts, Vector(ax)) for ax in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
    assert abs(max_p - 3.0) < 1e-4, max_p
    dp_unif._restore_original_state(ctx)

    # Hoja única: Scale 0 aplana exacto
    cid_leaf = k.create_context()
    k.add_polyline(cid_leaf, [(0, 0, 0), (2, 0, 0), (2, 1, 0), (0, 1, 0)], True)
    k.push_pull(cid_leaf, 1, 1.5)
    leaf = h.create_sketch_group_object(ctx, "Leaf", cid_leaf)
    ctx.view_layer.update()
    d0_leaf = make_scale_op_harness(leaf, cid_leaf, False, "UNIFORME")
    assert d0_leaf._commit_scale(ctx, 0.0)
    lo, hi = k.context_bounds(cid_leaf)
    assert abs(hi[2] - lo[2]) < 1e-5

    # 5. Círculo girado 45° cerrado (users == 1): hornea limpio a X=1.5000 m, Y=2.0000 m
    cid_c = k.create_context()
    pts_c = [[math.cos(2 * math.pi * i / 24), math.sin(2 * math.pi * i / 24), 0.0] for i in range(24)]
    k.add_polyline(cid_c, pts_c, True)
    circ = h.create_sketch_group_object(ctx, "CircClosed", cid_c)
    circ.rotation_euler = (0.0, 0.0, math.pi / 4.0)
    ctx.view_layer.update()
    dcirc = make_scale_op_harness(circ, cid_c, False, "X")
    assert abs(dcirc.span_lengths[0] - 2.0) < 1e-4
    assert dcirc._closed_group_scale_mode(1.5 / dcirc.span_lengths[0])[0] == 'BAKE'
    assert dcirc._commit_scale(ctx, 1.5 / dcirc.span_lengths[0]) and dcirc.group_mesh_modified
    cverts = all_world_verts(circ, cid_c)
    assert abs(span_u(cverts, Vector((1, 0, 0))) - 1.5) < 1e-4
    assert abs(span_u(cverts, Vector((0, 1, 0))) - 2.0) < 1e-4

    # Padre SIN rotación con hijo círculo girado 45°: X a 3.0 m aplica por matriz (sin cizalla)
    holder = h.create_sketch_group_object(ctx, "UnrotHolder", k.create_context())
    cid_c2 = k.create_context()
    k.add_polyline(cid_c2, pts_c, True)
    circ2 = h.create_sketch_group_object(ctx, "CircChild", cid_c2, parent_obj=holder)
    circ2.rotation_euler = (0.0, 0.0, math.pi / 4.0)
    ctx.view_layer.update()
    dh = make_scale_op_harness(holder, h.ensure_sketch_context(holder), False, "X")
    assert abs(dh.span_lengths[0] - 2.0) < 1e-4
    assert dh._closed_group_scale_mode(3.0 / dh.span_lengths[0])[0] == 'MATRIX'
    assert dh._commit_scale(ctx, 3.0 / dh.span_lengths[0])
    assert abs(span_u(all_world_verts(circ2, cid_c2), Vector((1, 0, 0))) - 3.0) < 1e-4

    # 6. Jaula de escala: etiquetas, cizalla, instancia vinculada, dos F9, Undo/Redo
    _, child2, cid2, linked2, _ = make_k10_hierarchy(with_linked=True)
    h.enter_sketch_context(ctx, child2)
    k.select_all(cid2, True)
    h.save_edit_history(ctx)
    bl = k.selection_bounds(cid2)
    mn, mx = Vector(bl[0]), Vector(bl[1])
    center, half = (mn + mx) * 0.5, (mx - mn) * 0.5
    cage_op = sc.SKETCH_OT_scale_cage
    for gcode, shift_h, expect_lbl in [
        ((1, 0, 0), False, "Lado X"),
        ((1, 1, 0), False, "Diag. XY"),
        ((1, 1, 1), False, "Diag. 3D"),
        ((1, 0, 0), True, "Lado X (unif.)"),
    ]:
        dcage = NS(grip_code=gcode, shift_held=shift_h)
        assert cage_op._cage_dimension_label(dcage) == expect_lbl
    tok_cage = capture_transform(child2, True, center=list(center), half=list(half), grip=[1, 0, 0])
    bpy.ops.ed.undo_push(message="CageBase")
    orig_c_blob = bytes(k.serialize_context(cid2))
    assert ops.scale_cage(operation_source=tok_cage, factor=2.0, center_pivot=True, shift_held=False) == OK
    assert linked2.data == child2.data
    bpy.ops.ed.undo_push(message="CageF9_1")
    assert bpy.ops.ed.undo() == OK
    assert ops.scale_cage(operation_source=tok_cage, factor=-1.0, center_pivot=False, shift_held=False) == OK
    child2 = bpy.data.objects["Inner"]
    assert not child2.data.validate()
    bpy.ops.ed.undo_push(message="CageF9_2")
    assert bpy.ops.ed.undo() == OK
    child2 = bpy.data.objects["Inner"]
    cid2 = h.ensure_sketch_context(child2)
    assert bytes(k.serialize_context(cid2)) == orig_c_blob
    assert bpy.ops.ed.redo() == OK
    assert bpy.ops.ed.undo() == OK
    print("PASS K12 closed groups, Sketch Axes parent, Scale 0 guards, circle 45, cage, F9 and Undo/Redo")


addon.register()
try:
    check_box_vs_vertices()
    check_element_scaling_and_labels()
    check_closed_groups_partial_and_f9()
    print("V1.10.12 PASSED")
finally:
    addon.unregister()
