"""Wi-Fi page. Selection is always bound to the backend's current scan."""
from PySide6.QtWidgets import QLineEdit, QSizePolicy

from .airdrop import FileList, Toggle, button, label, layout
from .device_pages import WiFi
from .headphones import note
from .transfers import clear


class Networks(WiFi):
    NETWORKS = {}

    def __init__(self, gutter, submit):
        self.submit = submit
        self.state = {}
        self.items = {}
        self.snapshot = None
        super().__init__(gutter)
        self.power.clicked.connect(self.toggle_power)
        self.power.setChecked(False)
        self.power.setEnabled(False)
        self.edit.setEnabled(False)
        self.power.setToolTip("切换无线局域网")
        self.refresh_button = button("刷新", "link", self.scan, 30)
        self.refresh_button.setParent(self.widget())
        self.status = label("", 13, "muted")
        self.status.setWordWrap(True)
        bar = layout(spacing=10, margin=(18, 6, 16, 0))
        bar.addWidget(self.status, 1)
        bar.addWidget(self.refresh_button)
        self.stack.insertLayout(1, bar)

    def scan(self):
        self.submit("wifi", action="scan")

    def toggle_power(self, enabled):
        self.power.setChecked(bool(self.state.get("power")))
        self.submit("wifi", action="power", enabled=enabled)

    def sync(self, state):
        self.state = state
        busy = state["busy"] not in ("", "status")
        self.power.setChecked(state["power"] is True)
        self.power.setEnabled(not busy and state["manage"] and state["power"] is not None)
        self.edit.setEnabled(not busy and bool(state["profiles"]))
        self.refresh_button.setEnabled(not busy)
        self.refresh_button.setText("扫描中…" if state["busy"] == "scan" else "刷新")
        message = state["issue"] or state["source"] or "正在读取无线状态…"
        if state["source"] and not state["manage"]:
            message += " · 开关和网络管理需要 0.6.0 无线服务"
        elif state["power"] is False:
            message += " · 已关闭"
        elif state["power"] is None:
            message += " · 开关状态未知"
        if busy and state["busy"] != "scan":
            message += " · 等待确认…"
        self.status.setText(message)
        self.connected.setEnabled(not busy)
        self.others.setEnabled(not busy)
        snapshot = (state["networks"], state["current"], state["power"])
        if self.snapshot == snapshot:
            return
        self.snapshot = snapshot
        clear(self.connected_list)
        clear(self.other_list)
        self.rows = {}
        networks = list(state["networks"])
        current = state["current"]
        if current and not any(n["name"] == current for n in networks):
            networks.insert(0, dict(key="current", name=current, signal=None, security="安全类型未知",
                                    saved=False, open=False, supported=False))
        self.items = {n["key"]: n for n in networks}
        self.current = next((k for k, n in self.items.items() if n["name"] == current), None)
        self.NETWORKS = {k: (3 if n["signal"] >= 70 else 2 if n["signal"] >= 40 else 1)
                         if n["signal"] is not None else 0 for k, n in self.items.items()}
        for key, net in self.items.items():
            row = self.rows[key] = self.network_row(key)
            name = net["name"]
            row.join.setText(name.replace("&", "&&"))
            row.join.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            row.join.setToolTip(name + " · " + net["security"])
            row.info.setAccessibleName(name + " 网络详情")
            row.lock.setVisible(not net["open"] and net["security"] not in ("安全类型未知", "其他安全类型"))
            row.strength.setVisible(net["signal"] is not None)
            row.strength.setToolTip(str(net["signal"]) + "%")
        self.refresh()
        for key, row in self.rows.items():
            row.join.setAccessibleName(("已连接 " if self.current == key else "加入 ") + self.items[key]["name"])

    def learn(self):
        dialog, content = self.sheet("无线局域网")
        note(content, "Windows 模式控制所选网卡的软件开关。并发模式只开关上网连接，保留 AirDrop 所需无线接口。"
                      "切换网络可能短暂中断连接。已保存网络可以在编辑中管理。")
        content.addWidget(button("好", "action", dialog.accept))
        dialog.open()

    def connect_to(self, key):
        net = self.items.get(key)
        if not net:
            return self.scan()
        if key == self.current or not net["supported"]:
            return self.details(key)
        if net["saved"] or not net["password"]:
            self.submit("wifi", action="connect", key=key)
        else:
            self.password_sheet(net)

    def password_sheet(self, net):
        dialog, content = self.sheet("加入网络")
        note(content, net["name"] + " · " + net["security"])
        entry = QLineEdit()
        entry.setEchoMode(QLineEdit.Password)
        entry.setAccessibleName("Wi-Fi 密码")
        entry.setPlaceholderText("Wi-Fi 密码")
        entry.setMaxLength(64)
        content.addWidget(entry)

        def join():
            secret = entry.text()
            entry.clear()
            dialog.accept()
            self.submit("wifi", action="connect", key=net["key"], password=secret)

        done = button("加入", "action", join, 36)
        done.setDefault(True)
        done.setEnabled(False)
        entry.textChanged.connect(lambda text: done.setEnabled(bool(text)))
        dialog.finished.connect(lambda _: entry.clear())
        content.addWidget(done)
        dialog.open()
        entry.setFocus()

    def profile(self, content, profile, dialog, title):
        line = layout(spacing=6)
        caption = label(title, 14)
        caption.setToolTip(title)
        caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        line.addWidget(caption, 1)
        toggle = Toggle()
        toggle.setChecked(profile["auto"])
        toggle.setAccessibleName("自动加入 " + profile["name"])
        toggle.setEnabled(self.state["manage"])
        line.addWidget(toggle)

        def change(action, enabled=None):
            dialog.accept()
            self.submit("wifi", action=action, key=profile["key"], enabled=enabled)

        toggle.clicked.connect(lambda on: change("auto", on))
        forget = button("忘记", "link", lambda: change("forget"))
        forget.setEnabled(self.state["manage"])
        forget.setToolTip("删除已保存网络，可能会断开连接")
        line.addWidget(forget)
        content.addLayout(line)

    def edit_networks(self):
        dialog, content = self.sheet("已保存网络")
        note(content, "右侧开关控制自动加入。忘记网络会删除已保存的连接配置。")
        listing = FileList()
        listing.setFixedHeight(min(340, 48 * len(self.state["profiles"])))
        content.addWidget(listing)
        for profile in self.state["profiles"]:
            self.profile(listing.rows, profile, dialog, profile["name"])
        content.addWidget(button("完成", "action", dialog.accept, 36))
        dialog.open()

    def details(self, key):
        net = self.items[key]
        active = key == self.current
        dialog, content = self.sheet("网络详情")
        note(content, net["name"])
        signal = "未知" if net["signal"] is None else str(net["signal"]) + "%"
        note(content, ("已连接" if active else "未连接") + " · " + net["security"] + " · 信号 " + signal)
        for profile in self.state["profiles"]:
            if profile["name"] == net.get("profile", net["name"]):
                self.profile(content, profile, dialog, "自动加入")
                break

        def change():
            dialog.accept()
            if active:
                self.submit("wifi", action="disconnect", key=net["name"])
            else:
                self.connect_to(key)

        if active or net["supported"]:
            content.addWidget(button("断开连接" if active else "加入网络", "action", change, 36))
        else:
            note(content, "当前安全类型暂不支持，请使用 Windows 网络设置。")
        if net.get("saved") and net.get("password") and not active:
            content.addWidget(button("使用新密码", "link", lambda: (dialog.accept(), self.password_sheet(net))))
        dialog.open()
