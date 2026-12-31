"""Test the materials panel with window-local input in a disposable profile."""
import os
from pathlib import Path
import traceback

import bpy
from bl_ext.user_default.sketch_mode_core import hierarchy as h, viewport_overlay as overlay

profile = Path(os.environ["BLENDER_USER_RESOURCES"]).resolve()
assert (profile / ".blendsketch-qa").is_file()
assert Path(h.__file__).resolve().is_relative_to(profile)
assert not bpy.app.background and not bpy.data.filepath
ctx = bpy.context
kernel = h.KERNEL
window = ctx.window_manager.windows[0]
area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
region = next(r for r in area.regions if r.type == 'WINDOW')


def event(kind, value, xy, **mods):
    window.event_simulate(type=kind, value=value, x=round(xy[0]), y=round(xy[1]), **mods)


def key(kind, xy, **mods):
    event(kind, "PRESS", xy, **mods)
    mods.pop("unicode", None)
    event(kind, "RELEASE", xy, **mods)


def move(xy):
    event("MOUSEMOVE", "NOTHING", xy)


def run():
    from bl_ext.user_default.sketch_mode_core import materials as mats
    print("WINDOW", window.x, window.y, window.width, window.height, flush=True)
    snaps = ctx.scene.sketch_snaps
    center = (region.x + region.width//2, region.y + region.height//2)
    move(center)
    yield
    for i in range(46):
        mat = bpy.data.materials.new(f"Audit {i:02}")
        if i == 0:
            mat.diffuse_color = (.4, .7, .1, .5)
            mats._find_principled_bsdf(mat).inputs["Alpha"].default_value = .5
    snaps.mat_show_all_library = True
    snaps.mat_show_pbr_details = True
    snaps.mat_search = 'Audit'
    img = bpy.data.images.new("Sample", width=4, height=4)
    img.filepath_raw = str(profile / 'Tile_Color.png')
    img.file_format = 'PNG'
    img.save()
    assert bpy.ops.sketch_mode.create_textured_material(filepath=img.filepath_raw) == {'FINISHED'}
    panel = mats.VIEW3D_PT_blendsketch_materials
    opened = []
    def record(self, context):
        opened.append(context.scene.sketch_snaps.material_browser_tab)
    panel.append(record)
    for mode in ('MODEL', 'LIBRARY'):
        snaps.material_browser_tab = mode
        result = bpy.ops.wm.call_panel('INVOKE_DEFAULT', name=panel.bl_idname, keep_open=True)
        print("PANEL", mode, result, flush=True)
        yield
        yield
        assert mode in opened, opened
        key('ESC',center)
        yield
    panel.remove(record)
    bpy.ops.wm.context_set_int(data_path='scene.sketch_snaps.mat_page', value=4)
    assert snaps.mat_page == 4
    assert mats._material_page(snaps, ctx.scene)[0][-1].name == "Audit 45"
    print("PASS materials panel, PBR controls, tabs and pagination", flush=True)


steps = run()


def tick():
    try:
        with ctx.temp_override(window=window, area=area, region=region):
            next(steps)
        return 0.27
    except StopIteration:
        print("BLENDSKETCH VIEWPORT PASS", flush=True)
    except Exception:
        traceback.print_exc()
        print("BLENDSKETCH VIEWPORT FAIL", flush=True)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(tick, first_interval=1.0)
