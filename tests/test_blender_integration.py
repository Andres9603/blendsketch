import ast
import math
import os
import sys
import bpy
from mathutils import Matrix, Vector

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if WORKSPACE not in sys.path:
    sys.path.insert(0, WORKSPACE)

import blender_addon
from blender_addon import hierarchy, modal_tools


def main():
    print("=== [TEST 0] Verificación AST sin clases ni funciones duplicadas ===")
    for fname in ("modal_tools.py", "tools_toolbar.py", "shortcuts.py", "viewport_overlay.py", "hierarchy.py", "__init__.py"):
        fpath = os.path.join(WORKSPACE, "blender_addon", fname)
        with open(fpath, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=fpath)
        cls_names = [n.name for n in tree.body if isinstance(n, ast.ClassDef)]
        fn_names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
        assert len(cls_names) == len(set(cls_names)), f"Clases duplicadas en {fname}: {cls_names}"
        assert len(fn_names) == len(set(fn_names)), f"Funciones duplicadas en {fname}: {fn_names}"

    print("=== [TEST 1] Regresión v1.4.0 (28 herramientas + 100 clases) ===")
    blender_addon.register()
    assert len(blender_addon.TOOLS) == 28, f"Esperaba 28 herramientas, obtuvo {len(blender_addon.TOOLS)}"
    assert len(blender_addon.CLASSES) == 100, f"Esperaba 100 clases, obtuvo {len(blender_addon.CLASSES)}"
    ident = modal_tools._mat4_to_cols_array(Matrix.Identity(4))

    print("=== [TEST 2] Lápiz sobre arista SOFT vuelve la línea HARD visible y separa la cara plana de la curva ===")
    grp_sm, cid_sm = hierarchy.get_or_create_sketch_object(bpy.context, origin_hint=Vector((0.0, 0.0, 0.0)))
    hierarchy.KERNEL.add_polyline(cid_sm, [[0, 0, 0], [2, 0, 0], [4, 0, 0], [4, 3, 0], [2, 3, 0], [0, 3, 0]], True)
    hierarchy.KERNEL.add_segment(cid_sm, [2, 0, 0], [2, 3, 0])
    hierarchy.sync_rust_to_blender_mesh(grp_sm, cid_sm)
    # Suavizar coplanarmente la costura x=2 -> ambas mitades se seleccionan juntas como 1 superficie
    bpy.context.scene.sketch_snaps.soften_coplanar = True
    bpy.context.scene.sketch_snaps.soften_angle_deg = 20.0
    f_left = hierarchy.KERNEL.pick_face(cid_sm, [1.0, 1.5, 10.0], [0.0, 0.0, -1.0], ident)
    assert hierarchy.KERNEL.select_at_click(cid_sm, "FACE", f_left.face_id, 1, False, "REPLACE", False) == (2, 0)

    # Ahora repasar la costura suavizada x=2 con el Lápiz (`add_segment`) -> debe endurecerla a HARD y separar las caras!
    created_cnt = hierarchy.KERNEL.add_segment(cid_sm, [2.0, 0.0, 0.0], [2.0, 3.0, 0.0])
    assert created_cnt == 1
    hierarchy.sync_rust_to_blender_mesh(grp_sm, cid_sm)
    f_left2 = hierarchy.KERNEL.pick_face(cid_sm, [1.0, 1.5, 10.0], [0.0, 0.0, -1.0], ident)
    assert hierarchy.KERNEL.select_at_click(cid_sm, "FACE", f_left2.face_id, 1, False, "REPLACE", False) == (1, 0)
    bpy.context.scene.sketch_snaps.soften_coplanar = False
    hierarchy.exit_sketch_context(bpy.context)

    print("=== [TEST 3] Grupos Anidados: Promoción de Selección al Padre tras Esc + Protección de Luces/Cámaras + Propiedades RenderEngine ===")
    # Crear una Luz y una Cámara en la escena para verificar que `Hide Rest of Model` NUNCA las apaga
    light_data = bpy.data.lights.new("SunTest", type='SUN')
    light_obj = bpy.data.objects.new("SunTestObj", light_data)
    bpy.context.collection.objects.link(light_obj)
    cam_data = bpy.data.cameras.new("CamTest")
    cam_obj = bpy.data.objects.new("CamTestObj", cam_data)
    bpy.context.collection.objects.link(cam_obj)

    # Crear GrupoPadre con 2 subgrupos internos (`CuboA` y `CuboB`)
    parent_grp, _ = hierarchy.get_or_create_sketch_object(bpy.context, origin_hint=Vector((10.0, 0.0, 0.0)))
    parent_grp.name = "GrupoPadre"
    assert bpy.ops.sketch_mode.new_empty_group() == {'FINISHED'}
    cubo_a = hierarchy.get_editing_context_object(bpy.context)
    cubo_a.name = "CuboA"
    hierarchy.KERNEL.add_polyline(hierarchy.ensure_sketch_context(cubo_a), [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], True)
    hierarchy.sync_rust_to_blender_mesh(cubo_a, hierarchy.ensure_sketch_context(cubo_a))
    # Salir 1 nivel a GrupoPadre y crear CuboB
    hierarchy.exit_sketch_context(bpy.context)
    assert hierarchy.get_editing_context_object(bpy.context) == parent_grp
    assert bpy.ops.sketch_mode.new_empty_group() == {'FINISHED'}
    cubo_b = hierarchy.get_editing_context_object(bpy.context)
    cubo_b.name = "CuboB"
    hierarchy.KERNEL.add_polyline(hierarchy.ensure_sketch_context(cubo_b), [[2, 0, 0], [3, 0, 0], [3, 1, 0], [2, 1, 0]], True)
    hierarchy.sync_rust_to_blender_mesh(cubo_b, hierarchy.ensure_sketch_context(cubo_b))

    # Verificar contrato para RenderEngine propio mientras estamos dentro de CuboB:
    bpy.context.scene.sketch_snaps.fade_rest_of_model = True
    bpy.context.scene.sketch_snaps.fade_rest_strength = 0.65
    hierarchy.refresh_scene_attenuation(bpy.context)
    assert bpy.context.scene["blendsketch_edit_active"] is True
    assert bpy.context.scene["blendsketch_edit_group"] == "CuboB"
    assert bpy.context.scene["blendsketch_fade_enabled"] is True
    assert abs(bpy.context.scene["blendsketch_fade_strength"] - 0.65) < 1e-5
    assert grp_sm.get("blendsketch_dimmed") is True
    assert cubo_a.get("blendsketch_dimmed") is True
    assert cubo_b.get("blendsketch_dimmed") is False

    # Verificar `Hide Rest of Model`: oculta `grp_sm` y `cubo_a`, pero MANTIENE VISIBLES la Luz y la Cámara!
    bpy.context.scene.sketch_snaps.hide_rest_of_model = True
    hierarchy.refresh_scene_attenuation(bpy.context)
    assert grp_sm.hide_get() is True
    assert cubo_a.hide_get() is True
    assert cubo_b.hide_get() is False
    assert light_obj.hide_get() is False, "Hide Rest of Model NUNCA debe ocultar luces!"
    assert cam_obj.hide_get() is False, "Hide Rest of Model NUNCA debe ocultar cámaras!"
    bpy.context.scene.sketch_snaps.hide_rest_of_model = False

    # Salir del todo con Esc (2 niveles) -> en raíz, intentar seleccionar `cubo_a` promueve automáticamente a `GrupoPadre`!
    hierarchy.exit_sketch_context(bpy.context)
    hierarchy.exit_sketch_context(bpy.context)
    assert hierarchy.get_editing_context_object(bpy.context) is None
    assert bpy.context.scene["blendsketch_edit_active"] is False
    assert "blendsketch_dimmed" not in grp_sm

    for o in list(bpy.context.selected_objects):
        o.select_set(False)
    cubo_a.select_set(True)
    bpy.context.view_layer.objects.active = cubo_a
    hierarchy.normalize_sketch_hierarchy_selection(bpy.context)
    assert cubo_a.select_get() is False, "CuboA hijo no debe quedar seleccionado individualmente fuera de GrupoPadre"
    assert parent_grp.select_get() is True and bpy.context.view_layer.objects.active == parent_grp

    # Y `resolve_selectable_child_group(cubo_a, None)` devuelve `GrupoPadre` (1er doble clic entra a GrupoPadre, 2do a CuboA!)
    lvl1 = hierarchy.resolve_selectable_child_group(cubo_a, None)
    assert lvl1 == parent_grp
    hierarchy.enter_sketch_context(bpy.context, lvl1)
    assert hierarchy.get_editing_context_object(bpy.context) == parent_grp
    lvl2 = hierarchy.resolve_selectable_child_group(cubo_a, parent_grp)
    assert lvl2 == cubo_a
    hierarchy.exit_sketch_context(bpy.context)

    print("=== [TEST 4] C1 & C2: Sketch Axes (3 Clics), Protractor (1:12 / 30°), Tape Resize y Unidades VCB Globales ===")
    # 4A. Parser universal de unidades VCB (`m`, `cm`, `mm`, `'`, `"`, fracciones) y ángulos/pendientes
    assert abs(modal_tools.parse_vcb_length_meters("150cm") - 1.5) < 1e-9
    assert abs(modal_tools.parse_vcb_length_meters("800mm") - 0.8) < 1e-9
    assert abs(modal_tools.parse_vcb_length_meters("2.5m") - 2.5) < 1e-9
    assert abs(modal_tools.parse_vcb_length_meters("5'") - (5.0 * 0.3048)) < 1e-9
    assert abs(modal_tools.parse_vcb_length_meters("5' 6\"") - (5.0 * 0.3048 + 6.0 * 0.0254)) < 1e-9
    assert abs(modal_tools.parse_vcb_length_meters("3-1/2\"") - (3.5 * 0.0254)) < 1e-9
    assert abs(modal_tools.parse_vcb_angle_or_slope_rad("30") - math.radians(30.0)) < 1e-9
    assert abs(modal_tools.parse_vcb_angle_or_slope_rad("1:12") - math.atan2(1.0, 12.0)) < 1e-9
    assert abs(modal_tools.parse_vcb_angle_or_slope_rad("25%") - math.atan(0.25)) < 1e-9

    # 4B. Sketch Axes rotados a 36.87° (vector 3,4,0) + Protractor 1:12 + Tape Resize (2.0 m -> 500cm = 5.0 m, factor 2.5x)
    grp_ax, cid_ax = hierarchy.get_or_create_sketch_object(bpy.context, origin_hint=Vector((30.0, 0.0, 0.0)))
    hierarchy.KERNEL.add_polyline(cid_ax, [[0, 0, 0], [2, 0, 0], [2, 1, 0], [0, 1, 0]], True)
    hierarchy.sync_rust_to_blender_mesh(grp_ax, cid_ax)

    assert bpy.ops.sketch_mode.set_axes(
        origin=(30.0, 0.0, 0.0),
        x_dir=(0.6, 0.8, 0.0),
        y_dir=(-0.8, 0.6, 0.0),
    ) == {'FINISHED'}
    ow, xw, yw, zw, is_cust = hierarchy.get_working_axes_world(bpy.context)
    assert is_cust and (xw - Vector((0.6, 0.8, 0.0))).length < 1e-5 and (zw - Vector((0.0, 0.0, 1.0))).length < 1e-5

    # Crear Línea Guía con pendiente 1:12 usando `sketch_mode.protractor_guide`
    gl_before = hierarchy.KERNEL.guide_counts(cid_ax)[0]
    assert bpy.ops.sketch_mode.protractor_guide(
        center=(30.0, 0.0, 0.0),
        normal=(0.0, 0.0, 1.0),
        ref_dir=(1.0, 0.0, 0.0),
        angle_expression="1:12",
    ) == {'FINISHED'}
    assert hierarchy.KERNEL.guide_counts(cid_ax)[0] == gl_before + 1

    # Reescalar el grupo midiendo 2.0 m -> "500cm" (5.0 m -> factor 2.5x): el rectángulo 2x1 pasa a medir 5.0 x 2.5 m exactos!
    assert bpy.ops.sketch_mode.resize_group_by_tape(
        measured_length=2.0,
        target_expression="500cm",
    ) == {'FINISHED'}
    b_scaled = hierarchy.KERNEL.graph_bounds(cid_ax)
    assert b_scaled is not None
    assert abs((b_scaled[1][0] - b_scaled[0][0]) - 5.0) < 1e-6
    assert abs((b_scaled[1][1] - b_scaled[0][1]) - 2.5) < 1e-6

    # Restablecer ejes vuelve a X=(1,0,0), Y=(0,1,0)
    assert bpy.ops.sketch_mode.reset_axes() == {'FINISHED'}
    _, xw_rst, _, _, is_cust_rst = hierarchy.get_working_axes_world(bpy.context)
    assert not is_cust_rst and (xw_rst - Vector((1.0, 0.0, 0.0))).length < 1e-6

    blender_addon.unregister()
    print("=== ALL V1.4.0 PENCIL-ON-SOFT + NESTED GROUPS + RENDER DIMMING + SKETCH AXES + PROTRACTOR + TAPE RESIZE + VCB UNITS PASSED! ===")


if __name__ == "__main__":
    main()
