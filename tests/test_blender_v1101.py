"""K2. Test Make Face in a factory scene, including mesh synchronization."""
from pathlib import Path
import sys
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import shortcuts as keys, hierarchy as h
from blender_addon.entity_info import matrix

ctx = bpy.context
k = h.KERNEL
ops = bpy.ops.sketch_mode


def run():
    assert not ops.make_faces.poll()
    assert keys.get_shortcut_binding("make_faces") == ("F", False, False, True, True)
    obj, cid = h.get_or_create_sketch_object(ctx)
    assert ops.make_faces.poll()
    for a, b in [(0, 4), (1, 2), (5, 6)]:
        k.add_polyline(cid, [[a,a,0], [b,a,0], [b,b,0], [a,b,0]], True)
    k.select_all(cid, True)
    k.restore_selection_snapshot(cid, k.get_selection_snapshot(cid)[0], [], [])
    k.delete_selected(cid)
    k.add_polyline(cid, [[7,0,0],[8,0,0],[8,2,0],[7,2,0],[7,.0009,0]], False)
    k.select_all(cid, True)
    h.sync_rust_to_blender_mesh(obj, cid)
    def snapshot():
        return (bytes(k.serialize_context(cid)), k.get_selection_snapshot(cid), k.context_revision(cid))

    before = snapshot()
    m = matrix(obj)
    safe = k.make_faces(cid, m)
    assert safe[:4] == (2,0,1,0) and len(safe[7]) == 2, safe
    assert k.make_faces(cid,m,.001,True)[:4] == (4,0,0,1)
    assert k.make_faces(cid,m,.0005)[:4] == (2,0,1,0)
    assert not k.make_faces(cid,m,0,False,True,[([0,0,5],[0,0,1])])[4]
    assert before == snapshot()
    h.save_edit_history(ctx)
    assert ops.make_faces() == {'FINISHED'}
    assert k.context_stats(cid) == (17,16,2)
    assert k.selection_counts(cid)[0] == 2
    assert abs(sum(poly.area for poly in obj.data.polygons) - 16.) < .00001
    k.select_all(cid, True)
    before = snapshot()
    assert k.make_faces(cid,m,0,False,False)[:4] == (0,2,1,0)
    assert before == snapshot()
    assert ops.make_faces(close_gaps=True, tolerance_mm=1, fill_holes=True) == {'FINISHED'}
    assert k.context_stats(cid) == (17,17,4)
    assert abs(sum(poly.area for poly in obj.data.polygons) - 19.) < .00001
    assert not obj.data.validate()
    h.exit_sketch_context(ctx)
    assert not ops.make_faces.poll()
    print("PASS K2 Make Face, protected openings, gaps, cuts, selection, mesh and scope")


addon.register()
try:
    area = next(a for a in ctx.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with ctx.temp_override(area=area, region=region):
        run()
finally:
    addon.unregister()
