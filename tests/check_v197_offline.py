"""Core and isolated input checks with system Python. Does not load Blender."""
import ast
import math
from pathlib import Path
import sys
from types import SimpleNamespace as NS

root = Path(__file__).resolve().parents[1]
addon = root / 'blender_addon'
sys.path.insert(0, str(addon))
import sketch_core

for file in addon.rglob("*.py"):
    compile(file.read_text("utf8"), str(file), "exec")
kernel = sketch_core.SketchKernel()
cid = kernel.create_context()
kernel.add_polyline(cid, [[0,0,0],[2,0,0],[2,2,0],[0,2,0]], True)
kernel.push_pull(cid, 1, 2., False)
kernel.select_all(cid, True)
faces, edges = kernel.get_selection_snapshot(cid)
assert len(faces) == 6
kernel.recalculate_normals(cid)
kernel.reverse_faces(cid, faces[:2])
kernel.restore_selection_snapshot(cid, [faces[0]], [], [])
assert kernel.recalculate_normals(cid) == (2,1,0,0)
assert kernel.get_selection_snapshot(cid)[0] == faces[:1]
assert kernel.recalculate_normals(cid) == (0,1,0,0)
kernel.restore_selection_snapshot(cid, [], [edges[0]], [])
mat = [float(i % 5 == 0) for i in range(16)]
raw = bytes(kernel.serialize_context(cid))
for n in (1,2,6,16,64):
    assert kernel.bevel_edges(cid, mat, .1, n, True)
    assert bytes(kernel.serialize_context(cid)) == raw
tree = ast.parse((addon / "entity_info.py").read_text("utf8"))
nodes = [n for n in tree.body if getattr(n,"name","") in ("bevel_step","bevel_segments")]
cls = next(n for n in tree.body if getattr(n,"name","") == "SKETCH_OT_bevel_edges")
nodes.extend(n for n in cls.body if getattr(n,"name","") == "modal")
exec(compile(ast.Module(nodes, type_ignores=[]), "bevel_modal", "exec"))
h = NS(KERNEL=kernel)
ctx = NS(area=NS(tag_redraw=lambda: None))
obj = NS(as_pointer=lambda: 1)
target = lambda ctx: (obj, cid)
get_active_sketch_tool_id = lambda ctx: "BEVEL"
set_overlay_cursor = lambda *a, **kw: None
OVERLAY_STATE = NS(extra_3d_batches=[True], track_measurement=lambda ctx, event: None)
op = NS(edit_segments=False, size_locked=False, input_error="", pending_size=.081, pending_segments=6, size=.05, segments=1, last_x=10, units_per_pixel=.001, owner_tool="BEVEL", buf="",
        token=(1,cid,kernel.context_revision(cid),kernel.get_selection_snapshot(cid)),
        poll=lambda ctx: True, cancel=lambda ctx: None, _preview=lambda ctx: None,
        execute=lambda ctx: {"FINISHED"})
def event(key, x=10, shift=False):
    return modal(op,ctx,NS(type=key, value="PRESS", mouse_x=x, mouse_region_x=x,
                           mouse_region_y=10, shift=shift))
event("MOUSEMOVE",60)
assert math.isclose(op.size,.1)
event("MOUSEMOVE",40)
assert math.isclose(op.size,.08)
event("MOUSEMOVE",50,True)
assert math.isclose(op.size,.081)
for _ in range(70):
    event("WHEELUPMOUSE")
assert op.segments == 64
for _ in range(70):
    event("WHEELDOWNMOUSE")
assert op.segments == 1
op.buf = "6"
event("S")
assert op.segments == 6 and not op.buf
assert event("ESC") == {"CANCELLED"}
assert event("LEFTMOUSE") == {"FINISHED"}
kernel.bevel_edges(cid,mat,op.size,op.segments,False)
assert kernel.context_stats(cid)[2] == 12
bindings = ast.parse((addon / "shortcuts.py").read_text("utf8"))
specs = ast.literal_eval(next(n.value for n in bindings.body if isinstance(n,ast.Assign)
                          and getattr(n.targets[0],"id","")=="SHORTCUT_SPECS"))
assert len({s[5:9] for s in specs}) == len(specs)
print("PASS core, normals, selection, bevel geometry, preview, isolated controls and shortcut defaults")
