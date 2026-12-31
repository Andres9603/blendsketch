"""Jerarquía, componentes, visibilidad y portapapeles de grupos."""
import bpy
import json
from ..construction import is_measure
from mathutils import Vector

from ..hierarchy import (
    KERNEL,
    can_explode_sketch_group,
    compute_hierarchy_local_bounds,
    clone_native_subtree,
    iter_sketch_group_subtree,
    create_sketch_group_object,
    delete_sketch_group_hierarchy,
    ensure_sketch_context,
    enter_sketch_context,
    exit_sketch_context,
    get_editing_context_object,
    get_effective_world_matrix,
    get_or_create_sketch_object,
    is_descendant_of,
    is_sketch_group,
    is_sketch_group_locked,
    is_sketch_object,
    is_sketch_section_plane,
    list_scene_component_definitions,
    make_component_instance,
    make_object_unique,
    mark_as_sketch_component,
    peek_sketch_object,
    refresh_scene_attenuation,
    reparent_sketch_object_keep_world,
    resolve_selectable_child_group,
    set_object_world_matrix,
    sync_rust_to_blender_mesh,
    save_edit_history,
)
from .snap import (
    _find_editable_sketch_targets,
    _mat4_to_cols_array,
    _pick_level_child_group,
    _raycast_scene_sketch_object,
    pick_viewport_face,
)


# Portapapeles interno CAD para `Copiar` (Ctrl+C), `Cortar` (Ctrl+X) y `Pegar en su Sitio` (`Paste in Place`, Ctrl+Shift+V)
_SKETCH_CLIPBOARD: dict = {
    "geom_blob": None,
    "geom_world_mat": None,
    "group_snapshots": [],
}


# =============================================================================
# 6. OPERADORES DE JERARQUÍA (Doble clic Entrar/Salir, Crear Grupo, Hacer Único)
# =============================================================================
class SKETCH_OT_context_dblclick(bpy.types.Operator):
    """Doble clic sobre cualquier SketchGroup del nivel actual para entrar a editarlo, o doble clic fuera para salir"""

    bl_idname = "sketch_mode.context_dblclick"
    bl_label = "Entrar / Salir de Contexto Sketch"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'PASS_THROUGH'}

        current_edit = get_editing_context_object(context)
        hit_grp, _ = _pick_level_child_group(context, event.mouse_region_x, event.mouse_region_y, current_edit)

        if hit_grp is not None:
            if enter_sketch_context(context, hit_grp):
                return {'FINISHED'}

        hit_raw, _ = _raycast_scene_sketch_object(context, event.mouse_region_x, event.mouse_region_y)
        resolved = resolve_selectable_child_group(hit_raw, current_edit)
        if resolved is not None:
            if enter_sketch_context(context, resolved):
                return {'FINISHED'}

        if current_edit is not None and hit_raw != current_edit:
            exit_sketch_context(context)
            return {'FINISHED'}

        return {'PASS_THROUGH'}


class SKETCH_OT_enter_selected_group(bpy.types.Operator):
    """Entra a editar el SketchGroup seleccionado en el Outliner o Viewport respetando su ruta jerárquica"""

    bl_idname = "sketch_mode.enter_selected_group"
    bl_label = "Editar Grupo Seleccionado"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        if event.type in {'RET', 'NUMPAD_ENTER'}:
            from ..viewport_overlay import OVERLAY_STATE
            obj = context.active_object
            if (context.mode != 'OBJECT' or getattr(context.area, "type", None) != 'VIEW_3D'
                    or getattr(context.region, "type", None) != 'WINDOW' or OVERLAY_STATE.modal_active
                    or not is_sketch_group(obj) or not obj.select_get() or not obj.visible_get()
                    or not obj.is_editable or is_sketch_group_locked(obj)
                    or resolve_selectable_child_group(obj, get_editing_context_object(context)) != obj):
                return {'PASS_THROUGH'}
        return self.execute(context)

    def execute(self, context):
        obj = context.active_object
        if not is_sketch_group(obj):
            self.report({'WARNING'}, "Selecciona un SketchGroup para editarlo")
            return {'CANCELLED'}
        if get_editing_context_object(context) == obj:
            exit_sketch_context(context)
            self.report({'INFO'}, f"Saliste de '{obj.name}'")
        else:
            if not enter_sketch_context(context, obj):
                self.report({'WARNING'}, "No se puede editar el grupo bloqueado")
                return {'CANCELLED'}
            self.report({'INFO'}, f"Editando '{obj.name}' (pulsa Esc o Doble Clic fuera para salir)")
        return {'FINISHED'}


class SKETCH_OT_explode_group(bpy.types.Operator):
    """Desagrupa (Explota) un subgrupo fusionándolo en su Grupo padre; bloquea explotar el último grupo raíz"""

    bl_idname = "sketch_mode.explode_group"
    bl_label = "Explotar Subgrupo Sketch"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        grp_obj = context.active_object
        if not is_sketch_group(grp_obj):
            self.report({'WARNING'}, "Selecciona un SketchGroup para explotarlo")
            return {'CANCELLED'}

        if not can_explode_sketch_group(grp_obj):
            self.report(
                {'WARNING'},
                f"No se puede explotar '{grp_obj.name}': todo modelo de BlendSketch debe permanecer como mínimo dentro de un Grupo",
            )
            return {'CANCELLED'}

        if get_editing_context_object(context) == grp_obj:
            exit_sketch_context(context)

        dst_obj = grp_obj.parent
        dst_ctx = ensure_sketch_context(dst_obj)

        # Promover cualquier subgrupo hijo de `grp_obj` hacia `dst_obj` conservando su posición mundial exacta
        child_subgroups = [child for child in grp_obj.children if not is_measure(child)]
        for child in child_subgroups:
            reparent_sketch_object_keep_world(child, dst_obj)

        src_ctx = ensure_sketch_context(grp_obj)
        v_cnt, e_cnt, _ = KERNEL.context_stats(src_ctx)
        if src_ctx != dst_ctx:
            rel_mat = get_effective_world_matrix(dst_obj).inverted_safe() @ get_effective_world_matrix(grp_obj)
            linear = rel_mat.to_3x3()
            if v_cnt > 0 or e_cnt > 0:
                KERNEL.merge_context_into(src_ctx, dst_ctx, _mat4_to_cols_array(rel_mat))
            lines, points = KERNEL.export_guides(src_ctx)
            for origin, direction in lines:
                KERNEL.add_guide_line(dst_ctx, list(rel_mat @ Vector(origin)), list(linear @ Vector(direction)))
            for pos, anchor in points:
                KERNEL.add_guide_point(dst_ctx, list(rel_mat @ Vector(pos)),
                                       list(rel_mat @ Vector(anchor)) if anchor is not None else None)
            from ..entity_info import styles, STYLES
            dims = KERNEL.export_dimensions(src_ctx)
            labels = styles(dst_obj.data, len(KERNEL.export_dimensions(dst_ctx)))
            for (p1, p2, offset), label in zip(dims, styles(grp_obj.data, len(dims))):
                a, b = rel_mat @ Vector(p1), rel_mat @ Vector(p2)
                if (b-a).length > 1e-6:
                    KERNEL.add_dimension(dst_ctx, list(a), list(b), list(linear @ Vector(offset)))
                    labels.append(label)
            if labels:
                dst_obj.data[STYLES] = json.dumps(labels)
            sync_rust_to_blender_mesh(dst_obj, dst_ctx)
        for child in list(grp_obj.children):
            if is_measure(child):
                bpy.data.objects.remove(child, do_unlink=True)

        old_mesh = grp_obj.data
        grp_name = grp_obj.name
        bpy.data.objects.remove(grp_obj, do_unlink=True)
        if old_mesh is not None and old_mesh.users == 0:
            bpy.data.meshes.remove(old_mesh)

        for sel in list(context.selected_objects):
            sel.select_set(False)
        for child in child_subgroups:
            child.select_set(True)
        dst_obj.select_set(True)
        context.view_layer.objects.active = dst_obj
        refresh_scene_attenuation(context)
        if context.view_layer is not None:
            context.view_layer.update()
        self.report({'INFO'}, f"Grupo '{grp_name}' explotado dentro de '{dst_obj.name}'")
        return {'FINISHED'}


class SKETCH_OT_exit_context(bpy.types.Operator):
    """Sale del Grupo o Componente activo restaurando la visualización normal de la escena"""

    bl_idname = "sketch_mode.exit_context"
    bl_label = "Salir de Grupo"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (get_editing_context_object(context) is not None
                and (bpy.app.background or (context.area is not None and context.area.type == 'VIEW_3D')))

    def invoke(self, context, event):
        if get_editing_context_object(context) is None:
            return {'PASS_THROUGH'}
        exit_sketch_context(context)
        return {'FINISHED'}

    def execute(self, context):
        if exit_sketch_context(context):
            return {'FINISHED'}
        return {'CANCELLED'}


def _selected_group_members(context):
    parent = get_editing_context_object(context)
    selected = []
    for obj in context.selected_objects:
        if obj == parent or is_sketch_section_plane(obj) or is_measure(obj):
            continue
        if obj.parent == parent and obj.library is None and obj.is_editable:
            selected.append(obj)
    return selected


class SKETCH_OT_new_empty_group(bpy.types.Operator):
    """Agrupa la selección actual o crea y abre un SketchGroup vacío"""

    bl_idname = "sketch_mode.new_empty_group"
    bl_label = "Nuevo Grupo Sketch"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        parent_edit = get_editing_context_object(context)
        members = _selected_group_members(context)
        has_geometry = False
        if parent_edit is not None:
            has_geometry = any(KERNEL.selection_counts(ensure_sketch_context(parent_edit)))
        # Una sola selección CAD cerrada conserva el flujo de crear un hermano.
        if has_geometry or len(members) > 1 or any(not is_sketch_group(o) for o in members):
            return bpy.ops.sketch_mode.make_group(only_selection=True)
        new_ctx = KERNEL.create_context()
        loc = context.scene.cursor.location.copy()
        grp_obj = create_sketch_group_object(
            context, "SketchGroup", new_ctx, world_location=loc, parent_obj=parent_edit
        )
        enter_sketch_context(context, grp_obj)
        self.report({'INFO'}, f"Grupo '{grp_obj.name}' creado y abierto en modo BlendSketch")
        return {'FINISHED'}


class SKETCH_OT_make_group(bpy.types.Operator):
    """Agrupa las caras/aristas o Grupos seleccionados dentro del contexto actual (Escena Raíz o Grupo Padre abierto)"""

    bl_idname = "sketch_mode.make_group"
    bl_label = "Agrupar Selección / Volumen"
    bl_options = {'REGISTER', 'UNDO'}

    only_selection: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    def _finalize_extracted_group(
        self,
        context,
        src_obj,
        src_ctx: int,
        new_ctx: int,
        pivot_local,
        extra_child_groups=None,
    ):
        parent_edit = get_editing_context_object(context)
        src_world = get_effective_world_matrix(src_obj)
        pivot_world = src_world @ Vector(pivot_local)
        saved_mats = list(src_obj.data.materials) if (src_obj is not None and src_obj.data is not None) else []

        rem_v, rem_e, _ = KERNEL.context_stats(src_ctx)
        if rem_v == 0 and rem_e == 0 and src_obj != parent_edit and len(src_obj.children) == 0:
            old_mesh = src_obj.data
            bpy.data.objects.remove(src_obj, do_unlink=True)
            if old_mesh is not None and old_mesh.users == 0:
                bpy.data.meshes.remove(old_mesh)
        else:
            sync_rust_to_blender_mesh(src_obj, src_ctx)

        if parent_edit is not None and src_obj == parent_edit:
            grp_obj = create_sketch_group_object(
                context,
                "SketchGroup",
                new_ctx,
                parent_obj=parent_edit,
                local_offset=Vector(pivot_local),
            )
        else:
            grp_obj = create_sketch_group_object(
                context,
                "SketchGroup",
                new_ctx,
                world_location=pivot_world,
                parent_obj=parent_edit,
            )

        if saved_mats and grp_obj.data is not None:
            grp_obj.data.materials.clear()
            for m in saved_mats:
                grp_obj.data.materials.append(m)
            sync_rust_to_blender_mesh(grp_obj, new_ctx, update_blob=False)

        if extra_child_groups:
            for child_grp in extra_child_groups:
                if child_grp != grp_obj and child_grp != parent_edit:
                    reparent_sketch_object_keep_world(child_grp, grp_obj)

        for sel in list(context.selected_objects):
            sel.select_set(False)
        grp_obj.select_set(True)
        context.view_layer.objects.active = grp_obj
        refresh_scene_attenuation(context)
        if context.view_layer is not None:
            context.view_layer.update()

        save_edit_history(context)
        scope_msg = f"dentro de '{parent_edit.name}'" if parent_edit is not None else "en Escena Raíz"
        self.report(
            {'INFO'},
            f"Creado '{grp_obj.name}' {scope_msg}. Doble clic con Select para editarlo",
        )
        return {'FINISHED'}

    def _group_child_groups_only(self, context, sel_child_groups):
        parent_edit = get_editing_context_object(context)
        min_w = Vector((float('inf'), float('inf'), float('inf')))
        max_w = Vector((float('-inf'), float('-inf'), float('-inf')))
        found = False

        for cg in sel_child_groups:
            b = compute_hierarchy_local_bounds(cg)
            if b is None:
                p = get_effective_world_matrix(cg).translation
                min_w = Vector((min(min_w.x, p.x), min(min_w.y, p.y), min(min_w.z, p.z)))
                max_w = Vector((max(max_w.x, p.x), max(max_w.y, p.y), max(max_w.z, p.z)))
                found = True
                continue
            mn, mx = b
            mat_w = get_effective_world_matrix(cg)
            for x in (mn.x, mx.x):
                for y in (mn.y, mx.y):
                    for z in (mn.z, mx.z):
                        pw = mat_w @ Vector((x, y, z))
                        min_w.x = min(min_w.x, pw.x)
                        min_w.y = min(min_w.y, pw.y)
                        min_w.z = min(min_w.z, pw.z)
                        max_w.x = max(max_w.x, pw.x)
                        max_w.y = max(max_w.y, pw.y)
                        max_w.z = max(max_w.z, pw.z)
            found = True

        pivot_world = (min_w + max_w) * 0.5 if found else Vector((0.0, 0.0, 0.0))
        new_ctx = KERNEL.create_context()
        grp_obj = create_sketch_group_object(
            context, "SketchGroup", new_ctx, world_location=pivot_world, parent_obj=parent_edit
        )
        for cg in sel_child_groups:
            if cg != grp_obj and cg != parent_edit:
                reparent_sketch_object_keep_world(cg, grp_obj)

        for sel in list(context.selected_objects):
            sel.select_set(False)
        grp_obj.select_set(True)
        context.view_layer.objects.active = grp_obj
        refresh_scene_attenuation(context)
        if context.view_layer is not None:
            context.view_layer.update()

        save_edit_history(context)
        scope_msg = f"dentro de '{parent_edit.name}'" if parent_edit is not None else "en Escena Raíz"
        self.report({'INFO'}, f"Agrupados {len(sel_child_groups)} grupos en '{grp_obj.name}' {scope_msg}")
        return {'FINISHED'}

    def _run_make_group(self, context, mouse_xy=None):
        parent_edit = get_editing_context_object(context)
        sel_child_groups = _selected_group_members(context) if self.only_selection else [
            o for o in list(context.selected_objects)
            if is_sketch_group(o) and o != parent_edit and o.parent == parent_edit
        ]

        # 1. Prioridad máxima: caras/aristas seleccionadas con Select (+ subgrupos seleccionados del mismo nivel)
        candidates = ([parent_edit] if parent_edit is not None else []) if self.only_selection else _find_editable_sketch_targets(context)
        for cand in candidates:
            cid = ensure_sketch_context(cand)
            f_sel, e_sel = KERNEL.selection_counts(cid)
            if f_sel > 0 or e_sel > 0:
                try:
                    new_ctx, pivot_local = KERNEL.group_selected(cid)
                except Exception as exc:
                    self.report({'WARNING'}, f"No se pudo agrupar selección: {exc}")
                    return {'CANCELLED'}
                return self._finalize_extracted_group(
                    context, cand, cid, new_ctx, pivot_local, extra_child_groups=sel_child_groups
                )

        # 2. Si hay Grupos/Subgrupos seleccionados en el nivel actual (`>= 2`, o `1` explícitamente), anidarlos en un nuevo Grupo contenedor
        if len(sel_child_groups) >= 2 or (self.only_selection and sel_child_groups):
            return self._group_child_groups_only(context, sel_child_groups)
        if self.only_selection:
            return {'CANCELLED'}

        # 3. Sin selección de caras: intentar agrupar el volumen conectado bajo el cursor (o el último creado)
        src_obj = peek_sketch_object(context)
        if src_obj is None:
            if len(sel_child_groups) == 1:
                return self._group_child_groups_only(context, sel_child_groups)
            self.report({'WARNING'}, "Selecciona caras o grupos con Select antes de agrupar")
            return {'CANCELLED'}

        src_ctx = ensure_sketch_context(src_obj)
        picked = None
        if mouse_xy is not None and context.area is not None and context.area.type == 'VIEW_3D':
            picked, _, _ = pick_viewport_face(
                context, mouse_xy[0], mouse_xy[1], obj=src_obj, ctx_id=src_ctx
            )

        if picked is not None:
            seed_face_id = int(picked.face_id)
        else:
            _vf, _eu, _fi, _lv, _le, fids = KERNEL.export_mesh(src_ctx)
            if not fids:
                if len(sel_child_groups) == 1:
                    return self._group_child_groups_only(context, sel_child_groups)
                self.report({'WARNING'}, "Selecciona caras/aristas con Select para agruparlas")
                return {'CANCELLED'}
            seed_face_id = int(fids[-1])

        try:
            new_ctx, pivot_local = KERNEL.extract_volume_group(src_ctx, seed_face_id)
        except Exception as exc:
            self.report({'WARNING'}, f"No se pudo agrupar volumen: {exc}")
            return {'CANCELLED'}

        return self._finalize_extracted_group(context, src_obj, src_ctx, new_ctx, pivot_local)

    def invoke(self, context, event):
        return self._run_make_group(context, mouse_xy=(event.mouse_region_x, event.mouse_region_y))

    def execute(self, context):
        return self._run_make_group(context, mouse_xy=None)


class SKETCH_OT_make_unique(bpy.types.Operator):
    """Convierte una instancia vinculada (Alt+D) en un Componente independiente con su propio ContextId"""

    bl_idname = "sketch_mode.make_unique"
    bl_label = "Hacer Componente Único"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        obj = context.active_object
        if not is_sketch_object(obj) or obj.data is None or obj.data.users <= 1:
            self.report({'INFO'}, "El objeto activo ya es único")
            return {'CANCELLED'}
        make_object_unique(obj)
        self.report({'INFO'}, f"'{obj.name}' ahora tiene un contexto independiente")
        return {'FINISHED'}


def _snapshot_group_tree_for_clipboard(grp_obj) -> dict:
    cid = ensure_sketch_context(grp_obj)
    return {
        "name": grp_obj.name,
        "tag": grp_obj.get("sketch_tag", ""),
        "labels": {k: grp_obj.data[k] for k in ("sketch_leaders", "sketch_dimension_styles") if k in grp_obj.data},
        "blob": bytes(KERNEL.serialize_context(int(cid))),
        "world_mat": get_effective_world_matrix(grp_obj).copy(),
        "native_sources": [ch.name for ch in grp_obj.children if not is_sketch_group(ch) and not is_sketch_section_plane(ch) and not is_measure(ch)],
        "sections": [(ch.name, ch.matrix_parent_inverse.copy(), ch.matrix_basis.copy(),
                      {k: ch[k] for k in ("section_active", "section_reversed", "section_size") if k in ch})
                     for ch in grp_obj.children if is_sketch_section_plane(ch)],
        "children": [
            _snapshot_group_tree_for_clipboard(ch)
            for ch in grp_obj.children
            if is_sketch_group(ch)
        ],
    }


def _instantiate_clipboard_group_tree(context, snap: dict, parent_obj):
    new_cid = KERNEL.deserialize_context(snap["blob"])
    new_grp = create_sketch_group_object(
        context,
        snap["name"],
        new_cid,
        parent_obj=parent_obj,
    )
    for key, value in snap.get("labels", {}).items():
        new_grp.data[key] = value
    if snap.get("tag"):
        new_grp["sketch_tag"] = snap["tag"]
    set_object_world_matrix(new_grp, snap["world_mat"])
    for ch_snap in snap.get("children", []):
        _instantiate_clipboard_group_tree(context, ch_snap, new_grp)
    for name, inverse, basis, props in snap.get("sections", []):
        cut = bpy.data.objects.new(name, None)
        cut.empty_display_size = .02
        cut["is_sketch_section_plane"] = True
        for key, value in props.items():
            cut[key] = value
        for col in new_grp.users_collection:
            col.objects.link(cut)
        cut.parent = new_grp
        cut.matrix_parent_inverse = inverse
        cut.matrix_basis = basis
    for name in snap.get("native_sources", []):
        source = bpy.data.objects.get(name)
        if source is not None:
            clone_native_subtree(source, new_grp)
    return new_grp


class SKETCH_OT_clipboard_action(bpy.types.Operator):
    """Copiar (Ctrl+C), Cortar (Ctrl+X) y Pegar en su Sitio (`Paste in Place`, Ctrl+Shift+V) manteniendo coordenadas mundiales exactas"""

    bl_idname = "sketch_mode.clipboard_action"
    bl_label = "Portapapeles CAD BlendSketch"
    bl_options = {'REGISTER', 'UNDO'}

    action: bpy.props.EnumProperty(
        name="Acción",
        items=[
            ('COPY', "Copiar (Ctrl+C)", "Copia las caras, aristas y/o subgrupos seleccionados"),
            ('CUT', "Cortar (Ctrl+X)", "Corta las caras, aristas y/o subgrupos seleccionados"),
            ('PASTE_IN_PLACE', "Pegar en su Sitio (Ctrl+Shift+V)", "Pega en la coordenada mundial exacta dentro del nivel actual"),
        ],
        default='COPY',
    )

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        is_cut = self.action == 'CUT'

        if self.action in ('COPY', 'CUT'):
            if is_cut and any(
                not is_sketch_group(ch) and not is_sketch_section_plane(ch) and not is_measure(ch)
                for grp in context.selected_objects if is_sketch_group(grp) and grp != edit_obj and grp.parent == edit_obj
                for node in iter_sketch_group_subtree(grp) for ch in node.children
            ):
                self.report({'WARNING'}, "Cortar grupos con objetos nativos aún no está disponible")
                return {'CANCELLED'}
            copied_any = False
            geom_blob = None
            geom_world_mat = None
            group_snaps = []

            if edit_obj is not None:
                cid = ensure_sketch_context(edit_obj)
                f_cnt, e_cnt = KERNEL.selection_counts(cid)
                if f_cnt > 0 or e_cnt > 0:
                    try:
                        geom_blob = bytes(KERNEL.extract_selection_clipboard(int(cid), bool(is_cut)))
                        geom_world_mat = get_effective_world_matrix(edit_obj).copy()
                        if is_cut:
                            sync_rust_to_blender_mesh(edit_obj, cid)
                        copied_any = True
                    except ValueError:
                        pass

            sel_groups = [
                o for o in list(context.selected_objects)
                if is_sketch_group(o) and o != edit_obj and o.parent == edit_obj
            ]
            for grp in sel_groups:
                if is_cut and is_sketch_group_locked(grp):
                    self.report({'WARNING'}, f"'{grp.name}' está bloqueado y no se puede cortar")
                    continue
                group_snaps.append(_snapshot_group_tree_for_clipboard(grp))
                copied_any = True
                if is_cut:
                    delete_sketch_group_hierarchy(grp)

            if not copied_any:
                self.report({'INFO'}, "Selecciona caras, aristas o un Subgrupo antes de Copiar/Cortar")
                return {'CANCELLED'}

            _SKETCH_CLIPBOARD["geom_blob"] = geom_blob
            _SKETCH_CLIPBOARD["geom_world_mat"] = geom_world_mat
            _SKETCH_CLIPBOARD["group_snapshots"] = group_snaps
            if is_cut and edit_obj is not None and edit_obj.name in bpy.data.objects:
                edit_obj.select_set(True)
                context.view_layer.objects.active = edit_obj
            if context.area is not None:
                context.area.tag_redraw()
            return {'FINISHED'}

        # PASTE_IN_PLACE
        geom_blob = _SKETCH_CLIPBOARD.get("geom_blob")
        geom_w_mat = _SKETCH_CLIPBOARD.get("geom_world_mat")
        group_snaps = _SKETCH_CLIPBOARD.get("group_snapshots") or []
        if geom_blob is None and not group_snaps:
            self.report({'INFO'}, "El portapapeles de BlendSketch está vacío (usa Ctrl+C o Ctrl+X primero)")
            return {'CANCELLED'}

        pending = list(group_snaps)
        while pending:
            snap = pending.pop()
            if any(bpy.data.objects.get(name) is None for name in snap.get("native_sources", [])):
                self.report({'WARNING'}, "El objeto nativo original ya no existe; vuelve a copiar la selección")
                return {'CANCELLED'}
            pending.extend(snap.get("children", []))

        pasted_any = False
        if geom_blob is not None and geom_w_mat is not None:
            dst_obj, dst_cid = get_or_create_sketch_object(context, origin_hint=geom_w_mat.translation.copy())
            tmp_cid = KERNEL.deserialize_context(geom_blob)
            rel_mat = get_effective_world_matrix(dst_obj).inverted_safe() @ geom_w_mat
            KERNEL.merge_context_into(int(tmp_cid), int(dst_cid), _mat4_to_cols_array(rel_mat))
            sync_rust_to_blender_mesh(dst_obj, dst_cid)
            edit_obj = get_editing_context_object(context)
            pasted_any = True

        for snap in group_snaps:
            new_g = _instantiate_clipboard_group_tree(context, snap, edit_obj)
            new_g.select_set(True)
            context.view_layer.objects.active = new_g
            pasted_any = True

        refresh_scene_attenuation(context)
        if context.area is not None:
            context.area.tag_redraw()
        return {'FINISHED'} if pasted_any else {'CANCELLED'}


class SKETCH_OT_toggle_lock_group(bpy.types.Operator):
    """Bloquea o desbloquea el SketchGroup seleccionado (borde Rojo cuando está bloqueado)"""

    bl_idname = "sketch_mode.toggle_lock_group"
    bl_label = "Bloquear / Desbloquear Grupo (Lock)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        targets = [
            o for o in context.selected_objects
            if is_sketch_group(o) and o != edit_obj and (edit_obj is None or o.parent == edit_obj)
        ]
        if not targets and is_sketch_group(context.active_object) and context.active_object != edit_obj:
            targets = [context.active_object]
        if not targets:
            self.report({'INFO'}, "Selecciona un Subgrupo cerrado para bloquearlo o desbloquearlo")
            return {'CANCELLED'}

        new_state = not is_sketch_group_locked(targets[0])
        for grp in targets:
            grp["sketch_locked"] = bool(new_state)
        if context.area is not None:
            context.area.tag_redraw()
        return {'FINISHED'}


class SKETCH_OT_visibility_action(bpy.types.Operator):
    """Oculta la selección actual, muestra todo lo oculto del nivel actual o alterna Hide Rest of Model"""

    bl_idname = "sketch_mode.visibility_action"
    bl_label = "Visibilidad y Aislamiento Sketch"
    bl_options = {'REGISTER', 'UNDO'}

    action: bpy.props.EnumProperty(
        name="Acción",
        items=[
            ('HIDE_SELECTED', "Ocultar Selección (Hide)", "Oculta los subgrupos o aristas seleccionadas"),
            ('UNHIDE_ALL', "Mostrar Todo en este Nivel (Unhide All)", "Restaura subgrupos y aristas ocultas del nivel actual"),
            ('TOGGLE_HIDE_REST', "Ocultar Resto del Modelo", "Aísla completamente el Grupo abierto ocultando el resto de la escena"),
        ],
        default='TOGGLE_HIDE_REST',
    )

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        if self.action == 'TOGGLE_HIDE_REST':
            snaps = getattr(context.scene, "sketch_snaps", None)
            if snaps is None:
                return {'CANCELLED'}
            snaps.hide_rest_of_model = not bool(snaps.hide_rest_of_model)
            refresh_scene_attenuation(context)
            return {'FINISHED'}

        if self.action == 'HIDE_SELECTED':
            hidden_any = False
            if edit_obj is not None:
                cid = ensure_sketch_context(edit_obj)
                _sf, se = KERNEL.get_selection_snapshot(cid)
                if se:
                    cnt = KERNEL.apply_eraser_action(int(cid), "HIDE", [int(e) for e in se], [], [])
                    if cnt > 0:
                        KERNEL.clear_selection(int(cid))
                        sync_rust_to_blender_mesh(edit_obj, cid)
                        hidden_any = True
            for o in list(context.selected_objects):
                if is_sketch_group(o) and o != edit_obj and o.parent == edit_obj:
                    o["sketch_user_hidden"] = True
                    o.select_set(False)
                    o.hide_set(True)
                    hidden_any = True
            if edit_obj is not None and edit_obj.name in bpy.data.objects:
                edit_obj.select_set(True)
                context.view_layer.objects.active = edit_obj
            if context.area is not None:
                context.area.tag_redraw()
            return {'FINISHED'} if hidden_any else {'CANCELLED'}

        # UNHIDE_ALL en el nivel actual
        unhidden_any = False
        if edit_obj is not None:
            cid = ensure_sketch_context(edit_obj)
            if KERNEL.unhide_edges(int(cid)) > 0:
                sync_rust_to_blender_mesh(edit_obj, cid)
                unhidden_any = True
        for o in bpy.data.objects:
            if is_sketch_group(o) and o.parent == edit_obj and o.get("sketch_user_hidden", False):
                del o["sketch_user_hidden"]
                o.hide_set(False)
                unhidden_any = True
        refresh_scene_attenuation(context)
        if context.area is not None:
            context.area.tag_redraw()
        return {'FINISHED'} if unhidden_any else {'CANCELLED'}


# -----------------------------------------------------------------------------
# E3. COMPONENTES INSTANCIADOS FORMALES (`Make Component`) Y COTAS 3D (`Dimensions`)
# -----------------------------------------------------------------------------
class SKETCH_OT_make_component(bpy.types.Operator):
    """Convierte la selección o Grupo activo en un Componente Sketch reutilizable (editar 1 instancia actualiza todas en vivo)"""

    bl_idname = "sketch_mode.make_component"
    bl_label = "Crear Componente Sketch"
    bl_options = {'REGISTER', 'UNDO'}

    component_name: bpy.props.StringProperty(name="Nombre de Definición", default="SketchComponent")
    description: bpy.props.StringProperty(name="Descripción", default="")

    def invoke(self, context, event):
        act = context.active_object
        edit_obj = get_editing_context_object(context)
        if is_sketch_group(act) and act != edit_obj:
            self.component_name = act.get("sketch_component_def", act.name)
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        edit_obj = get_editing_context_object(context)
        act = context.active_object
        target_grp = None

        if edit_obj is not None:
            cid = ensure_sketch_context(edit_obj)
            sel_f, sel_e = KERNEL.selection_counts(cid)
            sel_children = [
                o for o in context.selected_objects
                if is_sketch_group(o) and o != edit_obj and o.parent == edit_obj
            ]
            if sel_f > 0 or sel_e > 0 or len(sel_children) >= 2:
                res = bpy.ops.sketch_mode.make_group()
                if res == {'FINISHED'}:
                    target_grp = context.active_object
            elif len(sel_children) == 1:
                target_grp = sel_children[0]
        elif is_sketch_group(act):
            target_grp = act

        if not is_sketch_group(target_grp):
            self.report({'INFO'}, "Selecciona geometría o un SketchGroup para crear un Componente")
            return {'CANCELLED'}

        clean_name = (self.component_name or "SketchComponent").strip()
        target_grp.name = clean_name
        mark_as_sketch_component(target_grp, clean_name, self.description)
        self.report({'INFO'}, f"Componente '{clean_name}' registrado (usa Insertar Instancia o Copiar)")
        return {'FINISHED'}


class SKETCH_OT_place_component_instance(bpy.types.Operator):
    """Inserta una instancia vinculada (`Alt+D`) de un Componente Sketch dentro del nivel actual"""

    bl_idname = "sketch_mode.place_component_instance"
    bl_label = "Insertar Instancia de Componente"
    bl_options = {'REGISTER', 'UNDO'}

    source_name: bpy.props.StringProperty(default="")
    offset: bpy.props.FloatVectorProperty(size=3, default=(1.5, 0.0, 0.0))

    def execute(self, context):
        src = bpy.data.objects.get(self.source_name)
        if not is_sketch_object(src):
            defs = list_scene_component_definitions()
            if defs:
                src = defs[0][1]
        if not is_sketch_object(src):
            self.report({'WARNING'}, "Componente origen no encontrado")
            return {'CANCELLED'}

        edit_obj = get_editing_context_object(context)
        if edit_obj is not None and (src == edit_obj or is_descendant_of(edit_obj, src)):
            self.report({'WARNING'}, "No se puede instanciar un Componente dentro de sí mismo")
            return {'CANCELLED'}

        target_w = get_effective_world_matrix(src).copy()
        target_w.translation = target_w.translation + Vector(self.offset)
        inst = make_component_instance(
            context,
            src,
            world_matrix=target_w,
            override_parent=True,
            parent_obj=edit_obj,
        )
        mark_as_sketch_component(
            inst,
            str(src.data.get("sketch_component_def", src.get("sketch_component_def", src.name))),
            str(src.get("sketch_component_desc", "")),
        )
        for s in list(context.selected_objects):
            s.select_set(False)
        inst.select_set(True)
        context.view_layer.objects.active = inst
        refresh_scene_attenuation(context)
        return {'FINISHED'}
