"""Pruebas de la extensión real y los controles aislados, sin importar bpy."""
import ast
import math
from pathlib import Path
import sys
from types import SimpleNamespace as NS

addon = Path(__file__).resolve().parents[1] / 'blender_addon'
sys.path.insert(0, str(addon))
import sketch_core

KERNEL = sketch_core.SketchKernel()
identity = [float(i % 5 == 0) for i in range(16)]
# Orthographic view of a cube in [0,2]^3. Nearest side is z=0.
view = identity.copy()
view[0] = view[5] = view[10] = .5
view[12:15] = [-.5] * 3


def cube():
    cid = KERNEL.create_context()
    KERNEL.add_polyline(cid, [[0,0,0], [2,0,0], [2,2,0], [0,2,0]], True)
    KERNEL.push_pull(cid, 1, 2., False)
    KERNEL.select_all(cid, True)
    faces, _ = KERNEL.get_selection_snapshot(cid)
    for slot, fid in enumerate(faces, 1):
        KERNEL.paint_faces(cid, fid, slot)
    return cid


def choose(cid, mode="REPLACE", a=(25,25), b=(25,25), radius=8., planes=()):
    return KERNEL.select_control_vertices(cid, view, identity, [100,100], a, b, radius, mode, list(planes))


c = cube()
clip = [([0,0,1], [0,0,1])]
assert len(KERNEL.export_control_vertices(c, clip)[0]) == 4
assert choose(c, planes=clip) == 1 and KERNEL.export_control_vertices(c)[1] == [[0.,0.,2.]]
assert choose(c) == 1 and KERNEL.export_control_vertices(c)[1] == [[0.,0.,0.]]
assert KERNEL.selection_counts(c) == (0,0)
assert choose(c, "ADD", (75,25)) == 2
assert choose(c, "TOGGLE", (75,25)) == 1
assert choose(c, "SUBTRACT") == 0
assert choose(c, a=(30,30), b=(20,20), radius=0.) == 2
assert choose(c, "INVERT") == 6
assert choose(c, "ALL") == 8
assert choose(c, "NONE") == 0
assert choose(c) == 1
assert KERNEL.preview_move_selection(c, [0,0,.5], False)
KERNEL.apply_move_selection(c, [[0,0,.5]], False)
assert KERNEL.export_control_vertices(c)[1] == [[0.,0.,.5]]
assert KERNEL.context_stats(c) == (8,13,7)
KERNEL.select_all(c, True)
slots = [KERNEL.get_face_material(c, f) for f in KERNEL.get_selection_snapshot(c)[0]]
assert set(slots) == set(range(1,7))
c = cube()
choose(c)
assert KERNEL.delete_selected(c) == (0,3)
assert KERNEL.context_stats(c) == (7,9,3)
c = cube()
assert choose(c, "ALL") == 8
KERNEL.apply_rotate_selection(c, [1,1,1], [0,0,1], [math.pi/2], False)
assert len(KERNEL.get_selected_vertices(c)) == 8
KERNEL.apply_scale_selection(c, [1,1,1], [1,1,0])
assert len(KERNEL.get_selected_vertices(c)) == 4
print('PASS control points, clipping, modifiers, folds, materials, move, rotate, scale and delete')

for axis in range(3):
    scales = [1.,1.,1.]
    scales[axis] = 0.
    for factors, direction in [(scales, None), ([0.]*3, [1.-v for v in scales])]:
        c = cube()
        raw = bytes(KERNEL.serialize_context(c))
        KERNEL.clear_selection(c)
        preview = KERNEL.preview_scale_selection(c, [1]*3, factors, direction, whole=True)
        assert preview and all(p[axis] == 1 for p in preview)
        assert bytes(KERNEL.serialize_context(c)) == raw and KERNEL.selection_counts(c) == (0,0)
        KERNEL.select_all(c, True)
        KERNEL.apply_scale_selection(c, [1]*3, factors, direction)
        assert KERNEL.context_stats(c) == (4,4,1)
        lo, hi = KERNEL.context_bounds(c)
        assert lo[axis] == hi[axis] == 1.
        assert all(lo[i] == 0 and hi[i] == 2 for i in range(3) if i != axis)
        KERNEL.select_all(c, True)
        assert KERNEL.get_face_material(c, KERNEL.get_selection_snapshot(c)[0][0]) > 0

for action in ("HIDE", "SOFTEN"):
    c = KERNEL.create_context()
    KERNEL.add_polyline(c, [[-.5,0,0],[.5,0,0]], False)
    assert KERNEL.apply_eraser_action(c, action, [0], [], []) == 1
    assert len(KERNEL.export_hidden_soft_wires(c)) == 2
    ray = (c, [0,0,2], [0,0,-1], identity, identity, [100,100], [50,50], 8.)
    assert KERNEL.pick_element_at(*ray, False)[0] == "NONE"
    assert KERNEL.pick_element_at(*ray, True) == ("EDGE", 0)
    KERNEL.select_at_click(c, "EDGE", 0, 1, False, "REPLACE", True)
    assert KERNEL.get_selection_snapshot(c)[1] == [0]
    KERNEL.apply_move_selection(c, [[0,.25,0]], False)
    assert all(p[1] == .25 for p in KERNEL.export_hidden_soft_wires(c))
    assert KERNEL.apply_eraser_action(c, "UNSOFTEN_UNHIDE", [0], [], []) == 1
    assert not KERNEL.export_hidden_soft_wires(c)
print('PASS flattening on all axes, preview, editable hidden and softened edges')


def extract(path, name, owner=None):
    tree = ast.parse((addon / path).read_text('utf8'))
    if owner:
        tree = next(n for n in tree.body if getattr(n, 'name', '') == owner)
    method = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
    env = globals().copy()
    exec(compile(ast.Module([method], type_ignores=[]), path, 'exec'), env)
    return env[name]


vectors = extract('operators/scale.py', '_build_scale_vectors')
grip = extract('operators/scale.py', '_build_grip_scale_xyz')
assert vectors(NS(axis_mode="UNIFORME"), 0.) == ([1.,1.,0.], None)
assert vectors(NS(axis_mode="X"), 0.) == ([0.,1.,1.], None)
assert vectors(NS(axis_mode="Y"), -1.) == ([1.,-1.,1.], None)
assert grip(NS(grip_code=(1,0,0)), 0., False) == [0.,1.,1.]
assert grip(NS(grip_code=(1,1,1)), 0., False) == [1.,1.,0.]
has_explicit_vcb_unit = extract('operators/input.py', 'has_explicit_vcb_unit')
assert extract('operators/input.py', 'parse_scale_or_length_vcb')("0") == 0.
c = cube()
tools = []
settings = NS(edit_vertices=False, edit_hidden=False)
ctx = NS(scene=NS(sketch_snaps=settings), area=NS(tag_redraw=lambda: None),
         selected_objects=[], view_layer=NS(objects=NS(active=None)))
obj = NS(select_set=lambda active: None)
get_editing_context_object = lambda context: obj
ensure_sketch_context = lambda target: c
save_edit_history = lambda context: None
set_view3d_tool_safe = lambda context, tool: tools.append(tool)
execute = extract('shortcuts.py', 'execute', 'SKETCH_OT_edit_display')
assert execute(NS(mode='VERTICES'), ctx) == {'FINISHED'}
assert settings.edit_vertices and tools[-1] == 'sketch_mode.select_tool'
choose(c)
execute(NS(mode='HIDDEN'), ctx)
assert settings.edit_hidden and not settings.edit_vertices and not KERNEL.get_selected_vertices(c)
execute(NS(mode='BEVEL'), ctx)
assert tools[-1] == 'sketch_mode.bevel_tool'
print("PASS typed zero, quick scale, scale cage and edit menu actions")


# Simulate the actual scale modal, including the numeric keyboard and commit.
inputs = ast.parse((addon / 'operators/input.py').read_text('utf8'))
for node in inputs.body:
    if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') in {
        'DIGIT_KEY_MAP', 'SCALE_UNIT_KEY_MAP', 'NAVIGATION_EVENTS',
    }:
        globals()[node.targets[0].id] = ast.literal_eval(node.value)
parse_scale_or_length_vcb = extract('operators/input.py', 'parse_scale_or_length_vcb')
OVERLAY_STATE = NS()
modal = extract('operators/scale.py', 'modal', 'SKETCH_OT_scale_selection')
for events, index in [(('ZERO','RET'), 2), (('X','NUMPAD_0','NUMPAD_ENTER'), 0),
                      (('Y','ZERO','RET'), 1)]:
    c = cube()
    def commit(context, factor):
        KERNEL.apply_scale_selection(c, [1]*3, *vectors(op, factor))
        return True
    op = NS(axis_mode="UNIFORME", typed_buffer="", last_mouse=(0,0),
            _refresh_scale=lambda *args: None, _cleanup=lambda ctx: None, _commit_scale=commit)
    for key in events:
        result = modal(op, ctx, NS(type=key, value='PRESS', ctrl=False, shift=False, alt=False))
    assert result == {'FINISHED'}
    low, high = KERNEL.context_bounds(c)
    assert low[index] == high[index] == 1.

# A zero ID is a real edge. Exercise the selection bridge as well as Rust.
c = KERNEL.create_context()
KERNEL.add_polyline(c, [[-.5,0,0],[.5,0,0]], False)
KERNEL.apply_eraser_action(c, "HIDE", [0], [], [])
class V:
    def __init__(self, coords):
        self.coords = coords
    def normalized(self):
        return self
    def __sub__(self, other):
        return V([a-b for a,b in zip(self.coords,other.coords)])
    def dot(self, other):
        return sum(a*b for a,b in zip(self.coords,other.coords))
    def __getattr__(self, axis):
        return self.coords['xyz'.index(axis)]
view3d_utils = NS(region_2d_to_origin_3d=lambda *args: V([0,0,2]),
                  region_2d_to_vector_3d=lambda *args: V([0,0,-1]))
ctx.region = NS(width=100, height=100)
ctx.region_data = NS(perspective_matrix=identity)
obj.children = []
_is_viewport_xray_active = lambda ctx: False
_mat4_to_cols_array = lambda matrix: identity
_pick_level_child_group = lambda *args: (None, math.inf)
_find_editable_sketch_targets = lambda ctx: [obj]
get_effective_world_matrix = lambda obj: NS(translation=V([0,0,0]))
construct = NS(pick=lambda *args: None, selected_guides=lambda *args: set(), clear_selection=lambda ctx: None)
point = extract("operators/selection.py", "_handle_point_click")
point(NS(), ctx, 50, 50, 1, "REPLACE")
assert KERNEL.get_selection_snapshot(c)[1] == [0]
print("PASS shortcut event sequences and hidden first-edge click")
