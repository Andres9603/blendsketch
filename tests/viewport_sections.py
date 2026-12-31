"""Prueba de cortes de fase R en un perfil temporal de Blender 5.2. Requiere los dos ZIP."""
from pathlib import Path
import os
import sys
import json
import hashlib

def launch():
    import argparse
    import subprocess
    import tempfile
    import tomllib
    from zipfile import ZipFile
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path)
    parser.add_argument("addon", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cad-only", action="store_true")
    parser.add_argument("--unique", action="store_true")
    parser.add_argument("--reverse-names", action="store_true")
    args = parser.parse_args()
    for name in ('output','addon','engine'):
        setattr(args, name, Path(os.path.abspath(getattr(args, name))))
    blender = os.environ.get("BLENDER_EXE", r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe")
    packages = [args.addon] if args.cad_only else [args.addon, args.engine]
    info = {}
    for p in packages:
        with ZipFile(p) as z:
            manifest = tomllib.loads(z.read("blender_manifest.toml").decode())
            info[manifest["id"]] = [manifest["version"],hashlib.sha256(p.read_bytes()).hexdigest()]
    assert set(info) == ({"sketch_mode_core"} if args.cad_only else {"sketch_engine","sketch_mode_core"})
    args.output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="bs-phase-r-") as tmp:
        env = dict(os.environ, BLENDER_USER_RESOURCES=tmp, BS_R_OUT=str(args.output.resolve()),
                   BS_R_INPUT=json.dumps(info), BS_UNIQUE=str(int(args.unique)),
                   BS_REVERSE=str(int(args.reverse_names)))
        for folder in ("config", "scripts", "datafiles", "extensions"):
            path = Path(tmp) / folder
            path.mkdir()
            env["BLENDER_USER_"+folder.upper()] = str(path)
        def run(*args):
            result = subprocess.run([blender, "--offline-mode", "--python-exit-code", "1", *args],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=150)
            log = result.stdout.decode("utf8", "replace")
            print(log,flush=True)
            result.check_returncode()
            if "Traceback (most recent call last)" in log or "ERROR Python script" in log:
                raise RuntimeError("Error de Blender")
            return log
        run("--background", "--factory-startup", "--python-expr", """
import bpy, os, sys
from pathlib import Path
repo=next(r for r in bpy.context.preferences.extensions.repos if r.module=='user_default')
for path in (repo.directory, bpy.utils.user_resource('CONFIG')):
    assert Path(path).resolve().is_relative_to(Path(os.environ['BLENDER_USER_RESOURCES']).resolve())
for p in sys.argv[sys.argv.index('--')+1:]:
    assert bpy.ops.extensions.package_install_files(filepath=p,repo=repo.module,enable_on_install=True)=={'FINISHED'}
import json
for item in json.loads(os.environ["BS_R_INPUT"]):
    assert "bl_ext.user_default."+item in bpy.context.preferences.addons, item
bpy.context.preferences.view.show_splash=False
bpy.ops.wm.save_userpref()
""", "--", *(str(p.resolve()) for p in packages))
        log = run("--enable-event-simulate","-p","40",os.getenv("BS_QA_Y", "910"),"1160",os.getenv("BS_QA_HEIGHT","610"),"--python",str(Path(__file__).resolve()))
        if "PHASE R PASS" not in log:
            raise RuntimeError("Prueba incompleta")

if "bpy" not in sys.modules:
    if __name__ == "__main__":
        launch()
    sys.exit(0)

import bpy
import traceback
from mathutils import Euler, Vector, Matrix
from bl_ext.user_default.sketch_mode_core import hierarchy as h
from bl_ext.user_default.sketch_mode_core.operators.sections import create_section_plane_object

out = Path(os.environ["BS_R_OUT"])
packages = json.loads(os.environ["BS_R_INPUT"])
unique = bool(int(os.environ["BS_UNIQUE"]))
reverse = bool(int(os.environ["BS_REVERSE"]))
ctx = bpy.context
w = ctx.window_manager.windows[0]
area = next(a for a in w.screen.areas if a.type == "VIEW_3D")
region = next(r for r in area.regions if r.type=="WINDOW")
s = area.spaces.active
rv = s.region_3d
overlay = s.overlay
k = h.KERNEL
frames = []
modes = ["WORKBENCH","SKETCH_ENGINE"] if "sketch_engine" in packages else ["WORKBENCH"]


def run_scene():
    assert not bpy.data.filepath and bpy.app.version[:2]==(5,2)
    for item in packages:
        assert "bl_ext.user_default."+item in ctx.preferences.addons
    bpy.ops.object.select_all(action="DESELECT")
    for obj in ctx.scene.objects:
        obj.hide_set(True)
    overlay.show_floor=overlay.show_axis_x=overlay.show_axis_y=overlay.show_axis_z=False
    overlay.show_cursor=False
    overlay.show_overlays=True
    overlay.show_wireframes=False
    s.shading.type='SOLID'
    rv.view_perspective="ORTHO"
    rv.view_rotation=Euler((1.18,0,.32)).to_quaternion()
    rv.view_distance=7.6
    rv.view_location=(0,0,1)
    snaps=ctx.scene.sketch_snaps
    snaps.enable_section_cuts=True
    snaps.show_section_planes=False
    snaps.hide_rest_of_model=False
    snaps.fade_rest_of_model=True
    root=h.create_sketch_group_object(ctx,"Assembly",k.create_context())
    cid=k.create_context()
    k.add_polyline(cid,[[-1,-1,0],[1,-1,0],[1,1,0],[-1,1,0]],True)
    k.push_pull(cid,1,2.)
    a=h.create_sketch_group_object(ctx,"Z_left" if reverse else "A_left",cid,
                                   parent_obj=root,local_offset=Vector((-1.7,0,0)))
    b=h.make_component_instance(ctx,a,world_matrix=Matrix.Translation((1.7,0,0)))
    b.name="A_right" if reverse else "Z_right"
    ctx.view_layer.update()
    assert a.data==b.data and h.ensure_sketch_context(b)==cid
    if unique:
        h.make_object_unique(b)
    pair=[a,b]
    initial=[bytes(k.serialize_context(h.ensure_sketch_context(o))) for o in pair]
    raw=[o.data['sketch_blob'] for o in pair]
    assert initial[0]==initial[1]
    def toggle():
        assert bpy.ops.sketch_mode.visibility_action(action='TOGGLE_HIDE_REST')=={'FINISHED'}

    def record(step):
        ctx.view_layer.update()
        area.tag_redraw()
        yield
        yield
        assert (a.data==b.data) == (not unique)
        assert (h.ensure_sketch_context(a)==h.ensure_sketch_context(b)) == (not unique)
        active=h.get_editing_context_object(ctx)
        expected_shared = {
            "base": 2., "left": .65, "both": .65, "parent": .65, "edit_a": .65,
            "isolate_a": .65, "edit_b": 1.4, "isolate_b": 1.4, "xray_b": 1.4,
            "xray_both": 1.4, "right": 1.4, "restored": 2.,
        }[step]
        entries=[]
        for i,o in enumerate(pair):
            context_id=h.ensure_sketch_context(o)
            assert bytes(k.serialize_context(context_id))==initial[i]
            assert o.data['sketch_blob']==raw[i]
            planes=h.get_local_clip_planes_for_object(o)
            # Independent reference from the original graph for this object's scope only.
            verts=k.export_mesh_ex(context_id,planes or None)[0]
            ref=round(max(verts[2::3]),4)
            actual=round(max(v.co.z for v in o.data.vertices),4)
            visible=bool(o.visible_get())
            expected = ref if unique else expected_shared
            assert abs(actual - expected) < 1.e-4, (step, o.name, actual, expected)
            drawn = h.displayed_clip_planes(o)
            wires, cuts = k.export_cad_wires_clipped(context_id, drawn)
            assert abs(max(p[2] for p in wires) - actual) < 1.e-4
            assert bool(cuts) == (expected < 2.)
            if not unique and active in pair:
                assert abs(max(v.co.z for v in active.data.vertices) - expected_shared) < 1.e-4
            if unique or step in ("base", "restored"):
                assert h.section_conflict_source(o) is None
            elif step in ("both", "parent", "edit_a", "edit_b", "xray_both"):
                assert h.section_conflict_source(o) == (b.name if active == b else a.name)
            if snaps.hide_rest_of_model and active in pair:
                assert visible == (o==active)
            else:
                assert visible
            entries.append(dict(name=o.name,visible=visible,dimmed=bool(o.get("blendsketch_dimmed")),
                                planes=len(planes),reference_z=ref,mesh_z=actual,source=h.section_conflict_source(o),
                                clipped=bool(o.get("blendsketch_section_clipped"))))
        label=mode.lower()+"_"+step
        frames.append(dict(frame=label,mode=mode,step=step,active=active.name if active else None,
                           isolated=snaps.hide_rest_of_model,xray=s.shading.show_xray,objects=entries))
        print(label,[(e["reference_z"],e["mesh_z"],e["visible"]) for e in entries],flush=True)
        assert bpy.ops.screen.screenshot_area(filepath=str(out/(label+".png")))=={'FINISHED'}

    def plane(obj,z):
        return create_section_plane_object(ctx,Vector((obj.matrix_world.translation.x,0,z)),
                                           Vector((0,0,-1)),half_size=1.25,parent_group=obj)

    for mode in modes:
        if len(modes)>1:
            s.shading.sketch_engine_mode=mode
        yield from record("base")
        pa=plane(a,.65)
        yield from record("left")
        pb=plane(b,1.4)
        yield from record("both")
        assert h.enter_sketch_context(ctx,root)
        yield from record("parent")
        assert h.enter_sketch_context(ctx,a)
        yield from record("edit_a")
        toggle()
        yield from record("isolate_a")
        toggle()
        assert h.exit_sketch_context(ctx)
        assert h.enter_sketch_context(ctx,b)
        yield from record("edit_b")
        toggle()
        yield from record("isolate_b")
        s.shading.show_xray=True
        yield from record("xray_b")
        toggle()
        yield from record("xray_both")
        s.shading.show_xray=False
        assert h.exit_sketch_context(ctx)
        assert h.exit_sketch_context(ctx)
        bpy.ops.object.select_all(action="DESELECT")
        pa["section_active"]=False
        pa.update_tag()
        yield from record("right")
        for sec in (pa,pb):
            bpy.data.objects.remove(sec,do_unlink=True)
        yield from record("restored")
        assert not any(o.get("blendsketch_section_clipped") for o in pair)
        assert len(a.data.vertices)==len(b.data.vertices)==8
    data=dict(blender=bpy.app.version_string,packages=packages,unique=unique,reverse_names=reverse,
              graph_sha256=hashlib.sha256(initial[0]).hexdigest(),frames=frames)
    (out/"result.json").write_text(json.dumps(data,indent=2),encoding="utf8")

steps=run_scene()
def tick():
    try:
        with ctx.temp_override(window=w,area=area,region=region):
            next(steps)
            area.tag_redraw()
        return .36
    except StopIteration:
        print("PHASE R PASS",flush=True)
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()

bpy.app.timers.register(tick,first_interval=1.2)
