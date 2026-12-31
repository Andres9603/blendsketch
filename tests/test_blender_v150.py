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
from blender_addon import hierarchy, modal_tools, tools_toolbar, viewport_overlay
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

    print("=== [TEST 1] Regresión v1.5.0 (28 herramientas + 100 clases + grupo desplegable Push/Pull limpio) ===")
    blender_addon.register()
    assert len(blender_addon.TOOLS) == 28, f"Esperaba 28 herramientas, obtuvo {len(blender_addon.TOOLS)}"
    assert len(blender_addon.CLASSES) == 100, f"Esperaba 100 clases, obtuvo {len(blender_addon.CLASSES)}"

    # Verificar en la estructura interna de la barra T que el grupo desplegable Push/Pull contiene EXACTAMENTE las 4 variantes
    # y NO absorbió a `follow_me_tool` ni a `flip_tool`!
    t_cls = ToolSelectPanelHelper._tool_class_from_space_type('VIEW_3D')
    obj_tools = t_cls._tools['OBJECT']
    pp_group = None
    top_ids = []
    for item in obj_tools:
        if item is None:
            continue
        if isinstance(item, ToolDef):
            top_ids.append(item.idname)
        elif isinstance(item, tuple):
            sub_ids = [sub.idname for sub in item if isinstance(sub, ToolDef)]
            if "sketch_mode.push_pull_tool" in sub_ids:
                pp_group = sub_ids

    assert pp_group == [
        "sketch_mode.push_pull_tool",
        "sketch_mode.push_pull_normals_tool",
        "sketch_mode.push_pull_individual_tool",
        "sketch_mode.push_pull_vector_tool",
    ], f"Grupo Push/Pull inesperado: {pp_group}"
    assert "sketch_mode.follow_me_tool" in top_ids, "Follow Me debe seguir en nivel superior de la barra T"
    assert "sketch_mode.flip_tool" in top_ids, "Sketch Flip 3D debe estar en nivel superior de la barra T"

    # Verificar que todas las 28 WorkSpaceTools tienen `draw_cursor` y clave de icono en `TOOL_ID_TO_CURSOR_KEY`
    for tool_cls, _kw in blender_addon.TOOLS:
        assert getattr(tool_cls, "draw_cursor", None) is viewport_overlay.draw_sketch_workspace_tool_cursor
        assert tool_cls.bl_idname in viewport_overlay.TOOL_ID_TO_CURSOR_KEY, f"Falta icono cursor para {tool_cls.bl_idname}"

    print("=== [TEST 2] Multi-Push/Pull en Blender: NORMALS (Offset Even), INDIVIDUAL y VECTOR + sync Mesh ===")
    grp_a, cid_a = hierarchy.get_or_create_sketch_object(bpy.context)
    hierarchy.KERNEL.add_polyline(cid_a, [[0, 0, 0], [2, 0, 0], [2, 2, 0], [0, 2, 0]], True)
    fids = [
        hierarchy.KERNEL.pick_face(cid_a, [1.0, 1.0, 5.0], [0.0, 0.0, -1.0], modal_tools._mat4_to_cols_array(Matrix.Identity(4))).face_id
    ]
    hierarchy.KERNEL.push_pull(cid_a, int(fids[0]), 2.0, False)
    hierarchy.sync_rust_to_blender_mesh(grp_a, cid_a)
    assert grp_a.data.validate() is False

    # Seleccionar Techo (+Z) y Frente (-Y) del cubo y extruir por Normales +0.5m con Offset Even
    ident = modal_tools._mat4_to_cols_array(Matrix.Identity(4))
    p_top = hierarchy.KERNEL.pick_face(cid_a, [1.0, 1.0, 5.0], [0.0, 0.0, -1.0], ident)
    p_front = hierarchy.KERNEL.pick_face(cid_a, [1.0, -5.0, 1.0], [0.0, 1.0, 0.0], ident)
    assert p_top is not None and p_front is not None
    hierarchy.KERNEL.select_at_click(cid_a, "FACE", int(p_top.face_id), 1, False)
    hierarchy.KERNEL.select_at_click(cid_a, "FACE", int(p_front.face_id), 1, True)

    prev_t, prev_s, prev_b = hierarchy.KERNEL.preview_multi_push_pull(cid_a, "NORMALS", 0.5, int(p_top.face_id), 1.0, None, True, True)
    assert len(prev_t) >= 8 and len(prev_s) >= 8 and len(prev_b) >= 8

    res_n = bpy.ops.sketch_mode.multi_push_pull(mode='NORMALS', distance=0.5, offset_even=True, keep_original=False)
    assert res_n == {'FINISHED'}
    assert grp_a.data.validate() is False
    is_sol, vol_m3, _nm = modal_tools.get_group_solid_summary(grp_a)
    # Volumen exacto de 2.0 * 2.5 * 2.5 = 12.5 m³!
    assert is_sol and abs(vol_m3 - 12.5) < 1e-4, f"Esperaba sólido estanco de 12.5 m³, obtuvo ({is_sol}, {vol_m3})"

    # Dividir el techo y probar INDIVIDUAL (+1.0m) -> 2 pilares independientes válidos
    hierarchy.KERNEL.add_segment(cid_a, [1.0, -0.5, 2.5], [1.0, 2.0, 2.5])
    hierarchy.sync_rust_to_blender_mesh(grp_a, cid_a)
    pt1 = hierarchy.KERNEL.pick_face(cid_a, [0.5, 0.5, 6.0], [0.0, 0.0, -1.0], ident)
    pt2 = hierarchy.KERNEL.pick_face(cid_a, [1.5, 0.5, 6.0], [0.0, 0.0, -1.0], ident)
    hierarchy.KERNEL.select_at_click(cid_a, "FACE", int(pt1.face_id), 1, False)
    hierarchy.KERNEL.select_at_click(cid_a, "FACE", int(pt2.face_id), 1, True)
    res_i = bpy.ops.sketch_mode.multi_push_pull(mode='INDIVIDUAL', distance=1.0, keep_original=False)
    assert res_i == {'FINISHED'}
    assert grp_a.data.validate() is False

    # Probar VECTOR sobre una de las tapas superiores desplazando en dirección diagonal
    pt_hi = hierarchy.KERNEL.pick_face(cid_a, [0.5, 0.5, 8.0], [0.0, 0.0, -1.0], ident)
    hierarchy.KERNEL.select_at_click(cid_a, "FACE", int(pt_hi.face_id), 1, False)
    cnt_v = hierarchy.KERNEL.apply_multi_push_pull(cid_a, "VECTOR", math.sqrt(2.0), int(pt_hi.face_id), 1.0, [1.0, 0.0, 1.0], False, False, True)
    hierarchy.sync_rust_to_blender_mesh(grp_a, cid_a)
    assert cnt_v == 1 and grp_a.data.validate() is False

    print("=== [TEST 3] Sketch Flip 3D Moderno: Ensamble Multi-Grupo, 3 Planos R/G/B, Copia Simétrica (+) y Determinante +1 ===")
    hierarchy.exit_all_sketch_contexts(bpy.context)
    grp_b, cid_b = hierarchy.get_or_create_sketch_object(bpy.context, origin_hint=Vector((5.0, 0.0, 0.0)))
    hierarchy.KERNEL.add_polyline(cid_b, [[0, 0, 0], [1, 0, 0], [1, 2, 0], [0, 2, 0]], True)
    pb0 = hierarchy.KERNEL.pick_face(cid_b, [5.5, 1.0, 3.0], [0.0, 0.0, -1.0], modal_tools._mat4_to_cols_array(hierarchy.get_effective_world_matrix(grp_b)))
    hierarchy.KERNEL.push_pull(cid_b, int(pb0.face_id), 1.0, False)
    hierarchy.sync_rust_to_blender_mesh(grp_b, cid_b)
    hierarchy.exit_all_sketch_contexts(bpy.context)

    # Seleccionar ambos grupos raíz `grp_a` y `grp_b` y verificar `resolve_flip_assembly` + 3 planos R/G/B
    for o in list(bpy.context.selected_objects):
        o.select_set(False)
    grp_a.select_set(True)
    grp_b.select_set(True)
    bpy.context.view_layer.objects.active = grp_a

    f_mode, f_grps, _eo, _fcid, _uw, f_mat, bmin_f, bmax_f, _sig = modal_tools.resolve_flip_assembly(bpy.context, use_global_axes=True)
    assert f_mode == "GROUPS" and len(f_grps) == 2, f"Esperaba ensamble de 2 grupos, obtuvo ({f_mode}, {f_grps})"
    tris_b, lines_b = modal_tools._render_flip_planes_batches(
        f_mode, f_grps, None, 0, True, f_mat, bmin_f, bmax_f, [0.0, 0.0, 0.0], 0, True
    )
    assert len(tris_b) == 3, f"Deben generarse exactamente los 3 planos de color R/G/B, obtuvo {len(tris_b)}"
    assert len(lines_b) >= 10, "Deben generarse bordes, cruces, flechas dobles 3D y alambre reflejado"

    # Ejecutar Copia Simétrica (+) del ensamble de 2 grupos sobre X -> deben existir 4 SketchGroups con determinante > 0!
    before_grps = [o for o in bpy.data.objects if hierarchy.is_sketch_group(o)]
    res_flip = bpy.ops.sketch_mode.flip_planes(axis='X', copy_mode=True, use_global_axes=True, plane_offset=0.0)
    assert res_flip == {'FINISHED'}
    after_grps = [o for o in bpy.data.objects if hierarchy.is_sketch_group(o)]
    assert len(after_grps) == len(before_grps) + 2, f"Esperaba +2 grupos copiados simétricos, obtuvo {len(after_grps)}"
    for g in after_grps:
        det = g.matrix_world.to_3x3().determinant()
        assert det > 0.5, f"El grupo '{g.name}' quedó con escala negativa (det={det}) en vez de reflejar limpio en f64!"
        assert g.data.validate() is False

    blender_addon.unregister()
    print("=== ALL V1.5.0 CURSOR ICONS + MODERN FLIP 3D + MULTI-PUSH/PULL TESTS PASSED! ===")


if __name__ == "__main__":
    main()
