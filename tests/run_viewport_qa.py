"""Instala y prueba el ZIP en un perfil desechable. Ejecutar con Python externo."""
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
bpy.ops.wm.save_userpref()
"""


def main():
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
        log = launch("--enable-event-simulate", "-p", "40", "40", "1160", "830",
                     "--python", ROOT / "tests/viewport_qa.py")
        if "BLENDSKETCH VIEWPORT PASS" not in log:
            raise RuntimeError("La prueba de Viewport no terminó")


if __name__ == "__main__":
    main()
