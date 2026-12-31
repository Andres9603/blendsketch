"""K5. Control point selection in an isolated factory scene."""
from pathlib import Path
import sys
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import shortcuts as keys, hierarchy as h

ctx = bpy.context
k = h.KERNEL
ops = bpy.ops.sketch_mode


from mathutils import Matrix, Vector
from blender_addon import workplane as wp


def run():
    assert not ops.vertex_selection.poll()
    assert keys.get_shortcut_binding("vertex_menu") == ("V", False, False, False, True)
    obj, cid = h.get_or_create_sketch_object(ctx)
    k.add_polyline(cid, [[0,0,0],[1,0,0],[1,1,0],[0,1,0]], True)
    k.push_pull(cid, 1, 2., False)
    k.add_polyline(cid, [[5,0,0],[6,0,0]], False)
    h.sync_rust_to_blender_mesh(obj, cid)
    assert not ops.vertex_selection.poll()
    assert ops.edit_display(mode="VERTICES") == {'FINISHED'}
    assert ops.vertex_selection.poll()
    def geometry():
        return bytes(k.serialize_context(cid)), k.context_revision(cid)
    def points():
        return k.get_selected_vertices(cid)
    def seed(*ids):
        k.restore_selection_snapshot(cid, [], [], list(ids))
        h.save_edit_history(ctx)
    def apply(action, expected):
        assert ops.vertex_selection(action=action) == {'FINISHED'}
        assert len(points()) == expected, (action, points())
        assert geometry() == before
    before = geometry()
    ids = points()
    assert ops.vertex_selection(action='GROW') == {'CANCELLED'}
    assert points() == ids
    seed(0)
    apply('GROW', 4)
    apply('SHRINK', 1)
    assert points() == [0]
    apply('LINKED', 8)
    cube = points()
    seed(0,2)
    apply('PATH', 3)
    assert {0,2}.issubset(points()) and set(points()).issubset(cube)
    ops.select_action(action="ALL")
    loose = sorted(set(points()) - set(cube))
    assert len(loose) == 2
    seed(0, loose[0])
    for action in ('PATH','LEVEL','PLANE'):
        assert ops.vertex_selection(action=action) == {'CANCELLED'}
        assert points() == [0,loose[0]] and geometry() == before
    seed(0)
    apply('LEVEL', 6)
    assert set(loose).issubset(points())
    wp.activate(obj, wp.frame(Vector((0,0,2)), Vector((1,0,0)), Vector((0,1,0)), 'Top'))
    seed()
    apply('PLANE', 4)
    assert set(points()).issubset(cube)
    seed(loose[0])
    assert ops.select_action(action='ALL_CONNECTED') == {'FINISHED'}
    assert points() == loose
    assert ops.edit_display(mode="VERTICES") == {'FINISHED'}
    assert not ops.vertex_selection.poll()
    print("PASS K5 vertex selection, shortcuts, world level, work plane, invalid input, SKM8 and revision")


addon.register()
try:
    area = next(a for a in ctx.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with ctx.temp_override(area=area, region=region):
        run()
finally:
    addon.unregister()
