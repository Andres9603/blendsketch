//! Contornos de fuentes locales. La fuente no se incorpora al archivo SKM8.
use crate::topology::{canonical_cycle_signature, edge_flags, TopologicalGraph as Graph, EPSILON};
use glam::{DVec2, DVec3};

type Rings = Vec<Vec<DVec2>>;

#[cfg(windows)]
mod win {
    use super::*;
    use std::ptr::null_mut;
    type Handle = *mut std::ffi::c_void;
    #[repr(C)]
    #[derive(Clone, Copy, Default)]
    struct Point {
        x: i32,
        y: i32,
    }
    impl Point {
        fn pos(self) -> DVec2 {
            DVec2::new(self.x as f64, -(self.y as f64))
        }
    }
    #[link(name = "gdi32")]
    extern "system" {
        fn CreateCompatibleDC(dc: Handle) -> Handle;
        fn DeleteDC(dc: Handle) -> i32;
        fn SelectObject(dc: Handle, obj: Handle) -> Handle;
        fn DeleteObject(obj: Handle) -> i32;
        fn CreateFontW(
            h: i32,
            w: i32,
            e: i32,
            o: i32,
            weight: i32,
            italic: u32,
            underline: u32,
            strike: u32,
            charset: u32,
            prec: u32,
            clip: u32,
            quality: u32,
            pitch: u32,
            name: *const u16,
        ) -> Handle;
        fn SetBkMode(dc: Handle, mode: i32) -> i32;
        fn BeginPath(dc: Handle) -> i32;
        fn TextOutW(dc: Handle, x: i32, y: i32, text: *const u16, count: i32) -> i32;
        fn EndPath(dc: Handle) -> i32;
        fn GetPath(dc: Handle, pts: *mut Point, types: *mut u8, count: i32) -> i32;
        fn GetGlyphIndicesW(
            dc: Handle,
            text: *const u16,
            n: i32,
            glyphs: *mut u16,
            flags: u32,
        ) -> u32;
    }
    struct FontDc {
        dc: Handle,
        font: Handle,
    }
    impl Drop for FontDc {
        fn drop(&mut self) {
            // Liberar el DC primero deja la fuente sin seleccionar.
            unsafe {
                DeleteDC(self.dc);
                DeleteObject(self.font);
            }
        }
    }
    pub(super) fn outlines(text: &str, bold: bool) -> Result<Rings, &'static str> {
        let input: Vec<_> = text.encode_utf16().collect();
        let name: Vec<_> = "Arial\0".encode_utf16().collect();
        let mut glyphs = vec![0u16; input.len()];
        let len = input.len() as i32;
        // Todas las llamadas GDI son síncronas. Los búferes duran hasta el fin del bloque
        // y GetPath recibe el mismo tamaño que ambas asignaciones.
        let (pts, types) = unsafe {
            let dc = CreateCompatibleDC(null_mut());
            if dc.is_null() {
                return Err("No se pudo iniciar GDI");
            }
            let font = CreateFontW(
                -2048,
                0,
                0,
                0,
                if bold { 700 } else { 400 },
                0,
                0,
                0,
                1,
                7,
                0,
                4,
                0,
                name.as_ptr(),
            );
            let _owner = FontDc { dc, font };
            if font.is_null() || SelectObject(dc, font).is_null() || SetBkMode(dc, 1) == 0 {
                return Err("Fuente no disponible");
            }
            if GetGlyphIndicesW(dc, input.as_ptr(), len, glyphs.as_mut_ptr(), 1) != len as u32
                || glyphs.contains(&u16::MAX)
            {
                return Err("El texto contiene caracteres sin glifo en la fuente");
            }
            if BeginPath(dc) == 0
                || TextOutW(dc, 0, 0, input.as_ptr(), len) == 0
                || EndPath(dc) == 0
            {
                return Err("No se pudo obtener el contorno");
            }
            let n = GetPath(dc, null_mut(), null_mut(), 0);
            if !(3..=20000).contains(&n) {
                return Err("Contorno vacío o demasiado complejo");
            }
            let mut pts = vec![Point::default(); n as usize];
            let mut types = vec![0; n as usize];
            if GetPath(dc, pts.as_mut_ptr(), types.as_mut_ptr(), n) != n {
                return Err("Contorno incompleto");
            }
            (pts, types)
        };
        let mut rings = Vec::new();
        let mut ring = Vec::new();
        let mut i = 0;
        while i < pts.len() {
            match types[i] & !1 {
                6 => {
                    if !ring.is_empty() {
                        rings.push(std::mem::take(&mut ring));
                    }
                    ring.push(pts[i].pos());
                }
                2 => ring.push(pts[i].pos()),
                4 if i + 2 < pts.len() => {
                    let a = *ring.last().ok_or("Curva sin inicio")?;
                    let (b, c, d) = (pts[i].pos(), pts[i + 1].pos(), pts[i + 2].pos());
                    for step in 1..=4 {
                        let t = step as f64 / 4.;
                        let u = 1. - t;
                        ring.push(
                            a * u * u * u + b * 3. * t * u * u + c * 3. * t * t * u + d * t * t * t,
                        );
                    }
                    i += 2;
                }
                _ => return Err("Tipo de trazo desconocido"),
            }
            i += 1;
        }
        if !ring.is_empty() {
            rings.push(ring);
        }
        Ok(rings)
    }
}

fn contains(r: &[DVec2], p: DVec2) -> bool {
    let mut inside = false;
    let mut a = r[r.len() - 1];
    for &b in r {
        if (a.y > p.y) != (b.y > p.y) && p.x < a.x + (p.y - a.y) * (b.x - a.x) / (b.y - a.y) {
            inside = !inside;
        }
        a = b;
    }
    inside
}

fn build(mut rings: Rings, height: f64, depth: f64, plane: &str) -> Result<Graph, &'static str> {
    let (u, v) = match plane {
        "XY" => (DVec3::X, DVec3::Y),
        "XZ" => (DVec3::X, DVec3::Z),
        "YZ" => (DVec3::Y, DVec3::Z),
        _ => return Err("Plano desconocido"),
    };
    let mut min = DVec2::splat(f64::INFINITY);
    let mut max = DVec2::splat(f64::NEG_INFINITY);
    for r in &mut rings {
        r.dedup();
        if r.len() > 1 && r.first() == r.last() {
            r.pop();
        }
        for &p in r.iter() {
            min = min.min(p);
            max = max.max(p);
        }
    }
    rings.retain(|r| r.len() >= 3);
    if rings.is_empty()
        || max.y - min.y <= EPSILON
        || rings.iter().map(Vec::len).sum::<usize>() > 2500
    {
        return Err("Usa un texto más breve con contornos visibles");
    }
    let scale = height / (max.y - min.y);
    let mut g = Graph::new();
    for (i, r) in rings.iter().enumerate() {
        let hole = rings
            .iter()
            .enumerate()
            .filter(|(j, b)| *j != i && contains(b, r[0]))
            .count()
            % 2
            == 1;
        let mut base = Vec::new();
        for z in [0., depth] {
            let mut row = Vec::new();
            for &pt in r {
                let p = (pt - min) * scale;
                let pos = u * p.x + v * p.y + u.cross(v) * z;
                let count = g.vertices.len();
                let id = g.get_or_create_vertex(pos);
                if g.vertices.len() == count {
                    return Err("Contornos en contacto. Aumenta la altura o separa las letras");
                }
                row.push(id);
            }
            for j in 0..row.len() {
                g.insert_raw_edge_with_origin(
                    row[j],
                    row[(j + 1) % row.len()],
                    edge_flags::HARD,
                    true,
                );
                if z > 0. {
                    let prev = r[(j + r.len() - 1) % r.len()];
                    let next = r[(j + 1) % r.len()];
                    let smooth = (r[j] - prev).normalize().dot((next - r[j]).normalize()) > 0.94;
                    g.insert_raw_edge_with_origin(
                        base[j],
                        row[j],
                        if smooth {
                            edge_flags::SOFT
                        } else {
                            edge_flags::HARD
                        },
                        true,
                    );
                }
            }
            if hole {
                g.void_cycles.insert(canonical_cycle_signature(&row));
            }
            if depth == 0. {
                break;
            }
            base = row;
        }
    }
    crate::faces::rebuild_faces(&mut g);
    let expected = if depth > 0. { 2 } else { 1 };
    if g.faces.is_empty() || g.edges.values().any(|e| e.adjacent_faces.len() != expected) {
        return Err("El texto no forma contornos válidos. Prueba otra altura o texto");
    }
    Ok(g)
}

pub fn create(
    text: &str,
    height: f64,
    depth: f64,
    plane: &str,
    bold: bool,
) -> Result<Graph, &'static str> {
    if text.trim().is_empty()
        || text.chars().count() > 64
        || text.chars().any(char::is_control)
        || !(0.005..=1000.).contains(&height)
        || !(0.0..=100.).contains(&depth)
        || (depth > 0. && depth < 0.0001)
    {
        return Err("Usa 1 a 64 caracteres, altura desde 5 mm y relieve de 0 o al menos 0,1 mm");
    }
    #[cfg(windows)]
    {
        build(win::outlines(text, bold)?, height, depth, plane)
    }
    #[cfg(not(windows))]
    {
        let _ = (plane, bold);
        Err("Texto 3D requiere Windows")
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn counter_and_extrusion_are_preserved() {
        let rect = |a, b| {
            vec![
                DVec2::new(a, a),
                DVec2::new(b, a),
                DVec2::new(b, b),
                DVec2::new(a, b),
            ]
        };
        for plane in ["XY", "XZ", "YZ"] {
            let g = build(vec![rect(0., 4.), rect(1., 3.)], 2., 0.2, plane).unwrap();
            let (ok, vol, _) = crate::booleans::compute_solid_info(&g);
            assert!(ok && (vol - 0.6).abs() < EPSILON);
            assert_eq!(g.faces.values().filter(|f| !f.holes.is_empty()).count(), 2);
        }
    }
    #[cfg(windows)]
    #[test]
    fn native_outlines_with_accents_and_holes() {
        for (s, depth) in [
            ("B8O", 0.02),
            ("ÁREA 01", 0.),
            ("Baño", 0.01),
            ("BlendSketch", 0.03),
        ] {
            let g = create(s, 0.25, depth, "XZ", true).unwrap_or_else(|e| panic!("{s}: {e}"));
            if s == "B8O" {
                assert_eq!(g.faces.values().map(|f| f.holes.len()).sum::<usize>(), 10);
            }
        }
        assert!(create(" ", 0.2, 0.01, "XY", false).is_err());
        assert!(create("A", f64::NAN, 0.0, "XY", false).is_err());
    }
}
