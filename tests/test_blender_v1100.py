"""K0/K1. Blender background. Use a factory scene and no user documents."""
from pathlib import Path
import sys
import bpy
from bl_ui.space_toolsystem_common import ToolDef, ToolSelectPanelHelper

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import shortcuts as keys, hierarchy as h, viewport_overlay as overlay
from blender_addon.transform_history import capture_transform

ctx = bpy.context
k = h.KERNEL
ops = bpy.ops.sketch_mode


def run():
    assert keys.get_shortcut_binding("add_menu") == ("A", False, True, False, True)
    assert keys.get_shortcut_binding("arc") == ("A", False, False, False, True)
    assert len(keys._DRAW_ENTRIES) == 13
    assert all("text" not in label.casefold() for _, label, _ in keys._DRAW_ENTRIES.values())
    assert 'INTERNAL' in addon.annotations.SKETCH_OT_text_3d.bl_options
    assert bpy.ops.object.text_add.get_rna_type().identifier == 'OBJECT_OT_text_add'
    tools = ToolSelectPanelHelper._tool_class_from_space_type('VIEW_3D')._tools['OBJECT']
    groups = [tuple(t.idname for t in entry if isinstance(t, ToolDef))
              for entry in tools if isinstance(entry, tuple)]
    for parts in (("line", "freehand"), ("rectangle", "rotated_rectangle"),
                  ("circle", "circle_2pt"), ("arc", "arc_center", "arc_3pt")):
        assert tuple("sketch_mode." + key + "_tool" for key in parts) in groups, groups
    assert not ops.choose_drawing.poll()
    obj, cid = h.get_or_create_sketch_object(ctx)
    k.add_polyline(cid, [[0,0,0],[2,0,0],[2,2,0],[0,2,0]], True)
    k.push_pull(cid, 1, 2., False)
    h.sync_rust_to_blender_mesh(obj, cid)
    k.select_all(cid, True)
    original = bytes(k.serialize_context(cid))
    selection = k.get_selection_snapshot(cid)
    overlay.OVERLAY_STATE.modal_active = True
    assert not ops.choose_drawing.poll()
    overlay.OVERLAY_STATE.clear()
    for key in keys._DRAW_ENTRIES:
        assert ops.choose_drawing(shape=key) == {'FINISHED'}, key
        assert h.get_current_view3d_tool_id(ctx) == "sketch_mode." + key + "_tool"
        assert k.get_selection_snapshot(cid) == selection and bytes(k.serialize_context(cid)) == original
    assert keys._RECENT_DRAWINGS == ['section','dimension','protractor']
    assert ops.choose_drawing(shape="dimension") == {'FINISHED'}
    assert keys._RECENT_DRAWINGS == ['dimension','section','protractor']
    assert ops.edit_display(mode='VERTICES') == {'FINISHED'}
    assert ops.select_action(action='ALL') == {'FINISHED'}
    assert len(k.get_selected_vertices(cid)) == 8
    token = capture_transform(obj, True)
    assert ops.scale_selection(operation_source=token, factor=0, pivot=(1,1,1)) == {'FINISHED'}
    assert k.context_stats(cid) == (4,4,1) and len(k.get_selected_vertices(cid)) == 4
    assert len(obj.data.vertices) == 4 and all(v.co.z == 1 for v in obj.data.vertices)
    assert not obj.data.validate()
    assert ops.edit_display(mode='HIDDEN') == {'FINISHED'}
    assert not k.get_selected_vertices(cid)
    h.exit_sketch_context(ctx)
    assert not ops.choose_drawing.poll()
    print('PASS K0/K1 toolbar, search targets, scope, selection, recent entries and zero scale')


addon.register()
try:
    area = next(a for a in ctx.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with ctx.temp_override(area=area, region=region):
        run()
finally:
    addon.unregister()
