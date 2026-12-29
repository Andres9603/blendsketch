"""Integración F1–F4. Ejecutar con --background --factory-startup --python-exit-code 1."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon
from blender_addon import hierarchy as h, entity_info as ui, modal_tools

ctx = bpy.context
ops = bpy.ops.sketch_mode
k = h.KERNEL
done = {"FINISHED"}


def check_curves():
    obj, cid = h.get_or_create_sketch_object(ctx)
    center = [0., 0., 0.]
    pts, _ = k.preview_circle(center, [1., 0., 0.], [0., 0., 1.], 16)
    k.add_curve_polyline(cid, pts, True, center)
    h.sync_rust_to_blender_mesh(obj, cid)
    k.restore_selection_snapshot(cid, [], [1])
    assert ops.resize_entity(value=2.5, segments=24) == done
    _, _, _, arc, editable = k.entity_info(cid, ui.matrix(obj))
    assert editable and abs(arc[0] - 2.5) < 1e-6 and arc[1:] == (24, True), arc
    assert k.context_stats(cid) == (24, 24, 1)
    assert ops.resize_entity(value=12., segments=32, by_length=True) == done
    assert abs(k.entity_info(cid, ui.matrix(obj))[0] - 12.) < 1e-6
    h.exit_all_sketch_contexts(ctx)


def check_solid():
    obj, cid = h.get_or_create_sketch_object(ctx)
    k.add_polyline(cid, [[0,0,0], [2,0,0], [2,1,0], [0,1,0]], True)
    k.push_pull(cid, 1, 1.0)
    h.sync_rust_to_blender_mesh(obj, cid)
    fids = sorted(set(k.export_mesh(cid)[5]))
    assert len(fids) == 6
    k.restore_selection_snapshot(cid, fids, [])
    assert abs(k.entity_info(cid, ui.matrix(obj))[1] - 10.) < 1e-7
    k.restore_selection_snapshot(cid, [fids[0]], [])
    assert ops.paint_bucket() == done
    assert k.entity_info(cid, ui.matrix(obj))[2] == [1]
    assert ops.reverse_faces() == done
    assert ops.orient_faces() == done
    assert k.orient_faces(cid, fids[0]) == 0
    k.restore_selection_snapshot(cid, [], [1])
    before = bytes(k.serialize_context(cid))
    assert ops.bevel_edges(size=5, segments=4) == {'CANCELLED'}
    assert bytes(k.serialize_context(cid)) == before
    assert ops.bevel_edges(size=.1, segments=4) == done
    solid, volume, _ = modal_tools.get_group_solid_summary(obj)
    assert solid and 1.99 < volume < 2 and k.context_stats(cid)[2] == 10
    assert obj.data.attributes.get("sketch_face_id") and obj.data.attributes.get("sketch_edge_flags")
    assert obj.data.uv_layers.get("UVMap")
    h.exit_all_sketch_contexts(ctx)


def check_dimensions():
    obj, cid = h.get_or_create_sketch_object(ctx)
    name = obj.name
    for n in (1., 2.):
        k.add_dimension(cid, [0,0,0], [n,0,0], [0,1,0])
    h.sync_rust_to_blender_mesh(obj, cid)
    linked = obj.copy()
    ctx.collection.objects.link(linked)
    assert ops.edit_dimension(action='SELECT', index=1) == done
    assert obj.data["sketch_dimension_selected"] == 1
    assert ops.edit_dimension(action='EDIT', index=1, offset=(0,0,3), text="Luz <>", unit="cm", decimals=1) == done
    assert ui.dimension_label(2., ui.styles(linked.data, 2)[1]) == "Luz 200.0 cm"
    assert ops.edit_dimension(action='DELETE', index=0) == done
    assert k.export_dimensions(cid)[0][2] == [0., 0., 3.]
    assert ops.edit_dimension(action='DELETE', index=1) == {'CANCELLED'}
    assert ui.dimension_label(2., ui.styles(obj.data, 1)[0]) == "Luz 200.0 cm"
    h.exit_all_sketch_contexts(ctx)
    for op in (ops.edit_dimension, ops.bevel_edges, ops.resize_entity):
        assert not op.poll()
    with TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "styles.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path, relative_remap=False)
        bpy.ops.wm.open_mainfile(filepath=path)
        obj = bpy.data.objects[name]
        cid = h.ensure_sketch_context(obj)
        assert k.export_dimensions(cid)[0][2] == [0., 0., 3.]
        assert ui.dimension_label(2., ui.styles(obj.data, 1)[0]) == "Luz 200.0 cm"
        h.enter_sketch_context(ctx, obj)
        assert ops.clear_dimensions() == done
        assert ui.STYLES not in obj.data and not k.export_dimensions(cid)
        h.exit_all_sketch_contexts(ctx)


blender_addon.register()
try:
    check_curves()
    check_solid()
    check_dimensions()
    print("F1 F2 F3 F4 BLENDER PASS")
finally:
    blender_addon.unregister()
