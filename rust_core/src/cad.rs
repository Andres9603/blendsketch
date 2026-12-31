//! Mediciones en metros de mundo. Las ediciones se validan sobre una copia del grafo.
use crate::topology::{canonical_cycle_signature, edge_flags, TopologicalGraph as Graph, EPSILON};
use crate::{
    faces::rebuild_faces, mesher::triangulate_face, operations::add_sticky_curve_polyline,
};
use glam::{DMat4, DQuat, DVec3};
use std::collections::{BTreeMap, BTreeSet};
type Ids = BTreeSet<u64>;
type ResultCad<T> = Result<T, &'static str>;
pub type Info = (f64, f64, Vec<u16>, Option<(f64, usize, bool)>, bool);

struct Curve {
    ids: Ids,
    origin: DVec3,
    start: DVec3,
    axis: DVec3,
    sweep: f64,
    scale: f64,
    closed: bool,
    editable: bool,
}

fn isolated(g: &Graph, ids: &Ids) -> bool {
    let verts: Ids = ids
        .iter()
        .flat_map(|id| [g.edges[id].v1, g.edges[id].v2])
        .collect();
    !g.edges
        .iter()
        .any(|(id, e)| !ids.contains(id) && (verts.contains(&e.v1) || verts.contains(&e.v2)))
        && verts.is_disjoint(&g.pinned_vertices)
        && !g.void_cycles.iter().flatten().any(|v| verts.contains(v))
        && !g.faces.values().any(|f| {
            f.holes.iter().flatten().any(|v| verts.contains(v))
                || (!f.holes.is_empty() && f.outer_loop.iter().any(|v| verts.contains(v)))
        })
}

fn curve(g: &Graph, selected: &Ids, m: DMat4) -> Option<Curve> {
    let first = g.edges.get(selected.first()?)?;
    let cid = first.curve_id?;
    let origin = first.curve_center?;
    let mut adj: BTreeMap<u64, Vec<u64>> = BTreeMap::new();
    let mut ids = Ids::new();
    for (&id, e) in &g.edges {
        if e.curve_id != Some(cid) {
            continue;
        }
        if e.curve_center != Some(origin) {
            return None;
        }
        ids.insert(id);
        adj.entry(e.v1).or_default().push(e.v2);
        adj.entry(e.v2).or_default().push(e.v1);
    }
    if ids.len() < 2 || !selected.is_subset(&ids) || adj.values().any(|n| n.len() > 2) {
        return None;
    }
    let ends: Vec<_> = adj
        .iter()
        .filter(|(_, n)| n.len() == 1)
        .map(|(&v, _)| v)
        .collect();
    let closed = ends.is_empty();
    if !closed && ends.len() != 2 {
        return None;
    }
    let mut v = *ends.first().unwrap_or(adj.keys().next()?);
    let start = g.vertices[&v] - origin;
    let r = start.length();
    if r <= EPSILON {
        return None;
    }
    let axis = start
        .cross(g.vertices[&adj[&v][0]] - origin)
        .try_normalize()?;
    let x = m.transform_vector3(start.normalize());
    let y = m.transform_vector3(axis.cross(start.normalize()));
    let scale = x.length();
    if scale < EPSILON
        || (y.length() - scale).abs() > EPSILON * scale
        || x.dot(y).abs() > EPSILON * scale * scale
    {
        return None;
    }
    let mut prev = None;
    let mut sweep = 0.;
    for _ in 0..ids.len() {
        let next = *adj[&v].iter().find(|&&n| Some(n) != prev)?;
        let a = g.vertices[&v] - origin;
        let b = g.vertices[&next] - origin;
        let angle = axis.dot(a.cross(b)).atan2(a.dot(b));
        if angle <= 0.
            || (b.length() - r).abs() > EPSILON * r.max(1.)
            || axis.dot(b).abs() > EPSILON
        {
            return None;
        }
        sweep += angle;
        prev = Some(v);
        v = next;
    }
    if sweep > std::f64::consts::TAU + EPSILON {
        return None;
    }
    let editable = isolated(g, &ids);
    Some(Curve {
        ids,
        origin,
        start,
        axis,
        sweep,
        scale,
        closed,
        editable,
    })
}

pub fn info(g: &Graph, faces: &Ids, edges: &Ids, m: DMat4) -> Info {
    let arc = curve(g, edges, m);
    let measured = arc.as_ref().map_or(edges, |c| &c.ids);
    let chord_length: f64 = measured
        .iter()
        .filter_map(|id| g.edges.get(id))
        .map(|e| {
            m.transform_vector3(g.vertices[&e.v2] - g.vertices[&e.v1])
                .length()
        })
        .sum();
    let length = match &arc {
        Some(c) if g.edges[c.ids.first().unwrap()].is_smooth_curve => {
            c.start.length() * c.scale * c.sweep
        }
        _ => chord_length,
    };
    let mut slots = BTreeSet::new();
    let mut area = 0.;
    for id in faces {
        if let Some(f) = g.faces.get(id) {
            slots.insert(g.get_face_material(*id));
            for [a, b, c] in triangulate_face(f, &g.vertices) {
                let ab = m.transform_vector3(g.vertices[&b] - g.vertices[&a]);
                let ac = m.transform_vector3(g.vertices[&c] - g.vertices[&a]);
                area += ab.cross(ac).length() * 0.5;
            }
        }
    }
    let editable = arc.as_ref().map_or_else(
        || {
            edges.len() == 1
                && g.edges[edges.first().unwrap()].curve_id.is_none()
                && isolated(g, edges)
        },
        |c| c.editable,
    );
    (
        length,
        area,
        slots.into_iter().collect(),
        arc.map(|c| (c.start.length() * c.scale, c.ids.len(), c.closed)),
        editable,
    )
}

pub fn resize(
    g: &mut Graph,
    edges: &Ids,
    m: DMat4,
    value: f64,
    segments: usize,
    by_length: bool,
) -> ResultCad<Ids> {
    if !m.is_finite() || !value.is_finite() || value <= EPSILON {
        return Err("Medida inválida");
    }
    let mut out = g.clone();
    let result;
    if let Some(c) = curve(g, edges, m) {
        if !c.editable
            || !((if c.closed { 3 } else { 2 })..=512).contains(&segments)
            || c.sweep / segments as f64 >= std::f64::consts::PI
        {
            return Err("Curva conectada o número de segmentos inválido");
        }
        let e = &g.edges[c.ids.first().unwrap()];
        let radius = if !by_length {
            value
        } else if e.is_smooth_curve {
            value / c.sweep
        } else {
            let n = segments as f64;
            value / (2. * n * (c.sweep / (2. * n)).sin())
        };
        let face = e.adjacent_faces.first().map(|id| {
            (
                g.get_face_material(*id),
                g.flipped_cycles
                    .contains(&canonical_cycle_signature(&g.faces[id].outer_loop)),
            )
        });
        let pts: Vec<_> = (0..segments + usize::from(!c.closed))
            .map(|i| {
                c.origin
                    + DQuat::from_axis_angle(c.axis, c.sweep * i as f64 / segments as f64)
                        * c.start.normalize()
                        * (radius / c.scale)
            })
            .collect();
        for &id in &c.ids {
            out.remove_edge(id);
        }
        out.prune_orphan_vertices();
        add_sticky_curve_polyline(&mut out, &pts, c.closed, Some(c.origin), e.is_smooth_curve);
        let cid = out.next_curve_id - 1;
        out.flipped_cycles
            .retain(|sig| sig.iter().all(|v| out.vertices.contains_key(v)));
        result = out
            .edges
            .iter()
            .filter_map(|(&id, e)| (e.curve_id == Some(cid)).then_some(id))
            .collect::<Ids>();
        if result.len() != segments
            || out.edges.len() + c.ids.len() != g.edges.len() + segments
            || !isolated(&out, &result)
            || out.faces.len() != g.faces.len()
        {
            return Err("La curva intersecta otra geometría");
        }
        for id in &result {
            out.edges.get_mut(id).unwrap().flags = e.flags;
        }
        if let Some((slot, flip)) = face {
            let id = *out.edges[result.first().unwrap()]
                .adjacent_faces
                .first()
                .ok_or("Se perdió la cara")?;
            out.set_face_material(id, slot);
            if flip {
                out.flipped_cycles
                    .insert(canonical_cycle_signature(&out.faces[&id].outer_loop));
            }
        }
    } else {
        if segments != 0 || edges.len() != 1 || !isolated(g, edges) {
            return Err("Selecciona una arista libre");
        }
        let id = *edges.first().unwrap();
        let e = &g.edges[&id];
        let a = g.vertices[&e.v1];
        let d = g.vertices[&e.v2] - a;
        let len = m.transform_vector3(d).length();
        if len <= EPSILON || e.curve_id.is_some() {
            return Err("Arista no editable");
        }
        out.remove_edge(id);
        out.prune_orphan_vertices();
        out.add_sticky_segment_full(a, a + d * (value / len), true, true, false);
        result = out
            .edges
            .keys()
            .filter(|k| !g.edges.contains_key(k))
            .copied()
            .collect();
        if result.len() != 1 || out.edges.len() != g.edges.len() || !isolated(&out, &result) {
            return Err("La arista intersecta otra geometría");
        }
        out.edges.get_mut(result.first().unwrap()).unwrap().flags = e.flags;
        rebuild_faces(&mut out);
    }
    *g = out;
    Ok(result)
}

struct End {
    sides: [(u64, u64); 2],
    points: Vec<DVec3>,
    center: DVec3,
}

fn profile(g: &Graph, id: u64, v: u64, m: DMat4, size: f64, n: usize) -> ResultCad<End> {
    let edge = &g.edges[&id];
    let touch: Vec<_> = g
        .edges
        .iter()
        .filter(|(&k, e)| k != id && (e.v1 == v || e.v2 == v))
        .collect();
    if touch.len() != 2 || g.pinned_vertices.contains(&v) {
        return Err("Se requieren tres aristas por extremo");
    }
    let origin = g.vertices[&v];
    let rail = m
        .transform_vector3(g.vertices[&edge.v2] - g.vertices[&edge.v1])
        .normalize();
    let mut sides = [(0, 0); 2];
    let mut dir = [DVec3::ZERO; 2];
    for (i, f) in edge.adjacent_faces.iter().enumerate() {
        let &(k, e) = touch
            .iter()
            .find(|(_, e)| e.adjacent_faces.contains(f))
            .ok_or("Extremo no prismático")?;
        if e.curve_id.is_some() {
            return Err("El perfil ya contiene curvas");
        }
        let other = if e.v1 == v { e.v2 } else { e.v1 };
        sides[i] = (*k, other);
        dir[i] = m.transform_vector3(g.vertices[&other] - origin);
        if dir[i].normalize().dot(rail).abs() > EPSILON {
            return Err("El extremo debe ser perpendicular a la arista");
        }
    }
    let [a, b] = dir.map(|d| d.normalize());
    let half = a.angle_between(b) * 0.5;
    if !half.is_finite() || a.cross(b).length() < EPSILON {
        return Err("Ángulo degenerado");
    }
    let trim = if n == 1 { size } else { size / half.tan() };
    if dir.iter().any(|d| d.length() <= trim + EPSILON) {
        return Err("El bisel supera el espacio disponible");
    }
    let center = (a + b).normalize() * (trim / half.cos());
    let inv = m.inverse();
    let local = |p| origin + inv.transform_vector3(p);
    let start = a * trim - center;
    let end = b * trim - center;
    let axis = start.cross(end).normalize();
    let angle = start.angle_between(end);
    let points: Vec<_> = (0..=n)
        .map(|i| local(center + DQuat::from_axis_angle(axis, angle * i as f64 / n as f64) * start))
        .collect();
    if points
        .windows(2)
        .any(|w| w[0].distance(w[1]) <= EPSILON * 2.)
    {
        return Err("Segmentos demasiado pequeños");
    }
    Ok(End {
        sides,
        points,
        center: local(center),
    })
}

pub fn bevel(
    g: &mut Graph,
    ids: &Ids,
    m: DMat4,
    size: f64,
    n: usize,
    preview: bool,
) -> ResultCad<Vec<[f64; 3]>> {
    if ids.is_empty()
        || !size.is_finite()
        || size <= EPSILON
        || !(1..=64).contains(&n)
        || !m.is_finite()
        || m.determinant().abs() < 1e-15
    {
        return Err("Selecciona aristas y usa una medida positiva y 1 a 64 segmentos");
    }
    let mut lines = Vec::new();
    let mut out = if preview { Graph::new() } else { g.clone() };
    let mut used = Ids::new();
    for &id in ids {
        let edge = g.edges.get(&id).ok_or("Arista inexistente")?;
        if edge.adjacent_faces.len() != 2 || edge.curve_id.is_some() {
            return Err("Selecciona una arista recta entre dos caras");
        }
        let ends = [
            profile(g, id, edge.v1, m, size, n)?,
            profile(g, id, edge.v2, m, size, n)?,
        ];
        let delta = g.vertices[&edge.v2] - g.vertices[&edge.v1];
        let mat = edge
            .adjacent_faces
            .iter()
            .map(|fid| g.get_face_material(*fid))
            .find(|&s| s != 0)
            .unwrap_or(0);
        let mut rows = Vec::new();
        for end in &ends {
            for &(k, _) in &end.sides {
                if !used.insert(k) {
                    return Err("Los biseles comparten un extremo o un lateral");
                }
            }
            for w in end.points.windows(2) {
                lines.extend([w[0].to_array(), w[1].to_array()]);
            }
            if preview {
                continue;
            }
            let row: Vec<_> = end
                .points
                .iter()
                .map(|&p| out.get_or_create_vertex(p))
                .collect();
            for (i, &(k, other)) in end.sides.iter().enumerate() {
                let old = out.remove_edge(k).ok_or("Lateral compartido")?;
                out.insert_raw_edge_full(row[i * n], other, old.flags, old.user_drawn, false, None);
            }
            let cid = (n > 1).then(|| out.allocate_curve_id());
            for w in row.windows(2) {
                out.insert_raw_edge_with_curve(
                    w[0],
                    w[1],
                    edge_flags::HARD,
                    true,
                    n > 1,
                    cid.map(|_| end.center),
                    cid,
                );
            }
            rows.push(row);
        }
        let mut rails = Vec::new();
        for i in 0..=n {
            let a = ends[0].points[i];
            let b = ends[1].points[i];
            if (b - a - delta).length() > EPSILON {
                return Err("Las caras deben formar un prisma");
            }
            lines.extend([a.to_array(), b.to_array()]);
            if preview {
                continue;
            }
            let flag = if n > 1 {
                edge_flags::SOFT
            } else {
                edge_flags::HARD
            };
            rails.push(
                out.insert_raw_edge_full(rows[0][i], rows[1][i], flag, true, false, None)
                    .ok_or("Bisel degenerado")?,
            );
        }
        if preview {
            continue;
        }
        out.remove_edge(id);
        let old_count = out.faces.len();
        rebuild_faces(&mut out);
        if out.faces.len() != old_count + n
            || rails
                .iter()
                .any(|id| out.edges[id].adjacent_faces.len() != 2)
        {
            return Err("El bisel produciría una topología inválida");
        }
        for pair in rails.windows(2) {
            let fid = *out.edges[&pair[0]]
                .adjacent_faces
                .iter()
                .find(|f| out.edges[&pair[1]].adjacent_faces.contains(f))
                .ok_or("Falta una cara del bisel")?;
            out.set_face_material(fid, mat);
        }
        out.prune_orphan_vertices();
        out.face_materials
            .retain(|sig, _| sig.iter().all(|v| out.vertices.contains_key(v)));
        out.flipped_cycles
            .retain(|sig| sig.iter().all(|v| out.vertices.contains_key(v)));
    }
    if !preview {
        if g.edges.values().all(|e| e.adjacent_faces.len() == 2)
            && !crate::booleans::compute_solid_info(&out).0
        {
            return Err("El bisel abriría el sólido");
        }
        *g = out;
    }
    Ok(lines)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::operations::{
        add_sticky_polyline, orient_connected_faces, push_pull_face, reverse_faces_orientation,
    };
    const I: DMat4 = DMat4::IDENTITY;
    fn square() -> Graph {
        let mut g = Graph::new();
        add_sticky_polyline(
            &mut g,
            &[DVec3::ZERO, DVec3::X, DVec3::X + DVec3::Y, DVec3::Y],
            true,
            true,
        );
        g
    }
    fn cube() -> Graph {
        let mut g = square();
        let base = *g.faces.keys().next().unwrap();
        push_pull_face(&mut g, base, 1.).unwrap();
        g
    }
    fn first(g: &Graph) -> Ids {
        Ids::from([*g.edges.keys().next().unwrap()])
    }
    #[test]
    fn normals_only_selected_components_then_all() {
        use crate::{operations::recalculate_normals, selection::SelectionSet};
        let mut g = cube();
        let x = DVec3::X * 4.;
        add_sticky_polyline(&mut g, &[x, x + DVec3::X, x + DVec3::X + DVec3::Y, x + DVec3::Y], true, true);
        let base = g.faces.values().find(|f| g.vertices[&f.outer_loop[0]].x > 3.).unwrap().id;
        push_pull_face(&mut g, base, 1.).unwrap();
        let mut sel = SelectionSet::default();
        assert_eq!(recalculate_normals(&mut g, &sel).1, 2);
        let faces = g.faces.keys().copied().collect::<Vec<_>>();
        g.set_face_material(faces[0], 5);
        let initial = g.flipped_cycles.clone();
        reverse_faces_orientation(&mut g, &faces);
        sel.faces.insert(faces[0]);
        assert_eq!(recalculate_normals(&mut g, &sel), (6, 1, 0, 0));
        assert_eq!(recalculate_normals(&mut g, &sel), (0, 1, 0, 0));
        sel.clear();
        assert_eq!(recalculate_normals(&mut g, &sel), (6, 2, 0, 0));
        assert_eq!(initial, g.flipped_cycles);
        assert_eq!(g.get_face_material(faces[0]), 5);
    }

    #[test]
    fn normals_open_anchor_and_nonmanifold() {
        use crate::{operations::recalculate_normals, selection::SelectionSet};
        let mut g = square();
        let mut sel = SelectionSet::default();
        sel.edges = first(&g);
        let face = *g.faces.keys().next().unwrap();
        reverse_faces_orientation(&mut g, &[face]);
        let before = g.flipped_cycles.clone();
        assert_eq!(recalculate_normals(&mut g, &sel), (0, 0, 1, 0));
        let edge = g.edges.values_mut().next().unwrap();
        edge.adjacent_faces.extend([face, face]);
        assert_eq!(recalculate_normals(&mut g, &sel), (0, 0, 0, 1));
        assert_eq!(before, g.flipped_cycles);
    }

    #[test]
    fn world_measurements_and_slot() {
        let mut g = square();
        let fid = *g.faces.keys().next().unwrap();
        g.set_face_material(fid, 3);
        let m = DMat4::from_scale(DVec3::new(2., 3., 4.));
        let (len, area, slots, _, editable) =
            info(&g, &Ids::from([fid]), &g.edges.keys().copied().collect(), m);
        assert_eq!((len, area, slots, editable), (10., 6., vec![3], false));
    }
    #[test]
    fn free_line_world_length() {
        let mut g = Graph::new();
        add_sticky_polyline(&mut g, &[DVec3::ZERO, DVec3::X], false, true);
        let ids = first(&g);
        let m = DMat4::from_scale(DVec3::splat(2.));
        let new = resize(&mut g, &ids, m, 5., 0, false).unwrap();
        assert_eq!(info(&g, &Ids::new(), &new, m).0, 5.);
    }
    #[test]
    fn resize_circle_and_open_arc() {
        for closed in [true, false] {
            let mut g = Graph::new();
            let pts = [DVec3::X, DVec3::Y, -DVec3::X, -DVec3::Y];
            add_sticky_curve_polyline(&mut g, &pts, closed, Some(DVec3::ZERO), true);
            if closed {
                let f = *g.faces.keys().next().unwrap();
                g.set_face_material(f, 2);
            }
            let ids = first(&g);
            let new = resize(&mut g, &ids, I, 2., 12, false).unwrap();
            let c = curve(&g, &new, I).unwrap();
            assert_eq!((new.len(), c.closed), (12, closed));
            assert!((c.start.length() - 2.).abs() < EPSILON);
            assert!(
                (c.sweep - std::f64::consts::TAU * if closed { 1. } else { 0.75 }).abs() < EPSILON
            );
            if closed {
                assert_eq!(g.get_face_material(*g.faces.keys().next().unwrap()), 2);
            }
        }
    }
    #[test]
    fn curve_length_survives_resegmentation_and_legacy_counter() {
        for smooth in [true, false] {
            let mut g = Graph::new();
            let pts = [DVec3::X, DVec3::Y, -DVec3::X, -DVec3::Y];
            add_sticky_curve_polyline(&mut g, &pts, true, Some(DVec3::ZERO), smooth);
            g.next_curve_id = 0;
            let ids = first(&g);
            let old = info(&g, &Ids::new(), &ids, I).0;
            assert!(
                (old - if smooth {
                    std::f64::consts::TAU
                } else {
                    4. * 2f64.sqrt()
                })
                .abs()
                    < EPSILON
            );
            let new = resize(&mut g, &ids, I, 10., 16, true).unwrap();
            assert!((info(&g, &Ids::new(), &new, I).0 - 10.).abs() < EPSILON);
        }
    }
    #[test]
    fn conflicting_bevel_is_atomic_and_connected_curve_is_read_only() {
        let mut g = cube();
        let e = g.edges.values().next().unwrap();
        let ids = g
            .edges
            .iter()
            .filter_map(|(k, t)| (t.v1 == e.v1 || t.v2 == e.v1).then_some(*k))
            .collect();
        let before = bincode::serialize(&g).unwrap();
        assert!(bevel(&mut g, &ids, I, 0.1, 3, false).is_err());
        assert_eq!(before, bincode::serialize(&g).unwrap());
        let mut g = Graph::new();
        let pts = [DVec3::X, DVec3::Y, -DVec3::X, -DVec3::Y];
        add_sticky_curve_polyline(&mut g, &pts, true, Some(DVec3::ZERO), true);
        add_sticky_polyline(&mut g, &[DVec3::X, DVec3::X * 2.], false, true);
        let ids = first(&g);
        assert!(!info(&g, &Ids::new(), &ids, I).4);
        assert!(resize(&mut g, &ids, I, 3., 16, false).is_err());
    }
    #[test]
    fn outward_even_when_seed_reversed() {
        let mut g = cube();
        let fid = *g.faces.keys().next().unwrap();
        reverse_faces_orientation(&mut g, &[fid]);
        assert_eq!(orient_connected_faces(&mut g, fid), 1);
        assert!(g.flipped_cycles.is_empty());
        assert_eq!(orient_connected_faces(&mut g, fid), 0);
    }
    #[test]
    fn bevel_solid_volume_soft_and_preview() {
        for n in [1, 4, 12] {
            let mut g = cube();
            let ids = first(&g);
            let fid = g.edges[ids.first().unwrap()].adjacent_faces[0];
            g.set_face_material(fid, 4);
            let before = bincode::serialize(&g).unwrap();
            assert_eq!(
                bevel(&mut g, &ids, I, 0.2, n, true).unwrap().len(),
                6 * n + 2
            );
            assert!(bevel(&mut g, &ids, I, 1.2, n, false).is_err());
            assert_eq!(before, bincode::serialize(&g).unwrap());
            bevel(&mut g, &ids, I, 0.2, n, false).unwrap();
            let (solid, vol, _) = crate::booleans::compute_solid_info(&g);
            assert!(solid);
            let expected = 0.96 + 0.02 * n as f64 * (std::f64::consts::FRAC_PI_2 / n as f64).sin();
            assert!((vol - expected).abs() < EPSILON, "{vol} != {expected}");
            assert_eq!(
                g.edges
                    .values()
                    .filter(|e| e.flags & edge_flags::SOFT != 0)
                    .count(),
                if n == 1 { 0 } else { n + 1 }
            );
            assert_eq!(g.face_materials.len(), n + 1);
        }
    }
}
