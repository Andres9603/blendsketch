"""Reusable source descriptor for Blender's native Adjust Last Operation.

The original graph lives in Blender's Undo stack. The hidden RNA property stores
only source identity, fingerprint, entity selection and operation parameters.
No geometry is computed here and SKM8 remains unchanged.
"""
import hashlib
import json

from .hierarchy import KERNEL, ensure_sketch_context, get_editing_context_object, _ensure_group_uid


def capture_source(obj, cid, **parameters):
    raw = bytes(KERNEL.serialize_context(cid))
    faces, edges = KERNEL.get_selection_snapshot(cid)
    return json.dumps({
        "object": obj.name,
        "uid": _ensure_group_uid(obj),
        "digest": hashlib.sha256(raw).hexdigest(),
        "selection": [faces, edges, KERNEL.get_selected_vertices(cid)],
        "parameters": parameters,
    }, separators=(",", ":"))


def resolve_source(context, token):
    """Validate the pre-operation Undo state and restore the exact source selection."""
    source = json.loads(token)
    obj = get_editing_context_object(context)
    if obj is None or obj.name != source["object"] or int(obj.get("sketch_obj_uid", 0)) != source["uid"]:
        raise ValueError("El grupo original de la operación ya no está abierto")
    cid = ensure_sketch_context(obj)
    raw = bytes(KERNEL.serialize_context(cid))
    if hashlib.sha256(raw).hexdigest() != source["digest"]:
        raise ValueError("El estado original de la operación ya no está disponible")
    revision = KERNEL.context_revision(cid)
    previous_selection = (*KERNEL.get_selection_snapshot(cid), KERNEL.get_selected_vertices(cid))
    KERNEL.restore_selection_snapshot(cid, *source["selection"])
    return obj, cid, raw, revision, previous_selection, source["parameters"]


def rollback_source(cid, raw, revision, selection):
    KERNEL.restore_context(cid, raw, revision)
    KERNEL.restore_selection_snapshot(cid, *selection)
