//! Explicit face recovery. Planning owns its graph, so preview and failed
//! repairs never change the live topology, edge flags, or revision.
use crate::{
    faces::{compute_raw_planar_regions, rebuild_faces},
    mesher::{append_selection_triangle, clip_segment_by_planes, triangulate_face},
    selection::SelectionSet,
    topology::{
        canonical_cycle_signature as signature, edge_flags, segment_segment_intersection, EdgeId,
        FaceId, TopologicalGraph as Graph, VertexId, EPSILON,
    },
};
use glam::DMat4;
use glam::DVec3;
use std::collections::{BTreeMap, BTreeSet};

type Ids = BTreeSet<EdgeId>;
type Lines = Vec<[f32; 3]>;
type Planes = [(DVec3, DVec3)];
pub(crate) type Preview = (
    usize,
    usize,
    usize,
    usize,
    Lines,
    Lines,
    Lines,
    Lines,
    Lines,
    usize,
);

fn boundary(g: &Graph, ring: &[VertexId]) -> Option<Ids> {
    ring.iter()
        .zip(ring.iter().cycle().skip(1))
        .map(|(&a, &b)| g.edge_lookup.get(&(a.min(b), a.max(b))).copied())
        .collect()
}

fn adjacencies(g: &Graph, edges: &Ids) -> BTreeMap<VertexId, Vec<VertexId>> {
    let mut adj = BTreeMap::<_, Vec<_>>::new();
    for e in edges.iter().filter_map(|id| g.edges.get(id)) {
        adj.entry(e.v1).or_default().push(e.v2);
        adj.entry(e.v2).or_default().push(e.v1);
    }
    adj
}

fn components(adj: &BTreeMap<VertexId, Vec<VertexId>>) -> Vec<Vec<VertexId>> {
    let mut seen = BTreeSet::new();
    let mut result = Vec::new();
    for &root in adj.keys() {
        if !seen.insert(root) {
            continue;
        }
        let mut stack = vec![root];
        let mut vertices = vec![];
        while let Some(a) = stack.pop() {
            vertices.push(a);
            for &b in &adj[&a] {
                if seen.insert(b) {
                    stack.push(b);
                }
            }
        }
        result.push(vertices);
    }
    result
}

// Only bridge an isolated path with exactly two ends. Never guess a pairing
// between separate paths, move vertices, or split another edge.
fn bridges(g: &mut Graph, edges: &Ids, world: DMat4, tolerance: f64) -> Ids {
    let mut added = Ids::new();
    if tolerance == 0.0 {
        return added;
    }
    let adj = adjacencies(g, edges);
    let outside: BTreeSet<VertexId> = g
        .edges
        .iter()
        .filter(|(id, _)| !edges.contains(id))
        .flat_map(|(_, e)| [e.v1, e.v2])
        .collect();
    for chain in components(&adj) {
        if chain.len() < 3
            || chain
                .iter()
                .any(|v| adj[v].len() > 2 || outside.contains(v))
        {
            continue;
        }
        let ends: Vec<_> = chain.into_iter().filter(|v| adj[v].len() == 1).collect();
        let &[a, b] = ends.as_slice() else {
            continue;
        };
        let (p, q) = (g.vertices[&a], g.vertices[&b]);
        if world.transform_vector3(p - q).length() > tolerance + 1e-10 || p.distance(q) <= EPSILON {
            continue;
        }
        if g.vertices
            .iter()
            .any(|(&id, &v)| id != a && id != b && Graph::is_point_on_segment_3d(v, p, q, EPSILON))
        {
            continue;
        }
        if g.edges.values().any(|e| {
            let (c, d) = (g.vertices[&e.v1], g.vertices[&e.v2]);
            if [e.v1, e.v2].contains(&a) {
                return Graph::is_point_on_segment_3d(q, c, d, EPSILON);
            }
            if [e.v1, e.v2].contains(&b) {
                return Graph::is_point_on_segment_3d(p, c, d, EPSILON);
            }
            segment_segment_intersection(p, q, c, d, EPSILON).is_some()
        }) {
            continue;
        }
        if let Some(id) = g.insert_raw_edge_with_origin(a, b, edge_flags::HARD, true) {
            added.insert(id);
        }
    }
    added
}

fn lines(g: &Graph, edges: &Ids, planes: &Planes) -> Lines {
    let mut out = Vec::new();
    for e in edges.iter().filter_map(|id| g.edges.get(id)) {
        if let Some((a, b)) = clip_segment_by_planes(g.vertices[&e.v1], g.vertices[&e.v2], planes) {
            out.extend([a, b].map(|p| p.as_vec3().to_array()));
        }
    }
    out
}

pub(crate) struct Plan {
    pub graph: Graph,
    pub faces: BTreeSet<FaceId>,
    pub preview: Preview,
}

pub(crate) fn plan(
    original: &Graph,
    selection: &SelectionSet,
    world: DMat4,
    tolerance: f64,
    fill_holes: bool,
    planes: &Planes,
) -> Result<Plan, String> {
    if !world.is_finite() || world.determinant().abs() < 1e-15 || !(0.0..=0.1).contains(&tolerance)
    {
        return Err("Revisa la transformación y usa una tolerancia entre 0 y 100 mm".into());
    }
    let mut edges: Ids = selection
        .edges
        .iter()
        .copied()
        .filter(|id| {
            original
                .edges
                .get(id)
                .is_some_and(|e| e.flags & edge_flags::HIDDEN == 0)
        })
        .collect();
    if edges.len() < 2 {
        return Err("Selecciona las aristas del contorno dentro del grupo".into());
    }
    let mut graph = original.clone();
    let mut added = bridges(&mut graph, &edges, world, tolerance);
    edges.extend(&added);
    let existing: BTreeSet<_> = original
        .faces
        .values()
        .map(|f| signature(&f.outer_loop))
        .collect();
    let mut targets = BTreeSet::new();
    let mut covered = Ids::new();
    let mut protected = Ids::new();
    let (mut already, mut holes) = (0, 0);
    for region in compute_raw_planar_regions(&graph) {
        let Some(ring) = boundary(&graph, &region.outer_loop) else {
            continue;
        };
        if !ring.is_subset(&edges) {
            continue;
        }
        let sig = signature(&region.outer_loop);
        if existing.contains(&sig) {
            already += 1;
        } else if region.is_island && !fill_holes {
            holes += 1;
            protected.extend(&ring);
            if !ring.is_disjoint(&added) {
                continue;
            }
        } else {
            graph.void_cycles.remove(&sig);
            targets.insert(sig);
        }
        covered.extend(ring);
    }
    // Proposed edges that would not create a valid face are never committed.
    for id in added.difference(&covered) {
        graph.remove_edge(*id);
        edges.remove(id);
    }
    added.retain(|id| covered.contains(id));
    let unused: Ids = edges.difference(&covered).copied().collect();
    let adj = adjacencies(&graph, &unused);
    let endpoints: Lines = adj
        .iter()
        .filter(|(_, ns)| ns.len() == 1)
        .map(|(id, _)| graph.vertices[id])
        .filter(|p| planes.iter().all(|&(o, n)| (*p - o).dot(n) >= -1e-7))
        .map(|p| p.as_vec3().to_array())
        .collect();
    let invalid = components(&adj)
        .iter()
        .filter(|c| c.iter().all(|v| adj[v].len() == 2))
        .count();
    let mut faces = BTreeSet::new();
    let mut tris = Lines::new();
    if !targets.is_empty() {
        rebuild_faces(&mut graph);
        let mut surviving = 0;
        for (&id, f) in &graph.faces {
            let sig = signature(&f.outer_loop);
            if existing.contains(&sig) {
                surviving += 1;
                continue;
            }
            if !targets.contains(&sig) {
                return Err("El cierre afectaría contornos ajenos a la selección".into());
            }
            let mesh = triangulate_face(f, &graph.vertices);
            if mesh.is_empty() {
                return Err("No se pudo triangular el contorno. Revisa los cruces".into());
            }
            for triangle in mesh {
                append_selection_triangle(&mut tris, triangle.map(|v| graph.vertices[&v]), planes);
            }
            faces.insert(id);
        }
        if surviving != existing.len() || targets.len() != faces.len() {
            return Err("El cierre cambiaría caras existentes. Revisa las aristas".into());
        }
    }
    let preview = (
        faces.len(),
        already,
        holes,
        added.len(),
        tris,
        lines(&graph, &protected, planes),
        lines(&graph, &unused, planes),
        endpoints,
        lines(&graph, &added, planes),
        invalid,
    );
    Ok(Plan {
        graph,
        faces,
        preview,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn path(g: &mut Graph, points: &[[f64; 3]]) {
        for p in points.windows(2) {
            g.add_sticky_segment_full(p[0].into(), p[1].into(), true, false, false);
        }
    }
    fn ring(g: &mut Graph, a: f64, b: f64, gap: f64) {
        path(
            g,
            &[
                [a, a, 0.],
                [b, a, 0.],
                [b, b, 0.],
                [a, b, 0.],
                [a, a + gap, 0.],
            ],
        );
    }
    fn prepare(g: &mut Graph) -> SelectionSet {
        rebuild_faces(g);
        let mut del = SelectionSet::default();
        del.faces.extend(g.faces.keys().copied());
        crate::selection::delete_selected_elements(g, &mut del);
        let mut selected = SelectionSet::default();
        selected.edges.extend(g.edges.keys().copied());
        selected
    }
    #[test]
    fn nested_loops_protect_inner_region_and_preserve_original() {
        let mut g = Graph::new();
        ring(&mut g, 0., 4., 0.);
        ring(&mut g, 1., 2., 0.);
        let sel = prepare(&mut g);
        let safe = plan(&g, &sel, DMat4::IDENTITY, 0., false, &[]).unwrap();
        assert_eq!(
            (safe.faces.len(), safe.preview.2, safe.preview.5.len()),
            (1, 1, 8)
        );
        assert_eq!(safe.graph.faces.values().next().unwrap().holes.len(), 1);
        let filled = plan(&g, &sel, DMat4::IDENTITY, 0., true, &[]).unwrap();
        assert_eq!(filled.faces.len(), 2);
        assert!(g.faces.is_empty());
        assert_eq!(g.void_cycles.len(), 2);
    }
    #[test]
    fn dont_restore_unselected_contour_or_duplicate_a_face() {
        let mut g = Graph::new();
        ring(&mut g, 0., 2., 0.);
        ring(&mut g, 3., 5., 0.);
        let mut sel = prepare(&mut g);
        sel.edges.retain(|e| g.vertices[&g.edges[e].v1].x < 3.);
        let made = plan(&g, &sel, DMat4::IDENTITY, 0., false, &[]).unwrap();
        assert_eq!(made.faces.len(), 1);
        let again = plan(&made.graph, &sel, DMat4::IDENTITY, 0., false, &[]).unwrap();
        assert_eq!((again.preview.0, again.preview.1), (0, 1));
    }
    #[test]
    fn bridge_respects_world_scale_and_reports_ends() {
        let mut g = Graph::new();
        ring(&mut g, 0., 2., 0.0008);
        let sel = prepare(&mut g);
        let world = DMat4::from_scale(DVec3::new(1., 2., 1.));
        let small = plan(&g, &sel, world, 0.001, false, &[]).unwrap();
        assert_eq!((small.preview.7.len(), small.preview.3), (2, 0));
        let ok = plan(&g, &sel, world, 0.002, false, &[]).unwrap();
        assert_eq!(
            (ok.faces.len(), ok.preview.3, ok.preview.8.len()),
            (1, 1, 2)
        );
        assert_eq!(g.edges.len(), 4);
        assert!(plan(&g, &sel, world, f64::NAN, false, &[]).is_err());
    }
    #[test]
    fn reject_crossing_bridge_and_warped_loop() {
        let mut g = Graph::new();
        ring(&mut g, 0., 2., 0.05);
        let sel = prepare(&mut g);
        path(&mut g, &[[-1., 0.025, 0.], [0.5, 0.025, 0.]]);
        let no = plan(&g, &sel, DMat4::IDENTITY, 0.1, false, &[]).unwrap();
        assert_eq!((no.faces.len(), no.preview.3), (0, 0));
        let mut bent = Graph::new();
        path(
            &mut bent,
            &[
                [0., 0., 0.],
                [1., 0., 0.],
                [1., 1., 0.1],
                [0., 1., 0.],
                [0., 0., 0.],
            ],
        );
        let sel = prepare(&mut bent);
        let no = plan(&bent, &sel, DMat4::IDENTITY, 0., false, &[]).unwrap();
        assert_eq!((no.faces.len(), no.preview.9), (0, 1));
    }
}
