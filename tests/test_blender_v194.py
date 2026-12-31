"""Phase I regression tests for numeric entry and multi-level Undo."""
import math
from pathlib import Path
import sys
from types import SimpleNamespace

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import hierarchy as h
from blender_addon.operators.curves import SKETCH_OT_draw_arc_center
from blender_addon.transform_history import capture_transform

ctx = bpy.context
kernel = h.KERNEL


def radius_input():
    # Drive the operator's key handling without requiring a visible View3D.
    for sequence, expected in (
        ("FIVE ZERO C M", .5), ("FIVE ZERO ZERO M M", .5),
        ("ONE COMMA FIVE", 1.5), ("ONE SLASH TWO QUOTE", .0127),
    ):
        op = SimpleNamespace(step=1, typed_buffer="", center_pt=Vector((1,2,3)),
                             start_pt=Vector((1,4,3)), last_mouse=(0,0),
                             _refresh=lambda *args: None, _commit=lambda context: False)
        for code in (sequence + " RET MINUS NINE ZERO RET").split():
            event = SimpleNamespace(type=code, value='PRESS', ctrl=False, alt=False,
                                    shift=code == 'QUOTE', oskey=False)
            SKETCH_OT_draw_arc_center.modal(op, ctx, event)
        assert op.step == 2
        assert abs((op.start_pt - op.center_pt).length - expected) < 1e-6, (sequence, op.start_pt)
        assert abs(op.sweep_rad + math.pi / 2) < 1e-6
    event = SimpleNamespace(type="RET", value="PRESS", ctrl=False, alt=False, shift=False, oskey=False)
    warnings = []
    op.report = lambda level, msg: warnings.append(msg)
    for step, buf in ((1, "-3cm"), (1, "0"), (1, "2c"), (2, "361"), (2, "0")):
        op.step = step
        op.typed_buffer = buf
        saved = (op.start_pt.copy(), op.sweep_rad)
        assert SKETCH_OT_draw_arc_center.modal(op, ctx, event) == {'RUNNING_MODAL'}
        assert (op.start_pt, op.sweep_rad) == saved
    assert len(warnings) == 5
    print("VCB center arc units + signed sweep OK")


def nested_history():
    root = h.create_sketch_group_object(ctx, "Root194", kernel.create_context())
    root.rotation_euler.z = .48
    root.location = (6,-3,1)
    middle = h.create_sketch_group_object(ctx, "Middle194", kernel.create_context(), parent_obj=root)
    middle.rotation_euler.x = -.3
    mid = h.ensure_sketch_context(middle)
    kernel.add_polyline(mid, [[0,0,0],[1,0,0],[1,1,0],[0,1,0]], True)
    h.sync_rust_to_blender_mesh(middle, mid)
    h.enter_sketch_context(ctx, middle)
    cid = kernel.create_context()
    kernel.add_polyline(cid, [[0,0,0],[2,0,0],[2,2,0],[0,2,0]], True)
    kernel.push_pull(cid, 1, 2.)
    child = h.create_sketch_group_object(ctx, "Child194", cid, parent_obj=middle)
    ctx.view_layer.update()
    child.select_set(True)
    ctx.view_layer.objects.active = child
    kernel.restore_selection_snapshot(mid, [1], [], [])
    h.save_edit_history(ctx)
    base = h.get_effective_world_matrix(child)
    blob = bytes(kernel.serialize_context(cid))
    token = capture_transform(child, False, center=[1,1,1], half=[1,1,1], grip=[1,1,1])
    bpy.ops.ed.undo_push(message="Nested base")
    for factor, centered in ((2., False), (3., True)):
        assert bpy.ops.sketch_mode.scale_cage(operation_source=token, factor=factor,
                                              center_pivot=centered) == {'FINISHED'}
        bpy.ops.ed.undo_push(message="Nested result")
        for state in ("result", "undo", "redo", "undo"):
            if state != "result":
                assert getattr(bpy.ops.ed, state)() == {'FINISHED'}
            ctx.view_layer.update()
            obj = bpy.data.objects["Child194"]
            assert h.get_editing_context_object(ctx) == obj.parent
            assert obj.parent.parent.name == "Root194"
            if state == "undo":
                assert kernel.get_selection_snapshot(h.ensure_sketch_context(obj.parent))[0] == [1]
                assert obj.select_get()
            assert bytes(kernel.serialize_context(h.ensure_sketch_context(obj))) == blob
            pivot = Vector((1,1,1)) if centered else Vector()
            for v in obj.data.vertices:
                value = 1 if state == "undo" else factor
                expected = base @ (pivot + (v.co-pivot)*value)
                assert (obj.matrix_world @ v.co - expected).length < 1e-5
    print("Nested corner scale, pivot, mixed selection and Undo/Redo OK")


addon.register()
try:
    radius_input()
    nested_history()
finally:
    addon.unregister()
print("V1.9.4 PHASE I PASS")
