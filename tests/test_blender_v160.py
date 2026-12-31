import ast
import os
import sys
import bpy
from mathutils import Matrix, Vector

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if WORKSPACE not in sys.path:
    sys.path.insert(0, WORKSPACE)

import blender_addon
from blender_addon import hierarchy, modal_tools, viewport_overlay
from bl_ui.space_toolsystem_common import ToolDef, ToolSelectPanelHelper


def main():
    print("=== [TEST 0] Verificación AST sin clases ni funciones duplicadas ===")
    for fname in ("modal_tools.py", "entity_info.py", "annotations.py", "pages.py", "exchange.py", "tools_toolbar.py", "shortcuts.py", "viewport_overlay.py", "hierarchy.py", "__init__.py"):
        fpath = os.path.join(WORKSPACE, "blender_addon", fname)
        with open(fpath, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=fpath)
        cls_names = [n.name for n in tree.body if isinstance(n, ast.ClassDef)]
        fn_names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
        assert len(cls_names) == len(set(cls_names)), f"Clases duplicadas en {fname}: {cls_names}"
        assert len(fn_names) == len(set(fn_names)), f"Funciones duplicadas en {fname}: {fn_names}"

    print("=== [TEST 1] Registro v1.6.0 (28 herramientas + 100 clases + iconos de cursor completos) ===")
    blender_addon.register()
    assert len(blender_addon.TOOLS) == 28, f"Esperaba 28 herramientas, obtuvo {len(blender_addon.TOOLS)}"
    assert len(blender_addon.CLASSES) == 100, f"Esperaba 100 clases, obtuvo {len(blender_addon.CLASSES)}"

    t_cls = ToolSelectPanelHelper._tool_class_from_space_type('VIEW_3D')
    obj_tools = t_cls._tools['OBJECT']
    top_ids = [it.idname for it in obj_tools if isinstance(it, ToolDef)]
    for expected_top in ("sketch_mode.paint_tool", "sketch_mode.dimension_tool", "sketch_mode.section_tool", "sketch_mode.flip_tool"):
        assert expected_top in top_ids, f"Falta {expected_top} en nivel superior de barra T"
    cad = [name for name in top_ids if name.startswith("sketch_mode.")]
    assert cad.index("sketch_mode.bevel_tool") == cad.index("sketch_mode.offset_tool") + 1
    assert cad[-1] == "sketch_mode.paint_tool"
    for tool_cls, _kw in blender_addon.TOOLS:
        assert tool_cls.bl_idname in viewport_overlay.TOOL_ID_TO_CURSOR_KEY

    print("=== [TEST 2] Paint Bucket (SKM8): Presets, UVs 1m x 1m, herencia al dividir cara y prioridad Grupo vs Cara ===")
    grp, cid = hierarchy.get_or_create_sketch_object(bpy.context)
    hierarchy.KERNEL.add_polyline(cid, [[0, 0, 0], [4, 0, 0], [4, 3, 0], [0, 3, 0]], True)
    ident = modal_tools._mat4_to_cols_array(Matrix.Identity(4))
    p_floor = hierarchy.KERNEL.pick_face(cid, [2.0, 1.5, 5.0], [0.0, 0.0, -1.0], ident)
    hierarchy.KERNEL.push_pull(cid, int(p_floor.face_id), 3.0, False)
    hierarchy.sync_rust_to_blender_mesh(grp, cid)

    # Seleccionar preset LADRILLO y pintar el techo (z = 3.0)
    assert bpy.ops.sketch_mode.select_paint_preset(preset="LADRILLO") == {'FINISHED'}
    brick_mat = hierarchy.get_active_paint_material(bpy.context)
    assert brick_mat is not None and "Ladrillo" in brick_mat.name

    p_roof = hierarchy.KERNEL.pick_face(cid, [2.0, 1.5, 8.0], [0.0, 0.0, -1.0], ident)
    hierarchy.KERNEL.select_at_click(cid, "FACE", int(p_roof.face_id), 1, False)
    assert bpy.ops.sketch_mode.paint_bucket() == {'FINISHED'}
    assert "UVMap" in grp.data.uv_layers, "Debe generarse capa UVMap en metros reales"

    # Verificar que solo los triángulos del techo usan el slot de Ladrillo (>= 1) y los muros siguen en slot 0
    roof_slots = {poly.material_index for poly in grp.data.polygons if poly.normal.z > 0.9}
    wall_slots = {poly.material_index for poly in grp.data.polygons if abs(poly.normal.z) < 0.1}
    assert len(roof_slots) == 1 and next(iter(roof_slots)) >= 1, f"Slot de techo inesperado: {roof_slots}"
    assert wall_slots == {0}, f"Los muros no pintados deben permanecer en slot 0: {wall_slots}"

    # Dividir el techo pintado en 2 mitades -> ambas mitades deben heredar Ladrillo automáticamente!
    hierarchy.KERNEL.add_segment(cid, [2.0, 0.0, 3.0], [2.0, 3.0, 3.0])
    hierarchy.sync_rust_to_blender_mesh(grp, cid)
    roof_slots_after = {poly.material_index for poly in grp.data.polygons if poly.normal.z > 0.9}
    assert roof_slots_after == roof_slots, f"Las sub-caras divididas debían heredar Ladrillo: {roof_slots_after}"

    # Salir del grupo y pintar el SketchGroup cerrado con Concreto -> muros toman Concreto en slot 0 y techo conserva Ladrillo!
    hierarchy.exit_all_sketch_contexts(bpy.context)
    grp.select_set(True)
    bpy.context.view_layer.objects.active = grp
    assert bpy.ops.sketch_mode.select_paint_preset(preset="CONCRETO") == {'FINISHED'}
    assert bpy.ops.sketch_mode.paint_bucket() == {'FINISHED'}
    assert "Concreto" in grp.data.materials[0].name
    assert "Ladrillo" in grp.data.materials[next(iter(roof_slots))].name

    print("=== [TEST 3] Section Plane en Vivo (No Destructivo) + Invertir Corte + Create Group from Slice (2D f64) ===")
    uncut_tri_count = len(grp.data.polygons)
    assert bpy.ops.sketch_mode.place_section_plane(location=(2.0, 1.5, 1.5), normal=(0.0, 0.0, -1.0), size=3.0) == {'FINISHED'}
    assert grp.get("blendsketch_section_clipped") is True
    # Con normal -Z en z=1.5 desaparece el techo z=3.0 y todos los vértices exportados tienen z <= 1.5001!
    max_z_cut = max(v.co.z for v in grp.data.vertices)
    assert max_z_cut <= 1.501, f"El Section Plane debía recortar todo por encima de Z=1.5, max_z={max_z_cut}"
    assert grp.data.validate() is False

    # Extraer planta 2D con `create_group_from_slice` -> crea `SectionSlice` con el rectángulo 4x3 exacto en Z=1.5
    assert bpy.ops.sketch_mode.create_group_from_slice() == {'FINISHED'}
    slice_obj = bpy.data.objects.get("SectionSlice")
    assert slice_obj is not None and hierarchy.is_sketch_group(slice_obj)
    slice_cid = hierarchy.ensure_sketch_context(slice_obj)
    sv, se, sf = hierarchy.KERNEL.context_stats(slice_cid)
    assert sv == 4 and se == 4 and sf == 1, f"La planta 2D debía cerrar 1 cara de 4 lados, obtuvo ({sv}, {se}, {sf})"

    # Eliminar el Section Plane -> el edificio recupera el 100% de sus polígonos originales y su techo en Z=3.0!
    assert bpy.ops.sketch_mode.section_action(action='DELETE') == {'FINISHED'}
    assert grp.get("blendsketch_section_clipped") is False
    assert len(grp.data.polygons) == uncut_tri_count
    assert max(v.co.z for v in grp.data.vertices) >= 2.999

    print("=== [TEST 4] Componentes Formales (Make Component + Instancia Vinculada) y Cotas 3D (SKM8) ===")
    for o in list(bpy.context.selected_objects):
        o.select_set(False)
    grp.select_set(True)
    bpy.context.view_layer.objects.active = grp
    assert bpy.ops.sketch_mode.make_component(component_name="Modulo_Edificio", description="Bloque base") == {'FINISHED'}
    defs = hierarchy.list_scene_component_definitions()
    assert any(d[0] == "Modulo_Edificio" for d in defs)

    assert bpy.ops.sketch_mode.place_component_instance(source_name=grp.name, offset=(6.0, 0.0, 0.0)) == {'FINISHED'}
    defs_after = [d for d in hierarchy.list_scene_component_definitions() if d[0] == "Modulo_Edificio"]
    assert defs_after and defs_after[0][2] == 2, f"Esperaba 2 instancias vinculadas, obtuvo {defs_after}"

    # Entrar al componente y añadir una Cota 3D -> se persiste en SKM8 y reescala con Tape Resize
    hierarchy.enter_sketch_context(bpy.context, grp)
    assert bpy.ops.sketch_mode.add_dimension(p1=(0.0, 0.0, 0.0), p2=(4.0, 0.0, 0.0), offset_vec=(0.0, -0.5, 0.0)) == {'FINISHED'}
    dims = hierarchy.KERNEL.export_dimensions(cid)
    assert len(dims) == 1 and abs(dims[0][1][0] - 4.0) < 1e-6
    modal_tools.rescale_sketch_group_hierarchy(grp, Vector((0.0, 0.0, 0.0)), 0.5)
    dims_scaled = hierarchy.KERNEL.export_dimensions(cid)
    assert abs(dims_scaled[0][1][0] - 2.0) < 1e-6, f"La cota 3D debía reescalarse a 2.0m, obtuvo {dims_scaled}"

    blender_addon.unregister()
    print("=== ALL V1.6.0 PAINT BUCKET + UVS + LIVE SECTION PLANE + SLICE 2D + COMPONENTS + 3D DIMENSIONS PASSED! ===")


if __name__ == "__main__":
    main()
