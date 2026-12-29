"""Regresión de las herramientas de presentación e intercambio."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import tomllib

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon
from blender_addon import hierarchy as h, modal_tools as modal, annotations

ctx = bpy.context
ops = bpy.ops.sketch_mode
k = h.KERNEL
ok = {'FINISHED'}
cancel = {'CANCELLED'}


def run(tmp):
    manifest = Path(blender_addon.__file__).with_name("blender_manifest.toml")
    reason = tomllib.loads(manifest.read_text("utf8"))["permissions"]["files"]
    assert 0 < len(reason) <= 64 and "OBJ" in reason and "DXF" in reason
    for name in ('text_3d', 'leader', 'import_cad', 'export_cad'):
        assert not getattr(ops, name).poll()
    root, cid = h.get_or_create_sketch_object(ctx)
    root.location = (2., 3., 0.)
    k.add_polyline(cid, [[0,0,0],[4,0,0],[4,3,0],[0,3,0]], True)
    k.push_pull(cid, 1, 2.)
    h.sync_rust_to_blender_mesh(root, cid)
    assert len(k.profile_edges(cid, [0,0,1], False, [])) == 8
    assert len(k.profile_edges(cid, [8,6,8], True, [])) == 12
    assert not k.profile_edges(cid, [8,6,8], True, [([0,0,6],[0,0,1])])
    assert ops.text_3d(text=" ") == cancel and not root.children
    assert ops.text_3d(text="Baño 08", origin=(4,3,2), height=.24, depth=.02, plane="XZ") == ok
    text = root.children[0]
    assert h.is_sketch_group(text) and text.parent == root and text.type == 'MESH'
    assert (text.matrix_world.translation - Vector((4,3,2))).length < 1e-5
    assert abs(text.dimensions.z-.24) < 1e-5 and abs(text.dimensions.y-.02) < 1e-5
    assert "sketch_face_id" in text.data.attributes and "sketch_edge_flags" in text.data.attributes
    assert "UVMap" in text.data.uv_layers
    assert k.solid_info(h.ensure_sketch_context(text))[0]
    assert ops.leader(action="ADD", text="  ", tip=(2,0,0)) == cancel
    assert ops.leader(action="ADD", text="Muro", anchor=(0,0,0), tip=(1,1,2)) == ok
    assert ops.leader(action="EDIT", index=0, text="Muro norte", anchor=(0,0,0), tip=(1,2,2)) == ok
    assert annotations.leaders(root.data)[0]["text"] == "Muro norte"
    print("Texto CAD y etiqueta OK", flush=True)

    source = tmp / "Modelo.obj"
    cut = tmp / "Planta.dxf"
    assert ops.export_cad(filepath=str(source), format="OBJ") == ok
    assert "v 2.000000000000 3.000000000000" in source.read_text()
    assert ops.export_cad(filepath=str(cut), format="DXF") == cancel and not cut.exists()
    sec = modal.create_section_plane_object(ctx, Vector((2,3,1)), Vector((0,0,1)), parent_group=root)
    assert ops.export_cad(filepath=str(cut), format="DXF") == ok
    assert cut.read_text().count("\nLINE\n") >= 4
    for path in (source, cut):
        assert ops.import_cad(filepath=str(path)) == ok
        new = next(g for g in root.children if g.name == path.stem)
        assert new.parent == root and h.is_sketch_group(new)
        assert new.matrix_world.translation.length < 1e-5
        result = h.ensure_sketch_context(new)
        if path == source:
            assert abs(k.solid_info(result)[1]-24.) < 1e-6
        else:
            assert k.context_stats(result)[2] == 1
    count = len(root.children)
    bad = tmp / "bad.obj"
    bad.write_text("f 0 1 2\n")
    assert ops.import_cad(filepath=str(bad)) == cancel and len(root.children) == count
    print("OBJ y DXF OK", flush=True)

    for o in ctx.selected_objects:
        o.select_set(False)
    text.select_set(True)
    ctx.view_layer.objects.active = text
    assert ops.tag(name="Señalización") == ok
    assert text["sketch_tag"] == "Señalización"
    assert ops.tag(name="Señalización", toggle=True) == ok and text.hide_get()
    ctx.scene.sketch_snaps.cad_style = 'PROFILE'
    cam = ctx.scene.camera
    cam.data.lens = 35
    cam.location = (1,2,3)
    assert ops.page(title="Corte A") == ok
    assert ops.page(title="Corte A") == cancel
    text.name = "Rotulo"
    cam.data.lens = 85
    cam.location.x = 10
    sec["section_reversed"] = True
    sec.location.z = 3.
    sec["section_active"] = False
    ctx.scene.sketch_snaps.cad_style = 'XRAY'
    assert ops.tag(name="Señalización", toggle=True) == ok and not text.hide_get()
    assert ops.page(title="Corte B") == ok
    later = modal.create_section_plane_object(ctx, Vector((2,3,1.5)), Vector((0,0,1)), parent_group=root)
    assert ops.page(action="SHOW", index=0) == ok
    assert not later["section_active"]
    assert text.hide_get() and sec["section_active"] and not sec["section_reversed"]
    assert abs(sec.location.z-1.) < 1e-5
    assert cam.data.lens == 35 and abs(cam.location.x-1.) < 1e-5
    assert ctx.scene.sketch_snaps.cad_style == 'PROFILE'
    snap = modal._snapshot_group_tree_for_clipboard(root)
    assert snap["labels"]["sketch_leaders"] == root.data["sketch_leaders"]
    assert any(child["tag"] == "Señalización" for child in snap["children"])
    h.exit_all_sketch_contexts(ctx)
    model = str(tmp / "Prueba.blend")
    name = root.name
    bpy.ops.wm.save_as_mainfile(filepath=model, relative_remap=False)
    bpy.ops.wm.open_mainfile(filepath=model)
    assert len(ctx.scene.sketch_pages) == 2
    assert ops.page(action="SHOW", index=1) == ok
    assert ctx.scene.sketch_snaps.cad_style == 'XRAY'
    assert ctx.scene.camera.data.lens == 85 and not bpy.data.objects["Rotulo"].hide_get()
    assert ops.page(action="UPDATE", index=0) == ok
    assert ops.page(action="DELETE", index=0) == ok
    root = bpy.data.objects[name]
    assert annotations.leaders(root.data)[0]["tip"] == [1., 2., 2.]
    h.enter_sketch_context(ctx, root)
    assert ops.leader(action="DELETE", index=0) == ok and not annotations.leaders(root.data)
    assert not h.can_explode_sketch_group(root)
    h.exit_all_sketch_contexts(ctx)
    print("Páginas, tags, cámara, cortes, estilos y persistencia OK", flush=True)


blender_addon.register()
try:
    with TemporaryDirectory() as folder:
        run(Path(folder))
    print("G1 G2 G3 G4 BLENDER PASS")
finally:
    blender_addon.unregister()
