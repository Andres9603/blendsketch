"""Regresiones del cursor y de la previsualización de pintura en Blender 5.2."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon
from blender_addon import hierarchy as h, shortcuts, viewport_overlay as overlay
from blender_addon.operators import paint as modal


class ViewportTests(unittest.TestCase):
    def setUp(self):
        overlay.OVERLAY_STATE.clear()

    def test_dispatcher_finishes_when_child_owns_the_modal_handler(self):
        dispatch = shortcuts.SKETCH_OT_shortcut_action._dispatch_op
        with patch.object(shortcuts, "bpy") as api:
            for name in ("divide_edge", "move_array", "rotate_array", "scale_selection"):
                child = getattr(api.ops.sketch_mode, name)
                for result, expected in (({"RUNNING_MODAL"}, {"FINISHED"}),
                                         ({"CANCELLED"}, {"CANCELLED"}),
                                         ({"FINISHED"}, {"FINISHED"})):
                    child.return_value = result
                    self.assertEqual(dispatch(None, "sketch_mode." + name, True), expected)
                    child.assert_called_with("INVOKE_DEFAULT")

    def test_hover_does_not_write_materials(self):
        ctx = bpy.context
        obj, cid = h.get_or_create_sketch_object(ctx)
        h.KERNEL.add_polyline(cid, [[0, 0, 0], [4, 0, 0], [4, 3, 0], [0, 3, 0]], True)
        h.sync_rust_to_blender_mesh(obj, cid)
        hit = SimpleNamespace(face_id=1, normal_sign=1.0)

        def hover_color():
            with patch.object(modal, "pick_viewport_face", return_value=(hit, obj, cid)):
                return modal.build_paint_hover_batches(ctx, 100, 100)[0][1][:3]

        self.assertIsNone(ctx.scene.sketch_snaps.active_paint_material)
        before = set(bpy.data.materials.keys())
        color = hover_color()
        self.assertEqual(set(bpy.data.materials.keys()), before)
        self.assertEqual(color, (0.68, 0.27, 0.18))
        h.KERNEL.select_at_click(cid, "FACE", 1, 1, False)
        self.assertEqual(bpy.ops.sketch_mode.paint_bucket(), {"FINISHED"})
        mat = obj.data.materials[1]
        self.assertEqual(mat.name, "Sketch_Ladrillo")
        mat.diffuse_color = (.1, .2, .3, 1.)
        edited = tuple(mat.diffuse_color[:3])
        self.assertEqual(hover_color(), edited)
        self.assertEqual(tuple(mat.diffuse_color[:3]), edited)
        self.assertEqual(h.get_active_paint_material(ctx), mat)
        self.assertEqual(tuple(mat.diffuse_color[:3]), edited)
        self.assertEqual(bpy.ops.sketch_mode.select_paint_preset(preset="MADERA"), {"FINISHED"})
        self.assertEqual(hover_color(), tuple(ctx.scene.sketch_snaps.active_paint_material.diffuse_color[:3]))
        h.exit_all_sketch_contexts(ctx)

    def draw(self, name, xy):
        ctx = SimpleNamespace(scene=bpy.context.scene, region=SimpleNamespace(width=800, height=600))
        with patch.object(overlay, "gpu"), patch.object(overlay, "_draw_tool_cursor_icon_geometry") as draw:
            overlay.draw_sketch_workspace_tool_cursor(ctx, SimpleNamespace(idname=name), xy)
            draw.assert_called_once()
            return draw.call_args.args

    def test_icons_stay_inside_region(self):
        for xy in ((1, 1), (1, 599), (799, 1), (799, 599), (400, 300)):
            x, y, _, _ = self.draw("sketch_mode.paint_tool", xy)
            self.assertTrue(17 <= x <= 783 and 17 <= y <= 583, (xy, x, y))

    def test_stale_hover_does_not_override_new_tool(self):
        state = overlay.OVERLAY_STATE
        state.cursor_tool_key, state.cursor_badge = "PAINT", "+"
        for tool, expected in overlay.TOOL_ID_TO_CURSOR_KEY.items():
            with self.subTest(tool=tool):
                self.assertEqual(self.draw(tool, (400, 300))[2], expected)
        self.assertEqual(self.draw("sketch_mode.dimension_tool", (400, 300))[3], "")
        state.modal_active = True
        state.cursor_tool_key = "MOVE"
        self.assertEqual(self.draw("sketch_mode.select_tool", (400, 300))[2:], ("MOVE", "+"))


if __name__ == "__main__":
    blender_addon.register()
    try:
        result = unittest.TextTestRunner(verbosity=2).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(ViewportTests))
        assert result.wasSuccessful()
    finally:
        blender_addon.unregister()
