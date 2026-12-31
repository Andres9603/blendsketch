"""K3. Test Clean Up in a factory scene, including mesh synchronization."""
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


def fixture(k, cid):
    for x in (0., .0004):
        k.add_polyline(cid, [[x,0,0],[x,3,0]], False)
    k.add_polyline(cid, [[1,0,0],[4,0,0],[4,3,0],[1,3,0],[1,.0008,0]], False)
    k.add_polyline(cid, [[5,0,0],[5.001,0,0],[5,.001,0]], True)
    k.add_polyline(cid, [[5,2,0],[6,2,0],[6,3,0],[5,3,0]], True)


def run():
    assert not ops.clean_up.poll()
    assert keys.get_shortcut_binding("clean_up") == ("C", False, False, True, True)
    obj, cid = h.get_or_create_sketch_object(ctx)
    fixture(k, cid)
    k.add_dimension(cid, [1,0,0], [4,0,0], [0,-1,0])
    k.add_guide_line(cid, [0,0,0], [1,0,0])
    h.sync_rust_to_blender_mesh(obj, cid)
    assert ops.clean_up.poll()
    m = matrix(obj)
    dims = k.export_dimensions(cid)
    guides = k.guide_counts(cid)
    def snapshot():
        return bytes(k.serialize_context(cid)), k.context_revision(cid), k.get_selection_snapshot(cid)

    before = snapshot()
    report = k.clean_up(cid, m)[0]
    assert (report['duplicates'],report['tiny'],report['gaps'],report['applied']) == (1,1,1,0),report
    opts = dict(duplicates=True,tiny=True,gaps=True)
    assert k.clean_up(cid,m,**opts)[0]['applied'] == 3
    assert k.clean_up(cid,m,.0001,**opts)[0]['applied'] == 1
    assert not any(k.clean_up(cid,m,clip_planes=[([0,0,3],[0,0,1])])[1:])
    assert k.clean_up(cid,m,preview=False)[0]['applied'] == 0
    assert before == snapshot()
    for bad in (-.05, .101, float('nan')):
        try:
            k.clean_up(cid,m,bad,preview=False,**opts)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid tolerance accepted")
        assert snapshot() == before
    k.restore_selection_snapshot(cid,[],[0,1],[])
    h.save_edit_history(ctx)
    shared = h.make_component_instance(ctx,obj)
    assert obj.data == shared.data and obj.data.users == 2
    before = snapshot()
    assert ops.clean_up(selected_only=True,**opts) == {'CANCELLED'}
    assert snapshot() == before
    assert ops.clean_up(shared=True,selected_only=True,**opts) == {'FINISHED'}
    assert k.context_stats(cid) == (14,12,2)
    assert k.get_selection_snapshot(cid) == ([],[0])
    assert ops.clean_up(shared=True,gaps=True) == {'FINISHED'}
    assert k.context_stats(cid) == (14,13,2)
    assert ops.clean_up(shared=True,tiny=True) == {'FINISHED'}
    assert k.context_stats(cid) == (14,13,1)
    assert k.clean_up(cid,m,**opts)[0]['applied'] == 0
    assert not obj.data.validate()
    assert obj.data == shared.data and len(shared.data.vertices) == 14
    assert k.export_dimensions(cid) == dims and k.guide_counts(cid) == guides
    restored = k.deserialize_context(bytes(k.serialize_context(cid)))
    assert k.context_stats(restored) == (14,13,1)
    k.select_all(restored, True)
    assert k.make_faces(restored,m)[:2] == (2,1)
    h.exit_sketch_context(ctx)
    assert not ops.clean_up.poll()
    print('PASS K3 Clean Up, consent, scope, tolerances, linked instances, dimensions, guides and SKM8')


addon.register()
try:
    area = next(a for a in ctx.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with ctx.temp_override(area=area, region=region):
        run()
finally:
    addon.unregister()
