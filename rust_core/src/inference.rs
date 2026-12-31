use glam::{DMat4, DVec2, DVec3, DVec4};
use pyo3::prelude::*;
use rstar::{RTree, RTreeObject, SelectionFunction, AABB};

use crate::faces::point_in_face_2d;
use crate::topology::{EdgeId, TopologicalGraph, VertexId, EPSILON};

/// Máscara de bits para tipos de Snap habilitados desde el Header de Blender
pub mod snap_flags {
    pub const ENDPOINT: u32 = 1 << 0;
    pub const MIDPOINT: u32 = 1 << 1;
    pub const ON_EDGE: u32 = 1 << 2;
    pub const ON_FACE: u32 = 1 << 3;
    pub const PERPENDICULAR: u32 = 1 << 4;
    pub const AXIS: u32 = 1 << 5;
    pub const GUIDES: u32 = 1 << 6;
    pub const EDIT_HIDDEN: u32 = 1 << 7;
}

#[derive(Debug, Clone)]
pub struct IndexedEdge {
    pub edge_id: EdgeId,
    pub v1_id: VertexId,
    pub v2_id: VertexId,
    pub p1: DVec3,
    pub p2: DVec3,
    pub curve_center: Option<DVec3>,
    envelope: AABB<[f64; 3]>,
}

impl IndexedEdge {
    pub fn new(
        edge_id: EdgeId,
        v1_id: VertexId,
        v2_id: VertexId,
        p1: DVec3,
        p2: DVec3,
        curve_center: Option<DVec3>,
    ) -> Self {
        let min = p1.min(p2);
        let max = p1.max(p2);
        Self {
            edge_id,
            v1_id,
            v2_id,
            p1,
            p2,
            curve_center,
            envelope: AABB::from_corners(min.to_array(), max.to_array()),
        }
    }
}

impl RTreeObject for IndexedEdge {
    type Envelope = AABB<[f64; 3]>;

    fn envelope(&self) -> Self::Envelope {
        self.envelope
    }
}

/// Índice espacial R-Tree reconstruido perezosamente cuando cambia la revisión del grafo
#[derive(Debug, Clone)]
pub struct SnapSpatialIndex {
    pub built_revision: u64,
    pub tree: RTree<IndexedEdge>,
    /// Centros únicos de Círculos, Polígonos y Arcos en espacio local
    pub curve_centers: Vec<DVec3>,
    /// Vértices aislados (0 aristas) si existieran
    pub isolated_vertices: Vec<(VertexId, DVec3)>,
}

impl SnapSpatialIndex {
    pub fn build(graph: &TopologicalGraph, revision: u64) -> Self {
        let mut items = Vec::with_capacity(graph.edges.len());
        let mut centers: Vec<DVec3> = Vec::new();

        for (&eid, edge) in &graph.edges {
            if (edge.flags & crate::topology::edge_flags::HIDDEN) != 0 {
                continue;
            }
            if let (Some(&p1), Some(&p2)) =
                (graph.vertices.get(&edge.v1), graph.vertices.get(&edge.v2))
            {
                items.push(IndexedEdge::new(
                    eid,
                    edge.v1,
                    edge.v2,
                    p1,
                    p2,
                    edge.curve_center,
                ));
                if let Some(cc) = edge.curve_center {
                    if !centers.iter().any(|&c| c.distance_squared(cc) <= 1e-8) {
                        centers.push(cc);
                    }
                }
            }
        }
        let tree = RTree::bulk_load(items);
        Self {
            built_revision: revision,
            tree,
            curve_centers: centers,
            isolated_vertices: Vec::new(),
        }
    }
}

/// Selector frustum-cono alrededor del rayo de cámara en espacio local
struct RayConeSelector {
    origin: DVec3,
    dir: DVec3,
    r0: f64,
    r_slope: f64,
}

impl SelectionFunction<IndexedEdge> for RayConeSelector {
    fn should_unpack_parent(&self, envelope: &AABB<[f64; 3]>) -> bool {
        let lower = DVec3::from_array(envelope.lower());
        let upper = DVec3::from_array(envelope.upper());
        let center = (lower + upper) * 0.5;
        let half_extents = (upper - lower) * 0.5;
        let box_radius = half_extents.length();

        let v = center - self.origin;
        let t = v.dot(self.dir).max(0.0);
        let closest_on_ray = self.origin + self.dir * t;
        let dist = (center - closest_on_ray).length();
        let cone_radius = self.r0 + t * self.r_slope;

        dist <= box_radius + cone_radius
    }

    fn should_unpack_leaf(&self, leaf: &IndexedEdge) -> bool {
        self.should_unpack_parent(&leaf.envelope)
    }
}

/// Resultado devuelto a Python en cada movimiento del mouse
#[pyclass(get_all)]
#[derive(Debug, Clone)]
pub struct SnapResult {
    pub valid: bool,
    pub world_pos: [f64; 3],
    /// "NONE", "ORIGIN", "ENDPOINT", "MIDPOINT", "CENTER", "GUIDE_POINT", "INTERSECTION",
    /// "PERPENDICULAR", "ON_EDGE", "ON_GUIDE", "FROM_POINT", "EXTENSION", "AXIS", "ON_FACE"
    pub snap_kind: String,
    /// 0 = ninguno, 1 = X (Rojo), 2 = Y (Verde), 3 = Z (Azul), 4 = Magenta (Extensión/Paralelo)
    pub axis: i32,
    pub has_guide_pt: bool,
    pub guide_pt: [f64; 3],
    pub has_guide_pt2: bool,
    pub guide_pt2: [f64; 3],
    pub guide_axis2: i32,
    pub has_edge_dir: bool,
    pub edge_p1: [f64; 3],
    pub edge_p2: [f64; 3],
    pub has_curve_center: bool,
    pub curve_center_world: [f64; 3],
    pub hit_existing_vertex: bool,
    pub label: String,
    /// Orthonormal world axes of the CAD face under the first rectangle click.
    pub rectangle_axes: Option<[[f64; 3]; 3]>,
}

impl Default for SnapResult {
    fn default() -> Self {
        Self {
            valid: false,
            world_pos: [0.0; 3],
            snap_kind: "NONE".to_string(),
            axis: 0,
            has_guide_pt: false,
            guide_pt: [0.0; 3],
            has_guide_pt2: false,
            guide_pt2: [0.0; 3],
            guide_axis2: 0,
            has_edge_dir: false,
            edge_p1: [0.0; 3],
            edge_p2: [0.0; 3],
            has_curve_center: false,
            curve_center_world: [0.0; 3],
            hit_existing_vertex: false,
            label: String::new(),
            rectangle_axes: None,
        }
    }
}

pub struct SnapQueryParams {
    pub ray_origin: DVec3,
    pub ray_dir: DVec3,
    pub view_proj: DMat4,
    pub model_matrix: DMat4,
    pub viewport: DVec2,
    pub mouse_px: DVec2,
    pub start_world: Option<DVec3>,
    pub locked_axis: i32,
    pub custom_axis_dir: Option<DVec3>,
    pub snap_mask: u32,
    pub snap_radius_px: f64,
    pub hover_refs: Vec<DVec3>,
}

#[derive(Debug, Clone, Copy)]
struct PointCandidate {
    world_pos: DVec3,
    px_dist: f64,
    kind: &'static str,
    label: &'static str,
    is_vertex: bool,
    edge_seg: Option<(DVec3, DVec3)>,
    curve_center: Option<DVec3>,
}

/// Proyecta un punto 3D en espacio mundo a coordenadas de píxel en la región de Blender
pub fn project_world_to_px(view_proj: &DMat4, viewport: DVec2, pt: DVec3) -> Option<DVec2> {
    let clip = *view_proj * DVec4::new(pt.x, pt.y, pt.z, 1.0);
    if clip.w <= 1e-6 {
        return None;
    }
    let ndc_x = clip.x / clip.w;
    let ndc_y = clip.y / clip.w;
    if ndc_x < -1.5 || ndc_x > 1.5 || ndc_y < -1.5 || ndc_y > 1.5 {
        return None;
    }
    Some(DVec2::new(
        (ndc_x * 0.5 + 0.5) * viewport.x,
        (ndc_y * 0.5 + 0.5) * viewport.y,
    ))
}

fn axis_unit_vec_from_frame(frame: &DMat4, axis: i32) -> Option<DVec3> {
    match axis {
        1 => {
            let v = frame.x_axis.truncate().normalize_or_zero();
            Some(if v.length_squared() > 0.5 { v } else { DVec3::X })
        }
        2 => {
            let v = frame.y_axis.truncate().normalize_or_zero();
            Some(if v.length_squared() > 0.5 { v } else { DVec3::Y })
        }
        3 => {
            let v = frame.z_axis.truncate().normalize_or_zero();
            Some(if v.length_squared() > 0.5 { v } else { DVec3::Z })
        }
        _ => None,
    }
}

fn axis_label(axis: i32) -> &'static str {
    match axis {
        1 => "On Red Axis (X)",
        2 => "On Green Axis (Y)",
        3 => "On Blue Axis (Z)",
        4 => "Dirección Bloqueada",
        -1 => "Plano Y+Z (Shift+X)",
        -2 => "Plano X+Z (Shift+Y)",
        -3 => "Plano X+Y (Shift+Z)",
        _ => "",
    }
}

fn plane_lock_normal(frame: &DMat4, locked_axis: i32) -> Option<DVec3> {
    match locked_axis {
        -1 => axis_unit_vec_from_frame(frame, 1),
        -2 => axis_unit_vec_from_frame(frame, 2),
        -3 => axis_unit_vec_from_frame(frame, 3),
        _ => None,
    }
}

fn resolve_locked_axis_dir(params: &SnapQueryParams) -> Option<(DVec3, i32)> {
    if let Some(cdir) = params.custom_axis_dir {
        let u = cdir.normalize_or_zero();
        if u.length_squared() > 0.5 {
            return Some((u, 4));
        }
    }
    axis_unit_vec_from_frame(&params.model_matrix, params.locked_axis)
        .map(|u| (u, params.locked_axis))
}

/// Punto más cercano sobre la recta infinita `line_orig + s * line_dir` respecto al rayo `ray_orig + t * ray_dir`
/// Devuelve `(s, punto_en_recta)`
fn closest_point_on_line_to_ray(
    line_orig: DVec3,
    line_dir: DVec3,
    ray_orig: DVec3,
    ray_dir: DVec3,
) -> Option<(f64, DVec3)> {
    let d1 = line_dir.normalize_or_zero();
    let d2 = ray_dir.normalize_or_zero();
    if d1.length_squared() < 0.5 || d2.length_squared() < 0.5 {
        return None;
    }
    let b = d1.dot(d2);
    let denom = 1.0 - b * b;
    // Rayo casi paralelo al eje
    if denom < 1e-5 {
        return None;
    }
    let r = line_orig - ray_orig;
    let c = d1.dot(r);
    let f = d2.dot(r);
    let s = (b * f - c) / denom;
    let t = (f - b * c) / denom;
    if t < 0.0 {
        return None;
    }
    Some((s, line_orig + d1 * s))
}

/// Punto más cercano sobre un segmento finito `a..b` respecto al rayo `ray_orig + t * ray_dir` (`t >= 0`)
fn closest_point_on_segment_to_ray(
    a: DVec3,
    b: DVec3,
    ray_orig: DVec3,
    ray_dir: DVec3,
) -> DVec3 {
    let d1 = b - a;
    let len_sq = d1.length_squared();
    if len_sq <= EPSILON * EPSILON {
        return a;
    }
    let d2 = ray_dir.normalize_or_zero();
    let r = a - ray_orig;
    let b_dot = d1.dot(d2);
    let c = d1.dot(r);
    let f = d2.dot(r);
    let denom = len_sq - b_dot * b_dot;

    let s = if denom.abs() < 1e-12 * len_sq {
        0.0
    } else {
        ((b_dot * f - c) / denom).clamp(0.0, 1.0)
    };
    let mut pt_seg = a + d1 * s;
    let t = (pt_seg - ray_orig).dot(d2);
    if t < 0.0 {
        // Si cae detrás de la cámara, proyectar el origen del rayo al segmento
        let s_orig = (-c / len_sq).clamp(0.0, 1.0);
        pt_seg = a + d1 * s_orig;
    }
    pt_seg
}

/// Intersección 3D aproximada (dentro de `tol`) entre una recta de eje `start + s * axis_dir` y un segmento `a..b`
fn intersect_axis_line_with_segment(
    start: DVec3,
    axis_dir: DVec3,
    a: DVec3,
    b: DVec3,
    tol: f64,
) -> Option<DVec3> {
    let seg = b - a;
    let seg_len_sq = seg.length_squared();
    if seg_len_sq <= EPSILON * EPSILON {
        return None;
    }
    let u = axis_dir.normalize_or_zero();
    let r = start - a;
    let b_dot = u.dot(seg);
    let c = u.dot(r);
    let f = seg.dot(r);
    let denom = seg_len_sq - b_dot * b_dot;
    if denom.abs() <= 1e-10 * seg_len_sq {
        return None;
    }
    let s = (b_dot * f - c * seg_len_sq) / denom;
    let t = (f - b_dot * c) / denom;
    if t < -1e-4 || t > 1.0 + 1e-4 {
        return None;
    }
    let t_c = t.clamp(0.0, 1.0);
    let p_axis = start + u * s;
    let p_seg = a + seg * t_c;
    if (p_axis - p_seg).length() <= tol {
        Some(p_seg)
    } else {
        None
    }
}

/// Intersección 3D exacta (dentro de `tol`) entre dos rectas infinitas `o1 + s*d1` y `o2 + t*d2`
fn intersect_two_lines_3d(
    o1: DVec3,
    d1: DVec3,
    o2: DVec3,
    d2: DVec3,
    tol: f64,
) -> Option<DVec3> {
    let u1 = d1.normalize_or_zero();
    let u2 = d2.normalize_or_zero();
    if u1.length_squared() < 0.5 || u2.length_squared() < 0.5 {
        return None;
    }
    let b = u1.dot(u2);
    let denom = 1.0 - b * b;
    if denom <= 1e-8 {
        return None;
    }
    let r = o1 - o2;
    let c = u1.dot(r);
    let f = u2.dot(r);
    let s = (b * f - c) / denom;
    let t = (f - b * c) / denom;
    let p1 = o1 + u1 * s;
    let p2 = o2 + u2 * t;
    if (p1 - p2).length() <= tol {
        Some((p1 + p2) * 0.5)
    } else {
        None
    }
}

/// Intersección 3D estrictamente interior entre dos segmentos `a1..b1` y `a2..b2`
fn intersect_two_segments_3d(
    a1: DVec3,
    b1: DVec3,
    a2: DVec3,
    b2: DVec3,
    tol: f64,
) -> Option<DVec3> {
    let d1 = b1 - a1;
    let d2 = b2 - a2;
    let l1_sq = d1.length_squared();
    let l2_sq = d2.length_squared();
    if l1_sq <= EPSILON * EPSILON || l2_sq <= EPSILON * EPSILON {
        return None;
    }
    let pt = intersect_two_lines_3d(a1, d1, a2, d2, tol)?;
    let t1 = (pt - a1).dot(d1) / l1_sq;
    let t2 = (pt - a2).dot(d2) / l2_sq;
    if (0.001..=0.999).contains(&t1) && (0.001..=0.999).contains(&t2) {
        Some(pt)
    } else {
        None
    }
}

pub struct SceneSnapTarget<'a> {
    pub graph: &'a TopologicalGraph,
    pub index: &'a SnapSpatialIndex,
    pub model_matrix: DMat4,
    /// `true` solo si pertenece a la instancia del modelo actualmente en edición (controla `hit_existing_vertex`)
    pub is_active_editable: bool,
}

/// Estima parámetros del cono espacial en espacio local de `model_matrix` para filtrar el R-Tree sin falsos negativos
fn build_local_ray_cone(params: &SnapQueryParams, model_matrix: DMat4) -> RayConeSelector {
    let inv_model = model_matrix.inverse();
    let origin_local = inv_model.transform_point3(params.ray_origin);
    let dir_local = inv_model
        .transform_vector3(params.ray_dir)
        .normalize_or_zero();

    // Estimar escala de píxel usando la inversa de MVP en dos profundidades NDC
    let mvp = params.view_proj * model_matrix;
    let inv_mvp = mvp.inverse();
    let margin_px = params.snap_radius_px * 2.5 + 8.0;

    let ndc_center = DVec2::new(
        (params.mouse_px.x / params.viewport.x.max(1.0)) * 2.0 - 1.0,
        (params.mouse_px.y / params.viewport.y.max(1.0)) * 2.0 - 1.0,
    );
    let ndc_offset = DVec2::new(
        ndc_center.x + (margin_px / params.viewport.x.max(1.0)) * 2.0,
        ndc_center.y + (margin_px / params.viewport.y.max(1.0)) * 2.0,
    );

    let unproj = |ndc: DVec2, z: f64| -> Option<DVec3> {
        let p = inv_mvp * DVec4::new(ndc.x, ndc.y, z, 1.0);
        if p.w.abs() > 1e-9 {
            Some(p.truncate() / p.w)
        } else {
            None
        }
    };

    if let (Some(c_near), Some(o_near), Some(c_mid), Some(o_mid)) = (
        unproj(ndc_center, -0.9),
        unproj(ndc_offset, -0.9),
        unproj(ndc_center, 0.2),
        unproj(ndc_offset, 0.2),
    ) {
        let r_near = (o_near - c_near).length();
        let r_mid = (o_mid - c_mid).length();
        let dist_step = (c_mid - c_near).length().max(1e-6);
        let slope = ((r_mid - r_near) / dist_step).max(0.0);
        RayConeSelector {
            origin: origin_local,
            dir: if dir_local.length_squared() > 0.5 {
                dir_local
            } else {
                DVec3::NEG_Z
            },
            r0: r_near + 0.05,
            r_slope: slope + 0.02,
        }
    } else {
        // Fallback conservador (desempaqueta todo si la matriz es degenerada)
        RayConeSelector {
            origin: origin_local,
            dir: DVec3::NEG_Z,
            r0: 1e9,
            r_slope: 1.0,
        }
    }
}

pub fn solve_snap_query(
    graph_and_index: Option<(&TopologicalGraph, &SnapSpatialIndex)>,
    params: &SnapQueryParams,
) -> SnapResult {
    if let Some((graph, index)) = graph_and_index {
        let single = [SceneSnapTarget {
            graph,
            index,
            model_matrix: params.model_matrix,
            is_active_editable: true,
        }];
        solve_snap_multi(&single, params)
    } else {
        solve_snap_multi(&[], params)
    }
}

pub fn solve_snap_multi(targets: &[SceneSnapTarget<'_>], params: &SnapQueryParams) -> SnapResult {
    solve_candidates(targets, params, false, None)
}

/// On hover and first click, find the frontmost CAD surface before ranking
/// magnets. While dragging, reuse the support plane chosen on press.
pub fn solve_rectangle(
    targets: &[SceneSnapTarget<'_>],
    mut p: SnapQueryParams,
    plane: Option<[[f64; 3]; 2]>,
) -> SnapResult {
    let mut support = plane.map(|[o, n]| (DVec3::from_array(o), DVec3::from_array(n).normalize_or_zero()));
    let mut axes = None;
    if support.is_none() && p.snap_mask & snap_flags::ON_FACE != 0 {
        let mut depth = f64::INFINITY;
        for target in targets {
            let m = target.model_matrix;
            let Some((t, face, hit)) = crate::operations::nearest_face_hit(
                target.graph, p.ray_origin, p.ray_dir, m,
            ) else {
                continue;
            };
            if t >= depth {
                continue;
            }
            let u = m.transform_vector3(face.basis_u).normalize_or_zero();
            // Tangent cross product also handles non-uniform scale and shear.
            let mut n = u.cross(m.transform_vector3(face.basis_v)).normalize_or_zero();
            if n.length_squared() < 0.9 {
                continue;
            }
            if n.dot(p.ray_dir) > 0. {
                n = -n;
            }
            depth = t;
            support = Some((m.transform_point3(hit), n));
            axes = Some([u.to_array(), n.cross(u).to_array(), n.to_array()]);
        }
    }
    p.start_world = None;
    p.locked_axis = 0;
    p.hover_refs.clear();
    p.snap_mask &= !snap_flags::ON_FACE;
    if p.snap_radius_px <= 0. {
        p.snap_mask = 0;
    }
    let candidates = if p.snap_mask == 0 { &[][..] } else { targets };
    let mut hit = solve_candidates(candidates, &p, true, support);
    if let Some((o, n)) = support {
        if hit.valid {
            let pos = DVec3::from_array(hit.world_pos);
            hit.world_pos = (pos - n * (pos - o).dot(n)).to_array();
        }
    }
    hit.rectangle_axes = axes;
    hit
}

fn solve_candidates(
    targets: &[SceneSnapTarget<'_>],
    params: &SnapQueryParams,
    rectangle: bool,
    support: Option<(DVec3, DVec3)>,
) -> SnapResult {
    let r_endpoint = params.snap_radius_px;
    let r_midpoint = if rectangle {
        r_endpoint * 0.8
    } else {
        (r_endpoint - 1.0).max(6.0)
    };
    let r_perp = params.snap_radius_px;
    let r_edge = if rectangle {
        r_endpoint * 0.5
    } else {
        (r_endpoint - 2.0).max(5.0)
    };
    let r_axis = (params.snap_radius_px * 0.75).clamp(7.0, 12.0);

    let is_same_as_start = |pt: DVec3| -> bool {
        if let Some(s) = params.start_world {
            (pt - s).length_squared() <= (EPSILON * 10.0) * (EPSILON * 10.0)
        } else {
            false
        }
    };
    // Test each candidate *before* updating best_*. An invisible endpoint
    // directly under the cursor must not displace a nearby coplanar endpoint.
    let reject_point = |pt: DVec3| -> bool {
        is_same_as_start(pt)
            || support.is_some_and(|(o, n)| (pt - o).dot(n).abs() > 10. * EPSILON)
    };

    let mut best_endpoint: Option<PointCandidate> = None;
    let mut best_guide_pt: Option<PointCandidate> = None;
    let mut best_intersection: Option<PointCandidate> = None;
    let mut best_center: Option<PointCandidate> = None;
    let mut best_midpoint: Option<PointCandidate> = None;
    let mut best_perp: Option<PointCandidate> = None;
    let mut best_on_edge: Option<(PointCandidate, DVec3, DVec3)> = None;
    let mut best_on_guide: Option<(PointCandidate, DVec3, DVec3)> = None;
    let mut candidate_world_edges: Vec<(DVec3, DVec3)> = Vec::new();
    let mut world_guide_lines: Vec<(DVec3, DVec3)> = Vec::new();
    let guides_enabled = (params.snap_mask & snap_flags::GUIDES) != 0;
    let ray_depth = |p: DVec3| -> f64 { (p - params.ray_origin).dot(params.ray_dir) };
    let is_better_px_or_depth = |d: f64, p: DVec3, b: &PointCandidate| -> bool {
        d < b.px_dist - 0.5
            || ((d - b.px_dist).abs() <= 0.5 && ray_depth(p) < ray_depth(b.world_pos) - 1e-5)
    };

    for target in targets {
        // 0. Centros de Círculos, Polígonos y Arcos (`CENTER`)
        if (params.snap_mask & snap_flags::ENDPOINT) != 0
            || (params.snap_mask & snap_flags::MIDPOINT) != 0
        {
            for &cc_loc in &target.index.curve_centers {
                let cc_w = target.model_matrix.transform_point3(cc_loc);
                if reject_point(cc_w) {
                    continue;
                }
                if let Some(px) = project_world_to_px(&params.view_proj, params.viewport, cc_w) {
                    let d = px.distance(params.mouse_px);
                    if d <= r_endpoint
                        && best_center
                            .as_ref()
                            .map_or(true, |b| is_better_px_or_depth(d, cc_w, b))
                    {
                        best_center = Some(PointCandidate {
                            world_pos: cc_w,
                            px_dist: d,
                            kind: "CENTER",
                            label: "Centro",
                            is_vertex: false,
                            edge_seg: None,
                            curve_center: Some(cc_w),
                        });
                    }
                }
            }
        }

        // 0b. Puntos Guía y Líneas Guía constructivas (`GUIDE_POINT` y `ON_GUIDE`)
        if guides_enabled {
            for gp in &target.graph.guide_points {
                let gp_w = target.model_matrix.transform_point3(gp.pos);
                if reject_point(gp_w) {
                    continue;
                }
                if let Some(px) = project_world_to_px(&params.view_proj, params.viewport, gp_w) {
                    let d = px.distance(params.mouse_px);
                    if d <= r_endpoint
                        && best_guide_pt
                            .as_ref()
                            .map_or(true, |b| is_better_px_or_depth(d, gp_w, b))
                    {
                        best_guide_pt = Some(PointCandidate {
                            world_pos: gp_w,
                            px_dist: d,
                            kind: "GUIDE_POINT",
                            label: "Punto Guía",
                            is_vertex: false,
                            edge_seg: None,
                            curve_center: None,
                        });
                    }
                }
            }

            for gl in &target.graph.guide_lines {
                let go_w = target.model_matrix.transform_point3(gl.origin);
                let gd_w = target
                    .model_matrix
                    .transform_vector3(gl.dir)
                    .normalize_or_zero();
                if gd_w.length_squared() < 0.5 {
                    continue;
                }
                world_guide_lines.push((go_w, gd_w));

                // Pie perpendicular desde `start_world` hacia la línea guía
                if (params.snap_mask & snap_flags::PERPENDICULAR) != 0 {
                    if let Some(start) = params.start_world {
                        let s_proj = (start - go_w).dot(gd_w);
                        let foot = go_w + gd_w * s_proj;
                        if (foot - start).length() > EPSILON * 10.0 {
                            if let Some(px) =
                                project_world_to_px(&params.view_proj, params.viewport, foot)
                            {
                                let d = px.distance(params.mouse_px);
                                if d <= r_perp && best_perp.as_ref().map_or(true, |b| d < b.px_dist)
                                {
                                    best_perp = Some(PointCandidate {
                                        world_pos: foot,
                                        px_dist: d,
                                        kind: "PERPENDICULAR",
                                        label: "Perpendicular a Guía",
                                        is_vertex: false,
                                        edge_seg: Some((go_w, go_w + gd_w)),
                                        curve_center: None,
                                    });
                                }
                            }
                        }
                    }
                }

                // Deslizar cursor sobre la línea guía (`ON_GUIDE`)
                if let Some((_, pt_gl)) =
                    closest_point_on_line_to_ray(go_w, gd_w, params.ray_origin, params.ray_dir)
                {
                    if !reject_point(pt_gl) {
                        if let Some(px) =
                            project_world_to_px(&params.view_proj, params.viewport, pt_gl)
                        {
                            let d = px.distance(params.mouse_px);
                            if d <= r_edge
                                && best_on_guide
                                    .as_ref()
                                    .map_or(true, |(b, _, _)| d < b.px_dist)
                            {
                                best_on_guide = Some((
                                    PointCandidate {
                                        world_pos: pt_gl,
                                        px_dist: d,
                                        kind: "ON_GUIDE",
                                        label: "En Guía",
                                        is_vertex: false,
                                        edge_seg: Some((go_w, go_w + gd_w)),
                                        curve_center: None,
                                    },
                                    go_w,
                                    gd_w,
                                ));
                            }
                        }
                    }
                }
            }
        }

        let selector = build_local_ray_cone(params, target.model_matrix);
        let include_hidden = target.is_active_editable && params.snap_mask & snap_flags::EDIT_HIDDEN != 0;
        for edge in target.index.tree.locate_with_selection_function(selector) {
            if rectangle && !include_hidden {
                use crate::topology::edge_flags;
                let flags = target.graph.edges[&edge.edge_id].flags;
                if flags & (edge_flags::USER_HIDDEN | edge_flags::SOFT) != 0 {
                    continue;
                }
            }
            let p1_w = target.model_matrix.transform_point3(edge.p1);
            let p2_w = target.model_matrix.transform_point3(edge.p2);
            if let Some((o, n)) = support {
                // Skip entire rear segments before forming pairwise intersections.
                let a = (p1_w - o).dot(n);
                let b = (p2_w - o).dot(n);
                if a.min(b) > 10. * EPSILON || a.max(b) < -10. * EPSILON {
                    continue;
                }
            }
            let cc_w = edge
                .curve_center
                .map(|c| target.model_matrix.transform_point3(c));
            candidate_world_edges.push((p1_w, p2_w));

            // 1. Endpoints (prioriza levemente vértices del modelo activo si están a igual distancia)
            if (params.snap_mask & snap_flags::ENDPOINT) != 0 {
                for &v_w in &[p1_w, p2_w] {
                    if reject_point(v_w) {
                        continue;
                    }
                    if let Some(px) = project_world_to_px(&params.view_proj, params.viewport, v_w) {
                        let d = px.distance(params.mouse_px);
                        if d <= r_endpoint {
                            let replace = best_endpoint.as_ref().map_or(true, |b| {
                                d < b.px_dist - 0.5
                                    || ((d - b.px_dist).abs() <= 0.5
                                        && ray_depth(v_w) < ray_depth(b.world_pos) - 1e-5)
                                    || ((d - b.px_dist).abs() <= 0.25
                                        && (ray_depth(v_w) - ray_depth(b.world_pos)).abs() <= 1e-5
                                        && target.is_active_editable
                                        && !b.is_vertex)
                            });
                            if replace {
                                best_endpoint = Some(PointCandidate {
                                    world_pos: v_w,
                                    px_dist: d,
                                    kind: "ENDPOINT",
                                    label: "Endpoint",
                                    is_vertex: target.is_active_editable,
                                    edge_seg: Some((p1_w, p2_w)),
                                    curve_center: cc_w,
                                });
                            } else if let Some(b) = best_endpoint.as_mut() {
                                if b.world_pos.distance_squared(v_w) <= 1e-8 {
                                    if b.curve_center.is_none() && cc_w.is_some() {
                                        b.curve_center = cc_w;
                                    }
                                    // Si hay varias aristas en ese vértice y tenemos start_world, preferir la más alineada al movimiento
                                    if let (Some(start), Some((ba, bb))) = (params.start_world, b.edge_seg) {
                                        let move_dir = (v_w - start).normalize_or_zero();
                                        if move_dir.length_squared() > 0.5 {
                                            let old_align = (bb - ba).normalize_or_zero().dot(move_dir).abs();
                                            let new_align = (p2_w - p1_w).normalize_or_zero().dot(move_dir).abs();
                                            if new_align > old_align + 1e-3 {
                                                b.edge_seg = Some((p1_w, p2_w));
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // 2. Midpoint
            if (params.snap_mask & snap_flags::MIDPOINT) != 0 {
                let mid_w = (p1_w + p2_w) * 0.5;
                if !reject_point(mid_w) {
                    if let Some(px) = project_world_to_px(&params.view_proj, params.viewport, mid_w)
                    {
                        let d = px.distance(params.mouse_px);
                        if d <= r_midpoint
                            && best_midpoint
                                .as_ref()
                                .map_or(true, |b| is_better_px_or_depth(d, mid_w, b))
                        {
                            best_midpoint = Some(PointCandidate {
                                world_pos: mid_w,
                                px_dist: d,
                                kind: "MIDPOINT",
                                label: "Midpoint",
                                is_vertex: false,
                                edge_seg: Some((p1_w, p2_w)),
                                curve_center: cc_w,
                            });
                        }
                    }
                }
            }

            // 3. Perpendicular desde start_world hacia esta arista
            if (params.snap_mask & snap_flags::PERPENDICULAR) != 0 {
                if let Some(start) = params.start_world {
                    let ab = p2_w - p1_w;
                    let ab_len_sq = ab.length_squared();
                    if ab_len_sq > EPSILON * EPSILON {
                        let t = (start - p1_w).dot(ab) / ab_len_sq;
                        if t > 0.01 && t < 0.99 {
                            let foot = p1_w + ab * t;
                            if (foot - start).length() > EPSILON * 10.0 {
                                if let Some(px) =
                                    project_world_to_px(&params.view_proj, params.viewport, foot)
                                {
                                    let d = px.distance(params.mouse_px);
                                    if d <= r_perp
                                        && best_perp.as_ref().map_or(true, |b| d < b.px_dist)
                                    {
                                        best_perp = Some(PointCandidate {
                                            world_pos: foot,
                                            px_dist: d,
                                            kind: "PERPENDICULAR",
                                            label: "Perpendicular",
                                            is_vertex: false,
                                            edge_seg: Some((p1_w, p2_w)),
                                            curve_center: cc_w,
                                        });
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // 4. On Edge
            if (params.snap_mask & snap_flags::ON_EDGE) != 0 {
                let pt_edge = closest_point_on_segment_to_ray(
                    p1_w,
                    p2_w,
                    params.ray_origin,
                    params.ray_dir,
                );
                if !reject_point(pt_edge) {
                    if let Some(px) =
                        project_world_to_px(&params.view_proj, params.viewport, pt_edge)
                    {
                        let d = px.distance(params.mouse_px);
                        if d <= r_edge
                            && best_on_edge
                                .as_ref()
                                .map_or(true, |(b, _, _)| d < b.px_dist)
                        {
                            best_on_edge = Some((
                                PointCandidate {
                                    world_pos: pt_edge,
                                    px_dist: d,
                                    kind: "ON_EDGE",
                                    label: "On Edge",
                                    is_vertex: false,
                                    edge_seg: Some((p1_w, p2_w)),
                                    curve_center: cc_w,
                                },
                                p1_w,
                                p2_w,
                            ));
                        }
                    }
                }
            }
        }
    }

    // Intersecciones 3D: Guía × Guía, Guía × Arista y Arista × Arista (`INTERSECTION`)
    let mut consider_intersection = |ix: DVec3| {
        if reject_point(ix) {
            return;
        }
        if let Some(px) = project_world_to_px(&params.view_proj, params.viewport, ix) {
            let d = px.distance(params.mouse_px);
            if d <= r_endpoint && best_intersection.as_ref().map_or(true, |b| d < b.px_dist) {
                best_intersection = Some(PointCandidate {
                    world_pos: ix,
                    px_dist: d,
                    kind: "INTERSECTION",
                    label: "Intersección",
                    is_vertex: false,
                    edge_seg: None,
                    curve_center: None,
                });
            }
        }
    };

    if guides_enabled && !world_guide_lines.is_empty() {
        for i in 0..world_guide_lines.len() {
            let (o1, d1) = world_guide_lines[i];
            for &(o2, d2) in &world_guide_lines[(i + 1)..] {
                if let Some(ix) = intersect_two_lines_3d(o1, d1, o2, d2, 1e-4) {
                    consider_intersection(ix);
                }
            }
            for &(ea, eb) in &candidate_world_edges {
                if let Some(ix) = intersect_axis_line_with_segment(o1, d1, ea, eb, 1e-4) {
                    consider_intersection(ix);
                }
            }
        }
    }

    if (params.snap_mask & snap_flags::ENDPOINT) != 0 && candidate_world_edges.len() <= 64 {
        for i in 0..candidate_world_edges.len() {
            let (a1, b1) = candidate_world_edges[i];
            for &(a2, b2) in &candidate_world_edges[(i + 1)..] {
                if let Some(ix) = intersect_two_segments_3d(a1, b1, a2, b2, 1e-4) {
                    consider_intersection(ix);
                }
            }
        }
    }

    // Snap al Origen (0, 0, 0) si Endpoint está activo y no hay un Endpoint real encima
    if (params.snap_mask & snap_flags::ENDPOINT) != 0 && best_endpoint.is_none() {
        let origin_w = params.model_matrix.transform_point3(DVec3::ZERO);
        if !reject_point(origin_w) {
            if let Some(px) = project_world_to_px(&params.view_proj, params.viewport, origin_w) {
                let d = px.distance(params.mouse_px);
                if d <= r_endpoint * 0.85 {
                    best_endpoint = Some(PointCandidate {
                        world_pos: origin_w,
                        px_dist: d,
                        kind: "ORIGIN",
                        label: "Origin",
                        is_vertex: false,
                        edge_seg: None,
                        curve_center: None,
                    });
                }
            }
        }
    }

    let make_from_cand = |cand: PointCandidate, axis: i32| -> SnapResult {
        let (has_edge_dir, edge_p1, edge_p2) = match cand.edge_seg {
            Some((a, b)) => (true, a.to_array(), b.to_array()),
            None => (false, [0.0; 3], [0.0; 3]),
        };
        let (has_curve_center, curve_center_world) = match cand.curve_center {
            Some(c) => (true, c.to_array()),
            None => (false, [0.0; 3]),
        };
        SnapResult {
            valid: true,
            world_pos: cand.world_pos.to_array(),
            snap_kind: cand.kind.to_string(),
            axis,
            has_edge_dir,
            edge_p1,
            edge_p2,
            has_curve_center,
            curve_center_world,
            hit_existing_vertex: cand.is_vertex,
            label: cand.label.to_string(),
            ..SnapResult::default()
        }
    };

    // Combinar los candidatos puntuales prioritarios (`ENDPOINT`, `GUIDE_POINT`, `INTERSECTION`, `CENTER`)
    let mut top_point: Option<PointCandidate> = None;
    for cand_opt in [best_endpoint, best_guide_pt, best_intersection, best_center] {
        if let Some(c) = cand_opt {
            let replace = match &top_point {
                None => true,
                Some(prev) => {
                    if prev.kind == "ENDPOINT" && c.kind != "ENDPOINT" {
                        c.px_dist + 2.0 < prev.px_dist
                    } else if c.kind == "ENDPOINT" && prev.kind != "ENDPOINT" {
                        c.px_dist <= prev.px_dist + 2.0
                    } else {
                        c.px_dist < prev.px_dist
                    }
                }
            };
            if replace {
                top_point = Some(c);
            }
        }
    }

    let axis_unit_vec = |ax: i32| -> Option<DVec3> {
        axis_unit_vec_from_frame(&params.model_matrix, ax)
    };
    let infer_axis = |start_opt: Option<DVec3>, target: DVec3| -> i32 {
        infer_aligned_axis_in_frame(&params.model_matrix, start_opt, target)
    };

    if rectangle {
        // Prefer exact points, but never jump several pixels off a closer edge.
        let mut best = top_point;
        for item in [best_midpoint, best_on_edge.map(|e| e.0), best_on_guide.map(|g| g.0)]
            .into_iter()
            .flatten()
        {
            if best.as_ref().map_or(true, |b| item.px_dist + 1.5 < b.px_dist) {
                best = Some(item);
            }
        }
        if let Some(candidate) = best {
            return make_from_cand(candidate, 0);
        }
        if let Some((origin, normal)) = support {
            let denom = normal.dot(params.ray_dir);
            if denom.abs() < 1e-6 {
                return SnapResult::default();
            }
            let t = (origin - params.ray_origin).dot(normal) / denom;
            if !t.is_finite() || t < 0. {
                return SnapResult::default();
            }
            return SnapResult {
                valid: true,
                world_pos: (params.ray_origin + params.ray_dir * t).to_array(),
                snap_kind: "ON_FACE".into(),
                label: "Sobre cara".into(),
                ..Default::default()
            };
        }
        // No face or magnet at the first click. Use the usual free-plane fallback.
    }

    // =========================================================================
    // CASO A0: Plano 2D bloqueado (`Shift + X/Y/Z` estilo Blender: `-1` = YZ, `-2` = XZ, `-3` = XY)
    // =========================================================================
    if let (Some(start), Some(p_norm)) = (
        params.start_world,
        plane_lock_normal(&params.model_matrix, params.locked_axis),
    )
    {
        let excluded_ax = -params.locked_axis; // 1 (X), 2 (Y) o 3 (Z)

        // 1. Proyección ortogonal de cualquier punto de referencia sobre el plano bloqueado
        if let Some(ref_cand) = top_point.as_ref().or(best_midpoint.as_ref()) {
            let dist_n = (ref_cand.world_pos - start).dot(p_norm);
            let projected = ref_cand.world_pos - p_norm * dist_n;
            let on_plane_directly = dist_n.abs() <= EPSILON * 10.0;
            return SnapResult {
                valid: true,
                world_pos: projected.to_array(),
                snap_kind: ref_cand.kind.to_string(),
                axis: params.locked_axis,
                has_guide_pt: !on_plane_directly,
                guide_pt: ref_cand.world_pos.to_array(),
                guide_axis2: excluded_ax,
                hit_existing_vertex: on_plane_directly && ref_cand.is_vertex,
                label: if on_plane_directly {
                    format!("{} ({})", ref_cand.label, axis_label(params.locked_axis))
                } else {
                    format!("Proyectado de {} ({})", ref_cand.label, axis_label(params.locked_axis))
                },
                ..SnapResult::default()
            };
        }

        // 2. Si apunta a una arista: intersección con el plano bloqueado o proyección sobre el plano
        if let Some((e_cand, a_w, b_w)) = &best_on_edge {
            let ab = *b_w - *a_w;
            let denom_e = ab.dot(p_norm);
            if denom_e.abs() > 1e-6 {
                let s = (start - *a_w).dot(p_norm) / denom_e;
                if (-0.02..=1.02).contains(&s) {
                    let ix_pt = *a_w + ab * s.clamp(0.0, 1.0);
                    if let Some(px) = project_world_to_px(&params.view_proj, params.viewport, ix_pt)
                    {
                        if px.distance(params.mouse_px) <= r_endpoint {
                            return SnapResult {
                                valid: true,
                                world_pos: ix_pt.to_array(),
                                snap_kind: "INTERSECTION".to_string(),
                                axis: params.locked_axis,
                                label: format!("Intersección ({})", axis_label(params.locked_axis)),
                                ..SnapResult::default()
                            };
                        }
                    }
                }
            }
            let dist_n = (e_cand.world_pos - start).dot(p_norm);
            let proj_e = e_cand.world_pos - p_norm * dist_n;
            return SnapResult {
                valid: true,
                world_pos: proj_e.to_array(),
                snap_kind: "ON_EDGE".to_string(),
                axis: params.locked_axis,
                has_guide_pt: dist_n.abs() > EPSILON * 10.0,
                guide_pt: e_cand.world_pos.to_array(),
                guide_axis2: excluded_ax,
                label: format!("En Arista ({})", axis_label(params.locked_axis)),
                ..SnapResult::default()
            };
        }

        // 3. Intersección directa del rayo del mouse con el plano bloqueado (con inferencia magnética a los 2 ejes del plano)
        let denom_r = params.ray_dir.dot(p_norm);
        if denom_r.abs() > 1e-6 {
            let t = (start - params.ray_origin).dot(p_norm) / denom_r;
            if t > 0.0 || params.view_proj.w_axis.w > 0.5 {
                let mut pt_plane = params.ray_origin + params.ray_dir * t;
                // Imán suave a cualquiera de los dos ejes permitidos dentro del plano
                let r_axis = (params.snap_radius_px * 0.7).max(6.0);
                if (params.snap_mask & snap_flags::AXIS) != 0 {
                    for ax_in in [1, 2, 3] {
                        if ax_in == excluded_ax {
                            continue;
                        }
                        if let Some(u_in) = axis_unit_vec(ax_in) {
                            let s_in = (pt_plane - start).dot(u_in);
                            let cand_ax_pt = start + u_in * s_in;
                            if let Some(px) =
                                project_world_to_px(&params.view_proj, params.viewport, cand_ax_pt)
                            {
                                if px.distance(params.mouse_px) <= r_axis {
                                    pt_plane = cand_ax_pt;
                                    break;
                                }
                            }
                        }
                    }
                }
                return SnapResult {
                    valid: true,
                    world_pos: pt_plane.to_array(),
                    snap_kind: "AXIS".to_string(),
                    axis: params.locked_axis,
                    label: axis_label(params.locked_axis).to_string(),
                    ..SnapResult::default()
                };
            }
        }
    }

    // =========================================================================
    // CASO A: Eje bloqueado explícitamente (X/Y/Z / Flechas / Shift / Diagonal / Arista) con start_world
    // =========================================================================
    if let (Some(start), Some((u_axis, eff_ax_code))) =
        (params.start_world, resolve_locked_axis_dir(params))
    {
        // 1. Si el cursor apunta a un punto de referencia, proyectarlo ortogonalmente sobre el eje bloqueado
        if let Some(ref_cand) = top_point.as_ref().or(best_midpoint.as_ref()) {
            let s = (ref_cand.world_pos - start).dot(u_axis);
            let projected = start + u_axis * s;
            let on_axis_directly = (projected - ref_cand.world_pos).length() <= EPSILON * 10.0;
            return SnapResult {
                valid: true,
                world_pos: projected.to_array(),
                snap_kind: ref_cand.kind.to_string(),
                axis: eff_ax_code,
                has_guide_pt: !on_axis_directly,
                guide_pt: ref_cand.world_pos.to_array(),
                hit_existing_vertex: on_axis_directly && ref_cand.is_vertex,
                label: if on_axis_directly {
                    ref_cand.label.to_string()
                } else {
                    format!("From {} ({})", ref_cand.label, axis_label(eff_ax_code))
                },
                ..SnapResult::default()
            };
        }

        // 2. Intersección del eje bloqueado con una arista o línea guía bajo el cursor
        if let Some((_, a_w, b_w)) = &best_on_edge {
            let cam_dist = (a_w - params.ray_origin).length().max(1.0);
            if let Some(ix_pt) =
                intersect_axis_line_with_segment(start, u_axis, *a_w, *b_w, cam_dist * 0.05)
            {
                return SnapResult {
                    valid: true,
                    world_pos: ix_pt.to_array(),
                    snap_kind: "INTERSECTION".to_string(),
                    axis: eff_ax_code,
                    label: format!("Intersección ({})", axis_label(eff_ax_code)),
                    ..SnapResult::default()
                };
            }
        }
        if let Some((_, go_w, gd_w)) = &best_on_guide {
            let cam_dist = (go_w - params.ray_origin).length().max(1.0);
            if let Some(ix_pt) = intersect_two_lines_3d(start, u_axis, *go_w, *gd_w, cam_dist * 0.05)
            {
                return SnapResult {
                    valid: true,
                    world_pos: ix_pt.to_array(),
                    snap_kind: "INTERSECTION".to_string(),
                    axis: eff_ax_code,
                    label: format!("En Guía ({})", axis_label(eff_ax_code)),
                    ..SnapResult::default()
                };
            }
        }

        // 3. Proyección pura del rayo del mouse sobre la recta del eje bloqueado
        if let Some((_, axis_pt)) =
            closest_point_on_line_to_ray(start, u_axis, params.ray_origin, params.ray_dir)
        {
            return SnapResult {
                valid: true,
                world_pos: axis_pt.to_array(),
                snap_kind: "AXIS".to_string(),
                axis: eff_ax_code,
                label: axis_label(eff_ax_code).to_string(),
                ..SnapResult::default()
            };
        }
    }

    // =========================================================================
    // CASO B: Sin eje bloqueado -> Jerarquía estricta de Snaps puntuales / cruces
    // =========================================================================
    if let Some(cand) = top_point.or(best_midpoint).or(best_perp) {
        let inferred_axis = infer_axis(params.start_world, cand.world_pos);
        return make_from_cand(cand, inferred_axis);
    }

    // Doble Inferencia: Cruce de ejes entre `start_world` + `hover_ref` o entre `hover_refs[0]` + `hover_refs[1]`
    if (params.snap_mask & snap_flags::AXIS) != 0 && !params.hover_refs.is_empty() {
        // 1) `start_world` (eje a) × `hover_ref` (eje b)
        if let Some(start) = params.start_world {
            for &href in &params.hover_refs {
                if href.distance_squared(start) <= 1e-6 {
                    continue;
                }
                for ax_a in [1, 2, 3] {
                    let ua = axis_unit_vec(ax_a).unwrap();
                    for ax_b in [1, 2, 3] {
                        if ax_a == ax_b {
                            continue;
                        }
                        let ub = axis_unit_vec(ax_b).unwrap();
                        if let Some(ix) = intersect_two_lines_3d(start, ua, href, ub, 1e-4) {
                            if !is_same_as_start(ix) {
                                if let Some(px) =
                                    project_world_to_px(&params.view_proj, params.viewport, ix)
                                {
                                    if px.distance(params.mouse_px) <= r_endpoint {
                                        return SnapResult {
                                            valid: true,
                                            world_pos: ix.to_array(),
                                            snap_kind: "FROM_POINT".to_string(),
                                            axis: ax_a,
                                            has_guide_pt: true,
                                            guide_pt: href.to_array(),
                                            guide_axis2: ax_b,
                                            label: format!(
                                                "Alineado con Punto ({})",
                                                axis_label(ax_a)
                                            ),
                                            ..SnapResult::default()
                                        };
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // 2) `hover_refs[0]` (eje a) × `hover_refs[1]` (eje b) (p.ej. antes del primer clic!)
        if params.hover_refs.len() >= 2 {
            let r1 = params.hover_refs[0];
            let r2 = params.hover_refs[1];
            if r1.distance_squared(r2) > 1e-6 {
                for ax_a in [1, 2, 3] {
                    let ua = axis_unit_vec(ax_a).unwrap();
                    for ax_b in [1, 2, 3] {
                        if ax_a == ax_b {
                            continue;
                        }
                        let ub = axis_unit_vec(ax_b).unwrap();
                        if let Some(ix) = intersect_two_lines_3d(r1, ua, r2, ub, 1e-4) {
                            if !is_same_as_start(ix) {
                                if let Some(px) =
                                    project_world_to_px(&params.view_proj, params.viewport, ix)
                                {
                                    if px.distance(params.mouse_px) <= r_endpoint {
                                        return SnapResult {
                                            valid: true,
                                            world_pos: ix.to_array(),
                                            snap_kind: "FROM_POINT".to_string(),
                                            axis: ax_a,
                                            has_guide_pt: true,
                                            guide_pt: r1.to_array(),
                                            has_guide_pt2: true,
                                            guide_pt2: r2.to_array(),
                                            guide_axis2: ax_b,
                                            label: "Doble Alineación".to_string(),
                                            ..SnapResult::default()
                                        };
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // Si hay snap On Edge, comprobar cruces con ejes desde `start_world` o desde `hover_refs`
    if let Some((edge_cand, a_w, b_w)) = best_on_edge {
        if (params.snap_mask & snap_flags::AXIS) != 0 {
            let mut ref_origins: Vec<(DVec3, bool)> = Vec::new();
            if let Some(s) = params.start_world {
                ref_origins.push((s, false));
            }
            for &hr in &params.hover_refs {
                ref_origins.push((hr, true));
            }
            for (orig, is_hover_ref) in ref_origins {
                for ax in [1, 2, 3] {
                    let u = axis_unit_vec(ax).unwrap();
                    if let Some(ix_pt) = intersect_axis_line_with_segment(orig, u, a_w, b_w, 1e-4) {
                        if !is_same_as_start(ix_pt) {
                            if let Some(px) =
                                project_world_to_px(&params.view_proj, params.viewport, ix_pt)
                            {
                                if px.distance(params.mouse_px) <= r_endpoint {
                                    return SnapResult {
                                        valid: true,
                                        world_pos: ix_pt.to_array(),
                                        snap_kind: "ON_EDGE".to_string(),
                                        axis: if is_hover_ref { 0 } else { ax },
                                        has_guide_pt: is_hover_ref,
                                        guide_pt: if is_hover_ref { orig.to_array() } else { [0.0; 3] },
                                        guide_axis2: if is_hover_ref { ax } else { 0 },
                                        has_edge_dir: true,
                                        edge_p1: a_w.to_array(),
                                        edge_p2: b_w.to_array(),
                                        label: format!("On Edge ({})", axis_label(ax)),
                                        ..SnapResult::default()
                                    };
                                }
                            }
                        }
                    }
                }
            }
        }

        let inferred_axis = infer_axis(params.start_world, edge_cand.world_pos);
        return make_from_cand(edge_cand, inferred_axis);
    }

    // Si hay snap `ON_GUIDE` (sobre línea guía constructiva)
    if let Some((guide_cand, go_w, gd_w)) = best_on_guide {
        if let Some(start) = params.start_world {
            if (params.snap_mask & snap_flags::AXIS) != 0 {
                for ax in [1, 2, 3] {
                    let u = axis_unit_vec(ax).unwrap();
                    if let Some(ix_pt) = intersect_two_lines_3d(start, u, go_w, gd_w, 1e-4) {
                        if let Some(px) =
                            project_world_to_px(&params.view_proj, params.viewport, ix_pt)
                        {
                            if px.distance(params.mouse_px) <= r_endpoint {
                                return SnapResult {
                                    valid: true,
                                    world_pos: ix_pt.to_array(),
                                    snap_kind: "ON_GUIDE".to_string(),
                                    axis: ax,
                                    has_edge_dir: true,
                                    edge_p1: go_w.to_array(),
                                    edge_p2: (go_w + gd_w).to_array(),
                                    label: format!("En Guía ({})", axis_label(ax)),
                                    ..SnapResult::default()
                                };
                            }
                        }
                    }
                }
            }
        }
        let inferred_axis = infer_axis(params.start_world, guide_cand.world_pos);
        return make_from_cand(guide_cand, inferred_axis);
    }

    // =========================================================================
    // CASO C: Inferencia magnética a Ejes X/Y/Z, Alineación Remota (`hover_refs`) y Extensión de Arista
    // =========================================================================
    if let Some(start) = params.start_world {
        if (params.snap_mask & snap_flags::AXIS) != 0 {
            let start_px_opt = project_world_to_px(&params.view_proj, params.viewport, start);
            let moved_enough = start_px_opt
                .map(|spx| spx.distance(params.mouse_px) > 6.0)
                .unwrap_or(true);

            if moved_enough {
                let mut best_axis: Option<(i32, DVec3, f64)> = None;
                for ax in [1, 2, 3] {
                    let u = axis_unit_vec(ax).unwrap();
                    if params.ray_dir.dot(u).abs() > 0.985 {
                        continue;
                    }
                    if let Some((s, q_world)) =
                        closest_point_on_line_to_ray(start, u, params.ray_origin, params.ray_dir)
                    {
                        if s.abs() <= EPSILON * 10.0 {
                            continue;
                        }
                        if let Some(q_px) =
                            project_world_to_px(&params.view_proj, params.viewport, q_world)
                        {
                            if let Some(s_px) = start_px_opt {
                                let mouse_vec = params.mouse_px - s_px;
                                let q_vec = q_px - s_px;
                                if mouse_vec.dot(q_vec) <= 0.0 {
                                    continue;
                                }
                            }
                            let d_px = q_px.distance(params.mouse_px);
                            if d_px <= r_axis
                                && best_axis.as_ref().map_or(true, |&(_, _, bd)| d_px < bd)
                            {
                                best_axis = Some((ax, q_world, d_px));
                            }
                        }
                    }
                }

                if let Some((ax, q_world, _)) = best_axis {
                    let u = axis_unit_vec(ax).unwrap();
                    for &(a_w, b_w) in &candidate_world_edges {
                        if let Some(ix_pt) =
                            intersect_axis_line_with_segment(start, u, a_w, b_w, 1e-4)
                        {
                            if let Some(ix_px) =
                                project_world_to_px(&params.view_proj, params.viewport, ix_pt)
                            {
                                if ix_px.distance(params.mouse_px) <= r_endpoint {
                                    return SnapResult {
                                        valid: true,
                                        world_pos: ix_pt.to_array(),
                                        snap_kind: "ON_EDGE".to_string(),
                                        axis: ax,
                                        label: format!("On Edge ({})", axis_label(ax)),
                                        ..SnapResult::default()
                                    };
                                }
                            }
                        }
                    }

                    for &(go_w, gd_w) in &world_guide_lines {
                        if let Some(ix_pt) = intersect_two_lines_3d(start, u, go_w, gd_w, 1e-4) {
                            if let Some(ix_px) =
                                project_world_to_px(&params.view_proj, params.viewport, ix_pt)
                            {
                                if ix_px.distance(params.mouse_px) <= r_endpoint {
                                    return SnapResult {
                                        valid: true,
                                        world_pos: ix_pt.to_array(),
                                        snap_kind: "ON_GUIDE".to_string(),
                                        axis: ax,
                                        label: format!("En Guía ({})", axis_label(ax)),
                                        ..SnapResult::default()
                                    };
                                }
                            }
                        }
                    }

                    return SnapResult {
                        valid: true,
                        world_pos: q_world.to_array(),
                        snap_kind: "AXIS".to_string(),
                        axis: ax,
                        label: axis_label(ax).to_string(),
                        ..SnapResult::default()
                    };
                }
            }
        }
    }

    // Caso C2: Inferencia de Alineación Remota ("Desde Punto" — `hover_refs`)
    if (params.snap_mask & snap_flags::AXIS) != 0 && !params.hover_refs.is_empty() {
        let mut best_from_pt: Option<(DVec3, DVec3, i32, f64)> = None;
        for &href in &params.hover_refs {
            let href_px = project_world_to_px(&params.view_proj, params.viewport, href);
            if href_px.map_or(false, |p| p.distance(params.mouse_px) <= r_endpoint) {
                continue;
            }
            for ax in [1, 2, 3] {
                let u = axis_unit_vec(ax).unwrap();
                if params.ray_dir.dot(u).abs() > 0.985 {
                    continue;
                }
                if let Some((s, q_w)) =
                    closest_point_on_line_to_ray(href, u, params.ray_origin, params.ray_dir)
                {
                    if s.abs() <= EPSILON * 10.0 || is_same_as_start(q_w) {
                        continue;
                    }
                    if let Some(q_px) = project_world_to_px(&params.view_proj, params.viewport, q_w)
                    {
                        let d_px = q_px.distance(params.mouse_px);
                        if d_px <= r_axis
                            && best_from_pt.as_ref().map_or(true, |&(_, _, _, bd)| d_px < bd)
                        {
                            best_from_pt = Some((q_w, href, ax, d_px));
                        }
                    }
                }
            }
        }

        if let Some((q_w, href, ax, _)) = best_from_pt {
            return SnapResult {
                valid: true,
                world_pos: q_w.to_array(),
                snap_kind: "FROM_POINT".to_string(),
                axis: infer_axis(params.start_world, q_w),
                has_guide_pt: true,
                guide_pt: href.to_array(),
                guide_axis2: ax,
                label: format!("Desde Punto ({})", axis_label(ax)),
                ..SnapResult::default()
            };
        }
    }

    // Caso C3: Inferencia de Extensión colineal de aristas existentes (`EXTENSION` en Magenta)
    if !rectangle && (params.snap_mask & snap_flags::ON_EDGE) != 0 {
        let mut ext_source_edges: Vec<(DVec3, DVec3)> = candidate_world_edges.clone();
        for target in targets {
            if target.graph.edges.len() <= 512 {
                for e in target.graph.edges.values() {
                    if (e.flags & crate::topology::edge_flags::HIDDEN) != 0 {
                        continue;
                    }
                    let a_w = target.model_matrix.transform_point3(target.graph.vertices[&e.v1]);
                    let b_w = target.model_matrix.transform_point3(target.graph.vertices[&e.v2]);
                    ext_source_edges.push((a_w, b_w));
                }
            }
        }

        let mut best_ext: Option<(DVec3, DVec3, f64)> = None;
        for &(a_w, b_w) in &ext_source_edges {
            let ab = b_w - a_w;
            let len = ab.length();
            if len <= EPSILON * 10.0 {
                continue;
            }
            let dir = ab / len;
            if params.ray_dir.dot(dir).abs() > 0.985 {
                continue;
            }
            if let Some((s, q_w)) =
                closest_point_on_line_to_ray(a_w, dir, params.ray_origin, params.ray_dir)
            {
                let max_span = (len * 6.0).max(12.0);
                let is_ext_before = s < -EPSILON * 10.0 && s >= -max_span;
                let is_ext_after = s > len + EPSILON * 10.0 && s <= len + max_span;
                if (is_ext_before || is_ext_after) && !is_same_as_start(q_w) {
                    let anchor_end = if is_ext_before { a_w } else { b_w };
                    if let Some(q_px) = project_world_to_px(&params.view_proj, params.viewport, q_w)
                    {
                        let d_px = q_px.distance(params.mouse_px);
                        if d_px <= r_axis
                            && best_ext.as_ref().map_or(true, |&(_, _, bd)| d_px < bd)
                        {
                            best_ext = Some((q_w, anchor_end, d_px));
                        }
                    }
                }
            }
        }

        if let Some((q_w, anchor_end, _)) = best_ext {
            return SnapResult {
                valid: true,
                world_pos: q_w.to_array(),
                snap_kind: "EXTENSION".to_string(),
                axis: 4, // Magenta CAD
                has_guide_pt: true,
                guide_pt: anchor_end.to_array(),
                guide_axis2: 4,
                label: "Extensión de Arista".to_string(),
                ..SnapResult::default()
            };
        }
    }

    // =========================================================================
    // CASO D: Snap `On Face` sobre TODOS los objetos Sketch visibles de la escena
    // =========================================================================
    if (params.snap_mask & snap_flags::ON_FACE) != 0 {
        let mut best_world_dist = f64::INFINITY;
        let mut best_face_world_pt: Option<DVec3> = None;

        for target in targets {
            if target.graph.faces.is_empty() {
                continue;
            }
            let inv_model = target.model_matrix.inverse();
            let orig_local = inv_model.transform_point3(params.ray_origin);
            let dir_local = inv_model.transform_vector3(params.ray_dir);

            for face in target.graph.faces.values() {
                let denom = face.normal.dot(dir_local);
                if denom.abs() <= 1e-8 {
                    continue;
                }
                let t = (face.plane_d - face.normal.dot(orig_local)) / denom;
                if t <= 1e-6 {
                    continue;
                }
                let hit_local = orig_local + dir_local * t;
                let hit_world = target.model_matrix.transform_point3(hit_local);
                let w_dist = (hit_world - params.ray_origin).dot(params.ray_dir);
                if w_dist <= 1e-6 || w_dist >= best_world_dist {
                    continue;
                }

                let origin_plane = face.normal * face.plane_d;
                let rel = hit_local - origin_plane;
                let pt_2d = DVec2::new(rel.dot(face.basis_u), rel.dot(face.basis_v));

                if point_in_face_2d(pt_2d, face, &target.graph.vertices)
                    && !is_same_as_start(hit_world)
                {
                    best_world_dist = w_dist;
                    best_face_world_pt = Some(hit_world);
                }
            }
        }

        if let Some(hit_world) = best_face_world_pt {
            return SnapResult {
                valid: true,
                world_pos: hit_world.to_array(),
                snap_kind: "ON_FACE".to_string(),
                axis: infer_axis(params.start_world, hit_world),
                label: "On Face".to_string(),
                ..SnapResult::default()
            };
        }
    }

    // =========================================================================
    // CASO E: Proyección libre sobre el plano XY activo de trabajo (`Sketch Axes`)
    // =========================================================================
    let work_z = axis_unit_vec(3).unwrap_or(DVec3::Z);
    let plane_anchor = params
        .start_world
        .unwrap_or_else(|| params.model_matrix.transform_point3(DVec3::ZERO));
    let denom_work = params.ray_dir.dot(work_z);
    if denom_work.abs() > 1e-6 {
        let t = (plane_anchor - params.ray_origin).dot(work_z) / denom_work;
        if t > 0.0 {
            let pt = params.ray_origin + params.ray_dir * t;
            return SnapResult {
                valid: true,
                world_pos: pt.to_array(),
                snap_kind: "NONE".to_string(),
                axis: infer_axis(params.start_world, pt),
                ..SnapResult::default()
            };
        }
    }

    // Fallback si la cámara mira por encima del horizonte mientras ya hay un punto inicial:
    // intersectar plano vertical perpendicular a la vista que pasa por `start_world`
    if let Some(start) = params.start_world {
        let mut view_horiz = params.ray_dir - work_z * params.ray_dir.dot(work_z);
        if view_horiz.length_squared() < 1e-6 {
            view_horiz = params.ray_dir;
        }
        view_horiz = view_horiz.normalize_or_zero();
        let denom = params.ray_dir.dot(view_horiz);
        if denom.abs() > 1e-6 {
            let t = (start - params.ray_origin).dot(view_horiz) / denom;
            if t > 0.0 {
                let pt = params.ray_origin + params.ray_dir * t;
                return SnapResult {
                    valid: true,
                    world_pos: pt.to_array(),
                    snap_kind: "NONE".to_string(),
                    axis: infer_axis(params.start_world, pt),
                    ..SnapResult::default()
                };
            }
        }
    }

    SnapResult::default()
}

/// Detecta si el segmento resultante quedó exactamente paralelo a los ejes Rojo (X), Verde (Y) o Azul (Z) del marco activo
fn infer_aligned_axis_in_frame(frame: &DMat4, start_opt: Option<DVec3>, target: DVec3) -> i32 {
    let Some(start) = start_opt else {
        return 0;
    };
    let delta = target - start;
    let len = delta.length();
    if len <= EPSILON * 10.0 {
        return 0;
    }
    let dir = delta / len;
    let ux = axis_unit_vec_from_frame(frame, 1).unwrap_or(DVec3::X);
    let uy = axis_unit_vec_from_frame(frame, 2).unwrap_or(DVec3::Y);
    let uz = axis_unit_vec_from_frame(frame, 3).unwrap_or(DVec3::Z);
    if dir.dot(ux).abs() > 0.999_999 {
        1
    } else if dir.dot(uy).abs() > 0.999_999 {
        2
    } else if dir.dot(uz).abs() > 0.999_999 {
        3
    } else {
        0
    }
}

/// Strict drawing plane. Reuse the scene's snap priorities, including guides
/// and closed groups, but never allow a face behind the cursor to set depth.
pub fn solve_on_plane(targets: &[SceneSnapTarget<'_>], mut p: SnapQueryParams) -> SnapResult {
    let frame = p.model_matrix;
    let origin = frame.w_axis.truncate();
    let n = frame.z_axis.truncate().normalize_or_zero();
    if !frame.is_finite() || n.length_squared() < 0.9 {
        return SnapResult::default();
    }
    let flatten = |v: DVec3| v - n * v.dot(n);
    let project = |pt: DVec3| origin + flatten(pt - origin);
    p.start_world = p.start_world.map(project);
    p.hover_refs.iter_mut().for_each(|v| *v = project(*v));
    p.custom_axis_dir = p
        .custom_axis_dir
        .map(|v| flatten(v).normalize_or_zero())
        .filter(|v| v.length_squared() > 0.9);
    p.locked_axis = match p.locked_axis {
        -1 => 2,
        -2 => 1,
        1 | 2 => p.locked_axis,
        4 if p.custom_axis_dir.is_some() => 4,
        _ => 0,
    };
    p.snap_mask &= !snap_flags::ON_FACE;
    let mut hit = solve_snap_multi(targets, &p);
    let screen_dist = |x| {
        project_world_to_px(&p.view_proj, p.viewport, x)
            .map_or(f64::INFINITY, |px| px.distance(p.mouse_px))
    };
    // Do not accept the free solver's vertical fallback when looking along
    // the plane. A real point can still serve as a projected reference.
    if !hit.valid
        || hit.snap_kind == "NONE"
        || hit.axis == 3 && matches!(hit.snap_kind.as_str(), "AXIS" | "FROM_POINT")
    {
        let denom = n.dot(p.ray_dir);
        if denom.abs() < 1e-6 {
            return SnapResult::default();
        }
        let t = (origin - p.ray_origin).dot(n) / denom;
        if t <= 0. || !t.is_finite() {
            return SnapResult::default();
        }
        let point = project(p.ray_origin + p.ray_dir * t);
        hit = SnapResult {
            valid: true,
            world_pos: point.to_array(),
            snap_kind: "PLANE".into(),
            label: "Plano de trabajo".into(),
            ..Default::default()
        };
        if let Some(start) = p.start_world {
            if p.snap_mask & snap_flags::AXIS != 0 && screen_dist(start) > 6. {
                let mut radius = (p.snap_radius_px * 0.75).clamp(7., 12.);
                for axis in [1, 2] {
                    let u = axis_unit_vec_from_frame(&frame, axis).unwrap();
                    let q = start + u * (point - start).dot(u);
                    let d = screen_dist(q);
                    if d < radius {
                        radius = d;
                        hit.axis = axis;
                        hit.world_pos = q.to_array();
                        hit.snap_kind = "AXIS".into();
                        hit.label = axis_label(axis).into();
                    }
                }
            }
        }
    }
    let raw = DVec3::from_array(hit.world_pos);
    let mut q = project(raw);
    let mut crossing = false;
    if hit.has_edge_dir {
        let a = DVec3::from_array(hit.edge_p1);
        let b = DVec3::from_array(hit.edge_p2);
        let dz = (b - a).dot(n);
        if hit.snap_kind == "ON_EDGE" && dz.abs() > EPSILON {
            let s = (origin - a).dot(n) / dz;
            if (0.0..=1.0).contains(&s) && screen_dist(a + (b - a) * s) <= p.snap_radius_px {
                q = project(a + (b - a) * s);
                hit.snap_kind = "INTERSECTION".into();
                crossing = true;
                hit.label = "Intersección con plano".into();
            }
        }
        hit.edge_p1 = project(a).to_array();
        hit.edge_p2 = project(b).to_array();
        hit.has_edge_dir = flatten(b - a).length() > EPSILON;
    }
    if let (Some(start), Some((u, code))) = (p.start_world, resolve_locked_axis_dir(&p)) {
        q = start + u * (q - start).dot(u);
        hit.axis = code;
    } else if hit.axis == 3 {
        hit.axis = 0;
    }
    if !q.is_finite() {
        return SnapResult::default();
    }
    if q.distance(raw) > EPSILON && !crossing {
        hit.has_guide_pt = true;
        hit.guide_pt = raw.to_array();
        hit.guide_axis2 = 3;
        hit.hit_existing_vertex = false;
        hit.label = format!("Proyección · {}", hit.label);
    }
    hit.world_pos = q.to_array();
    hit
}

#[cfg(test)]
mod plane_tests {
    use super::*;
    fn query() -> SnapQueryParams {
        SnapQueryParams {
            ray_origin: DVec3::new(0.5, 0.2, 4.),
            ray_dir: -DVec3::Z,
            model_matrix: DMat4::from_rotation_x(0.5),
            view_proj: DMat4::IDENTITY,
            viewport: DVec2::splat(1000.),
            mouse_px: DVec2::new(750., 600.),
            start_world: None,
            locked_axis: 0,
            custom_axis_dir: None,
            snap_mask: 0,
            snap_radius_px: 12.,
            hover_refs: vec![],
        }
    }
    #[test]
    fn tilted_plane_and_parallel_ray() {
        let mut p = query();
        let n = p.model_matrix.z_axis.truncate();
        let hit = solve_on_plane(&[], query());
        assert!(hit.valid && n.dot(DVec3::from_array(hit.world_pos)).abs() < 1e-12);
        assert!((hit.world_pos[2] - 0.2 * 0.5_f64.tan()).abs() < 1e-12);
        p.ray_dir = DVec3::X;
        p.start_world = Some(DVec3::ZERO);
        assert!(!solve_on_plane(&[], p).valid);
    }
    #[test]
    fn axis_and_diagonal_locks_stay_in_plane() {
        for lock in [1, 2, 3, -1, -2, -3, 4] {
            let mut p = query();
            let n = p.model_matrix.z_axis.truncate();
            p.locked_axis = lock;
            p.start_world = Some(DVec3::ZERO);
            if lock == 4 {
                p.custom_axis_dir = Some(DVec3::ONE);
            }
            let hit = solve_on_plane(&[], p);
            let q = DVec3::from_array(hit.world_pos);
            assert!(hit.valid && n.dot(q).abs() < 1e-12);
            if lock == 1 || lock == -2 {
                assert!(q.y.abs() < 1e-12);
            }
            if lock == 2 || lock == -1 {
                assert!(q.x.abs() < 1e-12);
            }
        }
    }
    #[test]
    fn projected_guide_keeps_the_original_reference() {
        let mut g = TopologicalGraph::new();
        let pt = DVec3::new(0.5, 0.2, 2.);
        g.add_guide_point(pt, None);
        let idx = SnapSpatialIndex::build(&g, 0);
        let target = SceneSnapTarget {
            graph: &g,
            index: &idx,
            model_matrix: DMat4::IDENTITY,
            is_active_editable: false,
        };
        let mut p = query();
        let n = p.model_matrix.z_axis.truncate();
        p.snap_mask = snap_flags::GUIDES;
        let hit = solve_on_plane(&[target], p);
        assert_eq!(hit.snap_kind, "GUIDE_POINT");
        assert!(hit.has_guide_pt && !hit.hit_existing_vertex);
        assert_eq!(hit.guide_pt, pt.to_array());
        assert!(n.dot(DVec3::from_array(hit.world_pos)).abs() < 1e-12);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make_top_down_ortho_params(mouse_px: DVec2, start_world: Option<DVec3>) -> SnapQueryParams {
        // Vista ortográfica cenital cubriendo [-10, 10] en X e Y sobre un viewport de 1000x1000 px
        // 1 unidad mundo = 50 px; (0,0) mundo -> (500, 500) px
        let view_proj = DMat4::from_cols_array(&[
            0.1, 0.0, 0.0, 0.0, // col 0
            0.0, 0.1, 0.0, 0.0, // col 1
            0.0, 0.0, -0.01, 0.0, // col 2
            0.0, 0.0, 0.5, 1.0, // col 3
        ]);
        let world_x = ((mouse_px.x / 1000.0) * 2.0 - 1.0) * 10.0;
        let world_y = ((mouse_px.y / 1000.0) * 2.0 - 1.0) * 10.0;

        SnapQueryParams {
            ray_origin: DVec3::new(world_x, world_y, 20.0),
            ray_dir: DVec3::NEG_Z,
            view_proj,
            model_matrix: DMat4::IDENTITY,
            viewport: DVec2::new(1000.0, 1000.0),
            mouse_px,
            start_world,
            locked_axis: 0,
            custom_axis_dir: None,
            snap_mask: snap_flags::ENDPOINT
                | snap_flags::MIDPOINT
                | snap_flags::ON_EDGE
                | snap_flags::PERPENDICULAR
                | snap_flags::AXIS
                | snap_flags::GUIDES,
            snap_radius_px: 14.0,
            hover_refs: Vec::new(),
        }
    }

    #[test]
    fn rectangle_prefers_front_support_over_rear_snaps() {
        let mut g = TopologicalGraph::new();
        crate::operations::add_sticky_polyline(
            &mut g,
            &[
                DVec3::new(-4., -4., 1.), DVec3::new(4., -4., 1.),
                DVec3::new(4., 4., 1.), DVec3::new(-4., 4., 1.),
            ],
            true, false,
        );
        g.add_sticky_segment(DVec3::new(1., 1., 0.), DVec3::new(2., 1., 0.));
        g.add_guide_point(DVec3::new(1., 1., -1.), None);
        g.add_guide_point(DVec3::new(1.08, 1., 1.), None);
        let idx = SnapSpatialIndex::build(&g, 1);
        let targets = [SceneSnapTarget {
            graph: &g, index: &idx, model_matrix: DMat4::IDENTITY, is_active_editable: true,
        }];
        let query = |radius| {
            let mut p = make_top_down_ortho_params(DVec2::splat(550.), None);
            p.snap_mask |= snap_flags::ON_FACE;
            p.snap_radius_px = radius;
            p
        };
        assert_eq!(solve_snap_multi(&targets, &query(14.)).snap_kind, "ENDPOINT");
        let hit = solve_rectangle(&targets, query(6.), None);
        assert_eq!(hit.snap_kind, "GUIDE_POINT");
        assert_eq!(hit.world_pos, [1.08, 1., 1.]);
        for radius in [0., 3.] {
            let hit = solve_rectangle(&targets, query(radius), None);
            assert_eq!(hit.snap_kind, "ON_FACE");
            assert!(hit.rectangle_axes.is_some());
            assert!(DVec3::from_array(hit.world_pos).distance(DVec3::ONE) < 1e-8);
        }
    }

    #[test]
    fn rectangle_respects_hidden_edit_scope_and_plane() {
        let mut g = TopologicalGraph::new();
        g.add_sticky_segment(DVec3::new(1., 1., 2.), DVec3::new(3., 1., 2.));
        for flag in [crate::topology::edge_flags::USER_HIDDEN, crate::topology::edge_flags::SOFT] {
            g.edges.values_mut().next().unwrap().flags = flag;
            let idx = SnapSpatialIndex::build(&g, 1);
            let mut targets = [SceneSnapTarget {
                graph: &g, index: &idx, model_matrix: DMat4::IDENTITY, is_active_editable: true,
            }];
            let query = |edit: bool| {
                let mut p = make_top_down_ortho_params(DVec2::splat(550.), None);
                if edit { p.snap_mask |= snap_flags::EDIT_HIDDEN; }
                p
            };
            let plane = Some([[0., 0., 2.], [0., 0., 1.]]);
            assert_eq!(solve_rectangle(&targets, query(false), plane).snap_kind, "ON_FACE");
            assert_eq!(solve_rectangle(&targets, query(true), plane).snap_kind, "ENDPOINT");
            targets[0].is_active_editable = false;
            assert_eq!(solve_rectangle(&targets, query(true), plane).snap_kind, "ON_FACE");
            let parallel = Some([[0., 0., 0.], [1., 0., 0.]]);
            assert!(!solve_rectangle(&targets, query(false), parallel).valid);
        }
    }

    #[test]
    fn test_endpoint_midpoint_and_on_edge_snaps() {
        let mut g = TopologicalGraph::new();
        g.add_sticky_segment(DVec3::new(0.0, 0.0, 0.0), DVec3::new(4.0, 0.0, 0.0));
        let idx = SnapSpatialIndex::build(&g, 1);

        // (4.0, 0.0) proyecta a (700, 500) px. Probamos a 6 px de distancia: (704, 503)
        let res_ep = solve_snap_query(
            Some((&g, &idx)),
            &make_top_down_ortho_params(DVec2::new(704.0, 503.0), None),
        );
        assert!(res_ep.valid);
        assert_eq!(res_ep.snap_kind, "ENDPOINT");
        assert!(res_ep.hit_existing_vertex);
        assert!((DVec3::from_array(res_ep.world_pos) - DVec3::new(4.0, 0.0, 0.0)).length() < 1e-9);

        // Midpoint (2.0, 0.0) proyecta a (600, 500) px. Probamos en (605, 504)
        let res_mid = solve_snap_query(
            Some((&g, &idx)),
            &make_top_down_ortho_params(DVec2::new(605.0, 504.0), None),
        );
        assert_eq!(res_mid.snap_kind, "MIDPOINT");
        assert!((DVec3::from_array(res_mid.world_pos) - DVec3::new(2.0, 0.0, 0.0)).length() < 1e-9);

        // On Edge cerca de x = 1.0 -> (550, 505) px
        let res_edge = solve_snap_query(
            Some((&g, &idx)),
            &make_top_down_ortho_params(DVec2::new(550.0, 505.0), None),
        );
        assert_eq!(res_edge.snap_kind, "ON_EDGE");
        assert!((res_edge.world_pos[0] - 1.0).abs() < 1e-6);
        assert!(res_edge.world_pos[1].abs() < 1e-9);
    }

    #[test]
    fn test_perpendicular_and_axis_lock_projection() {
        let mut g = TopologicalGraph::new();
        g.add_sticky_segment(DVec3::new(0.0, 0.0, 0.0), DVec3::new(8.0, 0.0, 0.0));
        let idx = SnapSpatialIndex::build(&g, 1);

        // Trazando desde (3.0, 4.0, 0.0) hacia cerca de (3.0, 0.0, 0.0) -> px = (650, 500)
        let res_perp = solve_snap_query(
            Some((&g, &idx)),
            &make_top_down_ortho_params(DVec2::new(654.0, 503.0), Some(DVec3::new(3.0, 4.0, 0.0))),
        );
        assert_eq!(res_perp.snap_kind, "PERPENDICULAR");
        assert!((DVec3::from_array(res_perp.world_pos) - DVec3::new(3.0, 0.0, 0.0)).length() < 1e-9);

        // Bloqueo en eje X (locked_axis = 1) desde (0, 4, 0) apuntando al Endpoint (8, 0, 0) en px=(900, 500)
        let mut locked_params =
            make_top_down_ortho_params(DVec2::new(902.0, 501.0), Some(DVec3::new(0.0, 4.0, 0.0)));
        locked_params.locked_axis = 1;
        let res_locked = solve_snap_query(Some((&g, &idx)), &locked_params);
        assert_eq!(res_locked.axis, 1);
        assert!(res_locked.has_guide_pt);
        assert!((DVec3::from_array(res_locked.world_pos) - DVec3::new(8.0, 4.0, 0.0)).length() < 1e-9);
    }

    #[test]
    fn test_guides_intersection_double_hover_and_extension() {
        let mut g = TopologicalGraph::new();
        // Dos líneas guía cruzándose en (2.0, 3.0, 0.0) -> px = (600, 650)
        g.add_guide_line(DVec3::new(2.0, 0.0, 0.0), DVec3::Y);
        g.add_guide_line(DVec3::new(0.0, 3.0, 0.0), DVec3::X);
        // Arista inclinada a 45° de (0,0) a (2,2) para probar extensión hacia (3,3) -> px = (650, 650)
        g.add_sticky_segment(DVec3::new(0.0, 0.0, 0.0), DVec3::new(2.0, 2.0, 0.0));
        let idx = SnapSpatialIndex::build(&g, 1);

        // 1. Intersección Guía × Guía en (2.0, 3.0, 0.0)
        let res_ix = solve_snap_query(
            Some((&g, &idx)),
            &make_top_down_ortho_params(DVec2::new(603.0, 652.0), None),
        );
        assert_eq!(res_ix.snap_kind, "INTERSECTION");
        assert!((DVec3::from_array(res_ix.world_pos) - DVec3::new(2.0, 3.0, 0.0)).length() < 1e-6);

        // 2. Doble inferencia por Hover entre R1=(-4.0, 5.0, 0.0) y R2=(-2.0, 1.0, 0.0) -> cruce en (-2.0, 5.0, 0.0) -> px=(400, 750)
        let mut hover_params = make_top_down_ortho_params(DVec2::new(403.0, 748.0), None);
        hover_params.hover_refs = vec![DVec3::new(-4.0, 5.0, 0.0), DVec3::new(-2.0, 1.0, 0.0)];
        let res_dbl = solve_snap_query(Some((&g, &idx)), &hover_params);
        assert_eq!(res_dbl.snap_kind, "FROM_POINT");
        assert!(res_dbl.has_guide_pt && res_dbl.has_guide_pt2);
        assert!((DVec3::from_array(res_dbl.world_pos) - DVec3::new(-2.0, 5.0, 0.0)).length() < 1e-6);

        // 3. Extensión de larga distancia de la arista 45° cerca de (5.0, 5.0, 0.0) -> px=(750, 750)
        let res_ext = solve_snap_query(
            Some((&g, &idx)),
            &make_top_down_ortho_params(DVec2::new(754.0, 747.0), None),
        );
        assert_eq!(res_ext.snap_kind, "EXTENSION");
        assert!((res_ext.world_pos[0] - res_ext.world_pos[1]).abs() < 1e-5);

        // 4. Bloqueo de dirección personalizada diagonal (Shift / Flecha Abajo) a 45° desde (0, 0, 0)
        let mut diag_params =
            make_top_down_ortho_params(DVec2::new(700.0, 560.0), Some(DVec3::ZERO));
        diag_params.custom_axis_dir = Some(DVec3::new(1.0, 1.0, 0.0));
        let res_diag = solve_snap_query(Some((&g, &idx)), &diag_params);
        assert_eq!(res_diag.axis, 4);
        assert!((res_diag.world_pos[0] - res_diag.world_pos[1]).abs() < 1e-6);

        // 5. Bloqueo planar Shift+Z (`locked_axis = -3`, mueve en X e Y manteniendo Z fijo = 3.5)
        let mut plane_xy_params =
            make_top_down_ortho_params(DVec2::new(600.0, 600.0), Some(DVec3::new(1.0, 1.0, 3.5)));
        plane_xy_params.locked_axis = -3;
        let res_plane = solve_snap_query(Some((&g, &idx)), &plane_xy_params);
        assert!(res_plane.valid);
        assert_eq!(res_plane.axis, -3);
        // Apuntó a (2.0, 2.0, 0.0) pero al tener Shift+Z proyecta a (2.0, 2.0, 3.5)!
        assert!((DVec3::from_array(res_plane.world_pos) - DVec3::new(2.0, 2.0, 3.5)).length() < 1e-6);
        assert!(res_plane.has_guide_pt);

        // 6. Ejes locales rotados 30° (`Sketch Axes` en `params.model_matrix`): bloqueo en eje Rojo (`locked_axis = 1`)
        let ang = 30.0_f64.to_radians();
        let mut axes_params =
            make_top_down_ortho_params(DVec2::new(700.0, 615.0), Some(DVec3::new(1.0, 1.0, 0.0)));
        axes_params.model_matrix =
            DMat4::from_rotation_translation(glam::DQuat::from_rotation_z(ang), DVec3::new(1.0, 1.0, 0.0));
        axes_params.locked_axis = 1;
        let res_axes = solve_snap_multi(&[], &axes_params);
        assert!(res_axes.valid);
        assert_eq!(res_axes.axis, 1);
        let dir_out = (DVec3::from_array(res_axes.world_pos) - DVec3::new(1.0, 1.0, 0.0)).normalize();
        assert!((dir_out - DVec3::new(ang.cos(), ang.sin(), 0.0)).length() < 1e-6);
    }
}
