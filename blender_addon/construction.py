"""Construction aids are owned by the current CAD context, not by the viewport.

The Rust graph remains the source of truth. Outliner measures are derived
objects, and transient guide selections are checked against actual geometry.
"""
import json
import bpy
from mathutils import Matrix, Vector
from bpy_extras import view3d_utils
from . import hierarchy as h

GUIDE_SELECTION = "sketch_selected_guides"
AXES = {"X": 1, "RIGHT_ARROW": 1, "Y": 2, "LEFT_ARROW": 2, "Z": 3, "UP_ARROW": 3}


def is_measure(obj):
    return bool(obj is not None and obj.get("is_sketch_measure", False))


def sync_measures(obj, dimensions):
    """Exactly one child for each Rust dimension, without adding mesh geometry."""
    existing = {}
    for child in list(obj.children):
        if not is_measure(child):
            continue
        index = child.get("sketch_measure_index", -1)
        if index in existing or not isinstance(index, int) or not 0 <= index < len(dimensions):
            bpy.data.objects.remove(child, do_unlink=True)
        else:
            existing[index] = child
    for index, (p1, p2, offset) in enumerate(dimensions):
        child = existing.get(index)
        if child is None:
            child = bpy.data.objects.new("SketchMeasure", None)
            child["is_sketch_measure"] = True
            child["sketch_measure_index"] = index
            for col in obj.users_collection:
                col.objects.link(child)
            child.parent = obj
            child.matrix_parent_inverse = Matrix.Identity(4)
            child.empty_display_size = .001
            child.hide_render = True
            child.hide_select = True
            child.lock_location = child.lock_rotation = child.lock_scale = (True,) * 3
        child.location = (Vector(p1) + Vector(p2)) * .5 + Vector(offset)


def clear_selection(context):
    scene = getattr(context, "scene", None)
    if scene is not None and hasattr(scene, "get") and GUIDE_SELECTION in scene:
        del scene[GUIDE_SELECTION]


def selected_guides(context, obj, guides):
    if obj is None:
        return set()
    try:
        uid, entries = json.loads(getattr(context.scene, "get", lambda *_: "[]")(GUIDE_SELECTION, "[]"))
    except (ValueError, TypeError, AttributeError):
        return set()
    if uid != obj.get("sketch_obj_uid"):
        return set()
    result = set()
    if not isinstance(entries, list):
        return result
    for entry in entries:
        if not isinstance(entry, list) or len(entry) != 3:
            continue
        kind, i, signature = entry
        if type(kind) is int and type(i) is int and kind in (0, 1) and 0 <= i < len(guides[kind]) and repr(guides[kind][i]) == signature:
            result.add((kind, i))
    return result


def select_guide(context, obj, guides, kind, index, mode):
    current = selected_guides(context, obj, guides) if mode != "REPLACE" else set()
    key = (kind, index)
    if mode == "SUBTRACT" or (mode == "TOGGLE" and key in current):
        current.discard(key)
    else:
        current.add(key)
    context.scene[GUIDE_SELECTION] = json.dumps([
        h._ensure_group_uid(obj),
        [(k, i, repr(guides[k][i])) for k, i in sorted(current)],
    ])


def editable_section(context, obj):
    parent = h.get_editing_context_object(context)
    return (h.is_sketch_section_plane(obj) and obj.parent == parent
            and obj.name in context.scene.objects and obj.is_editable
            and len(obj.users_scene) == 1
            and not h.is_sketch_group_locked(parent))


def section_lines(obj):
    mw = h.get_effective_world_matrix(obj)
    pw, nw = h.get_section_plane_world_ray(obj)
    half = max(.6, float(obj.get("section_size", 2.2)))
    ux = (mw.to_3x3() @ Vector((1, 0, 0))).normalized()
    vy = (mw.to_3x3() @ Vector((0, 1, 0))).normalized()
    corners = [pw + ux * half * x + vy * half * y for x, y in ((-1,-1),(1,-1),(1,1),(-1,1))]
    lines = [(corners[i], corners[(i+1)%4]) for i in range(4)]
    for cp in corners:
        tip = cp + nw * half * .28
        head = half * .28 * .36
        lines.extend([(cp, tip), (tip, tip - nw*head + ux*head*.55),
                      (tip, tip - nw*head - ux*head*.55)])
    return corners, lines


def _distance(point, a, b):
    delta = b - a
    t = max(0., min(1., (point-a).dot(delta)/delta.length_squared)) if delta.length_squared else 0.
    return (point - (a + delta*t)).length


def pick(context, mx, my, *, guides=True, sections=True, tolerance=7.):
    """Pick only displayed construction aids at the editable level."""
    region, rv = context.region, context.region_data
    if not region or not rv:
        return None
    point = Vector((mx, my))
    tolerance *= context.preferences.system.ui_scale
    best, hit = tolerance, None
    def consider(kind, obj, index, a, b):
        nonlocal best, hit
        ap = view3d_utils.location_3d_to_region_2d(region, rv, a)
        bp = view3d_utils.location_3d_to_region_2d(region, rv, b)
        if ap is None or bp is None:
            return
        distance = _distance(point, ap, bp)
        if distance < best:
            best, hit = distance, (kind, obj, index)
    edit = h.get_editing_context_object(context)
    snaps = context.scene.sketch_snaps
    if guides and edit is not None and not h.is_sketch_group_locked(edit) and getattr(snaps, "show_guides", True):
        g_lines, g_pts = h.KERNEL.export_guides(h.ensure_sketch_context(edit))
        mw = h.get_effective_world_matrix(edit)
        for i, (origin, direction) in enumerate(g_lines):
            origin = mw @ Vector(origin)
            direction = (mw.to_3x3() @ Vector(direction)).normalized()
            center = origin + direction * (rv.view_location-origin).dot(direction)
            consider("GUIDE_LINE", edit, i, center-direction*35, center+direction*35)
        for i, (pos, anchor) in enumerate(g_pts):
            p = mw @ Vector(pos)
            consider("GUIDE_POINT", edit, i, p, p)
            if anchor is not None:
                consider("GUIDE_POINT", edit, i, mw @ Vector(anchor), p)
    if sections and getattr(snaps, "show_section_planes", True):
        for obj in context.view_layer.objects:
            if editable_section(context, obj) and obj.visible_get() and not obj.hide_select:
                for a, b in section_lines(obj)[1]:
                    consider("SECTION", obj, 0, a, b)
    return hit


def remove_sections(context, objects):
    targets = [obj for obj in objects if editable_section(context, obj)]
    for obj in targets:
        bpy.data.objects.remove(obj, do_unlink=True)
    if targets:
        h.refresh_all_section_clipped_meshes()
    return len(targets)
