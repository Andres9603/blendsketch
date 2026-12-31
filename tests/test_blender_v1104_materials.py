"""Fase 2 Materiales. Blender --background --factory-startup --python-exit-code 1 --python tests/test_blender_v1104_materials.py"""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_addon
from blender_addon import hierarchy as h, materials as mats


class DummyLayout:
    def row(self, **kw): return self
    def column(self, **kw): return self
    def box(self, **kw): return self
    def grid_flow(self, **kw): return self
    def prop(self, *a, **kw): pass
    def label(self, *a, **kw): pass
    def separator(self): pass
    def operator(self, *a, **kw): return SimpleNamespace()


def make_png(path: Path, rgba):
    img = bpy.data.images.new(path.stem, width=4, height=4, alpha=True)
    try:
        arr = np.empty((4, 4, 4), dtype=np.float32)
        arr[:, :] = rgba
        img.pixels.foreach_set(arr.ravel())
        img.filepath_raw = str(path)
        img.file_format = 'PNG'
        img.save()
    finally:
        bpy.data.images.remove(img)


def run():
    blender_addon.register()
    try:
        assert len(blender_addon.TOOLS) == 28
        ctx = bpy.context
        snaps = ctx.scene.sketch_snaps

        # 1. Read-only panel draw & getters never create materials.
        before = set(bpy.data.materials.keys())
        assert tuple(round(c, 2) for c in snaps.mat_edit_color) == (0.91, 0.91, 0.89)
        assert snaps.mat_edit_opacity == 1.0
        assert snaps.mat_edit_width_m == 1.0 and snaps.mat_edit_height_m == 1.0
        panel = SimpleNamespace(layout=DummyLayout())
        for tab in ('MODEL', 'LIBRARY'):
            snaps.material_browser_tab = tab
            panel.layout = DummyLayout()
            mats.VIEW3D_PT_blendsketch_materials.draw(panel, ctx)
        assert set(bpy.data.materials.keys()) == before
        assert "Sketch_Ladrillo" not in bpy.data.materials

        # 2. PBR pack discovery and automatic material creation.
        with TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            albedo_p = tdir / "Wall_Color.png"
            rough_p = tdir / "Wall_Roughness.png"
            norm_p = tdir / "Wall_Normal.png"
            metal_p = tdir / "Wall_Metallic.png"
            alt_p = tdir / "Stone_Albedo.png"
            make_png(albedo_p, (0.85, 0.35, 0.20, 1.0))
            make_png(rough_p, (0.65, 0.65, 0.65, 1.0))
            make_png(norm_p, (0.50, 0.50, 1.00, 1.0))
            make_png(metal_p, (0.00, 0.00, 0.00, 1.0))
            make_png(alt_p, (0.55, 0.58, 0.60, 1.0))

            found = mats.discover_pbr_sibling_maps(str(albedo_p))
            assert set(found.keys()) == {"roughness", "normal", "metallic"}, found

            res = bpy.ops.sketch_mode.create_textured_material(
                filepath=str(albedo_p),
                mat_name="Wall_Test",
                width_m=2.0,
                height_m=1.0,
                auto_detect_pbr=True,
                roughness=0.55,
                metallic=0.10,
            )
            assert res == {'FINISHED'}
            mat = snaps.active_paint_material
            assert mat is not None and mat.name == "Wall_Test"
            summary = mats.inspect_material_pbr_summary(mat)
            assert summary["has_bsdf"] and summary["has_texture"]
            assert set(summary["maps"]) == {"Albedo", "Roughness", "Metallic", "Normal"}, summary["maps"]
            assert abs(summary["width_m"] - 2.0) < 1e-4 and abs(summary["height_m"] - 1.0) < 1e-4

            nt = mat.node_tree
            assert nt.nodes["Sketch_Albedo"].image.colorspace_settings.name == 'sRGB'
            for nname in ("Sketch_Roughness", "Sketch_Metallic", "Sketch_Normal"):
                node = nt.nodes[nname]
                assert node.image.colorspace_settings.name == 'Non-Color', nname
                assert node.inputs["Vector"].links[0].from_node == nt.nodes["Sketch_Mapping"]

            # Draw active editor in both tabs with PBR details open.
            snaps.mat_show_pbr_details = True
            for tab in ('MODEL', 'LIBRARY'):
                snaps.material_browser_tab = tab
                panel.layout = DummyLayout()
                mats.VIEW3D_PT_blendsketch_materials.draw(panel, ctx)

            # 3. Live editor updates color/tint, opacity, and real-world meters (locked & unlocked).
            snaps.mat_edit_color = (0.70, 0.50, 0.40)
            tint_node = nt.nodes["Sketch_Tint"]
            assert all(abs(a - b) < 1e-3 for a, b in zip(tint_node.inputs[7].default_value[:3], (0.70, 0.50, 0.40)))
            assert all(abs(a - b) < 1e-3 for a, b in zip(mat.diffuse_color[:3], (0.70, 0.50, 0.40)))

            snaps.mat_edit_opacity = 0.45
            assert abs(summary["bsdf"].inputs["Alpha"].default_value - 0.45) < 1e-3
            assert abs(mat.diffuse_color[3] - 0.45) < 1e-3
            snaps.mat_edit_opacity = 1.0
            assert abs(summary["bsdf"].inputs["Alpha"].default_value - 1.0) < 1e-3

            snaps.mat_edit_lock_aspect = True
            snaps.mat_edit_width_m = 4.0
            assert abs(snaps.mat_edit_width_m - 4.0) < 1e-3
            assert abs(snaps.mat_edit_height_m - 2.0) < 1e-3
            snaps.mat_edit_lock_aspect = False
            snaps.mat_edit_height_m = 0.5
            assert abs(snaps.mat_edit_width_m - 4.0) < 1e-3
            assert abs(snaps.mat_edit_height_m - 0.5) < 1e-3

            # 4. Non-destructive tint splice on a plain native Blender material (TEX_IMAGE -> Base Color).
            native = bpy.data.materials.new("Native_Brick")
            if native.node_tree is None:
                native.use_nodes = True
            native.node_tree.nodes.clear()
            out_n = native.node_tree.nodes.new("ShaderNodeOutputMaterial")
            bsdf_n = native.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
            tex_n = native.node_tree.nodes.new("ShaderNodeTexImage")
            tex_n.image = bpy.data.images.load(str(alt_p), check_existing=True)
            rough_val = native.node_tree.nodes.new("ShaderNodeValue")
            rough_val.outputs[0].default_value = 0.3
            native.node_tree.links.new(tex_n.outputs["Color"], bsdf_n.inputs["Base Color"])
            native.node_tree.links.new(rough_val.outputs[0], bsdf_n.inputs["Roughness"])
            native.node_tree.links.new(bsdf_n.outputs["BSDF"], out_n.inputs["Surface"])

            assert bpy.ops.sketch_mode.select_model_material(material_name="Native_Brick") == {'FINISHED'}
            assert snaps.active_paint_material == native
            snaps.mat_edit_color = (0.50, 0.80, 0.60)
            assert bsdf_n.inputs["Roughness"].is_linked
            assert "Sketch_Tint" in native.node_tree.nodes
            snaps.mat_edit_width_m = 3.0
            assert abs(snaps.mat_edit_width_m - 3.0) < 1e-3

            # 5. Duplicate, assign texture, clear texture, and paint on a BlendSketch box.
            assert bpy.ops.sketch_mode.duplicate_paint_material() == {'FINISHED'}
            dup = snaps.active_paint_material
            assert dup != native
            assert bpy.ops.sketch_mode.assign_material_texture(
                filepath=str(albedo_p), width_m=1.5, height_m=1.5, auto_detect_pbr=True
            ) == {'FINISHED'}
            assert mats.inspect_material_pbr_summary(dup)["has_texture"]
            assert bpy.ops.sketch_mode.clear_material_texture() == {'FINISHED'}
            assert not mats.inspect_material_pbr_summary(dup)["has_texture"]

            # Paint top face of a BlendSketch box with Wall_Test and verify UVMap + PBR links survive.
            k = h.KERNEL
            cid = k.create_context()
            k.add_polyline(cid, [[0, 0, 0], [2, 0, 0], [2, 2, 0], [0, 2, 0]], True)
            k.push_pull(cid, 1, 2.0, False)
            box = h.create_sketch_group_object(ctx, "MatBox", cid)
            identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
            roof = k.pick_face(cid, [1, 1, 5], [0, 0, -1], identity).face_id
            h.enter_sketch_context(ctx, box)
            k.select_at_click(cid, "FACE", roof, 1, False)
            assert bpy.ops.sketch_mode.select_model_material(material_name="Wall_Test") == {'FINISHED'}
            assert bpy.ops.sketch_mode.paint_bucket() == {'FINISHED'}
            h.exit_all_sketch_contexts(ctx)

            assert "UVMap" in box.data.uv_layers
            assert mat in list(box.data.materials)
            assert mat in mats.list_model_materials(ctx.scene, include_unused=False)
            assert bsdf_n.inputs["Roughness"].is_linked

        print("PASS Phase 2 materials panel, PBR pack discovery, live editor, and paint integration")
    finally:
        blender_addon.unregister()


if __name__ == "__main__":
    run()
