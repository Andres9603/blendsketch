"""L1: keymap isolation, custom shortcuts and reversible toolbar filtering."""
from pathlib import Path
import sys
import bpy
from bl_ui.space_toolsystem_toolbar import VIEW3D_PT_tools_active as panel

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import shortcuts as keys

ctx = bpy.context
configs = ctx.window_manager.keyconfigs
original = vars(panel)["tools_from_context"]


def native_maps():
    return {(kc.name, km.name): (km.as_pointer(), tuple(k.idname for k in km.keymap_items))
            for kc in (configs.default, configs.addon) for km in kc.keymaps
            if km.name in {"3D View Tool: Object, " + s for s in ("Select", "Rotate", "Scale")}}


before = native_maps()
for cycle in range(2):
    addon.register()
    try:
        labels = [t.bl_label for t, _ in addon.TOOLS]
        assert len(labels) == len(set(labels)) == 28
        assert set(labels) == set(keys.SKETCH_WORKSPACE_TOOL_LABELS)
        assert not any(label.startswith("Sketch ") for label in labels)
        assert native_maps() == before
        for t, _ in addon.TOOLS:
            name = keys.tool_keymap_name(t.bl_label)
            assert t._bl_tool.keymap[0] == name
            items = configs.addon.keymaps[name].keymap_items
            assert any(i.type == "LEFTMOUSE" for i in items), name
            assert sum(i.idname == "sketch_mode.shortcut_action" and
                       i.properties.slot_id == "rotate" for i in items) == 1
        km = configs.addon.keymaps["Object Mode"]
        hits = [i.type for i in km.keymap_items if i.idname == "sketch_mode.enter_selected_group"]
        assert sorted(hits) == ["NUMPAD_ENTER", "RET"]
        keys.set_shortcut_binding("line", "F")
        assert not keys.get_shortcut_binding("offset")[-1]
        assert keys.get_shortcut_binding("line") == ("F", False, False, False, True)
        keys.set_shortcut_binding("line", "L")
        assert keys.get_shortcut_binding("offset")[-1]
    finally:
        addon.unregister()
    assert vars(panel)["tools_from_context"] is original
    assert native_maps() == before
    assert not bpy.app.timers.is_registered(addon._deferred_keymap_sync)
    assert not any(i.idname.startswith("sketch_mode.") for i in km.keymap_items)
    for label in labels:
        assert configs.addon.keymaps.get(keys.tool_keymap_name(label)) is None
print("L1 v1.10.14 PASS")
