//! Intercambio geométrico en metros. Sin lectura de rutas ni recursos externos.
use crate::{
    faces::rebuild_faces,
    mesher::{compute_face_effective_flips, slice_graph_by_plane, triangulate_face},
    topology::{
        canonical_cycle_signature as signature, edge_flags, TopologicalGraph as Graph, EPSILON,
    },
};
use glam::{DMat4, DVec3};
use std::{
    collections::{BTreeMap, BTreeSet},
    fmt::Write,
};

type Res<T> = Result<T, &'static str>;
type Plane = ([f64; 3], [f64; 3]);
const LIMIT: usize = 10000;

fn number(s: &str) -> Res<f64> {
    s.parse::<f64>()
        .ok()
        .filter(|v| v.is_finite() && v.abs() <= 1e10)
        .ok_or("Coordenada inválida")
}

pub fn read_obj(s: &str) -> Res<Graph> {
    let mut g = Graph::new();
    let mut verts = Vec::new();
    let mut requested = BTreeSet::new();
    let mut count = 0;
    for line in s.lines() {
        let mut tokens = line.split('#').next().unwrap_or("").split_whitespace();
        let kind = tokens.next().unwrap_or("");
        match kind {
            "v" => {
                if verts.len() >= LIMIT {
                    return Err("OBJ supera los 10 000 vértices");
                }
                let mut next = || number(tokens.next().ok_or("Vértice incompleto")?);
                let p = DVec3::new(next()?, next()?, next()?);
                verts.push(g.get_or_create_vertex(p));
            }
            "f" | "l" => {
                let mut row = Vec::new();
                for token in tokens {
                    let i = token
                        .split('/')
                        .next()
                        .unwrap_or("")
                        .parse::<i64>()
                        .map_err(|_| "Índice OBJ inválido")?;
                    let pos = if i < 0 { verts.len() as i64 + i } else { i - 1 };
                    row.push(*verts.get(pos as usize).ok_or("Índice OBJ fuera de rango")?);
                    count += 1;
                    if count > LIMIT * 6 {
                        return Err("OBJ demasiado complejo");
                    }
                }
                if kind == "f" {
                    if row.len() < 3 || row.iter().collect::<BTreeSet<_>>().len() != row.len() {
                        return Err("Cara OBJ degenerada");
                    }
                    requested.insert(signature(&row));
                    row.push(row[0]);
                }
                if row.len() < 2 {
                    return Err("Línea OBJ incompleta");
                }
                for w in row.windows(2) {
                    g.insert_raw_edge_with_origin(w[0], w[1], edge_flags::HARD, true)
                        .ok_or("Arista OBJ degenerada")?;
                }
            }
            "" | "o" | "g" | "vt" | "vn" | "s" | "mtllib" | "usemtl" => {}
            _ => return Err("OBJ admite geometría poligonal y líneas"),
        }
    }
    if g.edges.is_empty() {
        return Err("OBJ sin geometría");
    }
    g.prune_orphan_vertices();
    rebuild_faces(&mut g);
    // No rellenar huecos o extremos abiertos que el archivo no incluye.
    let existing: BTreeSet<_> = g.faces.values().map(|f| signature(&f.outer_loop)).collect();
    if !requested.is_subset(&existing) {
        return Err("El OBJ contiene caras no planas o incompatibles");
    }
    g.void_cycles
        .extend(existing.difference(&requested).cloned());
    if !g.void_cycles.is_empty() {
        rebuild_faces(&mut g);
    }
    Ok(g)
}

pub fn write_obj(g: &Graph, m: DMat4) -> Res<String> {
    if g.edges.is_empty() {
        return Err("El grupo abierto no tiene geometría propia");
    }
    let mut s = String::from("# BlendSketch OBJ - metres, Z up\n");
    let mut ids = BTreeMap::new();
    for (i, (&id, &p)) in g.vertices.iter().enumerate() {
        let q = m.transform_point3(p);
        ids.insert(id, i + 1);
        writeln!(s, "v {:.12} {:.12} {:.12}", q.x, q.y, q.z).unwrap();
    }
    let flips = compute_face_effective_flips(g);
    for (&id, f) in &g.faces {
        let mut face = |row: &[u64]| {
            s.push('f');
            let reverse = flips[&id] ^ (m.determinant() < 0.);
            for j in 0..row.len() {
                let v = row[if reverse { row.len() - 1 - j } else { j }];
                write!(s, " {}", ids[&v]).unwrap();
            }
            s.push('\n');
        };
        if f.holes.is_empty() {
            face(&f.outer_loop)
        } else {
            for tri in triangulate_face(f, &g.vertices) {
                face(&tri);
            }
        }
    }
    for e in g.edges.values().filter(|e| e.adjacent_faces.is_empty()) {
        writeln!(s, "l {} {}", ids[&e.v1], ids[&e.v2]).unwrap();
    }
    Ok(s)
}

pub fn read_dxf(s: &str) -> Res<Graph> {
    let mut g = Graph::new();
    let mut lines = s.lines();
    let mut entities = false;
    let mut segment: Option<[Option<f64>; 4]> = None;
    let mut count = 0;
    let mut units = false;
    let mut scale = 1.;
    while let Some(code) = lines.next() {
        let code = code.trim();
        let val = lines.next().ok_or("Par DXF incompleto")?.trim();
        if code == "9" {
            units = val == "$INSUNITS";
        }
        if units && code == "70" {
            scale = match val {
                "0" | "6" => 1.,
                "1" => 0.0254,
                "2" => 0.3048,
                "4" => 0.001,
                "5" => 0.01,
                _ => return Err("Unidad DXF no admitida"),
            };
            units = false;
        }
        if code == "2" && val == "ENTITIES" {
            entities = true;
            continue;
        }
        if !entities {
            continue;
        }
        if code == "0" {
            if let Some(values) = segment.take() {
                let [Some(a), Some(b), Some(c), Some(d)] = values else {
                    return Err("LINE incompleta");
                };
                count += 1;
                if count > LIMIT {
                    return Err("DXF supera las 10 000 líneas");
                }
                g.add_sticky_segment(DVec3::new(a, b, 0.) * scale, DVec3::new(c, d, 0.) * scale);
            }
            match val {
                "ENDSEC" => {
                    entities = false;
                }
                "LINE" => segment = Some([None; 4]),
                _ => return Err("DXF 2D solo admite entidades LINE"),
            }
        } else if let Some(ref mut values) = segment {
            if let Some(i) = ["10", "20", "11", "21"].iter().position(|&k| k == code) {
                values[i] = Some(number(val)?);
            }
            if matches!(code, "30" | "31") && number(val)?.abs() > EPSILON {
                return Err("Solo se admiten líneas XY");
            }
        }
    }
    if entities || g.edges.is_empty() {
        return Err("DXF vacío o incompleto");
    }
    rebuild_faces(&mut g);
    Ok(g)
}

pub fn write_dxf(g: &Graph, m: DMat4, plane: Option<Plane>) -> Res<String> {
    let mut s = String::from(
        "0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n6\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n",
    );
    let (segments, origin, normal) = if let Some((p, n)) = plane {
        let point = DVec3::from_array(p);
        let normal = DVec3::from_array(n);
        let seg = slice_graph_by_plane(g, point, normal);
        let world_normal = m
            .inverse()
            .transpose()
            .transform_vector3(normal)
            .try_normalize()
            .ok_or("Plano inválido")?;
        (seg, m.transform_point3(point), world_normal)
    } else {
        let first = g
            .vertices
            .values()
            .next()
            .ok_or("No hay líneas que exportar")?;
        let n = g
            .faces
            .values()
            .next()
            .map(|f| f.normal)
            .unwrap_or(DVec3::Z);
        if g.vertices
            .values()
            .any(|p| (*p - *first).dot(n).abs() > EPSILON)
        {
            return Err("Activa un plano de corte para exportar el sólido");
        }
        let world_normal = m
            .inverse()
            .transpose()
            .transform_vector3(n)
            .try_normalize()
            .ok_or("Transformación inválida")?;
        let seg = g
            .edges
            .values()
            .map(|e| (g.vertices[&e.v1].to_array(), g.vertices[&e.v2].to_array()))
            .collect();
        (seg, m.transform_point3(*first), world_normal)
    };
    if segments.is_empty() {
        return Err("El corte no intersecta el grupo abierto");
    }
    // La inversión del semiespacio visible no debe reflejar las coordenadas CAD.
    // En planta conservar +X/+Y y en alzado dejar +Z hacia arriba.
    let dominant = normal.abs().max_element();
    let sign = if normal.z.abs() == dominant {
        normal.z.signum()
    } else if normal.x.abs() == dominant {
        normal.x.signum()
    } else {
        -normal.y.signum()
    };
    let normal = normal * sign;
    let seed = if normal.x.abs() < 0.95 {
        DVec3::X
    } else {
        DVec3::Y
    };
    let u = (seed - normal * normal.dot(seed)).normalize();
    let v = normal.cross(u);
    let origin = normal * normal.dot(origin);
    for (a, b) in segments {
        let [a, b] = [a, b].map(|p| m.transform_point3(DVec3::from_array(p)) - origin);
        writeln!(
            s,
            "0\nLINE\n8\nBlendSketch\n10\n{:.12}\n20\n{:.12}\n30\n0\n11\n{:.12}\n21\n{:.12}\n31\n0",
            a.dot(u),
            a.dot(v),
            b.dot(u),
            b.dot(v)
        )
        .unwrap();
    }
    s.push_str("0\nENDSEC\n0\nEOF\n");
    Ok(s)
}

#[cfg(test)]
mod tests {
    use super::*;
    const RECT: &str = "v 0 0 0\nv 2 0 0\nv 2 1 0\nv 0 1 0\nf -4/1 -3/2 -2/3 -1/4\n";
    #[test]
    fn obj_and_slice_roundtrip() {
        let mut g = read_obj(RECT).unwrap();
        crate::operations::push_pull_face(&mut g, 1, 2.).unwrap();
        let m = DMat4::from_scale(DVec3::new(-2., 1., 1.));
        let copy = read_obj(&write_obj(&g, m).unwrap()).unwrap();
        assert!((crate::booleans::compute_solid_info(&copy).1 - 8.).abs() < EPSILON);
        assert!(write_dxf(&copy, m, None).is_err());
        let dxf = write_dxf(&g, m, Some(([0., 0., 1.], [0., 0., 1.]))).unwrap();
        let flat = read_dxf(&dxf).unwrap();
        assert_eq!(flat.faces.len(), 1);
        let length: f64 = flat
            .edges
            .values()
            .map(|e| flat.vertices[&e.v1].distance(flat.vertices[&e.v2]))
            .sum();
        assert!((length - 10.).abs() < EPSILON);
    }
    #[test]
    fn reversing_cut_keeps_dxf_plan_coordinates() {
        let mut g = read_obj(RECT).unwrap();
        crate::operations::push_pull_face(&mut g, 1, 2.).unwrap();
        let matrix = DMat4::from_translation(DVec3::new(2., 3., 0.));
        for z in [1., -1.] {
            let flat = read_dxf(&write_dxf(&g, matrix, Some(([0., 0., 1.], [0., 0., z]))).unwrap())
                .unwrap();
            assert!(flat.vertices.values().all(|p| p.y >= 3. && p.y <= 4.));
        }
    }
    #[test]
    fn reject_bad_files_and_preserve_open_obj() {
        assert!(read_obj("v nan 0 0\n").is_err());
        assert!(read_obj("v 1 2 3\nl 1 0").is_err());
        assert!(read_dxf("0\nSECTION\n2\nENTITIES\n0\nARC\n0\nENDSEC\n").is_err());
        let g = read_obj(&RECT.replace("f -4/1 -3/2 -2/3 -1/4", "l 1 2 3 4 1")).unwrap();
        assert!(g.faces.is_empty());
    }
}
