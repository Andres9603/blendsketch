"""Move, Alt+D, direct data links, replay validation and persistence."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import hierarchy as h
from blender_addon.transform_history import capture_transform

ctx = bpy.context
k = h.KERNEL


def shape(name, parent=None):
    cid = k.create_context()
    k.add_polyline(cid, [(0,0,0),(1,0,0),(1,1,0),(0,1,0)], True)
    return h.create_sketch_group_object(ctx, name, cid, parent_obj=parent)


def select(*obs):
    for o in list(ctx.selected_objects):
        o.select_set(False)
    for o in obs:
        o.select_set(True)
        ctx.view_layer.objects.active = o


def check():
    parent = shape("Root")
    parent.rotation_euler.z = .53
    parent.scale = (2, 1, 1.3)
    h.enter_sketch_context(ctx, parent)
    a = shape("A", parent)
    b = shape("B", parent)
    b.location = (-2, 3, 4)
    sub = shape("Sub", a)
    sub.location = (0, 2, 1)
    sub_b = shape("Keep", b)
    native = bpy.data.objects["Cube"]
    native.parent = a
    ctx.view_layer.update()
    token = capture_transform(a, False, base=[0,0,0], pick=None, others=[capture_transform(b, False)])
    def replay():
        return bpy.ops.sketch_mode.move_array(operation_source=token, displacement=(6,0,0),
                copy_mode=True, linked=True, array_count=3, array_mode="DIV")
    b["sketch_locked"] = True
    assert replay() == {'CANCELLED'} and len(parent.children) == 2
    b["sketch_locked"] = False
    assert replay() == {'FINISHED'}
    assert len(parent.children) == 8
    copies = sorted([o for o in parent.children if o.data == a.data and o != a],
                    key=lambda o:o.matrix_world.translation.x)
    assert len(copies) == 3
    for i, inst in enumerate(copies, 1):
        assert h.ensure_sketch_context(a) == h.ensure_sketch_context(inst)
        assert {o.data for o in inst.children} == {native.data, sub.data}
        child, = [o for o in inst.children if o.data == sub.data]
        assert (child.matrix_world.translation-sub.matrix_world.translation-Vector((2*i,0,0))).length < 1e-5
    copies[0].name = "Linked"
    other = h.copy_group_tree(ctx, a, a.matrix_world)
    other.name = "Independent"
    old = b.data
    matrix = b.matrix_world.copy()
    for bad in (native, sub):
        select(b, a)
        # The depsgraph normally promotes grandchildren to A before invoke.
        with ctx.temp_override(selected_objects=[b, bad, a]):
            assert bpy.ops.sketch_mode.link_data() == {'CANCELLED'} and b.data == old
    select(b,a)
    b["sketch_locked"] = True
    assert bpy.ops.sketch_mode.link_data() == {'CANCELLED'} and b.data == old
    b["sketch_locked"] = False
    assert bpy.ops.sketch_mode.link_data() == {'FINISHED'}
    assert b.data == a.data != other.data and sub_b.parent == b and b.matrix_world == matrix
    assert sub_b.data != sub.data and old.users == 3
    cid = h.ensure_sketch_context(copies[0])
    k.add_polyline(cid, [(7,0,0),(8,0,0)], False)
    h.sync_rust_to_blender_mesh(copies[0], cid)
    assert len(b.data.vertices) == 6 and len(other.data.vertices) == 4
    assert a["sketch_blob"] == b["sketch_blob"] == copies[0]["sketch_blob"]
    h.exit_all_sketch_contexts(ctx)
    assert not bpy.ops.sketch_mode.link_data.poll()
    with TemporaryDirectory() as tmp:
        path = str(Path(tmp)/"linked.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path,relative_remap=False)
        bpy.ops.wm.open_mainfile(filepath=path)
        a,b,c,d = [bpy.data.objects[n] for n in ("A","B","Linked","Independent")]
        assert h.ensure_sketch_context(a)==h.ensure_sketch_context(b)==h.ensure_sketch_context(c)!=h.ensure_sketch_context(d)
        assert a.data == b.data == c.data != d.data
        assert bpy.data.objects["Keep"].parent == b
    print("PASS nested linked arrays, native children, data linking, edit and reopen")


addon.register()
try:
    check()
finally:
    addon.unregister()
