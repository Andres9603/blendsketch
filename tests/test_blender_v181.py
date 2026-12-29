"""Contrato de los operadores, estado modal y caché del inspector."""
import ast
import builtins
from collections import Counter
from importlib import import_module
from pathlib import Path
from statistics import median
from struct import pack
import symtable
import sys
from time import perf_counter_ns
from types import SimpleNamespace

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_addon as addon
from blender_addon import hierarchy as h, modal_tools as api, viewport_overlay
from blender_addon.operators import extrude, snap

kernel = h.KERNEL


def used_globals(scope):
    for symbol in scope.get_symbols():
        if symbol.is_global() and symbol.is_referenced():
            yield symbol.get_name()
    for child in scope.get_children():
        yield from used_globals(child)


def check_modules():
    """Detectar nombres sin importar incluso en ramas modales que no se ejecutan en background."""
    sources = sorted((ROOT / "blender_addon").rglob("*.py"))
    exports = {}
    for path in sources:
        text = path.read_text("utf8")
        tree = ast.parse(text, str(path))
        for scope in [tree] + [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
            names = Counter(n.name for n in scope.body
                            if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)))
            assert not (duplicates := [n for n in names if names[n] > 1]), (path, duplicates)
        if path.parent.name != "operators" or path.stem == "__init__":
            continue
        module = import_module("blender_addon.operators." + path.stem)
        globals_in_use = set(used_globals(symtable.symtable(text, str(path), "exec")))
        missing = globals_in_use.difference(vars(module), vars(builtins), {"__class__"})
        assert not missing, (path, missing)
        if hasattr(module, "KERNEL"):
            assert module.KERNEL is kernel
        if hasattr(module, "OVERLAY_STATE"):
            assert module.OVERLAY_STATE is viewport_overlay.OVERLAY_STATE
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                continue
            assert node.name not in exports, (node.name, exports.get(node.name), path)
            exports[node.name] = path
            value = getattr(module, node.name)
            assert getattr(api, node.name) is value, node.name
            if isinstance(node, ast.ClassDef) and issubclass(value, (bpy.types.Operator, bpy.types.Menu)):
                assert addon.CLASSES.count(value) == 1, node.name
    assert len(addon.CLASSES) == len(set(addon.CLASSES))
    print(f"AST y registro OK · {len(sources)} archivos · {len(exports)} clases y funciones")


def check_live_reference():
    obj = SimpleNamespace(mode='VECTOR', typed_buffer="", locked_axis=0, last_mouse=(0, 0),
                          _refresh=lambda *args: None, custom_dir_world=None)
    event = SimpleNamespace(type="DOWN_ARROW", value="PRESS", ctrl=False, alt=False,
                            oskey=False, shift=False)
    ctx = SimpleNamespace(area=None)
    previous = snap._LAST_TOUCHED_EDGE_DIR
    try:
        for direction in ((0, 1, 0), (1, 0, 0)):
            snap._update_hover_pins_from_snap(SimpleNamespace(
                valid=True, has_edge_dir=True, snap_kind="ON_EDGE",
                edge_p1=(0, 0, 0), edge_p2=direction, has_curve_center=False))
            assert api._LAST_TOUCHED_EDGE_DIR == Vector(direction)
            assert extrude.SKETCH_OT_multi_push_pull.modal(obj, ctx, event) == {'RUNNING_MODAL'}
            assert obj.locked_axis == 4 and obj.custom_dir_world == Vector(direction)
            extrude.SKETCH_OT_multi_push_pull.modal(obj, ctx, event)
            assert obj.locked_axis == 0 and obj.custom_dir_world is None
    finally:
        snap._LAST_TOUCHED_EDGE_DIR = previous
    print("Push/Pull vectorial sigue dos direcciones sucesivas y libera el bloqueo")


def check_old_formats():
    # Dos vértices y una arista SOFT. Construir el formato antiguo sin usar el escritor actual.
    for version in (5, 6):
        data = bytearray(pack("<4sIQ", f"SKM{version}".encode(), version, 2))
        data += pack("<Q3dQ3d", 10, 1., 2., 3., 11, 5., 2., 3.)
        data += pack("<QQQQi?Q??", 1, 7, 10, 11, 1, True, 0, False, False)
        data += pack("<QQQ", 0, 0, 1)  # caras, huecos, una guía
        data += pack("<6d", 0., 0., 0., 0., 0., 1.)
        data += pack("<Q3d?", 1, 2., 3., 4., False)
        if version == 6:
            data += pack("<QQQ", 0, 1, 10)  # sin caras invertidas y un vértice fijado
        data += pack("<6Q", 1, 10, 11, 7, 12, 8)
        cid = kernel.deserialize_context(bytes(data))
        assert kernel.context_stats(cid) == (2, 1, 0)
        assert kernel.guide_counts(cid) == (1, 1)
        assert kernel.export_mesh(cid)[2] == [1]
        assert kernel.graph_bounds(cid) == ([1., 2., 3.], [5., 2., 3.])
        current = bytes(kernel.serialize_context(cid))
        assert current.startswith(b"SKM8") and kernel.context_stats(kernel.deserialize_context(current)) == (2, 1, 0)
    print("SKM5 y SKM6 sintéticos con guías y arista SOFT OK")


def check_skm8():
    blob = (ROOT / "tests/fixtures/v180.skm8").read_bytes()
    cid = kernel.deserialize_context(blob)
    assert kernel.get_face_material(cid, 1) == 3 and kernel.guide_counts(cid) == (1, 1)
    assert bytes(kernel.serialize_context(cid)) == blob
    for broken in (blob[:8], blob[:4] + (9).to_bytes(4, "little") + blob[8:], blob[:-1]):
        try:
            kernel.deserialize_context(broken)
        except ValueError:
            continue
        raise AssertionError("Se aceptó una versión inválida o un blob truncado")
    print("SKM8 de v1.8.0 idéntico byte a byte y controles negativos OK")


def check_undo_and_scale():
    ctx = bpy.context
    cid = kernel.create_context()
    kernel.add_polyline(cid, [[0,0,0],[2,0,0],[2,3,0],[0,3,0]], True)
    group = h.create_sketch_group_object(ctx, "Volumen", cid)
    assert api.get_group_solid_summary(group) == (False, 0., 4)
    bpy.ops.ed.undo_push(message="Plano")
    kernel.push_pull(cid, 1, 2., False)
    h.sync_rust_to_blender_mesh(group, cid)
    assert api.get_group_solid_summary(group) == (True, 12., 0)
    bpy.ops.ed.undo_push(message="Sólido")
    assert bpy.ops.ed.undo() == {'FINISHED'}
    assert api.get_group_solid_summary(bpy.data.objects["Volumen"]) == (False, 0., 4)
    assert bpy.ops.ed.redo() == {'FINISHED'}
    group = bpy.data.objects["Volumen"]
    assert api.get_group_solid_summary(group) == (True, 12., 0)
    other = group.copy()
    ctx.collection.objects.link(other)
    other.scale.x = -2.
    assert api.get_group_solid_summary(other) == (True, 24., 0)
    assert api.get_group_solid_summary(group) == (True, 12., 0)
    print("Volumen local, instancias, escala, Undo y Redo OK")


def measure_cached_queries():
    cid = kernel.text_context("Baño 08", .2, .02, "XZ", True)
    times = []
    for _ in range(20):
        start = perf_counter_ns()
        result = kernel.solid_info(cid)
        times.append((perf_counter_ns() - start) / 1e6)
        assert result[0] and result[2] == 0
    print(f"solid_info · {kernel.context_stats(cid)} · primera {times[0]:.3f} ms · mediana de 20 {median(times):.6f} ms")


addon.register()
try:
    check_modules()
    check_live_reference()
    check_old_formats()
    check_skm8()
    check_undo_and_scale()
    measure_cached_queries()
finally:
    addon.unregister()
print("V1.8.1 PASSED")
