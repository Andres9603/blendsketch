"""F9 for CAD geometry and closed groups. Blender Undo owns the original data."""
import hashlib
import json
import math

from .hierarchy import (
    KERNEL, ensure_sketch_context, get_editing_context_object, get_effective_world_matrix,
    is_sketch_group, is_sketch_group_locked, save_edit_history, set_object_world_matrix,
    sync_rust_to_blender_mesh,
)
from .edit_history import rollback_source


def identity(obj):
    if obj is not None:
        # A closed group may never have been entered, so it need not have a sketch UID.
        return [obj.name, getattr(obj, "session_uid", 0), int(obj.get("sketch_obj_uid", 0))]


def capture_transform(obj, element, temporary=False, *, operator=None, **parameters):
    cid = ensure_sketch_context(obj)
    raw = bytes(KERNEL.serialize_context(cid))
    selection = (*KERNEL.get_selection_snapshot(cid), KERNEL.get_selected_vertices(cid))
    if operator is not None:
        # The modal needs these same bytes to replace its live previews or cancel.
        operator.ctx_id = cid
        operator.orig_blob, operator.orig_rev = raw, KERNEL.context_revision(cid)
        operator.orig_sel_faces, operator.orig_sel_edges, operator.orig_sel_verts = selection
    return json.dumps(dict(
        target=identity(obj), parent=identity(obj.parent), mesh=identity(obj.data),
        users=obj.data.users,
        matrix=[list(row) for row in get_effective_world_matrix(obj)],
        digest=hashlib.sha256(raw).hexdigest(), element=element, temporary=temporary,
        selection=selection if element else None, parameters=parameters,
    ), separators=(",", ":"))


def validate_source(context, src):
    obj = context.view_layer.objects.get(src["target"][0])
    edit = get_editing_context_object(context)
    if (not is_sketch_group(obj) or identity(obj) != src["target"]
            or identity(obj.parent) != src["parent"] or identity(obj.data) != src["mesh"]
            or (not src["element"] and obj.data.users != src["users"])
            or (obj if src["element"] else obj.parent) != edit or is_sketch_group_locked(obj)):
        raise ValueError("El grupo original no está disponible en este nivel")
    mat = get_effective_world_matrix(obj)
    if not all(math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)
               for row, original in zip(mat, src["matrix"]) for a, b in zip(row, original)):
        raise ValueError("La transformación de partida cambió")
    cid = ensure_sketch_context(obj)
    raw = bytes(KERNEL.serialize_context(cid))
    if hashlib.sha256(raw).hexdigest() != src["digest"]:
        raise ValueError("La geometría de partida cambió")
    return obj, mat, cid, raw


def replay_transform(op, context):
    if not op.operation_source:
        return {'CANCELLED'}
    try:
        src = json.loads(op.operation_source)
        obj, mat, cid, raw = validate_source(context, src)
        op.move_groups = [(obj, mat)]
        for other in src["parameters"].get("others", ()):
            sibling, sibling_mat, _, _ = validate_source(context, json.loads(other))
            if sibling.parent != obj.parent or sibling == obj:
                raise ValueError("Selección de grupos inválida")
            op.move_groups.append((sibling, sibling_mat))
        op.target_obj, op.ctx_id, op.orig_matrix = obj, cid, mat
        op.element_mode, op.auto_selected_temp = src["element"], src["temporary"]
        op.element_modified = op.group_mesh_modified = False
        op.orig_blob, op.orig_rev = raw, KERNEL.context_revision(cid)
        op.spawned_instances = []
        previous = (*KERNEL.get_selection_snapshot(cid), KERNEL.get_selected_vertices(cid))
        if op.element_mode:
            op.orig_sel_faces, op.orig_sel_edges, op.orig_sel_verts = src["selection"]
            KERNEL.restore_selection_snapshot(cid, *src["selection"])
        try:
            op._replay(context, src["parameters"])
            if op.auto_selected_temp:
                KERNEL.clear_selection(cid)
            save_edit_history(context)
        except (ValueError, RuntimeError, KeyError, TypeError, OverflowError):
            if op.spawned_instances:
                op._clear_spawned_instances()
            if not op.element_mode:
                for group, original in op.move_groups:
                    set_object_world_matrix(group, original)
            if op.element_mode or op.group_mesh_modified:
                rollback_source(cid, raw, op.orig_rev, previous)
                sync_rust_to_blender_mesh(obj, cid)
            raise
    except (ValueError, RuntimeError, KeyError, TypeError, OverflowError, IndexError) as err:
        op.report({'WARNING'}, str(err))
        return {'CANCELLED'}
    return {'FINISHED'}


def bake_group_scale(op, context, pivot, axes, direction=None, linear=None, message=None):
    """Bake a group scale into a single-user leaf mesh. Keep its object matrix invertible."""
    from .hierarchy import is_sketch_section_plane
    obj = op.target_obj
    set_object_world_matrix(obj, op.orig_matrix)
    if obj.data is None or obj.data.users > 1 or any(not is_sketch_section_plane(c) for c in obj.children):
        op.report(
            {'WARNING'},
            message or "Un grupo girado con hijos o instancias no admite escala no uniforme en eje oblicuo. Usa escala uniforme, entra al grupo o usa Hacer único.",
        )
        return False
    KERNEL.select_all(op.ctx_id, True)
    try:
        KERNEL.apply_scale_selection(op.ctx_id, list(pivot), axes, direction, linear_local=linear)
    except ValueError as err:
        op.report({'WARNING'}, str(err))
        return False
    finally:
        KERNEL.clear_selection(op.ctx_id)
    op.group_mesh_modified = True
    sync_rust_to_blender_mesh(obj, op.ctx_id)
    return True


def flatten_group(op, context, pivot, axes, direction=None, linear=None):
    """Bake a zero scale into a leaf mesh. Keep its object matrix invertible."""
    return bake_group_scale(
        op,
        context,
        pivot,
        axes,
        direction=direction,
        linear=linear,
        message="Entra al grupo para aplanar su geometría. Usa Hacer único para separar instancias.",
    )


def draw_array(op, layout):
    layout.prop(op, "copy_mode")
    if op.copy_mode:
        layout.prop(op, "array_count")
        layout.prop(op, "array_mode")
