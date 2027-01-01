"""L6 modal math and kernel integration. -- --stub only replaces the Rust bridge."""
import json
import math
import sys
import types
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

import bpy
from mathutils import Matrix, Vector, Quaternion

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
stub = '--stub' in sys.argv
if stub:
    module = types.ModuleType('blender_addon.sketch_core')
    module.SketchKernel = MagicMock
    sys.modules[module.__name__] = module
import blender_addon as addon
from blender_addon import hierarchy as h, shortcuts
from blender_addon.operators import quick, transform as t, scale as sc
from blender_addon.viewport_overlay import OVERLAY_STATE as overlay

V = Vector
world = Matrix.Identity(4)
ctx = NS(region=NS(), region_data=NS(view_matrix=world), area=MagicMock(), screen=None,
         scene=bpy.context.scene, view_layer=None)


def event(key, x=0, y=0, **mods):
    attrs = dict(type=key, value='PRESS', alt=False, ctrl=False, shift=False, oskey=False,
                 is_repeat=False, mouse_region_x=x, mouse_region_y=y, unicode='')
    attrs.update(mods)
    return NS(**attrs)


def harness(cls, **values):
    obj = NS(**values)
    for key, method in vars(cls).items():
        if callable(method) and not key.startswith('__'):
            setattr(obj, key, types.MethodType(method, obj))
    obj.report = MagicMock()
    return obj


def run():
    maps = bpy.context.window_manager.keyconfigs.addon.keymaps
    km = maps[shortcuts.tool_keymap_name('Rotate')]
    axes = {'X':1,'Y':2,'Z':3,'RIGHT_ARROW':1,'LEFT_ARROW':2,'UP_ARROW':3}
    for key, code in axes.items():
        assert t._axis_code_from_key_event(event(key)) == code
        assert any(i.type == key and i.idname == 'sketch_mode.rotate_array'
                   and i.properties.from_protractor for i in km.keymap_items)
    face = NS(hit_world=(4,7,3))
    assert quick.point(ctx, (1,2), V((0,0,0)), face=face, snap=NS(valid=False)) == V((4,7,3))
    assert quick.point(ctx, (1,2), V((0,0,0)), face=face,
                       snap=NS(valid=True,snap_kind='ENDPOINT',world_pos=(8,9,1))) == V((8,9,1))
    print("PASS L6 Rotate pivot and six tool key bindings")

    axes = [V(a) for a in [(1,0,0),(0,1,0),(0,0,1)]]
    with patch.object(quick.view, 'region_2d_to_location_3d',
                      side_effect=lambda r,rv,xy,d: V((*xy,d.z))):
        for lock, delta in [(0,(2,4,0)),(1,(2,0,0)),(2,(0,4,0))]:
            assert quick.grab_delta(ctx,(7,3),(9,7),V((1,1,9)),lock,axes,None) == V(delta)
    op = harness(t.SKETCH_OT_move_array, element_mode=True, typed_buffer='',
                 slide=None, picking_base=False, base_pt=V((0,0,0)), last_mouse=(0,0),
                 operation_source='{"parameters":{}}', free_grab=True)
    op._refresh_dragging = MagicMock()
    with patch.object(quick,'point',return_value=V((4,5,6))):
        op._quick_event(ctx,event('B'))
        op._quick_event(ctx,event('LEFTMOUSE',4,5))
    assert op.base_pt == V((4,5,6)) and not op.free_grab
    assert json.loads(op.operation_source)['parameters']['base'] == [4.,5.,6.]
    assert t.parse_array_expression('*5') == ('MUL',5)
    assert t.parse_array_expression('/5') == ('DIV',5)
    print("PASS L6 G free, locks, picked base and arrays")

    rails = [(1,3,(0,0,0),(0,20,0)), (1,4,(0,0,0),(0,-20,0)), (2,5,(10,0,0),(10,10,0))]
    with patch.object(quick.view,'location_3d_to_region_2d',side_effect=lambda r,rv,p: p.xy):
        slide = quick.Slide(ctx, world, rails, (10,10), [(1,2)])
        slide.refresh(ctx,(10,18))
        assert slide.paths == [(1,3),(2,5)] and 0 < slide.factor < 1
        slide.text = '.5'
        slide.refresh(ctx,(10,18))
        assert overlay.extra_2d_markers[0][0] == V((0,10,0))
        assert overlay.extra_2d_markers[1][0] == V((10,5,0))
        assert overlay.extra_3d_batches[-1][0] == [V((0,10,0)), V((10,5,0))]
        slide.text = '1.5'
        slide.refresh(ctx,(10,18))
        assert overlay.measure_error and not slide.factor
    print("PASS L6 GG rail choice, factor, preview and bounds")

    rot = harness(t.SKETCH_OT_rotate_array, step=2, quick_rotate=True, trackball=False,
                  axis_world=axes[2], view_axis=axes[2], center_pt=V((0,0,0)),
                  element_mode=True, plane_code=0, typed_buffer='', last_mouse=(15,0),
                  copy_mode=False, vertex_only=False, ctx_id=1, orig_matrix=world)
    rot._protractor_world_radius = lambda context: .5
    kernel = MagicMock()
    with patch.object(t,'KERNEL',kernel), patch.object(t,'set_overlay_cursor'), \
         patch.object(quick.view, 'location_3d_to_region_2d',return_value=V((0,0))), \
         patch.object(quick,'point',return_value=V((1,1,0))), \
         patch.object(quick,'arm',side_effect=lambda c,o,n,xy: (V((*xy,0)),True)):
        rot.modal(ctx,event('R'))
        rot._refresh_step2_rotate(ctx,75,80)
        q = Quaternion(rot.axis_world,rot.effective_angle_rad)
        assert abs(q.x) > .01 and abs(q.y) > .01
        rot.modal(ctx,event('B'))
        rot.modal(ctx,event('LEFTMOUSE',1,1))
        rot.modal(ctx,event('LEFTMOUSE',1,1))
        assert rot.step == 1
        rot.modal(ctx,event('LEFTMOUSE',5,1))
        rot._refresh_step2_rotate(ctx,1,5)
        assert abs(rot.effective_angle_rad-math.pi/2)<1e-6 and rot.center_pt == V((1,1,0))
    print("PASS L6 RR Trackball, B pivot, zero arm guard and three-point 90 degrees")

    scale = harness(sc.SKETCH_OT_scale_selection, pivot_world=V((0,0,0)), element_mode=True,
                    pick_stage=0, initial_radial=V((10,0)), init_dist_px=10., pivot_px=V((0,0)),
                    axis_mode='UNIFORME', scale_frame_world=None, custom_dir_world=None,
                    ctx_id=1, orig_matrix=world, typed_buffer='')
    with patch.object(sc,'KERNEL',kernel), patch.object(sc,'set_overlay_cursor'), \
         patch.object(sc.view3d_utils,'region_2d_to_location_3d',return_value=V((0,0,0))), \
         patch.object(quick,'point',side_effect=[V((1,1,0)),V((1,1,0)),V((3,1,0)),V((3,1,0)),V((5,1,0))]):
        for key in ['B','LEFTMOUSE','LEFTMOUSE']:
            scale.modal(ctx,event(key))
        scale._refresh_scale(ctx,5,1)
        assert abs(scale.current_factor-2)<1e-6
        scale.typed_buffer = '3cm'
        scale._refresh_scale(ctx,5,1)
        assert abs(scale.current_factor-.015)<1e-6
        assert scale.pivot_world == V((1,1,0))
        scale.axis_mode = 'X'
        scale.reference_end = V((4,5,0))
        scale.typed_buffer = '5m'
        scale._refresh_scale(ctx,5,1)
        assert abs(scale.current_factor-1.)<1e-6
        scale.typed_buffer = '3cm'
        scale._refresh_scale(ctx,5,1)
        assert overlay.measure_error
    print("PASS L6 S three points, 3cm, axis-constrained 3-4-5 and impossible length")

    if not stub:
        k = h.KERNEL
        cid = k.import_blender_mesh([(0,0,0),(2,0,0),(3,4,0),(0,2,0)],
             [(0,1,False),(1,2,False),(2,3,False),(3,0,False)], [([0,1,2,3],2)])
        k.restore_selection_snapshot(cid,[],[0],[])
        paths = [(a,b) for a,b,*_ in k.slide_rails(cid)]
        assert set(paths) == {(0,3),(1,2)}
        assert k.slide_edges(cid) == [(0,1)]
        k.apply_slide(cid, paths, .5)
        pts = k.export_mesh_ex(cid,None)[0]
        assert (2.5,2.,0.) in list(zip(pts[::3],pts[1::3],pts[2::3]))
        print("PASS L6 Rust slide integration")


addon.register()
try:
    run()
finally:
    overlay.clear()
    addon.unregister()
