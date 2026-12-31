"""Ensamblajes, planos de simetría y copias reflejadas."""
import math
import bpy
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from ..hierarchy import (
    KERNEL,
    compute_hierarchy_local_bounds,
    copy_group_tree,
    ensure_sketch_context,
    get_editing_context_object,
    get_effective_world_matrix,
    get_working_axes_matrix,
    is_sketch_group,
    is_sketch_section_plane,
    is_sketch_group_locked,
    refresh_scene_attenuation,
    resolve_selectable_child_group,
    set_object_world_matrix,
    sync_rust_to_blender_mesh,
    save_edit_history,
)
from ..viewport_overlay import (
    OVERLAY_STATE,
    _build_box_corners_world,
    build_dashed_3d_segments,
    loop_to_line_pairs,
    set_overlay_cursor,
)
from .groups import _instantiate_clipboard_group_tree, _snapshot_group_tree_for_clipboard
from .input import NAVIGATION_EVENTS
from .snap import (
    _pick_level_child_group,
    build_face_highlight_batches,
    pick_viewport_face,
    solve_viewport_snap,
)


_FLIP_TOOL_STATE = {
    "target_sig": None,
    "custom_offsets": [0.0, 0.0, 0.0],
    "use_global_axes": False,
    "copy_mode": False,
    "linked": False,
}


def _build_orthonormal_flip_frame(context, target_objs: list, edit_obj, use_global_axes: bool) -> Matrix:
    """Construye la matriz ortonormal 4x4 `(X_rojo, Y_verde, Z_azul, Origin)` para los 3 planos de Flip 3D."""
    if use_global_axes:
        return get_working_axes_matrix(context, edit_obj)

    if edit_obj is not None and not target_objs:
        return get_working_axes_matrix(context, edit_obj)

    if len(target_objs) == 1:
        m = get_effective_world_matrix(target_objs[0])
        m3 = m.to_3x3()
        xw = (m3 @ Vector((1.0, 0.0, 0.0))).normalized()
        if xw.length < 0.5:
            xw = Vector((1.0, 0.0, 0.0))
        yw_raw = m3 @ Vector((0.0, 1.0, 0.0))
        yw = (yw_raw - xw * yw_raw.dot(xw)).normalized()
        if yw.length < 0.5:
            ref = Vector((0.0, 0.0, 1.0)) if abs(xw.z) < 0.9 else Vector((0.0, 1.0, 0.0))
            yw = ref.cross(xw).normalized()
        zw = xw.cross(yw).normalized()
        ow = m.translation.copy()
        return Matrix((
            (xw.x, yw.x, zw.x, ow.x),
            (xw.y, yw.y, zw.y, ow.y),
            (xw.z, yw.z, zw.z, ow.z),
            (0.0, 0.0, 0.0, 1.0),
        ))

    return get_working_axes_matrix(context, edit_obj)


def resolve_flip_assembly(context, use_global_axes: bool = False):
    """Resuelve el objetivo actual para `Flip 3D` moderno:
    Devuelve `(mode, groups, edit_obj, cid, use_whole, frame_mat, bmin_f, bmax_f, sig)`:
    - `mode == "ELEMENTS"`: caras/aristas seleccionadas dentro de `edit_obj` (o todo el grafo si no hay subgrupos).
    - `mode == "GROUPS"`: 1 o múltiples `SketchGroups` cerrados seleccionados en el nivel actual.
    - `mode == "LOCKED"`: algún grupo objetivo está bloqueado.
    - `mode is None`: nada seleccionado todavía (permite clicar un grupo o cara en el viewport para activarlo).
    """
    edit_obj = get_editing_context_object(context)
    view_layer = getattr(context, "view_layer", None)

    if edit_obj is not None:
        cid = int(ensure_sketch_context(edit_obj))
        sel_f, sel_e = KERNEL.selection_counts(cid)
        if sel_f > 0 or sel_e > 0:
            b = KERNEL.selection_bounds(cid)
            if b is not None:
                frame_mat = _build_orthonormal_flip_frame(context, [], edit_obj, use_global_axes)
                inv_f = frame_mat.inverted_safe()
                obj_m = get_effective_world_matrix(edit_obj)
                mn, mx = Vector(b[0]), Vector(b[1])
                pts_f = [
                    inv_f @ (obj_m @ Vector((x, y, z)))
                    for x in (mn.x, mx.x)
                    for y in (mn.y, mx.y)
                    for z in (mn.z, mx.z)
                ]
                bmin_f = Vector((min(p.x for p in pts_f), min(p.y for p in pts_f), min(p.z for p in pts_f)))
                bmax_f = Vector((max(p.x for p in pts_f), max(p.y for p in pts_f), max(p.z for p in pts_f)))
                sig = ("ELEMENTS_SEL", edit_obj.name, int(sel_f), int(sel_e), bool(use_global_axes))
                return ("ELEMENTS", [], edit_obj, cid, False, frame_mat, bmin_f, bmax_f, sig)

        sel_children = []
        if view_layer is not None:
            sel_children = [
                o for o in view_layer.objects
                if o.select_get() and o.visible_get() and is_sketch_group(o) and o.parent == edit_obj
            ]
        if sel_children:
            for ch in sel_children:
                if is_sketch_group_locked(ch):
                    return ("LOCKED", [ch], edit_obj, 0, False, Matrix.Identity(4), Vector(), Vector(), None)
            frame_mat = _build_orthonormal_flip_frame(context, sel_children, edit_obj, use_global_axes)
            inv_f = frame_mat.inverted_safe()
            pts_f = []
            for ch in sel_children:
                bg = compute_hierarchy_local_bounds(ch)
                if bg is None:
                    continue
                mn, mx = bg[0], bg[1]
                ch_m = get_effective_world_matrix(ch)
                for x in (mn.x, mx.x):
                    for y in (mn.y, mx.y):
                        for z in (mn.z, mx.z):
                            pts_f.append(inv_f @ (ch_m @ Vector((x, y, z))))
            if pts_f:
                bmin_f = Vector((min(p.x for p in pts_f), min(p.y for p in pts_f), min(p.z for p in pts_f)))
                bmax_f = Vector((max(p.x for p in pts_f), max(p.y for p in pts_f), max(p.z for p in pts_f)))
                sig = ("GROUPS", tuple(sorted(o.name for o in sel_children)), bool(use_global_axes))
                return ("GROUPS", sel_children, edit_obj, 0, True, frame_mat, bmin_f, bmax_f, sig)

        has_child_groups = any(is_sketch_group(ch) and ch.visible_get() for ch in edit_obj.children)
        bg_all = KERNEL.graph_bounds(cid)
        if bg_all is not None and not has_child_groups:
            frame_mat = _build_orthonormal_flip_frame(context, [], edit_obj, use_global_axes)
            inv_f = frame_mat.inverted_safe()
            obj_m = get_effective_world_matrix(edit_obj)
            mn, mx = Vector(bg_all[0]), Vector(bg_all[1])
            pts_f = [
                inv_f @ (obj_m @ Vector((x, y, z)))
                for x in (mn.x, mx.x)
                for y in (mn.y, mx.y)
                for z in (mn.z, mx.z)
            ]
            bmin_f = Vector((min(p.x for p in pts_f), min(p.y for p in pts_f), min(p.z for p in pts_f)))
            bmax_f = Vector((max(p.x for p in pts_f), max(p.y for p in pts_f), max(p.z for p in pts_f)))
            sig = ("ELEMENTS_ALL", edit_obj.name, bool(use_global_axes))
            return ("ELEMENTS", [], edit_obj, cid, True, frame_mat, bmin_f, bmax_f, sig)

        return (None, [], edit_obj, 0, False, Matrix.Identity(4), Vector(), Vector(), None)

    # Nivel raíz: recolectar todos los SketchGroups raíz seleccionados
    sel_roots = []
    if view_layer is not None:
        for o in view_layer.objects:
            if o.select_get() and o.visible_get() and is_sketch_group(o):
                top = resolve_selectable_child_group(o, None)
                if top is not None and top not in sel_roots:
                    sel_roots.append(top)
    if not sel_roots and is_sketch_group(context.active_object) and context.active_object.select_get():
        top = resolve_selectable_child_group(context.active_object, None)
        if top is not None:
            sel_roots = [top]

    if sel_roots:
        for grp in sel_roots:
            if is_sketch_group_locked(grp):
                return ("LOCKED", [grp], None, 0, False, Matrix.Identity(4), Vector(), Vector(), None)
        frame_mat = _build_orthonormal_flip_frame(context, sel_roots, None, use_global_axes)
        inv_f = frame_mat.inverted_safe()
        pts_f = []
        for grp in sel_roots:
            bg = compute_hierarchy_local_bounds(grp)
            if bg is None:
                continue
            mn, mx = bg[0], bg[1]
            gm = get_effective_world_matrix(grp)
            for x in (mn.x, mx.x):
                for y in (mn.y, mx.y):
                    for z in (mn.z, mx.z):
                        pts_f.append(inv_f @ (gm @ Vector((x, y, z))))
        if pts_f:
            bmin_f = Vector((min(p.x for p in pts_f), min(p.y for p in pts_f), min(p.z for p in pts_f)))
            bmax_f = Vector((max(p.x for p in pts_f), max(p.y for p in pts_f), max(p.z for p in pts_f)))
            sig = ("ROOT_GROUPS", tuple(sorted(o.name for o in sel_roots)), bool(use_global_axes))
            return ("GROUPS", sel_roots, None, 0, True, frame_mat, bmin_f, bmax_f, sig)

    return (None, [], None, 0, False, Matrix.Identity(4), Vector(), Vector(), None)


def _sync_flip_state_signature(sig):
    if _FLIP_TOOL_STATE["target_sig"] != sig:
        _FLIP_TOOL_STATE["target_sig"] = sig
        _FLIP_TOOL_STATE["custom_offsets"] = [0.0, 0.0, 0.0]


def _compute_flip_half_extents(bmin_f: Vector, bmax_f: Vector) -> Vector:
    ext = bmax_f - bmin_f
    pad = max(ext.length * 0.24, 0.36)
    return Vector((
        max(ext.x * 0.65, pad),
        max(ext.y * 0.65, pad),
        max(ext.z * 0.65, pad),
    ))


def _flip_plane_quad_in_frame(axis_idx: int, c0: Vector, half_ext: Vector, offsets: list[float]) -> list[Vector]:
    hx, hy, hz = half_ext.x, half_ext.y, half_ext.z
    if axis_idx == 0:
        x = c0.x + float(offsets[0])
        return [
            Vector((x, c0.y - hy, c0.z - hz)),
            Vector((x, c0.y + hy, c0.z - hz)),
            Vector((x, c0.y + hy, c0.z + hz)),
            Vector((x, c0.y - hy, c0.z + hz)),
        ]
    if axis_idx == 1:
        y = c0.y + float(offsets[1])
        return [
            Vector((c0.x - hx, y, c0.z - hz)),
            Vector((c0.x + hx, y, c0.z - hz)),
            Vector((c0.x + hx, y, c0.z + hz)),
            Vector((c0.x - hx, y, c0.z + hz)),
        ]
    z = c0.z + float(offsets[2])
    return [
        Vector((c0.x - hx, c0.y - hy, z)),
        Vector((c0.x + hx, c0.y - hy, z)),
        Vector((c0.x + hx, c0.y + hy, z)),
        Vector((c0.x - hx, c0.y + hy, z)),
    ]


def _pick_flip_plane_in_frame(context, mx: float, my: float, frame_mat: Matrix, c0: Vector, half_ext: Vector, offsets: list[float]) -> int:
    if context.region is None or context.region_data is None:
        return -1
    orig_w = view3d_utils.region_2d_to_origin_3d(context.region, context.region_data, (mx, my))
    dir_w = view3d_utils.region_2d_to_vector_3d(context.region, context.region_data, (mx, my)).normalized()
    inv_f = frame_mat.inverted_safe()
    orig_f = inv_f @ orig_w
    dir_f = ((inv_f @ (orig_w + dir_w)) - orig_f).normalized()

    hx, hy, hz = half_ext.x, half_ext.y, half_ext.z
    best_t = float('inf')
    best_ax = -1
    for ax in (0, 1, 2):
        denom = dir_f[ax]
        if abs(denom) <= 1e-6:
            continue
        p_coord = c0[ax] + float(offsets[ax])
        t = (p_coord - orig_f[ax]) / denom
        if t <= 1e-4 or t >= best_t:
            continue
        hit = orig_f + dir_f * t
        if ax == 0 and abs(hit.y - c0.y) <= hy and abs(hit.z - c0.z) <= hz:
            best_t = t
            best_ax = 0
        elif ax == 1 and abs(hit.x - c0.x) <= hx and abs(hit.z - c0.z) <= hz:
            best_t = t
            best_ax = 1
        elif ax == 2 and abs(hit.x - c0.x) <= hx and abs(hit.y - c0.y) <= hy:
            best_t = t
            best_ax = 2
    return best_ax


def _build_3d_double_arrow_lines(center_w: Vector, normal_w: Vector, span: float) -> list[Vector]:
    """Construye una flecha doble 3D (`<--->`) perpendicular al plano de simetría para visualizar la dirección del Mirror."""
    n = normal_w.normalized()
    ref = Vector((0.0, 0.0, 1.0)) if abs(n.z) < 0.9 else Vector((1.0, 0.0, 0.0))
    perp = ref.cross(n).normalized()
    tip_a = center_w + n * span
    tip_b = center_w - n * span
    head = span * 0.28
    wing = span * 0.16
    return [
        tip_b, tip_a,
        tip_a, tip_a - n * head + perp * wing,
        tip_a, tip_a - n * head - perp * wing,
        tip_b, tip_b + n * head + perp * wing,
        tip_b, tip_b + n * head - perp * wing,
    ]


def _render_flip_planes_batches(
    mode: str,
    groups: list,
    edit_obj,
    cid: int,
    use_whole: bool,
    frame_mat: Matrix,
    bmin_f: Vector,
    bmax_f: Vector,
    offsets: list[float],
    hovered_axis: int,
    copy_mode: bool,
):
    """Construye `(tris_batches, line_batches)` de los 3 planos de color R/G/B + rejilla + flechas + vista previa reflejada."""
    plane_rgbs = (
        (0.96, 0.22, 0.22),  # Rojo (X)
        (0.20, 0.88, 0.25),  # Verde (Y)
        (0.25, 0.58, 1.00),  # Azul (Z)
    )
    c0 = (bmin_f + bmax_f) * 0.5
    half_ext = _compute_flip_half_extents(bmin_f, bmax_f)
    tris_batches = []
    line_batches = []

    # Caja envolvente sutil de referencia alrededor del objetivo
    box_corners_f = [
        Vector((bmin_f.x, bmin_f.y, bmin_f.z)),
        Vector((bmax_f.x, bmin_f.y, bmin_f.z)),
        Vector((bmax_f.x, bmax_f.y, bmin_f.z)),
        Vector((bmin_f.x, bmax_f.y, bmin_f.z)),
        Vector((bmin_f.x, bmin_f.y, bmax_f.z)),
        Vector((bmax_f.x, bmin_f.y, bmax_f.z)),
        Vector((bmax_f.x, bmax_f.y, bmax_f.z)),
        Vector((bmin_f.x, bmax_f.y, bmax_f.z)),
    ]
    bw = [frame_mat @ p for p in box_corners_f]
    box_edges = [
        bw[0], bw[1], bw[1], bw[2], bw[2], bw[3], bw[3], bw[0],
        bw[4], bw[5], bw[5], bw[6], bw[6], bw[7], bw[7], bw[4],
        bw[0], bw[4], bw[1], bw[5], bw[2], bw[6], bw[3], bw[7],
    ]
    line_batches.append((box_edges, (0.82, 0.88, 0.96, 0.35), 1.2))

    f3 = frame_mat.to_3x3()
    axis_dirs_w = [
        (f3 @ Vector((1.0, 0.0, 0.0))).normalized(),
        (f3 @ Vector((0.0, 1.0, 0.0))).normalized(),
        (f3 @ Vector((0.0, 0.0, 1.0))).normalized(),
    ]

    for ax in (0, 1, 2):
        q_f = _flip_plane_quad_in_frame(ax, c0, half_ext, offsets)
        q_w = [frame_mat @ p for p in q_f]
        rgb = plane_rgbs[ax]
        is_hi = ax == hovered_axis
        fill_alpha = 0.36 if is_hi else 0.16
        border_alpha = 1.0 if is_hi else 0.78
        border_w = 3.3 if is_hi else 1.85

        tris_batches.append(([q_w[0], q_w[1], q_w[2], q_w[0], q_w[2], q_w[3]], (*rgb, fill_alpha)))
        line_batches.append((loop_to_line_pairs(q_w, closed=True), (*rgb, border_alpha), border_w))

        m01 = (q_w[0] + q_w[1]) * 0.5
        m23 = (q_w[2] + q_w[3]) * 0.5
        m12 = (q_w[1] + q_w[2]) * 0.5
        m30 = (q_w[3] + q_w[0]) * 0.5
        p_center_w = (q_w[0] + q_w[2]) * 0.5

        # Cruz interna en cada plano + flecha doble de dirección normal de simetría
        cross_alpha = 0.90 if is_hi else 0.38
        line_batches.append((build_dashed_3d_segments(m01, m23), (*rgb, cross_alpha), 1.6 if is_hi else 1.1))
        line_batches.append((build_dashed_3d_segments(m12, m30), (*rgb, cross_alpha), 1.6 if is_hi else 1.1))

        arrow_span = max(half_ext[ax] * (0.52 if is_hi else 0.30), 0.18)
        arrow_lines = _build_3d_double_arrow_lines(p_center_w, axis_dirs_w[ax], arrow_span)
        line_batches.append((arrow_lines, (*rgb, 1.0 if is_hi else 0.70), 2.8 if is_hi else 1.6))

    # Vista previa de alambre reflejado sobre el plano bajo el cursor
    if hovered_axis in (0, 1, 2):
        ax = hovered_axis
        piv_f = c0.copy()
        piv_f[ax] += float(offsets[ax])
        pw = frame_mat @ piv_f
        nw = axis_dirs_w[ax]
        p_col = (0.18, 0.94, 1.0, 0.96) if copy_mode else (1.0, 0.86, 0.22, 0.95)

        if mode == "ELEMENTS" and edit_obj is not None:
            obj_m = get_effective_world_matrix(edit_obj)
            inv_m = obj_m.inverted_safe()
            piv_loc = inv_m @ pw
            n_loc = (inv_m.to_3x3() @ nw).normalized()
            prev_loc = KERNEL.preview_mirror(
                int(cid),
                [float(piv_loc.x), float(piv_loc.y), float(piv_loc.z)],
                [float(n_loc.x), float(n_loc.y), float(n_loc.z)],
                bool(use_whole),
            )
            if len(prev_loc) >= 2:
                line_batches.append(([obj_m @ Vector(p) for p in prev_loc], p_col, 2.4))
        elif mode == "GROUPS" and groups:
            h3 = Matrix.Identity(3) - Matrix((
                (2.0 * nw.x * nw.x, 2.0 * nw.x * nw.y, 2.0 * nw.x * nw.z),
                (2.0 * nw.y * nw.x, 2.0 * nw.y * nw.y, 2.0 * nw.y * nw.z),
                (2.0 * nw.z * nw.x, 2.0 * nw.z * nw.y, 2.0 * nw.z * nw.z),
            ))
            refl_w = Matrix.Translation(pw) @ h3.to_4x4() @ Matrix.Translation(-pw)
            for grp in groups[:12]:
                gcid = ensure_sketch_context(grp)
                gm = refl_w @ get_effective_world_matrix(grp)
                wires = KERNEL.export_cad_wires(int(gcid))
                if len(wires) >= 2:
                    line_batches.append(([gm @ Vector(p) for p in wires], p_col, 2.2))

    return tris_batches, line_batches


def build_flip_planes_hover_overlay(context, mx: float, my: float):
    """Dibuja en vivo los 3 Planos R/G/B de `Flip 3D` en cuanto la herramienta está activa en la barra `T`."""
    use_glob = bool(_FLIP_TOOL_STATE.get("use_global_axes", False))
    cp_mode = bool(_FLIP_TOOL_STATE.get("copy_mode", False))
    badge = "L" if _FLIP_TOOL_STATE["linked"] else "+" if cp_mode else ("G" if use_glob else "")
    set_overlay_cursor(context, mx, my, tool_key="FLIP", badge=badge)

    OVERLAY_STATE.hover_visible = False
    OVERLAY_STATE.start_pt = None
    OVERLAY_STATE.current_pt = None

    mode, groups, edit_obj, cid, use_whole, frame_mat, bmin_f, bmax_f, sig = resolve_flip_assembly(
        context, use_global_axes=use_glob
    )
    if mode not in ("ELEMENTS", "GROUPS"):
        OVERLAY_STATE.extra_3d_tris = []
        # Resaltar el grupo o cara bajo el ratón para indicar que 1 clic lo seleccionará y mostrará sus 3 planos
        hit_grp, _ = _pick_level_child_group(context, mx, my, edit_obj)
        if hit_grp is not None:
            corners = _build_box_corners_world(hit_grp, pad_ratio=0.015, min_pad=0.015)
            box_l = [
                corners[0], corners[1], corners[1], corners[2], corners[2], corners[3], corners[3], corners[0],
                corners[4], corners[5], corners[5], corners[6], corners[6], corners[7], corners[7], corners[4],
                corners[0], corners[4], corners[1], corners[5], corners[2], corners[6], corners[3], corners[7],
            ]
            OVERLAY_STATE.extra_3d_batches = [(box_l, (0.28, 0.78, 1.0, 0.90), 2.2)]
            return
        if edit_obj is not None:
            picked, _, _ = pick_viewport_face(context, mx, my)
            if picked is not None:
                OVERLAY_STATE.extra_3d_batches = build_face_highlight_batches(picked)
                return
        OVERLAY_STATE.extra_3d_batches = []
        return

    _sync_flip_state_signature(sig)
    offsets = _FLIP_TOOL_STATE["custom_offsets"]
    c0 = (bmin_f + bmax_f) * 0.5
    half_ext = _compute_flip_half_extents(bmin_f, bmax_f)
    hovered_ax = _pick_flip_plane_in_frame(context, mx, my, frame_mat, c0, half_ext, offsets)
    tris_b, line_b = _render_flip_planes_batches(
        mode, groups, edit_obj, cid, use_whole, frame_mat, bmin_f, bmax_f, offsets, hovered_ax, cp_mode or _FLIP_TOOL_STATE["linked"]
    )
    OVERLAY_STATE.extra_3d_tris = tris_b
    OVERLAY_STATE.extra_3d_batches = line_b


def _apply_world_plane_reflection_to_group(context, grp, pw: Vector, nw: Vector, is_copy: bool, linked=False):
    """Refleja un `SketchGroup` sobre el plano mundial `(pw, nw)`. En grupos hoja sin instancias compartidas,
    refleja los vértices en `f64` manteniendo determinante positivo `(+1, +1, +1)` en la matriz del objeto.
    """
    orig_m = get_effective_world_matrix(grp).copy()
    h3 = Matrix.Identity(3) - Matrix((
        (2.0 * nw.x * nw.x, 2.0 * nw.x * nw.y, 2.0 * nw.x * nw.z),
        (2.0 * nw.y * nw.x, 2.0 * nw.y * nw.y, 2.0 * nw.y * nw.z),
        (2.0 * nw.z * nw.x, 2.0 * nw.z * nw.y, 2.0 * nw.z * nw.z),
    ))
    refl_w = Matrix.Translation(pw) @ h3.to_4x4() @ Matrix.Translation(-pw)

    if linked:
        # Keep the original local basis. The parent inverse can represent the
        # shear induced by a world-space mirror below a nonuniform parent.
        result = copy_group_tree(context, grp, refl_w @ orig_m, linked=True)
        if grp.parent is not None:
            parent = get_effective_world_matrix(grp.parent)
            result.matrix_parent_inverse = parent.inverted_safe() @ refl_w @ parent @ grp.matrix_parent_inverse
            result.matrix_basis = grp.matrix_basis.copy()
        return result

    target_grp = grp
    if is_copy:
        snap = _snapshot_group_tree_for_clipboard(grp)
        target_grp = _instantiate_clipboard_group_tree(context, snap, grp.parent)

    has_children = any(not is_sketch_section_plane(ch) for ch in target_grp.children)
    m3 = orig_m.to_3x3()
    sx = (m3 @ Vector((1.0, 0.0, 0.0))).length
    sy = (m3 @ Vector((0.0, 1.0, 0.0))).length
    sz = (m3 @ Vector((0.0, 0.0, 1.0))).length
    is_uniform = max(abs(sx - sy), abs(sy - sz), abs(sx - sz)) <= max(sx, 1e-4) * 1e-3

    if not has_children and is_uniform and target_grp.data is not None and target_grp.data.users <= 1:
        tcid = ensure_sketch_context(target_grp)
        n_loc = (orig_m.inverted_safe().to_3x3() @ nw).normalized()
        KERNEL.apply_mirror(int(tcid), [0.0, 0.0, 0.0], [float(n_loc.x), float(n_loc.y), float(n_loc.z)], False, True)
        sync_rust_to_blender_mesh(target_grp, tcid)
        new_m = orig_m.copy()
        new_m.translation = refl_w @ orig_m.translation
        set_object_world_matrix(target_grp, new_m)
    else:
        set_object_world_matrix(target_grp, refl_w @ orig_m)

    return target_grp


class SKETCH_OT_flip_modifier(bpy.types.Operator):
    """Alterna los modificadores de Flip antes de hacer clic."""
    bl_idname = "sketch_mode.flip_modifier"
    bl_label = "Modificador Flip"

    @classmethod
    def poll(cls, context):
        from ..viewport_overlay import get_active_sketch_tool_id
        return (get_active_sketch_tool_id(context) == "sketch_mode.flip_tool"
                and not OVERLAY_STATE.modal_active)

    def invoke(self, context, event):
        if event.type in {'LEFT_CTRL', 'RIGHT_CTRL'}:
            _FLIP_TOOL_STATE["copy_mode"] = not _FLIP_TOOL_STATE["copy_mode"]
            _FLIP_TOOL_STATE["linked"] = False
        elif event.type in {'LEFT_ALT', 'RIGHT_ALT'}:
            _FLIP_TOOL_STATE["linked"] = not _FLIP_TOOL_STATE["linked"]
            _FLIP_TOOL_STATE["copy_mode"] = False
        else:
            _FLIP_TOOL_STATE["use_global_axes"] = not _FLIP_TOOL_STATE["use_global_axes"]
            _FLIP_TOOL_STATE["custom_offsets"] = [0.0, 0.0, 0.0]
        build_flip_planes_hover_overlay(context, event.mouse_region_x, event.mouse_region_y)
        context.area.tag_redraw()
        return {'FINISHED'}


class SKETCH_OT_flip_planes(bpy.types.Operator):
    """Herramienta Visual Flip 3D estilo SketchUp moderno (Barra T / Shift+M): Planos Rojo/Verde/Azul en vivo, Clic voltea, Arrastrar y soltar refleja con imán, Ctrl Copia (+), Alt Instancia, L Ejes Locales/Globales"""

    bl_idname = "sketch_mode.flip_planes"
    bl_label = "Planos de Simetría Flip 3D"
    bl_options = {'REGISTER', 'UNDO'}

    axis: bpy.props.EnumProperty(
        name="Plano",
        items=[
            ('X', "Plano Rojo (Normal X)", "Simetría a lo largo del eje X"),
            ('Y', "Plano Verde (Normal Y)", "Simetría a lo largo del eje Y"),
            ('Z', "Plano Azul (Normal Z)", "Simetría a lo largo del eje Z"),
        ],
        default='X',
    )
    copy_mode: bpy.props.BoolProperty(
        name="Copia Simétrica (+)",
        description="Duplicar una copia reflejada conservando el original (tecla Ctrl)",
        default=False,
    )
    linked: bpy.props.BoolProperty(name="Instancia vinculada (Alt)", default=False, options={'SKIP_SAVE'})
    use_global_axes: bpy.props.BoolProperty(
        name="Ejes Globales / Trabajo (L)",
        description="Alinear los 3 planos de color a los Ejes Globales / Sketch Axes en vez de los locales del Grupo",
        default=False,
    )
    plane_offset: bpy.props.FloatProperty(
        name="Desfase del Plano (m)",
        description="Desplazamiento del plano de simetría respecto al centro del objetivo",
        default=0.0,
    )

    def _apply_flip_commit_world(self, context, mode: str, groups: list, edit_obj, cid: int, use_whole: bool, pw: Vector, nw: Vector, is_copy: bool) -> bool:
        nw_u = nw.normalized()
        if nw_u.length < 0.5:
            return False

        if mode == "ELEMENTS" and edit_obj is not None:
            if self.linked:
                self.report({'WARNING'}, "Para crear una instancia selecciona un grupo cerrado")
                return False
            inv_m = get_effective_world_matrix(edit_obj).inverted_safe()
            piv_loc = inv_m @ pw
            n_loc = (inv_m.to_3x3() @ nw_u).normalized()
            KERNEL.apply_mirror(
                int(cid),
                [float(piv_loc.x), float(piv_loc.y), float(piv_loc.z)],
                [float(n_loc.x), float(n_loc.y), float(n_loc.z)],
                bool(is_copy),
                bool(use_whole),
            )
            sync_rust_to_blender_mesh(edit_obj, cid)
            if context.area is not None:
                context.area.tag_redraw()
            return True

        if mode == "GROUPS" and groups:
            result_groups = []
            for grp in groups:
                res_g = _apply_world_plane_reflection_to_group(context, grp, pw, nw_u, bool(is_copy), self.linked)
                result_groups.append(res_g)
            if (is_copy or self.linked) and result_groups:
                for s in list(context.selected_objects):
                    s.select_set(False)
                for rg in result_groups:
                    rg.select_set(True)
                context.view_layer.objects.active = result_groups[0]
                refresh_scene_attenuation(context)
            if context.view_layer is not None:
                context.view_layer.update()
            save_edit_history(context)
            return True

        return False

    def execute(self, context):
        mode, groups, edit_obj, cid, use_whole, frame_mat, bmin_f, bmax_f, _sig = resolve_flip_assembly(
            context, use_global_axes=bool(self.use_global_axes)
        )
        if mode == "LOCKED":
            self.report({'WARNING'}, "El Grupo seleccionado está bloqueado")
            return {'CANCELLED'}
        if mode not in ("ELEMENTS", "GROUPS"):
            self.report({'INFO'}, "Selecciona geometría o un Grupo Sketch para usar Flip 3D")
            return {'CANCELLED'}

        ax_idx = {'X': 0, 'Y': 1, 'Z': 2}.get(self.axis, 0)
        c0 = (bmin_f + bmax_f) * 0.5
        piv_f = c0.copy()
        piv_f[ax_idx] += float(self.plane_offset)
        pw = frame_mat @ piv_f
        ax_v = Vector((1.0 if ax_idx == 0 else 0.0, 1.0 if ax_idx == 1 else 0.0, 1.0 if ax_idx == 2 else 0.0))
        nw = (frame_mat.to_3x3() @ ax_v).normalized()
        ok = self._apply_flip_commit_world(context, mode, groups, edit_obj, cid, use_whole, pw, nw, bool(self.copy_mode))
        _FLIP_TOOL_STATE["custom_offsets"] = [0.0, 0.0, 0.0]
        return {'FINISHED'} if ok else {'CANCELLED'}

    def _try_pick_target_on_empty_click(self, context, mx: float, my: float) -> bool:
        """Cuando no había nada seleccionado y el usuario clica con la herramienta Flip activa, selecciona el Grupo o Superficie bajo el cursor."""
        edit_obj = get_editing_context_object(context)
        hit_grp, _ = _pick_level_child_group(context, mx, my, edit_obj)
        if hit_grp is not None:
            for s in list(context.selected_objects):
                s.select_set(False)
            hit_grp.select_set(True)
            context.view_layer.objects.active = hit_grp
            return True
        if edit_obj is not None:
            picked, _, cid = pick_viewport_face(context, mx, my)
            if picked is not None:
                KERNEL.select_at_click(int(cid), "FACE", int(picked.face_id), 1, False)
                save_edit_history(context)
                return True
        return False

    def _refresh_flip_overlay(self, context, mx: float, my: float):
        f3 = self.frame_mat.to_3x3()
        c0 = (self.bmin_f + self.bmax_f) * 0.5

        if self.dragging_plane and self.active_drag_axis in (0, 1, 2):
            ax = self.active_drag_axis
            ax_local_v = Vector((1.0 if ax == 0 else 0.0, 1.0 if ax == 1 else 0.0, 1.0 if ax == 2 else 0.0))
            ax_world = (f3 @ ax_local_v).normalized()
            anchor_w = self.frame_mat @ c0
            snap = solve_viewport_snap(
                context, mx, my, start_pt=anchor_w, locked_axis=4, custom_axis_dir=ax_world
            )
            if snap is not None and snap.valid:
                pt_f = self.frame_mat.inverted_safe() @ Vector(snap.world_pos)
                self.offsets[ax] = float(pt_f[ax] - c0[ax])
                _FLIP_TOOL_STATE["custom_offsets"][ax] = self.offsets[ax]
                OVERLAY_STATE.hover_visible = True
                OVERLAY_STATE.current_pt = Vector(snap.world_pos)
                OVERLAY_STATE.snap_kind = snap.snap_kind
            self.hovered_axis = ax
        else:
            OVERLAY_STATE.hover_visible = False
            self.hovered_axis = _pick_flip_plane_in_frame(
                context, mx, my, self.frame_mat, c0, self.half_ext, self.offsets
            )

        badge = "L" if self.linked else "+" if self.copy_mode else ("G" if self.use_global_axes else "")
        set_overlay_cursor(context, mx, my, tool_key="FLIP", badge=badge)

        tris_b, line_b = _render_flip_planes_batches(
            self.flip_mode,
            self.target_groups,
            self.edit_obj,
            self.cid,
            self.use_whole,
            self.frame_mat,
            self.bmin_f,
            self.bmax_f,
            self.offsets,
            self.hovered_axis,
            bool(self.copy_mode or self.linked),
        )
        OVERLAY_STATE.extra_3d_tris = tris_b
        OVERLAY_STATE.extra_3d_batches = line_b
        OVERLAY_STATE.typed_prompt = "Flip 3D"
        OVERLAY_STATE.typed_buffer = "Instancia vinculada" if self.linked else "Copia (+)" if self.copy_mode else ("Ejes Globales" if self.use_global_axes else "Voltear")

        if context.area is not None:
            ax_lbl = {0: "Rojo (X)", 1: "Verde (Y)", 2: "Azul (Z)"}.get(self.hovered_axis, "Apunta a un plano R/G/B")
            cp_lbl = " [INSTANCIA]" if self.linked else " [COPIA +]" if self.copy_mode else ""
            fr_lbl = " [Ejes Globales]" if self.use_global_axes else " [Ejes Locales]"
            context.area.header_text_set(
                f"Flip 3D{cp_lbl}{fr_lbl} | Plano: {ax_lbl} | "
                f"[Clic Plano]: Voltear | [Arrastrar y soltar]: Reflejar con Imán | [Ctrl]: Copia (+) | [Alt]: Instancia | [L]: Local/Global | [X/Y/Z]: Directo"
            )

    def _reload_assembly(self, context) -> bool:
        mode, groups, edit_obj, cid, use_whole, frame_mat, bmin_f, bmax_f, sig = resolve_flip_assembly(
            context, use_global_axes=bool(self.use_global_axes)
        )
        if mode == "LOCKED":
            self.report({'WARNING'}, "El Grupo seleccionado está bloqueado")
            return False
        if mode not in ("ELEMENTS", "GROUPS"):
            return False
        _sync_flip_state_signature(sig)
        self.flip_mode = mode
        self.target_groups = list(groups)
        self.edit_obj = edit_obj
        self.cid = int(cid)
        self.use_whole = bool(use_whole)
        self.frame_mat = frame_mat.copy()
        self.bmin_f = bmin_f.copy()
        self.bmax_f = bmax_f.copy()
        self.half_ext = _compute_flip_half_extents(bmin_f, bmax_f)
        self.offsets = list(_FLIP_TOOL_STATE["custom_offsets"])
        return True

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)

        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        from ..viewport_overlay import get_active_sketch_tool_id
        self.from_flip_tool = get_active_sketch_tool_id(context) == "sketch_mode.flip_tool"
        self.use_global_axes = bool(_FLIP_TOOL_STATE["use_global_axes"])
        self.linked = bool(event.alt or (self.from_flip_tool and not event.ctrl and _FLIP_TOOL_STATE["linked"]))
        self.copy_mode = not self.linked and bool(event.ctrl or (self.from_flip_tool and _FLIP_TOOL_STATE["copy_mode"]))
        _FLIP_TOOL_STATE["linked"] = self.linked
        _FLIP_TOOL_STATE["copy_mode"] = self.copy_mode

        if not self._reload_assembly(context):
            if event.type == 'LEFTMOUSE' and self._try_pick_target_on_empty_click(context, mx, my):
                if self.from_flip_tool:
                    save_edit_history(context)
                    build_flip_planes_hover_overlay(context, mx, my)
                    context.area.tag_redraw()
                    return {'FINISHED'}
                if not self._reload_assembly(context):
                    return {'CANCELLED'}
            else:
                self.report({'INFO'}, "Haz clic en un Grupo o cara (o selecciónalos) para mostrar sus 3 Planos de Simetría")
                return {'CANCELLED'}

        self.last_mouse = (mx, my)
        self.press_xy = (mx, my)
        self.dragging_plane = False
        self.active_drag_axis = -1
        self.lmb_down = False
        self.hovered_axis = _pick_flip_plane_in_frame(
            context, mx, my, self.frame_mat, (self.bmin_f + self.bmax_f) * 0.5, self.half_ext, self.offsets
        )

        # Si se invocó con clic izquierdo desde la herramienta `Flip 3D` de la barra T:
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if self.hovered_axis in (0, 1, 2):
                self.lmb_down = True
                self.active_drag_axis = self.hovered_axis
            else:
                # Clic fuera de los planos: seleccionar otro Grupo/cara bajo el cursor o deseleccionar
                if self._try_pick_target_on_empty_click(context, mx, my):
                    _FLIP_TOOL_STATE["custom_offsets"] = [0.0, 0.0, 0.0]
                    save_edit_history(context)
                    build_flip_planes_hover_overlay(context, mx, my)
                    context.area.tag_redraw()
                    return {'FINISHED'}
                return {'CANCELLED'}

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        self._refresh_flip_overlay(context, *self.last_mouse)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _commit_axis_idx(self, context, ax: int) -> bool:
        self.axis = ('X', 'Y', 'Z')[ax]
        self.plane_offset = float(self.offsets[ax])
        c0 = (self.bmin_f + self.bmax_f) * 0.5
        piv_f = c0.copy()
        piv_f[ax] += self.plane_offset
        pw = self.frame_mat @ piv_f
        ax_v = Vector((1.0 if ax == 0 else 0.0, 1.0 if ax == 1 else 0.0, 1.0 if ax == 2 else 0.0))
        nw = (self.frame_mat.to_3x3() @ ax_v).normalized()
        ok = self._apply_flip_commit_world(
            context,
            self.flip_mode,
            self.target_groups,
            self.edit_obj,
            self.cid,
            self.use_whole,
            pw,
            nw,
            bool(self.copy_mode),
        )
        if ok:
            _FLIP_TOOL_STATE["custom_offsets"] = [0.0, 0.0, 0.0]
            _FLIP_TOOL_STATE["copy_mode"] = False
        return ok

    def modal(self, context, event):
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS or (event.alt and event.type == 'Z'):
            return {'PASS_THROUGH'}

        if event.value == 'PRESS' and event.type in {'LEFT_CTRL', 'RIGHT_CTRL'}:
            self.linked = _FLIP_TOOL_STATE["linked"] = False
            self.copy_mode = not self.copy_mode
            _FLIP_TOOL_STATE["copy_mode"] = self.copy_mode
            self._refresh_flip_overlay(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'LEFT_ALT', 'RIGHT_ALT'}:
            self.copy_mode = _FLIP_TOOL_STATE["copy_mode"] = False
            self.linked = _FLIP_TOOL_STATE["linked"] = not self.linked
            self._refresh_flip_overlay(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'L':
            self.use_global_axes = not self.use_global_axes
            _FLIP_TOOL_STATE["use_global_axes"] = self.use_global_axes
            _FLIP_TOOL_STATE["custom_offsets"] = [0.0, 0.0, 0.0]
            if self._reload_assembly(context):
                self._refresh_flip_overlay(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'X', 'Y', 'Z'} and not event.alt:
            ax = {'X': 0, 'Y': 1, 'Z': 2}[event.type]
            ok = self._commit_axis_idx(context, ax)
            self._cleanup(context)
            return {'FINISHED'} if ok else {'CANCELLED'}

        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            if self.lmb_down and not self.dragging_plane:
                if math.hypot(self.last_mouse[0] - self.press_xy[0], self.last_mouse[1] - self.press_xy[1]) >= 7.0:
                    self.dragging_plane = True
            self._refresh_flip_overlay(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self.hovered_axis = _pick_flip_plane_in_frame(
                context, *self.last_mouse, self.frame_mat, (self.bmin_f + self.bmax_f) * 0.5, self.half_ext, self.offsets
            )
            if self.hovered_axis in (0, 1, 2):
                self.lmb_down = True
                self.dragging_plane = False
                self.active_drag_axis = self.hovered_axis
                self.press_xy = self.last_mouse
                return {'RUNNING_MODAL'}
            self._cleanup(context)
            return {'CANCELLED'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            if self.lmb_down:
                if self.dragging_plane:
                    self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
                    self._refresh_flip_overlay(context, *self.last_mouse)
                ax = self.active_drag_axis
                self.lmb_down = False
                self.dragging_plane = False
                self.active_drag_axis = -1
                if ax in (0, 1, 2):
                    ok = self._commit_axis_idx(context, ax)
                    self._cleanup(context)
                    if self.from_flip_tool:
                        build_flip_planes_hover_overlay(context, *self.last_mouse)
                    return {'FINISHED'} if ok else {'CANCELLED'}
            return {'RUNNING_MODAL'}

        if event.type in {'RIGHTMOUSE', 'ESC', 'SPACE', 'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            _FLIP_TOOL_STATE["custom_offsets"] = [0.0, 0.0, 0.0]
            _FLIP_TOOL_STATE["copy_mode"] = False
            self._cleanup(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        _FLIP_TOOL_STATE["custom_offsets"] = [0.0, 0.0, 0.0]
        _FLIP_TOOL_STATE["copy_mode"] = False
        self._cleanup(context)

    def _cleanup(self, context):
        _FLIP_TOOL_STATE["linked"] = _FLIP_TOOL_STATE["copy_mode"] = False
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()
