//! K3. Analyze only the current CAD graph. Build the same plan for preview and
//! commit, leaving the input, materials, construction objects and IDs intact.
use crate::{
    faces::compute_raw_planar_regions,
    mesher::{clip_segment_by_planes, triangulate_face},
    selection::SelectionSet,
    topology::{
        canonical_cycle_signature as signature, edge_flags, segment_segment_intersection, Edge,
        TopologicalGraph as Graph, EPSILON,
    },
};
use glam::{DMat4, DVec3};
use rstar::{
    primitives::{GeomWithData, Rectangle},
    RTree, RTreeObject,
};
use std::collections::{BTreeMap, BTreeSet};

type Ids = BTreeSet<u64>;
type Lines = Vec<[f32; 3]>;
type Planes = [(DVec3, DVec3)];
type Counts = BTreeMap<&'static str, usize>;
pub type Report = (Counts, Lines, Lines, Lines, Lines, Lines);
pub struct Plan {
    pub graph: Graph,
    pub selection: SelectionSet,
    pub report: Report,
}
#[derive(Default, Clone, Copy)]
pub struct Options {
    pub selected_only: bool,
    pub duplicates: bool,
    pub degenerate: bool,
    pub tiny: bool,
    pub gaps: bool,
}

fn pair(a: u64, b: u64) -> (u64, u64) {
    (a.min(b), a.max(b))
}
fn simple(e: &Edge) -> bool {
    e.flags & (edge_flags::HIDDEN | edge_flags::SOFT | edge_flags::USER_HIDDEN) == 0
        && !e.is_smooth_curve
        && e.curve_id.is_none()
        && e.curve_center.is_none()
}
fn line(out: &mut Lines, p: DVec3, q: DVec3, planes: &Planes) {
    if let Some((a, b)) = clip_segment_by_planes(p, q, planes) {
        out.extend([a, b].map(|v| v.as_vec3().to_array()));
    }
}
fn segments(ring: &[u64]) -> impl Iterator<Item = (u64, u64)> + '_ {
    ring.iter()
        .copied()
        .zip(ring.iter().copied().cycle().skip(1))
}
fn holes(rings: &[Vec<u64>]) -> BTreeSet<Vec<u64>> {
    rings.iter().map(|r| signature(r)).collect()
}

// Check the whole graph for conflicts, including edges outside the chosen scope.
fn clear_segment(g: &Graph, a: u64, b: u64, nearby: impl Iterator<Item = u64>) -> bool {
    let (p, q) = (g.vertices[&a], g.vertices[&b]);
    if p.distance(q) <= EPSILON || g.edge_lookup.contains_key(&pair(a, b)) {
        return false;
    }
    for id in nearby {
        let e = &g.edges[&id];
        let (c, d) = (g.vertices[&e.v1], g.vertices[&e.v2]);
        let on = Graph::is_point_on_segment_3d;
        if (e.v1 != a && e.v1 != b && on(c, p, q, EPSILON))
            || (e.v2 != a && e.v2 != b && on(d, p, q, EPSILON))
            || (e.v1 != a && e.v2 != a && on(p, c, d, EPSILON))
            || (e.v1 != b && e.v2 != b && on(q, c, d, EPSILON))
        {
            return false;
        }
        if ![e.v1, e.v2].iter().any(|&v| v == a || v == b)
            && segment_segment_intersection(p, q, c, d, EPSILON).is_some()
        {
            return false;
        }
    }
    true
}

// A bridge must never punch a hole in a face, subdivide it or implicitly
// generate a cap. Keep newly closed wires as explicit voids for Make Face.
fn preserve_surfaces(g: &mut Graph, joins: &BTreeSet<(u64, u64)>) -> bool {
    let old: BTreeMap<_, _> = g
        .faces
        .values()
        .map(|f| (signature(&f.outer_loop), holes(&f.holes)))
        .collect();
    let mut matched = 0;
    for r in compute_raw_planar_regions(g) {
        let sig = signature(&r.outer_loop);
        if let Some(h) = old.get(&sig) {
            if *h != holes(&r.holes) {
                return false;
            }
            matched += 1;
        } else if segments(&r.outer_loop).any(|(a, b)| joins.contains(&pair(a, b))) {
            g.void_cycles.insert(sig);
        }
    }
    matched == old.len()
}

pub fn plan(
    g: &Graph,
    sel: &SelectionSet,
    m: DMat4,
    tol: f64,
    opt: Options,
    planes: &Planes,
) -> Result<Plan, String> {
    if !m.is_finite() || m.determinant().abs() < 1e-15 || !(0.000001..=0.1).contains(&tol) {
        return Err("Revisa la escala y usa entre 0,001 y 100 mm".into());
    }
    if opt.selected_only && sel.is_empty() {
        return Err("Selecciona geometría o pulsa S para analizar el grupo".into());
    }
    if g.vertices.values().any(|p| !p.is_finite())
        || g.edges
            .values()
            .any(|e| !g.vertices.contains_key(&e.v1) || !g.vertices.contains_key(&e.v2))
        || g.faces.values().any(|f| {
            f.outer_loop
                .iter()
                .chain(f.holes.iter().flatten())
                .any(|v| !g.vertices.contains_key(v))
        })
    {
        return Err("El grupo contiene referencias inválidas. No se ha modificado".into());
    }
    let mut graph = g.clone();
    let mut selection = sel.clone();
    let mut dupe = vec![];
    let mut deg = vec![];
    let mut tiny = vec![];
    let mut gap = vec![];
    let mut ends = vec![];
    let mut counts = Counts::from([
        ("duplicates", 0),
        ("degenerate", 0),
        ("tiny", 0),
        ("gaps", 0),
        ("protected", 0),
        ("open", 0),
        ("applied", 0),
        ("loose", 0),
        ("blocked", 0),
    ]);
    let mut incident = BTreeMap::<u64, Vec<u64>>::new();
    let mut scope = sel.edges.clone();
    let all = !opt.selected_only;
    let mut protected = g.pinned_vertices.clone();
    for cyc in g
        .void_cycles
        .iter()
        .chain(&g.flipped_cycles)
        .chain(g.face_materials.keys())
    {
        protected.extend(cyc);
    }
    for (&id, e) in &g.edges {
        for v in [e.v1, e.v2] {
            incident.entry(v).or_default().push(id);
        }
        if all || sel.vertices.contains(&e.v1) && sel.vertices.contains(&e.v2) {
            scope.insert(id);
        }
    }
    // Never mark the surviving copy as a void while another copy is present.
    let mut copies = BTreeMap::new();
    for f in g.faces.values() {
        *copies.entry(signature(&f.outer_loop)).or_insert(0usize) += 1;
    }
    let mut seen = BTreeMap::new();
    let mut drop_faces = Ids::new();
    for (&id, f) in &g.faces {
        let ring = &f.outer_loop;
        let sig = signature(ring);
        let mut boundary = vec![];
        let mut safe = copies[&sig] == 1
            && f.holes.is_empty()
            && g.get_face_material(id) == 0
            && !ring.iter().any(|v| protected.contains(v));
        for r in std::iter::once(ring).chain(&f.holes) {
            for (a, b) in segments(r) {
                if let Some(&eid) = g.edge_lookup.get(&pair(a, b)) {
                    boundary.push(eid);
                    safe &= g.edges.get(&eid).is_some_and(simple);
                } else {
                    safe = false;
                }
            }
        }
        let direct = all || sel.faces.contains(&id);
        if direct {
            scope.extend(&boundary);
        }
        let active = direct
            || (!boundary.is_empty() && boundary.iter().all(|e| sel.edges.contains(e)))
            || (!ring.is_empty() && ring.iter().all(|v| sel.vertices.contains(v)));
        let key = (sig.clone(), holes(&f.holes));
        if let Some(&keep) = seen.get(&key) {
            if active
                && (all
                    || sel.faces.contains(&keep)
                    || boundary.iter().all(|e| sel.edges.contains(e)))
            {
                *counts.get_mut("duplicates").unwrap() += 1;
                for (a, b) in segments(ring) {
                    line(&mut dupe, g.vertices[&a], g.vertices[&b], planes);
                }
                if opt.duplicates {
                    drop_faces.insert(id);
                    if selection.faces.remove(&id) {
                        selection.faces.insert(keep);
                    }
                }
            }
            continue;
        }
        seen.insert(key, id);
        if !active {
            continue;
        }
        // A narrow but valid face is never classified as a zero-area face.
        let tris = triangulate_face(f, &g.vertices);
        let area = tris
            .iter()
            .map(|tri| {
                let [a, b, c] = tri.map(|v| g.vertices[&v]);
                m.transform_vector3(b - a)
                    .cross(m.transform_vector3(c - a))
                    .length()
                    * 0.5
            })
            .sum::<f64>();
        let broken = area == 0. || ring.iter().copied().collect::<Ids>().len() != ring.len();
        if !broken && area > 1.00000001e-6 {
            continue;
        }
        let (name, enabled, buf) = if broken {
            ("degenerate", opt.degenerate, &mut deg)
        } else {
            ("tiny", opt.tiny, &mut tiny)
        };
        for (a, b) in segments(ring) {
            line(buf, g.vertices[&a], g.vertices[&b], planes);
        }
        if !safe {
            *counts.get_mut("protected").unwrap() += 1;
        } else {
            *counts.get_mut(name).unwrap() += 1;
            if enabled {
                drop_faces.insert(id);
                graph.void_cycles.insert(sig);
            }
        }
    }
    // Coincident vertices are normally interned by the kernel. Also handle
    // duplicate edge records from older data, retaining the indexed edge.
    let mut remove = BTreeMap::new();
    let mut excluded = Ids::new();
    let mut singles = Ids::new();
    for &id in &scope {
        let Some(e) = g.edges.get(&id) else {
            continue;
        };
        if e.adjacent_faces.is_empty() {
            *counts.get_mut("loose").unwrap() += 1;
        }
        if !simple(e) {
            continue;
        }
        if let Some(&keep) = g.edge_lookup.get(&pair(e.v1, e.v2)) {
            if keep != id
                && scope.contains(&keep)
                && g.edges.get(&keep).is_some_and(|k| {
                    simple(k)
                        && k.flags == e.flags
                        && k.user_drawn == e.user_drawn
                        && k.adjacent_faces == e.adjacent_faces
                })
            {
                remove.insert(id, keep);
            }
        }
        if e.adjacent_faces.is_empty()
            && [e.v1, e.v2]
                .iter()
                .all(|v| incident[v].len() == 1 && !protected.contains(v))
        {
            singles.insert(id);
        }
    }
    // Index transformed coordinates relative to the object origin to avoid
    // catastrophic cancellation in georeferenced scenes.
    let pos = |v| m.transform_vector3(g.vertices[&v]);
    let center = |id: &u64| {
        let e = &g.edges[id];
        ((pos(e.v1) + pos(e.v2)) * 0.5).to_array()
    };
    let centers = RTree::bulk_load(
        singles
            .iter()
            .map(|id| GeomWithData::new(center(id), *id))
            .collect(),
    );
    let radius2 = (tol + 1e-12).powi(2);
    for &id in &singles {
        if remove.contains_key(&id) {
            continue;
        }
        let e = &g.edges[&id];
        let (p, q) = (pos(e.v1), pos(e.v2));
        if p.distance(q) < tol * 10. {
            continue;
        }
        for other in centers.locate_within_distance(center(&id), radius2) {
            let j = other.data;
            if j <= id || remove.contains_key(&j) {
                continue;
            }
            let f = &g.edges[&j];
            let (a, b) = (pos(f.v1), pos(f.v2));
            if e.flags != f.flags
                || e.user_drawn != f.user_drawn
                || a.distance(b) < tol * 10.
                || (q - p).normalize().cross((b - a).normalize()).length() > 1e-7
            {
                continue;
            }
            let near = |x: DVec3, y| x.distance_squared(y) <= radius2;
            if near(p, a) && near(q, b) || near(p, b) && near(q, a) {
                remove.insert(j, id);
                excluded.extend([e.v1, e.v2, f.v1, f.v2]);
            }
        }
    }
    for (&id, &keep) in &remove {
        let e = &g.edges[&id];
        line(&mut dupe, g.vertices[&e.v1], g.vertices[&e.v2], planes);
        if !opt.duplicates {
            continue;
        }
        graph.edges.remove(&id);
        if selection.edges.remove(&id) {
            selection.edges.insert(keep);
        }
        if singles.contains(&id) {
            graph.edge_lookup.remove(&pair(e.v1, e.v2));
            for v in [e.v1, e.v2] {
                graph.vertices.remove(&v);
            }
        }
    }
    *counts.get_mut("duplicates").unwrap() += remove.len();
    if !drop_faces.is_empty() {
        graph.faces.retain(|id, _| !drop_faces.contains(id));
        for e in graph.edges.values_mut() {
            e.adjacent_faces.retain(|id| !drop_faces.contains(id));
        }
    }
    let mut applied = drop_faces.len() + if opt.duplicates { remove.len() } else { 0 };
    // Only a unique, mutual match between free endpoints is eligible.
    let tips: Ids = incident
        .iter()
        .filter(|(_, ids)| ids.len() == 1)
        .map(|(&v, _)| v)
        .collect();
    let eligible = |v: &u64| {
        let id = incident[v][0];
        scope.contains(&id)
            && simple(&g.edges[&id])
            && !excluded.contains(v)
            && !protected.contains(v)
    };
    let tree = RTree::bulk_load(
        tips.iter()
            .map(|&v| GeomWithData::new(pos(v).to_array(), v))
            .collect(),
    );
    let mate = |v| {
        let mut ns = tree
            .locate_within_distance(pos(v).to_array(), radius2)
            .map(|n| n.data)
            .filter(|&w| w != v);
        let first = ns.next()?;
        ns.next().is_none().then_some(first)
    };
    let bbox = |a, b| {
        let (p, q) = (g.vertices[&a], g.vertices[&b]);
        Rectangle::from_corners(
            (p.min(q) - DVec3::splat(EPSILON)).to_array(),
            (p.max(q) + DVec3::splat(EPSILON)).to_array(),
        )
    };
    let inward = |v| {
        let e = &g.edges[&incident[&v][0]];
        let other = if e.v1 == v { e.v2 } else { e.v1 };
        (pos(other) - pos(v)).normalize_or_zero()
    };
    let mut candidates = vec![];
    for &a in tips.iter().filter(|v| eligible(v)) {
        if let Some(b) = mate(a) {
            if b > a && eligible(&b) && mate(b) == Some(a) && incident[&a] != incident[&b]
                // Parallel strokes pointing the same way are not an interrupted line.
                && inward(a).dot(inward(b)) < 1.0 - 1e-10
            {
                candidates.push((a, b));
            }
        }
    }
    let mut joins = BTreeSet::new();
    if !candidates.is_empty() {
        let mut index = RTree::bulk_load(
            graph
                .edges
                .iter()
                .map(|(&id, e)| GeomWithData::new(bbox(e.v1, e.v2), id))
                .collect(),
        );
        let mut trial = graph.clone();
        for (a, b) in candidates {
            let bb = bbox(a, b);
            if !clear_segment(
                &trial,
                a,
                b,
                index
                    .locate_in_envelope_intersecting(&bb.envelope())
                    .map(|e| e.data),
            ) {
                continue;
            }
            if let Some(id) = trial.insert_raw_edge_with_origin(a, b, edge_flags::HARD, true) {
                joins.insert((a, b));
                index.insert(GeomWithData::new(bb, id));
            }
        }
        if !joins.is_empty() && !preserve_surfaces(&mut trial, &joins) {
            counts.insert("blocked", joins.len());
            joins.clear();
        } else if opt.gaps && !joins.is_empty() {
            if opt.selected_only {
                for j in &joins {
                    selection.edges.insert(trial.edge_lookup[j]);
                }
            }
            graph = trial;
            applied += joins.len();
        }
    }
    let mut matched = Ids::new();
    for &(a, b) in &joins {
        line(&mut gap, g.vertices[&a], g.vertices[&b], planes);
        matched.extend([a, b]);
    }
    for &v in tips.iter().filter(|v| eligible(v) && !matched.contains(v)) {
        let p = g.vertices[&v];
        *counts.get_mut("open").unwrap() += 1;
        if planes.iter().all(|&(o, n)| (p - o).dot(n) >= -1e-7) {
            ends.push(p.as_vec3().to_array());
        }
    }
    counts.insert("applied", applied);
    counts.insert("gaps", joins.len());
    selection.sanitize(&graph);
    Ok(Plan {
        graph,
        selection,
        report: (counts, dupe, deg, tiny, gap, ends),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::faces::rebuild_faces;
    fn path(g: &mut Graph, pts: &[[f64; 2]]) {
        for p in pts.windows(2) {
            let at = |v: [f64; 2]| DVec3::new(v[0], v[1], 0.);
            g.add_sticky_segment_full(at(p[0]), at(p[1]), true, false, false);
        }
    }
    fn analyze(g: &Graph, opt: Options) -> Plan {
        plan(
            g,
            &SelectionSet::default(),
            DMat4::IDENTITY,
            0.001,
            opt,
            &[],
        )
        .unwrap()
    }
    fn all() -> Options {
        Options {
            selected_only: false,
            duplicates: true,
            degenerate: true,
            tiny: true,
            gaps: true,
        }
    }

    #[test]
    fn parallel_lines_respect_selection_scale_and_curves() {
        let mut g = Graph::new();
        path(&mut g, &[[0., 0.], [1., 0.]]);
        path(&mut g, &[[1., 0.0008], [0., 0.0008]]);
        let orig = bincode::serialize(&g).unwrap();
        let prev = analyze(&g, Options::default());
        assert_eq!(prev.report.0["duplicates"], 1);
        assert_eq!(bincode::serialize(&prev.graph).unwrap(), orig);
        let mut sel = SelectionSet::default();
        sel.edges.insert(1);
        let selected = Options {
            selected_only: true,
            ..all()
        };
        assert_eq!(
            plan(&g, &sel, DMat4::IDENTITY, 0.001, selected, &[])
                .unwrap()
                .report
                .0["applied"],
            0
        );
        let scale = DMat4::from_scale(DVec3::new(1., 2., 1.));
        assert_eq!(
            plan(&g, &sel, scale, 0.001, all(), &[]).unwrap().report.0["applied"],
            0
        );
        sel.edges.insert(0);
        let p = plan(&g, &sel, DMat4::IDENTITY, 0.001, selected, &[]).unwrap();
        assert_eq!(
            (
                p.graph.vertices.len(),
                p.graph.edges.len(),
                p.selection.edges.len()
            ),
            (2, 1, 1)
        );
        assert_eq!(bincode::serialize(&g).unwrap(), orig);
        g.edges.get_mut(&1).unwrap().curve_id = Some(3);
        assert_eq!(analyze(&g, all()).report.0["applied"], 0);
    }
    #[test]
    fn gap_is_wire_and_does_not_cap_opening_on_rebuild() {
        let mut g = Graph::new();
        path(
            &mut g,
            &[[0., 0.], [2., 0.], [2., 2.], [0., 2.], [0., 0.0005]],
        );
        let mut p = analyze(&g, all());
        assert_eq!(p.report.0["gaps"], 1);
        assert_eq!(p.graph.edges.len(), 5);
        rebuild_faces(&mut p.graph);
        assert!(p.graph.faces.is_empty());
        assert_eq!(analyze(&p.graph, all()).report.0["applied"], 0);
        path(&mut g, &[[-1., 0.00025], [1., 0.00025]]);
        assert_eq!(analyze(&g, all()).report.0["gaps"], 0);
    }
    #[test]
    fn ambiguous_endpoints_are_never_joined() {
        let mut g = Graph::new();
        path(&mut g, &[[-1., 0.], [0., 0.]]);
        path(&mut g, &[[0.0005, 0.], [1., 0.]]);
        assert_eq!(analyze(&g, all()).report.0["gaps"], 1);
        path(&mut g, &[[0.0003, 0.0004], [0.0003, 2.]]);
        let p = analyze(&g, all());
        assert_eq!(p.report.0["open"], 6);
        assert_eq!(p.report.0["applied"], 0);
    }
    #[test]
    fn do_not_connect_the_sides_of_a_narrow_slot() {
        let mut g = Graph::new();
        path(&mut g, &[[0., 0.], [0.005, 0.]]);
        path(&mut g, &[[0., 0.0005], [0.005, 0.0005]]);
        assert_eq!(analyze(&g, all()).report.0["applied"], 0);
    }
    #[test]
    fn no_hole_is_cut_inside_an_existing_surface() {
        let mut g = Graph::new();
        path(&mut g, &[[0., 0.], [4., 0.], [4., 4.], [0., 4.], [0., 0.]]);
        path(
            &mut g,
            &[[1., 1.], [2., 1.], [2., 2.], [1., 2.], [1., 1.0005]],
        );
        rebuild_faces(&mut g);
        let p = analyze(&g, all());
        assert_eq!(p.report.0["blocked"], 1);
        assert_eq!(p.report.0["applied"], 0);
        assert!(p.graph.faces[&1].holes.is_empty());
    }
    #[test]
    fn protect_paint_and_distinguish_invalid_from_small() {
        let mut g = Graph::new();
        path(&mut g, &[[0., 0.], [0.001, 0.], [0., 0.001], [0., 0.]]);
        rebuild_faces(&mut g);
        let p = analyze(
            &g,
            Options {
                degenerate: true,
                ..Default::default()
            },
        );
        assert_eq!(
            (
                p.report.0["tiny"],
                p.report.0["degenerate"],
                p.graph.faces.len()
            ),
            (1, 0, 1)
        );
        assert!(g.set_face_material(1, 5));
        assert_eq!(analyze(&g, all()).report.0["protected"], 1);
        assert!(g.set_face_material(1, 0));
        let p = analyze(&g, all());
        assert_eq!(
            (
                p.graph.void_cycles.len(),
                p.graph.edges.len(),
                p.graph.faces.len()
            ),
            (1, 3, 0)
        );
        g.vertices.insert(2, DVec3::new(0.002, 0., 0.));
        let p = analyze(
            &g,
            Options {
                degenerate: true,
                ..Default::default()
            },
        );
        assert_eq!((p.report.0["degenerate"], p.graph.faces.len()), (1, 0));
    }
    #[test]
    fn repair_duplicate_legacy_records_and_keep_original_ids() {
        let mut g = Graph::new();
        path(&mut g, &[[0., 0.], [2., 0.], [0., 2.], [0., 0.]]);
        rebuild_faces(&mut g);
        let mut copy = g.faces[&1].clone();
        copy.id = 2;
        g.faces.insert(2, copy);
        for e in g.edges.values_mut() {
            e.adjacent_faces.push(2);
        }
        g.edges.insert(77, g.edges[&0].clone());
        let p = analyze(&g, all());
        assert_eq!(p.report.0["duplicates"], 2);
        assert_eq!((p.graph.edges.len(), p.graph.faces.len()), (3, 1));
        assert!(p.graph.edges.values().all(|e| e.adjacent_faces == vec![1]));
        assert_eq!(p.graph.edge_lookup[&(0, 1)], 0);
    }
}
