"""J1/J2 - actual nested meshes, independent edits and .blend round trips."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import hierarchy as h
from blender_addon.operators.transform import _array_char, parse_array_expression
from blender_addon.transform_history import capture_transform

ctx = bpy.context
k = h.KERNEL


def shape(name, parent=None):
    cid = k.create_context()
    k.add_polyline(cid, [(0,0,0),(1,0,0),(1,1,0),(0,1,0)], True)
    return h.create_sketch_group_object(ctx, name, cid, parent_obj=parent)


def check_copies():
    parent = shape("Outer")
    parent.rotation_euler.z = .53
    parent.location = (2, 3, 4)
    h.enter_sketch_context(ctx, parent)
    source = shape("Source", parent)
    source["sketch_tag"] = "Wall"
    source.data["sketch_leaders"] = "[]"
    source.data.materials.append(bpy.data.materials.new("Paint"))
    h.mark_as_sketch_component(source, "Original")
    h.enter_sketch_context(ctx, source)
    h.exit_sketch_context(ctx)
    inner = shape("Inner", source)
    inner.location = (2, 1, 4)
    other = h.make_component_instance(ctx, inner)
    other.location.y += 2
    native = bpy.data.objects["Cube"]
    native.parent = source
    native.modifiers.new("Keep", 'BEVEL')
    native.location.z = 4
    ctx.view_layer.update()
    linked = h.make_component_instance(ctx, source)
    linked.name = "Linked"
    before = bytes(k.serialize_context(h.ensure_sketch_context(source)))
    token = capture_transform(source, False, base=[0,0,0], pick=None)
    assert bpy.ops.sketch_mode.move_array(operation_source=token, displacement=(2,0,0),
                                         copy_mode=True, array_count=5) == {'FINISHED'}
    copies = sorted([o for o in parent.children if o not in (source, linked)],
                    key=lambda o:o.matrix_world.translation.x)
    assert len(copies) == 5
    assert len({o.data for o in [source,*copies]}) == 6
    assert len({h.ensure_sketch_context(o) for o in [source,*copies]}) == 6
    assert source.data == linked.data and h.ensure_sketch_context(source)==h.ensure_sketch_context(linked)
    for i, obj in enumerate(copies,1):
        assert obj.get("sketch_obj_uid",0) != source["sketch_obj_uid"]
        assert obj["sketch_tag"] == "Wall" and obj.data["sketch_leaders"] == "[]"
        assert obj.data.materials[-1].name == "Paint" and not h.is_sketch_component(obj)
        assert (obj.matrix_world.translation-source.matrix_world.translation-Vector((2*i,0,0))).length<1e-5
        assert bytes(k.serialize_context(h.ensure_sketch_context(obj))) == before
        a,b = [c for c in obj.children if h.is_sketch_group(c)]
        assert a.data == b.data and a.data != inner.data
        assert h.ensure_sketch_context(a) == h.ensure_sketch_context(b) != h.ensure_sketch_context(inner)
        assert {round(c.location.y) for c in (a,b)} == {1,3}
        n, = [c for c in obj.children if not h.is_sketch_group(c)]
        assert n.data != native.data and n.modifiers["Keep"].type == 'BEVEL'
    first = copies[0]
    first.name = "FirstCopy"
    cid = h.ensure_sketch_context(first)
    k.add_polyline(cid, [(7,0,0),(8,0,0)], False)
    h.sync_rust_to_blender_mesh(first,cid)
    assert len(first.data.vertices)==6
    assert all(len(obj.data.vertices)==4 for obj in [source,linked,*copies[1:]])
    h.exit_all_sketch_contexts(ctx)
    with TemporaryDirectory() as tmp:
        path = str(Path(tmp)/"copies.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path,relative_remap=False)
        bpy.ops.wm.open_mainfile(filepath=path)
        a,b,c = [bpy.data.objects[n] for n in ("Source","Linked","FirstCopy")]
        assert h.ensure_sketch_context(a)==h.ensure_sketch_context(b)!=h.ensure_sketch_context(c)
        assert len(c.data.vertices)==6 and len(a.data.vertices)==4
        h.enter_sketch_context(ctx,a.parent)
        for o in list(ctx.selected_objects):
            o.select_set(False)
        a.select_set(True)
        c.select_set(True)
        assert bpy.ops.sketch_mode.delete_selected()=={'FINISHED'}
        assert "Source" not in bpy.data.objects and "FirstCopy" not in bpy.data.objects
        assert len(b.children)==3 and bytes(k.serialize_context(h.ensure_sketch_context(b))) == before
    print("PASS nested independent series, linked survivors, native children and save/reopen")


addon.register()
try:
    for expr in ("*5","5*","x5","5x"):
        assert parse_array_expression(expr)==("MUL",5)
    for expr in ("*0","/-1","/0","*","*1.5"):
        assert parse_array_expression(expr) is None
    for key, char in (("PLUS","*"),("SEVEN","/"),("EIGHT","*")):
        assert _array_char(SimpleNamespace(type=key, unicode=char, shift=True)) == char
    check_copies()
finally:
    addon.unregister()
