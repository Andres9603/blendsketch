"""J6: external Python, compiled CAD kernel and simulated RNA mesh writes. Never starts Blender."""
import ast
import math
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from struct import pack
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
ADDON = ROOT / "blender_addon"
sys.path.insert(0, str(ADDON))
import sketch_core

kernel = sketch_core.SketchKernel()
IDENTITY = [float(i % 5 == 0) for i in range(16)]


def legacy():
    # Reuse the fixture checks without importing the test runner or any bpy code.
    tree = ast.parse((ROOT / "tests/test_blender_v181.py").read_text("utf8"))
    checks = [n for n in tree.body if isinstance(n, ast.FunctionDef)
              and n.name in {"check_old_formats", "check_skm8"}]
    ns = dict(kernel=kernel, ROOT=ROOT, pack=pack)
    exec(compile(ast.Module(checks, type_ignores=[]), "fixtures", "exec"), ns)
    ns["check_old_formats"]()
    ns["check_skm8"]()
    cid = kernel.deserialize_context((ROOT / "tests/fixtures/v150.skm7").read_bytes())
    assert kernel.context_stats(cid) == (8, 7, 1) and kernel.guide_counts(cid) == (1, 1)
    blob = bytes(kernel.serialize_context(cid))
    assert blob.startswith(b"SKM8") and bytes(kernel.serialize_context(kernel.deserialize_context(blob))) == blob


def prism(segments):
    c = kernel.create_context()
    kernel.add_polyline(c, [[0,0,0], [2,0,0], [2,2,0], [0,2,0]], True)
    kernel.push_pull(c, 1, 2., False)
    kernel.select_all(c, True)
    faces, edges = kernel.get_selection_snapshot(c)
    for index, fid in enumerate(faces, 1):
        kernel.paint_faces(c, fid, index)
    kernel.add_dimension(c, [0,0,0], [2,0,0], [0,-1,0])
    kernel.restore_selection_snapshot(c, [], [edges[0]], [])
    before = bytes(kernel.serialize_context(c))
    assert kernel.bevel_edges(c, IDENTITY, .1, segments, True)
    assert bytes(kernel.serialize_context(c)) == before
    kernel.bevel_edges(c, IDENTITY, .1, segments, False)
    assert kernel.solid_info(c)[0] and kernel.context_stats(c)[2] == 6 + segments
    assert set(kernel.export_mesh_ex(c, None)[6]) == set(range(1,7))
    kernel.select_all(c, True)
    sel = kernel.get_selection_snapshot(c)
    kernel.reverse_faces(c, sel[0][:2])
    assert kernel.recalculate_normals(c) == (2,1,0,0)
    assert kernel.get_selection_snapshot(c) == sel
    assert len(kernel.export_dimensions(c)) == 1
    return c


def segment_range():
    seed = kernel.create_context()
    kernel.add_polyline(seed, [[0,0,0],[2,0,0],[2,2,0],[0,2,0]], True)
    kernel.push_pull(seed, 1, 2., False)
    kernel.select_all(seed, True)
    edge = kernel.get_selection_snapshot(seed)[1][0]
    source = bytes(kernel.serialize_context(seed))
    for n in range(1, 65):
        cid = kernel.deserialize_context(source)
        kernel.restore_selection_snapshot(cid, [], [edge], [])
        preview = kernel.bevel_edges(cid, IDENTITY, .02, n, True)
        assert len(preview) == 6*n + 2 and bytes(kernel.serialize_context(cid)) == source
        kernel.bevel_edges(cid, IDENTITY, .02, n, False)
        assert kernel.context_stats(cid)[2] == 6 + n and kernel.solid_info(cid)[0]
    print("PASS 2cm preview and commit, segments 1 through 64")


def overlays(cid):
    raw = bytes(kernel.serialize_context(cid))
    sel = kernel.get_selection_snapshot(cid)
    rev = kernel.context_revision(cid)
    assert kernel.export_selection_overlay(cid) == kernel.export_selection_overlay(cid, [])
    assert kernel.export_hidden_soft_wires(cid) == kernel.export_hidden_soft_wires(cid, [])
    for height in (.65, 1.4):
        clips = [([0,0,height],[0,0,-1]), ([.8,0,0],[1,0,0])]
        mesh = kernel.export_mesh_ex(cid, clips)
        wires, cuts = kernel.export_cad_wires_clipped(cid, clips)
        lines, tris = kernel.export_selection_overlay(cid, clips)
        soft = kernel.export_hidden_soft_wires(cid, clips)
        profile = kernel.profile_edges(cid, [1,1,1], False, clips)
        assert len(mesh[7]) == 2 * len(mesh[3]) and len(mesh[6]) == len(mesh[5])
        assert len(tris) % 3 == 0 and len(lines) % 2 == 0
        positions = [mesh[0][i:i+3] for i in range(0, len(mesh[0]), 3)]
        for points in (positions, wires, cuts, lines, tris, soft, profile):
            assert points and min(p[0] for p in points) >= .8 - 1e-6
            assert max(p[2] for p in points) <= height + 1e-6
        assert math.isclose(min(p[0] for p in soft), .8, abs_tol=1e-6)
        assert math.isclose(max(p[2] for p in tris), height, abs_tol=1e-6)
    beyond = [([0,0,3],[0,0,1])]
    assert kernel.export_selection_overlay(cid, beyond) == ([], [])
    assert not kernel.export_hidden_soft_wires(cid, beyond)
    assert not kernel.export_mesh_ex(cid, beyond)[0]
    assert raw == bytes(kernel.serialize_context(cid))
    assert sel == kernel.get_selection_snapshot(cid) and rev == kernel.context_revision(cid)
    assert bytes(kernel.serialize_context(kernel.deserialize_context(raw))) == raw


def hierarchy():
    # Import the real synchronizer with stubbed Blender dependencies only.
    bpy = SimpleNamespace(data=SimpleNamespace(objects=[]))
    package = ModuleType("test_cad")
    package.sketch_core = sketch_core
    spec = spec_from_file_location("test_cad.hierarchy", ADDON / "hierarchy.py")
    h = module_from_spec(spec)
    with patch.dict(sys.modules, {"bpy": bpy, "test_cad": package,
            "bpy.app.handlers": SimpleNamespace(persistent=lambda f:f),
            "mathutils": SimpleNamespace(Matrix=object, Vector=object)}):
        spec.loader.exec_module(h)
    h.KERNEL = kernel
    h.ensure_sketch_context = lambda obj: obj.data.cid
    h._active_section_planes = lambda: [True] if any(o.clips for o in bpy.data.objects) else []
    h.get_local_clip_planes_for_object = lambda obj, planes: obj.clips
    return h


class Instance(dict):
    def __init__(self, name, mesh, height):
        super().__init__(is_sketch_model=True, name=name)
        self.name, self.data, self.type, self.parent = name, mesh, "MESH", None
        self.clips = [([0.,0.,height],[0.,0.,-1.])]


def make_mesh(cid, users):
    mesh = MagicMock()
    mesh.cid, mesh.users = cid, users
    mesh.as_pointer.return_value = id(mesh)
    return mesh


def shared(cid):
    h = hierarchy()
    data = make_mesh(cid, 2)
    a,b = Instance("Z", data, .65), Instance("A", data, 1.4)
    h.bpy.data.objects = [b,a]
    initial = bytes(kernel.serialize_context(cid))
    def check(edit, expected, conflict=True):
        h.get_editing_context_object = lambda: edit
        h.refresh_all_section_clipped_meshes()
        vertices = data.vertices.foreach_set.call_args.args[1]
        assert math.isclose(max(vertices[2::3]), expected, abs_tol=1e-6)
        for obj in (a,b):
            clips = h.displayed_clip_planes(obj)
            assert bool(h.section_conflict_source(obj)) == conflict
            assert obj["blendsketch_section_clipped"] == bool(clips)
            assert kernel.export_mesh_ex(cid, clips)[0] == vertices
        writes = data.clear_geometry.call_count
        h.refresh_all_section_clipped_meshes()
        assert writes == data.clear_geometry.call_count
        assert bytes(kernel.serialize_context(cid)) == initial
    check(None,.65)
    a.name, b.name = b.name, a.name
    h.bpy.data.objects.reverse()
    check(None,.65)
    check(b,1.4)
    assert h.section_conflict_source(a) == b.name
    assert h._section_clips_for_sync(a) == b.clips
    check(a,.65)
    a.clips = []
    check(a,2.)
    check(None,1.4)
    a.clips = [([5,8,1.4],[0,0,-1])]
    check(None,1.4,False)
    a.clips = b.clips = []
    h._reset_section_cache()
    check(None,2.,False)
    a.clips, b.clips = [([0,0,.65],[0,0,-1])], [([0,0,1.4],[0,0,-1])]
    data.users = 1
    b.data = make_mesh(kernel.clone_context(cid),1)
    h.refresh_all_section_clipped_meshes()
    for obj, z in ((a,.65),(b,1.4)):
        assert not h.section_conflict_source(obj)
        assert math.isclose(max(obj.data.vertices.foreach_set.call_args.args[1][2::3]), z, abs_tol=1e-6)
    print("PASS shared cut order, active group, no cuts, cached writes, restore and independent meshes")


if __name__ == "__main__":
    legacy()
    segment_range()
    for n in (1, 2, 6, 16, 64):
        cid = prism(n)
        if n > 1:
            overlays(cid)
    print("PASS bevel, normals, materials, dimensions, selection and clipped overlay buffers")
    shared(cid)
