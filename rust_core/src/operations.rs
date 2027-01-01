use glam::{DMat3, DMat4, DQuat, DVec2, DVec3};
use pyo3::prelude::*;
use std::collections::{BTreeMap, BTreeSet, VecDeque};

use crate::faces::{compute_raw_planar_regions, point_in_face_2d, rebuild_faces, RawPlanarRegion};
use crate::mesher::triangulate_face;
use crate::selection::SelectionSet;
use crate::topology::{
    canonical_cycle_signature, edge_flags, EdgeId, Face, FaceId, TopologicalGraph, VertexId,
    EPSILON,
};

/// Información de una cara seleccionada bajo el cursor (para Push/Pull, Offset, Rectángulo sobre cara)
#[pyclass(get_all)]
#[derive(Debug, Clone)]
pub struct PickedFaceInfo {
    pub face_id: u64,
    pub hit_world: [f64; 3],
    /// Normal orientada hacia la cámara en espacio mundo
    pub normal_world: [f64; 3],
    /// Signo (+1 o -1) que relaciona `normal_world` con `face.normal` interna
    pub normal_sign: f64,
    pub basis_u_world: [f64; 3],
    pub basis_v_world: [f64; 3],
    pub outer_world: Vec<[f64; 3]>,
    pub holes_world: Vec<Vec<[f64; 3]>>,
    /// Distancias mundo firmadas (respecto a `normal_world`) hacia caras paralelas opuestas (p.ej. espesor de muro -0.20m)
    pub opposing_world_distances: Vec<f64>,
}

pub(crate) fn nearest_face_hit(
    graph: &TopologicalGraph,
    ray_origin_world: DVec3,
    ray_dir_world: DVec3,
    model_matrix: DMat4,
) -> Option<(f64, &Face, DVec3)> {
    if graph.faces.is_empty() {
        return None;
    }
    let inv_model = model_matrix.inverse();
    let orig_local = inv_model.transform_point3(ray_origin_world);
    let dir_local = inv_model.transform_vector3(ray_dir_world);

    let mut best: Option<(f64, &Face, DVec3)> = None;

    for face in graph.faces.values() {
        let denom = face.normal.dot(dir_local);
        if denom.abs() <= 1e-8 {
            continue;
        }
        let t = (face.plane_d - face.normal.dot(orig_local)) / denom;
        if t <= 1e-6 {
            continue;
        }
        if best.as_ref().map_or(false, |(bt, _, _)| t >= *bt) {
            continue;
        }
        let hit_local = orig_local + dir_local * t;
        let origin_plane = face.normal * face.plane_d;
        let rel = hit_local - origin_plane;
        let pt_2d = DVec2::new(rel.dot(face.basis_u), rel.dot(face.basis_v));

        if point_in_face_2d(pt_2d, face, &graph.vertices) {
            best = Some((t, face, hit_local));
        }
    }

    best
}

pub fn pick_face_by_ray(
    graph: &TopologicalGraph,
    ray_origin_world: DVec3,
    ray_dir_world: DVec3,
    model_matrix: DMat4,
) -> Option<PickedFaceInfo> {
    let (_, face, hit_local) =
        nearest_face_hit(graph, ray_origin_world, ray_dir_world, model_matrix)?;
    let hit_world = model_matrix.transform_point3(hit_local);

    let raw_n_world = model_matrix
        .transform_vector3(face.normal)
        .normalize_or_zero();
    let sign = if raw_n_world.dot(ray_dir_world) > 0.0 {
        -1.0
    } else {
        1.0
    };
    let oriented_n_world = raw_n_world * sign;
    let u_world = model_matrix
        .transform_vector3(face.basis_u)
        .normalize_or_zero();
    let v_world = (oriented_n_world.cross(u_world)).normalize_or_zero();

    let outer_world: Vec<[f64; 3]> = face
        .outer_loop
        .iter()
        .map(|vid| model_matrix.transform_point3(graph.vertices[vid]).to_array())
        .collect();

    let holes_world: Vec<Vec<[f64; 3]>> = face
        .holes
        .iter()
        .map(|h| {
            h.iter()
                .map(|vid| model_matrix.transform_point3(graph.vertices[vid]).to_array())
                .collect()
        })
        .collect();

    // Detectar distancias hacia caras paralelas opuestas detrás/delante de `hit_local` (imán de espesor de muro!)
    let mut opposing_world_distances: Vec<f64> = Vec::new();
    let tris = triangulate_face(face, &graph.vertices);
    let sample_local = if let Some(&[va, vb, vc]) = tris.first() {
        (graph.vertices[&va] + graph.vertices[&vb] + graph.vertices[&vc]) / 3.0
    } else {
        hit_local
    };
    let oriented_local_n = face.normal * sign;
    for (&other_id, other) in &graph.faces {
        if other_id == face.id {
            continue;
        }
        if other.normal.dot(face.normal).abs() > 1.0 - 1e-5 {
            let denom = other.normal.dot(oriented_local_n);
            if denom.abs() <= 1e-8 {
                continue;
            }
            let dist_local = (other.plane_d - other.normal.dot(sample_local)) / denom;
            if dist_local.abs() <= 1e-4 {
                continue;
            }
            let proj_pt = sample_local + oriented_local_n * dist_local;
            let origin_other = other.normal * other.plane_d;
            let rel = proj_pt - origin_other;
            let p2 = DVec2::new(rel.dot(other.basis_u), rel.dot(other.basis_v));
            if point_in_face_2d(p2, other, &graph.vertices) {
                let w_delta = model_matrix.transform_vector3(oriented_local_n * dist_local);
                let signed_w = w_delta.length() * dist_local.signum();
                if !opposing_world_distances
                    .iter()
                    .any(|&d| (d - signed_w).abs() <= 1e-4)
                {
                    opposing_world_distances.push(signed_w);
                }
            }
        }
    }

    Some(PickedFaceInfo {
        face_id: face.id,
        hit_world: hit_world.to_array(),
        normal_world: oriented_n_world.to_array(),
        normal_sign: sign,
        basis_u_world: u_world.to_array(),
        basis_v_world: v_world.to_array(),
        outer_world,
        holes_world,
        opposing_world_distances,
    })
}

/// Inserta una polilínea abierta o cerrada trazada por el usuario y reconstruye caras al final
pub fn add_sticky_polyline(
    graph: &mut TopologicalGraph,
    pts: &[DVec3],
    closed: bool,
    heal_voids: bool,
) -> usize {
    if pts.len() < 2 {
        return 0;
    }
    let mut created = 0;
    for pair in pts.windows(2) {
        created += graph.add_sticky_segment_full(pair[0], pair[1], true, heal_voids, false);
    }
    if closed && pts.len() >= 3 {
        created += graph.add_sticky_segment_full(*pts.last().unwrap(), pts[0], true, heal_voids, false);
    }
    rebuild_faces(graph);
    created
}

// =============================================================================
// MOTOR BOOLEANO PLANAR XOR PARA PUSH / PULL VOLUMÉTRICO LIMPIO
// =============================================================================
#[derive(Debug, Clone)]
pub(crate) struct PlanarPatch3D {
    pub(crate) normal: DVec3,
    pub(crate) plane_d: f64,
    pub(crate) basis_u: DVec3,
    pub(crate) basis_v: DVec3,
    pub(crate) outer_2d: Vec<DVec2>,
    pub(crate) holes_2d: Vec<Vec<DVec2>>,
}

impl PlanarPatch3D {
    pub(crate) fn from_face(face: &Face, vertices: &BTreeMap<VertexId, DVec3>, offset: DVec3) -> Self {
        let new_d = face.plane_d + face.normal.dot(offset);
        let origin = face.normal * new_d;
        let proj = |vid: &VertexId| -> DVec2 {
            let rel = (vertices[vid] + offset) - origin;
            DVec2::new(rel.dot(face.basis_u), rel.dot(face.basis_v))
        };
        let outer_2d = face.outer_loop.iter().map(proj).collect();
        let holes_2d = face
            .holes
            .iter()
            .map(|h| h.iter().map(proj).collect())
            .collect();
        Self {
            normal: face.normal,
            plane_d: new_d,
            basis_u: face.basis_u,
            basis_v: face.basis_v,
            outer_2d,
            holes_2d,
        }
    }

    fn from_quad(a: DVec3, b: DVec3, c: DVec3, d: DVec3) -> Option<Self> {
        let cross = (b - a).cross(d - a);
        let len = cross.length();
        if len <= EPSILON * EPSILON {
            return None;
        }
        let normal = cross / len;
        let plane_d = normal.dot(a);
        let ref_axis = if normal.z.abs() < 0.9 { DVec3::Z } else { DVec3::X };
        let basis_u = ref_axis.cross(normal).normalize();
        let basis_v = normal.cross(basis_u).normalize();
        let origin = normal * plane_d;
        let proj = |p: DVec3| -> DVec2 {
            let rel = p - origin;
            DVec2::new(rel.dot(basis_u), rel.dot(basis_v))
        };
        Some(Self {
            normal,
            plane_d,
            basis_u,
            basis_v,
            outer_2d: vec![proj(a), proj(b), proj(c), proj(d)],
            holes_2d: Vec::new(),
        })
    }

    fn from_polygon_3d(outer_pts: &[DVec3], holes_pts: &[Vec<DVec3>]) -> Option<Self> {
        let mut clean_outer: Vec<DVec3> = Vec::with_capacity(outer_pts.len());
        for &p in outer_pts {
            if clean_outer
                .last()
                .map_or(true, |last| last.distance_squared(p) > EPSILON * EPSILON)
            {
                clean_outer.push(p);
            }
        }
        if clean_outer.len() >= 2
            && clean_outer[0].distance_squared(*clean_outer.last().unwrap()) <= EPSILON * EPSILON
        {
            clean_outer.pop();
        }
        if clean_outer.len() < 3 {
            return None;
        }

        // Método de Newell para normal exacta de cualquier polígono 3D planar (incluso con vértices colineales)
        let mut n_acc = DVec3::ZERO;
        let m = clean_outer.len();
        for i in 0..m {
            let curr = clean_outer[i];
            let next = clean_outer[(i + 1) % m];
            n_acc.x += (curr.y - next.y) * (curr.z + next.z);
            n_acc.y += (curr.z - next.z) * (curr.x + next.x);
            n_acc.z += (curr.x - next.x) * (curr.y + next.y);
        }
        let len = n_acc.length();
        if len <= EPSILON * EPSILON {
            return None;
        }
        let normal = n_acc / len;
        let plane_d = normal.dot(clean_outer[0]);
        let ref_axis = if normal.z.abs() < 0.9 { DVec3::Z } else { DVec3::X };
        let basis_u = ref_axis.cross(normal).normalize();
        let basis_v = normal.cross(basis_u).normalize();
        let origin = normal * plane_d;
        let proj = |p: DVec3| -> DVec2 {
            let rel = p - origin;
            DVec2::new(rel.dot(basis_u), rel.dot(basis_v))
        };

        let outer_2d: Vec<DVec2> = clean_outer.into_iter().map(proj).collect();
        let mut holes_2d: Vec<Vec<DVec2>> = Vec::new();
        for h in holes_pts {
            let mut ch: Vec<DVec3> = Vec::new();
            for &p in h {
                if ch
                    .last()
                    .map_or(true, |last| last.distance_squared(p) > EPSILON * EPSILON)
                {
                    ch.push(p);
                }
            }
            if ch.len() >= 2 && ch[0].distance_squared(*ch.last().unwrap()) <= EPSILON * EPSILON {
                ch.pop();
            }
            if ch.len() >= 3 {
                holes_2d.push(ch.into_iter().map(proj).collect());
            }
        }

        Some(Self {
            normal,
            plane_d,
            basis_u,
            basis_v,
            outer_2d,
            holes_2d,
        })
    }

    pub(crate) fn contains_3d_point(&self, pt: DVec3, region_normal: DVec3) -> bool {
        if self.normal.dot(region_normal).abs() < 1.0 - 1e-5 {
            return false;
        }
        if (self.normal.dot(pt) - self.plane_d).abs() > 2e-5 {
            return false;
        }
        let origin = self.normal * self.plane_d;
        let rel = pt - origin;
        let p2 = DVec2::new(rel.dot(self.basis_u), rel.dot(self.basis_v));

        if !point_in_ring_2d(p2, &self.outer_2d) {
            return false;
        }
        for h in &self.holes_2d {
            if point_in_ring_2d(p2, h) {
                return false;
            }
        }
        true
    }
}

pub(crate) fn point_in_ring_2d(pt: DVec2, ring: &[DVec2]) -> bool {
    let n = ring.len();
    if n < 3 {
        return false;
    }
    let mut inside = false;
    for i in 0..n {
        let a = ring[i];
        let b = ring[(i + 1) % n];
        if (a.y > pt.y) != (b.y > pt.y) {
            let x_ix = a.x + (pt.y - a.y) * (b.x - a.x) / (b.y - a.y);
            if pt.x < x_ix {
                inside = !inside;
            }
        }
    }
    inside
}

pub(crate) fn sample_interior_point_of_region(
    reg: &RawPlanarRegion,
    vertices: &BTreeMap<VertexId, DVec3>,
) -> DVec3 {
    let temp_face = Face {
        id: 0,
        normal: reg.normal,
        plane_d: reg.plane_d,
        basis_u: reg.basis_u,
        basis_v: reg.basis_v,
        outer_loop: reg.outer_loop.clone(),
        holes: reg.holes.clone(),
    };
    let tris = triangulate_face(&temp_face, vertices);
    if let Some(&[va, vb, vc]) = tris.first() {
        (vertices[&va] + vertices[&vb] + vertices[&vc]) / 3.0
    } else {
        let sum: DVec3 = reg.outer_loop.iter().map(|v| vertices[v]).sum();
        sum / (reg.outer_loop.len() as f64)
    }
}

pub(crate) fn collect_region_edge_ids(reg: &RawPlanarRegion, graph: &TopologicalGraph) -> Vec<EdgeId> {
    let mut eids = Vec::new();
    let mut add_loop = |lp: &[VertexId]| {
        let n = lp.len();
        for i in 0..n {
            let a = lp[i];
            let b = lp[(i + 1) % n];
            let key = if a < b { (a, b) } else { (b, a) };
            if let Some(&eid) = graph.edge_lookup.get(&key) {
                eids.push(eid);
            }
        }
    };
    add_loop(&reg.outer_loop);
    for h in &reg.holes {
        add_loop(h);
    }
    eids
}

/// Push/Pull volumétrico estilo SketchUp basado en diferencia simétrica planar (XOR):
/// - Extruye plantas 2D formando sólidos cerrados.
/// - Recorta limpiamente muros, esquinas y techos al empujar sub-caras hacia adentro o hasta la base (0 geometría basura).
/// - Abre vanos pasantes limpios de puertas y ventanas (eliminando incluso el umbral inferior si corta el borde).
/// - Disuelve costuras autogeneradas entre caras coplanares y cura vértices colineales de grado 2.
pub fn push_pull_face(
    graph: &mut TopologicalGraph,
    face_id: FaceId,
    signed_distance: f64,
) -> Result<(), String> {
    push_pull_face_ex(graph, face_id, signed_distance, false)
}

pub fn push_pull_face_ex(
    graph: &mut TopologicalGraph,
    face_id: FaceId,
    signed_distance: f64,
    create_new_face: bool,
) -> Result<(), String> {
    if signed_distance.abs() <= EPSILON {
        return Ok(());
    }
    let face = graph
        .faces
        .get(&face_id)
        .cloned()
        .ok_or_else(|| format!("Cara {face_id} no encontrada"))?;
    let src_mat = graph.get_face_material(face_id);

    let delta = face.normal * signed_distance;

    // 1. Fotografía de caras existentes y líneas guía sueltas antes de subdividir el grafo
    let old_patches: Vec<PlanarPatch3D> = graph
        .faces
        .values()
        .map(|f| PlanarPatch3D::from_face(f, &graph.vertices, DVec3::ZERO))
        .collect();

    let old_loose_wires: Vec<(DVec3, DVec3)> = graph
        .edges
        .values()
        .filter(|e| e.adjacent_faces.is_empty())
        .map(|e| (graph.vertices[&e.v1], graph.vertices[&e.v2]))
        .collect();

    // 2. Determinar si `face` ya pertenece a un volumen 3D o si la extrusión impacta otra cara
    let mut local_plane_verts: BTreeSet<VertexId> = face.outer_loop.iter().copied().collect();
    for h in &face.holes {
        local_plane_verts.extend(h.iter().copied());
    }

    let tris = triangulate_face(&face, &graph.vertices);
    let sample_local = if let Some(&[va, vb, vc]) = tris.first() {
        (graph.vertices[&va] + graph.vertices[&vb] + graph.vertices[&vc]) / 3.0
    } else {
        let sum: DVec3 = face.outer_loop.iter().map(|v| graph.vertices[v]).sum();
        sum / (face.outer_loop.len() as f64)
    };

    for (&other_id, other) in &graph.faces {
        if other_id == face_id {
            continue;
        }
        if other.normal.dot(face.normal).abs() > 1.0 - 1e-5
            && (other.normal.dot(sample_local) - other.plane_d).abs() <= 1e-4
        {
            let shares = other
                .holes
                .iter()
                .any(|h| canonical_cycle_signature(h) == canonical_cycle_signature(&face.outer_loop))
                || other.outer_loop.iter().any(|v| local_plane_verts.contains(v));
            if shares {
                local_plane_verts.extend(other.outer_loop.iter().copied());
                for h in &other.holes {
                    local_plane_verts.extend(h.iter().copied());
                }
            }
        }
    }

    let mut attached_to_3d_volume = false;
    for edge in graph.edges.values() {
        if !local_plane_verts.contains(&edge.v1) && !local_plane_verts.contains(&edge.v2) {
            continue;
        }
        let on1 = (face.normal.dot(graph.vertices[&edge.v1]) - face.plane_d).abs() <= 1e-4;
        let on2 = (face.normal.dot(graph.vertices[&edge.v2]) - face.plane_d).abs() <= 1e-4;
        if on1 ^ on2 {
            attached_to_3d_volume = true;
            break;
        }
    }

    let dest_sample = sample_local + delta;
    let hits_opposing_face = old_patches
        .iter()
        .any(|p| p.contains_3d_point(dest_sample, face.normal));

    let xor_source_cap = !create_new_face && (attached_to_3d_volume || hits_opposing_face);

    // Si estamos desplazando/cortando una cara de un sólido 3D, las aristas propias de `face` dejan de ser
    // trazos fijos de usuario para que puedan disolverse o eliminarse si quedan en una pared coplanar o aire.
    if xor_source_cap {
        let mut demote_loop = |lp: &[VertexId]| {
            let n = lp.len();
            for i in 0..n {
                let a = lp[i];
                let b = lp[(i + 1) % n];
                let key = if a < b { (a, b) } else { (b, a) };
                if let Some(&eid) = graph.edge_lookup.get(&key) {
                    if let Some(e) = graph.edges.get_mut(&eid) {
                        e.user_drawn = false;
                    }
                }
            }
        };
        demote_loop(&face.outer_loop);
        for h in &face.holes {
            demote_loop(h);
        }
    }

    // 3. Construir las caras frontera del prisma barrido `F x [0, delta]` e insertar sus aristas
    let mut prism_patches: Vec<PlanarPatch3D> = Vec::new();
    if xor_source_cap {
        prism_patches.push(PlanarPatch3D::from_face(&face, &graph.vertices, DVec3::ZERO));
    }
    prism_patches.push(PlanarPatch3D::from_face(&face, &graph.vertices, delta));

    let mut all_loops = Vec::with_capacity(1 + face.holes.len());
    all_loops.push(face.outer_loop.clone());
    all_loops.extend(face.holes.iter().cloned());

    // Registrar qué generatrices laterales deben ser `SOFT` (vértices donde se unen 2 aristas curvas suaves)
    // y propagar metadatos de curva `(is_smooth_curve, curve_center + delta, new_curve_id)` a la tapa desplazada.
    let mut soft_generatrices: Vec<(DVec3, DVec3)> = Vec::new();
    let mut dst_curve_meta: Vec<(DVec3, DVec3, bool, Option<DVec3>, Option<u64>)> = Vec::new();
    let mut dst_curve_id_map: BTreeMap<u64, u64> = BTreeMap::new();

    for lp in &all_loops {
        let src_pts: Vec<DVec3> = lp.iter().map(|vid| graph.vertices[vid]).collect();
        let dst_pts: Vec<DVec3> = src_pts.iter().map(|&p| p + delta).collect();
        let n = src_pts.len();

        let mut edge_smooth = vec![false; n];
        let mut raw_meta = Vec::new();
        for i in 0..n {
            let va = lp[i];
            let vb = lp[(i + 1) % n];
            let key = if va < vb { (va, vb) } else { (vb, va) };
            if let Some(e) = graph.edge_lookup.get(&key).and_then(|eid| graph.edges.get(eid)) {
                edge_smooth[i] = e.is_smooth_curve;
                if e.is_smooth_curve || e.curve_center.is_some() || e.curve_id.is_some() {
                    raw_meta.push((
                        dst_pts[i],
                        dst_pts[(i + 1) % n],
                        e.is_smooth_curve,
                        e.curve_center.map(|c| c + delta),
                        e.curve_id,
                    ));
                }
            }
        }
        for (pa, pb, sm, cc, old_cid) in raw_meta {
            let mapped_cid = old_cid.map(|oc| {
                *dst_curve_id_map
                    .entry(oc)
                    .or_insert_with(|| graph.allocate_curve_id())
            });
            dst_curve_meta.push((pa, pb, sm, cc, mapped_cid));
        }

        for i in 0..n {
            let prev_idx = (i + n - 1) % n;
            if edge_smooth[prev_idx] && edge_smooth[i] {
                soft_generatrices.push((src_pts[i], dst_pts[i]));
            }
        }

        for i in 0..n {
            let next_i = (i + 1) % n;
            if let Some(q_patch) =
                PlanarPatch3D::from_quad(src_pts[i], src_pts[next_i], dst_pts[next_i], dst_pts[i])
            {
                prism_patches.push(q_patch);
            }
            graph.add_sticky_segment_full(src_pts[i], dst_pts[i], false, false, false);
        }
        for i in 0..n {
            let next_i = (i + 1) % n;
            graph.add_sticky_segment_full(dst_pts[i], dst_pts[next_i], false, false, false);
        }
    }

    let eval_region_keep = |reg: &RawPlanarRegion, verts: &BTreeMap<VertexId, DVec3>| -> bool {
        let sample = sample_interior_point_of_region(reg, verts);
        let in_old = old_patches
            .iter()
            .any(|p| p.contains_3d_point(sample, reg.normal));
        let prism_hits = prism_patches
            .iter()
            .filter(|p| p.contains_3d_point(sample, reg.normal))
            .count();
        in_old ^ (prism_hits % 2 == 1)
    };

    // 4. Evaluar todas las regiones elementales tras la subdivisión y clasificar aristas
    let subdivided_regions = compute_raw_planar_regions(graph);
    let mut edge_surviving_normals: BTreeMap<EdgeId, Vec<DVec3>> = BTreeMap::new();

    for reg in &subdivided_regions {
        if eval_region_keep(reg, &graph.vertices) {
            for eid in collect_region_edge_ids(reg, graph) {
                edge_surviving_normals
                    .entry(eid)
                    .or_default()
                    .push(reg.normal);
            }
        }
    }

    let was_loose_wire = |p1: DVec3, p2: DVec3| -> bool {
        let mid = (p1 + p2) * 0.5;
        old_loose_wires.iter().any(|&(la, lb)| {
            TopologicalGraph::is_point_on_segment_3d(mid, la, lb, EPSILON * 5.0)
                && TopologicalGraph::is_point_on_segment_3d(p1, la, lb, EPSILON * 5.0)
                && TopologicalGraph::is_point_on_segment_3d(p2, la, lb, EPSILON * 5.0)
        })
    };

    // Regla A (eliminar aristas muertas recortadas) y Regla B (disolver costuras coplanares autogeneradas)
    let all_eids: Vec<EdgeId> = graph.edges.keys().copied().collect();
    for eid in all_eids {
        let edge = &graph.edges[&eid];
        let p1 = graph.vertices[&edge.v1];
        let p2 = graph.vertices[&edge.v2];
        let normals = edge_surviving_normals.get(&eid);
        let count = normals.map_or(0, |v| v.len());

        if count == 0 {
            if !was_loose_wire(p1, p2) {
                graph.remove_edge(eid);
            }
        } else if count == 2 && !edge.user_drawn {
            let n_list = normals.unwrap();
            if n_list[0].dot(n_list[1]).abs() > 1.0 - 1e-5 {
                graph.remove_edge(eid);
            }
        }
    }

    // Regla C: Curar vértices colineales de grado 2 dejados por costuras disueltas y limpiar huérfanos
    graph.heal_collinear_degree2_vertices();
    graph.prune_orphan_vertices();

    // Regla D: Recalcular `void_cycles` exactos (vanos de ventanas/puertas que conservan su marco)
    let cleaned_regions = compute_raw_planar_regions(graph);
    let mut new_void_cycles = BTreeSet::new();
    for reg in &cleaned_regions {
        if !eval_region_keep(reg, &graph.vertices) {
            new_void_cycles.insert(canonical_cycle_signature(&reg.outer_loop));
        }
    }
    graph.void_cycles = new_void_cycles;

    // 5. Aplicar suavizado `SOFT` en generatrices de cilindros/arcos y propagar centros de curva a la tapa
    if !soft_generatrices.is_empty() || !dst_curve_meta.is_empty() {
        for edge in graph.edges.values_mut() {
            let ea = graph.vertices[&edge.v1];
            let eb = graph.vertices[&edge.v2];

            if !edge.user_drawn
                && soft_generatrices.iter().any(|&(sa, sb)| {
                    TopologicalGraph::is_point_on_segment_3d(ea, sa, sb, EPSILON * 5.0)
                        && TopologicalGraph::is_point_on_segment_3d(eb, sa, sb, EPSILON * 5.0)
                })
            {
                edge.flags |= edge_flags::SOFT;
            }

            for &(ca, cb, sm, cc, cid) in &dst_curve_meta {
                if TopologicalGraph::is_point_on_segment_3d(ea, ca, cb, EPSILON * 5.0)
                    && TopologicalGraph::is_point_on_segment_3d(eb, ca, cb, EPSILON * 5.0)
                {
                    if sm {
                        edge.is_smooth_curve = true;
                    }
                    if cc.is_some() {
                        edge.curve_center = cc;
                    }
                    if cid.is_some() {
                        edge.curve_id = cid;
                    }
                }
            }
        }
    }

    // 6. Reconstruir caras finales limpias y propagar material de la cara origen a las caras nuevas del prisma
    rebuild_faces(graph);
    if src_mat > 0 {
        let mut to_paint = Vec::new();
        for (&nfid, nf) in &graph.faces {
            if graph.get_face_material(nfid) != 0 {
                continue;
            }
            let tris = triangulate_face(nf, &graph.vertices);
            if let Some(&[va, vb, vc]) = tris.first() {
                let sample = (graph.vertices[&va] + graph.vertices[&vb] + graph.vertices[&vc]) / 3.0;
                if prism_patches.iter().any(|p| p.contains_3d_point(sample, nf.normal)) {
                    to_paint.push(nfid);
                }
            }
        }
        for nfid in to_paint {
            graph.set_face_material(nfid, src_mat);
        }
    }
    Ok(())
}

// =============================================================================
// ROTAR Y MATRIZ RADIAL (`*N` / `/N`) SOBRE ARISTAS / CARAS SELECCIONADAS
// =============================================================================
/// Express the requested world rotation in local coordinates. A quaternion
/// alone cannot represent this pullback under shear or non-uniform scale.
fn rotation_local(axis: DVec3, angle: f64, basis: Option<DMat3>) -> DMat3 {
    if let Some(m) = basis {
        let world_axis = (m * axis).normalize();
        return m.inverse() * DMat3::from_quat(DQuat::from_axis_angle(world_axis, angle)) * m;
    }
    DMat3::from_quat(DQuat::from_axis_angle(axis, angle))
}

pub fn preview_rotate_selection_lines(
    graph: &TopologicalGraph,
    sel: &SelectionSet,
    center_local: DVec3,
    axis_local: DVec3,
    angle_rad: f64,
    copy_mode: bool,
    basis: Option<DMat3>,
) -> Vec<[f32; 3]> {
    let (moved_vids, moved_eids) = collect_selected_move_sets(graph, sel);
    if moved_vids.is_empty() {
        return Vec::new();
    }
    let ax = axis_local.normalize_or_zero();
    if ax.length_squared() < 0.5 {
        return Vec::new();
    }
    let q = rotation_local(ax, angle_rad, basis);
    let rot = |p: DVec3| center_local + q * (p - center_local);
    let to_f32 = |v: DVec3| [v.x as f32, v.y as f32, v.z as f32];
    let mut out = Vec::new();

    if copy_mode {
        for eid in moved_eids {
            if let Some(e) = graph.edges.get(&eid) {
                out.push(to_f32(rot(graph.vertices[&e.v1])));
                out.push(to_f32(rot(graph.vertices[&e.v2])));
            }
        }
    } else {
        for e in graph.edges.values() {
            if (e.flags & edge_flags::HIDDEN) != 0 {
                continue;
            }
            let m1 = moved_vids.contains(&e.v1);
            let m2 = moved_vids.contains(&e.v2);
            if !m1 && !m2 {
                continue;
            }
            let p1 = if m1 {
                rot(graph.vertices[&e.v1])
            } else {
                graph.vertices[&e.v1]
            };
            let p2 = if m2 {
                rot(graph.vertices[&e.v2])
            } else {
                graph.vertices[&e.v2]
            };
            out.push(to_f32(p1));
            out.push(to_f32(p2));
        }
    }

    out
}

pub fn apply_rotate_or_copy_selection(
    graph: &mut TopologicalGraph,
    sel: &mut SelectionSet,
    center_local: DVec3,
    axis_local: DVec3,
    angles_rad: &[f64],
    copy_mode: bool,
    basis: Option<DMat3>,
) -> Result<(), String> {
    let (moved_vids, moved_eids) = collect_selected_move_sets(graph, sel);
    if moved_vids.is_empty() {
        return Err("No hay aristas ni caras seleccionadas para rotar".to_string());
    }
    let ax = axis_local.normalize_or_zero();
    if ax.length_squared() < 0.5 || angles_rad.is_empty() {
        return Ok(());
    }

    if copy_mode {
        let segs: Vec<(DVec3, DVec3, bool, bool, Option<DVec3>)> = moved_eids
            .iter()
            .filter_map(|eid| {
                let e = graph.edges.get(eid)?;
                Some((
                    graph.vertices[&e.v1],
                    graph.vertices[&e.v2],
                    e.user_drawn,
                    e.is_smooth_curve,
                    e.curve_center,
                ))
            })
            .collect();

        for &ang in angles_rad {
            if ang.abs() <= 1e-9 {
                continue;
            }
            let q = rotation_local(ax, ang, basis);
            let rot = |p: DVec3| center_local + q * (p - center_local);
            for &(p1, p2, ud, sm, cc) in &segs {
                let r1 = rot(p1);
                let r2 = rot(p2);
                graph.add_sticky_segment_full(r1, r2, ud, false, false);
                if sm || cc.is_some() {
                    let r_cc = cc.map(rot);
                    for edge in graph.edges.values_mut() {
                        let ea = graph.vertices[&edge.v1];
                        let eb = graph.vertices[&edge.v2];
                        if pt_lies_on_segment_3d(ea, r1, r2, EPSILON * 5.0)
                            && pt_lies_on_segment_3d(eb, r1, r2, EPSILON * 5.0)
                        {
                            if sm {
                                edge.is_smooth_curve = true;
                            }
                            if r_cc.is_some() {
                                edge.curve_center = r_cc;
                            }
                        }
                    }
                }
            }
        }
        rebuild_faces(graph);
        sel.sanitize(graph);
        return Ok(());
    }

    let ang = angles_rad[0];
    if ang.abs() <= 1e-9 {
        return Ok(());
    }
    let q = rotation_local(ax, ang, basis);
    let post_pos = |vid: VertexId| -> DVec3 {
        let p = graph.vertices[&vid];
        if moved_vids.contains(&vid) {
            center_local + q * (p - center_local)
        } else {
            p
        }
    };

    let mut autofold_diagonals: Vec<(DVec3, DVec3)> = Vec::new();
    for face in graph.faces.values() {
        let any_moved = face
            .outer_loop
            .iter()
            .chain(face.holes.iter().flatten())
            .any(|v| moved_vids.contains(v));
        let all_moved = face
            .outer_loop
            .iter()
            .chain(face.holes.iter().flatten())
            .all(|v| moved_vids.contains(v));
        if any_moved && !all_moved {
            let pts_after: Vec<DVec3> = face
                .outer_loop
                .iter()
                .chain(face.holes.iter().flatten())
                .map(|&v| post_pos(v))
                .collect();
            if !points_are_coplanar(&pts_after) {
                let tris = triangulate_face(face, &graph.vertices);
                for [va, vb, vc] in tris {
                    for (u, w) in [(va, vb), (vb, vc), (vc, va)] {
                        let key = if u < w { (u, w) } else { (w, u) };
                        if !graph.edge_lookup.contains_key(&key) {
                            autofold_diagonals.push((post_pos(u), post_pos(w)));
                        }
                    }
                }
            }
        }
    }

    let mut all_segs: Vec<(DVec3, DVec3, bool, i32, bool, Option<DVec3>)> = Vec::new();
    let mut selected_moved_targets: Vec<(DVec3, DVec3)> = Vec::new();

    for (&eid, e) in &graph.edges {
        if (e.flags & edge_flags::HIDDEN) != 0 {
            continue;
        }
        let m1 = moved_vids.contains(&e.v1);
        let m2 = moved_vids.contains(&e.v2);
        let p1 = post_pos(e.v1);
        let p2 = post_pos(e.v2);
        if p1.distance_squared(p2) <= EPSILON * EPSILON {
            continue;
        }
        if sel.edges.contains(&eid) {
            selected_moved_targets.push((p1, p2));
        }
        let new_cc = if m1 && m2 {
            e.curve_center.map(|c| center_local + q * (c - center_local))
        } else if !m1 && !m2 {
            e.curve_center
        } else {
            None
        };
        let new_sm = e.is_smooth_curve && (m1 == m2);
        all_segs.push((p1, p2, e.user_drawn, e.flags, new_sm, new_cc));
    }

    let pinned_pts_after: Vec<DVec3> = graph
        .pinned_vertices
        .iter()
        .filter_map(|&vid| graph.vertices.get(&vid).map(|_| post_pos(vid)))
        .collect();
    let void_loops_pts: Vec<Vec<DVec3>> = graph
        .void_cycles
        .iter()
        .map(|cyc| cyc.iter().filter_map(|&v| graph.vertices.get(&v).map(|_| post_pos(v))).collect())
        .filter(|pts: &Vec<DVec3>| pts.len() >= 3)
        .collect();
    let flipped_loops_pts: Vec<Vec<DVec3>> = graph
        .flipped_cycles
        .iter()
        .map(|cyc| cyc.iter().filter_map(|&v| graph.vertices.get(&v).map(|_| post_pos(v))).collect())
        .filter(|pts: &Vec<DVec3>| pts.len() >= 3)
        .collect();

    let mut new_graph = TopologicalGraph::new();
    new_graph.guide_lines = graph.guide_lines.clone();
    new_graph.guide_points = graph.guide_points.clone();
    new_graph.dimensions = graph.dimensions.clone();
    let mut soft_segments: Vec<(DVec3, DVec3)> = Vec::new();
    let mut user_hidden_segments: Vec<(DVec3, DVec3)> = Vec::new();
    let mut curve_segments: Vec<(DVec3, DVec3, bool, Option<DVec3>)> = Vec::new();

    for (p1, p2, ud, flags, sm, cc) in all_segs {
        new_graph.add_sticky_segment_full(p1, p2, ud, false, false);
        if (flags & edge_flags::SOFT) != 0 {
            soft_segments.push((p1, p2));
        }
        if (flags & edge_flags::USER_HIDDEN) != 0 {
            user_hidden_segments.push((p1, p2));
        }
        if sm || cc.is_some() {
            curve_segments.push((p1, p2, sm, cc));
        }
    }
    for (pa, pb) in autofold_diagonals {
        new_graph.add_sticky_segment_full(pa, pb, false, false, false);
        soft_segments.push((pa, pb));
    }

    for edge in new_graph.edges.values_mut() {
        let ea = new_graph.vertices[&edge.v1];
        let eb = new_graph.vertices[&edge.v2];
        if soft_segments.iter().any(|&(sa, sb)| {
            pt_lies_on_segment_3d(ea, sa, sb, EPSILON * 5.0)
                && pt_lies_on_segment_3d(eb, sa, sb, EPSILON * 5.0)
        }) {
            edge.flags |= edge_flags::SOFT;
        }
        if user_hidden_segments.iter().any(|&(ha, hb)| {
            pt_lies_on_segment_3d(ea, ha, hb, EPSILON * 5.0)
                && pt_lies_on_segment_3d(eb, ha, hb, EPSILON * 5.0)
        }) {
            edge.flags |= edge_flags::USER_HIDDEN;
        }
        for &(ca, cb, sm, cc) in &curve_segments {
            if pt_lies_on_segment_3d(ea, ca, cb, EPSILON * 5.0)
                && pt_lies_on_segment_3d(eb, ca, cb, EPSILON * 5.0)
            {
                if sm {
                    edge.is_smooth_curve = true;
                }
                if cc.is_some() {
                    edge.curve_center = cc;
                }
            }
        }
    }

    for pp in &pinned_pts_after {
        for (&vid, &vp) in &new_graph.vertices {
            if vp.distance_squared(*pp) <= (EPSILON * 10.0) * (EPSILON * 10.0) {
                new_graph.pinned_vertices.insert(vid);
            }
        }
    }

    new_graph.heal_collinear_degree2_vertices();
    new_graph.prune_orphan_vertices();

    for vpts in &void_loops_pts {
        if points_are_coplanar(vpts) {
            if let Some(chain) = new_graph.find_vertices_along_loop(vpts) {
                new_graph.void_cycles.insert(canonical_cycle_signature(&chain));
            }
        }
    }
    for fpts in &flipped_loops_pts {
        if points_are_coplanar(fpts) {
            if let Some(chain) = new_graph.find_vertices_along_loop(fpts) {
                new_graph.flipped_cycles.insert(canonical_cycle_signature(&chain));
            }
        }
    }

    rebuild_faces(&mut new_graph);
    transfer_materials(graph, &mut new_graph, post_pos);
    let controls: Vec<_> = sel.vertices.iter().copied().map(post_pos).collect();
    *graph = new_graph;

    sel.clear();
    for (&id, &v) in &graph.vertices {
        if controls.iter().any(|&p| p.distance_squared(v) <= EPSILON * EPSILON) {
            sel.vertices.insert(id);
        }
    }
    for (ta, tb) in &selected_moved_targets {
        for (&eid, e) in &graph.edges {
            let ea = graph.vertices[&e.v1];
            let eb = graph.vertices[&e.v2];
            if pt_lies_on_segment_3d(ea, *ta, *tb, EPSILON * 10.0)
                && pt_lies_on_segment_3d(eb, *ta, *tb, EPSILON * 10.0)
            {
                sel.edges.insert(eid);
            }
        }
    }

    Ok(())
}

// =============================================================================
// ESCALAR SELECCIÓN (`S` / `Sketch Scale`: Uniforme, Eje X/Y/Z o Dirección Libre)
// =============================================================================
// A split caused by an automatic fold inherits the material of the
// original polygon. When two sides coincide, keep the first painted one.
fn transfer_materials(graph: &TopologicalGraph, out: &mut TopologicalGraph, post: impl Fn(VertexId) -> DVec3) {
    if graph.face_materials.is_empty() { return; }
    let mut owners: BTreeMap<_, BTreeSet<_>> = BTreeMap::new();
    let key = |p: DVec3| p.to_array().map(|v| if v == 0.0 { 0 } else { v.to_bits() });
    for (&id, face) in &graph.faces {
        let slot = graph.get_face_material(id);
        if slot > 0 {
            for &vid in &face.outer_loop {
                owners.entry(key(post(vid))).or_default().insert((id, slot));
            }
        }
    }
    for face in out.faces.values() {
        let mut keys = face.outer_loop.iter().map(|v| key(out.vertices[v]));
        let Some(first) = keys.next().and_then(|k| owners.get(&k)) else { continue; };
        let material = first.iter().find(|pair| {
            keys.clone().all(|k| owners.get(&k).is_some_and(|list| list.contains(*pair)))
        });
        if let Some(&(_, slot)) = material {
            out.face_materials.insert(canonical_cycle_signature(&face.outer_loop), slot);
        }
    }
}

fn scale_point_around_pivot(
    pt: DVec3,
    pivot: DVec3,
    scale_xyz: DVec3,
    custom_dir_local: Option<DVec3>,
    linear_local: Option<DMat3>,
) -> DVec3 {
    let rel = pt - pivot;
    if let Some(m) = linear_local {
        return pivot + m * rel;
    }
    if scale_xyz == DVec3::ZERO && custom_dir_local.is_none() {
        return DVec3::new(pt.x, pt.y, pivot.z);
    }
    if let Some(cdir) = custom_dir_local {
        let u = cdir.normalize_or_zero();
        if u.length_squared() > 0.5 {
            let s = scale_xyz.x;
            return pivot + rel + u * (rel.dot(u) * (s - 1.0));
        }
    }
    pivot + DVec3::new(rel.x * scale_xyz.x, rel.y * scale_xyz.y, rel.z * scale_xyz.z)
}

pub fn measure_world_spans_in_graph(
    graph: &TopologicalGraph,
    sel: Option<&SelectionSet>,
    model_matrix: DMat4,
    dirs_world: &[DVec3],
) -> Option<Vec<(f64, f64)>> {
    let unit_dirs: Vec<DVec3> = dirs_world.iter().map(|d| d.normalize_or_zero()).collect();
    let mut bounds = vec![(f64::INFINITY, f64::NEG_INFINITY); unit_dirs.len()];
    let mut found = false;

    let mut visit = |pt: DVec3| {
        let pw = model_matrix.transform_point3(pt);
        for (i, &u) in unit_dirs.iter().enumerate() {
            if u.length_squared() > 0.5 {
                let v = pw.dot(u);
                bounds[i].0 = bounds[i].0.min(v);
                bounds[i].1 = bounds[i].1.max(v);
            }
        }
        found = true;
    };

    if let Some(s) = sel {
        let (vids, _) = collect_selected_move_sets(graph, s);
        for vid in vids {
            if let Some(&pt) = graph.vertices.get(&vid) {
                visit(pt);
            }
        }
    } else {
        for &pt in graph.vertices.values() {
            visit(pt);
        }
    }

    if !found {
        return None;
    }
    Some(
        unit_dirs
            .iter()
            .zip(bounds)
            .map(|(&u, (lo, hi))| if u.length_squared() > 0.5 { (lo, hi) } else { (0.0, 0.0) })
            .collect(),
    )
}

pub fn preview_scale_selection_lines(
    graph: &TopologicalGraph,
    sel: &SelectionSet,
    pivot_local: DVec3,
    scale_xyz: DVec3,
    custom_dir_local: Option<DVec3>,
    linear_local: Option<DMat3>,
) -> Vec<[f32; 3]> {
    let (moved_vids, _) = collect_selected_move_sets(graph, sel);
    if moved_vids.is_empty() {
        return Vec::new();
    }
    let to_f32 = |v: DVec3| [v.x as f32, v.y as f32, v.z as f32];
    let mut out = Vec::new();

    for e in graph.edges.values() {
        if (e.flags & edge_flags::HIDDEN) != 0 {
            continue;
        }
        let m1 = moved_vids.contains(&e.v1);
        let m2 = moved_vids.contains(&e.v2);
        if !m1 && !m2 {
            continue;
        }
        let p1 = if m1 {
            scale_point_around_pivot(graph.vertices[&e.v1], pivot_local, scale_xyz, custom_dir_local, linear_local)
        } else {
            graph.vertices[&e.v1]
        };
        let p2 = if m2 {
            scale_point_around_pivot(graph.vertices[&e.v2], pivot_local, scale_xyz, custom_dir_local, linear_local)
        } else {
            graph.vertices[&e.v2]
        };
        out.push(to_f32(p1));
        out.push(to_f32(p2));
    }
    out
}

pub fn apply_scale_selection(
    graph: &mut TopologicalGraph,
    sel: &mut SelectionSet,
    pivot_local: DVec3,
    scale_xyz: DVec3,
    custom_dir_local: Option<DVec3>,
    linear_local: Option<DMat3>,
) -> Result<(), String> {
    let (moved_vids, _) = collect_selected_move_sets(graph, sel);
    if moved_vids.is_empty() {
        return Err("No hay aristas ni caras seleccionadas para escalar".to_string());
    }
    if !scale_xyz.is_finite() || !pivot_local.is_finite()
        || custom_dir_local.is_some_and(|d| !d.is_finite() || d.length_squared() < 1e-12)
        || linear_local.is_some_and(|m| !m.x_axis.is_finite() || !m.y_axis.is_finite() || !m.z_axis.is_finite())
        || scale_xyz.to_array().iter().any(|&s| s != 0.0 && s.abs() < 1e-5) {
        return Err("Factor de escala demasiado pequeño".to_string());
    }
    let flatten = scale_xyz.to_array().contains(&0.0)
        || linear_local.is_some_and(|m| m.determinant().abs() < 1e-12);
    let is_uniform = !flatten && custom_dir_local.is_none() && linear_local.is_none()
        && (scale_xyz.x - scale_xyz.y).abs() < 1e-6
        && (scale_xyz.y - scale_xyz.z).abs() < 1e-6;

    let post_pos = |vid: VertexId| -> DVec3 {
        let p = graph.vertices[&vid];
        if moved_vids.contains(&vid) {
            scale_point_around_pivot(p, pivot_local, scale_xyz, custom_dir_local, linear_local)
        } else {
            p
        }
    };

    if flatten && !graph.edges.values().any(|e| {
        (moved_vids.contains(&e.v1) || moved_vids.contains(&e.v2))
            && post_pos(e.v1).distance_squared(post_pos(e.v2)) > EPSILON * EPSILON
    }) {
        return Err("El aplanado reduciría la selección a un punto".into());
    }

    let mut autofold_diagonals: Vec<(DVec3, DVec3)> = Vec::new();
    for face in graph.faces.values() {
        let any_moved = face
            .outer_loop
            .iter()
            .chain(face.holes.iter().flatten())
            .any(|v| moved_vids.contains(v));
        let all_moved = face
            .outer_loop
            .iter()
            .chain(face.holes.iter().flatten())
            .all(|v| moved_vids.contains(v));
        if any_moved && !all_moved {
            let pts_after: Vec<DVec3> = face
                .outer_loop
                .iter()
                .chain(face.holes.iter().flatten())
                .map(|&v| post_pos(v))
                .collect();
            if !points_are_coplanar(&pts_after) {
                let tris = triangulate_face(face, &graph.vertices);
                for [va, vb, vc] in tris {
                    for (u, w) in [(va, vb), (vb, vc), (vc, va)] {
                        let key = if u < w { (u, w) } else { (w, u) };
                        if !graph.edge_lookup.contains_key(&key) {
                            autofold_diagonals.push((post_pos(u), post_pos(w)));
                        }
                    }
                }
            }
        }
    }

    let mut all_segs: Vec<(DVec3, DVec3, bool, i32, bool, Option<DVec3>)> = Vec::new();
    let mut selected_moved_targets: Vec<(DVec3, DVec3)> = Vec::new();

    for (&eid, e) in &graph.edges {
        if (e.flags & edge_flags::HIDDEN) != 0 {
            continue;
        }
        let m1 = moved_vids.contains(&e.v1);
        let m2 = moved_vids.contains(&e.v2);
        let p1 = post_pos(e.v1);
        let p2 = post_pos(e.v2);
        if p1.distance_squared(p2) <= EPSILON * EPSILON {
            continue;
        }
        if sel.edges.contains(&eid) {
            selected_moved_targets.push((p1, p2));
        }
        let new_cc = if m1 && m2 && is_uniform {
            e.curve_center
                .map(|c| scale_point_around_pivot(c, pivot_local, scale_xyz, None, None))
        } else if !m1 && !m2 {
            e.curve_center
        } else {
            None
        };
        let new_sm = e.is_smooth_curve && (m1 == m2);
        all_segs.push((p1, p2, e.user_drawn, e.flags, new_sm, new_cc));
    }

    let pinned_pts_after: Vec<DVec3> = graph
        .pinned_vertices
        .iter()
        .filter_map(|&vid| graph.vertices.get(&vid).map(|_| post_pos(vid)))
        .collect();
    let void_loops_pts: Vec<Vec<DVec3>> = graph
        .void_cycles
        .iter()
        .map(|cyc| cyc.iter().filter_map(|&v| graph.vertices.get(&v).map(|_| post_pos(v))).collect())
        .filter(|pts: &Vec<DVec3>| pts.len() >= 3)
        .collect();
    let flipped_loops_pts: Vec<Vec<DVec3>> = graph
        .flipped_cycles
        .iter()
        .map(|cyc| cyc.iter().filter_map(|&v| graph.vertices.get(&v).map(|_| post_pos(v))).collect())
        .filter(|pts: &Vec<DVec3>| pts.len() >= 3)
        .collect();

    let mut new_graph = TopologicalGraph::new();
    new_graph.guide_lines = graph.guide_lines.clone();
    new_graph.guide_points = graph.guide_points.clone();
    new_graph.dimensions = graph.dimensions.clone();
    let mut soft_segments: Vec<(DVec3, DVec3)> = Vec::new();
    let mut user_hidden_segments: Vec<(DVec3, DVec3)> = Vec::new();
    let mut curve_segments: Vec<(DVec3, DVec3, bool, Option<DVec3>)> = Vec::new();

    for (p1, p2, ud, flags, sm, cc) in all_segs {
        new_graph.add_sticky_segment_full(p1, p2, ud, false, false);
        if (flags & edge_flags::SOFT) != 0 {
            soft_segments.push((p1, p2));
        }
        if (flags & edge_flags::USER_HIDDEN) != 0 {
            user_hidden_segments.push((p1, p2));
        }
        if sm || cc.is_some() {
            curve_segments.push((p1, p2, sm, cc));
        }
    }
    for (pa, pb) in autofold_diagonals {
        new_graph.add_sticky_segment_full(pa, pb, false, false, false);
        soft_segments.push((pa, pb));
    }

    for edge in new_graph.edges.values_mut() {
        let ea = new_graph.vertices[&edge.v1];
        let eb = new_graph.vertices[&edge.v2];
        if soft_segments.iter().any(|&(sa, sb)| {
            pt_lies_on_segment_3d(ea, sa, sb, EPSILON * 5.0)
                && pt_lies_on_segment_3d(eb, sa, sb, EPSILON * 5.0)
        }) {
            edge.flags |= edge_flags::SOFT;
        }
        if user_hidden_segments.iter().any(|&(ha, hb)| {
            pt_lies_on_segment_3d(ea, ha, hb, EPSILON * 5.0)
                && pt_lies_on_segment_3d(eb, ha, hb, EPSILON * 5.0)
        }) {
            edge.flags |= edge_flags::USER_HIDDEN;
        }
        for &(ca, cb, sm, cc) in &curve_segments {
            if pt_lies_on_segment_3d(ea, ca, cb, EPSILON * 5.0)
                && pt_lies_on_segment_3d(eb, ca, cb, EPSILON * 5.0)
            {
                if sm {
                    edge.is_smooth_curve = true;
                }
                if cc.is_some() {
                    edge.curve_center = cc;
                }
            }
        }
    }

    for pp in &pinned_pts_after {
        for (&vid, &vp) in &new_graph.vertices {
            if vp.distance_squared(*pp) <= (EPSILON * 10.0) * (EPSILON * 10.0) {
                new_graph.pinned_vertices.insert(vid);
            }
        }
    }

    new_graph.heal_collinear_degree2_vertices();
    new_graph.prune_orphan_vertices();

    for vpts in &void_loops_pts {
        if points_are_coplanar(vpts) {
            if let Some(chain) = new_graph.find_vertices_along_loop(vpts) {
                new_graph.void_cycles.insert(canonical_cycle_signature(&chain));
            }
        }
    }
    for fpts in &flipped_loops_pts {
        if points_are_coplanar(fpts) {
            if let Some(chain) = new_graph.find_vertices_along_loop(fpts) {
                new_graph.flipped_cycles.insert(canonical_cycle_signature(&chain));
            }
        }
    }

    rebuild_faces(&mut new_graph);
    transfer_materials(graph, &mut new_graph, post_pos);
    let controls: Vec<_> = sel.vertices.iter().copied().map(post_pos).collect();
    *graph = new_graph;

    sel.clear();
    for (&id, &v) in &graph.vertices {
        if controls.iter().any(|&p| p.distance_squared(v) <= EPSILON * EPSILON) {
            sel.vertices.insert(id);
        }
    }
    for (ta, tb) in &selected_moved_targets {
        for (&eid, e) in &graph.edges {
            let ea = graph.vertices[&e.v1];
            let eb = graph.vertices[&e.v2];
            if pt_lies_on_segment_3d(ea, *ta, *tb, EPSILON * 10.0)
                && pt_lies_on_segment_3d(eb, *ta, *tb, EPSILON * 10.0)
            {
                sel.edges.insert(eid);
            }
        }
    }

    Ok(())
}

/// Devuelve la caja delimitadora 3D local `(min_xyz, max_xyz)` de todos los vértices del grafo
pub fn graph_bounds_local(graph: &TopologicalGraph) -> Option<([f64; 3], [f64; 3])> {
    if graph.vertices.is_empty() {
        return None;
    }
    let mut bmin = DVec3::splat(f64::INFINITY);
    let mut bmax = DVec3::splat(f64::NEG_INFINITY);
    for &p in graph.vertices.values() {
        bmin = bmin.min(p);
        bmax = bmax.max(p);
    }
    Some((bmin.to_array(), bmax.to_array()))
}

#[inline]
fn reflect_point_across_plane(pt: DVec3, plane_pt: DVec3, unit_n: DVec3) -> DVec3 {
    pt - unit_n * (2.0 * (pt - plane_pt).dot(unit_n))
}

/// Vista previa de líneas reflejadas respecto al plano `(plane_pt_local, plane_normal_local)`
pub fn preview_mirror_selection_lines(
    graph: &TopologicalGraph,
    sel: &SelectionSet,
    plane_pt_local: DVec3,
    plane_normal_local: DVec3,
    use_whole_if_empty: bool,
) -> Vec<[f32; 3]> {
    let unit_n = plane_normal_local.normalize_or_zero();
    if unit_n.length_squared() < 0.5 {
        return Vec::new();
    }
    let (_, mut target_eids) = collect_selected_move_sets(graph, sel);
    if target_eids.is_empty() && use_whole_if_empty {
        target_eids = graph
            .edges
            .iter()
            .filter(|(_, e)| (e.flags & edge_flags::HIDDEN) == 0)
            .map(|(&eid, _)| eid)
            .collect();
    }
    let to_f32 = |v: DVec3| [v.x as f32, v.y as f32, v.z as f32];
    let mut out = Vec::with_capacity(target_eids.len() * 2);
    for eid in target_eids {
        if let Some(e) = graph.edges.get(&eid) {
            let p1 = reflect_point_across_plane(graph.vertices[&e.v1], plane_pt_local, unit_n);
            let p2 = reflect_point_across_plane(graph.vertices[&e.v2], plane_pt_local, unit_n);
            out.push(to_f32(p1));
            out.push(to_f32(p2));
        }
    }
    out
}

/// Ejecuta simetría 3D (`Flip`) o Copia Simétrica (`copy_mode = true`, estilo `Ctrl`) respecto a `(plane_pt_local, plane_normal_local)`
pub fn apply_mirror_or_copy_selection(
    graph: &mut TopologicalGraph,
    sel: &mut SelectionSet,
    plane_pt_local: DVec3,
    plane_normal_local: DVec3,
    copy_mode: bool,
    use_whole_if_empty: bool,
) -> Result<(), String> {
    let unit_n = plane_normal_local.normalize_or_zero();
    if unit_n.length_squared() < 0.5 {
        return Err("Normal de plano de simetría inválida".to_string());
    }

    if !copy_mode {
        if sel.is_empty() && use_whole_if_empty {
            let mut full_sel = SelectionSet::default();
            for (&eid, e) in &graph.edges {
                if (e.flags & edge_flags::HIDDEN) == 0 {
                    full_sel.edges.insert(eid);
                }
            }
            for &fid in graph.faces.keys() {
                full_sel.faces.insert(fid);
            }
            return apply_scale_selection(
                graph,
                &mut full_sel,
                plane_pt_local,
                DVec3::new(-1.0, 1.0, 1.0),
                Some(unit_n),
                None,
            );
        }
        return apply_scale_selection(
            graph,
            sel,
            plane_pt_local,
            DVec3::new(-1.0, 1.0, 1.0),
            Some(unit_n),
            None,
        );
    }

    // Modo Copia Simétrica (`+`): duplica la geometría reflejada fusionándola en el grafo pegajoso
    let (_, mut src_eids) = collect_selected_move_sets(graph, sel);
    if src_eids.is_empty() && use_whole_if_empty {
        src_eids = graph
            .edges
            .iter()
            .filter(|(_, e)| (e.flags & edge_flags::HIDDEN) == 0)
            .map(|(&eid, _)| eid)
            .collect();
    }
    if src_eids.is_empty() {
        return Err("No hay elementos seleccionados para copia simétrica".to_string());
    }

    let mut mirrored_segs: Vec<(DVec3, DVec3, bool, i32, bool, Option<DVec3>)> =
        Vec::with_capacity(src_eids.len());
    for eid in src_eids {
        if let Some(e) = graph.edges.get(&eid) {
            let p1 = reflect_point_across_plane(graph.vertices[&e.v1], plane_pt_local, unit_n);
            let p2 = reflect_point_across_plane(graph.vertices[&e.v2], plane_pt_local, unit_n);
            if p1.distance_squared(p2) <= EPSILON * EPSILON {
                continue;
            }
            let cc = e
                .curve_center
                .map(|c| reflect_point_across_plane(c, plane_pt_local, unit_n));
            mirrored_segs.push((p1, p2, e.user_drawn, e.flags, e.is_smooth_curve, cc));
        }
    }

    for &(p1, p2, ud, _, _, _) in &mirrored_segs {
        graph.add_sticky_segment_full(p1, p2, ud, true, false);
    }

    for edge in graph.edges.values_mut() {
        let ea = graph.vertices[&edge.v1];
        let eb = graph.vertices[&edge.v2];
        for &(sa, sb, _, fl, sm, cc) in &mirrored_segs {
            if pt_lies_on_segment_3d(ea, sa, sb, EPSILON * 5.0)
                && pt_lies_on_segment_3d(eb, sa, sb, EPSILON * 5.0)
            {
                edge.flags |= fl & (edge_flags::SOFT | edge_flags::USER_HIDDEN);
                if sm {
                    edge.is_smooth_curve = true;
                }
                if cc.is_some() {
                    edge.curve_center = cc;
                }
            }
        }
    }

    rebuild_faces(graph);
    sel.clear();
    for &(sa, sb, _, _, _, _) in &mirrored_segs {
        for (&eid, e) in &graph.edges {
            let ea = graph.vertices[&e.v1];
            let eb = graph.vertices[&e.v2];
            if pt_lies_on_segment_3d(ea, sa, sb, EPSILON * 10.0)
                && pt_lies_on_segment_3d(eb, sa, sb, EPSILON * 10.0)
            {
                sel.edges.insert(eid);
            }
        }
    }
    Ok(())
}

// =============================================================================
// CÍRCULO, POLÍGONO REGULAR Y POLILÍNEAS CURVAS CON CENTRO (`CENTER` + `SOFT`)
// =============================================================================
/// Genera los vértices 3D de un Círculo o Polígono regular de `segments` lados sobre `plane_normal`
pub fn compute_circle_or_polygon(
    center: DVec3,
    radius_pt_on_plane: DVec3,
    plane_normal: DVec3,
    segments: usize,
) -> Option<(Vec<DVec3>, f64)> {
    let n_unit = plane_normal.normalize_or_zero();
    if n_unit.length_squared() < 0.5 {
        return None;
    }
    let rel = radius_pt_on_plane - center;
    let in_plane = rel - n_unit * rel.dot(n_unit);
    let radius = in_plane.length();
    if radius <= EPSILON * 10.0 {
        return None;
    }
    let seg_count = segments.clamp(3, 256);
    let u_x = in_plane / radius;
    let u_y = n_unit.cross(u_x).normalize_or_zero();

    let mut pts = Vec::with_capacity(seg_count);
    for i in 0..seg_count {
        let ang = (i as f64) * std::f64::consts::TAU / (seg_count as f64);
        pts.push(center + (u_x * ang.cos() + u_y * ang.sin()) * radius);
    }
    Some((pts, radius))
}

/// Inserta un Círculo, Polígono o Arco registrando `curve_id`, `curve_center` e `is_smooth_curve` en sus aristas
pub fn add_sticky_curve_polyline(
    graph: &mut TopologicalGraph,
    pts: &[DVec3],
    closed: bool,
    center: Option<DVec3>,
    is_smooth: bool,
) -> usize {
    if pts.len() < 2 {
        return 0;
    }
    let curve_id = graph.allocate_curve_id();
    let mut seg_pairs: Vec<(DVec3, DVec3)> = Vec::new();
    let mut created = 0;

    for pair in pts.windows(2) {
        created += graph.add_sticky_segment_full(pair[0], pair[1], true, true, false);
        seg_pairs.push((pair[0], pair[1]));
    }
    if closed && pts.len() >= 3 {
        let last = *pts.last().unwrap();
        let first = pts[0];
        created += graph.add_sticky_segment_full(last, first, true, true, false);
        seg_pairs.push((last, first));
    }

    for edge in graph.edges.values_mut() {
        let ea = graph.vertices[&edge.v1];
        let eb = graph.vertices[&edge.v2];
        if seg_pairs.iter().any(|&(sa, sb)| {
            pt_lies_on_segment_3d(ea, sa, sb, EPSILON * 5.0)
                && pt_lies_on_segment_3d(eb, sa, sb, EPSILON * 5.0)
        }) {
            edge.curve_id = Some(curve_id);
            if is_smooth {
                edge.is_smooth_curve = true;
            }
            if center.is_some() {
                edge.curve_center = center;
            }
        }
    }

    rebuild_faces(graph);
    created
}

fn winding_number_2d(pt: DVec2, poly: &[DVec2]) -> i32 {
    let n = poly.len();
    if n < 3 {
        return 0;
    }
    let mut wn: i32 = 0;
    for i in 0..n {
        let a = poly[i];
        let b = poly[(i + 1) % n];
        if a.y <= pt.y {
            if b.y > pt.y {
                let is_left = (b.x - a.x) * (pt.y - a.y) - (pt.x - a.x) * (b.y - a.y);
                if is_left > 0.0 {
                    wn += 1;
                }
            }
        } else if b.y <= pt.y {
            let is_left = (b.x - a.x) * (pt.y - a.y) - (pt.x - a.x) * (b.y - a.y);
            if is_left < 0.0 {
                wn -= 1;
            }
        }
    }
    wn
}

fn dist_point_to_ring_2d(pt: DVec2, ring: &[DVec2]) -> f64 {
    let n = ring.len();
    let mut best_sq = f64::INFINITY;
    for i in 0..n {
        let a = ring[i];
        let b = ring[(i + 1) % n];
        let ab = b - a;
        let l2 = ab.length_squared();
        let t = if l2 > 1e-16 {
            ((pt - a).dot(ab) / l2).clamp(0.0, 1.0)
        } else {
            0.0
        };
        best_sq = best_sq.min(pt.distance_squared(a + ab * t));
    }
    best_sq.sqrt()
}

/// Calcula el/los anillos 2D limpios (sin auto-intersecciones ni lazos invertidos) del Offset equidistante
/// `signed_offset` (`> 0` hacia afuera, `< 0` hacia adentro) sobre un polígono simple 2D.
fn clean_closed_offset_rings_2d(raw_ring_2d: &[DVec2], signed_offset: f64) -> Vec<Vec<DVec2>> {
    if signed_offset.abs() <= EPSILON || raw_ring_2d.len() < 3 {
        return Vec::new();
    }
    let mut pts_2d = raw_ring_2d.to_vec();
    let mut area2 = 0.0;
    for i in 0..pts_2d.len() {
        let a = pts_2d[i];
        let b = pts_2d[(i + 1) % pts_2d.len()];
        area2 += a.x * b.y - b.x * a.y;
    }
    if area2.abs() <= 1e-10 {
        return Vec::new();
    }
    if area2 < 0.0 {
        pts_2d.reverse();
    }

    let mut clean_2d: Vec<DVec2> = Vec::with_capacity(pts_2d.len());
    for i in 0..pts_2d.len() {
        let prev = pts_2d[(i + pts_2d.len() - 1) % pts_2d.len()];
        let curr = pts_2d[i];
        let next = pts_2d[(i + 1) % pts_2d.len()];
        let d1 = (curr - prev).normalize_or_zero();
        let d2 = (next - curr).normalize_or_zero();
        if (d1.x * d2.y - d1.y * d2.x).abs() > 1e-6 {
            clean_2d.push(curr);
        }
    }
    let m = clean_2d.len();
    if m < 3 {
        return Vec::new();
    }

    let mut miter_2d = Vec::with_capacity(m);
    for i in 0..m {
        let prev = clean_2d[(i + m - 1) % m];
        let curr = clean_2d[i];
        let next = clean_2d[(i + 1) % m];

        let d_prev = (curr - prev).normalize_or_zero();
        let d_next = (next - curr).normalize_or_zero();
        let n_prev = DVec2::new(d_prev.y, -d_prev.x);
        let n_next = DVec2::new(d_next.y, -d_next.x);

        let bisector = n_prev + n_next;
        let denom = 1.0 + n_prev.dot(n_next);
        let miter_vec = if denom <= 0.05 || bisector.length_squared() <= 1e-12 {
            n_next * signed_offset
        } else {
            let scale = (signed_offset / denom)
                .clamp(-signed_offset.abs() * 4.0, signed_offset.abs() * 4.0);
            bisector * scale
        };
        miter_2d.push(curr + miter_vec);
    }

    // Construir subgrafo planar 2D sobre z=0 para dividir cruces y podar lazos invertidos (bowties)
    let mut tmp = TopologicalGraph::new();
    for i in 0..m {
        let a = miter_2d[i];
        let b = miter_2d[(i + 1) % m];
        if a.distance_squared(b) > EPSILON * EPSILON {
            tmp.add_sticky_segment_full(
                DVec3::new(a.x, a.y, 0.0),
                DVec3::new(b.x, b.y, 0.0),
                false,
                false,
                false,
            );
        }
    }

    let subdivided = compute_raw_planar_regions(&tmp);
    if subdivided.is_empty() {
        return Vec::new();
    }

    let keep_region = |s2: DVec2| -> bool {
        let wn = winding_number_2d(s2, &miter_2d);
        if wn < 1 {
            return false;
        }
        if signed_offset < 0.0 {
            let target_d = -signed_offset;
            let tol = (target_d * 2e-3).max(1.5e-4);
            point_in_ring_2d(s2, &clean_2d) && dist_point_to_ring_2d(s2, &clean_2d) + tol >= target_d
        } else {
            true
        }
    };

    let mut edge_kept_count: BTreeMap<EdgeId, usize> = BTreeMap::new();
    let mut kept_samples_2d: Vec<DVec2> = Vec::new();
    for reg in &subdivided {
        let s3 = sample_interior_point_of_region(reg, &tmp.vertices);
        let s2 = DVec2::new(s3.x, s3.y);
        if keep_region(s2) {
            kept_samples_2d.push(s2);
            for eid in collect_region_edge_ids(reg, &tmp) {
                *edge_kept_count.entry(eid).or_insert(0) += 1;
            }
        }
    }
    if kept_samples_2d.is_empty() {
        return Vec::new();
    }

    let all_eids: Vec<EdgeId> = tmp.edges.keys().copied().collect();
    for eid in all_eids {
        let cnt = edge_kept_count.get(&eid).copied().unwrap_or(0);
        if cnt == 0 || cnt == 2 {
            tmp.remove_edge(eid);
        }
    }
    tmp.heal_collinear_degree2_vertices();
    tmp.prune_orphan_vertices();

    let cleaned_regions = compute_raw_planar_regions(&tmp);
    let mut voids = BTreeSet::new();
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
        let reg_patch = PlanarPatch3D::from_face(&reg_face, &tmp.vertices, DVec3::ZERO);
        let has_kept = kept_samples_2d
            .iter()
            .any(|&s2| reg_patch.contains_3d_point(DVec3::new(s2.x, s2.y, 0.0), reg.normal));
        if !has_kept {
            voids.insert(canonical_cycle_signature(&reg.outer_loop));
        }
    }
    tmp.void_cycles = voids;
    rebuild_faces(&mut tmp);

    let ring_abs_area = |ring: &[DVec2]| -> f64 {
        let mut s = 0.0;
        for i in 0..ring.len() {
            let a = ring[i];
            let b = ring[(i + 1) % ring.len()];
            s += a.x * b.y - b.x * a.y;
        }
        0.5 * s.abs()
    };

    let mut scored_loops: Vec<(f64, Vec<DVec2>)> = Vec::new();
    for f in tmp.faces.values() {
        let outer: Vec<DVec2> = f
            .outer_loop
            .iter()
            .map(|vid| {
                let p = tmp.vertices[vid];
                DVec2::new(p.x, p.y)
            })
            .collect();
        let a = ring_abs_area(&outer);
        if outer.len() >= 3 && a > 1e-8 {
            scored_loops.push((a, outer));
        }
        for h in &f.holes {
            let hole: Vec<DVec2> = h
                .iter()
                .map(|vid| {
                    let p = tmp.vertices[vid];
                    DVec2::new(p.x, p.y)
                })
                .collect();
            let ha = ring_abs_area(&hole);
            if hole.len() >= 3 && ha > 1e-8 {
                scored_loops.push((ha, hole));
            }
        }
    }

    scored_loops.sort_by(|a, b| b.0.total_cmp(&a.0));
    scored_loops.into_iter().map(|(_, lp)| lp).collect()
}

/// Calcula todos los contornos 3D limpios (sin auto-intersecciones) del Offset sobre `face_id`
pub fn compute_face_offset_loops(
    graph: &TopologicalGraph,
    face_id: FaceId,
    signed_offset: f64,
) -> Vec<Vec<DVec3>> {
    if signed_offset.abs() <= EPSILON {
        return Vec::new();
    }
    let Some(face) = graph.faces.get(&face_id) else {
        return Vec::new();
    };
    if face.outer_loop.len() < 3 {
        return Vec::new();
    }

    let origin_3d = face.normal * face.plane_d;
    let pts_2d: Vec<DVec2> = face
        .outer_loop
        .iter()
        .map(|vid| {
            let rel = graph.vertices[vid] - origin_3d;
            DVec2::new(rel.dot(face.basis_u), rel.dot(face.basis_v))
        })
        .collect();

    clean_closed_offset_rings_2d(&pts_2d, signed_offset)
        .into_iter()
        .map(|ring2| {
            ring2
                .into_iter()
                .map(|p2| origin_3d + face.basis_u * p2.x + face.basis_v * p2.y)
                .collect()
        })
        .collect()
}

/// Calcula en 3D local el contorno principal desfasado (Offset equidistante limpio sin auto-intersecciones)
pub fn compute_face_offset_loop(
    graph: &TopologicalGraph,
    face_id: FaceId,
    signed_offset: f64,
) -> Option<Vec<DVec3>> {
    compute_face_offset_loops(graph, face_id, signed_offset)
        .into_iter()
        .next()
}

// =============================================================================
// OFFSET DE ARISTAS Y CARAS SELECCIONADAS (Cadenas abiertas o cerradas coplanares)
// =============================================================================
#[pyclass(get_all)]
#[derive(Debug, Clone)]
pub struct SelectionOffsetFrame {
    pub origin_local: [f64; 3],
    pub normal_local: [f64; 3],
    pub source_polylines: Vec<Vec<[f64; 3]>>,
}

struct PlaneBasis {
    origin: DVec3,
    normal: DVec3,
    u: DVec3,
    v: DVec3,
}

impl PlaneBasis {
    fn from_normal_and_origin(raw_n: DVec3, origin: DVec3) -> Option<Self> {
        let n = raw_n.normalize_or_zero();
        if n.length_squared() < 0.5 {
            return None;
        }
        let ref_ax = if n.z.abs() < 0.9 { DVec3::Z } else { DVec3::X };
        let u = ref_ax.cross(n).normalize();
        let v = n.cross(u).normalize();
        Some(Self {
            origin,
            normal: n,
            u,
            v,
        })
    }

    #[inline]
    fn to_2d(&self, p: DVec3) -> DVec2 {
        let rel = p - self.origin;
        DVec2::new(rel.dot(self.u), rel.dot(self.v))
    }

    #[inline]
    fn to_3d(&self, p2: DVec2) -> DVec3 {
        self.origin + self.u * p2.x + self.v * p2.y
    }
}

/// Determina el plano 3D de soporte y las cadenas de vértices de la selección activa (`sel.edges` o `sel.faces`)
fn resolve_selection_chains(
    graph: &TopologicalGraph,
    sel: &SelectionSet,
) -> Option<(PlaneBasis, Vec<(Vec<VertexId>, bool)>)> {
    // Caso 1: Se seleccionaron caras (con o sin sus aristas borde)
    if !sel.faces.is_empty() {
        let first_fid = *sel.faces.iter().next()?;
        let f0 = graph.faces.get(&first_fid)?;
        let basis = PlaneBasis {
            origin: f0.normal * f0.plane_d,
            normal: f0.normal,
            u: f0.basis_u,
            v: f0.basis_v,
        };
        let mut loops = Vec::new();
        for &fid in &sel.faces {
            if let Some(f) = graph.faces.get(&fid) {
                if f.normal.dot(basis.normal).abs() > 1.0 - 1e-4
                    && (f.normal.dot(basis.origin) - f.plane_d).abs() <= 1e-3
                {
                    loops.push((f.outer_loop.clone(), true));
                }
            }
        }
        if loops.is_empty() {
            return None;
        }
        return Some((basis, loops));
    }

    // Caso 2: Se seleccionaron únicamente aristas (`sel.edges` no vacío y `sel.faces` vacío)
    if sel.edges.is_empty() {
        return None;
    }

    let valid_eids: Vec<EdgeId> = sel
        .edges
        .iter()
        .copied()
        .filter(|eid| graph.edges.contains_key(eid))
        .collect();
    if valid_eids.is_empty() {
        return None;
    }

    // Buscar primero si alguna cara existente contiene todas (o la primera) de las aristas seleccionadas
    let first_edge = &graph.edges[&valid_eids[0]];
    let p_origin = graph.vertices[&first_edge.v1];

    let mut chosen_basis: Option<PlaneBasis> = None;
    for face in graph.faces.values() {
        let all_coplanar = valid_eids.iter().all(|eid| {
            let e = &graph.edges[eid];
            let a = graph.vertices[&e.v1];
            let b = graph.vertices[&e.v2];
            (face.normal.dot(a) - face.plane_d).abs() <= 1e-4
                && (face.normal.dot(b) - face.plane_d).abs() <= 1e-4
        });
        if all_coplanar {
            chosen_basis = Some(PlaneBasis {
                origin: face.normal * face.plane_d,
                normal: face.normal,
                u: face.basis_u,
                v: face.basis_v,
            });
            break;
        }
    }

    // Si son aristas libres sin cara común, deducir el plano por producto cruz (o plano principal)
    if chosen_basis.is_none() {
        let d0 = (graph.vertices[&first_edge.v2] - p_origin).normalize_or_zero();
        for &eid in &valid_eids[1..] {
            let e = &graph.edges[&eid];
            for pt in [graph.vertices[&e.v1], graph.vertices[&e.v2]] {
                let d_other = (pt - p_origin).normalize_or_zero();
                let cr = d0.cross(d_other);
                if cr.length_squared() > 1e-6 {
                    chosen_basis = PlaneBasis::from_normal_and_origin(cr, p_origin);
                    break;
                }
            }
            if chosen_basis.is_some() {
                break;
            }
        }
        if chosen_basis.is_none() {
            // Una sola arista (o varias colineales): usar plano horizontal Z salvo que sea vertical
            let fallback_n = if d0.z.abs() > 0.95 { DVec3::Y } else { DVec3::Z };
            chosen_basis = PlaneBasis::from_normal_and_origin(fallback_n, p_origin);
        }
    }

    let basis = chosen_basis?;

    // Filtrar aristas coplanares con `basis` y encadenarlas en polilíneas abiertas o cerradas
    let coplanar_eids: Vec<EdgeId> = valid_eids
        .into_iter()
        .filter(|eid| {
            let e = &graph.edges[eid];
            let a = graph.vertices[&e.v1];
            let b = graph.vertices[&e.v2];
            basis.normal.dot(a - basis.origin).abs() <= 1e-3
                && basis.normal.dot(b - basis.origin).abs() <= 1e-3
        })
        .collect();
    if coplanar_eids.is_empty() {
        return None;
    }

    let chains = build_edge_chains(graph, &coplanar_eids);
    if chains.is_empty() {
        return None;
    }
    Some((basis, chains))
}

fn build_edge_chains(
    graph: &TopologicalGraph,
    eids: &[EdgeId],
) -> Vec<(Vec<VertexId>, bool)> {
    let mut adj: BTreeMap<VertexId, Vec<(VertexId, EdgeId)>> = BTreeMap::new();
    for &eid in eids {
        let e = &graph.edges[&eid];
        adj.entry(e.v1).or_default().push((e.v2, eid));
        adj.entry(e.v2).or_default().push((e.v1, eid));
    }

    let mut used: BTreeSet<EdgeId> = BTreeSet::new();
    let mut chains: Vec<(Vec<VertexId>, bool)> = Vec::new();

    // 1. Iniciar primero cadenas abiertas desde vértices con grado != 2 (extremos libres de grado 1 o nudos)
    for (&start_v, inc) in &adj {
        if inc.len() == 2 {
            continue;
        }
        for &(nbr, first_eid) in inc {
            if !used.insert(first_eid) {
                continue;
            }
            let mut path = vec![start_v, nbr];
            let mut curr = nbr;
            let mut closed_here = false;
            while adj[&curr].len() == 2 {
                let next_pair = adj[&curr]
                    .iter()
                    .find(|&&(_, ceid)| !used.contains(&ceid))
                    .copied();
                if let Some((next_v, next_eid)) = next_pair {
                    used.insert(next_eid);
                    if next_v == path[0] {
                        closed_here = true;
                        break;
                    }
                    path.push(next_v);
                    curr = next_v;
                } else {
                    break;
                }
            }
            chains.push((path, closed_here));
        }
    }

    // 2. Cualquier arista restante pertenece a ciclos cerrados puros de grado 2
    for &eid in eids {
        if !used.insert(eid) {
            continue;
        }
        let e = &graph.edges[&eid];
        let mut path = vec![e.v1, e.v2];
        let mut curr = e.v2;
        while let Some((next_v, next_eid)) = adj[&curr]
            .iter()
            .find(|&&(_, ceid)| !used.contains(&ceid))
            .copied()
        {
            used.insert(next_eid);
            if next_v == path[0] {
                break;
            }
            path.push(next_v);
            curr = next_v;
        }
        if path.len() >= 3 {
            chains.push((path, true));
        } else {
            chains.push((path, false));
        }
    }

    chains
}

pub fn get_selection_offset_frame(
    graph: &TopologicalGraph,
    sel: &SelectionSet,
) -> Option<SelectionOffsetFrame> {
    let (basis, chains) = resolve_selection_chains(graph, sel)?;
    let mut source_polylines = Vec::with_capacity(chains.len());
    for (vids, is_closed) in chains {
        let mut pts: Vec<[f64; 3]> = vids.iter().map(|v| graph.vertices[v].to_array()).collect();
        if is_closed && pts.len() >= 3 {
            pts.push(pts[0]);
        }
        source_polylines.push(pts);
    }
    Some(SelectionOffsetFrame {
        origin_local: basis.origin.to_array(),
        normal_local: basis.normal.to_array(),
        source_polylines,
    })
}

/// Calcula las polilíneas 3D desfasadas `(Vec<(pts_local, is_closed)>, distancia_positiva)` hacia el lado de `cursor_local`
pub fn compute_selection_offset_polylines(
    graph: &TopologicalGraph,
    sel: &SelectionSet,
    cursor_local: DVec3,
    override_signed_dist: Option<f64>,
) -> Option<(Vec<(Vec<DVec3>, bool)>, f64)> {
    let (basis, chains) = resolve_selection_chains(graph, sel)?;
    let cursor_2d = basis.to_2d(cursor_local);

    // A single inside/outside decision applies to every selected ring, even
    // across a shared edge. Open paths still use their local tangent.
    let mut inside_closed = false;
    let mut global_min_dist = f64::INFINITY;
    for (vids, is_closed) in &chains {
        let pts2: Vec<DVec2> = vids.iter().map(|v| basis.to_2d(graph.vertices[v])).collect();
        if *is_closed && point_in_ring_2d(cursor_2d, &pts2) {
            inside_closed = true;
        }
        let seg_count = if *is_closed { pts2.len() } else { pts2.len().saturating_sub(1) };
        for i in 0..seg_count {
            let a = pts2[i];
            let b = pts2[(i + 1) % pts2.len()];
            let ab = b - a;
            let l2 = ab.length_squared();
            let t = if l2 > 1e-14 { ((cursor_2d - a).dot(ab) / l2).clamp(0.0, 1.0) } else { 0.0 };
            let d = cursor_2d.distance(a + ab * t);
            if d < global_min_dist {
                global_min_dist = d;
            }
        }
    }

    let abs_dist = match override_signed_dist {
        Some(v) => v.abs(),
        None => global_min_dist,
    };
    if !abs_dist.is_finite() || abs_dist <= EPSILON {
        return None;
    }
    let flip_sign = if override_signed_dist.map_or(false, |v| v < 0.0) {
        -1.0
    } else {
        1.0
    };

    let closed_distance = if inside_closed { -abs_dist } else { abs_dist } * flip_sign;
    let mut out_polylines: Vec<(Vec<DVec3>, bool)> = Vec::new();

    for (vids, is_closed) in chains {
        let raw_2d: Vec<DVec2> = vids.iter().map(|v| basis.to_2d(graph.vertices[v])).collect();
        if is_closed {
            let rings = clean_closed_offset_rings_2d(&raw_2d, closed_distance);
            // Reject the full operation if a narrow contour collapses.
            if rings.is_empty() {
                return None;
            }
            for ring in rings {
                out_polylines.push((ring.into_iter().map(|p| basis.to_3d(p)).collect(), true));
            }
        } else if let Some(pts3) = offset_open_chain_2d(&basis, &raw_2d, cursor_2d, abs_dist, flip_sign) {
            out_polylines.push((pts3, false));
        }
    }

    if out_polylines.is_empty() {
        None
    } else {
        Some((out_polylines, abs_dist))
    }
}

fn offset_open_chain_2d(
    basis: &PlaneBasis,
    raw_2d: &[DVec2],
    cursor_2d: DVec2,
    abs_dist: f64,
    flip_sign: f64,
) -> Option<Vec<DVec3>> {
    if raw_2d.len() < 2 {
        return None;
    }
    // Simplificar vértices intermedios colineales conservando ambos extremos
    let mut clean: Vec<DVec2> = Vec::with_capacity(raw_2d.len());
    clean.push(raw_2d[0]);
    for i in 1..(raw_2d.len() - 1) {
        let d1 = (raw_2d[i] - *clean.last().unwrap()).normalize_or_zero();
        let d2 = (raw_2d[i + 1] - raw_2d[i]).normalize_or_zero();
        if (d1.x * d2.y - d1.y * d2.x).abs() > 1e-6 {
            clean.push(raw_2d[i]);
        }
    }
    clean.push(*raw_2d.last().unwrap());

    let num_segs = clean.len() - 1;
    let mut normals: Vec<DVec2> = Vec::with_capacity(num_segs);
    let mut best_seg = 0usize;
    let mut best_d = f64::INFINITY;
    let mut best_proj = clean[0];

    for i in 0..num_segs {
        let a = clean[i];
        let b = clean[i + 1];
        let dir = (b - a).normalize_or_zero();
        normals.push(DVec2::new(dir.y, -dir.x));

        let ab = b - a;
        let l2 = ab.length_squared();
        let t = if l2 > 1e-14 { ((cursor_2d - a).dot(ab) / l2).clamp(0.0, 1.0) } else { 0.0 };
        let proj = a + ab * t;
        let d = cursor_2d.distance(proj);
        if d < best_d {
            best_d = d;
            best_seg = i;
            best_proj = proj;
        }
    }

    let side = if (cursor_2d - best_proj).dot(normals[best_seg]) >= 0.0 {
        1.0
    } else {
        -1.0
    };
    let signed_d = abs_dist * side * flip_sign;

    let mut out = Vec::with_capacity(clean.len());
    // Extremo inicial: desplazamiento perpendicular puro al primer segmento
    out.push(basis.to_3d(clean[0] + normals[0] * signed_d));
    // Esquinas interiores: bisectriz a inglete (miter)
    for i in 1..num_segs {
        let n_prev = normals[i - 1];
        let n_next = normals[i];
        let bis = n_prev + n_next;
        let denom = 1.0 + n_prev.dot(n_next);
        let miter = if denom <= 0.05 || bis.length_squared() <= 1e-12 {
            n_next * signed_d
        } else {
            bis * (signed_d / denom).clamp(-abs_dist * 4.0, abs_dist * 4.0)
        };
        out.push(basis.to_3d(clean[i] + miter));
    }
    // Extremo final: desplazamiento perpendicular puro al último segmento
    out.push(basis.to_3d(clean[num_segs] + normals[num_segs - 1] * signed_d));
    Some(out)
}

// =============================================================================
// MOVER Y COPIAR ARISTAS / CARAS SELECCIONADAS (Move, Copy Ctrl y Array *N / /N)
// =============================================================================
fn collect_selected_move_sets(
    graph: &TopologicalGraph,
    sel: &SelectionSet,
) -> (BTreeSet<VertexId>, BTreeSet<EdgeId>) {
    let mut moved_eids: BTreeSet<EdgeId> = BTreeSet::new();
    let mut moved_vids: BTreeSet<VertexId> = BTreeSet::new();

    for &vid in &sel.vertices {
        if graph.vertices.contains_key(&vid) {
            moved_vids.insert(vid);
        }
    }

    for &eid in &sel.edges {
        if let Some(e) = graph.edges.get(&eid) {
            moved_eids.insert(eid);
            moved_vids.insert(e.v1);
            moved_vids.insert(e.v2);
        }
    }

    for &fid in &sel.faces {
        if let Some(f) = graph.faces.get(&fid) {
            for ring in std::iter::once(&f.outer_loop).chain(f.holes.iter()) {
                let n = ring.len();
                for i in 0..n {
                    let a = ring[i];
                    let b = ring[(i + 1) % n];
                    moved_vids.insert(a);
                    moved_vids.insert(b);
                    let key = if a < b { (a, b) } else { (b, a) };
                    if let Some(&eid) = graph.edge_lookup.get(&key) {
                        moved_eids.insert(eid);
                    }
                }
            }
        }
    }

    (moved_vids, moved_eids)
}

pub fn selection_centroid_local(graph: &TopologicalGraph, sel: &SelectionSet) -> Option<DVec3> {
    let (vids, _) = collect_selected_move_sets(graph, sel);
    if vids.is_empty() {
        return None;
    }
    let mut sum = DVec3::ZERO;
    let mut count = 0usize;
    for vid in vids {
        if let Some(&p) = graph.vertices.get(&vid) {
            sum += p;
            count += 1;
        }
    }
    if count == 0 {
        None
    } else {
        Some(sum / (count as f64))
    }
}

pub fn selection_bounds_local(graph: &TopologicalGraph, sel: &SelectionSet) -> Option<(DVec3, DVec3)> {
    let (vids, _) = collect_selected_move_sets(graph, sel);
    if vids.is_empty() {
        return None;
    }
    let mut min_p = DVec3::splat(f64::INFINITY);
    let mut max_p = DVec3::splat(f64::NEG_INFINITY);
    let mut found = false;
    for vid in vids {
        if let Some(&p) = graph.vertices.get(&vid) {
            min_p = min_p.min(p);
            max_p = max_p.max(p);
            found = true;
        }
    }
    if found {
        Some((min_p, max_p))
    } else {
        None
    }
}

/// Devuelve pares de puntos 3D `[p1, p2, ...]` en espacio local para vista previa GPU de Mover/Copiar aristas/caras
pub fn preview_move_selection_lines(
    graph: &TopologicalGraph,
    sel: &SelectionSet,
    delta_local: DVec3,
    copy_mode: bool,
) -> Vec<[f32; 3]> {
    let (moved_vids, moved_eids) = collect_selected_move_sets(graph, sel);
    if moved_vids.is_empty() {
        return Vec::new();
    }

    let mut out = Vec::new();
    let to_f32 = |v: DVec3| [v.x as f32, v.y as f32, v.z as f32];

    if copy_mode {
        for eid in moved_eids {
            if let Some(e) = graph.edges.get(&eid) {
                let p1 = graph.vertices[&e.v1] + delta_local;
                let p2 = graph.vertices[&e.v2] + delta_local;
                out.push(to_f32(p1));
                out.push(to_f32(p2));
            }
        }
    } else {
        for e in graph.edges.values() {
            if (e.flags & edge_flags::HIDDEN) != 0 {
                continue;
            }
            let m1 = moved_vids.contains(&e.v1);
            let m2 = moved_vids.contains(&e.v2);
            if !m1 && !m2 {
                continue;
            }
            let p1 = graph.vertices[&e.v1] + if m1 { delta_local } else { DVec3::ZERO };
            let p2 = graph.vertices[&e.v2] + if m2 { delta_local } else { DVec3::ZERO };
            out.push(to_f32(p1));
            out.push(to_f32(p2));
        }
    }

    out
}

fn points_are_coplanar(pts: &[DVec3]) -> bool {
    if pts.len() <= 3 {
        return true;
    }
    let p0 = pts[0];
    let mut best_n = DVec3::ZERO;
    let mut best_len_sq = 0.0;
    for i in 1..(pts.len() - 1) {
        for j in (i + 1)..pts.len() {
            let cr = (pts[i] - p0).cross(pts[j] - p0);
            let l2 = cr.length_squared();
            if l2 > best_len_sq {
                best_len_sq = l2;
                best_n = cr;
            }
        }
    }
    if best_len_sq <= 1e-12 {
        return true;
    }
    let n = best_n / best_len_sq.sqrt();
    pts.iter().all(|&p| (p - p0).dot(n).abs() <= 1e-4)
}

fn pt_lies_on_segment_3d(p: DVec3, a: DVec3, b: DVec3, tol: f64) -> bool {
    let ab = b - a;
    let l2 = ab.length_squared();
    if l2 <= EPSILON * EPSILON {
        return p.distance_squared(a) <= tol * tol;
    }
    let t = ((p - a).dot(ab) / l2).clamp(0.0, 1.0);
    p.distance_squared(a + ab * t) <= tol * tol
}

/// Aplica Mover (`copy_mode == false`) o Copiar/Array (`copy_mode == true`) sobre las aristas/caras seleccionadas
pub fn apply_move_or_copy_selection(
    graph: &mut TopologicalGraph,
    sel: &mut SelectionSet,
    deltas_local: &[DVec3],
    copy_mode: bool,
) -> Result<(), String> {
    let (moved_vids, moved_eids) = collect_selected_move_sets(graph, sel);
    if moved_vids.is_empty() {
        return Err("No hay aristas ni caras seleccionadas para mover".to_string());
    }
    if deltas_local.is_empty() {
        return Ok(());
    }

    // 1. Modo Copia / Array (`Ctrl` + `*N` o `/N`): inserta copias pegajosas en el grafo (si hay aristas/caras seleccionadas)
    if copy_mode && !moved_eids.is_empty() {
        let segs: Vec<(DVec3, DVec3, bool)> = moved_eids
            .iter()
            .filter_map(|eid| {
                let e = graph.edges.get(eid)?;
                Some((graph.vertices[&e.v1], graph.vertices[&e.v2], e.user_drawn))
            })
            .collect();

        for &delta in deltas_local {
            if delta.length_squared() <= EPSILON * EPSILON {
                continue;
            }
            for &(p1, p2, ud) in &segs {
                graph.add_sticky_segment_full(p1 + delta, p2 + delta, ud, false, false);
            }
        }
        rebuild_faces(graph);
        sel.sanitize(graph);
        return Ok(());
    }

    // 2. Modo Mover / Deformar topología con Auto-Fold y soldadura pegajosa
    let delta = deltas_local[0];
    if delta.length_squared() <= EPSILON * EPSILON {
        return Ok(());
    }

    deform_move(graph, sel, &moved_vids, |_| delta, false)
}

/// Each selected vertex follows an incident edge. Reuse Move's topology repair,
/// material transfer and selection restoration instead of editing the display mesh.
pub(crate) type Rail = (VertexId, VertexId, [f64; 3], [f64; 3]);

pub(crate) fn slide_rails(graph: &TopologicalGraph, sel: &SelectionSet) -> Vec<Rail> {
    if !sel.faces.is_empty() {
        return Vec::new();
    }
    let (moved, _) = collect_selected_move_sets(graph, sel);
    let mut rails = Vec::new();
    let mut covered = BTreeSet::new();
    for edge in graph.edges.values() {
        if edge.flags & (edge_flags::HIDDEN | edge_flags::USER_HIDDEN) != 0 {
            continue;
        }
        let (a, b) = match (moved.contains(&edge.v1), moved.contains(&edge.v2)) {
            (true, false) => (edge.v1, edge.v2),
            (false, true) => (edge.v2, edge.v1),
            _ => continue,
        };
        covered.insert(a);
        rails.push((a, b, graph.vertices[&a].to_array(), graph.vertices[&b].to_array()));
    }
    if covered == moved { rails } else { Vec::new() }
}

pub(crate) fn apply_slide(
    graph: &mut TopologicalGraph,
    sel: &mut SelectionSet,
    paths: Vec<(VertexId, VertexId)>,
    factor: f64,
) -> Result<(), String> {
    if !factor.is_finite() || factor <= 0.0 || factor > 1.0 {
        return Err("Usa un factor mayor que cero y hasta uno".into());
    }
    let valid: BTreeSet<_> = slide_rails(graph, sel).into_iter()
        .map(|(a, b, _, _)| (a, b)).collect();
    let (moved, _) = collect_selected_move_sets(graph, sel);
    let mut delta = BTreeMap::new();
    for (a, b) in paths {
        if !valid.contains(&(a,b)) || delta.contains_key(&a) {
            return Err("La arista de deslizamiento ya no está disponible".into());
        }
        delta.insert(a, (graph.vertices[&b] - graph.vertices[&a]) * factor);
    }
    if moved.is_empty() || delta.len() != moved.len() {
        return Err("Faltan aristas adyacentes para la selección".into());
    }
    for e in graph.edges.values() {
        let pos = |v| graph.vertices[&v] + delta.get(&v).copied().unwrap_or(DVec3::ZERO);
        if moved.contains(&e.v1) && moved.contains(&e.v2)
            && pos(e.v1).distance(pos(e.v2)) <= EPSILON
        {
            return Err("El deslizamiento colapsaría una arista seleccionada".into());
        }
    }
    deform_move(graph, sel, &moved, |vid| delta[&vid], true)
}

fn deform_move(
    graph: &mut TopologicalGraph,
    sel: &mut SelectionSet,
    moved_vids: &BTreeSet<VertexId>,
    offset: impl Fn(VertexId) -> DVec3,
    variable: bool,
) -> Result<(), String> {
    let post_pos = |vid: VertexId| -> DVec3 {
        let p = graph.vertices[&vid];
        if moved_vids.contains(&vid) { p + offset(vid) } else { p }
    };

    // Detectar caras que se alabean (dejan de ser coplanares) al mover parcialmente sus vértices -> Auto-Fold SOFT
    let mut autofold_diagonals: Vec<(DVec3, DVec3)> = Vec::new();
    for face in graph.faces.values() {
        let any_moved = face
            .outer_loop
            .iter()
            .chain(face.holes.iter().flatten())
            .any(|v| moved_vids.contains(v));
        let all_moved = face
            .outer_loop
            .iter()
            .chain(face.holes.iter().flatten())
            .all(|v| moved_vids.contains(v));

        if any_moved && (variable || !all_moved) {
            let pts_after: Vec<DVec3> = face
                .outer_loop
                .iter()
                .chain(face.holes.iter().flatten())
                .map(|&v| post_pos(v))
                .collect();
            if !points_are_coplanar(&pts_after) {
                let tris = triangulate_face(face, &graph.vertices);
                for [va, vb, vc] in tris {
                    for (u, w) in [(va, vb), (vb, vc), (vc, va)] {
                        let key = if u < w { (u, w) } else { (w, u) };
                        if !graph.edge_lookup.contains_key(&key) {
                            let pa = post_pos(u);
                            let pb = post_pos(w);
                            let dup = autofold_diagonals.iter().any(|&(x, y)| {
                                (x.distance_squared(pa) <= 1e-12 && y.distance_squared(pb) <= 1e-12)
                                    || (x.distance_squared(pb) <= 1e-12
                                        && y.distance_squared(pa) <= 1e-12)
                            });
                            if !dup {
                                autofold_diagonals.push((pa, pb));
                            }
                        }
                    }
                }
            }
        }
    }

    let selected_moved_vert_targets: Vec<DVec3> = sel
        .vertices
        .iter()
        .filter_map(|&vid| graph.vertices.get(&vid).map(|_| post_pos(vid)))
        .collect();

    let mut static_segs: Vec<(DVec3, DVec3, bool, i32)> = Vec::new();
    let mut dynamic_segs: Vec<(DVec3, DVec3, bool, i32)> = Vec::new();
    let mut selected_moved_targets: Vec<(DVec3, DVec3)> = Vec::new();

    for (&eid, e) in &graph.edges {
        if (e.flags & edge_flags::HIDDEN) != 0 {
            continue;
        }
        let m1 = moved_vids.contains(&e.v1);
        let m2 = moved_vids.contains(&e.v2);
        let p1 = post_pos(e.v1);
        let p2 = post_pos(e.v2);
        if p1.distance_squared(p2) <= EPSILON * EPSILON {
            continue;
        }
        if sel.edges.contains(&eid) {
            selected_moved_targets.push((p1, p2));
        }
        if !m1 && !m2 {
            static_segs.push((p1, p2, e.user_drawn, e.flags));
        } else {
            dynamic_segs.push((p1, p2, e.user_drawn, e.flags));
        }
    }

    let pinned_pts_after: Vec<DVec3> = graph
        .pinned_vertices
        .iter()
        .filter_map(|&vid| graph.vertices.get(&vid).map(|_| post_pos(vid)))
        .collect();
    let void_loops_pts: Vec<Vec<DVec3>> = graph
        .void_cycles
        .iter()
        .map(|cyc| cyc.iter().filter_map(|&v| graph.vertices.get(&v).map(|_| post_pos(v))).collect())
        .filter(|pts: &Vec<DVec3>| pts.len() >= 3)
        .collect();
    let flipped_loops_pts: Vec<Vec<DVec3>> = graph
        .flipped_cycles
        .iter()
        .map(|cyc| cyc.iter().filter_map(|&v| graph.vertices.get(&v).map(|_| post_pos(v))).collect())
        .filter(|pts: &Vec<DVec3>| pts.len() >= 3)
        .collect();

    let mut new_graph = TopologicalGraph::new();
    new_graph.guide_lines = graph.guide_lines.clone();
    new_graph.guide_points = graph.guide_points.clone();
    new_graph.dimensions = graph.dimensions.clone();
    let mut soft_segments: Vec<(DVec3, DVec3)> = Vec::new();
    let mut user_hidden_segments: Vec<(DVec3, DVec3)> = Vec::new();

    for (p1, p2, ud, flags) in static_segs.into_iter().chain(dynamic_segs.into_iter()) {
        new_graph.add_sticky_segment_full(p1, p2, ud, false, false);
        if (flags & edge_flags::SOFT) != 0 {
            soft_segments.push((p1, p2));
        }
        if (flags & edge_flags::USER_HIDDEN) != 0 {
            user_hidden_segments.push((p1, p2));
        }
    }

    for (pa, pb) in autofold_diagonals {
        new_graph.add_sticky_segment_full(pa, pb, false, false, false);
        soft_segments.push((pa, pb));
    }

    if !soft_segments.is_empty() || !user_hidden_segments.is_empty() {
        for edge in new_graph.edges.values_mut() {
            let ea = new_graph.vertices[&edge.v1];
            let eb = new_graph.vertices[&edge.v2];
            if soft_segments.iter().any(|&(sa, sb)| {
                pt_lies_on_segment_3d(ea, sa, sb, EPSILON * 5.0)
                    && pt_lies_on_segment_3d(eb, sa, sb, EPSILON * 5.0)
            }) {
                edge.flags |= edge_flags::SOFT;
            }
            if user_hidden_segments.iter().any(|&(ha, hb)| {
                pt_lies_on_segment_3d(ea, ha, hb, EPSILON * 5.0)
                    && pt_lies_on_segment_3d(eb, ha, hb, EPSILON * 5.0)
            }) {
                edge.flags |= edge_flags::USER_HIDDEN;
            }
        }
    }

    for pp in &pinned_pts_after {
        for (&vid, &vp) in &new_graph.vertices {
            if vp.distance_squared(*pp) <= (EPSILON * 10.0) * (EPSILON * 10.0) {
                new_graph.pinned_vertices.insert(vid);
            }
        }
    }

    new_graph.heal_collinear_degree2_vertices();
    new_graph.prune_orphan_vertices();

    for vpts in &void_loops_pts {
        if points_are_coplanar(vpts) {
            if let Some(chain) = new_graph.find_vertices_along_loop(vpts) {
                new_graph.void_cycles.insert(canonical_cycle_signature(&chain));
            }
        }
    }
    for fpts in &flipped_loops_pts {
        if points_are_coplanar(fpts) {
            if let Some(chain) = new_graph.find_vertices_along_loop(fpts) {
                new_graph.flipped_cycles.insert(canonical_cycle_signature(&chain));
            }
        }
    }

    rebuild_faces(&mut new_graph);
    transfer_materials(graph, &mut new_graph, post_pos);
    *graph = new_graph;

    // Conservar seleccionadas las aristas o vértices movidos en su nueva posición
    sel.clear();
    for (ta, tb) in &selected_moved_targets {
        for (&eid, e) in &graph.edges {
            let ea = graph.vertices[&e.v1];
            let eb = graph.vertices[&e.v2];
            if pt_lies_on_segment_3d(ea, *ta, *tb, EPSILON * 10.0)
                && pt_lies_on_segment_3d(eb, *ta, *tb, EPSILON * 10.0)
            {
                sel.edges.insert(eid);
            }
        }
    }
    for tv in &selected_moved_vert_targets {
        for (&vid, &vp) in &graph.vertices {
            if vp.distance_squared(*tv) <= (EPSILON * 10.0) * (EPSILON * 10.0) {
                sel.vertices.insert(vid);
            }
        }
    }

    Ok(())
}

/// Rebuild an arc from its original chord and side, without preview snapping.
/// The point on the arc selects the side. The old center distinguishes the long sweep.
pub fn arc_with_radius(
    start: DVec3, end: DVec3, via: DVec3, old_center: DVec3,
    radius: f64, segments: usize,
) -> Option<(Vec<DVec3>, DVec3)> {
    let chord = end - start;
    let half = chord.length() * 0.5;
    if !radius.is_finite() || half <= EPSILON || !(3..=256).contains(&segments)
        || radius < half * (1.0 - f32::EPSILON as f64) {
        return None;
    }
    let along = chord.normalize();
    let mid = start + chord * 0.5;
    let offset = via - mid;
    let side = (offset - along * offset.dot(along)).normalize_or_zero();
    if !side.is_finite() || side.length_squared() < 0.5 {
        return None;
    }
    let major = (old_center - mid).dot(side) > half * 1e-10;
    // RNA stores floats at single precision. Keep a semicircle exact at the limit.
    let r = if (radius - half).abs() <= half * f32::EPSILON as f64 { half } else { radius };
    let height = ((r - half) * (r + half)).sqrt();
    let center = mid + side * if major { height } else { -height };
    let minor_half = (half / r).asin();
    let span = if major { std::f64::consts::PI - minor_half } else { minor_half };
    let mut points = Vec::with_capacity(segments + 1);
    points.push(start);
    for i in 1..segments {
        let angle = span * (2.0 * i as f64 / segments as f64 - 1.0);
        // cos(angle) - cos(span), stable even for a shallow arc.
        let rise = 2.0 * r * ((span + angle) * 0.5).sin() * ((span - angle) * 0.5).sin();
        points.push(mid + along * (r * angle.sin()) + side * rise);
    }
    points.push(end);
    Some((points, center))
}

/// Calcula los puntos 3D de un Arco de 2 puntos + flecha (`bulge`), devolviendo `(pts, is_semicircle, radius, Option<center>)`
pub fn compute_two_point_arc_full(
    p1: DVec3,
    p2: DVec3,
    cursor_on_plane: DVec3,
    plane_normal: DVec3,
    segments: usize,
) -> Option<(Vec<DVec3>, bool, f64, Option<DVec3>)> {
    let chord = p2 - p1;
    let chord_len = chord.length();
    if chord_len <= EPSILON * 10.0 {
        return None;
    }
    let seg_count = segments.clamp(3, 128);
    let mid = (p1 + p2) * 0.5;
    let chord_dir = chord / chord_len;
    let n_unit = plane_normal.normalize_or_zero();
    if n_unit.length_squared() < 0.5 {
        return None;
    }
    let perp_dir = n_unit.cross(chord_dir).normalize_or_zero();

    let mut bulge = (cursor_on_plane - mid).dot(perp_dir);
    let half_chord = chord_len * 0.5;

    let mut is_semicircle = false;
    if (bulge.abs() - half_chord).abs() <= half_chord * 0.045 {
        bulge = half_chord * bulge.signum();
        is_semicircle = true;
    }

    if bulge.abs() <= EPSILON * 10.0 {
        return Some((vec![p1, p2], false, 0.0, None));
    }

    let h = bulge.abs();
    let radius = (h * h + half_chord * half_chord) / (2.0 * h);
    let bulge_unit = perp_dir * bulge.signum();
    let center = mid + bulge_unit * (h - radius);

    let v_start = p1 - center;
    let v_end = p2 - center;
    let u_x = v_start.normalize_or_zero();
    let apex = mid + bulge_unit * h;
    let v_apex = apex - center;
    let mut axis_rot = u_x.cross(v_apex).normalize_or_zero();
    if axis_rot.length_squared() < 0.5 {
        axis_rot = n_unit * bulge.signum();
    }
    let u_y = axis_rot.cross(u_x).normalize_or_zero();

    let mut sweep_angle = v_end.dot(u_y).atan2(v_end.dot(u_x));
    if sweep_angle <= 0.0 {
        sweep_angle += std::f64::consts::TAU;
    }

    let mut pts = Vec::with_capacity(seg_count + 1);
    pts.push(p1);
    for i in 1..seg_count {
        let frac = (i as f64) / (seg_count as f64);
        let ang = sweep_angle * frac;
        let pt = center + (u_x * ang.cos() + u_y * ang.sin()) * radius;
        pts.push(pt);
    }
    pts.push(p2);

    Some((pts, is_semicircle, radius, Some(center)))
}

/// Calcula los puntos 3D de un Arco de 2 puntos + flecha (`bulge`), detectando Semicírculo
pub fn compute_two_point_arc(
    p1: DVec3,
    p2: DVec3,
    cursor_on_plane: DVec3,
    plane_normal: DVec3,
    segments: usize,
) -> Option<(Vec<DVec3>, bool, f64)> {
    let (pts, is_semi, radius, _) =
        compute_two_point_arc_full(p1, p2, cursor_on_plane, plane_normal, segments)?;
    Some((pts, is_semi, radius))
}

/// Extrae el volumen 3D conexo que contiene `seed_face_id` hacia un nuevo `TopologicalGraph` aislado
pub fn extract_connected_volume_by_face(
    src_graph: &mut TopologicalGraph,
    seed_face_id: FaceId,
) -> Result<(TopologicalGraph, DVec3), String> {
    let seed_face = src_graph
        .faces
        .get(&seed_face_id)
        .ok_or_else(|| format!("Cara {seed_face_id} no encontrada"))?;

    let mut visited_verts: BTreeSet<VertexId> = BTreeSet::new();
    let mut queue: Vec<VertexId> = seed_face.outer_loop.clone();
    for h in &seed_face.holes {
        queue.extend(h.iter().copied());
    }
    for &v in &queue {
        visited_verts.insert(v);
    }

    while let Some(curr_v) = queue.pop() {
        for edge in src_graph.edges.values() {
            let nbr = if edge.v1 == curr_v {
                Some(edge.v2)
            } else if edge.v2 == curr_v {
                Some(edge.v1)
            } else {
                None
            };
            if let Some(nv) = nbr {
                if visited_verts.insert(nv) {
                    queue.push(nv);
                }
            }
        }
    }

    extract_vertex_subset_to_new_graph(src_graph, &visited_verts)
}

pub fn extract_vertex_subset_to_new_graph(
    src_graph: &mut TopologicalGraph,
    target_verts: &BTreeSet<VertexId>,
) -> Result<(TopologicalGraph, DVec3), String> {
    if target_verts.is_empty() {
        return Err("No hay vértices seleccionados para agrupar".to_string());
    }

    let mut extracted_edges: Vec<(DVec3, DVec3, bool)> = Vec::new();
    let mut edges_to_remove = Vec::new();

    for (&eid, edge) in &src_graph.edges {
        if target_verts.contains(&edge.v1) && target_verts.contains(&edge.v2) {
            extracted_edges.push((
                src_graph.vertices[&edge.v1],
                src_graph.vertices[&edge.v2],
                edge.user_drawn,
            ));
            edges_to_remove.push(eid);
        }
    }

    if extracted_edges.is_empty() {
        return Err("La selección no contiene aristas completas para agrupar".to_string());
    }

    let mut min_pt = DVec3::splat(f64::INFINITY);
    for &(p1, p2, _) in &extracted_edges {
        min_pt = min_pt.min(p1).min(p2);
    }

    let mut new_graph = TopologicalGraph::new();
    for &(p1, p2, user_drawn) in &extracted_edges {
        new_graph.add_sticky_segment_full(p1 - min_pt, p2 - min_pt, user_drawn, false, false);
    }

    let mut remaining_voids = BTreeSet::new();
    for cyc in std::mem::take(&mut src_graph.void_cycles) {
        if cyc.iter().all(|vid| target_verts.contains(vid)) {
            let shifted_pts: Vec<DVec3> = cyc
                .iter()
                .filter_map(|vid| src_graph.vertices.get(vid).map(|&p| p - min_pt))
                .collect();
            if let Some(new_chain) = new_graph.find_vertices_along_loop(&shifted_pts) {
                new_graph
                    .void_cycles
                    .insert(canonical_cycle_signature(&new_chain));
            }
        } else {
            remaining_voids.insert(cyc);
        }
    }
    src_graph.void_cycles = remaining_voids;

    for (cyc, &mat_idx) in &src_graph.face_materials {
        if mat_idx > 0 && cyc.iter().all(|vid| target_verts.contains(vid)) {
            let shifted_pts: Vec<DVec3> = cyc
                .iter()
                .filter_map(|vid| src_graph.vertices.get(vid).map(|&p| p - min_pt))
                .collect();
            if let Some(new_chain) = new_graph.find_vertices_along_loop(&shifted_pts) {
                new_graph
                    .face_materials
                    .insert(canonical_cycle_signature(&new_chain), mat_idx);
            }
        }
    }
    rebuild_faces(&mut new_graph);

    for eid in edges_to_remove {
        src_graph.remove_edge(eid);
    }
    src_graph.prune_orphan_vertices();
    rebuild_faces(src_graph);

    Ok((new_graph, min_pt))
}

// =============================================================================
// FOLLOW ME ("SÍGUEME") — BARRIDO 3D CON INGLETES EXACTOS, REVOLUCIÓN Y XOR
// =============================================================================
#[derive(Debug, Clone)]
pub struct FollowMePath {
    /// Para camino abierto: `P_0 .. P_m` (`m >= 1` segmentos).
    /// Para camino cerrado: `P_0 .. P_{k-1}` (`k >= 3` segmentos, donde el segmento `k-1` une `P_{k-1} -> P_0`).
    pub points: Vec<DVec3>,
    pub is_closed: bool,
    pub explicit_order: bool,
    pub seg_smooth: Vec<bool>,
    pub seg_curve_centers: Vec<Option<DVec3>>,
    pub source_face_id: Option<FaceId>,
}

impl FollowMePath {
    pub fn to_preview_line_pairs_f32(&self) -> Vec<[f32; 3]> {
        let to_f32 = |v: DVec3| [v.x as f32, v.y as f32, v.z as f32];
        let n = self.points.len();
        if n < 2 {
            return Vec::new();
        }
        let seg_count = if self.is_closed { n } else { n - 1 };
        let mut out = Vec::with_capacity(seg_count * 2);
        for i in 0..seg_count {
            let a = self.points[i];
            let b = self.points[(i + 1) % n];
            out.push(to_f32(a));
            out.push(to_f32(b));
        }
        out
    }
}

pub fn build_follow_me_path_from_vids(
    graph: &TopologicalGraph,
    vids: &[VertexId],
    is_closed: bool,
    explicit_order: bool,
    source_face_id: Option<FaceId>,
) -> Option<FollowMePath> {
    let min_len = if is_closed { 3 } else { 2 };
    if vids.len() < min_len {
        return None;
    }

    let mut raw_pts: Vec<DVec3> = Vec::with_capacity(vids.len());
    for &vid in vids {
        raw_pts.push(*graph.vertices.get(&vid)?);
    }

    let n = vids.len();
    let seg_count = if is_closed { n } else { n - 1 };
    let mut raw_smooth = Vec::with_capacity(seg_count);
    let mut raw_centers = Vec::with_capacity(seg_count);
    for i in 0..seg_count {
        let a = vids[i];
        let b = vids[(i + 1) % n];
        let key = if a < b { (a, b) } else { (b, a) };
        if let Some(e) = graph.edge_lookup.get(&key).and_then(|eid| graph.edges.get(eid)) {
            raw_smooth.push(e.is_smooth_curve);
            raw_centers.push(e.curve_center);
        } else {
            raw_smooth.push(false);
            raw_centers.push(None);
        }
    }

    // Simplificar vértices intermedios estrictamente colineales en tramos rectos (evita anillos redundantes)
    let mut points = Vec::with_capacity(n);
    let mut seg_smooth = Vec::with_capacity(seg_count);
    let mut seg_curve_centers = Vec::with_capacity(seg_count);

    if !is_closed {
        points.push(raw_pts[0]);
        let mut cur_sm = raw_smooth[0];
        let mut cur_cc = raw_centers[0];
        for i in 1..(n - 1) {
            let prev_p = *points.last().unwrap();
            let curr_p = raw_pts[i];
            let next_p = raw_pts[i + 1];
            let d1 = (curr_p - prev_p).normalize_or_zero();
            let d2 = (next_p - curr_p).normalize_or_zero();
            let next_sm = raw_smooth[i];
            let next_cc = raw_centers[i];
            if !cur_sm && !next_sm && d1.dot(d2) > 1.0 - 1e-7 {
                // Omitir vértice colineal intermedio
                cur_sm = false;
                cur_cc = None;
            } else {
                points.push(curr_p);
                seg_smooth.push(cur_sm);
                seg_curve_centers.push(cur_cc);
                cur_sm = next_sm;
                cur_cc = next_cc;
            }
        }
        points.push(raw_pts[n - 1]);
        seg_smooth.push(cur_sm);
        seg_curve_centers.push(cur_cc);
        if points.len() < 2 {
            return None;
        }
    } else {
        for i in 0..n {
            let prev_i = (i + n - 1) % n;
            let next_i = (i + 1) % n;
            let d1 = (raw_pts[i] - raw_pts[prev_i]).normalize_or_zero();
            let d2 = (raw_pts[next_i] - raw_pts[i]).normalize_or_zero();
            if !raw_smooth[prev_i] && !raw_smooth[i] && d1.dot(d2) > 1.0 - 1e-7 {
                continue;
            }
            points.push(raw_pts[i]);
            seg_smooth.push(raw_smooth[i]);
            seg_curve_centers.push(raw_centers[i]);
        }
        if points.len() < 3 {
            return None;
        }
    }

    Some(FollowMePath {
        points,
        is_closed,
        explicit_order,
        seg_smooth,
        seg_curve_centers,
        source_face_id,
    })
}

/// Extrae un recorrido válido de Follow Me a partir de la selección activa:
/// - Si hay 1 cara seleccionada (sin aristas sueltas extra, o con sus propias aristas de borde), usa su contorno exterior cerrado.
/// - Si hay una cadena continua de aristas seleccionadas (abierta o cerrada, sin bifurcaciones T), la ordena.
pub fn resolve_selection_follow_me_path(
    graph: &TopologicalGraph,
    sel: &SelectionSet,
) -> Option<FollowMePath> {
    if sel.edges.is_empty() && sel.faces.len() == 1 {
        let fid = *sel.faces.iter().next()?;
        let face = graph.faces.get(&fid)?;
        return build_follow_me_path_from_vids(graph, &face.outer_loop, true, false, Some(fid));
    }

    if sel.edges.is_empty() {
        return None;
    }

    let mut adj: BTreeMap<VertexId, Vec<(VertexId, EdgeId)>> = BTreeMap::new();
    let mut valid_edge_count = 0usize;
    for &eid in &sel.edges {
        let Some(e) = graph.edges.get(&eid) else {
            continue;
        };
        if (e.flags & edge_flags::HIDDEN) != 0 {
            continue;
        }
        adj.entry(e.v1).or_default().push((e.v2, eid));
        adj.entry(e.v2).or_default().push((e.v1, eid));
        valid_edge_count += 1;
    }
    if valid_edge_count == 0 {
        return None;
    }

    // Si hay bifurcaciones (grado > 2) no es un camino único; salvo que haya 1 sola cara seleccionada (p. ej. doble clic)
    let mut deg1_verts = Vec::new();
    for (&vid, nbrs) in &adj {
        if nbrs.len() > 2 {
            if sel.faces.len() == 1 {
                let fid = *sel.faces.iter().next()?;
                let face = graph.faces.get(&fid)?;
                return build_follow_me_path_from_vids(
                    graph,
                    &face.outer_loop,
                    true,
                    false,
                    Some(fid),
                );
            }
            return None;
        }
        if nbrs.len() == 1 {
            deg1_verts.push(vid);
        }
    }

    let is_closed = if deg1_verts.is_empty() {
        true
    } else if deg1_verts.len() == 2 {
        false
    } else {
        return None;
    };

    let start_v = if is_closed {
        *adj.keys().next()?
    } else {
        deg1_verts[0]
    };

    let mut ordered_vids = Vec::with_capacity(valid_edge_count + 1);
    let mut used_edges = BTreeSet::new();
    ordered_vids.push(start_v);
    let mut curr = start_v;

    loop {
        let nbrs = adj.get(&curr)?;
        let next_step = nbrs
            .iter()
            .find(|&&(_, eid)| !used_edges.contains(&eid))
            .copied();
        let Some((next_v, eid)) = next_step else {
            break;
        };
        used_edges.insert(eid);
        if is_closed && next_v == start_v {
            break;
        }
        ordered_vids.push(next_v);
        curr = next_v;
    }

    if used_edges.len() != valid_edge_count {
        // Componentes desconectadas
        return None;
    }

    let src_fid = if sel.faces.len() == 1 {
        sel.faces.iter().next().copied()
    } else {
        None
    };
    build_follow_me_path_from_vids(graph, &ordered_vids, is_closed, false, src_fid)
}

fn find_shortest_vertex_chain(
    graph: &TopologicalGraph,
    start_v: VertexId,
    goal_v: VertexId,
    forbidden: &BTreeSet<VertexId>,
    max_hops: usize,
) -> Option<Vec<VertexId>> {
    if start_v == goal_v {
        return Some(vec![start_v]);
    }
    let mut adj: BTreeMap<VertexId, Vec<VertexId>> = BTreeMap::new();
    for e in graph.edges.values() {
        if (e.flags & edge_flags::HIDDEN) != 0 {
            continue;
        }
        adj.entry(e.v1).or_default().push(e.v2);
        adj.entry(e.v2).or_default().push(e.v1);
    }

    let mut parent: BTreeMap<VertexId, VertexId> = BTreeMap::new();
    let mut depth: BTreeMap<VertexId, usize> = BTreeMap::new();
    let mut queue = VecDeque::new();
    queue.push_back(start_v);
    depth.insert(start_v, 0);

    while let Some(u) = queue.pop_front() {
        let d = depth[&u];
        if d >= max_hops {
            continue;
        }
        let Some(nbrs) = adj.get(&u) else {
            continue;
        };
        for &v in nbrs {
            if v != goal_v && forbidden.contains(&v) {
                continue;
            }
            if depth.contains_key(&v) {
                continue;
            }
            parent.insert(v, u);
            depth.insert(v, d + 1);
            if v == goal_v {
                let mut path = vec![goal_v];
                let mut cur = goal_v;
                while cur != start_v {
                    cur = parent[&cur];
                    path.push(cur);
                }
                path.reverse();
                return Some(path);
            }
            queue.push_back(v);
        }
    }
    None
}

/// Actualiza interactivamente el camino trazado con el mouse durante `Sketch Follow Me`:
/// - Si `alt_perimeter` está activo sobre una cara distinta al perfil, toma el bucle completo de esa cara.
/// - Si el mouse se acerca a una arista conectada, inicia el camino desde el perfil, avanza (incluso a través de curvas/esquinas vía BFS), retrocede si el usuario vuelve atrás, o cierra el bucle al regresar al inicio.
pub fn step_interactive_follow_me_trace(
    graph: &TopologicalGraph,
    profile_face_id: FaceId,
    current_vids: &[VertexId],
    current_closed: bool,
    hovered_edge_id: Option<EdgeId>,
    hovered_face_id: Option<FaceId>,
    alt_perimeter: bool,
    cursor_local: DVec3,
) -> (Vec<VertexId>, bool) {
    let Some(prof_face) = graph.faces.get(&profile_face_id) else {
        return (current_vids.to_vec(), current_closed);
    };

    if alt_perimeter {
        if let Some(hfid) = hovered_face_id {
            if hfid != profile_face_id {
                if let Some(hface) = graph.faces.get(&hfid) {
                    return (hface.outer_loop.clone(), true);
                }
            }
        }
    }

    let Some(eid) = hovered_edge_id else {
        return (current_vids.to_vec(), current_closed);
    };
    let Some(edge) = graph.edges.get(&eid) else {
        return (current_vids.to_vec(), current_closed);
    };
    if (edge.flags & edge_flags::HIDDEN) != 0 {
        return (current_vids.to_vec(), current_closed);
    }

    let p1 = graph.vertices[&edge.v1];
    let p2 = graph.vertices[&edge.v2];
    let prof_verts: BTreeSet<VertexId> = prof_face
        .outer_loop
        .iter()
        .chain(prof_face.holes.iter().flatten())
        .copied()
        .collect();
    let prof_centroid: DVec3 = prof_face
        .outer_loop
        .iter()
        .map(|v| graph.vertices[v])
        .sum::<DVec3>()
        / (prof_face.outer_loop.len() as f64);

    // 1. Iniciar trazado cuando aún no hay camino
    if current_vids.len() < 2 {
        // Ignorar aristas que pertenecen únicamente al propio contorno coplanar del perfil
        let edge_dir = (p2 - p1).normalize_or_zero();
        if prof_verts.contains(&edge.v1)
            && prof_verts.contains(&edge.v2)
            && edge_dir.dot(prof_face.normal).abs() < 0.05
        {
            return (current_vids.to_vec(), false);
        }

        if prof_verts.contains(&edge.v1) && !prof_verts.contains(&edge.v2) {
            return (vec![edge.v1, edge.v2], false);
        }
        if prof_verts.contains(&edge.v2) && !prof_verts.contains(&edge.v1) {
            return (vec![edge.v2, edge.v1], false);
        }

        // Elegir como inicio el extremo más cercano al perfil, y como punta el otro extremo
        let d1 = p1.distance(prof_centroid);
        let d2 = p2.distance(prof_centroid);
        if d1 <= d2 {
            return (vec![edge.v1, edge.v2], false);
        } else {
            return (vec![edge.v2, edge.v1], false);
        }
    }

    let mut vids = current_vids.to_vec();
    let mut is_closed = current_closed;

    // Elegir el vértice objetivo de la arista bajo el cursor según cercanía al cursor
    let target_v = if cursor_local.distance_squared(p1) <= cursor_local.distance_squared(p2) {
        edge.v1
    } else {
        edge.v2
    };
    let other_v = if target_v == edge.v1 {
        edge.v2
    } else {
        edge.v1
    };

    // Si ya estaba cerrado y el usuario retrocede al último vértice, reabrir
    if is_closed {
        if target_v == *vids.last().unwrap() {
            return (vids, false);
        }
        return (vids, true);
    }

    let first_v = vids[0];
    let last_v = *vids.last().unwrap();

    // Cerrar bucle al regresar al vértice inicial (con al menos 3 vértices)
    if (target_v == first_v || (other_v == first_v && last_v == target_v)) && vids.len() >= 3 {
        if last_v != first_v {
            let mut forbidden: BTreeSet<VertexId> = vids[1..(vids.len() - 1)].iter().copied().collect();
            forbidden.remove(&first_v);
            if let Some(bridge) = find_shortest_vertex_chain(graph, last_v, first_v, &forbidden, 16)
            {
                for &bv in &bridge[1..(bridge.len() - 1)] {
                    vids.push(bv);
                }
                return (vids, true);
            }
        }
    }

    // Retroceso (backtracking) si el cursor regresa a un vértice previo del recorrido
    if let Some(existing_idx) = vids.iter().position(|&v| v == target_v) {
        if existing_idx >= 1 && existing_idx + 1 < vids.len() {
            vids.truncate(existing_idx + 1);
            is_closed = false;
        }
        return (vids, is_closed);
    }

    // Avance directo o encadenamiento por camino más corto sobre el grafo (ideal para curvas/arcos)
    let goal = if target_v != last_v { target_v } else { other_v };
    if goal != last_v && !vids.contains(&goal) {
        let forbidden: BTreeSet<VertexId> = vids[..vids.len() - 1].iter().copied().collect();
        if let Some(chain) = find_shortest_vertex_chain(graph, last_v, goal, &forbidden, 24) {
            for &cv in &chain[1..] {
                if cv == first_v && vids.len() >= 3 {
                    return (vids, true);
                }
                if !vids.contains(&cv) {
                    vids.push(cv);
                }
            }
        }
    }

    (vids, is_closed)
}

#[derive(Debug, Clone)]
struct SweptRingSet {
    /// Para cada anillo `r` (`0..=m` abierto, `0..k` cerrado): `(outer_pts, holes_pts)`
    rings: Vec<(Vec<DVec3>, Vec<Vec<DVec3>>)>,
    is_closed: bool,
    /// Por vértice del `outer_loop` / `holes`: si la generatriz longitudinal debe ser `SOFT`
    outer_vert_smooth: Vec<bool>,
    holes_vert_smooth: Vec<Vec<bool>>,
    /// Por junta `r`: si el anillo transversal de inglete debe ser `SOFT` (curvas suaves como Círculo/Arco)
    joint_ring_smooth: Vec<bool>,
}

fn analytical_arc_endpoint_tangent(
    p_start: DVec3,
    p_end: DVec3,
    center: DVec3,
    at_end: bool,
) -> Option<DVec3> {
    let r0 = p_start - center;
    let r1 = p_end - center;
    let n_arc = r0.cross(r1).normalize_or_zero();
    if n_arc.length_squared() < 0.5 {
        return None;
    }
    let chord = (p_end - p_start).normalize_or_zero();
    let r_vec = if at_end { r1 } else { r0 };
    let mut tan = n_arc.cross(r_vec).normalize_or_zero();
    if tan.length_squared() < 0.5 {
        return None;
    }
    if tan.dot(chord) < 0.0 {
        tan = -tan;
    }
    Some(tan)
}

fn project_point_along_dir_to_plane(
    pt: DVec3,
    dir: DVec3,
    plane_origin: DVec3,
    plane_normal: DVec3,
) -> DVec3 {
    let denom = dir.dot(plane_normal);
    let safe_denom = if denom.abs() < 0.12 {
        0.12 * if denom >= 0.0 { 1.0 } else { -1.0 }
    } else {
        denom
    };
    let s = (plane_origin - pt).dot(plane_normal) / safe_denom;
    pt + dir * s
}

fn min_dist_segment_to_points(a: DVec3, b: DVec3, pts: &[DVec3]) -> f64 {
    let ab = b - a;
    let l2 = ab.length_squared();
    let mut best = f64::INFINITY;
    for &p in pts {
        let t = if l2 > 1e-14 {
            ((p - a).dot(ab) / l2).clamp(0.0, 1.0)
        } else {
            0.0
        };
        let d = p.distance(a + ab * t);
        if d < best {
            best = d;
        }
    }
    best
}

fn is_face_attached_to_non_profile_3d(graph: &TopologicalGraph, profile_face_id: FaceId) -> bool {
    let Some(face) = graph.faces.get(&profile_face_id) else {
        return false;
    };
    let mut local_verts: BTreeSet<VertexId> = face.outer_loop.iter().copied().collect();
    for h in &face.holes {
        local_verts.extend(h.iter().copied());
    }
    for edge in graph.edges.values() {
        if edge.adjacent_faces.len() == 1 && edge.adjacent_faces[0] == profile_face_id {
            continue;
        }
        if !local_verts.contains(&edge.v1) && !local_verts.contains(&edge.v2) {
            continue;
        }
        let on1 = (face.normal.dot(graph.vertices[&edge.v1]) - face.plane_d).abs() <= 1e-4;
        let on2 = (face.normal.dot(graph.vertices[&edge.v2]) - face.plane_d).abs() <= 1e-4;
        if on1 ^ on2 {
            return true;
        }
    }
    false
}

fn compute_follow_me_rings(
    graph: &TopologicalGraph,
    profile_face_id: FaceId,
    raw_path: &FollowMePath,
) -> Result<SweptRingSet, String> {
    if raw_path.source_face_id == Some(profile_face_id) {
        return Err("Elige una cara de perfil distinta a la cara del recorrido".to_string());
    }
    let face = graph
        .faces
        .get(&profile_face_id)
        .ok_or_else(|| format!("Cara de perfil {profile_face_id} no encontrada"))?;

    let outer_src: Vec<DVec3> = face.outer_loop.iter().map(|v| graph.vertices[v]).collect();
    let holes_src: Vec<Vec<DVec3>> = face
        .holes
        .iter()
        .map(|h| h.iter().map(|v| graph.vertices[v]).collect())
        .collect();
    let all_prof_pts: Vec<DVec3> = outer_src
        .iter()
        .chain(holes_src.iter().flatten())
        .copied()
        .collect();
    let prof_centroid = outer_src.iter().copied().sum::<DVec3>() / (outer_src.len() as f64);

    // Detectar qué vértices del perfil son curvas suaves (`SOFT` longitudinal)
    let loop_vert_smooth = |lp: &[VertexId]| -> Vec<bool> {
        let n = lp.len();
        let mut edge_sm = vec![false; n];
        for i in 0..n {
            let a = lp[i];
            let b = lp[(i + 1) % n];
            let key = if a < b { (a, b) } else { (b, a) };
            if let Some(e) = graph.edge_lookup.get(&key).and_then(|eid| graph.edges.get(eid)) {
                edge_sm[i] = e.is_smooth_curve;
            }
        }
        (0..n)
            .map(|i| edge_sm[(i + n - 1) % n] && edge_sm[i])
            .collect()
    };
    let outer_vert_smooth = loop_vert_smooth(&face.outer_loop);
    let holes_vert_smooth: Vec<Vec<bool>> = face.holes.iter().map(|h| loop_vert_smooth(h)).collect();

    let n_prof = face.normal;

    if raw_path.is_closed {
        let k = raw_path.points.len();
        if k < 3 {
            return Err("El recorrido cerrado necesita al menos 3 vértices".to_string());
        }
        let mut tangents = Vec::with_capacity(k);
        for i in 0..k {
            let t = (raw_path.points[(i + 1) % k] - raw_path.points[i]).normalize_or_zero();
            if t.length_squared() < 0.5 {
                return Err("El recorrido contiene un segmento degenerado".to_string());
            }
            tangents.push(t);
        }
        let mut miters = Vec::with_capacity(k);
        for i in 0..k {
            let t_prev = tangents[(i + k - 1) % k];
            let t_curr = tangents[i];
            let sum = t_prev + t_curr;
            let m = if sum.length_squared() > 1e-6 {
                sum.normalize()
            } else {
                t_curr
            };
            miters.push(m);
        }

        // Elegir el índice inicial óptimo `best_i` (priorizando planos radiales exactos para revolución / cercanía perpendicular)
        let mut best_i: Option<usize> = None;
        let mut best_score = f64::NEG_INFINITY;
        for i in 0..k {
            let align_t = n_prof.dot(tangents[i]).abs();
            let align_m = n_prof.dot(miters[i]).abs();
            if align_t < 0.12 && align_m < 0.85 {
                continue;
            }
            if tangents[i].dot(miters[i]).abs() < 0.12 {
                continue;
            }
            let plane_dist = (raw_path.points[i] - prof_centroid).dot(n_prof).abs();
            let seg_dist = min_dist_segment_to_points(
                raw_path.points[i],
                raw_path.points[(i + 1) % k],
                &all_prof_pts,
            );
            // Gran bono si el plano del perfil coincide exactamente con el plano bisector `Pi_i` (Esfera / Copa / Revolución)
            let radial_bonus = if align_m > 0.998 && plane_dist <= 1e-3 {
                1000.0
            } else {
                0.0
            };
            let score = radial_bonus + align_t * 10.0 - seg_dist;
            if score > best_score {
                best_score = score;
                best_i = Some(i);
            }
        }

        let i0 = best_i.ok_or_else(|| {
            "El perfil es coplanar a todo el recorrido; oriéntalo transversal al camino".to_string()
        })?;

        // Rotar cíclicamente para comenzar en `i0`
        let pts: Vec<DVec3> = (0..k).map(| idx| raw_path.points[(i0 + idx) % k]).collect();
        let t_rot: Vec<DVec3> = (0..k).map(|idx| tangents[(i0 + idx) % k]).collect();
        let m_rot: Vec<DVec3> = (0..k).map(|idx| miters[(i0 + idx) % k]).collect();
        let sm_rot: Vec<bool> = (0..k).map(|idx| raw_path.seg_smooth[(i0 + idx) % k]).collect();

        let joint_ring_smooth: Vec<bool> = (0..k)
            .map(|idx| sm_rot[(idx + k - 1) % k] && sm_rot[idx])
            .collect();

        let proj_ring = |ring: &(Vec<DVec3>, Vec<Vec<DVec3>>),
                         dir: DVec3,
                         p_plane: DVec3,
                         n_plane: DVec3|
         -> (Vec<DVec3>, Vec<Vec<DVec3>>) {
            let o = ring
                .0
                .iter()
                .map(|&v| project_point_along_dir_to_plane(v, dir, p_plane, n_plane))
                .collect();
            let h = ring
                .1
                .iter()
                .map(|hl| {
                    hl.iter()
                        .map(|&v| project_point_along_dir_to_plane(v, dir, p_plane, n_plane))
                        .collect()
                })
                .collect();
            (o, h)
        };

        let mut rings = Vec::with_capacity(k);
        let ring0 = proj_ring(&(outer_src, holes_src), t_rot[0], pts[0], m_rot[0]);
        rings.push(ring0);
        for step in 0..(k - 1) {
            let next_ring = proj_ring(&rings[step], t_rot[step], pts[step + 1], m_rot[step + 1]);
            rings.push(next_ring);
        }

        Ok(SweptRingSet {
            rings,
            is_closed: true,
            outer_vert_smooth,
            holes_vert_smooth,
            joint_ring_smooth,
        })
    } else {
        let mut pts = raw_path.points.clone();
        let mut sm = raw_path.seg_smooth.clone();
        let mut ccs = raw_path.seg_curve_centers.clone();
        let m = pts.len().saturating_sub(1);
        if m == 0 {
            return Err("El recorrido necesita al menos 1 segmento".to_string());
        }

        let t_fwd = (pts[1] - pts[0]).normalize_or_zero();
        let t_rev = (pts[m - 1] - pts[m]).normalize_or_zero();
        let d_start = pts[0].distance(prof_centroid);
        let d_end = pts[m].distance(prof_centroid);
        let align_fwd = n_prof.dot(t_fwd).abs();
        let align_rev = n_prof.dot(t_rev).abs();

        let should_reverse = if raw_path.explicit_order {
            align_fwd < 0.04 && align_rev > 0.15
        } else if align_fwd < 0.06 && align_rev >= 0.06 {
            true
        } else if align_rev < 0.06 && align_fwd >= 0.06 {
            false
        } else {
            d_end + 1e-4 < d_start
        };

        if should_reverse {
            pts.reverse();
            sm.reverse();
            ccs.reverse();
        }

        let mut tangents = Vec::with_capacity(m);
        for i in 0..m {
            let t = (pts[i + 1] - pts[i]).normalize_or_zero();
            if t.length_squared() < 0.5 {
                return Err("El recorrido contiene un segmento degenerado".to_string());
            }
            tangents.push(t);
        }

        if n_prof.dot(tangents[0]).abs() < 0.04 {
            return Err(
                "El perfil es paralelo al inicio del recorrido; oriéntalo transversal al camino"
                    .to_string(),
            );
        }

        let attached_3d = is_face_attached_to_non_profile_3d(graph, profile_face_id);

        // Tangente analítica en extremos de Arco si tiene `curve_center`
        let arc_tan0 = if sm[0] {
            ccs[0].and_then(|c| analytical_arc_endpoint_tangent(pts[0], pts[1], c, false))
        } else {
            None
        };
        let arc_tan_end = if sm[m - 1] {
            ccs[m - 1].and_then(|c| analytical_arc_endpoint_tangent(pts[m - 1], pts[m], c, true))
        } else {
            None
        };

        let m0 = if let Some(at0) = arc_tan0 {
            at0
        } else if attached_3d {
            if n_prof.dot(tangents[0]) >= 0.0 {
                n_prof
            } else {
                -n_prof
            }
        } else {
            tangents[0]
        };

        let m_end = arc_tan_end.unwrap_or(tangents[m - 1]);

        let mut miters = Vec::with_capacity(m + 1);
        miters.push(m0);
        for i in 1..m {
            let sum = tangents[i - 1] + tangents[i];
            let mi = if sum.length_squared() > 1e-6 {
                sum.normalize()
            } else {
                tangents[i]
            };
            miters.push(mi);
        }
        miters.push(m_end);

        // Si es un perfil 2D libre inclinado respecto a un tramo recto, rotarlo ortogonal a `tangents[0]`
        // para preservar exactamente su sección transversal (p. ej. tubo circular sobre rampa inclinada)
        let (init_outer, init_holes): (Vec<DVec3>, Vec<Vec<DVec3>>) =
            if !attached_3d && !sm[0] && n_prof.dot(tangents[0]).abs() < 0.998 {
                let signed_n = if n_prof.dot(tangents[0]) >= 0.0 {
                    n_prof
                } else {
                    -n_prof
                };
                let q = DQuat::from_rotation_arc(signed_n, tangents[0]);
                // Ancla: proyección de `pts[0]` sobre el plano del perfil si está cerca, o centroide
                let anchor_on_prof = pts[0] - n_prof * (pts[0] - prof_centroid).dot(n_prof);
                let o = outer_src
                    .iter()
                    .map(|&v| pts[0] + q * (v - anchor_on_prof))
                    .collect();
                let h = holes_src
                    .iter()
                    .map(|hl| {
                        hl.iter()
                            .map(|&v| pts[0] + q * (v - anchor_on_prof))
                            .collect()
                    })
                    .collect();
                (o, h)
            } else {
                let o = outer_src
                    .iter()
                    .map(|&v| project_point_along_dir_to_plane(v, tangents[0], pts[0], miters[0]))
                    .collect();
                let h = holes_src
                    .iter()
                    .map(|hl| {
                        hl.iter()
                            .map(|&v| {
                                project_point_along_dir_to_plane(v, tangents[0], pts[0], miters[0])
                            })
                            .collect()
                    })
                    .collect();
                (o, h)
            };

        let mut rings = Vec::with_capacity(m + 1);
        rings.push((init_outer, init_holes));
        for step in 0..m {
            let prev = &rings[step];
            let dir = tangents[step];
            let p_pl = pts[step + 1];
            let n_pl = miters[step + 1];
            let o = prev
                .0
                .iter()
                .map(|&v| project_point_along_dir_to_plane(v, dir, p_pl, n_pl))
                .collect();
            let h = prev
                .1
                .iter()
                .map(|hl| {
                    hl.iter()
                        .map(|&v| project_point_along_dir_to_plane(v, dir, p_pl, n_pl))
                        .collect()
                })
                .collect();
            rings.push((o, h));
        }

        let mut joint_ring_smooth = vec![false; m + 1];
        for i in 1..m {
            joint_ring_smooth[i] = sm[i - 1] && sm[i];
        }

        Ok(SweptRingSet {
            rings,
            is_closed: false,
            outer_vert_smooth,
            holes_vert_smooth,
            joint_ring_smooth,
        })
    }
}

/// Genera los pares de líneas 3D (`Vec<[f32; 3]>`) de vista previa en vivo del sólido barrido por Follow Me
pub fn preview_follow_me_lines(
    graph: &TopologicalGraph,
    profile_face_id: FaceId,
    path: &FollowMePath,
) -> Option<Vec<[f32; 3]>> {
    let ring_set = compute_follow_me_rings(graph, profile_face_id, path).ok()?;
    let to_f32 = |v: DVec3| [v.x as f32, v.y as f32, v.z as f32];
    let mut lines: Vec<[f32; 3]> = Vec::new();

    let num_rings = ring_set.rings.len();
    let seg_steps = if ring_set.is_closed {
        num_rings
    } else {
        num_rings.saturating_sub(1)
    };

    // Anillos transversales (tapas y juntas; para curvas densas mostramos todas o las principales)
    for r in 0..num_rings {
        let (outer, holes) = &ring_set.rings[r];
        for lp in std::iter::once(outer).chain(holes.iter()) {
            let n = lp.len();
            for j in 0..n {
                let a = lp[j];
                let b = lp[(j + 1) % n];
                if a.distance_squared(b) > EPSILON * EPSILON {
                    lines.push(to_f32(a));
                    lines.push(to_f32(b));
                }
            }
        }
    }

    // Rieles longitudinales
    for s in 0..seg_steps {
        let next_s = (s + 1) % num_rings;
        let (o0, h0) = &ring_set.rings[s];
        let (o1, h1) = &ring_set.rings[next_s];
        for j in 0..o0.len() {
            if o0[j].distance_squared(o1[j]) > EPSILON * EPSILON {
                lines.push(to_f32(o0[j]));
                lines.push(to_f32(o1[j]));
            }
        }
        for (hl0, hl1) in h0.iter().zip(h1.iter()) {
            for j in 0..hl0.len() {
                if hl0[j].distance_squared(hl1[j]) > EPSILON * EPSILON {
                    lines.push(to_f32(hl0[j]));
                    lines.push(to_f32(hl1[j]));
                }
            }
        }
    }

    Some(lines)
}

/// Ejecuta la operación topológica completa de `Follow Me` ("Sígueme") integrándola con el grafo existente:
/// - Consume pestañas 2D libres del perfil para no dejar tabiques internos atrapados dentro de esferas o molduras.
/// - Realiza XOR planar contra volúmenes 3D existentes (permitiendo biseles/chaflanes sustractivos y unión limpia de cornisas).
/// - Preserva hojas guía 2D planas (como el piso circular bajo una cúpula).
/// - Marca automáticamente como `SOFT` las generatrices y anillos de curvas suaves (esferas, tubos, molduras curvas).
pub fn apply_follow_me(
    graph: &mut TopologicalGraph,
    profile_face_id: FaceId,
    path: &FollowMePath,
) -> Result<(), String> {
    let ring_set = compute_follow_me_rings(graph, profile_face_id, path)?;
    let prof_face = graph
        .faces
        .get(&profile_face_id)
        .cloned()
        .ok_or_else(|| "Cara de perfil no encontrada".to_string())?;

    // 1. Identificar aristas libres exclusivas de la hoja 2D del perfil (`adjacent_faces == [profile_face_id]`)
    let mut free_profile_eids: BTreeSet<EdgeId> = BTreeSet::new();
    let mut all_prof_eids: BTreeSet<EdgeId> = BTreeSet::new();
    let mut collect_loop_eids = |lp: &[VertexId]| {
        let n = lp.len();
        for i in 0..n {
            let a = lp[i];
            let b = lp[(i + 1) % n];
            let key = if a < b { (a, b) } else { (b, a) };
            if let Some(&eid) = graph.edge_lookup.get(&key) {
                all_prof_eids.insert(eid);
                if let Some(e) = graph.edges.get(&eid) {
                    if e.adjacent_faces.len() == 1 && e.adjacent_faces[0] == profile_face_id {
                        free_profile_eids.insert(eid);
                    }
                }
            }
        }
    };
    collect_loop_eids(&prof_face.outer_loop);
    for h in &prof_face.holes {
        collect_loop_eids(h);
    }

    let old_loose_wires: Vec<(DVec3, DVec3)> = graph
        .edges
        .values()
        .filter(|e| e.adjacent_faces.is_empty())
        .map(|e| (graph.vertices[&e.v1], graph.vertices[&e.v2]))
        .collect();

    // Clasificar las caras previas en `old_3d_patches` (piel de sólidos 3D -> XOR) vs `old_2d_patches` (hojas planas 2D -> Unión)
    let profile_vanishes = !free_profile_eids.is_empty();
    let mut old_3d_patches: Vec<PlanarPatch3D> = Vec::new();
    let mut old_2d_patches: Vec<PlanarPatch3D> = Vec::new();

    for (&fid, f) in &graph.faces {
        if fid == profile_face_id && profile_vanishes {
            continue;
        }
        let mut f_verts: BTreeSet<VertexId> = f.outer_loop.iter().copied().collect();
        for h in &f.holes {
            f_verts.extend(h.iter().copied());
        }
        // Incluir vértices de caras coplanares contiguas (p. ej. pared + triángulo de chaflán)
        for (&ofid, of) in &graph.faces {
            if ofid == fid || (ofid == profile_face_id && profile_vanishes) {
                continue;
            }
            if of.normal.dot(f.normal).abs() > 1.0 - 1e-5
                && (of.plane_d * of.normal.dot(f.normal) - f.plane_d).abs() <= 1e-4
                && of.outer_loop.iter().any(|v| f_verts.contains(v))
            {
                f_verts.extend(of.outer_loop.iter().copied());
            }
        }

        let mut is_3d_skin = false;
        for (&eid, e) in &graph.edges {
            if free_profile_eids.contains(&eid) || e.adjacent_faces.is_empty() {
                continue;
            }
            if !f_verts.contains(&e.v1) && !f_verts.contains(&e.v2) {
                continue;
            }
            let on1 = (f.normal.dot(graph.vertices[&e.v1]) - f.plane_d).abs() <= 1e-4;
            let on2 = (f.normal.dot(graph.vertices[&e.v2]) - f.plane_d).abs() <= 1e-4;
            if on1 ^ on2 {
                is_3d_skin = true;
                break;
            }
        }

        let patch = PlanarPatch3D::from_face(f, &graph.vertices, DVec3::ZERO);
        if is_3d_skin {
            old_3d_patches.push(patch);
        } else {
            old_2d_patches.push(patch);
        }
    }

    // Eliminar aristas libres del perfil 2D y degradar `user_drawn` en las aristas embebidas del perfil
    for &eid in &all_prof_eids {
        if free_profile_eids.contains(&eid) {
            graph.remove_edge(eid);
        } else if let Some(e) = graph.edges.get_mut(&eid) {
            e.user_drawn = false;
        }
    }
    graph.prune_orphan_vertices();

    // 2. Construir parches planares del volumen barrido e insertar sus aristas y banderas `SOFT`
    let mut swept_patches: Vec<PlanarPatch3D> = Vec::new();
    let mut soft_segments: Vec<(DVec3, DVec3)> = Vec::new();

    let num_rings = ring_set.rings.len();
    let seg_steps = if ring_set.is_closed {
        num_rings
    } else {
        num_rings.saturating_sub(1)
    };

    // Si el camino es abierto, agregar Tapas Inicial y Final (respetando huecos interiores del perfil!)
    if !ring_set.is_closed && num_rings >= 2 {
        let (start_o, start_h) = &ring_set.rings[0];
        if let Some(p_start) = PlanarPatch3D::from_polygon_3d(start_o, start_h) {
            swept_patches.push(p_start);
        }
        let (end_o, end_h) = &ring_set.rings[num_rings - 1];
        if let Some(p_end) = PlanarPatch3D::from_polygon_3d(end_o, end_h) {
            swept_patches.push(p_end);
        }
    }

    // Insertar todos los anillos transversales y las caras laterales barridas
    for r in 0..num_rings {
        let is_soft_ring = ring_set.joint_ring_smooth[r];
        let (outer, holes) = &ring_set.rings[r];
        for lp in std::iter::once(outer).chain(holes.iter()) {
            let n = lp.len();
            for j in 0..n {
                let a = lp[j];
                let b = lp[(j + 1) % n];
                if a.distance_squared(b) > EPSILON * EPSILON {
                    graph.add_sticky_segment_full(a, b, false, false, false);
                    if is_soft_ring {
                        soft_segments.push((a, b));
                    }
                }
            }
        }
    }

    let add_swept_quad = |a: DVec3,
                          b: DVec3,
                          c: DVec3,
                          d: DVec3,
                          rail_a_soft: bool,
                          swept_patches: &mut Vec<PlanarPatch3D>,
                          soft_segments: &mut Vec<(DVec3, DVec3)>,
                          graph: &mut TopologicalGraph| {
        if a.distance_squared(d) > EPSILON * EPSILON {
            graph.add_sticky_segment_full(a, d, false, false, false);
            if rail_a_soft {
                soft_segments.push((a, d));
            }
        }
        // Si es un cuadrilátero alabeado en 3D (torsión en curva espacial cerrada no planar), triangular con diagonal SOFT
        if !points_are_coplanar(&[a, b, c, d]) {
            if a.distance_squared(c) > EPSILON * EPSILON {
                graph.add_sticky_segment_full(a, c, false, false, false);
                soft_segments.push((a, c));
            }
            if let Some(t1) = PlanarPatch3D::from_polygon_3d(&[a, b, c], &[]) {
                swept_patches.push(t1);
            }
            if let Some(t2) = PlanarPatch3D::from_polygon_3d(&[a, c, d], &[]) {
                swept_patches.push(t2);
            }
        } else if let Some(q_patch) = PlanarPatch3D::from_polygon_3d(&[a, b, c, d], &[]) {
            swept_patches.push(q_patch);
        }
    };

    for s in 0..seg_steps {
        let next_s = (s + 1) % num_rings;
        let (o0, h0) = &ring_set.rings[s];
        let (o1, h1) = &ring_set.rings[next_s];

        let n_out = o0.len();
        for j in 0..n_out {
            let next_j = (j + 1) % n_out;
            add_swept_quad(
                o0[j],
                o0[next_j],
                o1[next_j],
                o1[j],
                ring_set.outer_vert_smooth[j],
                &mut swept_patches,
                &mut soft_segments,
                graph,
            );
        }

        for (h_idx, (hl0, hl1)) in h0.iter().zip(h1.iter()).enumerate() {
            let nh = hl0.len();
            for j in 0..nh {
                let next_j = (j + 1) % nh;
                let sm = ring_set
                    .holes_vert_smooth
                    .get(h_idx)
                    .and_then(|v| v.get(j))
                    .copied()
                    .unwrap_or(false);
                add_swept_quad(
                    hl0[j],
                    hl0[next_j],
                    hl1[next_j],
                    hl1[j],
                    sm,
                    &mut swept_patches,
                    &mut soft_segments,
                    graph,
                );
            }
        }
    }

    // 3. Evaluar regiones elementales con XOR 3D / Unión 2D y limpiar costuras coplanares y geometría recortada
    let eval_region_keep = |reg: &RawPlanarRegion, verts: &BTreeMap<VertexId, DVec3>| -> bool {
        let sample = sample_interior_point_of_region(reg, verts);
        let in_old_3d = old_3d_patches
            .iter()
            .any(|p| p.contains_3d_point(sample, reg.normal));
        let in_old_2d = old_2d_patches
            .iter()
            .any(|p| p.contains_3d_point(sample, reg.normal));
        let in_swept = (swept_patches
            .iter()
            .filter(|p| p.contains_3d_point(sample, reg.normal))
            .count()
            % 2)
            == 1;

        if in_old_3d {
            !in_swept
        } else if in_old_2d {
            true
        } else {
            in_swept
        }
    };

    let subdivided_regions = compute_raw_planar_regions(graph);
    let mut edge_surviving_normals: BTreeMap<EdgeId, Vec<DVec3>> = BTreeMap::new();
    for reg in &subdivided_regions {
        if eval_region_keep(reg, &graph.vertices) {
            for eid in collect_region_edge_ids(reg, graph) {
                edge_surviving_normals
                    .entry(eid)
                    .or_default()
                    .push(reg.normal);
            }
        }
    }

    let was_loose_wire = |p1: DVec3, p2: DVec3| -> bool {
        let mid = (p1 + p2) * 0.5;
        old_loose_wires.iter().any(|&(la, lb)| {
            TopologicalGraph::is_point_on_segment_3d(mid, la, lb, EPSILON * 5.0)
                && TopologicalGraph::is_point_on_segment_3d(p1, la, lb, EPSILON * 5.0)
                && TopologicalGraph::is_point_on_segment_3d(p2, la, lb, EPSILON * 5.0)
        })
    };

    let all_eids: Vec<EdgeId> = graph.edges.keys().copied().collect();
    for eid in all_eids {
        let edge = &graph.edges[&eid];
        let p1 = graph.vertices[&edge.v1];
        let p2 = graph.vertices[&edge.v2];
        let normals = edge_surviving_normals.get(&eid);
        let count = normals.map_or(0, |v| v.len());

        if count == 0 {
            if !was_loose_wire(p1, p2) {
                graph.remove_edge(eid);
            }
        } else if count == 2 && !edge.user_drawn {
            let n_list = normals.unwrap();
            if n_list[0].dot(n_list[1]).abs() > 1.0 - 1e-5 {
                graph.remove_edge(eid);
            }
        }
    }

    graph.heal_collinear_degree2_vertices();
    graph.prune_orphan_vertices();

    let cleaned_regions = compute_raw_planar_regions(graph);
    let mut new_void_cycles = BTreeSet::new();
    for reg in &cleaned_regions {
        if !eval_region_keep(reg, &graph.vertices) {
            new_void_cycles.insert(canonical_cycle_signature(&reg.outer_loop));
        }
    }
    graph.void_cycles = new_void_cycles;

    if !soft_segments.is_empty() {
        for edge in graph.edges.values_mut() {
            if edge.user_drawn {
                continue;
            }
            let ea = graph.vertices[&edge.v1];
            let eb = graph.vertices[&edge.v2];
            if soft_segments.iter().any(|&(sa, sb)| {
                TopologicalGraph::is_point_on_segment_3d(ea, sa, sb, EPSILON * 5.0)
                    && TopologicalGraph::is_point_on_segment_3d(eb, sa, sb, EPSILON * 5.0)
            }) {
                edge.flags |= edge_flags::SOFT;
            }
        }
    }

    rebuild_faces(graph);
    Ok(())
}

// =============================================================================
// FASE A (v1.1.0): DIVIDIR ARISTA, INVERTIR/ORIENTAR CARAS, ARCOS 3P/CENTRO Y FREEHAND
// =============================================================================

/// Calcula los `segments - 1` puntos intermedios equiespaciados de una arista para vista previa (`Divide`)
pub fn preview_divide_edge_points(
    graph: &TopologicalGraph,
    edge_id: EdgeId,
    segments: usize,
) -> Vec<[f64; 3]> {
    let n = segments.clamp(2, 200);
    let Some(edge) = graph.edges.get(&edge_id) else {
        return Vec::new();
    };
    let p1 = graph.vertices[&edge.v1];
    let p2 = graph.vertices[&edge.v2];
    (1..n)
        .map(|k| (p1 + (p2 - p1) * (k as f64 / n as f64)).to_array())
        .collect()
}

/// Divide una arista en `segments` tramos colineales iguales, fijando los vértices intermedios en `pinned_vertices`
/// para que `heal_collinear_degree2_vertices` nunca los fusione accidentalmente y preservando todas las caras vecinas.
pub fn divide_edge_equal_segments(
    graph: &mut TopologicalGraph,
    sel: &mut SelectionSet,
    edge_id: EdgeId,
    segments: usize,
) -> Result<Vec<[f64; 3]>, String> {
    let n = segments.clamp(2, 200);
    let old_edge = graph
        .remove_edge(edge_id)
        .ok_or_else(|| "Arista no encontrada para dividir".to_string())?;
    let p1 = graph.vertices[&old_edge.v1];
    let p2 = graph.vertices[&old_edge.v2];
    if p1.distance_squared(p2) <= EPSILON * EPSILON * 16.0 {
        // Restaurar si es demasiado corta
        graph.insert_raw_edge_full(
            old_edge.v1,
            old_edge.v2,
            old_edge.flags,
            old_edge.user_drawn,
            old_edge.is_smooth_curve,
            old_edge.curve_center,
        );
        return Err("La arista es demasiado corta para dividirse".to_string());
    }

    let mut chain_verts = Vec::with_capacity(n + 1);
    let mut div_pts = Vec::with_capacity(n - 1);
    chain_verts.push(old_edge.v1);
    for k in 1..n {
        let pt = p1 + (p2 - p1) * (k as f64 / n as f64);
        div_pts.push(pt.to_array());
        let vid = graph.get_or_create_vertex(pt);
        graph.pinned_vertices.insert(vid);
        if *chain_verts.last().unwrap() != vid && vid != old_edge.v2 {
            chain_verts.push(vid);
        }
    }
    if *chain_verts.last().unwrap() != old_edge.v2 {
        chain_verts.push(old_edge.v2);
    }

    if chain_verts.len() > 2 {
        graph.update_cycle_sets_on_split(
            old_edge.v1,
            old_edge.v2,
            &chain_verts[1..chain_verts.len() - 1],
        );
    }

    sel.clear();
    for pair in chain_verts.windows(2) {
        if let Some(neid) = graph.insert_raw_edge_full(
            pair[0],
            pair[1],
            old_edge.flags,
            true,
            old_edge.is_smooth_curve,
            old_edge.curve_center,
        ) {
            sel.edges.insert(neid);
        }
    }

    rebuild_faces(graph);
    sel.sanitize(graph);
    Ok(div_pts)
}

/// Invierte la orientación (`Reverse Faces`) de las caras indicadas alternando su firma en `flipped_cycles`
pub fn reverse_faces_orientation(graph: &mut TopologicalGraph, face_ids: &[FaceId]) -> usize {
    let mut count = 0usize;
    let unique_fids: BTreeSet<FaceId> = face_ids.iter().copied().collect();
    for fid in unique_fids {
        if let Some(face) = graph.faces.get(&fid) {
            let sig = canonical_cycle_signature(&face.outer_loop);
            if !graph.flipped_cycles.remove(&sig) {
                graph.flipped_cycles.insert(sig);
            }
            count += 1;
        }
    }
    count
}

fn find_raw_directed_edge_in_face(face: &Face, u: VertexId, v: VertexId) -> Option<bool> {
    let check_ring = |ring: &[VertexId]| -> Option<bool> {
        let n = ring.len();
        for i in 0..n {
            let a = ring[i];
            let b = ring[(i + 1) % n];
            if a == u && b == v {
                return Some(true);
            }
            if a == v && b == u {
                return Some(false);
            }
        }
        None
    };
    if let Some(dir) = check_ring(&face.outer_loop) {
        return Some(dir);
    }
    for h in &face.holes {
        if let Some(dir) = check_ring(h) {
            return Some(dir);
        }
    }
    None
}

/// Alinea la orientación frontal/trasera de todas las caras conectadas por aristas manifold a `seed_face_id` (`Orient Faces`)
pub fn orient_connected_faces(graph: &mut TopologicalGraph, seed_face_id: FaceId) -> usize {
    if !graph.faces.contains_key(&seed_face_id) {
        return 0;
    }
    let current_eff_flips = crate::mesher::compute_face_effective_flips(graph);
    orient_component(graph, seed_face_id, &current_eff_flips, &mut BTreeSet::new(), false).0
}

/// Process each touched component once. Prefer a selected face for open surfaces.
/// Returns (changes, closed shells, open sheets, ambiguous components skipped).
pub fn recalculate_normals(
    graph: &mut TopologicalGraph,
    selection: &crate::selection::SelectionSet,
) -> (usize, usize, usize, usize) {
    let mut seeds: Vec<_> = selection.faces.iter().copied()
        .filter(|id| graph.faces.contains_key(id)).collect();
    if selection.faces.is_empty() && selection.edges.is_empty() && selection.vertices.is_empty() {
        seeds.extend(graph.faces.keys().copied());
    } else {
        for (eid, edge) in &graph.edges {
            if selection.edges.contains(eid) || selection.vertices.contains(&edge.v1)
                || selection.vertices.contains(&edge.v2) {
                seeds.extend(edge.adjacent_faces.iter().copied());
            }
        }
    }
    let current = crate::mesher::compute_face_effective_flips(graph);
    let mut visited = BTreeSet::new();
    let (mut changed, mut closed, mut open, mut skipped) = (0, 0, 0, 0);
    for seed in seeds {
        if visited.contains(&seed) || !graph.faces.contains_key(&seed) { continue; }
        let (n, state) = orient_component(graph, seed, &current, &mut visited, true);
        changed += n;
        match state {
            Some(true) => closed += 1,
            Some(false) => open += 1,
            None => skipped += 1,
        }
    }
    (changed, closed, open, skipped)
}

fn orient_component(
    graph: &mut TopologicalGraph,
    seed_face_id: FaceId,
    current_eff_flips: &BTreeMap<FaceId, bool>,
    visited: &mut BTreeSet<FaceId>,
    skip_ambiguous: bool,
) -> (usize, Option<bool>) {
    let mut ambiguous = false;
    let mut desired_eff_flips: BTreeMap<FaceId, bool> = BTreeMap::new();
    let seed_eff = *current_eff_flips.get(&seed_face_id).unwrap_or(&false);
    desired_eff_flips.insert(seed_face_id, seed_eff);

    let mut queue = VecDeque::new();
    let mut closed = true;
    queue.push_back(seed_face_id);

    while let Some(curr_fid) = queue.pop_front() {
        visited.insert(curr_fid);
        let curr_flip = desired_eff_flips[&curr_fid];
        let Some(curr_face) = graph.faces.get(&curr_fid) else {
            continue;
        };
        let mut boundary_pairs: Vec<(VertexId, VertexId)> = Vec::new();
        let n_out = curr_face.outer_loop.len();
        for i in 0..n_out {
            boundary_pairs.push((curr_face.outer_loop[i], curr_face.outer_loop[(i + 1) % n_out]));
        }
        for h in &curr_face.holes {
            let nh = h.len();
            for i in 0..nh {
                boundary_pairs.push((h[i], h[(i + 1) % nh]));
            }
        }

        for (u, v) in boundary_pairs {
            let key = if u < v { (u, v) } else { (v, u) };
            let Some(&eid) = graph.edge_lookup.get(&key) else {
                ambiguous = true;
                continue;
            };
            let Some(edge) = graph.edges.get(&eid) else {
                ambiguous = true;
                continue;
            };
            // No atravesar costuras abiertas ni uniones no manifold.
            if edge.adjacent_faces.len() != 2 {
                ambiguous |= edge.adjacent_faces.len() != 1;
                closed = false;
                continue;
            }
            let nb_fid = if edge.adjacent_faces[0] == curr_fid {
                edge.adjacent_faces[1]
            } else {
                edge.adjacent_faces[0]
            };
            let (Some(fa), Some(fb)) = (graph.faces.get(&curr_fid), graph.faces.get(&nb_fid)) else {
                ambiguous = true;
                continue;
            };
            let (Some(raw_a), Some(raw_b)) = (
                find_raw_directed_edge_in_face(fa, u, v),
                find_raw_directed_edge_in_face(fb, u, v),
            ) else {
                ambiguous = true;
                continue;
            };
            let eff_dir_a = raw_a ^ curr_flip;
            let want_flip_b = raw_b ^ (!eff_dir_a);
            if let Some(&previous) = desired_eff_flips.get(&nb_fid) {
                ambiguous |= previous != want_flip_b;
                continue;
            }
            desired_eff_flips.insert(nb_fid, want_flip_b);
            queue.push_back(nb_fid);
        }
    }

    // En un cascarón cerrado la semilla también puede estar invertida.
    // El volumen firmado del componente resuelve el signo sin afectar a los demás.
    if closed {
        let anchor = graph.vertices[&graph.faces[&seed_face_id].outer_loop[0]];
        let mut volume6 = 0.0;
        for (&fid, &flip) in &desired_eff_flips {
            for tri in triangulate_face(&graph.faces[&fid], &graph.vertices) {
                let [a, b, c] = tri.map(|id| graph.vertices[&id] - anchor);
                volume6 += a.dot(b.cross(c)) * if flip { -1.0 } else { 1.0 };
            }
        }
        if !volume6.is_finite() || volume6.abs() <= crate::topology::EPSILON.powi(3) {
            ambiguous = true;
        }
        if volume6 < 0.0 {
            for flip in desired_eff_flips.values_mut() {
                *flip = !*flip;
            }
        }
    }
    if ambiguous && skip_ambiguous { return (0, None); }
    let mut adjusted = 0usize;
    for (fid, want_flip) in desired_eff_flips {
        let curr_flip = *current_eff_flips.get(&fid).unwrap_or(&false);
        if want_flip != curr_flip {
            if let Some(face) = graph.faces.get(&fid) {
                let sig = canonical_cycle_signature(&face.outer_loop);
                if !graph.flipped_cycles.remove(&sig) {
                    graph.flipped_cycles.insert(sig);
                }
                adjusted += 1;
            }
        }
    }
    (adjusted, Some(closed))
}

/// Restaura todas las aristas ocultas (`USER_HIDDEN`) del grafo a visibles
pub fn unhide_all_edges(graph: &mut TopologicalGraph) -> usize {
    let mut count = 0usize;
    for edge in graph.edges.values_mut() {
        if (edge.flags & edge_flags::USER_HIDDEN) != 0 {
            edge.flags &= !edge_flags::USER_HIDDEN;
            count += 1;
        }
    }
    count
}

/// Arco exacto en 3D pasando por 3 puntos `(p_start -> p_mid -> p_end)`, devolviendo `(puntos, circuncentro, radio)`
pub fn compute_three_point_arc_full(
    p_start: DVec3,
    p_mid: DVec3,
    p_end: DVec3,
    segments: usize,
) -> Option<(Vec<DVec3>, DVec3, f64)> {
    let a = p_mid - p_start;
    let b = p_end - p_start;
    let axb = a.cross(b);
    let axb_len_sq = axb.length_squared();
    let n_segs = segments.clamp(3, 256);

    if axb_len_sq <= 1e-12 {
        return None;
    }

    // Fórmula vectorial exacta del circuncentro en 3D
    let a2 = a.length_squared();
    let b2 = b.length_squared();
    let rel_center = (axb.cross(a) * b2 + b.cross(axb) * a2) / (2.0 * axb_len_sq);
    let center = p_start + rel_center;
    let radius = rel_center.length();
    if !radius.is_finite() || radius <= EPSILON || radius > 1e6 {
        return None;
    }

    let normal = axb.normalize();
    let u = (p_start - center) / radius;
    let v = normal.cross(u).normalize();

    let angle_of = |pt: DVec3| -> f64 {
        let d = (pt - center) / radius;
        let ang = d.dot(v).atan2(d.dot(u));
        if ang < 0.0 {
            ang + std::f64::consts::TAU
        } else {
            ang
        }
    };

    let ang_mid = angle_of(p_mid);
    let mut ang_end = angle_of(p_end);
    // Con `normal = (p_mid - p_start) x (p_end - p_start)`, `ang_mid` está en `(0, PI)` o si `ang_end < ang_mid` recorre sentido horario
    let sweep = if ang_mid <= ang_end {
        ang_end
    } else {
        ang_end -= std::f64::consts::TAU;
        ang_end
    };

    let mut pts = Vec::with_capacity(n_segs + 1);
    for i in 0..=n_segs {
        let t = (i as f64) / (n_segs as f64);
        let theta = sweep * t;
        pts.push(center + (u * theta.cos() + v * theta.sin()) * radius);
    }
    if let Some(first) = pts.first_mut() {
        *first = p_start;
    }
    if let Some(last) = pts.last_mut() {
        *last = p_end;
    }
    Some((pts, center, radius))
}

/// Arco por Centro + Punto de Inicio + Ángulo barrido (con opción `pie_close` para cerrar el sector circular)
pub fn compute_center_arc_full(
    center: DVec3,
    start_pt: DVec3,
    plane_normal: DVec3,
    sweep_angle_rad: f64,
    segments: usize,
    pie_close: bool,
) -> Option<(Vec<DVec3>, DVec3, f64)> {
    let rad_vec = start_pt - center;
    let radius = rad_vec.length();
    let n = plane_normal.normalize_or_zero();
    if radius <= EPSILON || n.length_squared() < 0.5 || sweep_angle_rad.abs() <= 1e-5 {
        return None;
    }
    let u = (rad_vec - n * rad_vec.dot(n)).normalize_or_zero();
    if u.length_squared() < 0.5 {
        return None;
    }
    let v = n.cross(u).normalize();
    let clamped_sweep = sweep_angle_rad.clamp(-std::f64::consts::TAU, std::f64::consts::TAU);
    let n_segs = segments.clamp(3, 256);

    let mut pts = Vec::with_capacity(n_segs + 3);
    for i in 0..=n_segs {
        let theta = clamped_sweep * (i as f64 / n_segs as f64);
        pts.push(center + (u * theta.cos() + v * theta.sin()) * radius);
    }
    if pie_close && clamped_sweep.abs() < std::f64::consts::TAU - 1e-4 {
        pts.push(center);
    }
    Some((pts, center, radius))
}

fn rdp_simplify_slice(pts: &[DVec3], tol_sq: f64, out: &mut Vec<DVec3>) {
    if pts.len() <= 2 {
        if let Some(&first) = pts.first() {
            if out.last().map_or(true, |p| p.distance_squared(first) > EPSILON * EPSILON) {
                out.push(first);
            }
        }
        if pts.len() == 2 {
            let second = pts[1];
            if out.last().map_or(true, |p| p.distance_squared(second) > EPSILON * EPSILON) {
                out.push(second);
            }
        }
        return;
    }
    let a = pts[0];
    let b = *pts.last().unwrap();
    let ab = b - a;
    let ab_l2 = ab.length_squared();

    let mut max_d2 = -1.0;
    let mut split_idx = 0usize;
    for (i, &p) in pts.iter().enumerate().take(pts.len() - 1).skip(1) {
        let d2 = if ab_l2 <= EPSILON * EPSILON {
            p.distance_squared(a)
        } else {
            let t = ((p - a).dot(ab) / ab_l2).clamp(0.0, 1.0);
            p.distance_squared(a + ab * t)
        };
        if d2 > max_d2 {
            max_d2 = d2;
            split_idx = i;
        }
    }

    if max_d2 > tol_sq && split_idx > 0 && split_idx + 1 < pts.len() {
        rdp_simplify_slice(&pts[..=split_idx], tol_sq, out);
        rdp_simplify_slice(&pts[split_idx..], tol_sq, out);
    } else {
        if out.last().map_or(true, |p| p.distance_squared(a) > EPSILON * EPSILON) {
            out.push(a);
        }
        if out.last().map_or(true, |p| p.distance_squared(b) > EPSILON * EPSILON) {
            out.push(b);
        }
    }
}

/// Simplifica un trazo a Mano Alzada (`Freehand`) mediante Ramer–Douglas–Peucker en 3D `f64`
pub fn simplify_freehand_polyline_3d(pts: &[DVec3], tolerance: f64) -> Vec<DVec3> {
    if pts.len() <= 2 {
        return pts.to_vec();
    }
    let tol_sq = tolerance.max(1e-4).powi(2);
    let mut out = Vec::new();
    rdp_simplify_slice(pts, tol_sq, &mut out);
    out
}

// ============================================================================
// MULTI-PUSH/PULL: POR NORMALES (CON OFFSET EVEN), INDIVIDUAL Y VECTORIAL
// ============================================================================

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MultiPushPullMode {
    Normals,
    Individual,
    Vector,
}

impl MultiPushPullMode {
    pub fn from_str_mode(s: &str) -> Result<Self, String> {
        match s.trim().to_ascii_uppercase().as_str() {
            "NORMALS" | "ALONG_NORMALS" | "NORMAL" => Ok(Self::Normals),
            "INDIVIDUAL" | "INDIVIDUAL_FACES" => Ok(Self::Individual),
            "VECTOR" | "FREE" | "AXIS" => Ok(Self::Vector),
            other => Err(format!("Modo Multi-Push/Pull desconocido: {other}")),
        }
    }
}

/// Resuelve el conjunto de caras objetivo para Multi-Push/Pull:
/// - Si ya hay caras seleccionadas y `seed_face_id` es `None` o pertenece a la selección, usa `sel.faces`.
/// - Si no, parte de `seed_face_id` expandiendo aristas `SOFT` cuando `expand_smooth == true`.
pub fn resolve_multi_push_pull_faces(
    graph: &TopologicalGraph,
    sel: &SelectionSet,
    seed_face_id: Option<FaceId>,
    expand_smooth: bool,
) -> BTreeSet<FaceId> {
    let valid_sel: BTreeSet<FaceId> = sel
        .faces
        .iter()
        .copied()
        .filter(|fid| graph.faces.contains_key(fid))
        .collect();

    if !valid_sel.is_empty() {
        if let Some(seed) = seed_face_id {
            if valid_sel.contains(&seed) {
                return valid_sel;
            }
        } else {
            return valid_sel;
        }
    }

    let Some(seed) = seed_face_id else {
        return valid_sel;
    };
    if !graph.faces.contains_key(&seed) {
        return BTreeSet::new();
    }
    if expand_smooth {
        crate::selection::collect_smooth_surface_faces(graph, seed)
    } else {
        BTreeSet::from([seed])
    }
}

fn face_directed_half_edges(face: &Face) -> BTreeMap<(VertexId, VertexId), i8> {
    let mut map = BTreeMap::new();
    let mut add_ring = |ring: &[VertexId]| {
        let n = ring.len();
        for i in 0..n {
            let a = ring[i];
            let b = ring[(i + 1) % n];
            if a < b {
                map.insert((a, b), 1);
            } else if b < a {
                map.insert((b, a), -1);
            }
        }
    };
    add_ring(&face.outer_loop);
    for h in &face.holes {
        add_ring(h);
    }
    map
}

fn face_area_3d(face: &Face, vertices: &BTreeMap<VertexId, DVec3>) -> f64 {
    triangulate_face(face, vertices)
        .into_iter()
        .map(|[a, b, c]| {
            let pa = vertices[&a];
            let pb = vertices[&b];
            let pc = vertices[&c];
            0.5 * (pb - pa).cross(pc - pa).length()
        })
        .sum::<f64>()
        .max(1e-9)
}

/// Orienta de manera consistente las normales hacia afuera (`compute_face_effective_flips`) de `target_faces`,
/// respetando `seed_normal_sign` cuando el usuario clica el reverso de una superficie abierta.
pub fn compute_oriented_face_normals(
    graph: &TopologicalGraph,
    target_faces: &BTreeSet<FaceId>,
    seed_face_id: Option<FaceId>,
    seed_normal_sign: f64,
) -> BTreeMap<FaceId, DVec3> {
    let eff_flips = crate::mesher::compute_face_effective_flips(graph);
    let base_sign = |fid: FaceId| -> f64 {
        if eff_flips.get(&fid).copied().unwrap_or(false) {
            -1.0
        } else {
            1.0
        }
    };

    let mut half_edges_by_face: BTreeMap<FaceId, BTreeMap<(VertexId, VertexId), i8>> =
        BTreeMap::new();
    let mut edge_to_faces: BTreeMap<(VertexId, VertexId), Vec<(FaceId, i8)>> = BTreeMap::new();

    for &fid in target_faces {
        if let Some(f) = graph.faces.get(&fid) {
            let b_sign = if base_sign(fid) < 0.0 { -1i8 } else { 1i8 };
            let mut he = face_directed_half_edges(f);
            for dir in he.values_mut() {
                *dir *= b_sign;
            }
            for (&ekey, &dir) in &he {
                edge_to_faces.entry(ekey).or_default().push((fid, dir));
            }
            half_edges_by_face.insert(fid, he);
        }
    }

    let mut comp_mult: BTreeMap<FaceId, f64> = BTreeMap::new();
    let mut order: Vec<FaceId> = Vec::with_capacity(target_faces.len());
    if let Some(seed) = seed_face_id {
        if target_faces.contains(&seed) {
            order.push(seed);
        }
    }
    for &fid in target_faces {
        if Some(fid) != seed_face_id {
            order.push(fid);
        }
    }

    for start_fid in order {
        if comp_mult.contains_key(&start_fid) {
            continue;
        }
        let init_mult = if Some(start_fid) == seed_face_id
            && seed_normal_sign.abs() > 0.5
            && (seed_normal_sign * base_sign(start_fid)) < 0.0
        {
            -1.0
        } else {
            1.0
        };
        comp_mult.insert(start_fid, init_mult);
        let mut queue = VecDeque::new();
        queue.push_back(start_fid);

        while let Some(curr) = queue.pop_front() {
            let curr_m = comp_mult[&curr];
            let Some(he_map) = half_edges_by_face.get(&curr) else {
                continue;
            };
            for (&ekey, &curr_dir) in he_map {
                let Some(neighbors) = edge_to_faces.get(&ekey) else {
                    continue;
                };
                if neighbors.len() != 2 {
                    continue;
                }
                for &(nb_fid, nb_dir) in neighbors {
                    if nb_fid == curr || comp_mult.contains_key(&nb_fid) {
                        continue;
                    }
                    let nb_m = if curr_dir == -nb_dir { curr_m } else { -curr_m };
                    comp_mult.insert(nb_fid, nb_m);
                    queue.push_back(nb_fid);
                }
            }
        }
    }

    let mut out = BTreeMap::new();
    for &fid in target_faces {
        if let Some(f) = graph.faces.get(&fid) {
            let s = base_sign(fid) * comp_mult.get(&fid).copied().unwrap_or(1.0);
            out.insert(fid, (f.normal * s).normalize_or_zero());
        }
    }
    out
}

/// Calcula desplazamientos unitarios por vértice para el modo `NORMALS` (con soporte de `offset_even` exacto en esquinas 2D/3D).
fn compute_vertex_normal_unit_displacements(
    graph: &TopologicalGraph,
    target_faces: &BTreeSet<FaceId>,
    oriented_normals: &BTreeMap<FaceId, DVec3>,
    offset_even: bool,
) -> BTreeMap<VertexId, DVec3> {
    let mut vert_normals: BTreeMap<VertexId, Vec<DVec3>> = BTreeMap::new();

    for &fid in target_faces {
        let Some(f) = graph.faces.get(&fid) else {
            continue;
        };
        let n = oriented_normals.get(&fid).copied().unwrap_or(f.normal);
        if n.length_squared() < 0.5 {
            continue;
        }
        for &vid in f.outer_loop.iter().chain(f.holes.iter().flatten()) {
            let list = vert_normals.entry(vid).or_default();
            if !list.iter().any(|existing| existing.dot(n) > 1.0 - 1e-5) {
                list.push(n);
            }
        }
    }

    let mut out = BTreeMap::new();
    for (vid, norms) in vert_normals {
        if norms.is_empty() {
            continue;
        }
        let sum: DVec3 = norms.iter().copied().sum();
        let avg_dir = if sum.length_squared() > 1e-12 {
            sum.normalize()
        } else {
            norms[0]
        };

        let disp = if !offset_even || norms.len() == 1 {
            avg_dir
        } else if norms.len() == 2 {
            let denom = avg_dir.dot(norms[0]).max(0.25);
            avg_dir / denom
        } else if norms.len() == 3 {
            let mat = DMat3::from_cols(norms[0], norms[1], norms[2]).transpose();
            if mat.determinant().abs() > 1e-3 {
                let exact = mat.inverse() * DVec3::ONE;
                if exact.length() <= 4.0 {
                    exact
                } else {
                    exact.normalize() * 4.0
                }
            } else {
                let mean_dot = (norms.iter().map(|n| avg_dir.dot(*n)).sum::<f64>() / 3.0).max(0.25);
                avg_dir / mean_dot
            }
        } else {
            let mean_dot = (norms.iter().map(|n| avg_dir.dot(*n)).sum::<f64>()
                / (norms.len() as f64))
                .max(0.25);
            avg_dir / mean_dot
        };
        out.insert(vid, disp);
    }
    out
}

/// Información de pre-clic/inicio para Multi-Push/Pull:
/// `(num_caras, origen_local, normal_promedio_local, pares_lineas_resaltado_local)`
pub fn inspect_multi_push_pull_target(
    graph: &TopologicalGraph,
    sel: &SelectionSet,
    mode: MultiPushPullMode,
    seed_face_id: Option<FaceId>,
    seed_normal_sign: f64,
    expand_smooth: bool,
) -> Option<(usize, [f64; 3], [f64; 3], Vec<[f32; 3]>)> {
    let eff_expand = expand_smooth && mode != MultiPushPullMode::Individual;
    let target_faces = resolve_multi_push_pull_faces(graph, sel, seed_face_id, eff_expand);
    if target_faces.is_empty() {
        return None;
    }

    let oriented = compute_oriented_face_normals(graph, &target_faces, seed_face_id, seed_normal_sign);
    let mut weighted_normal = DVec3::ZERO;
    let mut weighted_center = DVec3::ZERO;
    let mut total_area = 0.0;

    let mut edge_counts: BTreeMap<(VertexId, VertexId), usize> = BTreeMap::new();
    for &fid in &target_faces {
        let Some(f) = graph.faces.get(&fid) else {
            continue;
        };
        let area = face_area_3d(f, &graph.vertices);
        let n = oriented.get(&fid).copied().unwrap_or(f.normal);
        let centroid = f
            .outer_loop
            .iter()
            .map(|v| graph.vertices[v])
            .sum::<DVec3>()
            / (f.outer_loop.len().max(1) as f64);
        weighted_normal += n * area;
        weighted_center += centroid * area;
        total_area += area;

        for ring in std::iter::once(&f.outer_loop).chain(f.holes.iter()) {
            let m = ring.len();
            for i in 0..m {
                let a = ring[i];
                let b = ring[(i + 1) % m];
                let k = if a < b { (a, b) } else { (b, a) };
                *edge_counts.entry(k).or_insert(0) += 1;
            }
        }
    }

    let origin = if total_area > 0.0 {
        weighted_center / total_area
    } else {
        DVec3::ZERO
    };
    let avg_n = if weighted_normal.length_squared() > 1e-12 {
        weighted_normal.normalize()
    } else {
        seed_face_id
            .and_then(|fid| oriented.get(&fid).copied())
            .unwrap_or(DVec3::Z)
    };

    let mut lines = Vec::new();
    for ((va, vb), cnt) in edge_counts {
        let key = if va < vb { (va, vb) } else { (vb, va) };
        let is_soft = graph
            .edge_lookup
            .get(&key)
            .and_then(|eid| graph.edges.get(eid))
            .map_or(false, |e| (e.flags & edge_flags::SOFT) != 0);
        if mode == MultiPushPullMode::Individual || cnt == 1 || !is_soft {
            let pa = graph.vertices[&va].as_vec3();
            let pb = graph.vertices[&vb].as_vec3();
            lines.push(pa.to_array());
            lines.push(pb.to_array());
        }
    }

    Some((target_faces.len(), origin.to_array(), avg_n.to_array(), lines))
}

/// Genera los pares de líneas locales `(top_lines, side_lines, base_lines)` para la vista previa en vivo de Multi-Push/Pull.
#[allow(clippy::too_many_arguments)]
pub fn preview_multi_push_pull_lines(
    graph: &TopologicalGraph,
    sel: &SelectionSet,
    mode: MultiPushPullMode,
    seed_face_id: Option<FaceId>,
    seed_normal_sign: f64,
    signed_distance: f64,
    vector_dir_local: Option<DVec3>,
    offset_even: bool,
    expand_smooth: bool,
) -> (Vec<[f32; 3]>, Vec<[f32; 3]>, Vec<[f32; 3]>) {
    let eff_expand = expand_smooth && mode != MultiPushPullMode::Individual;
    let target_faces = resolve_multi_push_pull_faces(graph, sel, seed_face_id, eff_expand);
    if target_faces.is_empty() {
        return (Vec::new(), Vec::new(), Vec::new());
    }
    let oriented = compute_oriented_face_normals(graph, &target_faces, seed_face_id, seed_normal_sign);

    let mut top_lines = Vec::new();
    let mut side_lines = Vec::new();
    let mut base_lines = Vec::new();

    if mode == MultiPushPullMode::Individual {
        for &fid in &target_faces {
            let Some(f) = graph.faces.get(&fid) else {
                continue;
            };
            let delta = oriented.get(&fid).copied().unwrap_or(f.normal) * signed_distance;
            for ring in std::iter::once(&f.outer_loop).chain(f.holes.iter()) {
                let m = ring.len();
                for i in 0..m {
                    let pa = graph.vertices[&ring[i]];
                    let pb = graph.vertices[&ring[(i + 1) % m]];
                    let da = (pa + delta).as_vec3().to_array();
                    let db = (pb + delta).as_vec3().to_array();
                    let sa = pa.as_vec3().to_array();
                    let sb = pb.as_vec3().to_array();
                    base_lines.push(sa);
                    base_lines.push(sb);
                    top_lines.push(da);
                    top_lines.push(db);
                    side_lines.push(sa);
                    side_lines.push(da);
                }
            }
        }
        return (top_lines, side_lines, base_lines);
    }

    let displaced_map: BTreeMap<VertexId, DVec3> = if mode == MultiPushPullMode::Vector {
        let dir = vector_dir_local
            .and_then(|v| (v.length_squared() > 1e-12).then(|| v.normalize()))
            .unwrap_or_else(|| {
                let sum: DVec3 = oriented.values().copied().sum();
                if sum.length_squared() > 1e-12 {
                    sum.normalize()
                } else {
                    DVec3::Z
                }
            });
        let delta = dir * signed_distance;
        let mut m = BTreeMap::new();
        for &fid in &target_faces {
            if let Some(f) = graph.faces.get(&fid) {
                for &vid in f.outer_loop.iter().chain(f.holes.iter().flatten()) {
                    m.entry(vid).or_insert_with(|| graph.vertices[&vid] + delta);
                }
            }
        }
        m
    } else {
        let unit_map =
            compute_vertex_normal_unit_displacements(graph, &target_faces, &oriented, offset_even);
        unit_map
            .into_iter()
            .map(|(vid, u)| (vid, graph.vertices[&vid] + u * signed_distance))
            .collect()
    };

    let mut edge_counts: BTreeMap<(VertexId, VertexId), usize> = BTreeMap::new();
    for &fid in &target_faces {
        if let Some(f) = graph.faces.get(&fid) {
            for ring in std::iter::once(&f.outer_loop).chain(f.holes.iter()) {
                let m = ring.len();
                for i in 0..m {
                    let a = ring[i];
                    let b = ring[(i + 1) % m];
                    let k = if a < b { (a, b) } else { (b, a) };
                    *edge_counts.entry(k).or_insert(0) += 1;
                }
            }
        }
    }

    let mut side_verts_emitted = BTreeSet::new();
    for ((va, vb), cnt) in edge_counts {
        let key = if va < vb { (va, vb) } else { (vb, va) };
        let edge_opt = graph.edge_lookup.get(&key).and_then(|eid| graph.edges.get(eid));
        let is_soft = edge_opt.map_or(false, |e| (e.flags & edge_flags::SOFT) != 0);

        if cnt == 1 || !is_soft {
            let da = displaced_map[&va].as_vec3().to_array();
            let db = displaced_map[&vb].as_vec3().to_array();
            top_lines.push(da);
            top_lines.push(db);
        }
        if cnt == 1 {
            let sa = graph.vertices[&va].as_vec3().to_array();
            let sb = graph.vertices[&vb].as_vec3().to_array();
            base_lines.push(sa);
            base_lines.push(sb);

            for &vid in &[va, vb] {
                if side_verts_emitted.insert(vid) {
                    side_lines.push(graph.vertices[&vid].as_vec3().to_array());
                    side_lines.push(displaced_map[&vid].as_vec3().to_array());
                }
            }
        }
    }

    (top_lines, side_lines, base_lines)
}

// El detector planar también cierra los anillos interiores recién extruidos.
// Respetar las caras existentes en el destino y las tapas seleccionadas conjuntamente.
fn preserve_extruded_holes(graph: &mut TopologicalGraph, holes: &[Vec<DVec3>], caps: &[Vec<DVec3>]) {
    if holes.is_empty() {
        return;
    }
    let protected: BTreeSet<_> = caps.iter()
        .filter_map(|pts| graph.find_vertices_along_loop(pts))
        .map(|ring| canonical_cycle_signature(&ring))
        .chain(graph.faces.values().map(|f| canonical_cycle_signature(&f.outer_loop)))
        .collect();
    for pts in holes {
        if let Some(ring) = graph.find_vertices_along_loop(pts) {
            let sig = canonical_cycle_signature(&ring);
            if !protected.contains(&sig) {
                graph.void_cycles.insert(sig);
            }
        }
    }
}

/// Ejecuta Multi-Push/Pull (`NORMALS`, `INDIVIDUAL` o `VECTOR`) en `f64`, manteniendo el grafo topológico limpio,
/// preservando banderas `SOFT` en superficies curvas, plegando quads alabados (Auto-Fold) y evitando diafragmas internos.
#[allow(clippy::too_many_arguments)]
pub fn apply_multi_push_pull(
    graph: &mut TopologicalGraph,
    sel: &mut SelectionSet,
    mode: MultiPushPullMode,
    seed_face_id: Option<FaceId>,
    seed_normal_sign: f64,
    signed_distance: f64,
    vector_dir_local: Option<DVec3>,
    offset_even: bool,
    keep_original: bool,
    expand_smooth: bool,
) -> Result<usize, String> {
    if signed_distance.abs() <= EPSILON {
        return Ok(0);
    }

    let eff_expand = expand_smooth && mode != MultiPushPullMode::Individual;
    let target_faces = resolve_multi_push_pull_faces(graph, sel, seed_face_id, eff_expand);
    if target_faces.is_empty() {
        return Err("No hay caras válidas seleccionadas para Push/Pull".to_string());
    }

    let oriented = compute_oriented_face_normals(graph, &target_faces, seed_face_id, seed_normal_sign);
    let face_snapshots: Vec<Face> = target_faces
        .iter()
        .filter_map(|fid| graph.faces.get(fid).cloned())
        .collect();
    let count_extruded = face_snapshots.len();

    let unselected_patches: Vec<PlanarPatch3D> = graph
        .faces
        .values()
        .filter(|f| !target_faces.contains(&f.id))
        .map(|f| PlanarPatch3D::from_face(f, &graph.vertices, DVec3::ZERO))
        .collect();

    let old_selected_patches: Vec<PlanarPatch3D> = face_snapshots
        .iter()
        .map(|f| PlanarPatch3D::from_face(f, &graph.vertices, DVec3::ZERO))
        .collect();

    let has_holes = face_snapshots.iter().any(|f| !f.holes.is_empty());
    let mut dst_holes = Vec::new();
    let mut dst_caps = Vec::new();
    if mode == MultiPushPullMode::Individual {
        let mut wanted_patches: Vec<PlanarPatch3D> = unselected_patches.clone();
        if keep_original {
            wanted_patches.extend(old_selected_patches.iter().cloned());
        }
        let mut new_segments: Vec<(DVec3, DVec3, bool)> = Vec::new();
        let mut soft_segments: Vec<(DVec3, DVec3)> = Vec::new();
        let mut any_attached_to_unselected = false;

        for f in &face_snapshots {
            let n = oriented.get(&f.id).copied().unwrap_or(f.normal);
            let delta = n * signed_distance;
            if has_holes {
                let project = |ring: &Vec<VertexId>| {
                    ring.iter().map(|v| graph.vertices[v] + delta).collect::<Vec<_>>()
                };
                dst_caps.push(project(&f.outer_loop));
                dst_holes.extend(f.holes.iter().map(project));
            }
            wanted_patches.push(PlanarPatch3D::from_face(f, &graph.vertices, delta));

            for ring in std::iter::once(&f.outer_loop).chain(f.holes.iter()) {
                let m = ring.len();
                let mut edge_smooth = vec![false; m];
                for i in 0..m {
                    let va = ring[i];
                    let vb = ring[(i + 1) % m];
                    let k = if va < vb { (va, vb) } else { (vb, va) };
                    if let Some(&eid) = graph.edge_lookup.get(&k) {
                        if let Some(e) = graph.edges.get(&eid) {
                            edge_smooth[i] = e.is_smooth_curve;
                            if e.adjacent_faces.iter().any(|af| !target_faces.contains(af)) {
                                any_attached_to_unselected = true;
                            }
                        }
                    }
                }
                for i in 0..m {
                    let next_i = (i + 1) % m;
                    let prev_i = (i + m - 1) % m;
                    let pa = graph.vertices[&ring[i]];
                    let pb = graph.vertices[&ring[next_i]];
                    let da = pa + delta;
                    let db = pb + delta;
                    if let Some(qp) = PlanarPatch3D::from_quad(pa, pb, db, da) {
                        wanted_patches.push(qp);
                    }
                    new_segments.push((pa, da, true));
                    new_segments.push((da, db, true));
                    if edge_smooth[prev_i] && edge_smooth[i] {
                        soft_segments.push((pa, da));
                    }
                }
            }
        }

        for (a, b, ud) in new_segments {
            graph.add_sticky_segment_full(a, b, ud, false, false);
        }
        preserve_extruded_holes(graph, &dst_holes, &dst_caps);
        rebuild_faces(graph);

        if !keep_original && any_attached_to_unselected {
            let mut added_void = false;
            for f in graph.faces.values() {
                let tris = triangulate_face(f, &graph.vertices);
                let sample = if let Some(&[va, vb, vc]) = tris.first() {
                    (graph.vertices[&va] + graph.vertices[&vb] + graph.vertices[&vc]) / 3.0
                } else {
                    continue;
                };
                let on_old_sel = old_selected_patches
                    .iter()
                    .any(|p| p.contains_3d_point(sample, f.normal));
                let on_wanted = wanted_patches
                    .iter()
                    .any(|p| p.contains_3d_point(sample, f.normal));
                if on_old_sel && !on_wanted {
                    graph.void_cycles.insert(canonical_cycle_signature(&f.outer_loop));
                    added_void = true;
                }
            }
            if added_void {
                rebuild_faces(graph);
            }
        }

        if !soft_segments.is_empty() {
            for edge in graph.edges.values_mut() {
                let ea = graph.vertices[&edge.v1];
                let eb = graph.vertices[&edge.v2];
                if soft_segments.iter().any(|&(sa, sb)| {
                    TopologicalGraph::is_point_on_segment_3d(ea, sa, sb, EPSILON * 5.0)
                        && TopologicalGraph::is_point_on_segment_3d(eb, sa, sb, EPSILON * 5.0)
                }) {
                    edge.flags |= edge_flags::SOFT;
                    edge.user_drawn = false;
                }
            }
        }

        sel.clear();
        return Ok(count_extruded);
    }

    // Modos `NORMALS` y `VECTOR`: extrusión conjunta de la región seleccionada
    let displaced_map: BTreeMap<VertexId, DVec3> = if mode == MultiPushPullMode::Vector {
        let dir = vector_dir_local
            .and_then(|v| (v.length_squared() > 1e-12).then(|| v.normalize()))
            .ok_or_else(|| "Dirección vectorial inválida para Push/Pull Vectorial".to_string())?;
        let delta = dir * signed_distance;
        let mut m = BTreeMap::new();
        for f in &face_snapshots {
            for &vid in f.outer_loop.iter().chain(f.holes.iter().flatten()) {
                m.entry(vid).or_insert_with(|| graph.vertices[&vid] + delta);
            }
        }
        m
    } else {
        let unit_map =
            compute_vertex_normal_unit_displacements(graph, &target_faces, &oriented, offset_even);
        unit_map
            .into_iter()
            .map(|(vid, u)| (vid, graph.vertices[&vid] + u * signed_distance))
            .collect()
    };

    // Clasificar aristas de `target_faces` en interiores (`sel_cnt >= 2`) y perimetrales (`sel_cnt == 1`)
    let mut edge_sel_cnt: BTreeMap<(VertexId, VertexId), usize> = BTreeMap::new();
    for f in &face_snapshots {
        for ring in std::iter::once(&f.outer_loop).chain(f.holes.iter()) {
            let m = ring.len();
            for i in 0..m {
                let a = ring[i];
                let b = ring[(i + 1) % m];
                let k = if a < b { (a, b) } else { (b, a) };
                *edge_sel_cnt.entry(k).or_insert(0) += 1;
            }
        }
    }

    let mut has_unselected_neighbor = false;
    let mut soft_vert_touch: BTreeSet<VertexId> = BTreeSet::new();
    let mut smooth_boundary_deg: BTreeMap<VertexId, usize> = BTreeMap::new();
    let mut interior_eids_to_remove: Vec<EdgeId> = Vec::new();
    let mut boundary_hinge_eids: Vec<EdgeId> = Vec::new();
    let mut boundary_hinge_pairs: Vec<(DVec3, DVec3)> = Vec::new();

    for (&(va, vb), &scnt) in &edge_sel_cnt {
        if let Some(&eid) = graph.edge_lookup.get(&(va, vb)) {
            if let Some(e) = graph.edges.get(&eid) {
                let unsel_cnt = e
                    .adjacent_faces
                    .iter()
                    .filter(|af| !target_faces.contains(af))
                    .count();
                if unsel_cnt > 0 {
                    has_unselected_neighbor = true;
                }
                if (e.flags & edge_flags::SOFT) != 0 {
                    soft_vert_touch.insert(va);
                    soft_vert_touch.insert(vb);
                }
                if scnt == 1 {
                    if e.is_smooth_curve {
                        *smooth_boundary_deg.entry(va).or_insert(0) += 1;
                        *smooth_boundary_deg.entry(vb).or_insert(0) += 1;
                    }
                    if unsel_cnt > 0 {
                        boundary_hinge_eids.push(eid);
                        boundary_hinge_pairs.push((graph.vertices[&va], graph.vertices[&vb]));
                    }
                } else if scnt >= 2 && unsel_cnt == 0 {
                    interior_eids_to_remove.push(eid);
                }
            }
        }
    }

    let open_into_parent_volume = !keep_original && has_unselected_neighbor;

    // Recopilar toda la geometría nueva antes de mutar el grafo
    let mut new_segments: Vec<(DVec3, DVec3, bool)> = Vec::new();
    let mut soft_segments: Vec<(DVec3, DVec3)> = Vec::new();
    let mut smooth_curve_dst: Vec<(DVec3, DVec3, Option<DVec3>, Option<u64>)> = Vec::new();
    let mut dst_curve_id_map: BTreeMap<u64, u64> = BTreeMap::new();
    let mut wanted_patches: Vec<PlanarPatch3D> = unselected_patches;
    if !open_into_parent_volume {
        wanted_patches.extend(old_selected_patches.iter().cloned());
    }

    // 1. Aristas desplazadas de todas las caras seleccionadas (perímetro + costuras internas)
    for (&(va, vb), &scnt) in &edge_sel_cnt {
        let da = displaced_map[&va];
        let db = displaced_map[&vb];
        let e_opt = graph.edge_lookup.get(&(va, vb)).and_then(|eid| graph.edges.get(eid));
        let was_soft = e_opt.map_or(false, |e| (e.flags & edge_flags::SOFT) != 0);
        let was_smooth_curve = e_opt.map_or(false, |e| e.is_smooth_curve);
        let old_cc = e_opt.and_then(|e| e.curve_center);
        let old_cid = e_opt.and_then(|e| e.curve_id);

        let ud = !was_soft && scnt == 1 && !open_into_parent_volume;
        new_segments.push((da, db, ud));
        if was_soft {
            soft_segments.push((da, db));
        }
        if was_smooth_curve || old_cc.is_some() || old_cid.is_some() {
            let delta_mid = ((da - graph.vertices[&va]) + (db - graph.vertices[&vb])) * 0.5;
            let mapped_cid = old_cid.map(|oc| {
                *dst_curve_id_map
                    .entry(oc)
                    .or_insert_with(|| graph.allocate_curve_id())
            });
            smooth_curve_dst.push((da, db, old_cc.map(|c| c + delta_mid), mapped_cid));
        }
    }

    // 2. Verificar coplanaridad de cada cara desplazada (plegado Auto-Fold si algún vértice con >=4 planos alabea la tapa)
    for f in &face_snapshots {
        let dst_outer: Vec<DVec3> = f.outer_loop.iter().map(|v| displaced_map[v]).collect();
        if has_holes {
            dst_caps.push(dst_outer.clone());
            dst_holes.extend(f.holes.iter().map(|ring| {
                ring.iter().map(|v| displaced_map[v]).collect::<Vec<_>>()
            }));
        }
        if dst_outer.len() >= 3 {
            let p0 = dst_outer[0];
            let mut n_est = DVec3::ZERO;
            for i in 1..(dst_outer.len() - 1) {
                n_est += (dst_outer[i] - p0).cross(dst_outer[i + 1] - p0);
            }
            let n_unit = n_est.normalize_or_zero();
            let max_warp = if n_unit.length_squared() > 0.5 {
                dst_outer
                    .iter()
                    .map(|p| n_unit.dot(*p - p0).abs())
                    .fold(0.0_f64, f64::max)
            } else {
                0.0
            };

            if max_warp <= 1e-4 && n_unit.length_squared() > 0.5 {
                // Tapa desplazada perfectamente plana: registrarla como parche deseado
                let mut f_dst_verts = graph.vertices.clone();
                for (&vid, &dpos) in &displaced_map {
                    f_dst_verts.insert(vid, dpos);
                }
                let mut f_copy = f.clone();
                f_copy.normal = n_unit;
                f_copy.plane_d = n_unit.dot(p0);
                let ref_ax = if n_unit.z.abs() < 0.9 { DVec3::Z } else { DVec3::X };
                f_copy.basis_u = ref_ax.cross(n_unit).normalize();
                f_copy.basis_v = n_unit.cross(f_copy.basis_u).normalize();
                wanted_patches.push(PlanarPatch3D::from_face(&f_copy, &f_dst_verts, DVec3::ZERO));
            } else {
                // Tapa alabeada: triangular y añadir diagonales `SOFT` para no perder ninguna cara
                for [ta, tb, tc] in triangulate_face(f, &graph.vertices) {
                    let pa = displaced_map[&ta];
                    let pb = displaced_map[&tb];
                    let pc = displaced_map[&tc];
                    for &(u, w) in &[(ta, tb), (tb, tc), (tc, ta)] {
                        let kuw = if u < w { (u, w) } else { (w, u) };
                        if !edge_sel_cnt.contains_key(&kuw) {
                            let du = displaced_map[&u];
                            let dw = displaced_map[&w];
                            new_segments.push((du, dw, false));
                            soft_segments.push((du, dw));
                        }
                    }
                    if let Some(tp) = PlanarPatch3D::from_quad(pa, pb, pc, pa) {
                        wanted_patches.push(tp);
                    }
                }
            }
        }
    }

    // 3. Paredes laterales a lo largo del perímetro `scnt == 1` (con diagonal Auto-Fold si el quad lateral es alabeado)
    let mut emitted_generatrix: BTreeSet<VertexId> = BTreeSet::new();
    let mut generatrix_pairs: Vec<(DVec3, DVec3)> = Vec::new();
    for (&(va, vb), &scnt) in &edge_sel_cnt {
        if scnt != 1 {
            continue;
        }
        let pa = graph.vertices[&va];
        let pb = graph.vertices[&vb];
        let da = displaced_map[&va];
        let db = displaced_map[&vb];

        for &vid in &[va, vb] {
            if emitted_generatrix.insert(vid) {
                let ps = graph.vertices[&vid];
                let pd = displaced_map[&vid];
                let gen_soft = soft_vert_touch.contains(&vid)
                    || smooth_boundary_deg.get(&vid).copied().unwrap_or(0) >= 2;
                new_segments.push((ps, pd, false));
                if gen_soft {
                    soft_segments.push((ps, pd));
                } else {
                    generatrix_pairs.push((ps, pd));
                }
            }
        }

        let n_quad = (pb - pa).cross(da - pa);
        let warp = if n_quad.length_squared() > (EPSILON * 10.0).powi(2) {
            n_quad.normalize().dot(db - pa).abs()
        } else {
            0.0
        };
        if warp > 1e-4 {
            new_segments.push((pa, db, false));
            soft_segments.push((pa, db));
        } else if let Some(qp) = PlanarPatch3D::from_quad(pa, pb, db, da) {
            wanted_patches.push(qp);
        }
    }

    // 4. Si abrimos hacia el volumen padre (`!keep_original`), eliminar costuras internas viejas y relajar bisagras
    if open_into_parent_volume {
        for eid in interior_eids_to_remove {
            graph.remove_edge(eid);
        }
        for &heid in &boundary_hinge_eids {
            if let Some(e) = graph.edges.get_mut(&heid) {
                e.user_drawn = false;
            }
        }
        rebuild_faces(graph);
    }

    // 5. Insertar las nuevas aristas desplazadas y laterales
    for (a, b, ud) in new_segments {
        graph.add_sticky_segment_full(a, b, ud, false, false);
    }
    preserve_extruded_holes(graph, &dst_holes, &dst_caps);
    rebuild_faces(graph);

    // 6. Limpiar posibles diafragmas internos residuales y fusionar paredes coplanares con el sólido padre
    if open_into_parent_volume {
        let mut added_void = false;
        for f in graph.faces.values() {
            let tris = triangulate_face(f, &graph.vertices);
            let sample = if let Some(&[va, vb, vc]) = tris.first() {
                (graph.vertices[&va] + graph.vertices[&vb] + graph.vertices[&vc]) / 3.0
            } else {
                continue;
            };
            let on_old_sel = old_selected_patches
                .iter()
                .any(|p| p.contains_3d_point(sample, f.normal));
            let on_wanted = wanted_patches
                .iter()
                .any(|p| p.contains_3d_point(sample, f.normal));
            if on_old_sel && !on_wanted {
                graph.void_cycles.insert(canonical_cycle_signature(&f.outer_loop));
                added_void = true;
            }
        }
        if added_void {
            rebuild_faces(graph);
        }

        // Disolver bisagras y generatrices coplanares entre paredes no seleccionadas y nuevas paredes laterales
        let candidate_eids: Vec<EdgeId> = graph
            .edges
            .iter()
            .filter_map(|(&eid, e)| {
                if e.user_drawn || e.adjacent_faces.len() != 2 {
                    return None;
                }
                let ea = graph.vertices[&e.v1];
                let eb = graph.vertices[&e.v2];
                let is_seam = boundary_hinge_pairs
                    .iter()
                    .chain(generatrix_pairs.iter())
                    .any(|&(ha, hb)| {
                        TopologicalGraph::is_point_on_segment_3d(ea, ha, hb, EPSILON * 5.0)
                            && TopologicalGraph::is_point_on_segment_3d(eb, ha, hb, EPSILON * 5.0)
                    });
                if !is_seam {
                    return None;
                }
                let n0 = graph.faces.get(&e.adjacent_faces[0])?.normal;
                let n1 = graph.faces.get(&e.adjacent_faces[1])?.normal;
                (n0.dot(n1).abs() > 1.0 - 1e-5).then_some(eid)
            })
            .collect();

        if !candidate_eids.is_empty() {
            for eid in candidate_eids {
                graph.remove_edge(eid);
            }
            // Podar cualquier espiga muerta no dibujada por usuario que haya quedado con grado 1 tras disolver costuras
            loop {
                let mut deg: BTreeMap<VertexId, usize> = BTreeMap::new();
                for e in graph.edges.values() {
                    *deg.entry(e.v1).or_insert(0) += 1;
                    *deg.entry(e.v2).or_insert(0) += 1;
                }
                let dead: Vec<EdgeId> = graph
                    .edges
                    .iter()
                    .filter_map(|(&eid, e)| {
                        if e.user_drawn {
                            return None;
                        }
                        let d1 = deg.get(&e.v1).copied().unwrap_or(0);
                        let d2 = deg.get(&e.v2).copied().unwrap_or(0);
                        (d1 <= 1 || d2 <= 1).then_some(eid)
                    })
                    .collect();
                if dead.is_empty() {
                    break;
                }
                for eid in dead {
                    graph.remove_edge(eid);
                }
            }
            graph.heal_collinear_degree2_vertices();
            graph.prune_orphan_vertices();
            graph
                .void_cycles
                .retain(|sig| sig.iter().all(|vid| graph.vertices.contains_key(vid)));
            rebuild_faces(graph);
        }
    }

    // 7. Restaurar banderas `SOFT` y metadatos de curvas en la superficie extruida
    if !soft_segments.is_empty() || !smooth_curve_dst.is_empty() {
        for edge in graph.edges.values_mut() {
            let ea = graph.vertices[&edge.v1];
            let eb = graph.vertices[&edge.v2];
            if !edge.user_drawn
                && soft_segments.iter().any(|&(sa, sb)| {
                    TopologicalGraph::is_point_on_segment_3d(ea, sa, sb, EPSILON * 5.0)
                        && TopologicalGraph::is_point_on_segment_3d(eb, sa, sb, EPSILON * 5.0)
                })
            {
                edge.flags |= edge_flags::SOFT;
            }
            for &(ca, cb, cc, cid) in &smooth_curve_dst {
                if TopologicalGraph::is_point_on_segment_3d(ea, ca, cb, EPSILON * 5.0)
                    && TopologicalGraph::is_point_on_segment_3d(eb, ca, cb, EPSILON * 5.0)
                {
                    edge.is_smooth_curve = true;
                    if cc.is_some() {
                        edge.curve_center = cc;
                    }
                    if cid.is_some() {
                        edge.curve_id = cid;
                    }
                }
            }
        }
    }

    sel.clear();
    Ok(count_extruded)
}

/// Pinta caras con `Paint Bucket` estilo SketchUp:
/// - `"FACET_ONLY"`: solo la cara `seed_fid` (modo Rayos-X `Alt+Z`).
/// - `"SINGLE_OR_SURFACE"`: la cara o toda su superficie curva suavizada (`SOFT`).
/// - `"CONNECTED_SAME_MAT"` (`Ctrl`): inundación BFS por todas las caras conectadas que comparten el material actual de `seed_fid`.
/// - `"REPLACE_ALL_SAME_MAT"` (`Shift`): reemplaza en todo el contexto las caras que tengan el material actual de `seed_fid`.
pub fn paint_faces_in_graph(
    graph: &mut TopologicalGraph,
    seed_fid: FaceId,
    mat_idx: u16,
    mode: &str,
) -> Result<usize, String> {
    if !graph.faces.contains_key(&seed_fid) {
        return Err(format!("Cara {seed_fid} no encontrada para pintar"));
    }
    let old_mat = graph.get_face_material(seed_fid);
    let upper = mode.trim().to_ascii_uppercase();

    let targets: BTreeSet<FaceId> = match upper.as_str() {
        "FACET_ONLY" | "SINGLE" => BTreeSet::from([seed_fid]),
        "SINGLE_OR_SURFACE" | "SURFACE" => {
            crate::selection::collect_smooth_surface_faces(graph, seed_fid)
        }
        "CONNECTED_SAME_MAT" | "CONNECTED" => {
            let mut visited = BTreeSet::new();
            let mut q = VecDeque::new();
            visited.insert(seed_fid);
            q.push_back(seed_fid);
            while let Some(curr) = q.pop_front() {
                let Some(f) = graph.faces.get(&curr) else {
                    continue;
                };
                for ring in std::iter::once(&f.outer_loop).chain(f.holes.iter()) {
                    let m = ring.len();
                    for i in 0..m {
                        let a = ring[i];
                        let b = ring[(i + 1) % m];
                        let k = if a < b { (a, b) } else { (b, a) };
                        if let Some(&eid) = graph.edge_lookup.get(&k) {
                            if let Some(e) = graph.edges.get(&eid) {
                                for &nb in &e.adjacent_faces {
                                    if !visited.contains(&nb)
                                        && graph.get_face_material(nb) == old_mat
                                    {
                                        visited.insert(nb);
                                        q.push_back(nb);
                                    }
                                }
                            }
                        }
                    }
                }
            }
            visited
        }
        "REPLACE_ALL_SAME_MAT" | "REPLACE_ALL" => graph
            .faces
            .keys()
            .copied()
            .filter(|&fid| graph.get_face_material(fid) == old_mat)
            .collect(),
        other => return Err(format!("Modo de Paint Bucket desconocido: {other}")),
    };

    let mut count = 0usize;
    for fid in targets {
        if graph.set_face_material(fid, mat_idx) {
            count += 1;
        }
    }
    Ok(count)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn adjustable_arc_preserves_side_and_sweep() {
        for side in [DVec3::Y, -DVec3::Y, DVec3::Z] {
            for major in [false, true] {
                let old = if major { side } else { -side };
                let (pts, c) = arc_with_radius(-DVec3::X, DVec3::X, side, old, 2., 16).unwrap();
                assert_eq!(pts.len(), 17);
                assert_eq!(pts[0], -DVec3::X);
                assert_eq!(pts[16], DVec3::X);
                assert!(pts.iter().all(|p| (p.distance(c) - 2.).abs() < 1e-10));
                assert!(pts[8].dot(side) > 0.);
                assert_eq!(pts[8].dot(side) > 2., major);
            }
        }
    }

    #[test]
    fn adjustable_arc_radius_limits() {
        let build = |r| arc_with_radius(-DVec3::X, DVec3::X, DVec3::Y, DVec3::ZERO, r, 12);
        assert!(build(0.999).is_none() && build(f64::NAN).is_none());
        assert!(build(1.).unwrap().1.length() < 1e-12);
        assert!(build(1.0001).unwrap().1.y < -0.01);
    }

    fn add_rect_xy(g: &mut TopologicalGraph, x0: f64, y0: f64, x1: f64, y1: f64, z: f64) {
        add_sticky_polyline(
            g,
            &[
                DVec3::new(x0, y0, z),
                DVec3::new(x1, y0, z),
                DVec3::new(x1, y1, z),
                DVec3::new(x0, y1, z),
            ],
            true,
            true,
        );
    }

    #[test]
    fn test_push_pull_extrudes_floor_into_6_face_box_and_slides_roof() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0.0, 0.0, 4.0, 3.0, 0.0);
        let floor_id = *g.faces.keys().next().unwrap();

        push_pull_face(&mut g, floor_id, 3.0).expect("extrude box");
        assert_eq!(g.vertices.len(), 8);
        assert_eq!(g.edges.len(), 12);
        assert_eq!(g.faces.len(), 6);

        let roof_id = g
            .faces
            .values()
            .find(|f| f.normal.z.abs() > 0.99 && (f.plane_d - 3.0).abs() < 1e-4)
            .unwrap()
            .id;
        push_pull_face(&mut g, roof_id, 2.0).expect("extend roof cleanly");
        assert_eq!(g.vertices.len(), 8);
        assert_eq!(g.edges.len(), 12);
        assert_eq!(g.faces.len(), 6);
        assert!(g.vertices.values().any(|v| (v.z - 5.0).abs() < 1e-6));
    }

    #[test]
    fn test_push_pull_step_down_and_full_half_box_deletion_leave_zero_garbage() {
        let mut g = TopologicalGraph::new();
        // Cubo 4x4x3
        add_rect_xy(&mut g, 0.0, 0.0, 4.0, 4.0, 0.0);
        let floor_id = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, floor_id, 3.0).unwrap();

        // Dividir el techo Z = 3 en dos mitades con una línea trazada por el usuario: (2,0,3)->(2,4,3)
        g.add_sticky_segment(DVec3::new(2.0, 0.0, 3.0), DVec3::new(2.0, 4.0, 3.0));
        assert_eq!(g.faces.len(), 7); // 4 muros + piso + 2 medios techos

        // Empujar la mitad derecha [2..4]x[0..4] hacia ABAJO -1.5 m (terraza escalonada a Z = 1.5!)
        let right_roof = g
            .faces
            .values()
            .find(|f| {
                f.normal.z.abs() > 0.99
                    && (f.plane_d - 3.0).abs() < 1e-4
                    && f.outer_loop.iter().all(|v| g.vertices[v].x >= 2.0 - 1e-5)
            })
            .unwrap()
            .clone();
        let down_dist = if right_roof.normal.z > 0.0 { -1.5 } else { 1.5 };
        push_pull_face(&mut g, right_roof.id, down_dist).expect("step down");

        // Edificio escalonado en L:
        // Ningún vértice de X > 2.01 puede haber quedado colgado arriba en Z = 3.0!
        assert!(
            !g.vertices
                .values()
                .any(|v| v.x > 2.01 && (v.z - 3.0).abs() < 1e-4),
            "Quedaron vértices fantasma colgados en Z=3!"
        );
        // Caras de un bloque escalonado limpio: piso(1) + izq(1) + der_baja(1) + frente_L(1) + fondo_L(1)
        // + techo_alto(1) + contrahuella_X2(1) + terraza_Z1.5(1) = 8 caras exactas!
        assert_eq!(g.faces.len(), 8);
        assert_eq!(g.vertices.len(), 12);
        assert_eq!(g.edges.len(), 18);

        // Ahora empujar esa misma terraza Z = 1.5 otros -1.5 m hasta el suelo Z = 0 (borrar toda la mitad derecha!)
        let terrace = g
            .faces
            .values()
            .find(|f| f.normal.z.abs() > 0.99 && (f.plane_d - 1.5).abs() < 1e-4)
            .unwrap()
            .clone();
        let to_ground = if terrace.normal.z > 0.0 { -1.5 } else { 1.5 };
        push_pull_face(&mut g, terrace.id, to_ground).expect("cut right half completely");

        // Debe quedar ÚNICAMENTE el prisma izquierdo [0, 2] x [0, 4] x [0, 3]: 8 vértices, 12 aristas, 6 caras!
        assert_eq!(g.vertices.len(), 8);
        assert_eq!(g.edges.len(), 12);
        assert_eq!(g.faces.len(), 6);
    }

    #[test]
    fn test_push_pull_punches_clean_window_and_floor_door_through_wall() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0.0, 0.0, 6.0, 0.20, 0.0);
        let base_id = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, base_id, 3.0).unwrap();

        // 1. Ventana flotante [3.5, 5.0] x [1.0, 2.2] en Y = 0
        add_sticky_polyline(
            &mut g,
            &[
                DVec3::new(3.5, 0.0, 1.0),
                DVec3::new(5.0, 0.0, 1.0),
                DVec3::new(5.0, 0.0, 2.2),
                DVec3::new(3.5, 0.0, 2.2),
            ],
            true,
            true,
        );
        let win_face = g
            .faces
            .values()
            .find(|f| {
                f.normal.y.abs() > 0.99
                    && f.plane_d.abs() < 1e-4
                    && f.holes.is_empty()
                    && f.outer_loop.iter().all(|v| g.vertices[v].z >= 0.99)
            })
            .cloned()
            .unwrap();
        let d_win = if win_face.normal.y > 0.0 { 0.20 } else { -0.20 };
        push_pull_face(&mut g, win_face.id, d_win).unwrap();

        // 2. Puerta a ras de piso [1.0, 2.0] x [0.0, 2.1] en Y = 0
        add_sticky_polyline(
            &mut g,
            &[
                DVec3::new(1.0, 0.0, 0.0),
                DVec3::new(2.0, 0.0, 0.0),
                DVec3::new(2.0, 0.0, 2.1),
                DVec3::new(1.0, 0.0, 2.1),
            ],
            true,
            true,
        );
        let door_face = g
            .faces
            .values()
            .find(|f| {
                f.normal.y.abs() > 0.99
                    && f.plane_d.abs() < 1e-4
                    && f.holes.is_empty()
                    && f.outer_loop.iter().all(|v| g.vertices[v].x >= 0.99 && g.vertices[v].x <= 2.01)
            })
            .cloned()
            .unwrap();
        let d_door = if door_face.normal.y > 0.0 { 0.20 } else { -0.20 };
        push_pull_face(&mut g, door_face.id, d_door).unwrap();

        // Ni el rayo por la ventana (4.2, Y, 1.5) ni el rayo por la puerta (1.5, Y, 1.0) deben chocar con ninguna cara!
        let ray_win = pick_face_by_ray(
            &g,
            DVec3::new(4.2, -2.0, 1.5),
            DVec3::Y,
            DMat4::IDENTITY,
        );
        let ray_door = pick_face_by_ray(
            &g,
            DVec3::new(1.5, -2.0, 1.0),
            DVec3::Y,
            DMat4::IDENTITY,
        );
        assert!(ray_win.is_none(), "El vano de la ventana debe estar 100% abierto");
        assert!(ray_door.is_none(), "El vano de la puerta debe estar 100% abierto");
    }

    #[test]
    fn test_offset_and_semicircle_arc() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0.0, 0.0, 6.0, 4.0, 0.0);
        let fid = *g.faces.keys().next().unwrap();

        let offset_pts = compute_face_offset_loop(&g, fid, -0.20).expect("offset loop");
        add_sticky_polyline(&mut g, &offset_pts, true, true);
        assert_eq!(g.faces.len(), 2);

        let (arc_pts, is_semi, radius) = compute_two_point_arc(
            DVec3::new(0.0, 0.0, 0.0),
            DVec3::new(2.0, 0.0, 0.0),
            DVec3::new(1.0, 0.99, 0.0),
            DVec3::Z,
            12,
        )
        .expect("arc");
        assert!(is_semi);
        assert!((radius - 1.0).abs() < 1e-9);
        assert_eq!(arc_pts.len(), 13);
    }

    #[test]
    fn selection_insets_share_direction_and_reject_partial_collapse() {
        let mut g = TopologicalGraph::new();
        for (x, side) in [(0., 2.), (2., 2.), (6., 1.)] {
            let p = DVec3::X * x;
            add_sticky_polyline(&mut g, &[p, p + DVec3::X * side,
                p + (DVec3::X + DVec3::Y) * side, p + DVec3::Y * side], true, true);
        }
        assert_eq!(g.faces.len(), 3);
        let mut sel = SelectionSet::default();
        sel.faces.extend(g.faces.keys().copied());
        let run = |x, dist| compute_selection_offset_polylines(&g, &sel, DVec3::new(x, 0.5, 0.), dist);
        for (x, dist, delta) in [(1.8, None, -0.4), (2.2, None, -0.4),
                (6.5, Some(0.1), -0.2), (-0.2, None, 0.4), (0.2, Some(-0.1), 0.2)] {
            let (loops, _) = run(x, dist).unwrap();
            assert_eq!(loops.len(), 3);
            for (pts, closed) in loops {
                assert!(closed);
                let side = if pts[0].x > 5.0 { 1.0 } else { 2.0 };
                let hi = pts.iter().map(|p| p.x).fold(f64::NEG_INFINITY, f64::max);
                let lo = pts.iter().map(|p| p.x).fold(f64::INFINITY, f64::min);
                assert!((hi - lo - side - delta).abs() < 1e-6);
            }
        }
        assert!(run(0.3, Some(0.6)).is_none());
    }

    #[test]
    fn test_offset_three_selected_door_edges_open_chain() {
        let mut g = TopologicalGraph::new();
        // Puerta sobre muro XZ: (1,0,0) -> (1,0,2) -> (2,0,2) -> (2,0,0) y base (0,0,0)->(4,0,0)
        g.add_sticky_segment(DVec3::new(0.0, 0.0, 0.0), DVec3::new(4.0, 0.0, 0.0));
        g.add_sticky_segment(DVec3::new(1.0, 0.0, 0.0), DVec3::new(1.0, 0.0, 2.0));
        g.add_sticky_segment(DVec3::new(1.0, 0.0, 2.0), DVec3::new(2.0, 0.0, 2.0));
        g.add_sticky_segment(DVec3::new(2.0, 0.0, 2.0), DVec3::new(2.0, 0.0, 0.0));
        assert_eq!(g.faces.len(), 1);

        // Seleccionar SOLO los 3 lados del marco (izquierda, dintel superior, derecha), excluyendo el piso Z=0
        let mut sel = SelectionSet::default();
        for (&eid, e) in &g.edges {
            let p1 = g.vertices[&e.v1];
            let p2 = g.vertices[&e.v2];
            if p1.z > 0.1 || p2.z > 0.1 {
                sel.edges.insert(eid);
            }
        }
        assert_eq!(sel.edges.len(), 3);

        // Apuntar con el mouse hacia AFUERA del marco en (2.10, 0.0, 1.0) -> offset exterior de 0.10 m!
        let (polylines, dist) =
            compute_selection_offset_polylines(&g, &sel, DVec3::new(2.10, 0.0, 1.0), None)
                .expect("3-edge offset");
        assert!((dist - 0.10).abs() < 1e-9);
        assert_eq!(polylines.len(), 1);
        let (pts, is_closed) = &polylines[0];
        assert!(!*is_closed);
        assert_eq!(pts.len(), 4); // U invertida de 4 puntos: (0.9, 0, 0) -> (0.9, 0, 2.1) -> (2.1, 0, 2.1) -> (2.1, 0, 0)

        // Al insertar esa U sobre el muro, toca el suelo Z=0 formando la cara de la jamba/moldura automáticamente!
        add_sticky_polyline(&mut g, pts, *is_closed, true);
        assert_eq!(g.faces.len(), 2); // Puerta interior + marco exterior en U!
    }

    #[test]
    fn test_extract_connected_volume_isolates_group_and_cleans_parent() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0.0, 0.0, 2.0, 2.0, 0.0);
        let fa = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, fa, 2.0).unwrap();

        add_rect_xy(&mut g, 10.0, 5.0, 13.0, 7.0, 0.0);
        let fb = g
            .faces
            .values()
            .find(|f| f.outer_loop.iter().all(|v| g.vertices[v].x >= 9.9))
            .unwrap()
            .id;
        push_pull_face(&mut g, fb, 4.0).unwrap();
        assert_eq!(g.faces.len(), 12);

        let seed_b = g
            .faces
            .values()
            .find(|f| f.outer_loop.iter().all(|v| g.vertices[v].x >= 9.9))
            .unwrap()
            .id;
        let (grp, pivot) = extract_connected_volume_by_face(&mut g, seed_b).expect("extract group");

        assert!((pivot - DVec3::new(10.0, 5.0, 0.0)).length() < 1e-9);
        assert_eq!(grp.vertices.len(), 8);
        assert_eq!(grp.edges.len(), 12);
        assert_eq!(grp.faces.len(), 6);
        assert_eq!(g.vertices.len(), 8);
        assert_eq!(g.edges.len(), 12);
        assert_eq!(g.faces.len(), 6);
    }

    #[test]
    fn test_move_roof_ridge_edge_and_copy_edge_array() {
        // 1. Crear casa 4x3x3 y línea cumbrera central (2,0,3)->(2,3,3), elevarla +1.5m en Z para techo a 2 aguas!
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0.0, 0.0, 4.0, 3.0, 0.0);
        let f0 = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, f0, 3.0).unwrap();
        g.add_sticky_segment(DVec3::new(2.0, 0.0, 3.0), DVec3::new(2.0, 3.0, 3.0));
        assert_eq!(g.faces.len(), 7); // 4 paredes + piso + 2 faldones planos

        let ridge_eid = g
            .edges
            .iter()
            .find(|(_, e)| {
                let a = g.vertices[&e.v1];
                let b = g.vertices[&e.v2];
                (a.x - 2.0).abs() < 1e-6 && (b.x - 2.0).abs() < 1e-6 && a.z > 2.9 && b.z > 2.9
            })
            .map(|(&eid, _)| eid)
            .expect("cumbrera");

        let mut sel = SelectionSet::default();
        sel.edges.insert(ridge_eid);

        apply_move_or_copy_selection(&mut g, &mut sel, &[DVec3::new(0.0, 0.0, 1.5)], false)
            .expect("elevar cumbrera");

        // Las 7 caras permanecen válidas y cerradas (2 faldones inclinados + 2 muros hastiales pentagonales + 2 muros + piso)
        assert_eq!(g.faces.len(), 7);
        assert_eq!(sel.edges.len(), 1);
        let new_ridge = &g.edges[sel.edges.iter().next().unwrap()];
        assert!((g.vertices[&new_ridge.v1].z - 4.5).abs() < 1e-6);

        // 2. Copiar una arista en matriz *3 sobre un piso plano divide el piso en 4 franjas!
        let mut g2 = TopologicalGraph::new();
        add_rect_xy(&mut g2, 0.0, 0.0, 4.0, 2.0, 0.0);
        let left_eid = g2
            .edges
            .iter()
            .find(|(_, e)| {
                let a = g2.vertices[&e.v1];
                let b = g2.vertices[&e.v2];
                a.x.abs() < 1e-6 && b.x.abs() < 1e-6
            })
            .map(|(&eid, _)| eid)
            .unwrap();
        let mut sel2 = SelectionSet::default();
        sel2.edges.insert(left_eid);
        let deltas = vec![
            DVec3::new(1.0, 0.0, 0.0),
            DVec3::new(2.0, 0.0, 0.0),
            DVec3::new(3.0, 0.0, 0.0),
        ];
        apply_move_or_copy_selection(&mut g2, &mut sel2, &deltas, true).expect("copy array edges");
        assert_eq!(g2.faces.len(), 4);
    }

    #[test]
    fn test_circle_smooth_cylinder_extrusion_and_radial_rotate_array() {
        // 1. Crear círculo de 12 lados en (5, 5, 0) radio 2.0 y extruirlo +3.0m en Z -> cilindro con generatrices SOFT!
        let mut g = TopologicalGraph::new();
        let center = DVec3::new(5.0, 5.0, 0.0);
        let (c_pts, rad) =
            compute_circle_or_polygon(center, DVec3::new(7.0, 5.0, 0.0), DVec3::Z, 12)
                .expect("circle");
        assert!((rad - 2.0).abs() < 1e-9);
        add_sticky_curve_polyline(&mut g, &c_pts, true, Some(center), true);
        assert_eq!(g.faces.len(), 1);

        let fid = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, fid, 3.0).unwrap();

        // 12 aristas base HARD + 12 aristas tapa HARD + 12 generatrices verticales SOFT!
        let soft_count = g
            .edges
            .values()
            .filter(|e| (e.flags & edge_flags::SOFT) != 0)
            .count();
        assert_eq!(soft_count, 12, "Las 12 aristas verticales del cilindro deben ser SOFT");

        // Y la tapa superior propagó el centro de curva a (5, 5, 3)!
        let has_top_center = g.edges.values().any(|e| {
            e.curve_center
                .map_or(false, |c| (c - DVec3::new(5.0, 5.0, 3.0)).length() < 1e-5)
        });
        assert!(has_top_center);

        // 2. Matriz radial: copiar un rayo (0,0,0)->(3,0,0) en 3 copias de 90°, 180°, 270°
        let mut g_rad = TopologicalGraph::new();
        g_rad.add_sticky_segment(DVec3::ZERO, DVec3::new(3.0, 0.0, 0.0));
        let mut sel = SelectionSet::default();
        sel.edges.insert(*g_rad.edges.keys().next().unwrap());
        let angs = [
            std::f64::consts::FRAC_PI_2,
            std::f64::consts::PI,
            3.0 * std::f64::consts::FRAC_PI_2,
        ];
        apply_rotate_or_copy_selection(&mut g_rad, &mut sel, DVec3::ZERO, DVec3::Z, &angs, true, None)
            .expect("radial array");
        assert_eq!(g_rad.edges.len(), 4);
    }

    #[test]
    fn test_follow_me_open_3d_mitered_pipe_x_y_z() {
        let mut g = TopologicalGraph::new();
        // Perfil circular suave de 8 lados en plano YZ (X = 0), centrado en (0, 0, 0), radio 0.25
        let (prof_pts, _) = compute_circle_or_polygon(
            DVec3::ZERO,
            DVec3::new(0.0, 0.25, 0.0),
            DVec3::X,
            8,
        )
        .unwrap();
        add_sticky_curve_polyline(&mut g, &prof_pts, true, Some(DVec3::ZERO), true);
        let prof_fid = *g.faces.keys().next().unwrap();

        // Camino 3D en 3 ejes ortogonales: (0,0,0) -> (3,0,0) -> (3,2,0) -> (3,2,2)
        g.add_sticky_segment(DVec3::ZERO, DVec3::new(3.0, 0.0, 0.0));
        g.add_sticky_segment(DVec3::new(3.0, 0.0, 0.0), DVec3::new(3.0, 2.0, 0.0));
        g.add_sticky_segment(DVec3::new(3.0, 2.0, 0.0), DVec3::new(3.0, 2.0, 2.0));

        // Seleccionar los 3 segmentos del recorrido
        let mut sel = SelectionSet::default();
        for (&eid, e) in &g.edges {
            if e.adjacent_faces.is_empty() {
                sel.edges.insert(eid);
            }
        }
        assert_eq!(sel.edges.len(), 3);

        let path = resolve_selection_follow_me_path(&g, &sel).expect("valid 3D path");
        assert!(!path.is_closed);
        assert_eq!(path.points.len(), 4);

        let prev = preview_follow_me_lines(&g, prof_fid, &path).expect("preview");
        assert!(!prev.is_empty());

        apply_follow_me(&mut g, prof_fid, &path).expect("follow me 3D pipe");
        // 3 tramos * 8 caras laterales + 2 tapas (inicio X=0 y fin Z=2) = 26 caras cerradas!
        assert_eq!(g.faces.len(), 26);

        // Las generatrices longitudinales del tubo deben ser SOFT (24 = 3 tramos * 8), y las tapas/ingletes HARD
        let soft_count = g
            .edges
            .values()
            .filter(|e| (e.flags & edge_flags::SOFT) != 0)
            .count();
        assert_eq!(soft_count, 24);
    }

    #[test]
    fn test_follow_me_sphere_of_revolution_around_circle() {
        let mut g = TopologicalGraph::new();
        // 1. Círculo guía en el suelo XY (Z = 0), centrado en (0, 0, 0), radio 3.0, 12 lados
        let (path_pts, _) = compute_circle_or_polygon(
            DVec3::ZERO,
            DVec3::new(3.0, 0.0, 0.0),
            DVec3::Z,
            12,
        )
        .unwrap();
        add_sticky_curve_polyline(&mut g, &path_pts, true, Some(DVec3::ZERO), true);
        let circle_fid = *g.faces.keys().next().unwrap();

        // 2. Perfil semicircular en plano XZ (Y = 0) flotando centrado en (0, 0, 2.0) de polo sur (0,0,1) a polo norte (0,0,3)
        let (arc_pts, is_semi, _, arc_c) = compute_two_point_arc_full(
            DVec3::new(0.0, 0.0, 1.0),
            DVec3::new(0.0, 0.0, 3.0),
            DVec3::new(1.0, 0.0, 2.0),
            DVec3::Y,
            6,
        )
        .unwrap();
        assert!(is_semi);
        add_sticky_curve_polyline(&mut g, &arc_pts, false, arc_c, true);
        g.add_sticky_segment(DVec3::new(0.0, 0.0, 3.0), DVec3::new(0.0, 0.0, 1.0));
        assert_eq!(g.faces.len(), 2);

        let prof_fid = *g
            .faces
            .keys()
            .find(|&&fid| fid != circle_fid)
            .expect("semicircle face");

        // Seleccionar la cara del círculo guía (tal cual como en SketchUp!) y barrer el semicírculo
        let mut sel = SelectionSet::default();
        sel.faces.insert(circle_fid);
        let path = resolve_selection_follow_me_path(&g, &sel).expect("circle face path");
        assert!(path.is_closed);
        assert_eq!(path.points.len(), 12);

        apply_follow_me(&mut g, prof_fid, &path).expect("sphere revolution");

        // 12 meridianos * 6 bandas de latitud = 72 caras en la esfera + 1 cara del círculo guía en el suelo = 73 caras!
        // (Y 0 tabiques interiores ni alambre axial degenerado entre los polos!)
        assert_eq!(g.faces.len(), 73);
        let loose_wires = g
            .edges
            .values()
            .filter(|e| e.adjacent_faces.is_empty())
            .count();
        assert_eq!(loose_wires, 0, "No debe quedar ningún alambre axial dentro de la esfera");
    }

    #[test]
    fn test_follow_me_subtractive_4_edge_chamfer_on_3d_cube() {
        let mut g = TopologicalGraph::new();
        // Cubo 4x4x3
        add_rect_xy(&mut g, 0.0, 0.0, 4.0, 4.0, 0.0);
        let floor_id = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, floor_id, 3.0).unwrap();
        assert_eq!(g.faces.len(), 6);

        // Dibujar línea de chaflán en la esquina superior derecha del muro frontal Y=0: (3.7, 0, 3) -> (4, 0, 2.7)
        g.add_sticky_segment(DVec3::new(3.7, 0.0, 3.0), DVec3::new(4.0, 0.0, 2.7));
        assert_eq!(g.faces.len(), 7);

        let roof_fid = g
            .faces
            .values()
            .find(|f| f.normal.z.abs() > 0.99 && (f.plane_d * f.normal.z - 3.0).abs() < 1e-4)
            .unwrap()
            .id;

        // Identificar el pequeño triángulo de chaflán en Y = 0 (3 vértices)
        let chamfer_tri_fid = g
            .faces
            .values()
            .find(|f| f.outer_loop.len() == 3)
            .expect("chamfer triangle")
            .id;

        let mut sel = SelectionSet::default();
        sel.faces.insert(roof_fid);
        let path = resolve_selection_follow_me_path(&g, &sel).expect("roof perimeter path");

        apply_follow_me(&mut g, chamfer_tri_fid, &path).expect("4-edge chamfer subtraction");

        // Bloque biselado limpio: 1 piso + 4 muros recortados + 4 biseles a 45° + 1 techo reducido [0.3..3.7]^2 = 10 caras!
        assert_eq!(g.faces.len(), 10);
        let dangling = g
            .edges
            .values()
            .filter(|e| e.adjacent_faces.len() != 2 && (e.flags & edge_flags::HIDDEN) == 0)
            .count();
        assert_eq!(dangling, 0, "El sólido biselado debe ser 100% cerrado y sin aristas basura");
    }

    #[test]
    fn test_follow_me_interactive_path_tracer_and_alt_perimeter() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0.0, 0.0, 4.0, 3.0, 0.0);
        let floor_fid = *g.faces.keys().next().unwrap();

        // Pequeño perfil vertical en X=0, Y in [-0.2, 0], Z in [0, 0.3]
        add_sticky_polyline(
            &mut g,
            &[
                DVec3::new(0.0, 0.0, 0.0),
                DVec3::new(0.0, -0.2, 0.0),
                DVec3::new(0.0, -0.2, 0.3),
                DVec3::new(0.0, 0.0, 0.3),
            ],
            true,
            true,
        );
        let prof_fid = *g.faces.keys().find(|&&fid| fid != floor_fid).unwrap();

        // 1. Modo Alt + Cara guía: toma automáticamente los 4 lados cerrados del piso
        let (alt_vids, alt_closed) = step_interactive_follow_me_trace(
            &g,
            prof_fid,
            &[],
            false,
            None,
            Some(floor_fid),
            true,
            DVec3::new(2.0, 1.5, 0.0),
        );
        assert!(alt_closed && alt_vids.len() == 4);

        // 2. Trazado interactivo sobre arista inicial (0,0,0)->(4,0,0) y avance hasta esquina opuesta (4,3,0)
        let e_bottom = g
            .edges
            .iter()
            .find(|(_, e)| {
                let a = g.vertices[&e.v1];
                let b = g.vertices[&e.v2];
                a.z.abs() < 1e-6 && b.z.abs() < 1e-6 && a.y.abs() < 1e-6 && b.y.abs() < 1e-6 && (a.x - b.x).abs() > 3.5
            })
            .map(|(&eid, _)| eid)
            .unwrap();
        let e_right = g
            .edges
            .iter()
            .find(|(_, e)| {
                let a = g.vertices[&e.v1];
                let b = g.vertices[&e.v2];
                (a.x - 4.0).abs() < 1e-6 && (b.x - 4.0).abs() < 1e-6
            })
            .map(|(&eid, _)| eid)
            .unwrap();

        let (v1, c1) = step_interactive_follow_me_trace(
            &g,
            prof_fid,
            &[],
            false,
            Some(e_bottom),
            None,
            false,
            DVec3::new(3.9, 0.0, 0.0),
        );
        assert!(!c1 && v1.len() == 2);

        let (v2, c2) = step_interactive_follow_me_trace(
            &g,
            prof_fid,
            &v1,
            c1,
            Some(e_right),
            None,
            false,
            DVec3::new(4.0, 2.9, 0.0),
        );
        assert!(!c2 && v2.len() == 3);

        // Retroceso (backtracking) al volver con el mouse a (4, 0, 0)
        let (v_back, c_back) = step_interactive_follow_me_trace(
            &g,
            prof_fid,
            &v2,
            c2,
            Some(e_right),
            None,
            false,
            DVec3::new(4.0, 0.05, 0.0),
        );
        assert!(!c_back && v_back.len() == 2);
    }

    #[test]
    fn test_scale_top_face_into_frustum_pyramid() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0.0, 0.0, 4.0, 4.0, 0.0);
        let f0 = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, f0, 3.0).unwrap();

        let roof_fid = g
            .faces
            .values()
            .find(|f| f.normal.z.abs() > 0.99 && (f.plane_d * f.normal.z - 3.0).abs() < 1e-4)
            .unwrap()
            .id;

        let mut sel = SelectionSet::default();
        sel.faces.insert(roof_fid);

        let prev = preview_scale_selection_lines(
            &g,
            &sel,
            DVec3::new(2.0, 2.0, 3.0),
            DVec3::splat(0.5),
            None,
            None,
        );
        assert!(prev.len() >= 16);

        apply_scale_selection(
            &mut g,
            &mut sel,
            DVec3::new(2.0, 2.0, 3.0),
            DVec3::splat(0.5),
            None,
            None,
        )
        .expect("scale roof into frustum");

        // Pirámide truncada limpia de 6 caras planas (1 base 4x4 + 4 caras trapeciales inclinadas + 1 techo 2x2)
        assert_eq!(g.faces.len(), 6);
        assert_eq!(g.vertices.len(), 8);
    }

    #[test]
    fn test_move_single_vertex_autofolds_cube_roof() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0.0, 0.0, 4.0, 4.0, 0.0);
        let f0 = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, f0, 3.0).unwrap();

        // Elegir un único vértice de esquina del techo: (4.0, 4.0, 3.0)
        let corner_vid = g
            .vertices
            .iter()
            .find(|(_, p)| (**p - DVec3::new(4.0, 4.0, 3.0)).length() < 1e-6)
            .map(|(&vid, _)| vid)
            .expect("corner vertex");

        let mut sel = SelectionSet::default();
        sel.vertices.insert(corner_vid);

        // Vista previa mueve SOLO las 3 aristas que convergen en ese vértice (6 puntos)
        let prev = preview_move_selection_lines(&g, &sel, DVec3::new(0.0, 0.0, 1.5), false);
        assert_eq!(prev.len(), 6);

        // Elevar únicamente ese vértice +1.5m en Z -> Auto-Fold pliega limpiamente el techo con una diagonal SOFT!
        apply_move_or_copy_selection(&mut g, &mut sel, &[DVec3::new(0.0, 0.0, 1.5)], false)
            .expect("move single vertex");
        assert!(g
            .vertices
            .values()
            .any(|p| (*p - DVec3::new(4.0, 4.0, 4.5)).length() < 1e-6));
        assert_eq!(g.faces.len(), 7); // 1 piso + 4 paredes + techo plegado en 2 triángulos!
    }

    #[test]
    fn test_phase_a_divide_edge_eraser_reverse_orient_and_arcs() {
        use crate::mesher::compute_face_effective_flips;
        use crate::selection::apply_eraser_batch;

        // 1. Dos rectángulos contiguos compartiendo arista central X=2.0 -> Borrador ("ERASE") los fusiona en 1 cara!
        let mut g2 = TopologicalGraph::new();
        add_rect_xy(&mut g2, 0.0, 0.0, 4.0, 3.0, 0.0);
        g2.add_sticky_segment(DVec3::new(2.0, 0.0, 0.0), DVec3::new(2.0, 3.0, 0.0));
        assert_eq!(g2.faces.len(), 2);
        let mid_eid = g2
            .edges
            .iter()
            .find(|(_, e)| {
                let p1 = g2.vertices[&e.v1];
                let p2 = g2.vertices[&e.v2];
                (p1.x - 2.0).abs() < 1e-6 && (p2.x - 2.0).abs() < 1e-6
            })
            .map(|(&id, _)| id)
            .unwrap();
        let mut sel2 = SelectionSet::default();
        assert_eq!(apply_eraser_batch(&mut g2, &mut sel2, "SOFTEN", &[mid_eid], &[], &[]), 1);
        assert_ne!(g2.edges[&mid_eid].flags & edge_flags::SOFT, 0);
        assert_eq!(apply_eraser_batch(&mut g2, &mut sel2, "HIDE", &[mid_eid], &[], &[]), 1);
        assert_ne!(g2.edges[&mid_eid].flags & edge_flags::USER_HIDDEN, 0);
        assert_eq!(apply_eraser_batch(&mut g2, &mut sel2, "UNSOFTEN_UNHIDE", &[mid_eid], &[], &[]), 1);
        assert_eq!(g2.edges[&mid_eid].flags, edge_flags::HARD);
        assert_eq!(apply_eraser_batch(&mut g2, &mut sel2, "ERASE", &[mid_eid], &[], &[]), 1);
        assert_eq!(g2.faces.len(), 1);

        // 2. Dividir una arista de un cubo en 5 segmentos iguales conserva las 6 caras y sobrevive a Move/Heal!
        let mut cube = TopologicalGraph::new();
        add_rect_xy(&mut cube, 0.0, 0.0, 5.0, 4.0, 0.0);
        let f0 = *cube.faces.keys().next().unwrap();
        push_pull_face(&mut cube, f0, 3.0).unwrap();
        assert_eq!(
            cube.faces.len(),
            6,
            "faces={:?}, edges={}, voids={}",
            cube.faces
                .values()
                .map(|f| (f.normal.to_array(), f.plane_d, f.outer_loop.len()))
                .collect::<Vec<_>>(),
            cube.edges.len(),
            cube.void_cycles.len()
        );

        let top_front_eid = cube
            .edges
            .iter()
            .find(|(_, e)| {
                let p1 = cube.vertices[&e.v1];
                let p2 = cube.vertices[&e.v2];
                (p1.z - 3.0).abs() < 1e-6
                    && (p2.z - 3.0).abs() < 1e-6
                    && p1.y.abs() < 1e-6
                    && p2.y.abs() < 1e-6
            })
            .map(|(&id, _)| id)
            .unwrap();
        let mut sel = SelectionSet::default();
        let div_pts = divide_edge_equal_segments(&mut cube, &mut sel, top_front_eid, 5)
            .expect("divide into 5");
        assert_eq!(div_pts.len(), 4);
        assert_eq!(sel.edges.len(), 5);
        assert_eq!(
            cube.faces.len(),
            6,
            "faces={:?}, edges={}, voids={}",
            cube.faces
                .values()
                .map(|f| (f.normal.to_array(), f.plane_d, f.outer_loop.len()))
                .collect::<Vec<_>>(),
            cube.edges.len(),
            cube.void_cycles.len()
        );
        // Al sanar colineales, los 4 vértices fijados por Divide NO se borran!
        cube.heal_collinear_degree2_vertices();
        assert_eq!(cube.vertices.len(), 8 + 4);

        // 3. Invertir 2 caras del cubo (`Reverse Faces`) y luego `Orient Faces` desde otra cara vuelve a alinear las 6!
        let fids: Vec<FaceId> = cube.faces.keys().copied().collect();
        let flips_before = compute_face_effective_flips(&cube);
        assert_eq!(reverse_faces_orientation(&mut cube, &[fids[0], fids[1]]), 2);
        let flips_mid = compute_face_effective_flips(&cube);
        assert_ne!(flips_before[&fids[0]], flips_mid[&fids[0]]);
        assert_ne!(flips_before[&fids[1]], flips_mid[&fids[1]]);

        let adjusted = orient_connected_faces(&mut cube, fids[2]);
        assert_eq!(adjusted, 2);
        let flips_after = compute_face_effective_flips(&cube);
        assert_eq!(flips_before, flips_after);

        // 4. Espejo (-1) con `apply_scale_selection` conserva las 6 caras válidas
        sel.clear();
        for &fid in &fids {
            sel.faces.insert(fid);
        }
        apply_scale_selection(
            &mut cube,
            &mut sel,
            DVec3::new(2.5, 2.0, 1.5),
            DVec3::new(-1.0, 1.0, 1.0),
            None,
            None,
        )
        .expect("mirror -1 along X");
        assert_eq!(
            cube.faces.len(),
            6,
            "faces={:?}, edges={}, voids={}",
            cube.faces
                .values()
                .map(|f| (f.normal.to_array(), f.plane_d, f.outer_loop.len()))
                .collect::<Vec<_>>(),
            cube.edges.len(),
            cube.void_cycles.len()
        );

        // 5. Arco de 3 Puntos, Arco por Centro + Pie y Simplificación Freehand
        let (arc3, center3, rad3) = compute_three_point_arc_full(
            DVec3::new(2.0, 0.0, 0.0),
            DVec3::new(0.0, 2.0, 0.0),
            DVec3::new(-2.0, 0.0, 0.0),
            12,
        )
        .expect("3-point semicircle");
        assert_eq!(arc3.len(), 13);
        assert!(center3.length() < 1e-6 && (rad3 - 2.0).abs() < 1e-6);

        let (pie_pts, _, _) = compute_center_arc_full(
            DVec3::ZERO,
            DVec3::new(3.0, 0.0, 0.0),
            DVec3::Z,
            std::f64::consts::FRAC_PI_2,
            8,
            true,
        )
        .expect("90-deg pie");
        assert_eq!(pie_pts.len(), 10); // 9 puntos del arco + centro

        let noisy = vec![
            DVec3::new(0.0, 0.0, 0.0),
            DVec3::new(1.0, 0.002, 0.0),
            DVec3::new(2.0, -0.001, 0.0),
            DVec3::new(3.0, 0.0, 0.0),
            DVec3::new(3.0, 2.0, 0.0),
        ];
        let simp = simplify_freehand_polyline_3d(&noisy, 0.02);
        assert_eq!(simp.len(), 3);
    }

    #[test]
    fn test_clean_offset_eliminates_self_intersections_and_pinched_corridors() {
        // 1. Rectángulo estrecho 4.0 x 1.0 con offset interior -0.7 (> 0.5) debe colapsar en vez de invertirse
        let mut narrow = TopologicalGraph::new();
        add_rect_xy(&mut narrow, 0.0, 0.0, 4.0, 1.0, 0.0);
        let fid_narrow = *narrow.faces.keys().next().unwrap();
        assert!(compute_face_offset_loop(&narrow, fid_narrow, -0.7).is_none());

        // 2. Planta en mancuerna: dos salas 3x3 unidas por pasillo estrecho de 0.8 de alto -> offset -0.5 divide en 2 islas limpias
        let mut dumbbell = TopologicalGraph::new();
        let db_pts = vec![
            DVec3::new(0.0, 0.0, 0.0),
            DVec3::new(3.0, 0.0, 0.0),
            DVec3::new(3.0, 1.1, 0.0),
            DVec3::new(5.0, 1.1, 0.0),
            DVec3::new(5.0, 0.0, 0.0),
            DVec3::new(8.0, 0.0, 0.0),
            DVec3::new(8.0, 3.0, 0.0),
            DVec3::new(5.0, 3.0, 0.0),
            DVec3::new(5.0, 1.9, 0.0),
            DVec3::new(3.0, 1.9, 0.0),
            DVec3::new(3.0, 3.0, 0.0),
            DVec3::new(0.0, 3.0, 0.0),
        ];
        add_sticky_polyline(&mut dumbbell, &db_pts, true, true);
        let fid_db = *dumbbell.faces.keys().next().unwrap();
        let islands = compute_face_offset_loops(&dumbbell, fid_db, -0.5);
        assert_eq!(islands.len(), 2, "El pasillo estrangulado debía dividirse en 2 islas limpias");
        for isl in &islands {
            assert_eq!(isl.len(), 4);
        }

        // 3. Copia simétrica (`apply_mirror_or_copy_selection` con `copy_mode = true`)
        let mut sym = TopologicalGraph::new();
        add_rect_xy(&mut sym, 1.0, 0.0, 3.0, 2.0, 0.0);
        let mut sel = SelectionSet::default();
        apply_mirror_or_copy_selection(
            &mut sym,
            &mut sel,
            DVec3::ZERO,
            DVec3::X,
            true,
            true,
        )
        .expect("copia simetrica sobre plano X=0");
        assert_eq!(sym.faces.len(), 2);
    }

    #[test]
    fn test_multi_push_pull_normals_individual_and_vector() {
        // 1. NORMALS + Offset Even: extruir simultáneamente Techo (+Z) y Fachada Frontal (-Y) de un cubo 2x2x2 por +0.5m
        let mut cube = TopologicalGraph::new();
        add_rect_xy(&mut cube, 0.0, 0.0, 2.0, 2.0, 0.0);
        let f0 = *cube.faces.keys().next().unwrap();
        push_pull_face(&mut cube, f0, 2.0).unwrap();
        assert_eq!(
            cube.faces.len(),
            6,
            "faces={:?}, edges={}, voids={}",
            cube.faces
                .values()
                .map(|f| (f.normal.to_array(), f.plane_d, f.outer_loop.len()))
                .collect::<Vec<_>>(),
            cube.edges.len(),
            cube.void_cycles.len()
        );

        let top_fid = cube
            .faces
            .values()
            .find(|f| f.normal.z.abs() > 0.99 && (f.plane_d - 2.0).abs() < 1e-4)
            .unwrap()
            .id;
        let front_fid = cube
            .faces
            .values()
            .find(|f| f.normal.y.abs() > 0.99 && f.plane_d.abs() < 1e-4)
            .unwrap()
            .id;

        let mut sel = SelectionSet::default();
        sel.faces.insert(top_fid);
        sel.faces.insert(front_fid);

        let count_n = apply_multi_push_pull(
            &mut cube,
            &mut sel,
            MultiPushPullMode::Normals,
            Some(top_fid),
            1.0,
            0.5,
            None,
            true,
            false,
            true,
        )
        .expect("extrusion por normales en L");
        assert_eq!(count_n, 2);
        // Sólido estanco expandido a [0, 2] x [-0.5, 2] x [0, 2.5]: 6 caras planas sin diafragmas internos
        assert_eq!(
            cube.faces.len(),
            6,
            "faces={:?}, edges={}, voids={}",
            cube.faces
                .values()
                .map(|f| (f.normal.to_array(), f.plane_d, f.outer_loop.len()))
                .collect::<Vec<_>>(),
            cube.edges.len(),
            cube.void_cycles.len()
        );
        let (bmin, bmax) = graph_bounds_local(&cube).unwrap();
        assert!((bmin[1] - (-0.5)).abs() < 1e-6);
        assert!((bmax[2] - 2.5).abs() < 1e-6);
        assert!(crate::booleans::compute_solid_info(&cube).0, "Debe seguir siendo un sólido cerrado estanco");

        // 2. NORMALS sobre Superficie Curva (`expand_smooth = true`, `keep_original = true` modo Shell / espesor)
        let mut arch = TopologicalGraph::new();
        let segs = 8usize;
        let rad = 2.0;
        for i in 0..segs {
            let a0 = std::f64::consts::PI * (i as f64) / (segs as f64);
            let a1 = std::f64::consts::PI * ((i + 1) as f64) / (segs as f64);
            let p0 = DVec3::new(rad * a0.cos(), 0.0, rad * a0.sin());
            let p1 = DVec3::new(rad * a1.cos(), 0.0, rad * a1.sin());
            let q1 = DVec3::new(rad * a1.cos(), 3.0, rad * a1.sin());
            let q0 = DVec3::new(rad * a0.cos(), 3.0, rad * a0.sin());
            add_sticky_polyline(&mut arch, &[p0, p1, q1, q0], true, false);
        }
        // Suavizar costuras interiores entre las 8 facetas de la bóveda
        crate::booleans::soften_edges_by_angle(&mut arch, &SelectionSet::default(), 45.0, false, false);
        assert_eq!(arch.faces.len(), segs);
        let seed_arch_fid = *arch.faces.keys().next().unwrap();

        let mut empty_sel = SelectionSet::default();
        let count_arch = apply_multi_push_pull(
            &mut arch,
            &mut empty_sel,
            MultiPushPullMode::Normals,
            Some(seed_arch_fid),
            1.0,
            0.25,
            None,
            true,
            true,
            true,
        )
        .expect("espesor radial de boveda curva");
        assert_eq!(count_arch, segs);
        // 8 facetas interiores + 8 exteriores + 8 tapas frontales + 8 traseras + 2 apoyos = 34 caras cerradas
        assert!(arch.faces.len() >= 20);
        let soft_cnt = arch
            .edges
            .values()
            .filter(|e| (e.flags & edge_flags::SOFT) != 0)
            .count();
        assert!(soft_cnt >= (segs - 1) * 2, "Debe preservar aristas SOFT en ambas pieles curvas");

        // 3. INDIVIDUAL: 2 caras divididas en el techo extruyen como 2 pilares separados
        let mut twin = TopologicalGraph::new();
        add_rect_xy(&mut twin, 0.0, 0.0, 4.0, 2.0, 0.0);
        let base_fid = *twin.faces.keys().next().unwrap();
        push_pull_face(&mut twin, base_fid, 1.0).unwrap();
        twin.add_sticky_segment(DVec3::new(2.0, 0.0, 1.0), DVec3::new(2.0, 2.0, 1.0));
        let top_faces: Vec<FaceId> = twin
            .faces
            .values()
            .filter(|f| f.normal.z > 0.99 && (f.plane_d - 1.0).abs() < 1e-4)
            .map(|f| f.id)
            .collect();
        assert_eq!(top_faces.len(), 2);

        let mut sel_ind = SelectionSet::default();
        for fid in &top_faces {
            sel_ind.faces.insert(*fid);
        }
        let c_ind = apply_multi_push_pull(
            &mut twin,
            &mut sel_ind,
            MultiPushPullMode::Individual,
            Some(top_faces[0]),
            1.0,
            1.2,
            None,
            false,
            false,
            false,
        )
        .expect("extrusion individual de 2 caras");
        assert_eq!(c_ind, 2);
        // Debe existir el tabique vertical divisorio en X = 2.0 entre z=1.0 y z=2.2
        let has_partition = twin
            .faces
            .values()
            .any(|f| f.normal.x.abs() > 0.99 && (f.plane_d * f.normal.x - 2.0).abs() < 1e-4);
        assert!(has_partition, "Extrude Individual debe crear tabique propio entre caras adyacentes");

        // 4. VECTOR: extruir cara superior inclinada/plana en dirección libre diagonal (+X +Z)
        let mut vec_g = TopologicalGraph::new();
        add_rect_xy(&mut vec_g, 0.0, 0.0, 2.0, 2.0, 0.0);
        let vf0 = *vec_g.faces.keys().next().unwrap();
        let mut sel_v = SelectionSet::default();
        let c_vec = apply_multi_push_pull(
            &mut vec_g,
            &mut sel_v,
            MultiPushPullMode::Vector,
            Some(vf0),
            1.0,
            2.0_f64.sqrt(),
            Some(DVec3::new(1.0, 0.0, 1.0)),
            false,
            false,
            true,
        )
        .expect("extrusion vectorial oblicua");
        assert_eq!(c_vec, 1);
        assert_eq!(vec_g.faces.len(), 6, "Prisma oblicuo cerrado de 6 caras");
        let (_, vmax) = graph_bounds_local(&vec_g).unwrap();
        assert!((vmax[0] - 3.0).abs() < 1e-6 && (vmax[2] - 1.0).abs() < 1e-6);
    }

    #[test]
    fn multi_push_pull_keeps_through_hole_open() {
        for mode in [MultiPushPullMode::Normals, MultiPushPullMode::Individual, MultiPushPullMode::Vector] {
            let mut g = TopologicalGraph::new();
            add_rect_xy(&mut g, 0., 0., 4., 4., 0.);
            add_rect_xy(&mut g, 1., 1., 3., 3., 0.);
            let inner = g.faces.values().find(|f| f.holes.is_empty()).unwrap();
            g.void_cycles.insert(canonical_cycle_signature(&inner.outer_loop));
            rebuild_faces(&mut g);
            assert_eq!(g.faces.len(), 1);
            let seed = *g.faces.keys().next().unwrap();
            apply_multi_push_pull(&mut g, &mut SelectionSet::default(), mode, Some(seed),
                1., 2., Some(DVec3::Z), true, false, false).unwrap();
            assert_eq!(g.faces.values().filter(|f| f.holes.len() == 1).count(), 2);
            assert_eq!(g.faces.len(), 10, "unexpected cap in {mode:?}");
            let (solid, volume, _) = crate::booleans::compute_solid_info(&g);
            assert!(solid && (volume - 24.).abs() < 1e-6, "{mode:?}: {solid}, {volume}");
        }
    }

    #[test]
    fn multi_push_pull_three_connected_non_coplanar_faces() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0., 0., 2., 2., 0.);
        let base = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, base, 2.).unwrap();
        let mut sel = SelectionSet::default();
        sel.faces.extend(g.faces.values().filter(|f| f.plane_d.abs() > 1.99).map(|f| f.id));
        let seed = *sel.faces.iter().next().unwrap();
        assert_eq!(apply_multi_push_pull(&mut g, &mut sel, MultiPushPullMode::Normals,
            Some(seed), 1., 0.5, None, true, false, false).unwrap(), 3);
        let (solid, volume, _) = crate::booleans::compute_solid_info(&g);
        assert!(solid && (volume - 15.625).abs() < 1e-6, "{solid}, {volume}");
        assert_eq!(g.faces.len(), 6);
    }

    #[test]
    fn multi_push_pull_keep_original_retains_solid_roof() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0., 0., 2., 2., 0.);
        let base = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, base, 2.).unwrap();
        let roof = g.faces.values().find(|f| f.normal.z > 0.99 && f.plane_d > 1.99).unwrap().id;
        apply_multi_push_pull(&mut g, &mut SelectionSet::default(), MultiPushPullMode::Normals,
            Some(roof), 1., 0.5, None, true, true, false).unwrap();
        for z in [0., 2., 2.5] {
            assert_eq!(g.faces.values().filter(|f| f.normal.z.abs() > 0.99
                && (f.normal.z * f.plane_d - z).abs() < 1e-6).count(), 1);
        }
        assert_eq!(g.edges.values().filter(|e| e.adjacent_faces.len() == 3).count(), 4);
    }

    #[test]
    fn multi_push_pull_follows_reversed_unseeded_selection() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0., 0., 2., 2., 0.);
        let face = *g.faces.keys().next().unwrap();
        assert_eq!(reverse_faces_orientation(&mut g, &[face]), 1);
        let mut sel = SelectionSet::default();
        sel.faces.insert(face);
        apply_multi_push_pull(&mut g, &mut sel, MultiPushPullMode::Normals,
            None, 1., 0.75, None, true, false, false).unwrap();
        let (min, max) = graph_bounds_local(&g).unwrap();
        assert!((min[2] + 0.75).abs() < 1e-6 && max[2].abs() < 1e-6);
        assert!(crate::booleans::compute_solid_info(&g).0);
    }
}


#[cfg(test)]
mod flatten_tests {
    use super::*;

    #[test]
    fn zero_projects_to_a_plane_and_preserves_a_single_edge_on_failure() {
        let mut graph = TopologicalGraph::new();
        graph.add_sticky_segment_full(DVec3::ZERO, DVec3::Z, true, false, false);
        let mut sel = SelectionSet::default();
        sel.edges.extend(graph.edges.keys().copied());
        assert!(apply_scale_selection(&mut graph, &mut sel, DVec3::ZERO, DVec3::ZERO, None, None).is_err());
        assert_eq!(graph.edges.len(), 1);
        assert_eq!(sel.edges.len(), 1);
        let p = DVec3::new(2., 3., 9.);
        assert_eq!(scale_point_around_pivot(p, DVec3::ONE, DVec3::ZERO, None, None), DVec3::new(2., 3., 1.));
        assert_eq!(scale_point_around_pivot(p, DVec3::ONE, DVec3::ZERO, Some(DVec3::X), None), DVec3::new(1., 3., 9.));
    }

    fn k10_sheared_matrix() -> DMat4 {
        let p_rot = DQuat::from_euler(glam::EulerRot::XYZ, 0.4, 0.1, 0.8);
        let p_mat = DMat4::from_scale_rotation_translation(DVec3::new(2.0, 0.5, 3.0), p_rot, DVec3::ZERO);
        let c_rot = DQuat::from_euler(glam::EulerRot::XYZ, 0.0, 0.5, 0.25);
        let c_mat = DMat4::from_scale_rotation_translation(DVec3::new(1.7, 0.65, 1.0), c_rot, DVec3::ZERO);
        p_mat * c_mat
    }

    #[test]
    fn test_measure_world_spans_sheared_and_oblique() {
        let m = k10_sheared_matrix();
        let mut g = TopologicalGraph::new();
        add_sticky_polyline(
            &mut g,
            &[
                DVec3::new(0.0, 0.0, 0.0),
                DVec3::new(2.0, 0.2, 0.3),
                DVec3::new(0.6, 1.4, 1.2),
            ],
            true,
            false,
        );
        let e1 = (m.transform_point3(DVec3::new(2.0, 0.2, 0.3)) - m.transform_point3(DVec3::ZERO)).normalize();
        let e2 = (m.transform_point3(DVec3::new(0.6, 1.4, 1.2)) - m.transform_point3(DVec3::ZERO)).normalize();
        let n = e1.cross(e2).normalize();
        let spans = measure_world_spans_in_graph(&g, None, m, &[e1, e2, n, DVec3::ZERO]).unwrap();
        let wpts: Vec<DVec3> = g.vertices.values().map(|&p| m.transform_point3(p)).collect();
        for (idx, u) in [e1, e2, n].into_iter().enumerate() {
            let lo = wpts.iter().map(|p| p.dot(u)).fold(f64::INFINITY, f64::min);
            let hi = wpts.iter().map(|p| p.dot(u)).fold(f64::NEG_INFINITY, f64::max);
            assert!((spans[idx].0 - lo).abs() < 1e-10 && (spans[idx].1 - hi).abs() < 1e-10);
        }
        assert!((spans[2].1 - spans[2].0).abs() < 1e-10);
        assert_eq!(spans[3], (0.0, 0.0));

        // Selección parcial: solo un vértice -> extensión cero en cualquier dirección
        let mut sel = SelectionSet::default();
        sel.vertices.insert(*g.vertices.keys().next().unwrap());
        let p_spans = measure_world_spans_in_graph(&g, Some(&sel), m, &[e1]).unwrap();
        assert!((p_spans[0].1 - p_spans[0].0).abs() < 1e-12);
    }

    #[test]
    fn test_scale_selection_linear_local_pullback_sheared() {
        let m = k10_sheared_matrix();
        let a = DMat3::from_cols(
            m.x_axis.truncate(),
            m.y_axis.truncate(),
            m.z_axis.truncate(),
        );
        let a_inv = a.inverse();
        let xw = (a * DVec3::new(1.0, 1.0, 0.0)).normalize();
        let y_raw = a * DVec3::new(-1.0, 1.0, 0.0);
        let yw = (y_raw - xw * y_raw.dot(xw)).normalize();
        let zw = xw.cross(yw).normalize();
        let r = DMat3::from_cols(xw, yw, zw);

        let make_box = || {
            let mut g = TopologicalGraph::new();
            add_sticky_polyline(
                &mut g,
                &[
                    DVec3::new(0.0, 0.0, 0.0),
                    DVec3::new(2.0, 0.0, 0.0),
                    DVec3::new(2.0, 1.0, 0.0),
                    DVec3::new(0.0, 1.0, 0.0),
                ],
                true,
                false,
            );
            let f0 = *g.faces.keys().next().unwrap();
            push_pull_face(&mut g, f0, 1.5).unwrap();
            let mut sel = SelectionSet::default();
            sel.faces.extend(g.faces.keys().copied());
            sel.edges.extend(g.edges.keys().copied());
            (g, sel)
        };

        // 1. Dirección CUSTOM (xw): escala exacta a 1.5 m, espejo -1, y aplanado s=0
        for (target_opt, factor_opt) in [(Some(1.5), None), (None, Some(-1.0)), (None, Some(0.0))] {
            let (mut g, mut sel) = make_box();
            let pivot = selection_centroid_local(&g, &sel).unwrap();
            let orig_spans = measure_world_spans_in_graph(&g, Some(&sel), m, &[xw, yw, zw]).unwrap();
            let orig_x = orig_spans[0].1 - orig_spans[0].0;
            let orig_y = orig_spans[1].1 - orig_spans[1].0;
            let orig_z = orig_spans[2].1 - orig_spans[2].0;
            let s = target_opt.map(|t| t / orig_x).unwrap_or_else(|| factor_opt.unwrap());
            let m_w = DMat3::IDENTITY + DMat3::from_cols(xw * xw.x, xw * xw.y, xw * xw.z) * (s - 1.0);
            let l_loc = a_inv * m_w * a;
            let prev = preview_scale_selection_lines(&g, &sel, pivot, DVec3::splat(s), None, Some(l_loc));
            assert!(!prev.is_empty());
            apply_scale_selection(&mut g, &mut sel, pivot, DVec3::splat(s), None, Some(l_loc)).unwrap();
            let new_spans = measure_world_spans_in_graph(&g, None, m, &[xw, yw, zw]).unwrap();
            let expect_x = target_opt.unwrap_or(orig_x * s.abs());
            assert!((new_spans[0].1 - new_spans[0].0 - expect_x).abs() < 1e-6);
            assert!((new_spans[1].1 - new_spans[1].0 - orig_y).abs() < 1e-6);
            assert!((new_spans[2].1 - new_spans[2].0 - orig_z).abs() < 1e-6);
            for pt in prev {
                let pv = DVec3::new(pt[0] as f64, pt[1] as f64, pt[2] as f64);
                assert!(g.vertices.values().any(|&v| v.distance(pv) < 1e-4));
            }
        }

        // 2. Marco Sketch Axes: escalado en plano XY a 0.5x dejando Z invariante
        let (mut g, mut sel) = make_box();
        let pivot = selection_centroid_local(&g, &sel).unwrap();
        let orig_spans = measure_world_spans_in_graph(&g, Some(&sel), m, &[xw, yw, zw]).unwrap();
        let m_w = r * DMat3::from_diagonal(DVec3::new(0.5, 0.5, 1.0)) * r.transpose();
        let l_loc = a_inv * m_w * a;
        let prev = preview_scale_selection_lines(&g, &sel, pivot, DVec3::new(0.5, 0.5, 1.0), None, Some(l_loc));
        apply_scale_selection(&mut g, &mut sel, pivot, DVec3::new(0.5, 0.5, 1.0), None, Some(l_loc)).unwrap();
        let new_spans = measure_world_spans_in_graph(&g, None, m, &[xw, yw, zw]).unwrap();
        assert!((new_spans[0].1 - new_spans[0].0 - (orig_spans[0].1 - orig_spans[0].0) * 0.5).abs() < 1e-6);
        assert!((new_spans[1].1 - new_spans[1].0 - (orig_spans[1].1 - orig_spans[1].0) * 0.5).abs() < 1e-6);
        assert!((new_spans[2].1 - new_spans[2].0 - (orig_spans[2].1 - orig_spans[2].0)).abs() < 1e-6);
        for pt in prev {
            let pv = DVec3::new(pt[0] as f64, pt[1] as f64, pt[2] as f64);
            assert!(g.vertices.values().any(|&v| v.distance(pv) < 1e-4));
        }
    }
}


#[cfg(test)]
mod slide_tests {
    use super::*;

    #[test]
    fn rotation_preserves_world_distance_on_scaled_and_mirrored_groups() {
        for x in [-2.0, 2.0] {
            let m = DMat3::from_diagonal(DVec3::new(x, 0.5, 1.0));
            let local = rotation_local(DVec3::Z, std::f64::consts::FRAC_PI_2, Some(m));
            assert!((m * local * DVec3::X - DVec3::Y * x).length() < 1e-9);
        }
    }

    #[test]
    fn slide_uses_each_rail_and_rejects_incomplete_or_invalid_paths() {
        let mut g = crate::faces::from_blender(
            vec![[0.,0.,0.], [2.,0.,0.], [3.,4.,0.], [0.,2.,0.]],
            vec![(0,1,false), (1,2,false), (2,3,false), (3,0,false)],
            vec![(vec![0,1,2,3], 2)],
        ).unwrap();
        let mut sel = SelectionSet::default();
        sel.edges.insert(0);
        assert_eq!(slide_rails(&g, &sel).len(), 2);
        assert!(apply_slide(&mut g, &mut sel, vec![(0,3)], 0.5).is_err());
        assert!(apply_slide(&mut g, &mut sel, vec![(0,2), (1,2)], 0.5).is_err());
        assert_eq!(g.vertices[&0], DVec3::ZERO);
        apply_slide(&mut g, &mut sel, vec![(0,3), (1,2)], 0.5).unwrap();
        assert!(g.vertices.values().any(|&p| p == DVec3::new(2.5,2.,0.)));
        assert!(g.vertices.values().any(|&p| p == DVec3::Y));
        assert_eq!(sel.edges.len(), 1);
        assert_eq!(g.get_face_material(1), 2);
        sel.clear();
        let a = *g.vertices.iter().find(|(_, p)| **p == DVec3::Y).unwrap().0;
        sel.vertices.insert(a);
        let b = slide_rails(&g, &sel)[0].1;
        let target = g.vertices[&a].lerp(g.vertices[&b], 0.25);
        apply_slide(&mut g, &mut sel, vec![(a,b)], 0.25).unwrap();
        assert!(g.vertices.values().any(|p| p.distance(target) < EPSILON));
    }
}
