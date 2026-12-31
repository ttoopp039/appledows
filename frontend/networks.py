"""Wi-Fi page. Selection is always bound to the backend's current scan."""
from PySide6.QtWidgets import QLineEdit, QSizePolicy

from .airdrop import Toggle, button, label, layout
from .device_pages import WiFi, group, rule, signal_icon
from .headphones import note


class Networks(WiFi):
    NETWORKS = {}

    def __init__(self, gutter, submit):
        self.submit = submit
        self.state = {}
        self.items = {}
        self.snapshot = None
        self.editing_profiles = False
        super().__init__(gutter)
        self.detail.password.clicked.connect(self.new_password)
        self.subpage.closed.connect(self._subpage_closed)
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

    def _subpage_closed(self):
        self.editing_profiles = False

    def sync(self, state):
        if self.selected is not None and (state["power"] is False or self.state["source"] != state["source"]):
            self.close_details()
        if self.editing_profiles and (state["power"] is False or not state["profiles"] or self.state["source"] != state["source"]):
            self.subpage.dismiss()
        previous_profiles = self.state.get("profiles") if self.state else None
        self.state = state
        busy = state["busy"] not in ("", "status", "scan")
        self.power.setChecked(state["power"] is True)
        self.power.setEnabled(not busy and state["manage"] and state["power"] is not None)
        self.edit.setEnabled(not busy and bool(state["profiles"]))
        self.refresh_button.setEnabled(not busy and state["busy"] != "scan")
        self.refresh_button.setText("扫描中…" if state["busy"] == "scan" else "刷新")
        source = state["source"]
        self.source.setText(source)
        self.source.setVisible(bool(source))
        message = state["issue"] or ("" if source else "正在读取无线状态…")
        if state["source"] and not state["manage"]:
            message += " · 开关和网络管理需要 0.6.0 无线服务"
        elif state["power"] is False:
            message += " · 已关闭"
        elif state["power"] is None:
            message += " · 开关状态未知"
        if state["busy"] == "scan" and state["power"] and not state["networks"]:
            message += " · 正在搜索附近网络…"
        if busy:
            message += " · 正在切换开关…" if state["busy"] == "power" else " · 等待确认…"
        self.status.setText(message.removeprefix(" · "))
        self.connected.setEnabled(not busy)
        self.others.setEnabled(not busy)
        snapshot = (state["networks"], state["current"], state["power"])
        if self.snapshot != snapshot:
            self.snapshot = snapshot
            self.sync_rows(state)
        if self.selected is not None:
            self.refresh_details()
        if self.editing_profiles and state["profiles"] != previous_profiles:
            self._populate_profiles()

    def sync_rows(self, state):
        previous = self.items
        networks = sorted(state["networks"], key=lambda n: (n["signal"] is None, -(n["signal"] or 0)))
        current = state["current"]
        if current and not any(n["name"] == current for n in networks):
            networks.insert(0, dict(key="current", name=current, signal=None, security="安全类型未知",
                                    saved=False, open=False, supported=False))
        self.items = {n["key"]: n for n in networks}
        matches = [k for k, n in self.items.items() if n["name"] == current]
        self.current = next((k for k in matches if self.items[k].get("connected")),
                            matches[0] if matches else None)
        self.NETWORKS = {k: (3 if n["signal"] >= 70 else 2 if n["signal"] >= 40 else 1)
                         if n["signal"] is not None else 0 for k, n in self.items.items()}
        # Keep the same widgets on refresh even though an explicit scan rotates
        # selection keys. Never transfer a button to a different security profile.
        reusable = {}
        for key, row in self.rows.items():
            n = previous[key]
            identity = (n["name"], n["security"], n.get("profile"), n["saved"])
            reusable.setdefault(identity, []).append(row)
        self.rows = {}
        index = 0
        for key, net in self.items.items():
            identity = (net["name"], net["security"], net.get("profile"), net["saved"])
            matches = reusable.get(identity)
            row = matches.pop(0) if matches else self.network_row(key)
            row.network_key = key
            self.rows[key] = row
            active = self.current == key
            target = self.connected_list if active else self.other_list
            position = 0 if active else index
            if target.indexOf(row) != position:
                target.insertWidget(position, row)
                row.show()
            if not active:
                index += 1
            level = self.NETWORKS[key]
            if row.level != level:
                row.strength.setPixmap(signal_icon(level))
                row.strength.setAccessibleName(f"信号 {level} 格")
                row.level = level
            name = net["name"]
            row.join.setText(name.replace("&", "&&"))
            row.join.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            row.join.setToolTip(name + " · " + net["security"])
            row.info.setAccessibleName(name + " 网络详情")
            row.lock.setVisible(not net["open"] and net["security"] not in ("安全类型未知", "其他安全类型"))
            row.strength.setVisible(net["signal"] is not None)
            row.strength.setToolTip(str(net["signal"]) + "%" if net["signal"] is not None else "信号未知")
        for rows in reusable.values():
            for row in rows:
                if row is self.selected:
                    self.close_details()
                row.hide()
                row.setParent(None)
                row.deleteLater()
        self.refresh()
        for key, row in self.rows.items():
            row.join.setAccessibleName(("已连接 " if self.current == key else "加入 ") + self.items[key]["name"])

    def learn(self):
        self.editing_profiles = False
        self.subpage.clear()
        self.subpage.set_title("无线局域网")
        card = group()
        box = layout(card, vertical=True, margin=(20, 14, 20, 14))
        note(box, "Windows 模式控制所选网卡的软件开关。并发模式只开关上网连接，保留 AirDrop 所需无线接口。"
                  "切换网络可能短暂中断连接。已保存网络可以在编辑中管理。")
        self.subpage.stack.addWidget(card)
        self.open_subpage()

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
        page = self.detail if self.selected is not None else self
        dialog, content = page.sheet("加入网络")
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

    def profile(self, content, profile, title):
        line = layout(spacing=10, margin=(0, 7, 0, 7))
        caption = label(title, 15)
        caption.setFixedHeight(40)
        caption.setToolTip(title)
        caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        line.addWidget(caption, 1)
        toggle = Toggle()
        toggle.setChecked(profile["auto"])
        toggle.setAccessibleName("自动加入 " + profile["name"])
        toggle.setEnabled(self.state["manage"])
        line.addWidget(toggle)

        def change(action, enabled=None):
            self.submit("wifi", action=action, key=profile["key"], enabled=enabled)

        toggle.clicked.connect(lambda on: change("auto", on))
        forget = button("忘记", "link", lambda: change("forget"))
        forget.setEnabled(self.state["manage"])
        forget.setToolTip("删除已保存网络，可能会断开连接")
        line.addWidget(forget)
        content.addLayout(line)

    def _populate_profiles(self):
        self.subpage.clear()
        self.subpage.set_title("已保存网络")
        hint = note(self.subpage.stack, "右侧开关控制自动加入。忘记网络会删除已保存的连接配置。")
        hint.setContentsMargins(20, 0, 20, 0)
        card = group()
        rows = layout(card, vertical=True, margin=(20, 0, 20, 0))
        for i, profile in enumerate(self.state["profiles"]):
            if i:
                rows.addWidget(rule())
            self.profile(rows, profile, profile["name"])
        self.subpage.stack.addWidget(card)

    def edit_networks(self):
        self.editing_profiles = True
        self._populate_profiles()
        self.open_subpage()

    def selected_profile(self):
        net = self.items[self.selected.network_key]
        if self.state["manage"] and net["saved"]:
            name = net.get("profile") or net["name"]
            return next((p for p in self.state["profiles"] if p["name"] == name), None)

    def refresh_details(self):
        key = self.selected.network_key
        net = self.items[key]
        active = key == self.current
        profile = self.selected_profile()
        signal = "未知" if net["signal"] is None else f'{net["signal"]}%'
        busy = self.state["busy"] not in ("", "status", "scan")
        message = self.state["issue"]
        if busy:
            message = "正在等待无线服务确认…"
        elif not active and not net["supported"] and not message:
            message = "当前安全类型暂不支持，请使用 Windows 网络设置。"
        self.detail.display(net["name"], active, net["security"], signal, self.NETWORKS[key],
                            auto=profile["auto"] if profile else None, supported=net["supported"],
                            new_password=not active and net["supported"] and net["saved"] and net.get("password", False),
                            busy=busy, message=message)

    def change_auto(self, enabled):
        if profile := self.selected_profile():
            self.detail.auto.setChecked(profile["auto"])
            self.submit("wifi", action="auto", key=profile["key"], enabled=enabled)

    def forget_network(self):
        if profile := self.selected_profile():
            self.submit("wifi", action="forget", key=profile["key"])

    def change_connection(self):
        key = self.selected.network_key
        if key == self.current:
            self.submit("wifi", action="disconnect", key=self.items[key]["name"])
        else:
            self.connect_to(key)

    def new_password(self):
        self.password_sheet(self.items[self.selected.network_key])
