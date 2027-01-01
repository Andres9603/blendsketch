pub mod booleans;
mod cad;
mod make_face;
mod cleanup;
mod lettering;
mod exchange;
pub mod faces;
pub mod inference;
pub mod mesher;
pub mod operations;
pub mod selection;
mod vertex_selection;
pub mod topology;

use booleans::{
    compute_solid_info, evaluate_solid_boolean_pair, intersect_faces_in_graph,
    soften_edges_by_angle,
};
use glam::{DMat3, DMat4, DVec2, DVec3};
use inference::{
    solve_snap_multi, solve_snap_query, SceneSnapTarget, SnapQueryParams, SnapResult,
    SnapSpatialIndex,
};
use mesher::{
    build_blender_mesh_buffers, build_blender_mesh_buffers_clipped,
    clip_cad_wires_and_section_cuts, slice_graph_by_plane,
};
use operations::{
    add_sticky_curve_polyline, add_sticky_polyline, apply_follow_me,
    apply_mirror_or_copy_selection, apply_move_or_copy_selection, apply_rotate_or_copy_selection,
    apply_scale_selection, build_follow_me_path_from_vids, compute_center_arc_full,
    compute_circle_or_polygon, compute_face_offset_loop, compute_face_offset_loops,
    compute_selection_offset_polylines, compute_three_point_arc_full, compute_two_point_arc_full,
    divide_edge_equal_segments, extract_connected_volume_by_face,
    extract_vertex_subset_to_new_graph, get_selection_offset_frame, graph_bounds_local,
    inspect_multi_push_pull_target, measure_world_spans_in_graph, orient_connected_faces,
    paint_faces_in_graph, pick_face_by_ray,
    preview_divide_edge_points, preview_follow_me_lines, preview_mirror_selection_lines,
    preview_move_selection_lines, preview_multi_push_pull_lines, preview_rotate_selection_lines,
    preview_scale_selection_lines, push_pull_face_ex, resolve_selection_follow_me_path,
    reverse_faces_orientation, selection_bounds_local, selection_centroid_local,
    simplify_freehand_polyline_3d, step_interactive_follow_me_trace, unhide_all_edges,
    apply_multi_push_pull as apply_multi_push_pull_op, MultiPushPullMode, PickedFaceInfo,
    SelectionOffsetFrame,
};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use selection::{
    apply_box_selection_ex, apply_click_selection_ex, apply_eraser_batch, delete_selected_elements,
    explode_selected_curves, export_selection_buffers, extract_selection_for_clipboard,
    group_selected_elements, invert_selection_elements, pick_element_ex, pick_eraser_target,
    pick_move_target, select_all_elements, select_connected_action, weld_selected_edges,
    SelectionSet,
};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};
use topology::TopologicalGraph;

static KERNEL_COUNTER: AtomicU64 = AtomicU64::new(1);

const BLOB_MAGIC: [u8; 4] = *b"SKM8";
const BLOB_VERSION: u32 = 8;

#[derive(Debug, Clone, Serialize, Deserialize)]
struct SerializedPayload {
    magic: [u8; 4],
    version: u32,
    graph: TopologicalGraph,
}

#[derive(Debug, Clone)]
struct ContextEntry {
    graph: TopologicalGraph,
    revision: u64,
    snap_index: Option<SnapSpatialIndex>,
    selection: SelectionSet,
    profile_flips: Option<(u64, BTreeMap<u64, bool>)>,
    // Resumen LOCAL por revisión. El objeto aplica su propia escala al mostrarlo.
    solid_cache: Option<(u64, (bool, f64, usize))>,
}

impl ContextEntry {
    fn new(graph: TopologicalGraph, revision: u64) -> Self {
        Self {
            graph,
            revision,
            snap_index: None,
            selection: SelectionSet::default(),
            profile_flips: None,
            solid_cache: None,
        }
    }

    fn bump_revision(&mut self) {
        self.revision += 1;
        self.snap_index = None;
        self.selection.faces.clear();
        self.selection.sanitize(&self.graph);
    }

    fn ensure_snap_index(&mut self) {
        let needs_rebuild = self
            .snap_index
            .as_ref()
            .map_or(true, |idx| idx.built_revision != self.revision);
        if needs_rebuild {
            self.snap_index = Some(SnapSpatialIndex::build(&self.graph, self.revision));
        }
    }
}

#[pyclass]
pub struct SketchKernel {
    kernel_uid: u64,
    contexts: BTreeMap<u64, ContextEntry>,
    next_ctx_id: u64,
}

#[pymethods]
impl SketchKernel {
    #[new]
    fn new() -> Self {
        let ts = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos() as u64)
            .unwrap_or(1);
        let seq = KERNEL_COUNTER.fetch_add(1, Ordering::Relaxed);
        let mixed = ts ^ (ts >> 32) ^ seq.wrapping_mul(0x9E37_79B9);
        let uid = ((mixed as u32) & 0x3FFF_FFFF).max(1) as u64;
        Self {
            kernel_uid: uid,
            contexts: BTreeMap::new(),
            next_ctx_id: 1,
        }
    }

    fn kernel_uid(&self) -> u64 {
        self.kernel_uid
    }

    fn create_context(&mut self) -> u64 {
        let id = self.next_ctx_id;
        self.next_ctx_id += 1;
        self.contexts
            .insert(id, ContextEntry::new(TopologicalGraph::new(), 1));
        id
    }

    fn text_context(&mut self, text: &str, height: f64, depth: f64, plane: &str, bold: bool) -> PyResult<u64> {
        let graph = lettering::create(text, height, depth, plane, bold).map_err(PyValueError::new_err)?;
        let id = self.next_ctx_id;
        self.next_ctx_id += 1;
        self.contexts.insert(id, ContextEntry::new(graph, 1));
        Ok(id)
    }

    fn import_blender_mesh(
        &mut self,
        vertices: Vec<[f64; 3]>,
        edges: Vec<(u64, u64, bool)>,
        polygons: Vec<(Vec<u64>, u16)>,
    ) -> PyResult<u64> {
        let graph = faces::from_blender(vertices, edges, polygons).map_err(PyValueError::new_err)?;
        let id = self.next_ctx_id;
        self.next_ctx_id += 1;
        self.contexts.insert(id, ContextEntry::new(graph, 1));
        Ok(id)
    }

    fn discard_context(&mut self, ctx_id: u64) {
        self.contexts.remove(&ctx_id);
    }

    fn import_geometry(&mut self, format: &str, data: &str) -> PyResult<u64> {
        let graph = match format {
            "OBJ" => exchange::read_obj(data),
            "DXF" => exchange::read_dxf(data),
            _ => Err("Formato desconocido"),
        }.map_err(PyValueError::new_err)?;
        let id = self.next_ctx_id;
        self.next_ctx_id += 1;
        self.contexts.insert(id, ContextEntry::new(graph, 1));
        Ok(id)
    }

    #[pyo3(signature = (ctx_id, format, matrix, plane=None))]
    fn export_geometry(&self, ctx_id: u64, format: &str, matrix: [f64; 16],
                       plane: Option<([f64; 3], [f64; 3])>) -> PyResult<String> {
        let entry = self.contexts.get(&ctx_id).ok_or_else(|| PyValueError::new_err("Grupo inexistente"))?;
        let m = DMat4::from_cols_array(&matrix);
        if !m.is_finite() || m.determinant().abs() < 1e-15 {
            return Err(PyValueError::new_err("Transformación singular"));
        }
        match format {
            "OBJ" => exchange::write_obj(&entry.graph, m),
            "DXF" => exchange::write_dxf(&entry.graph, m, plane),
            _ => Err("Formato desconocido"),
        }.map_err(PyValueError::new_err)
    }

    fn profile_edges(&mut self, ctx_id: u64, eye: [f64; 3], perspective: bool,
                     planes: Vec<([f64; 3], [f64; 3])>) -> Vec<[f32; 3]> {
        let Some(entry) = self.contexts.get_mut(&ctx_id) else { return vec![] };
        let g = &entry.graph;
        if entry.profile_flips.as_ref().map(|cache| cache.0) != Some(entry.revision) {
            entry.profile_flips = Some((entry.revision, mesher::compute_face_effective_flips(g)));
        }
        let flips = &entry.profile_flips.as_ref().unwrap().1;
        let eye = DVec3::from_array(eye);
        let clips: Vec<_> = planes.into_iter().map(|(p,n)| (DVec3::from_array(p), DVec3::from_array(n))).collect();
        let mut lines = Vec::new();
        for edge in g.edges.values() {
            if edge.flags & (topology::edge_flags::HIDDEN | topology::edge_flags::USER_HIDDEN) != 0 { continue; }
            let a = g.vertices[&edge.v1];
            let b = g.vertices[&edge.v2];
            let view = if perspective { eye - a } else { eye };
            let front = |id: &u64| {
                let dot = g.faces[id].normal.dot(view);
                (if flips[id] { -dot } else { dot }) > 1e-9
            };
            if let [left, right] = edge.adjacent_faces.as_slice() {
                if front(left) == front(right) { continue; }
            }
            if let Some((p, q)) = mesher::clip_segment_by_planes(a, b, &clips) {
                lines.extend([p.as_vec3().to_array(), q.as_vec3().to_array()]);
            }
        }
        lines
    }

    fn has_context(&self, ctx_id: u64) -> bool {
        self.contexts.contains_key(&ctx_id)
    }

    fn context_revision(&self, ctx_id: u64) -> Option<u64> {
        self.contexts.get(&ctx_id).map(|entry| entry.revision)
    }

    fn context_stats(&self, ctx_id: u64) -> PyResult<(usize, usize, usize)> {
        let entry = self
            .contexts
            .get(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        Ok((
            entry.graph.vertices.len(),
            entry.graph.edges.len(),
            entry.graph.faces.len(),
        ))
    }

    /// Return the diagnostic even when no edits are enabled. Never mutate on preview.
    #[pyo3(signature=(ctx_id, model_matrix, tolerance=0.001, selected_only=false, duplicates=false,
        degenerate=false, tiny=false, gaps=false, preview=true, clip_planes=None))]
    fn clean_up(
        &mut self, ctx_id: u64, model_matrix: [f64; 16], tolerance: f64, selected_only: bool,
        duplicates: bool, degenerate: bool, tiny: bool, gaps: bool, preview: bool,
        clip_planes: Option<Vec<([f64; 3], [f64; 3])>>,
    ) -> PyResult<cleanup::Report> {
        let entry = self.contexts.get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("Grupo no disponible"))?;
        let planes = mesher::normalized_planes(clip_planes.as_deref().unwrap_or_default());
        let options = cleanup::Options { selected_only, duplicates, degenerate, tiny, gaps };
        let plan = cleanup::plan(&entry.graph, &entry.selection,
            DMat4::from_cols_array(&model_matrix), tolerance, options, &planes)
            .map_err(PyValueError::new_err)?;
        if !preview && plan.report.0["applied"] > 0 {
            entry.graph = plan.graph;
            entry.bump_revision();
            entry.selection = plan.selection;
        }
        Ok(plan.report)
    }

    /// All distances are in world meters. Preview leaves the revision and selection intact.
    #[pyo3(signature = (ctx_id, model_matrix, tolerance=0.0, fill_holes=false, preview=true, clip_planes=None))]
    fn make_faces(
        &mut self, ctx_id: u64, model_matrix: [f64; 16], tolerance: f64,
        fill_holes: bool, preview: bool, clip_planes: Option<Vec<([f64; 3], [f64; 3])>>,
    ) -> PyResult<make_face::Preview> {
        let entry = self.contexts.get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("Grupo no disponible"))?;
        let planes = mesher::normalized_planes(clip_planes.as_deref().unwrap_or_default());
        let plan = make_face::plan(&entry.graph, &entry.selection,
            DMat4::from_cols_array(&model_matrix), tolerance, fill_holes, &planes)
            .map_err(PyValueError::new_err)?;
        if !preview && !plan.faces.is_empty() {
            entry.graph = plan.graph;
            entry.selection.clear();
            entry.bump_revision();
            entry.selection.faces = plan.faces;
        }
        Ok(plan.preview)
    }

    fn add_segment(&mut self, ctx_id: u64, p1: [f64; 3], p2: [f64; 3]) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let created = entry
            .graph
            .add_sticky_segment(DVec3::from_array(p1), DVec3::from_array(p2));
        entry.bump_revision();
        Ok(created)
    }

    /// Inserta una polilínea abierta o cerrada (Rectángulo, Arco, Offset) en una sola operación
    #[pyo3(signature = (ctx_id, points_local, closed=true))]
    fn add_polyline(
        &mut self,
        ctx_id: u64,
        points_local: Vec<[f64; 3]>,
        closed: bool,
    ) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let pts: Vec<DVec3> = points_local.into_iter().map(DVec3::from_array).collect();
        let created = add_sticky_polyline(&mut entry.graph, &pts, closed, true);
        entry.bump_revision();
        Ok(created)
    }

    /// Selecciona la cara 3D bajo el rayo del cursor (respetando huecos)
    fn pick_face(
        &self,
        ctx_id: u64,
        ray_origin: [f64; 3],
        ray_dir: [f64; 3],
        model_matrix: [f64; 16],
    ) -> Option<PickedFaceInfo> {
        let entry = self.contexts.get(&ctx_id)?;
        pick_face_by_ray(
            &entry.graph,
            DVec3::from_array(ray_origin),
            DVec3::from_array(ray_dir),
            DMat4::from_cols_array(&model_matrix),
        )
    }

    /// Ejecuta Push/Pull sobre `face_id` con desplazamiento `signed_distance` (si `create_new_face=true` conserva la cara origen estilo `Ctrl`)
    #[pyo3(signature = (ctx_id, face_id, signed_distance, create_new_face=false))]
    fn push_pull(
        &mut self,
        ctx_id: u64,
        face_id: u64,
        signed_distance: f64,
        create_new_face: bool,
    ) -> PyResult<()> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        push_pull_face_ex(&mut entry.graph, face_id, signed_distance, create_new_face)
            .map_err(PyValueError::new_err)?;
        entry.bump_revision();
        Ok(())
    }

    /// Inspecciona el objetivo de Multi-Push/Pull (`NORMALS`, `INDIVIDUAL`, `VECTOR`) devolviendo
    /// `(num_caras, origen_local, normal_promedio_local, pares_lineas_resaltado_local)`.
    #[pyo3(signature = (ctx_id, mode, seed_face_id=None, seed_normal_sign=1.0, expand_smooth=true))]
    #[allow(clippy::type_complexity)]
    fn inspect_multi_push_pull(
        &self,
        ctx_id: u64,
        mode: &str,
        seed_face_id: Option<u64>,
        seed_normal_sign: f64,
        expand_smooth: bool,
    ) -> PyResult<Option<(usize, [f64; 3], [f64; 3], Vec<[f32; 3]>)>> {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return Ok(None);
        };
        let m = MultiPushPullMode::from_str_mode(mode).map_err(PyValueError::new_err)?;
        Ok(inspect_multi_push_pull_target(
            &entry.graph,
            &entry.selection,
            m,
            seed_face_id,
            seed_normal_sign,
            expand_smooth,
        ))
    }

    /// Vista previa 3D de Multi-Push/Pull devolviendo `(top_lines, side_lines, base_lines)` en espacio local.
    #[pyo3(signature = (ctx_id, mode, signed_distance, seed_face_id=None, seed_normal_sign=1.0, vector_dir_local=None, offset_even=true, expand_smooth=true))]
    #[allow(clippy::too_many_arguments, clippy::type_complexity)]
    fn preview_multi_push_pull(
        &self,
        ctx_id: u64,
        mode: &str,
        signed_distance: f64,
        seed_face_id: Option<u64>,
        seed_normal_sign: f64,
        vector_dir_local: Option<[f64; 3]>,
        offset_even: bool,
        expand_smooth: bool,
    ) -> PyResult<(Vec<[f32; 3]>, Vec<[f32; 3]>, Vec<[f32; 3]>)> {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return Ok((Vec::new(), Vec::new(), Vec::new()));
        };
        let m = MultiPushPullMode::from_str_mode(mode).map_err(PyValueError::new_err)?;
        Ok(preview_multi_push_pull_lines(
            &entry.graph,
            &entry.selection,
            m,
            seed_face_id,
            seed_normal_sign,
            signed_distance,
            vector_dir_local.map(DVec3::from_array),
            offset_even,
            expand_smooth,
        ))
    }

    /// Aplica Multi-Push/Pull (`NORMALS`, `INDIVIDUAL`, `VECTOR`) en precisión `f64` y devuelve cuántas caras extruyó.
    #[pyo3(signature = (ctx_id, mode, signed_distance, seed_face_id=None, seed_normal_sign=1.0, vector_dir_local=None, offset_even=true, keep_original=false, expand_smooth=true))]
    #[allow(clippy::too_many_arguments)]
    fn apply_multi_push_pull(
        &mut self,
        ctx_id: u64,
        mode: &str,
        signed_distance: f64,
        seed_face_id: Option<u64>,
        seed_normal_sign: f64,
        vector_dir_local: Option<[f64; 3]>,
        offset_even: bool,
        keep_original: bool,
        expand_smooth: bool,
    ) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let m = MultiPushPullMode::from_str_mode(mode).map_err(PyValueError::new_err)?;
        let count = apply_multi_push_pull_op(
            &mut entry.graph,
            &mut entry.selection,
            m,
            seed_face_id,
            seed_normal_sign,
            signed_distance,
            vector_dir_local.map(DVec3::from_array),
            offset_even,
            keep_original,
            expand_smooth,
        )
        .map_err(PyValueError::new_err)?;
        entry.bump_revision();
        Ok(count)
    }

    /// Calcula los vértices locales del contorno Offset principal para vista previa
    fn preview_offset(
        &self,
        ctx_id: u64,
        face_id: u64,
        signed_offset: f64,
    ) -> Option<Vec<[f64; 3]>> {
        let entry = self.contexts.get(&ctx_id)?;
        let pts = compute_face_offset_loop(&entry.graph, face_id, signed_offset)?;
        Some(pts.into_iter().map(|p| p.to_array()).collect())
    }

    /// Calcula todos los contornos locales limpios del Offset (soporta división en islas sin auto-intersecciones)
    fn preview_offset_loops(
        &self,
        ctx_id: u64,
        face_id: u64,
        signed_offset: f64,
    ) -> Vec<Vec<[f64; 3]>> {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return Vec::new();
        };
        compute_face_offset_loops(&entry.graph, face_id, signed_offset)
            .into_iter()
            .map(|lp| lp.into_iter().map(|p| p.to_array()).collect())
            .collect()
    }

    /// Aplica el Offset equidistante limpio sobre `face_id` insertando todos sus contornos resultantes en el grafo pegajoso
    fn apply_offset(&mut self, ctx_id: u64, face_id: u64, signed_offset: f64) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let loops = compute_face_offset_loops(&entry.graph, face_id, signed_offset);
        if loops.is_empty() {
            return Err(PyValueError::new_err("No se pudo calcular el Offset"));
        }
        let mut created = 0;
        for pts in loops {
            created += add_sticky_polyline(&mut entry.graph, &pts, true, true);
        }
        entry.bump_revision();
        Ok(created)
    }

    /// Si el contexto tiene aristas o caras seleccionadas válidas para Offset, devuelve su marco de plano 3D
    fn selection_offset_frame(&self, ctx_id: u64) -> Option<SelectionOffsetFrame> {
        let entry = self.contexts.get(&ctx_id)?;
        get_selection_offset_frame(&entry.graph, &entry.selection)
    }

    /// Vista previa de Offset basado en la selección activa (`(Vec<(pts_local, is_closed)>, abs_dist)`)
    #[pyo3(signature = (ctx_id, cursor_local, override_dist=None))]
    #[allow(clippy::type_complexity)]
    fn preview_selection_offset(
        &self,
        ctx_id: u64,
        cursor_local: [f64; 3],
        override_dist: Option<f64>,
    ) -> Option<(Vec<(Vec<[f64; 3]>, bool)>, f64)> {
        let entry = self.contexts.get(&ctx_id)?;
        let (chains, dist) = compute_selection_offset_polylines(
            &entry.graph,
            &entry.selection,
            DVec3::from_array(cursor_local),
            override_dist,
        )?;
        let out = chains
            .into_iter()
            .map(|(pts, closed)| (pts.into_iter().map(|p| p.to_array()).collect(), closed))
            .collect();
        Some((out, dist))
    }

    /// Ejecuta e inserta el Offset de las aristas/caras seleccionadas en el grafo pegajoso
    #[pyo3(signature = (ctx_id, cursor_local, override_dist=None))]
    fn apply_selection_offset(
        &mut self,
        ctx_id: u64,
        cursor_local: [f64; 3],
        override_dist: Option<f64>,
    ) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let (chains, _) = compute_selection_offset_polylines(
            &entry.graph,
            &entry.selection,
            DVec3::from_array(cursor_local),
            override_dist,
        )
        .ok_or_else(|| PyValueError::new_err("No se pudo calcular el Offset de la selección"))?;

        let mut created = 0;
        for (pts, is_closed) in chains {
            created += add_sticky_polyline(&mut entry.graph, &pts, is_closed, true);
        }
        entry.bump_revision();
        Ok(created)
    }

    /// Calcula puntos 3D de un Arco de 2 puntos + flecha (`(pts, is_semicircle, radius, Option<center>)`)
    #[allow(clippy::type_complexity)]
    fn preview_arc(
        &self,
        p1: [f64; 3],
        p2: [f64; 3],
        cursor_on_plane: [f64; 3],
        plane_normal: [f64; 3],
        segments: usize,
    ) -> Option<(Vec<[f64; 3]>, bool, f64, Option<[f64; 3]>)> {
        let (pts, is_semi, radius, center) = compute_two_point_arc_full(
            DVec3::from_array(p1),
            DVec3::from_array(p2),
            DVec3::from_array(cursor_on_plane),
            DVec3::from_array(plane_normal),
            segments,
        )?;
        Some((
            pts.into_iter().map(|p| p.to_array()).collect(),
            is_semi,
            radius,
            center.map(|c| c.to_array()),
        ))
    }

    #[allow(clippy::type_complexity)]
    fn preview_radius_arc(
        &self, start: [f64; 3], end: [f64; 3], via: [f64; 3], center: [f64; 3],
        radius: f64, segments: usize,
    ) -> PyResult<(Vec<[f64; 3]>, [f64; 3])> {
        let (points, c) = operations::arc_with_radius(
            start.into(), end.into(), via.into(), center.into(), radius, segments,
        ).ok_or_else(|| PyValueError::new_err(
            "Arco inválido. El radio debe ser al menos la mitad de la cuerda",
        ))?;
        Ok((points.into_iter().map(|p| p.to_array()).collect(), c.to_array()))
    }

    /// Calcula los vértices 3D de un Círculo o Polígono regular (`(pts, radius)`)
    fn preview_circle(
        &self,
        center: [f64; 3],
        radius_pt: [f64; 3],
        plane_normal: [f64; 3],
        segments: usize,
    ) -> Option<(Vec<[f64; 3]>, f64)> {
        let (pts, radius) = compute_circle_or_polygon(
            DVec3::from_array(center),
            DVec3::from_array(radius_pt),
            DVec3::from_array(plane_normal),
            segments,
        )?;
        Some((pts.into_iter().map(|p| p.to_array()).collect(), radius))
    }

    /// Inserta un Círculo (`is_smooth=true`), Polígono (`is_smooth=false`) o Arco (`closed=false`) registrando su `center`
    #[pyo3(signature = (ctx_id, points, closed, center=None, is_smooth=true))]
    fn add_curve_polyline(
        &mut self,
        ctx_id: u64,
        points: Vec<[f64; 3]>,
        closed: bool,
        center: Option<[f64; 3]>,
        is_smooth: bool,
    ) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let dpts: Vec<DVec3> = points.into_iter().map(DVec3::from_array).collect();
        let created = add_sticky_curve_polyline(
            &mut entry.graph,
            &dpts,
            closed,
            center.map(DVec3::from_array),
            is_smooth,
        );
        entry.bump_revision();
        Ok(created)
    }

    // =========================================================================
    // GUÍAS CONSTRUCTIVAS (Cinta Métrica `T`: Líneas Guía infinitas y Puntos Guía)
    // =========================================================================
    fn add_guide_line(&mut self, ctx_id: u64, origin: [f64; 3], dir: [f64; 3]) -> PyResult<bool> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let ok = entry
            .graph
            .add_guide_line(DVec3::from_array(origin), DVec3::from_array(dir));
        if ok {
            entry.bump_revision();
        }
        Ok(ok)
    }

    #[pyo3(signature = (ctx_id, pos, anchor=None))]
    fn add_guide_point(
        &mut self,
        ctx_id: u64,
        pos: [f64; 3],
        anchor: Option<[f64; 3]>,
    ) -> PyResult<bool> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let ok = entry
            .graph
            .add_guide_point(DVec3::from_array(pos), anchor.map(DVec3::from_array));
        if ok {
            entry.bump_revision();
        }
        Ok(ok)
    }

    fn clear_guides(&mut self, ctx_id: u64) {
        if let Some(entry) = self.contexts.get_mut(&ctx_id) {
            if !entry.graph.guide_lines.is_empty() || !entry.graph.guide_points.is_empty() {
                entry.graph.clear_guides();
                entry.bump_revision();
            }
        }
    }

    fn clear_all_guides(&mut self) -> usize {
        let mut total = 0usize;
        for entry in self.contexts.values_mut() {
            let n = entry.graph.guide_lines.len() + entry.graph.guide_points.len();
            if n > 0 {
                entry.graph.clear_guides();
                entry.bump_revision();
                total += n;
            }
        }
        total
    }

    fn guide_counts(&self, ctx_id: u64) -> (usize, usize) {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return (0, 0);
        };
        (
            entry.graph.guide_lines.len(),
            entry.graph.guide_points.len(),
        )
    }

    fn total_guide_count(&self) -> usize {
        self.contexts
            .values()
            .map(|e| e.graph.guide_lines.len() + e.graph.guide_points.len())
            .sum()
    }

    #[allow(clippy::type_complexity)]
    /// Exporta `(Vec<(origin, dir)>, Vec<(pos, Option<anchor>)>)` en espacio local para dibujo GPU
    fn export_guides(
        &self,
        ctx_id: u64,
    ) -> (
        Vec<([f64; 3], [f64; 3])>,
        Vec<([f64; 3], Option<[f64; 3]>)>,
    ) {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return (Vec::new(), Vec::new());
        };
        let lines = entry
            .graph
            .guide_lines
            .iter()
            .map(|gl| (gl.origin.to_array(), gl.dir.to_array()))
            .collect();
        let pts = entry
            .graph
            .guide_points
            .iter()
            .map(|gp| (gp.pos.to_array(), gp.anchor.map(|a| a.to_array())))
            .collect();
        (lines, pts)
    }

    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (
        ctx_id,
        ray_origin,
        ray_dir,
        view_proj,
        model_matrix,
        viewport,
        mouse_px,
        start_world=None,
        locked_axis=0,
        snap_mask=127,
        snap_radius_px=14.0,
        hover_refs=None,
        custom_axis_dir=None
    ))]
    fn solve_snap(
        &mut self,
        ctx_id: u64,
        ray_origin: [f64; 3],
        ray_dir: [f64; 3],
        view_proj: [f64; 16],
        model_matrix: [f64; 16],
        viewport: [f64; 2],
        mouse_px: [f64; 2],
        start_world: Option<[f64; 3]>,
        locked_axis: i32,
        snap_mask: u32,
        snap_radius_px: f64,
        hover_refs: Option<Vec<[f64; 3]>>,
        custom_axis_dir: Option<[f64; 3]>,
    ) -> SnapResult {
        let params = SnapQueryParams {
            ray_origin: DVec3::from_array(ray_origin),
            ray_dir: DVec3::from_array(ray_dir),
            view_proj: DMat4::from_cols_array(&view_proj),
            model_matrix: DMat4::from_cols_array(&model_matrix),
            viewport: DVec2::from_array(viewport),
            mouse_px: DVec2::from_array(mouse_px),
            start_world: start_world.map(DVec3::from_array),
            locked_axis,
            custom_axis_dir: custom_axis_dir.map(DVec3::from_array),
            snap_mask,
            snap_radius_px,
            hover_refs: hover_refs
                .unwrap_or_default()
                .into_iter()
                .map(DVec3::from_array)
                .collect(),
        };

        if ctx_id > 0 {
            if let Some(entry) = self.contexts.get_mut(&ctx_id) {
                entry.ensure_snap_index();
                let idx = entry.snap_index.as_ref().unwrap();
                return solve_snap_query(Some((&entry.graph, idx)), &params);
            }
        }
        solve_snap_query(None, &params)
    }

    /// Resuelve imanes consultando TODOS los objetos Sketch visibles de la escena
    #[allow(clippy::too_many_arguments, clippy::type_complexity)]
    #[pyo3(signature = (
        scene_instances,
        active_origin_matrix,
        ray_origin,
        ray_dir,
        view_proj,
        viewport,
        mouse_px,
        start_world=None,
        locked_axis=0,
        snap_mask=127,
        snap_radius_px=14.0,
        hover_refs=None,
        custom_axis_dir=None,
        drawing_plane=false,
        rectangle=false,
        rectangle_plane=None
    ))]
    fn solve_snap_scene(
        &mut self,
        scene_instances: Vec<(u64, [f64; 16], bool)>,
        active_origin_matrix: [f64; 16],
        ray_origin: [f64; 3],
        ray_dir: [f64; 3],
        view_proj: [f64; 16],
        viewport: [f64; 2],
        mouse_px: [f64; 2],
        start_world: Option<[f64; 3]>,
        locked_axis: i32,
        snap_mask: u32,
        snap_radius_px: f64,
        hover_refs: Option<Vec<[f64; 3]>>,
        custom_axis_dir: Option<[f64; 3]>,
        drawing_plane: bool,
        rectangle: bool,
        rectangle_plane: Option<[[f64; 3]; 2]>,
    ) -> SnapResult {
        for &(cid, _, _) in &scene_instances {
            if let Some(entry) = self.contexts.get_mut(&cid) {
                entry.ensure_snap_index();
            }
        }

        let params = SnapQueryParams {
            ray_origin: DVec3::from_array(ray_origin),
            ray_dir: DVec3::from_array(ray_dir),
            view_proj: DMat4::from_cols_array(&view_proj),
            model_matrix: DMat4::from_cols_array(&active_origin_matrix),
            viewport: DVec2::from_array(viewport),
            mouse_px: DVec2::from_array(mouse_px),
            start_world: start_world.map(DVec3::from_array),
            locked_axis,
            custom_axis_dir: custom_axis_dir.map(DVec3::from_array),
            snap_mask,
            snap_radius_px,
            hover_refs: hover_refs
                .unwrap_or_default()
                .into_iter()
                .map(DVec3::from_array)
                .collect(),
        };

        let mut targets: Vec<SceneSnapTarget<'_>> = Vec::with_capacity(scene_instances.len());
        for &(cid, mat_arr, is_editable) in &scene_instances {
            if let Some(entry) = self.contexts.get(&cid) {
                if let Some(idx) = entry.snap_index.as_ref() {
                    targets.push(SceneSnapTarget {
                        graph: &entry.graph,
                        index: idx,
                        model_matrix: DMat4::from_cols_array(&mat_arr),
                        is_active_editable: is_editable,
                    });
                }
            }
        }

        if rectangle {
            inference::solve_rectangle(&targets, params, rectangle_plane)
        } else if drawing_plane {
            inference::solve_on_plane(&targets, params)
        } else {
            solve_snap_multi(&targets, &params)
        }
    }

    /// Fusiona/explota un contexto hijo `src_ctx_id` dentro de `dst_ctx_id` aplicando `rel_matrix_cols16`
    fn merge_context_into(
        &mut self,
        src_ctx_id: u64,
        dst_ctx_id: u64,
        rel_matrix_cols16: [f64; 16],
    ) -> PyResult<()> {
        if src_ctx_id == dst_ctx_id {
            return Ok(());
        }
        let src_graph = self
            .contexts
            .get(&src_ctx_id)
            .ok_or_else(|| PyValueError::new_err("Contexto origen no encontrado"))?
            .graph
            .clone();
        let dst_entry = self
            .contexts
            .get_mut(&dst_ctx_id)
            .ok_or_else(|| PyValueError::new_err("Contexto destino no encontrado"))?;

        let rel_mat = DMat4::from_cols_array(&rel_matrix_cols16);
        for edge in src_graph.edges.values() {
            let p1 = rel_mat.transform_point3(src_graph.vertices[&edge.v1]);
            let p2 = rel_mat.transform_point3(src_graph.vertices[&edge.v2]);
            dst_entry
                .graph
                .add_sticky_segment_full(p1, p2, edge.user_drawn, false, false);
        }
        for cyc in &src_graph.void_cycles {
            let pts: Vec<DVec3> = cyc
                .iter()
                .filter_map(|v| src_graph.vertices.get(v).map(|&p| rel_mat.transform_point3(p)))
                .collect();
            if let Some(chain) = dst_entry.graph.find_vertices_along_loop(&pts) {
                dst_entry
                    .graph
                    .void_cycles
                    .insert(topology::canonical_cycle_signature(&chain));
            }
        }
        faces::rebuild_faces(&mut dst_entry.graph);
        dst_entry.bump_revision();
        Ok(())
    }

    #[allow(clippy::type_complexity)]
    /// Calcula el bounding box local `([min_x, min_y, min_z], [max_x, max_y, max_z])` de un contexto
    fn context_bounds(&self, ctx_id: u64) -> Option<([f64; 3], [f64; 3])> {
        let entry = self.contexts.get(&ctx_id)?;
        if entry.graph.vertices.is_empty() {
            return None;
        }
        let mut min_p = DVec3::splat(f64::INFINITY);
        let mut max_p = DVec3::splat(f64::NEG_INFINITY);
        for &p in entry.graph.vertices.values() {
            min_p = min_p.min(p);
            max_p = max_p.max(p);
        }
        Some((min_p.to_array(), max_p.to_array()))
    }

    /// Clona un contexto completo hacia un nuevo `ContextId` independiente (para Shift+D o Make Unique)
    fn clone_context(&mut self, src_ctx_id: u64) -> PyResult<u64> {
        let graph = self
            .contexts
            .get(&src_ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId origen no encontrado"))?
            .graph
            .clone();
        let new_id = self.next_ctx_id;
        self.next_ctx_id += 1;
        self.contexts.insert(new_id, ContextEntry::new(graph, 1));
        Ok(new_id)
    }

    /// Extrae el volumen 3D conectado a `seed_face_id` hacia un nuevo `ContextId` aislado
    /// Devuelve `(new_ctx_id, [pivot_x, pivot_y, pivot_z])`
    fn extract_volume_group(
        &mut self,
        src_ctx_id: u64,
        seed_face_id: u64,
    ) -> PyResult<(u64, [f64; 3])> {
        let entry = self
            .contexts
            .get_mut(&src_ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId origen no encontrado"))?;
        let (new_graph, pivot) = extract_connected_volume_by_face(&mut entry.graph, seed_face_id)
            .map_err(PyValueError::new_err)?;
        entry.bump_revision();

        let new_id = self.next_ctx_id;
        self.next_ctx_id += 1;
        self.contexts
            .insert(new_id, ContextEntry::new(new_graph, 1));
        Ok((new_id, pivot.to_array()))
    }

    /// Extrae vértices seleccionados (por índice denso en `mesh.vertices`) hacia un nuevo `ContextId`
    fn extract_selected_group(
        &mut self,
        src_ctx_id: u64,
        dense_vertex_indices: Vec<usize>,
    ) -> PyResult<(u64, [f64; 3])> {
        let entry = self
            .contexts
            .get_mut(&src_ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId origen no encontrado"))?;
        let ordered_vids: Vec<u64> = entry.graph.vertices.keys().copied().collect();
        let mut subset = std::collections::BTreeSet::new();
        for idx in dense_vertex_indices {
            if let Some(&vid) = ordered_vids.get(idx) {
                subset.insert(vid);
            }
        }
        let (new_graph, pivot) = extract_vertex_subset_to_new_graph(&mut entry.graph, &subset)
            .map_err(PyValueError::new_err)?;
        entry.bump_revision();

        let new_id = self.next_ctx_id;
        self.next_ctx_id += 1;
        self.contexts
            .insert(new_id, ContextEntry::new(new_graph, 1));
        Ok((new_id, pivot.to_array()))
    }

    /// Exporta pares de vértices 3D `[[x1,y1,z1], [x2,y2,z2], ...]` de las aristas visibles CAD (`HARD` / `PROFILE`),
    /// excluyendo diagonales autocalculadas (`HIDDEN`), aristas suavizadas (`SOFT`) y ocultas por el usuario (`USER_HIDDEN`).
    fn export_cad_wires(&self, ctx_id: u64) -> PyResult<Vec<[f32; 3]>> {
        let entry = self
            .contexts
            .get(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let mut wires = Vec::with_capacity(entry.graph.edges.len() * 2);
        for edge in entry.graph.edges.values() {
            if (edge.flags
                & (topology::edge_flags::HIDDEN
                    | topology::edge_flags::SOFT
                    | topology::edge_flags::USER_HIDDEN))
                != 0
            {
                continue;
            }
            let p1 = entry.graph.vertices[&edge.v1];
            let p2 = entry.graph.vertices[&edge.v2];
            wires.push([p1.x as f32, p1.y as f32, p1.z as f32]);
            wires.push([p2.x as f32, p2.y as f32, p2.z as f32]);
        }
        Ok(wires)
    }

    /// Exporta pares de puntos 3D de aristas reales ocultas o suavizadas (`SOFT | USER_HIDDEN`, sin diagonales `HIDDEN`)
    /// para visualizarlas como líneas punteadas en Rayos-X (`Alt+Z`) o al usar `Ctrl+Shift` en el Borrador.
    #[pyo3(signature = (ctx_id, clip_planes=None))]
    fn export_hidden_soft_wires(&self, ctx_id: u64, clip_planes: Option<Vec<([f64; 3], [f64; 3])>>) -> PyResult<Vec<[f32; 3]>> {
        let planes = mesher::normalized_planes(clip_planes.as_deref().unwrap_or_default());
        let entry = self
            .contexts
            .get(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let mut wires = Vec::new();
        for edge in entry.graph.edges.values() {
            if (edge.flags & topology::edge_flags::HIDDEN) != 0 {
                continue;
            }
            if (edge.flags & (topology::edge_flags::SOFT | topology::edge_flags::USER_HIDDEN)) == 0
            {
                continue;
            }
            let p1 = entry.graph.vertices[&edge.v1];
            let p2 = entry.graph.vertices[&edge.v2];
            if let Some((a, b)) = mesher::clip_segment_by_planes(p1, p2, &planes) {
                wires.extend([a.as_vec3().to_array(), b.as_vec3().to_array()]);
            }
        }
        Ok(wires)
    }

    fn get_edges_line_pairs(&self, ctx_id: u64, edge_ids: Vec<u64>) -> Vec<[f32; 3]> {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return Vec::new();
        };
        let mut out = Vec::with_capacity(edge_ids.len() * 2);
        for eid in edge_ids {
            if let Some(e) = entry.graph.edges.get(&eid) {
                let p1 = entry.graph.vertices[&e.v1];
                let p2 = entry.graph.vertices[&e.v2];
                out.push([p1.x as f32, p1.y as f32, p1.z as f32]);
                out.push([p2.x as f32, p2.y as f32, p2.z as f32]);
            }
        }
        out
    }

    fn get_edge_endpoints(&self, ctx_id: u64, edge_id: u64) -> Option<([f64; 3], [f64; 3])> {
        let entry = self.contexts.get(&ctx_id)?;
        let e = entry.graph.edges.get(&edge_id)?;
        Some((
            entry.graph.vertices[&e.v1].to_array(),
            entry.graph.vertices[&e.v2].to_array(),
        ))
    }

    // =========================================================================
    // API DE SELECCIÓN SKETCH (Clic, Shift+Clic, Doble/Triple Clic, Caja, Supr, Ctrl+G)
    // =========================================================================
    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (ctx_id, ray_origin, ray_dir, view_proj, model_matrix, viewport, mouse_px, edge_tol_px, include_soft_hidden=false))]
    fn pick_element_at(
        &self,
        ctx_id: u64,
        ray_origin: [f64; 3],
        ray_dir: [f64; 3],
        view_proj: [f64; 16],
        model_matrix: [f64; 16],
        viewport: [f64; 2],
        mouse_px: [f64; 2],
        edge_tol_px: f64,
        include_soft_hidden: bool,
    ) -> (String, u64) {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return ("NONE".to_string(), 0);
        };
        let (k, id) = pick_element_ex(
            &entry.graph,
            DVec3::from_array(ray_origin),
            DVec3::from_array(ray_dir),
            DMat4::from_cols_array(&view_proj),
            DMat4::from_cols_array(&model_matrix),
            DVec2::from_array(viewport),
            DVec2::from_array(mouse_px),
            edge_tol_px,
            include_soft_hidden,
        );
        (k.to_string(), id)
    }

    #[allow(clippy::too_many_arguments)]
    fn pick_move_target_at(
        &self,
        ctx_id: u64,
        ray_origin: [f64; 3],
        ray_dir: [f64; 3],
        view_proj: [f64; 16],
        model_matrix: [f64; 16],
        viewport: [f64; 2],
        mouse_px: [f64; 2],
        vertex_tol_px: f64,
        edge_tol_px: f64,
    ) -> (String, u64, [f64; 3]) {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return ("NONE".to_string(), 0, [0.0; 3]);
        };
        let (k, id, pt_loc) = pick_move_target(
            &entry.graph,
            DVec3::from_array(ray_origin),
            DVec3::from_array(ray_dir),
            DMat4::from_cols_array(&view_proj),
            DMat4::from_cols_array(&model_matrix),
            DVec2::from_array(viewport),
            DVec2::from_array(mouse_px),
            vertex_tol_px,
            edge_tol_px,
        );
        (k.to_string(), id, pt_loc)
    }

    #[pyo3(signature = (ctx_id, kind, element_id, click_count, extend=false, mode=None, hidden_geometry=false))]
    fn select_at_click(
        &mut self,
        ctx_id: u64,
        kind: &str,
        element_id: u64,
        click_count: u32,
        extend: bool,
        mode: Option<&str>,
        hidden_geometry: bool,
    ) -> (usize, usize) {
        let Some(entry) = self.contexts.get_mut(&ctx_id) else {
            return (0, 0);
        };
        let eff_mode = mode.unwrap_or(if extend { "TOGGLE" } else { "REPLACE" });
        apply_click_selection_ex(
            &entry.graph,
            &mut entry.selection,
            kind,
            element_id,
            click_count,
            eff_mode,
            hidden_geometry,
        );
        (entry.selection.faces.len(), entry.selection.edges.len())
    }

    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (ctx_id, view_proj, model_matrix, viewport, min_px, max_px, crossing, extend=false, mode=None, hidden_geometry=false))]
    fn select_in_box(
        &mut self,
        ctx_id: u64,
        view_proj: [f64; 16],
        model_matrix: [f64; 16],
        viewport: [f64; 2],
        min_px: [f64; 2],
        max_px: [f64; 2],
        crossing: bool,
        extend: bool,
        mode: Option<&str>,
        hidden_geometry: bool,
    ) -> (usize, usize) {
        let Some(entry) = self.contexts.get_mut(&ctx_id) else {
            return (0, 0);
        };
        let eff_mode = mode.unwrap_or(if extend { "ADD" } else { "REPLACE" });
        apply_box_selection_ex(
            &entry.graph,
            &mut entry.selection,
            DMat4::from_cols_array(&view_proj),
            DMat4::from_cols_array(&model_matrix),
            DVec2::from_array(viewport),
            DVec2::from_array(min_px),
            DVec2::from_array(max_px),
            crossing,
            eff_mode,
            hidden_geometry,
        );
        (entry.selection.faces.len(), entry.selection.edges.len())
    }

    #[pyo3(signature = (ctx_id, hidden_geometry=false))]
    fn select_all(&mut self, ctx_id: u64, hidden_geometry: bool) -> (usize, usize) {
        let Some(entry) = self.contexts.get_mut(&ctx_id) else {
            return (0, 0);
        };
        select_all_elements(&entry.graph, &mut entry.selection, hidden_geometry);
        (entry.selection.faces.len(), entry.selection.edges.len())
    }

    #[pyo3(signature = (ctx_id, hidden_geometry=false))]
    fn invert_selection(&mut self, ctx_id: u64, hidden_geometry: bool) -> (usize, usize) {
        let Some(entry) = self.contexts.get_mut(&ctx_id) else {
            return (0, 0);
        };
        invert_selection_elements(&entry.graph, &mut entry.selection, hidden_geometry);
        (entry.selection.faces.len(), entry.selection.edges.len())
    }

    fn select_connected(&mut self, ctx_id: u64, action: &str) -> (usize, usize) {
        let Some(entry) = self.contexts.get_mut(&ctx_id) else {
            return (0, 0);
        };
        select_connected_action(&entry.graph, &mut entry.selection, action);
        (entry.selection.faces.len(), entry.selection.edges.len())
    }

    fn weld_edges(&mut self, ctx_id: u64) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let count = weld_selected_edges(&mut entry.graph, &entry.selection);
        if count > 0 {
            entry.revision += 1;
        }
        Ok(count)
    }

    fn explode_curves(&mut self, ctx_id: u64) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let count = explode_selected_curves(&mut entry.graph, &entry.selection);
        if count > 0 {
            entry.revision += 1;
        }
        Ok(count)
    }

    fn extract_selection_clipboard(&mut self, ctx_id: u64, remove_source: bool) -> PyResult<Vec<u8>> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let clip_graph = extract_selection_for_clipboard(
            &mut entry.graph,
            &mut entry.selection,
            remove_source,
        )
        .map_err(PyValueError::new_err)?;
        if remove_source {
            entry.bump_revision();
        }
        let payload = SerializedPayload {
            magic: BLOB_MAGIC,
            version: BLOB_VERSION,
            graph: clip_graph,
        };
        bincode::serialize(&payload)
            .map_err(|e| PyValueError::new_err(format!("Error serializando portapapeles: {e}")))
    }

    fn clear_selection(&mut self, ctx_id: u64) {
        if let Some(entry) = self.contexts.get_mut(&ctx_id) {
            entry.selection.clear();
        }
    }

    fn clear_all_selections(&mut self) {
        for entry in self.contexts.values_mut() {
            entry.selection.clear();
        }
    }

    fn selection_counts(&self, ctx_id: u64) -> (usize, usize) {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return (0, 0);
        };
        (entry.selection.faces.len(), entry.selection.edges.len())
    }

    fn selection_centroid(&self, ctx_id: u64) -> Option<[f64; 3]> {
        let entry = self.contexts.get(&ctx_id)?;
        selection_centroid_local(&entry.graph, &entry.selection).map(|v| v.to_array())
    }

    #[allow(clippy::type_complexity)]
    fn selection_bounds(&self, ctx_id: u64) -> Option<([f64; 3], [f64; 3])> {
        let entry = self.contexts.get(&ctx_id)?;
        selection_bounds_local(&entry.graph, &entry.selection)
            .map(|(mn, mx)| (mn.to_array(), mx.to_array()))
    }

    // =========================================================================
    // FASE A (v1.1.0): BORRADOR (E), DIVIDIR ARISTA, CARAS Y ARCOS 3P/CENTRO/FREEHAND
    // =========================================================================
    #[allow(clippy::too_many_arguments)]
    fn pick_eraser_target_at(
        &self,
        ctx_id: u64,
        ray_origin: [f64; 3],
        ray_dir: [f64; 3],
        view_proj: [f64; 16],
        model_matrix: [f64; 16],
        viewport: [f64; 2],
        mouse_px: [f64; 2],
        tol_px: f64,
        include_hidden_soft: bool,
        ignore_occlusion: bool,
        check_guides: bool,
    ) -> (String, u64) {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return ("NONE".to_string(), 0);
        };
        let (k, id) = pick_eraser_target(
            &entry.graph,
            DVec3::from_array(ray_origin),
            DVec3::from_array(ray_dir),
            DMat4::from_cols_array(&view_proj),
            DMat4::from_cols_array(&model_matrix),
            DVec2::from_array(viewport),
            DVec2::from_array(mouse_px),
            tol_px,
            include_hidden_soft,
            ignore_occlusion,
            check_guides,
        );
        (k.to_string(), id)
    }

    fn apply_eraser_action(
        &mut self,
        ctx_id: u64,
        mode: &str,
        edge_ids: Vec<u64>,
        guide_line_indices: Vec<usize>,
        guide_point_indices: Vec<usize>,
    ) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let modified = apply_eraser_batch(
            &mut entry.graph,
            &mut entry.selection,
            mode,
            &edge_ids,
            &guide_line_indices,
            &guide_point_indices,
        );
        if modified > 0 {
            entry.revision += 1;
            entry.snap_index = None;
            entry.selection.sanitize(&entry.graph);
        }
        Ok(modified)
    }

    fn preview_divide_edge(
        &self,
        ctx_id: u64,
        edge_id: u64,
        segments: usize,
    ) -> Vec<[f64; 3]> {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return Vec::new();
        };
        preview_divide_edge_points(&entry.graph, edge_id, segments)
    }

    fn divide_edge(
        &mut self,
        ctx_id: u64,
        edge_id: u64,
        segments: usize,
    ) -> PyResult<Vec<[f64; 3]>> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let pts = divide_edge_equal_segments(&mut entry.graph, &mut entry.selection, edge_id, segments)
            .map_err(PyValueError::new_err)?;
        entry.revision += 1;
        entry.snap_index = None;
        entry.selection.sanitize(&entry.graph);
        Ok(pts)
    }

    fn reverse_faces(&mut self, ctx_id: u64, face_ids: Vec<u64>) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let count = reverse_faces_orientation(&mut entry.graph, &face_ids);
        if count > 0 {
            entry.revision += 1;
        }
        Ok(count)
    }

    fn recalculate_normals(&mut self, ctx_id: u64) -> PyResult<(usize, usize, usize, usize)> {
        let e = self.contexts.get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("Contexto inexistente"))?;
        let result = operations::recalculate_normals(&mut e.graph, &e.selection);
        // Only winding changed. The topology and the current selection stay valid.
        if result.0 > 0 {
            e.revision += 1;
            e.snap_index = None;
        }
        Ok(result)
    }

    fn orient_faces(&mut self, ctx_id: u64, seed_face_id: u64) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let count = orient_connected_faces(&mut entry.graph, seed_face_id);
        if count > 0 {
            entry.revision += 1;
        }
        Ok(count)
    }

    fn unhide_edges(&mut self, ctx_id: u64) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let count = unhide_all_edges(&mut entry.graph);
        if count > 0 {
            entry.revision += 1;
        }
        Ok(count)
    }

    #[allow(clippy::type_complexity)]
    fn preview_three_point_arc(
        &self,
        p_start: [f64; 3],
        p_mid: [f64; 3],
        p_end: [f64; 3],
        segments: usize,
    ) -> Option<(Vec<[f64; 3]>, [f64; 3], f64)> {
        compute_three_point_arc_full(
            DVec3::from_array(p_start),
            DVec3::from_array(p_mid),
            DVec3::from_array(p_end),
            segments,
        )
        .map(|(pts, center, rad)| {
            (
                pts.into_iter().map(|v| v.to_array()).collect(),
                center.to_array(),
                rad,
            )
        })
    }

    fn add_three_point_arc(
        &mut self,
        ctx_id: u64,
        p_start: [f64; 3],
        p_mid: [f64; 3],
        p_end: [f64; 3],
        segments: usize,
    ) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let (pts, center, _) = compute_three_point_arc_full(
            DVec3::from_array(p_start),
            DVec3::from_array(p_mid),
            DVec3::from_array(p_end),
            segments,
        )
        .ok_or_else(|| PyValueError::new_err("Los 3 puntos del arco son colineales"))?;
        let created = add_sticky_curve_polyline(&mut entry.graph, &pts, false, Some(center), true);
        entry.bump_revision();
        Ok(created)
    }

    #[allow(clippy::type_complexity)]
    fn preview_center_arc(
        &self,
        center: [f64; 3],
        start_pt: [f64; 3],
        plane_normal: [f64; 3],
        sweep_angle_rad: f64,
        segments: usize,
        pie_close: bool,
    ) -> Option<(Vec<[f64; 3]>, [f64; 3], f64)> {
        compute_center_arc_full(
            DVec3::from_array(center),
            DVec3::from_array(start_pt),
            DVec3::from_array(plane_normal),
            sweep_angle_rad,
            segments,
            pie_close,
        )
        .map(|(pts, c, r)| (pts.into_iter().map(|v| v.to_array()).collect(), c.to_array(), r))
    }

    fn add_center_arc(
        &mut self,
        ctx_id: u64,
        center: [f64; 3],
        start_pt: [f64; 3],
        plane_normal: [f64; 3],
        sweep_angle_rad: f64,
        segments: usize,
        pie_close: bool,
    ) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let (pts, c, _) = compute_center_arc_full(
            DVec3::from_array(center),
            DVec3::from_array(start_pt),
            DVec3::from_array(plane_normal),
            sweep_angle_rad,
            segments,
            pie_close,
        )
        .ok_or_else(|| PyValueError::new_err("Arco por centro inválido"))?;
        let n_pts = pts.len();
        let created = if pie_close && n_pts >= 4 {
            // Segmentos del arco suaves + 2 radios rectos duros hacia el centro
            let arc_pts = &pts[..n_pts - 1];
            let mut c_count = add_sticky_curve_polyline(&mut entry.graph, arc_pts, false, Some(c), true);
            c_count += entry.graph.add_sticky_segment(*arc_pts.last().unwrap(), c);
            c_count += entry.graph.add_sticky_segment(c, arc_pts[0]);
            c_count
        } else {
            add_sticky_curve_polyline(&mut entry.graph, &pts, false, Some(c), true)
        };
        entry.bump_revision();
        Ok(created)
    }

    fn simplify_freehand(
        &self,
        points_local: Vec<[f64; 3]>,
        tolerance: f64,
    ) -> Vec<[f64; 3]> {
        let pts: Vec<DVec3> = points_local.into_iter().map(DVec3::from_array).collect();
        simplify_freehand_polyline_3d(&pts, tolerance)
            .into_iter()
            .map(|v| v.to_array())
            .collect()
    }

    fn get_selection_snapshot(&self, ctx_id: u64) -> (Vec<u64>, Vec<u64>) {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return (Vec::new(), Vec::new());
        };
        (
            entry.selection.faces.iter().copied().collect(),
            entry.selection.edges.iter().copied().collect(),
        )
    }

    #[pyo3(signature = (ctx_id, clip_planes=None))]
    fn export_control_vertices(
        &self, ctx_id: u64, clip_planes: Option<Vec<([f64; 3], [f64; 3])>>,
    ) -> (Vec<[f32; 3]>, Vec<[f32; 3]>) {
        let mut groups = (Vec::new(), Vec::new());
        if let Some(entry) = self.contexts.get(&ctx_id) {
            let planes = mesher::normalized_planes(clip_planes.as_deref().unwrap_or_default());
            for (id, p) in selection::control_vertices(&entry.graph, &planes) {
                let dest = if entry.selection.vertices.contains(&id) { &mut groups.1 } else { &mut groups.0 };
                dest.push(p.as_vec3().to_array());
            }
        }
        groups
    }

    #[pyo3(signature = (ctx_id, view_proj, model_matrix, viewport, min_px, max_px, radius, mode, clip_planes, visible=None))]
    fn select_control_vertices(
        &mut self, ctx_id: u64, view_proj: [f64; 16], model_matrix: [f64; 16],
        viewport: [f64; 2], min_px: [f64; 2], max_px: [f64; 2], radius: f64,
        mode: &str, clip_planes: Vec<([f64; 3], [f64; 3])>,
        visible: Option<&Bound<'_, PyAny>>,
    ) -> PyResult<usize> {
        let Some(entry) = self.contexts.get_mut(&ctx_id) else { return Ok(0); };
        selection::select_controls(
            &entry.graph, &mut entry.selection,
            DMat4::from_cols_array(&view_proj) * DMat4::from_cols_array(&model_matrix),
            DVec2::from_array(viewport), DVec2::from_array(min_px), DVec2::from_array(max_px),
            radius, mode, &mesher::normalized_planes(&clip_planes),
            |p| match visible {
                Some(test) => test.call1((p.to_array(),))?.extract::<bool>(),
                None => Ok(true),
            },
        )
    }

    #[pyo3(signature = (ctx_id, model_matrix, action, clip_planes=None, hidden=false))]
    fn expand_controls(
        &mut self, ctx_id: u64, model_matrix: [f64; 16], action: &str,
        clip_planes: Option<Vec<([f64; 3], [f64; 3])>>, hidden: bool,
    ) -> PyResult<usize> {
        let entry = self.contexts.get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("Grupo no disponible"))?;
        let planes = mesher::normalized_planes(clip_planes.as_deref().unwrap_or_default());
        let ids = vertex_selection::query(
            &entry.graph, &entry.selection.vertices, DMat4::from_cols_array(&model_matrix),
            action, &planes, hidden,
        ).map_err(PyValueError::new_err)?;
        entry.selection.clear();
        entry.selection.vertices = ids;
        Ok(entry.selection.vertices.len())
    }

    /// Snapshot the editable control points or CAD edge spans and face centers
    /// once per gesture. Blender tests the actual viewport visibility on demand.
    #[allow(clippy::type_complexity)]
    fn stroke_targets(
        &self, ctx_id: u64, controls: bool, hidden: bool,
        clip_planes: Vec<([f64; 3], [f64; 3])>,
    ) -> Vec<(u8, u64, [f64; 3], [f64; 3])> {
        let Some(entry) = self.contexts.get(&ctx_id) else { return Vec::new(); };
        let graph = &entry.graph;
        let planes = mesher::normalized_planes(&clip_planes);
        if controls {
            return selection::control_vertices(graph, &planes)
                .map(|(id, p)| (2, id, p.to_array(), p.to_array())).collect();
        }
        use topology::edge_flags;
        let skip = if hidden { edge_flags::HIDDEN } else {
            edge_flags::HIDDEN | edge_flags::USER_HIDDEN | edge_flags::SOFT
        };
        let mut targets = Vec::with_capacity(graph.edges.len() + graph.faces.len());
        for (&id, edge) in &graph.edges {
            if edge.flags & skip != 0 { continue; }
            if let Some((a, b)) = mesher::clip_segment_by_planes(
                graph.vertices[&edge.v1], graph.vertices[&edge.v2], &planes,
            ) {
                targets.push((1, id, a.to_array(), b.to_array()));
            }
        }
        for (&id, face) in &graph.faces {
            if face.outer_loop.len() < 3 { continue; }
            let center = face.outer_loop.iter().map(|v| graph.vertices[v]).sum::<DVec3>()
                / face.outer_loop.len() as f64;
            if planes.iter().all(|&(o, n)| (center - o).dot(n) >= -1e-7) {
                targets.push((0, id, center.to_array(), center.to_array()));
            }
        }
        targets
    }

    fn get_selected_vertices(&self, ctx_id: u64) -> Vec<u64> {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return Vec::new();
        };
        entry.selection.vertices.iter().copied().collect()
    }

    #[pyo3(signature = (ctx_id, faces, edges, vertices=Vec::new()))]
    fn restore_selection_snapshot(
        &mut self,
        ctx_id: u64,
        faces: Vec<u64>,
        edges: Vec<u64>,
        vertices: Vec<u64>,
    ) {
        if let Some(entry) = self.contexts.get_mut(&ctx_id) {
            entry.selection.faces = faces.into_iter().collect();
            entry.selection.edges = edges.into_iter().collect();
            entry.selection.vertices = vertices.into_iter().collect();
            entry.selection.sanitize(&entry.graph);
        }
    }

    fn slide_rails(&self, ctx_id: u64) -> PyResult<Vec<operations::Rail>> {
        let entry = self.contexts.get(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("Grupo inexistente"))?;
        Ok(operations::slide_rails(&entry.graph, &entry.selection))
    }

    fn slide_edges(&self, ctx_id: u64) -> PyResult<Vec<(u64, u64)>> {
        let entry = self.contexts.get(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("Grupo inexistente"))?;
        Ok(entry.selection.edges.iter()
            .filter_map(|id| entry.graph.edges.get(id).map(|edge| (edge.v1, edge.v2)))
            .collect())
    }

    fn apply_slide(&mut self, ctx_id: u64, paths: Vec<(u64, u64)>, factor: f64) -> PyResult<()> {
        let entry = self.contexts.get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("Grupo inexistente"))?;
        operations::apply_slide(&mut entry.graph, &mut entry.selection, paths, factor)
            .map_err(PyValueError::new_err)?;
        entry.bump_revision();
        Ok(())
    }

    fn preview_move_selection(
        &self,
        ctx_id: u64,
        delta_local: [f64; 3],
        copy_mode: bool,
    ) -> Vec<[f32; 3]> {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return Vec::new();
        };
        preview_move_selection_lines(
            &entry.graph,
            &entry.selection,
            DVec3::from_array(delta_local),
            copy_mode,
        )
    }

    fn apply_move_selection(
        &mut self,
        ctx_id: u64,
        deltas_local: Vec<[f64; 3]>,
        copy_mode: bool,
    ) -> PyResult<()> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let dvecs: Vec<DVec3> = deltas_local.into_iter().map(DVec3::from_array).collect();
        apply_move_or_copy_selection(&mut entry.graph, &mut entry.selection, &dvecs, copy_mode)
            .map_err(PyValueError::new_err)?;
        entry.bump_revision();
        Ok(())
    }

    #[pyo3(signature = (ctx_id, center_local, axis_local, angle_rad, copy_mode, basis=None))]
    fn preview_rotate_selection(
        &self,
        ctx_id: u64,
        center_local: [f64; 3],
        axis_local: [f64; 3],
        angle_rad: f64,
        copy_mode: bool,
        basis: Option<[f64; 9]>,
    ) -> Vec<[f32; 3]> {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return Vec::new();
        };
        preview_rotate_selection_lines(
            &entry.graph,
            &entry.selection,
            DVec3::from_array(center_local),
            DVec3::from_array(axis_local),
            angle_rad,
            copy_mode,
            basis.map(|m| DMat3::from_cols_array(&m)),
        )
    }

    #[pyo3(signature = (ctx_id, center_local, axis_local, angles_rad, copy_mode, basis=None))]
    fn apply_rotate_selection(
        &mut self,
        ctx_id: u64,
        center_local: [f64; 3],
        axis_local: [f64; 3],
        angles_rad: Vec<f64>,
        copy_mode: bool,
        basis: Option<[f64; 9]>,
    ) -> PyResult<()> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        apply_rotate_or_copy_selection(
            &mut entry.graph,
            &mut entry.selection,
            DVec3::from_array(center_local),
            DVec3::from_array(axis_local),
            &angles_rad,
            copy_mode,
            basis.map(|m| DMat3::from_cols_array(&m)),
        )
        .map_err(PyValueError::new_err)?;
        entry.bump_revision();
        Ok(())
    }

    #[pyo3(signature = (ctx_id, model_matrix, dirs_world, selected_only=true))]
    fn measure_world_spans(
        &self,
        ctx_id: u64,
        model_matrix: [f64; 16],
        dirs_world: Vec<[f64; 3]>,
        selected_only: bool,
    ) -> Option<Vec<(f64, f64)>> {
        let entry = self.contexts.get(&ctx_id)?;
        let dirs: Vec<DVec3> = dirs_world.into_iter().map(DVec3::from_array).collect();
        measure_world_spans_in_graph(
            &entry.graph,
            if selected_only { Some(&entry.selection) } else { None },
            DMat4::from_cols_array(&model_matrix),
            &dirs,
        )
    }

    #[pyo3(signature = (ctx_id, pivot_local, scale_xyz, custom_dir_local=None, whole=false, linear_local=None))]
    fn preview_scale_selection(
        &self,
        ctx_id: u64,
        pivot_local: [f64; 3],
        scale_xyz: [f64; 3],
        custom_dir_local: Option<[f64; 3]>,
        whole: bool,
        linear_local: Option<[f64; 9]>,
    ) -> Vec<[f32; 3]> {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return Vec::new();
        };
        let mut all = SelectionSet::default();
        if whole { select_all_elements(&entry.graph, &mut all, true); }
        preview_scale_selection_lines(
            &entry.graph,
            if whole { &all } else { &entry.selection },
            DVec3::from_array(pivot_local),
            DVec3::from_array(scale_xyz),
            custom_dir_local.map(DVec3::from_array),
            linear_local.map(|a| DMat3::from_cols_array(&a)),
        )
    }

    #[pyo3(signature = (ctx_id, pivot_local, scale_xyz, custom_dir_local=None, linear_local=None))]
    fn apply_scale_selection(
        &mut self,
        ctx_id: u64,
        pivot_local: [f64; 3],
        scale_xyz: [f64; 3],
        custom_dir_local: Option<[f64; 3]>,
        linear_local: Option<[f64; 9]>,
    ) -> PyResult<()> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        apply_scale_selection(
            &mut entry.graph,
            &mut entry.selection,
            DVec3::from_array(pivot_local),
            DVec3::from_array(scale_xyz),
            custom_dir_local.map(DVec3::from_array),
            linear_local.map(|a| DMat3::from_cols_array(&a)),
        )
        .map_err(PyValueError::new_err)?;
        entry.bump_revision();
        Ok(())
    }

    fn delete_selected(&mut self, ctx_id: u64) -> PyResult<(usize, usize)> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let counts = delete_selected_elements(&mut entry.graph, &mut entry.selection);
        if counts.0 > 0 || counts.1 > 0 {
            entry.bump_revision();
        }
        Ok(counts)
    }

    fn group_selected(&mut self, src_ctx_id: u64) -> PyResult<(u64, [f64; 3])> {
        let entry = self
            .contexts
            .get_mut(&src_ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId origen no encontrado"))?;
        let (new_graph, pivot) = group_selected_elements(&mut entry.graph, &mut entry.selection)
            .map_err(PyValueError::new_err)?;
        entry.bump_revision();

        let new_id = self.next_ctx_id;
        self.next_ctx_id += 1;
        self.contexts
            .insert(new_id, ContextEntry::new(new_graph, 1));
        Ok((new_id, pivot.to_array()))
    }

    // =========================================================================
    // FOLLOW ME ("SÍGUEME") — BARRIDO POR CAMINO PRESELECCIONADO O INTERACTIVO
    // =========================================================================
    #[allow(clippy::type_complexity)]
    /// Si la selección activa en `ctx_id` constituye un recorrido válido (cadena de aristas o 1 cara guía),
    /// devuelve `(line_pairs_local_f32, is_closed, source_face_id)`.
    fn selection_follow_me_path(
        &self,
        ctx_id: u64,
    ) -> Option<(Vec<[f32; 3]>, bool, Option<u64>)> {
        let entry = self.contexts.get(&ctx_id)?;
        let path = resolve_selection_follow_me_path(&entry.graph, &entry.selection)?;
        Some((
            path.to_preview_line_pairs_f32(),
            path.is_closed,
            path.source_face_id,
        ))
    }

    fn preview_follow_me_selection(
        &self,
        ctx_id: u64,
        profile_face_id: u64,
    ) -> Option<Vec<[f32; 3]>> {
        let entry = self.contexts.get(&ctx_id)?;
        let path = resolve_selection_follow_me_path(&entry.graph, &entry.selection)?;
        preview_follow_me_lines(&entry.graph, profile_face_id, &path)
    }

    fn apply_follow_me_selection(&mut self, ctx_id: u64, profile_face_id: u64) -> PyResult<()> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let path = resolve_selection_follow_me_path(&entry.graph, &entry.selection).ok_or_else(
            || {
                PyValueError::new_err(
                    "La selección no forma un recorrido continuo válido para Sígueme",
                )
            },
        )?;
        apply_follow_me(&mut entry.graph, profile_face_id, &path).map_err(PyValueError::new_err)?;
        entry.selection.clear();
        entry.bump_revision();
        Ok(())
    }

    #[allow(clippy::too_many_arguments, clippy::type_complexity)]
    #[pyo3(signature = (
        ctx_id,
        profile_face_id,
        current_vids,
        current_closed,
        hovered_edge_id=None,
        hovered_face_id=None,
        alt_perimeter=false,
        cursor_local=[0.0, 0.0, 0.0]
    ))]
    fn step_follow_me_interactive(
        &self,
        ctx_id: u64,
        profile_face_id: u64,
        current_vids: Vec<u64>,
        current_closed: bool,
        hovered_edge_id: Option<u64>,
        hovered_face_id: Option<u64>,
        alt_perimeter: bool,
        cursor_local: [f64; 3],
    ) -> (Vec<u64>, bool, Vec<[f32; 3]>, Vec<[f32; 3]>) {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return (Vec::new(), false, Vec::new(), Vec::new());
        };
        let (next_vids, next_closed) = step_interactive_follow_me_trace(
            &entry.graph,
            profile_face_id,
            &current_vids,
            current_closed,
            hovered_edge_id,
            hovered_face_id,
            alt_perimeter,
            DVec3::from_array(cursor_local),
        );
        let Some(path) = build_follow_me_path_from_vids(
            &entry.graph,
            &next_vids,
            next_closed,
            true,
            None,
        ) else {
            return (next_vids, next_closed, Vec::new(), Vec::new());
        };
        let path_lines = path.to_preview_line_pairs_f32();
        let swept_lines =
            preview_follow_me_lines(&entry.graph, profile_face_id, &path).unwrap_or_default();
        (next_vids, next_closed, path_lines, swept_lines)
    }

    fn apply_follow_me_interactive(
        &mut self,
        ctx_id: u64,
        profile_face_id: u64,
        path_vids: Vec<u64>,
        is_closed: bool,
    ) -> PyResult<()> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let path =
            build_follow_me_path_from_vids(&entry.graph, &path_vids, is_closed, true, None)
                .ok_or_else(|| {
                    PyValueError::new_err("Recorrido insuficiente para ejecutar Sígueme")
                })?;
        apply_follow_me(&mut entry.graph, profile_face_id, &path).map_err(PyValueError::new_err)?;
        entry.selection.clear();
        entry.bump_revision();
        Ok(())
    }

    // =========================================================================
    // FASE B: INTERSECT FACES, SOLID TOOLS, SOFTEN ANGULAR Y FLIP 3D / COPIA
    // =========================================================================

    /// B1. Interseca caras de `ctx_id` en modo `"SELECTION"`, `"CONTEXT"` o `"MODEL"`.
    /// `other_instances` contiene pares `(other_ctx_id, rel_mat_other_to_dst_cols16)`.
    #[pyo3(signature = (ctx_id, mode="MODEL", other_instances=Vec::new()))]
    fn intersect_faces(
        &mut self,
        ctx_id: u64,
        mode: &str,
        other_instances: Vec<(u64, [f64; 16])>,
    ) -> PyResult<usize> {
        if !self.contexts.contains_key(&ctx_id) {
            return Err(PyValueError::new_err("ContextId no encontrado"));
        }
        let mode_up = mode.trim().to_ascii_uppercase();
        let self_only_selection = mode_up == "SELECTION";

        let mut cutters: Vec<(TopologicalGraph, DMat4)> = Vec::new();
        if !self_only_selection {
            for (other_cid, mat_arr) in other_instances {
                if let Some(other_entry) = self.contexts.get(&other_cid) {
                    cutters.push((other_entry.graph.clone(), DMat4::from_cols_array(&mat_arr)));
                }
            }
        }

        let entry = self.contexts.get_mut(&ctx_id).unwrap();
        let sel_faces = entry.selection.faces.clone();
        let target_opt = if sel_faces.is_empty() {
            None
        } else {
            Some(&sel_faces)
        };

        let inserted = intersect_faces_in_graph(
            &mut entry.graph,
            target_opt,
            &cutters,
            self_only_selection,
        );
        if inserted > 0 {
            entry.bump_revision();
        }
        Ok(inserted)
    }

    /// B2. Devuelve `(is_watertight_solid, volume_m3, non_manifold_edges)` de `ctx_id`.
    fn solid_info(&mut self, ctx_id: u64) -> PyResult<(bool, f64, usize)> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        if let Some((revision, summary)) = entry.solid_cache {
            if revision == entry.revision {
                return Ok(summary);
            }
        }
        let summary = compute_solid_info(&entry.graph);
        entry.solid_cache = Some((entry.revision, summary));
        Ok(summary)
    }

    /// B2. Ejecuta booleana sólida (`OUTER_SHELL`, `UNION`, `SUBTRACT`, `INTERSECT`, `TRIM`, `SPLIT`)
    /// entre el cortador `ctx_a` (con matriz `rel_a_to_b` hacia `ctx_b`) y el objetivo `ctx_b`,
    /// devolviendo una lista de nuevos `ContextId`s en el espacio local de `ctx_b`.
    fn solid_boolean(
        &mut self,
        ctx_a: u64,
        rel_a_to_b: [f64; 16],
        ctx_b: u64,
        op: &str,
    ) -> PyResult<Vec<u64>> {
        let graph_a = self
            .contexts
            .get(&ctx_a)
            .ok_or_else(|| PyValueError::new_err("ContextId del grupo cortador no encontrado"))?
            .graph
            .clone();
        let graph_b = self
            .contexts
            .get(&ctx_b)
            .ok_or_else(|| PyValueError::new_err("ContextId del grupo objetivo no encontrado"))?
            .graph
            .clone();

        let mat = DMat4::from_cols_array(&rel_a_to_b);
        let out_graphs = evaluate_solid_boolean_pair(&graph_a, mat, &graph_b, op)
            .map_err(PyValueError::new_err)?;

        let mut new_ids = Vec::with_capacity(out_graphs.len());
        for g in out_graphs {
            let nid = self.next_ctx_id;
            self.next_ctx_id += 1;
            self.contexts.insert(nid, ContextEntry::new(g, 1));
            new_ids.push(nid);
        }
        Ok(new_ids)
    }

    /// B3. Suaviza o endurece aristas según ángulo umbral `max_angle_deg` (`0°..180°`) y `soften_coplanar`.
    #[pyo3(signature = (ctx_id, max_angle_deg, soften_coplanar=false, only_selected=false))]
    fn soften_by_angle(
        &mut self,
        ctx_id: u64,
        max_angle_deg: f64,
        soften_coplanar: bool,
        only_selected: bool,
    ) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let modified = soften_edges_by_angle(
            &mut entry.graph,
            &entry.selection,
            max_angle_deg,
            soften_coplanar,
            only_selected,
        );
        if modified > 0 {
            // No borrar `selection.faces` al ajustar el deslizador en vivo para permitir arrastrarlo continuamente
            entry.revision += 1;
            entry.snap_index = None;
            entry.selection.sanitize(&entry.graph);
        }
        Ok(modified)
    }

    /// B4. Caja delimitadora 3D local `([min_x, min_y, min_z], [max_x, max_y, max_z])` de todo el grafo `ctx_id`.
    fn graph_bounds(&self, ctx_id: u64) -> Option<([f64; 3], [f64; 3])> {
        let entry = self.contexts.get(&ctx_id)?;
        graph_bounds_local(&entry.graph)
    }

    /// B4. Vista previa de reflexión respecto a un plano 3D `(plane_pt_local, plane_normal_local)`.
    #[pyo3(signature = (ctx_id, plane_pt_local, plane_normal_local, use_whole_if_empty=true))]
    fn preview_mirror(
        &self,
        ctx_id: u64,
        plane_pt_local: [f64; 3],
        plane_normal_local: [f64; 3],
        use_whole_if_empty: bool,
    ) -> Vec<[f32; 3]> {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return Vec::new();
        };
        preview_mirror_selection_lines(
            &entry.graph,
            &entry.selection,
            DVec3::from_array(plane_pt_local),
            DVec3::from_array(plane_normal_local),
            use_whole_if_empty,
        )
    }

    /// B4. Aplica simetría (`copy_mode=false`) o Copia Simétrica (`copy_mode=true`, estilo `Ctrl`) respecto a un plano 3D.
    #[pyo3(signature = (ctx_id, plane_pt_local, plane_normal_local, copy_mode=false, use_whole_if_empty=true))]
    fn apply_mirror(
        &mut self,
        ctx_id: u64,
        plane_pt_local: [f64; 3],
        plane_normal_local: [f64; 3],
        copy_mode: bool,
        use_whole_if_empty: bool,
    ) -> PyResult<()> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        apply_mirror_or_copy_selection(
            &mut entry.graph,
            &mut entry.selection,
            DVec3::from_array(plane_pt_local),
            DVec3::from_array(plane_normal_local),
            copy_mode,
            use_whole_if_empty,
        )
        .map_err(PyValueError::new_err)?;
        entry.bump_revision();
        Ok(())
    }

    /// C2. Reescalado uniforme exacto en `f64` de todo el grafo (vértices, centros de curva y guías) para `Tape Measure Resize`.
    fn scale_entire_context(
        &mut self,
        ctx_id: u64,
        pivot_local: [f64; 3],
        uniform_factor: f64,
    ) -> PyResult<()> {
        if !uniform_factor.is_finite() || uniform_factor <= 1e-6 {
            return Err(PyValueError::new_err("Factor de escala inválido para redimensionar"));
        }
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let piv = DVec3::from_array(pivot_local);
        for pos in entry.graph.vertices.values_mut() {
            *pos = piv + (*pos - piv) * uniform_factor;
        }
        for edge in entry.graph.edges.values_mut() {
            if let Some(cc) = edge.curve_center.as_mut() {
                *cc = piv + (*cc - piv) * uniform_factor;
            }
        }
        for gl in &mut entry.graph.guide_lines {
            gl.origin = piv + (gl.origin - piv) * uniform_factor;
        }
        for gp in &mut entry.graph.guide_points {
            gp.pos = piv + (gp.pos - piv) * uniform_factor;
            if let Some(anc) = gp.anchor.as_mut() {
                *anc = piv + (*anc - piv) * uniform_factor;
            }
        }
        for dim in &mut entry.graph.dimensions {
            dim.p1 = piv + (dim.p1 - piv) * uniform_factor;
            dim.p2 = piv + (dim.p2 - piv) * uniform_factor;
            dim.offset_vec *= uniform_factor;
        }
        faces::rebuild_faces(&mut entry.graph);
        entry.bump_revision();
        Ok(())
    }

    // =========================================================================
    // FASE E (v1.6.0): PAINT BUCKET (MATERIALES POR CARA), SECTION PLANE Y COTAS 3D
    // =========================================================================

    fn get_face_material(&self, ctx_id: u64, face_id: u64) -> u16 {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return 0;
        };
        entry.graph.get_face_material(face_id)
    }

    #[pyo3(signature = (ctx_id, seed_face_id, mat_idx, mode="SINGLE_OR_SURFACE"))]
    fn paint_faces(
        &mut self,
        ctx_id: u64,
        seed_face_id: u64,
        mat_idx: u16,
        mode: &str,
    ) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let painted = paint_faces_in_graph(&mut entry.graph, seed_face_id, mat_idx, mode)
            .map_err(PyValueError::new_err)?;
        if painted > 0 {
            entry.revision += 1;
        }
        Ok(painted)
    }

    fn get_used_material_indices(&self, ctx_id: u64) -> Vec<u16> {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return Vec::new();
        };
        let mut s: std::collections::BTreeSet<u16> =
            entry.graph.face_materials.values().copied().filter(|&m| m > 0).collect();
        s.remove(&0);
        s.into_iter().collect()
    }

    fn entity_info(&self, ctx_id: u64, matrix: [f64; 16]) -> PyResult<cad::Info> {
        let e = self.contexts.get(&ctx_id).ok_or_else(|| PyValueError::new_err("Contexto inexistente"))?;
        Ok(cad::info(&e.graph, &e.selection.faces, &e.selection.edges, DMat4::from_cols_array(&matrix)))
    }

    #[pyo3(signature = (ctx_id, matrix, value, segments, by_length=false))]
    fn resize_entity(&mut self, ctx_id: u64, matrix: [f64; 16], value: f64, segments: usize, by_length: bool) -> PyResult<()> {
        let e = self.contexts.get_mut(&ctx_id).ok_or_else(|| PyValueError::new_err("Contexto inexistente"))?;
        e.selection.edges = cad::resize(&mut e.graph, &e.selection.edges, DMat4::from_cols_array(&matrix), value, segments, by_length)
            .map_err(PyValueError::new_err)?;
        e.bump_revision();
        Ok(())
    }

    fn bevel_edges(&mut self, ctx_id: u64, matrix: [f64; 16], size: f64, segments: usize, preview: bool) -> PyResult<Vec<[f64; 3]>> {
        let e = self.contexts.get_mut(&ctx_id).ok_or_else(|| PyValueError::new_err("Contexto inexistente"))?;
        let lines = cad::bevel(&mut e.graph, &e.selection.edges, DMat4::from_cols_array(&matrix), size, segments, preview)
            .map_err(PyValueError::new_err)?;
        if !preview {
            e.bump_revision();
        }
        Ok(lines)
    }

    fn move_dimension(&mut self, ctx_id: u64, index: usize, offset: [f64; 3]) -> PyResult<()> {
        let e = self.contexts.get_mut(&ctx_id).ok_or_else(|| PyValueError::new_err("Contexto inexistente"))?;
        let dim = e.graph.dimensions.get_mut(index).ok_or_else(|| PyValueError::new_err("Cota inexistente"))?;
        let v = DVec3::from_array(offset);
        if !v.is_finite() {
            return Err(PyValueError::new_err("Desplazamiento inválido"));
        }
        dim.offset_vec = v;
        e.revision += 1;
        Ok(())
    }

    fn add_dimension(
        &mut self,
        ctx_id: u64,
        p1_local: [f64; 3],
        p2_local: [f64; 3],
        offset_vec_local: [f64; 3],
    ) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let p1 = DVec3::from_array(p1_local);
        let p2 = DVec3::from_array(p2_local);
        if p1.distance_squared(p2) <= topology::EPSILON * topology::EPSILON {
            return Err(PyValueError::new_err("Los dos puntos de la cota coinciden"));
        }
        entry.graph.dimensions.push(topology::Dimension3D {
            p1,
            p2,
            offset_vec: DVec3::from_array(offset_vec_local),
        });
        entry.revision += 1;
        Ok(entry.graph.dimensions.len())
    }

    #[allow(clippy::type_complexity)]
    fn export_dimensions(&self, ctx_id: u64) -> Vec<([f64; 3], [f64; 3], [f64; 3])> {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return Vec::new();
        };
        entry
            .graph
            .dimensions
            .iter()
            .map(|d| (d.p1.to_array(), d.p2.to_array(), d.offset_vec.to_array()))
            .collect()
    }

    fn remove_dimension(&mut self, ctx_id: u64, index: usize) -> PyResult<bool> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        if index < entry.graph.dimensions.len() {
            entry.graph.dimensions.remove(index);
            entry.revision += 1;
            return Ok(true);
        }
        Ok(false)
    }

    fn clear_dimensions(&mut self, ctx_id: u64) -> PyResult<usize> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let n = entry.graph.dimensions.len();
        if n > 0 {
            entry.graph.dimensions.clear();
            entry.revision += 1;
        }
        Ok(n)
    }

    fn total_dimension_count(&self) -> usize {
        self.contexts
            .values()
            .map(|e| e.graph.dimensions.len())
            .sum()
    }

    #[pyo3(signature = (ctx_id, clip_planes=None))]
    #[allow(clippy::type_complexity)]
    fn export_mesh_ex(
        &self,
        ctx_id: u64,
        clip_planes: Option<Vec<([f64; 3], [f64; 3])>>,
    ) -> PyResult<(
        Vec<f32>,
        Vec<u32>,
        Vec<i32>,
        Vec<u32>,
        Vec<u32>,
        Vec<i32>,
        Vec<i32>,
        Vec<f32>,
    )> {
        let entry = self
            .contexts
            .get(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let planes = clip_planes.unwrap_or_default();
        let buf = build_blender_mesh_buffers_clipped(&entry.graph, &planes);
        Ok((
            buf.verts,
            buf.edges,
            buf.edge_flags,
            buf.loop_verts,
            buf.loop_edges,
            buf.face_ids,
            buf.mat_indices,
            buf.loop_uvs,
        ))
    }

    #[allow(clippy::type_complexity)]
    fn export_cad_wires_clipped(
        &self,
        ctx_id: u64,
        clip_planes: Vec<([f64; 3], [f64; 3])>,
    ) -> (Vec<[f32; 3]>, Vec<[f32; 3]>) {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return (Vec::new(), Vec::new());
        };
        clip_cad_wires_and_section_cuts(&entry.graph, &clip_planes)
    }

    #[allow(clippy::type_complexity)]
    fn slice_by_plane(
        &self,
        ctx_id: u64,
        plane_pt_local: [f64; 3],
        plane_normal_local: [f64; 3],
    ) -> Vec<([f64; 3], [f64; 3])> {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return Vec::new();
        };
        slice_graph_by_plane(
            &entry.graph,
            DVec3::from_array(plane_pt_local),
            DVec3::from_array(plane_normal_local),
        )
    }

    fn heal_collinear(&mut self, ctx_id: u64) -> PyResult<()> {
        let entry = self
            .contexts
            .get_mut(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        entry.graph.heal_collinear_degree2_vertices();
        entry.graph.prune_orphan_vertices();
        faces::rebuild_faces(&mut entry.graph);
        entry.bump_revision();
        Ok(())
    }

    #[allow(clippy::type_complexity)]
    #[pyo3(signature = (ctx_id, clip_planes=None))]
    fn export_selection_overlay(&self, ctx_id: u64, clip_planes: Option<Vec<([f64; 3], [f64; 3])>>) -> (Vec<[f32; 3]>, Vec<[f32; 3]>) {
        let Some(entry) = self.contexts.get(&ctx_id) else {
            return (Vec::new(), Vec::new());
        };
        if entry.selection.is_empty() {
            return (Vec::new(), Vec::new());
        }
        let planes = mesher::normalized_planes(clip_planes.as_deref().unwrap_or_default());
        export_selection_buffers(&entry.graph, &entry.selection, &planes)
    }

    fn export_mesh(
        &self,
        ctx_id: u64,
    ) -> PyResult<(Vec<f32>, Vec<u32>, Vec<i32>, Vec<u32>, Vec<u32>, Vec<i32>)> {
        let entry = self
            .contexts
            .get(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let buf = build_blender_mesh_buffers(&entry.graph);
        Ok((
            buf.verts,
            buf.edges,
            buf.edge_flags,
            buf.loop_verts,
            buf.loop_edges,
            buf.face_ids,
        ))
    }

    fn serialize_context(&self, ctx_id: u64) -> PyResult<Vec<u8>> {
        let entry = self
            .contexts
            .get(&ctx_id)
            .ok_or_else(|| PyValueError::new_err("ContextId no encontrado"))?;
        let payload = SerializedPayload {
            magic: BLOB_MAGIC,
            version: BLOB_VERSION,
            graph: entry.graph.clone(),
        };
        bincode::serialize(&payload)
            .map_err(|e| PyValueError::new_err(format!("Error serializando: {e}")))
    }

    fn deserialize_context(&mut self, data: &[u8]) -> PyResult<u64> {
        let graph = Self::decode_graph(data)?;
        let id = self.next_ctx_id;
        self.next_ctx_id += 1;
        self.contexts.insert(id, ContextEntry::new(graph, 1));
        Ok(id)
    }

    fn restore_context(&mut self, ctx_id: u64, data: &[u8], revision: u64) -> PyResult<()> {
        let graph = Self::decode_graph(data)?;
        if ctx_id >= self.next_ctx_id {
            self.next_ctx_id = ctx_id + 1;
        }
        self.contexts
            .insert(ctx_id, ContextEntry::new(graph, revision));
        Ok(())
    }
}

impl SketchKernel {
    fn decode_graph(data: &[u8]) -> PyResult<TopologicalGraph> {
        if data.len() >= 8 && data[..4] == BLOB_MAGIC {
            let payload: SerializedPayload = bincode::deserialize(data)
                .map_err(|e| PyValueError::new_err(format!("Error deserializando SKM8: {e}")))?;
            if payload.version != BLOB_VERSION {
                return Err(PyValueError::new_err(format!(
                    "Versión de blob no soportada: {}",
                    payload.version
                )));
            }
            return Ok(payload.graph);
        }
        // Compatibilidad hacia atrás 100% sin pérdidas con archivos SKM7 (v1.2.0 – v1.5.0)
        if data.len() >= 8 && &data[..4] == b"SKM7" {
            #[derive(Deserialize)]
            struct LegacyGraphV7 {
                vertices: BTreeMap<u64, DVec3>,
                edges: BTreeMap<u64, topology::Edge>,
                faces: BTreeMap<u64, topology::Face>,
                void_cycles: std::collections::BTreeSet<Vec<u64>>,
                guide_lines: Vec<topology::GuideLine>,
                guide_points: Vec<topology::GuidePoint>,
                flipped_cycles: std::collections::BTreeSet<Vec<u64>>,
                pinned_vertices: std::collections::BTreeSet<u64>,
                edge_lookup: BTreeMap<(u64, u64), u64>,
                next_vertex_id: u64,
                next_edge_id: u64,
                next_curve_id: u64,
            }
            #[derive(Deserialize)]
            struct LegacyPayloadV7 {
                _magic: [u8; 4],
                version: u32,
                graph: LegacyGraphV7,
            }
            let legacy: LegacyPayloadV7 = bincode::deserialize(data)
                .map_err(|e| PyValueError::new_err(format!("Error deserializando SKM7: {e}")))?;
            if legacy.version != 7 {
                return Err(PyValueError::new_err("Versión SKM7 no soportada"));
            }
            // Reinsertar segmentos renumera aristas divididas y pierde los contadores de IDs.
            let g = legacy.graph;
            return Ok(TopologicalGraph {
                vertices: g.vertices,
                edges: g.edges,
                faces: g.faces,
                void_cycles: g.void_cycles,
                guide_lines: g.guide_lines,
                guide_points: g.guide_points,
                flipped_cycles: g.flipped_cycles,
                pinned_vertices: g.pinned_vertices,
                edge_lookup: g.edge_lookup,
                next_vertex_id: g.next_vertex_id,
                next_edge_id: g.next_edge_id,
                next_curve_id: g.next_curve_id,
                face_materials: BTreeMap::new(),
                dimensions: Vec::new(),
            });
        }
        #[derive(Deserialize, Clone)]
        struct LegacyEdgeV5 {
            v1: u64,
            v2: u64,
            flags: i32,
            user_drawn: bool,
            _adjacent_faces: Vec<u64>,
            is_smooth_curve: bool,
            curve_center: Option<DVec3>,
        }
        // Compatibilidad hacia atrás con archivos SKM6 (v1.1.0)
        if data.len() >= 8 && &data[..4] == b"SKM6" {
            #[derive(Deserialize)]
            struct LegacyGraphV6 {
                vertices: BTreeMap<u64, DVec3>,
                edges: BTreeMap<u64, LegacyEdgeV5>,
                _faces: BTreeMap<u64, topology::Face>,
                void_cycles: std::collections::BTreeSet<Vec<u64>>,
                guide_lines: Vec<topology::GuideLine>,
                guide_points: Vec<topology::GuidePoint>,
                flipped_cycles: std::collections::BTreeSet<Vec<u64>>,
                pinned_vertices: std::collections::BTreeSet<u64>,
                _edge_lookup: BTreeMap<(u64, u64), u64>,
                _next_vertex_id: u64,
                _next_edge_id: u64,
            }
            #[derive(Deserialize)]
            struct LegacyPayloadV6 {
                _magic: [u8; 4],
                _version: u32,
                graph: LegacyGraphV6,
            }
            if let Ok(legacy) = bincode::deserialize::<LegacyPayloadV6>(data) {
                let mut clean = TopologicalGraph::new();
                clean.guide_lines = legacy.graph.guide_lines;
                clean.guide_points = legacy.graph.guide_points;
                for e in legacy.graph.edges.values() {
                    if let (Some(&p1), Some(&p2)) = (
                        legacy.graph.vertices.get(&e.v1),
                        legacy.graph.vertices.get(&e.v2),
                    ) {
                        clean.add_sticky_segment_full(p1, p2, e.user_drawn, false, false);
                        let v1 = clean.get_or_create_vertex(p1);
                        let v2 = clean.get_or_create_vertex(p2);
                        let k = if v1 < v2 { (v1, v2) } else { (v2, v1) };
                        if let Some(&eid) = clean.edge_lookup.get(&k) {
                            if let Some(ne) = clean.edges.get_mut(&eid) {
                                ne.flags = e.flags;
                                ne.is_smooth_curve = e.is_smooth_curve;
                                ne.curve_center = e.curve_center;
                            }
                        }
                    }
                }
                for pvid in &legacy.graph.pinned_vertices {
                    if let Some(&ppos) = legacy.graph.vertices.get(pvid) {
                        let nvid = clean.get_or_create_vertex(ppos);
                        clean.pinned_vertices.insert(nvid);
                    }
                }
                for cyc in &legacy.graph.void_cycles {
                    let pts: Vec<DVec3> = cyc
                        .iter()
                        .filter_map(|v| legacy.graph.vertices.get(v).copied())
                        .collect();
                    if let Some(chain) = clean.find_vertices_along_loop(&pts) {
                        clean
                            .void_cycles
                            .insert(topology::canonical_cycle_signature(&chain));
                    }
                }
                for cyc in &legacy.graph.flipped_cycles {
                    let pts: Vec<DVec3> = cyc
                        .iter()
                        .filter_map(|v| legacy.graph.vertices.get(v).copied())
                        .collect();
                    if let Some(chain) = clean.find_vertices_along_loop(&pts) {
                        clean
                            .flipped_cycles
                            .insert(topology::canonical_cycle_signature(&chain));
                    }
                }
                faces::rebuild_faces(&mut clean);
                return Ok(clean);
            }
        }
        // Compatibilidad hacia atrás con archivos SKM5 (v0.7 – v1.0.1)
        if data.len() >= 8 && &data[..4] == b"SKM5" {
            #[derive(Deserialize)]
            struct LegacyGraphV5 {
                vertices: BTreeMap<u64, DVec3>,
                edges: BTreeMap<u64, LegacyEdgeV5>,
                _faces: BTreeMap<u64, topology::Face>,
                void_cycles: std::collections::BTreeSet<Vec<u64>>,
                guide_lines: Vec<topology::GuideLine>,
                guide_points: Vec<topology::GuidePoint>,
                _edge_lookup: BTreeMap<(u64, u64), u64>,
                _next_vertex_id: u64,
                _next_edge_id: u64,
            }
            #[derive(Deserialize)]
            struct LegacyPayloadV5 {
                _magic: [u8; 4],
                _version: u32,
                graph: LegacyGraphV5,
            }
            if let Ok(legacy) = bincode::deserialize::<LegacyPayloadV5>(data) {
                let mut clean = TopologicalGraph::new();
                clean.guide_lines = legacy.graph.guide_lines;
                clean.guide_points = legacy.graph.guide_points;
                for e in legacy.graph.edges.values() {
                    if let (Some(&p1), Some(&p2)) = (
                        legacy.graph.vertices.get(&e.v1),
                        legacy.graph.vertices.get(&e.v2),
                    ) {
                        clean.add_sticky_segment_full(p1, p2, e.user_drawn, false, false);
                        let v1 = clean.get_or_create_vertex(p1);
                        let v2 = clean.get_or_create_vertex(p2);
                        let k = if v1 < v2 { (v1, v2) } else { (v2, v1) };
                        if let Some(&eid) = clean.edge_lookup.get(&k) {
                            if let Some(ne) = clean.edges.get_mut(&eid) {
                                ne.flags = e.flags;
                                ne.is_smooth_curve = e.is_smooth_curve;
                                ne.curve_center = e.curve_center;
                            }
                        }
                    }
                }
                for cyc in &legacy.graph.void_cycles {
                    let pts: Vec<DVec3> = cyc
                        .iter()
                        .filter_map(|v| legacy.graph.vertices.get(v).copied())
                        .collect();
                    if let Some(chain) = clean.find_vertices_along_loop(&pts) {
                        clean
                            .void_cycles
                            .insert(topology::canonical_cycle_signature(&chain));
                    }
                }
                faces::rebuild_faces(&mut clean);
                return Ok(clean);
            }
        }
        // Compatibilidad hacia atrás con archivos SKM4 (v0.5 / v0.6)
        if data.len() >= 8 && &data[..4] == b"SKM4" {
            #[derive(Deserialize)]
            struct LegacyEdgeV4 {
                v1: u64,
                v2: u64,
                flags: i32,
                user_drawn: bool,
                _adjacent_faces: Vec<u64>,
            }
            #[derive(Deserialize)]
            struct LegacyGraphV4 {
                vertices: BTreeMap<u64, DVec3>,
                edges: BTreeMap<u64, LegacyEdgeV4>,
                _faces: BTreeMap<u64, topology::Face>,
                void_cycles: std::collections::BTreeSet<Vec<u64>>,
                _edge_lookup: BTreeMap<(u64, u64), u64>,
                _next_vertex_id: u64,
                _next_edge_id: u64,
            }
            #[derive(Deserialize)]
            struct LegacyPayloadV4 {
                _magic: [u8; 4],
                _version: u32,
                graph: LegacyGraphV4,
            }
            if let Ok(legacy) = bincode::deserialize::<LegacyPayloadV4>(data) {
                let mut g = TopologicalGraph::new();
                for e in legacy.graph.edges.values() {
                    if let (Some(&p1), Some(&p2)) = (
                        legacy.graph.vertices.get(&e.v1),
                        legacy.graph.vertices.get(&e.v2),
                    ) {
                        g.add_sticky_segment_full(p1, p2, e.user_drawn, false, false);
                        if (e.flags & topology::edge_flags::SOFT) != 0 {
                            let v1 = g.get_or_create_vertex(p1);
                            let v2 = g.get_or_create_vertex(p2);
                            let k = if v1 < v2 { (v1, v2) } else { (v2, v1) };
                            if let Some(&eid) = g.edge_lookup.get(&k) {
                                if let Some(ne) = g.edges.get_mut(&eid) {
                                    ne.flags |= topology::edge_flags::SOFT;
                                }
                            }
                        }
                    }
                }
                for cyc in &legacy.graph.void_cycles {
                    let pts: Vec<DVec3> = cyc
                        .iter()
                        .filter_map(|v| legacy.graph.vertices.get(v).copied())
                        .collect();
                    if let Some(chain) = g.find_vertices_along_loop(&pts) {
                        g.void_cycles.insert(topology::canonical_cycle_signature(&chain));
                    }
                }
                faces::rebuild_faces(&mut g);
                return Ok(g);
            }
        }
        // Compatibilidad hacia atrás con archivos SKM1 / SKM2 / SKM3 reconstruyendo aristas
        if data.len() >= 8
            && (&data[..4] == b"SKM1" || &data[..4] == b"SKM2" || &data[..4] == b"SKM3")
        {
            #[derive(Deserialize)]
            struct LegacyEdge {
                v1: u64,
                v2: u64,
                _flags: i32,
                _adjacent_faces: Vec<u64>,
            }
            #[derive(Deserialize)]
            struct LegacyGraphV1 {
                vertices: BTreeMap<u64, DVec3>,
                edges: BTreeMap<u64, LegacyEdge>,
            }
            #[derive(Deserialize)]
            struct LegacyPayloadV1 {
                _magic: [u8; 4],
                _version: u32,
                graph: LegacyGraphV1,
            }
            if let Ok(legacy) = bincode::deserialize::<LegacyPayloadV1>(data) {
                let mut g = TopologicalGraph::new();
                for e in legacy.graph.edges.values() {
                    if let (Some(&p1), Some(&p2)) = (
                        legacy.graph.vertices.get(&e.v1),
                        legacy.graph.vertices.get(&e.v2),
                    ) {
                        g.add_sticky_segment_full(p1, p2, true, false, false);
                    }
                }
                faces::rebuild_faces(&mut g);
                return Ok(g);
            }
        }
        bincode::deserialize::<TopologicalGraph>(data)
            .map_err(|e| PyValueError::new_err(format!("Error deserializando: {e}")))
    }
}

#[pymodule]
fn sketch_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<SketchKernel>()?;
    m.add_class::<SnapResult>()?;
    m.add_class::<PickedFaceInfo>()?;
    m.add_class::<SelectionOffsetFrame>()?;
    Ok(())
}

#[cfg(test)]
mod regression_tests {
    use super::*;

    #[test]
    fn migrates_v150_skm7_with_division_curve_guides_and_reversed_face() {
        // Real v1.5.0 PYD: 4x3 rectangle, Divide Edge(1,2), arc, guides and Reverse Faces.
        let data = include_bytes!("../../tests/fixtures/v150.skm7");
        let mut kernel = SketchKernel::new();
        let id = kernel.deserialize_context(data).unwrap();
        assert_eq!(kernel.context_stats(id).unwrap(), (8, 7, 1));
        let encoded = kernel.serialize_context(id).unwrap();
        assert_eq!(&encoded[..4], b"SKM8");
        let graph = SketchKernel::decode_graph(&encoded).unwrap();
        assert!(graph.face_materials.is_empty() && graph.dimensions.is_empty());
        assert_eq!(graph.guide_lines[0].origin, DVec3::new(1., 2., 3.));
        assert_eq!(graph.guide_points[0].anchor, Some(DVec3::ONE));
        assert_eq!(graph.pinned_vertices.len(), 1);
        assert_eq!(graph.vertices[&graph.pinned_vertices.iter().copied().next().unwrap()],
                   DVec3::new(4., 1.5, 0.));
        assert_eq!(graph.flipped_cycles.len(), 1);
        assert!(mesher::compute_face_effective_flips(&graph)[&1]);
        assert_eq!(graph.edges.values().filter(|e| e.is_smooth_curve
            && e.curve_id.is_some() && e.curve_center == Some(DVec3::new(6., 0., 0.))).count(), 2);
        // Dividing edge 1 removes it and creates new IDs. Never renumber surviving CAD entities.
        assert!(!graph.edges.contains_key(&1));
        assert_eq!(graph.vertices[&0], DVec3::ZERO);
    }

    #[test]
    fn skm8_v180_preserves_every_byte_and_does_not_save_caches() {
        let blob = include_bytes!("../../tests/fixtures/v180.skm8");
        let mut k = SketchKernel::new();
        let id = k.deserialize_context(blob).unwrap();
        let graph = &k.contexts[&id].graph;
        assert_eq!(graph.get_face_material(1), 3);
        assert_eq!(graph.pinned_vertices.len(), 1);
        assert_eq!(graph.flipped_cycles.len(), 1);
        assert_eq!(graph.edge_lookup.len(), 7);
        assert_eq!(k.export_dimensions(id), vec![([0.; 3], [4., 0., 0.], [0., -0.5, 0.])]);
        k.solid_info(id).unwrap();
        k.profile_edges(id, [0., 0., 1.], false, vec![]);
        k.restore_selection_snapshot(id, vec![1], vec![], vec![]);
        assert_eq!(k.serialize_context(id).unwrap().as_slice(), blob);
    }

    #[test]
    fn stroke_targets_respect_clips_and_leave_the_graph_untouched() {
        let mut k = SketchKernel::new();
        let id = k.create_context();
        k.add_polyline(id, vec![[0.; 3], [2., 0., 0.], [2., 2., 0.], [0., 2., 0.]], true).unwrap();
        let before = k.serialize_context(id).unwrap();
        let planes = vec![([1.5, 0., 0.], [1., 0., 0.])];
        let all = k.stroke_targets(id, false, false, vec![]);
        assert_eq!(all.len(), 5);
        assert!(all.iter().any(|(kind, _, p, _)| *kind == 0 && *p == [1., 1., 0.]));
        assert_eq!(k.stroke_targets(id, true, false, planes.clone()).len(), 2);
        let cut = k.stroke_targets(id, false, false, planes);
        assert_eq!(cut.len(), 3);
        assert!(cut.iter().all(|(kind, _, a, b)| *kind == 1 && a[0] >= 1.5 && b[0] >= 1.5));
        assert_eq!(k.serialize_context(id).unwrap(), before);
    }

    #[test]
    fn solid_cache_tracks_edits_and_same_revision_restore() {
        let mut k = SketchKernel::new();
        let id = k.create_context();
        k.add_polyline(id, vec![[0.; 3], [2., 0., 0.], [2., 3., 0.], [0., 3., 0.]], true).unwrap();
        let open = k.serialize_context(id).unwrap();
        assert_eq!(k.solid_info(id).unwrap(), (false, 0., 4));
        k.push_pull(id, 1, 2., false).unwrap();
        let summary = k.solid_info(id).unwrap();
        assert_eq!(summary, (true, 12., 0));
        assert_eq!(k.solid_info(id).unwrap(), summary);
        let rev = k.context_revision(id).unwrap();
        assert_eq!(k.contexts[&id].solid_cache, Some((rev, summary)));
        let copy = k.clone_context(id).unwrap();
        k.scale_entire_context(copy, [0.; 3], 0.5).unwrap();
        assert_eq!(k.solid_info(copy).unwrap(), (true, 1.5, 0));
        assert_eq!(k.solid_info(id).unwrap(), summary);
        k.restore_context(id, &open, rev).unwrap();
        assert_eq!(k.contexts[&id].solid_cache, None);
        assert_eq!(k.solid_info(id).unwrap(), (false, 0., 4));
    }

    #[test]
    fn dimensions_round_trip_scale_about_pivot_remove_and_clear() {
        let mut k = SketchKernel::new();
        let id = k.create_context();
        let pivot = [1., 2., 3.];
        let end = [5., 4., 1.];
        let offset = [0., -1., -1.];
        assert_eq!(k.add_dimension(id, pivot, end, offset).unwrap(), 1);
        assert_eq!(k.add_dimension(id, end, pivot, offset).unwrap(), 2);
        assert_eq!(k.export_dimensions(id)[0], (pivot, end, offset));
        let saved = k.serialize_context(id).unwrap();
        let copy = k.deserialize_context(&saved).unwrap();
        k.scale_entire_context(copy, pivot, 0.5).unwrap();
        assert!(!k.remove_dimension(copy, 2).unwrap());
        assert!(k.remove_dimension(copy, 0).unwrap());
        assert_eq!(k.export_dimensions(copy), vec![([3., 3., 2.], pivot, [0., -0.5, -0.5])]);
        assert_eq!(k.clear_dimensions(copy).unwrap(), 1);
        assert_eq!(k.clear_dimensions(copy).unwrap(), 0);
        assert_eq!(k.total_dimension_count(), 2);
        assert!(k.export_dimensions(copy).is_empty());
    }
}
