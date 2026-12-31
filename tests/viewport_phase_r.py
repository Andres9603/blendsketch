"""Prueba de fase R en un perfil temporal de Blender 5.2. Requiere los dos ZIP."""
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
    parser.add_argument("--engine-first", action="store_true")
    parser.add_argument("--engine-only", action="store_true")
    args = parser.parse_args()
    for name in ('output','addon','engine'):
        setattr(args, name, Path(os.path.abspath(getattr(args, name))))
    blender = os.environ.get("BLENDER_EXE", r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe")
    packages = [args.engine] if args.engine_only else (
        [args.engine, args.addon] if args.engine_first else [args.addon, args.engine])
    info = {}
    for p in packages:
        with ZipFile(p) as z:
            manifest = tomllib.loads(z.read("blender_manifest.toml").decode())
            info[manifest["id"]] = [manifest["version"],hashlib.sha256(p.read_bytes()).hexdigest()]
    assert set(info) == ({"sketch_engine"} if args.engine_only else {"sketch_engine","sketch_mode_core"})
    args.output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="bs-phase-r-") as tmp:
        env = dict(os.environ, BLENDER_USER_RESOURCES=tmp, BS_R_OUT=str(args.output.resolve()),
                   BS_R_INPUT=json.dumps(info))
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
        log = run("--enable-event-simulate","-p","40","40","1160","660","--python",str(Path(__file__).resolve()))
        if "PHASE R PASS" not in log:
            raise RuntimeError("Prueba incompleta")

if "bpy" not in sys.modules:
    if __name__ == "__main__":
        launch()
    sys.exit(0)

import bpy
import bmesh
import traceback
from mathutils import Euler, Vector
from bpy_extras.view3d_utils import location_3d_to_region_2d
import numpy as np

out = Path(os.environ["BS_R_OUT"])
packages = json.loads(os.environ["BS_R_INPUT"])
ctx = bpy.context
w = ctx.window_manager.windows[0]
area = next(a for a in w.screen.areas if a.type == "VIEW_3D")
region = next(r for r in area.regions if r.type=="WINDOW")
s = area.spaces.active
rv = s.region_3d
overlay = s.overlay
theme = ctx.preferences.themes[0].user_interface
initial = tuple(theme.gizmo_primary)
frames = []
cad = None

def event(key, value, xy, **mods):
    w.event_simulate(type=key,value=value,x=xy[0],y=xy[1],**mods)

def tap(key, xy, **mods):
    event(key, "PRESS", xy, **mods)
    event(key, "RELEASE", xy, **mods)

def capture(label):
    assert tuple(theme.gizmo_primary) == initial
    cube = bpy.data.objects["Cube"]
    if cube.mode=="EDIT":
        bm = bmesh.from_edit_mesh(cube.data)
        counts = [len(bm.verts),len(bm.edges),len(bm.faces)]
    else:
        counts = [len(cube.data.vertices),len(cube.data.edges),len(cube.data.polygons)]
    if cad is not None:
        flags = [item.value for item in cad.data.attributes['sketch_edge_flags'].data]
        assert sum(bool(f & 2) for f in flags)==6 and len(flags)==18
        assert bytes(h.KERNEL.serialize_context(h.ensure_sketch_context(cad))) == blob
    operators = [op.bl_idname for op in w.modal_operators]
    name = s.shading.sketch_engine_mode.lower()+"_"+label
    info = dict(frame=name,counts=counts,mode=cube.mode,wire=overlay.show_wireframes, threshold=overlay.wireframe_threshold,
                operators=operators, overlays=overlay.show_overlays)
    frames.append(info)
    print(name, counts, operators,flush=True)
    assert bpy.ops.screen.screenshot_area(filepath=str(out/(name+".png")))=={'FINISHED'}
    if label=="preview":
        assert 'MESH_OT_loopcut_slide' in operators
    assert counts == ([12,20,10] if label in ('cut','wire','filtered','hidden','xray') else [8,12,6]), info

def run_scene():
    global cad, h, blob
    for item in packages:
        assert 'bl_ext.user_default.'+item in ctx.preferences.addons
    assert not bpy.data.filepath and bpy.app.version[:2]==(5,2)
    cube = bpy.data.objects["Cube"]
    for obj in list(ctx.scene.objects):
        if obj != cube:
            obj.hide_set(True)
    original = cube.data.copy()
    cube.location=(-1.65,0,0)
    if "sketch_mode_core" in packages:
        from bl_ext.user_default.sketch_mode_core import hierarchy as h
        cid=h.KERNEL.create_context()
        h.KERNEL.add_polyline(cid,[[-1,-1,-1],[1,-1,-1],[1,1,-1],[-1,1,-1]],True)
        h.KERNEL.push_pull(cid,1,2.)
        cad=h.create_sketch_group_object(ctx,"CAD",cid,world_location=Vector((1.65,0,0)))
        blob=bytes(h.KERNEL.serialize_context(cid))
        assert h.get_editing_context_object(ctx) is None
    bpy.ops.object.select_all(action='DESELECT')
    s.shading.type="SOLID"
    overlay.show_overlays=True
    overlay.show_floor=overlay.show_axis_x=overlay.show_axis_y=overlay.show_axis_z=False
    overlay.show_cursor=False
    overlay.wireframe_threshold=1
    overlay.wireframe_opacity=1
    rv.view_perspective="ORTHO"
    rv.view_rotation=Euler((1.1,0,.4)).to_quaternion()
    rv.view_distance=7.5
    rv.view_location=(0,0,0)
    ctx.view_layer.update()
    rv.update()
    yield
    for mode in ("WORKBENCH","SKETCH_ENGINE"):
        overlay.wireframe_threshold=1
        s.shading.sketch_engine_mode=mode
        overlay.show_wireframes=False
        overlay.show_overlays=True
        yield
        yield
        capture("object")
        cube.select_set(True)
        ctx.view_layer.objects.active=cube
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="DESELECT")
        yield
        capture("edit")
        p=location_3d_to_region_2d(region,rv,cube.matrix_world @ Vector((0,-1,1)))
        xy=(round(region.x+p.x),round(region.y+p.y))
        event("MOUSEMOVE","NOTHING",xy)
        yield
        tap("R",xy,ctrl=True)
        yield
        event("MOUSEMOVE","NOTHING",xy)
        yield
        capture("preview")
        tap("ESC",xy)
        yield
        capture("cancel")
        assert not any(op.bl_idname == "MESH_OT_loopcut_slide" for op in w.modal_operators)
        tap("R",xy,ctrl=True)
        yield
        event("MOUSEMOVE","NOTHING",xy)
        yield
        tap("LEFTMOUSE",xy)
        yield
        tap("RIGHTMOUSE",xy)
        yield
        capture("cut")
        s.shading.show_xray=True
        yield
        capture("xray")
        s.shading.show_xray=False
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        overlay.show_wireframes=True
        yield
        capture("wire")
        overlay.wireframe_threshold=.99
        yield
        capture("filtered")
        overlay.show_overlays=False
        yield
        capture("hidden")
        overlay.show_overlays=True
        overlay.show_wireframes=False
        cube.select_set(True)
        ctx.view_layer.objects.active=cube
        bpy.ops.object.mode_set(mode="EDIT")
        bm=bmesh.from_edit_mesh(cube.data)
        ring=[v for v in bm.verts if abs(v.co.x)<1e-5]
        assert len(ring)==4
        bpy.ops.object.mode_set(mode="OBJECT")
        cube.data=original.copy()
        bpy.ops.object.select_all(action="DESELECT")
        yield
    colors = {}
    for mode in ("workbench","sketch_engine"):
        def pixels(label):
            image=bpy.data.images.load(str(out/(mode+"_"+label+".png")),check_existing=False)
            try:
                width,height=image.size
                rgba=np.empty(width*height*4,dtype=np.float32)
                image.pixels.foreach_get(rgba)
                # Only the native cube region, excluding toolbars, headers and the CAD object.
                return rgba.reshape(height,width,4)[height//6:height*5//6,width//6:width//2,:3]
            finally:
                bpy.data.images.remove(image)
        edit=pixels("edit")
        preview=pixels("preview")
        changed=np.max(np.abs(preview-edit),axis=2)>.08
        red,green,blue=preview.transpose(2,0,1)
        yellow=changed & (np.minimum(red,green)>blue+.1)
        azure=changed & (blue>np.maximum(red,green)+.1)
        colors[mode]={"yellow":int(yellow.sum()),"blue":int(azure.sum())}
        print(mode,colors[mode],flush=True)
        assert colors[mode]["yellow" if mode=="workbench" else "blue"]>30, colors
    (out/"result.json").write_text(json.dumps(dict(blender=bpy.app.version_string,packages=packages,
        frames=frames,preview_pixels=colors),indent=2),encoding='utf8')

steps=run_scene()
def tick():
    try:
        with ctx.temp_override(window=w,area=area,region=region):
            next(steps)
            area.tag_redraw()
        return .58
    except StopIteration:
        print("PHASE R PASS",flush=True)
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()

bpy.app.timers.register(tick,first_interval=1.2)
