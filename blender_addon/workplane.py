"""Temporary drawing frame. Never writes to Sketch Axes, objects or SKM8."""
import math
from typing import NamedTuple

import bpy
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from . import hierarchy as h


class Frame(NamedTuple):
    hit_world: Vector
    basis_u_world: Vector
    basis_v_world: Vector
    normal_world: Vector
    label: str

    def matrix(self):
        o, x, y, n, _ = self
        m = Matrix((x, y, n)).transposed().to_4x4()
        m.translation = o
        return m


_active = None
DRAW_TOOLS = frozenset("sketch_mode." + name + "_tool" for name in
    ("line", "rectangle", "rotated_rectangle", "circle", "circle_2pt", "freehand",
     "arc", "arc_center", "arc_3pt"))


def frame(origin, u, v, label):
    if min(u.length, v.length) <= 1.e-7:
        return None
    x = u.normalized()
    n = x.cross(v.normalized())
    if n.length < 1.e-5:
        return None
    n.normalize()
    return Frame(origin.copy(), x, n.cross(x).normalized(), n, label)


def turn(f, count):
    for _ in range(count % 4):
        f = Frame(f.hit_world, f.basis_v_world, -f.basis_u_world, f.normal_world, f.label)
    return f


def reset():
    global _active
    if _active is not None:
        from .operators.snap import clear_hover_pins
        clear_hover_pins()
    _active = None


def activate(obj, f):
    global _active
    from .operators.snap import clear_hover_pins
    inv = h.get_effective_world_matrix(obj).inverted()
    _active = (h._ensure_group_uid(obj), inv @ f.matrix(), f.label)
    clear_hover_pins()


def current(obj):
    if _active is None or obj is None or int(obj.get("sketch_obj_uid", 0)) != _active[0]:
        return None
    m = h.get_effective_world_matrix(obj) @ _active[1]
    return frame(m.translation, m.col[0].xyz, m.col[1].xyz, _active[2])


def face_at(context, xy):
    """Use evaluated geometry for native meshes and CAD topology for CAD edges."""
    from .operators.snap import _mat4_to_cols_array
    region, rv = context.region, context.region_data
    ray = view3d_utils.region_2d_to_origin_3d(region, rv, xy)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv, xy)
    deps = context.evaluated_depsgraph_get()
    hit, o, n, idx, obj, matrix = context.scene.ray_cast(deps, ray, direction)
    if not hit or obj is None or obj.type != 'MESH' or not obj.visible_get():
        return None, []
    points = []
    if h.is_sketch_object(obj):
        picked = h.KERNEL.pick_face(h.ensure_sketch_context(obj), list(ray), list(direction),
                                    _mat4_to_cols_array(matrix))
        if picked and (Vector(picked.hit_world) - o).length < 1.e-4:
            points = [Vector(p) for p in picked.outer_world]
    if not points:
        mesh = obj.evaluated_get(deps).data
        if 0 <= idx < len(mesh.polygons):
            points = [matrix @ mesh.vertices[i].co for i in mesh.polygons[idx].vertices]
    if len(points) < 3:
        return None, []
    # Compute a world normal from the actual surface, including nonuniform scale.
    edges = list(zip(points, points[1:] + points[:1]))
    normal = sum(((a-o).cross(b-o) for a, b in edges), Vector()).normalized()
    if normal.dot(direction) > 0:
        normal.negate()
    u = max((b-a for a, b in edges), key=lambda v: v.length_squared)
    if normal.length < .5 or any(abs(normal.dot(p-o)) > max(1.e-5, u.length * 1.e-5) for p in points):
        return None, []
    u -= normal * u.dot(normal)
    if max(u, key=abs) < 0:
        u.negate()
    return frame(o, u, normal.cross(u), "Cara · " + obj.name), [p for pair in edges for p in pair]


def grid(f, rv):
    """Small world-space reference with 1/2/5 spacing at the current zoom."""
    o, x, y, n, _ = f
    span = max(.00001, float(rv.view_distance) / 24.)
    unit = 10. ** math.floor(math.log10(span))
    step = min((unit * k for k in (1,2,5,10)), key=lambda k: abs(k-span))
    length = 4 * step
    lines = []
    for i in range(-4, 5):
        for a,b in ((x,y),(y,x)):
            c = o + a * (i * step)
            lines.extend((c-b*length, c+b*length))
    return [(lines, (.32,.77,1.,.30), 1.),
            ([o, o+x*length], (1.,.21,.14,1.), 2.8),
            ([o, o+y*length], (.22,1.,.34,1.), 2.8),
            ([o, o+n*step], (.18,.49,1.,1.), 2.5)]


class SKETCH_OT_work_plane(bpy.types.Operator):
    """Fija un plano de dibujo con una cara, tres puntos o los ejes del grupo. Retroceso lo libera"""
    bl_idname = "sketch_mode.work_plane"
    bl_label = "Plano de trabajo"
    bl_options = {'BLOCKING'}
    clear_plane: bpy.props.BoolProperty(options={'SKIP_SAVE', 'HIDDEN'})

    @classmethod
    def poll(cls, context):
        obj = h.get_editing_context_object(context)
        return context.mode == 'OBJECT' and obj is not None and not h.is_sketch_group_locked(obj)

    def _preview(self, context, xy):
        from .operators.snap import solve_viewport_snap
        from .viewport_overlay import OVERLAY_STATE as state
        self.xy = xy
        state.extra_3d_batches = []
        state.extra_2d_markers = []
        state.current_pt = None
        self.point = self.candidate = None
        hint = "Apunta a una cara plana"
        if self.mode == 'F':
            self.candidate, ring = face_at(context, xy)
            if self.candidate:
                state.extra_3d_batches.append((ring, (.16,.8,1.,1.), 2.5))
        else:
            res = solve_viewport_snap(context, *xy, obj=self.obj)
            hint = "Apunta a una referencia"
            if res and res.valid:
                p = self.point = Vector(res.world_pos)
                if self.mode == 'T':
                    hint = ("1 · Origen", "2 · Dirección X", "3 · Lado Y")[len(self.points)]
                    if self.points:
                        state.extra_3d_batches.append(([self.points[0],p], (1.,.79,.18,1.), 2.))
                    if len(self.points) == 2:
                        o, a = self.points
                        state.extra_3d_batches.append(([o,a], (1.,.2,.14,1.), 2.5))
                        self.candidate = frame(o, a-o, p-o, "Tres puntos")
                        if not self.candidate:
                            hint = "Elige un punto fuera de la recta"
                    hint += "  " + res.label
                else:
                    _, x, y, z, _ = h.get_working_axes_world(context, self.obj)
                    u, v, label = {'X': (y,z,'YZ'), 'Y': (x,z,'XZ'), 'Z': (x,y,'XY')}[self.mode]
                    self.candidate = frame(p,u,v,label + " del grupo")
                state.extra_2d_markers = [(pt,"CIRCLE",(.17,.88,1.,1.),5.) for pt in self.points+[p]]
        if self.candidate:
            self.candidate = turn(self.candidate, self.turns)
            state.extra_3d_batches.extend(grid(self.candidate, context.region_data))
            hint = self.candidate.label + " · Clic para fijar"
        context.area.header_text_set(f"Plano   {hint}    F Cara   T Tres puntos   X/Y/Z   R Girar 90°   Retroceso Liberar   Esc Cancelar")
        context.area.tag_redraw()

    def invoke(self, context, event):
        from .viewport_overlay import OVERLAY_STATE as state
        if not context.area or context.area.type != 'VIEW_3D' or state.modal_active:
            return {'CANCELLED'}
        if self.clear_plane:
            reset()
            context.area.tag_redraw()
            return {'FINISHED'}
        self.obj = h.get_editing_context_object(context)
        self.points, self.turns, self.mode = [], 0, 'F'
        state.clear()
        state.modal_active = state.picking_plane = True
        self._preview(context, (event.mouse_region_x, event.mouse_region_y))
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        from .viewport_overlay import OVERLAY_STATE
        OVERLAY_STATE.clear()
        if context.area:
            context.area.header_text_set(None)
            context.area.tag_redraw()

    def modal(self, context, event):
        from .operators.input import NAVIGATION_EVENTS
        from .viewport_overlay import OVERLAY_STATE
        if (event.type in {'ESC','RIGHTMOUSE'} or not context.area or not self.poll(context)
                or not OVERLAY_STATE.picking_plane or self.obj != h.get_editing_context_object(context)):
            self.cancel(context)
            return {'CANCELLED'}
        if event.type in NAVIGATION_EVENTS:
            return {'PASS_THROUGH'}
        xy = (event.mouse_region_x, event.mouse_region_y)
        if event.type == 'MOUSEMOVE':
            self._preview(context, xy)
        elif event.value == 'PRESS' and not event.is_repeat:
            if event.type == 'BACK_SPACE':
                reset()
                self.cancel(context)
                return {'FINISHED'}
            if event.type in {'F','T','X','Y','Z'}:
                self.mode, self.turns, self.points = event.type, 0, []
            elif event.type == 'R':
                self.turns = (self.turns + 1) % 4
            self._preview(context, xy)
            if event.type in {'LEFTMOUSE','RET','NUMPAD_ENTER'}:
                if self.candidate:
                    try:
                        activate(self.obj, self.candidate)
                    except ValueError:
                        self.report({'WARNING'}, "El grupo tiene una escala nula")
                        self.cancel(context)
                        return {'CANCELLED'}
                    self.cancel(context)
                    return {'FINISHED'}
                if self.mode == 'T' and self.point is not None and len(self.points) < 2:
                    if not self.points or (self.point-self.points[0]).length > 1.e-6:
                        self.points.append(self.point)
                        self._preview(context, xy)
        return {'RUNNING_MODAL'}
