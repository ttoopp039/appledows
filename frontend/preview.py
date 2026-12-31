"""Standalone appledows navigation study. No runtime or device dependencies."""
import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, Qt, Signal
from PySide6.QtGui import QFont, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton,
    QVBoxLayout, QWidget,
)

if __package__:
    from .airdrop import AirDrop, TransferHistory
    from .device_pages import AirPods, WiFi
else:
    from airdrop import AirDrop, TransferHistory
    from device_pages import AirPods, WiFi

APP_NAME = "appledows"
LOGO = Path(__file__).with_name("appledows.svg")
TASKBAR_LOGO = Path(__file__).with_name("appledows-silver.svg")
SECTIONS = {"send": "AirDrop", "pods": "AirPods", "wifi": "Wi-Fi"}
DROP_TABS = {"send": "文件投送", "history": "传输记录"}

STYLES = """
#workspace { background: #ffffff; }
#rail { background: #f4f6f8; border-right: 1px solid #e3e7eb; }
#divider { background: #e8ebef; }
QLabel { color: #17232d; background: transparent; }
QPushButton {
    color: #485560; background: transparent; border: 2px solid transparent;
    border-radius: 11px; text-align: left; padding: 0 13px;
}
QPushButton:hover { background: #e9edf1; color: #17232d; }
QPushButton:checked { background: #dfedff; color: #155fc3; }
QPushButton:pressed { background: #d2e4fc; }
QPushButton#gear { text-align: center; padding: 0; }
#tabs { background: #f1f3f5; border-radius: 14px; }
#tabs QPushButton { text-align: center; padding: 0 14px; border-radius: 10px; }
#tabs QPushButton:hover { background: #e6eaee; }
#tabs QPushButton:checked { background: #ffffff; color: #155fc3; }
#tabs QPushButton:pressed { background: #dceaff; }
QPushButton:focus, #tabs QPushButton:focus { border-color: #4285da; }
"""

# Rounded, 24-unit line icons. Keep strokes crisp at fractional Windows scales.
PATHS = {
    "previous": "M15 5L8 12l7 7",
    "next": "M9 5l7 7-7 7",
    "send": ("M6.4 19.1a9.6 9.6 0 1 1 11.2 0 M8.3 16.4a6.3 6.3 0 1 1 7.4 0 "
             "M10.3 13.6a3 3 0 1 1 3.4 0 M12 16.5 8.4 22h7.2Z"),
    "pods": ("M8.7 9.1A3.3 3.3 0 0 0 10 6.5C10 4.3 8.2 3 6 3a4.4 4.4 0 0 0-.4 8.8"
             "V19a1.55 1.55 0 0 0 3.1 0Z M4.9 6.5v1.4 "
             "M15.3 9.1A3.3 3.3 0 0 1 14 6.5C14 4.3 15.8 3 18 3a4.4 4.4 0 0 1 .4 8.8"
             "V19a1.55 1.55 0 0 1-3.1 0Z M19.1 6.5v1.4"),
    "wifi": ("M1.6 8a16 16 0 0 1 20.8 0 M5 11.6a11 11 0 0 1 14 0 "
             "M8.3 15.2a6 6 0 0 1 7.4 0 M11.4 19a.6.6 0 1 0 1.2 0a.6.6 0 1 0-1.2 0"),
    "settings": ("M10 2h4l.7 2.5 2 .9 2.3-1.2 2.8 4.3-2 2v3l2 2-2.8 4.3-2.3-1.2-2 .9L14 22h-4"
                 "l-.7-2.5-2-.9L5 19.8l-2.8-4.3 2-2v-3l-2-2L5 4.2l2.3 1.2 2-.9Z "
                 "M15.5 12a3.5 3.5 0 1 0-7 0a3.5 3.5 0 1 0 7 0"),
    "plane": "M3 10 21 3l-7 18-3-8-8-3ZM11 13 21 3",
    "history": "M3 4v6h6M3.4 9.8a9 9 0 1 1 1.1 7M12 7.5v5l3.5 2",
}


def vector(markup, size):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{markup}</svg>'
    pixmap = QPixmap(size * 3, size * 3)
    pixmap.fill(Qt.transparent)
    with QPainter(pixmap) as painter:
        QSvgRenderer(QByteArray(svg.encode())).render(painter)
    pixmap.setDevicePixelRatio(3)
    return pixmap


def symbol(name, size):
    icon = QIcon()
    for state, color in ((QIcon.Off, "#53626f"), (QIcon.On, "#155fc3")):
        path = (f'<path d="{PATHS[name]}" fill="none" stroke="{color}" stroke-width="1.8" '
                'stroke-linejoin="round" stroke-linecap="round"/>')
        pixmap = vector(path, size)
        for mode in (QIcon.Normal, QIcon.Active):
            icon.addPixmap(pixmap, mode, state)
    return icon


def font(size, weight=QFont.DemiBold):
    result = QFont()
    result.setFamilies(["Segoe UI", "Microsoft YaHei UI"])
    result.setPixelSize(size)
    result.setWeight(weight)
    return result


class Preview(QMainWindow):
    page_changed = Signal(str)

    def __init__(self, *, show_airdrop=True, pages=None):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} · 界面预览")
        self.resize(1060, 760)
        self.setMinimumSize(800, 535)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setStyleSheet(STYLES)

        root = QWidget()
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._sidebar())
        self.set_logo(LOGO)

        workspace = QFrame()
        workspace.setObjectName("workspace")
        layout.addWidget(workspace, 1)
        outer = QVBoxLayout(workspace)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        gutter = 32
        column = QVBoxLayout()
        outer.addLayout(column)
        column.setContentsMargins(gutter, 0, gutter, 0)
        column.setSpacing(0)
        self.header = header = QHBoxLayout()
        self.title = QLabel()
        self.title.setFont(font(27, QFont.Bold))
        self.title.setFixedHeight(88)
        header.addWidget(self.title, 1)
        self.tabs = QFrame()
        self.tabs.setObjectName("tabs")
        self.tabs.setAccessibleName("AirDrop")
        tabs = QHBoxLayout(self.tabs)
        tabs.setContentsMargins(4, 4, 4, 4)
        tabs.setSpacing(2)
        self.tab_buttons = {}
        for key, title in DROP_TABS.items():
            action = self._button(key, title, "plane" if key == "send" else key, 17)
            action.setFont(font(14, QFont.Medium))
            action.setFixedHeight(44)
            self.tab_buttons[key] = action
            tabs.addWidget(action)
        header.addWidget(self.tabs, 0, Qt.AlignVCenter)
        column.addLayout(header)
        line = QFrame()
        line.setObjectName("divider")
        line.setFixedHeight(1)
        column.addWidget(line)
        self.body = QWidget()
        # The editor keeps the inset canvas. AirDrop owns the full workspace width.
        (outer if show_airdrop else column).addWidget(self.body, 1)
        self.airdrop = None
        self.active_subpage = None
        self._mounted_subpages = set()
        if show_airdrop:
            self.setWindowTitle(f"{APP_NAME} · 离线预览")
            if pages is None:
                self.airdrop = AirDrop(gutter=gutter)
                self.history = TransferHistory(gutter=gutter)
                self.pods = AirPods(gutter)
                self.wifi = WiFi(gutter)
            else:
                self.airdrop, self.history, self.pods, self.wifi = pages(gutter)
            header.addWidget(self.wifi.edit)
            header.addWidget(self.wifi.detail.header, 1)
            self.wifi.detail_changed.connect(self.show_wifi_detail)
            self.pods.subpage_requested.connect(lambda sp: self.open_subpage("pods", sp))
            self.wifi.subpage_requested.connect(lambda sp: self.open_subpage("wifi", sp))
            QShortcut(QKeySequence("Esc"), self.wifi.detail.header, activated=self.wifi.close_details)
            content = QVBoxLayout(self.body)
            content.setContentsMargins(0, 0, 0, 0)
            content.addWidget(self.airdrop)
            content.addWidget(self.history)
            content.addWidget(self.pods)
            content.addWidget(self.wifi)
            content.addWidget(self.wifi.detail)
            self.setAcceptDrops(True)
            QShortcut(QKeySequence.Open, self, activated=self.pick_files)
            if pages is None:
                QShortcut(QKeySequence("Ctrl+Shift+D"), self.airdrop,
                          activated=self.airdrop.devices.simulate_departure)
        self.navigate("send")

        for index, key in enumerate(SECTIONS, 1):
            QShortcut(QKeySequence(f"Ctrl+{index}"), self, activated=self.nav[key].click)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=self.nav["settings"].click)
        QShortcut(QKeySequence("Ctrl+H"), self, activated=lambda: self.navigate("history"))

    def pick_files(self):
        if self.page in DROP_TABS:
            self.navigate("send")
            self.airdrop.files.pick()

    @staticmethod
    def local_files(event):
        paths = (Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile())
        return tuple(p for p in dict.fromkeys(paths) if p.is_file())

    def dragEnterEvent(self, event):
        if not self.airdrop or self.page not in DROP_TABS:
            return
        paths = self.local_files(event)
        if paths:
            self.airdrop.files.preview_drag(paths)
            self.dragMoveEvent(event)

    def dragMoveEvent(self, event):
        if not self.airdrop or self.page not in DROP_TABS:
            return
        field = self.airdrop.devices
        target = field.target_at(event.position().toPoint())
        if field.target is not target:
            field.highlight_target(target)
            self.airdrop.files.update_queue()
        event.setDropAction(Qt.CopyAction)
        event.accept()

    def dragLeaveEvent(self, event):
        if self.airdrop:
            self.airdrop.devices.highlight_target(None)
            self.airdrop.files.clear_drag()
        event.accept()

    def dropEvent(self, event):
        if not self.airdrop:
            return
        field = self.airdrop.devices
        target = field.target_at(event.position().toPoint())
        field.highlight_target(None)
        self.airdrop.files.clear_drag()
        if self.page in DROP_TABS:
            paths = self.local_files(event)
            if not paths:
                return
            if target is not None:
                # Direct drops use only the released files and the bubble under the cursor.
                field.direct_send.emit(target, paths)
            else:
                self.navigate("send")
                self.airdrop.files.add_paths(paths)
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def _button(self, key, title, icon_name, size):
        button = QPushButton("  " + title if title else "")
        button.setCheckable(True)
        button.setAccessibleName(title or "设置")
        button.setFocusPolicy(Qt.TabFocus)
        button.setIcon(symbol(icon_name, size))
        button.setIconSize(QSize(size, size))
        button.clicked.connect(lambda: self.navigate(key))
        return button

    def set_logo(self, path):
        icon = QIcon(str(path))
        self.setWindowIcon(icon)
        self.mark.setPixmap(icon.pixmap(QSize(36, 36), 3.0))

    def _sidebar(self):
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(212)
        stack = QVBoxLayout(rail)
        self.rail_layout = stack
        stack.setContentsMargins(14, 0, 14, 16)
        stack.setSpacing(6)
        brand = QHBoxLayout()
        brand.setContentsMargins(8, 0, 0, 0)
        brand.setSpacing(9)
        self.mark = QLabel()
        brand.addWidget(self.mark)
        name = QLabel(APP_NAME)
        name.setFont(font(22, QFont.Bold))
        name.setFixedHeight(88)
        brand.addWidget(name, 1)
        stack.addLayout(brand)
        self.nav = {}
        for key, title in SECTIONS.items():
            button = self._button(key, title, key, 22)
            button.setFont(font(16))
            button.setFixedHeight(48)
            self.nav[key] = button
            stack.addWidget(button)
        stack.addStretch(1)
        gear = self._button("settings", "", "settings", 20)
        gear.setObjectName("gear")
        gear.setFixedSize(52, 44)
        gear.setToolTip("设置  (Ctrl+,)")
        stack.addWidget(gear, 0, Qt.AlignLeft)
        self.nav["settings"] = gear
        return rail

    def open_subpage(self, section, subpage):
        if self.active_subpage and self.active_subpage[1] is not subpage:
            self.close_subpage()
        if self.wifi.selected is not None:
            self.wifi.close_details()
        if subpage not in self._mounted_subpages:
            self._mounted_subpages.add(subpage)
            self.header.addWidget(subpage.header, 1)
            self.body.layout().addWidget(subpage)
            QShortcut(QKeySequence("Esc"), subpage.header, activated=subpage.dismiss)
            subpage.closed.connect(lambda sp=subpage: self.close_subpage(sp))
        subpage._opened = True
        self.active_subpage = (section, subpage)
        self.title.setVisible(False)
        self.wifi.edit.setVisible(False)
        self.pods.setVisible(False)
        self.wifi.setVisible(False)
        subpage.header.setVisible(True)
        subpage.setVisible(True)

    def close_subpage(self, subpage=None):
        if self.active_subpage is None:
            return
        _, current = self.active_subpage
        if subpage is not None and current is not subpage:
            return
        self.active_subpage = None
        if current._opened:
            current._opened = False
            current.closed.emit()
        current.header.hide()
        current.hide()
        if self.wifi.selected is None:
            self.title.setVisible(True)
            self.pods.setVisible(self.page == "pods")
            self.wifi.setVisible(self.page == "wifi")
            self.wifi.edit.setVisible(self.page == "wifi")

    def show_wifi_detail(self, opened):
        if opened:
            self.close_subpage()
        self.title.setVisible(not opened)
        self.wifi.detail.header.setVisible(opened)
        self.wifi.detail.setVisible(opened)
        self.wifi.setVisible(self.page == "wifi" and not opened)
        self.wifi.edit.setVisible(self.page == "wifi" and not opened)

    def navigate(self, page):
        section = "send" if page in DROP_TABS else page
        if section not in self.nav:
            return
        # Keep keyboard focus on the activated button, never on a stale selection.
        if not any(b.hasFocus() for b in (self.nav.get(page), self.tab_buttons.get(page)) if b):
            self.setFocus()
        self.page = page
        if self.airdrop:
            self.close_subpage()
            self.airdrop.setVisible(page == "send")
            self.history.setVisible(page == "history")
            self.pods.setVisible(page == "pods")
            self.wifi.selected = None
            self.show_wifi_detail(False)
        self.title.setText(self.nav[section].accessibleName())
        self.tabs.setVisible(section == "send")
        for key, action in self.nav.items():
            action.setChecked(key == section)
        for key, action in self.tab_buttons.items():
            action.setChecked(key == page)
        self.page_changed.emit(page)


def set_taskbar_icon(window):
    """Windows uses ICON_BIG for the taskbar and ICON_SMALL for the caption."""
    if QApplication.platformName() != "windows":
        return
    from ctypes import windll, wintypes

    user32 = windll.user32
    send = user32.SendMessageW
    send.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    send.restype = wintypes.LPARAM
    destroy = user32.DestroyIcon
    destroy.argtypes = (wintypes.HICON,)
    wm_seticon, icon_big = 0x0080, 1
    image = QIcon(str(TASKBAR_LOGO)).pixmap(64, 64).toImage()
    handle = image.toHICON()
    if handle:
        send(int(window.winId()), wm_seticon, icon_big, handle)
        # Qt owns the original icons. Keep our extra HICON alive with the window.
        window.destroyed.connect(lambda: destroy(handle))


if __name__ == "__main__":
    if sys.platform == "win32":
        from ctypes import windll

        # Give the preview its own taskbar group, separate from pythonw.exe.
        windll.shell32.SetCurrentProcessExplicitAppUserModelID("appledows.Desktop.Preview")
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(str(TASKBAR_LOGO)))
    window = Preview()
    set_taskbar_icon(window)
    window.show()
    sys.exit(app.exec())
