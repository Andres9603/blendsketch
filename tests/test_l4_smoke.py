"""Blender background, real RNA and mathutils, deterministic stand-in for Rust."""
import math
import sys
import types
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
stub = types.ModuleType("blender_addon.sketch_core")
stub.SketchKernel = MagicMock
sys.modules[stub.__name__] = stub
import blender_addon as addon
from blender_addon import (add_menu, curve_history, hierarchy as h, shortcuts, stroke_selection as strokes)
from blender_addon.operators import curves, drawing, flip
from blender_addon.viewport_overlay import OVERLAY_STATE as state


def check_tools():
    assert len(addon.TOOLS) == 28 and len(addon.CLASSES) == 100
    assert set(shortcuts.SKETCH_WORKSPACE_TOOL_LABELS) == {tool.bl_label for tool, _ in addon.TOOLS}
    for text, key in [('circulo','circle'), ('polygon','circle'), ('diámetro','circle_2pt'),
                      ('2pt','circle_2pt'), ('circle','circle'), ('arco','arc')]:
        assert add_menu.filter_draw_entries(text, shortcuts._DRAW_SECTIONS)[0]['key'] == key
    assert 'polygon' not in shortcuts._DRAW_ENTRIES
    maps = bpy.context.window_manager.keyconfigs.addon.keymaps
    items = maps[shortcuts.tool_keymap_name('Flip 3D')].keymap_items
    assert [i.idname for i in items if i.type == 'L' and not i.ctrl] == ['sketch_mode.flip_modifier']
    circle = maps[shortcuts.tool_keymap_name('2-Point Circle')]
    assert any(i.properties.two_point for i in circle.keymap_items if i.idname == 'sketch_mode.draw_circle')
    print('PASS L4 toolbar, search and keymaps')


def check_drawing():
    rect = drawing.SKETCH_OT_draw_rectangle
    op = NS(obj=None, ctx_id=1, p1=Vector((1,1,1)), u_axis=Vector((1,0,0)), v_axis=Vector((0,1,0)),
            free_corner=False, plane_normal=Vector((0,0,1)), from_center=True, force_square=False,
            plane_code=3, typed_buffer='2,50cm')
    op._compute_corners = lambda w,hgt: rect._compute_corners(op,w,hgt)
    ctx = NS(scene=bpy.context.scene, area=MagicMock())
    snap = NS(valid=True, world_pos=(-1.,2.,1.), snap_kind='ENDPOINT', label='test')
    with patch.object(drawing,'solve_viewport_snap',return_value=snap):
        rect._refresh(op,ctx,0,0)
        assert op.width_val == -2 and op.height_val == .5
        assert (op.corners[0]+op.corners[2])*.5 == op.p1
        op.typed_buffer = ''
        rect._refresh(op,ctx,0,0)
        assert op.corners[2] == Vector(snap.world_pos) and op.width_val == -4
        op.from_center = False
        rect._refresh(op,ctx,0,0)
        assert op.corners[0] == op.p1 and op.width_val == -2
    circle = curves.SKETCH_OT_draw_circle
    op = NS(two_point=True, typed_buffer='80cm', center_pt=Vector((1,2,1)), plane_normal=Vector((0,0,1)),
            obj=None, ctx_id=1, plane_code=3, segments=8, polygon_mode=False)
    op._radius_direction = lambda: circle._radius_direction(op)
    snap.world_pos = (3.,2.,1.)
    def preview(center,end,normal,n):
        c, d = Vector(center), Vector(end)-Vector(center)
        v = Vector(normal).cross(d)
        return [c + d*math.cos(math.tau*i/n) + v*math.sin(math.tau*i/n) for i in range(n)], d.length
    h.KERNEL.preview_circle.side_effect = preview
    with patch.object(curves,'solve_viewport_snap',return_value=snap):
        circle._refresh(op,ctx,0,0)
        assert abs(op.current_radius-.4)<1e-6 and state.measurement[0] == 'Diámetro'
        assert (op.circle_world_pts[4]-op.center_pt).length < 1e-5
        op.typed_buffer = '16s'
        circle._refresh(op,ctx,0,0)
        assert op.pending_segments == 16 and len(op.circle_world_pts) == 16
    obj = bpy.data.objects.new("Source", None)
    for radius in (.4,1.2):
        op.radius = radius
        curve_history.apply_curve(op,obj,1,dict(kind='circle',center=list(op.center_pt),direction=[1,0,0],
                                                normal=[0,0,1],two_point=True))
        ring = h.KERNEL.add_curve_polyline.call_args.args[1]
        assert (Vector(ring[4])-op.center_pt).length < 1e-5
        assert abs(ring[0][0]-1-2*radius) < 1e-5
    print('PASS L4 centered rectangle and diameter input, segments, replay anchor')


def check_mirror():
    parent = bpy.data.objects.new("Parent",None)
    group = bpy.data.objects.new("Group",bpy.data.meshes.new("Group"))
    for obj in (parent, group):
        bpy.context.collection.objects.link(obj)
    group.parent = parent
    group["is_sketch_group"] = True
    parent.rotation_euler.z = .45
    parent.scale = (2,3,.5)
    group.location = (1,2,3)
    original = h.get_effective_world_matrix(group)
    h.KERNEL.export_dimensions.return_value = []
    with patch.object(h,'ensure_sketch_context',return_value=1):
        result = flip._apply_world_plane_reflection_to_group(
            bpy.context, group, Vector((3,0,0)), Vector((1,0,0)), False, linked=True)
    assert result != group and result.data == group.data and group.parent == result.parent
    assert h.get_effective_world_matrix(group) == original
    for point in (Vector((0,0,0)),Vector((1,1,1)),Vector((3,-1,2))):
        expected = original @ point
        expected.x = 6 - expected.x
        assert (h.get_effective_world_matrix(result) @ point - expected).length < 1.e-5
    assert not h.KERNEL.apply_mirror.called
    print('PASS L4 linked reflection with nonuniform rotated parent')


def check_strokes():
    path = [Vector(x) for x in ((0,0),(4,0),(4,1),(1,1),(1,4),(0,4))]
    assert strokes.inside(Vector((.6,2)),path) and not strokes.inside(Vector((3,3)),path)
    settings = bpy.context.scene.sketch_snaps
    settings.spray_radius = 6
    obj = bpy.data.objects.new('Active',None)
    bpy.context.collection.objects.link(obj)
    ctx = NS(scene=bpy.context.scene, area=MagicMock(), region=NS(width=100,height=100),
             region_data=NS(perspective_matrix=Matrix.Identity(4)), selected_objects=[],
             view_layer=NS(objects=MagicMock()))
    event = NS(ctrl=False,shift=False)
    kernel = h.KERNEL
    kernel.get_selection_snapshot.return_value = ([99],[])
    kernel.get_selected_vertices.return_value = []
    kernel.stroke_targets.return_value = [(0,1,(0,0,0),(0,0,0)),(1,2,(-.7,-.6,0),(-.7,.6,0)),
                                          (0,3,(.6,0,-.1),(.6,0,-.1))]
    with patch.object(h,'get_editing_context_object',return_value=obj), \
            patch.object(h,'ensure_sketch_context',return_value=1), \
            patch.object(h,'displayed_clip_planes',return_value=[]), \
            patch.object(strokes,'control_visibility_test',return_value=lambda p:p.z>=0), \
            patch.object(strokes,'_is_viewport_xray_active',return_value=False), \
            patch.object(h,'save_edit_history'):
        stroke = strokes.Stroke(ctx,'CIRCLE',(15,50),event)
        stroke._update(ctx,Vector((90,50)))
        assert kernel.restore_selection_snapshot.call_args.args == (1,[1],[2],[])
        assert stroke.handle(ctx,NS(type='ESC')) == {'CANCELLED'}
        assert kernel.restore_selection_snapshot.call_args.args == (1,[99],[],[])
        event.shift = True
        stroke = strokes.Stroke(ctx,'LASSO',(35,35),event)
        for x,y in [(65,35),(65,65),(35,65)]:
            stroke._update(ctx,Vector((x,y)))
        status = stroke.handle(ctx,NS(type='LEFTMOUSE',value='RELEASE',mouse_region_x=35,mouse_region_y=35))
        assert status == {'FINISHED'} and kernel.restore_selection_snapshot.call_args.args == (1,[1,99],[],[])
        event.ctrl = True
        kernel.get_selection_snapshot.return_value = ([1,99],[])
        strokes.Stroke(ctx,'CIRCLE',(50,50),event)
        assert kernel.restore_selection_snapshot.call_args.args == (1,[99],[],[])
    print('PASS L4 spray, skipped samples, occlusion callback, Esc, lasso, add and subtract')


addon.register()
try:
    check_tools()
    check_drawing()
    check_strokes()
    check_mirror()
finally:
    addon.unregister()
