"""Inferencias, selección bajo el cursor y estado compartido de los imanes."""
import math
import time
import bpy
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from ..hierarchy import (
    KERNEL,
    ensure_sketch_context,
    enter_sketch_context,
    exit_sketch_context,
    get_editing_context_object,
    get_effective_world_matrix,
    get_working_axes_matrix,
    is_sketch_group,
    is_sketch_object,
    iter_sketch_group_subtree,
    peek_sketch_object,
    resolve_selectable_child_group,
)
from ..viewport_overlay import OVERLAY_STATE, loop_to_line_pairs, set_overlay_cursor


def _mat4_to_cols_array(mat: Matrix):
    return [float(mat[r][c]) for c in range(4) for r in range(4)]


def build_snap_mask(scene) -> int:
    snaps = getattr(scene, "sketch_snaps", None)
    if snaps is None:
        return 127
    mask = 0
    if snaps.snap_endpoint:
        mask |= 1 << 0
    if snaps.snap_midpoint:
        mask |= 1 << 1
    if snaps.snap_on_edge:
        mask |= 1 << 2
    if snaps.snap_on_face:
        mask |= 1 << 3
    if snaps.snap_perpendicular:
        mask |= 1 << 4
    if snaps.snap_axis:
        mask |= 1 << 5
    if getattr(snaps, "show_guides", True):
        mask |= 1 << 6
    return mask


# Registro del último clic izquierdo para detectar Doble Clic incluso dentro de herramientas modales
_LAST_LMB_CLICK = {"time": 0.0, "x": -9999.0, "y": -9999.0}


# Memoria de hasta 2 puntos de referencia capturados por Hover (~0.25s) para alineación remota estilo SketchUp
_HOVER_REF_PINS: list[Vector] = []


_HOVER_DWELL_STATE = {"pt": None, "since": 0.0}


_LAST_TOUCHED_EDGE_DIR: Vector | None = None


def compute_direction_lock_from_state(
    last_snap,
    start_pt: Vector | None,
    current_pt: Vector | None,
) -> tuple[int, Vector | None]:
    """Calcula qué dirección bloquear al mantener `Shift` o pulsar `Flecha Abajo (↓)`:
    1) Si está sobre un eje principal X/Y/Z -> bloquea `(1|2|3, None)`.
    2) Si está tocando o extendiendo una arista/guía -> bloquea la dirección exacta de esa arista `(4, edge_dir)` en Magenta.
    3) Si se está moviendo en cualquier diagonal 3D -> bloquea el vector diagonal actual `(4, move_dir)` en Magenta.
    4) Si tocó recientemente una arista de referencia -> bloquea `(4, _LAST_TOUCHED_EDGE_DIR)` en Magenta.
    """
    move_vec = (current_pt - start_pt) if (start_pt is not None and current_pt is not None) else None
    has_move = move_vec is not None and move_vec.length > 1e-5

    if last_snap is not None and last_snap.valid:
        if last_snap.snap_kind in ("AXIS", "FROM_POINT") and last_snap.axis in (1, 2, 3):
            return int(last_snap.axis), None

        if last_snap.has_edge_dir:
            edir = Vector(last_snap.edge_p2) - Vector(last_snap.edge_p1)
            if edir.length > 1e-6:
                edir_u = edir.normalized()
                if last_snap.snap_kind == "PERPENDICULAR" and has_move:
                    return 4, move_vec.normalized()
                if last_snap.snap_kind in ("ON_EDGE", "MIDPOINT", "EXTENSION", "ON_GUIDE"):
                    return 4, edir_u
                if last_snap.snap_kind == "ENDPOINT":
                    if not has_move or abs(move_vec.normalized().dot(edir_u)) > 0.96:
                        return 4, edir_u

        if last_snap.axis in (1, 2, 3) and has_move:
            mv_u = move_vec.normalized()
            ax_u = Vector((
                1.0 if last_snap.axis == 1 else 0.0,
                1.0 if last_snap.axis == 2 else 0.0,
                1.0 if last_snap.axis == 3 else 0.0,
            ))
            if abs(mv_u.dot(ax_u)) > 0.9995:
                return int(last_snap.axis), None

    if has_move:
        return 4, move_vec.normalized()

    if _LAST_TOUCHED_EDGE_DIR is not None and _LAST_TOUCHED_EDGE_DIR.length > 0.5:
        return 4, _LAST_TOUCHED_EDGE_DIR.copy()

    return 0, None


def register_hover_pin(pt: Vector):
    global _HOVER_REF_PINS
    for i, existing in enumerate(_HOVER_REF_PINS):
        if (existing - pt).length <= 1e-4:
            if i != 0:
                _HOVER_REF_PINS.insert(0, _HOVER_REF_PINS.pop(i))
            return
    _HOVER_REF_PINS.insert(0, pt.copy())
    if len(_HOVER_REF_PINS) > 2:
        _HOVER_REF_PINS.pop()


def clear_hover_pins():
    global _LAST_TOUCHED_EDGE_DIR
    _LAST_TOUCHED_EDGE_DIR = None
    _HOVER_REF_PINS.clear()
    _HOVER_DWELL_STATE["pt"] = None
    _HOVER_DWELL_STATE["since"] = 0.0


def _update_hover_pins_from_snap(snap_res):
    global _LAST_TOUCHED_EDGE_DIR
    if snap_res is None or not snap_res.valid:
        _HOVER_DWELL_STATE["pt"] = None
        return

    if snap_res.has_edge_dir and snap_res.snap_kind in ("ON_EDGE", "MIDPOINT", "EXTENSION", "ON_GUIDE"):
        ev = Vector(snap_res.edge_p2) - Vector(snap_res.edge_p1)
        if ev.length > 1e-6:
            _LAST_TOUCHED_EDGE_DIR = ev.normalized()

    if snap_res.has_curve_center:
        register_hover_pin(Vector(snap_res.curve_center_world))

    if snap_res.snap_kind in ("ENDPOINT", "MIDPOINT", "ORIGIN", "GUIDE_POINT", "CENTER", "INTERSECTION"):
        cand_pt = Vector(snap_res.world_pos)
        now = time.perf_counter()
        prev_pt = _HOVER_DWELL_STATE["pt"]
        if prev_pt is not None and (prev_pt - cand_pt).length <= 1e-4:
            if now - _HOVER_DWELL_STATE["since"] >= 0.25:
                register_hover_pin(cand_pt)
        else:
            _HOVER_DWELL_STATE["pt"] = cand_pt
            _HOVER_DWELL_STATE["since"] = now
    else:
        _HOVER_DWELL_STATE["pt"] = None


def _collect_scene_snap_instances(context, active_edit_obj):
    """Recolecta TODOS los SketchModel y SketchGroup visibles de la escena (incluyendo los que solo tienen Guías)."""
    instances = []
    view_layer = getattr(context, "view_layer", None)
    if view_layer is None:
        return instances

    for candidate in view_layer.objects:
        if not candidate.visible_get() or not is_sketch_object(candidate):
            continue
        cid = ensure_sketch_context(candidate)
        v_cnt, e_cnt, _ = KERNEL.context_stats(cid)
        gl_cnt, gp_cnt = KERNEL.guide_counts(cid)
        if v_cnt == 0 and e_cnt == 0 and gl_cnt == 0 and gp_cnt == 0:
            continue
        mat_cols = _mat4_to_cols_array(get_effective_world_matrix(candidate))
        is_editable = active_edit_obj is not None and candidate == active_edit_obj
        instances.append((int(cid), mat_cols, bool(is_editable)))
    return instances


def drawing_face(context, mx, my, obj=None, **kwargs):
    from ..workplane import current
    plane = current(obj)
    if plane:
        return plane, obj, 0
    return pick_viewport_face(context, mx, my, obj=obj, **kwargs)


def solve_drawing_snap(*args, **kwargs):
    return solve_viewport_snap(*args, drawing=True, **kwargs)


def solve_viewport_snap(
    context,
    mouse_region_x: float,
    mouse_region_y: float,
    obj=None,
    ctx_id: int = 0,
    start_pt: Vector | None = None,
    locked_axis: int = 0,
    custom_axis_dir: Vector | None = None,
    drawing=False,
    rectangle=False,
    rectangle_plane=None,
    free_corner=False,
):
    region = context.region
    rv3d = context.region_data
    if region is None or rv3d is None or region.width <= 0 or region.height <= 0:
        return None
    set_overlay_cursor(context, mouse_region_x, mouse_region_y)

    if obj is None:
        obj = peek_sketch_object(context)

    coord = (float(mouse_region_x), float(mouse_region_y))
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)

    view_proj = _mat4_to_cols_array(rv3d.perspective_matrix)
    from ..workplane import current
    plane = current(obj) if drawing else None
    active_origin_mat = _mat4_to_cols_array(plane.matrix() if plane else get_working_axes_matrix(context, obj))
    start_arr = [float(start_pt.x), float(start_pt.y), float(start_pt.z)] if start_pt is not None else None

    snaps = getattr(context.scene, "sketch_snaps", None)
    radius_px = float(snaps.snap_radius_px) if snaps is not None else 14.0
    if rectangle:
        radius_px = 0. if free_corner else float(getattr(snaps, "rectangle_snap_px", 6))
        if plane and rectangle_plane is None:
            rectangle_plane = (plane.hit_world, plane.normal_world)
    snap_mask = build_snap_mask(context.scene)
    if rectangle and getattr(snaps, "edit_hidden", False):
        snap_mask |= 1 << 7  # EDIT_HIDDEN only in the editable instance
    hover_arr = [] if rectangle else [[float(p.x), float(p.y), float(p.z)] for p in _HOVER_REF_PINS]
    cdir_arr = (
        [float(custom_axis_dir.x), float(custom_axis_dir.y), float(custom_axis_dir.z)]
        if (custom_axis_dir is not None and custom_axis_dir.length > 1e-6)
        else None
    )

    # Ctrl and radius zero need only the initial face. Subsequent samples
    # on the fixed plane don't require traversing the scene or its edge trees.
    if rectangle and rectangle_plane is not None and radius_px <= 0.:
        scene_instances = []
    else:
        scene_instances = _collect_scene_snap_instances(context, obj)

    res = KERNEL.solve_snap_scene(
        scene_instances,
        active_origin_mat,
        [float(origin.x), float(origin.y), float(origin.z)],
        [float(direction.x), float(direction.y), float(direction.z)],
        view_proj,
        [float(region.width), float(region.height)],
        [coord[0], coord[1]],
        start_arr,
        int(locked_axis),
        int(snap_mask),
        radius_px,
        hover_arr,
        cdir_arr,
        bool(plane),
        rectangle,
        [list(v) for v in rectangle_plane] if rectangle_plane is not None else None,
    )
    if cdir_arr is None and not rectangle:
        _update_hover_pins_from_snap(res)
    return res


def pick_viewport_face(
    context,
    mouse_region_x: float,
    mouse_region_y: float,
    obj=None,
    ctx_id: int = 0,
    allow_closed_reference: bool = False,
):
    """Selecciona la cara más cercana bajo el cursor:
    - Si hay un `SketchGroup` abierto, busca únicamente dentro de él.
    - Fuera de grupos devuelve `(None, None, 0)`, salvo cuando `allow_closed_reference=True` (para alinear planos de dibujo).
    """
    region = context.region
    rv3d = context.region_data
    if region is None or rv3d is None:
        return None, None, 0

    coord = (float(mouse_region_x), float(mouse_region_y))
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
    orig_arr = [float(origin.x), float(origin.y), float(origin.z)]
    dir_arr = [float(direction.x), float(direction.y), float(direction.z)]

    if obj is not None:
        cid = ctx_id if ctx_id > 0 else ensure_sketch_context(obj)
        picked = KERNEL.pick_face(int(cid), orig_arr, dir_arr, _mat4_to_cols_array(get_effective_world_matrix(obj)))
        return picked, obj, cid

    edit_obj = get_editing_context_object(context)
    if edit_obj is not None:
        cid = ensure_sketch_context(edit_obj)
        picked = KERNEL.pick_face(int(cid), orig_arr, dir_arr, _mat4_to_cols_array(get_effective_world_matrix(edit_obj)))
        return picked, edit_obj, cid

    if not allow_closed_reference:
        return None, None, 0

    best_dist = float('inf')
    best_tuple = (None, None, 0)
    view_layer = getattr(context, "view_layer", None)
    if view_layer is not None:
        for cand in view_layer.objects:
            if not cand.visible_get() or not is_sketch_object(cand):
                continue
            cid = ensure_sketch_context(cand)
            picked = KERNEL.pick_face(int(cid), orig_arr, dir_arr, _mat4_to_cols_array(get_effective_world_matrix(cand)))
            if picked is not None:
                d = (Vector(picked.hit_world) - origin).dot(direction)
                if 0.0 < d < best_dist:
                    best_dist = d
                    best_tuple = (picked, cand, cid)

    return best_tuple


def check_and_consume_double_click(context, mx: float, my: float) -> bool:
    """Detecta doble clic izquierdo rápido para entrar a cualquier Grupo/SketchModel o salir al nivel padre."""
    now = time.perf_counter()
    dt = now - _LAST_LMB_CLICK["time"]
    dist = math.hypot(mx - _LAST_LMB_CLICK["x"], my - _LAST_LMB_CLICK["y"])
    _LAST_LMB_CLICK["time"] = now
    _LAST_LMB_CLICK["x"] = float(mx)
    _LAST_LMB_CLICK["y"] = float(my)

    if dt > 0.36 or dist > 8.0:
        return False

    # Consumir para no disparar triple clic accidental
    _LAST_LMB_CLICK["time"] = 0.0

    current_edit = get_editing_context_object(context)
    hit_grp, _ = _pick_level_child_group(context, mx, my, current_edit)
    if hit_grp is not None and hit_grp != current_edit:
        enter_sketch_context(context, hit_grp)
        return True

    hit_obj, _ = _raycast_scene_sketch_object(context, mx, my)
    resolved = resolve_selectable_child_group(hit_obj, current_edit)
    if resolved is not None and resolved != current_edit:
        enter_sketch_context(context, resolved)
        return True

    if hit_obj is None and current_edit is not None:
        exit_sketch_context(context)
        return True

    return False


def intersect_ray_plane(context, mx: float, my: float, plane_origin: Vector, plane_normal: Vector) -> Vector | None:
    region = context.region
    rv3d = context.region_data
    if region is None or rv3d is None:
        return None
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my))
    denom = direction.dot(plane_normal)
    if abs(denom) < 1e-6:
        return None
    t = (plane_origin - origin).dot(plane_normal) / denom
    if t < 0.0 and rv3d.is_perspective:
        return None
    return origin + direction * t


def closest_param_on_line_from_mouse(context, mx: float, my: float, line_origin: Vector, line_dir: Vector) -> float | None:
    """Devuelve el escalar `s` sobre `line_origin + s * line_dir` más cercano al rayo del cursor."""
    region = context.region
    rv3d = context.region_data
    if region is None or rv3d is None:
        return None
    ray_orig = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
    ray_dir = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my)).normalized()
    u = line_dir.normalized()
    b = u.dot(ray_dir)
    denom = 1.0 - b * b
    if denom < 1e-5:
        return None
    r = line_origin - ray_orig
    c = u.dot(r)
    f = ray_dir.dot(r)
    return float((b * f - c) / denom)


def build_face_highlight_batches(picked_face, color=(1.0, 0.80, 0.18, 0.95), width=3.0):
    batches = []
    outer_vecs = [Vector(p) for p in picked_face.outer_world]
    batches.append((loop_to_line_pairs(outer_vecs, closed=True), color, width))
    for hole in picked_face.holes_world:
        h_vecs = [Vector(p) for p in hole]
        batches.append((loop_to_line_pairs(h_vecs, closed=True), color, width * 0.85))
    return batches


def update_overlay_from_snap(
    snap_res,
    start_pt: Vector | None = None,
    axis_locked: bool = False,
    typed_buffer: str = "",
    typed_prompt: str = "Medida",
    custom_axis_vec: Vector | None = None,
    locked_axis_code: int = 0,
):
    if snap_res is None or not snap_res.valid:
        OVERLAY_STATE.hover_visible = False
        OVERLAY_STATE.current_pt = None
        return None

    pt = Vector(snap_res.world_pos)
    OVERLAY_STATE.hover_visible = True
    OVERLAY_STATE.start_pt = start_pt.copy() if start_pt is not None else None
    OVERLAY_STATE.current_pt = pt
    OVERLAY_STATE.snap_kind = snap_res.snap_kind
    OVERLAY_STATE.axis = snap_res.axis
    OVERLAY_STATE.axis_locked = axis_locked
    OVERLAY_STATE.locked_axis_code = int(locked_axis_code)
    OVERLAY_STATE.custom_axis_vec = custom_axis_vec.copy() if custom_axis_vec is not None else None
    OVERLAY_STATE.has_guide_pt = snap_res.has_guide_pt
    OVERLAY_STATE.guide_pt = Vector(snap_res.guide_pt) if snap_res.has_guide_pt else None
    OVERLAY_STATE.has_guide_pt2 = snap_res.has_guide_pt2
    OVERLAY_STATE.guide_pt2 = Vector(snap_res.guide_pt2) if snap_res.has_guide_pt2 else None
    OVERLAY_STATE.guide_axis2 = snap_res.guide_axis2
    OVERLAY_STATE.label = snap_res.label
    OVERLAY_STATE.typed_buffer = typed_buffer
    OVERLAY_STATE.typed_prompt = typed_prompt
    return pt


def _find_editable_sketch_targets(context):
    """Devuelve `[edit_obj]` únicamente cuando hay un `SketchGroup` abierto para edición (`[]` fuera de grupos)."""
    edit_obj = get_editing_context_object(context)
    return [edit_obj] if edit_obj is not None else []


def _pick_level_child_group(context, mx: float, my: float, edit_obj):
    """Busca el `SketchGroup` cerrado perteneciente al nivel actual (`grp.parent == edit_obj`)
    más cercano bajo el cursor `(mx, my)`, evaluando recursivamente toda su sub-jerarquía.
    Devuelve `(grp_obj, hit_depth_t)` o `(None, float('inf'))`.
    """
    region = context.region
    rv3d = context.region_data
    view_layer = getattr(context, "view_layer", None)
    if region is None or rv3d is None or view_layer is None:
        return None, float('inf')

    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my)).normalized()
    orig_arr = [float(origin.x), float(origin.y), float(origin.z)]
    dir_arr = [float(direction.x), float(direction.y), float(direction.z)]
    vp_cols = _mat4_to_cols_array(rv3d.perspective_matrix)
    vp_size = [float(region.width), float(region.height)]

    level_groups = [
        o for o in view_layer.objects
        if o.visible_get() and is_sketch_group(o) and o != edit_obj and o.parent == edit_obj
    ]
    best_grp = None
    best_t = float('inf')

    for grp in level_groups:
        for node in iter_sketch_group_subtree(grp):
            if not node.visible_get():
                continue
            cid = ensure_sketch_context(node)
            mat_world = get_effective_world_matrix(node)
            mat_cols = _mat4_to_cols_array(mat_world)

            picked_f = KERNEL.pick_face(int(cid), orig_arr, dir_arr, mat_cols)
            if picked_f is not None:
                t = (Vector(picked_f.hit_world) - origin).dot(direction)
                if 0.0 < t < best_t:
                    best_t = t
                    best_grp = grp
                continue

            k, eid = KERNEL.pick_element_at(
                int(cid), orig_arr, dir_arr, vp_cols, mat_cols, vp_size, [float(mx), float(my)], 14.0
            )
            if k in ("EDGE", "FACE"):
                t_approx = max((mat_world.translation - origin).dot(direction), 1e-3)
                if t_approx < best_t:
                    best_t = t_approx
                    best_grp = grp

    if any(not is_sketch_object(ch) for grp in level_groups for node in iter_sketch_group_subtree(grp) for ch in node.children):
        hit, loc, _, _, hit_obj, _ = context.scene.ray_cast(context.evaluated_depsgraph_get(), origin, direction)
        if hit and hit_obj is not None and not is_sketch_object(hit_obj):
            grp = resolve_selectable_child_group(hit_obj, edit_obj)
            t = (loc - origin).dot(direction)
            if grp in level_groups and 0 < t < best_t:
                best_grp, best_t = grp, t
    return best_grp, best_t


def _remove_if_newly_created_empty(op, context=None):
    if getattr(op, "_created_new_obj", False) and getattr(op, "obj", None) is not None:
        ctx = context if context is not None else bpy.context
        if get_editing_context_object(ctx) == op.obj:
            exit_sketch_context(ctx)
        mesh = op.obj.data
        bpy.data.objects.remove(op.obj, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)


def _raycast_scene_sketch_object(context, mx: float, my: float):
    """Raycast sobre toda la escena para detectar sobre qué Grupo o Componente hizo clic el usuario."""
    region = context.region
    rv3d = context.region_data
    if region is None or rv3d is None:
        return None, None
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my))
    depsgraph = context.evaluated_depsgraph_get()
    hit, loc, _norm, _idx, hit_obj, _mat = context.scene.ray_cast(depsgraph, origin, direction)
    if hit and hit_obj is not None and is_sketch_object(hit_obj):
        return hit_obj, loc
    return None, None
