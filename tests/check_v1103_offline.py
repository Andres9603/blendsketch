"""K4. Exercise the extension directly without opening Blender."""
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender_addon"))
import sketch_core


kernel = sketch_core.SketchKernel()
identity = [float(i % 5 == 0) for i in range(16)]
cid = kernel.create_context()
kernel.add_segment(cid, [.25, .45, 2.], [.4, .5, 2.])
source = bytes(kernel.serialize_context(cid))
instances = [(cid, identity, False)]


def solve(frame, pos, locked, start=None, flags=127):
    x,y = pos
    return kernel.solve_snap_scene(instances, frame, [x,y,10], [0,0,-1], identity,
        [1000,1000], [500*(1+x),500*(1+y)], start, locked, flags, drawing_plane=True)


for deg in (-77, -33, 0, 19, 45, 81):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    frame = [1,0,0,0, 0,c,s,0, 0,-s,c,0, .1,.2,.3,1]
    for xy in ((.25,.45),(.325,.475),(.12,-.27),(-.5,.5)):
        for lock in (0,1,2,-1,-2):
            hit = solve(frame,xy,lock,[.1,.2,.3])
            assert hit.valid
            x,y,z = hit.world_pos
            assert abs((z-.3)*c-(y-.2)*s)<1e-10
            if lock in (1,-2):
                assert abs(y-.2)<1e-10 and abs(z-.3)<1e-10
            if lock in (2,-1):
                assert abs(x-.1)<1e-10
    ref = solve(frame,(.25,.45),0)
    assert ref.snap_kind=="ENDPOINT" and not ref.hit_existing_vertex
    assert ref.has_guide_pt and abs(ref.guide_pt[2]-2.)<1e-10
    assert abs(solve(frame,(.25,.45),0,flags=0).world_pos[1]-.45)<1e-9

assert source == bytes(kernel.serialize_context(cid))
print("PASS K4 projected endpoint, closed reference, 120 plane and axis combinations")
