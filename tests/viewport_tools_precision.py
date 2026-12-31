"""Test K9 interactive precision in a disposable profile."""
import math
import os
from pathlib import Path
import traceback

import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Euler, Vector
from bl_ext.user_default.sketch_mode_core import hierarchy as h, viewport_overlay as overlay

profile = Path(os.environ["BLENDER_USER_RESOURCES"]).resolve()
assert (profile / ".blendsketch-qa").is_file()
assert Path(h.__file__).resolve().is_relative_to(profile)
assert not bpy.app.background and not bpy.data.filepath
ctx = bpy.context
kernel = h.KERNEL
window = ctx.window_manager.windows[0]
area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
region = next(r for r in area.regions if r.type == 'WINDOW')
rv = area.spaces.active.region_3d


def event(kind, value, xy, **mods):
    window.event_simulate(type=kind, value=value, x=round(xy[0]), y=round(xy[1]), **mods)


def key(kind, xy, **mods):
    event(kind, "PRESS", xy, **mods)
    mods.pop("unicode", None)
    event(kind, "RELEASE", xy, **mods)


def move(xy):
    event("MOUSEMOVE", "NOTHING", xy)


def pt2d(world_pt):
    p = location_3d_to_region_2d(region, rv, Vector(world_pt))
    assert p is not None, f"Point outside view: {world_pt}"
    return (region.x + round(p.x), region.y + round(p.y))


def world_verts(obj):
    return [obj.matrix_world @ v.co for v in obj.data.vertices]


def assert_preview_in_mesh(preview_pts, obj, tol=1e-4, msg=""):
    verts = world_verts(obj)
    for p in preview_pts:
        pv = Vector(p)
        assert any((pv - v).length <= tol for v in verts), (msg, pv, verts[:12])


def type_keys(seq, xy):
    for item in seq:
        if isinstance(item, tuple):
            key(item[0], xy, **item[1])
        else:
            key(item, xy)


def reset_scene_objs():
    h.exit_all_sketch_contexts(ctx)
    for o in list(bpy.data.objects):
        if o.name != "Cube":
            bpy.data.objects.remove(o, do_unlink=True)
    bpy.data.objects["Cube"].hide_set(True)


def run():
    print("WINDOW", window.x, window.y, window.width, window.height, flush=True)
    ctx.preferences.view.smooth_view = 0
    state = overlay.OVERLAY_STATE
    bpy.data.objects["Cube"].hide_set(True)
    rv.view_perspective = 'ORTHO'
    rv.view_location = (1.0, 1.0, 0.0)
    rv.view_distance = 10.0
    bpy.ops.view3d.view_axis(type='TOP')
    area.tag_redraw()
    yield
    yield

    base=(region.x+region.width//2,region.y+region.height//2)
    right=(base[0]+120,base[1])
    tip=(base[0]+90,base[1]+75)
    def fresh():
        reset_scene_objs()
        cid=kernel.create_context()
        obj=h.create_sketch_group_object(ctx,"K9",cid)
        h.enter_sketch_context(ctx,obj)
        return obj,cid
    for tool in ('draw_arc','draw_arc_center','draw_rotated_rectangle','draw_arc_3pt'):
        obj,cid=fresh()
        move(base)
        yield
        assert getattr(bpy.ops.sketch_mode,tool)('INVOKE_DEFAULT',True)=={'RUNNING_MODAL'}
        yield
        move(tip if tool=='draw_arc_3pt' else right)
        yield
        if tool=='draw_arc_3pt':
            key('LEFTMOUSE',tip)
        else:
            type_keys(['TWO','C','RET'],right)
            yield
            assert state.measure_error and state.typed_buffer=='2c', (tool,state.measure_error,state.typed_buffer)
            type_keys(['BACK_SPACE','RET'],right)
        yield
        xy=right if tool=='draw_arc_3pt' else tip
        move(xy)
        yield
        if tool=='draw_arc':
            type_keys(['NINE','EIGHT','C','M'],xy)
        elif tool=='draw_arc_center':
            type_keys(['TWO','FOUR','S','RET','MINUS','NINE','ZERO'],xy)
        elif tool=='draw_arc_3pt':
            type_keys(['ONE','C','M','RET'],xy)
            yield
            assert state.measure_error and kernel.context_stats(cid)==(0,0,0)
            type_keys(['BACK_SPACE']*3+['FIVE'],xy)
        else:
            type_keys(['FIVE','ZERO','C','M','COMMA','MINUS','THREE','ZERO'],xy)
        yield
        assert not state.measure_error and state.extra_3d_batches,(tool,state.measure_error,state.typed_buffer)
        pts=state.extra_3d_batches[-1 if tool=='draw_arc_center' else 0][0]
        if tool=='draw_arc':
            assert abs((state.current_pt-(pts[0]+pts[-1])*.5).length-.98)<1e-4
        if tool=='draw_arc_center':
            assert len(pts)==48 and abs((pts[0]-pts[-1]).length-math.sqrt(8))<1e-4
        if tool=='draw_rotated_rectangle':
            assert abs((pts[0]-pts[1]).length-2)<1e-5 and abs((pts[3]-pts[2]).length-.5)<1e-5
            assert abs(pts[3].z-pts[2].z+.25)<1e-5
        assert kernel.context_stats(cid)==(0,0,0)
        key('LEFTMOUSE',xy)
        yield
        yield
        assert not state.modal_active,(tool,state.measure_error)
        assert_preview_in_mesh(pts,obj,msg=tool)
        print('PASS K9',tool,flush=True)

    obj,cid=fresh()
    move(base)
    yield
    assert bpy.ops.sketch_mode.tape_measure('INVOKE_DEFAULT')=={'RUNNING_MODAL'}
    move(right)
    yield
    type_keys(['FIVE','ZERO','C','LEFTMOUSE'],right)
    yield
    assert state.measure_error and not kernel.export_guides(cid)[1]
    key('M',right)
    yield
    expected=state.current_pt.copy()
    key('LEFTMOUSE',right)
    yield
    guides=kernel.export_guides(cid)[1]
    assert len(guides)==1 and (obj.matrix_world@Vector(guides[0][0])-expected).length<1e-4
    assert abs((Vector(guides[0][0])-Vector(guides[0][1])).length-.5)<1e-4
    print('PASS K9 tape',flush=True)
    obj,cid=fresh()
    move(base)
    yield
    assert bpy.ops.sketch_mode.protractor_guide('INVOKE_DEFAULT')=={'RUNNING_MODAL'}
    yield
    # Invoking after a mouse release may already have set the center.
    if not state.extra_3d_batches or state.extra_3d_batches[-1][-1]!=2.4:
        key('LEFTMOUSE',base)
        yield
    move(right)
    yield
    key('LEFTMOUSE',right)
    yield
    move(tip)
    yield
    type_keys(['ONE',('SEMI_COLON',{'shift':True,'unicode':':'}),'RET'],tip)
    yield
    assert state.measure_error and not kernel.export_guides(cid)[0],(state.typed_buffer,state.measure_error,kernel.export_guides(cid),state.modal_active)
    type_keys(['ONE','TWO','LEFTMOUSE'],tip)
    yield
    direction=kernel.export_guides(cid)[0][0][1]
    assert abs(direction[1]/direction[0]-1/12)<1e-4,direction
    print('PASS K9 slope',flush=True)
    obj,cid=fresh()
    kernel.add_polyline(cid,[(0,0,0),(3,0,0),(3,1,0),(0,1,0)],True)
    kernel.push_pull(cid,1,1.)
    kernel.select_all(cid,True)
    h.sync_rust_to_blender_mesh(obj,cid)
    h.save_edit_history(ctx)
    yield
    key('S',tip)
    yield
    type_keys(['X','ONE','FIVE','ZERO','C','LEFTMOUSE'],tip)
    yield
    assert state.measure_error and state.modal_active
    type_keys(['M','RET'],tip)
    yield
    lo,hi=kernel.context_bounds(cid)
    assert abs(hi[0]-lo[0]-1.5)<1e-4,(lo,hi)
    print('PASS K9 scale length',flush=True)
    kernel.select_all(cid,True)
    _,edges=kernel.get_selection_snapshot(cid)
    kernel.restore_selection_snapshot(cid,[],edges[:1],[])
    h.save_edit_history(ctx)
    saved=bytes(kernel.serialize_context(cid))
    assert bpy.ops.sketch_mode.bevel_edges('INVOKE_DEFAULT')=={'RUNNING_MODAL'}
    yield
    type_keys(['SIX','FIVE','S','RET'],tip)
    yield
    assert state.measure_error and bytes(kernel.serialize_context(cid))==saved
    type_keys(['BACK_SPACE','BACK_SPACE','S','TWO','C','M'],tip)
    yield
    assert not state.measure_error and state.extra_3d_batches
    key('ESC',tip)
    yield
    assert not state.modal_active and bytes(kernel.serialize_context(cid))==saved
    print('PASS K9 bevel',flush=True)

    from bl_ext.user_default.sketch_mode_core.operators import scale
    kernel.select_all(cid,True)
    h.save_edit_history(ctx)
    rv.view_rotation=Euler((.95,0,.55)).to_quaternion()
    rv.update()
    yield
    key("S",base,shift=True)
    yield
    target,_,element,_,lo,hi = scale.resolve_scale_cage_target(ctx)
    assert target==obj and element
    grip=pt2d(obj.matrix_world @ dict(scale.enumerate_scale_cage_grips(lo,hi))[1,0,0])
    move(grip)
    yield
    key("LEFTMOUSE",grip)
    yield
    assert state.modal_active
    type_keys(['LEFT_CTRL','TWO','ZERO','ZERO','C','RET'],grip)
    yield
    assert state.measure_error and state.modal_active
    type_keys(['M','RET'],grip)
    yield
    lo2,hi2=kernel.context_bounds(cid)
    assert abs(hi2[0]-lo2[0]-2.)<1e-4 and abs(hi2[0]+lo2[0]-lo.x-hi.x)<1e-4,(lo2,hi2)
    print('PASS K9 cage center pivot',flush=True)
    h.set_view3d_tool_safe(ctx,"sketch_mode.select_tool")
    bpy.ops.view3d.view_axis(type='TOP')
    yield
    obj,cid=fresh()
    kernel.add_polyline(cid,[(0,0,0),(2,0,0),(2,1,0),(0,1,0)],True)
    h.sync_rust_to_blender_mesh(obj,cid)
    h.save_edit_history(ctx)
    yield
    left_pt=pt2d((0,0,0))
    right_pt=pt2d((2,0,0))
    move(left_pt)
    yield
    assert bpy.ops.sketch_mode.tape_measure("INVOKE_DEFAULT")=={'RUNNING_MODAL'}
    key('LEFT_CTRL',left_pt)
    move(right_pt)
    yield
    key('LEFTMOUSE',right_pt)
    yield
    assert state.measurement[0]=='Reescalar',state.measurement
    type_keys(['ONE','ZERO','ZERO','C','RET'],right_pt)
    yield
    assert state.measure_error
    type_keys(['M','RET'],right_pt)
    yield
    ctx.view_layer.update()
    verts=world_verts(obj)
    width=max(v.x for v in verts)-min(v.x for v in verts)
    assert abs(width-1.)<1e-4,width
    print('PASS K9 tape resize',flush=True)


steps = run()


def tick():
    try:
        with ctx.temp_override(window=window, area=area, region=region):
            next(steps)
        return 0.25
    except StopIteration:
        print("BLENDSKETCH VIEWPORT PASS", flush=True)
    except Exception:
        traceback.print_exc()
        print("BLENDSKETCH VIEWPORT FAIL", flush=True)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(tick, first_interval=1.0)
