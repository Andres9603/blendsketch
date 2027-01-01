"""Shared viewport math for quick transforms. All picked points are world-space."""
import math
from mathutils import Vector, Quaternion
from bpy_extras import view3d_utils as view
from .snap import solve_viewport_snap, pick_viewport_face, intersect_ray_plane
from ..viewport_overlay import OVERLAY_STATE as overlay

RUN = {'RUNNING_MODAL'}
BLUE = (.10, .64, 1., .95)
EXACT = {'ENDPOINT', 'MIDPOINT', 'ON_EDGE', 'GUIDE_POINT', 'ON_GUIDE',
         'CENTER', 'INTERSECTION', 'ORIGIN', 'PERPENDICULAR'}


def pressed(event, key):
    return (event.type == key and event.value == 'PRESS' and not getattr(event, "is_repeat", False)
            and not (event.alt or event.ctrl or event.shift or event.oskey))


def point(context, xy, depth, *, normal=None, face=None, snap=None):
    """Prefer a real snap or face hit. Empty space is at the specified depth."""
    if snap is None:
        snap = solve_viewport_snap(context, *xy)
    if snap and snap.valid and snap.snap_kind in EXACT:
        return Vector(snap.world_pos)
    if face is None:
        face, _, _ = pick_viewport_face(context, *xy, allow_closed_reference=True)
    if face is not None:
        return Vector(face.hit_world)
    if normal is not None:
        p = intersect_ray_plane(context, *xy, depth, normal)
        if p is not None:
            return p
    return view.region_2d_to_location_3d(context.region, context.region_data, xy, depth)


def guide(context, p, label, base=None):
    overlay.move_preview = None
    overlay.hover_visible = True
    overlay.start_pt = base
    overlay.current_pt = p
    overlay.label = label
    overlay.snap_kind = 'ENDPOINT'
    overlay.extra_3d_batches = [] if base is None else [([base, p], BLUE, 2.)]
    overlay.measure_error = overlay.typed_buffer = ''
    overlay.measurement = (label, '' if base is None else f'{(p-base).length:.4f} m')
    context.area.header_text_set(f'{label} · Clic para fijar · Esc para cancelar')


def grab_delta(context, start, xy, depth, code, axes, custom):
    """Subtract both screen projections at identical depth for a jump-free grab."""
    region, rv = context.region, context.region_data
    def at(pos):
        return view.region_2d_to_location_3d(region, rv, pos, depth)
    delta = at(xy) - at(start)
    if code == 0:
        return delta
    axis = (custom if code == 4 else axes[abs(code)-1]).normalized()
    if code < 0:
        a = intersect_ray_plane(context, *start, depth, axis)
        b = intersect_ray_plane(context, *xy, depth, axis)
        return b-a if a is not None and b is not None else delta-axis*delta.dot(axis)
    normal = rv.view_matrix.to_3x3().row[2].normalized()
    projected = axis - normal * axis.dot(normal)
    if projected.length_squared < 1e-5:
        return axis * (at((start[0], xy[1]))-at(start)).length * (1 if xy[1] >= start[1] else -1)
    return axis * (delta.dot(projected) / projected.length_squared)


def trackball(rv, start, xy):
    """Compose yaw and pitch around the viewport's up and right vectors."""
    basis = rv.view_matrix.to_3x3()
    yaw = Quaternion(basis.row[1].normalized(), (xy[0]-start[0]) * .01)
    pitch = Quaternion(basis.row[0].normalized(), (start[1]-xy[1]) * .01)
    return (yaw @ pitch).to_axis_angle()


def arm(context, center, axis, xy, snap=True):
    """Use the clicked point projected onto the rotation plane, including edge-on views."""
    hit = solve_viewport_snap(context, *xy) if snap else None
    exact = bool(hit and hit.valid and hit.snap_kind in EXACT)
    p = Vector(hit.world_pos) if exact else intersect_ray_plane(context, *xy, center, axis)
    if p is None:
        p = view.region_2d_to_location_3d(context.region, context.region_data, xy, center)
    return p - axis * (p-center).dot(axis), exact


def screen_angle(context, center, start, xy):
    p = view.location_3d_to_region_2d(context.region, context.region_data, center)
    if p is None:
        return 0.
    a, b = Vector(start)-p, Vector(xy)-p
    if b.length < 1.:
        return 0.
    if a.length < 1.:
        a = Vector((1., 0.))
    return math.atan2(a.x*b.y-a.y*b.x, a.dot(b))


class Slide:
    """Freeze the original projected rails once per gesture. Commit only on confirmation."""
    def __init__(self, context, matrix, rails, xy, edges=()):
        self.edges = edges
        self.origin = Vector(xy)
        self.options = {}
        self.text = ''
        self.paths = []
        self.factor = 0.
        for a, b, pa, pb in rails:
            start, end = matrix @ Vector(pa), matrix @ Vector(pb)
            p, q = [view.location_3d_to_region_2d(context.region, context.region_data, v)
                    for v in (start, end)]
            choices = self.options.setdefault(a, [])
            if p is not None and q is not None and (q-p).length > .5:
                choices.append((b, start, end, q-p))
        if not self.options or not all(self.options.values()):
            raise ValueError('Selecciona vértices o aristas con recorridos adyacentes visibles')

    def refresh(self, context, xy):
        d = Vector(xy)-self.origin
        self.paths = []
        guide_lines, moved, points = [], [], []
        dot, norm = 0., 0.
        error = ''
        for a, options in self.options.items():
            b, start, end, screen = max(options, key=lambda item: d.dot(item[3].normalized()))
            dot += d.dot(screen)
            norm += screen.length_squared
            self.paths.append((a, b))
            guide_lines.extend((start, end))
        self.factor = min(1., max(0., dot / norm))
        if self.text:
            try:
                self.factor = float(self.text)
                if not 0. < self.factor <= 1.:
                    raise ValueError
            except ValueError:
                self.factor = 0.
                error = 'Usa un factor mayor que 0 y hasta 1'
        for start, end in zip(guide_lines[::2], guide_lines[1::2]):
            target = start.lerp(end, self.factor)
            moved.extend((start, target))
            points.append((target, 'CROSS', BLUE, 7.))
        overlay.extra_3d_batches = [(guide_lines, (.6,.6,.6,.7), 1.5), (moved, BLUE, 3.)]
        by_id = {a: marker[0] for (a, _), marker in zip(self.paths, points)}
        segments = [by_id[vid] for edge in self.edges for vid in edge]
        if segments:
            overlay.extra_3d_batches.append((segments, (1., .75, .12, 1.), 3.))
        overlay.extra_2d_markers = points
        overlay.typed_buffer = self.text
        overlay.typed_prompt = 'Factor'
        overlay.measure_error = error
        overlay.measurement = ('Deslizar', f'{self.factor:.4f}')
        context.area.header_text_set(f'Deslizar · {error or self.text or format(self.factor, ".4f")} · Clic o Enter · Esc cancela')


def factor_for_length(fixed, moving, target):
    """Solve |fixed + factor * moving| = |target| with axis or plane constraints."""
    a = moving.length_squared
    if a < 1e-12 or not math.isfinite(target):
        return None
    b = fixed.dot(moving)
    discriminant = b*b + a*(target*target - fixed.length_squared)
    if discriminant < -1e-12:
        return None
    root = math.sqrt(max(0., discriminant))
    return (-b + math.copysign(root, target)) / a
