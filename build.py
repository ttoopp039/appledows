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
DIST = ROOT / "dist" / f"PodDesk-{__version__}"
os.chdir(ROOT)
ICON = ROOT / "build" / "poddesk.ico"
ICON.parent.mkdir(exist_ok=True)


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
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPainter, QPixmap, QColor
    from poddesk.ui.art import icon
    app = QApplication(["build", "-platform", "offscreen"])
    pix = QPixmap(256, 256)
    pix.fill(Qt.transparent)
    with QPainter(pix) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor("#102f36"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(4, 4, 248, 248, 55, 55)
        icon("logo", "#8cf2ce", 192).paint(p, 32, 32, 192, 192)
    if not pix.save(str(ICON), "ICO"):
        raise RuntimeError("Windows icon generation failed")


def notices(root):
    folder = root / "notices"
    folder.mkdir(exist_ok=True)
    for dist in metadata.distributions():
        name = dist.name.lower()
        if name in ("shiboken6", "pyside6-essentials", "psutil", "pyinstaller") or name.startswith("winrt"):
            for f in dist.files or ():
                if "commercial" not in f.name.lower() and ("license" in f.name.lower() or "copying" in f.name.lower()):
                    shutil.copyfile(dist.locate_file(f), folder / (name + "-" + f.name))
    for license_file in (ROOT / "docs" / "licenses").glob("*.txt"):
        shutil.copyfile(license_file, folder / license_file.name)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", folder / "Python-LICENSE.txt")
    for name in ("README.md", "THIRD_PARTY.md"):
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
    binary = ROOT / "build" / "poddesk-bluetooth.exe"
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
    subprocess.run([folder / binary.name, "--status"], capture_output=True, check=True, timeout=10)


if __name__ == "__main__":
    prepare_engine()
    if sys.argv[1:] == ["--prepare-engine"]:
        raise SystemExit(0)
    make_icon()
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed", "--onedir",
                    "--distpath", str(DIST),
                    "--name", "PodDesk", "--icon", str(ICON), "--noupx",
                    "--collect-all", "winrt", "--exclude-module", "pytest", "main.py"], check=True)
    root = DIST / "PodDesk"
    target = root / "transfer"
    target.mkdir()
    with verified(ENGINE):
        shutil.copyfile(ENGINE, target / ENGINE.name)
    shutil.copytree(ENGINE.parent / "licenses", target / "licenses")
    notices(root)
    bundle_bluetooth(root)
    bundle_wireless(root)
    exe = root / "PodDesk.exe"
    subprocess.run([exe, "--check-adapters"], check=True, timeout=20)
    subprocess.run([exe, "--demo", "--screenshot", ROOT / "build" / "preview.png"], check=True, timeout=20)
    subprocess.run([exe, "--demo", "--page", "pods", "--screenshot", ROOT / "build" / "ear.png"],
                   check=True, timeout=20)
    subprocess.run([exe, "--demo", "--page", "wifi", "--screenshot", ROOT / "build" / "wifi.png"],
                   check=True, timeout=20)
    print("Package and smoke checks passed.")
