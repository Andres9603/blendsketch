"""Regresiones de Nuevo Grupo, cursor, menú radial y Flip en Blender."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys

import bpy
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_addon as addon
from blender_addon import hierarchy as h, shortcuts, viewport_overlay as overlay
from blender_addon.operators import flip
from blender_addon.operators.groups import _snapshot_group_tree_for_clipboard, _instantiate_clipboard_group_tree
ctx = bpy.context
k = h.KERNEL


def select(*objects):
    h.exit_all_sketch_contexts(ctx)
    for obj in list(ctx.selected_objects):
        obj.select_set(False)
    for obj in objects:
        obj.select_set(True)
    ctx.view_layer.objects.active = objects[-1] if objects else None


def sketch(name, position, parent=None):
    cid = k.create_context()
    k.add_polyline(cid, [[0,0,0], [2,0,0], [2,2,0], [0,2,0]], True)
    return h.create_sketch_group_object(ctx, name, cid, world_location=Vector(position), parent_obj=parent)


def matrix_equal(a, b):
    assert max(abs(a[i][j] - b[i][j]) for i in range(4) for j in range(4)) < 1e-5, (a,b)


def grouping():
    a = sketch("A", (3,1,2))
    b = sketch("B", (-2,1,0))
    native = bpy.data.objects["Cube"]
    native.name = "Native"
    native.location = (7,2,3)
    native.rotation_euler.z = .7
    native.scale = (1.5,.75,2.)
    modifier = native.modifiers.new("Preserve", "BEVEL")
    material = bpy.data.materials.new("NativeMaterial")
    native.data.materials.append(material)
    ctx.view_layer.update()
    mats = {o.name: h.get_effective_world_matrix(o) for o in (a,b,native)}
    mesh = native.data
    select(a,b,native)
    bpy.ops.ed.undo_push(message="Antes de agrupar")
    assert bpy.ops.sketch_mode.new_empty_group() == {'FINISHED'}
    parent = ctx.active_object
    assert h.is_sketch_group(parent) and set(parent.children) == {a,b,native}
    assert native.data == mesh and native.modifiers.get("Preserve") is not None and material in list(mesh.materials)
    assert not h.is_sketch_object(native)
    for obj in parent.children:
        matrix_equal(h.get_effective_world_matrix(obj), mats[obj.name])
    assert h.compute_hierarchy_local_bounds(parent) is not None
    name = parent.name
    bpy.ops.ed.undo_push(message="Agrupado")
    assert bpy.ops.ed.undo() == {'FINISHED'}
    assert all(bpy.data.objects[n].parent is None for n in mats)
    assert bpy.ops.ed.redo() == {'FINISHED'}
    parent = bpy.data.objects[name]
    native = bpy.data.objects["Native"]
    mesh = native.data
    assert native.parent == parent and len(parent.children) == 3
    matrix_equal(h.get_effective_world_matrix(native), mats["Native"])
    # A native child in a closed group resolves to its containing SketchGroup.
    select(native)
    h.normalize_sketch_hierarchy_selection(ctx)
    assert ctx.active_object == parent
    inst = h.make_component_instance(ctx,parent)
    assert any(not h.is_sketch_object(o) and o.data == native.data for o in inst.children)
    clone = _instantiate_clipboard_group_tree(ctx, _snapshot_group_tree_for_clipboard(parent), None)
    nat = next(o for o in clone.children if not h.is_sketch_object(o))
    assert nat.data != native.data and nat.modifiers[0].name == "Preserve"
    matrix_equal(h.get_effective_world_matrix(nat), mats["Native"])
    # A single native object creates a container, and root protection remains.
    select(native)
    other = bpy.data.objects.new("Standalone", mesh)
    ctx.collection.objects.link(other)
    select(other)
    assert bpy.ops.sketch_mode.new_empty_group() == {'FINISHED'}
    wrapper = ctx.active_object
    assert other.parent == wrapper and not h.can_explode_sketch_group(wrapper)
    # Existing group with face selection -> subgraph plus native object.
    h.enter_sketch_context(ctx, a := bpy.data.objects["A"])
    cid = h.ensure_sketch_context(a)
    k.select_all(cid, True)
    sub = bpy.data.objects.new("SubNative", mesh)
    ctx.collection.objects.link(sub)
    h.reparent_sketch_object_keep_world(sub,a)
    sub.select_set(True)
    assert bpy.ops.sketch_mode.new_empty_group() == {'FINISHED'}
    inner = ctx.active_object
    assert inner.parent == a and sub.parent == inner
    assert k.context_stats(h.ensure_sketch_context(inner))[2] == 1
    assert bpy.ops.sketch_mode.explode_group() == {'FINISHED'}
    assert sub.parent == a
    print("Nuevo Grupo mixto, instancias, copia, subgrupo, Explode, Undo/Redo OK")


def cursor_and_menu():
    assert shortcuts.SHORTCUT_SPEC_MAP["push_pull_normals"][3:5] == ("MENU", "VIEW3D_MT_sketch_push_pull_pie")
    options = []
    class Pie:
        def operator(self, idname, **kwargs):
            assert idname == "wm.tool_set_by_id"
            item = SimpleNamespace(name="")
            options.append(item)
            return item
    shortcuts.VIEW3D_MT_sketch_push_pull_pie.draw(SimpleNamespace(layout=SimpleNamespace(menu_pie=Pie)), ctx)
    assert {o.name for o in options} == {
        "sketch_mode.push_pull_tool","sketch_mode.push_pull_normals_tool",
        "sketch_mode.push_pull_individual_tool","sketch_mode.push_pull_vector_tool"}
    with patch.object(overlay, "get_active_sketch_tool_id", return_value="sketch_mode.flip_tool"):
        overlay.sync_overlay_tool(ctx)
    overlay.OVERLAY_STATE.modal_active = True
    overlay.OVERLAY_STATE.cursor_tool_key = "FLIP"
    overlay.OVERLAY_STATE.cursor_badge = "+"
    overlay.OVERLAY_STATE.extra_3d_batches = [object()]
    with patch.object(overlay, "get_active_sketch_tool_id", return_value="sketch_mode.line_tool"):
        overlay.sync_overlay_tool(ctx)
    assert not overlay.OVERLAY_STATE.modal_active and not overlay.OVERLAY_STATE.cursor_badge
    assert not overlay.OVERLAY_STATE.cursor_tool_key and not overlay.OVERLAY_STATE.extra_3d_batches
    print("Menú de cuatro modos y limpieza de cursor OK")


def mirror_drag():
    # Drive actual modal release branch with a test double for the ray/commit.
    commits = []
    op = SimpleNamespace(lmb_down=True, dragging_plane=True, active_drag_axis=1,
                         from_flip_tool=False, last_mouse=(0,0),
                         _refresh_flip_overlay=lambda *args: None,
                         _commit_axis_idx=lambda c, ax: commits.append(ax) or True,
                         _cleanup=lambda c: None)
    event = SimpleNamespace(type="LEFTMOUSE", value="RELEASE", mouse_region_x=50,
                            mouse_region_y=60, alt=False)
    assert flip.SKETCH_OT_flip_planes.modal(op, SimpleNamespace(area=None),event) == {'FINISHED'}
    assert commits == [1] and not op.lmb_down
    print("Arrastrar y soltar confirma Mirror en un solo gesto")


addon.register()
try:
    grouping()
    cursor_and_menu()
    mirror_drag()
finally:
    addon.unregister()
print("V1.8.2 PASSED")
