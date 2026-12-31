"""Rectangle inference against stacked CAD faces and visible references."""
from pathlib import Path
import sys
import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import hierarchy as h
from blender_addon.operators.snap import _mat4_to_cols_array as cols

k = h.KERNEL
identity = cols(Matrix.Identity(4))
proj = cols(Matrix.Diagonal((.1, .1, -.01, 1.)))


def scene():
    wall, rear, front = [k.create_context() for _ in range(3)]
    k.add_polyline(wall, [[-5,-5,1],[5,-5,1],[5,5,1],[-5,5,1]], True)
    k.add_polyline(rear, [[1,1,0],[2,1,0]], False)
    k.add_polyline(front, [[1.08,1,1],[1.08,2,1]], False)
    return [(wall, identity, True), (rear, identity, False), (front, identity, False)]


def query(targets, x, y, radius=14, mask=127, **kw):
    return k.solve_snap_scene(targets, identity, [(x-500)/50,(y-500)/50,20],
                              [0,0,-1], proj, [1000,1000], [x,y], None, 0, mask, radius, **kw)


addon.register()
try:
    targets = scene()
    for x,y in [(550,550),(550,562),(575,550),(500,500)]:
        old = query(targets[:2],x,y)
        print("global", x, y, old.snap_kind, list(old.world_pos),flush=True)
    assert bpy.context.scene.sketch_snaps.rectangle_snap_px == 6
    assert bpy.context.scene.sketch_snaps.snap_radius_px == 14
    assert query(targets[:2],550,562).snap_kind == "ENDPOINT"
    for xy in [(550,550),(550,562),(575,550),(500,500)]:
        hit = query(targets[:2],*xy,6,rectangle=True)
        assert hit.snap_kind == 'ON_FACE' and hit.rectangle_axes, hit.snap_kind
        assert abs(hit.world_pos[2]-1) < 1.e-7
        assert abs(hit.world_pos[0]-(xy[0]-500)/50) < 1.e-7
        assert abs(hit.world_pos[1]-(xy[1]-500)/50) < 1.e-7
    hit = query(targets,550,550,6,rectangle=True)
    assert hit.snap_kind == 'ENDPOINT' and abs(hit.world_pos[0]-1.08) < 1.e-6, hit.snap_kind
    for x in [547,545,540]:
        assert query(targets,x,550,6,rectangle=True).snap_kind == 'ON_FACE'
    assert query(targets,554,550,0,rectangle=True).snap_kind == 'ON_FACE'
    assert query(targets,554,550,6,mask=8,rectangle=True).snap_kind == 'ON_FACE'
    assert query(targets,556,569,6,rectangle=True).snap_kind == 'ON_EDGE'
    assert query(targets,558,569,6,rectangle=True).snap_kind == 'ON_FACE'
    assert query(targets,554,575,6,rectangle=True).snap_kind == 'MIDPOINT'
    plane = [[0,0,1],[0,0,1]]
    assert query(targets[1:2],550,550,6,rectangle=True,rectangle_plane=plane).world_pos[2] == 1
    remote = query(targets[:1],600,552,6,rectangle=True,hover_refs=[[0,1,1]])
    assert remote.snap_kind == 'ON_FACE',remote.snap_kind
    # Nonuniform scale, mirrored axis and shear. The frame must follow the actual face.
    m = Matrix(((1.5,.2,0,0),(0,-.5,0,0),(.1,.3,2,0),(0,0,0,1)))
    hit = query([(targets[0][0], cols(m),False)], 536, 508, 6, rectangle=True)
    u,v,n = map(Vector, hit.rectangle_axes)
    assert abs((m.inverted() @ Vector(hit.world_pos)).z - 1)<1.e-5
    assert abs(n.dot(m.col[0].xyz)) < 1.e-5 and abs(n.dot(m.col[1].xyz)) < 1.e-5
    assert n.z > 0 and (u.cross(v)-n).length < 1.e-5
    print("PASS K11 front face, hidden endpoint, coplanar priority, edge radii, zero, remote, shear")
finally:
    addon.unregister()
