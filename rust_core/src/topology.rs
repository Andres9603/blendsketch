use glam::DVec3;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};

/// Tolerancia espacial de soldadura e intersección: 1 micra (1e-6 metros)
pub const EPSILON: f64 = 1e-6;
/// Tolerancia paramétrica mínima para comparaciones adimensionales
pub const PARAM_EPS: f64 = 1e-9;

/// Banderas compatibles con shaders CAD externos (atributo `sketch_edge_flags` en Blender)
pub mod edge_flags {
    pub const HARD: i32 = 0;
    pub const SOFT: i32 = 1;
    pub const HIDDEN: i32 = 2;
    pub const PROFILE: i32 = 4;
    pub const USER_HIDDEN: i32 = 8;
}

pub type VertexId = u64;
pub type EdgeId = u64;
pub type FaceId = u64;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GuideLine {
    pub origin: DVec3,
    pub dir: DVec3,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GuidePoint {
    pub pos: DVec3,
    pub anchor: Option<DVec3>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Dimension3D {
    pub p1: DVec3,
    pub p2: DVec3,
    /// Vector perpendicular desde la línea base `p1..p2` hasta la línea de cota acotada
    pub offset_vec: DVec3,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Edge {
    pub v1: VertexId,
    pub v2: VertexId,
    pub flags: i32,
    /// `true` si la arista fue trazada explícitamente por el usuario (no se fusiona sola en planos coplanares)
    pub user_drawn: bool,
    /// Caras adyacentes (radial / no-manifold: 0, 1, 2 o 3+ caras en uniones "T")
    pub adjacent_faces: Vec<FaceId>,
    /// `true` si pertenece a un Círculo o Arco curvo (suaviza generatrices `SOFT` al extruir)
    pub is_smooth_curve: bool,
    /// Centro 3D local del Círculo, Polígono o Arco al que pertenece esta arista (para imán `CENTER`)
    pub curve_center: Option<DVec3>,
    /// Identificador de Curva Soldada (`Curve` estilo SketchUp: Círculo, Polígono, Arco o `Weld Edges`)
    #[serde(default)]
    pub curve_id: Option<u64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Face {
    pub id: FaceId,
    pub normal: DVec3,
    pub plane_d: f64,
    pub basis_u: DVec3,
    pub basis_v: DVec3,
    /// Contorno exterior orientado CCW visto contra `normal`
    pub outer_loop: Vec<VertexId>,
    /// Contornos interiores (huecos) orientados CW vistos contra `normal`
    pub holes: Vec<Vec<VertexId>>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct TopologicalGraph {
    pub vertices: BTreeMap<VertexId, DVec3>,
    pub edges: BTreeMap<EdgeId, Edge>,
    pub faces: BTreeMap<FaceId, Face>,
    /// Ciclos cerrados explícitamente vaciados (vanos de ventanas/puertas abiertos con Push/Pull)
    #[serde(default)]
    pub void_cycles: BTreeSet<Vec<VertexId>>,
    /// Líneas guía constructivas infinitas (Cinta Métrica `T`)
    #[serde(default)]
    pub guide_lines: Vec<GuideLine>,
    /// Puntos guía constructivos con cola de referencia opcional (Cinta Métrica `T`)
    #[serde(default)]
    pub guide_points: Vec<GuidePoint>,
    /// Ciclos cerrados cuya orientación fue invertida por el usuario (`Reverse Faces` / `Orient Faces`)
    #[serde(default)]
    pub flipped_cycles: BTreeSet<Vec<VertexId>>,
    /// Vértices explícitamente fijados (ej. `Divide Edge`) que no deben fusionarse al sanar colineales
    #[serde(default)]
    pub pinned_vertices: BTreeSet<VertexId>,
    /// Materiales por cara (`canonical_cycle_signature(&face.outer_loop) -> slot_index >= 1`, `0` = sin pintar / default)
    #[serde(default)]
    pub face_materials: BTreeMap<Vec<VertexId>, u16>,
    /// Cotas arquitectónicas 3D persistentes (`Dimensions`)
    #[serde(default)]
    pub dimensions: Vec<Dimension3D>,
    /// Índice rápido para evitar aristas duplicadas entre el mismo par de vértices
    pub(crate) edge_lookup: BTreeMap<(VertexId, VertexId), EdgeId>,
    pub(crate) next_vertex_id: VertexId,
    pub(crate) next_edge_id: EdgeId,
    #[serde(default)]
    pub(crate) next_curve_id: u64,
}

/// Firma canónica invariante a rotación e inversión de sentido de un ciclo simple de vértices
pub fn canonical_cycle_signature(loop_verts: &[VertexId]) -> Vec<VertexId> {
    let n = loop_verts.len();
    if n == 0 {
        return Vec::new();
    }
    let (min_idx, _) = loop_verts
        .iter()
        .enumerate()
        .min_by_key(|&(_, &vid)| vid)
        .unwrap();

    let mut fwd = Vec::with_capacity(n);
    let mut rev = Vec::with_capacity(n);
    for k in 0..n {
        fwd.push(loop_verts[(min_idx + k) % n]);
        rev.push(loop_verts[(min_idx + n - k) % n]);
    }
    if fwd <= rev {
        fwd
    } else {
        rev
    }
}

impl TopologicalGraph {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn allocate_curve_id(&mut self) -> u64 {
        if self.next_curve_id == 0 {
            let max_existing = self
                .edges
                .values()
                .filter_map(|e| e.curve_id)
                .max()
                .unwrap_or(0);
            self.next_curve_id = max_existing + 1;
        }
        let cid = self.next_curve_id;
        self.next_curve_id += 1;
        cid
    }

    pub fn get_face_material(&self, fid: FaceId) -> u16 {
        let Some(f) = self.faces.get(&fid) else {
            return 0;
        };
        let sig = canonical_cycle_signature(&f.outer_loop);
        self.face_materials.get(&sig).copied().unwrap_or(0)
    }

    pub fn set_face_material(&mut self, fid: FaceId, mat_idx: u16) -> bool {
        let Some(f) = self.faces.get(&fid) else {
            return false;
        };
        let sig = canonical_cycle_signature(&f.outer_loop);
        if mat_idx == 0 {
            self.face_materials.remove(&sig);
        } else {
            self.face_materials.insert(sig, mat_idx);
        }
        true
    }

    #[inline]
    fn canonical_pair(a: VertexId, b: VertexId) -> (VertexId, VertexId) {
        if a < b {
            (a, b)
        } else {
            (b, a)
        }
    }

    /// Busca un vértice existente dentro de EPSILON o crea uno nuevo (soldadura espacial)
    pub fn get_or_create_vertex(&mut self, pos: DVec3) -> VertexId {
        let eps_sq = EPSILON * EPSILON;
        for (&vid, &vpos) in &self.vertices {
            if (vpos - pos).length_squared() <= eps_sq {
                return vid;
            }
        }
        let id = self.next_vertex_id;
        self.next_vertex_id += 1;
        self.vertices.insert(id, pos);
        id
    }

    /// Inserta una arista simple sin recalcular intersecciones (uso interno tras dividir)
    pub(crate) fn insert_raw_edge_with_origin(
        &mut self,
        v1: VertexId,
        v2: VertexId,
        flags: i32,
        user_drawn: bool,
    ) -> Option<EdgeId> {
        self.insert_raw_edge_full(v1, v2, flags, user_drawn, false, None)
    }

    pub(crate) fn insert_raw_edge_full(
        &mut self,
        v1: VertexId,
        v2: VertexId,
        flags: i32,
        user_drawn: bool,
        is_smooth_curve: bool,
        curve_center: Option<DVec3>,
    ) -> Option<EdgeId> {
        self.insert_raw_edge_with_curve(v1, v2, flags, user_drawn, is_smooth_curve, curve_center, None)
    }

    #[allow(clippy::too_many_arguments)]
    pub(crate) fn insert_raw_edge_with_curve(
        &mut self,
        v1: VertexId,
        v2: VertexId,
        flags: i32,
        user_drawn: bool,
        is_smooth_curve: bool,
        curve_center: Option<DVec3>,
        curve_id: Option<u64>,
    ) -> Option<EdgeId> {
        if v1 == v2 {
            return None;
        }
        let key = Self::canonical_pair(v1, v2);
        if let Some(&existing_id) = self.edge_lookup.get(&key) {
            if let Some(e) = self.edges.get_mut(&existing_id) {
                if user_drawn {
                    e.user_drawn = true;
                    if flags == edge_flags::HARD {
                        e.flags &= !(edge_flags::SOFT | edge_flags::USER_HIDDEN);
                    }
                }
                if is_smooth_curve {
                    e.is_smooth_curve = true;
                }
                if curve_center.is_some() {
                    e.curve_center = curve_center;
                }
                if curve_id.is_some() {
                    e.curve_id = curve_id;
                }
            }
            return Some(existing_id);
        }
        let id = self.next_edge_id;
        self.next_edge_id += 1;
        self.edges.insert(
            id,
            Edge {
                v1,
                v2,
                flags,
                user_drawn,
                adjacent_faces: Vec::new(),
                is_smooth_curve,
                curve_center,
                curve_id,
            },
        );
        self.edge_lookup.insert(key, id);
        Some(id)
    }

    /// Añade una línea guía infinita evitando duplicar rectas colineales equivalentes
    pub fn add_guide_line(&mut self, origin: DVec3, dir: DVec3) -> bool {
        let d = dir.normalize_or_zero();
        if d.length_squared() < 0.5 {
            return false;
        }
        let exists = self.guide_lines.iter().any(|gl| {
            gl.dir.dot(d).abs() > 1.0 - 1e-6 && (origin - gl.origin).cross(d).length() <= EPSILON * 10.0
        });
        if !exists {
            self.guide_lines.push(GuideLine { origin, dir: d });
        }
        true
    }

    /// Añade un punto guía constructivo evitando duplicados exactos
    pub fn add_guide_point(&mut self, pos: DVec3, anchor: Option<DVec3>) -> bool {
        if let Some(existing) = self
            .guide_points
            .iter_mut()
            .find(|gp| gp.pos.distance_squared(pos) <= EPSILON * EPSILON * 25.0)
        {
            if anchor.is_some() {
                existing.anchor = anchor;
            }
            return true;
        }
        self.guide_points.push(GuidePoint { pos, anchor });
        true
    }

    pub fn clear_guides(&mut self) {
        self.guide_lines.clear();
        self.guide_points.clear();
    }

    pub(crate) fn remove_edge(&mut self, eid: EdgeId) -> Option<Edge> {
        if let Some(edge) = self.edges.remove(&eid) {
            let key = Self::canonical_pair(edge.v1, edge.v2);
            self.edge_lookup.remove(&key);
            Some(edge)
        } else {
            None
        }
    }

    /// Inserta un segmento 3D trazado por el usuario con lógica "pegajosa" y recalcula caras.
    pub fn add_sticky_segment(&mut self, p1: DVec3, p2: DVec3) -> usize {
        self.add_sticky_segment_full(p1, p2, true, true, true)
    }

    /// Versión para operaciones por lotes del usuario (`user_drawn = true` cuando `heal_voids = true`)
    pub fn add_sticky_segment_ex(
        &mut self,
        p1: DVec3,
        p2: DVec3,
        heal_voids: bool,
        rebuild: bool,
    ) -> usize {
        self.add_sticky_segment_full(p1, p2, heal_voids, heal_voids, rebuild)
    }

    /// Inserción pegajosa completa distinguiendo trazos de usuario (`user_drawn = true`)
    /// frente a aristas autogeneradas por extrusión/operaciones (`user_drawn = false`).
    pub fn add_sticky_segment_full(
        &mut self,
        p1: DVec3,
        p2: DVec3,
        user_drawn: bool,
        heal_voids: bool,
        rebuild: bool,
    ) -> usize {
        let new_dir = p2 - p1;
        let new_len_sq = new_dir.length_squared();
        if new_len_sq <= EPSILON * EPSILON {
            return 0;
        }
        let new_len = new_len_sq.sqrt();
        let new_t_eps = (EPSILON / new_len).min(0.5);

        let mut new_seg_splits: Vec<f64> = vec![0.0, 1.0];
        let mut existing_splits: BTreeMap<EdgeId, Vec<(f64, DVec3)>> = BTreeMap::new();

        for (&eid, edge) in &self.edges {
            let a = self.vertices[&edge.v1];
            let b = self.vertices[&edge.v2];
            let old_len = (b - a).length();
            if old_len <= EPSILON {
                continue;
            }
            let old_t_eps = (EPSILON / old_len).min(0.5);

            if let Some((t_new, t_old, pt)) = segment_segment_intersection(p1, p2, a, b, EPSILON) {
                if t_new > new_t_eps && t_new < 1.0 - new_t_eps {
                    new_seg_splits.push(t_new);
                }
                if t_old > old_t_eps && t_old < 1.0 - old_t_eps {
                    existing_splits.entry(eid).or_default().push((t_old, pt));
                }
            }

            if let Some(t_old) = point_param_on_segment(p1, a, b, EPSILON) {
                if t_old > old_t_eps && t_old < 1.0 - old_t_eps {
                    existing_splits.entry(eid).or_default().push((t_old, p1));
                }
            }
            if let Some(t_old) = point_param_on_segment(p2, a, b, EPSILON) {
                if t_old > old_t_eps && t_old < 1.0 - old_t_eps {
                    existing_splits.entry(eid).or_default().push((t_old, p2));
                }
            }
            if let Some(t_new) = point_param_on_segment(a, p1, p2, EPSILON) {
                if t_new > new_t_eps && t_new < 1.0 - new_t_eps {
                    new_seg_splits.push(t_new);
                }
            }
            if let Some(t_new) = point_param_on_segment(b, p1, p2, EPSILON) {
                if t_new > new_t_eps && t_new < 1.0 - new_t_eps {
                    new_seg_splits.push(t_new);
                }
            }
        }

        // Aplicar cortes en las aristas existentes afectadas y actualizar ciclos vaciados si se subdividen
        for (eid, mut splits) in existing_splits {
            if let Some(old_edge) = self.remove_edge(eid) {
                splits.sort_by(|x, y| x.0.total_cmp(&y.0));

                let mut chain_verts = Vec::with_capacity(splits.len() + 2);
                chain_verts.push(old_edge.v1);
                for (_, pt) in splits {
                    let vid = self.get_or_create_vertex(pt);
                    if vid != old_edge.v2 && *chain_verts.last().unwrap() != vid {
                        chain_verts.push(vid);
                    }
                }
                if *chain_verts.last().unwrap() != old_edge.v2 {
                    chain_verts.push(old_edge.v2);
                }

                if chain_verts.len() > 2
                    && (!self.void_cycles.is_empty() || !self.flipped_cycles.is_empty())
                {
                    self.update_cycle_sets_on_split(
                        old_edge.v1,
                        old_edge.v2,
                        &chain_verts[1..chain_verts.len() - 1],
                    );
                }

                for pair in chain_verts.windows(2) {
                    self.insert_raw_edge_with_curve(
                        pair[0],
                        pair[1],
                        old_edge.flags,
                        old_edge.user_drawn,
                        old_edge.is_smooth_curve,
                        old_edge.curve_center,
                        old_edge.curve_id,
                    );
                }
            }
        }

        new_seg_splits.sort_by(|a, b| a.total_cmp(b));

        let mut new_chain_verts: Vec<VertexId> = Vec::with_capacity(new_seg_splits.len());
        for t in new_seg_splits {
            let vid = self.get_or_create_vertex(p1 + new_dir * t);
            if new_chain_verts.last().copied() != Some(vid) {
                new_chain_verts.push(vid);
            }
        }

        let mut created = 0;
        for pair in new_chain_verts.windows(2) {
            let key = Self::canonical_pair(pair[0], pair[1]);
            let prev_state = self
                .edge_lookup
                .get(&key)
                .and_then(|id| self.edges.get(id))
                .map(|e| e.flags);
            let already_existed = prev_state.is_some();
            let was_soft_or_hidden = prev_state
                .map(|fl| (fl & (edge_flags::SOFT | edge_flags::USER_HIDDEN)) != 0)
                .unwrap_or(false);
            if self
                .insert_raw_edge_with_origin(pair[0], pair[1], edge_flags::HARD, user_drawn)
                .is_some()
            {
                if !already_existed || (user_drawn && was_soft_or_hidden) {
                    created += 1;
                }
                if already_existed && heal_voids && !self.void_cycles.is_empty() {
                    // Retrazar explícitamente una arista del marco de un vano cura/cierra ese hueco
                    self.heal_void_cycles_touching_edge(pair[0], pair[1]);
                }
            }
        }

        if rebuild {
            crate::faces::rebuild_faces(self);
        }

        created
    }

    /// Actualiza cualquier firma en `void_cycles` y `flipped_cycles` cuando una arista `(u, v)` se divide
    pub fn update_cycle_sets_on_split(&mut self, u: VertexId, v: VertexId, mids: &[VertexId]) {
        if mids.is_empty() {
            return;
        }
        Self::expand_cycle_set(&mut self.void_cycles, u, v, mids);
        Self::expand_cycle_set(&mut self.flipped_cycles, u, v, mids);
    }

    fn expand_cycle_set(
        target_set: &mut BTreeSet<Vec<VertexId>>,
        u: VertexId,
        v: VertexId,
        mids: &[VertexId],
    ) {
        if target_set.is_empty() {
            return;
        }
        let old_set = std::mem::take(target_set);
        let mut updated_set = BTreeSet::new();

        for cyc in old_set {
            let n = cyc.len();
            let mut expanded = Vec::with_capacity(n + mids.len());
            let mut changed = false;
            for i in 0..n {
                let a = cyc[i];
                let b = cyc[(i + 1) % n];
                expanded.push(a);
                if a == u && b == v {
                    expanded.extend_from_slice(mids);
                    changed = true;
                } else if a == v && b == u {
                    for &m in mids.iter().rev() {
                        expanded.push(m);
                    }
                    changed = true;
                }
            }
            if changed {
                updated_set.insert(canonical_cycle_signature(&expanded));
            } else {
                updated_set.insert(cyc);
            }
        }
        *target_set = updated_set;
    }

    fn heal_void_cycles_touching_edge(&mut self, u: VertexId, v: VertexId) {
        self.void_cycles.retain(|cyc| {
            let n = cyc.len();
            for i in 0..n {
                let a = cyc[i];
                let b = cyc[(i + 1) % n];
                if (a == u && b == v) || (a == v && b == u) {
                    return false;
                }
            }
            true
        });
    }

    /// Devuelve la cadena ordenada de `VertexId` que une colinealmente los puntos de un polígono recién insertado
    pub fn find_vertices_along_loop(&self, pts: &[DVec3]) -> Option<Vec<VertexId>> {
        if pts.len() < 3 {
            return None;
        }
        let mut result: Vec<VertexId> = Vec::new();
        for i in 0..pts.len() {
            let a = pts[i];
            let b = pts[(i + 1) % pts.len()];
            let seg = b - a;
            let len_sq = seg.length_squared();
            if len_sq <= EPSILON * EPSILON {
                continue;
            }
            // Recolectar todos los vértices del grafo que caen sobre el segmento `a..b`
            let mut on_seg: Vec<(f64, VertexId)> = Vec::new();
            for (&vid, &vpos) in &self.vertices {
                if let Some(t) = point_param_on_segment(vpos, a, b, EPSILON * 5.0) {
                    on_seg.push((t, vid));
                }
            }
            if on_seg.len() < 2 {
                return None;
            }
            on_seg.sort_by(|x, y| x.0.total_cmp(&y.0));
            for (_, vid) in on_seg {
                if result.last().copied() != Some(vid) {
                    result.push(vid);
                }
            }
        }
        if result.len() >= 2 && result.first() == result.last() {
            result.pop();
        }
        if result.len() >= 3 {
            Some(result)
        } else {
            None
        }
    }

    /// Fusiona vértices colineales superfluos de grado 2 (p. ej. tras disolver una costura de extrusión)
    pub fn heal_collinear_degree2_vertices(&mut self) {
        let mut changed = true;
        while changed {
            changed = false;
            let mut adj: BTreeMap<VertexId, Vec<EdgeId>> = BTreeMap::new();
            for (&eid, e) in &self.edges {
                adj.entry(e.v1).or_default().push(eid);
                adj.entry(e.v2).or_default().push(eid);
            }

            let mut candidate: Option<(VertexId, EdgeId, EdgeId, VertexId, VertexId)> = None;
            for (&vid, inc) in &adj {
                if inc.len() != 2 || self.pinned_vertices.contains(&vid) {
                    continue;
                }
                let e1 = &self.edges[&inc[0]];
                let e2 = &self.edges[&inc[1]];
                let u = if e1.v1 == vid { e1.v2 } else { e1.v1 };
                let w = if e2.v1 == vid { e2.v2 } else { e2.v1 };
                if u == w {
                    continue;
                }
                let pu = self.vertices[&u];
                let pv = self.vertices[&vid];
                let pw = self.vertices[&w];
                let d1 = (pv - pu).normalize_or_zero();
                let d2 = (pw - pv).normalize_or_zero();
                if d1.dot(d2) > 1.0 - 1e-7 {
                    candidate = Some((vid, inc[0], inc[1], u, w));
                    break;
                }
            }

            if let Some((vid, eid1, eid2, u, w)) = candidate {
                let old1 = self.remove_edge(eid1).unwrap();
                let old2 = self.remove_edge(eid2).unwrap();
                let merged_user = old1.user_drawn && old2.user_drawn;
                let merged_flags = old1.flags & old2.flags;
                let merged_smooth = old1.is_smooth_curve && old2.is_smooth_curve;
                let merged_center = old1.curve_center.or(old2.curve_center);
                let merged_cid = if old1.curve_id == old2.curve_id {
                    old1.curve_id
                } else {
                    None
                };
                self.insert_raw_edge_with_curve(
                    u,
                    w,
                    merged_flags,
                    merged_user,
                    merged_smooth,
                    merged_center,
                    merged_cid,
                );
                self.vertices.remove(&vid);

                if !self.void_cycles.is_empty() {
                    let old_voids = std::mem::take(&mut self.void_cycles);
                    for mut cyc in old_voids {
                        cyc.retain(|&x| x != vid);
                        if cyc.len() >= 3 {
                            self.void_cycles.insert(canonical_cycle_signature(&cyc));
                        }
                    }
                }
                if !self.flipped_cycles.is_empty() {
                    let old_flips = std::mem::take(&mut self.flipped_cycles);
                    for mut cyc in old_flips {
                        cyc.retain(|&x| x != vid);
                        if cyc.len() >= 3 {
                            self.flipped_cycles.insert(canonical_cycle_signature(&cyc));
                        }
                    }
                }
                changed = true;
            }
        }
    }

    /// Elimina todos los vértices huérfanos sin ninguna arista conectada
    pub fn prune_orphan_vertices(&mut self) {
        let mut used = BTreeSet::new();
        for e in self.edges.values() {
            used.insert(e.v1);
            used.insert(e.v2);
        }
        self.vertices.retain(|vid, _| used.contains(vid));
        self.pinned_vertices.retain(|vid| used.contains(vid));
    }

    /// Verifica si `p` cae sobre el segmento `a..b` dentro de tolerancia `eps`
    pub fn is_point_on_segment_3d(p: DVec3, a: DVec3, b: DVec3, eps: f64) -> bool {
        point_param_on_segment(p, a, b, eps).is_some()
    }

    /// Exporta buffers planos listos para `foreach_set` en Blender:
    /// (verts_flat_f32, edges_flat_u32, edge_flags_i32)
    pub fn export_mesh_buffers(&self) -> (Vec<f32>, Vec<u32>, Vec<i32>) {
        let mut id_to_idx: BTreeMap<VertexId, u32> = BTreeMap::new();
        let mut verts = Vec::with_capacity(self.vertices.len() * 3);

        for (dense_idx, (&vid, &pos)) in self.vertices.iter().enumerate() {
            id_to_idx.insert(vid, dense_idx as u32);
            verts.push(pos.x as f32);
            verts.push(pos.y as f32);
            verts.push(pos.z as f32);
        }

        let mut edges = Vec::with_capacity(self.edges.len() * 2);
        let mut flags = Vec::with_capacity(self.edges.len());

        for edge in self.edges.values() {
            edges.push(id_to_idx[&edge.v1]);
            edges.push(id_to_idx[&edge.v2]);
            flags.push(edge.flags);
        }

        (verts, edges, flags)
    }
}

/// Proyecta un punto sobre un segmento y devuelve su parámetro t en [0, 1] si cae dentro de `eps`
fn point_param_on_segment(p: DVec3, a: DVec3, b: DVec3, eps: f64) -> Option<f64> {
    let ab = b - a;
    let len_sq = ab.length_squared();
    if len_sq <= eps * eps {
        return None;
    }
    let len = len_sq.sqrt();
    let t_tol = eps / len;
    let t = (p - a).dot(ab) / len_sq;
    if t < -t_tol || t > 1.0 + t_tol {
        return None;
    }
    let t_clamped = t.clamp(0.0, 1.0);
    let proj = a + ab * t_clamped;
    if (p - proj).length_squared() <= eps * eps {
        Some(t_clamped)
    } else {
        None
    }
}

/// Calcula los puntos más cercanos entre dos segmentos 3D no paralelos; si dist <= eps, intersectan
fn segment_segment_intersection(
    p1: DVec3,
    p2: DVec3,
    p3: DVec3,
    p4: DVec3,
    eps: f64,
) -> Option<(f64, f64, DVec3)> {
    let d1 = p2 - p1;
    let d2 = p4 - p3;
    let r = p1 - p3;

    let a = d1.dot(d1);
    let e = d2.dot(d2);
    if a <= eps * eps || e <= eps * eps {
        return None;
    }

    let b = d1.dot(d2);
    let c = d1.dot(r);
    let f = d2.dot(r);
    let denom = a * e - b * b;

    // Si son paralelos o colineales (sin^2(theta) < 1e-12), se resuelve por proyección de extremos
    if denom <= a * e * 1e-12 {
        return None;
    }

    let s_tol = eps / a.sqrt();
    let t_tol = eps / e.sqrt();

    let s = (b * f - c * e) / denom;
    let t = (a * f - b * c) / denom;

    if s < -s_tol || s > 1.0 + s_tol || t < -t_tol || t > 1.0 + t_tol {
        return None;
    }

    let s_c = s.clamp(0.0, 1.0);
    let t_c = t.clamp(0.0, 1.0);
    let pt1 = p1 + d1 * s_c;
    let pt2 = p3 + d2 * t_c;

    if (pt1 - pt2).length_squared() <= eps * eps {
        Some((s_c, t_c, (pt1 + pt2) * 0.5))
    } else {
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_crossing_x_splits_into_four_edges_and_five_vertices() {
        let mut g = TopologicalGraph::new();
        let c1 = g.add_sticky_segment(DVec3::new(-5.0, 0.0, 0.0), DVec3::new(5.0, 0.0, 0.0));
        assert_eq!(c1, 1);
        assert_eq!(g.vertices.len(), 2);
        assert_eq!(g.edges.len(), 1);

        let c2 = g.add_sticky_segment(DVec3::new(0.0, -5.0, 0.0), DVec3::new(0.0, 5.0, 0.0));
        assert_eq!(c2, 2);
        assert_eq!(g.vertices.len(), 5);
        assert_eq!(g.edges.len(), 4);

        // El vértice central debe estar en (0, 0, 0)
        let has_origin = g
            .vertices
            .values()
            .any(|v| v.length() <= EPSILON);
        assert!(has_origin);
    }

    #[test]
    fn test_t_junction_splits_target_edge() {
        let mut g = TopologicalGraph::new();
        g.add_sticky_segment(DVec3::new(0.0, 0.0, 0.0), DVec3::new(10.0, 0.0, 0.0));
        // Línea perpendicular cuyo extremo toca el punto medio (5, 0, 0)
        let created = g.add_sticky_segment(DVec3::new(5.0, 4.0, 0.0), DVec3::new(5.0, 0.0, 0.0));
        assert_eq!(created, 1);
        assert_eq!(g.vertices.len(), 4);
        assert_eq!(g.edges.len(), 3);
    }

    #[test]
    fn test_collinear_partial_and_full_overlap() {
        let mut g = TopologicalGraph::new();
        g.add_sticky_segment(DVec3::new(0.0, 0.0, 0.0), DVec3::new(4.0, 0.0, 0.0));
        // Solapamiento parcial [2, 6] sobre [0, 4] -> debe producir [0,2], [2,4], [4,6]
        let created = g.add_sticky_segment(DVec3::new(2.0, 0.0, 0.0), DVec3::new(6.0, 0.0, 0.0));
        assert_eq!(created, 1);
        assert_eq!(g.vertices.len(), 4);
        assert_eq!(g.edges.len(), 3);

        // Trazar exactamente el mismo segmento [2, 4] en reversa no debe duplicar aristas
        let dup = g.add_sticky_segment(DVec3::new(4.0, 0.0, 0.0), DVec3::new(2.0, 0.0, 0.0));
        assert_eq!(dup, 0);
        assert_eq!(g.edges.len(), 3);
    }

    #[test]
    fn test_epsilon_vertex_welding_and_large_architectural_scale() {
        let mut g = TopologicalGraph::new();
        // Muro de 50 metros
        g.add_sticky_segment(DVec3::new(0.0, 0.0, 0.0), DVec3::new(50.0, 0.0, 0.0));
        // Extremo desplazado 0.4 micras (< EPSILON = 1 micra) debe soldarse al vértice (50, 0, 0)
        g.add_sticky_segment(
            DVec3::new(50.0 + 4e-7, -3e-7, 0.0),
            DVec3::new(50.0, 12.0, 0.0),
        );
        assert_eq!(g.vertices.len(), 3);
        assert_eq!(g.edges.len(), 2);

        // Unión en T a solo 1 mm (0.001 m) de la esquina sobre un muro de 50 m
        g.add_sticky_segment(
            DVec3::new(0.001, 0.0, 0.0),
            DVec3::new(0.001, 2.5, 0.0),
        );
        assert_eq!(g.vertices.len(), 5);
        assert_eq!(g.edges.len(), 4);
    }

    #[test]
    fn test_bincode_serialization_and_buffer_export() {
        let mut g = TopologicalGraph::new();
        g.add_sticky_segment(DVec3::new(0.0, 0.0, 0.0), DVec3::new(2.0, 0.0, 0.0));
        g.add_sticky_segment(DVec3::new(1.0, -1.0, 0.0), DVec3::new(1.0, 1.0, 0.0));

        let encoded = bincode::serialize(&g).expect("serialize failed");
        let decoded: TopologicalGraph = bincode::deserialize(&encoded).expect("deserialize failed");

        assert_eq!(decoded.vertices.len(), 5);
        assert_eq!(decoded.edges.len(), 4);

        let (verts, edges, flags) = decoded.export_mesh_buffers();
        assert_eq!(verts.len(), 5 * 3);
        assert_eq!(edges.len(), 4 * 2);
        assert_eq!(flags.len(), 4);
        assert!(flags.iter().all(|&f| f == edge_flags::HARD));
    }

    #[test]
    fn test_pencil_over_soft_edge_hardens_and_splits_curved_surface() {
        let mut g = TopologicalGraph::new();
        // Dos caras contiguas unidas por una costura central suavizada (SOFT) en x = 2
        g.add_sticky_segment(DVec3::new(0.0, 0.0, 0.0), DVec3::new(2.0, 0.0, 0.0));
        g.add_sticky_segment(DVec3::new(2.0, 0.0, 0.0), DVec3::new(4.0, 0.0, 0.0));
        g.add_sticky_segment(DVec3::new(4.0, 0.0, 0.0), DVec3::new(4.0, 3.0, 0.0));
        g.add_sticky_segment(DVec3::new(4.0, 3.0, 0.0), DVec3::new(2.0, 3.0, 0.0));
        g.add_sticky_segment(DVec3::new(2.0, 3.0, 0.0), DVec3::new(0.0, 3.0, 0.0));
        g.add_sticky_segment(DVec3::new(0.0, 3.0, 0.0), DVec3::new(0.0, 0.0, 0.0));
        g.add_sticky_segment(DVec3::new(2.0, 0.0, 0.0), DVec3::new(2.0, 3.0, 0.0));
        assert_eq!(g.faces.len(), 2);

        // Suavizar la costura central (SOFT): ambas caras se comportan como 1 sola superficie curva BFS
        let v_bot = g.get_or_create_vertex(DVec3::new(2.0, 0.0, 0.0));
        let v_top = g.get_or_create_vertex(DVec3::new(2.0, 3.0, 0.0));
        let seam_eid = g.edge_lookup[&TopologicalGraph::canonical_pair(v_bot, v_top)];
        g.edges.get_mut(&seam_eid).unwrap().flags = edge_flags::SOFT;

        let first_fid = *g.faces.keys().next().unwrap();
        assert_eq!(crate::selection::collect_smooth_surface_faces(&g, first_fid).len(), 2);

        // Repasar la costura con Lápiz (`add_sticky_segment`) debe volverla HARD visible y separar las 2 caras
        let hardened = g.add_sticky_segment(DVec3::new(2.0, 0.0, 0.0), DVec3::new(2.0, 3.0, 0.0));
        assert_eq!(hardened, 1);
        assert_eq!(g.edges[&seam_eid].flags, edge_flags::HARD);
        assert_eq!(crate::selection::collect_smooth_surface_faces(&g, first_fid).len(), 1);
    }
}
