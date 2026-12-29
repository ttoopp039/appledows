"""appledows desktop. All device and protocol effects go through dispatch."""
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QActionGroup, QFontDatabase, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMenu, QProgressBar

from .art import Art, FOLDER, PODS, INK, TEAL, MINT, MUTED, glyph, icon
from .parts import (STYLES, badge, box, button, fill, font, label, put, replace, row,
                    rule, scroll, size_text)
from .wireless import WifiPanel


PAGES = {"send": ("文件投送", "share"), "pods": ("耳机控制", "audio"),
         "wifi": ("Wi-Fi", "wifi"),
         "history": ("传输记录", "clock"), "settings": ("连接设置", "tune")}
PROTOCOL = {"localsend": "LocalSend", "airdrop": "AirDrop", "ear": "蓝牙耳机"}
AIRDROP_MODES = {"always": "常开", "15min": "15分钟", "off": "关闭"}
LINK = {"waiting": "等待连接", "paired": "已配对 · 未连接", "unavailable": "不可用", "starting": "正在启动蓝牙", "disconnected": "未连接", "nearby": "附近发现",
        "linked": "系统已连接", "syncing": "同步中", "ready": "已就绪", "stale": "数据已过期"}
SOURCE = {"windows": "Windows 蓝牙", "none": "无数据", "demo": "模拟设备", "ble": "蓝牙广播 · 估算",
          "external": "WAirPods · 只读", "aap": "AAP 实时连接"}
MODE = {"anc": "降噪", "transparency": "通透", "adaptive": "自适应", "off": "关闭"}
PART = {"left": "左耳", "right": "右耳", "case": "充电盒", "headphone": "耳机"}
PHASE = {"queued": "排队中", "asking": "等待同意", "sending": "发送中", "finishing": "等待回执",
         "receiving": "接收中", "sent": "已发送", "stored": "已保存", "partial": "部分送达",
         "declined": "已拒绝", "cancelled": "已取消", "unconfirmed": "未收到回执",
         "failed": "失败", "interrupted": "已中断"}
ACTIVE = {"queued", "asking", "sending", "finishing", "receiving"}
SCENARIOS = {"overlap": "收件时开盒", "unconfirmed": "回执丢失", "switch": "同名换机",
             "readonly": "只读状态", "headphone": "头戴耳机", "offline": "全部离线"}


def percent(cell):
    return "—" if cell["pct"] is None else f"{cell['pct']}%"


def info(title, sub, size=14):
    return put(box(space=2), label(title, size, bold=True, elide=True),
               label(sub, 12, MUTED, elide=True))


def header(title, tail=None):
    return put(row(), label(title, 16, bold=True), 1, tail)


class MainWindow(QMainWindow):
    def __init__(self, dispatch, offline=False):
        super().__init__()
        # Unlike the Windows platform, Qt's offscreen plugin has no system fonts.
        if QApplication.platformName() == "offscreen" and "Microsoft YaHei UI" not in QFontDatabase.families():
            import os
            for filename in ("msyh.ttc", "msyhbd.ttc"):
                path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / filename
                if path.exists():
                    QFontDatabase.addApplicationFont(str(path))
        self.dispatch = dispatch
        self.offline = offline
        self.state = {}
        self._connected_pair = None
        self.page = "send"
        self.selected = None
        self.dismissed = None
        self.hidden_notice = ""
        self.cache = {}
        self.setWindowTitle("appledows")
        self.setWindowIcon(icon("logo", TEAL, 48))
        self.setStyleSheet(STYLES)
        self.airdrop_menu = QMenu(self)
        self.airdrop_menu.setObjectName("airdropMenu")
        self.airdrop_menu.setFont(font(14))
        self.airdrop_menu.setAccessibleName("AirDrop 允许时长")
        choices = QActionGroup(self.airdrop_menu)
        for mode, text in AIRDROP_MODES.items():
            action = self.airdrop_menu.addAction(text)
            action.setData(mode)
            action.setCheckable(True)
            choices.addAction(action)
        self.airdrop_menu.triggered.connect(self._select_airdrop)
        self.setMinimumSize(800, 535)
        self.resize(1060, 760)
        self.setAcceptDrops(True)
        side = box(margin=(14, 26, 14, 16), space=7, style="rail")
        side.setFixedWidth(184)
        put(side, put(row((9, 0, 0, 28), 8), glyph("logo", MINT, 30),
                      label("appledows", 21, "#ffffff", True), 1))
        self.nav = {}
        shortcuts = {"send": 1, "pods": 2, "history": 3, "settings": 4, "wifi": 5}
        for page, (name, symbol) in PAGES.items():
            callback = lambda k=page: self.navigate(k)
            b = button("   " + name, callback, "nav", symbol)
            b.setCheckable(True)
            self.nav[page] = b
            put(side, b)
            QShortcut(QKeySequence(f"Ctrl+{shortcuts[page]}"), self, activated=callback)
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self._pick)
        QShortcut(QKeySequence("Escape"), self, activated=self._dismiss)
        self.mini, self.session = box(), box()
        put(side, 1, self.mini, self.session)
        self.heading, self.banner, self.body = box(), box(), box()
        self.scroller = scroll(self.body)
        content = put(box(margin=(26, 23, 26, 20), space=15), self.heading,
                      self.banner, (self.scroller, 1))
        self.setCentralWidget(put(row(space=0, style="canvas"), side, (content, 1)))
        self._nav()
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFocus()

    def _nav(self):
        for k, b in self.nav.items():
            b.setChecked(self.page == k)

    def navigate(self, page):
        if page not in PAGES:
            return
        entering_wifi = page == "wifi" and self.page != page
        if self.page != page:
            if self.page == "wifi" and self.state:
                self.wifi_panel.clear_password()
            self.page = page
            if not self.nav[page].hasFocus():
                self.setFocus()
            self.scroller.verticalScrollBar().setValue(0)
        self._nav()
        if self.state:
            self._draw()
            if entering_wifi and not self.state["wifi"]["busy"]:
                self._scan_wifi()

    def _scan_wifi(self):
        if self.state["demo"] or not self.offline:
            self.dispatch(dict(op="wifi", action="scan"))

    def _wifi_page(self):
        self.wifi_panel = WifiPanel(self._do)
        return self.wifi_panel

    def _do(self, op, **data):
        self.dispatch(dict(op=op, **data))

    def _dismiss(self):
        self.dismissed = self.state.get("pods", {}).get("case_event")
        self.hidden_notice = self.state.get("notice")
        self._draw()

    def render(self, view):
        previous = self.state
        if view["demo"] != previous.get("demo"):
            self.airdrop_menu.close()
            self.selected = self.dismissed = None
        self.state = view
        if self.selected not in {t["key"] for t in view["targets"]}:
            self.selected = None
        if view["notice"] != previous.get("notice"):
            self.hidden_notice = ""
        # Follow a new Windows connection once. Later battery or mode reports
        # must not drag the user back from another page or clear a password.
        pair = next((d["key"] for d in view["pods"]["devices"]
                     if d.get("kind") == "paired" and d.get("selected") and d.get("connected")
                     and d.get("model")), None) if view["pods"]["source"] in ("windows", "aap") and not view["demo"] else None
        changed = pair and pair != self._connected_pair
        self._connected_pair = pair
        if (changed and self.page != "pods" and not view["offers"]
                and not any(j["phase"] in ACTIVE for j in view["jobs"])
                and not (self.page == "wifi" and self.wifi_panel.selected)
                and not (self.page == "send" and view["files"])):
            self.navigate("pods")
            return
        self._draw()
        if self.page == "wifi" and view["demo"] and not previous.get("demo"):
            self._scan_wifi()

    def _update(self, panel, signature, build):
        if self.cache.get(panel) != signature:
            self.cache[panel] = signature
            replace(panel, build())

    def _draw(self):
        v = self.state
        p, demo = v["pods"], v["demo"]
        self._update(self.heading, (self.page, demo), self._heading)
        self._update(self.mini, (p["name"], p["cells"], p["link"]), self._mini)
        self._update(self.session, (demo,), lambda: button(
            "退出演示" if demo else "体验演示", self._toggle_demo, "railButton"))
        self._update(self.banner, (v["offers"], v["notice"], self.hidden_notice,
                                   p["case_event"], self.dismissed), self._banner)
        if self.cache.get(self.body) != self.page:
            # Per-page widgets are about to be destroyed; retain only shell state.
            self.cache = {k: v for k, v in self.cache.items()
                          if k in (self.heading, self.mini, self.session, self.banner)}
            self.cache[self.body] = self.page
            replace(self.body, {"send": self._send_page, "pods": self._pods_page,
                                "wifi": self._wifi_page,
                                "history": self._history, "settings": self._settings}[self.page]())
        if self.page == "send":
            self._update(self.batch, (v["files"], v["batch_rev"]), self._batch)
            self._update(self.targets, (v["targets"], self.selected, v["radios"]), self._targets)
            self._update(self.footer, (v["batch_rev"], v["files"], v["targets"], self.selected),
                         self._footer)
        if self.page in ("send", "history"):
            # Progress can arrive faster than a mouse click. Keep the cancel
            # button and keyboard focus alive while only the counters change.
            jobs = v["jobs"][:3] if self.page == "send" else v["jobs"]
            structure = [(j["key"], j["phase"], j["can_cancel"], j["reason"], j["total"])
                         for j in jobs]
            self._update(self.records, (structure,), self._records)
            for job in jobs:
                if job["key"] in self.meters:
                    text, bar = self.meters[job["key"]]
                    pct = min(100, max(0, int(100 * job["done"] / job["total"])))
                    bar.setValue(pct)
                    text.setText(f"{pct}%")
        elif self.page == "wifi":
            self.wifi_panel.render(v["wifi"], demo)
        elif self.page == "pods":
            self._update(self.pod_panel, (p, v["radios"]["ear"]), self._pods)
        elif self.page == "settings":
            self._update(self.prefs, (v["radios"], demo, v["folder"], v.get("can_wake"),
                                      v["airdrop_mode"]), self._prefs)
            seconds = v["airdrop_seconds"]
            if seconds is not None:
                self.airdrop_time.setText(f"剩余 {seconds // 60:02d}:{seconds % 60:02d}")
            if self.airdrop_menu.isVisible():
                self._check_airdrop_choice()

    def _heading(self):
        title = label(PAGES[self.page][0], 25, INK, True)
        if self.page == "wifi" and not self.state["demo"]:
            return put(row(), title, 1)
        status = badge("演示中  ·  不传输真实文件", "#805717", "#ffedbd") if self.state["demo"] else button(
            "  接收文件夹", lambda: self._do("open_folder"), "", "folder")
        return put(row(), title, 1, status)

    def _toggle_demo(self):
        self._do("demo", enabled=not self.state["demo"])

    def _mini(self):
        p = self.state["pods"]
        cells = "  ".join(("盒" if c["part"] == "case" else PART[c["part"]][0]) + " " +
                          ("—" if c["stale"] else percent(c)) for c in p["cells"][:3])
        return put(box(margin=13, space=7, style="railcard"),
                   put(row(space=7), glyph("audio", MINT, 17), label(LINK[p["link"]], 12, MINT)),
                   label(p["name"] or "蓝牙耳机", 14, "white", True, elide=True),
                   label(cells or "暂无电量数据", 11, "#b7d5d4", elide=True))

    def _banner(self):
        v, p = self.state, self.state["pods"]
        bar = row((14, 10, 14, 10), 8, "alert")
        if v["offers"]:
            o = v["offers"][0]
            title = f'收件请求 ({len(v["offers"])})   {PROTOCOL[o["protocol"]]} · {o["name"]}'
            return put(bar, glyph("save"), (info(title, o["summary"]), 1),
                       button("拒绝", lambda: self._do("answer", offer=o["key"], accept=False), "quiet"),
                       button("接收", lambda: self._do("answer", offer=o["key"], accept=True), "primary"))
        redundant = v["demo"] and v["notice"] == "演示模式 · 不会访问设备或传输文件"
        if v["notice"] and v["notice"] != self.hidden_notice and not redundant:
            text = v["notice"]
        elif p["case_event"] and p["case_event"] != self.dismissed:
            text = p.get("case_hint") or (("附近的 " if p["source"] == "ble" else "") +
                (p["name"] or "耳机") + " 已开盒   " + "   ".join(
                PART[c["part"]] + " " + percent(c) for c in p["cells"])
            )
            bar.setObjectName("mint")
        else:
            return None
        return put(bar, (label(text, 13, elide=True), 1),
                   button("", self._dismiss, "quiet", "close", alt="关闭提示"))

    def dragEnterEvent(self, event):
        if any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self.navigate("send")
            self._do("stage", paths=paths)

    def _pick(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "选择待发送的文件")
        if paths:
            self.navigate("send")
            self._do("stage", paths=paths)

    def _send_page(self):
        self.batch, self.targets, self.footer, self.records = box(), box(), box(), box()
        columns = put(row(space=18), (self.batch, 11), (self.targets, 9))
        composer = put(box(margin=20, space=16, style="card"), columns, rule(), self.footer)
        return put(box(space=16), composer, self.records, 1)

    def _batch(self):
        files = self.state["files"]
        clear = button("清空", lambda: self._do("clear"), "quiet") if files else None
        heading = header("待发文件" + (f"   {len(files)}" if files else ""), clear)
        heading.setFixedHeight(32)
        drop = button("", self._pick, "drop", alt="添加文件")
        if files:
            stack = box(space=4)
            for f in files:
                suffix = Path(f["name"]).suffix[1:].upper()
                palette = {"PDF": ("#b34938", "#fcece7"), "DOCX": ("#2c608a", "#e6f0ff"),
                           "ZIP": ("#926024", "#fef4dc")}
                colours = palette.get(suffix, (TEAL, "#e3f4ee"))
                marker = badge(suffix, *colours) if suffix and len(suffix) < 5 else glyph("file")
                marker.setFixedWidth(57)
                put(stack, put(row((5, 7, 4, 7), 9), marker,
                               (info(f["name"], size_text(f["size"])), 1),
                               button("", lambda path=f["path"]: self._do("remove", path=path),
                                      "quiet", "close", alt="移除 " + f["name"])))
            put(stack, 1)
            listing = scroll(stack)
            listing.setFixedHeight(152)
            drop.setFixedHeight(46)
            fill(drop, put(row(), 1, glyph("plus", TEAL, 16), label("添加或拖入文件", 13, TEAL, True), 1))
            return put(box(), heading, listing, drop)
        drop.setFixedHeight(208)
        c = Qt.AlignHCenter
        fill(drop, put(box(space=4), 1, (Art(FOLDER, 154, 83), 0, c),
                       (label("将文件拖到这里", 16, bold=True), 0, c),
                       (label("或点击选择文件  ·  Ctrl + O", 12, MUTED), 0, c), 1))
        return put(box(), heading, drop)

    def _select(self, key):
        self.selected = key if key != self.selected else None
        self._draw()

    def _targets(self):
        v = self.state
        heading = header("接收设备", button("连接设置", lambda: self.navigate("settings"), "quiet"))
        heading.setFixedHeight(32)
        stack = box(space=8)
        for t in v["targets"]:
            key = t["key"]
            protocol = PROTOCOL.get(t["protocol"], t["protocol"])
            b = button("", lambda k=key: self._select(k), "choice", alt=t["name"] + " · " + protocol)
            b.setCheckable(True)
            b.setChecked(self.selected == key)
            b.setFixedHeight(64)
            fill(b, put(row((13, 6, 13, 6), 11), glyph("tablet", TEAL, 23),
                        (info(t["name"], protocol), 1),
                        glyph("check") if self.selected == key else glyph("right", MUTED, 17)))
            put(stack, b)
        if not v["targets"]:
            enabled = any(v["radios"][k]["enabled"] for k in ("localsend", "airdrop"))
            title = "正在等待附近设备" if enabled else "尚未开启投送"
            sub = "请检查接收端是否可见" if enabled else "开启连接后即可发现附近设备"
            c = Qt.AlignHCenter
            put(stack, 1, (glyph("radio", TEAL, 32), 0, c), (label(title, 15, bold=True), 0, c),
                (label(sub, 12, MUTED), 0, c),
                (button("前往设置", lambda: self.navigate("settings")), 0, c))
        put(stack, 1)
        listing = scroll(stack)
        listing.setFixedHeight(208)
        return put(box(), heading, listing)

    def _footer(self):
        v = self.state
        files = v["files"]
        size = size_text(sum(f["size"] or 0 for f in files))
        target = next((t for t in v["targets"] if t["key"] == self.selected), None)
        text = f"{len(files)} 个文件  ·  {size}" if files else "等待添加文件"
        dest = "请选择接收设备"
        if target:
            protocol = PROTOCOL.get(target["protocol"], target["protocol"])
            dest = f'通过 {protocol} 发送至 {target["name"]}'

        def send():
            self._do("send", target=target["key"], batch_rev=v["batch_rev"])

        return put(row(), (info(text, dest), 1), button("  发送文件", send, "primary", "send",
                  enabled=bool(target and files)))

    def _history(self):
        self.records = box()
        return put(box(), self.records, 1)
    def _records(self):
        self.meters = {}
        recent = self.page == "send"
        body = box(margin=18, space=12, style="card")
        if recent:
            put(body, header("最近传输", button("查看全部 ", lambda: self.navigate("history"), "quiet", "right")))
        else:
            put(body, header("本次会话", label("最多保留 100 条完成记录", 12, MUTED)))
        jobs = self.state["jobs"]
        if not jobs:
            empty = put(row((0, 15, 0, 18), 10), 1, glyph("clock", "#82a4a0", 26),
                        label("暂无传输记录", 14, MUTED), 1)
            put(body, empty)
        for j in jobs[:3] if recent else jobs:
            phase = j["phase"]
            arrow = "save" if j["incoming"] else "send"
            peer = ("来自 " if j["incoming"] else "发送至 ") + j["name"]
            detail = PROTOCOL.get(j["protocol"], "") + "   ·   " + peer
            warning = phase in ("failed", "interrupted", "partial", "unconfirmed")
            tag = badge(PHASE.get(phase, "未知"), "#934412", "#fff1db") if warning else badge(PHASE.get(phase, "未知"))
            r = put(row(), glyph(arrow), (info(j["summary"], detail), 1))
            if phase in ACTIVE and j["total"]:
                meter = label("", 13, MUTED)
                put(r, meter)
            put(r, tag)
            if j["can_cancel"] and phase in ACTIVE:
                put(r, button("取消", lambda key=j["key"]: self._do("cancel", job=key), "quiet"))
            put(body, rule(), r)
            if phase in ACTIVE and j["total"]:
                bar = self._bar(0)
                self.meters[j["key"]] = (meter, bar)
                put(body, bar)
            if j["reason"]:
                put(body, label(j["reason"], 13, "#964817", wrap=True))
        return body

    @staticmethod
    def _bar(pct):
        bar = QProgressBar()
        bar.setTextVisible(False)
        bar.setFixedHeight(6)
        bar.setValue(min(max(int(pct), 0), 100))
        return bar

    def _pods_page(self):
        self.pod_panel = box()
        return put(box(), self.pod_panel, 1)

    def _pods(self):
        p = self.state["pods"]
        status = put(row(), label(LINK[p["link"]], 15, TEAL, True), 1)
        description = put(box(space=4), status,
                          label(p["name"] or "蓝牙耳机", 23, INK, True, elide=True),
                          label("   ·   ".join(filter(None, (p["model"], SOURCE[p["source"]]))),
                                13, MUTED, elide=True))
        hero = put(row((24, 8, 18, 8), 10, "mint"), (description, 1), Art(PODS, 219, 135))
        body = put(box(space=15), hero)
        if p["link"] == "waiting":
            put(body, put(row(16, 8, "card"),
                          (info("等待 Windows 连接 AirPods", "连接后会自动显示电量和听音模式。"), 1),
                          button("手动连接", lambda: self._do("toggle", module="ear", enabled=True), "primary")))
            return body
        if not self.state["radios"]["ear"]["enabled"]:
            put(body, put(row(16, 8, "card"),
                          (info("选择蓝牙耳机", "开启后显示已配对和附近的设备，系统蓝牙关闭时会尝试打开。"), 1),
                          button("开启蓝牙耳机", lambda: self._toggle("ear"), "primary")))
            return body
        if p["issue"]:
            put(body, put(box(margin=12, style="alert"), label(p["issue"], 13, "#83531b", wrap=True)))
        if p["cells"]:
            cells = row(space=12)
            for c in p["cells"]:
                title = PART[c["part"]]
                detail = []
                if c["stale"]:
                    detail.append("已过期")
                if c["charging"] is True:
                    detail.append("充电中")
                if c["part"] in ("left", "right"):
                    ear = p["in_ear"][int(c["part"] == "right")]
                    detail.append({True: "已佩戴", False: "未佩戴", None: "佩戴未知"}[ear])
                card = put(box(margin=16, space=9, style="card"),
                           put(row(space=6), label(title, 14, bold=True), 1,
                               label(percent(c), 18, TEAL if not c["stale"] else MUTED, True)),
                           self._bar(c["pct"] or 0),
                           label(" · ".join(detail) or ("充电未知" if c["charging"] is None else "未充电"),
                                 12, MUTED, elide=True))
                put(cells, (card, 1))
            put(body, cells)
        controls = box(margin=18, space=13, style="card")
        if p["pending"]:
            state = "等待耳机回报 · " + MODE[p["pending"]]
        elif p["reported"]:
            state = "耳机回报 · " + MODE[p["reported"]]
        elif p["shown"]:
            state = "上游显示 · " + MODE[p["shown"]] + "（未确认）"
        else:
            state = "暂无模式回报"
        put(controls, header("听音模式", label(state, 13, TEAL)))
        switches = row()
        ready = (p["source"] in ("demo", "aap") and p["link"] == "ready" and bool(p["epoch"]))
        for key, name in MODE.items():
            active = p["reported"] == key
            available = ready and not p["pending"] and key in p["allowed"] and not active
            btn = button(name, lambda m=key: self._do("mode", epoch=p["epoch"], mode=m),
                         enabled=available)
            if active:
                btn.setStyleSheet("QPushButton:disabled { color: white; background: #087563; }")
                btn.setAccessibleName(name + " · 当前模式")
            btn.setFixedHeight(42)
            put(switches, (btn, 1))
        put(controls, switches)
        if not ready and not p["issue"]:
            hint = "正在等待耳机回报设置…" if p["link"] == "syncing" else "请先连接支持听音模式的耳机。"
            put(controls, label(hint, 12, MUTED, wrap=True))
        put(body, controls)
        put(body, self._ear_picker(p))
        if p["source"] == "aap" and p["link"] == "ready":
            enabled = p.get("media", False)
            hint = ("设备已关闭入耳检测" if p.get("ear_detection") is False else
                    "当前耳机是默认输出" if p.get("default_output", False)
                    else "未确认当前耳机为默认输出，联动暂不生效")
            def media():
                self._do("media", epoch=p["epoch"], enabled=not enabled)

            playback = put(box(margin=16, style="card"), put(row(), glyph("audio"),
                           (info("摘耳暂停", hint), 1),
                           button("关闭" if enabled else "开启", media, "quiet" if enabled else "",
                                  enabled=p.get("ear_detection") is not False,
                                  alt=("关闭" if enabled else "开启") + "摘耳暂停")))
            if p.get("media_issue"):
                put(playback, label(p["media_issue"], 12, "#83531b", wrap=True))
            put(body, playback)
        return body

    def _ear_picker(self, p):
        searching = p.get("searching", False)
        busy = p.get("connecting", False)
        external = p["source"] == "external"
        actions = row(space=6)
        if not self.state["demo"]:
            put(actions, button("系统蓝牙", lambda: self._do("bluetooth_settings"), "quiet"))
        put(actions, button("搜索中…" if searching else "搜索附近", lambda: self._do("ear_search"),
                            enabled=not searching and not busy, alt="搜索附近蓝牙设备"))
        panel = put(box(margin=18, space=10, style="card"), header("选择蓝牙耳机", actions))
        if external:
            put(panel, label("请先退出 WAirPods，才能在这里选择和控制耳机。", 12, MUTED, wrap=True))
        if p.get("search_issue") and p["search_issue"] != p["issue"]:
            put(panel, label(p["search_issue"], 12, "#83531b", wrap=True))
        for paired in (True, False):
            devices = [d for d in p["devices"] if (d.get("kind", "paired") == "paired") == paired]
            title = "已配对" if paired else "附近设备"
            put(panel, label(f"{title}  ·  {len(devices)}", 13, MUTED, True))
            if not devices:
                hint = ("暂无配对记录，请在系统蓝牙中添加耳机。" if paired else
                        "正在搜索可发现的蓝牙设备…" if searching else
                        "将新耳机置于配对模式，再点「搜索附近」。已配对的耳机可直接连接。")
                put(panel, label(hint, 12, MUTED, wrap=True))
            for d in devices:
                name, key = d["name"], d["key"]
                selected = d.get("selected")
                audio = d.get("audio", True)
                broadcast = d.get("kind") == "broadcast"
                if paired:
                    status = "系统已连接" if d.get("connected") else "未连接"
                    if selected and busy:
                        status = "正在连接…"
                    detail = "  ·  ".join(filter(None, (d.get("model"), status)))
                elif broadcast:
                    detail = "广播已过期" if d["stale"] else "附近广播  ·  仅可查看估算电量"
                else:
                    detail = "未配对  ·  请在系统蓝牙中添加"
                line = put(row(space=9), glyph("audio" if audio else "tune"),
                           (info(name, detail), 1))
                if selected and not external:
                    put(line, badge("当前控制" if d.get("active") else "已选择"))
                elif (paired and audio or broadcast) and not external:
                    action = "查看" if broadcast else "选择"
                    put(line, button(action, lambda k=key: self._do("ear_select", device=k),
                                     "quiet", enabled=not busy, alt=action + " " + name))
                if (paired and audio and not d.get("active") and not external
                        and (not d.get("connected") or d.get("control"))):
                    action = "连接控制" if d.get("connected") else "连接"
                    put(line, button(action, lambda k=key: self._do("attach", device=k), enabled=not busy,
                                     alt=action + " " + name if "kind" in d else action))
                elif not paired and not broadcast and not self.state["demo"]:
                    put(line, button("去配对", lambda: self._do("bluetooth_settings"), alt="去配对 " + name))
                put(panel, rule(), line)
        return panel

    def _settings(self):
        self.prefs = box()
        return put(box(), self.prefs, 1)

    def _check_airdrop_choice(self):
        for action in self.airdrop_menu.actions():
            if action.data() == self.state["airdrop_mode"]:
                action.setChecked(True)
                break

    def _show_airdrop(self):
        self._check_airdrop_choice()
        b = self.airdrop_button
        point = QPoint(b.width() - self.airdrop_menu.sizeHint().width(), b.height() + 4)
        self.airdrop_menu.popup(b.mapToGlobal(point))

    def _select_airdrop(self, action):
        mode = action.data()
        if mode == "15min" or mode != self.state["airdrop_mode"]:
            self._do("airdrop", mode=mode, allow_wake=mode != "off" and not self.state["demo"])

    def _toggle(self, key):
        on = self.state["radios"][key]["enabled"]
        self._do("toggle", module=key, enabled=not on)

    def _prefs(self):
        v = self.state
        sections = box(space=14)
        if v["demo"]:
            scene = put(box(margin=18, style="card"), header("演示场景", label("更换场景将重置会话", 12, MUTED)))
            for i in (0, 3):
                options = row()
                for name in list(SCENARIOS)[i:i+3]:
                    put(options, (button(SCENARIOS[name], lambda k=name: self._do("scenario", name=k)), 1))
                put(scene, options)
            put(sections, scene)
        connections = put(box(margin=18, space=13, style="card"), header("设备与网络"))
        for key, name in PROTOCOL.items():
            module = v["radios"][key]
            detail = module["detail"]
            if key == "airdrop" and v["awdl"] == "off" and not module["enabled"] and not v["demo"]:
                detail += " · 开启时按需唤醒无线接口，Wi-Fi 可能短暂断开"
            if key == "localsend" and not module["enabled"] and not v["demo"]:
                detail += " · 仅在可信局域网开启设备发现与收件"
            if key == "ear" and not module["enabled"] and not v["demo"]:
                detail += " · 开启时会自动打开系统蓝牙"
            desc = put(box(space=3), label(name, 15, INK, True),
                       label(detail, 13, MUTED, wrap=True))
            controls = []
            if key == "airdrop":
                if v["airdrop_seconds"] is not None:
                    self.airdrop_time = label("", 13, TEAL)
                    controls.append(self.airdrop_time)
                if v.get("can_wake") and not v["demo"]:
                    controls.append(button("重新连接", lambda: self._do("wake")))
                selected = AIRDROP_MODES[v["airdrop_mode"]]
                self.airdrop_button = button(selected, self._show_airdrop, symbol="down", alt="AirDrop 允许时长")
                self.airdrop_button.setLayoutDirection(Qt.RightToLeft)
                self.airdrop_button.setAccessibleDescription("当前选择" + selected)
                self.airdrop_button.setFixedWidth(104)
                controls.append(self.airdrop_button)
            else:
                controls.append(button("关闭" if module["enabled"] else "开启", lambda k=key: self._toggle(k),
                                       "quiet" if module["enabled"] else "",
                                       alt=("关闭 " if module["enabled"] else "开启 ") + name))
            put(connections, rule(), put(row(space=14),
                glyph("audio" if key == "ear" else "radio"), (desc, 1), *controls))
        put(sections, connections)
        if not v["demo"]:
            put(sections, put(row(18, 12, "card"), glyph("folder"), (info("接收文件夹", v["folder"]), 1),
                              button("打开", lambda: self._do("open_folder"))))
        return sections
