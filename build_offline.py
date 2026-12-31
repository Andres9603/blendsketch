"""Build and exercise the Windows extension using Rust and system Python only."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parent
ADDON = ROOT / "blender_addon"


def run(*args):
    subprocess.run(args, check=True, cwd=ROOT,
                   env=dict(os.environ, CARGO_TARGET_DIR=str(ROOT / "rust_core/target")))


def main():
    if not __debug__ or os.getenv("PYTHONOPTIMIZE"):
        raise RuntimeError("Se necesitan las aserciones de Python")
    if sys.platform != "win32" or sys.maxsize < 2**32:
        raise RuntimeError("Se requiere Windows de 64 bits")
    manifest = tomllib.loads((ADDON / "blender_manifest.toml").read_text("utf8"))
    if manifest["id"] != "sketch_mode_core" or "windows-x64" not in manifest["platforms"]:
        raise RuntimeError("Revisa el manifiesto de la extensión")
    cargo = ("--offline", "--locked", "--manifest-path", "rust_core/Cargo.toml")
    run("cargo", "test", *cargo, "--no-default-features")
    run("cargo", "build", *cargo, "--release")
    dll = ROOT / "rust_core/target/release/sketch_core.dll"
    module = ADDON / "sketch_core.pyd"
    if not module.exists() or module.read_bytes() != dll.read_bytes():
        shutil.copyfile(dll, module)
    for path in (ROOT / "tests").rglob("*.py"):
        compile(path.read_bytes(), str(path), "exec")
    for suite in ("check_v197_offline.py", "check_v198_offline.py", "check_v199_offline.py", "check_v1103_offline.py"):
        run(sys.executable, "-B", "-X", "utf8", str(ROOT / "tests" / suite))
    files = [ADDON / "blender_manifest.toml", module, *sorted(ADDON.rglob("*.py"))]
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    package = dist / f"{manifest['id']}-{manifest['version']}.zip"
    with tempfile.TemporaryDirectory(dir=dist) as tmp:
        built = Path(tmp) / package.name
        with zipfile.ZipFile(built, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                archive.write(path, path.relative_to(ADDON).as_posix())
        with zipfile.ZipFile(built) as archive:
            assert archive.testzip() is None
            assert len(archive.namelist()) == len(files)
            for path in files:
                assert archive.read(path.relative_to(ADDON).as_posix()) == path.read_bytes()
        if package.exists() and Path(str(package) + ":user.library-file-id").exists():
            if package.read_bytes() != built.read_bytes():
                raise FileExistsError("El ZIP está guardado. Genera la siguiente versión en otra carpeta.")
        else:
            built.replace(package)
    print(f"Verificación externa completa. Falta validar dentro de Blender. {package}")


if __name__ == "__main__":
    main()
