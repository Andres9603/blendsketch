"""Replay curves and bevels from the CAD state restored by Blender Undo."""
import json
import math

import bpy
from mathutils import Vector

from . import hierarchy as h
from .edit_history import capture_source, resolve_source, rollback_source


def source(obj, cid, *, fresh=False, **params):
    return capture_source(
        obj, cid, fresh=fresh, world=[list(row) for row in h.get_effective_world_matrix(obj)],
        mesh=obj.data.name, parent=obj.parent.name if obj.parent else None, **params,
    )


def commit_curve(op, context, **params):
    op.operation_source = source(op.obj, op.ctx_id, fresh=op._created_new_obj, **params)
    return op.execute(context) == {'FINISHED'}


def apply_curve(op, obj, cid, params):
    k = h.KERNEL
    inv = h.get_effective_world_matrix(obj).inverted()
    kind = params["kind"]
    if kind == "line":
        k.add_polyline(cid, [list(inv @ Vector(params[key])) for key in ("start", "end")], False)
        return
    if not math.isfinite(op.radius) or op.radius <= 1e-6:
        raise ValueError("El radio debe ser positivo")
    closed = kind == "circle"
    pie = False
    if kind == "chord":
        points, center = k.preview_radius_arc(
            params["start"], params["end"], params["via"], params["center"], op.radius, op.segments)
    else:
        center = params["center"]
        if params.get("two_point"):
            center = [c + op.radius * d for c, d in zip(center, params["direction"])]
        start = [c + op.radius * d for c, d in zip(center, params["direction"])]
        if closed:
            result = k.preview_circle(center, start, params["normal"], op.segments)
        elif kind == "center":
            if not math.isfinite(op.sweep) or abs(op.sweep) <= 1e-5:
                raise ValueError("El barrido no puede ser cero")
            closed = abs(op.sweep) >= math.tau - 1e-6
            pie = op.pie_close and not closed
            result = k.preview_center_arc(center, start, params["normal"],
                                          op.sweep, op.segments, False)
        else:
            raise ValueError("Tipo de curva desconocido")
        if result is None:
            raise ValueError("Revisa el radio y el plano de la curva")
        points = result[0]
        if closed and kind == "center":
            points = points[:-1]  # The full sweep already includes its start twice.
    local = [list(inv @ Vector(pt)) for pt in points]
    origin = list(inv @ Vector(center))
    if any(math.dist(a, b) <= 1e-6 for a, b in zip(local, local[1:])):
        raise ValueError("Los puntos de la curva están demasiado cerca")
    k.add_curve_polyline(cid, local, closed, origin, not params.get("polygon", False))
    if pie:
        k.add_polyline(cid, [local[-1], origin, local[0]], False)


def replay(op, context, apply):
    """A first stroke can create its own root. Undo then removes that root."""
    if not op.operation_source:
        return {'CANCELLED'}
    created = None
    try:
        token = op.operation_source
        data = json.loads(token)
        params = data["parameters"]
        if params["fresh"] and h.get_editing_context_object(context) is None:
            if bpy.data.objects.get(data["object"]) is not None:
                raise ValueError("El grupo original está cerrado")
            origin = Vector([row[3] for row in params["world"][:3]])
            created, cid = h.get_or_create_sketch_object(context, origin_hint=origin)
            data.update(object=created.name, uid=h._ensure_group_uid(created))
            params["mesh"] = created.data.name
            token = json.dumps(data, separators=(",", ":"))
        obj, cid, raw, revision, previous, params = resolve_source(context, token)
        try:
            if (h.is_sketch_group_locked(obj) or obj.data.name != params["mesh"]
                    or (obj.parent.name if obj.parent else None) != params["parent"]
                    or [list(row) for row in h.get_effective_world_matrix(obj)] != params["world"]):
                raise ValueError("El grupo, su matriz o su malla cambiaron")
            apply(op, obj, cid, params)
            h.sync_rust_to_blender_mesh(obj, cid)
        except (ValueError, RuntimeError, OverflowError, TypeError, KeyError, IndexError):
            rollback_source(cid, raw, revision, previous)
            raise
    except (ValueError, RuntimeError, OverflowError, TypeError, KeyError, IndexError) as exc:
        if created is not None:
            h.exit_sketch_context(context)
            h.delete_sketch_group_hierarchy(created)
        op.report({'WARNING'}, str(exc))
        return {'CANCELLED'}
    return {'FINISHED'}
