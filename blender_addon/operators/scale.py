"""Escalado de la selección y controles de la caja de escala."""
import math

import bpy
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from . import quick
from ..transform_history import bake_group_scale, capture_transform, replay_transform, flatten_group
from ..hierarchy import (
    KERNEL,
    compute_hierarchy_local_bounds,
    ensure_sketch_context,
    get_editing_context_object,
    get_effective_world_matrix,
    get_working_axes_world,
    is_sketch_group,
    is_sketch_section_plane,
    is_sketch_group_locked,
    is_sketch_object,
    set_object_world_matrix,
    sync_rust_to_blender_mesh,
    save_edit_history,
)
from ..viewport_overlay import (
    AXIS_COLORS,
    OVERLAY_STATE,
    build_dashed_3d_segments,
    set_overlay_cursor,
)
from .input import (
    DIGIT_KEY_MAP,
    NAVIGATION_EVENTS,
    SCALE_UNIT_KEY_MAP,
    has_explicit_vcb_unit,
    parse_scale_or_length_vcb,
)
from .snap import (
    _find_editable_sketch_targets,
    _mat4_to_cols_array,
    _pick_level_child_group,
    compute_direction_lock_from_state,
    intersect_ray_plane,
    solve_viewport_snap,
    update_overlay_from_snap,
)


def measure_scale_target_spans(
    target_obj,
    ctx_id: int,
    element_mode: bool,
    orig_matrix: Matrix,
    dirs_world,
) -> list[float]:
    """Mide la extensión real (`max - min`) de los vértices afectados a lo largo de `dirs_world`."""
    dirs = [Vector(d) for d in dirs_world]
    if not dirs:
        return []
    unit_dirs = [d.normalized() if d.length > 1e-9 else Vector((0.0, 0.0, 0.0)) for d in dirs]
    unit_valid = [u.length > 0.5 for u in unit_dirs]
    dir_lists = [[float(u.x), float(u.y), float(u.z)] for u in unit_dirs]

    if element_mode:
        res = KERNEL.measure_world_spans(int(ctx_id), _mat4_to_cols_array(orig_matrix), dir_lists, True)
        if res is None:
            return [0.0] * len(dirs)
        return [max(0.0, hi - lo) if unit_valid[i] else 0.0 for i, (lo, hi) in enumerate(res)]

    lo_acc = [float('inf')] * len(dirs)
    hi_acc = [float('-inf')] * len(dirs)
    found = False
    native_box_types = {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META', 'VOLUME', 'POINTCLOUD', 'CURVES'}
    stack = [(target_obj, orig_matrix)]

    while stack:
        node, node_mat = stack.pop()
        for ch in node.children:
            if not is_sketch_section_plane(ch):
                stack.append((ch, node_mat @ ch.matrix_parent_inverse @ ch.matrix_basis))
        if is_sketch_object(node):
            node_cid = int(ctx_id) if node == target_obj else ensure_sketch_context(node)
            res = KERNEL.measure_world_spans(node_cid, _mat4_to_cols_array(node_mat), dir_lists, False)
            if res is None:
                continue
            for i, (lo, hi) in enumerate(res):
                if unit_valid[i]:
                    lo_acc[i] = min(lo_acc[i], lo)
                    hi_acc[i] = max(hi_acc[i], hi)
            found = True
        elif node.type == 'MESH' and node.data is not None and 0 < len(node.data.vertices) <= 50000:
            import numpy as np
            n_verts = len(node.data.vertices)
            coords = np.empty(n_verts * 3, dtype=np.float32)
            node.data.vertices.foreach_get("co", coords)
            pts = coords.astype(np.float64).reshape(-1, 3)
            rot = np.array([[node_mat[r][c] for c in range(3)] for r in range(3)], dtype=np.float64)
            trans = np.array([node_mat[0][3], node_mat[1][3], node_mat[2][3]], dtype=np.float64)
            pts_w = pts @ rot.T + trans
            u_mat = np.array(dir_lists, dtype=np.float64)
            dots = pts_w @ u_mat.T
            mins = dots.min(axis=0)
            maxs = dots.max(axis=0)
            for i in range(len(dirs)):
                if unit_valid[i]:
                    lo_acc[i] = min(lo_acc[i], float(mins[i]))
                    hi_acc[i] = max(hi_acc[i], float(maxs[i]))
            found = True
        elif node.type in native_box_types:
            corners = tuple(node.bound_box)
            if not corners or all(tuple(p) == (-1.0, -1.0, -1.0) for p in corners):
                continue
            for c in corners:
                pw = node_mat @ Vector(c)
                for i, u in enumerate(unit_dirs):
                    if unit_valid[i]:
                        v = pw.dot(u)
                        lo_acc[i] = min(lo_acc[i], v)
                        hi_acc[i] = max(hi_acc[i], v)
            found = True

    if not found:
        return [0.0] * len(dirs)
    return [max(0.0, hi_acc[i] - lo_acc[i]) if unit_valid[i] else 0.0 for i in range(len(dirs))]


def scale_world_matrix_3x3(
    s_xyz: list[float],
    custom_dir_world: Vector | None = None,
    frame_world: tuple[Vector, Vector, Vector] | None = None,
) -> Matrix:
    """Construye la parte lineal 3x3 del escalado en espacio mundo."""
    if custom_dir_world is not None:
        u = custom_dir_world.normalized()
        k = float(s_xyz[0]) - 1.0
        return Matrix((
            (1.0 + k * u.x * u.x, k * u.x * u.y, k * u.x * u.z),
            (k * u.y * u.x, 1.0 + k * u.y * u.y, k * u.y * u.z),
            (k * u.z * u.x, k * u.z * u.y, 1.0 + k * u.z * u.z),
        ))
    if frame_world is not None:
        xw, yw, zw = frame_world
        r = Matrix((
            (xw.x, yw.x, zw.x),
            (xw.y, yw.y, zw.y),
            (xw.z, yw.z, zw.z),
        ))
        return r @ Matrix.Diagonal((s_xyz[0], s_xyz[1], s_xyz[2])) @ r.transposed()
    return Matrix.Diagonal((s_xyz[0], s_xyz[1], s_xyz[2]))


def matrix_has_shear(mat: Matrix, tol: float = 1e-4) -> bool:
    """Detecta si las columnas 3x3 de `mat` no son ortogonales (cizalla no representable en `matrix_basis`)."""
    m3 = mat.to_3x3()
    cols = [m3.col[i] for i in range(3)]
    lens = [c.length for c in cols]
    for i, j in ((0, 1), (1, 2), (0, 2)):
        if lens[i] > 1e-7 and lens[j] > 1e-7:
            if abs(cols[i].dot(cols[j]) / (lens[i] * lens[j])) > tol:
                return True
    return False


def scale_local_linear_cols(
    orig_matrix: Matrix,
    s_xyz: list[float],
    custom_dir_world: Vector | None = None,
    frame_world: tuple[Vector, Vector, Vector] | None = None,
    force_world: bool = False,
) -> list[float] | None:
    """Calcula `A^-1 M_w A` en orden column-major para escalado exacto bajo cizalla o ejes personalizados."""
    if not force_world and custom_dir_world is None and frame_world is None:
        return None
    if (
        custom_dir_world is None
        and abs(s_xyz[0] - s_xyz[1]) < 1e-9
        and abs(s_xyz[1] - s_xyz[2]) < 1e-9
        and s_xyz[0] != 0.0
    ):
        return None
    a = orig_matrix.to_3x3()
    m_w = scale_world_matrix_3x3(s_xyz, custom_dir_world, frame_world)
    l_loc = a.inverted_safe() @ m_w @ a
    return [float(l_loc[r][c]) for c in range(3) for r in range(3)]


def tag_all_view3d_redraw(context):
    """Solicita redibujado en todas las vistas 3D de la pantalla actual."""
    screen = getattr(context, "screen", None)
    if screen is not None:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()
    elif getattr(context, "area", None) is not None:
        context.area.tag_redraw()


# =============================================================================
# 11. SKETCH SCALE (`S` inmediato estilo Blender + Herramienta `Sketch Scale`)
# =============================================================================
class SKETCH_OT_scale_selection(bpy.types.Operator):
    """Escala Aristas, Caras o Subgrupos seleccionados (uniforme, eje X/Y/Z, plano Shift+X/Y/Z o diagonal ↓)"""

    bl_idname = "sketch_mode.scale_selection"
    bl_label = "Scale (Escalar)"
    bl_options = {'REGISTER', 'UNDO'}


    pivot: bpy.props.FloatVectorProperty(name="Pivote mundial", subtype='TRANSLATION', unit='LENGTH')
    axis_mode: bpy.props.EnumProperty(name="Ejes", items=[
        ('UNIFORME', "Uniforme", ""), ('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", ""),
        ('XY', "XY", ""), ('XZ', "XZ", ""), ('YZ', "YZ", ""), ('CUSTOM', "Dirección", ""),
    ], options={'SKIP_SAVE'})
    direction: bpy.props.FloatVectorProperty(name="Dirección mundial", default=(1., 0., 0.), options={'SKIP_SAVE'})

    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    factor: bpy.props.FloatProperty(name="Factor", default=1., precision=4, options={'SKIP_SAVE'})

    def execute(self, context):
        if not math.isfinite(self.factor) or 0.0 < abs(self.factor) < 1e-4:
            return {'CANCELLED'}
        return replay_transform(self, context)

    def draw(self, context):
        self.layout.prop(self, "factor")
        self.layout.prop(self, "axis_mode")
        if self.axis_mode == "CUSTOM":
            self.layout.prop(self, "direction")
        self.layout.prop(self, "pivot")

    def _replay(self, context, params):
        self.pivot_world = Vector(self.pivot)
        self.custom_dir_world = Vector(self.direction) if self.axis_mode == "CUSTOM" else None
        raw_frame = params.get("scale_frame")
        if raw_frame is not None:
            if len(raw_frame) != 3:
                raise ValueError("Marco de ejes de escala no válido")
            vecs = [Vector(v) for v in raw_frame]
            if any(not all(map(math.isfinite, v)) or v.length < 1e-7 for v in vecs):
                raise ValueError("Marco de ejes de escala no válido")
            self.scale_frame_world = tuple(v.normalized() for v in vecs)
        else:
            self.scale_frame_world = None
        if (not all(map(math.isfinite, (*self.pivot, *self.direction)))
                or (self.custom_dir_world is not None and self.custom_dir_world.length < 1e-7)):
            raise ValueError("Dirección o pivote de escala no válido")
        if not self._commit_scale(context, self.factor):
            raise ValueError("No se pudo aplicar la escala")

    def _restore_original_state(self, context):
        if getattr(self, "element_mode", False):
            if getattr(self, "element_modified", False):
                KERNEL.restore_context(self.ctx_id, self.orig_blob, self.orig_rev)
                sync_rust_to_blender_mesh(self.target_obj, self.ctx_id)
                self.element_modified = False
            if getattr(self, "auto_selected_temp", False):
                KERNEL.clear_selection(self.ctx_id)
            else:
                KERNEL.restore_selection_snapshot(self.ctx_id, self.orig_sel_faces, self.orig_sel_edges, getattr(self, "orig_sel_verts", []))
        elif getattr(self, "target_obj", None) is not None and self.target_obj.name in bpy.data.objects:
            if getattr(self, "group_mesh_modified", False):
                KERNEL.restore_context(self.ctx_id, self.orig_blob, self.orig_rev)
                sync_rust_to_blender_mesh(self.target_obj, self.ctx_id)
                self.group_mesh_modified = False
            set_object_world_matrix(self.target_obj, self.orig_matrix.copy())
            if context.view_layer is not None:
                context.view_layer.update()

    def _build_scale_vectors(self, factor: float) -> tuple[list[float], list[float] | None]:
        s = float(factor)
        if s == 0.0 and self.axis_mode == "UNIFORME":
            return [1., 1., 0.], None
        if 0.0 < abs(s) < 1e-4:
            s = 1e-4 if s >= 0.0 else -1e-4
        if self.axis_mode == "CUSTOM" and self.custom_dir_world is not None:
            inv_rot = self.orig_matrix.inverted_safe().to_3x3()
            c_loc = (inv_rot @ self.custom_dir_world).normalized()
            return [s, s, s], [float(c_loc.x), float(c_loc.y), float(c_loc.z)]
        if self.axis_mode == "X":
            return [s, 1.0, 1.0], None
        if self.axis_mode == "Y":
            return [1.0, s, 1.0], None
        if self.axis_mode == "Z":
            return [1.0, 1.0, s], None
        if self.axis_mode == "YZ":
            return [1.0, s, s], None
        if self.axis_mode == "XZ":
            return [s, 1.0, s], None
        if self.axis_mode == "XY":
            return [s, s, 1.0], None
        return [s, s, s], None

    def _closed_group_scale_mode(self, factor: float) -> tuple[str, Matrix | None]:
        if factor == 0.0:
            return 'FLATTEN', None
        s_xyz, c_loc = self._build_scale_vectors(factor)
        custom_dir = self.custom_dir_world if (c_loc is not None and self.custom_dir_world is not None) else None
        frame = getattr(self, "scale_frame_world", None)
        m3 = scale_world_matrix_3x3(s_xyz, custom_dir, frame).to_4x4()
        new_mat = Matrix.Translation(self.pivot_world) @ m3 @ Matrix.Translation(-self.pivot_world) @ self.orig_matrix
        if self.target_obj.parent is not None:
            parent_frame = get_effective_world_matrix(self.target_obj.parent) @ self.target_obj.matrix_parent_inverse
            local_desired = parent_frame.inverted_safe() @ new_mat
        else:
            local_desired = new_mat
        if not matrix_has_shear(local_desired):
            return 'MATRIX', new_mat
        can_bake = (
            self.target_obj.data is not None
            and self.target_obj.data.users <= 1
            and not any(not is_sketch_section_plane(ch) for ch in self.target_obj.children)
        )
        return ('BAKE', None) if can_bake else ('BLOCKED', None)

    def _apply_group_matrix_scale(self, context, factor: float):
        s_xyz, c_loc = self._build_scale_vectors(factor)
        piv = self.pivot_world
        custom_dir = self.custom_dir_world if (c_loc is not None and self.custom_dir_world is not None) else None
        m3 = scale_world_matrix_3x3(s_xyz, custom_dir, getattr(self, "scale_frame_world", None)).to_4x4()
        new_mat = Matrix.Translation(piv) @ m3 @ Matrix.Translation(-piv) @ self.orig_matrix
        set_object_world_matrix(self.target_obj, new_mat)
        if context.view_layer is not None:
            context.view_layer.update()

    def _resolve_reference_span(self) -> tuple[float, str, str]:
        frame = getattr(self, "scale_frame_world", None)
        frame_tag = "ejes" if frame is not None else ("local" if self.element_mode else "mundo")
        if self.axis_mode == "CUSTOM" and self.custom_dir_world is not None:
            u = self.custom_dir_world.normalized()
            key = (float(u.x), float(u.y), float(u.z))
            cache = getattr(self, "_custom_span_cache", None)
            if cache is not None and cache[0] == key:
                span = cache[1]
            else:
                span = measure_scale_target_spans(
                    self.target_obj, self.ctx_id, self.element_mode, self.orig_matrix, [u]
                )[0]
                self._custom_span_cache = (key, span)
            return span, "Medida eje", "dirección"
        if self.axis_mode in ("X", "Y", "Z"):
            idx = "XYZ".index(self.axis_mode)
            return self.span_lengths[idx], f"Medida {self.axis_mode}", f"{self.axis_mode} {frame_tag}"
        axes = "XYZ" if self.axis_mode == "UNIFORME" else self.axis_mode
        best = max(axes, key=lambda a: self.span_lengths["XYZ".index(a)])
        span = self.span_lengths["XYZ".index(best)]
        if self.axis_mode == "UNIFORME":
            return span, f"Mayor ({best})", f"mayor -> {best} {frame_tag}"
        return span, f"Mayor {self.axis_mode} ({best})", f"mayor {self.axis_mode} -> {best} {frame_tag}"

    def _reference_parts(self):
        # At factor f the picked vector becomes fixed + f * moving.
        vector = self.reference_end - self.pivot_world
        if self.axis_mode == "UNIFORME":
            return Vector((0.,0.,0.)), vector
        axes, local = self._build_scale_vectors(0.)
        custom = self.custom_dir_world if local is not None else None
        matrix = scale_world_matrix_3x3(axes, custom, self.scale_frame_world)
        if self.element_mode and custom is None and self.scale_frame_world is None:
            basis = self.orig_matrix.to_3x3()
            matrix = basis @ matrix @ basis.inverted_safe()
        fixed = matrix @ vector
        return fixed, vector-fixed

    def _reference_event(self, context, event):
        if quick.pressed(event, 'B'):
            if not self.element_mode:
                set_object_world_matrix(self.target_obj, self.orig_matrix)
            self.typed_buffer = ""
            self.reference_end = None
            self.pick_stage = 1
        if not self.pick_stage or event.type in {'ESC','RIGHTMOUSE'}:
            return False
        self.last_mouse = (event.mouse_region_x, event.mouse_region_y)
        pt = quick.point(context, self.last_mouse, self.pivot_world)
        first = self.pick_stage == 1
        quick.guide(context, pt, "Escala · Elige el origen" if first else "Escala · Elige la referencia",
                    None if first else self.pivot_world)
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if first:
                self.pivot_world = pt
                self.pick_stage = 2
            elif (pt-self.pivot_world).length > 1e-6:
                self.reference_end = pt
                self.pick_stage = 0
                self._refresh_scale(context, *self.last_mouse)
            else:
                self.report({'INFO'}, "Elige un segundo punto distinto del origen")
        return True

    def _refresh_scale(self, context, mx: float, my: float):
        set_overlay_cursor(context, mx, my, tool_key="SCALE", badge="")
        radial = Vector((mx,my)) - self.pivot_px
        factor = radial.length / self.init_dist_px
        if self.initial_radial.length < 2.:
            factor = 1. + radial.length / 100.
        elif radial.dot(self.initial_radial) < 0:
            factor = -factor
        factor = math.copysign(max(.0001, min(1e8, abs(factor))), factor)
        explicit_unit = has_explicit_vcb_unit(self.typed_buffer)
        unreachable = False
        if self.reference_end is not None:
            fixed, moving = self._reference_parts()
            self.ref_span_world = (self.reference_end-self.pivot_world).length
            dim_pill, dim_hdr = "Referencia", "dos puntos"
            if not self.typed_buffer:
                dest = quick.point(context, (mx,my), self.reference_end)
                value = quick.factor_for_length(fixed, moving, (dest-self.pivot_world).length)
                unreachable = value is None or not .0001 <= abs(value) <= 1e8
                factor = 1. if unreachable else value
        else:
            self.ref_span_world, dim_pill, dim_hdr = self._resolve_reference_span()
        typed = parse_scale_or_length_vcb(self.typed_buffer, self.ref_span_world)
        if self.reference_end is not None and explicit_unit and typed is not None:
            typed = quick.factor_for_length(fixed, moving, typed*self.ref_span_world)
            if typed is not None and not 1e-4 <= abs(typed) <= 1e8:
                typed = None
        OVERLAY_STATE.measure_error = ""
        if unreachable or (self.typed_buffer and typed is None):
            OVERLAY_STATE.measure_error = (
                "Distancia incompatible con la referencia" if unreachable else
                "Sin extensión en este eje"
                if explicit_unit and self.ref_span_world <= 1e-6
                else "Revisa la escala"
            )
            OVERLAY_STATE.typed_prompt = dim_pill if explicit_unit else "Factor Escala"
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            OVERLAY_STATE.extra_3d_batches = []
            OVERLAY_STATE.current_pt = None
            if not self.element_mode:
                set_object_world_matrix(self.target_obj, self.orig_matrix)
            if context.area is not None:
                context.area.header_text_set(
                    f"Escalar [{self.axis_mode}] | Ref {dim_hdr}: {self.ref_span_world:.3f} m | "
                    f"{OVERLAY_STATE.measure_error}: {self.typed_buffer}_"
                )
            tag_all_view3d_redraw(context)
            return
        if typed is not None and math.isfinite(typed) and (typed == 0. or 1e-4 <= abs(typed) <= 1e8):
            factor = typed
        self.current_factor = factor
        size = abs(factor) * self.ref_span_world
        if self.reference_end is not None:
            size = (fixed + moving * factor).length
        if explicit_unit:
            OVERLAY_STATE.measurement = (dim_pill, f"{size:.4f} m")
            OVERLAY_STATE.typed_prompt = dim_pill
        else:
            live_txt = (
                f"{factor:.4f}× · {dim_pill} {size:.3f} m"
                if self.ref_span_world > 1e-6
                else f"{factor:.4f}×"
            )
            OVERLAY_STATE.measurement = ("Escala", live_txt)
            OVERLAY_STATE.typed_prompt = "Factor Escala"

        s_xyz, c_loc = self._build_scale_vectors(factor)
        custom_dir = self.custom_dir_world if (c_loc is not None and self.custom_dir_world is not None) else None
        frame = getattr(self, "scale_frame_world", None)
        batches = [
            (
                build_dashed_3d_segments(
                    self.pivot_world,
                    view3d_utils.region_2d_to_location_3d(context.region, context.region_data, (mx, my), self.pivot_world),
                ),
                (0.92, 0.92, 0.96, 0.8),
                1.5,
            )
        ]

        if self.reference_end is not None:
            batches.append(([self.pivot_world, self.reference_end], quick.BLUE, 2.))
            batches.append(([self.pivot_world, self.pivot_world + fixed + moving*factor],
                            (1., .62, .1, .95), 2.5))
        shown_axis = "Z" if factor == 0. and self.axis_mode == "UNIFORME" else self.axis_mode
        if shown_axis in ("X", "Y", "Z"):
            ax_code = {"X": 1, "Y": 2, "Z": 3}[shown_axis]
            if frame is not None:
                ax_v = frame[ax_code - 1]
            else:
                ax_v = Vector((1.0 if ax_code == 1 else 0.0, 1.0 if ax_code == 2 else 0.0, 1.0 if ax_code == 3 else 0.0))
                if self.element_mode or factor == 0.:
                    ax_v = (self.orig_matrix.to_3x3() @ ax_v).normalized()
            batches.append(([self.pivot_world - ax_v * 8.0, self.pivot_world + ax_v * 8.0], AXIS_COLORS[ax_code], 2.0))
        elif self.axis_mode == "CUSTOM" and self.custom_dir_world is not None:
            u = self.custom_dir_world.normalized()
            batches.append(([self.pivot_world - u * 8.0, self.pivot_world + u * 8.0], AXIS_COLORS[4], 2.2))

        if self.element_mode:
            piv_loc = self.orig_matrix.inverted_safe() @ self.pivot_world
            linear_cols = scale_local_linear_cols(self.orig_matrix, s_xyz, custom_dir, frame, force_world=False)
            pts_loc = KERNEL.preview_scale_selection(
                self.ctx_id,
                [float(piv_loc.x), float(piv_loc.y), float(piv_loc.z)],
                s_xyz,
                c_loc,
                whole=False,
                linear_local=linear_cols,
            )
            if len(pts_loc) >= 2:
                pts_w = [self.orig_matrix @ Vector(p) for p in pts_loc]
                batches.append((pts_w, (0.18, 0.92, 0.98, 0.98), 2.8))
        else:
            mode, new_mat = self._closed_group_scale_mode(factor)
            if mode == 'BLOCKED':
                set_object_world_matrix(self.target_obj, self.orig_matrix)
                OVERLAY_STATE.measure_error = "Usa escala uniforme, entra o Haz único"
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                OVERLAY_STATE.extra_3d_batches = []
                OVERLAY_STATE.current_pt = None
                if context.area is not None:
                    context.area.header_text_set(
                        f"Escalar [{shown_axis}] | Ref {dim_hdr}: {self.ref_span_world:.3f} m | "
                        f"{OVERLAY_STATE.measure_error}"
                    )
                tag_all_view3d_redraw(context)
                return
            if mode in ('FLATTEN', 'BAKE'):
                set_object_world_matrix(self.target_obj, self.orig_matrix)
                piv_loc = self.orig_matrix.inverted_safe() @ self.pivot_world
                linear_cols = scale_local_linear_cols(
                    self.orig_matrix, s_xyz, custom_dir, frame, force_world=(mode == 'BAKE')
                )
                pts_loc = KERNEL.preview_scale_selection(
                    self.ctx_id,
                    [float(piv_loc.x), float(piv_loc.y), float(piv_loc.z)],
                    s_xyz,
                    c_loc,
                    whole=True,
                    linear_local=linear_cols,
                )
                if len(pts_loc) >= 2:
                    pts_w = [self.orig_matrix @ Vector(p) for p in pts_loc]
                    batches.append((pts_w, (0.18, 0.92, 0.98, 0.98), 2.8))
            else:
                set_object_world_matrix(self.target_obj, new_mat)
                if context.view_layer is not None:
                    context.view_layer.update()

        OVERLAY_STATE.hover_visible = False
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = self.pivot_world.copy()
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.extra_3d_batches = batches

        if context.area is not None:
            f_txt = f"{self.typed_buffer}_" if self.typed_buffer else f"{factor:.4f}x"
            context.area.header_text_set(
                f"Escalar [{shown_axis}] | Ref {dim_hdr}: {self.ref_span_world:.3f} m | {f_txt} | "
                f"B Referencia · XYZ Eje · Shift+XYZ Plano · ↓ Dirección · 0 Aplanar"
            )
        tag_all_view3d_redraw(context)

    def _commit_scale(self, context, factor: float) -> bool:
        if not math.isfinite(factor) or 0.0 < abs(factor) < 1e-4:
            return False
        self.factor = factor
        self.pivot = self.pivot_world
        if self.custom_dir_world is not None:
            self.direction = self.custom_dir_world
        s_xyz, c_loc = self._build_scale_vectors(factor)
        custom_dir = self.custom_dir_world if (c_loc is not None and self.custom_dir_world is not None) else None
        frame = getattr(self, "scale_frame_world", None)
        if self.element_mode:
            linear_cols = scale_local_linear_cols(self.orig_matrix, s_xyz, custom_dir, frame, force_world=False)
            piv_loc = self.orig_matrix.inverted_safe() @ self.pivot_world
            try:
                KERNEL.apply_scale_selection(
                    self.ctx_id,
                    [float(piv_loc.x), float(piv_loc.y), float(piv_loc.z)],
                    s_xyz,
                    c_loc,
                    linear_local=linear_cols,
                )
            except ValueError as err:
                self.report({'WARNING'}, str(err))
                return False
            sync_rust_to_blender_mesh(self.target_obj, self.ctx_id)
            self.element_modified = True
            return True

        mode, new_mat = self._closed_group_scale_mode(factor)
        if mode == 'FLATTEN':
            pivot = self.orig_matrix.inverted_safe() @ self.pivot_world
            linear_cols = scale_local_linear_cols(self.orig_matrix, s_xyz, custom_dir, frame, force_world=False)
            return flatten_group(self, context, pivot, s_xyz, c_loc, linear=linear_cols)
        if mode == 'BAKE':
            pivot = self.orig_matrix.inverted_safe() @ self.pivot_world
            linear_cols = scale_local_linear_cols(self.orig_matrix, s_xyz, custom_dir, frame, force_world=True)
            return bake_group_scale(self, context, pivot, s_xyz, c_loc, linear=linear_cols)
        if mode == 'BLOCKED':
            set_object_world_matrix(self.target_obj, self.orig_matrix)
            self.report(
                {'WARNING'},
                "Un grupo girado con hijos o instancias no admite escala no uniforme en eje oblicuo. Usa escala uniforme, entra al grupo o usa Hacer único.",
            )
            return False
        set_object_world_matrix(self.target_obj, new_mat)
        if context.view_layer is not None:
            context.view_layer.update()
        return True

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}

        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        edit_obj = get_editing_context_object(context)
        self.element_mode = False
        self.auto_selected_temp = False
        self.element_modified = False
        self.group_mesh_modified = False
        self.ctx_id = 0
        target = None

        editable_cands = _find_editable_sketch_targets(context)
        act = context.active_object
        for cand in editable_cands:
            cid = ensure_sketch_context(cand)
            f_cnt, e_cnt = KERNEL.selection_counts(cid)
            if f_cnt > 0 or e_cnt > 0 or KERNEL.get_selected_vertices(cid):
                self.element_mode = True
                target = cand
                self.ctx_id = int(cid)
                break

        if target is None and edit_obj and context.scene.sketch_snaps.edit_vertices:
            self.report({'INFO'}, "Selecciona los vértices que quieres escalar")
            return {'CANCELLED'}
        if target is None and is_sketch_group(act) and act != edit_obj and act.parent == edit_obj and act.select_get():
            target = act
            self.element_mode = False

        if target is None:
            hit_grp, grp_t = _pick_level_child_group(context, mx, my, edit_obj)
            region, rv3d = context.region, context.region_data
            origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
            direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my)).normalized()
            orig_arr = [float(origin.x), float(origin.y), float(origin.z)]
            dir_arr = [float(direction.x), float(direction.y), float(direction.z)]
            vp_cols = _mat4_to_cols_array(rv3d.perspective_matrix)
            vp_size = [float(region.width), float(region.height)]

            elem_hit = None
            elem_t = float('inf')
            for cand in editable_cands:
                cid = ensure_sketch_context(cand)
                mat_cols = _mat4_to_cols_array(get_effective_world_matrix(cand))
                k, eid = KERNEL.pick_element_at(int(cid), orig_arr, dir_arr, vp_cols, mat_cols, vp_size, [mx, my], 12.0, context.scene.sketch_snaps.edit_hidden)
                if k in ("EDGE", "FACE"):
                    pf = KERNEL.pick_face(int(cid), orig_arr, dir_arr, mat_cols)
                    t_c = (
                        max((Vector(pf.hit_world) - origin).dot(direction), 1e-4)
                        if pf is not None
                        else max((get_effective_world_matrix(cand).translation - origin).dot(direction), 1e-4)
                    )
                    if t_c < elem_t:
                        elem_t = t_c
                        elem_hit = (cand, int(cid), k, int(eid))

            if hit_grp is not None and (elem_hit is None or grp_t <= elem_t + 1e-3):
                target = hit_grp
            elif elem_hit is not None:
                cand_obj, cid, k, eid = elem_hit
                KERNEL.clear_all_selections()
                KERNEL.select_at_click(cid, k, eid, 1, False, None, context.scene.sketch_snaps.edit_hidden)
                self.element_mode = True
                self.auto_selected_temp = True
                target = cand_obj
                self.ctx_id = cid

        if not is_sketch_object(target):
            self.report({'INFO'}, "Selecciona caras, aristas o un Subgrupo primero para Escalar (S)")
            return {'CANCELLED'}

        if not self.element_mode and is_sketch_group_locked(target):
            self.report({'WARNING'}, "El grupo está bloqueado")
            return {'CANCELLED'}
        self.target_obj = target
        if self.element_mode:
            if bool(target.get("sketch_axes_custom", False)):
                _ow, xw, yw, zw, _ = get_working_axes_world(context, target)
                self.scale_frame_world = (xw, yw, zw)
            else:
                self.scale_frame_world = None
        else:
            axis_owner = edit_obj if edit_obj is not None else context.scene
            if axis_owner is not None and bool(axis_owner.get("sketch_axes_custom", False)):
                _ow, xw, yw, zw, _ = get_working_axes_world(context, edit_obj)
                self.scale_frame_world = (xw, yw, zw)
            else:
                self.scale_frame_world = None
        self.operation_source = capture_transform(
            target,
            self.element_mode,
            self.auto_selected_temp,
            operator=self,
            scale_frame=([list(v) for v in self.scale_frame_world] if self.scale_frame_world is not None else None),
        )
        self.orig_matrix = get_effective_world_matrix(target)

        if self.element_mode:
            cent = KERNEL.selection_centroid(self.ctx_id)
            self.pivot_world = self.orig_matrix @ Vector(cent if cent is not None else (0.0, 0.0, 0.0))
        else:
            b_loc = compute_hierarchy_local_bounds(target)
            if b_loc is not None:
                self.pivot_world = self.orig_matrix @ ((b_loc[0] + b_loc[1]) * 0.5)
            else:
                self.pivot_world = self.orig_matrix.translation.copy()

        bounds = KERNEL.selection_bounds(self.ctx_id) if self.element_mode else b_loc
        span = Vector(bounds[1]) - Vector(bounds[0]) if bounds else Vector((0., 0., 0.))
        basis = self.orig_matrix.to_3x3()
        self.span_vectors = [basis.col[i] * span[i] for i in range(3)]
        if self.scale_frame_world is not None:
            self.span_lengths = measure_scale_target_spans(
                target, self.ctx_id, self.element_mode, self.orig_matrix, self.scale_frame_world
            )
        elif self.element_mode:
            self.span_lengths = [v.length for v in self.span_vectors]
        else:
            self.span_lengths = measure_scale_target_spans(
                target,
                self.ctx_id,
                False,
                self.orig_matrix,
                (Vector((1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0)), Vector((0.0, 0.0, 1.0))),
            )
        self._custom_span_cache = None
        p2d = view3d_utils.location_3d_to_region_2d(context.region, context.region_data, self.pivot_world)
        self.pivot_px = Vector((p2d.x, p2d.y)) if p2d is not None else Vector((mx - 80.0, my))
        self.initial_radial = Vector((mx,my)) - self.pivot_px
        self.init_dist_px = max(self.initial_radial.length, 1.)
        self.reference_end = None
        self.pick_stage = 0
        self.current_factor = 1.0
        self.axis_mode = "UNIFORME"
        self.custom_dir_world = None
        self.typed_buffer = ""
        self.last_mouse = (mx, my)

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        self._refresh_scale(context, mx, my)
        context.window_manager.modal_handler_add(self)
        tag_all_view3d_redraw(context)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            OVERLAY_STATE.track_measurement(context, event)
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS or (event.alt and event.type == 'Z'):
            return {'PASS_THROUGH'}

        if self._reference_event(context, event):
            return quick.RUN

        if event.value == 'PRESS' and event.type in {'X', 'Y', 'Z'} and not (event.ctrl or event.alt):
            if event.shift:
                plane_map = {'X': 'YZ', 'Y': 'XZ', 'Z': 'XY'}
                target_m = plane_map[event.type]
            else:
                target_m = event.type
            self.axis_mode = "UNIFORME" if self.axis_mode == target_m else target_m
            self._refresh_scale(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'DOWN_ARROW':
            if self.axis_mode == "CUSTOM":
                self.axis_mode = "UNIFORME"
                self.custom_dir_world = None
            else:
                snap = solve_viewport_snap(context, *self.last_mouse)
                _ax, cdir = compute_direction_lock_from_state(snap, self.pivot_world, None)
                if cdir is not None:
                    self.axis_mode = "CUSTOM"
                    self.custom_dir_world = cdir
            self._refresh_scale(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and (
            event.type in DIGIT_KEY_MAP
            or event.type == 'COMMA'
            or (event.type in SCALE_UNIT_KEY_MAP and self.typed_buffer)
        ):
            if event.type in SCALE_UNIT_KEY_MAP:
                ch = SCALE_UNIT_KEY_MAP[event.type]
            else:
                ch = '.' if event.type == 'COMMA' else DIGIT_KEY_MAP[event.type]
            if ch == '-' and self.typed_buffer:
                return {'RUNNING_MODAL'}
            self.typed_buffer += ch
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            self._refresh_scale(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'BACK_SPACE':
            if self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                self._refresh_scale(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'}:
            if not OVERLAY_STATE.measure_error and self._commit_scale(context, self.current_factor):
                self._cleanup(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh_scale(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh_scale(context, *self.last_mouse)
            if not OVERLAY_STATE.measure_error and self._commit_scale(context, self.current_factor):
                self._cleanup(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._restore_original_state(context)
            self._cleanup(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._restore_original_state(context)
        self._cleanup(context)

    def _cleanup(self, context):
        if getattr(self, "auto_selected_temp", False) and getattr(self, "ctx_id", 0) > 0:
            KERNEL.clear_selection(self.ctx_id)
        save_edit_history(context)
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
        tag_all_view3d_redraw(context)


# =============================================================================
# 13. SKETCH SCALE CAGE 27 GRIPS (Jaula 3D Amarilla estilo SketchUp en Shift+S / Herramienta T)
# =============================================================================
def resolve_scale_cage_target(context):
    """Determina qué selección o subgrupo envuelve la Jaula de Escala de 27 puntos:
    Devuelve `(target_obj, ctx_id, is_element_mode, auto_select_all, min_loc, max_loc)` o `None`.
    """
    edit_obj = get_editing_context_object(context)
    act = getattr(context, "active_object", None)

    if edit_obj is not None:
        cid = ensure_sketch_context(edit_obj)
        f_cnt, e_cnt = KERNEL.selection_counts(cid)
        if f_cnt > 0 or e_cnt > 0 or KERNEL.get_selected_vertices(cid):
            b = KERNEL.selection_bounds(cid)
            if b is not None:
                return edit_obj, int(cid), True, False, Vector(b[0]), Vector(b[1])

        if context.scene.sketch_snaps.edit_vertices:
            return None
        if is_sketch_group(act) and act != edit_obj and act.parent == edit_obj and act.select_get():
            b_grp = compute_hierarchy_local_bounds(act)
            if b_grp is not None:
                return act, ensure_sketch_context(act), False, False, b_grp[0].copy(), b_grp[1].copy()

        # Sin selección explícita: envolver toda la geometría del grupo abierto para mostrar los 27 Grips de inmediato
        b_all = KERNEL.context_bounds(cid)
        if b_all is not None:
            return edit_obj, int(cid), True, True, Vector(b_all[0]), Vector(b_all[1])

    if is_sketch_group(act) and act.select_get():
        b_root = compute_hierarchy_local_bounds(act)
        if b_root is not None:
            return act, ensure_sketch_context(act), False, False, b_root[0].copy(), b_root[1].copy()

    return None


def enumerate_scale_cage_grips(min_loc: Vector, max_loc: Vector) -> list[tuple[tuple[int, int, int], Vector]]:
    """Genera los hasta 26 Grips exteriores `(gx, gy, gz)` adaptándose automáticamente a 3D (26), 2D (8) o 1D (2)."""
    span = max_loc - min_loc
    center = (min_loc + max_loc) * 0.5
    half = span * 0.5
    xs = (-1, 0, 1) if span.x > 1e-4 else (0,)
    ys = (-1, 0, 1) if span.y > 1e-4 else (0,)
    zs = (-1, 0, 1) if span.z > 1e-4 else (0,)

    grips = []
    for gx in xs:
        for gy in ys:
            for gz in zs:
                if gx == 0 and gy == 0 and gz == 0:
                    continue
                p_loc = Vector((center.x + gx * half.x, center.y + gy * half.y, center.z + gz * half.z))
                grips.append(((gx, gy, gz), p_loc))
    return grips


def build_local_aabb_wire_pairs_world(mat_world: Matrix, min_loc: Vector, max_loc: Vector) -> list[Vector]:
    c = [
        mat_world @ Vector((min_loc.x, min_loc.y, min_loc.z)),
        mat_world @ Vector((max_loc.x, min_loc.y, min_loc.z)),
        mat_world @ Vector((max_loc.x, max_loc.y, min_loc.z)),
        mat_world @ Vector((min_loc.x, max_loc.y, min_loc.z)),
        mat_world @ Vector((min_loc.x, min_loc.y, max_loc.z)),
        mat_world @ Vector((max_loc.x, min_loc.y, max_loc.z)),
        mat_world @ Vector((max_loc.x, max_loc.y, max_loc.z)),
        mat_world @ Vector((min_loc.x, max_loc.y, max_loc.z)),
    ]
    edge_indices = (
        (0, 1), (1, 2), (2, 3), (3, 0),
        (4, 5), (5, 6), (6, 7), (7, 4),
        (0, 4), (1, 5), (2, 6), (3, 7),
    )
    lines = []
    for a, b in edge_indices:
        if (c[a] - c[b]).length > 1e-5:
            lines.append(c[a])
            lines.append(c[b])
    return lines


def pick_scale_cage_grip(
    context,
    mat_world: Matrix,
    grips_local: list[tuple[tuple[int, int, int], Vector]],
    mx: float,
    my: float,
    tol_px: float = 16.0,
) -> tuple[int, int, int] | None:
    region, rv3d = context.region, context.region_data
    if region is None or rv3d is None:
        return None
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my)).normalized()
    best_g = None
    best_d = tol_px + 1e-3
    best_depth = float('inf')

    for g_code, p_loc in grips_local:
        pw = mat_world @ p_loc
        p2d = view3d_utils.location_3d_to_region_2d(region, rv3d, pw)
        if p2d is None:
            continue
        d_px = math.hypot(p2d.x - mx, p2d.y - my)
        if d_px <= tol_px:
            depth = (pw - origin).dot(direction)
            if d_px < best_d - 1.5 or (abs(d_px - best_d) <= 1.5 and depth < best_depth):
                best_d = d_px
                best_depth = depth
                best_g = g_code
    return best_g


def build_scale_cage_hover_overlay(context, mx: float, my: float, ctrl: bool = False):
    """Renderiza en pre-clic la Jaula Amarilla 3D + los 26 Grips Verdes + resaltado del Grip y Pivote opuesto."""
    OVERLAY_STATE.hover_visible = False
    OVERLAY_STATE.start_pt = None
    OVERLAY_STATE.current_pt = None
    info = resolve_scale_cage_target(context)
    if info is None:
        OVERLAY_STATE.extra_3d_batches = []
        OVERLAY_STATE.extra_2d_markers = []
        return

    target_obj, _cid, _is_elem, _auto_all, min_loc, max_loc = info
    mat_w = get_effective_world_matrix(target_obj)
    grips = enumerate_scale_cage_grips(min_loc, max_loc)
    hovered_g = pick_scale_cage_grip(context, mat_w, grips, mx, my, tol_px=16.0)

    cage_lines = build_local_aabb_wire_pairs_world(mat_w, min_loc, max_loc)
    batches = [(cage_lines, (1.0, 0.86, 0.14, 0.95), 2.2)] if cage_lines else []

    center_loc = (min_loc + max_loc) * 0.5
    half_loc = (max_loc - min_loc) * 0.5
    markers = []

    opp_g = (-hovered_g[0], -hovered_g[1], -hovered_g[2]) if hovered_g is not None else None
    if hovered_g is not None:
        g_pt_w = mat_w @ Vector((
            center_loc.x + hovered_g[0] * half_loc.x,
            center_loc.y + hovered_g[1] * half_loc.y,
            center_loc.z + hovered_g[2] * half_loc.z,
        ))
        piv_loc = center_loc if ctrl else Vector((
            center_loc.x + opp_g[0] * half_loc.x,
            center_loc.y + opp_g[1] * half_loc.y,
            center_loc.z + opp_g[2] * half_loc.z,
        ))
        piv_w = mat_w @ piv_loc
        batches.append((build_dashed_3d_segments(piv_w, g_pt_w), (1.0, 0.35, 0.20, 0.92), 2.0))

    for g_code, p_loc in grips:
        pw = mat_w @ p_loc
        if g_code == hovered_g:
            markers.append((pw, "SQUARE", (1.0, 0.22, 0.18, 1.0), 7.6))
        elif not ctrl and g_code == opp_g:
            markers.append((pw, "SQUARE", (1.0, 0.90, 0.18, 1.0), 6.4))
        else:
            markers.append((pw, "SQUARE", (0.16, 0.92, 0.30, 0.96), 5.4))

    if ctrl:
        markers.append((mat_w @ center_loc, "DIAMOND", (1.0, 0.90, 0.18, 1.0), 7.2))

    OVERLAY_STATE.extra_3d_batches = batches
    OVERLAY_STATE.extra_2d_markers = markers


class SKETCH_OT_scale_cage(bpy.types.Operator):
    """Jaula de Escala 3D de 27 Grips estilo SketchUp (Shift+S): esquinas uniformes, caras axiales, Ctrl centro, -1 espejo y medidas con unidades"""

    bl_idname = "sketch_mode.scale_cage"
    bl_label = "Scale Cage (27 Grips)"
    bl_options = {'REGISTER', 'UNDO'}


    center_pivot: bpy.props.BoolProperty(name="Desde el centro", options={'SKIP_SAVE'})
    shift_held: bpy.props.BoolProperty(name="Escala uniforme", options={'SKIP_SAVE'})

    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    factor: bpy.props.FloatProperty(name="Factor", default=1., precision=4, options={'SKIP_SAVE'})

    def execute(self, context):
        if not math.isfinite(self.factor) or 0.0 < abs(self.factor) < 1e-4:
            return {'CANCELLED'}
        return replay_transform(self, context)

    def draw(self, context):
        if self.operation_source:
            self.layout.prop(self, "factor")
            self.layout.prop(self, "center_pivot")
            self.layout.prop(self, "shift_held")

    def _replay(self, context, params):
        self.center_loc = Vector(params["center"])
        self.half_loc = Vector(params["half"])
        self.grip_code = tuple(params["grip"])
        if not self._commit_cage_scale(context, self.factor):
            raise ValueError("No se pudo aplicar la escala de la jaula")

    def _restore_original_state(self, context):
        if self.element_mode:
            if self.element_modified:
                KERNEL.restore_context(self.ctx_id, self.orig_blob, self.orig_rev)
                KERNEL.restore_selection_snapshot(self.ctx_id, self.orig_sel_faces, self.orig_sel_edges, getattr(self, "orig_sel_verts", []))
                sync_rust_to_blender_mesh(self.target_obj, self.ctx_id)
                self.element_modified = False
            if self.auto_selected_temp:
                KERNEL.clear_selection(self.ctx_id)
        elif getattr(self, "target_obj", None) is not None:
            if getattr(self, "group_mesh_modified", False):
                KERNEL.restore_context(self.ctx_id, self.orig_blob, self.orig_rev)
                sync_rust_to_blender_mesh(self.target_obj, self.ctx_id)
                self.group_mesh_modified = False
            set_object_world_matrix(self.target_obj, self.orig_matrix)
            if context.view_layer is not None:
                context.view_layer.update()

    def _pivot_and_grip_local(self, center_pivot: bool) -> tuple[Vector, Vector]:
        gx, gy, gz = self.grip_code
        g_loc = Vector((
            self.center_loc.x + gx * self.half_loc.x,
            self.center_loc.y + gy * self.half_loc.y,
            self.center_loc.z + gz * self.half_loc.z,
        ))
        if center_pivot:
            piv_loc = self.center_loc.copy()
        else:
            piv_loc = Vector((
                self.center_loc.x - gx * self.half_loc.x,
                self.center_loc.y - gy * self.half_loc.y,
                self.center_loc.z - gz * self.half_loc.z,
            ))
        return piv_loc, g_loc

    def _build_grip_scale_xyz(self, factor: float, shift_toggle: bool) -> list[float]:
        gx, gy, gz = self.grip_code
        n_active = (1 if gx != 0 else 0) + (1 if gy != 0 else 0) + (1 if gz != 0 else 0)
        s = float(factor)
        if s == 0.0 and (n_active == 3 or shift_toggle):
            return [1., 1., 0.]
        if 0.0 < abs(s) < 0.005:
            s = -0.005 if s < 0 else 0.005

        # Esquinas (3 ejes): Uniforme 3D por defecto; Shift permite deformar solo ejes activos
        if n_active == 3:
            return [s, s, s]
        # Centros de cara (1 eje): Axial 1D por defecto; Shift fuerza Uniforme 3D!
        if n_active == 1:
            if shift_toggle:
                return [s, s, s]
            return [
                s if gx != 0 else 1.0,
                s if gy != 0 else 1.0,
                s if gz != 0 else 1.0,
            ]
        # Centros de arista (2 ejes): Planar 2D proporcional por defecto; Shift fuerza Uniforme 3D!
        if shift_toggle:
            return [s, s, s]
        return [
            s if gx != 0 else 1.0,
            s if gy != 0 else 1.0,
            s if gz != 0 else 1.0,
        ]

    def _scaled_aabb_corners_world(self, piv_loc: Vector, s_xyz: list[float]) -> list[Vector]:
        sx, sy, sz = s_xyz
        mn = Vector((
            piv_loc.x + (self.min_loc.x - piv_loc.x) * sx,
            piv_loc.y + (self.min_loc.y - piv_loc.y) * sy,
            piv_loc.z + (self.min_loc.z - piv_loc.z) * sz,
        ))
        mx = Vector((
            piv_loc.x + (self.max_loc.x - piv_loc.x) * sx,
            piv_loc.y + (self.max_loc.y - piv_loc.y) * sy,
            piv_loc.z + (self.max_loc.z - piv_loc.z) * sz,
        ))
        lo = Vector((min(mn.x, mx.x), min(mn.y, mx.y), min(mn.z, mx.z)))
        hi = Vector((max(mn.x, mx.x), max(mn.y, mx.y), max(mn.z, mx.z)))
        return build_local_aabb_wire_pairs_world(self.orig_matrix, lo, hi)

    def _apply_group_live_preview(self, context, piv_loc: Vector, s_xyz: list[float]):
        piv_w = self.orig_matrix @ piv_loc
        m_loc = Matrix.Diagonal((s_xyz[0], s_xyz[1], s_xyz[2], 1.0))
        new_mat = self.orig_matrix @ Matrix.Translation(piv_loc) @ m_loc @ Matrix.Translation(-piv_loc)
        set_object_world_matrix(self.target_obj, new_mat)
        if context.view_layer is not None:
            context.view_layer.update()
        return piv_w

    def _cage_dimension_label(self) -> str:
        gx, gy, gz = self.grip_code
        axes = "".join(name for flag, name in ((gx, "X"), (gy, "Y"), (gz, "Z")) if flag)
        if len(axes) == 3:
            return "Diag. 3D"
        suffix = " (unif.)" if self.shift_held else ""
        if len(axes) == 1:
            return f"Lado {axes}{suffix}"
        return f"Diag. {axes}{suffix}"

    def _refresh_drag(self, context, mx: float, my: float):
        piv_loc, g_loc = self._pivot_and_grip_local(self.center_pivot)
        piv_w = self.orig_matrix @ piv_loc
        g_w = self.orig_matrix @ g_loc
        handle_w = g_w - piv_w
        handle_len_w = handle_w.length
        if handle_len_w <= 1e-6:
            return
        axis_dir_w = handle_w / handle_len_w
        self.ref_span_world = handle_len_w * (2.0 if self.center_pivot else 1.0)
        dim_label = self._cage_dimension_label()
        explicit_unit = has_explicit_vcb_unit(self.typed_buffer)

        snap = solve_viewport_snap(
            context,
            mx,
            my,
            start_pt=piv_w,
            locked_axis=4,
            custom_axis_dir=axis_dir_w,
        )
        pt = update_overlay_from_snap(
            snap,
            start_pt=piv_w,
            axis_locked=True,
            typed_buffer=self.typed_buffer,
            typed_prompt=dim_label if explicit_unit else "Escala / -1 / Medida (m,cm,mm)",
            custom_axis_vec=axis_dir_w,
            locked_axis_code=4,
        )
        if pt is None:
            view_dir = view3d_utils.region_2d_to_vector_3d(context.region, context.region_data, (mx, my)).normalized()
            pt_sky = intersect_ray_plane(context, mx, my, piv_w, view_dir)
            pt = (piv_w + axis_dir_w * (pt_sky - piv_w).dot(axis_dir_w)) if pt_sky is not None else g_w

        proj_dist = (pt - piv_w).dot(axis_dir_w)
        factor = proj_dist / handle_len_w
        if abs(factor - (-1.0)) <= 0.045:
            factor = -1.0
        elif abs(factor - 1.0) <= 0.025 and (snap is None or snap.snap_kind in ("NONE", "AXIS")):
            factor = 1.0
        if abs(factor) < 0.01:
            factor = -0.01 if factor < 0.0 else 0.01
        typed = parse_scale_or_length_vcb(self.typed_buffer, getattr(self, "ref_span_world", 1.0))
        OVERLAY_STATE.measure_error = ""
        if self.typed_buffer and typed is None:
            OVERLAY_STATE.measure_error = (
                "Sin extensión en este tirador"
                if explicit_unit and self.ref_span_world <= 1e-6
                else "Revisa la escala"
            )
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            OVERLAY_STATE.extra_3d_batches = []
            OVERLAY_STATE.current_pt = None
            if not self.element_mode:
                set_object_world_matrix(self.target_obj, self.orig_matrix)
            if context.area is not None:
                context.area.header_text_set(
                    f"Jaula Escala [{dim_label}] | Ref: {self.ref_span_world:.3f} m | "
                    f"{OVERLAY_STATE.measure_error}: {self.typed_buffer}_"
                )
            tag_all_view3d_redraw(context)
            return
        if typed is not None and math.isfinite(typed) and (typed == 0. or 1e-4 <= abs(typed) <= 1e8):
            factor = typed
        self.current_factor = factor

        s_xyz = self._build_grip_scale_xyz(factor, self.shift_held)
        cage_lines = self._scaled_aabb_corners_world(piv_loc, s_xyz)
        batches = [(cage_lines, (1.0, 0.86, 0.14, 0.95), 2.2)] if cage_lines else []

        if self.element_mode or factor == 0.:
            if not self.element_mode:
                set_object_world_matrix(self.target_obj, self.orig_matrix)
            pts_loc = KERNEL.preview_scale_selection(
                self.ctx_id,
                [float(piv_loc.x), float(piv_loc.y), float(piv_loc.z)],
                s_xyz,
                None,
                whole=not self.element_mode,
            )
            if len(pts_loc) >= 2:
                batches.append(([self.orig_matrix @ Vector(p) for p in pts_loc], (0.18, 0.92, 0.98, 0.98), 2.8))
        else:
            self._apply_group_live_preview(context, piv_loc, s_xyz)

        active_g_w = self.orig_matrix @ (piv_loc + Vector(tuple((g_loc[i] - piv_loc[i]) * s_xyz[i] for i in range(3))))
        if explicit_unit:
            OVERLAY_STATE.measurement = (dim_label, f"{abs(factor) * self.ref_span_world:.4f} m")
            OVERLAY_STATE.typed_prompt = dim_label
        else:
            OVERLAY_STATE.measurement = ("Escala", f"{factor:.4f}× · {dim_label} {abs(factor) * self.ref_span_world:.3f} m")
            OVERLAY_STATE.typed_prompt = "Escala / -1 / Medida (m,cm,mm)"
        markers = [
            (piv_w, "DIAMOND" if self.center_pivot else "SQUARE", (1.0, 0.90, 0.18, 1.0), 7.0),
            (active_g_w, "SQUARE", (1.0, 0.22, 0.18, 1.0), 7.6),
        ]
        OVERLAY_STATE.extra_3d_batches = batches
        OVERLAY_STATE.extra_2d_markers = markers

        if context.area is not None:
            piv_txt = "Centro (#27)" if self.center_pivot else "Opuesto"
            f_txt = f"{self.typed_buffer}_" if self.typed_buffer else f"{factor:.4f}x ({abs(factor) * self.ref_span_world:.3f} m)"
            context.area.header_text_set(
                f"Jaula Escala [{dim_label}] | Ref: {self.ref_span_world:.3f} m | Escala: {f_txt} | Pivote: {piv_txt} | "
                f"[Ctrl]: Centro | [Shift]: Uniforme | [-1+Enter]: Espejo | [Ej: 2.5m o 150cm + Enter]"
            )
        tag_all_view3d_redraw(context)

    def _commit_cage_scale(self, context, factor: float) -> bool:
        if not math.isfinite(factor) or 0.0 < abs(factor) < 1e-4:
            return False
        self.factor = factor
        piv_loc, _ = self._pivot_and_grip_local(self.center_pivot)
        s_xyz = self._build_grip_scale_xyz(factor, self.shift_held)

        if self.element_mode:
            KERNEL.restore_context(self.ctx_id, self.orig_blob, self.orig_rev)
            KERNEL.restore_selection_snapshot(self.ctx_id, self.orig_sel_faces, self.orig_sel_edges, getattr(self, "orig_sel_verts", []))
            try:
                KERNEL.apply_scale_selection(
                    self.ctx_id,
                    [float(piv_loc.x), float(piv_loc.y), float(piv_loc.z)],
                    s_xyz,
                    None,
                )
            except ValueError as err:
                self.report({'WARNING'}, str(err))
                return False
            sync_rust_to_blender_mesh(self.target_obj, self.ctx_id)
            self.element_modified = True
            return True

        if factor == 0.:
            return flatten_group(self, context, piv_loc, s_xyz)

        # Subgrupo cerrado: si es usuario único y hay espejo negativo sin subgrupos hijos, reflejar en Rust para mantener normales perfectas
        has_neg = (s_xyz[0] * s_xyz[1] * s_xyz[2]) < 0.0
        has_child_groups = any(not is_sketch_section_plane(ch) for ch in self.target_obj.children)
        if has_neg and not has_child_groups and self.target_obj.data is not None and self.target_obj.data.users <= 1:
            set_object_world_matrix(self.target_obj, self.orig_matrix)
            KERNEL.restore_context(self.ctx_id, self.orig_blob, self.orig_rev)
            # Seleccionar todo el grafo del subgrupo temporalmente y aplicar escala/espejo en f64
            KERNEL.select_all(self.ctx_id, True)
            try:
                KERNEL.apply_scale_selection(
                    self.ctx_id,
                    [float(piv_loc.x), float(piv_loc.y), float(piv_loc.z)],
                    s_xyz,
                    None,
                )
                KERNEL.clear_selection(self.ctx_id)
                sync_rust_to_blender_mesh(self.target_obj, self.ctx_id)
                self.group_mesh_modified = True
                return True
            except ValueError:
                KERNEL.clear_selection(self.ctx_id)

        self._apply_group_live_preview(context, piv_loc, s_xyz)
        return True

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}
        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        info = resolve_scale_cage_target(context)
        if info is None:
            self.report({'INFO'}, "Selecciona caras, aristas o un Subgrupo para usar la Jaula de Escala (Shift+S)")
            return {'CANCELLED'}

        target_obj, cid, is_elem, auto_all, min_loc, max_loc = info
        mat_w = get_effective_world_matrix(target_obj)
        grips = enumerate_scale_cage_grips(min_loc, max_loc)
        hit_grip = pick_scale_cage_grip(context, mat_w, grips, mx, my, tol_px=18.0)

        if hit_grip is None:
            # Si hizo clic sobre otra cara/arista/subgrupo fuera de los Grips, seleccionarlo para actualizar la Jaula!
            edit_obj = get_editing_context_object(context)
            hit_grp, _ = _pick_level_child_group(context, mx, my, edit_obj)
            if hit_grp is not None:
                KERNEL.clear_all_selections()
                for s in list(context.selected_objects):
                    s.select_set(False)
                hit_grp.select_set(True)
                context.view_layer.objects.active = hit_grp
                context.area.tag_redraw()
                return {'FINISHED'}
            if edit_obj is not None:
                ecid = ensure_sketch_context(edit_obj)
                region, rv3d = context.region, context.region_data
                orig = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
                dvec = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my)).normalized()
                k, eid = KERNEL.pick_element_at(
                    int(ecid),
                    [float(orig.x), float(orig.y), float(orig.z)],
                    [float(dvec.x), float(dvec.y), float(dvec.z)],
                    _mat4_to_cols_array(rv3d.perspective_matrix),
                    _mat4_to_cols_array(get_effective_world_matrix(edit_obj)),
                    [float(region.width), float(region.height)],
                    [mx, my],
                    12.0,
                )
                if k in ("EDGE", "FACE"):
                    KERNEL.select_at_click(int(ecid), k, int(eid), 1, bool(event.shift))
                    context.area.tag_redraw()
                    return {'FINISHED'}
            self.report({'INFO'}, "Haz clic en cualquiera de los manejadores verdes (Grips) de la Jaula Amarilla para escalar")
            return {'CANCELLED'}

        if not is_elem and is_sketch_group_locked(target_obj):
            self.report({'WARNING'}, f"'{target_obj.name}' está bloqueado (Clic Derecho -> Desbloquear Grupo)")
            return {'CANCELLED'}

        self.target_obj = target_obj
        self.ctx_id = int(cid)
        self.element_mode = bool(is_elem)
        self.auto_selected_temp = bool(auto_all)
        self.element_modified = False
        self.group_mesh_modified = False
        self.orig_matrix = mat_w.copy()
        self.min_loc = min_loc.copy()
        self.max_loc = max_loc.copy()
        self.center_loc = (min_loc + max_loc) * 0.5
        self.half_loc = (max_loc - min_loc) * 0.5
        self.grip_code = hit_grip

        if self.element_mode and self.auto_selected_temp:
            # Seleccionar temporalmente todas las aristas/caras del grupo abierto
            KERNEL.select_all(self.ctx_id, True)


        self.operation_source = capture_transform(
            target_obj, self.element_mode, self.auto_selected_temp, operator=self,
            center=list(self.center_loc), half=list(self.half_loc), grip=list(self.grip_code),
        )
        self.center_pivot = bool(event.ctrl)
        self.shift_held = bool(event.shift)
        self.current_factor = 1.0
        self.ref_span_world = max((max_loc - min_loc).length, 1.0)
        self.typed_buffer = ""
        self.press_mouse = (mx, my)
        self.last_mouse = (mx, my)

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        self._refresh_drag(context, mx, my)
        context.window_manager.modal_handler_add(self)
        tag_all_view3d_redraw(context)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            OVERLAY_STATE.track_measurement(context, event)
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS or (event.alt and event.type == 'Z'):
            return {'PASS_THROUGH'}

        if event.type in {'LEFT_CTRL', 'RIGHT_CTRL'} and event.value == 'PRESS':
            self.center_pivot = not self.center_pivot
            self._refresh_drag(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type in {'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self.shift_held = event.value == 'PRESS'
            self._refresh_drag(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and (
            event.type in DIGIT_KEY_MAP
            or event.type == 'COMMA'
            or (event.type in SCALE_UNIT_KEY_MAP and self.typed_buffer)
        ):
            if event.type in SCALE_UNIT_KEY_MAP:
                ch = SCALE_UNIT_KEY_MAP[event.type]
            else:
                ch = '.' if event.type == 'COMMA' else DIGIT_KEY_MAP[event.type]
            if ch == '-' and self.typed_buffer:
                return {'RUNNING_MODAL'}
            self.typed_buffer += ch
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            self._refresh_drag(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'BACK_SPACE':
            if self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                self._refresh_drag(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'}:
            if self.typed_buffer:
                val = parse_scale_or_length_vcb(self.typed_buffer, self.ref_span_world)
                if val is None:
                    OVERLAY_STATE.measure_error = OVERLAY_STATE.measure_error or "Revisa la escala"
                    return {'RUNNING_MODAL'}
                if self._commit_cage_scale(context, val):
                    self._cleanup(context)
                    return {'FINISHED'}
            elif self._commit_cage_scale(context, self.current_factor):
                self._cleanup(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh_drag(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            drag_px = math.hypot(event.mouse_region_x - self.press_mouse[0], event.mouse_region_y - self.press_mouse[1])
            if drag_px >= 8.0 and abs(self.current_factor - 1.0) > 1e-4:
                self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
                self._refresh_drag(context, *self.last_mouse)
                if not OVERLAY_STATE.measure_error and self._commit_cage_scale(context, self.current_factor):
                    self._cleanup(context)
                    return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh_drag(context, *self.last_mouse)
            if not OVERLAY_STATE.measure_error and self._commit_cage_scale(context, self.current_factor):
                self._cleanup(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._restore_original_state(context)
            self._cleanup(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._restore_original_state(context)
        self._cleanup(context)

    def _cleanup(self, context):
        if getattr(self, "auto_selected_temp", False) and getattr(self, "ctx_id", 0) > 0:
            KERNEL.clear_selection(self.ctx_id)
        save_edit_history(context)
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
        tag_all_view3d_redraw(context)
