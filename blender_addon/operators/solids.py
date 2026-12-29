"""Inspección de sólidos, intersecciones, suavizado por ángulo y booleanas."""
import bpy

from ..hierarchy import (
    KERNEL,
    create_sketch_group_object,
    delete_sketch_group_hierarchy,
    ensure_sketch_context,
    get_editing_context_object,
    get_effective_world_matrix,
    is_descendant_of,
    is_sketch_group,
    is_sketch_section_plane,
    is_sketch_group_locked,
    is_sketch_object,
    refresh_scene_attenuation,
    set_object_world_matrix,
    sync_rust_to_blender_mesh,
)
from .snap import _mat4_to_cols_array


# =============================================================================
# 17. FASE B (v1.3.0): INTERSECT FACES, SOLID TOOLS, SOFTEN ANGULAR Y FLIP 3D
# =============================================================================
def get_selected_level_groups(context):
    """Devuelve `(target_b, cutters_a_list, all_selected_groups)` en el nivel jerárquico actual."""
    edit_obj = get_editing_context_object(context)
    sel_groups = [
        o for o in context.selected_objects
        if is_sketch_group(o) and o != edit_obj and o.parent == edit_obj
    ]
    act = context.active_object
    if len(sel_groups) < 2:
        t = act if (act in sel_groups) else (sel_groups[0] if sel_groups else None)
        return t, [], sel_groups

    if act in sel_groups:
        target_b = act
        cutters_a = [o for o in sel_groups if o != act]
    else:
        target_b = sel_groups[-1]
        cutters_a = sel_groups[:-1]
    return target_b, cutters_a, sel_groups


def get_group_solid_summary(grp_obj) -> tuple[bool, float, int]:
    """Devuelve `(is_solid, world_volume_m3, non_manifold_edges)` considerando la escala mundial del grupo."""
    if not is_sketch_group(grp_obj):
        return False, 0.0, 0
    if any(not is_sketch_section_plane(ch) for ch in grp_obj.children):
        return False, 0.0, 0
    cid = ensure_sketch_context(grp_obj)
    is_sol, vol_loc, nm_cnt = KERNEL.solid_info(int(cid))
    det_scale = abs(get_effective_world_matrix(grp_obj).to_3x3().determinant())
    return bool(is_sol), float(vol_loc) * float(det_scale), int(nm_cnt)


def apply_live_soften_from_settings(context) -> int:
    """Aplica en vivo el ángulo de suavizado (`0°..180°`) y `soften_coplanar` de `scene.sketch_snaps`."""
    if context is None or getattr(context, "scene", None) is None:
        return 0
    snaps = getattr(context.scene, "sketch_snaps", None)
    if snaps is None:
        return 0
    angle_deg = float(snaps.soften_angle_deg)
    coplanar = bool(snaps.soften_coplanar)

    edit_obj = get_editing_context_object(context)
    total_mod = 0

    if edit_obj is not None:
        cid = ensure_sketch_context(edit_obj)
        sel_f, sel_e = KERNEL.selection_counts(cid)
        if sel_f > 0 or sel_e > 0:
            mod = KERNEL.soften_by_angle(int(cid), angle_deg, coplanar, True)
            if mod > 0:
                sync_rust_to_blender_mesh(edit_obj, cid)
                total_mod += int(mod)
        else:
            sel_sub = [
                o for o in context.selected_objects
                if is_sketch_group(o) and o != edit_obj and o.parent == edit_obj and not is_sketch_group_locked(o)
            ]
            if sel_sub:
                for grp in sel_sub:
                    gcid = ensure_sketch_context(grp)
                    mod = KERNEL.soften_by_angle(int(gcid), angle_deg, coplanar, False)
                    if mod > 0:
                        sync_rust_to_blender_mesh(grp, gcid)
                        total_mod += int(mod)
            else:
                mod = KERNEL.soften_by_angle(int(cid), angle_deg, coplanar, False)
                if mod > 0:
                    sync_rust_to_blender_mesh(edit_obj, cid)
                    total_mod += int(mod)
    else:
        targets = [
            o for o in context.selected_objects
            if is_sketch_group(o) and not is_sketch_group_locked(o)
        ]
        if not targets and is_sketch_group(context.active_object) and not is_sketch_group_locked(context.active_object):
            targets = [context.active_object]
        for grp in targets:
            gcid = ensure_sketch_context(grp)
            mod = KERNEL.soften_by_angle(int(gcid), angle_deg, coplanar, False)
            if mod > 0:
                sync_rust_to_blender_mesh(grp, gcid)
                total_mod += int(mod)

    if context.area is not None:
        context.area.tag_redraw()
    return total_mod


class SKETCH_OT_soften_by_angle(bpy.types.Operator):
    """Suaviza o endurece aristas automáticamente según el ángulo entre caras (`0° – 180°`) estilo SketchUp"""

    bl_idname = "sketch_mode.soften_by_angle"
    bl_label = "Suavizar / Alisar Aristas (Soften / Smooth)"
    bl_options = {'REGISTER', 'UNDO'}

    max_angle_deg: bpy.props.FloatProperty(
        name="Ángulo límite (°)",
        description="Las aristas cuyo ángulo diedro sea menor o igual a este valor se suavizan (SOFT)",
        default=20.0,
        min=0.0,
        max=180.0,
        step=100,
        precision=1,
    )
    soften_coplanar: bpy.props.BoolProperty(
        name="Suavizar Coplanares",
        description="Suavizar también aristas divisorias entre caras coplanares (0°)",
        default=False,
    )

    def invoke(self, context, event):
        snaps = getattr(context.scene, "sketch_snaps", None)
        if snaps is not None:
            self.max_angle_deg = float(snaps.soften_angle_deg)
            self.soften_coplanar = bool(snaps.soften_coplanar)
        return context.window_manager.invoke_props_dialog(self, width=300)

    def execute(self, context):
        snaps = getattr(context.scene, "sketch_snaps", None)
        if snaps is not None:
            snaps["soften_angle_deg"] = float(self.max_angle_deg)
            snaps["soften_coplanar"] = bool(self.soften_coplanar)

        edit_obj = get_editing_context_object(context)
        modified = 0
        if edit_obj is not None:
            cid = ensure_sketch_context(edit_obj)
            sel_f, sel_e = KERNEL.selection_counts(cid)
            if sel_f > 0 or sel_e > 0:
                modified = KERNEL.soften_by_angle(
                    int(cid), float(self.max_angle_deg), bool(self.soften_coplanar), True
                )
                if modified > 0:
                    sync_rust_to_blender_mesh(edit_obj, cid)
            else:
                sel_sub = [
                    o for o in context.selected_objects
                    if is_sketch_group(o) and o != edit_obj and o.parent == edit_obj and not is_sketch_group_locked(o)
                ]
                if sel_sub:
                    for grp in sel_sub:
                        gcid = ensure_sketch_context(grp)
                        m = KERNEL.soften_by_angle(
                            int(gcid), float(self.max_angle_deg), bool(self.soften_coplanar), False
                        )
                        if m > 0:
                            sync_rust_to_blender_mesh(grp, gcid)
                            modified += int(m)
                else:
                    modified = KERNEL.soften_by_angle(
                        int(cid), float(self.max_angle_deg), bool(self.soften_coplanar), False
                    )
                    if modified > 0:
                        sync_rust_to_blender_mesh(edit_obj, cid)
        else:
            for grp in context.selected_objects:
                if is_sketch_group(grp) and not is_sketch_group_locked(grp):
                    gcid = ensure_sketch_context(grp)
                    m = KERNEL.soften_by_angle(
                        int(gcid), float(self.max_angle_deg), bool(self.soften_coplanar), False
                    )
                    if m > 0:
                        sync_rust_to_blender_mesh(grp, gcid)
                        modified += int(m)

        if context.area is not None:
            context.area.tag_redraw()
        return {'FINISHED'}


class SKETCH_OT_intersect_faces(bpy.types.Operator):
    """Calcula intersecciones exactas 3D en f64 e inserta las líneas de corte en el Grupo actual (Intersect Faces)"""

    bl_idname = "sketch_mode.intersect_faces"
    bl_label = "Intersecar Caras (Intersect Faces)"
    bl_options = {'REGISTER', 'UNDO'}

    scope: bpy.props.EnumProperty(
        name="Ámbito",
        items=[
            ('MODEL', "Con el Modelo (With Model)", "Interseca contra todos los grupos y geometría visible de la escena"),
            ('CONTEXT', "Con el Contexto (With Context)", "Interseca únicamente contra la geometría y subgrupos del nivel actual"),
            ('SELECTION', "Con la Selección (With Selection)", "Interseca únicamente las caras seleccionadas entre sí"),
        ],
        default='MODEL',
    )

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        act = context.active_object
        target_obj = edit_obj
        if target_obj is None:
            if is_sketch_group(act) and not is_sketch_group_locked(act):
                target_obj = act
            else:
                self.report({'WARNING'}, "Entra a un Grupo Sketch o selecciona un Grupo desbloqueado para Intersecar Caras")
                return {'CANCELLED'}

        dst_cid = ensure_sketch_context(target_obj)
        sel_f, _ = KERNEL.selection_counts(dst_cid)
        if self.scope == 'SELECTION' and sel_f < 2:
            self.report({'INFO'}, "Selecciona al menos 2 caras que se crucen para 'Intersecar con la Selección'")
            return {'CANCELLED'}

        inv_dst = get_effective_world_matrix(target_obj).inverted_safe()
        other_instances = []
        candidates = context.view_layer.objects if context.view_layer is not None else bpy.data.objects

        if self.scope in ('MODEL', 'CONTEXT'):
            for cand in candidates:
                if cand == target_obj or not is_sketch_object(cand):
                    continue
                if hasattr(cand, "visible_get") and not cand.visible_get():
                    continue
                if self.scope == 'CONTEXT' and not is_descendant_of(cand, target_obj):
                    continue
                ccid = ensure_sketch_context(cand)
                _, _, f_cnt = KERNEL.context_stats(ccid)
                if f_cnt == 0:
                    continue
                rel_mat = inv_dst @ get_effective_world_matrix(cand)
                other_instances.append((int(ccid), _mat4_to_cols_array(rel_mat)))

        cuts = KERNEL.intersect_faces(int(dst_cid), self.scope, other_instances)
        if cuts > 0:
            sync_rust_to_blender_mesh(target_obj, dst_cid)
            if context.area is not None:
                context.area.tag_redraw()
            self.report({'INFO'}, f"Intersecar Caras ({self.scope}): {cuts} aristas de corte insertadas")
            return {'FINISHED'}

        self.report({'INFO'}, "No se encontraron nuevas intersecciones entre las caras")
        return {'CANCELLED'}


class SKETCH_OT_solid_boolean(bpy.types.Operator):
    """Operaciones Booleanas Sólidas estilo SketchUp Solid Tools entre Grupos Cerrados (Watertight)"""

    bl_idname = "sketch_mode.solid_boolean"
    bl_label = "Solid Tools (Booleana Sólida)"
    bl_options = {'REGISTER', 'UNDO'}

    operation: bpy.props.EnumProperty(
        name="Operación",
        items=[
            ('OUTER_SHELL', "Revestimiento (Outer Shell)", "Funde 2+ sólidos conservando solo la envolvente exterior"),
            ('UNION', "Unión (Union)", "Une 2+ sólidos cerrados disolviendo paredes internas"),
            ('SUBTRACT', "Sustraer (Subtract)", "Resta el grupo cortador al grupo objetivo activo y elimina el cortador"),
            ('TRIM', "Recortar (Trim)", "Resta el grupo cortador al grupo objetivo conservando intacto el cortador"),
            ('INTERSECT', "Intersecar (Intersect)", "Conserva únicamente el volumen común a ambos sólidos"),
            ('SPLIT', "Dividir (Split)", "Divide ambos sólidos en sus partes mutuas (A-B, B-A y A∩B)"),
        ],
        default='UNION',
    )

    def execute(self, context):
        target_b, cutters_a, all_groups = get_selected_level_groups(context)
        if target_b is None or len(all_groups) < 2 or not cutters_a:
            self.report({'WARNING'}, "Selecciona 2 Grupos Sólidos del mismo nivel (el activo es el Objetivo)")
            return {'CANCELLED'}

        participating = all_groups if self.operation in ('UNION', 'OUTER_SHELL') else [cutters_a[0], target_b]
        for grp in participating:
            if is_sketch_group_locked(grp) and not (self.operation == 'TRIM' and grp == cutters_a[0]):
                self.report({'WARNING'}, f"'{grp.name}' está bloqueado (desbloquéalo antes de operar)")
                return {'CANCELLED'}
            if any(not is_sketch_section_plane(ch) for ch in grp.children):
                self.report({'WARNING'}, f"'{grp.name}' contiene subgrupos anidados; explótalos primero")
                return {'CANCELLED'}
            is_sol, _vol, nm = get_group_solid_summary(grp)
            if not is_sol:
                self.report(
                    {'WARNING'},
                    f"'{grp.name}' no es un sólido cerrado ({nm} aristas abiertas o internas)",
                )
                return {'CANCELLED'}

        parent_grp = target_b.parent
        mat_b = get_effective_world_matrix(target_b).copy()
        inv_b = mat_b.inverted_safe()

        # Para UNION y OUTER_SHELL con 2+ grupos, plegar iterativamente sobre el espacio local de `target_b`
        if self.operation in ('UNION', 'OUTER_SHELL') and len(cutters_a) >= 1:
            acc_cid = int(ensure_sketch_context(target_b))
            for cutter in cutters_a:
                cid_a = int(ensure_sketch_context(cutter))
                rel_mat = inv_b @ get_effective_world_matrix(cutter)
                try:
                    res_cids = KERNEL.solid_boolean(
                        cid_a, _mat4_to_cols_array(rel_mat), acc_cid, self.operation
                    )
                except ValueError as exc:
                    self.report({'WARNING'}, str(exc))
                    return {'CANCELLED'}
                if not res_cids:
                    self.report({'WARNING'}, "La unión sólida produjo un resultado vacío")
                    return {'CANCELLED'}
                acc_cid = int(res_cids[0])

            base_name = "OuterShell_Group" if self.operation == 'OUTER_SHELL' else "Union_Group"
            new_grp = create_sketch_group_object(context, base_name, acc_cid, parent_obj=parent_grp)
            set_object_world_matrix(new_grp, mat_b)
            sync_rust_to_blender_mesh(new_grp, acc_cid)

            for grp in participating:
                delete_sketch_group_hierarchy(grp)

            for s in list(context.selected_objects):
                s.select_set(False)
            new_grp.select_set(True)
            context.view_layer.objects.active = new_grp
            refresh_scene_attenuation(context)
            _, vol_out, _ = get_group_solid_summary(new_grp)
            self.report({'INFO'}, f"{self.operation}: Sólido creado (Vol: {vol_out:.4f} m³)")
            return {'FINISHED'}

        # Operaciones binarias: SUBTRACT, TRIM, INTERSECT, SPLIT (`cutter_a` -> `target_b`)
        cutter_a = cutters_a[0]
        cid_a = int(ensure_sketch_context(cutter_a))
        cid_b = int(ensure_sketch_context(target_b))
        rel_mat = inv_b @ get_effective_world_matrix(cutter_a)

        try:
            out_cids = KERNEL.solid_boolean(
                cid_a, _mat4_to_cols_array(rel_mat), cid_b, self.operation
            )
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}

        if not out_cids:
            if self.operation in ('INTERSECT', 'SPLIT'):
                self.report({'INFO'}, "Los grupos sólidos no tienen volumen de intersección común")
                return {'CANCELLED'}
            # SUBTRACT / TRIM consumió por completo al objetivo
            b_name = target_b.name
            delete_sketch_group_hierarchy(target_b)
            if self.operation != 'TRIM':
                delete_sketch_group_hierarchy(cutter_a)
            refresh_scene_attenuation(context)
            self.report({'INFO'}, f"'{b_name}' fue completamente sustraído")
            return {'FINISHED'}

        name_b = target_b.name
        name_a = cutter_a.name
        created_groups = []
        for idx, ncid in enumerate(out_cids):
            if self.operation in ('SUBTRACT', 'TRIM'):
                g_name = name_b
            elif self.operation == 'INTERSECT':
                g_name = f"Intersect_{name_b}"
            else:
                suffix = ("RestoB", "RestoA", "Comun")[idx] if idx < 3 else f"P{idx + 1}"
                g_name = f"Split_{name_b}_{suffix}"
            ng = create_sketch_group_object(context, g_name, int(ncid), parent_obj=parent_grp)
            set_object_world_matrix(ng, mat_b)
            sync_rust_to_blender_mesh(ng, int(ncid))
            created_groups.append(ng)

        delete_sketch_group_hierarchy(target_b)
        if self.operation != 'TRIM':
            delete_sketch_group_hierarchy(cutter_a)
        else:
            cutter_a.select_set(False)

        for s in list(context.selected_objects):
            if s not in created_groups:
                s.select_set(False)
        for ng in created_groups:
            ng.select_set(True)
        context.view_layer.objects.active = created_groups[0]
        refresh_scene_attenuation(context)
        if context.area is not None:
            context.area.tag_redraw()
        self.report({'INFO'}, f"Solid Tools ({self.operation}): {len(created_groups)} grupo(s) sólido(s) resultante(s)")
        return {'FINISHED'}
