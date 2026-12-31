"""Menú contextual, división de aristas, normales, curvas y suavizado."""
import bpy
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from ..hierarchy import (
    KERNEL,
    can_explode_sketch_group,
    compute_hierarchy_local_bounds,
    ensure_sketch_context,
    get_editing_context_object,
    get_effective_world_matrix,
    is_sketch_group,
    is_sketch_group_locked,
    is_sketch_section_plane,
    set_object_world_matrix,
    sync_rust_to_blender_mesh,
    save_edit_history,
)
from ..viewport_overlay import OVERLAY_STATE
from .groups import _SKETCH_CLIPBOARD
from .input import DIGIT_KEY_MAP, NAVIGATION_EVENTS
from .snap import _mat4_to_cols_array, _pick_level_child_group
from .solids import get_selected_level_groups


# =============================================================================
# 14. DIVIDIR ARISTA, ACCIONES CAD DE CARAS/VOLTEO Y MENÚ CONTEXTUAL (CLIC DERECHO / W)
# =============================================================================
class SKETCH_OT_divide_edge(bpy.types.Operator):
    """Divide una arista en N segmentos iguales con vista previa de puntos rojos en vivo (Shift+D o Clic Derecho)"""

    bl_idname = "sketch_mode.divide_edge"
    bl_label = "Dividir Arista (Divide)"
    bl_options = {'REGISTER', 'UNDO'}

    segments: bpy.props.IntProperty(name="Segmentos", default=2, min=2, max=200)

    def _refresh_preview(self, context):
        div_loc = KERNEL.preview_divide_edge(self.ctx_id, self.edge_id, int(self.segments))
        markers = [
            (self.p1_w, "SQUARE", (1.0, 0.22, 0.18, 1.0), 5.6),
            (self.p2_w, "SQUARE", (1.0, 0.22, 0.18, 1.0), 5.6),
        ]
        for pt in div_loc:
            markers.append((self.obj_mat @ Vector(pt), "SQUARE", (1.0, 0.18, 0.18, 1.0), 6.6))

        OVERLAY_STATE.hover_visible = False
        OVERLAY_STATE.start_pt = None
        OVERLAY_STATE.current_pt = None
        OVERLAY_STATE.typed_prompt = "Segmentos"
        OVERLAY_STATE.measurement = ("Segmentos", str(self.segments))
        OVERLAY_STATE.typed_buffer = self.typed_buffer
        OVERLAY_STATE.extra_3d_batches = [([self.p1_w, self.p2_w], (1.0, 0.25, 0.20, 0.96), 3.4)]
        OVERLAY_STATE.extra_2d_markers = markers

        if context.area is not None:
            seg_len = self.total_len / max(1, int(self.segments))
            s_txt = f"{self.typed_buffer}_" if self.typed_buffer else str(int(self.segments))
            context.area.header_text_set(
                f"Dividir Arista | Segmentos: {s_txt} | Longitud c/u: {seg_len:.4f} m | "
                f"[Mover mouse o escribir Nº + Enter] | [Clic]: Confirmar | [Esc]: Cancelar"
            )

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        if edit_obj is None:
            return {'CANCELLED'}
        cid = ensure_sketch_context(edit_obj)
        _sf, se = KERNEL.get_selection_snapshot(cid)
        if len(se) != 1:
            return {'CANCELLED'}
        try:
            KERNEL.divide_edge(int(cid), int(se[0]), max(2, min(200, int(self.segments))))
            sync_rust_to_blender_mesh(edit_obj, cid)
            return {'FINISHED'}
        except ValueError as err:
            self.report({'WARNING'}, str(err))
            return {'CANCELLED'}

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}
        edit_obj = get_editing_context_object(context)
        if edit_obj is None:
            self.report({'INFO'}, "Entra primero a un SketchGroup para dividir aristas")
            return {'CANCELLED'}

        cid = ensure_sketch_context(edit_obj)
        _sf, se = KERNEL.get_selection_snapshot(cid)
        target_eid = int(se[0]) if len(se) == 1 else None

        mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
        if target_eid is None and context.region is not None and context.region_data is not None:
            orig = view3d_utils.region_2d_to_origin_3d(context.region, context.region_data, (mx, my))
            dvec = view3d_utils.region_2d_to_vector_3d(context.region, context.region_data, (mx, my)).normalized()
            k, eid = KERNEL.pick_element_at(
                int(cid),
                [float(orig.x), float(orig.y), float(orig.z)],
                [float(dvec.x), float(dvec.y), float(dvec.z)],
                _mat4_to_cols_array(context.region_data.perspective_matrix),
                _mat4_to_cols_array(get_effective_world_matrix(edit_obj)),
                [float(context.region.width), float(context.region.height)],
                [mx, my],
                14.0,
            )
            if k == "EDGE":
                target_eid = int(eid)

        if target_eid is None:
            self.report({'INFO'}, "Selecciona una sola arista (o apunta sobre ella) para usar Dividir Arista")
            return {'CANCELLED'}

        endpts = KERNEL.get_edge_endpoints(int(cid), int(target_eid))
        if endpts is None:
            return {'CANCELLED'}

        self.edit_obj = edit_obj
        self.ctx_id = int(cid)
        self.edge_id = int(target_eid)
        self.obj_mat = get_effective_world_matrix(edit_obj)
        self.p1_w = self.obj_mat @ Vector(endpts[0])
        self.p2_w = self.obj_mat @ Vector(endpts[1])
        self.total_len = (self.p2_w - self.p1_w).length
        self.segments = 2
        self.typed_buffer = ""

        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        self._refresh_preview(context)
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

        if event.value == 'PRESS' and event.type in DIGIT_KEY_MAP:
            ch = DIGIT_KEY_MAP[event.type]
            if ch.isdigit():
                self.typed_buffer += ch
                try:
                    self.segments = max(2, min(200, int(self.typed_buffer)))
                except ValueError:
                    pass
                self._refresh_preview(context)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS' and event.type == 'BACK_SPACE':
            if self.typed_buffer:
                self.typed_buffer = self.typed_buffer[:-1]
                if self.typed_buffer:
                    try:
                        self.segments = max(2, min(200, int(self.typed_buffer)))
                    except ValueError:
                        pass
                self._refresh_preview(context)
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE' and not self.typed_buffer:
            region, rv3d = context.region, context.region_data
            if region is not None and rv3d is not None:
                a2d = view3d_utils.location_3d_to_region_2d(region, rv3d, self.p1_w)
                b2d = view3d_utils.location_3d_to_region_2d(region, rv3d, self.p2_w)
                if a2d is not None and b2d is not None:
                    ab = b2d - a2d
                    l2 = ab.length_squared
                    if l2 > 25.0:
                        m2d = Vector((float(event.mouse_region_x), float(event.mouse_region_y)))
                        t = max(0.0, min(1.0, (m2d - a2d).dot(ab) / l2))
                        self.segments = max(2, min(24, 2 + int(t * 14.0)))
                        self._refresh_preview(context)
            return {'RUNNING_MODAL'}

        if (event.type == 'LEFTMOUSE' and event.value == 'PRESS') or (
            event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'}
        ):
            if self.typed_buffer:
                try:
                    self.segments = max(2, min(200, int(self.typed_buffer)))
                except ValueError:
                    pass
            try:
                KERNEL.divide_edge(self.ctx_id, self.edge_id, int(self.segments))
                sync_rust_to_blender_mesh(self.edit_obj, self.ctx_id)
            except ValueError as err:
                self.report({'WARNING'}, str(err))
                self._cleanup(context)
                return {'CANCELLED'}
            self._cleanup(context)
            return {'FINISHED'}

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


class SKETCH_OT_reverse_faces(bpy.types.Operator):
    """Invierte la orientación frontal/trasera (Reverse Faces) de las caras seleccionadas o bajo el cursor"""

    bl_idname = "sketch_mode.reverse_faces"
    bl_label = "Invertir Caras (Reverse Faces)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        if edit_obj is None:
            return {'CANCELLED'}
        cid = ensure_sketch_context(edit_obj)
        sf, _se = KERNEL.get_selection_snapshot(cid)
        fids = [int(f) for f in sf]
        if not fids:
            self.report({'INFO'}, "Selecciona primero una o más caras para invertir su orientación")
            return {'CANCELLED'}
        changed = KERNEL.reverse_faces(int(cid), fids)
        if changed > 0:
            sync_rust_to_blender_mesh(edit_obj, cid)
            if context.area is not None:
                context.area.tag_redraw()
            return {'FINISHED'}
        return {'CANCELLED'}


class SKETCH_OT_orient_faces(bpy.types.Operator):
    """Orienta sólidos cerrados hacia fuera y superficies abiertas según la cara seleccionada"""

    bl_idname = "sketch_mode.orient_faces"
    bl_label = "Orientar Caras Conectadas (Orient Faces)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        if edit_obj is None:
            return {'CANCELLED'}
        cid = ensure_sketch_context(edit_obj)
        sf, _se = KERNEL.get_selection_snapshot(cid)
        if not sf:
            self.report({'INFO'}, "Selecciona una cara de referencia para orientar las caras conectadas")
            return {'CANCELLED'}
        changed = KERNEL.orient_faces(int(cid), int(sf[0]))
        if changed > 0:
            sync_rust_to_blender_mesh(edit_obj, cid)
        if context.area is not None:
            context.area.tag_redraw()
        self.report({'INFO'}, f"Orientadas {changed} caras conectadas")
        return {'FINISHED'}


class SKETCH_OT_soften_edges(bpy.types.Operator):
    """Suaviza, endurece, oculta o muestra aristas de la selección o de todo el Grupo activo"""

    bl_idname = "sketch_mode.soften_edges"
    bl_label = "Suavizar / Mostrar Aristas"
    bl_options = {'REGISTER', 'UNDO'}

    action: bpy.props.EnumProperty(
        name="Acción",
        items=[
            ('SOFTEN', "Suavizar (Soften)", "Suaviza las aristas seleccionadas"),
            ('UNSOFTEN_UNHIDE', "Endurecer / Mostrar", "Restaura aristas seleccionadas a bordes duros visibles"),
            ('HIDE', "Ocultar Aristas", "Oculta las líneas seleccionadas conservando sus caras"),
            ('UNHIDE_ALL', "Mostrar Todas las Ocultas", "Muestra todas las aristas ocultas del Grupo actual"),
        ],
        default='SOFTEN',
    )

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        if edit_obj is None:
            return {'CANCELLED'}
        cid = ensure_sketch_context(edit_obj)
        if self.action == 'UNHIDE_ALL':
            changed = KERNEL.unhide_edges(int(cid))
        else:
            _sf, se = KERNEL.get_selection_snapshot(cid)
            eids = [int(e) for e in se]
            if not eids:
                self.report({'INFO'}, "Selecciona aristas primero")
                return {'CANCELLED'}
            changed = KERNEL.apply_eraser_action(int(cid), self.action, eids, [], [])
        if changed > 0:
            sync_rust_to_blender_mesh(edit_obj, cid)
            if context.area is not None:
                context.area.tag_redraw()
            return {'FINISHED'}
        return {'CANCELLED'}


class SKETCH_OT_flip_along(bpy.types.Operator):
    """Voltea (Espejo -1) la selección o subgrupo según el eje Rojo X, Verde Y o Azul Z (Flip Along)"""

    bl_idname = "sketch_mode.flip_along"
    bl_label = "Voltear según Eje (Flip Along)"
    bl_options = {'REGISTER', 'UNDO'}

    axis: bpy.props.EnumProperty(
        name="Eje",
        items=[
            ('X', "Rojo (X)", "Voltear sobre el eje X"),
            ('Y', "Verde (Y)", "Voltear sobre el eje Y"),
            ('Z', "Azul (Z)", "Voltear sobre el eje Z"),
        ],
        default='X',
    )

    def execute(self, context):
        s_xyz = [
            -1.0 if self.axis == 'X' else 1.0,
            -1.0 if self.axis == 'Y' else 1.0,
            -1.0 if self.axis == 'Z' else 1.0,
        ]
        edit_obj = get_editing_context_object(context)
        act = context.active_object

        if edit_obj is not None:
            cid = ensure_sketch_context(edit_obj)
            f_cnt, e_cnt = KERNEL.selection_counts(cid)
            if f_cnt > 0 or e_cnt > 0:
                b = KERNEL.selection_bounds(cid)
                if b is None:
                    return {'CANCELLED'}
                piv = [(b[0][i] + b[1][i]) * 0.5 for i in range(3)]
                KERNEL.apply_scale_selection(int(cid), piv, s_xyz, None)
                sync_rust_to_blender_mesh(edit_obj, cid)
                if context.area is not None:
                    context.area.tag_redraw()
                return {'FINISHED'}

        target_grp = None
        if is_sketch_group(act) and act != edit_obj and act.select_get():
            target_grp = act
        if target_grp is not None:
            if is_sketch_group_locked(target_grp):
                self.report({'WARNING'}, f"'{target_grp.name}' está bloqueado")
                return {'CANCELLED'}
            b_grp = compute_hierarchy_local_bounds(target_grp)
            if b_grp is None:
                return {'CANCELLED'}
            center_loc = (b_grp[0] + b_grp[1]) * 0.5
            gcid = ensure_sketch_context(target_grp)
            has_children = any(not is_sketch_section_plane(ch) for ch in target_grp.children)
            if not has_children and target_grp.data is not None and target_grp.data.users <= 1:
                KERNEL.select_all(int(gcid), True)
                KERNEL.apply_scale_selection(
                    int(gcid), [float(center_loc.x), float(center_loc.y), float(center_loc.z)], s_xyz, None
                )
                KERNEL.clear_selection(int(gcid))
                sync_rust_to_blender_mesh(target_grp, gcid)
            else:
                orig_m = get_effective_world_matrix(target_grp)
                m_loc = Matrix.Diagonal((s_xyz[0], s_xyz[1], s_xyz[2], 1.0))
                new_m = orig_m @ Matrix.Translation(center_loc) @ m_loc @ Matrix.Translation(-center_loc)
                set_object_world_matrix(target_grp, new_m)
            if context.view_layer is not None:
                context.view_layer.update()
            return {'FINISHED'}

        self.report({'INFO'}, "Selecciona caras, aristas o un Subgrupo para voltear")
        return {'CANCELLED'}


class VIEW3D_MT_blendsketch_context(bpy.types.Menu):
    bl_idname = "VIEW3D_MT_blendsketch_context"
    bl_label = "BlendSketch"

    def draw(self, context):
        layout = self.layout
        edit_obj = get_editing_context_object(context)
        act = context.active_object
        sel_f, sel_e = 0, 0
        if edit_obj is not None:
            sel_f, sel_e = KERNEL.selection_counts(ensure_sketch_context(edit_obj))

        has_subgrp = is_sketch_group(act) and act != edit_obj and act.select_get()
        has_clip = (
            _SKETCH_CLIPBOARD.get("geom_blob") is not None
            or bool(_SKETCH_CLIPBOARD.get("group_snapshots"))
        )

        if edit_obj is not None:
            layout.operator("sketch_mode.recalculate_normals", icon='NORMALS_FACE')
            clean_row = layout.row()
            clean_row.operator_context = 'INVOKE_REGION_WIN'
            clean_row.operator("sketch_mode.clean_up", icon='BRUSH_DATA')
        if sel_e:
            layout.operator("sketch_mode.bevel_edges", icon='MOD_BEVEL')
        if sel_e == 1:
            layout.operator("sketch_mode.divide_edge", text="Dividir Arista (Divide)...", icon='MOD_MULTIRES')
        if sel_e >= 2:
            face_row = layout.row()
            face_row.operator_context = 'INVOKE_REGION_WIN'
            face_row.operator("sketch_mode.make_faces", icon='FACESEL')
            op_w = layout.operator("sketch_mode.curve_action", text="Soldar Aristas en Curva (Weld Edges)", icon='IPO_BEZIER')
            op_w.action = 'WELD'
        if sel_e >= 1:
            op_ec = layout.operator("sketch_mode.curve_action", text="Explotar Curva (Explode Curve)", icon='IPO_LINEAR')
            op_ec.action = 'EXPLODE'
            layout.separator()

        if sel_f > 0:
            layout.operator("sketch_mode.reverse_faces", text="Invertir Caras (Reverse Faces)", icon='NORMALS_FACE')
            layout.operator("sketch_mode.orient_faces", text="Orientar Caras Conectadas (Orient Faces)", icon='ORIENTATION_NORMAL')
            layout.separator()

        if edit_obj is not None or has_subgrp:
            layout.label(text="Intersecar Caras (Intersect Faces):", icon='MOD_BOOLEAN')
            op_im = layout.operator("sketch_mode.intersect_faces", text="Con el Modelo (With Model)")
            op_im.scope = 'MODEL'
            op_ic = layout.operator("sketch_mode.intersect_faces", text="Con el Contexto (With Context)")
            op_ic.scope = 'CONTEXT'
            if sel_f >= 2:
                op_is = layout.operator("sketch_mode.intersect_faces", text="Con la Selección (With Selection)")
                op_is.scope = 'SELECTION'
            layout.separator()

        if sel_f > 0 or sel_e > 0:
            layout.label(text="Seleccionar:", icon='RESTRICT_SELECT_OFF')
            if sel_f > 0:
                op_be = layout.operator("sketch_mode.select_action", text="Aristas de Contorno (Bounding Edges)")
                op_be.action = 'BOUNDING_EDGES'
            op_cf = layout.operator("sketch_mode.select_action", text="Caras Conectadas")
            op_cf.action = 'CONNECTED_FACES'
            op_ac = layout.operator("sketch_mode.select_action", text="Todo lo Conectado (Triple Clic)")
            op_ac.action = 'ALL_CONNECTED'
            op_iv = layout.operator("sketch_mode.select_action", text="Invertir Selección (Ctrl+Shift+I)")
            op_iv.action = 'INVERT'
            layout.separator()

        if sel_e > 0 or sel_f > 0 or has_subgrp:
            layout.operator(
                "sketch_mode.soften_by_angle",
                text="Suavizar / Alisar Aristas (Ángulo)...",
                icon='MOD_SMOOTH',
            )
            if sel_e > 0:
                op_s = layout.operator("sketch_mode.soften_edges", text="Suavizar Selección Directo", icon='SMOOTHCURVE')
                op_s.action = 'SOFTEN'
                op_h = layout.operator("sketch_mode.soften_edges", text="Ocultar Aristas (Hide)", icon='HIDE_ON')
                op_h.action = 'HIDE'
                op_u = layout.operator("sketch_mode.soften_edges", text="Endurecer / Mostrar Selección", icon='HIDE_OFF')
                op_u.action = 'UNSOFTEN_UNHIDE'
            layout.separator()

        if sel_f > 0:
            layout.label(text="Multi-Push/Pull (Extrude):", icon='MOD_SOLIDIFY')
            prev_ctx = layout.operator_context
            layout.operator_context = 'INVOKE_DEFAULT'
            op_ppn = layout.operator("sketch_mode.multi_push_pull", text="Push/Pull por Normales / Curvas", icon='ORIENTATION_NORMAL')
            op_ppn.mode = 'NORMALS'
            op_ppi = layout.operator("sketch_mode.multi_push_pull", text="Push/Pull Individual (Por Cara)", icon='FACESEL')
            op_ppi.mode = 'INDIVIDUAL'
            op_ppv = layout.operator("sketch_mode.multi_push_pull", text="Push/Pull Vectorial / Eje Libre", icon='ORIENTATION_GLOBAL')
            op_ppv.mode = 'VECTOR'
            layout.operator_context = prev_ctx
            layout.separator()

        if sel_f > 0 or sel_e > 0 or has_subgrp:
            layout.label(text="Voltear / Simetría (Flip):", icon='MOD_MIRROR')
            prev_ctx = layout.operator_context
            layout.operator_context = 'INVOKE_DEFAULT'
            layout.operator(
                "sketch_mode.flip_planes",
                text="Planos de Simetría 3D Interactivo (Shift+M / Ctrl Copia)",
                icon='AXIS_TOP',
            )
            layout.operator_context = prev_ctx
            op_fx = layout.operator("sketch_mode.flip_along", text="Voltear Rápido en Rojo (X)")
            op_fx.axis = 'X'
            op_fy = layout.operator("sketch_mode.flip_along", text="Voltear Rápido en Verde (Y)")
            op_fy.axis = 'Y'
            op_fz = layout.operator("sketch_mode.flip_along", text="Voltear Rápido en Azul (Z)")
            op_fz.axis = 'Z'
            layout.separator()

        _t_b, _c_list, sel_lvl_groups = get_selected_level_groups(context)
        if len(sel_lvl_groups) >= 2:
            layout.label(text=f"Solid Tools ({len(sel_lvl_groups)} Grupos):", icon='MESH_CUBE')
            for op_code, op_txt, op_ic in (
                ('OUTER_SHELL', "Revestimiento (Outer Shell)", 'MOD_SOLIDIFY'),
                ('UNION', "Unión (Union)", 'SELECT_EXTEND'),
                ('SUBTRACT', "Sustraer (Subtract)", 'SELECT_SUBTRACT'),
                ('TRIM', "Recortar sin borrar Cortador (Trim)", 'MOD_BOOLEAN'),
                ('INTERSECT', "Intersección Sólida (Intersect)", 'SELECT_INTERSECT'),
                ('SPLIT', "Dividir Sólidos (Split)", 'MOD_EXPLODE'),
            ):
                op_sb = layout.operator("sketch_mode.solid_boolean", text=op_txt, icon=op_ic)
                op_sb.operation = op_code
            layout.separator()

        if sel_f > 0 or sel_e > 0 or has_subgrp or has_clip:
            if sel_f > 0 or sel_e > 0 or has_subgrp:
                op_cp = layout.operator("sketch_mode.clipboard_action", text="Copiar (Ctrl+C)", icon='COPYDOWN')
                op_cp.action = 'COPY'
                op_ct = layout.operator("sketch_mode.clipboard_action", text="Cortar (Ctrl+X)", icon='PASTEDOWN')
                op_ct.action = 'CUT'
            if has_clip:
                op_pp = layout.operator("sketch_mode.clipboard_action", text="Pegar en su Sitio (Ctrl+Shift+V)", icon='PASTEDOWN')
                op_pp.action = 'PASTE_IN_PLACE'
            layout.separator()

        if sel_f > 0 or sel_e > 0 or has_subgrp:
            layout.operator("sketch_mode.make_group", text="Crear Subgrupo (Ctrl+G)", icon='OUTLINER_OB_GROUP_INSTANCE')
            prev_c = layout.operator_context
            layout.operator_context = 'INVOKE_DEFAULT'
            layout.operator("sketch_mode.make_component", text="Crear Componente (Alt+G)...", icon='LINKED')
            layout.operator_context = prev_c
            op_hs = layout.operator("sketch_mode.visibility_action", text="Ocultar Selección (Hide)", icon='HIDE_ON')
            op_hs.action = 'HIDE_SELECTED'
            layout.operator("sketch_mode.delete_selected", text="Eliminar Selección (X)", icon='TRASH')

        if is_sketch_section_plane(act):
            layout.separator()
            layout.label(text=f"Section Plane '{act.name}':", icon='MOD_BOOLEAN')
            op_st = layout.operator(
                "sketch_mode.section_action",
                text="Desactivar Corte" if bool(act.get("section_active", True)) else "Activar Corte",
                icon='CHECKBOX_HLT' if bool(act.get("section_active", True)) else 'CHECKBOX_DEHLT',
            )
            op_st.action = 'TOGGLE_ACTIVE'
            op_sr = layout.operator("sketch_mode.section_action", text="Invertir Dirección de Corte", icon='ARROW_LEFTRIGHT')
            op_sr.action = 'REVERSE'
            layout.operator("sketch_mode.create_group_from_slice", text="Crear Grupo desde Corte (2D)", icon='MESH_PLANE')
            op_sd = layout.operator("sketch_mode.section_action", text="Eliminar Section Plane", icon='TRASH')
            op_sd.action = 'DELETE'

        if has_subgrp:
            is_lck = is_sketch_group_locked(act)
            lck_lbl = f"Desbloquear '{act.name}'" if is_lck else f"Bloquear '{act.name}' (Lock)"
            layout.operator("sketch_mode.toggle_lock_group", text=lck_lbl, icon='UNLOCKED' if is_lck else 'LOCKED')
            if not is_lck:
                layout.operator("sketch_mode.enter_selected_group", text=f"Editar '{act.name}'", icon='EDITMODE_HLT')
                if can_explode_sketch_group(act):
                    layout.operator("sketch_mode.explode_group", text="Explotar Subgrupo", icon='MOD_EXPLODE')
                if act.data is not None and act.data.users > 1:
                    layout.operator("sketch_mode.make_unique", text="Hacer Único (Make Unique)", icon='DUPLICATE')

        if edit_obj is not None:
            layout.separator()
            layout.operator("sketch_mode.set_axes", text="Orientar Ejes Locales (3 Clics)", icon='EMPTY_AXIS')
            if bool(edit_obj.get("sketch_axes_custom", False)):
                layout.operator("sketch_mode.reset_axes", text="Restablecer Ejes Locales", icon='LOOP_BACK')
            layout.operator("sketch_mode.protractor_guide", text="Transportador de Guías (Ángulo / Pendiente)", icon='DRIVER_ROTATIONAL_DIFFERENCE')
            layout.separator()
            snaps = getattr(context.scene, "sketch_snaps", None)
            hr_on = bool(getattr(snaps, "hide_rest_of_model", False)) if snaps is not None else False
            op_hr = layout.operator(
                "sketch_mode.visibility_action",
                text="Mostrar Resto del Modelo" if hr_on else "Ocultar Resto del Modelo (Aislar)",
                icon='RESTRICT_VIEW_OFF' if hr_on else 'RESTRICT_VIEW_ON',
            )
            op_hr.action = 'TOGGLE_HIDE_REST'
            op_ua = layout.operator("sketch_mode.visibility_action", text="Mostrar Todo lo Oculto en este Nivel", icon='HIDE_OFF')
            op_ua.action = 'UNHIDE_ALL'
            layout.operator("sketch_mode.exit_context", text=f"Salir de '{edit_obj.name}' (Esc)", icon='LOOP_BACK')


class SKETCH_OT_context_menu(bpy.types.Operator):
    """Abre el menú contextual estilo SketchUp (seleccionando automáticamente el elemento bajo el clic derecho si no había selección)"""

    bl_idname = "sketch_mode.context_menu"
    bl_label = "Menú Contextual BlendSketch"

    @classmethod
    def poll(cls, context):
        return get_editing_context_object(context) is not None

    def invoke(self, context, event):
        edit_obj = get_editing_context_object(context)
        if edit_obj is None:
            return {'PASS_THROUGH'}
        cid = ensure_sketch_context(edit_obj)
        sel_f, sel_e = KERNEL.selection_counts(cid)
        act = context.active_object
        has_subgrp = is_sketch_group(act) and act != edit_obj and act.select_get()

        # Si no hay nada seleccionado al hacer Clic Derecho, seleccionar el elemento bajo el cursor igual que en SketchUp
        if (
            sel_f == 0
            and sel_e == 0
            and not has_subgrp
            and context.region is not None
            and context.region_data is not None
        ):
            mx, my = float(event.mouse_region_x), float(event.mouse_region_y)
            hit_grp, grp_t = _pick_level_child_group(context, mx, my, edit_obj)
            orig = view3d_utils.region_2d_to_origin_3d(context.region, context.region_data, (mx, my))
            dvec = view3d_utils.region_2d_to_vector_3d(context.region, context.region_data, (mx, my)).normalized()
            mat_cols = _mat4_to_cols_array(get_effective_world_matrix(edit_obj))
            k, eid = KERNEL.pick_element_at(
                int(cid),
                [float(orig.x), float(orig.y), float(orig.z)],
                [float(dvec.x), float(dvec.y), float(dvec.z)],
                _mat4_to_cols_array(context.region_data.perspective_matrix),
                mat_cols,
                [float(context.region.width), float(context.region.height)],
                [mx, my],
                13.0,
            )
            elem_t = float('inf')
            if k in ("EDGE", "FACE"):
                pf = KERNEL.pick_face(int(cid), [float(orig.x), float(orig.y), float(orig.z)], [float(dvec.x), float(dvec.y), float(dvec.z)], mat_cols)
                if pf is not None:
                    elem_t = max((Vector(pf.hit_world) - orig).dot(dvec), 1e-4)
            if hit_grp is not None and (k == "NONE" or grp_t <= elem_t + 1e-3):
                for s in list(context.selected_objects):
                    s.select_set(False)
                hit_grp.select_set(True)
                context.view_layer.objects.active = hit_grp
            elif k in ("EDGE", "FACE"):
                KERNEL.select_at_click(int(cid), k, int(eid), 1, False)
                save_edit_history(context)
            if context.area is not None:
                context.area.tag_redraw()

        bpy.ops.wm.call_menu(name=VIEW3D_MT_blendsketch_context.bl_idname)
        return {'FINISHED'}

    def execute(self, context):
        bpy.ops.wm.call_menu(name=VIEW3D_MT_blendsketch_context.bl_idname)
        return {'FINISHED'}


class SKETCH_OT_curve_action(bpy.types.Operator):
    """Suelda aristas conectadas en una Curva (`Weld Edges`) o explota una Curva en segmentos (`Explode Curve`)"""

    bl_idname = "sketch_mode.curve_action"
    bl_label = "Soldar / Explotar Curva"
    bl_options = {'REGISTER', 'UNDO'}

    action: bpy.props.EnumProperty(
        name="Acción",
        items=[
            ('WELD', "Soldar Aristas (Weld Edges)", "Une las aristas continuas seleccionadas en una Curva de 1 clic"),
            ('EXPLODE', "Explotar Curva (Explode Curve)", "Separa la Curva seleccionada en aristas individuales"),
        ],
        default='WELD',
    )

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        if edit_obj is None:
            return {'CANCELLED'}
        cid = ensure_sketch_context(edit_obj)
        if self.action == 'WELD':
            cnt = KERNEL.weld_edges(int(cid))
        else:
            cnt = KERNEL.explode_curves(int(cid))
        if cnt > 0:
            sync_rust_to_blender_mesh(edit_obj, cid)
            if context.area is not None:
                context.area.tag_redraw()
            return {'FINISHED'}
        self.report({'INFO'}, "Selecciona 2+ aristas continuas para soldar, o una curva soldada para explotar")
        return {'CANCELLED'}
