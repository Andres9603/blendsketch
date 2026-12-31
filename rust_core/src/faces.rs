use glam::{DVec2, DVec3};
use std::collections::{BTreeMap, BTreeSet};

use crate::topology::{
    canonical_cycle_signature, EdgeId, Face, FaceId, TopologicalGraph, VertexId, EPSILON,
};

/// Tolerancia de coplanaridad: 10 micras
const PLANE_EPS: f64 = 1e-5;
/// Área mínima para aceptar un ciclo plano (evita astillas numéricas degeneradas)
const MIN_FACE_AREA: f64 = 1e-8;

#[derive(Debug, Clone)]
struct PlaneCluster {
    normal: DVec3,
    d: f64,
    basis_u: DVec3,
    basis_v: DVec3,
}

impl PlaneCluster {
    fn from_normal_and_point(raw_normal: DVec3, pt: DVec3) -> Option<Self> {
        let len = raw_normal.length();
        if len <= 1e-9 {
            return None;
        }
        let mut n = raw_normal / len;
        // Orientación canónica determinista (preferimos +Z para pisos, +Y o +X para muros)
        if n.z < -1e-4
            || (n.z.abs() <= 1e-4 && n.y < -1e-4)
            || (n.z.abs() <= 1e-4 && n.y.abs() <= 1e-4 && n.x < 0.0)
        {
            n = -n;
        }
        let d = n.dot(pt);

        // Construir base ortonormal (basis_u x basis_v == n)
        let ref_axis = if n.z.abs() < 0.9 { DVec3::Z } else { DVec3::X };
        let basis_u = ref_axis.cross(n).normalize();
        let basis_v = n.cross(basis_u).normalize();

        Some(Self {
            normal: n,
            d,
            basis_u,
            basis_v,
        })
    }

    #[inline]
    fn project_2d(&self, p: DVec3) -> DVec2 {
        let origin = self.normal * self.d;
        let rel = p - origin;
        DVec2::new(rel.dot(self.basis_u), rel.dot(self.basis_v))
    }

    #[inline]
    fn contains_point(&self, p: DVec3) -> bool {
        (self.normal.dot(p) - self.d).abs() <= PLANE_EPS
    }

    fn matches(&self, other: &Self) -> bool {
        let dot = self.normal.dot(other.normal);
        if dot.abs() < 1.0 - 1e-7 {
            return false;
        }
        let aligned_d = if dot >= 0.0 { other.d } else { -other.d };
        (self.d - aligned_d).abs() <= PLANE_EPS
    }
}

/// Región elemental plana (antes de filtrar por `void_cycles`), usada por el motor booleano XOR de Push/Pull
#[derive(Debug, Clone)]
pub struct RawPlanarRegion {
    pub is_island: bool,
    pub normal: DVec3,
    pub plane_d: f64,
    pub basis_u: DVec3,
    pub basis_v: DVec3,
    pub outer_loop: Vec<VertexId>,
    pub holes: Vec<Vec<VertexId>>,
}

/// Extrae todas las regiones planas cerradas elementales del grafo (sin aplicar `void_cycles`)
pub fn compute_raw_planar_regions(graph: &TopologicalGraph) -> Vec<RawPlanarRegion> {
    if graph.edges.len() < 3 || graph.vertices.len() < 3 {
        return Vec::new();
    }

    let mut vert_adj: BTreeMap<VertexId, Vec<(VertexId, EdgeId)>> = BTreeMap::new();
    for (&eid, edge) in &graph.edges {
        vert_adj.entry(edge.v1).or_default().push((edge.v2, eid));
        vert_adj.entry(edge.v2).or_default().push((edge.v1, eid));
    }

    let mut planes: Vec<PlaneCluster> = Vec::new();
    for (&vid, neighbors) in &vert_adj {
        if neighbors.len() < 2 {
            continue;
        }
        let p0 = graph.vertices[&vid];
        for i in 0..neighbors.len() {
            let d1 = (graph.vertices[&neighbors[i].0] - p0).normalize_or_zero();
            if d1.length_squared() < 0.5 {
                continue;
            }
            for j in (i + 1)..neighbors.len() {
                let d2 = (graph.vertices[&neighbors[j].0] - p0).normalize_or_zero();
                if d2.length_squared() < 0.5 {
                    continue;
                }
                let cross = d1.cross(d2);
                if cross.length_squared() <= 1e-8 {
                    continue;
                }
                if let Some(candidate) = PlaneCluster::from_normal_and_point(cross, p0) {
                    if !planes.iter().any(|existing| existing.matches(&candidate)) {
                        planes.push(candidate);
                    }
                }
            }
        }
    }

    let mut seen_signatures: BTreeSet<Vec<VertexId>> = BTreeSet::new();
    let mut regions = Vec::new();

    for plane in &planes {
        let coplanar_edges: Vec<(EdgeId, VertexId, VertexId)> = graph
            .edges
            .iter()
            .filter_map(|(&eid, e)| {
                let p1 = graph.vertices[&e.v1];
                let p2 = graph.vertices[&e.v2];
                if plane.contains_point(p1) && plane.contains_point(p2) {
                    Some((eid, e.v1, e.v2))
                } else {
                    None
                }
            })
            .collect();

        if coplanar_edges.len() < 3 {
            continue;
        }

        let extracted = extract_planar_faces_on_plane(plane, &coplanar_edges, &graph.vertices);
        for (outer_loop, holes, is_island) in extracted {
            let sig = canonical_cycle_signature(&outer_loop);
            if !seen_signatures.insert(sig) {
                continue;
            }
            regions.push(RawPlanarRegion {
                is_island,
                normal: plane.normal,
                plane_d: plane.d,
                basis_u: plane.basis_u,
                basis_v: plane.basis_v,
                outer_loop,
                holes,
            });
        }
    }

    regions
}

/// Reconstruye todas las caras planas cerradas, clasifica huecos interiores, actualiza `adjacent_faces`
/// y preserva/hereda automáticamente los materiales por cara (`face_materials`) cuando una cara se divide.
pub fn rebuild_faces(graph: &mut TopologicalGraph) {
    struct PrevPaintedPatch {
        normal: DVec3,
        plane_d: f64,
        basis_u: DVec3,
        basis_v: DVec3,
        outer_2d: Vec<DVec2>,
        holes_2d: Vec<Vec<DVec2>>,
        mat_idx: u16,
    }

    let point_in_vec_ring_2d = |pt: DVec2, ring: &[DVec2]| -> bool {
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
    };

    let mut prev_painted: Vec<PrevPaintedPatch> = Vec::new();
    if !graph.face_materials.is_empty() && !graph.faces.is_empty() {
        for f in graph.faces.values() {
            let sig = canonical_cycle_signature(&f.outer_loop);
            let mat = graph.face_materials.get(&sig).copied().unwrap_or(0);
            if mat == 0 {
                continue;
            }
            if !f.outer_loop.iter().all(|v| graph.vertices.contains_key(v)) {
                continue;
            }
            let orig = f.normal * f.plane_d;
            let proj = |vid: VertexId| -> DVec2 {
                let rel = graph.vertices[&vid] - orig;
                DVec2::new(rel.dot(f.basis_u), rel.dot(f.basis_v))
            };
            let outer_2d: Vec<DVec2> = f.outer_loop.iter().copied().map(proj).collect();
            let holes_2d: Vec<Vec<DVec2>> = f
                .holes
                .iter()
                .filter(|h| h.iter().all(|v| graph.vertices.contains_key(v)))
                .map(|h| h.iter().copied().map(proj).collect())
                .collect();
            prev_painted.push(PrevPaintedPatch {
                normal: f.normal,
                plane_d: f.plane_d,
                basis_u: f.basis_u,
                basis_v: f.basis_v,
                outer_2d,
                holes_2d,
                mat_idx: mat,
            });
        }
    }

    graph.faces.clear();
    for edge in graph.edges.values_mut() {
        edge.adjacent_faces.clear();
    }

    let raw_regions = compute_raw_planar_regions(graph);
    let mut next_face_id: FaceId = 1;

    for reg in raw_regions {
        let sig = canonical_cycle_signature(&reg.outer_loop);
        if graph.void_cycles.contains(&sig) {
            continue;
        }

        let fid = next_face_id;
        next_face_id += 1;

        register_loop_face_adjacency(graph, &reg.outer_loop, fid);
        for hole in &reg.holes {
            register_loop_face_adjacency(graph, hole, fid);
        }

        graph.faces.insert(
            fid,
            Face {
                id: fid,
                normal: reg.normal,
                plane_d: reg.plane_d,
                basis_u: reg.basis_u,
                basis_v: reg.basis_v,
                outer_loop: reg.outer_loop,
                holes: reg.holes,
            },
        );
    }

    if !prev_painted.is_empty() {
        let mut inherited: Vec<(Vec<VertexId>, u16)> = Vec::new();
        for f in graph.faces.values() {
            let sig = canonical_cycle_signature(&f.outer_loop);
            if graph.face_materials.contains_key(&sig) {
                continue;
            }
            let tris = crate::mesher::triangulate_face(f, &graph.vertices);
            let sample = if let Some(&[va, vb, vc]) = tris.first() {
                (graph.vertices[&va] + graph.vertices[&vb] + graph.vertices[&vc]) / 3.0
            } else {
                continue;
            };
            for pp in &prev_painted {
                if pp.normal.dot(f.normal).abs() < 1.0 - 1e-5 {
                    continue;
                }
                if (pp.normal.dot(sample) - pp.plane_d).abs() > 2e-4 {
                    continue;
                }
                let rel = sample - pp.normal * pp.plane_d;
                let p2 = DVec2::new(rel.dot(pp.basis_u), rel.dot(pp.basis_v));
                if point_in_vec_ring_2d(p2, &pp.outer_2d)
                    && !pp.holes_2d.iter().any(|h| point_in_vec_ring_2d(p2, h))
                {
                    inherited.push((sig, pp.mat_idx));
                    break;
                }
            }
        }
        for (sig, mat) in inherited {
            graph.face_materials.insert(sig, mat);
        }
    }

    if !graph.face_materials.is_empty() {
        graph
            .face_materials
            .retain(|sig, &mut m| m > 0 && sig.iter().all(|v| graph.vertices.contains_key(v)));
    }
}

fn register_loop_face_adjacency(graph: &mut TopologicalGraph, loop_verts: &[VertexId], fid: FaceId) {
    let n = loop_verts.len();
    if n < 3 {
        return;
    }
    for i in 0..n {
        let a = loop_verts[i];
        let b = loop_verts[(i + 1) % n];
        let key = if a < b { (a, b) } else { (b, a) };
        if let Some(&eid) = graph.edge_lookup.get(&key) {
            if let Some(edge) = graph.edges.get_mut(&eid) {
                if !edge.adjacent_faces.contains(&fid) {
                    edge.adjacent_faces.push(fid);
                }
            }
        }
    }
}

#[derive(Debug, Clone)]
struct ComponentCycles {
    /// Ciclos interiores acotados orientados CCW (`area > 0`)
    interior_faces: Vec<(Vec<VertexId>, f64)>,
    /// Contorno exterior envolvente del componente orientado CW (`area < 0`), usado si es isla/hueco
    outer_cw_contour: Option<(Vec<VertexId>, f64)>,
}

/// Extrae `(outer_loop_ccw, Vec<hole_loop_cw>)` sobre un plano 2D proyectado
fn extract_planar_faces_on_plane(
    plane: &PlaneCluster,
    coplanar_edges: &[(EdgeId, VertexId, VertexId)],
    vertices_3d: &BTreeMap<VertexId, DVec3>,
) -> Vec<(Vec<VertexId>, Vec<Vec<VertexId>>, bool)> {
    // 1. Podar aristas puente (incluye todas las ramas abiertas de grado 1 y conexiones sueltas)
    let cycle_edges = filter_non_bridge_edges(coplanar_edges);
    if cycle_edges.len() < 3 {
        return Vec::new();
    }

    // 2. Proyectar coordenadas 2D de los vértices participantes
    let mut coords_2d: BTreeMap<VertexId, DVec2> = BTreeMap::new();
    for &(_, u, v) in &cycle_edges {
        coords_2d
            .entry(u)
            .or_insert_with(|| plane.project_2d(vertices_3d[&u]));
        coords_2d
            .entry(v)
            .or_insert_with(|| plane.project_2d(vertices_3d[&v]));
    }

    // 3. Agrupar en componentes conexos sobre el subgrafo sin puentes
    let components = split_connected_components(&cycle_edges);
    let mut comp_cycles_list: Vec<ComponentCycles> = Vec::with_capacity(components.len());

    for comp_edges in &components {
        if comp_edges.len() < 3 {
            continue;
        }
        let raw_loops = walk_dcel_elementary_loops(comp_edges, &coords_2d);
        let mut interior_faces = Vec::new();
        let mut outer_cw_contour: Option<(Vec<VertexId>, f64)> = None;

        for loop_verts in raw_loops {
            if loop_verts.len() < 3 {
                continue;
            }
            let area = signed_area_2d(&loop_verts, &coords_2d);
            if area > MIN_FACE_AREA {
                interior_faces.push((loop_verts, area));
            } else if area < -MIN_FACE_AREA {
                // El contorno exterior envolvente del componente es el ciclo CW de mayor |área|
                let abs_area = area.abs();
                if outer_cw_contour
                    .as_ref()
                    .map_or(true, |(_, best_abs)| abs_area > *best_abs)
                {
                    outer_cw_contour = Some((loop_verts, abs_area));
                }
            }
        }

        if !interior_faces.is_empty() {
            comp_cycles_list.push(ComponentCycles {
                interior_faces,
                outer_cw_contour,
            });
        }
    }

    // 4. Aplanar todas las caras interiores candidatas y asignar huecos cuando un componente
    //    flota estrictamente dentro de una cara interior de otro componente.
    let mut all_faces: Vec<(usize, Vec<VertexId>, f64, Vec<Vec<VertexId>>)> = Vec::new();
    for (comp_idx, comp) in comp_cycles_list.iter().enumerate() {
        for (face_loop, area) in &comp.interior_faces {
            all_faces.push((comp_idx, face_loop.clone(), *area, Vec::new()));
        }
    }

    // Para cada componente isla con contorno exterior CW, buscar la cara interior de MENOR área
    // (su contenedor directo inmediato) que contenga un punto de esa isla.
    let mut nested = BTreeSet::new();
    for (island_comp_idx, comp) in comp_cycles_list.iter().enumerate() {
        let Some((cw_hole_loop, island_area)) = &comp.outer_cw_contour else {
            continue;
        };
        // Tomar un vértice del contorno de la isla que no toque el borde del contenedor
        let sample_pt = coords_2d[&cw_hole_loop[0]];

        let mut best_parent_idx: Option<usize> = None;
        let mut best_parent_area = f64::INFINITY;

        for (f_idx, (f_comp_idx, f_outer, f_area, _)) in all_faces.iter().enumerate() {
            if *f_comp_idx == island_comp_idx || *f_area <= *island_area + MIN_FACE_AREA {
                continue;
            }
            if point_strictly_in_polygon_2d(sample_pt, f_outer, &coords_2d) && *f_area < best_parent_area {
                best_parent_area = *f_area;
                best_parent_idx = Some(f_idx);
            }
        }

        if let Some(parent_idx) = best_parent_idx {
            nested.insert(island_comp_idx);
            all_faces[parent_idx].3.push(cw_hole_loop.clone());
        }
    }

    all_faces
        .into_iter()
        .map(|(idx, outer, _, holes)| (outer, holes, nested.contains(&idx)))
        .collect()
}

/// Algoritmo DFS de Tarjan para descartar aristas puente (toda arista restante pertenece a >= 1 ciclo simple)
fn filter_non_bridge_edges(
    edges: &[(EdgeId, VertexId, VertexId)],
) -> Vec<(EdgeId, VertexId, VertexId)> {
    let mut adj: BTreeMap<VertexId, Vec<(VertexId, usize)>> = BTreeMap::new();
    for (idx, &(_, u, v)) in edges.iter().enumerate() {
        adj.entry(u).or_default().push((v, idx));
        adj.entry(v).or_default().push((u, idx));
    }

    let mut disc: BTreeMap<VertexId, u32> = BTreeMap::new();
    let mut low: BTreeMap<VertexId, u32> = BTreeMap::new();
    let mut is_bridge = vec![false; edges.len()];
    let mut timer: u32 = 0;

    #[allow(clippy::too_many_arguments)]
    fn dfs(
        u: VertexId,
        parent_edge: Option<usize>,
        adj: &BTreeMap<VertexId, Vec<(VertexId, usize)>>,
        disc: &mut BTreeMap<VertexId, u32>,
        low: &mut BTreeMap<VertexId, u32>,
        is_bridge: &mut [bool],
        timer: &mut u32,
    ) {
        *timer += 1;
        disc.insert(u, *timer);
        low.insert(u, *timer);

        if let Some(neighbors) = adj.get(&u) {
            for &(v, edge_idx) in neighbors {
                if Some(edge_idx) == parent_edge {
                    continue;
                }
                if let Some(&v_disc) = disc.get(&v) {
                    let u_low = *low.get(&u).unwrap();
                    if v_disc < u_low {
                        low.insert(u, v_disc);
                    }
                } else {
                    dfs(v, Some(edge_idx), adj, disc, low, is_bridge, timer);
                    let u_low = *low.get(&u).unwrap();
                    let v_low = *low.get(&v).unwrap();
                    if v_low < u_low {
                        low.insert(u, v_low);
                    }
                    if v_low > *disc.get(&u).unwrap() {
                        is_bridge[edge_idx] = true;
                    }
                }
            }
        }
    }

    for &v in adj.keys() {
        if !disc.contains_key(&v) {
            dfs(v, None, &adj, &mut disc, &mut low, &mut is_bridge, &mut timer);
        }
    }

    edges
        .iter()
        .enumerate()
        .filter_map(|(idx, &e)| if !is_bridge[idx] { Some(e) } else { None })
        .collect()
}

fn split_connected_components(
    edges: &[(EdgeId, VertexId, VertexId)],
) -> Vec<Vec<(EdgeId, VertexId, VertexId)>> {
    let mut vert_to_edges: BTreeMap<VertexId, Vec<usize>> = BTreeMap::new();
    for (idx, &(_, u, v)) in edges.iter().enumerate() {
        vert_to_edges.entry(u).or_default().push(idx);
        vert_to_edges.entry(v).or_default().push(idx);
    }

    let mut visited_edge = vec![false; edges.len()];
    let mut components = Vec::new();

    for start_idx in 0..edges.len() {
        if visited_edge[start_idx] {
            continue;
        }
        let mut comp = Vec::new();
        let mut stack = vec![start_idx];
        visited_edge[start_idx] = true;

        while let Some(e_idx) = stack.pop() {
            let e = edges[e_idx];
            comp.push(e);
            for vid in [e.1, e.2] {
                if let Some(inc) = vert_to_edges.get(&vid) {
                    for &nbr_e in inc {
                        if !visited_edge[nbr_e] {
                            visited_edge[nbr_e] = true;
                            stack.push(nbr_e);
                        }
                    }
                }
            }
        }
        components.push(comp);
    }
    components
}

/// Caminata planar de semi-aristas (DCEL) descomponiendo ciclos pellizcados en vértices repetidos
fn walk_dcel_elementary_loops(
    comp_edges: &[(EdgeId, VertexId, VertexId)],
    coords_2d: &BTreeMap<VertexId, DVec2>,
) -> Vec<Vec<VertexId>> {
    // Semi-arista `2*i`: u -> v, `2*i + 1`: v -> u
    let num_he = comp_edges.len() * 2;
    let mut he_from = Vec::with_capacity(num_he);
    let mut he_to = Vec::with_capacity(num_he);

    for &(_, u, v) in comp_edges {
        he_from.push(u);
        he_to.push(v);
        he_from.push(v);
        he_to.push(u);
    }

    // Ordenar semi-aristas salientes de cada vértice por ángulo CCW en (-pi, pi]
    let mut outgoing: BTreeMap<VertexId, Vec<usize>> = BTreeMap::new();
    for he in 0..num_he {
        outgoing.entry(he_from[he]).or_default().push(he);
    }
    for (&vid, list) in &mut outgoing {
        let p0 = coords_2d[&vid];
        list.sort_by(|&a, &b| {
            let da = coords_2d[&he_to[a]] - p0;
            let db = coords_2d[&he_to[b]] - p0;
            let ang_a = da.y.atan2(da.x);
            let ang_b = db.y.atan2(db.x);
            ang_a.total_cmp(&ang_b)
        });
    }

    // Mapa next_he: al llegar por `he = (u -> v)`, su gemela es `twin = he ^ 1 = (v -> u)`.
    // Elegimos la anterior en orden CCW alrededor de `v` para girar hacia el interior izquierdo (ciclo mínimo CCW).
    let mut next_he = vec![0usize; num_he];
    for he in 0..num_he {
        let v = he_to[he];
        let twin = he ^ 1;
        let list = &outgoing[&v];
        let pos = list.iter().position(|&x| x == twin).unwrap();
        let next_pos = if pos == 0 { list.len() - 1 } else { pos - 1 };
        next_he[he] = list[next_pos];
    }

    let mut visited = vec![false; num_he];
    let mut elementary_loops = Vec::new();

    for start_he in 0..num_he {
        if visited[start_he] {
            continue;
        }
        let mut raw_he_seq = Vec::new();
        let mut curr = start_he;
        while !visited[curr] {
            visited[curr] = true;
            raw_he_seq.push(curr);
            curr = next_he[curr];
        }
        if curr != start_he || raw_he_seq.len() < 3 {
            continue;
        }

        // Descomponer caminatas que tocan un mismo vértice dos veces (figura en "8") en sub-ciclos simples
        let mut stack_verts: Vec<VertexId> = Vec::with_capacity(raw_he_seq.len());
        let mut pos_in_stack: BTreeMap<VertexId, usize> = BTreeMap::new();

        for &he in &raw_he_seq {
            let u = he_from[he];
            if let Some(&prev_idx) = pos_in_stack.get(&u) {
                let sub_loop: Vec<VertexId> = stack_verts[prev_idx..].to_vec();
                for &rem_v in &stack_verts[(prev_idx + 1)..] {
                    pos_in_stack.remove(&rem_v);
                }
                stack_verts.truncate(prev_idx);
                pos_in_stack.remove(&u);
                if sub_loop.len() >= 3 {
                    elementary_loops.push(sub_loop);
                }
            }
            pos_in_stack.insert(u, stack_verts.len());
            stack_verts.push(u);
        }

        if stack_verts.len() >= 3 {
            elementary_loops.push(stack_verts);
        }
    }

    elementary_loops
}

pub fn signed_area_2d(loop_verts: &[VertexId], coords: &BTreeMap<VertexId, DVec2>) -> f64 {
    let n = loop_verts.len();
    if n < 3 {
        return 0.0;
    }
    let mut sum = 0.0;
    for i in 0..n {
        let a = coords[&loop_verts[i]];
        let b = coords[&loop_verts[(i + 1) % n]];
        sum += a.x * b.y - b.x * a.y;
    }
    0.5 * sum
}

/// Ray-casting 2D: devuelve `true` si `pt` cae estrictamente dentro de `poly` (y no sobre su borde)
pub fn point_strictly_in_polygon_2d(
    pt: DVec2,
    poly: &[VertexId],
    coords: &BTreeMap<VertexId, DVec2>,
) -> bool {
    let n = poly.len();
    if n < 3 {
        return false;
    }
    let mut inside = false;
    for i in 0..n {
        let a = coords[&poly[i]];
        let b = coords[&poly[(i + 1) % n]];

        // Si cae sobre el segmento borde, no es estrictamente interior
        let ab = b - a;
        let len_sq = ab.length_squared();
        if len_sq > EPSILON * EPSILON {
            let t = ((pt - a).dot(ab) / len_sq).clamp(0.0, 1.0);
            if (pt - (a + ab * t)).length_squared() <= (EPSILON * 10.0) * (EPSILON * 10.0) {
                return false;
            }
        }

        if (a.y > pt.y) != (b.y > pt.y) {
            let x_intersect = a.x + (pt.y - a.y) * (b.x - a.x) / (b.y - a.y);
            if pt.x < x_intersect {
                inside = !inside;
            }
        }
    }
    inside
}

/// Ray-casting 2D inclusivo (usado por Snap `On Face`)
pub fn point_in_face_2d(pt: DVec2, face: &Face, vertices_3d: &BTreeMap<VertexId, DVec3>) -> bool {
    let project = |vid: VertexId| -> DVec2 {
        let origin = face.normal * face.plane_d;
        let rel = vertices_3d[&vid] - origin;
        DVec2::new(rel.dot(face.basis_u), rel.dot(face.basis_v))
    };

    let in_ring = |ring: &[VertexId]| -> bool {
        let n = ring.len();
        if n < 3 {
            return false;
        }
        let mut inside = false;
        for i in 0..n {
            let a = project(ring[i]);
            let b = project(ring[(i + 1) % n]);
            if (a.y > pt.y) != (b.y > pt.y) {
                let x_ix = a.x + (pt.y - a.y) * (b.x - a.x) / (b.y - a.y);
                if pt.x < x_ix {
                    inside = !inside;
                }
            }
        }
        inside
    };

    if !in_ring(&face.outer_loop) {
        return false;
    }
    for hole in &face.holes {
        if in_ring(hole) {
            return false;
        }
    }
    true
}

/// Indexed mesh import. Never weld coincident vertices or infer faces from open wires.
pub(crate) fn from_blender(
    vertices: Vec<[f64; 3]>,
    edges: Vec<(u64, u64, bool)>,
    polygons: Vec<(Vec<u64>, u16)>,
) -> Result<TopologicalGraph, &'static str> {
    use crate::topology::edge_flags;
    let mut graph = TopologicalGraph::new();
    for xyz in vertices {
        let p = DVec3::from_array(xyz);
        if !p.is_finite() {
            return Err("Coordenada no finita");
        }
        graph.vertices.insert(graph.next_vertex_id, p);
        graph.next_vertex_id += 1;
    }
    if graph.vertices.is_empty() {
        return Err("La malla está vacía");
    }
    for (a, b, smooth) in edges {
        if a >= graph.next_vertex_id || b >= graph.next_vertex_id
            || graph.vertices[&a].distance(graph.vertices[&b]) < EPSILON
        {
            return Err("Arista inválida o demasiado corta");
        }
        let flags = if smooth { edge_flags::SOFT } else { edge_flags::HARD };
        let expected = graph.next_edge_id;
        if graph.insert_raw_edge_with_origin(a, b, flags, true) != Some(expected) {
            return Err("Arista duplicada");
        }
    }
    let mut requested = BTreeSet::new();
    let mut reverse = BTreeSet::new();
    for (mut ring, material) in polygons {
        if ring.len() < 3 || ring.iter().collect::<BTreeSet<_>>().len() != ring.len()
            || !requested.insert(canonical_cycle_signature(&ring))
        {
            return Err("Polígono degenerado o duplicado");
        }
        let mut area = DVec3::ZERO;
        for (&a, &b) in ring.iter().zip(ring.iter().cycle().skip(1)) {
            if !graph.edge_lookup.contains_key(&(a.min(b), a.max(b))) {
                return Err("Falta una arista del polígono");
            }
            let origin = graph.vertices[&ring[0]];
            area += (graph.vertices[&a] - origin).cross(graph.vertices[&b] - origin);
        }
        let plane = PlaneCluster::from_normal_and_point(area, graph.vertices[&ring[0]])
            .ok_or("Cara sin área")?;
        if ring.iter().any(|v| (plane.normal.dot(graph.vertices[v]) - plane.d).abs() > PLANE_EPS) {
            return Err("Triangula las caras no planas antes de convertir");
        }
        let id = graph.faces.len() as u64 + 1;
        if area.dot(plane.normal) < 0.0 {
            ring.reverse();
            reverse.insert(id);
        }
        register_loop_face_adjacency(&mut graph, &ring, id);
        let face = Face {
            id, normal: plane.normal, plane_d: plane.d, basis_u: plane.basis_u,
            basis_v: plane.basis_v, outer_loop: ring, holes: Vec::new(),
        };
        if crate::mesher::triangulate_face(&face, &graph.vertices).is_empty() {
            return Err("Cara incompatible con el motor CAD");
        }
        graph.faces.insert(id, face);
        graph.set_face_material(id, material);
    }
    // Remember intentional openings when a later sticky edit rebuilds planar regions.
    if graph.edges.values().any(|edge| edge.adjacent_faces.len() < 2) {
        for region in compute_raw_planar_regions(&graph) {
            let sig = canonical_cycle_signature(&region.outer_loop);
            if !requested.contains(&sig) {
                graph.void_cycles.insert(sig);
            }
        }
    }
    // The exporter already flips inward faces. Store only the remaining difference.
    for (id, auto) in crate::mesher::compute_face_geometric_outward_flips(&graph) {
        if auto != reverse.contains(&id) {
            graph.flipped_cycles.insert(canonical_cycle_signature(&graph.faces[&id].outer_loop));
        }
    }
    Ok(graph)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn add_rect_xy(g: &mut TopologicalGraph, x0: f64, y0: f64, x1: f64, y1: f64) {
        g.add_sticky_segment(DVec3::new(x0, y0, 0.0), DVec3::new(x1, y0, 0.0));
        g.add_sticky_segment(DVec3::new(x1, y0, 0.0), DVec3::new(x1, y1, 0.0));
        g.add_sticky_segment(DVec3::new(x1, y1, 0.0), DVec3::new(x0, y1, 0.0));
        g.add_sticky_segment(DVec3::new(x0, y1, 0.0), DVec3::new(x0, y0, 0.0));
    }

    #[test]
    fn test_single_rectangle_and_dangling_whisker_ignored() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0.0, 0.0, 4.0, 3.0);
        assert_eq!(g.faces.len(), 1);

        // Dibujar una línea incompleta hacia adentro (2,0)->(2,1.5): no debe romper la cara única
        g.add_sticky_segment(DVec3::new(2.0, 0.0, 0.0), DVec3::new(2.0, 1.5, 0.0));
        assert_eq!(g.faces.len(), 1);

        // Completar la división hasta (2,3): ahora sí debe dividir en 2 habitaciones mínimas
        g.add_sticky_segment(DVec3::new(2.0, 1.5, 0.0), DVec3::new(2.0, 3.0, 0.0));
        assert_eq!(g.faces.len(), 2);
        assert!(g.faces.values().all(|f| f.holes.is_empty()));
    }

    #[test]
    fn test_wall_with_interior_window_hole() {
        let mut g = TopologicalGraph::new();
        add_rect_xy(&mut g, 0.0, 0.0, 10.0, 8.0);
        add_rect_xy(&mut g, 3.0, 2.0, 6.0, 5.0);

        // Deben existir 2 caras coplanares: el muro exterior (con 1 hueco) y el paño de la ventana (sin huecos)
        assert_eq!(g.faces.len(), 2);
        let faces_with_hole: Vec<&Face> = g.faces.values().filter(|f| f.holes.len() == 1).collect();
        let solid_faces: Vec<&Face> = g.faces.values().filter(|f| f.holes.is_empty()).collect();
        assert_eq!(faces_with_hole.len(), 1);
        assert_eq!(solid_faces.len(), 1);
    }

    #[test]
    fn test_vertical_3d_wall_face_detection() {
        let mut g = TopologicalGraph::new();
        // Muro vertical en el plano XZ (Y = 0)
        g.add_sticky_segment(DVec3::new(0.0, 0.0, 0.0), DVec3::new(5.0, 0.0, 0.0));
        g.add_sticky_segment(DVec3::new(5.0, 0.0, 0.0), DVec3::new(5.0, 0.0, 3.0));
        g.add_sticky_segment(DVec3::new(5.0, 0.0, 3.0), DVec3::new(0.0, 0.0, 3.0));
        g.add_sticky_segment(DVec3::new(0.0, 0.0, 3.0), DVec3::new(0.0, 0.0, 0.0));

        assert_eq!(g.faces.len(), 1);
        let face = g.faces.values().next().unwrap();
        assert!(face.normal.y.abs() > 0.999);
    }
}

#[cfg(test)]
mod blender_import_tests {
    use super::*;

    #[test]
    fn indexed_topology_winding_materials_and_open_wires() {
        let mut g = from_blender(
            vec![[0.,0.,0.], [1.,0.,0.], [1.,1.,0.], [0.,1.,0.], [0.,0.,0.], [2.,0.,0.]],
            vec![(0,1,false), (1,2,false), (2,3,false), (3,0,false), (2,0,true), (4,5,false)],
            vec![(vec![2,1,0], 3), (vec![0,2,3], 0)],
        ).unwrap();
        assert_eq!(g.vertices.len(), 6);
        assert_eq!(g.get_face_material(1), 3);
        assert_eq!(g.edges[&4].flags, crate::topology::edge_flags::SOFT);
        assert_eq!(g.edges[&4].adjacent_faces, vec![1,2]);
        assert!(g.edges[&5].adjacent_faces.is_empty());
        assert!(crate::mesher::compute_face_effective_flips(&g)[&1]);
        rebuild_faces(&mut g);
        assert_eq!(g.faces.len(), 2);
    }

    #[test]
    fn wire_loop_stays_open_after_rebuild_and_invalid_indices_fail() {
        let pts = vec![[0.,0.,0.], [1.,0.,0.], [0.,1.,0.]];
        let mut g = from_blender(pts.clone(), vec![(0,1,false),(1,2,false),(2,0,false)], vec![]).unwrap();
        rebuild_faces(&mut g);
        assert!(g.faces.is_empty());
        assert!(from_blender(pts.clone(), vec![(0,8,false)], vec![]).is_err());
        assert!(from_blender(pts, vec![], vec![(vec![9,8,7], 0)]).is_err());
    }
}
