"""AirPods controls reflect confirmed readings and the current Windows render endpoint."""
from PySide6.QtCore import QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QSizePolicy

from .airdrop import Toggle, button, label, layout, line_icon, typeface
from .device_pages import BLUE, CHECK, AirPods, glyph, group, rule

MODES = ("transparency", "adaptive", "anc")
LINK = dict(waiting="等待 Windows 连接", starting="正在启动", stale="数据已过期", nearby="附近广播 · 估算",
            paired="已配对", linked="系统已连接", syncing="同步中", ready="已连接", disconnected="已断开",
            unavailable="不可用")


def note(stack, text):
    widget = label(text, 13, "muted")
    widget.setWordWrap(True)
    stack.addWidget(widget)
    return widget


class Headphones(AirPods):
    def __init__(self, gutter, submit):
        self.submit = submit
        super().__init__(gutter, preview=False)
        self.p = {}
        self.audio = {}
        self.selected_output = None
        self.devices = {}
        self.connecting = False
        self.search_complete = False
        self.name.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.name.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.name.setMaximumWidth(360)
        self.playback = QTimer(self)
        self.playback.setSingleShot(True)
        self.playback.timeout.connect(self.volume_changed)
        self.volume.valueChanged.connect(self.queue_volume)
        self.mode_title.hide()
        self.modes.buttons.idClicked.connect(self.choose)
        self.mode_request = QTimer(self)
        self.mode_request.setSingleShot(True)
        self.mode_request.timeout.connect(self.sync_modes)
        self.queued_mode = None
        self.sent_mode = None
        self.radio_on = False
        self.mode_choices = ()
        self.info = note(self.detail_stack, "")
        self.info.setContentsMargins(10, 8, 10, 0)
        self.search = self.finder.scan
        self.finder.bluetooth_requested.connect(lambda: submit("bluetooth_settings"))
        self.finder.dismissed.connect(self.stop_browsing)
        self.browsing = False
        self.connection = None
        self.pause = None
        self.reading = None
        self.subpage.closed.connect(self._subpage_closed)
        self.show_search(False)

    def _subpage_closed(self):
        self.pause = None
        self.reading = None

    def stop_browsing(self):
        self.browsing = False

    def open_search(self):
        self.browsing = True
        self.show_search(True)
        self.sync_search()
        self.scan()

    def scan(self):
        if not self.p.get("searching") and not self.p.get("connecting"):
            self.submit("ear_search")

    def pick_device(self, key):
        device = self.devices.get(key)
        if not device or self.p.get("connecting") or self.finder.closing:
            return
        if device.get("active") and self.connection:
            self.finder.dismiss()
        elif device["kind"] == "paired":
            self.submit("attach", device=key)
        elif device["kind"] == "broadcast":
            if self.connection:
                self.finder.hint.setText("附近广播无法确认归属，请在蓝牙设置中配对后连接")
            else:
                self.submit("ear_select", device=key)
        elif not self.demo:
            self.submit("bluetooth_settings")
        else:
            self.finder.hint.setText("离线演示中无法配对新耳机")

    def sync_search(self):
        p = self.p
        connected = (p["link"] in ("ready", "linked", "syncing") and
                     p["source"] not in ("none", "ble"))
        # Windows can retain an ACL connection after the AirPods channel closes.
        # A newly opened control pipe is not a device report either.
        if p["source"] == "windows":
            connected = connected and not p["model"] and any(
                d.get("selected") and d.get("connected") for d in p["devices"])
        elif p["source"] == "aap":
            connected = p["link"] == "ready"
        identity = (p["epoch"], p["name"], p["source"]) if connected else None
        if identity != self.connection:
            self.browsing = False
            self.connection = identity
        if connected and (not self.browsing or self.finder.closing):
            if not self.finder.isHidden():
                self.finder.dismiss()
            return
        searching, connecting = p.get("searching", False), p.get("connecting", False)
        devices = {d["key"]: d for d in p["devices"] if d.get("audio", True) and not d.get("stale")}
        if devices != self.devices or connecting != self.connecting:
            self.devices = devices
            self.connecting = connecting
            self.finder.update_devices(devices, connecting)
        self.show_search(connected)
        self.finder.bluetooth.setVisible(not self.demo and self.radio_on)
        issue = p.get("search_issue") or ""
        if not issue and (connected or p["link"] not in ("nearby", "waiting", "linked")):
            issue = p["issue"]
        if not issue and p["link"] == "nearby" and any(d.get("selected") for d in devices.values()):
            parts = {"left": "左耳", "right": "右耳", "case": "充电盒", "headphone": "耳机"}
            readings = [f'{parts[c["part"]]} {c["pct"]}%' for c in p["cells"]
                        if not c.get("stale") and c["pct"] is not None]
            issue = "附近广播 · 电量估算  " + "  ".join(readings) if readings else p["issue"]
        if not issue and not devices and self.search_complete and not searching:
            issue = "未找到耳机，请打开充电盒并靠近电脑后重试"
        self.finder.set_state(searching, connecting, issue)

    def media(self, epoch):
        if self.pause:
            self.pause.setChecked(self.p["media"])
        if epoch == self.p["epoch"]:
            self.submit("media", epoch=epoch, enabled=not self.p["media"])

    def choose(self, index):
        mode = MODES[index]
        if self.mode_request.isActive() or self.p["pending"]:
            active = self.p["pending"] or self.sent_mode
            self.queued_mode = None if mode == active else mode
            return
        if mode == self.p["reported"]:
            return
        # Bridge the gap before the worker publishes its pending mode.
        self.sent_mode = mode
        self.mode_request.start(5500)
        self.submit("mode", epoch=self.p["epoch"], mode=mode)

    def sync_modes(self):
        p = self.p
        group = self.modes.buttons
        waiting = self.mode_request.isActive()
        ready = p["link"] == "ready" and p["source"] in ("demo", "aap") and bool(p["epoch"])
        # The service hides its choices while a write is outstanding.
        if not ready or not p["pending"]:
            self.mode_choices = tuple(p["allowed"]) if ready else ()
        for i, name in enumerate(MODES):
            btn = group.button(i)
            available = ready and name in self.mode_choices
            btn.setEnabled(available)
            btn.setToolTip("" if available or p["pending"] else "当前设备或会话不支持")
        if waiting or (p["pending"] and self.queued_mode):
            return
        if self.queued_mode:
            target, self.queued_mode = self.queued_mode, None
            if target in self.mode_choices and target != p["reported"]:
                self.choose(MODES.index(target))
                return
        mode = p["pending"] if p["pending"] in MODES else p["reported"]
        if mode in MODES and p["link"] == "ready":
            group.button(MODES.index(mode)).setChecked(True)
        elif group.checkedButton():
            group.setExclusive(False)
            group.checkedButton().setChecked(False)
            group.setExclusive(True)

    def queue_volume(self, value):
        if self.selected_output:
            self.playback.start(75)

    def volume_changed(self):
        self.submit("audio", action="volume", key=self.selected_output, value=self.volume.value())

    def sync(self, view):
        p, audio = view["pods"], view["audio"]
        radio_stopped = self.radio_on and not view["radios"]["ear"]["enabled"]
        self.radio_on = view["radios"]["ear"]["enabled"]
        if not self.radio_on or p["devices"]:
            self.search_complete = False
        elif self.p.get("searching") and not p.get("searching"):
            self.search_complete = True
        if p["epoch"] != self.p.get("epoch") or p["link"] != "ready" or radio_stopped:
            self.queued_mode = None
            self.mode_choices = ()
            self.mode_request.stop()
        if self.mode_request.isActive() and (p["pending"] or
                any(p[k] != self.p[k] for k in ("epoch", "reported", "issue"))):
            self.mode_request.stop()
        self.p, self.audio = p, audio
        self.demo = view["demo"]
        if self.selected_output != audio["current"]:
            self.playback.stop()
            self.volume.setSliderDown(False)
        self.selected_output = audio["current"]
        output = next((o["name"] for o in audio["outputs"] if o["key"] == self.selected_output), "")
        self.audio_title.setText("音量" + (" · 静音" if audio["muted"] else "") + (" · " + output[:24] if output else ""))
        self.audio_title.setToolTip(output or audio["issue"])
        self.volume.setToolTip(output or audio["issue"])
        self.volume.setEnabled(audio["volume"] is not None)
        self.volume.set_muted(bool(audio.get("muted")))
        if not self.playback.isActive() and not self.volume.isSliderDown():
            with QSignalBlocker(self.volume):
                self.volume.setValue(audio["volume"] or 0)
            self.percent.setText("—" if audio["volume"] is None else f'{audio["volume"]}%')
        ready = p["link"] == "ready" and p["source"] in ("demo", "aap") and bool(p["epoch"])
        name = p["name"] or p["model"] or LINK[p["link"]]
        self.name.setText(name)
        self.name.setToolTip(name + " · " + p["model"])
        self.rename.setAccessibleName("名称 " + name)
        cells = {c["part"]: c for c in p["cells"] if not c.get("stale")} if p["link"] not in (
            "disconnected", "stale", "unavailable", "waiting", "paired") else {}
        single = "headphone" in cells or "Max" in p["model"]
        self.cells["右耳"].setVisible(not single)
        for part, key in (("左耳", "headphone" if single else "left"),
                          ("右耳", "right"), ("充电盒", "case")):
            cell = cells.get(key, {})
            self.cells[part].part = "耳机" if single and part == "左耳" else part
            self.cells[part].reading(cell.get("pct"), cell.get("charging"))
        self.sync_modes()
        self.sync_search()
        self.can_pause = ready and not self.demo and p.get("ear_detection") is not False
        if p.get("ear_detection") is False:
            ears = "耳机已关闭检测"
        elif not ready or single or not any(v is not None for v in p["in_ear"]):
            ears = "未获取佩戴状态"
        else:
            ears = "  ·  ".join(side + {True: "已入耳", False: "未入耳", None: "未知"}[val]
                               for side, val in zip(("左耳", "右耳"), p["in_ear"]))
        self.ear_state.setVisible(not single)
        self.ear_details = ears
        if self.pause:
            if self.pause_epoch != p["epoch"] or not ready:
                self.subpage.dismiss()
            else:
                self.pause.setChecked(p["media"])
                self.pause.setEnabled(self.can_pause)
                self.reading.setText(ears)
        issues = filter(None, (p["issue"], p.get("case_hint"), p["media_issue"], audio["issue"]))
        self.info.setText(" · ".join(dict.fromkeys(issues)))
        self.info.setVisible(bool(self.info.text()))

    def edit_name(self):
        self.subpage.clear()
        self.subpage.set_title("耳机名称")
        card = group()
        rows = layout(card, vertical=True, margin=(20, 0, 20, 0))
        for i, (title, value) in enumerate((("名称", self.name.text()), ("型号", self.p["model"] or "—"))):
            if i:
                rows.addWidget(rule())
            line = layout(spacing=10)
            caption = label(title, 15)
            caption.setFixedHeight(50)
            line.addWidget(caption, 1)
            line.addWidget(label(value, 15, "muted"))
            rows.addLayout(line)
        self.subpage.stack.addWidget(card)
        hint = note(self.subpage.stack, "设备重命名暂不可用。当前服务没有写入耳机名称的接口。")
        hint.setContentsMargins(20, 0, 20, 0)
        self.open_subpage()

    def configure(self, key):
        self.subpage.clear()
        self.subpage.set_title("入耳检测" if key == "入耳检测" else self.OPTIONS[key][0])
        stack = self.subpage.stack
        if key == "音频与路径":
            card = group()
            rows = layout(card, vertical=True, margin=(20, 2, 20, 2))
            for i, device in enumerate(self.audio["outputs"]):
                if i:
                    rows.addWidget(rule())
                def choose(k=device["key"]):
                    self.submit("audio", action="output", key=k)
                    self.subpage.dismiss()
                selected = device["key"] == self.selected_output
                entry = button("", "network", choose, 50)
                entry.setCheckable(True)
                entry.setChecked(selected)
                row = layout(entry, spacing=10)
                text = label(device["name"], 15)
                text.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                text.setToolTip(device["name"])
                if selected:
                    text.setStyleSheet(f"color: {BLUE};")
                row.addWidget(text, 1)
                if selected:
                    row.addWidget(glyph(line_icon(CHECK, 20, BLUE)))
                rows.addWidget(entry)
            stack.addWidget(card)
            hint = note(stack, self.audio["issue"] or "切换 Windows 默认播放设备，保留通讯设备设置。")
            hint.setContentsMargins(20, 0, 20, 0)
            settings = button("系统声音设置", "networkAction", lambda: self.submit("sound_settings"), 50)
            settings.setFont(typeface(15, QFont.Medium))
            settings.setEnabled(not self.demo)
            stack.addWidget(settings)
            if "off" in self.p["allowed"] and not self.p["pending"]:
                epoch = self.p["epoch"]
                def turn_off():
                    self.submit("mode", epoch=epoch, mode="off")
                    self.subpage.dismiss()
                off = button("关闭噪声控制", "networkAction", turn_off, 50)
                off.setFont(typeface(15, QFont.Medium))
                stack.addWidget(off)
        else:
            status_card = group()
            status_row = layout(status_card, margin=(20, 0, 20, 0))
            caption = label("佩戴状态", 15)
            caption.setFixedHeight(50)
            status_row.addWidget(caption, 1)
            self.reading = label(self.ear_details, 15, "muted")
            status_row.addWidget(self.reading)
            stack.addWidget(status_card)
            toggle_card = group()
            line = layout(toggle_card, margin=(20, 7, 20, 7))
            toggle_label = label("摘耳暂停", 15)
            toggle_label.setFixedHeight(36)
            line.addWidget(toggle_label, 1)
            self.pause = Toggle()
            self.pause.setAccessibleName("摘耳暂停")
            self.pause_epoch = self.p["epoch"]
            self.pause.setChecked(self.p["media"])
            self.pause.setEnabled(self.can_pause)
            self.pause.clicked.connect(lambda _, epoch=self.pause_epoch: self.media(epoch))
            line.addWidget(self.pause)
            stack.addWidget(toggle_card)
            hint = note(stack, "仅在当前耳机会话内生效。" if self.can_pause else
                        "需要已连接且支持入耳检测的真实耳机。")
            hint.setContentsMargins(20, 0, 20, 0)
        self.open_subpage()
