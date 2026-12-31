"""Instala y prueba el ZIP en un perfil desechable. Ejecutar con Python externo."""
import argparse
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import tomllib

ROOT = Path(__file__).resolve().parents[1]
BLENDER = Path(os.environ.get("BLENDER_EXE", r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"))
INSTALL = """
import bpy, os, sys
from pathlib import Path
profile = Path(os.environ["BLENDER_USER_RESOURCES"]).resolve()
repo = next(r for r in bpy.context.preferences.extensions.repos if r.module == 'user_default')
assert Path(repo.directory).resolve().is_relative_to(profile)
assert Path(bpy.utils.user_resource('CONFIG')).resolve().is_relative_to(profile)
result = bpy.ops.extensions.package_install_files(filepath=sys.argv[-1], repo=repo.module, enable_on_install=True)
assert result == {'FINISHED'} and "bl_ext.user_default.sketch_mode_core" in bpy.context.preferences.addons
bpy.context.preferences.view.show_splash = False
if "BS_QA_UI_SCALE" in os.environ:
    bpy.context.preferences.view.ui_scale = float(os.environ["BS_QA_UI_SCALE"])
bpy.ops.wm.save_userpref()
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--install-only", action="store_true", help="Verificar instalación y reapertura sin mostrar ventanas")
    mode.add_argument("--mouse", action="store_true", help="Probar los controles F9 y la jaula con eventos de ratón")
    mode.add_argument("--linked", action="store_true", help="Move y vinculación de grupos CAD")
    mode.add_argument("--copy", action="store_true", help="Suprimir y series de Move en el Viewport")
    mode.add_argument("--draw", action="store_true", help="Menú Shift+A, buscador, dibujo y edición")
    mode.add_argument("--faces", action="store_true", help="Make Face, huecos y cierre de contornos")
    mode.add_argument("--cleanup", action="store_true", help="Clean Up, informe y confirmación")
    mode.add_argument("--plane", action="store_true", help="Plano de trabajo e inferencias")
    mode.add_argument("--vertices", action="store_true", help="Selección por vecinos y deshacer")
    mode.add_argument("--materials", action="store_true", help="Panel de materiales, biblioteca y páginas")
    mode.add_argument("--measures", action="store_true", help="Medidas dinámicas junto al cursor")
    mode.add_argument("--precision", action="store_true", help="Vista previa de medidas exactas")
    mode.add_argument("--transform-precision", action="store_true", help="Precisión interactiva en Move, Push/Pull, Offset y Rotate")
    mode.add_argument("--tools-precision", action="store_true", help="K9 arcos, rectángulo girado, guías, escala y bisel")
    mode.add_argument("--interaction", action="store_true", help="K10 escala de interfaz, cursor, menús y salida")
    mode.add_argument("--rectangle-snap", action="store_true", help="K11 rectángulo sobre cara y referencias traseras")
    mode.add_argument("--scale-precision", action="store_true", help="K12 escala por dimensión, jerarquías con cizalla, F9 y dos vistas 3D")
    mode.add_argument("--add-menu", action="store_true", help="K13 menú Shift+A en 2 columnas, foco inmune al hover y retorno nativo")
    mode.add_argument("--workspace", action="store_true", help="L1 teclas, entrada a grupos y barra CAD")
    args = parser.parse_args()
    script = next(("viewport_" + key + ".py" for key in ("workspace", "add_menu", "scale_precision", "rectangle_snap", "interaction", "tools_precision", "transform_precision", "precision", "measures", "materials", "vertices", "plane", "cleanup", "faces", "draw", "linked", "copy")
                   if getattr(args, key)), "viewport_mouse_qa.py" if args.mouse else "viewport_qa.py")
    manifest = tomllib.loads((ROOT / "blender_addon/blender_manifest.toml").read_text("utf8"))
    package = ROOT / "dist" / (manifest["id"] + "-" + manifest["version"] + ".zip")
    if not package.is_file():
        raise FileNotFoundError(package)
    with TemporaryDirectory(prefix="blendsketch-qa-") as tmp:
        profile = Path(tmp)
        (profile / ".blendsketch-qa").touch()
        env = dict(os.environ, BLENDER_USER_RESOURCES=tmp)
        for part in ("config", "extensions", "scripts", "datafiles"):
            (profile / part).mkdir()
            env["BLENDER_USER_" + part.upper()] = str(profile / part)

        def launch(*args):
            cmd = [BLENDER, "--offline-mode", "--python-exit-code", "1", *args]
            result = subprocess.run(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=120)
            log = result.stdout.decode("utf8", errors="replace")
            print(log, flush=True)
            result.check_returncode()
            if "Traceback (most recent call last)" in log or "ERROR Python script" in log:
                raise RuntimeError("Falló un callback de Blender")
            if "Not freed memory blocks:" in log:
                raise RuntimeError("Blender cerró con bloques sin liberar")
            return log

        launch("--background", "--factory-startup", "--python-expr", INSTALL, "--", package)
        if args.install_only:
            log = launch("--background", "--python-expr", """
import bpy, os
from pathlib import Path
assert "bl_ext.user_default.sketch_mode_core" in bpy.context.preferences.addons
from bl_ext.user_default.sketch_mode_core import hierarchy as h
assert Path(h.__file__).resolve().is_relative_to(Path(os.environ["BLENDER_USER_RESOURCES"]).resolve())
assert hasattr(h.KERNEL, "preview_radius_arc")
assert hasattr(h.KERNEL, "make_faces")
assert hasattr(h.KERNEL, "clean_up")
assert hasattr(h.KERNEL, "expand_controls")
assert bpy.context.scene.sketch_snaps.measure_display == 'LIVE'
assert hasattr(bpy.types, "VIEW3D_PT_blendsketch_materials")
assert bpy.ops.sketch_mode.create_textured_material.get_rna_type().identifier == "SKETCH_MODE_OT_create_textured_material"
assert bpy.ops.sketch_mode.vertex_selection.get_rna_type().identifier == "SKETCH_MODE_OT_vertex_selection"
assert bpy.ops.sketch_mode.work_plane.get_rna_type().identifier == "SKETCH_MODE_OT_work_plane"
assert bpy.ops.sketch_mode.clean_up.get_rna_type().identifier == "SKETCH_MODE_OT_clean_up"
assert bpy.ops.sketch_mode.make_faces.get_rna_type().identifier == "SKETCH_MODE_OT_make_faces"
assert bpy.ops.sketch_mode.scale_cage.get_rna_type().identifier == "SKETCH_MODE_OT_scale_cage"
print("BLENDSKETCH RESTART PASS", bpy.app.version_string)
""")
            if "BLENDSKETCH RESTART PASS" not in log:
                raise RuntimeError("El complemento no se cargó al reiniciar")
            return
        log = launch("--enable-event-simulate", "-p",
                     os.environ.get("BS_QA_X", "40"), os.environ.get("BS_QA_Y", "40"),
                     os.environ.get("BS_QA_WIDTH", "1160"), os.environ.get("BS_QA_HEIGHT", "830"),
                     "--python", ROOT / "tests" / script)
        if "BLENDSKETCH VIEWPORT PASS" not in log:
            raise RuntimeError("La prueba de Viewport no terminó")


if __name__ == "__main__":
    main()
