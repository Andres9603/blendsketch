"""K9 numeric domains and Rust curve replay in Blender."""
import math
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon.operators.curves import arc_measure
from blender_addon.operators.input import parse_scale_or_length_vcb as scale, parse_vcb_angle_or_slope_rad as angle

addon.register()
try:
    assert arc_measure('50cm') == (.5,None,'')
    assert arc_measure('24s') == (None,24,'')
    assert arc_measure('-90°',True)[0] == -math.pi/2
    for val in ('0','2s','129s','50c','-1','1/0'):
        assert arc_measure(val)[2], val
    for val in ('361','0','--','-361','nan'):
        assert arc_measure(val,True)[2],val
    assert scale('0',5)==0 and scale('-1',5)==-1
    assert scale('150cm',3)==.5 and scale('2.5m',5)==.5
    for raw in ('1c','nan','1e99','inf','0.000001'):
        assert scale(raw,2) is None,raw
    assert abs(math.tan(angle('1:12'))-1/12)<1e-8
    assert abs(math.tan(angle('25%'))-.25)<1e-8
    k=addon.hierarchy.KERNEL
    for height in (.5,.98,1.,1.02,2):
        for n in (7,12,24):
            a,b,c=[0,0,0],[1,height,0],[2,0,0]
            pts,center,rad=k.preview_three_point_arc(a,b,c,n)
            replay=k.preview_radius_arc(a,c,pts[n//2],center,rad,n)[0]
            assert len(pts)==len(replay)==n+1
            assert max(map(math.dist,pts,replay))<1e-5
    try:
        k.preview_radius_arc(a,c,b,center,.9,12)
    except ValueError:
        pass
    else:
        raise AssertionError('radius below half chord')
    print('PASS K9 numeric domains, arc radius and exact bulge, scale, slopes')
finally:
    addon.unregister()
