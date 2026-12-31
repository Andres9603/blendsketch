import math
import blf
import bpy
import gpu
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector

from .hierarchy import (
    KERNEL,
    compute_hierarchy_local_bounds,
    ensure_sketch_context,
    paint_preview_rgb,
    get_context_breadcrumb,
    get_editing_context_object,
    get_effective_world_matrix,
    get_group_ancestor_chain,
    displayed_clip_planes,
    get_section_plane_world_ray,
    get_working_axes_world,
    is_descendant_of,
    is_sketch_group,
    is_sketch_group_locked,
    is_sketch_object,
    is_sketch_section_plane,
)

SKETCH_TOOL_IDS = {
    "sketch_mode.arc_3pt_tool",
    "sketch_mode.arc_center_tool",
    "sketch_mode.circle_2pt_tool",
    "sketch_mode.rotated_rectangle_tool",
    "sketch_mode.freehand_tool",
    "sketch_mode.select_tool",
    "sketch_mode.eraser_tool",
    "sketch_mode.paint_tool",
    "sketch_mode.line_tool",
    "sketch_mode.rectangle_tool",
    "sketch_mode.circle_tool",
    "sketch_mode.arc_tool",
    "sketch_mode.push_pull_tool",
    "sketch_mode.push_pull_normals_tool",
    "sketch_mode.push_pull_individual_tool",
    "sketch_mode.push_pull_vector_tool",
    "sketch_mode.follow_me_tool",
    "sketch_mode.offset_tool",
    "sketch_mode.bevel_tool",
    "sketch_mode.move_array_tool",
    "sketch_mode.rotate_tool",
    "sketch_mode.scale_tool",
    "sketch_mode.flip_tool",
    "sketch_mode.tape_tool",
    "sketch_mode.protractor_tool",
    "sketch_mode.axes_tool",
    "sketch_mode.dimension_tool",
    "sketch_mode.section_tool",
}

FACE_PICK_TOOL_IDS = {
    "sketch_mode.paint_tool",
    "sketch_mode.push_pull_tool",
    "sketch_mode.push_pull_normals_tool",
    "sketch_mode.push_pull_individual_tool",
    "sketch_mode.push_pull_vector_tool",
    "sketch_mode.follow_me_tool",
    "sketch_mode.offset_tool",
    "sketch_mode.section_tool",
}

TOOL_ID_TO_CURSOR_KEY = {
    "sketch_mode.arc_3pt_tool": "ARC",
    "sketch_mode.arc_center_tool": "ARC",
    "sketch_mode.circle_2pt_tool": "CIRCLE",
    "sketch_mode.rotated_rectangle_tool": "RECTANGLE",
    "sketch_mode.freehand_tool": "LINE",
    "sketch_mode.select_tool": "SELECT",
    "sketch_mode.eraser_tool": "ERASER",
    "sketch_mode.paint_tool": "PAINT",
    "sketch_mode.line_tool": "LINE",
    "sketch_mode.rectangle_tool": "RECTANGLE",
    "sketch_mode.circle_tool": "CIRCLE",
    "sketch_mode.arc_tool": "ARC",
    "sketch_mode.push_pull_tool": "PUSH_PULL",
    "sketch_mode.push_pull_normals_tool": "PUSH_PULL_NORMALS",
    "sketch_mode.push_pull_individual_tool": "PUSH_PULL_INDIVIDUAL",
    "sketch_mode.push_pull_vector_tool": "PUSH_PULL_VECTOR",
    "sketch_mode.follow_me_tool": "FOLLOW_ME",
    "sketch_mode.offset_tool": "OFFSET",
    "sketch_mode.bevel_tool": "BEVEL",
    "sketch_mode.move_array_tool": "MOVE",
    "sketch_mode.rotate_tool": "ROTATE",
    "sketch_mode.scale_tool": "SCALE",
    "sketch_mode.flip_tool": "FLIP",
    "sketch_mode.tape_tool": "TAPE",
    "sketch_mode.protractor_tool": "PROTRACTOR",
    "sketch_mode.axes_tool": "AXES",
    "sketch_mode.dimension_tool": "DIMENSION",
    "sketch_mode.section_tool": "SECTION",
}

AXIS_COLORS = {
    0: (0.12, 0.88, 0.55, 1.0),
    1: (0.96, 0.22, 0.22, 1.0),
    2: (0.20, 0.88, 0.25, 1.0),
    3: (0.25, 0.58, 1.00, 1.0),
    4: (0.95, 0.28, 0.88, 1.0),
}

SNAP_COLORS = {
    "ENDPOINT": (0.15, 0.95, 0.35, 1.0),
    "ORIGIN": (1.00, 0.82, 0.15, 1.0),
    "MIDPOINT": (0.15, 0.88, 1.00, 1.0),
    "CENTER": (0.18, 0.96, 0.68, 1.0),
    "GUIDE_POINT": (1.00, 0.72, 0.18, 1.0),
    "INTERSECTION": (0.98, 0.25, 0.25, 1.0),
    "ON_EDGE": (1.00, 0.30, 0.20, 1.0),
    "ON_GUIDE": (0.95, 0.72, 0.22, 1.0),
    "ON_FACE": (0.45, 0.52, 1.00, 1.0),
    "PERPENDICULAR": (0.95, 0.28, 0.88, 1.0),
    "EXTENSION": (0.95, 0.28, 0.88, 1.0),
    "FROM_POINT": (0.92, 0.92, 0.96, 1.0),
    "AXIS": (0.90, 0.90, 0.90, 0.9),
}


class OverlayState:
    def __init__(self):
        self.clear()

    def clear(self):
        self.modal_active = False
        self.picking_plane = False
        self.hover_visible = False
        self.start_pt = None
        self.current_pt = None
        self.snap_kind = "NONE"
        self.axis = 0
        self.axis_locked = False
        self.locked_axis_code = 0
        self.custom_axis_vec = None
        self.has_guide_pt = False
        self.guide_pt = None
        self.has_guide_pt2 = False
        self.guide_pt2 = None
        self.guide_axis2 = 0
        self.label = ""
        self.typed_buffer = ""
        self.typed_prompt = "Medida"
        self.measure_cursor = None
        self.measure_error = ""
        self.measurement = ("", "")
        self.move_preview = None
        self.extra_3d_batches = []
        # Triángulos 3D translúcidos `[(pts_tris_world, rgba), ...]` (ej. Planos R/G/B de Sketch Flip 3D)
        self.extra_3d_tris = []
        self.face_feedback = []
        self.cleanup_feedback = []
        # Marcadores 2D proyectados desde coordenadas 3D del mundo: `[(world_pt, shape, rgba, radius_px), ...]`
        self.extra_2d_markers = []
        # Marcadores 2D directos en coordenadas de región `(px, py)`: `[(px, py, shape, rgba, radius_px), ...]`
        self.extra_screen_markers = []
        # Muestra aristas ocultas/suavizadas punteadas (ej. `Ctrl+Shift` en Borrador o `Alt+Z`)
        self.show_hidden_geometry = False
        # Caja 2D de selección: `(x0, y0, x1, y1, is_crossing)` o `None`
        self.select_box_2d = None
        self.select_lasso = []
        # Sobrescritura opcional de icono de herramienta y badge de modificador en el cursor (`+`, `-`, `±`, `~`, etc.)
        self.cursor_tool_key = ""
        self.cursor_badge = ""


    def track_measurement(self, context, event):
        region = context.region
        if region is not None and region.type == 'WINDOW':
            self.measure_cursor = (region.as_pointer(), event.mouse_region_x, event.mouse_region_y)


OVERLAY_STATE = OverlayState()
_FRAME_GUIDE_POINTS_WORLD: list[Vector] = []
_FRAME_DIMENSION_LABELS: list[tuple[Vector, str, tuple[float, float, float, float]]] = []
_LAST_CURSOR_XY: tuple[float, float] | None = None
_LAST_CURSOR_AREA_PTR: int = 0
_OVERLAY_OWNER_TOOL = None
_OVERLAY_OWNER_INITIALIZED = False


def set_overlay_cursor(context, mx: float, my: float, tool_key: str | None = None, badge: str | None = None):
    """Actualiza la posición 2D del ratón en el Viewport activo y, opcionalmente, el icono/badge del cursor."""
    global _LAST_CURSOR_XY, _LAST_CURSOR_AREA_PTR
    _LAST_CURSOR_XY = (float(mx), float(my))
    area = getattr(context, "area", None)
    if area is not None:
        _LAST_CURSOR_AREA_PTR = area.as_pointer()
    if tool_key is not None:
        if tool_key != OVERLAY_STATE.cursor_tool_key:
            OVERLAY_STATE.cursor_badge = ""
        OVERLAY_STATE.cursor_tool_key = tool_key
    if badge is not None:
        OVERLAY_STATE.cursor_badge = badge

DEFER_CAD_EDGES_TO_SKETCH_ENGINE = True
_HANDLERS = []
_CAD_WIRE_CACHE: dict[int, tuple[int, int, str, object]] = {}
_DIM_TRI_CACHE: dict[int, tuple[int, int, list, object]] = {}
_NATIVE_DIM_CACHE: dict[str, tuple[int, int, object]] = {}


def _is_sketch_engine_viewport(context) -> bool:
    space = getattr(context, "space_data", None)
    if space is None or getattr(space, "type", None) != "VIEW_3D":
        return False
    shading = getattr(space, "shading", None)
    if shading is None:
        return False
    return (
        shading.type in {"SOLID", "WIREFRAME"}
        and getattr(shading, "sketch_engine_mode", "WORKBENCH") == "SKETCH_ENGINE"
    )


def get_active_sketch_tool_id(context) -> str | None:
    try:
        if context is None or context.workspace is None:
            return None
        tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
        if tool is not None and tool.idname in SKETCH_TOOL_IDS:
            return tool.idname
    except Exception:
        pass
    return None


def sync_overlay_tool(context):
    """Invalidate transient overlay state when the workspace changes tools."""
    global _OVERLAY_OWNER_TOOL, _OVERLAY_OWNER_INITIALIZED
    active = get_active_sketch_tool_id(context)
    if _OVERLAY_OWNER_INITIALIZED and active != _OVERLAY_OWNER_TOOL:
        OVERLAY_STATE.clear()
        if _OVERLAY_OWNER_TOOL == "sketch_mode.flip_tool":
            from .operators.flip import _FLIP_TOOL_STATE
            _FLIP_TOOL_STATE["copy_mode"] = False
            _FLIP_TOOL_STATE["linked"] = False
            _FLIP_TOOL_STATE["custom_offsets"] = [0.0, 0.0, 0.0]
    _OVERLAY_OWNER_TOOL = active
    _OVERLAY_OWNER_INITIALIZED = True
    return active


def loop_to_line_pairs(pts, closed=True):
    n = len(pts)
    if n < 2:
        return []
    out = []
    for i in range(n - 1):
        out.append(pts[i])
        out.append(pts[i + 1])
    if closed and n >= 3:
        out.append(pts[-1])
        out.append(pts[0])
    return out


def build_protractor_3d_batches(
    center: Vector,
    normal: Vector,
    ref_u: Vector | None = None,
    radius: float = 0.85,
    plane_code: int = 3,
    sweep_angle_rad: float | None = None,
):
    """Construye los lotes de líneas 3D de un Transportador CAD graduado cada 15° en color de eje."""
    n = normal.normalized()
    if n.length <= 1e-6:
        n = Vector((0.0, 0.0, 1.0))
    if ref_u is not None and ref_u.length > 1e-6:
        u = (ref_u - n * ref_u.dot(n)).normalized()
    else:
        fallback = Vector((0.0, 0.0, 1.0)) if abs(n.z) < 0.9 else Vector((1.0, 0.0, 0.0))
        u = fallback.cross(n).normalized()
    if u.length <= 1e-6:
        u = Vector((1.0, 0.0, 0.0))
    v = n.cross(u).normalized()

    col = AXIS_COLORS.get(plane_code, (0.52, 0.62, 1.0, 0.95))
    ring_pts = [
        center + (u * math.cos(2.0 * math.pi * i / 48) + v * math.sin(2.0 * math.pi * i / 48)) * radius
        for i in range(48)
    ]
    lines = loop_to_line_pairs(ring_pts, closed=True)
    # Círculo interior sutil
    inner_pts = [
        center + (u * math.cos(2.0 * math.pi * i / 24) + v * math.sin(2.0 * math.pi * i / 24)) * (radius * 0.18)
        for i in range(24)
    ]
    lines.extend(loop_to_line_pairs(inner_pts, closed=True))

    # Marcas graduadas cada 15° (más largas cada 45° y 90°)
    for deg in range(0, 360, 15):
        ang = math.radians(deg)
        radial = u * math.cos(ang) + v * math.sin(ang)
        if deg % 90 == 0:
            r_in = radius * 0.72
        elif deg % 45 == 0:
            r_in = radius * 0.80
        else:
            r_in = radius * 0.88
        lines.append(center + radial * r_in)
        lines.append(center + radial * radius)

    batches = [(lines, (*col[:3], 0.92), 2.0)]

    if sweep_angle_rad is not None:
        arm0 = center + u * (radius * 1.18)
        arm1 = center + (u * math.cos(sweep_angle_rad) + v * math.sin(sweep_angle_rad)) * (radius * 1.18)
        batches.append(([center, arm0], (0.85, 0.85, 0.90, 0.85), 1.8))
        batches.append(([center, arm1], (1.0, 0.86, 0.22, 1.0), 2.8))
        steps = max(4, min(48, int(abs(sweep_angle_rad) / math.radians(5.0)) + 2))
        arc_pts = [
            center
            + (
                u * math.cos(sweep_angle_rad * k / steps)
                + v * math.sin(sweep_angle_rad * k / steps)
            )
            * (radius * 0.55)
            for k in range(steps + 1)
        ]
        batches.append((loop_to_line_pairs(arc_pts, closed=False), (1.0, 0.86, 0.22, 0.95), 2.4))

    return batches


def build_dashed_3d_segments(p1: Vector, p2: Vector, dash_len=0.12, gap_len=0.08):
    delta = p2 - p1
    total = delta.length
    if total <= 1e-5:
        return []
    step_scale = max(total / 25.0, 0.04)
    d_len = max(dash_len, step_scale * 0.6)
    g_len = max(gap_len, step_scale * 0.4)
    direction = delta / total

    pts = []
    t = 0.0
    count = 0
    while t < total and count < 80:
        t_end = min(t + d_len, total)
        pts.append(p1 + direction * t)
        pts.append(p1 + direction * t_end)
        t += d_len + g_len
        count += 1
    return pts


def _build_box_corners_world(obj, pad_ratio=0.02, min_pad=0.02):
    bounds = compute_hierarchy_local_bounds(obj)
    if bounds is not None:
        mn, mx = bounds[0].copy(), bounds[1].copy()
        pad = max((mx - mn).length * pad_ratio, min_pad)
        mn -= Vector((pad, pad, pad))
        mx += Vector((pad, pad, pad))
    else:
        mn, mx = Vector((-0.5, -0.5, 0.0)), Vector((0.5, 0.5, 1.0))

    mat = get_effective_world_matrix(obj)
    return [
        mat @ Vector((mn.x, mn.y, mn.z)),
        mat @ Vector((mx.x, mn.y, mn.z)),
        mat @ Vector((mx.x, mx.y, mn.z)),
        mat @ Vector((mn.x, mx.y, mn.z)),
        mat @ Vector((mn.x, mn.y, mx.z)),
        mat @ Vector((mx.x, mn.y, mx.z)),
        mat @ Vector((mx.x, mx.y, mx.z)),
        mat @ Vector((mn.x, mx.y, mx.z)),
    ]


def _is_viewport_xray_active(context) -> bool:
    """Detecta si el modo Rayos-X (`Alt + Z`) está activo en el Viewport 3D actual."""
    space = getattr(context, "space_data", None)
    if space is None or getattr(space, "type", None) != 'VIEW_3D':
        return False
    shading = getattr(space, "shading", None)
    if shading is None:
        return False
    if shading.type == 'WIREFRAME':
        return bool(getattr(shading, "show_xray_wireframe", True))
    return bool(getattr(shading, "show_xray", False))


def _classify_box_edges_front_back(
    corners: list[Vector],
    is_perspective: bool,
    cam_pos_or_fwd: Vector,
) -> tuple[list[tuple[Vector, Vector]], list[tuple[Vector, Vector]]]:
    """Clasifica las 12 aristas de un Bounding Box orientado 3D en `(front_edges, back_edges)`
    respecto a la cámara actual. Una arista es frontal/silueta si al menos una de sus 2 caras
    adyacentes mira hacia la cámara; es trasera si ambas caras adyacentes miran hacia atrás.
    """
    box_center = (corners[0] + corners[6]) * 0.5
    box_faces = (
        (0, 1, 2, 3),  # -Z
        (4, 5, 6, 7),  # +Z
        (0, 1, 5, 4),  # -Y
        (2, 3, 7, 6),  # +Y
        (0, 3, 7, 4),  # -X
        (1, 2, 6, 5),  # +X
    )

    front_facing = []
    for i0, i1, i2, i3 in box_faces:
        f_center = (corners[i0] + corners[i1] + corners[i2] + corners[i3]) * 0.25
        raw_n = (corners[i1] - corners[i0]).cross(corners[i3] - corners[i0])
        if raw_n.length_squared <= 1e-16:
            front_facing.append(True)
            continue
        if raw_n.dot(f_center - box_center) < 0.0:
            raw_n = -raw_n
        n_out = raw_n.normalized()
        to_viewer = (cam_pos_or_fwd - f_center) if is_perspective else cam_pos_or_fwd
        front_facing.append(n_out.dot(to_viewer) > 1e-6)

    box_edges_with_faces = (
        (0, 1, 0, 2),
        (1, 2, 0, 5),
        (2, 3, 0, 3),
        (3, 0, 0, 4),
        (4, 5, 1, 2),
        (5, 6, 1, 5),
        (6, 7, 1, 3),
        (7, 4, 1, 4),
        (0, 4, 2, 4),
        (1, 5, 2, 5),
        (2, 6, 3, 5),
        (3, 7, 3, 4),
    )

    front_pairs = []
    back_pairs = []
    for va, vb, f1, f2 in box_edges_with_faces:
        if front_facing[f1] or front_facing[f2]:
            front_pairs.append((corners[va], corners[vb]))
        else:
            back_pairs.append((corners[va], corners[vb]))
    return front_pairs, back_pairs


def _build_cullable_box_segments(
    obj,
    rv3d,
    pad_ratio=0.012,
    min_pad=0.015,
    dashed=False,
) -> tuple[list[Vector], list[Vector]]:
    corners = _build_box_corners_world(obj, pad_ratio=pad_ratio, min_pad=min_pad)
    view_inv = rv3d.view_matrix.inverted_safe()
    if rv3d.is_perspective:
        cam_ref = view_inv.translation
    else:
        cam_ref = (view_inv.to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()

    front_pairs, back_pairs = _classify_box_edges_front_back(
        corners, bool(rv3d.is_perspective), cam_ref
    )

    def _pairs_to_segments(pairs):
        pts = []
        if dashed:
            for pa, pb in pairs:
                pts.extend(build_dashed_3d_segments(pa, pb, dash_len=0.08, gap_len=0.06))
        else:
            for pa, pb in pairs:
                pts.append(pa)
                pts.append(pb)
        return pts

    return _pairs_to_segments(front_pairs), _pairs_to_segments(back_pairs)


def _draw_world_line_batch(line_shader, use_poly: bool, region, pts, color, width: float, bias_mat=None):
    if len(pts) < 2:
        return
    line_shader.bind()
    if use_poly:
        line_shader.uniform_float("viewportSize", (float(region.width), float(region.height)))
        line_shader.uniform_float("lineWidth", float(width))
    else:
        gpu.state.line_width_set(float(width))
    line_shader.uniform_float("color", color)
    batch = batch_for_shader(line_shader, 'LINES', {"pos": pts})
    if bias_mat is not None:
        gpu.matrix.push()
        try:
            gpu.matrix.multiply_matrix(bias_mat)
            batch.draw(line_shader)
        finally:
            gpu.matrix.pop()
    else:
        batch.draw(line_shader)


def _get_or_build_cad_wire_batch(ctx_id: int, use_polyline: bool):
    uid = KERNEL.kernel_uid()
    rev = KERNEL.context_revision(ctx_id) or 0
    shader_kind = "POLY" if use_polyline else "UNIFORM"

    cached = _CAD_WIRE_CACHE.get(ctx_id)
    if cached is not None and cached[0] == uid and cached[1] == rev and cached[2] == shader_kind:
        return cached[3]

    wires = KERNEL.export_cad_wires(ctx_id)
    if not wires:
        _CAD_WIRE_CACHE[ctx_id] = (uid, rev, shader_kind, None)
        return None

    shader_name = 'POLYLINE_UNIFORM_COLOR' if use_polyline else 'UNIFORM_COLOR'
    shader = gpu.shader.from_builtin(shader_name)
    batch = batch_for_shader(shader, 'LINES', {"pos": wires})
    _CAD_WIRE_CACHE[ctx_id] = (uid, rev, shader_kind, batch)
    return batch


def _get_or_build_sketch_dim_tri_batch(ctx_id: int, tri_shader, clips):
    uid = KERNEL.kernel_uid()
    rev = KERNEL.context_revision(ctx_id) or 0
    cached = _DIM_TRI_CACHE.get(ctx_id)
    if cached is not None and cached[:3] == (uid, rev, clips):
        return cached[3]

    verts_f, _, _, loop_verts, *_ = KERNEL.export_mesh_ex(ctx_id, clips or None)
    if not verts_f or not loop_verts:
        _DIM_TRI_CACHE[ctx_id] = (uid, rev, clips, None)
        return None
    pts = [
        (verts_f[3 * vi], verts_f[3 * vi + 1], verts_f[3 * vi + 2])
        for vi in loop_verts
    ]
    batch = batch_for_shader(tri_shader, 'TRIS', {"pos": pts})
    _DIM_TRI_CACHE[ctx_id] = (uid, rev, clips, batch)
    return batch


def _get_or_build_native_dim_tri_batch(obj, tri_shader):
    mesh = getattr(obj, "data", None)
    if mesh is None or len(mesh.vertices) == 0 or len(mesh.polygons) == 0:
        return None
    mesh.calc_loop_triangles()
    v_cnt = len(mesh.vertices)
    t_cnt = len(mesh.loop_triangles)
    if t_cnt == 0:
        return None
    cached = _NATIVE_DIM_CACHE.get(mesh.name)
    if cached is not None and cached[0] == v_cnt and cached[1] == t_cnt:
        return cached[2]
    pts = []
    verts = mesh.vertices
    for tri in mesh.loop_triangles:
        v0, v1, v2 = tri.vertices
        c0, c1, c2 = verts[v0].co, verts[v1].co, verts[v2].co
        pts.append((c0.x, c0.y, c0.z))
        pts.append((c1.x, c1.y, c1.z))
        pts.append((c2.x, c2.y, c2.z))
    batch = batch_for_shader(tri_shader, 'TRIS', {"pos": pts})
    _NATIVE_DIM_CACHE[mesh.name] = (v_cnt, t_cnt, batch)
    return batch


def _compute_depth_bias_world(rv3d, factor_persp=0.9990, offset_ortho=0.0015):
    if rv3d.is_perspective:
        cam_pos = rv3d.view_matrix.inverted_safe().translation
        return (
            Matrix.Translation(cam_pos)
            @ Matrix.Scale(factor_persp, 4)
            @ Matrix.Translation(-cam_pos)
        )
    view_fwd = (rv3d.view_matrix.inverted_safe().to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
    return Matrix.Translation(view_fwd * offset_ortho)


def _draw_all_sketch_cad_edges_and_selections(context, edit_obj):
    scene = getattr(context, "scene", None)
    snaps = getattr(scene, "sketch_snaps", None) if scene is not None else None
    region = context.region
    rv3d = context.region_data
    view_layer = context.view_layer
    if region is None or rv3d is None or view_layer is None:
        return

    use_poly = True
    try:
        line_shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    except Exception:
        use_poly = False
        line_shader = gpu.shader.from_builtin('UNIFORM_COLOR')

    tri_shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    dim_bias = _compute_depth_bias_world(rv3d, 0.9994, 0.0008)
    wire_bias = _compute_depth_bias_world(rv3d, 0.9990, 0.0015)
    sel_bias = _compute_depth_bias_world(rv3d, 0.9982, 0.0028)
    hide_rest = bool(getattr(snaps, "hide_rest_of_model", False)) if snaps is not None else False
    fade_others = edit_obj is not None and not hide_rest and (snaps is None or snaps.fade_rest_of_model)
    fade_strength = float(getattr(snaps, "fade_rest_strength", 0.52)) if snaps is not None else 0.52
    draw_cad = snaps is None or snaps.show_cad_edges
    se_active = _is_sketch_engine_viewport(context)
    draw_guides = snaps is None or getattr(snaps, "show_guides", True)
    cad_style = getattr(snaps, "cad_style", "EDGES")
    is_xray = _is_viewport_xray_active(context) or cad_style == 'XRAY'
    xray_group_boxes: list[tuple[list[Vector], list[Vector], bool]] = []
    _FRAME_GUIDE_POINTS_WORLD.clear()
    _FRAME_DIMENSION_LABELS.clear()
    view_target = rv3d.view_location.copy() if hasattr(rv3d, "view_location") else Vector((0.0, 0.0, 0.0))
    guide_dashes_world: list[Vector] = []

    gpu.state.depth_test_set('LESS_EQUAL')
    gpu.state.depth_mask_set(False)
    try:
        # 0a. Velo GPU oscuro universal sobre mallas externas (funciona en Workbench, EEVEE, Cycles y RenderEngines con Z-buffer)
        if fade_others and fade_strength > 0.01:
            for obj in view_layer.objects:
                if not obj.visible_get() or obj.type != 'MESH' or is_descendant_of(obj, edit_obj):
                    continue
                if is_sketch_object(obj):
                    cid_dim = ensure_sketch_context(obj)
                    dim_batch = _get_or_build_sketch_dim_tri_batch(cid_dim, tri_shader, displayed_clip_planes(obj))
                    obj_w = get_effective_world_matrix(obj)
                    is_linked_inst = edit_obj.data == obj.data
                else:
                    dim_batch = _get_or_build_native_dim_tri_batch(obj, tri_shader)
                    obj_w = obj.matrix_world
                    is_linked_inst = False
                if dim_batch is not None:
                    tri_shader.bind()
                    alpha_v = min(0.88, fade_strength * (0.55 if is_linked_inst else 1.0))
                    tri_shader.uniform_float("color", (0.04, 0.05, 0.07, alpha_v))
                    gpu.matrix.push()
                    try:
                        gpu.matrix.multiply_matrix(dim_bias @ obj_w)
                        dim_batch.draw(tri_shader)
                    finally:
                        gpu.matrix.pop()

        for obj in view_layer.objects:
            if not obj.visible_get() or not is_sketch_object(obj) or obj.mode == 'EDIT':
                continue
            ctx_id = ensure_sketch_context(obj)
            obj_world = get_effective_world_matrix(obj)

            # 0. Recolectar Líneas Guía infinitas y Puntos Guía constructivos
            if draw_guides:
                g_lines, g_pts = KERNEL.export_guides(ctx_id)
                from .construction import selected_guides
                selected = selected_guides(context, obj, (g_lines, g_pts)) if obj == edit_obj else set()
                for idx, (orig_loc, dir_loc) in enumerate(g_lines):
                    go_w = obj_world @ Vector(orig_loc)
                    gd_w = (obj_world.to_3x3() @ Vector(dir_loc)).normalized()
                    if gd_w.length > 0.5:
                        s_center = (view_target - go_w).dot(gd_w)
                        c_pt = go_w + gd_w * s_center
                        dashes = build_dashed_3d_segments(c_pt - gd_w * 35.0, c_pt + gd_w * 35.0, dash_len=0.16, gap_len=0.11)
                        if (0, idx) in selected:
                            _draw_world_line_batch(line_shader, use_poly, region, dashes, (1., .52, .08, 1.), 2.4, sel_bias)
                        else:
                            guide_dashes_world.extend(dashes)
                for idx, (pos_loc, anc_loc) in enumerate(g_pts):
                    pw = obj_world @ Vector(pos_loc)
                    _FRAME_GUIDE_POINTS_WORLD.append((pw, (1., .52, .08, 1.) if (1, idx) in selected else None))
                    if anc_loc is not None:
                        aw = obj_world @ Vector(anc_loc)
                        guide_dashes_world.extend(build_dashed_3d_segments(aw, pw, dash_len=0.10, gap_len=0.08))

            # 1. Bordes CAD limpios (`HARD`), ocultando siempre las diagonales `HIDDEN` (con soporte de Section Plane en vivo)
            local_clips = displayed_clip_planes(obj)
            if obj == edit_obj and getattr(snaps, "inspect_normals", False):
                batch = _get_or_build_sketch_dim_tri_batch(ctx_id, tri_shader, local_clips)
                if batch is not None:
                    tri_shader.bind()
                    gpu.matrix.push()
                    try:
                        gpu.matrix.multiply_matrix(dim_bias @ obj_world)
                        mirrored = obj_world.to_3x3().determinant() < 0
                        for front, color in ((True, (0.07, 0.27, 0.98, 0.82)), (False, (0.42, 0.42, 0.42, 0.90))):
                            gpu.state.face_culling_set('BACK' if front != mirrored else 'FRONT')
                            tri_shader.uniform_float("color", color)
                            batch.draw(tri_shader)
                    finally:
                        gpu.state.face_culling_set('NONE')
                        gpu.matrix.pop()
            if draw_cad:
                if se_active:
                    if local_clips:
                        _kept_w, cut_w = KERNEL.export_cad_wires_clipped(ctx_id, local_clips)
                        if len(cut_w) >= 2:
                            pts_cw = [obj_world @ Vector(p) for p in cut_w]
                            _draw_world_line_batch(
                                line_shader, use_poly, region, pts_cw, (0.96, 0.30, 0.14, 1.0), 3.4, sel_bias
                            )
                else:
                    if fade_others and not is_descendant_of(obj, edit_obj):
                        col = (0.18, 0.25, 0.38, 0.55) if edit_obj.data == obj.data else (0.30, 0.32, 0.35, 0.25)
                    else:
                        col = (0.06, 0.07, 0.09, 0.96)

                    if local_clips:
                        kept_w, cut_w = KERNEL.export_cad_wires_clipped(ctx_id, local_clips)
                        if len(kept_w) >= 2:
                            pts_kw = [obj_world @ Vector(p) for p in kept_w]
                            _draw_world_line_batch(line_shader, use_poly, region, pts_kw, col, 1.75, wire_bias)
                        if len(cut_w) >= 2:
                            pts_cw = [obj_world @ Vector(p) for p in cut_w]
                            _draw_world_line_batch(
                                line_shader, use_poly, region, pts_cw, (0.96, 0.30, 0.14, 1.0), 3.4, sel_bias
                            )
                    else:
                        batch = _get_or_build_cad_wire_batch(ctx_id, use_poly)
                        if batch is not None:
                            line_shader.bind()
                            if use_poly:
                                line_shader.uniform_float("viewportSize", (float(region.width), float(region.height)))
                                line_shader.uniform_float("lineWidth", 1.75)
                            else:
                                gpu.state.line_width_set(1.5)
                            line_shader.uniform_float("color", col)
                            gpu.matrix.push()
                            try:
                                gpu.matrix.multiply_matrix(wire_bias @ obj_world)
                                batch.draw(line_shader)
                            finally:
                                gpu.matrix.pop()

            if draw_cad and not se_active and cad_style == 'PROFILE':
                inv = obj_world.inverted_safe()
                eye = (inv @ rv3d.view_matrix.inverted_safe().translation if rv3d.is_perspective
                       else inv.to_3x3() @ (rv3d.view_rotation @ Vector((0., 0., 1.))))
                outline = KERNEL.profile_edges(ctx_id, eye, rv3d.is_perspective, local_clips)
                if outline:
                    _draw_world_line_batch(line_shader, use_poly, region,
                                           [obj_world @ Vector(p) for p in outline], col, 3.5, wire_bias)
            elif draw_cad and not se_active and cad_style == 'XRAY':
                pairs = KERNEL.export_cad_wires_clipped(ctx_id, local_clips)[0] if local_clips else KERNEL.export_cad_wires(ctx_id)
                if pairs:
                    gpu.state.depth_test_set('GREATER')
                    try:
                        _draw_world_line_batch(line_shader, use_poly, region,
                                               [obj_world @ Vector(p) for p in pairs], (0.18, 0.65, 0.95, 0.48), 1.3)
                    finally:
                        gpu.state.depth_test_set('LESS_EQUAL')

            if getattr(snaps, "show_leaders", True) and "sketch_leaders" in obj.data:
                from .annotations import leaders
                guide_lines = []
                for item in leaders(obj.data):
                    start = obj_world @ Vector(item["anchor"])
                    tip = obj_world @ Vector(item["tip"])
                    guide_lines.extend([start, tip])
                    _FRAME_GUIDE_POINTS_WORLD.append(start)
                    _FRAME_DIMENSION_LABELS.append((tip, item["text"], (1.0, 0.91, 0.62, 1.0)))
                if guide_lines:
                    _draw_world_line_batch(line_shader, use_poly, region, guide_lines, (0.95, 0.58, 0.12, 1.), 1.8, sel_bias)

            # 1c. Cotas Arquitectónicas 3D persistentes (`Dimensions` en `SKM8`)
            if snaps is None or getattr(snaps, "show_dimensions", True):
                dims_raw = KERNEL.export_dimensions(ctx_id)
                if dims_raw:
                    dim_lines_w = []
                    dim_col = (0.42, 0.45, 0.50, 0.40) if (fade_others and not is_descendant_of(obj, edit_obj)) else (0., 0., 0., 1.)
                    lbl_col = (0.65, 0.72, 0.82, 0.65) if (fade_others and not is_descendant_of(obj, edit_obj)) else (0., 0., 0., 1.)
                    from .entity_info import styles, dimension_label
                    labels = styles(obj.data, len(dims_raw))
                    active = obj.data.get("sketch_dimension_selected", -1) if obj == edit_obj else -1
                    from .construction import is_measure
                    hidden = {ch.get("sketch_measure_index") for ch in obj.children
                              if is_measure(ch) and not ch.visible_get()}
                    for idx, (p1_l, p2_l, off_l) in enumerate(dims_raw):
                        if idx in hidden:
                            continue
                        p1_w = obj_world @ Vector(p1_l)
                        p2_w = obj_world @ Vector(p2_l)
                        off_w = obj_world.to_3x3() @ Vector(off_l)
                        d1_w = p1_w + off_w
                        d2_w = p2_w + off_w
                        span_v = d2_w - d1_w
                        span_len = span_v.length
                        if span_len <= 1e-5:
                            continue
                        dir_u = span_v / span_len
                        off_len = off_w.length
                        off_u = (off_w / off_len) if off_len > 1e-5 else Vector((0.0, 0.0, 1.0))
                        gap = min(0.06, off_len * 0.15)
                        over = min(0.12, max(span_len * 0.04, 0.05))
                        # Líneas auxiliares de referencia (witness lines)
                        if off_len > 1e-4:
                            dim_lines_w.extend([p1_w + off_u * gap, d1_w + off_u * over])
                            dim_lines_w.extend([p2_w + off_u * gap, d2_w + off_u * over])
                        # Línea principal de cota + trazos diagonales arquitectónicos a 45°
                        dim_lines_w.extend([d1_w, d2_w])
                        tick_v = (dir_u + off_u).normalized() * min(0.11, max(span_len * 0.035, 0.045))
                        dim_lines_w.extend([d1_w - tick_v, d1_w + tick_v])
                        dim_lines_w.extend([d2_w - tick_v, d2_w + tick_v])
                        mid_w = (d1_w + d2_w) * 0.5 + off_u * (over * 0.55)
                        color = (1.0, 0.62, 0.05, 1.0) if idx == active else lbl_col
                        if idx == active:
                            _draw_world_line_batch(line_shader, use_poly, region, [d1_w, d2_w], color, 4.0, sel_bias)
                        _FRAME_DIMENSION_LABELS.append((mid_w, dimension_label(span_len, labels[idx]), color))
                    if dim_lines_w:
                        _draw_world_line_batch(line_shader, use_poly, region, dim_lines_w, dim_col, 1.7, sel_bias)

            # 1b. Aristas ocultas/suavizadas (`SOFT` / `USER_HIDDEN`) punteadas en Rayos-X (`Alt+Z`) o `Ctrl+Shift` Borrador
            if (draw_cad and (is_xray or OVERLAY_STATE.show_hidden_geometry)) or (obj == edit_obj and getattr(snaps, "edit_hidden", False)):
                hs_pairs = KERNEL.export_hidden_soft_wires(ctx_id, local_clips)
                if len(hs_pairs) >= 2:
                    hs_dashes_world = []
                    for i in range(0, len(hs_pairs) - 1, 2):
                        pa = obj_world @ Vector(hs_pairs[i])
                        pb = obj_world @ Vector(hs_pairs[i + 1])
                        hs_dashes_world.extend(build_dashed_3d_segments(pa, pb, dash_len=0.09, gap_len=0.07))
                    if hs_dashes_world:
                        _draw_world_line_batch(
                            line_shader,
                            use_poly,
                            region,
                            hs_dashes_world,
                            (0.22, 0.72, 0.88, 0.78),
                            1.4,
                            wire_bias,
                        )

            # 2. Resaltado azul de caras y aristas seleccionadas con `Sketch Select`
            f_sel, e_sel = KERNEL.selection_counts(ctx_id)
            if f_sel > 0 or e_sel > 0:
                sel_lines, sel_tris = KERNEL.export_selection_overlay(ctx_id, local_clips)
                if sel_tris:
                    tri_shader.bind()
                    tri_shader.uniform_float("color", (0.18, 0.56, 1.0, 0.42))
                    b_tri = batch_for_shader(tri_shader, 'TRIS', {"pos": sel_tris})
                    gpu.matrix.push()
                    try:
                        gpu.matrix.multiply_matrix(sel_bias @ obj_world)
                        b_tri.draw(tri_shader)
                    finally:
                        gpu.matrix.pop()
                if sel_lines:
                    line_shader.bind()
                    if use_poly:
                        line_shader.uniform_float("viewportSize", (float(region.width), float(region.height)))
                        line_shader.uniform_float("lineWidth", 3.2)
                    else:
                        gpu.state.line_width_set(2.8)
                    line_shader.uniform_float("color", (0.08, 0.52, 1.0, 1.0))
                    b_ln = batch_for_shader(line_shader, 'LINES', {"pos": sel_lines})
                    gpu.matrix.push()
                    try:
                        gpu.matrix.multiply_matrix(sel_bias @ obj_world)
                        b_ln.draw(line_shader)
                    finally:
                        gpu.matrix.pop()

            # 3. Caja envolvente azul sólida de `SketchGroup` seleccionado en el nivel actual
            if edit_obj != obj and is_sketch_group(obj) and obj.select_get():
                # Si un grupo ancestro cerrado ya está seleccionado, no duplicar caja interna superpuesta
                ancestors = get_group_ancestor_chain(obj)
                has_selected_closed_ancestor = any(
                    anc != obj and anc != edit_obj and anc.select_get() for anc in ancestors
                )
                if not has_selected_closed_ancestor and (edit_obj is None or is_descendant_of(obj, edit_obj)):
                    front_lines, back_lines = _build_cullable_box_segments(
                        obj, rv3d, pad_ratio=0.012, min_pad=0.015, dashed=False
                    )
                    is_locked = is_sketch_group_locked(obj)
                    box_col = (0.96, 0.22, 0.20, 0.95) if is_locked else (0.12, 0.56, 1.0, 0.92)
                    if is_xray:
                        xray_group_boxes.append((front_lines, back_lines, False, is_locked))
                    else:
                        _draw_world_line_batch(
                            line_shader, use_poly, region, front_lines, box_col, 2.1 if is_locked else 2.0, wire_bias
                        )

        # Dibujar Líneas Guía constructivas punteadas con oclusión suave
        if guide_dashes_world:
            _draw_world_line_batch(
                line_shader, use_poly, region, guide_dashes_world, (0.20, 0.22, 0.26, 0.78), 1.35, wire_bias
            )

        # 4. Caja envolvente azul punteada y Trípode de Ejes Locales (R/G/B) del Grupo abierto (`edit_obj`)
        ow_ax, xw_ax, yw_ax, zw_ax, has_custom_ax = get_working_axes_world(context, edit_obj)
        if edit_obj is not None or has_custom_ax:
            arm_len = 2.2
            for ax_dir, ax_col in (
                (xw_ax, (0.96, 0.22, 0.22, 0.92)),
                (yw_ax, (0.20, 0.88, 0.25, 0.92)),
                (zw_ax, (0.25, 0.58, 1.00, 0.92)),
            ):
                _draw_world_line_batch(
                    line_shader, use_poly, region, [ow_ax, ow_ax + ax_dir * arm_len], ax_col, 2.0, wire_bias
                )
                neg_dashes = build_dashed_3d_segments(ow_ax - ax_dir * (arm_len * 0.65), ow_ax, dash_len=0.09, gap_len=0.09)
                _draw_world_line_batch(
                    line_shader, use_poly, region, neg_dashes, (*ax_col[:3], 0.42), 1.3, wire_bias
                )

        if edit_obj is not None:
            front_dashes, back_dashes = _build_cullable_box_segments(
                edit_obj, rv3d, pad_ratio=0.025, min_pad=0.04, dashed=True
            )
            if is_xray:
                xray_group_boxes.append((front_dashes, back_dashes, True, False))
            else:
                _draw_world_line_batch(
                    line_shader, use_poly, region, front_dashes, (0.55, 0.78, 1.0, 0.85), 1.6, wire_bias
                )

        # 4c. Marcos arquitectónicos de `Section Plane` (con 4 escuadras de esquina y flechas de dirección de corte)
        if snaps is None or getattr(snaps, "show_section_planes", True):
            for sec in view_layer.objects:
                if not sec.visible_get() or not is_sketch_section_plane(sec):
                    continue
                from .construction import section_lines
                c_pts, sec_pairs = section_lines(sec)
                is_act = bool(sec.get("section_active", True))
                is_sel = sec.select_get()
                if is_sel:
                    s_col = (0.18, 0.86, 1.0, 0.98)
                    fill_a = 0.14
                elif is_act:
                    s_col = (1.0, 0.52, 0.14, 0.94)
                    fill_a = 0.08
                else:
                    s_col = (0.55, 0.58, 0.64, 0.72)
                    fill_a = 0.04

                tri_shader.bind()
                tri_shader.uniform_float("color", (s_col[0], s_col[1], s_col[2], fill_a))
                b_sf = batch_for_shader(tri_shader, 'TRIS', {"pos": [c_pts[0], c_pts[1], c_pts[2], c_pts[0], c_pts[2], c_pts[3]]})
                b_sf.draw(tri_shader)

                sec_lines = [p for pair in sec_pairs for p in pair]
                _draw_world_line_batch(
                    line_shader, use_poly, region, sec_lines, s_col, 2.6 if is_sel else 2.0, sel_bias
                )

        # 5. Si `Alt + Z` (Rayos-X) está activo, dibujar tanto la parte delantera como la trasera sin oclusión
        if is_xray and xray_group_boxes:
            gpu.state.depth_test_set('NONE')
            for front_pts, back_pts, is_open_cage, is_locked in xray_group_boxes:
                if is_open_cage:
                    _draw_world_line_batch(
                        line_shader, use_poly, region, back_pts, (0.55, 0.78, 1.0, 0.40), 1.3
                    )
                    _draw_world_line_batch(
                        line_shader, use_poly, region, front_pts, (0.55, 0.78, 1.0, 0.85), 1.6
                    )
                else:
                    b_col = (0.96, 0.22, 0.20, 0.45) if is_locked else (0.12, 0.56, 1.0, 0.45)
                    f_col = (0.96, 0.22, 0.20, 0.95) if is_locked else (0.12, 0.56, 1.0, 0.92)
                    _draw_world_line_batch(
                        line_shader, use_poly, region, back_pts, b_col, 1.5
                    )
                    _draw_world_line_batch(
                        line_shader, use_poly, region, front_pts, f_col, 2.0
                    )
    finally:
        if not use_poly:
            gpu.state.line_width_set(1.0)
        gpu.state.depth_mask_set(True)
        gpu.state.depth_test_set('NONE')


def _draw_3d_line(points, color, width=2.2):
    if len(points) < 2:
        return
    try:
        region = bpy.context.region
        if region is not None:
            shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            batch = batch_for_shader(shader, 'LINES', {"pos": points})
            shader.bind()
            shader.uniform_float("viewportSize", (float(region.width), float(region.height)))
            shader.uniform_float("lineWidth", float(width))
            shader.uniform_float("color", color)
            batch.draw(shader)
            return
    except Exception:
        pass

    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    batch = batch_for_shader(shader, 'LINES', {"pos": points})
    shader.bind()
    shader.uniform_float("color", color)
    gpu.state.line_width_set(float(width))
    batch.draw(shader)
    gpu.state.line_width_set(1.0)


def _draw_3d_tris(points, color):
    if len(points) < 3:
        return
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    batch = batch_for_shader(shader, 'TRIS', {"pos": points})
    shader.bind()
    shader.uniform_float("color", color)
    gpu.state.depth_test_set('LESS_EQUAL')
    gpu.state.depth_mask_set(False)
    batch.draw(shader)
    gpu.state.depth_mask_set(True)
    gpu.state.depth_test_set('NONE')


def move_preview_sources(groups):
    """Snapshot transforms once, with per-object batches built in the draw context."""
    result = []
    for root, original in groups:
        stack = [(root, original)]
        while stack:
            obj, mat = stack.pop()
            if is_sketch_section_plane(obj):
                continue
            if obj.type == 'MESH' and obj.visible_get() and len(obj.data.edges):
                result.append([obj, mat, None])
            for child in obj.children:
                stack.append((child, mat @ child.matrix_parent_inverse @ child.matrix_basis))
    return result


def _draw_move_preview(region, sources, delta, color):
    shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    gpu.state.depth_test_set('NONE')
    shader.bind()
    shader.uniform_float("viewportSize", (float(region.width), float(region.height)))
    shader.uniform_float("lineWidth", 2.5)
    shader.uniform_float("color", color)
    transform = delta if isinstance(delta, Matrix) else Matrix.Translation(delta)
    for item in sources:
        obj, original, batch = item
        if batch is None:
            if len(obj.data.edges) > 100000:
                indices = [(i, (i // 4) * 4 + (i + 1) % 4) for i in range(8)]
                indices.extend((i, i + 4) for i in range(4))
                batch = batch_for_shader(shader, 'LINES', {"pos": list(obj.bound_box)}, indices=indices)
            elif is_sketch_object(obj):
                batch = _get_or_build_cad_wire_batch(ensure_sketch_context(obj), True)
            else:
                import numpy as np
                coords = np.empty(len(obj.data.vertices) * 3, dtype=np.float32)
                indices = np.empty(len(obj.data.edges) * 2, dtype=np.int32)
                obj.data.vertices.foreach_get("co", coords)
                obj.data.edges.foreach_get("vertices", indices)
                batch = batch_for_shader(shader, 'LINES', {"pos": coords.reshape(-1, 3)},
                                         indices=indices.reshape(-1, 2))
            item[2] = batch if batch is not None else False
        if batch:
            with gpu.matrix.push_pop():
                gpu.matrix.multiply_matrix(transform @ original)
                batch.draw(shader)


def control_visibility_test(context, obj):
    """Visibility along the local point's ray up to the viewport near plane."""
    if _is_viewport_xray_active(context):
        return None
    rv = context.region_data
    inv = rv.view_matrix.inverted_safe()
    eye = inv.translation
    toward_eye = inv.to_3x3().col[2].normalized()
    near = rv.window_matrix.inverted_safe() @ Vector((0., 0., -1., 1.))
    near_z = near.z / near.w
    world = get_effective_world_matrix(obj)
    depsgraph = context.evaluated_depsgraph_get()
    scene = context.scene

    def visible(point):
        target = world @ Vector(point)
        delta = eye - target
        depth = delta.dot(toward_eye)
        if depth + near_z <= 0.:
            return False
        direction = delta.normalized() if rv.is_perspective else toward_eye
        limit = (depth + near_z) / max(1e-8, direction.dot(toward_eye))
        # Start just above the actual vertex to avoid hitting its incident faces.
        eps = max(2e-6, max(map(abs, target)) * 3e-7)
        if limit <= eps:
            return True
        hit = scene.ray_cast(depsgraph, target + direction * eps, direction, distance=limit - eps)
        return not hit[0]

    return visible


def _draw_control_vertices(context, obj):
    groups = KERNEL.export_control_vertices(ensure_sketch_context(obj), displayed_clip_planes(obj))
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    ui = context.preferences.system.ui_scale
    depth = gpu.state.depth_test_get()
    mask = gpu.state.depth_mask_get()
    xray = _is_viewport_xray_active(context)
    world = get_effective_world_matrix(obj)
    # The offscreen renderer can present color without Blender's depth buffer.
    test = control_visibility_test(context, obj) if _is_sketch_engine_viewport(context) else None
    if not xray:
        world = _compute_depth_bias_world(context.region_data, 0.99998, 0.00002) @ world
    try:
        gpu.state.depth_mask_set(False)
        gpu.state.depth_test_set('NONE' if xray else 'LESS_EQUAL')
        with gpu.matrix.push_pop():
            gpu.matrix.multiply_matrix(world)
            for points, color, size in zip(groups, ((0.035, 0.035, 0.035, 1.), (1., 0.38, 0.045, 1.)), (3., 5.)):
                if test is not None:
                    points = [p for p in points if test(p)]
                if not points:
                    continue
                batch = batch_for_shader(shader, 'POINTS', {"pos": points})
                shader.bind()
                gpu.state.point_size_set(size * ui)
                shader.uniform_float("color", color)
                batch.draw(shader)
    finally:
        gpu.state.point_size_set(1.)
        gpu.state.depth_mask_set(mask)
        gpu.state.depth_test_set(depth)


def _draw_view3d_post_view():
    context = bpy.context
    sync_overlay_tool(context)
    edit_obj = get_editing_context_object(context)

    gpu.state.blend_set('ALPHA')
    try:
        _draw_all_sketch_cad_edges_and_selections(context, edit_obj)
        from .workplane import current, grid, DRAW_TOOLS
        plane = current(edit_obj)
        on_plane = plane and get_active_sketch_tool_id(context) in DRAW_TOOLS
        if on_plane and not OVERLAY_STATE.picking_plane and context.region_data:
            for pts, col, width in grid(plane, context.region_data):
                _draw_3d_line(pts, col, width=width)
        if edit_obj and edit_obj.visible_get() and context.scene.sketch_snaps.edit_vertices:
            _draw_control_vertices(context, edit_obj)

        if not OVERLAY_STATE.modal_active and get_active_sketch_tool_id(context) is None:
            return

        if OVERLAY_STATE.move_preview is not None:
            _draw_move_preview(context.region, *OVERLAY_STATE.move_preview)

        has_segment = OVERLAY_STATE.start_pt is not None and OVERLAY_STATE.current_pt is not None
        has_hover_guides = OVERLAY_STATE.current_pt is not None and (
            (OVERLAY_STATE.has_guide_pt and OVERLAY_STATE.guide_pt is not None)
            or (OVERLAY_STATE.has_guide_pt2 and OVERLAY_STATE.guide_pt2 is not None)
        )
        if (
            not has_segment
            and not OVERLAY_STATE.extra_3d_batches
            and not OVERLAY_STATE.extra_3d_tris
            and not has_hover_guides
        ):
            return

        for tri_pts, tri_col in OVERLAY_STATE.extra_3d_tris:
            _draw_3d_tris(tri_pts, tri_col)

        for line_pts, col, width in OVERLAY_STATE.extra_3d_batches:
            _draw_3d_line(line_pts, col, width=width)

        if has_hover_guides:
            if OVERLAY_STATE.has_guide_pt and OVERLAY_STATE.guide_pt is not None:
                ax_g = OVERLAY_STATE.guide_axis2 if OVERLAY_STATE.guide_axis2 in AXIS_COLORS else OVERLAY_STATE.axis
                g_col = (*AXIS_COLORS.get(ax_g, (0.85, 0.85, 0.90, 1.0))[:3], 0.85)
                guide_dashes = build_dashed_3d_segments(OVERLAY_STATE.guide_pt, OVERLAY_STATE.current_pt)
                _draw_3d_line(guide_dashes, g_col, width=1.6)
            if OVERLAY_STATE.has_guide_pt2 and OVERLAY_STATE.guide_pt2 is not None:
                g2_col = (*AXIS_COLORS.get(OVERLAY_STATE.guide_axis2, (0.85, 0.85, 0.90, 1.0))[:3], 0.85)
                guide_dashes2 = build_dashed_3d_segments(OVERLAY_STATE.guide_pt2, OVERLAY_STATE.current_pt)
                _draw_3d_line(guide_dashes2, g2_col, width=1.6)

        if has_segment:
            _ow_w, xw_w, yw_w, zw_w, _ = get_working_axes_world(context, edit_obj)
            if on_plane:
                xw_w, yw_w, zw_w = plane[1:4]
            work_axes_map = {1: xw_w, 2: yw_w, 3: zw_w}
            if OVERLAY_STATE.axis_locked and OVERLAY_STATE.locked_axis_code in (-1, -2, -3):
                plane_axes = {-1: (2, 3), -2: (1, 3), -3: (1, 2)}[OVERLAY_STATE.locked_axis_code]
                span = max((OVERLAY_STATE.current_pt - OVERLAY_STATE.start_pt).length * 2.5, 12.0)
                for p_ax in plane_axes:
                    p_vec = work_axes_map[p_ax]
                    p_col = (*AXIS_COLORS[p_ax][:3], 0.48)
                    p_dashes = build_dashed_3d_segments(
                        OVERLAY_STATE.start_pt - p_vec * span,
                        OVERLAY_STATE.start_pt + p_vec * span,
                    )
                    _draw_3d_line(p_dashes, p_col, width=1.6)
            elif OVERLAY_STATE.axis_locked and OVERLAY_STATE.axis in (1, 2, 3, 4):
                if OVERLAY_STATE.axis == 4 and OVERLAY_STATE.custom_axis_vec is not None:
                    axis_vec = OVERLAY_STATE.custom_axis_vec.normalized()
                elif OVERLAY_STATE.axis in (1, 2, 3):
                    axis_vec = work_axes_map[OVERLAY_STATE.axis]
                else:
                    axis_vec = None
                if axis_vec is not None and axis_vec.length > 0.5:
                    span = max((OVERLAY_STATE.current_pt - OVERLAY_STATE.start_pt).length * 2.5, 12.0)
                    rail_color = (*AXIS_COLORS[OVERLAY_STATE.axis][:3], 0.42 if OVERLAY_STATE.axis == 4 else 0.30)
                    rail_dashes = build_dashed_3d_segments(
                        OVERLAY_STATE.start_pt - axis_vec * span,
                        OVERLAY_STATE.start_pt + axis_vec * span,
                    )
                    _draw_3d_line(rail_dashes, rail_color, width=1.6 if OVERLAY_STATE.axis == 4 else 1.4)

            if OVERLAY_STATE.locked_axis_code in (-1, -2, -3) and OVERLAY_STATE.axis == 0:
                line_color = (0.96, 0.86, 0.24, 1.0)
            else:
                line_color = AXIS_COLORS.get(OVERLAY_STATE.axis, AXIS_COLORS[0])
            line_width = 3.4 if OVERLAY_STATE.axis_locked else 2.5
            _draw_3d_line(
                [OVERLAY_STATE.start_pt, OVERLAY_STATE.current_pt],
                line_color,
                width=line_width,
            )
    finally:
        gpu.state.blend_set('NONE')


def _draw_2d_select_box(x0: float, y0: float, x1: float, y1: float, is_crossing: bool):
    mn_x, mx_x = min(x0, x1), max(x0, x1)
    mn_y, mx_y = min(y0, y1), max(y0, y1)
    if mx_x - mn_x < 2.0 and mx_y - mn_y < 2.0:
        return

    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    shader.bind()

    fill_col = (0.15, 0.88, 0.42, 0.12) if is_crossing else (0.15, 0.55, 1.0, 0.14)
    border_col = (0.18, 0.92, 0.45, 0.95) if is_crossing else (0.15, 0.58, 1.0, 0.95)

    c0, c1, c2, c3 = (mn_x, mn_y), (mx_x, mn_y), (mx_x, mx_y), (mn_x, mx_y)
    tris = [c0, c1, c2, c0, c2, c3]
    b_fill = batch_for_shader(shader, 'TRIS', {"pos": tris})
    shader.uniform_float("color", fill_col)
    b_fill.draw(shader)

    if not is_crossing:
        lines = [c0, c1, c1, c2, c2, c3, c3, c0]
    else:
        lines = []
        for pa, pb in [(c0, c1), (c1, c2), (c2, c3), (c3, c0)]:
            dx, dy = pb[0] - pa[0], pb[1] - pa[1]
            dist = math.hypot(dx, dy)
            if dist < 1.0:
                continue
            ux, uy = dx / dist, dy / dist
            t = 0.0
            while t < dist:
                t2 = min(t + 8.0, dist)
                lines.extend([(pa[0] + ux * t, pa[1] + uy * t), (pa[0] + ux * t2, pa[1] + uy * t2)])
                t += 14.0

    b_out = batch_for_shader(shader, 'LINES', {"pos": lines})
    shader.uniform_float("color", border_col)
    gpu.state.line_width_set(1.8)
    b_out.draw(shader)
    gpu.state.line_width_set(1.0)


def _draw_2d_marker(px, py, shape: str, color, radius=6.5):
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    shader.bind()

    if shape == "CIRCLE":
        segs = 64 if radius > 15 else 16
        ring = [
            (px + math.cos(2.0 * math.pi * i / segs) * radius,
             py + math.sin(2.0 * math.pi * i / segs) * radius)
            for i in range(segs)
        ]
        tris = []
        for i in range(segs):
            tris.extend([(px, py), ring[i], ring[(i + 1) % segs]])
        batch_fill = batch_for_shader(shader, 'TRIS', {"pos": tris})
        shader.uniform_float("color", color)
        batch_fill.draw(shader)

        outline = []
        for i in range(segs):
            outline.extend([ring[i], ring[(i + 1) % segs]])
        batch_out = batch_for_shader(shader, 'LINES', {"pos": outline})
        shader.uniform_float("color", (0.08, 0.08, 0.08, 0.95))
        gpu.state.line_width_set(1.5)
        batch_out.draw(shader)
        gpu.state.line_width_set(1.0)

    elif shape == "DIAMOND":
        r = radius * 1.15
        corners = [(px, py + r), (px + r, py), (px, py - r), (px - r, py)]
        tris = [corners[0], corners[1], corners[2], corners[0], corners[2], corners[3]]
        batch_fill = batch_for_shader(shader, 'TRIS', {"pos": tris})
        shader.uniform_float("color", color)
        batch_fill.draw(shader)

        outline = [
            corners[0], corners[1], corners[1], corners[2],
            corners[2], corners[3], corners[3], corners[0],
        ]
        batch_out = batch_for_shader(shader, 'LINES', {"pos": outline})
        shader.uniform_float("color", (0.08, 0.08, 0.08, 0.95))
        gpu.state.line_width_set(1.5)
        batch_out.draw(shader)
        gpu.state.line_width_set(1.0)

    elif shape == "SQUARE":
        r = radius * 0.95
        corners = [(px - r, py - r), (px + r, py - r), (px + r, py + r), (px - r, py + r)]
        outline = [
            corners[0], corners[1], corners[1], corners[2],
            corners[2], corners[3], corners[3], corners[0],
        ]
        tris = [corners[0], corners[1], corners[2], corners[0], corners[2], corners[3]]
        batch_fill = batch_for_shader(shader, 'TRIS', {"pos": tris})
        shader.uniform_float("color", (color[0], color[1], color[2], 0.35))
        batch_fill.draw(shader)

        batch_out = batch_for_shader(shader, 'LINES', {"pos": outline})
        shader.uniform_float("color", color)
        gpu.state.line_width_set(2.2)
        batch_out.draw(shader)
        gpu.state.line_width_set(1.0)

    elif shape == "CROSS":
        r = radius * 1.05
        lines = [
            (px - r, py - r), (px + r, py + r),
            (px - r, py + r), (px + r, py - r),
        ]
        batch_out = batch_for_shader(shader, 'LINES', {"pos": lines})
        shader.uniform_float("color", color)
        gpu.state.line_width_set(2.4)
        batch_out.draw(shader)
        gpu.state.line_width_set(1.0)


def _cursor_icon_center(region, mx, my, bounds=None, ui=1.):
    """Keep the badge inside the usable viewport even with overlapping shelves."""
    left, right, top = bounds or (0, region.width, region.height)
    radius = 17 * ui

    def center(pos, low, high, offset):
        if high - low <= 2 * radius:
            return (high + low) / 2
        target = pos + offset
        if not low + radius <= target <= high - radius:
            target = pos - offset
        return min(max(target, low + radius), high - radius)

    return center(mx, left, right, 20 * ui), center(my, 0, top, -20 * ui)


def _cursor_in_view(context, mx, my):
    if getattr(context, "area", None) is None:
        return _cursor_icon_center(context.region, mx, my)
    return _cursor_icon_center(context.region, mx, my, _measure_bounds(context),
                               context.preferences.system.ui_scale)


def _draw_2d_stroked_lines(shader, pts: list[tuple[float, float]], color, width: float = 2.0):
    if len(pts) < 2:
        return
    batch = batch_for_shader(shader, 'LINES', {"pos": pts})
    shader.uniform_float("color", (0.04, 0.05, 0.07, 0.92))
    gpu.state.line_width_set(width + 1.6)
    batch.draw(shader)
    shader.uniform_float("color", color)
    gpu.state.line_width_set(width)
    batch.draw(shader)
    gpu.state.line_width_set(1.0)


def _draw_2d_tris(shader, pts: list[tuple[float, float]], color):
    if len(pts) < 3:
        return
    batch = batch_for_shader(shader, 'TRIS', {"pos": pts})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _quad_to_tris_2d(p0, p1, p2, p3):
    return [p0, p1, p2, p0, p2, p3]


def _loop_to_pairs_2d(pts, closed: bool = True):
    n = len(pts)
    if n < 2:
        return []
    out = []
    for i in range(n - 1):
        out.extend([pts[i], pts[i + 1]])
    if closed and n >= 3:
        out.extend([pts[-1], pts[0]])
    return out


def _arrow_head_lines_2d(tip_x: float, tip_y: float, dir_x: float, dir_y: float, size: float = 3.8):
    ln = math.hypot(dir_x, dir_y)
    if ln <= 1e-6:
        return []
    ux, uy = dir_x / ln, dir_y / ln
    px, py = -uy, ux
    bx, by = tip_x - ux * size, tip_y - uy * size
    w = size * 0.68
    return [
        (tip_x, tip_y), (bx + px * w, by + py * w),
        (tip_x, tip_y), (bx - px * w, by - py * w),
    ]


def _draw_tool_cursor_icon_geometry(cx: float, cy: float, tool_key: str, badge: str):
    ui = bpy.context.preferences.system.ui_scale
    with gpu.matrix.push_pop():
        gpu.matrix.translate((cx, cy, 0.))
        gpu.matrix.scale((ui, ui, 1.))
        _draw_cursor_shape(0., 0., tool_key, badge)
    if badge:
        blf.size(0, 10.5 * ui)
        blf.position(0, cx + 6.2 * ui, cy - 13.1 * ui, 0.)
        blf.color(0, 1., 1., 1., 1.)
        blf.draw(0, badge[:2])


def _draw_cursor_shape(cx, cy, tool_key, badge):
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    shader.bind()

    # Medallón circular oscuro translúcido de contraste para máxima legibilidad sobre muros claros u oscuros
    bg_segs = 18
    bg_r = 12.2
    bg_ring = [
        (cx + math.cos(2.0 * math.pi * i / bg_segs) * bg_r, cy + math.sin(2.0 * math.pi * i / bg_segs) * bg_r)
        for i in range(bg_segs)
    ]
    bg_tris = []
    for i in range(bg_segs):
        bg_tris.extend([(cx, cy), bg_ring[i], bg_ring[(i + 1) % bg_segs]])
    _draw_2d_tris(shader, bg_tris, (0.07, 0.08, 0.11, 0.76))
    b_rim = batch_for_shader(shader, 'LINES', {"pos": _loop_to_pairs_2d(bg_ring, True)})
    shader.uniform_float("color", (0.32, 0.38, 0.48, 0.72))
    gpu.state.line_width_set(1.3)
    b_rim.draw(shader)
    gpu.state.line_width_set(1.0)

    if tool_key == "SELECT":
        p_tip = (cx - 5.5, cy + 7.5)
        p_bl = (cx - 5.5, cy - 6.0)
        p_mid = (cx - 1.2, cy - 2.2)
        p_br = (cx + 5.2, cy - 1.5)
        _draw_2d_tris(shader, [p_tip, p_bl, p_mid, p_tip, p_mid, p_br], (0.85, 0.94, 1.0, 0.95))
        _draw_2d_stroked_lines(
            shader,
            _loop_to_pairs_2d([p_tip, p_bl, p_mid, (cx + 1.6, cy - 7.5), (cx + 3.6, cy - 6.5), (cx + 0.8, cy - 1.6), p_br], True),
            (0.32, 0.78, 1.0, 1.0),
            1.7,
        )

    elif tool_key == "ERASER":
        if badge == "~":
            col_fill = (0.28, 0.88, 0.98, 0.92)
        elif badge == "H":
            col_fill = (0.98, 0.76, 0.24, 0.92)
        else:
            col_fill = (0.98, 0.48, 0.65, 0.95)
        q_pink = [(cx - 7.0, cy - 2.5), (cx - 1.5, cy - 7.5), (cx + 3.5, cy - 2.0), (cx - 2.0, cy + 3.0)]
        q_top = [(cx - 2.0, cy + 3.0), (cx + 3.5, cy - 2.0), (cx + 7.2, cy + 2.0), (cx + 1.7, cy + 7.0)]
        _draw_2d_tris(shader, _quad_to_tris_2d(*q_pink), col_fill)
        _draw_2d_tris(shader, _quad_to_tris_2d(*q_top), (0.94, 0.95, 0.98, 0.94))
        _draw_2d_stroked_lines(
            shader,
            _loop_to_pairs_2d([q_pink[0], q_pink[1], q_top[2], q_top[3]], True) + [q_pink[3], q_pink[2]],
            (0.98, 0.98, 1.0, 0.98),
            1.7,
        )

    elif tool_key in ("LINE", "FREEHAND"):
        # Lápiz CAD inclinado con punta hacia arriba-izquierda
        tip = (cx - 7.5, cy + 7.5)
        n1 = (cx - 5.2, cy + 2.2)
        n2 = (cx - 2.2, cy + 5.2)
        b1 = (cx + 3.5, cy - 6.5)
        b2 = (cx + 6.5, cy - 3.5)
        _draw_2d_tris(shader, [tip, n1, n2], (0.96, 0.88, 0.72, 0.96))
        _draw_2d_tris(shader, _quad_to_tris_2d(n1, b1, b2, n2), (1.0, 0.76, 0.18, 0.95))
        _draw_2d_stroked_lines(
            shader,
            _loop_to_pairs_2d([tip, n1, b1, b2, n2], True) + [n1, n2],
            (1.0, 0.88, 0.32, 1.0),
            1.7,
        )
        if tool_key == "FREEHAND":
            wave = [
                (cx - 8.0, cy - 6.5), (cx - 4.5, cy - 4.2),
                (cx - 4.5, cy - 4.2), (cx - 1.0, cy - 7.2),
                (cx - 1.0, cy - 7.2), (cx + 2.8, cy - 5.0),
            ]
            _draw_2d_stroked_lines(shader, wave, (0.25, 0.92, 1.0, 1.0), 1.9)

    elif tool_key in ("RECTANGLE", "ROTATED_RECT"):
        if tool_key == "ROTATED_RECT":
            pts = [(cx - 7.5, cy - 1.0), (cx + 1.5, cy - 7.0), (cx + 7.5, cy + 1.5), (cx - 1.5, cy + 7.5)]
        else:
            pts = [(cx - 7.0, cy - 5.2), (cx + 7.0, cy - 5.2), (cx + 7.0, cy + 5.2), (cx - 7.0, cy + 5.2)]
        _draw_2d_tris(shader, _quad_to_tris_2d(*pts), (0.22, 0.68, 1.0, 0.35))
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(pts, True), (0.35, 0.85, 1.0, 1.0), 1.9)
        _draw_2d_marker(pts[0][0], pts[0][1], "CIRCLE", (0.20, 0.98, 0.45, 1.0), radius=2.3)
        _draw_2d_marker(pts[2][0], pts[2][1], "CIRCLE", (0.20, 0.98, 0.45, 1.0), radius=2.3)

    elif tool_key == "CIRCLE":
        segs = 14
        r = 7.2
        ring = [
            (cx + math.cos(2.0 * math.pi * i / segs) * r, cy + math.sin(2.0 * math.pi * i / segs) * r)
            for i in range(segs)
        ]
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(ring, True), (0.24, 0.95, 0.62, 1.0), 1.9)
        _draw_2d_marker(cx, cy, "CIRCLE", (1.0, 0.84, 0.22, 1.0), radius=2.2)

    elif tool_key == "ARC":
        arc_pts = [
            (cx + math.cos(math.radians(25.0 + 135.0 * i / 10)) * 7.5, cy - 2.0 + math.sin(math.radians(25.0 + 135.0 * i / 10)) * 7.5)
            for i in range(11)
        ]
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(arc_pts, False), (1.0, 0.78, 0.22, 1.0), 2.1)
        _draw_2d_marker(arc_pts[0][0], arc_pts[0][1], "CIRCLE", (0.25, 0.95, 0.45, 1.0), radius=2.2)
        _draw_2d_marker(arc_pts[-1][0], arc_pts[-1][1], "CIRCLE", (0.25, 0.95, 0.45, 1.0), radius=2.2)

    elif tool_key == "PUSH_PULL":
        # Cara isométrica + flecha vertical estilo SketchUp clásico
        top_q = [(cx, cy + 1.0), (cx + 7.2, cy - 2.2), (cx, cy - 5.6), (cx - 7.2, cy - 2.2)]
        _draw_2d_tris(shader, _quad_to_tris_2d(*top_q), (0.25, 0.75, 1.0, 0.48))
        arrow = [(cx, cy - 2.2), (cx, cy + 8.2)] + _arrow_head_lines_2d(cx, cy + 8.2, 0.0, 1.0, 4.2)
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(top_q, True), (0.78, 0.90, 1.0, 0.95), 1.6)
        _draw_2d_stroked_lines(shader, arrow, (1.0, 0.42, 0.28, 1.0), 2.2)

    elif tool_key == "PUSH_PULL_NORMALS":
        # Superficie curva/quebrada con 3 flechas radiales divergentes (Along Normals / Curvas)
        arch = [
            (cx - 7.2, cy - 5.2),
            (cx - 2.5, cy - 2.2),
            (cx + 2.5, cy - 2.2),
            (cx + 7.2, cy - 5.2),
        ]
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(arch, False), (0.85, 0.95, 1.0, 0.95), 1.9)
        rays = (
            ((cx - 5.0, cy - 3.6), (cx - 8.2, cy + 4.4)),
            ((cx, cy - 2.2), (cx, cy + 7.8)),
            ((cx + 5.0, cy - 3.6), (cx + 8.2, cy + 4.4)),
        )
        ray_lines = []
        for (sx, sy), (tx, ty) in rays:
            ray_lines.extend([(sx, sy), (tx, ty)])
            ray_lines.extend(_arrow_head_lines_2d(tx, ty, tx - sx, ty - sy, 3.5))
        _draw_2d_stroked_lines(shader, ray_lines, (0.20, 0.96, 0.68, 1.0), 2.0)

    elif tool_key == "PUSH_PULL_INDIVIDUAL":
        # Dos bloques separados extruyendo cada uno por su cuenta (Extrude Individual)
        q1 = [(cx - 7.6, cy - 6.0), (cx - 1.6, cy - 6.0), (cx - 1.6, cy - 1.5), (cx - 7.6, cy - 1.5)]
        q2 = [(cx + 1.6, cy - 6.0), (cx + 7.6, cy - 6.0), (cx + 7.6, cy - 1.5), (cx + 1.6, cy - 1.5)]
        _draw_2d_tris(shader, _quad_to_tris_2d(*q1) + _quad_to_tris_2d(*q2), (1.0, 0.76, 0.18, 0.45))
        _draw_2d_stroked_lines(
            shader,
            _loop_to_pairs_2d(q1, True) + _loop_to_pairs_2d(q2, True),
            (1.0, 0.86, 0.35, 0.98),
            1.6,
        )
        a_lines = (
            [(cx - 4.6, cy - 1.5), (cx - 4.6, cy + 7.2)]
            + _arrow_head_lines_2d(cx - 4.6, cy + 7.2, 0.0, 1.0, 3.5)
            + [(cx + 4.6, cy - 1.5), (cx + 4.6, cy + 7.2)]
            + _arrow_head_lines_2d(cx + 4.6, cy + 7.2, 0.0, 1.0, 3.5)
        )
        _draw_2d_stroked_lines(shader, a_lines, (1.0, 0.56, 0.18, 1.0), 2.0)

    elif tool_key == "PUSH_PULL_VECTOR":
        # Cara base extruida en dirección vectorial libre / diagonal
        base_q = [(cx - 7.2, cy - 4.0), (cx - 0.5, cy - 6.8), (cx + 3.2, cy - 3.6), (cx - 3.5, cy - 0.8)]
        _draw_2d_tris(shader, _quad_to_tris_2d(*base_q), (0.72, 0.35, 1.0, 0.42))
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(base_q, True), (0.85, 0.75, 1.0, 0.95), 1.6)
        vec_ln = [(cx - 2.0, cy - 3.6), (cx + 6.8, cy + 6.8)] + _arrow_head_lines_2d(cx + 6.8, cy + 6.8, 8.8, 10.4, 4.2)
        _draw_2d_stroked_lines(shader, vec_ln, (0.98, 0.36, 0.92, 1.0), 2.2)

    elif tool_key == "FOLLOW_ME":
        prof = [(cx - 7.6, cy - 6.5), (cx - 2.6, cy - 6.5), (cx - 2.6, cy - 1.5), (cx - 7.6, cy - 1.5)]
        _draw_2d_tris(shader, _quad_to_tris_2d(*prof), (1.0, 0.62, 0.18, 0.55))
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(prof, True), (1.0, 0.78, 0.32, 1.0), 1.6)
        path = [(cx - 2.6, cy - 4.0), (cx + 2.2, cy - 3.5), (cx + 4.8, cy + 0.5), (cx + 6.5, cy + 6.8)]
        _draw_2d_stroked_lines(
            shader,
            _loop_to_pairs_2d(path, False) + _arrow_head_lines_2d(cx + 6.5, cy + 6.8, 1.7, 6.3, 3.8),
            (0.25, 0.92, 1.0, 1.0),
            2.1,
        )

    elif tool_key == "BEVEL":
        outline = [(cx-7, cy-7), (cx-7, cy+7), (cx+1, cy+7),
                   (cx+7, cy+1), (cx+7, cy-7)]
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(outline, True), (0.86, 0.93, 1., 1.), 1.8)
        _draw_2d_stroked_lines(shader, outline[2:4], (0.05, 0.72, 1., 1.), 3.4)

    elif tool_key == "OFFSET":
        outer = [(cx - 7.2, cy - 6.2), (cx + 7.2, cy - 6.2), (cx + 7.2, cy + 6.2), (cx - 7.2, cy + 6.2)]
        inner = [(cx - 3.4, cy - 2.6), (cx + 3.4, cy - 2.6), (cx + 3.4, cy + 2.6), (cx - 3.4, cy + 2.6)]
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(outer, True), (0.75, 0.86, 1.0, 0.95), 1.6)
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(inner, True), (0.22, 0.92, 1.0, 1.0), 1.9)

    elif tool_key == "MOVE":
        r = 7.6
        cross = (
            [(cx - r, cy), (cx + r, cy), (cx, cy - r), (cx, cy + r)]
            + _arrow_head_lines_2d(cx + r, cy, 1.0, 0.0, 3.1)
            + _arrow_head_lines_2d(cx - r, cy, -1.0, 0.0, 3.1)
            + _arrow_head_lines_2d(cx, cy + r, 0.0, 1.0, 3.1)
            + _arrow_head_lines_2d(cx, cy - r, 0.0, -1.0, 3.1)
        )
        _draw_2d_stroked_lines(shader, cross, (0.98, 0.36, 0.32, 1.0), 1.9)

    elif tool_key == "ROTATE":
        r = 6.8
        a1 = [
            (cx + math.cos(math.radians(25.0 + 130.0 * i / 8)) * r, cy + math.sin(math.radians(25.0 + 130.0 * i / 8)) * r)
            for i in range(9)
        ]
        a2 = [
            (cx + math.cos(math.radians(205.0 + 130.0 * i / 8)) * r, cy + math.sin(math.radians(205.0 + 130.0 * i / 8)) * r)
            for i in range(9)
        ]
        lines = (
            _loop_to_pairs_2d(a1, False)
            + _arrow_head_lines_2d(a1[-1][0], a1[-1][1], a1[-1][0] - a1[-2][0], a1[-1][1] - a1[-2][1], 3.4)
            + _loop_to_pairs_2d(a2, False)
            + _arrow_head_lines_2d(a2[-1][0], a2[-1][1], a2[-1][0] - a2[-2][0], a2[-1][1] - a2[-2][1], 3.4)
        )
        _draw_2d_stroked_lines(shader, lines, (0.28, 0.96, 0.56, 1.0), 1.9)

    elif tool_key == "SCALE":
        box = [(cx - 6.6, cy - 6.6), (cx + 5.6, cy - 6.6), (cx + 5.6, cy + 5.6), (cx - 6.6, cy + 5.6)]
        diag = [(cx - 4.2, cy - 4.2), (cx + 7.2, cy + 7.2)] + _arrow_head_lines_2d(cx + 7.2, cy + 7.2, 1.0, 1.0, 3.6)
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(box, True), (1.0, 0.86, 0.20, 1.0), 1.7)
        _draw_2d_stroked_lines(shader, diag, (0.22, 0.98, 0.45, 1.0), 2.0)

    elif tool_key == "FLIP":
        # Dos triángulos reflejados frente a un plano de simetría tricolor R/G/B (SketchUp moderno)
        t_left = [(cx - 7.6, cy - 5.5), (cx - 2.4, cy - 5.5), (cx - 2.4, cy + 4.8)]
        t_right = [(cx + 7.6, cy - 5.5), (cx + 2.4, cy - 5.5), (cx + 2.4, cy + 4.8)]
        _draw_2d_tris(shader, t_left, (0.96, 0.28, 0.28, 0.65))
        _draw_2d_tris(shader, t_right, (0.24, 0.72, 1.0, 0.65))
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(t_left, True), (1.0, 0.55, 0.55, 1.0), 1.5)
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(t_right, True), (0.45, 0.88, 1.0, 1.0), 1.5)
        _draw_2d_stroked_lines(shader, [(cx, cy - 7.8), (cx, cy + 7.8)], (0.28, 0.96, 0.45, 1.0), 2.1)

    elif tool_key == "TAPE":
        body = [(cx - 7.5, cy - 6.0), (cx + 0.5, cy - 6.0), (cx + 0.5, cy + 1.5), (cx - 7.5, cy + 1.5)]
        _draw_2d_tris(shader, _quad_to_tris_2d(*body), (1.0, 0.78, 0.14, 0.88))
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(body, True), (1.0, 0.92, 0.45, 1.0), 1.6)
        tape = [(cx + 0.5, cy - 2.0), (cx + 7.8, cy + 5.3), (cx + 7.8, cy + 2.8), (cx + 7.8, cy + 7.3)]
        _draw_2d_stroked_lines(shader, tape, (0.96, 0.96, 0.98, 1.0), 1.9)

    elif tool_key == "PROTRACTOR":
        arc = [
            (cx + math.cos(math.pi * i / 10) * 7.2, cy - 4.0 + math.sin(math.pi * i / 10) * 7.2)
            for i in range(11)
        ]
        _draw_2d_stroked_lines(
            shader,
            _loop_to_pairs_2d(arc, False) + [(cx - 7.2, cy - 4.0), (cx + 7.2, cy - 4.0)],
            (0.65, 0.82, 1.0, 1.0),
            1.7,
        )
        _draw_2d_stroked_lines(shader, [(cx, cy - 4.0), (cx + 4.8, cy + 4.5)], (1.0, 0.86, 0.22, 1.0), 2.1)

    elif tool_key == "AXES":
        o = (cx - 3.5, cy - 3.5)
        _draw_2d_stroked_lines(shader, [o, (cx + 7.5, cy - 3.5)], (0.98, 0.26, 0.26, 1.0), 2.3)
        _draw_2d_stroked_lines(shader, [o, (cx + 3.2, cy + 2.2)], (0.24, 0.94, 0.32, 1.0), 2.3)
        _draw_2d_stroked_lines(shader, [o, (cx - 3.5, cy + 7.8)], (0.28, 0.64, 1.0, 1.0), 2.3)

    elif tool_key == "DIVIDE":
        _draw_2d_stroked_lines(shader, [(cx - 7.5, cy - 5.5), (cx + 7.5, cy + 5.5)], (0.92, 0.95, 1.0, 1.0), 1.9)
        for t in (0.0, 0.5, 1.0):
            dx = (cx - 7.5) + 15.0 * t
            dy = (cy - 5.5) + 11.0 * t
            _draw_2d_marker(dx, dy, "CIRCLE", (1.0, 0.30, 0.25, 1.0), radius=2.4)

    elif tool_key == "PAINT":
        # Bote de pintura inclinado cuya gota toma en vivo el color del material activo
        mc = paint_preview_rgb()
        bucket = [(cx - 2.2, cy + 6.8), (cx + 6.8, cy - 1.2), (cx + 1.8, cy - 6.8), (cx - 6.8, cy + 1.2)]
        _draw_2d_tris(shader, _quad_to_tris_2d(*bucket), (0.86, 0.89, 0.94, 0.92))
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(bucket, True), (0.98, 0.98, 1.0, 1.0), 1.6)
        drop = [(cx - 6.8, cy + 1.2), (cx - 9.0, cy - 5.5), (cx - 4.4, cy - 5.5)]
        _draw_2d_tris(shader, drop, (mc[0], mc[1], mc[2], 0.98))
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d(drop, True), (mc[0], mc[1], mc[2], 1.0), 1.5)

    elif tool_key == "EYEDROPPER":
        # Cuentagotas (Alt en Paint Bucket)
        tip = (cx - 7.5, cy - 7.5)
        b1 = (cx - 2.8, cy - 1.2)
        b2 = (cx - 1.2, cy - 2.8)
        t1 = (cx + 3.2, cy + 4.8)
        t2 = (cx + 4.8, cy + 3.2)
        _draw_2d_tris(shader, [tip, b1, b2] + _quad_to_tris_2d(b1, t1, t2, b2), (0.78, 0.94, 1.0, 0.92))
        _draw_2d_stroked_lines(shader, _loop_to_pairs_2d([tip, b1, t1, t2, b2], True), (0.35, 0.90, 1.0, 1.0), 1.7)
        _draw_2d_marker(cx + 5.6, cy + 5.6, "CIRCLE", (1.0, 0.72, 0.20, 1.0), radius=3.0)

    elif tool_key == "SECTION":
        # Plano de corte con dos flechas de sección arquitectónica
        line_main = [(cx - 7.5, cy - 1.5), (cx + 7.5, cy - 1.5)]
        arrs = (
            [(cx - 5.5, cy - 1.5), (cx - 5.5, cy + 6.5)]
            + _arrow_head_lines_2d(cx - 5.5, cy + 6.5, 0.0, 1.0, 3.4)
            + [(cx + 5.5, cy - 1.5), (cx + 5.5, cy + 6.5)]
            + _arrow_head_lines_2d(cx + 5.5, cy + 6.5, 0.0, 1.0, 3.4)
        )
        _draw_2d_stroked_lines(shader, line_main + arrs, (1.0, 0.54, 0.16, 1.0), 2.0)

    elif tool_key == "DIMENSION":
        # Cota arquitectónica |<--->|
        w_lines = [(cx - 7.2, cy - 5.5), (cx - 7.2, cy + 5.5), (cx + 7.2, cy - 5.5), (cx + 7.2, cy + 5.5)]
        bar = (
            [(cx - 7.0, cy + 1.0), (cx + 7.0, cy + 1.0)]
            + _arrow_head_lines_2d(cx + 7.0, cy + 1.0, 1.0, 0.0, 3.2)
            + _arrow_head_lines_2d(cx - 7.0, cy + 1.0, -1.0, 0.0, 3.2)
        )
        _draw_2d_stroked_lines(shader, w_lines, (0.82, 0.88, 0.96, 0.95), 1.5)
        _draw_2d_stroked_lines(shader, bar, (1.0, 0.88, 0.28, 1.0), 1.9)

    # Píldora de modificador dinámico (`+` Copia/Nueva Cara, `-` Restar, `±` Alternar, `~` Suavizar, `G` Ejes Globales)
    if badge:
        bx, by = cx + 9.5, cy - 9.5
        if badge == "+":
            b_col = (0.02, 0.58, 0.89, 0.98) if tool_key == "MOVE" else (0.16, 0.82, 0.36, 0.96)
        elif badge == "L":
            b_col = (0.61, 0.18, 0.94, 0.98)
        elif badge == "-":
            b_col = (0.92, 0.26, 0.26, 0.96)
        else:
            b_col = (0.20, 0.62, 0.98, 0.96)
        _draw_2d_marker(bx, by, "CIRCLE", b_col, radius=5.6)


def draw_sketch_workspace_tool_cursor(context, tool, xy):
    """Callback nativo `WorkSpaceTool.draw_cursor(context, tool, xy)` de Blender 4.2+/5.x (0 latencia)."""
    scene = getattr(context, "scene", None)
    snaps = getattr(scene, "sketch_snaps", None) if scene is not None else None
    if snaps is not None and not getattr(snaps, "show_tool_cursor_icon", True):
        return
    sync_overlay_tool(context)
    active = TOOL_ID_TO_CURSOR_KEY.get(getattr(tool, "idname", ""), "")
    override = OVERLAY_STATE.cursor_tool_key
    use_override = OVERLAY_STATE.modal_active or (active == "PAINT" and override == "EYEDROPPER")
    tool_key = override if override and use_override else active
    if not tool_key or context.region is None:
        return
    badge = OVERLAY_STATE.cursor_badge if tool_key == override else ""
    # WorkSpaceTool.draw_cursor uses window coordinates. POST_PIXEL is region-local.
    ox, oy = getattr(context.region, "x", 0), getattr(context.region, "y", 0)
    cx, cy = _cursor_in_view(context, float(xy[0])-ox, float(xy[1])-oy)
    cx, cy = cx + ox, cy + oy
    gpu.state.blend_set('ALPHA')
    try:
        _draw_tool_cursor_icon_geometry(cx, cy, tool_key, badge)
    finally:
        gpu.state.blend_set('NONE')


def _draw_tool_cursor_icon_fallback(context, region):
    """Respaldo en `POST_PIXEL` cuando se ejecuta un atajo modal rápido (G/R/S/Shift+D) fuera de las herramientas de la barra T."""
    if get_active_sketch_tool_id(context) is not None or not OVERLAY_STATE.modal_active:
        return
    scene = getattr(context, "scene", None)
    snaps = getattr(scene, "sketch_snaps", None) if scene is not None else None
    if snaps is not None and not getattr(snaps, "show_tool_cursor_icon", True):
        return
    if _LAST_CURSOR_XY is None or not OVERLAY_STATE.cursor_tool_key:
        return
    area = getattr(context, "area", None)
    if area is not None and _LAST_CURSOR_AREA_PTR not in (0, area.as_pointer()):
        return
    mx, my = _LAST_CURSOR_XY
    if mx < 2.0 or my < 2.0 or mx > float(region.width - 2) or my > float(region.height - 2):
        return
    cx, cy = _cursor_in_view(context, mx, my)
    _draw_tool_cursor_icon_geometry(cx, cy, OVERLAY_STATE.cursor_tool_key, OVERLAY_STATE.cursor_badge)


def _draw_cleanup_report(region, rows, ui):
    # Fit the panel below the breadcrumb even in a split viewport.
    blf.size(0, 13 * ui)
    width = max(blf.dimensions(0, msg)[0] for msg, _ in rows) + 26 * ui
    ui *= min(1., max(.1, (region.width - 70 * ui) / width),
              max(.1, (region.height - 86 * ui) / ((21 * len(rows) + 16) * ui)))
    blf.size(0, max(1, 13 * ui))
    width = max(blf.dimensions(0, msg)[0] for msg, _ in rows) + 26 * ui
    x, y = 61 * ui, region.height - max(75., 75 * ui)
    bottom = y - (21 * len(rows) + 14) * ui
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    shader.bind()
    for right, color in ((x + width, (.015, .022, .036, .93)), (x + 3 * ui, (.12, .69, 1., 1.))):
        quad = _quad_to_tris_2d((x, y), (right, y), (right, bottom), (x, bottom))
        _draw_2d_tris(shader, quad, color)
    for i, (msg, color) in enumerate(rows):
        blf.position(0, x + 13 * ui, y - (22 + 21 * i) * ui, 0.)
        blf.color(0, *color)
        blf.draw(0, msg)


def _measure_content(state, mode):
    if mode == 'CLASSIC' or not state.modal_active or not state.measure_cursor:
        return None
    title, live = state.measurement
    raw = state.typed_buffer
    if not raw:
        return (title, live, False) if live and mode == 'LIVE' else None
    if state.measure_error:
        return state.measure_error, raw, True
    if title in {"Distancia", "Ángulo", "Serie"} and (
        raw.startswith(('*', '/', 'x', 'X'))
        or (len(raw) >= 2 and raw[-1] in ('*', 'x', 'X') and raw[:-1].isdigit())
    ):
        title = "Serie"
    elif raw.endswith('s'):
        title = "Segmentos"
    elif raw.endswith('p'):
        title = "Lados"
    elif title == "Ancho × alto":
        title = "Alto" if "," in raw or ";" in raw else "Ancho"
    elif title == "Ancho" and (',' in raw or ';' in raw):
        title = "Ángulo"
    elif title == "Ángulo" and (':' in raw or '%' in raw):
        title = "Pendiente"
    return title or state.typed_prompt, raw, True


def _measure_bounds(context):
    region = context.region
    left, right = 0, region.width
    # Overlapping tool shelf and N panel can cover part of the WINDOW region.
    for side in context.area.regions:
        if side.width <= 1 or side.type not in {'TOOLS', 'UI'}:
            continue
        if side.y >= region.y + region.height or side.y + side.height <= region.y:
            continue
        if side.x <= region.x:
            left = max(left, side.x + side.width - region.x)
        elif side.x + side.width >= region.x + region.width:
            right = min(right, side.x - region.x)
    return left, right, region.height


def _measure_position(bounds, mouse, size, ui):
    left, right, top = bounds
    w, h = size
    mx, my = mouse
    pad = 6 * ui
    if w > right - left - 2 * pad or h > top - 2 * pad:
        return None
    x = mx + 14 * ui
    if x + w > right - pad:
        x = mx - 14 * ui - w
    # Clear both the tool badge and the inference caption when flipping up.
    gap = max(40., 36 * ui)
    y = my - gap - h
    if y < pad:
        y = my + gap
    x = max(left + pad, min(x, right - pad - w))
    y = max(pad, min(y, top - pad - h))
    # In a shallow split view, a vertical flip alone can cover the cursor.
    if y - gap < my < y + h + gap:
        if mx + gap + w <= right - pad:
            x = mx + gap
        elif mx - gap - w >= left + pad:
            x = mx - gap - w
        elif y - 2 * ui <= my <= y + h + 2 * ui and x <= mx <= x + w:
            return None
    return round(x), round(y)


def _fit_text(text, available, width, *, tail=False):
    if width(text) <= available:
        return text
    if width("…") > available:
        return ""
    lo, hi = 0, len(text)
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        sample = ("…" + text[-mid:]) if tail else (text[:mid] + "…")
        if width(sample) <= available:
            lo = mid
        else:
            hi = mid
    return "…" + text[len(text)-lo:] if tail else text[:lo] + "…"


def _classic_anchor(context, state, bounds):
    if state.hover_visible and state.current_pt is not None:
        pt = view3d_utils.location_3d_to_region_2d(context.region, context.region_data, state.current_pt)
        if pt is not None and bounds[0] <= pt.x <= bounds[1] and 0 <= pt.y <= bounds[2]:
            return pt.x, pt.y
    return bounds[0], 0


def _draw_measurement(context, state, mode):
    classic = mode == 'CLASSIC'
    if classic and state.typed_buffer and state.modal_active and not state.measure_cursor:
        # Flip also uses the legacy display for modifier hints.
        if _LAST_CURSOR_AREA_PTR != context.area.as_pointer():
            return
        content = state.typed_prompt, state.typed_buffer, False
    else:
        content = _measure_content(state, 'TYPED' if classic else mode)
        if content is None or state.measure_cursor[0] != context.region.as_pointer():
            return
    title, value, editing = content
    ui = context.preferences.system.ui_scale
    bounds = _measure_bounds(context)
    anchor = _classic_anchor(context, state, bounds) if classic else state.measure_cursor[1:]
    available = bounds[1] - bounds[0] - 36 * ui
    if available < 40 * ui:
        return
    font = 0
    blf.size(font, 13 * ui)

    def width(t):
        return blf.dimensions(font, t)[0]

    gap = 12 * ui
    stacked = False
    if width(title) + gap + width(value) > available:
        stacked = bool(state.measure_error and bounds[2] >= 60 * ui)
        title = _fit_text(title, available, width) if stacked else ""
    value = _fit_text(value, available, width, tail=True)
    prefix = width(title) + gap if title and not stacked else 0
    w = max(width(title), prefix + width(value)) + 22 * ui
    h = (46 if stacked else 28) * ui
    pos = _measure_position(bounds, anchor, (w, h), ui)
    if classic and pos and state.measure_cursor:
        # The snap point (or corner fallback) can be far from the actual pointer.
        mx, my = state.measure_cursor[1:]
        margin = 36 * ui
        if (pos[0]-margin < mx < pos[0]+w+margin and
                pos[1]-margin < my < pos[1]+h+margin):
            pos = _measure_position(bounds, (mx, my), (w, h), ui)
    if pos is None:
        return
    x, y = pos
    accent = (1., .77, .24, 1.) if editing else (.23, .76, 1., 1.)
    if state.measure_error:
        accent = (1., .38, .28, 1.)
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    shader.bind()
    def fill(a, b, c, d, color):
        _draw_2d_tris(shader, _quad_to_tris_2d((a,b), (c,b), (c,d), (a,d)), color)
    fill(x, y, x+w, y+h, (.013, .021, .033, .94))
    fill(x, y, x+3*ui, y+h, accent)
    if editing:
        fill(x+w-8*ui, y+6*ui, x+w-7*ui, y+22*ui, accent)
    if title:
        blf.position(font, x+10*ui, y+h-19*ui, 0)
        blf.color(font, .79, .84, .9, 1.)
        blf.draw(font, title)
    blf.position(font, x+10*ui+prefix, y+9*ui, 0)
    blf.color(font, *accent)
    blf.draw(font, value)


def _draw_view3d_post_pixel():
    context = bpy.context
    sync_overlay_tool(context)
    edit_obj = get_editing_context_object(context)
    if (
        not OVERLAY_STATE.modal_active
        and get_active_sketch_tool_id(context) is None
        and edit_obj is None
        and not _FRAME_GUIDE_POINTS_WORLD
        and not _FRAME_DIMENSION_LABELS
    ):
        return

    region = context.region
    rv3d = context.region_data
    if region is None or rv3d is None:
        return

    gpu.state.blend_set('ALPHA')
    try:
        for entry in _FRAME_GUIDE_POINTS_WORLD:
            gp_w, guide_color = entry if isinstance(entry, tuple) else (entry, None)
            gp2d = view3d_utils.location_3d_to_region_2d(region, rv3d, gp_w)
            if gp2d is not None:
                _draw_2d_marker(gp2d.x, gp2d.y, "CROSS", guide_color or (0.12, 0.12, 0.15, 0.90), radius=4.8)

        for dim_w, dim_txt, dim_c in _FRAME_DIMENSION_LABELS:
            d2d = view3d_utils.location_3d_to_region_2d(region, rv3d, dim_w)
            if d2d is not None:
                blf.size(0, 11.5)
                tx = d2d.x - 20.0
                ty = d2d.y - 4.0
                blf.position(0, tx + 1.0, ty - 1.0, 0.0)
                blf.color(0, 0.9, 0.9, 0.9, 0.65)
                blf.draw(0, dim_txt)
                blf.position(0, tx, ty, 0.0)
                blf.color(0, dim_c[0], dim_c[1], dim_c[2], dim_c[3])
                blf.draw(0, dim_txt)

        if edit_obj is not None:
            inst_count = edit_obj.data.users if edit_obj.data is not None else 1
            kind_str = f"Componente ({inst_count} inst.)" if inst_count > 1 else "Grupo Abierto"
            banner = f"[{kind_str}] {get_context_breadcrumb()}"
            from .workplane import current
            plane = current(edit_obj)
            if plane and not OVERLAY_STATE.picking_plane:
                banner += "   ·   Plano fijo · " + plane.label[:30] + "   [Shift W]"
            elif not OVERLAY_STATE.modal_active:
                banner += "   — Clic fuera con Selección o Esc para SALIR"
            ui = context.preferences.system.ui_scale
            left, right, top = _measure_bounds(context)
            blf.size(0, 13.5 * ui)
            banner = _fit_text(banner, right-left-24*ui, lambda t: blf.dimensions(0, t)[0])
            blf.position(0, left + 12*ui, max(6*ui, top - 62*ui), 0.0)
            blf.color(0, 0.55, 0.85, 1.0, 1.0)
            blf.draw(0, banner)

        if len(OVERLAY_STATE.select_lasso) >= 2:
            shader = gpu.shader.from_builtin('UNIFORM_COLOR')
            shader.bind()
            points = loop_to_line_pairs(OVERLAY_STATE.select_lasso)
            _draw_2d_stroked_lines(shader, points, (.25, .7, 1., 1.), 1.6)
        if OVERLAY_STATE.select_box_2d is not None:
            bx0, by0, bx1, by1, is_cross = OVERLAY_STATE.select_box_2d
            _draw_2d_select_box(bx0, by0, bx1, by1, is_cross)

        if OVERLAY_STATE.face_feedback:
            ui = context.preferences.system.ui_scale
            blf.size(0, 14 * ui)
            for i, (msg, color) in enumerate(OVERLAY_STATE.face_feedback):
                x, y = 64 * ui, region.height - 65 - (i + 1) * 21 * ui
                blf.position(0, x + 1., y - 1., 0.)
                blf.color(0, .02, .03, .05, 1.)
                blf.draw(0, msg)
                blf.position(0, x, y, 0.)
                blf.color(0, *color)
                blf.draw(0, msg)

        for w_pt, m_shape, m_col, m_rad in OVERLAY_STATE.extra_2d_markers:
            m2d = view3d_utils.location_3d_to_region_2d(region, rv3d, w_pt)
            if m2d is not None:
                _draw_2d_marker(m2d.x, m2d.y, m_shape, m_col, radius=m_rad)

        if OVERLAY_STATE.cleanup_feedback:
            _draw_cleanup_report(region, OVERLAY_STATE.cleanup_feedback, context.preferences.system.ui_scale)

        for sx, sy, s_shape, s_col, s_rad in OVERLAY_STATE.extra_screen_markers:
            _draw_2d_marker(sx, sy, s_shape, s_col, radius=s_rad)

        # Respaldo de icono de cursor cuando corre un operador rápido (G/R/S/Shift+D) fuera de la barra T
        _draw_tool_cursor_icon_fallback(context, region)
        mode = getattr(getattr(context.scene, "sketch_snaps", None), "measure_display", "LIVE")
        _draw_measurement(context, OVERLAY_STATE, mode)

        if not OVERLAY_STATE.hover_visible or OVERLAY_STATE.current_pt is None:
            return

        if OVERLAY_STATE.start_pt is not None:
            s2d = view3d_utils.location_3d_to_region_2d(region, rv3d, OVERLAY_STATE.start_pt)
            if s2d is not None:
                _draw_2d_marker(s2d.x, s2d.y, "CIRCLE", (0.95, 0.95, 0.95, 0.9), radius=4.0)

        if OVERLAY_STATE.has_guide_pt and OVERLAY_STATE.guide_pt is not None:
            g2d = view3d_utils.location_3d_to_region_2d(region, rv3d, OVERLAY_STATE.guide_pt)
            if g2d is not None:
                _draw_2d_marker(g2d.x, g2d.y, "CIRCLE", (0.15, 0.95, 0.35, 0.85), radius=5.0)

        if OVERLAY_STATE.has_guide_pt2 and OVERLAY_STATE.guide_pt2 is not None:
            g2d_b = view3d_utils.location_3d_to_region_2d(region, rv3d, OVERLAY_STATE.guide_pt2)
            if g2d_b is not None:
                _draw_2d_marker(g2d_b.x, g2d_b.y, "CIRCLE", (0.15, 0.88, 1.0, 0.85), radius=5.0)

        p2d = view3d_utils.location_3d_to_region_2d(region, rv3d, OVERLAY_STATE.current_pt)
        if p2d is None:
            return

        kind = OVERLAY_STATE.snap_kind
        if kind in ("ENDPOINT", "ORIGIN", "CENTER"):
            _draw_2d_marker(p2d.x, p2d.y, "CIRCLE", SNAP_COLORS[kind], radius=6.5)
        elif kind == "PLANE":
            _draw_2d_marker(p2d.x, p2d.y, "CROSS", (.21,.88,1.,1.), radius=6.)
        elif kind in ("MIDPOINT", "ON_FACE", "FROM_POINT"):
            _draw_2d_marker(p2d.x, p2d.y, "DIAMOND", SNAP_COLORS[kind], radius=6.5)
        elif kind in ("ON_EDGE", "ON_GUIDE", "PERPENDICULAR", "EXTENSION"):
            _draw_2d_marker(p2d.x, p2d.y, "SQUARE", SNAP_COLORS[kind], radius=6.5)
        elif kind in ("INTERSECTION", "GUIDE_POINT"):
            _draw_2d_marker(p2d.x, p2d.y, "CROSS", SNAP_COLORS[kind], radius=7.0)

        texts = []
        # Rotation and tape already include the value in their inference label.
        duplicate = (mode == 'LIVE' and OVERLAY_STATE.label and OVERLAY_STATE.measurement[0] in {"Ángulo", "Distancia"}
                     and ("°" in OVERLAY_STATE.label or "(+" in OVERLAY_STATE.label
                          or "(Medir)" in OVERLAY_STATE.label))
        if OVERLAY_STATE.label and not duplicate:
            texts.append((OVERLAY_STATE.label, SNAP_COLORS.get(kind, (0.95, 0.95, 0.95, 0.95))))
        if texts:
            ui = context.preferences.system.ui_scale
            left, right, top = _measure_bounds(context)
            blf.size(0, 13 * ui)
            y = min(top-16*ui, max(18*ui*len(texts), p2d.y + 14*ui))
            def width(t):
                return blf.dimensions(0, t)[0]

            for txt, col in texts:
                txt = _fit_text(txt, right-left-12*ui, width)
                w = width(txt)
                x = p2d.x + 14*ui
                if x + w > right - 6*ui:
                    x = p2d.x - w - 14*ui
                blf.position(0, max(left+6*ui, min(x, right-w-6*ui)), y, 0.)
                blf.color(0, *col[:3], 1.)
                blf.draw(0, txt)
                y -= 18*ui
    finally:
        gpu.state.blend_set('NONE')


def register_overlay_handlers():
    cleanup_all_draw_handlers()
    h_view = bpy.types.SpaceView3D.draw_handler_add(
        _draw_view3d_post_view, (), 'WINDOW', 'POST_VIEW'
    )
    h_pixel = bpy.types.SpaceView3D.draw_handler_add(
        _draw_view3d_post_pixel, (), 'WINDOW', 'POST_PIXEL'
    )
    _HANDLERS.append((h_view, 'WINDOW'))
    _HANDLERS.append((h_pixel, 'WINDOW'))


def cleanup_all_draw_handlers():
    OVERLAY_STATE.clear()
    _CAD_WIRE_CACHE.clear()
    _DIM_TRI_CACHE.clear()
    _NATIVE_DIM_CACHE.clear()
    for handle, region_type in list(_HANDLERS):
        try:
            bpy.types.SpaceView3D.draw_handler_remove(handle, region_type)
        except ValueError:
            pass
    _HANDLERS.clear()
