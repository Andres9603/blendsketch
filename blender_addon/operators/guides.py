"""Cinta, redimensionado, ejes y transportador."""
import math
import bpy
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from ..hierarchy import (
    KERNEL,
    ensure_sketch_context,
    get_editing_context_object,
    get_effective_world_matrix,
    get_or_create_sketch_object,
    get_working_axes_world,
    is_sketch_group,
    is_sketch_group_locked,
    is_sketch_object,
    iter_sketch_group_subtree,
    reset_working_axes,
    set_object_world_matrix,
    set_working_axes_world,
    sync_rust_to_blender_mesh,
)
from ..viewport_overlay import OVERLAY_STATE, build_dashed_3d_segments, build_protractor_3d_batches
from .input import (
    DIGIT_KEY_MAP,
    NAVIGATION_EVENTS,
    _axis_code_from_key_event,
    drawing_length,
    parse_vcb_angle_or_slope_rad,
    parse_vcb_length_meters,
    vcb_length_char_from_event,
)
from .snap import (
    intersect_ray_plane,
    pick_viewport_face,
    solve_viewport_snap,
    update_overlay_from_snap,
)


# =============================================================================
# 9. SKETCH TAPE MEASURE / GUÍAS CONSTRUCTIVAS (Líneas Guía paralelas y Puntos Guía)
# =============================================================================
class SKETCH_OT_clear_guides(bpy.types.Operator):
    """Elimina guías del grupo abierto o del nivel raíz de la escena"""

    bl_idname = "sketch_mode.clear_guides"
    bl_label = "Borrar Guías"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        from ..construction import clear_selection
        edit_obj = get_editing_context_object(context)
        targets = [edit_obj] if edit_obj is not None else [
            o for o in context.scene.objects if is_sketch_object(o) and o.parent is None]
        removed = 0
        visited = set()
        for obj in targets:
            if is_sketch_group_locked(obj) or not obj.is_editable:
                continue
            cid = ensure_sketch_context(obj)
            if cid in visited:
                continue
            visited.add(cid)
            count = sum(KERNEL.guide_counts(cid))
            if count:
                KERNEL.clear_guides(cid)
                sync_rust_to_blender_mesh(obj, cid)
                removed += count
        clear_selection(context)
        if context.area is not None:
            context.area.tag_redraw()
        self.report({'INFO'}, f"Eliminadas {removed} guías constructivas")
        return {'FINISHED'}


class SKETCH_OT_tape_measure(bpy.types.Operator):
    """Cinta Métrica CAD: arrastra desde una arista para crear una Línea Guía paralela infinita, o desde un vértice para crear un Punto Guía"""

    bl_idname = "sketch_mode.tape_measure"
    bl_label = "Tape Measure"
    bl_options = {'REGISTER', 'UNDO'}

    def _refresh(self, context, mx: float, my: float):
        OVERLAY_STATE.measure_error = ""
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        exact = drawing_length(self.typed_buffer)
        if self.typed_buffer and not exact:
            OVERLAY_STATE.measure_error = "Revisa la distancia"
            OVERLAY_STATE.extra_3d_batches = []
            OVERLAY_STATE.current_pt = None
            return
        if self.awaiting_resize:
            OVERLAY_STATE.measurement = ("Reescalar", f"{self.measured_span:.4f} m")
            context.area.header_text_set(f"Medido {self.measured_span:.4f} m · Nueva medida {self.typed_buffer}_ · Enter para reescalar · Esc o clic para salir")
            return
        eff_ax = self.locked_axis if self.locked_axis != 0 else self.shift_locked_axis

        if self.from_edge:
            # Proyectar sobre el plano de soporte o usar el imán espacial proyectado perpendicularmente a `edge_dir`
            snap = solve_viewport_snap(context, mx, my, start_pt=self.start_pt, locked_axis=eff_ax)
            self.last_snap = snap
            pt = None
            if eff_ax != 0 and snap is not None and snap.valid:
                pt = Vector(snap.world_pos)
            elif snap is not None and snap.valid and snap.snap_kind not in ("NONE", "ON_FACE", "AXIS"):
                pt = Vector(snap.world_pos)
            else:
                pt = intersect_ray_plane(context, mx, my, self.start_pt, self.support_normal)

            if pt is None:
                OVERLAY_STATE.measure_error = "Marca la dirección"
                return

            # Vector perpendicular exacto desde la recta de la arista hacia `pt`
            rel = pt - self.edge_a
            perp_vec = rel - self.edge_dir * rel.dot(self.edge_dir)
            if exact and self.create_guide:
                if perp_vec.length <= 1e-7:
                    OVERLAY_STATE.measure_error = "Marca la dirección"
                    return
                perp_vec = perp_vec.normalized()*exact
            self.perp_vec = perp_vec
            self.current_dist = perp_vec.length
            foot_on_edge = self.start_pt - self.edge_dir * 0.0
            target_on_guide = foot_on_edge + perp_vec
            self.current_pt = target_on_guide

            batches = []
            if self.create_guide and self.current_dist > 1e-5:
                batches.append((
                    build_dashed_3d_segments(
                        target_on_guide - self.edge_dir * 25.0,
                        target_on_guide + self.edge_dir * 25.0,
                        dash_len=0.16,
                        gap_len=0.10,
                    ),
                    (0.95, 0.72, 0.20, 0.95),
                    1.9,
                ))
            batches.append((build_dashed_3d_segments(foot_on_edge, target_on_guide), (0.95, 0.95, 0.98, 0.9), 1.8))

            OVERLAY_STATE.hover_visible = True
            OVERLAY_STATE.start_pt = None
            OVERLAY_STATE.current_pt = target_on_guide
            OVERLAY_STATE.snap_kind = "ON_GUIDE" if self.create_guide else "NONE"
            OVERLAY_STATE.label = f"{self.current_dist:.4f} m" + (" (+Guía)" if self.create_guide else " (Medir)")
            OVERLAY_STATE.typed_prompt = "Distancia Guía (m)"
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            OVERLAY_STATE.extra_3d_batches = batches
        else:
            snap = solve_viewport_snap(context, mx, my, start_pt=self.start_pt, locked_axis=eff_ax)
            self.last_snap = snap
            pt = update_overlay_from_snap(
                snap,
                start_pt=self.start_pt,
                axis_locked=(eff_ax != 0),
                typed_buffer=self.typed_buffer,
                typed_prompt="Distancia Guía (m)",
            )
            if pt is None:
                OVERLAY_STATE.measure_error = "Marca la dirección"
                return
            if exact and self.create_guide:
                direction = pt-self.start_pt
                if direction.length <= 1e-7:
                    OVERLAY_STATE.measure_error = "Marca la dirección"
                    return
                pt = self.start_pt+direction.normalized()*exact
                OVERLAY_STATE.current_pt = pt
                OVERLAY_STATE.snap_kind = "NONE"
                OVERLAY_STATE.has_guide_pt = OVERLAY_STATE.has_guide_pt2 = False
            if pt is not None:
                self.current_pt = pt
            self.current_dist = (self.current_pt - self.start_pt).length
            OVERLAY_STATE.extra_3d_batches = []
            OVERLAY_STATE.label = f"{self.current_dist:.4f} m" + (" (+Punto Guía)" if self.create_guide else " (Medir)")

        if context.area is not None:
            g_mode = "CREAR GUÍA" if self.create_guide else "SOLO MEDIR"
            OVERLAY_STATE.measurement = ("Distancia", f"{self.current_dist:.4f} m")
            d_txt = f"{self.typed_buffer}_" if self.typed_buffer else f"{self.current_dist:.4f} m"
            context.area.header_text_set(
                f"Cinta Métrica [{g_mode}] | Distancia: {d_txt} | "
                f"[X/Y/Z]: Eje/Plano | [Ctrl]: Alternar Guía/Medir | [Medida+Enter]"
            )

    def _commit_guide(self, context, exact_dist: float | None = None) -> bool:
        if OVERLAY_STATE.measure_error:
            return False
        if not self.create_guide:
            return True

        obj, ctx_id = get_or_create_sketch_object(context)
        inv = get_effective_world_matrix(obj).inverted_safe()

        if self.from_edge:
            dist = exact_dist if exact_dist is not None else self.current_dist
            if dist <= 1e-6 or self.perp_vec.length <= 1e-7:
                return False
            origin_w = self.start_pt + self.perp_vec.normalized() * dist
            orig_loc = inv @ origin_w
            dir_loc = (inv.to_3x3() @ self.edge_dir).normalized()
            KERNEL.add_guide_line(
                ctx_id,
                [float(orig_loc.x), float(orig_loc.y), float(orig_loc.z)],
                [float(dir_loc.x), float(dir_loc.y), float(dir_loc.z)],
            )
            sync_rust_to_blender_mesh(obj, ctx_id)
            return True

        direction = self.current_pt - self.start_pt
        dist = exact_dist if exact_dist is not None else direction.length
        if dist <= 1e-6 or direction.length <= 1e-7:
            return False
        pos_w = self.start_pt + direction.normalized() * dist
        pos_loc = inv @ pos_w
        anc_loc = inv @ self.start_pt
        KERNEL.add_guide_point(
            ctx_id,
            [float(pos_loc.x), float(pos_loc.y), float(pos_loc.z)],
            [float(anc_loc.x), float(anc_loc.y), float(anc_loc.z)],
        )
        sync_rust_to_blender_mesh(obj, ctx_id)
        return True

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}

        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        picked_face, _, _ = pick_viewport_face(context, mx, my)
        pre_snap = solve_viewport_snap(context, mx, my)
        if pre_snap is None or not pre_snap.valid:
            return {'CANCELLED'}

        self.start_pt = Vector(pre_snap.world_pos)
        self.current_pt = self.start_pt.copy()
        self.press_mouse = (mx, my)
        self.last_mouse = (mx, my)
        self.create_guide = True
        self.locked_axis = 0
        self.shift_locked_axis = 0
        self.last_snap = pre_snap
        self.awaiting_resize = False
        self.typed_buffer = ""
        self.current_dist = 0.0
        self.perp_vec = Vector((1.0, 0.0, 0.0))

        # Si el clic inicial fue sobre una arista o guía (`ON_EDGE`, `MIDPOINT`, `ON_GUIDE`), arrastra una Línea Guía paralela!
        if pre_snap.has_edge_dir and pre_snap.snap_kind in ("ON_EDGE", "MIDPOINT", "ON_GUIDE"):
            self.from_edge = True
            self.edge_a = Vector(pre_snap.edge_p1)
            self.edge_b = Vector(pre_snap.edge_p2)
            self.edge_dir = (self.edge_b - self.edge_a).normalized()
            if picked_face is not None and abs(Vector(picked_face.normal_world).normalized().dot(self.edge_dir)) < 0.2:
                self.support_normal = Vector(picked_face.normal_world).normalized()
            else:
                self.support_normal = (
                    Vector((0.0, 1.0, 0.0)) if abs(self.edge_dir.z) > 0.9 else Vector((0.0, 0.0, 1.0))
                )
        else:
            self.from_edge = False
            self.edge_a = self.start_pt.copy()
            self.edge_b = self.start_pt.copy()
            self.edge_dir = Vector((1.0, 0.0, 0.0))
            self.support_normal = Vector((0.0, 0.0, 1.0))

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        self._refresh(context, *self.last_mouse)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            OVERLAY_STATE.track_measurement(context, event)
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS or (event.alt and event.type == 'Z'):
            return {'PASS_THROUGH'}

        if event.value == 'PRESS' and event.type in {'LEFT_CTRL', 'RIGHT_CTRL'}:
            self.create_guide = not self.create_guide
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type in {'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            if event.value == 'PRESS' and self.locked_axis == 0:
                if self.last_snap is not None and self.last_snap.axis in (1, 2, 3):
                    self.shift_locked_axis = self.last_snap.axis
            elif event.value == 'RELEASE':
                self.shift_locked_axis = 0
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        ax = _axis_code_from_key_event(event)
        if ax is not None:
            if self.from_edge:
                cand_n = Vector((1.0 if ax == 1 else 0.0, 1.0 if ax == 2 else 0.0, 1.0 if ax == 3 else 0.0))
                if abs(cand_n.dot(self.edge_dir)) < 0.95:
                    self.support_normal = cand_n
                    self.locked_axis = 0
                else:
                    self.locked_axis = 0 if self.locked_axis == ax else ax
            else:
                self.locked_axis = 0 if self.locked_axis == ax else ax
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        tape_ch = vcb_length_char_from_event(event, self.typed_buffer, allow_negative=False)
        if tape_ch is not None:
            self.typed_buffer += tape_ch
            OVERLAY_STATE.typed_buffer = self.typed_buffer
            self._refresh(context,*self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'BACK_SPACE':
            if self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                self._refresh(context,*self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'}:
            if self.typed_buffer:
                d_val = drawing_length(self.typed_buffer)
                if d_val is None or OVERLAY_STATE.measure_error:
                    return {'RUNNING_MODAL'}

                # Modo Redimensionado Proporcional (tras medir 2 puntos o en modo Solo Medir `Ctrl`!)
                if getattr(self, "awaiting_resize", False) or (not self.create_guide and not self.from_edge and self.current_dist > 1e-6):
                    ref_span = self.measured_span if getattr(self, "awaiting_resize", False) else self.current_dist
                    edit_grp = get_editing_context_object(context)
                    target_grp = edit_grp if edit_grp is not None else (
                        context.active_object if is_sketch_group(context.active_object) else None
                    )
                    if target_grp is not None and ref_span > 1e-6:
                        factor = abs(d_val) / ref_span
                        if rescale_sketch_group_hierarchy(target_grp, self.start_pt, factor):
                            self.report(
                                {'INFO'},
                                f"Grupo '{target_grp.name}' redimensionado ({ref_span:.4f} m -> {abs(d_val):.4f} m, factor {factor:.4f}x)",
                            )
                            self._cleanup(context)
                            return {'FINISHED'}

                if self._commit_guide(context, exact_dist=abs(d_val)):
                    self._cleanup(context)
                    return {'FINISHED'}
            elif getattr(self, "awaiting_resize", False):
                self._cleanup(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            if getattr(self, "awaiting_resize", False):
                return {'RUNNING_MODAL'}
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value in {'PRESS','RELEASE'}:
            if event.value == 'RELEASE':
                if self.awaiting_resize or math.hypot(event.mouse_region_x-self.press_mouse[0],event.mouse_region_y-self.press_mouse[1]) < 10.:
                    return {'RUNNING_MODAL'}
            if self.awaiting_resize:
                self._cleanup(context)
                return {'FINISHED'}
            self.last_mouse = (float(event.mouse_region_x),float(event.mouse_region_y))
            self.press_mouse = self.last_mouse
            self._refresh(context,*self.last_mouse)
            if self._commit_guide(context):
                if self.typed_buffer and self.create_guide:
                    self._cleanup(context)
                    return {'FINISHED'}
                if not self.from_edge and self.current_dist > 1e-5 and (get_editing_context_object(context) is not None or is_sketch_group(context.active_object)):
                    self.awaiting_resize = True
                    self.measured_span = float(self.current_dist)
                    self.typed_buffer = ""
                    OVERLAY_STATE.typed_prompt = "Nueva Medida (Reescalar)"
                    OVERLAY_STATE.measurement = ("Reescalar", f"{self.measured_span:.4f} m")
                    OVERLAY_STATE.typed_buffer = ""
                    if context.area is not None:
                        context.area.header_text_set(
                            f"Medido: {self.measured_span:.4f} m | Escribe medida real (ej. 3.5m o 350cm) + [Enter] para Redimensionar Grupo, o [Clic/Esc] para salir"
                        )
                    return {'RUNNING_MODAL'}
                self._cleanup(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._cleanup(context)
            return {'FINISHED'} if getattr(self, "awaiting_resize", False) else {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._cleanup(context)

    def _cleanup(self, context):
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()


# =============================================================================
# 18. FASE C1 & C2 (v1.4.0): SKETCH AXES (3 CLICS), PROTRACTOR DE GUÍAS Y RESIZE TAPE
# =============================================================================
def rescale_sketch_group_hierarchy(target_grp, pivot_world: Vector, scale_factor: float) -> bool:
    """Reescala proporcionalmente en `f64` todo `target_grp` y sus subgrupos hijos alrededor de `pivot_world`,
    preservando escala de objeto `(1, 1, 1)` limpia en Blender.
    """
    if not is_sketch_group(target_grp) or is_sketch_group_locked(target_grp):
        return False
    if not math.isfinite(scale_factor) or scale_factor <= 1e-6:
        return False

    scaled_cids: set[int] = set()
    nodes = list(iter_sketch_group_subtree(target_grp))
    orig_world_mats = {n.name: get_effective_world_matrix(n).copy() for n in nodes}

    for node in nodes:
        cid = int(ensure_sketch_context(node))
        m_w = orig_world_mats[node.name]
        if node == target_grp:
            piv_loc = m_w.inverted_safe() @ pivot_world
            if cid not in scaled_cids:
                KERNEL.scale_entire_context(cid, [float(piv_loc.x), float(piv_loc.y), float(piv_loc.z)], float(scale_factor))
                scaled_cids.add(cid)
            if bool(node.get("sketch_axes_custom", False)):
                ax_o = Vector(node.get("sketch_axes_origin_local", (0.0, 0.0, 0.0)))
                new_ao = piv_loc + (ax_o - piv_loc) * float(scale_factor)
                node["sketch_axes_origin_local"] = [float(new_ao.x), float(new_ao.y), float(new_ao.z)]
        else:
            if cid not in scaled_cids:
                KERNEL.scale_entire_context(cid, [0.0, 0.0, 0.0], float(scale_factor))
                scaled_cids.add(cid)
            new_m = m_w.copy()
            new_m.translation = pivot_world + (m_w.translation - pivot_world) * float(scale_factor)
            set_object_world_matrix(node, new_m)
        sync_rust_to_blender_mesh(node, cid)

    if bpy.context.view_layer is not None:
        bpy.context.view_layer.update()
    return True


class SKETCH_OT_resize_group_by_tape(bpy.types.Operator):
    """Redimensiona proporcionalmente el SketchGroup activo a partir de una medida de referencia y una medida objetivo"""

    bl_idname = "sketch_mode.resize_group_by_tape"
    bl_label = "Redimensionar Grupo con Cinta Métrica"
    bl_options = {'REGISTER', 'UNDO'}

    measured_length: bpy.props.FloatProperty(
        name="Distancia Medida (m)",
        default=1.0,
        min=1e-5,
        precision=4,
    )
    target_expression: bpy.props.StringProperty(
        name="Nueva Medida Real",
        description="Escribe la medida real deseada (ej. 3.5m, 350cm, 1200mm, 10' 6\")",
        default="1.0m",
    )

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        edit_grp = get_editing_context_object(context)
        target_grp = edit_grp if edit_grp is not None else (
            context.active_object if is_sketch_group(context.active_object) else None
        )
        if target_grp is None:
            self.report({'WARNING'}, "Entra a un Grupo Sketch o selecciónalo para redimensionarlo")
            return {'CANCELLED'}
        if is_sketch_group_locked(target_grp):
            self.report({'WARNING'}, f"'{target_grp.name}' está bloqueado")
            return {'CANCELLED'}

        target_m = parse_vcb_length_meters(self.target_expression)
        if target_m is None or target_m <= 1e-6 or self.measured_length <= 1e-6:
            self.report({'WARNING'}, f"Medida inválida: '{self.target_expression}'")
            return {'CANCELLED'}

        factor = abs(target_m) / float(self.measured_length)
        piv_w = get_effective_world_matrix(target_grp).translation.copy()
        if rescale_sketch_group_hierarchy(target_grp, piv_w, factor):
            self.report({'INFO'}, f"'{target_grp.name}' reescalado por factor {factor:.4f}x")
            return {'FINISHED'}
        return {'CANCELLED'}


class SKETCH_OT_reset_axes(bpy.types.Operator):
    """Restablece los Ejes Locales personalizados del Grupo abierto (o de la escena) a su orientación original"""

    bl_idname = "sketch_mode.reset_axes"
    bl_label = "Restablecer Ejes Locales"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if reset_working_axes(context):
            if context.area is not None:
                context.area.tag_redraw()
            self.report({'INFO'}, "Ejes locales restablecidos")
            return {'FINISHED'}
        self.report({'INFO'}, "Los ejes ya estaban en su orientación original")
        return {'CANCELLED'}


class SKETCH_OT_set_axes(bpy.types.Operator):
    """Herramienta Sketch Axes (3 Clics): 1) Origen -> 2) Dirección Eje Rojo (+X) -> 3) Dirección Eje Verde (+Y)"""

    bl_idname = "sketch_mode.set_axes"
    bl_label = "Orientar Ejes Locales (Sketch Axes)"
    bl_options = {'REGISTER', 'UNDO'}

    origin: bpy.props.FloatVectorProperty(name="Origen", size=3, default=(0.0, 0.0, 0.0))
    x_dir: bpy.props.FloatVectorProperty(name="Eje Rojo (+X)", size=3, default=(1.0, 0.0, 0.0))
    y_dir: bpy.props.FloatVectorProperty(name="Eje Verde (+Y)", size=3, default=(0.0, 1.0, 0.0))

    def execute(self, context):
        ok = set_working_axes_world(
            context,
            Vector(self.origin),
            Vector(self.x_dir),
            Vector(self.y_dir),
        )
        if ok and context.area is not None:
            context.area.tag_redraw()
        return {'FINISHED'} if ok else {'CANCELLED'}

    def _build_preview_tripod(self, orig: Vector, x_u: Vector, y_u: Vector, z_u: Vector):
        L = 2.4
        return [
            ([orig, orig + x_u * L], (0.96, 0.22, 0.22, 1.0), 3.0),
            (build_dashed_3d_segments(orig - x_u * 1.1, orig), (0.96, 0.22, 0.22, 0.45), 1.4),
            ([orig, orig + y_u * L], (0.20, 0.88, 0.25, 1.0), 3.0),
            (build_dashed_3d_segments(orig - y_u * 1.1, orig), (0.20, 0.88, 0.25, 0.45), 1.4),
            ([orig, orig + z_u * L], (0.25, 0.58, 1.00, 1.0), 3.0),
            (build_dashed_3d_segments(orig - z_u * 1.1, orig), (0.25, 0.58, 1.00, 0.45), 1.4),
        ]

    def _refresh(self, context, mx: float, my: float):
        if self.step == 0:
            snap = solve_viewport_snap(context, mx, my, start_pt=None, locked_axis=0)
            pt = update_overlay_from_snap(snap, start_pt=None, axis_locked=False)
            if pt is not None:
                self.orig_pt = pt
            _ow, xw, yw, zw, _ = get_working_axes_world(context)
            OVERLAY_STATE.extra_3d_batches = self._build_preview_tripod(self.orig_pt, xw, yw, zw)
            if context.area is not None:
                context.area.header_text_set(
                    "Sketch Axes (Paso 1/3: Nuevo Origen) | Haz clic en el punto de Origen de los ejes | [Esc]: Cancelar"
                )
            return

        if self.step == 1:
            snap = solve_viewport_snap(context, mx, my, start_pt=self.orig_pt, locked_axis=self.locked_axis)
            pt = update_overlay_from_snap(snap, start_pt=self.orig_pt, axis_locked=(self.locked_axis != 0))
            if pt is not None and (pt - self.orig_pt).length > 1e-5:
                self.x_vec = (pt - self.orig_pt).normalized()
            ref_up = Vector((0.0, 0.0, 1.0)) if abs(self.x_vec.z) < 0.92 else Vector((0.0, 1.0, 0.0))
            y_tmp = ref_up.cross(self.x_vec).normalized()
            z_tmp = self.x_vec.cross(y_tmp).normalized()
            OVERLAY_STATE.extra_3d_batches = self._build_preview_tripod(self.orig_pt, self.x_vec, y_tmp, z_tmp)
            if context.area is not None:
                context.area.header_text_set(
                    "Sketch Axes (Paso 2/3: Dirección Roja +X) | Alinea el eje Rojo sobre una arista o punto y haz clic"
                )
            return

        # Paso 2 (Clic 3): Dirección Verde (+Y) ortogonal a `self.x_vec`
        snap = solve_viewport_snap(context, mx, my, start_pt=self.orig_pt, locked_axis=0)
        pt = None
        if snap is not None and snap.valid and snap.snap_kind != "NONE":
            pt = Vector(snap.world_pos)
        else:
            ref_n = Vector((0.0, 0.0, 1.0)) if abs(self.x_vec.z) < 0.92 else Vector((0.0, 1.0, 0.0))
            pt = intersect_ray_plane(context, mx, my, self.orig_pt, ref_n)
        if pt is not None:
            raw_y = pt - self.orig_pt
            ortho_y = raw_y - self.x_vec * raw_y.dot(self.x_vec)
            if ortho_y.length > 1e-5:
                self.y_vec = ortho_y.normalized()
        z_vec = self.x_vec.cross(self.y_vec).normalized()
        OVERLAY_STATE.hover_visible = pt is not None
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = pt
        OVERLAY_STATE.extra_3d_batches = self._build_preview_tripod(self.orig_pt, self.x_vec, self.y_vec, z_vec)
        if context.area is not None:
            context.area.header_text_set(
                "Sketch Axes (Paso 3/3: Dirección Verde +Y / Azul +Z) | Haz clic para fijar el plano XY"
            )

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)
        ow, xw, yw, _zw, _ = get_working_axes_world(context)
        self.orig_pt = ow.copy()
        self.x_vec = xw.copy()
        self.y_vec = yw.copy()
        self.locked_axis = 0
        self.step = 0 if event.type != 'LEFTMOUSE' else 0
        self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        self._refresh(context, *self.last_mouse)
        if event.type == 'LEFTMOUSE':
            # Si fue invocado por clic con la herramienta Sketch Axes de la barra T, el 1er clic ya fija el Origen!
            self.step = 1
            self._refresh(context, *self.last_mouse)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS or (event.alt and event.type == 'Z'):
            return {'PASS_THROUGH'}

        ax = _axis_code_from_key_event(event)
        if ax is not None and self.step == 1:
            self.locked_axis = 0 if self.locked_axis == ax else ax
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh(context, *self.last_mouse)
            if self.step == 0:
                self.step = 1
                self.locked_axis = 0
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            if self.step == 1:
                if self.x_vec.length > 0.5:
                    ref_up = Vector((0.0, 0.0, 1.0)) if abs(self.x_vec.z) < 0.92 else Vector((0.0, 1.0, 0.0))
                    self.y_vec = ref_up.cross(self.x_vec).normalized()
                    self.step = 2
                    self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            # step == 2 -> Confirmar nuevos ejes!
            self.origin = (float(self.orig_pt.x), float(self.orig_pt.y), float(self.orig_pt.z))
            self.x_dir = (float(self.x_vec.x), float(self.x_vec.y), float(self.x_vec.z))
            self.y_dir = (float(self.y_vec.x), float(self.y_vec.y), float(self.y_vec.z))
            ok = self.execute(context)
            self._cleanup(context)
            return ok

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._cleanup(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._cleanup(context)

    def _cleanup(self, context):
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()


class SKETCH_OT_protractor_guide(bpy.types.Operator):
    """Transportador Constructivo (Protractor): crea Líneas Guía infinitas con ángulo exacto (`30°`) o pendiente (`1:12`, `25%`)"""

    bl_idname = "sketch_mode.protractor_guide"
    bl_label = "Transportador de Guías (Protractor)"
    bl_options = {'REGISTER', 'UNDO'}

    center: bpy.props.FloatVectorProperty(name="Centro", size=3, default=(0.0, 0.0, 0.0))
    normal: bpy.props.FloatVectorProperty(name="Normal Plano", size=3, default=(0.0, 0.0, 1.0))
    ref_dir: bpy.props.FloatVectorProperty(name="Brazo Base 0°", size=3, default=(1.0, 0.0, 0.0))
    angle_expression: bpy.props.StringProperty(name="Ángulo o Pendiente", default="30")

    def _commit_guide_angle(self, context, angle_rad: float) -> bool:
        obj, ctx_id = get_or_create_sketch_object(context, origin_hint=self.center_pt)
        rot_m = Matrix.Rotation(float(angle_rad), 3, self.axis_world)
        guide_dir_w = (rot_m @ self.ref_arm_dir).normalized()
        if guide_dir_w.length < 0.5:
            return False
        inv = get_effective_world_matrix(obj).inverted_safe()
        orig_l = inv @ self.center_pt
        dir_l = (inv.to_3x3() @ guide_dir_w).normalized()
        KERNEL.add_guide_line(
            int(ctx_id),
            [float(orig_l.x), float(orig_l.y), float(orig_l.z)],
            [float(dir_l.x), float(dir_l.y), float(dir_l.z)],
        )
        sync_rust_to_blender_mesh(obj, ctx_id)
        return True

    def execute(self, context):
        ang_rad = parse_vcb_angle_or_slope_rad(self.angle_expression)
        if ang_rad is None:
            self.report({'WARNING'}, f"Ángulo o pendiente inválida: '{self.angle_expression}'")
            return {'CANCELLED'}
        self.center_pt = Vector(self.center)
        self.axis_world = Vector(self.normal).normalized()
        if self.axis_world.length < 0.5:
            self.axis_world = Vector((0.0, 0.0, 1.0))
        r_raw = Vector(self.ref_dir)
        r_proj = r_raw - self.axis_world * r_raw.dot(self.axis_world)
        if r_proj.length < 1e-5:
            fb = Vector((1.0, 0.0, 0.0)) if abs(self.axis_world.x) < 0.9 else Vector((0.0, 1.0, 0.0))
            r_proj = fb - self.axis_world * fb.dot(self.axis_world)
        self.ref_arm_dir = r_proj.normalized()
        return {'FINISHED'} if self._commit_guide_angle(context, ang_rad) else {'CANCELLED'}

    def _set_plane_code(self, context, code: int):
        _ow, xw, yw, zw, _ = get_working_axes_world(context)
        self.plane_code = code
        self.axis_world = xw if code == 1 else (yw if code == 2 else zw)

    def _world_radius(self, context) -> float:
        if context.region is None or context.region_data is None:
            return 0.9
        p2d = view3d_utils.location_3d_to_region_2d(context.region, context.region_data, self.center_pt)
        if p2d is None:
            return 0.9
        poff = view3d_utils.region_2d_to_location_3d(context.region, context.region_data, (p2d.x + 66.0, p2d.y), self.center_pt)
        return max(0.15, min(25.0, (poff - self.center_pt).length))

    def _refresh(self, context, mx: float, my: float):
        rad = self._world_radius(context)
        if self.step == 0:
            snap = solve_viewport_snap(context, mx, my)
            pt = update_overlay_from_snap(snap, start_pt=None, axis_locked=False)
            if pt is not None:
                self.center_pt = pt
            if not self.plane_locked:
                pf, _, _ = pick_viewport_face(context, mx, my, allow_closed_reference=True)
                if pf is not None:
                    self.plane_code = 0
                    self.axis_world = Vector(pf.normal_world).normalized()
                else:
                    self._set_plane_code(context, 3)
            OVERLAY_STATE.extra_3d_batches = build_protractor_3d_batches(
                self.center_pt, self.axis_world, radius=rad, plane_code=self.plane_code
            )
            if context.area is not None:
                context.area.header_text_set(
                    "Transportador de Guías (Paso 1/3: Centro) | Clic para fijar Centro | [X/Y/Z]: Bloquear Plano"
                )
            return

        if self.step == 1:
            snap = solve_viewport_snap(context, mx, my)
            if snap is not None and snap.valid and snap.snap_kind not in ("NONE", "ON_FACE", "AXIS"):
                raw = Vector(snap.world_pos)
                pt = raw - self.axis_world * (raw - self.center_pt).dot(self.axis_world)
            else:
                pt = intersect_ray_plane(context, mx, my, self.center_pt, self.axis_world)
            if pt is not None and (pt - self.center_pt).length > 1e-5:
                self.ref_arm_dir = (pt - self.center_pt).normalized()
            batches = build_protractor_3d_batches(
                self.center_pt, self.axis_world, ref_u=self.ref_arm_dir, radius=rad, plane_code=self.plane_code
            )
            arm_end = pt if pt is not None else (self.center_pt + self.ref_arm_dir * rad)
            batches.append(([self.center_pt, arm_end], (1.0, 0.88, 0.25, 0.95), 2.4))
            OVERLAY_STATE.extra_3d_batches = batches
            if context.area is not None:
                context.area.header_text_set(
                    "Transportador de Guías (Paso 2/3: Brazo Base 0°) | Clic sobre arista o punto de referencia 0°"
                )
            return

        # Paso 2 (Clic 3): Ángulo o Pendiente -> Línea Guía infinita
        snap = solve_viewport_snap(context, mx, my)
        snapped_exact = False
        if snap is not None and snap.valid and snap.snap_kind not in ("NONE", "ON_FACE", "AXIS"):
            raw = Vector(snap.world_pos)
            pt = raw - self.axis_world * (raw - self.center_pt).dot(self.axis_world)
            snapped_exact = True
        else:
            pt = intersect_ray_plane(context, mx, my, self.center_pt, self.axis_world)

        if pt is not None and (pt - self.center_pt).length > 1e-5:
            cur_dir = (pt - self.center_pt).normalized()
            v_ortho = self.axis_world.cross(self.ref_arm_dir).normalized()
            ang = math.atan2(cur_dir.dot(v_ortho), cur_dir.dot(self.ref_arm_dir))
            if not snapped_exact:
                deg = math.degrees(ang)
                n15 = round(deg / 15.0) * 15.0
                if abs(deg - n15) <= 1.8:
                    ang = math.radians(n15)
            self.current_angle_rad = ang

        OVERLAY_STATE.measure_error = ""
        eff_ang = self.current_angle_rad
        if self.typed_buffer:
            parsed_a = parse_vcb_angle_or_slope_rad(self.typed_buffer)
            if parsed_a is None:
                OVERLAY_STATE.measure_error = "Revisa el ángulo o la pendiente"
                OVERLAY_STATE.extra_3d_batches = []
                return
            if parsed_a is not None:
                if not self.typed_buffer.startswith('-') and self.current_angle_rad < 0.0:
                    parsed_a = -abs(parsed_a)
                eff_ang = parsed_a

        self.effective_angle = eff_ang
        batches = build_protractor_3d_batches(
            self.center_pt,
            self.axis_world,
            ref_u=self.ref_arm_dir,
            radius=rad,
            plane_code=self.plane_code,
            sweep_angle_rad=eff_ang,
        )
        g_dir = (Matrix.Rotation(eff_ang, 3, self.axis_world) @ self.ref_arm_dir).normalized()
        batches.append((
            build_dashed_3d_segments(self.center_pt - g_dir * 25.0, self.center_pt + g_dir * 25.0, dash_len=0.16, gap_len=0.10),
            (0.95, 0.72, 0.20, 0.95),
            1.9,
        ))
        OVERLAY_STATE.hover_visible = True
        OVERLAY_STATE.current_pt = self.center_pt
        OVERLAY_STATE.snap_kind = "ON_GUIDE"
        OVERLAY_STATE.label = f"{math.degrees(eff_ang):.1f}° (+Guía)"
        OVERLAY_STATE.typed_prompt = "Ángulo (°) / Pendiente (1:12)"
        OVERLAY_STATE.measurement = ("Ángulo", f"{math.degrees(eff_ang):.2f}°")
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.extra_3d_batches = batches
        if context.area is not None:
            a_txt = f"{self.typed_buffer}_" if self.typed_buffer else f"{math.degrees(eff_ang):.2f}°"
            context.area.header_text_set(
                f"Transportador de Guías | Ángulo: {a_txt} | [Ej: 30 o 1:12 o 25% + Enter] o Clic para crear Línea Guía"
            )

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)
        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        self.center_pt = Vector((0.0, 0.0, 0.0))
        self.plane_code = 3
        self.plane_locked = False
        _ow, xw, _yw, zw, _ = get_working_axes_world(context)
        self.axis_world = zw.copy()
        self.ref_arm_dir = xw.copy()
        self.current_angle_rad = 0.0
        self.typed_buffer = ""
        self.step = 0
        self.last_mouse = (mx, my)

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        self._refresh(context, mx, my)
        if event.type == 'LEFTMOUSE':
            self.step = 1
            fb = xw if abs(self.axis_world.dot(xw)) < 0.9 else Vector((0.0, 1.0, 0.0))
            self.ref_arm_dir = (fb - self.axis_world * fb.dot(self.axis_world)).normalized()
            self._refresh(context, mx, my)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            OVERLAY_STATE.track_measurement(context, event)
        if context.area is not None:
            context.area.tag_redraw()
        if event.type in NAVIGATION_EVENTS or (event.alt and event.type == 'Z'):
            return {'PASS_THROUGH'}

        ax = _axis_code_from_key_event(event)
        if ax is not None and self.step in (0, 1):
            self.plane_locked = True
            self._set_plane_code(context, ax)
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if self.step == 2 and event.value == 'PRESS':
            ch = None
            uni = getattr(event,"unicode","")
            if uni in (':','%','°'):
                ch = uni
            elif event.type == 'SEMI_COLON' and event.shift:
                ch = ':'
            elif event.type == 'FIVE' and event.shift:
                ch = '%'
            elif event.type in DIGIT_KEY_MAP or event.type == 'COMMA':
                ch = '.' if event.type == 'COMMA' else DIGIT_KEY_MAP[event.type]
            if ch is not None:
                if ch == '-' and self.typed_buffer:
                    return {'RUNNING_MODAL'}
                self.typed_buffer += ch
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            if event.type == 'BACK_SPACE' and self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                OVERLAY_STATE.typed_buffer = self.typed_buffer
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            if event.type in {'RET','NUMPAD_ENTER'}:
                if not OVERLAY_STATE.measure_error and self._commit_guide_angle(context,self.effective_angle):
                    self._cleanup(context)
                    return {'FINISHED'}
                return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh(context, *self.last_mouse)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            self._refresh(context, *self.last_mouse)
            if self.step == 0:
                self.step = 1
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            if self.step == 1:
                self.step = 2
                self._refresh(context, *self.last_mouse)
                return {'RUNNING_MODAL'}
            if not OVERLAY_STATE.measure_error and self._commit_guide_angle(context,self.effective_angle):
                self._cleanup(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._cleanup(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._cleanup(context)

    def _cleanup(self, context):
        OVERLAY_STATE.clear()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()
