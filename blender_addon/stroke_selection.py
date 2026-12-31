"""Screen-space selection for the active CAD level. One undo step per stroke."""
import math
from collections import defaultdict
from mathutils import Vector

from . import construction, hierarchy as h
from .viewport_overlay import OVERLAY_STATE, control_visibility_test, _is_viewport_xray_active


def inside(p, path):
    """Even-odd rule, including a half-pixel boundary."""
    result = False
    a = path[-1]
    for b in path:
        if (closest(p, a, b)[0] - p).length_squared <= .25:
            return True
        if (a.y > p.y) != (b.y > p.y):
            if p.x < a.x + (p.y-a.y) * (b.x-a.x) / (b.y-a.y):
                result = not result
        a = b
    return result


def closest(p, a, b):
    d = b - a
    t = max(0., min(1., (p-a).dot(d) / d.length_squared)) if d.length_squared else 0.
    return a + d*t, t


def cells(a, b, region, pad=0):
    """Clip the screen grid to the region, even for very long projected edges."""
    x0, y0 = max(0, min(a.x,b.x)-pad), max(0, min(a.y,b.y)-pad)
    x1, y1 = min(region.width, max(a.x,b.x)+pad), min(region.height, max(a.y,b.y)+pad)
    for x in range(int(x0//64), int(x1//64)+1):
        for y in range(int(y0//64), int(y1//64)+1):
            yield x, y


def project(matrix, size, point):
    clip = matrix @ point.to_4d()
    if clip.w <= 1e-7 or abs(clip.z) > clip.w:
        return None
    return Vector(((clip.x / clip.w + 1)*size[0]*.5, (clip.y / clip.w + 1)*size[1]*.5)), clip.w


class Stroke:
    def __init__(self, context, shape, xy, event):
        self.shape = shape
        self.path = [Vector(xy)]
        self.region = context.region
        self.settings = context.scene.sketch_snaps
        self.obj = h.get_editing_context_object(context)
        self.controls = bool(self.obj and self.settings.edit_vertices)
        self.cid = h.ensure_sketch_context(self.obj) if self.obj else None
        self.active = context.view_layer.objects.active
        self.selected = set(context.selected_objects)
        self.guides = context.scene.get(construction.GUIDE_SELECTION)
        self.mode = 'SUBTRACT' if event.ctrl else 'ADD' if event.shift else 'REPLACE'
        self.original = (set(), set(), set())
        self.hits = (set(), set(), set(), set())
        self.grid = defaultdict(list)
        self.targets = []
        self.visible = None
        vp = context.region_data.perspective_matrix
        if self.obj:
            self.visible = control_visibility_test(context, self.obj)
            self.original = tuple(map(set, (*h.KERNEL.get_selection_snapshot(self.cid),
                                             h.KERNEL.get_selected_vertices(self.cid))))
            hidden = _is_viewport_xray_active(context) or self.settings.edit_hidden
            matrix = vp @ h.get_effective_world_matrix(self.obj)
            raw = h.KERNEL.stroke_targets(self.cid, self.controls, hidden, h.displayed_clip_planes(self.obj))
            for kind, key, start, end in raw:
                self._insert(matrix, kind, key, Vector(start), Vector(end))
        if not self.controls:
            for group in context.view_layer.objects:
                if (group.parent == self.obj and h.is_sketch_group(group) and group.visible_get()
                        and not group.hide_select and not h.is_sketch_group_locked(group)):
                    bounds = h.compute_hierarchy_local_bounds(group)
                    if bounds:
                        center = h.get_effective_world_matrix(group) @ ((bounds[0]+bounds[1]) * .5)
                        self._insert(vp, 3, group, center, center)
        self._update(context, self.path[0])

    def _insert(self, matrix, kind, key, start, end):
        size = self.region.width, self.region.height
        a = project(matrix, size, start)
        b = project(matrix, size, end)
        if a is None or b is None:
            return
        index = len(self.targets)
        self.targets.append((kind, key, start, end, a, b))
        for cell in cells(a[0], b[0], self.region):
            self.grid[cell].append(index)

    def _hit(self, index, cursor=None):
        kind, key, start, end, (a, wa), (b, wb) = self.targets[index]
        if key in self.hits[kind]:
            return False
        if cursor is None:
            if not inside((a+b)*.5, self.path):
                return False
            t = .5
        else:
            point, t = closest(cursor, a, b)
            if (point-cursor).length_squared > self.settings.spray_radius ** 2:
                return False
        # Invert perspective interpolation before ray-testing the local position.
        if kind != 3 and self.visible:
            fraction = t * wa / ((1-t)*wb + t*wa)
            if not self.visible(start.lerp(end, fraction)):
                return False
        self.hits[kind].add(key)
        return True

    def _apply(self, context):
        def combine(old, hit):
            if self.mode == 'SUBTRACT':
                return old - hit
            if self.mode == 'ADD':
                return old | hit
            return hit
        if self.cid is not None:
            sets = [sorted(combine(old, hit)) for old, hit in zip(self.original, self.hits)]
            h.KERNEL.restore_selection_snapshot(self.cid, *sets)
        if self.mode == 'REPLACE':
            construction.clear_selection(context)
        desired = combine(self.selected, self.hits[3]).copy()
        if self.obj is not None:
            desired.add(self.obj)
        self._objects(context, desired, self.obj)

    @staticmethod
    def _objects(context, desired, active):
        current = set(context.selected_objects)
        for obj in current ^ desired:
            obj.select_set(obj in desired)
        context.view_layer.objects.active = active if active in desired else next(iter(desired), None)

    def restore(self, context):
        if self.cid is not None:
            h.KERNEL.restore_selection_snapshot(self.cid, *map(sorted, self.original))
        self._objects(context, self.selected, self.active)
        context.view_layer.objects.active = self.active
        if self.guides is not None:
            context.scene[construction.GUIDE_SELECTION] = self.guides

    def _update(self, context, point):
        label = {'SUBTRACT': 'Restar', 'ADD': 'Añadir', 'REPLACE': 'Reemplazar'}[self.mode]
        if self.shape == 'LASSO':
            if (point-self.path[-1]).length >= 2:
                self.path.append(point)
            OVERLAY_STATE.select_lasso = self.path
            OVERLAY_STATE.extra_screen_markers = []
            context.area.header_text_set(f"Lazo · {label} · Suelta para confirmar · Esc cancela")
            return
        radius = self.settings.spray_radius
        OVERLAY_STATE.extra_screen_markers = [(point.x, point.y, 'CIRCLE', (.2, .65, 1., .13), radius)]
        prev = self.path[-1]
        steps = max(1, math.ceil((point-prev).length / (radius*.5)))
        changed = len(self.path) == 1
        for i in range(1, steps+1):
            cursor = prev.lerp(point, i/steps)
            candidates = {idx for cell in cells(cursor, cursor, self.region, radius)
                          for idx in self.grid.get(cell, ())}
            for index in candidates:
                changed |= self._hit(index, cursor)
        if changed:
            self._apply(context)
        self.path = [prev, point]
        context.area.header_text_set(f"Spray · {label} · Radio {radius} px · Rueda ajusta · Esc cancela")

    def handle(self, context, event):
        if event.type in {'RIGHTMOUSE', 'ESC', 'WINDOW_DEACTIVATE'}:
            self.restore(context)
            return {'CANCELLED'}
        if self.shape == 'CIRCLE' and event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            self.settings.spray_radius += 4 if event.type == 'WHEELUPMOUSE' else -4
            self._update(context, self.path[-1])
        finish = event.type == 'LEFTMOUSE' and event.value == 'RELEASE'
        if event.type == 'MOUSEMOVE' or finish:
            self._update(context, Vector((event.mouse_region_x, event.mouse_region_y)))
        if not finish:
            return {'RUNNING_MODAL'}
        if self.shape == 'LASSO':
            if len(self.path) < 3:
                return {'CANCELLED'}
            lo = Vector((min(p.x for p in self.path), min(p.y for p in self.path)))
            hi = Vector((max(p.x for p in self.path), max(p.y for p in self.path)))
            for idx in {i for cell in cells(lo, hi, self.region) for i in self.grid.get(cell, ())}:
                self._hit(idx)
            self._apply(context)
        h.save_edit_history(context)
        return {'FINISHED'}
