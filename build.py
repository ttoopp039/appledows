"""Windows folder build. Packaging never installs or registers a system service."""
import os
import shutil
import subprocess
import sys
from pathlib import Path
from importlib import metadata
from poddesk import __version__
from poddesk.engine import ENGINE, verified

ROOT = Path(__file__).resolve().parent
SWITCH_DEMO = __name__ == "__main__" and sys.argv[1:] == ["--switch-demo"]
CUSTOM_FLAVOR = sys.argv[2] if (__name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--flavor") else None
FLAVOR = "smart-switch-demo16" if SWITCH_DEMO else (CUSTOM_FLAVOR or "rust")
DIST = ROOT / "dist" / f"appledows-{__version__}-{FLAVOR}"
WORK = ROOT / "build" / ("switch-demo" if SWITCH_DEMO else (f"work-{CUSTOM_FLAVOR}" if CUSTOM_FLAVOR else ""))
if not SWITCH_DEMO and not CUSTOM_FLAVOR:
    WORK = ROOT / "build"
os.chdir(ROOT)
ICON = WORK / "appledows-app.ico"
ICON.parent.mkdir(exist_ok=True, parents=True)


def prepare_engine():
    """Build-time import only. Copy no user profiles, services, drivers or keys."""
    if not ENGINE.exists():
        installed = Path(r"C:\Program Files\nekodrop")
        if (installed / "lan-share-only").exists():
            raise RuntimeError("The LAN-only installation cannot supply this build")
        source = installed / ENGINE.name
        with verified(source):
            ENGINE.parent.mkdir(exist_ok=True)
            shutil.copytree(installed / "licenses", ENGINE.parent / "licenses",
                            dirs_exist_ok=True, ignore=lambda _, names: [
                                n for n in names if not n.endswith((".txt", ".md", ".csv"))])
            shutil.copyfile(source, ENGINE)
    with verified(ENGINE):
        for name in ("nekodrop-GPL-2.0.txt", "airdrop-engine-MIT.txt"):
            if not (ENGINE.parent / "licenses" / name).is_file():
                raise RuntimeError(f"Missing engine license: {name}")


def make_icon():
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QIcon
    from PyInstaller.utils.win32.versioninfo import (
        VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct,
        VarFileInfo, VarStruct,
    )
    app = QApplication(["build", "-platform", "offscreen"])
    import struct
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtSvg import QSvgRenderer
    svg = str(ROOT / "frontend" / "appledows.svg")
    if not QSvgRenderer(svg).isValid():
        raise RuntimeError("Missing appledows icon")
    icon = QIcon(svg)
    sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    data = bytearray()
    header = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    for size in sizes:
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        if not icon.pixmap(size, size).save(buffer, "PNG"):
            raise RuntimeError("Windows icon generation failed")
        png = bytes(buffer.data())
        header.extend(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32,
                                  len(png), 6 + 16 * len(sizes) + len(data)))
        data.extend(png)
    ICON.write_bytes(header + data)
    version = tuple(map(int, __version__.split("."))) + (0,)
    description = "appledows Smart Switch Demo" if SWITCH_DEMO else "appledows"
    info = dict(FileDescription=description, ProductName="appledows",
                FileVersion=__version__, ProductVersion=__version__,
                InternalName="appledows", OriginalFilename="appledows.exe")
    resource = VSVersionInfo(ffi=FixedFileInfo(filevers=version, prodvers=version), kids=[
        StringFileInfo([StringTable("040904B0", [StringStruct(k, v) for k, v in info.items()])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])])])
    ICON.with_suffix(".txt").write_text(str(resource), encoding="utf-8")


def notices(root):
    folder = root / "notices"
    folder.mkdir(exist_ok=True)
    shutil.copytree(WORK / "backend-notices", folder / "backend")
    for dist in metadata.distributions():
        name = dist.name.lower()
        if name in ("shiboken6", "pyside6-essentials", "psutil", "pyinstaller") or name.startswith("winrt"):
            for f in dist.files or ():
                if "commercial" not in f.name.lower() and ("license" in f.name.lower() or "copying" in f.name.lower()):
                    shutil.copyfile(dist.locate_file(f), folder / (name + "-" + f.name))
    for license_file in (ROOT / "docs" / "licenses").glob("*.txt"):
        shutil.copyfile(license_file, folder / license_file.name)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", folder / "Python-LICENSE.txt")
    for name in ("README.md", "THIRD_PARTY.md", "LICENSE", "CHANGELOG.md"):
        if (ROOT / name).is_file():
            shutil.copyfile(ROOT / name, root / name)


def bundle_wireless(root):
    from hashlib import sha256
    source = ROOT / "wireless"
    binary = ROOT / "build" / "poddesk-wireless.exe"
    if not binary.is_file():
        raise FileNotFoundError("Build the wireless service first. See wireless/README.md")
    folder = root / "wireless"
    folder.mkdir(exist_ok=True)
    for name in ("LICENSE", "README.md", "install.cmd", "restore.cmd", "components.sha256"):
        shutil.copyfile(source / name, folder / name)
    target = folder / binary.name
    shutil.copyfile(binary, target)
    subprocess.run([target, "--selftest"], check=True, timeout=30)
    script = (source / "install.ps1").read_text(encoding="ascii")
    script = script.replace("@BINARY_SHA256@", sha256(target.read_bytes()).hexdigest())
    script = script.replace("@MANIFEST_SHA256@", sha256((folder / "components.sha256").read_bytes()).hexdigest())
    (folder / "install.ps1").write_text(script, encoding="ascii")


def bundle_bluetooth(root):
    candidate = ROOT / "build" / "smart-switch-0.7.5" / "poddesk-bluetooth.exe"
    binary = candidate if candidate.is_file() else ROOT / "build" / "poddesk-bluetooth.exe"
    if SWITCH_DEMO and not candidate.is_file():
        raise FileNotFoundError("The test build requires PodDeskBluetooth 0.7.5")
    if not binary.is_file():
        print("No local Bluetooth service binary. Building the desktop client only.")
        return
    source = ROOT / "bluetooth"
    folder = root / "bluetooth"
    folder.mkdir()
    for name in ("LICENSE", "README.md", "install.ps1", "restore.cmd"):
        shutil.copyfile(source / name, folder / name)
    shutil.copytree(source / "licenses", folder / "licenses")
    shutil.copyfile(binary, folder / binary.name)



if __name__ == "__main__":
    if sys.argv[1:] and not SWITCH_DEMO and not CUSTOM_FLAVOR and sys.argv[1:] != ["--prepare-engine"]:
        raise SystemExit("Usage: build.py [--switch-demo | --flavor <name> | --prepare-engine]")
    prepare_engine()
    if sys.argv[1:] == ["--prepare-engine"]:
        raise SystemExit(0)
    from build_backend import build_backend
    build_backend(notices=WORK / "backend-notices")
    args = ["--workpath", str(WORK), "--specpath", str(WORK)] if (SWITCH_DEMO or CUSTOM_FLAVOR) else []
    entry = ROOT / ("switch_demo.py" if SWITCH_DEMO else "main.py")
    make_icon()
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed", "--onedir",
                    "--distpath", str(DIST), *args,
                    "--name", "appledows", "--icon", str(ICON), "--noupx",
                    "--version-file", str(ICON.with_suffix(".txt")),
                    "--add-data", f"{ROOT}/frontend/*.svg;frontend",
                    "--add-data", f"{ROOT}/frontend/airpods-pro.png;frontend",
                    "--hidden-import", "PySide6.QtSvg",
                    "--collect-all", "winrt", "--exclude-module", "pytest", str(entry)], check=True)
    root = DIST / "appledows"
    target = root / "transfer"
    target.mkdir()
    with verified(ENGINE):
        shutil.copyfile(ENGINE, target / ENGINE.name)
    shutil.copytree(ENGINE.parent / "licenses", target / "licenses")
    notices(root)
    bundle_bluetooth(root)
    bundle_wireless(root)
    if SWITCH_DEMO:
        shutil.copyfile(ROOT / "docs/SWITCH_DEMO.md", root / "智能流转测试说明.txt")
    exe = root / "appledows.exe"
    subprocess.run([exe, "--check-adapters"], check=True, timeout=20)
    subprocess.run([exe, "--demo", "--page", "send", "--screenshot", WORK / "preview.png"],
                   check=True, timeout=20)
    subprocess.run([exe, "--demo", "--page", "pods", "--screenshot", WORK / "ear.png"],
                   check=True, timeout=20)
    subprocess.run([exe, "--demo", "--page", "wifi", "--screenshot", WORK / "wifi.png"],
                   check=True, timeout=20)
    import hashlib
    archive = Path(shutil.make_archive(str(DIST) + "-Windows-x64", "zip", DIST, "appledows"))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", encoding="ascii")
    print("Local package and smoke checks passed.", digest)
