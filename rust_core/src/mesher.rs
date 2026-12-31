use glam::{DVec2, DVec3};
use std::collections::BTreeMap;

use crate::topology::{
    canonical_cycle_signature, edge_flags, Face, FaceId, TopologicalGraph, VertexId, EPSILON,
};

#[derive(Debug, Clone, Copy)]
struct PolyNode {
    vid: VertexId,
    pos: DVec2,
}

/// Buffers planos completos para inyectar vértices, aristas (incluyendo diagonales HIDDEN), triángulos, materiales y UVs en Blender
pub struct MeshExportBuffers {
    pub verts: Vec<f32>,
    pub edges: Vec<u32>,
    pub edge_flags: Vec<i32>,
    pub loop_verts: Vec<u32>,
    pub loop_edges: Vec<u32>,
    pub face_ids: Vec<i32>,
    pub mat_indices: Vec<i32>,
    pub loop_uvs: Vec<f32>,
}

#[inline]
fn cross_2d(a: DVec2, b: DVec2) -> f64 {
    a.x * b.y - a.y * b.x
}

fn signed_ring_area(nodes: &[PolyNode]) -> f64 {
    let n = nodes.len();
    if n < 3 {
        return 0.0;
    }
    let mut sum = 0.0;
    for i in 0..n {
        sum += cross_2d(nodes[i].pos, nodes[(i + 1) % n].pos);
    }
    0.5 * sum
}

/// Comprueba si `p` cae dentro del cono angular interior definido en `b` por `a -> b -> c` (CCW)
fn in_cone(a: DVec2, b: DVec2, c: DVec2, p: DVec2) -> bool {
    let ab = b - a;
    let bc = c - b;
    let bp = p - b;
    let ap_b = b - p;
    if cross_2d(ab, bc) >= 0.0 {
        // Vértice convexo en b
        cross_2d(b - a, p - a) >= -1e-11 && cross_2d(c - b, p - b) >= -1e-11
    } else {
        // Vértice cóncavo (reflex) en b
        !(cross_2d(bp, ab) <= 1e-11 && cross_2d(ap_b, bc) <= 1e-11)
    }
}

/// Devuelve `true` si `p` está dentro o sobre el borde del triángulo CCW `(a, b, c)` (con holgura `tol`)
#[inline]
fn point_in_triangle(p: DVec2, a: DVec2, b: DVec2, c: DVec2, tol: f64) -> bool {
    let c1 = cross_2d(b - a, p - a);
    let c2 = cross_2d(c - b, p - b);
    let c3 = cross_2d(a - c, p - c);
    c1 >= -tol && c2 >= -tol && c3 >= -tol
}

/// Conecta un hueco CW al anillo exterior CCW mediante puente visible de Eberly (rayo +X desde el vértice más derecho)
fn splice_hole_into_ring(ring: &mut Vec<PolyNode>, hole: &[PolyNode]) {
    if hole.len() < 3 || ring.len() < 3 {
        return;
    }

    // 1. Encontrar el vértice más a la derecha del hueco (`M`)
    let mut hm = 0usize;
    for i in 1..hole.len() {
        if hole[i].pos.x > hole[hm].pos.x
            || ((hole[i].pos.x - hole[hm].pos.x).abs() <= 1e-12 && hole[i].pos.y < hole[hm].pos.y)
        {
            hm = i;
        }
    }
    let m_pt = hole[hm].pos;

    // 2. Lanzar rayo horizontal +X desde `m_pt` hacia las aristas del anillo actual
    let r_len = ring.len();
    let mut best_ix_x = f64::INFINITY;
    let mut best_edge_start: Option<usize> = None;

    for i in 0..r_len {
        let a = ring[i].pos;
        let b = ring[(i + 1) % r_len].pos;

        // Intervalo semiabierto en Y para evitar doble conteo en vértices a altura `m_pt.y`
        let straddles = (a.y <= m_pt.y && b.y > m_pt.y) || (b.y <= m_pt.y && a.y > m_pt.y);
        if !straddles {
            continue;
        }
        let ix_x = a.x + (m_pt.y - a.y) * (b.x - a.x) / (b.y - a.y);
        if ix_x >= m_pt.x - 1e-9 && ix_x < best_ix_x {
            best_ix_x = ix_x;
            best_edge_start = Some(i);
        }
    }

    let Some(e_idx) = best_edge_start else {
        return;
    };

    // Elegir como candidato inicial el extremo con mayor X de la arista intersectada
    let e_next = (e_idx + 1) % r_len;
    let mut cand_idx = if (ring[e_idx].pos.x - ring[e_next].pos.x).abs() <= 1e-12 {
        if (ring[e_idx].pos.y - m_pt.y).abs() <= (ring[e_next].pos.y - m_pt.y).abs() {
            e_idx
        } else {
            e_next
        }
    } else if ring[e_idx].pos.x > ring[e_next].pos.x {
        e_idx
    } else {
        e_next
    };

    let p0 = ring[cand_idx].pos;
    let ray_hit = DVec2::new(best_ix_x, m_pt.y);

    // 3. Si `m_pt` no coincide ya con `p0`, verificar si algún vértice reflex cae dentro de `(m_pt, ray_hit, p0)`
    if (p0 - m_pt).length_squared() > 1e-16 {
        // Ordenar el triángulo de visibilidad `(m_pt, ray_hit, p0)` en sentido CCW
        let (t_a, t_b, t_c) = if cross_2d(ray_hit - m_pt, p0 - m_pt) >= 0.0 {
            (m_pt, ray_hit, p0)
        } else {
            (m_pt, p0, ray_hit)
        };

        let mut min_tan = f64::INFINITY;
        let mut min_dist_sq = f64::INFINITY;

        for i in 0..r_len {
            let prev = ring[(i + r_len - 1) % r_len].pos;
            let curr = ring[i].pos;
            let next = ring[(i + 1) % r_len].pos;

            // Solo considerar vértices reflex (cóncavos) distintos de `m_pt`
            if cross_2d(curr - prev, next - curr) > 1e-11 {
                continue;
            }
            let diff = curr - m_pt;
            let dist_sq = diff.length_squared();
            if dist_sq <= 1e-16 || diff.x < -1e-11 {
                continue;
            }

            if point_in_triangle(curr, t_a, t_b, t_c, 1e-11)
                && in_cone(prev, curr, next, m_pt)
            {
                let tan_abs = (diff.y / diff.x.max(1e-12)).abs();
                if tan_abs < min_tan - 1e-12
                    || ((tan_abs - min_tan).abs() <= 1e-12 && dist_sq < min_dist_sq)
                {
                    min_tan = tan_abs;
                    min_dist_sq = dist_sq;
                    cand_idx = i;
                }
            }
        }
    }

    // Si existen copias duplicadas del mismo vértice puente en `ring`, elegir aquella cuyo cono mira hacia `m_pt`
    let target_vid = ring[cand_idx].vid;
    for i in 0..r_len {
        if ring[i].vid == target_vid {
            let prev = ring[(i + r_len - 1) % r_len].pos;
            let curr = ring[i].pos;
            let next = ring[(i + 1) % r_len].pos;
            if in_cone(prev, curr, next, m_pt) {
                cand_idx = i;
                break;
            }
        }
    }

    // 4. Insertar `M -> [resto del hueco CW] -> M -> P` justo después de `ring[cand_idx]`
    let mut merged = Vec::with_capacity(ring.len() + hole.len() + 2);
    merged.extend_from_slice(&ring[..=cand_idx]);
    for offset in 0..hole.len() {
        merged.push(hole[(hm + offset) % hole.len()]);
    }
    merged.push(hole[hm]);
    merged.push(ring[cand_idx]);
    if cand_idx + 1 < ring.len() {
        merged.extend_from_slice(&ring[(cand_idx + 1)..]);
    }
    *ring = merged;
}

/// Triangula una cara plana con 0 o más huecos devolviendo ternas `(VertexId, VertexId, VertexId)` orientadas según `face.normal`
pub fn triangulate_face(
    face: &Face,
    vertices_3d: &BTreeMap<VertexId, DVec3>,
) -> Vec<[VertexId; 3]> {
    let project = |vid: VertexId| -> PolyNode {
        let origin = face.normal * face.plane_d;
        let rel = vertices_3d[&vid] - origin;
        PolyNode {
            vid,
            pos: DVec2::new(rel.dot(face.basis_u), rel.dot(face.basis_v)),
        }
    };

    let mut ring: Vec<PolyNode> = face.outer_loop.iter().copied().map(project).collect();
    if ring.len() < 3 {
        return Vec::new();
    }
    if signed_ring_area(&ring) < 0.0 {
        ring.reverse();
    }

    if !face.holes.is_empty() {
        let mut hole_polys: Vec<(f64, Vec<PolyNode>)> = face
            .holes
            .iter()
            .filter_map(|h| {
                if h.len() < 3 {
                    return None;
                }
                let mut hn: Vec<PolyNode> = h.iter().copied().map(project).collect();
                if signed_ring_area(&hn) > 0.0 {
                    hn.reverse();
                }
                let max_x = hn
                    .iter()
                    .map(|n| n.pos.x)
                    .fold(f64::NEG_INFINITY, f64::max);
                Some((max_x, hn))
            })
            .collect();

        // Conectar primero los huecos cuyo borde derecho está más hacia +X
        hole_polys.sort_by(|a, b| b.0.total_cmp(&a.0));
        for (_, h_nodes) in hole_polys {
            splice_hole_into_ring(&mut ring, &h_nodes);
        }
    }

    ear_clip_ring(&mut ring)
}

fn collapse_degenerate_spikes(ring: &mut Vec<PolyNode>) {
    let mut changed = true;
    while changed && ring.len() >= 3 {
        changed = false;
        let n = ring.len();
        for i in 0..n {
            let prev = (i + n - 1) % n;
            let next = (i + 1) % n;
            if ring[i].vid == ring[next].vid {
                ring.remove(next);
                changed = true;
                break;
            }
            if ring[prev].vid == ring[next].vid {
                // Espiga nula `A -> B -> A`: eliminar `B` y una copia de `A`
                let hi = i.max(next);
                let lo = i.min(next);
                ring.remove(hi);
                ring.remove(lo);
                changed = true;
                break;
            }
        }
    }
}

fn ear_clip_ring(ring: &mut Vec<PolyNode>) -> Vec<[VertexId; 3]> {
    let mut tris = Vec::with_capacity(ring.len().saturating_sub(2));
    let max_iters = ring.len() * ring.len() + 16;
    let mut iter_count = 0usize;

    while ring.len() >= 3 && iter_count < max_iters {
        iter_count += 1;
        collapse_degenerate_spikes(ring);
        let n = ring.len();
        if n < 3 {
            break;
        }
        if n == 3 {
            if ring[0].vid != ring[1].vid
                && ring[1].vid != ring[2].vid
                && ring[2].vid != ring[0].vid
                && cross_2d(ring[1].pos - ring[0].pos, ring[2].pos - ring[0].pos).abs() > 1e-12
            {
                tris.push([ring[0].vid, ring[1].vid, ring[2].vid]);
            }
            break;
        }

        // Buscar la oreja válida con mejor factor de calidad (evita triángulos aguja)
        let mut best_ear: Option<(usize, f64)> = None;

        for tol in [1e-11, -1e-9] {
            for i in 0..n {
                let prev = ring[(i + n - 1) % n];
                let curr = ring[i];
                let next = ring[(i + 1) % n];

                if prev.vid == curr.vid || curr.vid == next.vid || next.vid == prev.vid {
                    continue;
                }

                let e1 = curr.pos - prev.pos;
                let e2 = next.pos - curr.pos;
                let e3 = prev.pos - next.pos;
                let area2 = cross_2d(e1, next.pos - prev.pos);
                if area2 <= 1e-12 {
                    continue;
                }

                if !in_cone(prev.pos, curr.pos, next.pos, (prev.pos + next.pos) * 0.5) {
                    continue;
                }

                let mut blocked = false;
                for (j, other) in ring.iter().enumerate() {
                    if j == i || j == (i + n - 1) % n || j == (i + 1) % n {
                        continue;
                    }
                    if other.vid == prev.vid || other.vid == curr.vid || other.vid == next.vid {
                        continue;
                    }
                    if point_in_triangle(other.pos, prev.pos, curr.pos, next.pos, tol) {
                        blocked = true;
                        break;
                    }
                }

                if !blocked {
                    let denom =
                        (e1.length_squared() + e2.length_squared() + e3.length_squared()).max(EPSILON);
                    let quality = area2 / denom;
                    if best_ear.map_or(true, |(_, bq)| quality > bq) {
                        best_ear = Some((i, quality));
                    }
                }
            }
            if best_ear.is_some() {
                break;
            }
        }

        if let Some((ear_idx, _)) = best_ear {
            let prev = ring[(ear_idx + n - 1) % n];
            let curr = ring[ear_idx];
            let next = ring[(ear_idx + 1) % n];
            tris.push([prev.vid, curr.vid, next.vid]);
            ring.remove(ear_idx);
        } else {
            // Salvaguarda numérica extrema para garantizar terminación finita
            break;
        }
    }

    tris
}

/// Intersección rayo-triángulo 3D (Möller–Trumbore en `f64`) para `t > 1e-5`
fn ray_hits_triangle_3d(orig: DVec3, dir: DVec3, a: DVec3, b: DVec3, c: DVec3) -> bool {
    let e1 = b - a;
    let e2 = c - a;
    let h = dir.cross(e2);
    let det = e1.dot(h);
    if det.abs() <= 1e-12 {
        return false;
    }
    let inv_det = 1.0 / det;
    let s = orig - a;
    let u = inv_det * s.dot(h);
    if !(0.0..=1.0).contains(&u) {
        return false;
    }
    let q = s.cross(e1);
    let v = inv_det * dir.dot(q);
    if v < 0.0 || u + v > 1.0 {
        return false;
    }
    let t = inv_det * e2.dot(q);
    t > 1e-5
}

/// Determina por paridad de rayos si `+face.normal` apunta hacia el interior de un volumen cerrado
/// (número impar de cruces -> invertir devanado para que todas las caras miren hacia afuera en Blender).
fn should_flip_face_winding(
    fid: FaceId,
    face: &Face,
    tris: &[[VertexId; 3]],
    all_faces_tris: &[(FaceId, &Face, Vec<[VertexId; 3]>)],
    vertices: &BTreeMap<VertexId, DVec3>,
) -> bool {
    if tris.is_empty() || all_faces_tris.len() < 4 {
        return false;
    }

    // Elegir el centroide del triángulo de mayor área de `face` (punto garantizado estrictamente interior)
    let mut best_center = None;
    let mut best_area_sq = 0.0;
    for &[va, vb, vc] in tris {
        let a = vertices[&va];
        let b = vertices[&vb];
        let c = vertices[&vc];
        let area_sq = (b - a).cross(c - a).length_squared();
        if area_sq > best_area_sq {
            best_area_sq = area_sq;
            best_center = Some((a + b + c) / 3.0);
        }
    }
    let Some(sample_pt) = best_center else {
        return false;
    };

    // Ligera inclinación determinista para evitar tocar aristas/costuras alineadas a ejes
    let ray_dir = (face.normal + face.basis_u * 0.00137 + face.basis_v * 0.00193).normalize();
    let ray_orig = sample_pt + face.normal * 1e-5;

    let mut hits = 0usize;
    for (other_fid, _other_face, other_tris) in all_faces_tris {
        if *other_fid == fid {
            continue;
        }
        for &[oa, ob, oc] in other_tris {
            if ray_hits_triangle_3d(ray_orig, ray_dir, vertices[&oa], vertices[&ob], vertices[&oc])
            {
                hits += 1;
            }
        }
    }

    hits % 2 == 1
}

/// Calcula para cada `FaceId` si `+face.normal` apunta hacia el interior del volumen cerrado (`auto_flip` geométrico puro)
pub fn compute_face_geometric_outward_flips(graph: &TopologicalGraph) -> BTreeMap<FaceId, bool> {
    let all_faces_tris: Vec<(FaceId, &Face, Vec<[VertexId; 3]>)> = graph
        .faces
        .iter()
        .map(|(&fid, face)| (fid, face, triangulate_face(face, &graph.vertices)))
        .collect();
    let mut out = BTreeMap::new();
    for (fid, face, tris) in &all_faces_tris {
        let auto_flip = should_flip_face_winding(*fid, face, tris, &all_faces_tris, &graph.vertices);
        out.insert(*fid, auto_flip);
    }
    out
}

/// Calcula para cada `FaceId` si su devanado exportado se invierte (`auto_flip ^ user_flip`)
pub fn compute_face_effective_flips(graph: &TopologicalGraph) -> BTreeMap<FaceId, bool> {
    let all_faces_tris: Vec<(FaceId, &Face, Vec<[VertexId; 3]>)> = graph
        .faces
        .iter()
        .map(|(&fid, face)| (fid, face, triangulate_face(face, &graph.vertices)))
        .collect();
    let mut out = BTreeMap::new();
    for (fid, face, tris) in &all_faces_tris {
        let auto_flip = should_flip_face_winding(*fid, face, tris, &all_faces_tris, &graph.vertices);
        let user_flip = graph
            .flipped_cycles
            .contains(&canonical_cycle_signature(&face.outer_loop));
        out.insert(*fid, auto_flip ^ user_flip);
    }
    out
}

/// Construye todos los buffers planos de vértices, aristas (reales + diagonales HIDDEN) y triángulos
pub fn build_blender_mesh_buffers(graph: &TopologicalGraph) -> MeshExportBuffers {
    let mut id_to_vidx: BTreeMap<VertexId, u32> = BTreeMap::new();
    let mut verts = Vec::with_capacity(graph.vertices.len() * 3);

    for (dense_idx, (&vid, &pos)) in graph.vertices.iter().enumerate() {
        id_to_vidx.insert(vid, dense_idx as u32);
        verts.push(pos.x as f32);
        verts.push(pos.y as f32);
        verts.push(pos.z as f32);
    }

    let mut edges = Vec::with_capacity(graph.edges.len() * 2);
    let mut flags = Vec::with_capacity(graph.edges.len());
    let mut pair_to_eidx: BTreeMap<(u32, u32), u32> = BTreeMap::new();

    let canon = |a: u32, b: u32| -> (u32, u32) {
        if a < b {
            (a, b)
        } else {
            (b, a)
        }
    };

    // 1. Insertar primero todas las aristas reales del grafo CAD
    for edge in graph.edges.values() {
        let i1 = id_to_vidx[&edge.v1];
        let i2 = id_to_vidx[&edge.v2];
        let e_idx = (flags.len()) as u32;
        edges.push(i1);
        edges.push(i2);
        flags.push(edge.flags);
        pair_to_eidx.insert(canon(i1, i2), e_idx);
    }

    // 2. Pre-triangular todas las caras y orientar sus normales hacia el exterior (+ inversión explícita del usuario)
    let all_faces_tris: Vec<(FaceId, &Face, Vec<[VertexId; 3]>)> = graph
        .faces
        .iter()
        .map(|(&fid, face)| (fid, face, triangulate_face(face, &graph.vertices)))
        .collect();

    let mut loop_verts = Vec::new();
    let mut loop_edges = Vec::new();
    let mut face_ids = Vec::new();
    let mut mat_indices = Vec::new();
    let mut loop_uvs = Vec::new();

    for (fid, face, tris) in &all_faces_tris {
        let auto_flip = should_flip_face_winding(*fid, face, tris, &all_faces_tris, &graph.vertices);
        let user_flip = graph
            .flipped_cycles
            .contains(&canonical_cycle_signature(&face.outer_loop));
        let flip = auto_flip ^ user_flip;
        let mat_idx = graph.get_face_material(*fid) as i32;
        let u_sign = if flip { -1.0 } else { 1.0 };

        for &[va, vb, vc] in tris {
            let ia = id_to_vidx[&va];
            let ib = id_to_vidx[&vb];
            let ic = id_to_vidx[&vc];
            if ia == ib || ib == ic || ic == ia {
                continue;
            }

            let tri_vids = if flip { [va, vc, vb] } else { [va, vb, vc] };
            let tri_v = if flip { [ia, ic, ib] } else { [ia, ib, ic] };
            let mut tri_e = [0u32; 3];
            for k in 0..3 {
                let u = tri_v[k];
                let v = tri_v[(k + 1) % 3];
                let key = canon(u, v);
                let e_idx = *pair_to_eidx.entry(key).or_insert_with(|| {
                    let idx = flags.len() as u32;
                    edges.push(u);
                    edges.push(v);
                    flags.push(edge_flags::HIDDEN);
                    idx
                });
                tri_e[k] = e_idx;
                let p3 = graph.vertices[&tri_vids[k]];
                loop_uvs.push((p3.dot(face.basis_u) * u_sign) as f32);
                loop_uvs.push(p3.dot(face.basis_v) as f32);
            }

            loop_verts.extend_from_slice(&tri_v);
            loop_edges.extend_from_slice(&tri_e);
            face_ids.push(*fid as i32);
            mat_indices.push(mat_idx);
        }
    }

    MeshExportBuffers {
        verts,
        edges,
        edge_flags: flags,
        loop_verts,
        loop_edges,
        face_ids,
        mat_indices,
        loop_uvs,
    }
}

pub(crate) fn normalized_planes(clip_planes: &[([f64; 3], [f64; 3])]) -> Vec<(DVec3, DVec3)> {
    clip_planes
        .iter()
        .filter_map(|&(pt, n)| {
            let nv = DVec3::from_array(n);
            (nv.length_squared() > 1e-12).then(|| (DVec3::from_array(pt), nv.normalize()))
        })
        .collect()
}

/// The selection must use the same clipping rule as the shaded mesh.
pub(crate) fn append_selection_triangle(
    output: &mut Vec<[f32; 3]>,
    triangle: [DVec3; 3],
    planes: &[(DVec3, DVec3)],
) {
    if planes.is_empty() {
        output.extend(triangle.map(|p| p.as_vec3().to_array()));
        return;
    }
    let mut poly: Vec<_> = triangle.into_iter().map(|pos| ClipPolyVert {
        pos, uv: DVec2::ZERO, next_edge_flag: edge_flags::HARD,
    }).collect();
    for &(pt, normal) in planes {
        poly = clip_convex_poly_by_plane(&poly, pt, normal);
        if poly.len() < 3 { return; }
    }
    for pair in poly[1..].windows(2) {
        let [a, b, c] = [poly[0].pos, pair[0].pos, pair[1].pos];
        if (b - a).cross(c - a).length_squared() > EPSILON.powi(4) {
            output.extend([a, b, c].map(|p| p.as_vec3().to_array()));
        }
    }
}

#[derive(Debug, Clone, Copy)]
struct ClipPolyVert {
    pos: DVec3,
    uv: DVec2,
    next_edge_flag: i32,
}

fn clip_convex_poly_by_plane(poly: &[ClipPolyVert], p_pt: DVec3, p_n: DVec3) -> Vec<ClipPolyVert> {
    let m = poly.len();
    if m < 3 || p_n.length_squared() < 0.5 {
        return poly.to_vec();
    }
    let n = p_n.normalize();
    let dists: Vec<f64> = poly.iter().map(|v| (v.pos - p_pt).dot(n)).collect();
    let tol = -1e-7;
    if dists.iter().all(|&d| d >= tol) {
        return poly.to_vec();
    }
    if dists.iter().all(|&d| d < tol) {
        return Vec::new();
    }

    let mut out = Vec::with_capacity(m + 2);
    for i in 0..m {
        let j = (i + 1) % m;
        let vi = poly[i];
        let vj = poly[j];
        let di = dists[i];
        let dj = dists[j];
        let in_i = di >= tol;
        let in_j = dj >= tol;

        if in_i && in_j {
            out.push(vi);
        } else if in_i && !in_j {
            out.push(vi);
            let denom = di - dj;
            let t = if denom.abs() > 1e-15 { (di / denom).clamp(0.0, 1.0) } else { 0.5 };
            let ix_pos = vi.pos + (vj.pos - vi.pos) * t;
            let ix_uv = vi.uv + (vj.uv - vi.uv) * t;
            out.push(ClipPolyVert {
                pos: ix_pos,
                uv: ix_uv,
                next_edge_flag: edge_flags::HARD,
            });
        } else if !in_i && in_j {
            let denom = di - dj;
            let t = if denom.abs() > 1e-15 { (di / denom).clamp(0.0, 1.0) } else { 0.5 };
            let ix_pos = vi.pos + (vj.pos - vi.pos) * t;
            let ix_uv = vi.uv + (vj.uv - vi.uv) * t;
            out.push(ClipPolyVert {
                pos: ix_pos,
                uv: ix_uv,
                next_edge_flag: vi.next_edge_flag,
            });
        }
    }

    let mut dedup: Vec<ClipPolyVert> = Vec::with_capacity(out.len());
    for v in out {
        if let Some(prev) = dedup.last_mut() {
            if prev.pos.distance_squared(v.pos) <= EPSILON * EPSILON {
                prev.next_edge_flag = v.next_edge_flag;
                continue;
            }
        }
        dedup.push(v);
    }
    if dedup.len() >= 2 && dedup[0].pos.distance_squared(dedup.last().unwrap().pos) <= EPSILON * EPSILON {
        dedup.pop();
    }
    if dedup.len() < 3 {
        Vec::new()
    } else {
        dedup
    }
}

/// Exporta buffers completos recortados de forma no destructiva contra planos de corte (`Section Plane`),
/// manteniendo intacto el `TopologicalGraph` y funcionando nativamente en Workbench, Cycles y motores propios.
pub fn build_blender_mesh_buffers_clipped(
    graph: &TopologicalGraph,
    clip_planes: &[([f64; 3], [f64; 3])],
) -> MeshExportBuffers {
    if clip_planes.is_empty() {
        return build_blender_mesh_buffers(graph);
    }

    let planes = normalized_planes(clip_planes);
    if planes.is_empty() {
        return build_blender_mesh_buffers(graph);
    }

    let all_faces_tris: Vec<(FaceId, &Face, Vec<[VertexId; 3]>)> = graph
        .faces
        .iter()
        .map(|(&fid, face)| (fid, face, triangulate_face(face, &graph.vertices)))
        .collect();

    let mut quant_to_vidx: BTreeMap<(i64, i64, i64), u32> = BTreeMap::new();
    let mut verts: Vec<f32> = Vec::new();
    let mut edges: Vec<u32> = Vec::new();
    let mut flags: Vec<i32> = Vec::new();
    let mut pair_to_eidx: BTreeMap<(u32, u32), u32> = BTreeMap::new();
    let mut loop_verts: Vec<u32> = Vec::new();
    let mut loop_edges: Vec<u32> = Vec::new();
    let mut face_ids: Vec<i32> = Vec::new();
    let mut mat_indices: Vec<i32> = Vec::new();
    let mut loop_uvs: Vec<f32> = Vec::new();

    let mut get_or_add_v = |p: DVec3| -> u32 {
        let q = (
            (p.x * 1_000_000.0).round() as i64,
            (p.y * 1_000_000.0).round() as i64,
            (p.z * 1_000_000.0).round() as i64,
        );
        *quant_to_vidx.entry(q).or_insert_with(|| {
            let idx = (verts.len() / 3) as u32;
            verts.push(p.x as f32);
            verts.push(p.y as f32);
            verts.push(p.z as f32);
            idx
        })
    };

    for (fid, face, tris) in &all_faces_tris {
        let auto_flip = should_flip_face_winding(*fid, face, tris, &all_faces_tris, &graph.vertices);
        let user_flip = graph
            .flipped_cycles
            .contains(&canonical_cycle_signature(&face.outer_loop));
        let flip = auto_flip ^ user_flip;
        let mat_idx = graph.get_face_material(*fid) as i32;
        let u_sign = if flip { -1.0 } else { 1.0 };

        for &[va, vb, vc] in tris {
            let vids = if flip { [va, vc, vb] } else { [va, vb, vc] };
            let mut poly = Vec::with_capacity(3);
            for k in 0..3 {
                let u_id = vids[k];
                let w_id = vids[(k + 1) % 3];
                let ek = if u_id < w_id { (u_id, w_id) } else { (w_id, u_id) };
                let ef = graph
                    .edge_lookup
                    .get(&ek)
                    .and_then(|eid| graph.edges.get(eid))
                    .map_or(edge_flags::HIDDEN, |e| e.flags);
                let p3 = graph.vertices[&u_id];
                poly.push(ClipPolyVert {
                    pos: p3,
                    uv: DVec2::new(p3.dot(face.basis_u) * u_sign, p3.dot(face.basis_v)),
                    next_edge_flag: ef,
                });
            }

            for &(p_pt, p_n) in &planes {
                poly = clip_convex_poly_by_plane(&poly, p_pt, p_n);
                if poly.len() < 3 {
                    break;
                }
            }
            let m = poly.len();
            if m < 3 {
                continue;
            }

            let poly_vidx: Vec<u32> = poly.iter().map(|cv| get_or_add_v(cv.pos)).collect();
            for t in 1..(m - 1) {
                let i0 = poly_vidx[0];
                let i1 = poly_vidx[t];
                let i2 = poly_vidx[t + 1];
                if i0 == i1 || i1 == i2 || i2 == i0 {
                    continue;
                }
                let efs = [
                    if t == 1 { poly[0].next_edge_flag } else { edge_flags::HIDDEN },
                    poly[t].next_edge_flag,
                    if t + 1 == m - 1 { poly[m - 1].next_edge_flag } else { edge_flags::HIDDEN },
                ];
                let tri_v = [i0, i1, i2];
                let mut tri_e = [0u32; 3];
                for k in 0..3 {
                    let a = tri_v[k];
                    let b = tri_v[(k + 1) % 3];
                    let key = if a < b { (a, b) } else { (b, a) };
                    let ef_k = efs[k];
                    let e_idx = match pair_to_eidx.get(&key) {
                        Some(&existing) => {
                            if ef_k == edge_flags::HARD {
                                flags[existing as usize] = edge_flags::HARD;
                            } else if ef_k == edge_flags::SOFT && flags[existing as usize] == edge_flags::HIDDEN {
                                flags[existing as usize] = edge_flags::SOFT;
                            }
                            existing
                        }
                        None => {
                            let idx = flags.len() as u32;
                            edges.push(a);
                            edges.push(b);
                            flags.push(ef_k);
                            pair_to_eidx.insert(key, idx);
                            idx
                        }
                    };
                    tri_e[k] = e_idx;
                }
                loop_verts.extend_from_slice(&tri_v);
                loop_edges.extend_from_slice(&tri_e);
                for &cv in &[poly[0], poly[t], poly[t + 1]] {
                    loop_uvs.push(cv.uv.x as f32);
                    loop_uvs.push(cv.uv.y as f32);
                }
                face_ids.push(*fid as i32);
                mat_indices.push(mat_idx);
            }
        }
    }

    // Loose edges do not appear in any triangle. Clip them separately.
    for edge in graph.edges.values().filter(|e| e.adjacent_faces.is_empty()) {
        if let Some((a, b)) = clip_segment_by_planes(
            graph.vertices[&edge.v1], graph.vertices[&edge.v2], &planes,
        ) {
            let (u, v) = (get_or_add_v(a), get_or_add_v(b));
            let key = (u.min(v), u.max(v));
            if u != v && !pair_to_eidx.contains_key(&key) {
                pair_to_eidx.insert(key, flags.len() as u32);
                edges.extend([u, v]);
                flags.push(edge.flags);
            }
        }
    }

    MeshExportBuffers {
        verts,
        edges,
        edge_flags: flags,
        loop_verts,
        loop_edges,
        face_ids,
        mat_indices,
        loop_uvs,
    }
}

pub(crate) fn clip_segment_by_planes(mut a: DVec3, mut b: DVec3, planes: &[(DVec3, DVec3)]) -> Option<(DVec3, DVec3)> {
    for &(pt, n) in planes {
        let da = (a - pt).dot(n);
        let db = (b - pt).dot(n);
        if da < -1e-7 && db < -1e-7 {
            return None;
        }
        if da < -1e-7 && db >= -1e-7 {
            let t = (da / (da - db)).clamp(0.0, 1.0);
            a = a + (b - a) * t;
        } else if da >= -1e-7 && db < -1e-7 {
            let t = (da / (da - db)).clamp(0.0, 1.0);
            b = a + (b - a) * t;
        }
    }
    (a.distance_squared(b) > EPSILON * EPSILON).then_some((a, b))
}

/// Extrae los segmentos exactos `f64` donde el plano `(plane_pt, plane_normal)` secciona las caras del grafo
/// (usado tanto para resaltar la línea de corte en vivo como para `Create Group from Slice`).
pub fn slice_graph_by_plane(
    graph: &TopologicalGraph,
    plane_pt: DVec3,
    plane_normal: DVec3,
) -> Vec<([f64; 3], [f64; 3])> {
    let n = plane_normal.normalize_or_zero();
    if n.length_squared() < 0.5 {
        return Vec::new();
    }
    let mut segments: Vec<([f64; 3], [f64; 3])> = Vec::new();

    for face in graph.faces.values() {
        if face.normal.dot(n).abs() > 1.0 - 1e-6 {
            continue;
        }
        for [va, vb, vc] in triangulate_face(face, &graph.vertices) {
            let pts = [graph.vertices[&va], graph.vertices[&vb], graph.vertices[&vc]];
            let ds = [
                (pts[0] - plane_pt).dot(n),
                (pts[1] - plane_pt).dot(n),
                (pts[2] - plane_pt).dot(n),
            ];
            let mut hits: Vec<DVec3> = Vec::with_capacity(3);
            for k in 0..3 {
                let m = (k + 1) % 3;
                let dk = ds[k];
                let dm = ds[m];
                if dk.abs() <= 1e-7 {
                    if !hits.iter().any(|h| h.distance_squared(pts[k]) <= EPSILON * EPSILON) {
                        hits.push(pts[k]);
                    }
                } else if (dk > 1e-7 && dm < -1e-7) || (dk < -1e-7 && dm > 1e-7) {
                    let t = (dk / (dk - dm)).clamp(0.0, 1.0);
                    let ix = pts[k] + (pts[m] - pts[k]) * t;
                    if !hits.iter().any(|h| h.distance_squared(ix) <= EPSILON * EPSILON) {
                        hits.push(ix);
                    }
                }
            }
            if hits.len() >= 2 && hits[0].distance_squared(hits[1]) > EPSILON * EPSILON {
                segments.push((hits[0].to_array(), hits[1].to_array()));
            }
        }
    }
    segments
}

/// Recorta los cables CAD visibles (`HARD`) y calcula las líneas de sección activas para el overlay `POST_VIEW`.
pub fn clip_cad_wires_and_section_cuts(
    graph: &TopologicalGraph,
    clip_planes: &[([f64; 3], [f64; 3])],
) -> (Vec<[f32; 3]>, Vec<[f32; 3]>) {
    let planes = normalized_planes(clip_planes);

    let mut wires = Vec::new();
    for edge in graph.edges.values() {
        if edge.flags != edge_flags::HARD {
            continue;
        }
        let a = graph.vertices[&edge.v1];
        let b = graph.vertices[&edge.v2];
        if planes.is_empty() {
            wires.push(a.as_vec3().to_array());
            wires.push(b.as_vec3().to_array());
        } else if let Some((ca, cb)) = clip_segment_by_planes(a, b, &planes) {
            wires.push(ca.as_vec3().to_array());
            wires.push(cb.as_vec3().to_array());
        }
    }

    let mut cuts = Vec::new();
    for (idx, &(pt, n)) in planes.iter().enumerate() {
        let other_planes: Vec<(DVec3, DVec3)> = planes
            .iter()
            .enumerate()
            .filter_map(|(j, &pl)| (j != idx).then_some(pl))
            .collect();
        for (sa, sb) in slice_graph_by_plane(graph, pt, n) {
            let a = DVec3::from_array(sa);
            let b = DVec3::from_array(sb);
            if other_planes.is_empty() {
                cuts.push(a.as_vec3().to_array());
                cuts.push(b.as_vec3().to_array());
            } else if let Some((ca, cb)) = clip_segment_by_planes(a, b, &other_planes) {
                cuts.push(ca.as_vec3().to_array());
                cuts.push(cb.as_vec3().to_array());
            }
        }
    }

    (wires, cuts)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn loose_edges_and_selected_triangles_follow_two_planes() {
        let mut graph = TopologicalGraph::new();
        graph.add_sticky_segment(-DVec3::X, DVec3::X * 3.);
        graph.add_sticky_segment(-DVec3::X, -DVec3::X * 2.);
        let planes = [([0.; 3], [1., 0., 0.]), ([1., 0., 0.], [-1., 0., 0.])];
        let mesh = build_blender_mesh_buffers_clipped(&graph, &planes);
        assert_eq!(mesh.edges.len(), 2);
        assert_eq!(mesh.edge_flags, vec![edge_flags::HARD]);
        assert_eq!(mesh.verts.len(), 6);
        assert!(mesh.verts.chunks_exact(3).all(|p| (0.0..=1.0).contains(&p[0])));
        let mut points = Vec::new();
        append_selection_triangle(&mut points, [-DVec3::X, DVec3::X * 3., DVec3::Y],
                                  &normalized_planes(&planes));
        assert!(!points.is_empty());
        assert!(points.iter().all(|p| (0.0..=1.0).contains(&p[0])));
        assert_eq!(graph.edges.len(), 2);
    }

    fn add_rect_xy(g: &mut TopologicalGraph, x0: f64, y0: f64, x1: f64, y1: f64) {
        g.add_sticky_segment(DVec3::new(x0, y0, 0.0), DVec3::new(x1, y0, 0.0));
        g.add_sticky_segment(DVec3::new(x1, y0, 0.0), DVec3::new(x1, y1, 0.0));
        g.add_sticky_segment(DVec3::new(x1, y1, 0.0), DVec3::new(x0, y1, 0.0));
        g.add_sticky_segment(DVec3::new(x0, y1, 0.0), DVec3::new(x0, y0, 0.0));
    }

    fn compute_mesh_total_area(buf: &MeshExportBuffers) -> f64 {
        let get_v = |idx: u32| -> DVec3 {
            let base = (idx as usize) * 3;
            DVec3::new(
                buf.verts[base] as f64,
                buf.verts[base + 1] as f64,
                buf.verts[base + 2] as f64,
            )
        };
        let mut area = 0.0;
        for tri in buf.loop_verts.chunks_exact(3) {
            let a = get_v(tri[0]);
            let b = get_v(tri[1]);
            let c = get_v(tri[2]);
            area += 0.5 * (b - a).cross(c - a).length();
        }
        area
    }

    #[test]
    fn test_quad_triangulation_marks_diagonal_as_hidden() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0.0, 0.0, 4.0, 3.0);

        let buf = build_blender_mesh_buffers(&g);
        // 4 aristas reales HARD + 1 diagonal HIDDEN = 5 aristas, 2 triángulos
        assert_eq!(buf.face_ids.len(), 2);
        assert_eq!(buf.edge_flags.len(), 5);
        assert_eq!(
            buf.edge_flags.iter().filter(|&&f| f == edge_flags::HARD).count(),
            4
        );
        assert_eq!(
            buf.edge_flags
                .iter()
                .filter(|&&f| f == edge_flags::HIDDEN)
                .count(),
            1
        );
        assert!((compute_mesh_total_area(&buf) - 12.0).abs() < 1e-4);
        assert_eq!(buf.mat_indices.len(), 2);
        assert_eq!(buf.loop_uvs.len(), 12);
    }

    #[test]
    fn test_skm8_materials_inheritance_and_section_plane_clipping() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0.0, 0.0, 4.0, 3.0);
        let fid0 = *g.faces.keys().next().unwrap();
        g.set_face_material(fid0, 3);
        assert_eq!(g.get_face_material(fid0), 3);

        // Dividir la cara pintada por la mitad en X = 2.0 -> ambas sub-caras deben heredar automáticamente `mat_idx == 3`!
        g.add_sticky_segment(DVec3::new(2.0, 0.0, 0.0), DVec3::new(2.0, 3.0, 0.0));
        assert_eq!(g.faces.len(), 2);
        for &fid in g.faces.keys() {
            assert_eq!(g.get_face_material(fid), 3, "Las caras divididas deben heredar el material 3");
        }

        let full_buf = build_blender_mesh_buffers(&g);
        assert!(full_buf.mat_indices.iter().all(|&m| m == 3));
        assert_eq!(full_buf.loop_uvs.len(), full_buf.loop_verts.len() * 2);

        // Recortar con un Section Plane en X = 1.0 con normal +X (conserva X in [1.0, 4.0], área = 3.0 * 3.0 = 9.0)
        let clipped = build_blender_mesh_buffers_clipped(&g, &[([1.0, 0.0, 0.0], [1.0, 0.0, 0.0])]);
        assert!((compute_mesh_total_area(&clipped) - 9.0).abs() < 1e-4);
        assert!(clipped.mat_indices.iter().all(|&m| m == 3));

        // Extraer línea de corte 2D (`slice_graph_by_plane`) en X = 1.0 -> cruza el rectángulo de Y=0 a Y=3
        let slice_segs = slice_graph_by_plane(&g, DVec3::new(1.0, 0.0, 0.0), DVec3::X);
        assert!(!slice_segs.is_empty());
        let total_slice_len: f64 = slice_segs
            .iter()
            .map(|&(a, b)| DVec3::from_array(a).distance(DVec3::from_array(b)))
            .sum();
        assert!((total_slice_len - 3.0).abs() < 1e-4);
    }

    #[test]
    fn test_facade_with_multiple_window_holes_triangulates_exact_area() {
        let mut g = TopologicalGraph::new();
        // Fachada 10x6 (área 60) con dos ventanas: [1,3]x[2,4] (área 4) y [6,8]x[1,4] (área 6)
        add_rect_xy(&mut g, 0.0, 0.0, 10.0, 6.0);
        add_rect_xy(&mut g, 1.0, 2.0, 3.0, 4.0);
        add_rect_xy(&mut g, 6.0, 1.0, 8.0, 4.0);

        assert_eq!(g.faces.len(), 3); // 1 muro perforado + 2 paños de ventana
        let wall = g.faces.values().find(|f| f.holes.len() == 2).expect("muro con 2 huecos");
        let wall_tris = triangulate_face(wall, &g.vertices);
        let mut wall_area = 0.0;
        for [va, vb, vc] in wall_tris {
            let a = g.vertices[&va];
            let b = g.vertices[&vb];
            let c = g.vertices[&vc];
            wall_area += 0.5 * (b - a).cross(c - a).length();
        }
        // Área neta del muro perforado debe ser exactamente 60 - 4 - 6 = 50
        assert!((wall_area - 50.0).abs() < 1e-6, "wall_area={wall_area}");

        // Área total sumando muro (50) + ventana1 (4) + ventana2 (6) = 60 sin solapamiento
        let buf = build_blender_mesh_buffers(&g);
        assert!((compute_mesh_total_area(&buf) - 60.0).abs() < 1e-3);
    }

    #[test]
    fn test_extruded_box_orients_all_six_face_normals_outward() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0.0, 0.0, 4.0, 3.0);
        let f_id = *g.faces.keys().next().unwrap();
        crate::operations::push_pull_face(&mut g, f_id, 2.5).unwrap();

        let buf = build_blender_mesh_buffers(&g);
        assert_eq!(buf.face_ids.len(), 12);
        let box_center = DVec3::new(2.0, 1.5, 1.25);

        let get_v = |idx: u32| -> DVec3 {
            let base = (idx as usize) * 3;
            DVec3::new(
                buf.verts[base] as f64,
                buf.verts[base + 1] as f64,
                buf.verts[base + 2] as f64,
            )
        };

        for tri in buf.loop_verts.chunks_exact(3) {
            let a = get_v(tri[0]);
            let b = get_v(tri[1]);
            let c = get_v(tri[2]);
            let tri_n = (b - a).cross(c - a).normalize();
            let tri_center = (a + b + c) / 3.0;
            assert!(
                tri_n.dot(tri_center - box_center) > 0.1,
                "Normal de triángulo apunta hacia adentro: n={tri_n:?}, center={tri_center:?}"
            );
        }
    }
}
