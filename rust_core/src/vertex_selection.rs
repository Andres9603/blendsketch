//! Selection queries on control points. Only PATH needs metric edge costs.
use crate::topology::{edge_flags, TopologicalGraph, VertexId};
use glam::{DMat4, DVec3};
use std::cmp::{Ordering, Reverse};
use std::collections::{BTreeMap, BTreeSet, BinaryHeap, VecDeque};
type Set = BTreeSet<VertexId>;
type Adjacency = BTreeMap<VertexId, Vec<VertexId>>;
const TOLERANCE: f64 = 0.0001;

// Dijkstra uses vertex ID to resolve equal distances reproducibly.
#[derive(Copy, Clone, Debug, PartialEq)]
struct Step(f64, VertexId);
impl Eq for Step {}
impl Ord for Step {
    fn cmp(&self, other: &Self) -> Ordering {
        self.0.total_cmp(&other.0).then(self.1.cmp(&other.1))
    }
}
impl PartialOrd for Step {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}
fn path(
    g: &TopologicalGraph,
    world: DMat4,
    adj: &Adjacency,
    selected: &Set,
) -> Result<Set, &'static str> {
    if selected.len() != 2 {
        return Err("Selecciona exactamente dos vértices para el recorrido");
    }
    let start = *selected.first().unwrap();
    let end = *selected.last().unwrap();
    let mut best = BTreeMap::from([(start, 0.)]);
    let mut prev = BTreeMap::new();
    let mut pending = BinaryHeap::from([Reverse(Step(0., start))]);
    while let Some(Reverse(Step(length, v))) = pending.pop() {
        if length > best[&v] {
            continue;
        }
        if v == end {
            let mut out = Set::from([v]);
            let mut next = v;
            while next != start {
                next = prev[&next];
                out.insert(next);
            }
            return Ok(out);
        }
        for &w in &adj[&v] {
            let proposed = length
                + world
                    .transform_vector3(g.vertices[&w] - g.vertices[&v])
                    .length();
            if proposed < *best.get(&w).unwrap_or(&f64::INFINITY) {
                prev.insert(w, v);
                best.insert(w, proposed);
                pending.push(Reverse(Step(proposed, w)));
            }
        }
    }
    Err("No hay un recorrido entre esos puntos en la geometría visible")
}

pub(crate) fn query(
    g: &TopologicalGraph,
    selected: &Set,
    world: DMat4,
    action: &str,
    planes: &[(DVec3, DVec3)],
    hidden: bool,
) -> Result<Set, &'static str> {
    if !world.is_finite() || world.determinant().abs() < 1e-15 {
        return Err("Revisa la escala del grupo");
    }
    let controls = crate::selection::control_vertices(g, planes);
    if action == "PLANE" {
        return Ok(controls
            .filter_map(|(v, p)| (world.transform_point3(p).z.abs() <= TOLERANCE).then_some(v))
            .collect());
    }
    if selected.is_empty() {
        return Err("Selecciona al menos un vértice");
    }
    let visible: Set = controls.map(|(v, _)| v).collect();
    if !selected.is_subset(&visible) {
        return Err("Hay puntos fuera del corte. Revisa la selección");
    }
    if action == "LEVEL" {
        if selected.len() != 1 {
            return Err("Selecciona un solo vértice de referencia");
        }
        let origin = g.vertices[selected.first().unwrap()];
        return Ok(visible
            .into_iter()
            .filter(|v| world.transform_vector3(g.vertices[v] - origin).z.abs() <= TOLERANCE)
            .collect());
    }
    let mut adj: Adjacency = visible.iter().map(|&v| (v, vec![])).collect();
    let skip = if hidden {
        edge_flags::HIDDEN
    } else {
        edge_flags::HIDDEN | edge_flags::USER_HIDDEN | edge_flags::SOFT
    };
    for e in g.edges.values() {
        if e.flags & skip != 0 {
            continue;
        }
        let (a, b) = (e.v1, e.v2);
        if !(visible.contains(&a) && visible.contains(&b)) {
            continue;
        }
        adj.get_mut(&a).unwrap().push(b);
        adj.get_mut(&b).unwrap().push(a);
    }
    let mut out = selected.clone();
    match action {
        "GROW" => {
            for v in selected {
                out.extend(&adj[v]);
            }
        }
        "SHRINK" => {
            out.retain(|v| !adj[v].is_empty() && adj[v].iter().all(|w| selected.contains(w)))
        }
        "LINKED" => {
            let mut queue: VecDeque<_> = selected.iter().copied().collect();
            while let Some(v) = queue.pop_front() {
                for &w in &adj[&v] {
                    if out.insert(w) {
                        queue.push_back(w);
                    }
                }
            }
        }
        "PATH" => return path(g, world, &adj, selected),
        _ => return Err("Acción de vértices desconocida"),
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn fixture(pts: &[[f64; 3]], edges: &[(u64, u64, i32)]) -> TopologicalGraph {
        let mut g = TopologicalGraph::new();
        for &p in pts {
            g.get_or_create_vertex(DVec3::from_array(p));
        }
        for &(a, b, f) in edges {
            g.insert_raw_edge_with_origin(a, b, f, true).unwrap();
        }
        g
    }
    #[test]
    fn rings_and_hidden_edges() {
        let g = fixture(
            &[
                [0., 0., 0.],
                [1., 0., 0.],
                [2., 0., 0.],
                [3., 0., 0.],
                [4., 0., 0.],
                [5., 0., 0.],
                [6., 0., 0.],
            ],
            &[
                (0, 1, 0),
                (1, 2, 0),
                (2, 3, 0),
                (3, 4, edge_flags::SOFT),
                (4, 5, edge_flags::USER_HIDDEN),
                (5, 6, edge_flags::HIDDEN),
            ],
        );
        let run =
            |ids: &Set, action: &str, h| query(&g, ids, DMat4::IDENTITY, action, &[], h).unwrap();
        let seeds = Set::from([2]);
        let grown = run(&seeds, "GROW", true);
        assert_eq!(grown, Set::from([1, 2, 3]));
        assert_eq!(run(&grown, "SHRINK", true), seeds);
        assert_eq!(run(&seeds, "LINKED", false), Set::from([0, 1, 2, 3]));
        assert_eq!(run(&seeds, "LINKED", true), Set::from([0, 1, 2, 3, 4, 5]));
        assert_eq!(
            query(
                &g,
                &seeds,
                DMat4::IDENTITY,
                "LINKED",
                &[(DVec3::X * 2., DVec3::X)],
                false
            )
            .unwrap(),
            Set::from([2, 3])
        );
    }
    #[test]
    fn route_uses_physical_distance() {
        let g = fixture(
            &[
                [0., 0., 0.],
                [1., 1., 0.],
                [2., 0., 0.],
                [-0.8, 0.1, 0.],
                [9., 0., 0.],
            ],
            &[(0, 1, 0), (1, 2, 0), (0, 3, 0), (3, 2, 0)],
        );
        let run = |ids: Set, m| query(&g, &ids, m, "PATH", &[], false);
        assert_eq!(
            run(Set::from([0, 2]), DMat4::IDENTITY).unwrap(),
            Set::from([0, 1, 2])
        );
        assert_eq!(
            run(Set::from([0, 2]), DMat4::from_scale(DVec3::new(1., 3., 1.))).unwrap(),
            Set::from([0, 3, 2])
        );
        assert!(run(Set::from([0, 4]), DMat4::IDENTITY).is_err());
        assert!(run(Set::from([0]), DMat4::IDENTITY).is_err());
    }
    #[test]
    fn level_and_plane_are_in_reference_space() {
        let g = fixture(
            &[[0., 0., 0.], [0., 1., 0.], [1., 0., 1.], [0., 0.00009, 2.]],
            &[],
        );
        let m = DMat4::from_translation(-DVec3::Z)
            * DMat4::from_rotation_x(std::f64::consts::FRAC_PI_2);
        assert_eq!(
            query(&g, &Set::from([0]), m, "LEVEL", &[], false).unwrap(),
            Set::from([0, 2, 3])
        );
        assert_eq!(
            query(&g, &Set::new(), m, "PLANE", &[], false).unwrap(),
            Set::from([1])
        );
    }
}
