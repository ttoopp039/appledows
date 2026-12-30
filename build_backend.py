"""Build the desktop controller for the interpreter running this script."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile

ROOT = Path(__file__).resolve().parent


def build_backend(test=False, notices=None):
    env = os.environ.copy()
    env["PYO3_PYTHON"] = sys.executable
    local = ROOT / "build/toolchain/rust/bin"
    if not shutil.which("cargo") and (local / "cargo.exe").exists():
        env["PATH"] = os.pathsep.join((str(local), env["PATH"]))
        env.setdefault("CARGO_HOME", str(ROOT / "build/cargo"))
    cargo = shutil.which("cargo", path=env["PATH"])
    rustc = shutil.which("rustc", path=env["PATH"])
    if not cargo or not rustc:
        raise SystemExit("Install Rust for Windows x64 with Cargo, then run build_backend.py again.")
    # The GNU ld shipped with MinGW misinterprets non-ASCII workspace paths.
    info = subprocess.check_output([rustc, "-vV"], env=env, text=True)
    if "host: x86_64-pc-windows-gnu" in info:
        env.setdefault("RUSTFLAGS", "-Clinker=rust-lld -Clinker-flavor=ld.lld")
    target = ROOT / "backend/target"
    opts = ["--release", "--locked", "--target-dir", target]
    if test:
        # Windows' restricted DLL search may skip PATH for the Rust harness.
        output = subprocess.check_output(
            [cargo, "test", *opts, "--lib", "--no-run", "--message-format=json-render-diagnostics"],
            cwd=ROOT / "backend", env=env, encoding="utf-8")
        harness = next(Path(item["executable"]) for item in map(json.loads, output.splitlines())
                       if item.get("executable") and item["profile"]["test"])
        with tempfile.TemporaryDirectory() as folder:
            dll = f"python{sys.version_info.major}{sys.version_info.minor}.dll"
            shutil.copyfile(Path(sys.base_prefix) / dll, Path(folder) / dll)
            exe = shutil.copy(harness, folder)
            subprocess.run([exe], check=True)
    subprocess.run([cargo, "build", *opts], cwd=ROOT / "backend", env=env, check=True)
    if notices:
        platform = next(line.split()[1] for line in info.splitlines() if line.startswith("host:"))
        manifest = subprocess.check_output(
            [cargo, "metadata", "--format-version", "1", "--filter-platform", platform, "--locked"],
            cwd=ROOT / "backend", env=env, encoding="utf-8")
        notices.mkdir(parents=True, exist_ok=True)
        for crate in json.loads(manifest)["packages"]:
            if crate["source"]:
                for path in Path(crate["manifest_path"]).parent.glob("LICENSE*"):
                    if path.is_file():
                        shutil.copyfile(path, notices / f'{crate["name"]}-{crate["version"]}-{path.name}.txt')
    extension = ROOT / "poddesk" / ("_backend" + sysconfig.get_config_var("EXT_SUFFIX"))
    temporary = extension.with_suffix(".pyd.tmp")
    shutil.copyfile(target / "release/_backend.dll", temporary)
    temporary.replace(extension)
    subprocess.run([sys.executable, "-c", "from poddesk._backend import Controller; Controller()"],
                   cwd=ROOT, check=True)
    print("Built", extension.name)


if __name__ == "__main__":
    build_backend(test="--test" in sys.argv)
