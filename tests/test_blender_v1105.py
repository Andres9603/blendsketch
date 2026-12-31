"""Integration regression for the material editor and the K5 vertex operator."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import bpy

sys.path.insert(0, str(Path(__file__).parent))
from test_blender_v1104_materials import blender_addon, mats, make_png, DummyLayout, SimpleNamespace, h

ctx = bpy.context
ops = bpy.ops.sketch_mode


def run(folder):
    snaps = ctx.scene.sketch_snaps
    def png(name):
        path = folder / (name + ".png")
        make_png(path, (.4, .6, .3, 1.))
        return str(path)

    wall = png("Wall_Color")
    stone = png("Stone_Albedo")
    for key in ("Roughness", "Normal", "Metallic"):
        png("Wall_" + key)
    png("Floor_Bump")
    floor = png("Floor_BaseColor")

    mat, pack = mats.create_textured_sketch_material("Wall", wall)
    h.set_active_paint_material(ctx, mat)
    assert set(pack) == {"Albedo", "Normal", "Metallic", "Roughness"}
    color = mat.node_tree.nodes["Sketch_Albedo"].image
    data = mats._load_image(wall, True)
    assert data != color and data.colorspace_settings.name == "Non-Color"
    assert color.colorspace_settings.name == "sRGB"
    assert mats._load_image(wall, True) == data
    assert mats._load_image(wall) == color

    def check(*expected):
        actual = mats.inspect_material_pbr_summary(mat)["maps"]
        assert set(actual) == set(expected), actual

    assert ops.assign_material_texture(filepath=stone) == {'FINISHED'}
    check("Albedo")
    mats.assign_texture_to_material(mat, wall)
    mats.assign_texture_to_material(mat, floor)
    check("Albedo", "Bump")
    mats.assign_texture_to_material(mat, wall, auto_detect_pbr=False)
    check("Albedo")
    mats.assign_texture_to_material(mat, wall)
    snaps.mat_edit_color = (.5,.7,.8)
    assert ops.clear_material_texture() == {'FINISHED'}
    check()
    assert abs(snaps.mat_edit_color[0] - .5) < 1e-5

    # Native coordinates and independent roughness links survive size edits, packs and clear.
    tree = mat.node_tree
    shader = mats._find_principled_bsdf(mat)
    tex = tree.nodes.new("ShaderNodeTexImage")
    tex.image = color
    source = tree.nodes.new("ShaderNodeTexCoord")
    value = tree.nodes.new("ShaderNodeValue")
    tree.links.new(source.outputs["Generated"], tex.inputs["Vector"])
    tree.links.new(tex.outputs["Color"], shader.inputs["Base Color"])
    tree.links.new(value.outputs[0], shader.inputs["Roughness"])
    snaps.mat_edit_width_m = 2.0
    mapping = tex.inputs["Vector"].links[0].from_node
    assert mapping.inputs["Vector"].links[0].from_socket == source.outputs["Generated"]
    mapping.inputs["Scale"].default_value = (-.5, 1., 3.)
    snaps.mat_edit_width_m = 4.0
    assert tuple(mapping.inputs["Scale"].default_value) == (-.25, .5, 3.)
    mats.assign_texture_to_material(mat, wall)
    mats.clear_texture_from_material(mat)
    assert shader.inputs["Roughness"].links[0].from_node == value
    assert not shader.inputs["Normal"].is_linked

    # An unreadable sibling should leave the active material and datablocks untouched.
    mats.assign_texture_to_material(mat, wall)
    bad = png("Broken_Color")
    (folder / "Broken_Roughness.png").write_bytes(b"Invalid PNG")
    def snapshot():
        return (set(bpy.data.materials.keys()), set(bpy.data.images.keys()),
                tree.nodes["Sketch_Albedo"].image, len(tree.links), snaps.active_paint_material)
    before = snapshot()
    assert ops.create_textured_material(filepath=bad) == {'CANCELLED'}
    assert snapshot() == before
    assert ops.assign_material_texture(filepath=bad) == {'CANCELLED'}
    assert snapshot() == before
    check("Albedo", "Roughness", "Metallic", "Normal")

    for i in range(51):
        bpy.data.materials.new(f"Fachada {i:02}")
    snaps.mat_show_all_library = True
    snaps.mat_search = "FACHADA"
    snaps.mat_page = 5
    batch, page, total = mats._material_page(snaps, ctx.scene)
    assert page == total == 5 and len(batch) == 3
    panel = SimpleNamespace(layout=DummyLayout())
    mats.VIEW3D_PT_blendsketch_materials.draw(panel, ctx)
    snaps.mat_search = "fachada 50"
    assert snaps.mat_page == 1
    assert [m.name for m in mats._material_page(snaps, ctx.scene)[0]] == ["Fachada 50"]

    # A K5 command on painted geometry must not lose material or UV data.
    area = next(a for a in ctx.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with ctx.temp_override(area=area, region=region):
        obj, cid = h.get_or_create_sketch_object(ctx)
        k = h.KERNEL
        k.add_polyline(cid, [[0,0,0],[1,0,0],[1,1,0],[0,1,0]], True)
        h.sync_rust_to_blender_mesh(obj,cid)
        k.select_all(cid, True)
        h.set_active_paint_material(ctx,mat)
        assert ops.paint_bucket() == {'FINISHED'}
        assert mat in list(obj.data.materials)
        assert ops.edit_display(mode='VERTICES') == {'FINISHED'}
        k.restore_selection_snapshot(cid, [], [], [0])
        raw = bytes(k.serialize_context(cid))
        assert ops.vertex_selection(action='GROW') == {'FINISHED'}
        assert len(k.get_selected_vertices(cid)) == 3
        assert raw == bytes(k.serialize_context(cid))
        assert mat in list(obj.data.materials) and "UVMap" in obj.data.uv_layers
    print("PASS v1.10.5 PBR replacement, cleanup, native links, color isolation, invalid pack, search and K5")


blender_addon.register()
try:
    with TemporaryDirectory() as tmp:
        run(Path(tmp))
finally:
    blender_addon.unregister()
