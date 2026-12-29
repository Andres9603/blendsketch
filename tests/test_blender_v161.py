"""Fase 0. Blender --background --factory-startup --python-exit-code 1 --python tests/test_blender_v161.py"""
import base64
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
import sys
from time import perf_counter

import bpy
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_addon
from blender_addon import hierarchy as h, shortcuts as keys

ctx = bpy.context
k = h.KERNEL
ops = bpy.ops.sketch_mode


def box(name):
    cid = k.create_context()
    k.add_polyline(cid, [[0, 0, 0], [2, 0, 0], [2, 2, 0], [0, 2, 0]], True)
    k.push_pull(cid, 1, 2., False)
    return h.create_sketch_group_object(ctx, name, cid)


def shortcuts_and_paint():
    expected = {
        ("F", True, False): "flip_planes", ("F", False, False): "follow_me",
        ("K", False, False): "paint_tool", ("S", False, True): "section_tool",
        ("D", False, True): "dimension_tool", ("G", False, True): "make_component",
        ("P", False, True): "push_pull_normals", ("D", True, False): "divide_edge",
    }
    assert len({row[5:9] for row in keys.SHORTCUT_SPECS}) == len(keys.SHORTCUT_SPECS)
    for name in ("Object Mode", "3D View", "Frames"):
        km = ctx.window_manager.keyconfigs.addon.keymaps[name]
        for (key, shift, alt), slot in expected.items():
            hits = [i.properties.slot_id for i in km.keymap_items
                    if i.idname == "sketch_mode.shortcut_action" and i.type == key
                    and i.value == "PRESS" and not i.ctrl and i.shift == shift and i.alt == alt]
            assert hits == [slot], (name, key, shift, alt, hits)
    g = box("PaintSource")
    cid = h.ensure_sketch_context(g)
    area = next(a for a in ctx.screen.areas if a.type == "VIEW_3D")
    with ctx.temp_override(area=area):
        assert not bpy.ops.sketch_mode.shortcut_action.poll()
        h.enter_sketch_context(ctx, g)
        assert bpy.ops.sketch_mode.shortcut_action.poll()
        for (key, shift, alt), slot in expected.items():
            event = SimpleNamespace(type=key, value="PRESS", shift=shift, ctrl=False, alt=alt)
            spec = keys.SHORTCUT_SPEC_MAP[slot]
            target = spec[4] if spec[3] == "TOOL" else None
            assert keys.match_modal_tool_shortcut(ctx, event) == target
        assert bpy.ops.sketch_mode.shortcut_action(slot_id="flip_planes") == {"FINISHED"}
        assert h.get_current_view3d_tool_id(ctx) == "sketch_mode.flip_tool"
        assert bpy.ops.sketch_mode.shortcut_action(slot_id="follow_me") == {"FINISHED"}
        assert h.get_current_view3d_tool_id(ctx) == "sketch_mode.follow_me_tool"
        h.exit_all_sketch_contexts(ctx)
        assert not bpy.ops.sketch_mode.shortcut_action.poll()

    bpy.ops.object.select_all(action="DESELECT")
    g.select_set(True)
    ctx.view_layer.objects.active = g
    assert bpy.ops.object.duplicate(linked=True) == {"FINISHED"}
    instance = ctx.active_object
    instance.name = "PaintInstance"
    assert instance != g and instance.data == g.data and h.ensure_sketch_context(instance) == cid
    identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    roof = k.pick_face(cid, [1, 1, 5], [0, 0, -1], identity).face_id
    h.enter_sketch_context(ctx, instance)
    k.select_at_click(cid, "FACE", roof, 1, False)
    assert ops.select_paint_preset(preset="LADRILLO") == {"FINISHED"}
    bpy.ops.ed.undo_push(message="Before roof")
    assert ops.paint_bucket() == {"FINISHED"}
    h.exit_all_sketch_contexts(ctx)
    ctx.view_layer.objects.active = g
    assert ops.select_paint_preset(preset="CONCRETO") == {"FINISHED"}
    bpy.ops.ed.undo_push(message="Roof only")
    assert ops.paint_bucket() == {"FINISHED"}
    bpy.ops.ed.undo_push(message="Roof and walls")

    def check(painted, concrete):
        a, b = (bpy.data.objects[n] for n in ("PaintSource", "PaintInstance"))
        assert a.data == b.data
        for obj in (a, b):
            c = h.ensure_sketch_context(obj)
            slot = k.get_face_material(c, roof)
            assert (slot > 0) == painted
            assert {p.material_index for p in obj.data.polygons if p.normal.z > .99} == {slot}
            assert {p.material_index for p in obj.data.polygons if p.normal.z < .99} == {0}
            if painted:
                assert "Ladrillo" in obj.data.materials[slot].name
                assert ("Concreto" in obj.data.materials[0].name) == concrete
            if concrete:
                assert obj.get("sketch_group_material") == obj.data.materials[0].name, obj.name

    check(True, True)
    for action, painted, concrete in ((bpy.ops.ed.undo, True, False), (bpy.ops.ed.undo, False, False),
                                      (bpy.ops.ed.redo, True, False), (bpy.ops.ed.redo, True, True)):
        assert action() == {"FINISHED"}
        check(painted, concrete)
    # Un plano local sobre la instancia que se recorre en segundo lugar también debe
    # restaurar los metadatos de todas las instancias al retirarlo.
    peers = sorted((bpy.data.objects["PaintSource"], bpy.data.objects["PaintInstance"]), key=lambda x: x.name)
    h.enter_sketch_context(ctx, peers[1])
    assert ops.place_section_plane(location=(0, 0, 1)) == {"FINISHED"}
    assert all(o["blendsketch_section_clipped"] for o in peers)
    assert max(v.co.z for v in peers[0].data.vertices) == 1.
    plane = next(o for o in bpy.data.objects if h.is_sketch_section_plane(o))
    bpy.data.objects.remove(plane, do_unlink=True)
    h._on_depsgraph_update_post(ctx.scene)
    assert not any(o["blendsketch_section_clipped"] for o in peers)
    assert max(v.co.z for v in peers[0].data.vertices) == 2.
    h.exit_all_sketch_contexts(ctx)
    print("Keymaps, linked paint and two undo/redo steps OK")


def benchmark():
    groups = [box(f"Box{i:02}") for i in range(50)]
    root = groups[0]
    h.enter_sketch_context(ctx, root)
    assert ops.place_section_plane(location=(0, 0, 1)) == {'FINISHED'}
    plane = next(o for o in bpy.data.objects if h.is_sketch_section_plane(o))
    assert plane.parent == root
    original = h.sync_rust_to_blender_mesh
    updates = []

    def counted(obj, *args, **kwargs):
        updates.append(obj.name)
        return original(obj, *args, **kwargs)

    h.sync_rust_to_blender_mesh = counted
    times, fade, counts = [], [], []
    try:
        for i in range(25):
            updates.clear()
            plane.location.z = 1.1 + i * 0.01
            start = perf_counter()
            h._on_depsgraph_update_post(ctx.scene)
            times.append((perf_counter() - start) * 1000)
            counts.append(len(updates))
            assert abs(max(v.co.z for v in root.data.vertices) - plane.location.z) < 1e-5
            start = perf_counter()
            h.refresh_scene_attenuation()
            fade.append((perf_counter() - start) * 1000)
        print(f"50 groups, 25 scoped moves: median handler {median(times):.3f} ms, "
              f"exports {median(counts)}, fade {median(fade):.3f} ms")
        assert counts == [1] * 25, counts
        assert all(o["blendsketch_dimmed"] for o in groups[1:])
        updates.clear()
        h._on_depsgraph_update_post(ctx.scene)
        assert not updates
        plane.location.z += 0.00003
        h._on_depsgraph_update_post(ctx.scene)
        assert updates == [root.name]
        assert abs(max(v.co.z for v in root.data.vertices) - plane.location.z) < 1e-5
        plane.parent = None
        h._on_depsgraph_update_post(ctx.scene)
        assert all(o["blendsketch_section_clipped"] for o in groups)
        updates.clear()
        root.location.z = 0.25
        h._on_depsgraph_update_post(ctx.scene)
        assert updates == [root.name]
        assert abs(max(v.co.z for v in root.data.vertices) + 0.25 - plane.location.z) < 1e-5
        plane["section_reversed"] = True
        h._on_depsgraph_update_post(ctx.scene)
        assert abs(min(v.co.z for v in root.data.vertices) + 0.25 - plane.location.z) < 1e-5
        plane.parent = groups[1]
        h._on_depsgraph_update_post(ctx.scene)
        assert not root["blendsketch_section_clipped"] and groups[1]["blendsketch_section_clipped"]
        assert max(v.co.z for v in root.data.vertices) == 2.
        bpy.data.objects.remove(plane, do_unlink=True)
        h._on_depsgraph_update_post(ctx.scene)
        assert not any(o["blendsketch_section_clipped"] for o in groups)
    finally:
        h.sync_rust_to_blender_mesh = original
        h.exit_all_sketch_contexts(ctx)


def migration():
    # Opcional: -- <archivo generado con v1.5.0 y el grupo Fixture150>.
    blob = (ROOT / "tests" / "fixtures" / "v150.skm7").read_bytes()
    if "--" in sys.argv:
        bpy.ops.wm.open_mainfile(filepath=str(Path(sys.argv[sys.argv.index("--") + 1]).resolve()))
        g = bpy.data.objects["Fixture150"]
        assert base64.b64decode(g.data["sketch_blob"]) == blob
    else:
        g = h.create_sketch_group_object(ctx, "Fixture150", k.deserialize_context(blob))
    c = h.ensure_sketch_context(g)
    assert k.context_stats(c) == (8, 7, 1) and k.guide_counts(c) == (1, 1)
    k.add_dimension(c, [0, 0, 0], [4, 0, 0], [0, -1, 0])
    h.sync_rust_to_blender_mesh(g, c)
    assert base64.b64decode(g.data["sketch_blob"]).startswith(b"SKM8")
    with TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "migrated.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path, relative_remap=False)
        bpy.ops.wm.open_mainfile(filepath=path)
        obj = bpy.data.objects["Fixture150"]
        cid = h.ensure_sketch_context(obj)
        assert k.context_stats(cid) == (8, 7, 1) and k.guide_counts(cid) == (1, 1)
        assert k.export_dimensions(cid)[0][1][0] == 4.
        assert obj.data.validate() is False
    print("SKM7 > SKM8 > .blend OK")


if __name__ == "__main__":
    blender_addon.register()
    try:
        benchmark()
        shortcuts_and_paint()
        migration()
    finally:
        blender_addon.unregister()
    print("V1.6.1 PASSED")
