"""AirPods controls reflect confirmed readings and the current Windows render endpoint."""
from PySide6.QtCore import QSignalBlocker, QTimer, Qt
from PySide6.QtWidgets import QPushButton, QSizePolicy, QWidget

from .airdrop import button, label, layout
from .device_pages import AirPods, group
from .transfers import clear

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
        self.devices = None
        self.name.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.name.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.name.setMaximumWidth(360)
        self.playback = QTimer(self)
        self.playback.setSingleShot(True)
        self.playback.timeout.connect(self.volume_changed)
        self.volume.valueChanged.connect(self.queue_volume)
        self.modes.buttons.idClicked.connect(self.choose)
        self.stack.addSpacing(12)
        self.info = note(self.stack, "")
        self.panel = group()
        self.stack.addWidget(self.panel)
        self.listing = layout(self.panel, vertical=True, spacing=4, margin=(12, 10, 12, 10))
        head = layout()
        self.search = button("搜索耳机", "link", self.scan)
        head.addWidget(self.search)
        head.addStretch()
        head.addWidget(button("蓝牙设置", "link", lambda: submit("bluetooth_settings")))
        self.listing.addLayout(head)
        self.rows = layout(vertical=True, spacing=4)
        self.listing.addLayout(self.rows)
        self.pause = button("摘耳暂停", "always", self.media)
        self.pause.setCheckable(True)
        self.listing.addWidget(self.pause)
        for btn in self.findChildren(QPushButton):
            if btn.accessibleName().startswith("实时翻译"):
                btn.caption.setText("实时翻译（Beta 版） · 暂不可用")

    def scan(self):
        self.submit("ear_search")

    def media(self):
        self.pause.setChecked(self.p["media"])
        self.submit("media", epoch=self.p["epoch"], enabled=not self.p["media"])

    def choose(self, index):
        self.select_reported()
        self.submit("mode", epoch=self.p["epoch"], mode=MODES[index])

    def select_reported(self):
        group = self.modes.buttons
        mode = self.p.get("reported")
        if mode in MODES and self.p["link"] == "ready":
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
        for part, key, prefix in (("左耳", "headphone" if single else "left", "" if single else "左 "),
                                  ("右耳", "right", "右 "), ("充电盒", "case", "")):
            cell = cells.get(key, {})
            self.cells[part].part = "耳机" if single and part == "左耳" else part
            self.cells[part].reading(cell.get("pct"), cell.get("charging"), prefix)
        self.select_reported()
        for i, mode in enumerate(MODES):
            btn = self.modes.buttons.button(i)
            available = ready and mode in p["allowed"]
            btn.setEnabled(available and not p["pending"])
            btn.setToolTip("" if available else "当前设备或会话不支持")
        state = LINK[p["link"]]
        if p["pending"]:
            state = "等待耳机确认"
        elif ready and not p["reported"]:
            state = "模式未确认"
        elif ready and p["reported"] == "off":
            state = "已关闭"
        self.mode_title.setText("聆听模式 · " + state)
        ears = "  ".join(side + {True: "入耳", False: "未入耳", None: "未知"}[val]
                         for side, val in zip(("左", "右"), p["in_ear"])) if ready and not single else ""
        self.info.setText(" · ".join(dict.fromkeys(filter(None, (p["model"], LINK[p["link"]], ears,
                          p["issue"], p.get("case_hint"), p.get("search_issue"), p["media_issue"], audio["issue"])))))
        self.search.setEnabled(not p.get("searching") and not p.get("connecting"))
        self.search.setText("搜索中…" if p.get("searching") else "搜索耳机")
        self.pause.setChecked(p["media"])
        self.pause.setEnabled(ready and not view["demo"] and p.get("ear_detection") is not False)
        self.pause.setText("摘耳暂停 · " + ("已开启" if p["media"] else "已关闭" if self.pause.isEnabled() else "暂不可用"))
        if self.devices != p["devices"]:
            self.devices = p["devices"]
            clear(self.rows)
            for d in self.devices:
                row = QWidget()
                line = layout(row)
                paired = d["kind"] == "paired"
                state = ("已连接" if d.get("connected") else "已配对") if paired else (
                    "附近广播" if d["kind"] == "broadcast" else "需配对")
                name = button(d["name"].replace("&", "&&") + " · " + state, "always",
                              lambda k=d["key"]: self.submit("ear_select", device=k), 38)
                name.setCheckable(True)
                name.setChecked(bool(d.get("selected")))
                name.setEnabled((paired and d.get("audio", True)) or d["kind"] == "broadcast")
                name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
                name.clicked.connect(lambda _, b=name, selected=bool(d.get("selected")): b.setChecked(selected))
                line.addWidget(name, 1)
                if paired and d.get("audio", True):
                    line.addWidget(button("连接控制" if d.get("connected") else "连接", "link",
                                          lambda k=d["key"]: self.submit("attach", device=k)))
                self.rows.addWidget(row)

    def edit_name(self):
        dialog, stack = self.sheet("耳机名称")
        note(stack, self.name.text() + " · " + self.p["model"])
        note(stack, "设备重命名暂不可用。当前服务没有写入耳机名称的接口。")
        stack.addWidget(button("完成", "action", dialog.accept))
        dialog.open()

    def configure(self, key):
        dialog, stack = self.sheet(self.OPTIONS[key][0])
        if key == "音频与路径":
            for device in self.audio["outputs"]:
                def choose(k=device["key"]):
                    self.submit("audio", action="output", key=k)
                    dialog.accept()
                entry = button(device["name"].replace("&", "&&"), "choice", choose, 40)
                entry.setCheckable(True)
                entry.setChecked(device["key"] == self.selected_output)
                stack.addWidget(entry)
            note(stack, self.audio["issue"] or "切换 Windows 默认播放设备，保留通讯设备设置。")
            settings = button("系统声音设置", "link", lambda: self.submit("sound_settings"))
            settings.setEnabled(not self.demo)
            stack.addWidget(settings)
        else:
            note(stack, "实时翻译暂不可用，未启用麦克风。" if key.startswith("实时翻译")
                 else "长按动作暂不可用。当前服务仅支持读取状态和切换聆听模式。")
            if key == "控制与手势" and "off" in self.p["allowed"] and not self.p["pending"]:
                epoch = self.p["epoch"]
                def turn_off():
                    self.submit("mode", epoch=epoch, mode="off")
                    dialog.accept()
                stack.addWidget(button("关闭噪声控制", "link", turn_off))
        stack.addWidget(button("完成", "action", dialog.accept))
        dialog.open()
