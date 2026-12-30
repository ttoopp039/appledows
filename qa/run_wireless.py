"""Run regression cases on a disposable source copy with the project's mock radio."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile


def main():
    qa = Path(__file__).resolve().parent
    root = qa.parent
    source = root / "wireless"
    env = os.environ.copy()
    env.setdefault("CARGO_TARGET_DIR", str(root / "build" / "qa-wireless-target"))
    with tempfile.TemporaryDirectory(prefix="appledows-qa-") as td:
        work = Path(td)
        for name in ("Cargo.toml", "Cargo.lock"):
            shutil.copy2(source / name, work / name)
        for name in ("crates", "fixtures"):
            shutil.copytree(source / name, work / name)
        mock = work / "crates/nekodrop-service/src/supervisor_mock.rs"
        with mock.open("ab") as out:
            out.write(b"\n" + (qa / "wifi_061.rs").read_bytes())
        return subprocess.run(
            ["cargo", "test", "--locked", "--release", "--offline", "-p", "nekodrop-service",
             "--lib", "qa061_"], cwd=work, env=env
        ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
