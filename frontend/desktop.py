"""Production shell. Only Runtime owns the hardware adapters and transfer state."""
from PySide6.QtCore import QTimer, Qt
from time import monotonic
from PySide6.QtWidgets import QApplication

from poddesk import __version__
from .airdrop import Toggle, button, label, layout
from .device_pages import SettingsPage, group
from .headphones import Headphones, note
from .networks import Networks
from .preview import Preview
from .transfers import ACTIVE, History, Transfers


class Settings(SettingsPage):
    def __init__(self, gutter, submit):
        super().__init__(gutter)
        self.switches = {}
        self.details = {}
        self.submit = submit
        for key, name in [("airdrop", "AirDrop"), ("localsend", "LocalSend"),
                          ("ear", "蓝牙耳机"), ("demo", "离线演示")]:
            panel = group()
            box = layout(panel, vertical=True, spacing=4, margin=(20, 10, 20, 12))
            row = layout()
            row.addWidget(label(name, 16), 1)
            switch = self.switches[key] = Toggle()
            switch.setChecked(False)
            switch.setAccessibleName(name)
            switch.clicked.connect(lambda on, module=key: self.toggle(module, on))
            row.addWidget(switch)
            box.addLayout(row)
            self.details[key] = note(box, "")
            if key == "airdrop":
                self.wake = button("重新连接无线接口", "link", lambda: submit("wake"))
                box.addWidget(self.wake)
            self.stack.addWidget(panel)
            self.stack.addSpacing(12)
        self.folder = button("打开接收文件夹", "link", lambda: submit("open_folder"))
        self.stack.addWidget(self.folder)
        self.location = note(self.stack, "")
        self.stack.addSpacing(14)
        note(self.stack, "appledows  " + __version__ + "  ·  关闭窗口后可从系统托盘退出")

    def toggle(self, key, on):
        self.switches[key].setChecked(not on)
        if key == "demo":
            self.submit("demo", enabled=on)
        elif key == "airdrop":
            self.submit("airdrop", mode="always" if on else "off", allow_wake=on and not self.demo)
        else:
            self.submit("toggle", module=key, enabled=on)

    def sync(self, view):
        self.demo = view["demo"]
        for key, radio in view["radios"].items():
            self.switches[key].setChecked(radio["enabled"])
            hint = {"airdrop": " · 开启可能短暂中断 Wi-Fi", "localsend": " · 仅在可信网络使用"}.get(key, "")
            self.details[key].setText(radio["detail"] + hint)
        self.switches["demo"].setChecked(self.demo)
        self.details["demo"].setText("切换模式会关闭连接并清空待发列表。演示不会操作设备或发送文件。")
        self.folder.setEnabled(not self.demo)
        self.location.setText("演示不保存文件" if self.demo else view["folder"])
        self.wake.setVisible(view["can_wake"])


class MainWindow(Preview):
    def __init__(self, dispatch, *, switch_demo=False):
        self.dispatch = dispatch
        self.state = {}
        self.pair = None
        self.last_wifi_scan = float("-inf")
        self.scan_pending = False
        super().__init__(pages=self.pages)
        self.app_title = f"appledows {__version__} · 音频流转测试版" if switch_demo else "appledows"
        self.setWindowTitle(self.app_title)
        from .smart_switch import SmartSwitch
        self.switch = SmartSwitch(self.pods)
        self.settings = Settings(32, self.submit)
        self.body.layout().addWidget(self.settings)
        self.settings.hide()
        self.notice = label("", 13, "muted")
        self.notice.setParent(self)
        self.notice.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.notice.setStyleSheet("color:#155fc3;background:#dfedff;border-radius:10px;padding:8px 12px;")
        self.notice.setWordWrap(True)
        self.notice.hide()
        self.page_changed.connect(self.changed)
        self.poll = QTimer(self)
        self.poll.setInterval(1800)
        self.poll.timeout.connect(self.refresh_visible)
        self.poll.start()
        self.body.setEnabled(False)
        self.wifi.edit.setEnabled(False)

    def pages(self, gutter):
        return [cls(gutter, self.submit) for cls in (Transfers, History, Headphones, Networks)]

    def submit(self, op, **kwargs):
        if op == "wifi":
            self.scan_pending = kwargs.get("action") == "scan"
        self.dispatch(dict(op=op, **kwargs))

    def changed(self, page):
        self.settings.setVisible(page == "settings")
        if page == "wifi":
            state = self.state.get("wifi", {})
            if not state.get("busy"):
                if state.get("source") and monotonic() - self.last_wifi_scan < 8:
                    self.submit("wifi", action="status")
                else:
                    self.wifi.scan()
        elif page == "pods":
            self.submit("audio", action="read")
        elif page == "history" and self.state:
            self.history.sync(self.state)

    def refresh_visible(self):
        if self.isVisible() and self.state:
            if self.page == "pods":
                self.submit("audio", action="read")
            elif (self.page == "wifi" and not self.state["wifi"]["busy"] and not self.state["offers"]
                  and not any(j["phase"] in ACTIVE for j in self.state["jobs"])
                  and not QApplication.activeModalWidget()):
                self.submit("wifi", action="status")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "notice"):
            self.place_notice()

    def place_notice(self):
        self.notice.setFixedWidth(min(540, self.width()-248))
        self.notice.adjustSize()
        self.notice.move((self.width()+212-self.notice.width())//2,
                         self.height()-self.notice.height()-12)
        self.notice.raise_()

    def render(self, view):
        old = self.state
        self.state = view
        self.body.setEnabled(True)
        self.setWindowTitle(self.app_title + (" · 离线演示" if view["demo"] else ""))
        if old and old["demo"] != view["demo"]:
            self.close_subpage()
            if modal := QApplication.activeModalWidget():
                modal.close()
            self.changed(self.page)
        self.airdrop.sync(view)
        if self.page == "history" or old.get("demo") != view["demo"]:
            self.history.sync(view)
        self.pods.sync(view)
        self.switch.sync()
        current_wifi = view["wifi"]
        previous_wifi = old.get("wifi", {})
        if current_wifi != previous_wifi and not current_wifi["busy"]:
            if (self.scan_pending or previous_wifi.get("busy") == "scan") and not current_wifi["issue"]:
                self.last_wifi_scan = monotonic()
            self.scan_pending = False
        if current_wifi != old.get("wifi"):
            self.wifi.sync(current_wifi)
        self.settings.sync(view)
        pods = view["pods"]
        pair = next((d["key"] for d in pods["devices"] if d.get("kind") == "paired"
                     and d.get("selected") and d.get("connected") and d.get("model")), None
                    ) if not view["demo"] and pods["source"] in ("windows", "aap") else None
        connected = pair and self.pair != pair
        self.pair = pair
        if (connected and self.page != "pods" and not view["offers"] and not view["files"]
                and not any(j["phase"] in ACTIVE for j in view["jobs"]) and not QApplication.activeModalWidget()):
            self.navigate("pods")
        message = view["notice"]
        if view["offers"] and self.page != "send":
            message = "有待处理的投送请求，请前往 AirDrop 查看"
        if message.startswith("演示模式 ·"):
            message = ""
        self.notice.setText(message)
        self.notice.setVisible(bool(message))
        if message:
            self.place_notice()
