use glam::{DMat4, DVec2, DVec3};
use std::collections::{BTreeMap, BTreeSet, VecDeque};

use crate::faces::rebuild_faces;
use crate::inference::project_world_to_px;
use crate::mesher::triangulate_face;
use crate::operations::pick_face_by_ray;
use crate::topology::{
    canonical_cycle_signature, edge_flags, EdgeId, Face, FaceId, TopologicalGraph, VertexId,
    EPSILON,
};

#[derive(Debug, Clone, Default)]
pub struct SelectionSet {
    pub faces: BTreeSet<FaceId>,
    pub edges: BTreeSet<EdgeId>,
    pub vertices: BTreeSet<VertexId>,
}

impl SelectionSet {
    pub fn clear(&mut self) {
        self.faces.clear();
        self.edges.clear();
        self.vertices.clear();
    }

    pub fn is_empty(&self) -> bool {
        self.faces.is_empty() && self.edges.is_empty() && self.vertices.is_empty()
    }

    pub fn sanitize(&mut self, graph: &TopologicalGraph) {
        self.faces.retain(|fid| graph.faces.contains_key(fid));
        self.edges.retain(|eid| graph.edges.contains_key(eid));
        self.vertices.retain(|vid| graph.vertices.contains_key(vid));
    }
}

fn collect_face_boundary_edges(face: &Face, graph: &TopologicalGraph) -> Vec<EdgeId> {
    let mut out = Vec::new();
    let mut add_ring = |ring: &[VertexId]| {
        let n = ring.len();
        for i in 0..n {
            let a = ring[i];
            let b = ring[(i + 1) % n];
            let key = if a < b { (a, b) } else { (b, a) };
            if let Some(&eid) = graph.edge_lookup.get(&key) {
                out.push(eid);
            }
        }
    };
    add_ring(&face.outer_loop);
    for h in &face.holes {
        add_ring(h);
    }
    out
}

/// Punto más cercano sobre segmento `a..b` respecto a un rayo `ray_orig + t * ray_dir`, devolviendo `(pt_en_seg, t_rayo)`
fn closest_seg_pt_and_ray_depth(
    a: DVec3,
    b: DVec3,
    ray_orig: DVec3,
    ray_dir: DVec3,
) -> (DVec3, f64) {
    let d1 = b - a;
    let len_sq = d1.length_squared();
    let d2 = ray_dir.normalize_or_zero();
    if len_sq <= EPSILON * EPSILON {
        return (a, (a - ray_orig).dot(d2));
    }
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
    let pt = a + d1 * s;
    let t = (pt - ray_orig).dot(d2);
    (pt, t)
}

/// Expande una cara semilla `seed_fid` a toda su **Superficie Curva (`Surface`)** estilo SketchUp,
/// recorriendo por BFS todas las caras conectadas a través de aristas suavizadas (`SOFT`).
pub fn collect_smooth_surface_faces(graph: &TopologicalGraph, seed_fid: FaceId) -> BTreeSet<FaceId> {
    let mut visited = BTreeSet::new();
    if !graph.faces.contains_key(&seed_fid) {
        return visited;
    }
    visited.insert(seed_fid);
    let mut queue = VecDeque::new();
    queue.push_back(seed_fid);

    while let Some(curr_fid) = queue.pop_front() {
        let Some(face) = graph.faces.get(&curr_fid) else {
            continue;
        };
        for eid in collect_face_boundary_edges(face, graph) {
            let Some(edge) = graph.edges.get(&eid) else {
                continue;
            };
            if (edge.flags & edge_flags::SOFT) != 0 && (edge.flags & edge_flags::HIDDEN) == 0 {
                for &adj_fid in &edge.adjacent_faces {
                    if graph.faces.contains_key(&adj_fid) && visited.insert(adj_fid) {
                        queue.push_back(adj_fid);
                    }
                }
            }
        }
    }
    visited
}

/// Expande una arista semilla `seed_eid` a toda su **Curva Soldada (`Curve`)** estilo SketchUp:
/// - Recorre aristas conectadas con el mismo `curve_id == Some(cid)`.
/// - Atraviesa sin problema aros de cilindros extruidos (donde concurren generatrices `SOFT` o perpendiculares),
///   pero se detiene en vértices donde otra arista dura (`HARD`) coplanar divide la curva (p. ej. una cuerda/diámetro).
pub fn collect_welded_curve_edges(graph: &TopologicalGraph, seed_eid: EdgeId) -> BTreeSet<EdgeId> {
    let mut out = BTreeSet::new();
    let Some(seed_edge) = graph.edges.get(&seed_eid) else {
        return out;
    };
    out.insert(seed_eid);
    let Some(target_cid) = seed_edge.curve_id else {
        return out;
    };

    let mut vert_all_edges: BTreeMap<VertexId, Vec<EdgeId>> = BTreeMap::new();
    for (&eid, e) in &graph.edges {
        if (e.flags & edge_flags::HIDDEN) != 0 {
            continue;
        }
        vert_all_edges.entry(e.v1).or_default().push(eid);
        vert_all_edges.entry(e.v2).or_default().push(eid);
    }

    let mut queue = VecDeque::new();
    queue.push_back(seed_eid);

    while let Some(curr_eid) = queue.pop_front() {
        let e_curr = &graph.edges[&curr_eid];
        for &v_join in &[e_curr.v1, e_curr.v2] {
            let Some(inc_list) = vert_all_edges.get(&v_join) else {
                continue;
            };
            let same_curve: Vec<EdgeId> = inc_list
                .iter()
                .copied()
                .filter(|&eid| graph.edges[&eid].curve_id == Some(target_cid))
                .collect();
            if same_curve.len() != 2 {
                continue;
            }
            let next_eid = if same_curve[0] == curr_eid {
                same_curve[1]
            } else {
                same_curve[0]
            };
            if out.contains(&next_eid) {
                continue;
            }

            let u_prev = if e_curr.v1 == v_join { e_curr.v2 } else { e_curr.v1 };
            let e_next = &graph.edges[&next_eid];
            let w_next = if e_next.v1 == v_join { e_next.v2 } else { e_next.v1 };
            let pu = graph.vertices[&u_prev];
            let pv = graph.vertices[&v_join];
            let pw = graph.vertices[&w_next];
            let curve_n = (pv - pu).cross(pw - pv);

            let mut split_by_coplanar_hard = false;
            for &other_eid in inc_list {
                if other_eid == curr_eid || other_eid == next_eid {
                    continue;
                }
                let e_oth = &graph.edges[&other_eid];
                if e_oth.curve_id == Some(target_cid) {
                    continue;
                }
                if (e_oth.flags & (edge_flags::SOFT | edge_flags::USER_HIDDEN | edge_flags::HIDDEN)) != 0 {
                    continue;
                }
                if !e_oth.user_drawn {
                    continue;
                }
                let v_oth = if e_oth.v1 == v_join { e_oth.v2 } else { e_oth.v1 };
                let dir_oth = (graph.vertices[&v_oth] - pv).normalize_or_zero();
                if curve_n.length_squared() > 1e-12 {
                    if dir_oth.dot(curve_n.normalize()).abs() < 1e-3 {
                        split_by_coplanar_hard = true;
                        break;
                    }
                } else {
                    // Tramo recto soldado: cualquier bifurcación `HARD` dibujada por el usuario lo divide
                    split_by_coplanar_hard = true;
                    break;
                }
            }

            if !split_by_coplanar_hard && out.insert(next_eid) {
                queue.push_back(next_eid);
            }
        }
    }

    out
}

/// Detecta qué elemento (`("EDGE", eid)`, `("FACE", fid)` o `("NONE", 0)`) está bajo el cursor,
/// evitando seleccionar aristas traseras ocultas detrás de caras frontales del mismo modelo.
#[allow(clippy::too_many_arguments)]
pub fn pick_element(
    graph: &TopologicalGraph,
    ray_origin: DVec3,
    ray_dir: DVec3,
    view_proj: DMat4,
    model_matrix: DMat4,
    viewport: DVec2,
    mouse_px: DVec2,
    edge_tol_px: f64,
) -> (&'static str, u64) {
    pick_element_ex(
        graph,
        ray_origin,
        ray_dir,
        view_proj,
        model_matrix,
        viewport,
        mouse_px,
        edge_tol_px,
        false,
    )
}

#[allow(clippy::too_many_arguments)]
pub fn pick_element_ex(
    graph: &TopologicalGraph,
    ray_origin: DVec3,
    ray_dir: DVec3,
    view_proj: DMat4,
    model_matrix: DMat4,
    viewport: DVec2,
    mouse_px: DVec2,
    edge_tol_px: f64,
    include_soft_hidden: bool,
) -> (&'static str, u64) {
    let face_hit = pick_face_by_ray(graph, ray_origin, ray_dir, model_matrix);
    let front_face_depth = face_hit.as_ref().map(|fh| {
        let hw = DVec3::from_array(fh.hit_world);
        (hw - ray_origin).dot(ray_dir.normalize_or_zero())
    });

    let skip_mask = if include_soft_hidden {
        edge_flags::HIDDEN
    } else {
        edge_flags::HIDDEN | edge_flags::USER_HIDDEN | edge_flags::SOFT
    };

    let mut best_edge: Option<(EdgeId, f64)> = None;
    for (&eid, edge) in &graph.edges {
        if (edge.flags & skip_mask) != 0 {
            continue;
        }
        let p1_w = model_matrix.transform_point3(graph.vertices[&edge.v1]);
        let p2_w = model_matrix.transform_point3(graph.vertices[&edge.v2]);
        let (pt_w, ray_t) = closest_seg_pt_and_ray_depth(p1_w, p2_w, ray_origin, ray_dir);
        if ray_t <= 1e-5 {
            continue;
        }
        // Si hay una cara frontal delante, descartar aristas situadas claramente detrás de ella
        if let Some(f_depth) = front_face_depth {
            let depth_margin = (f_depth * 0.03).max(0.02);
            if ray_t > f_depth + depth_margin {
                continue;
            }
        }
        if let Some(px) = project_world_to_px(&view_proj, viewport, pt_w) {
            let d_px = px.distance(mouse_px);
            if d_px <= edge_tol_px && best_edge.map_or(true, |(_, bd)| d_px < bd) {
                best_edge = Some((eid, d_px));
            }
        }
    }

    if let Some((eid, _)) = best_edge {
        return ("EDGE", eid);
    }
    if let Some(fh) = face_hit {
        return ("FACE", fh.face_id);
    }
    ("NONE", 0)
}

/// Selección automática estilo SketchUp para `Mover` (`M` / `G`) cuando no hay nada seleccionado:
/// Prioriza **Vértice** (`"VERTEX"`) -> **Arista** (`"EDGE"`) -> **Cara** (`"FACE"`), devolviendo también el punto 3D local exacto.
#[allow(clippy::too_many_arguments)]
pub fn pick_move_target(
    graph: &TopologicalGraph,
    ray_origin: DVec3,
    ray_dir: DVec3,
    view_proj: DMat4,
    model_matrix: DMat4,
    viewport: DVec2,
    mouse_px: DVec2,
    vertex_tol_px: f64,
    edge_tol_px: f64,
) -> (&'static str, u64, [f64; 3]) {
    let ray_u = ray_dir.normalize_or_zero();
    let inv_model = model_matrix.inverse();
    let face_hit = pick_face_by_ray(graph, ray_origin, ray_dir, model_matrix);
    let front_face_depth = face_hit.as_ref().map(|fh| {
        let hw = DVec3::from_array(fh.hit_world);
        (hw - ray_origin).dot(ray_u)
    });

    // 1. Recolectar vértices pertenecientes a aristas visibles (no ocultas) y buscar el vértice frontal más cercano al cursor
    let mut visible_vids: BTreeSet<VertexId> = BTreeSet::new();
    for edge in graph.edges.values() {
        if (edge.flags & edge_flags::HIDDEN) == 0 {
            visible_vids.insert(edge.v1);
            visible_vids.insert(edge.v2);
        }
    }

    let mut best_vert: Option<(VertexId, f64, f64, DVec3)> = None;
    for vid in visible_vids {
        let Some(&p_loc) = graph.vertices.get(&vid) else {
            continue;
        };
        let p_w = model_matrix.transform_point3(p_loc);
        let ray_t = (p_w - ray_origin).dot(ray_u);
        if ray_t <= 1e-5 {
            continue;
        }
        if let Some(f_depth) = front_face_depth {
            let depth_margin = (f_depth * 0.03).max(0.025);
            if ray_t > f_depth + depth_margin {
                continue;
            }
        }
        if let Some(px) = project_world_to_px(&view_proj, viewport, p_w) {
            let d_px = px.distance(mouse_px);
            if d_px <= vertex_tol_px {
                let replace = best_vert.map_or(true, |(_, bd, bt, _)| {
                    d_px < bd - 0.5 || ((d_px - bd).abs() <= 0.5 && ray_t < bt - 1e-5)
                });
                if replace {
                    best_vert = Some((vid, d_px, ray_t, p_loc));
                }
            }
        }
    }

    if let Some((vid, _, _, p_loc)) = best_vert {
        return ("VERTEX", vid, p_loc.to_array());
    }

    // 2. Si no hizo clic sobre un vértice, buscar la arista frontal más cercana
    let mut best_edge: Option<(EdgeId, f64, DVec3)> = None;
    for (&eid, edge) in &graph.edges {
        if (edge.flags & edge_flags::HIDDEN) != 0 {
            continue;
        }
        let p1_w = model_matrix.transform_point3(graph.vertices[&edge.v1]);
        let p2_w = model_matrix.transform_point3(graph.vertices[&edge.v2]);
        let (pt_w, ray_t) = closest_seg_pt_and_ray_depth(p1_w, p2_w, ray_origin, ray_dir);
        if ray_t <= 1e-5 {
            continue;
        }
        if let Some(f_depth) = front_face_depth {
            let depth_margin = (f_depth * 0.03).max(0.02);
            if ray_t > f_depth + depth_margin {
                continue;
            }
        }
        if let Some(px) = project_world_to_px(&view_proj, viewport, pt_w) {
            let d_px = px.distance(mouse_px);
            if d_px <= edge_tol_px && best_edge.map_or(true, |(_, bd, _)| d_px < bd) {
                best_edge = Some((eid, d_px, inv_model.transform_point3(pt_w)));
            }
        }
    }

    if let Some((eid, _, pt_loc)) = best_edge {
        return ("EDGE", eid, pt_loc.to_array());
    }

    // 3. Cara frontal bajo el rayo
    if let Some(fh) = face_hit {
        let hit_loc = inv_model.transform_point3(DVec3::from_array(fh.hit_world));
        return ("FACE", fh.face_id, hit_loc.to_array());
    }

    ("NONE", 0, [0.0; 3])
}

pub fn apply_click_selection(
    graph: &TopologicalGraph,
    sel: &mut SelectionSet,
    kind: &str,
    id: u64,
    click_multiplicity: u32,
    extend: bool,
) {
    let mode = if extend { "TOGGLE" } else { "REPLACE" };
    apply_click_selection_ex(graph, sel, kind, id, click_multiplicity, mode, false);
}

pub(crate) fn control_vertices<'a>(
    graph: &'a TopologicalGraph, planes: &'a [(DVec3, DVec3)],
) -> impl Iterator<Item = (VertexId, DVec3)> + 'a {
    graph.vertices.iter().filter_map(move |(&id, &p)| {
        planes.iter().all(|&(o, n)| (p - o).dot(n) >= -1e-7).then_some((id, p))
    })
}

// Only ray-test projected candidates. Global selection commands stay topological.
pub(crate) fn select_controls<E>(
    graph: &TopologicalGraph, sel: &mut SelectionSet, mvp: DMat4, viewport: DVec2,
    a: DVec2, b: DVec2, radius: f64, mode: &str, planes: &[(DVec3, DVec3)],
    visible: impl Fn(DVec3) -> Result<bool, E>,
) -> Result<usize, E> {
    let mut ids = BTreeSet::new();
    let mut nearest = None;
    let (lo, hi) = (a.min(b), a.max(b));
    for (id, p) in control_vertices(graph, planes) {
        if matches!(mode, "ALL" | "INVERT" | "NONE") {
            if mode == "ALL" || (mode == "INVERT" && !sel.vertices.contains(&id)) {
                ids.insert(id);
            }
            continue;
        }
        let clip = mvp * p.extend(1.0);
        if clip.w <= 1e-8 || clip.z.abs() > clip.w { continue; }
        let px = (clip.truncate().truncate() / clip.w + DVec2::ONE) * viewport * 0.5;
        if radius > 0.0 {
            let d = (px - a).length_squared();
            let hit = (d, clip.z / clip.w, id);
            if d <= radius * radius && nearest.map_or(true, |prev| hit < prev) && visible(p)? {
                nearest = Some(hit);
            }
        } else if px.cmpge(lo).all() && px.cmple(hi).all() && visible(p)? {
            ids.insert(id);
        }
    }
    if let Some((_, _, id)) = nearest { ids.insert(id); }
    sel.faces.clear();
    sel.edges.clear();
    apply_set_modification(sel, BTreeSet::new(), BTreeSet::new(), ids, mode);
    Ok(sel.vertices.len())
}

fn apply_set_modification(
    sel: &mut SelectionSet,
    unit_faces: BTreeSet<FaceId>,
    unit_edges: BTreeSet<EdgeId>,
    unit_verts: BTreeSet<VertexId>,
    mode: &str,
) {
    match mode {
        "ADD" => {
            sel.faces.extend(unit_faces);
            sel.edges.extend(unit_edges);
            sel.vertices.extend(unit_verts);
        }
        "SUBTRACT" => {
            for f in unit_faces {
                sel.faces.remove(&f);
            }
            for e in unit_edges {
                sel.edges.remove(&e);
            }
            for v in unit_verts {
                sel.vertices.remove(&v);
            }
        }
        "TOGGLE" => {
            let has_items = !unit_faces.is_empty() || !unit_edges.is_empty() || !unit_verts.is_empty();
            let all_present = has_items
                && unit_faces.iter().all(|f| sel.faces.contains(f))
                && unit_edges.iter().all(|e| sel.edges.contains(e))
                && unit_verts.iter().all(|v| sel.vertices.contains(v));
            if all_present {
                for f in unit_faces {
                    sel.faces.remove(&f);
                }
                for e in unit_edges {
                    sel.edges.remove(&e);
                }
                for v in unit_verts {
                    sel.vertices.remove(&v);
                }
            } else {
                sel.faces.extend(unit_faces);
                sel.edges.extend(unit_edges);
                sel.vertices.extend(unit_verts);
            }
        }
        _ => {
            // "REPLACE"
            sel.clear();
            sel.faces.extend(unit_faces);
            sel.edges.extend(unit_edges);
            sel.vertices.extend(unit_verts);
        }
    }
}

pub fn apply_click_selection_ex(
    graph: &TopologicalGraph,
    sel: &mut SelectionSet,
    kind: &str,
    id: u64,
    click_multiplicity: u32,
    mode: &str,
    hidden_geometry: bool,
) {
    if kind == "NONE" {
        if mode == "REPLACE" {
            sel.clear();
        }
        return;
    }

    let mut unit_faces: BTreeSet<FaceId> = BTreeSet::new();
    let mut unit_edges: BTreeSet<EdgeId> = BTreeSet::new();
    let mut unit_verts: BTreeSet<VertexId> = BTreeSet::new();

    if click_multiplicity >= 3 {
        // Triple clic: seleccionar todo el volumen 3D conectado
        let mut queue_v: Vec<VertexId> = Vec::new();
        if kind == "FACE" {
            if let Some(f) = graph.faces.get(&id) {
                queue_v.extend(f.outer_loop.iter().copied());
                for h in &f.holes {
                    queue_v.extend(h.iter().copied());
                }
            }
        } else if kind == "EDGE" {
            if let Some(e) = graph.edges.get(&id) {
                queue_v.push(e.v1);
                queue_v.push(e.v2);
            }
        }
        let mut visited_v: BTreeSet<VertexId> = queue_v.iter().copied().collect();
        while let Some(v) = queue_v.pop() {
            for e in graph.edges.values() {
                if e.v1 == v && visited_v.insert(e.v2) {
                    queue_v.push(e.v2);
                } else if e.v2 == v && visited_v.insert(e.v1) {
                    queue_v.push(e.v1);
                }
            }
        }
        let skip_mask = if hidden_geometry {
            edge_flags::HIDDEN
        } else {
            edge_flags::HIDDEN | edge_flags::USER_HIDDEN
        };
        for (&eid, e) in &graph.edges {
            if (e.flags & skip_mask) == 0 && visited_v.contains(&e.v1) && visited_v.contains(&e.v2) {
                unit_edges.insert(eid);
            }
        }
        for (&fid, f) in &graph.faces {
            if f.outer_loop.iter().all(|v| visited_v.contains(v)) {
                unit_faces.insert(fid);
            }
        }
        apply_set_modification(sel, unit_faces, unit_edges, unit_verts, mode);
        return;
    }

    if click_multiplicity == 2 {
        if kind == "FACE" && graph.faces.contains_key(&id) {
            // Doble clic en cara / superficie curva: seleccionar la superficie + sus aristas perimetrales duras
            if hidden_geometry {
                unit_faces.insert(id);
            } else {
                unit_faces = collect_smooth_surface_faces(graph, id);
            }
            for &fid in &unit_faces {
                if let Some(f) = graph.faces.get(&fid) {
                    for eid in collect_face_boundary_edges(f, graph) {
                        if let Some(e) = graph.edges.get(&eid) {
                            if hidden_geometry {
                                unit_edges.insert(eid);
                            } else {
                                let is_internal_soft = (e.flags & edge_flags::SOFT) != 0
                                    && e.adjacent_faces.iter().filter(|af| unit_faces.contains(af)).count() >= 2;
                                if !is_internal_soft && (e.flags & edge_flags::USER_HIDDEN) == 0 {
                                    unit_edges.insert(eid);
                                }
                            }
                        }
                    }
                }
            }
        } else if kind == "EDGE" && graph.edges.contains_key(&id) {
            // Doble clic en arista / curva soldada: seleccionar la arista/curva + todas sus caras/superficies adyacentes!
            if hidden_geometry {
                unit_edges.insert(id);
            } else {
                unit_edges = collect_welded_curve_edges(graph, id);
            }
            for &eid in &unit_edges {
                if let Some(e) = graph.edges.get(&eid) {
                    for &afid in &e.adjacent_faces {
                        if hidden_geometry {
                            unit_faces.insert(afid);
                        } else {
                            unit_faces.extend(collect_smooth_surface_faces(graph, afid));
                        }
                    }
                }
            }
        }
        apply_set_modification(sel, unit_faces, unit_edges, unit_verts, mode);
        return;
    }

    // Clic simple (1 clic)
    if kind == "FACE" && graph.faces.contains_key(&id) {
        if hidden_geometry {
            unit_faces.insert(id);
        } else {
            unit_faces = collect_smooth_surface_faces(graph, id);
        }
    } else if kind == "EDGE" && graph.edges.contains_key(&id) {
        if hidden_geometry {
            unit_edges.insert(id);
        } else {
            unit_edges = collect_welded_curve_edges(graph, id);
        }
    } else if kind == "VERTEX" && graph.vertices.contains_key(&id) {
        unit_verts.insert(id);
    }

    apply_set_modification(sel, unit_faces, unit_edges, unit_verts, mode);
}

fn pt_in_rect(p: DVec2, min_p: DVec2, max_p: DVec2) -> bool {
    p.x >= min_p.x && p.x <= max_p.x && p.y >= min_p.y && p.y <= max_p.y
}

fn segments_intersect_2d(a: DVec2, b: DVec2, c: DVec2, d: DVec2) -> bool {
    let cross = |u: DVec2, v: DVec2| u.x * v.y - u.y * v.x;
    let ab = b - a;
    let cd = d - c;
    let d1 = cross(ab, c - a);
    let d2 = cross(ab, d - a);
    let d3 = cross(cd, a - c);
    let d4 = cross(cd, b - c);
    ((d1 <= 0.0 && d2 >= 0.0) || (d1 >= 0.0 && d2 <= 0.0))
        && ((d3 <= 0.0 && d4 >= 0.0) || (d3 >= 0.0 && d4 <= 0.0))
}

fn segment_intersects_rect_2d(a: DVec2, b: DVec2, min_p: DVec2, max_p: DVec2) -> bool {
    if pt_in_rect(a, min_p, max_p) || pt_in_rect(b, min_p, max_p) {
        return true;
    }
    if (a.x < min_p.x && b.x < min_p.x)
        || (a.x > max_p.x && b.x > max_p.x)
        || (a.y < min_p.y && b.y < min_p.y)
        || (a.y > max_p.y && b.y > max_p.y)
    {
        return false;
    }
    let c0 = min_p;
    let c1 = DVec2::new(max_p.x, min_p.y);
    let c2 = max_p;
    let c3 = DVec2::new(min_p.x, max_p.y);
    segments_intersect_2d(a, b, c0, c1)
        || segments_intersect_2d(a, b, c1, c2)
        || segments_intersect_2d(a, b, c2, c3)
        || segments_intersect_2d(a, b, c3, c0)
}

/// Selección por caja estilo CAD/SketchUp:
/// - `crossing == false` (Izquierda -> Derecha, Ventana): solo elementos íntegramente dentro del rectángulo.
/// - `crossing == true` (Derecha -> Izquierda, Cruce): cualquier elemento que toque o cruce el rectángulo.
#[allow(clippy::too_many_arguments)]
pub fn apply_box_selection(
    graph: &TopologicalGraph,
    sel: &mut SelectionSet,
    view_proj: DMat4,
    model_matrix: DMat4,
    viewport: DVec2,
    min_px: DVec2,
    max_px: DVec2,
    crossing: bool,
    extend: bool,
) {
    let mode = if extend { "ADD" } else { "REPLACE" };
    apply_box_selection_ex(
        graph,
        sel,
        view_proj,
        model_matrix,
        viewport,
        min_px,
        max_px,
        crossing,
        mode,
        false,
    );
}

#[allow(clippy::too_many_arguments)]
pub fn apply_box_selection_ex(
    graph: &TopologicalGraph,
    sel: &mut SelectionSet,
    view_proj: DMat4,
    model_matrix: DMat4,
    viewport: DVec2,
    min_px: DVec2,
    max_px: DVec2,
    crossing: bool,
    mode: &str,
    hidden_geometry: bool,
) {
    let proj_vert = |vid: VertexId| -> Option<DVec2> {
        let pw = model_matrix.transform_point3(graph.vertices[&vid]);
        project_world_to_px(&view_proj, viewport, pw)
    };

    let skip_mask = if hidden_geometry {
        edge_flags::HIDDEN
    } else {
        edge_flags::HIDDEN | edge_flags::USER_HIDDEN | edge_flags::SOFT
    };

    let mut raw_edge_in: BTreeSet<EdgeId> = BTreeSet::new();
    let mut raw_edge_cross: BTreeSet<EdgeId> = BTreeSet::new();
    for (&eid, edge) in &graph.edges {
        if (edge.flags & skip_mask) != 0 {
            continue;
        }
        let (Some(p1), Some(p2)) = (proj_vert(edge.v1), proj_vert(edge.v2)) else {
            continue;
        };
        if pt_in_rect(p1, min_px, max_px) && pt_in_rect(p2, min_px, max_px) {
            raw_edge_in.insert(eid);
            raw_edge_cross.insert(eid);
        } else if segment_intersects_rect_2d(p1, p2, min_px, max_px) {
            raw_edge_cross.insert(eid);
        }
    }

    let mut unit_edges: BTreeSet<EdgeId> = BTreeSet::new();
    if hidden_geometry {
        unit_edges = if crossing { raw_edge_cross } else { raw_edge_in };
    } else {
        let mut processed_e: BTreeSet<EdgeId> = BTreeSet::new();
        for &eid in graph.edges.keys() {
            if (graph.edges[&eid].flags & skip_mask) != 0 || !processed_e.insert(eid) {
                continue;
            }
            let curve_set = collect_welded_curve_edges(graph, eid);
            for &ce in &curve_set {
                processed_e.insert(ce);
            }
            let hit = if crossing {
                curve_set.iter().any(|ce| raw_edge_cross.contains(ce))
            } else {
                curve_set.iter().all(|ce| raw_edge_in.contains(ce))
            };
            if hit {
                unit_edges.extend(curve_set);
            }
        }
    }

    let mut raw_face_in: BTreeSet<FaceId> = BTreeSet::new();
    let mut raw_face_cross: BTreeSet<FaceId> = BTreeSet::new();
    for (&fid, face) in &graph.faces {
        let mut all_in = true;
        let mut any_cross = false;
        let n = face.outer_loop.len();
        for i in 0..n {
            let va = face.outer_loop[i];
            let vb = face.outer_loop[(i + 1) % n];
            match (proj_vert(va), proj_vert(vb)) {
                (Some(pa), Some(pb)) => {
                    if !pt_in_rect(pa, min_px, max_px) {
                        all_in = false;
                    }
                    if segment_intersects_rect_2d(pa, pb, min_px, max_px) {
                        any_cross = true;
                    }
                }
                _ => {
                    all_in = false;
                }
            }
        }
        if all_in {
            raw_face_in.insert(fid);
            raw_face_cross.insert(fid);
        } else if any_cross {
            raw_face_cross.insert(fid);
        }
    }

    let mut unit_faces: BTreeSet<FaceId> = BTreeSet::new();
    if hidden_geometry {
        unit_faces = if crossing { raw_face_cross } else { raw_face_in };
    } else {
        let mut processed_f: BTreeSet<FaceId> = BTreeSet::new();
        for &fid in graph.faces.keys() {
            if !processed_f.insert(fid) {
                continue;
            }
            let surf_set = collect_smooth_surface_faces(graph, fid);
            for &sf in &surf_set {
                processed_f.insert(sf);
            }
            let hit = if crossing {
                surf_set.iter().any(|sf| raw_face_cross.contains(sf))
            } else {
                surf_set.iter().all(|sf| raw_face_in.contains(sf))
            };
            if hit {
                unit_faces.extend(surf_set);
            }
        }
    }

    apply_set_modification(sel, unit_faces, unit_edges, BTreeSet::new(), mode);
}

pub fn select_all_elements(graph: &TopologicalGraph, sel: &mut SelectionSet, hidden_geometry: bool) {
    sel.clear();
    let skip_mask = if hidden_geometry {
        edge_flags::HIDDEN
    } else {
        edge_flags::HIDDEN | edge_flags::USER_HIDDEN | edge_flags::SOFT
    };
    for (&eid, e) in &graph.edges {
        if (e.flags & skip_mask) == 0 {
            sel.edges.insert(eid);
        }
    }
    for &fid in graph.faces.keys() {
        sel.faces.insert(fid);
    }
}

pub fn invert_selection_elements(graph: &TopologicalGraph, sel: &mut SelectionSet, hidden_geometry: bool) {
    let skip_mask = if hidden_geometry {
        edge_flags::HIDDEN
    } else {
        edge_flags::HIDDEN | edge_flags::USER_HIDDEN | edge_flags::SOFT
    };
    let mut new_edges = BTreeSet::new();
    for (&eid, e) in &graph.edges {
        if (e.flags & skip_mask) == 0 && !sel.edges.contains(&eid) {
            new_edges.insert(eid);
        }
    }
    let mut new_faces = BTreeSet::new();
    for &fid in graph.faces.keys() {
        if !sel.faces.contains(&fid) {
            new_faces.insert(fid);
        }
    }
    sel.edges = new_edges;
    sel.faces = new_faces;
    sel.vertices.clear();
}

pub fn select_connected_action(graph: &TopologicalGraph, sel: &mut SelectionSet, action: &str) {
    match action {
        "BOUNDING_EDGES" => {
            let sel_faces_copy = sel.faces.clone();
            for &fid in &sel_faces_copy {
                if let Some(f) = graph.faces.get(&fid) {
                    for eid in collect_face_boundary_edges(f, graph) {
                        if let Some(e) = graph.edges.get(&eid) {
                            let is_internal_soft = (e.flags & edge_flags::SOFT) != 0
                                && e.adjacent_faces.iter().filter(|af| sel_faces_copy.contains(af)).count() >= 2;
                            if !is_internal_soft && (e.flags & (edge_flags::HIDDEN | edge_flags::USER_HIDDEN)) == 0 {
                                sel.edges.insert(eid);
                            }
                        }
                    }
                }
            }
        }
        "CONNECTED_FACES" => {
            let mut add_faces = BTreeSet::new();
            for &eid in &sel.edges {
                if let Some(e) = graph.edges.get(&eid) {
                    for &af in &e.adjacent_faces {
                        add_faces.extend(collect_smooth_surface_faces(graph, af));
                    }
                }
            }
            for &fid in &sel.faces {
                if let Some(f) = graph.faces.get(&fid) {
                    for eid in collect_face_boundary_edges(f, graph) {
                        if let Some(e) = graph.edges.get(&eid) {
                            for &af in &e.adjacent_faces {
                                add_faces.extend(collect_smooth_surface_faces(graph, af));
                            }
                        }
                    }
                }
            }
            sel.faces.extend(add_faces);
        }
        _ => {
            // "ALL_CONNECTED"
            let mut queue_v: Vec<VertexId> = Vec::new();
            for &fid in &sel.faces {
                if let Some(f) = graph.faces.get(&fid) {
                    queue_v.extend(f.outer_loop.iter().copied());
                    for h in &f.holes {
                        queue_v.extend(h.iter().copied());
                    }
                }
            }
            for &eid in &sel.edges {
                if let Some(e) = graph.edges.get(&eid) {
                    queue_v.push(e.v1);
                    queue_v.push(e.v2);
                }
            }
            let mut visited_v: BTreeSet<VertexId> = queue_v.iter().copied().collect();
            while let Some(v) = queue_v.pop() {
                for e in graph.edges.values() {
                    if e.v1 == v && visited_v.insert(e.v2) {
                        queue_v.push(e.v2);
                    } else if e.v2 == v && visited_v.insert(e.v1) {
                        queue_v.push(e.v1);
                    }
                }
            }
            for (&eid, e) in &graph.edges {
                if (e.flags & (edge_flags::HIDDEN | edge_flags::USER_HIDDEN)) == 0
                    && visited_v.contains(&e.v1)
                    && visited_v.contains(&e.v2)
                {
                    sel.edges.insert(eid);
                }
            }
            for (&fid, f) in &graph.faces {
                if f.outer_loop.iter().all(|v| visited_v.contains(v)) {
                    sel.faces.insert(fid);
                }
            }
        }
    }
}

/// Suelda las cadenas continuas de aristas seleccionadas en Curvas Soldadas (`Weld Edges`)
pub fn weld_selected_edges(graph: &mut TopologicalGraph, sel: &SelectionSet) -> usize {
    let selected: BTreeSet<EdgeId> = sel
        .edges
        .iter()
        .copied()
        .filter(|eid| graph.edges.contains_key(eid))
        .collect();
    if selected.len() < 2 {
        return 0;
    }

    let mut adj: BTreeMap<VertexId, Vec<EdgeId>> = BTreeMap::new();
    for &eid in &selected {
        let e = &graph.edges[&eid];
        adj.entry(e.v1).or_default().push(eid);
        adj.entry(e.v2).or_default().push(eid);
    }

    let mut visited: BTreeSet<EdgeId> = BTreeSet::new();
    let mut welded_total = 0usize;

    // Extraer cadenas máximas que no crucen vértices de grado >= 3 dentro de la selección
    for &start_eid in &selected {
        if visited.contains(&start_eid) {
            continue;
        }
        let mut chain: Vec<EdgeId> = vec![start_eid];
        visited.insert(start_eid);
        let e0 = &graph.edges[&start_eid];

        for &start_dir_v in &[e0.v1, e0.v2] {
            let mut curr_v = start_dir_v;
            loop {
                let Some(inc) = adj.get(&curr_v) else {
                    break;
                };
                if inc.len() != 2 {
                    break;
                }
                let next_eid = if !visited.contains(&inc[0]) {
                    inc[0]
                } else if !visited.contains(&inc[1]) {
                    inc[1]
                } else {
                    break;
                };
                visited.insert(next_eid);
                chain.push(next_eid);
                let ne = &graph.edges[&next_eid];
                curr_v = if ne.v1 == curr_v { ne.v2 } else { ne.v1 };
            }
        }

        if chain.len() >= 2 {
            let new_cid = graph.allocate_curve_id();
            for eid in chain {
                if let Some(e) = graph.edges.get_mut(&eid) {
                    e.curve_id = Some(new_cid);
                    welded_total += 1;
                }
            }
        }
    }

    welded_total
}

/// Explota cualquier Curva Soldada seleccionada en segmentos individuales (`Explode Curve`)
pub fn explode_selected_curves(graph: &mut TopologicalGraph, sel: &SelectionSet) -> usize {
    let mut target_eids: BTreeSet<EdgeId> = BTreeSet::new();
    for &eid in &sel.edges {
        target_eids.extend(collect_welded_curve_edges(graph, eid));
    }
    let mut count = 0usize;
    for eid in target_eids {
        if let Some(e) = graph.edges.get_mut(&eid) {
            if e.curve_id.is_some() {
                e.curve_id = None;
                count += 1;
            }
        }
    }
    count
}

/// Extrae la selección activa en sus coordenadas locales exactas (sin desplazar por `min_pt`) para `Copy` / `Cut` / `Paste in Place`
pub fn extract_selection_for_clipboard(
    src_graph: &mut TopologicalGraph,
    sel: &mut SelectionSet,
    remove_source: bool,
) -> Result<TopologicalGraph, String> {
    sel.sanitize(src_graph);
    if sel.faces.is_empty() && sel.edges.is_empty() {
        return Err("No hay caras ni aristas seleccionadas para copiar".to_string());
    }

    let mut edges_to_copy: BTreeSet<EdgeId> = sel.edges.clone();
    for &fid in &sel.faces {
        if let Some(f) = src_graph.faces.get(&fid) {
            for eid in collect_face_boundary_edges(f, src_graph) {
                edges_to_copy.insert(eid);
            }
        }
    }
    if edges_to_copy.is_empty() {
        return Err("No hay aristas válidas en la selección".to_string());
    }

    let mut clip_graph = TopologicalGraph::new();
    let mut curve_map: BTreeMap<u64, u64> = BTreeMap::new();
    let mut meta_list: Vec<(DVec3, DVec3, i32, bool, Option<DVec3>, Option<u64>)> = Vec::new();
    for &eid in &edges_to_copy {
        let e = &src_graph.edges[&eid];
        let p1 = src_graph.vertices[&e.v1];
        let p2 = src_graph.vertices[&e.v2];
        clip_graph.add_sticky_segment_full(p1, p2, e.user_drawn, false, false);
        let mapped_cid = e.curve_id.map(|oc| {
            *curve_map
                .entry(oc)
                .or_insert_with(|| clip_graph.allocate_curve_id())
        });
        meta_list.push((p1, p2, e.flags, e.is_smooth_curve, e.curve_center, mapped_cid));
    }

    for edge in clip_graph.edges.values_mut() {
        let ea = clip_graph.vertices[&edge.v1];
        let eb = clip_graph.vertices[&edge.v2];
        for &(ma, mb, fl, sm, cc, cid) in &meta_list {
            if TopologicalGraph::is_point_on_segment_3d(ea, ma, mb, EPSILON * 5.0)
                && TopologicalGraph::is_point_on_segment_3d(eb, ma, mb, EPSILON * 5.0)
            {
                edge.flags = fl;
                edge.is_smooth_curve = sm;
                edge.curve_center = cc;
                edge.curve_id = cid;
            }
        }
    }
    rebuild_faces(&mut clip_graph);

    if remove_source {
        let mut needed_by_unselected: BTreeSet<EdgeId> = BTreeSet::new();
        for (&fid, f) in &src_graph.faces {
            if !sel.faces.contains(&fid) {
                for eid in collect_face_boundary_edges(f, src_graph) {
                    needed_by_unselected.insert(eid);
                }
            }
        }
        for &fid in &sel.faces {
            if let Some(f) = src_graph.faces.get(&fid) {
                let f_edges = collect_face_boundary_edges(f, src_graph);
                if f_edges.iter().all(|eid| needed_by_unselected.contains(eid)) {
                    src_graph
                        .void_cycles
                        .insert(canonical_cycle_signature(&f.outer_loop));
                }
            }
        }
        for &eid in &edges_to_copy {
            if !needed_by_unselected.contains(&eid) {
                src_graph.remove_edge(eid);
            }
        }
        src_graph.prune_orphan_vertices();
        let edge_lookup = &src_graph.edge_lookup;
        let cycle_valid = |cyc: &Vec<VertexId>| -> bool {
            let n = cyc.len();
            n >= 3
                && (0..n).all(|i| {
                    let a = cyc[i];
                    let b = cyc[(i + 1) % n];
                    let key = if a < b { (a, b) } else { (b, a) };
                    edge_lookup.contains_key(&key)
                })
        };
        src_graph.void_cycles.retain(cycle_valid);
        src_graph.flipped_cycles.retain(cycle_valid);
        sel.clear();
        rebuild_faces(src_graph);
    }

    Ok(clip_graph)
}

/// Elimina las caras y/o aristas seleccionadas del grafo (`Supr` / `X`)
pub fn delete_selected_elements(
    graph: &mut TopologicalGraph,
    sel: &mut SelectionSet,
) -> (usize, usize) {
    sel.sanitize(graph);
    if sel.is_empty() {
        return (0, 0);
    }

    if !sel.vertices.is_empty() {
        for (&id, edge) in &graph.edges {
            if sel.vertices.contains(&edge.v1) || sel.vertices.contains(&edge.v2) {
                sel.edges.insert(id);
            }
        }
    }
    let deleted_faces = sel.faces.len();
    let deleted_edges = sel.edges.len();

    // 1. Si se seleccionaron caras, registrar sus contornos en `void_cycles` por si sus aristas permanecen
    for &fid in &sel.faces {
        if let Some(face) = graph.faces.get(&fid) {
            graph
                .void_cycles
                .insert(canonical_cycle_signature(&face.outer_loop));
        }
    }

    // 2. Eliminar aristas seleccionadas explícitamente
    for &eid in &sel.edges {
        graph.remove_edge(eid);
    }

    graph.prune_orphan_vertices();

    // Limpiar `void_cycles` y `flipped_cycles` cuyas aristas ya no existan completas
    let edge_lookup = &graph.edge_lookup;
    let cycle_valid = |cyc: &Vec<VertexId>| -> bool {
        let n = cyc.len();
        if n < 3 {
            return false;
        }
        for i in 0..n {
            let a = cyc[i];
            let b = cyc[(i + 1) % n];
            let key = if a < b { (a, b) } else { (b, a) };
            if !edge_lookup.contains_key(&key) {
                return false;
            }
        }
        true
    };
    graph.void_cycles.retain(cycle_valid);
    graph.flipped_cycles.retain(cycle_valid);

    sel.clear();
    rebuild_faces(graph);
    (deleted_faces, deleted_edges)
}

/// Detecta qué arista o guía constructiva está bajo el cursor del Borrador (`Sketch Eraser`):
/// Devuelve `("EDGE", eid)`, `("GUIDE_LINE", idx)`, `("GUIDE_POINT", idx)` o `("NONE", 0)`.
#[allow(clippy::too_many_arguments)]
pub fn pick_eraser_target(
    graph: &TopologicalGraph,
    ray_origin: DVec3,
    ray_dir: DVec3,
    view_proj: DMat4,
    model_matrix: DMat4,
    viewport: DVec2,
    mouse_px: DVec2,
    tol_px: f64,
    include_hidden_soft: bool,
    ignore_occlusion: bool,
    check_guides: bool,
) -> (&'static str, u64) {
    let ray_u = ray_dir.normalize_or_zero();
    let front_face_depth = if ignore_occlusion {
        None
    } else {
        pick_face_by_ray(graph, ray_origin, ray_dir, model_matrix).map(|fh| {
            let hw = DVec3::from_array(fh.hit_world);
            (hw - ray_origin).dot(ray_u)
        })
    };

    let mut best_hit: Option<(&'static str, u64, f64)> = None;

    for (&eid, edge) in &graph.edges {
        if (edge.flags & edge_flags::HIDDEN) != 0 {
            continue;
        }
        if !include_hidden_soft
            && (edge.flags & (edge_flags::USER_HIDDEN | edge_flags::SOFT)) != 0
        {
            continue;
        }
        let p1_w = model_matrix.transform_point3(graph.vertices[&edge.v1]);
        let p2_w = model_matrix.transform_point3(graph.vertices[&edge.v2]);
        let (pt_w, ray_t) = closest_seg_pt_and_ray_depth(p1_w, p2_w, ray_origin, ray_u);
        if ray_t <= 1e-5 {
            continue;
        }
        if let Some(f_depth) = front_face_depth {
            let depth_margin = (f_depth * 0.035).max(0.025);
            if ray_t > f_depth + depth_margin {
                continue;
            }
        }
        if let Some(px) = project_world_to_px(&view_proj, viewport, pt_w) {
            let d_px = px.distance(mouse_px);
            if d_px <= tol_px && best_hit.map_or(true, |(_, _, bd)| d_px < bd) {
                best_hit = Some(("EDGE", eid, d_px));
            }
        }
    }

    if check_guides {
        for (idx, gp) in graph.guide_points.iter().enumerate() {
            let pw = model_matrix.transform_point3(gp.pos);
            let ray_t = (pw - ray_origin).dot(ray_u);
            if ray_t <= 1e-5 {
                continue;
            }
            if let Some(px) = project_world_to_px(&view_proj, viewport, pw) {
                let d_px = px.distance(mouse_px);
                if d_px <= tol_px + 2.0 && best_hit.map_or(true, |(_, _, bd)| d_px < bd) {
                    best_hit = Some(("GUIDE_POINT", idx as u64, d_px));
                }
            }
        }

        for (idx, gl) in graph.guide_lines.iter().enumerate() {
            let go_w = model_matrix.transform_point3(gl.origin);
            let gd_w = model_matrix.transform_vector3(gl.dir).normalize_or_zero();
            if gd_w.length_squared() < 0.5 {
                continue;
            }
            // Tramo largo centrado alrededor del origen del rayo para proyectar en pantalla
            let s0 = (ray_origin - go_w).dot(gd_w);
            let a_w = go_w + gd_w * (s0 - 200.0);
            let b_w = go_w + gd_w * (s0 + 200.0);
            let (pt_w, ray_t) = closest_seg_pt_and_ray_depth(a_w, b_w, ray_origin, ray_u);
            if ray_t <= 1e-5 {
                continue;
            }
            if let Some(px) = project_world_to_px(&view_proj, viewport, pt_w) {
                let d_px = px.distance(mouse_px);
                if d_px <= tol_px && best_hit.map_or(true, |(_, _, bd)| d_px < bd) {
                    best_hit = Some(("GUIDE_LINE", idx as u64, d_px));
                }
            }
        }
    }

    best_hit.map_or(("NONE", 0), |(k, id, _)| (k, id))
}

/// Aplica en lote la acción del Borrador (`"ERASE"`, `"SOFTEN"`, `"HIDE"`, `"UNSOFTEN_UNHIDE"`)
pub fn apply_eraser_batch(
    graph: &mut TopologicalGraph,
    sel: &mut SelectionSet,
    mode: &str,
    edge_ids: &[EdgeId],
    guide_line_indices: &[usize],
    guide_point_indices: &[usize],
) -> usize {
    let mut modified = 0usize;
    match mode {
        "SOFTEN" => {
            for &eid in edge_ids {
                if let Some(e) = graph.edges.get_mut(&eid) {
                    let new_f = (e.flags | edge_flags::SOFT) & !edge_flags::USER_HIDDEN;
                    if e.flags != new_f {
                        e.flags = new_f;
                        modified += 1;
                    }
                }
            }
        }
        "HIDE" => {
            for &eid in edge_ids {
                if let Some(e) = graph.edges.get_mut(&eid) {
                    let new_f = (e.flags | edge_flags::USER_HIDDEN) & !edge_flags::SOFT;
                    if e.flags != new_f {
                        e.flags = new_f;
                        modified += 1;
                    }
                }
            }
        }
        "UNSOFTEN_UNHIDE" => {
            for &eid in edge_ids {
                if let Some(e) = graph.edges.get_mut(&eid) {
                    let new_f = e.flags & !(edge_flags::SOFT | edge_flags::USER_HIDDEN);
                    if e.flags != new_f {
                        e.flags = new_f;
                        modified += 1;
                    }
                }
            }
        }
        _ => {
            // "ERASE"
            let unique_eids: BTreeSet<EdgeId> = edge_ids.iter().copied().collect();
            for eid in unique_eids {
                if graph.remove_edge(eid).is_some() {
                    modified += 1;
                }
            }
            let mut gl_idxs: Vec<usize> = guide_line_indices
                .iter()
                .copied()
                .collect::<BTreeSet<_>>()
                .into_iter()
                .collect();
            gl_idxs.sort_unstable_by(|a, b| b.cmp(a));
            for idx in gl_idxs {
                if idx < graph.guide_lines.len() {
                    graph.guide_lines.remove(idx);
                    modified += 1;
                }
            }
            let mut gp_idxs: Vec<usize> = guide_point_indices
                .iter()
                .copied()
                .collect::<BTreeSet<_>>()
                .into_iter()
                .collect();
            gp_idxs.sort_unstable_by(|a, b| b.cmp(a));
            for idx in gp_idxs {
                if idx < graph.guide_points.len() {
                    graph.guide_points.remove(idx);
                    modified += 1;
                }
            }
            if modified > 0 {
                graph.prune_orphan_vertices();
                let edge_lookup = &graph.edge_lookup;
                let cycle_valid = |cyc: &Vec<VertexId>| -> bool {
                    let n = cyc.len();
                    n >= 3
                        && (0..n).all(|i| {
                            let a = cyc[i];
                            let b = cyc[(i + 1) % n];
                            let key = if a < b { (a, b) } else { (b, a) };
                            edge_lookup.contains_key(&key)
                        })
                };
                graph.void_cycles.retain(cycle_valid);
                graph.flipped_cycles.retain(cycle_valid);
                rebuild_faces(graph);
                sel.sanitize(graph);
            }
        }
    }
    modified
}

/// Extrae únicamente las caras y aristas seleccionadas hacia un nuevo `TopologicalGraph` aislado (`Ctrl+G`),
/// preservando en `src_graph` cualquier arista compartida que aún necesiten caras vecinas no seleccionadas!
pub fn group_selected_elements(
    src_graph: &mut TopologicalGraph,
    sel: &mut SelectionSet,
) -> Result<(TopologicalGraph, DVec3), String> {
    sel.sanitize(src_graph);
    if sel.is_empty() {
        return Err("Selecciona primero una o más caras/aristas con Sketch Select".to_string());
    }

    let mut edges_to_copy: BTreeSet<EdgeId> = sel.edges.clone();
    for &fid in &sel.faces {
        if let Some(f) = src_graph.faces.get(&fid) {
            for eid in collect_face_boundary_edges(f, src_graph) {
                edges_to_copy.insert(eid);
            }
        }
    }

    if edges_to_copy.is_empty() {
        return Err("No hay aristas válidas en la selección".to_string());
    }

    let mut min_pt = DVec3::splat(f64::INFINITY);
    for &eid in &edges_to_copy {
        let e = &src_graph.edges[&eid];
        min_pt = min_pt
            .min(src_graph.vertices[&e.v1])
            .min(src_graph.vertices[&e.v2]);
    }

    let mut new_graph = TopologicalGraph::new();
    for &eid in &edges_to_copy {
        let e = &src_graph.edges[&eid];
        let p1 = src_graph.vertices[&e.v1] - min_pt;
        let p2 = src_graph.vertices[&e.v2] - min_pt;
        new_graph.add_sticky_segment_full(p1, p2, e.user_drawn, false, false);
    }

    // Si una cara no fue seleccionada dentro del bucle de aristas copiadas (p.ej. hueco de ventana en muro agrupado),
    // preservar los huecos vaciados que caen en el subconjunto
    let copied_verts: BTreeSet<VertexId> = edges_to_copy
        .iter()
        .flat_map(|eid| {
            let e = &src_graph.edges[eid];
            [e.v1, e.v2]
        })
        .collect();

    for cyc in &src_graph.void_cycles {
        if cyc.iter().all(|v| copied_verts.contains(v)) {
            let pts: Vec<DVec3> = cyc
                .iter()
                .map(|v| src_graph.vertices[v] - min_pt)
                .collect();
            if let Some(chain) = new_graph.find_vertices_along_loop(&pts) {
                new_graph
                    .void_cycles
                    .insert(canonical_cycle_signature(&chain));
            }
        }
    }
    rebuild_faces(&mut new_graph);

    // Determinar qué aristas siguen siendo necesarias por caras NO seleccionadas en `src_graph`
    let mut needed_by_unselected: BTreeSet<EdgeId> = BTreeSet::new();
    for (&fid, f) in &src_graph.faces {
        if !sel.faces.contains(&fid) {
            for eid in collect_face_boundary_edges(f, src_graph) {
                needed_by_unselected.insert(eid);
            }
        }
    }

    // Marcar como `void_cycles` las caras seleccionadas cuyas aristas permanecen en `src_graph`
    for &fid in &sel.faces {
        if let Some(f) = src_graph.faces.get(&fid) {
            let f_edges = collect_face_boundary_edges(f, src_graph);
            if f_edges.iter().all(|eid| needed_by_unselected.contains(eid)) {
                src_graph
                    .void_cycles
                    .insert(canonical_cycle_signature(&f.outer_loop));
            }
        }
    }

    // Eliminar de `src_graph` las aristas copiadas que ya ninguna cara restante necesita
    for &eid in &edges_to_copy {
        if !needed_by_unselected.contains(&eid) {
            src_graph.remove_edge(eid);
        }
    }

    src_graph.prune_orphan_vertices();
    src_graph.void_cycles.retain(|cyc| {
        let n = cyc.len();
        n >= 3
            && (0..n).all(|i| {
                let a = cyc[i];
                let b = cyc[(i + 1) % n];
                let key = if a < b { (a, b) } else { (b, a) };
                src_graph.edge_lookup.contains_key(&key)
            })
    });

    sel.clear();
    rebuild_faces(src_graph);

    Ok((new_graph, min_pt))
}

/// Exporta buffers GPU de la selección activa: `(line_pairs_f32, tri_verts_f32)` en espacio local.
/// Solo resalta con líneas azules gruesas las aristas explícitamente seleccionadas en `sel.edges`
/// (así las caras simples y las superficies curvas brillan en azul limpio sin rayas internas `SOFT`).
pub fn export_selection_buffers(
    graph: &TopologicalGraph,
    sel: &SelectionSet,
    planes: &[(DVec3, DVec3)],
) -> (Vec<[f32; 3]>, Vec<[f32; 3]>) {
    let mut tris_out: Vec<[f32; 3]> = Vec::new();

    for &fid in &sel.faces {
        if let Some(face) = graph.faces.get(&fid) {
            for [va, vb, vc] in triangulate_face(face, &graph.vertices) {
                crate::mesher::append_selection_triangle(
                    &mut tris_out, [va, vb, vc].map(|vid| graph.vertices[&vid]), planes,
                );
            }
        }
    }

    let mut lines_out = Vec::with_capacity(sel.edges.len() * 2);
    for &eid in &sel.edges {
        if let Some(e) = graph.edges.get(&eid) {
            let p1 = graph.vertices[&e.v1];
            let p2 = graph.vertices[&e.v2];
            if let Some((a, b)) = crate::mesher::clip_segment_by_planes(p1, p2, planes) {
                lines_out.extend([a.as_vec3().to_array(), b.as_vec3().to_array()]);
            }
        }
    }

    (lines_out, tris_out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::operations::{add_sticky_polyline, push_pull_face};

    #[test]
    fn test_select_two_faces_of_cube_and_group_them_detaches_cleanly() {
        let mut g = TopologicalGraph::new();
        add_sticky_polyline(
            &mut g,
            &[
                DVec3::new(0.0, 0.0, 0.0),
                DVec3::new(4.0, 0.0, 0.0),
                DVec3::new(4.0, 3.0, 0.0),
                DVec3::new(0.0, 3.0, 0.0),
            ],
            true,
            true,
        );
        let floor_id = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, floor_id, 3.0).unwrap();
        assert_eq!(g.faces.len(), 6);

        // Seleccionar ÚNICAMENTE el techo (Z=3) y la pared frontal (Y=0) y agruparlos con Ctrl+G!
        let roof_id = g
            .faces
            .values()
            .find(|f| f.normal.z.abs() > 0.99 && (f.plane_d - 3.0).abs() < 1e-4)
            .unwrap()
            .id;
        let front_id = g
            .faces
            .values()
            .find(|f| f.normal.y.abs() > 0.99 && f.plane_d.abs() < 1e-4)
            .unwrap()
            .id;

        let mut sel = SelectionSet::default();
        apply_click_selection(&g, &mut sel, "FACE", roof_id, 1, false);
        apply_click_selection(&g, &mut sel, "FACE", front_id, 1, true); // Shift+Click!
        assert_eq!(sel.faces.len(), 2);

        let (grp, _pivot) = group_selected_elements(&mut g, &mut sel).expect("group 2 faces");
        // El nuevo grupo tiene exactamente esas 2 caras (techo + frente), y el cubo original conserva las otras 4 caras!
        assert_eq!(grp.faces.len(), 2);
        assert_eq!(g.faces.len(), 4);
    }

    #[test]
    fn test_triple_click_and_delete_face() {
        let mut g = TopologicalGraph::new();
        add_sticky_polyline(
            &mut g,
            &[
                DVec3::new(0.0, 0.0, 0.0),
                DVec3::new(3.0, 0.0, 0.0),
                DVec3::new(3.0, 3.0, 0.0),
                DVec3::new(0.0, 3.0, 0.0),
            ],
            true,
            true,
        );
        let fid = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, fid, 2.0).unwrap();

        let mut sel = SelectionSet::default();
        // Borrar solo la tapa superior -> caja abierta de 5 caras!
        let roof_id = g
            .faces
            .values()
            .find(|f| f.normal.z.abs() > 0.99 && (f.plane_d - 2.0).abs() < 1e-4)
            .unwrap()
            .id;
        apply_click_selection(&g, &mut sel, "FACE", roof_id, 1, false);
        delete_selected_elements(&mut g, &mut sel);
        assert_eq!(g.faces.len(), 5);

        // Triple clic sobre cualquiera de las caras restantes -> selecciona las 5 caras y 12 aristas!
        let any_f = *g.faces.keys().next().unwrap();
        apply_click_selection(&g, &mut sel, "FACE", any_f, 3, false);
        assert_eq!(sel.faces.len(), 5);
        assert_eq!(sel.edges.len(), 12);
    }

    #[test]
    fn test_curved_surface_and_welded_curve_selection_modes() {
        use crate::operations::{
            add_sticky_curve_polyline, compute_circle_or_polygon, push_pull_face_ex,
        };

        // Crear círculo de 12 lados en Z=0 y extruirlo +3m en Z -> cilindro con 12 caras laterales SOFT + 2 tapas planas!
        let mut g = TopologicalGraph::new();
        let (c_pts, _) =
            compute_circle_or_polygon(DVec3::ZERO, DVec3::new(2.0, 0.0, 0.0), DVec3::Z, 12).unwrap();
        add_sticky_curve_polyline(&mut g, &c_pts, true, Some(DVec3::ZERO), true);
        let base_fid = *g.faces.keys().next().unwrap();
        push_pull_face_ex(&mut g, base_fid, 3.0, false).unwrap();
        assert_eq!(g.faces.len(), 14); // 12 laterales + 2 tapas

        // 1) 1 Clic en 1 sola faceta lateral curva (sin Alt+Z) -> selecciona TODAS las 12 facetas curvas laterales, 0 tapas!
        let one_side_fid = g
            .faces
            .values()
            .find(|f| f.normal.z.abs() < 0.1)
            .unwrap()
            .id;
        let mut sel = SelectionSet::default();
        apply_click_selection_ex(&g, &mut sel, "FACE", one_side_fid, 1, "REPLACE", false);
        assert_eq!(sel.faces.len(), 12);
        assert!(sel.edges.is_empty());

        // Con `hidden_geometry = true` (Alt+Z activo) -> selecciona SOLO esa 1 faceta plana!
        apply_click_selection_ex(&g, &mut sel, "FACE", one_side_fid, 1, "REPLACE", true);
        assert_eq!(sel.faces.len(), 1);

        // 2) Doble clic en faceta curva -> las 12 facetas curvas + los 24 bordes duros de ambos aros (0 generatrices SOFT)!
        apply_click_selection_ex(&g, &mut sel, "FACE", one_side_fid, 2, "REPLACE", false);
        assert_eq!(sel.faces.len(), 12);
        assert_eq!(sel.edges.len(), 24);

        // 3) 1 Clic en 1 solo segmento del aro superior Z=3 -> selecciona los 12 segmentos soldados del aro superior!
        let one_top_rim_eid = g
            .edges
            .iter()
            .find(|(_, e)| {
                (g.vertices[&e.v1].z - 3.0).abs() < 1e-6 && (g.vertices[&e.v2].z - 3.0).abs() < 1e-6
            })
            .map(|(&eid, _)| eid)
            .unwrap();
        apply_click_selection_ex(&g, &mut sel, "EDGE", one_top_rim_eid, 1, "REPLACE", false);
        assert_eq!(sel.edges.len(), 12);

        // 4) Si trazamos una cuerda/diámetro sobre la tapa superior Z=3 de (-2,0,3) a (2,0,3), divide el aro en 2 arcos de 6!
        g.add_sticky_segment(DVec3::new(-2.0, 0.0, 3.0), DVec3::new(2.0, 0.0, 3.0));
        let arc_half_eid = g
            .edges
            .iter()
            .find(|(_, e)| {
                e.curve_id.is_some()
                    && (g.vertices[&e.v1].z - 3.0).abs() < 1e-6
                    && g.vertices[&e.v1].y > 0.1
                    && g.vertices[&e.v2].y > 0.1
            })
            .map(|(&eid, _)| eid)
            .unwrap();
        apply_click_selection_ex(&g, &mut sel, "EDGE", arc_half_eid, 1, "REPLACE", false);
        assert_eq!(sel.edges.len(), 6);

        // 5) Explotar curva -> 1 clic selecciona solo 1 segmento; Soldar (`weld_selected_edges`) -> vuelve a seleccionar los 6!
        assert_eq!(explode_selected_curves(&mut g, &sel), 6);
        apply_click_selection_ex(&g, &mut sel, "EDGE", arc_half_eid, 1, "REPLACE", false);
        assert_eq!(sel.edges.len(), 1);
    }
}


#[cfg(test)]
mod control_tests {
    use super::*;

    #[test]
    fn screen_pick_and_section_filter_match_control_display() {
        let mut g = TopologicalGraph::new();
        g.add_sticky_segment_full(-DVec3::Z, DVec3::Z, true, false, false);
        let mut sel = SelectionSet::default();
        let pick = |s: &mut SelectionSet, planes: &[(DVec3, DVec3)], radius| {
            select_controls(&g, s, DMat4::IDENTITY, DVec2::splat(100.), DVec2::splat(50.),
                            DVec2::splat(51.), radius, "REPLACE", planes, |_| Ok::<_, ()>(true)).unwrap()
        };
        assert_eq!(pick(&mut sel, &[], 9.), 1);
        assert_eq!(g.vertices[sel.vertices.first().unwrap()], -DVec3::Z);
        assert_eq!(pick(&mut sel, &[], 0.), 2);
        assert_eq!(pick(&mut sel, &[(DVec3::ZERO, DVec3::Z)], 9.), 1);
        assert_eq!(g.vertices[sel.vertices.first().unwrap()], DVec3::Z);
    }
}
