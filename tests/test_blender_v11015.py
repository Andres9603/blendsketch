"""L2. Verify preview, apply and visibility against the compiled extension."""
import sys
from pathlib import Path
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from blender_addon import hierarchy as h

k = h.KERNEL
mat = [x for col in Matrix.Identity(4).col for x in col]
cid = k.create_context()
for x in (0, 3):
    k.add_polyline(cid, [(x,0,0), (x+2,0,0), (x+2,2,0), (x,2,0)], True)
k.select_all(cid, True)
faces, edges = k.get_selection_snapshot(cid)
assert len(faces) == 2 and len(edges) == 8
before = bytes(k.serialize_context(cid))
for fs, es in [(faces, []), ([], edges)]:
    k.restore_selection_snapshot(cid, fs, es, [])
    for pos in ([.25,1,0], [4.75,1,0]):
        rings, dist = k.preview_selection_offset(cid, pos, None)
        assert abs(dist - .25) < 1e-7 and len(rings) == 2
        for ring, closed in rings:
            assert closed and all(.24999 <= p[1] <= 1.75001 for p in ring)
    assert k.preview_selection_offset(cid, [.1,.1,0], 1.1) is None
    assert bytes(k.serialize_context(cid)) == before
assert k.apply_selection_offset(cid, [.3,1,0], .25)
assert k.context_stats(cid)[2] == 4

cid = k.create_context()
k.add_polyline(cid, [(0,0,0),(1,0,0),(1,1,0),(0,1,0)], True)
k.push_pull(cid, 1, 1.)
k.restore_selection_snapshot(cid, [], [1], [])
k.bevel_edges(cid, mat, .03, 6, False)
assert len(k.export_hidden_soft_wires(cid)) == 2 * 5

cid = k.create_context()
k.add_polyline(cid, [(0,0,-.5),(0,0,.5)], False)
def pick(radius, visible):
    return k.select_control_vertices(cid, mat, mat, [100,100], [50,50], [51,51],
                                     radius, "REPLACE", [], visible)

assert pick(0., None) == 2
assert pick(0., lambda p: p[2] < 0) == 1
assert pick(6., lambda p: False) == 0
assert pick(6., None) == 1
saved = k.get_selected_vertices(cid)
try:
    pick(0., lambda p: 1 / 0)
except ZeroDivisionError:
    assert k.get_selected_vertices(cid) == saved
else:
    raise AssertionError("Visibility errors must leave selection unchanged")
print("PASS L2 closed faces and edges, bevel rails, point and box filtering")
