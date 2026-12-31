"""appledows Windows desktop entry point. Follow connected AirPods without powering on the radio."""
import argparse
import os
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QEvent, QTimer, QLockFile, QStandardPaths, Qt, Signal, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QMessageBox

from poddesk.runtime import Runtime
from poddesk import __version__
from frontend.desktop import ACTIVE, MainWindow
from frontend.preview import LOGO, set_taskbar_icon


def icon():
    return QIcon(str(LOGO))


def arguments(*, switch_demo=False):
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--scenario", choices=["overlap", "readonly", "headphone", "unconfirmed", "switch", "offline"])
    parser.add_argument("--screenshot", type=Path, help="render an offline view and exit")
    parser.add_argument("--page", choices=["send", "pods", "history", "settings", "wifi"], default="pods" if switch_demo else "send")
    parser.add_argument("--check-adapters", action="store_true", help="import bundled drivers without accessing hardware")
    parser.set_defaults(switch_demo=switch_demo)
    return parser.parse_args()


class Desktop(QObject):
    snapshot_ready = Signal()

    def __init__(self, app, args):
        super().__init__(app)
        self.app, self.args = app, args
        folder = Path(QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)) / "appledows"
        legacy = folder.with_name("PodDesk")
        if legacy.is_dir():
            folder = legacy
        data = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
        self.runtime = Runtime(folder, history=None if args.screenshot else data / "history.json")
        self.widget = MainWindow(self.runtime.dispatch, switch_demo=getattr(args, 'switch_demo', False))
        if args.screenshot:
            self.widget.setAttribute(Qt.WA_DontShowOnScreen)
        else:
            set_taskbar_icon(self.widget)
        self.widget.installEventFilter(self)
        self.tray = None
        self.latest = {}
        self.case_announced = None
        self.baseline = None
        self.closing = False
        self.snapshot_ready.connect(self.refresh, Qt.QueuedConnection)
        self.runtime.on_ready = self.snapshot_ready.emit
        if not args.screenshot and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app.windowIcon(), self)
            self.tray.setToolTip(self.widget.app_title)
            self.menu = QMenu()
            self.menu.addAction("打开 appledows", self.restore)
            self.exit_action = self.menu.addAction("退出", self.quit)
            self.tray.setContextMenu(self.menu)
            self.tray.activated.connect(self.activate)
            self.tray.messageClicked.connect(self.restore)
            self.tray.show()
        if args.demo or args.scenario or args.screenshot:
            self.runtime.dispatch({"op": "demo", "enabled": True})
        elif not args.screenshot:
            self.runtime.dispatch({"op": "follow_ear"})
            if args.page != "wifi":
                self.runtime.dispatch({"op": "wifi", "action": "warmup"})
        if args.scenario:
            self.runtime.dispatch({"op": "scenario", "name": args.scenario})
        self.runtime.thread.start()
        self.widget.show()
        if args.screenshot:
            QTimer.singleShot(1100, self.capture)

    def activate(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.restore()

    def restore(self):
        if self.latest.get("offers"):
            self.widget.navigate("send")
        self.widget.showNormal()
        self.widget.raise_()
        self.widget.activateWindow()

    @Slot()
    def refresh(self):
        view = self.runtime.read()
        if view is None:
            return
        prior = {o["key"] for o in self.latest.get("offers", [])}
        self.latest = view
        if self.tray:
            active = any(j["phase"] in ACTIVE for j in view["jobs"])
            self.exit_action.setText("退出并中断传输" if active else "退出")
        self.widget.render(view)
        if self.baseline is None:
            if self.widget.page != "pods":
                self.widget.navigate(self.args.page)
            self.baseline = True
        if self.tray and not self.widget.isActiveWindow() and not view["demo"]:
            if any(o["key"] not in prior for o in view["offers"]):
                self.tray.showMessage("收到投送请求", "打开 appledows 查看并决定是否接收。")
            elif not view["offers"] and view["pods"]["case_event"]:
                case = view["pods"]["case_event"]
                if case != self.case_announced:
                    self.case_announced = case
                    self.tray.showMessage("附近耳机已开盒", "广播设备归属未核实。打开 appledows 查看电量信息。")
        elif not view["offers"] and view["pods"]["case_event"]:
            self.case_announced = view["pods"]["case_event"]

    def capture(self):
        from frontend.preview import TASKBAR_LOGO
        resources = [LOGO, TASKBAR_LOGO, LOGO.with_name("airpods-pro.png")]
        ok = bool(self.latest and self.latest["demo"] and self.widget.page == self.args.page
                  and all(not QIcon(str(path)).pixmap(64, 64).isNull() for path in resources)
                  and self.widget.grab().save(str(self.args.screenshot)))
        self.app.exit(0 if ok else 2)

    def eventFilter(self, obj, event):
        if obj is self.widget and event.type() == QEvent.Close and not self.closing:
            if self.tray:
                event.ignore()
                self.widget.hide()
                self.tray.showMessage("appledows 已收起", "已开启的功能继续运行。右键托盘图标可退出。")
                return True
        return super().eventFilter(obj, event)

    def quit(self):
        self.closing = True
        self.app.quit()

    def stop(self):
        self.runtime.on_ready = None
        if self.tray:
            self.tray.hide()
        self.runtime.stop()


def main(*, switch_demo=False):
    args = arguments(switch_demo=switch_demo)
    if args.check_adapters:
        import poddesk.drop
        import poddesk.ear
        import poddesk.radio
        import poddesk.wlan
        import poddesk.audio
        import winrt.runtime
        import winrt.windows.devices.bluetooth.advertisement
        import winrt.windows.devices.radios
        import winrt.windows.media.control
        from poddesk.engine import ENGINE, verified
        with verified(ENGINE):
            pass
        return 0
    if args.screenshot:
        os.environ["QT_QPA_PLATFORM"] = "windows" if sys.platform == "win32" else "offscreen"
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("appledows.Desktop")
    app = QApplication([sys.argv[0]])
    app.setApplicationName("appledows")
    app.setWindowIcon(icon())
    app.setApplicationVersion(__version__)
    if not args.screenshot:
        root = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
        root.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(root / "instance.lock"))
        lock.setStaleLockTime(0)
        previous = root.with_name("PodDesk") / "instance.lock"
        legacy = QLockFile(str(previous)) if root.name == "appledows" and previous.parent.is_dir() else None
        if legacy:
            legacy.setStaleLockTime(0)
        if not lock.tryLock(0) or (legacy and not legacy.tryLock(0)):
            message = ("请先从系统托盘退出正在运行的 appledows，再打开智能流转测试版。"
                       if args.switch_demo else "appledows 已经运行，请从系统托盘打开。")
            QMessageBox.information(None, "appledows", message)
            return 0
    desktop = Desktop(app, args)
    try:
        return app.exec()
    finally:
        desktop.stop()


if __name__ == "__main__":
    raise SystemExit(main())
