use glam::{DMat4, DVec2, DVec3};
use std::collections::{BTreeMap, BTreeSet};

use crate::faces::{compute_raw_planar_regions, rebuild_faces};
use crate::mesher::{compute_face_geometric_outward_flips, triangulate_face};
use crate::operations::{
    collect_region_edge_ids, point_in_ring_2d, sample_interior_point_of_region, PlanarPatch3D,
};
use crate::selection::SelectionSet;
use crate::topology::{
    canonical_cycle_signature, edge_flags, EdgeId, Face, FaceId, TopologicalGraph, VertexId,
    EPSILON,
};

#[inline]
fn cross_2d(a: DVec2, b: DVec2) -> f64 {
    a.x * b.y - a.y * b.x
}

#[derive(Debug, Clone)]
struct BoundedTri3D {
    pts: [DVec3; 3],
    min: DVec3,
    max: DVec3,
}

impl BoundedTri3D {
    fn new(a: DVec3, b: DVec3, c: DVec3) -> Self {
        Self {
            pts: [a, b, c],
            min: a.min(b).min(c),
            max: a.max(b).max(c),
        }
    }

    #[inline]
    fn overlaps_aabb(&self, other: &Self, tol: f64) -> bool {
        self.min.x - tol <= other.max.x
            && self.max.x + tol >= other.min.x
            && self.min.y - tol <= other.max.y
            && self.max.y + tol >= other.min.y
            && self.min.z - tol <= other.max.z
            && self.max.z + tol >= other.min.z
    }
}

/// Recorta un triángulo 3D contra el plano `(plane_n, plane_d)` devolviendo el intervalo `[u_min, u_max]`
/// proyectado sobre `line_dir` junto con un punto ancla exacto `p_min` sobre la recta intersección.
fn clip_tri_to_plane_interval(
    pts: &[DVec3; 3],
    s: &[f64; 3],
    line_dir: DVec3,
) -> Option<(f64, f64, DVec3)> {
    let mut hits: Vec<DVec3> = Vec::with_capacity(4);
    for i in 0..3 {
        if s[i] == 0.0 {
            hits.push(pts[i]);
        }
    }
    for (i, j) in [(0, 1), (1, 2), (2, 0)] {
        if (s[i] > 0.0 && s[j] < 0.0) || (s[i] < 0.0 && s[j] > 0.0) {
            let t = s[i] / (s[i] - s[j]);
            hits.push(pts[i] + (pts[j] - pts[i]) * t);
        }
    }
    if hits.is_empty() {
        return None;
    }
    let mut u_min = f64::INFINITY;
    let mut u_max = f64::NEG_INFINITY;
    let mut p_min = hits[0];
    for p in hits {
        let u = p.dot(line_dir);
        if u < u_min {
            u_min = u;
            p_min = p;
        }
        if u > u_max {
            u_max = u;
        }
    }
    Some((u_min, u_max, p_min))
}

/// Intersección exacta en `f64` entre dos triángulos 3D NO coplanares.
/// Devuelve `Some((p_start, p_end))` si su intersección es un segmento de longitud `> 2 * EPSILON`.
/// Los pares coplanares se manejan recortando aristas reales de contorno (nunca diagonales de triangulación).
fn non_coplanar_tri_tri_segment_3d(t1: &BoundedTri3D, t2: &BoundedTri3D) -> Option<(DVec3, DVec3)> {
    if !t1.overlaps_aabb(t2, 1e-5) {
        return None;
    }
    let [a1, b1, c1] = t1.pts;
    let [a2, b2, c2] = t2.pts;

    let cr1 = (b1 - a1).cross(c1 - a1);
    let len1 = cr1.length();
    if len1 <= 1e-12 {
        return None;
    }
    let n1 = cr1 / len1;
    let d1 = n1.dot(a1);

    let cr2 = (b2 - a2).cross(c2 - a2);
    let len2 = cr2.length();
    if len2 <= 1e-12 {
        return None;
    }
    let n2 = cr2 / len2;
    let d2 = n2.dot(a2);

    let line_raw = n1.cross(n2);
    let line_len = line_raw.length();
    if line_len <= 1e-6 {
        // Planos paralelos o coplanares
        return None;
    }
    let line_dir = line_raw / line_len;

    let snap = |val: f64| if val.abs() <= 1e-7 { 0.0 } else { val };
    let s2 = [
        snap(n1.dot(a2) - d1),
        snap(n1.dot(b2) - d1),
        snap(n1.dot(c2) - d1),
    ];
    if (s2[0] > 0.0 && s2[1] > 0.0 && s2[2] > 0.0) || (s2[0] < 0.0 && s2[1] < 0.0 && s2[2] < 0.0) {
        return None;
    }

    let s1 = [
        snap(n2.dot(a1) - d2),
        snap(n2.dot(b1) - d2),
        snap(n2.dot(c1) - d2),
    ];
    if (s1[0] > 0.0 && s1[1] > 0.0 && s1[2] > 0.0) || (s1[0] < 0.0 && s1[1] < 0.0 && s1[2] < 0.0) {
        return None;
    }

    let (u1_min, u1_max, p1_min) = clip_tri_to_plane_interval(&t1.pts, &s1, line_dir)?;
    let (u2_min, u2_max, _p2_min) = clip_tri_to_plane_interval(&t2.pts, &s2, line_dir)?;

    let u_start = u1_min.max(u2_min);
    let u_end = u1_max.min(u2_max);
    if u_end - u_start <= EPSILON * 2.0 {
        return None;
    }

    let p_start = p1_min + line_dir * (u_start - u1_min);
    let p_end = p1_min + line_dir * (u_end - u1_min);
    Some((p_start, p_end))
}

/// Recorta un segmento 3D `(a, b)` que yace sobre el mismo plano que `patch`, devolviendo los sub-segmentos
/// contenidos dentro del interior de `patch` (respetando huecos).
fn clip_coplanar_segment_to_patch(
    a: DVec3,
    b: DVec3,
    patch: &PlanarPatch3D,
) -> Vec<(DVec3, DVec3)> {
    if (patch.normal.dot(a) - patch.plane_d).abs() > 1.5e-5
        || (patch.normal.dot(b) - patch.plane_d).abs() > 1.5e-5
    {
        return Vec::new();
    }
    if a.distance_squared(b) <= (EPSILON * 2.0) * (EPSILON * 2.0) {
        return Vec::new();
    }

    let origin = patch.normal * patch.plane_d;
    let proj = |p: DVec3| -> DVec2 {
        let rel = p - origin;
        DVec2::new(rel.dot(patch.basis_u), rel.dot(patch.basis_v))
    };

    let a2 = proj(a);
    let b2 = proj(b);
    let seg_d = b2 - a2;
    let seg_len_sq = seg_d.length_squared();
    if seg_len_sq <= (EPSILON * 2.0) * (EPSILON * 2.0) {
        return Vec::new();
    }

    let mut ts = vec![0.0_f64, 1.0_f64];
    let mut split_against_ring = |ring: &[DVec2]| {
        let n = ring.len();
        for i in 0..n {
            let r0 = ring[i];
            let r1 = ring[(i + 1) % n];
            let rd = r1 - r0;
            let denom = cross_2d(seg_d, rd);
            if denom.abs() > 1e-12 {
                let diff = r0 - a2;
                let t = cross_2d(diff, rd) / denom;
                let u = cross_2d(diff, seg_d) / denom;
                if t > 1e-7 && t < 1.0 - 1e-7 && (-1e-7..=1.0 + 1e-7).contains(&u) {
                    ts.push(t);
                }
            }
            // Si un vértice del anillo cae sobre el segmento `(a2, b2)`
            let t_proj = (r0 - a2).dot(seg_d) / seg_len_sq;
            if t_proj > 1e-7 && t_proj < 1.0 - 1e-7 {
                let closest = a2 + seg_d * t_proj;
                if closest.distance_squared(r0) <= 1e-10 {
                    ts.push(t_proj);
                }
            }
        }
    };

    split_against_ring(&patch.outer_2d);
    for h in &patch.holes_2d {
        split_against_ring(h);
    }

    ts.sort_by(|x, y| x.total_cmp(y));
    let mut clean_ts = Vec::with_capacity(ts.len());
    for t in ts {
        if clean_ts
            .last()
            .map_or(true, |&last: &f64| (t - last).abs() > 1e-6)
        {
            clean_ts.push(t);
        }
    }

    let mut out = Vec::new();
    for pair in clean_ts.windows(2) {
        let t0 = pair[0];
        let t1 = pair[1];
        let p0 = a + (b - a) * t0;
        let p1 = a + (b - a) * t1;
        if p0.distance_squared(p1) <= (EPSILON * 2.0) * (EPSILON * 2.0) {
            continue;
        }
        let mid2 = a2 + seg_d * ((t0 + t1) * 0.5);
        let in_outer = point_in_ring_2d(mid2, &patch.outer_2d);
        let in_hole = patch.holes_2d.iter().any(|h| point_in_ring_2d(mid2, h));
        if in_outer && !in_hole {
            out.push((p0, p1));
        }
    }
    out
}

/// Transforma una copia de `src` aplicando la matriz afín 4x4 `mat` en `f64` y reconstruye sus caras.
pub fn transform_graph_space(src: &TopologicalGraph, mat: DMat4) -> TopologicalGraph {
    let mut dst = TopologicalGraph::new();
    let mut soft_segs: Vec<(DVec3, DVec3, i32, bool, Option<DVec3>)> = Vec::new();

    for edge in src.edges.values() {
        let p1 = mat.transform_point3(src.vertices[&edge.v1]);
        let p2 = mat.transform_point3(src.vertices[&edge.v2]);
        dst.add_sticky_segment_full(p1, p2, edge.user_drawn, false, false);
        if edge.flags != edge_flags::HARD || edge.is_smooth_curve || edge.curve_center.is_some() {
            soft_segs.push((
                p1,
                p2,
                edge.flags,
                edge.is_smooth_curve,
                edge.curve_center.map(|c| mat.transform_point3(c)),
            ));
        }
    }

    for cyc in &src.void_cycles {
        let pts: Vec<DVec3> = cyc
            .iter()
            .filter_map(|v| src.vertices.get(v).map(|&p| mat.transform_point3(p)))
            .collect();
        if let Some(chain) = dst.find_vertices_along_loop(&pts) {
            dst.void_cycles.insert(canonical_cycle_signature(&chain));
        }
    }

    for (cyc, &mat_idx) in &src.face_materials {
        if mat_idx == 0 {
            continue;
        }
        let pts: Vec<DVec3> = cyc
            .iter()
            .filter_map(|v| src.vertices.get(v).map(|&p| mat.transform_point3(p)))
            .collect();
        if let Some(chain) = dst.find_vertices_along_loop(&pts) {
            dst.face_materials
                .insert(canonical_cycle_signature(&chain), mat_idx);
        }
    }

    for dim in &src.dimensions {
        dst.dimensions.push(crate::topology::Dimension3D {
            p1: mat.transform_point3(dim.p1),
            p2: mat.transform_point3(dim.p2),
            offset_vec: mat.transform_vector3(dim.offset_vec),
        });
    }

    if !soft_segs.is_empty() {
        for edge in dst.edges.values_mut() {
            let ea = dst.vertices[&edge.v1];
            let eb = dst.vertices[&edge.v2];
            for &(sa, sb, fl, sm, cc) in &soft_segs {
                if TopologicalGraph::is_point_on_segment_3d(ea, sa, sb, EPSILON * 5.0)
                    && TopologicalGraph::is_point_on_segment_3d(eb, sa, sb, EPSILON * 5.0)
                {
                    edge.flags |= fl;
                    if sm {
                        edge.is_smooth_curve = true;
                    }
                    if cc.is_some() {
                        edge.curve_center = cc;
                    }
                }
            }
        }
    }

    rebuild_faces(&mut dst);
    dst
}

#[derive(Debug, Clone)]
struct FaceCutterData {
    fid: FaceId,
    normal: DVec3,
    plane_d: f64,
    patch: PlanarPatch3D,
    tris: Vec<BoundedTri3D>,
    boundary_segments: Vec<(DVec3, DVec3)>,
    aabb_min: DVec3,
    aabb_max: DVec3,
}

impl FaceCutterData {
    fn from_face(face: &Face, vertices: &BTreeMap<VertexId, DVec3>) -> Option<Self> {
        let raw_tris = triangulate_face(face, vertices);
        if raw_tris.is_empty() {
            return None;
        }
        let mut aabb_min = DVec3::splat(f64::INFINITY);
        let mut aabb_max = DVec3::splat(f64::NEG_INFINITY);
        let mut tris = Vec::with_capacity(raw_tris.len());
        for [va, vb, vc] in raw_tris {
            let pa = vertices[&va];
            let pb = vertices[&vb];
            let pc = vertices[&vc];
            let bt = BoundedTri3D::new(pa, pb, pc);
            aabb_min = aabb_min.min(bt.min);
            aabb_max = aabb_max.max(bt.max);
            tris.push(bt);
        }

        let mut boundary_segments = Vec::new();
        let mut collect_loop = |lp: &[VertexId]| {
            let n = lp.len();
            for i in 0..n {
                let pa = vertices[&lp[i]];
                let pb = vertices[&lp[(i + 1) % n]];
                boundary_segments.push((pa, pb));
            }
        };
        collect_loop(&face.outer_loop);
        for h in &face.holes {
            collect_loop(h);
        }

        Some(Self {
            fid: face.id,
            normal: face.normal,
            plane_d: face.plane_d,
            patch: PlanarPatch3D::from_face(face, vertices, DVec3::ZERO),
            tris,
            boundary_segments,
            aabb_min,
            aabb_max,
        })
    }

    #[inline]
    fn overlaps(&self, other: &Self, tol: f64) -> bool {
        self.aabb_min.x - tol <= other.aabb_max.x
            && self.aabb_max.x + tol >= other.aabb_min.x
            && self.aabb_min.y - tol <= other.aabb_max.y
            && self.aabb_max.y + tol >= other.aabb_min.y
            && self.aabb_min.z - tol <= other.aabb_max.z
            && self.aabb_max.z + tol >= other.aabb_min.z
    }

    #[inline]
    fn is_coplanar_with(&self, other: &Self) -> bool {
        let dot = self.normal.dot(other.normal);
        if dot.abs() < 1.0 - 1e-6 {
            return false;
        }
        let aligned_d = if dot >= 0.0 {
            other.plane_d
        } else {
            -other.plane_d
        };
        (self.plane_d - aligned_d).abs() <= 1.5e-5
    }
}

/// B1. `Intersect Faces` estilo SketchUp:
/// Calcula intersecciones exactas 3D en `f64` sobre las caras objetivo de `dst_graph`
/// contra el propio grafo y/o contra instancias externas (`external_cutters`), insertando
/// las aristas de corte pegajosas y reconstruyendo las caras divididas.
pub fn intersect_faces_in_graph(
    dst_graph: &mut TopologicalGraph,
    target_fids_opt: Option<&BTreeSet<FaceId>>,
    external_cutters: &[(TopologicalGraph, DMat4)],
    self_only_selection: bool,
) -> usize {
    if dst_graph.faces.is_empty() {
        return 0;
    }

    let self_faces: Vec<FaceCutterData> = dst_graph
        .faces
        .values()
        .filter_map(|f| FaceCutterData::from_face(f, &dst_graph.vertices))
        .collect();

    let target_set: BTreeSet<FaceId> = match target_fids_opt {
        Some(set) if !set.is_empty() => set.clone(),
        _ => {
            if self_only_selection {
                return 0;
            }
            dst_graph.faces.keys().copied().collect()
        }
    };

    if self_only_selection && target_set.len() < 2 {
        return 0;
    }

    let mut cut_segments: Vec<(DVec3, DVec3)> = Vec::new();

    // 1. Intersecciones internas dentro de `dst_graph` (pares no coplanares)
    for i in 0..self_faces.len() {
        for j in (i + 1)..self_faces.len() {
            let fi = &self_faces[i];
            let fj = &self_faces[j];
            let i_in = target_set.contains(&fi.fid);
            let j_in = target_set.contains(&fj.fid);
            let allow = if self_only_selection {
                i_in && j_in
            } else {
                i_in || j_in
            };
            if !allow || !fi.overlaps(fj, 1e-5) || fi.is_coplanar_with(fj) {
                continue;
            }
            for t1 in &fi.tris {
                for t2 in &fj.tris {
                    if let Some(seg) = non_coplanar_tri_tri_segment_3d(t1, t2) {
                        cut_segments.push(seg);
                    }
                }
            }
        }
    }

    // 2. Intersecciones contra instancias externas (`CONTEXT` hijos o `MODEL` escena completa)
    if !self_only_selection {
        let active_targets: Vec<&FaceCutterData> = self_faces
            .iter()
            .filter(|f| target_set.contains(&f.fid))
            .collect();

        for (ext_graph, rel_mat) in external_cutters {
            if ext_graph.faces.is_empty() && ext_graph.edges.is_empty() {
                continue;
            }
            let ext_local = transform_graph_space(ext_graph, *rel_mat);
            let ext_faces: Vec<FaceCutterData> = ext_local
                .faces
                .values()
                .filter_map(|f| FaceCutterData::from_face(f, &ext_local.vertices))
                .collect();

            for tf in &active_targets {
                for ef in &ext_faces {
                    if !tf.overlaps(ef, 1e-5) {
                        continue;
                    }
                    if tf.is_coplanar_with(ef) {
                        for &(ea, eb) in &ef.boundary_segments {
                            cut_segments.extend(clip_coplanar_segment_to_patch(ea, eb, &tf.patch));
                        }
                    } else {
                        for t1 in &tf.tris {
                            for t2 in &ef.tris {
                                if let Some(seg) = non_coplanar_tri_tri_segment_3d(t1, t2) {
                                    cut_segments.push(seg);
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    if cut_segments.is_empty() {
        return 0;
    }

    let existing_edges: Vec<(DVec3, DVec3)> = dst_graph
        .edges
        .values()
        .map(|e| (dst_graph.vertices[&e.v1], dst_graph.vertices[&e.v2]))
        .collect();

    let is_already_covered = |p0: DVec3, p1: DVec3| -> bool {
        let mid = (p0 + p1) * 0.5;
        existing_edges.iter().any(|&(ea, eb)| {
            TopologicalGraph::is_point_on_segment_3d(p0, ea, eb, EPSILON * 4.0)
                && TopologicalGraph::is_point_on_segment_3d(p1, ea, eb, EPSILON * 4.0)
                && TopologicalGraph::is_point_on_segment_3d(mid, ea, eb, EPSILON * 4.0)
        })
    };

    let mut inserted_cuts = 0usize;
    for (p0, p1) in cut_segments {
        if p0.distance_squared(p1) <= (EPSILON * 2.0) * (EPSILON * 2.0) {
            continue;
        }
        if is_already_covered(p0, p1) {
            continue;
        }
        dst_graph.add_sticky_segment_full(p0, p1, true, true, false);
        inserted_cuts += 1;
    }

    if inserted_cuts > 0 {
        rebuild_faces(dst_graph);
    }
    inserted_cuts
}

// =============================================================================
// B2. SOLID TOOLS (DETECTOR WATERTIGHT, VOLUMEN EXACTO Y BOOLEANAS CSG 3D)
// =============================================================================

/// Analiza si `graph` forma un Sólido Cerrado manifold estilo SketchUp:
/// - Devuelve `(is_watertight_solid, volume_m3, non_manifold_edges)`.
/// - `non_manifold_edges` cuenta aristas sueltas (`0` caras), bordes abiertos (`1` cara) y tabiques internos (`3+` caras).
pub fn compute_solid_info(graph: &TopologicalGraph) -> (bool, f64, usize) {
    let non_manifold_edges = graph
        .edges
        .values()
        .filter(|e| e.adjacent_faces.len() != 2)
        .count();

    if graph.faces.len() < 4 || graph.edges.is_empty() {
        return (false, 0.0, non_manifold_edges);
    }

    let flips = compute_face_geometric_outward_flips(graph);
    let anchor = graph
        .vertices
        .values()
        .copied()
        .reduce(DVec3::min)
        .unwrap_or(DVec3::ZERO);

    let mut vol6 = 0.0_f64;
    for (&fid, face) in &graph.faces {
        let flip = flips.get(&fid).copied().unwrap_or(false);
        for [va, vb, vc] in triangulate_face(face, &graph.vertices) {
            let a = graph.vertices[&va] - anchor;
            let (b, c) = if flip {
                (graph.vertices[&vc] - anchor, graph.vertices[&vb] - anchor)
            } else {
                (graph.vertices[&vb] - anchor, graph.vertices[&vc] - anchor)
            };
            vol6 += a.dot(b.cross(c));
        }
    }

    let volume = (vol6 / 6.0).abs();
    let is_solid = non_manifold_edges == 0 && volume > 1e-9;
    (is_solid, if is_solid { volume } else { 0.0 }, non_manifold_edges)
}

#[derive(Debug, Clone)]
struct SolidShell {
    aabb_min: DVec3,
    aabb_max: DVec3,
    tris: Vec<BoundedTri3D>,
    /// `(parche_planar, normal_unitaria_exterior)`
    patches: Vec<(PlanarPatch3D, DVec3)>,
}

impl SolidShell {
    fn from_graph(graph: &TopologicalGraph) -> Self {
        let flips = compute_face_geometric_outward_flips(graph);
        let mut aabb_min = DVec3::splat(f64::INFINITY);
        let mut aabb_max = DVec3::splat(f64::NEG_INFINITY);
        let mut tris = Vec::new();
        let mut patches = Vec::with_capacity(graph.faces.len());

        for (&fid, face) in &graph.faces {
            let flip = flips.get(&fid).copied().unwrap_or(false);
            let out_normal = if flip { -face.normal } else { face.normal };
            patches.push((
                PlanarPatch3D::from_face(face, &graph.vertices, DVec3::ZERO),
                out_normal,
            ));

            for [va, vb, vc] in triangulate_face(face, &graph.vertices) {
                let pa = graph.vertices[&va];
                let (pb, pc) = if flip {
                    (graph.vertices[&vc], graph.vertices[&vb])
                } else {
                    (graph.vertices[&vb], graph.vertices[&vc])
                };
                let bt = BoundedTri3D::new(pa, pb, pc);
                aabb_min = aabb_min.min(bt.min);
                aabb_max = aabb_max.max(bt.max);
                tris.push(bt);
            }
        }

        Self {
            aabb_min,
            aabb_max,
            tris,
            patches,
        }
    }

    /// Si `pt` yace sobre una cara coplanar de esta cáscara sólida, devuelve su `outward_normal`
    fn surface_outward_normal_at(&self, pt: DVec3, reg_normal: DVec3) -> Option<DVec3> {
        for (patch, out_n) in &self.patches {
            if patch.contains_3d_point(pt, reg_normal) {
                return Some(*out_n);
            }
        }
        None
    }

    /// Prueba robusta de punto estrictamente interior al poliedro cerrado por paridad de rayos
    /// con reintento automático si un rayo roza una arista o vértice de triangulación.
    fn contains_point_strictly(&self, pt: DVec3) -> bool {
        if pt.x <= self.aabb_min.x - 1e-6
            || pt.x >= self.aabb_max.x + 1e-6
            || pt.y <= self.aabb_min.y - 1e-6
            || pt.y >= self.aabb_max.y + 1e-6
            || pt.z <= self.aabb_min.z - 1e-6
            || pt.z >= self.aabb_max.z + 1e-6
        {
            return false;
        }

        let dirs = [
            DVec3::new(0.577_350_269, 0.591_371_213, 0.562_849_137),
            DVec3::new(-0.612_372_435, 0.491_237_819, 0.619_428_173),
            DVec3::new(0.471_938_211, -0.683_129_417, 0.557_391_823),
        ];

        'ray_loop: for raw_dir in dirs {
            let dir = raw_dir.normalize();
            let mut hits = 0usize;
            for bt in &self.tris {
                let [a, b, c] = bt.pts;
                let e1 = b - a;
                let e2 = c - a;
                let h = dir.cross(e2);
                let det = e1.dot(h);
                if det.abs() <= 1e-12 {
                    continue;
                }
                let inv_det = 1.0 / det;
                let s = pt - a;
                let u = inv_det * s.dot(h);
                if u < -1e-7 || u > 1.0 + 1e-7 {
                    continue;
                }
                let q = s.cross(e1);
                let v = inv_det * dir.dot(q);
                if v < -1e-7 || u + v > 1.0 + 1e-7 {
                    continue;
                }
                let t = inv_det * e2.dot(q);
                if t <= 1e-6 {
                    continue;
                }
                // Si el rayo rozó el borde de un triángulo, probar con la siguiente dirección irracional
                if u < 1e-6 || v < 1e-6 || (1.0 - u - v) < 1e-6 {
                    continue 'ray_loop;
                }
                hits += 1;
            }
            return hits % 2 == 1;
        }
        false
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum CsgPrimOp {
    Union,
    OuterShell,
    BMinusA,
    AMinusB,
    Intersect,
}

fn should_keep_csg_region(
    op: CsgPrimOp,
    sample_pt: DVec3,
    reg_normal: DVec3,
    shell_a: &SolidShell,
    shell_b: &SolidShell,
) -> bool {
    let on_a = shell_a.surface_outward_normal_at(sample_pt, reg_normal);
    let on_b = shell_b.surface_outward_normal_at(sample_pt, reg_normal);

    match (on_b, on_a) {
        (Some(_nb), None) => {
            let in_a = shell_a.contains_point_strictly(sample_pt);
            match op {
                CsgPrimOp::Union | CsgPrimOp::OuterShell | CsgPrimOp::BMinusA => !in_a,
                CsgPrimOp::AMinusB | CsgPrimOp::Intersect => in_a,
            }
        }
        (None, Some(_na)) => {
            let in_b = shell_b.contains_point_strictly(sample_pt);
            match op {
                CsgPrimOp::Union | CsgPrimOp::OuterShell | CsgPrimOp::AMinusB => !in_b,
                CsgPrimOp::BMinusA | CsgPrimOp::Intersect => in_b,
            }
        }
        (Some(nb), Some(na)) => {
            let same_dir = nb.dot(na) > 0.0;
            match op {
                CsgPrimOp::Union | CsgPrimOp::OuterShell | CsgPrimOp::Intersect => same_dir,
                CsgPrimOp::BMinusA | CsgPrimOp::AMinusB => !same_dir,
            }
        }
        (None, None) => false,
    }
}

/// Para `OUTER_SHELL`, elimina cavidades huecas internas completamente encerradas dentro de una cáscara exterior.
fn strip_internal_enclosed_shells(graph: &mut TopologicalGraph) {
    if graph.edges.len() < 8 || graph.faces.len() < 8 {
        return;
    }
    let mut adj: BTreeMap<VertexId, Vec<VertexId>> = BTreeMap::new();
    for e in graph.edges.values() {
        adj.entry(e.v1).or_default().push(e.v2);
        adj.entry(e.v2).or_default().push(e.v1);
    }

    let mut visited = BTreeSet::new();
    let mut components: Vec<BTreeSet<VertexId>> = Vec::new();
    for &vid in graph.vertices.keys() {
        if visited.contains(&vid) {
            continue;
        }
        let mut comp = BTreeSet::new();
        let mut stack = vec![vid];
        visited.insert(vid);
        while let Some(curr) = stack.pop() {
            comp.insert(curr);
            if let Some(nbrs) = adj.get(&curr) {
                for &nb in nbrs {
                    if visited.insert(nb) {
                        stack.push(nb);
                    }
                }
            }
        }
        if comp.len() >= 4 {
            components.push(comp);
        }
    }

    if components.len() <= 1 {
        return;
    }

    let comp_shells: Vec<SolidShell> = components
        .iter()
        .map(|vset| {
            let mut sub = TopologicalGraph::new();
            for e in graph.edges.values() {
                if vset.contains(&e.v1) && vset.contains(&e.v2) {
                    sub.add_sticky_segment_full(
                        graph.vertices[&e.v1],
                        graph.vertices[&e.v2],
                        false,
                        false,
                        false,
                    );
                }
            }
            rebuild_faces(&mut sub);
            SolidShell::from_graph(&sub)
        })
        .collect();

    let mut enclosed_vids = BTreeSet::new();
    for (idx, vset) in components.iter().enumerate() {
        let Some(&sample_vid) = vset.iter().next() else {
            continue;
        };
        let sample_pos = graph.vertices[&sample_vid];
        let mut inside_count = 0usize;
        for (other_idx, other_shell) in comp_shells.iter().enumerate() {
            if other_idx != idx && other_shell.contains_point_strictly(sample_pos) {
                inside_count += 1;
            }
        }
        if inside_count > 0 {
            enclosed_vids.extend(vset.iter().copied());
        }
    }

    if !enclosed_vids.is_empty() {
        let dead_eids: Vec<EdgeId> = graph
            .edges
            .iter()
            .filter(|(_, e)| enclosed_vids.contains(&e.v1) || enclosed_vids.contains(&e.v2))
            .map(|(&eid, _)| eid)
            .collect();
        for eid in dead_eids {
            graph.remove_edge(eid);
        }
        graph.prune_orphan_vertices();
        rebuild_faces(graph);
    }
}

fn evaluate_single_csg_op(
    base_work: &TopologicalGraph,
    shell_a: &SolidShell,
    shell_b: &SolidShell,
    soft_meta: &[(DVec3, DVec3, i32, bool, Option<DVec3>)],
    op: CsgPrimOp,
) -> Option<TopologicalGraph> {
    let mut work = base_work.clone();
    let subdivided = compute_raw_planar_regions(&work);
    if subdivided.is_empty() {
        return None;
    }

    let mut edge_surviving_normals: BTreeMap<EdgeId, Vec<DVec3>> = BTreeMap::new();
    let mut kept_atom_samples: Vec<(DVec3, DVec3)> = Vec::new();

    for reg in &subdivided {
        let sample = sample_interior_point_of_region(reg, &work.vertices);
        if should_keep_csg_region(op, sample, reg.normal, shell_a, shell_b) {
            kept_atom_samples.push((sample, reg.normal));
            for eid in collect_region_edge_ids(reg, &work) {
                edge_surviving_normals
                    .entry(eid)
                    .or_default()
                    .push(reg.normal);
            }
        }
    }

    if kept_atom_samples.is_empty() {
        return None;
    }

    // Eliminar aristas muertas y disolver costuras coplanares entre caras de igual plano
    let all_eids: Vec<EdgeId> = work.edges.keys().copied().collect();
    for eid in all_eids {
        let normals = edge_surviving_normals.get(&eid);
        let count = normals.map_or(0, |v| v.len());
        if count == 0 {
            work.remove_edge(eid);
        } else if count == 2 {
            let n_list = normals.unwrap();
            if n_list[0].dot(n_list[1]).abs() > 1.0 - 1e-5 {
                work.remove_edge(eid);
            }
        }
    }

    work.heal_collinear_degree2_vertices();
    work.prune_orphan_vertices();

    // Registrar como `void_cycles` las bocas de huecos / resaltes que no contienen ningún átomo conservado
    let cleaned_regions = compute_raw_planar_regions(&work);
    let mut new_void_cycles = BTreeSet::new();
    for reg in &cleaned_regions {
        let reg_face = Face {
            id: 0,
            normal: reg.normal,
            plane_d: reg.plane_d,
            basis_u: reg.basis_u,
            basis_v: reg.basis_v,
            outer_loop: reg.outer_loop.clone(),
            holes: reg.holes.clone(),
        };
        let reg_patch = PlanarPatch3D::from_face(&reg_face, &work.vertices, DVec3::ZERO);
        let has_kept_atom = kept_atom_samples
            .iter()
            .any(|&(pt, n)| reg_patch.contains_3d_point(pt, n));
        if !has_kept_atom {
            new_void_cycles.insert(canonical_cycle_signature(&reg.outer_loop));
        }
    }
    work.void_cycles = new_void_cycles;

    // Restaurar banderas `SOFT` y metadatos de curva en superficies cilíndricas/curvas sobrevivientes
    if !soft_meta.is_empty() {
        for edge in work.edges.values_mut() {
            let ea = work.vertices[&edge.v1];
            let eb = work.vertices[&edge.v2];
            for &(sa, sb, fl, sm, cc) in soft_meta {
                if TopologicalGraph::is_point_on_segment_3d(ea, sa, sb, EPSILON * 5.0)
                    && TopologicalGraph::is_point_on_segment_3d(eb, sa, sb, EPSILON * 5.0)
                {
                    edge.flags |= fl & edge_flags::SOFT;
                    if sm {
                        edge.is_smooth_curve = true;
                    }
                    if cc.is_some() {
                        edge.curve_center = cc;
                    }
                }
            }
        }
    }

    rebuild_faces(&mut work);
    if op == CsgPrimOp::OuterShell {
        strip_internal_enclosed_shells(&mut work);
    }

    if work.faces.len() < 4 || work.edges.is_empty() {
        None
    } else {
        Some(work)
    }
}

/// B2. Ejecuta una operación booleana sólida estilo SketchUp (`OUTER_SHELL`, `UNION`, `SUBTRACT`,
/// `INTERSECT`, `TRIM`, `SPLIT`) entre el cortador `graph_a` (transformado al espacio local de `B`
/// mediante `rel_a_to_b`) y el objetivo `graph_b`.
/// Devuelve los grafos sólidos resultantes en el espacio local de `B`.
pub fn evaluate_solid_boolean_pair(
    graph_a: &TopologicalGraph,
    rel_a_to_b: DMat4,
    graph_b: &TopologicalGraph,
    op: &str,
) -> Result<Vec<TopologicalGraph>, String> {
    let (solid_a, _, nm_a) = compute_solid_info(graph_a);
    if !solid_a {
        return Err(format!(
            "El primer grupo no es un sólido cerrado ({nm_a} aristas no-manifold o abiertas)"
        ));
    }
    let (solid_b, _, nm_b) = compute_solid_info(graph_b);
    if !solid_b {
        return Err(format!(
            "El grupo objetivo no es un sólido cerrado ({nm_b} aristas no-manifold o abiertas)"
        ));
    }

    let a_in_b = transform_graph_space(graph_a, rel_a_to_b);
    let shell_a = SolidShell::from_graph(&a_in_b);
    let shell_b = SolidShell::from_graph(graph_b);

    let mut base_work = TopologicalGraph::new();
    let mut soft_meta: Vec<(DVec3, DVec3, i32, bool, Option<DVec3>)> = Vec::new();

    for src in [graph_b, &a_in_b] {
        for edge in src.edges.values() {
            let p1 = src.vertices[&edge.v1];
            let p2 = src.vertices[&edge.v2];
            base_work.add_sticky_segment_full(p1, p2, false, false, false);
            if (edge.flags & edge_flags::SOFT) != 0
                || edge.is_smooth_curve
                || edge.curve_center.is_some()
            {
                soft_meta.push((p1, p2, edge.flags, edge.is_smooth_curve, edge.curve_center));
            }
        }
    }

    // Insertar todos los segmentos de intersección 3D entre triángulos no coplanares de `A` y `B`
    if shell_a.aabb_min.x - 1e-5 <= shell_b.aabb_max.x
        && shell_a.aabb_max.x + 1e-5 >= shell_b.aabb_min.x
        && shell_a.aabb_min.y - 1e-5 <= shell_b.aabb_max.y
        && shell_a.aabb_max.y + 1e-5 >= shell_b.aabb_min.y
        && shell_a.aabb_min.z - 1e-5 <= shell_b.aabb_max.z
        && shell_a.aabb_max.z + 1e-5 >= shell_b.aabb_min.z
    {
        for ta in &shell_a.tris {
            for tb in &shell_b.tris {
                if let Some((p0, p1)) = non_coplanar_tri_tri_segment_3d(ta, tb) {
                    base_work.add_sticky_segment_full(p0, p1, false, false, false);
                }
            }
        }
    }

    let op_upper = op.trim().to_ascii_uppercase();
    let mut results = Vec::new();
    match op_upper.as_str() {
        "UNION" => {
            if let Some(g) =
                evaluate_single_csg_op(&base_work, &shell_a, &shell_b, &soft_meta, CsgPrimOp::Union)
            {
                results.push(g);
            }
        }
        "OUTER_SHELL" => {
            if let Some(g) = evaluate_single_csg_op(
                &base_work,
                &shell_a,
                &shell_b,
                &soft_meta,
                CsgPrimOp::OuterShell,
            ) {
                results.push(g);
            }
        }
        "SUBTRACT" | "TRIM" => {
            if let Some(g) = evaluate_single_csg_op(
                &base_work,
                &shell_a,
                &shell_b,
                &soft_meta,
                CsgPrimOp::BMinusA,
            ) {
                results.push(g);
            }
        }
        "INTERSECT" => {
            if let Some(g) = evaluate_single_csg_op(
                &base_work,
                &shell_a,
                &shell_b,
                &soft_meta,
                CsgPrimOp::Intersect,
            ) {
                results.push(g);
            }
        }
        "SPLIT" => {
            for prim in [
                CsgPrimOp::BMinusA,
                CsgPrimOp::AMinusB,
                CsgPrimOp::Intersect,
            ] {
                if let Some(g) =
                    evaluate_single_csg_op(&base_work, &shell_a, &shell_b, &soft_meta, prim)
                {
                    results.push(g);
                }
            }
        }
        _ => {
            return Err(format!("Operación Solid Tools desconocida: {op}"));
        }
    }

    Ok(results)
}

// =============================================================================
// B3. SOFTEN / SMOOTH EDGES POR ÁNGULO DIEDRO (`0° – 180°` + COPLANARES)
// =============================================================================

/// Devuelve `+1` si `face` recorre `u -> v` y `-1` si recorre `v -> u` (en su contorno exterior o huecos).
fn half_edge_direction_in_face(face: &Face, u: VertexId, v: VertexId) -> i32 {
    let scan_loop = |lp: &[VertexId]| -> i32 {
        let n = lp.len();
        for i in 0..n {
            let a = lp[i];
            let b = lp[(i + 1) % n];
            if a == u && b == v {
                return 1;
            }
            if a == v && b == u {
                return -1;
            }
        }
        0
    };
    let d = scan_loop(&face.outer_loop);
    if d != 0 {
        return d;
    }
    for h in &face.holes {
        let dh = scan_loop(h);
        if dh != 0 {
            return dh;
        }
    }
    0
}

/// Calcula el ángulo de pliegue (crease angle) en grados `[0°, 180°]` entre dos caras que comparten `(u, v)`.
/// `0°` corresponde a dos caras coplanares continuas; `90°` a una esquina ortogonal de cubo.
fn compute_edge_crease_angle_deg(f1: &Face, f2: &Face, u: VertexId, v: VertexId) -> f64 {
    let d1 = half_edge_direction_in_face(f1, u, v);
    let d2 = half_edge_direction_in_face(f2, u, v);
    // Si ambas caras recorren `(u, v)` en sentidos opuestos (`d1 * d2 < 0`), `+f1.normal` y `+f2.normal`
    // tienen orientación consistente; si lo recorren en el mismo sentido, una normal está invertida respecto a la otra.
    let n2_consistent = if d1 != 0 && d2 != 0 && d1 == d2 {
        -f2.normal
    } else {
        f2.normal
    };
    let cos_val = f1.normal.dot(n2_consistent).clamp(-1.0, 1.0);
    cos_val.acos().to_degrees()
}

/// B3. Suaviza o endurece aristas según el ángulo umbral `max_angle_deg` (`0°..=180°`) y `soften_coplanar`,
/// replicando exactamente la bandeja *Soften / Smooth Edges* de SketchUp.
pub fn soften_edges_by_angle(
    graph: &mut TopologicalGraph,
    sel: &SelectionSet,
    max_angle_deg: f64,
    soften_coplanar: bool,
    only_selected: bool,
) -> usize {
    let clamped_deg = max_angle_deg.clamp(0.0, 180.0);

    let candidate_eids: Vec<EdgeId> = graph
        .edges
        .iter()
        .filter_map(|(&eid, edge)| {
            if edge.adjacent_faces.len() != 2 {
                return None;
            }
            if !only_selected {
                return Some(eid);
            }
            if sel.edges.contains(&eid) {
                return Some(eid);
            }
            // Si el usuario seleccionó una Superficie Curva o conjunto de caras, actuar sobre sus costuras internas
            let f1_sel = sel.faces.contains(&edge.adjacent_faces[0]);
            let f2_sel = sel.faces.contains(&edge.adjacent_faces[1]);
            if f1_sel && f2_sel {
                Some(eid)
            } else {
                None
            }
        })
        .collect();

    let mut modified = 0usize;
    for eid in candidate_eids {
        let (u, v, fid1, fid2, old_flags) = {
            let e = &graph.edges[&eid];
            (
                e.v1,
                e.v2,
                e.adjacent_faces[0],
                e.adjacent_faces[1],
                e.flags,
            )
        };
        let (Some(f1), Some(f2)) = (graph.faces.get(&fid1), graph.faces.get(&fid2)) else {
            continue;
        };

        let crease_deg = compute_edge_crease_angle_deg(f1, f2, u, v);
        let is_coplanar = crease_deg <= 0.15;
        let should_soften = if is_coplanar {
            soften_coplanar
        } else {
            crease_deg <= clamped_deg + 1e-6
        };

        let new_flags = if should_soften {
            old_flags | edge_flags::SOFT
        } else {
            old_flags & !edge_flags::SOFT
        };

        if new_flags != old_flags {
            if let Some(e) = graph.edges.get_mut(&eid) {
                e.flags = new_flags;
            }
            modified += 1;
        }
    }

    modified
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::operations::{add_sticky_polyline, compute_circle_or_polygon, push_pull_face};

    fn make_box(x0: f64, y0: f64, z0: f64, x1: f64, y1: f64, z1: f64) -> TopologicalGraph {
        let mut g = TopologicalGraph::new();
        let pts = vec![
            DVec3::new(x0, y0, z0),
            DVec3::new(x1, y0, z0),
            DVec3::new(x1, y1, z0),
            DVec3::new(x0, y1, z0),
        ];
        add_sticky_polyline(&mut g, &pts, true, true);
        let fid = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, fid, z1 - z0).unwrap();
        g
    }

    #[test]
    fn test_solid_info_watertight_vs_open_box() {
        let mut cube = make_box(0.0, 0.0, 0.0, 2.0, 3.0, 4.0);
        let (is_solid, vol, nm) = compute_solid_info(&cube);
        assert!(is_solid);
        assert_eq!(nm, 0);
        assert!((vol - 24.0).abs() < 1e-6, "vol={vol}");

        // Añadir un alambre suelto rompe la condición de sólido cerrado (`nm == 1`)
        cube.add_sticky_segment(DVec3::new(0.0, 0.0, 4.0), DVec3::new(0.0, 0.0, 5.5));
        let (is_solid2, _, nm2) = compute_solid_info(&cube);
        assert!(!is_solid2);
        assert_eq!(nm2, 1);
    }

    #[test]
    fn test_intersect_faces_two_crossing_boxes_is_idempotent() {
        let mut target = make_box(0.0, 0.0, 0.0, 4.0, 4.0, 4.0);
        let cutter = make_box(2.0, 1.0, 1.0, 6.0, 3.0, 3.0);
        let faces_before = target.faces.len();

        let cuts1 = intersect_faces_in_graph(&mut target, None, &[(cutter.clone(), DMat4::IDENTITY)], false);
        assert!(cuts1 >= 4, "Se esperaban >= 4 cortes, hubo {cuts1}");
        assert!(
            target.faces.len() > faces_before,
            "La pared x=4 debía dividirse por la huella del cortador"
        );

        // Ejecutar por segunda vez debe ser idempotente (`0` cortes nuevos)
        let cuts2 = intersect_faces_in_graph(&mut target, None, &[(cutter, DMat4::IDENTITY)], false);
        assert_eq!(cuts2, 0);
    }

    #[test]
    fn test_solid_union_flush_touching_cubes_fuses_seamlessly() {
        let cube_b = make_box(0.0, 0.0, 0.0, 2.0, 2.0, 2.0);
        let cube_a = make_box(0.0, 0.0, 0.0, 2.0, 2.0, 2.0);
        let rel = DMat4::from_translation(DVec3::new(2.0, 0.0, 0.0));

        let res = evaluate_solid_boolean_pair(&cube_a, rel, &cube_b, "UNION").unwrap();
        assert_eq!(res.len(), 1);
        let united = &res[0];
        let (is_solid, vol, nm) = compute_solid_info(united);
        assert!(is_solid, "nm={nm}, faces={}", united.faces.len());
        assert!((vol - 16.0).abs() < 1e-6, "vol={vol}");
        // Las paredes y costuras coplanares deben haberse fundido en un prisma limpio de 6 caras
        assert_eq!(united.faces.len(), 6);
        assert_eq!(united.edges.len(), 12);
    }

    #[test]
    fn test_solid_subtract_blind_pocket_and_corner_notch() {
        let base = make_box(0.0, 0.0, 0.0, 4.0, 4.0, 4.0); // 64 m3
        // Bolsillo ciego de 2x2x2 hundido en la cara superior z=4 (volumen 8 m3 -> resta 56 m3)
        let pocket = make_box(1.0, 1.0, 2.0, 3.0, 3.0, 5.0);
        let res = evaluate_solid_boolean_pair(&pocket, DMat4::IDENTITY, &base, "SUBTRACT").unwrap();
        assert_eq!(res.len(), 1);
        let carved = &res[0];
        let (is_solid, vol, nm) = compute_solid_info(carved);
        assert!(is_solid, "Bolsillo ciego debe ser sólido manifold, nm={nm}");
        assert!((vol - 56.0).abs() < 1e-6, "vol={vol}");
    }

    #[test]
    fn test_solid_split_produces_three_watertight_pieces_preserving_volume() {
        let box_b = make_box(0.0, 0.0, 0.0, 3.0, 3.0, 3.0); // 27 m3
        let box_a = make_box(1.5, 0.0, 0.0, 4.5, 3.0, 3.0); // 27 m3, intersección 1.5x3x3 = 13.5 m3

        let pieces = evaluate_solid_boolean_pair(&box_a, DMat4::IDENTITY, &box_b, "SPLIT").unwrap();
        assert_eq!(pieces.len(), 3);
        let mut total_vol = 0.0;
        for p in &pieces {
            let (is_solid, vol, nm) = compute_solid_info(p);
            assert!(is_solid, "Pieza SPLIT no es sólida: nm={nm}");
            assert!((vol - 13.5).abs() < 1e-6, "vol pieza={vol}");
            total_vol += vol;
        }
        assert!((total_vol - 40.5).abs() < 1e-5);

        // Y volver a unir las 3 piezas con OUTER_SHELL debe reconstruir el bloque completo de 40.5 m³
        let step1 = evaluate_solid_boolean_pair(&pieces[1], DMat4::IDENTITY, &pieces[0], "OUTER_SHELL").unwrap();
        assert_eq!(step1.len(), 1);
        let step2 = evaluate_solid_boolean_pair(&pieces[2], DMat4::IDENTITY, &step1[0], "OUTER_SHELL").unwrap();
        assert_eq!(step2.len(), 1);
        let (ok_re, vol_re, nm_re) = compute_solid_info(&step2[0]);
        assert!(ok_re, "Re-union OUTER_SHELL fallo: nm={nm_re}, faces={}, edges={}", step2[0].faces.len(), step2[0].edges.len());
        assert!((vol_re - 40.5).abs() < 1e-5, "vol_re={vol_re}");
    }

    #[test]
    fn test_soften_edges_by_angle_on_12_sided_prism() {
        let mut g = TopologicalGraph::new();
        let (pts, _) = compute_circle_or_polygon(
            DVec3::ZERO,
            DVec3::new(1.0, 0.0, 0.0),
            DVec3::Z,
            12,
        )
        .unwrap();
        add_sticky_polyline(&mut g, &pts, true, true);
        let fid = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, fid, 2.0).unwrap();

        let sel = SelectionSet::default();
        // En un prisma de 12 lados, las aristas laterales tienen ángulo diedro 30° y las tapas 90°.
        let mod_35 = soften_edges_by_angle(&mut g, &sel, 35.0, false, false);
        assert_eq!(mod_35, 12);
        let soft_count = g
            .edges
            .values()
            .filter(|e| (e.flags & edge_flags::SOFT) != 0)
            .count();
        assert_eq!(soft_count, 12);

        // Bajar el umbral a 15° debe volver a endurecer las 12 aristas laterales
        let mod_15 = soften_edges_by_angle(&mut g, &sel, 15.0, false, false);
        assert_eq!(mod_15, 12);
        assert_eq!(
            g.edges
                .values()
                .filter(|e| (e.flags & edge_flags::SOFT) != 0)
                .count(),
            0
        );
    }
}
