"""Runtime bindings for the approved AirDrop canvas and record rows."""
from math import cos, tau
from pathlib import Path

from PySide6.QtCore import QTimer, QDateTime, QPointF, QSignalBlocker, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QSizePolicy, QWidget

from .airdrop import (AirDrop, BubbleBurst, Controls, DeviceField, Files, FileList, STYLES, motion_enabled,
                      TransferHistory, button, device_icon, label, layout)

PROTOCOL = {"airdrop": "AirDrop", "localsend": "LocalSend"}
PHASE = dict(queued="排队中", asking="等待对方", sending="发送中", receiving="接收中",
             finishing="等待回执", sent="已送达", stored="已保存", partial="部分送达",
             declined="已拒绝", cancelled="已取消", unconfirmed="回执未确认", failed="失败",
             interrupted="已中断")
ACTIVE = {"queued", "asking", "sending", "receiving", "finishing"}


def progress(job):
    done, total = job["done"], job["total"]
    fraction = min(1, done / total) if total and job["phase"] in ("receiving", "sending") else None
    suffix = f" {int(fraction * 100)}%" if fraction is not None else ""
    return PHASE[job["phase"]] + suffix, fraction


def clear(rows):
    while rows.count():
        widget = rows.takeAt(0).widget()
        if widget:
            widget.hide()
            widget.deleteLater()


class Duration(Controls):
    def __init__(self, send):
        self.send = send
        super().__init__(preview=False)
        self.setToolTip("开启 AirDrop 可能短暂中断 Wi-Fi")
        with QSignalBlocker(self.power):
            self.power.setChecked(False)
        self.power._move(0.)
        self.minutes.set_timed(False)
        self.status.setText("已关闭")

    def restart(self):
        mode = "always" if self.always.isChecked() else f"{self.minutes.value()*5}min"
        self.send(mode if self.power.isChecked() else "off")

    def sync(self, view):
        mode, seconds = view["airdrop_mode"], view["airdrop_seconds"]
        # Keep the normal animation but don't re-dispatch backend updates.
        with QSignalBlocker(self.power), QSignalBlocker(self.minutes):
            if self.power.isChecked() != (mode != "off"):
                self.power.setChecked(mode != "off")
                self.power._animate(mode != "off")
            self.always.setChecked(mode == "always")
            self.minutes.set_timed(seconds is not None)
            if seconds is not None:
                self.minutes.setValue(int(mode[:-3]) // 5)
        self.status.setText(f"剩余 {seconds // 60:02}:{seconds % 60:02}" if seconds is not None
                            else "持续开启" if mode == "always" else "已关闭")
        self.status.setToolTip(view["radios"]["airdrop"]["detail"])


class Peers(DeviceField):
    def __init__(self):
        super().__init__(preview=False)
        self.preparing = False
        self.pulse = QVariantAnimation(self)
        self.pulse.setDuration(1200)
        self.pulse.setStartValue(0.)
        self.pulse.setEndValue(1.)
        self.pulse.setLoopCount(-1)
        self.pulse.valueChanged.connect(lambda _: self.update())

    def set_preparing(self, preparing):
        if self.preparing == preparing:
            return
        self.preparing = preparing
        if preparing and self.isVisible() and motion_enabled():
            self.pulse.start()
        else:
            self.pulse.stop()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self.preparing and motion_enabled():
            self.pulse.start()

    def hideEvent(self, event):
        self.pulse.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        if not self.preparing:
            return
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#438be8"))
            painter.translate(self.rect().center())
            moving = self.pulse.state() == QVariantAnimation.Running
            elapsed = self.pulse.currentTime()
            # Fast starts go straight to the final message without a loading flash.
            ramp = min(1., max(0., (elapsed - 180) / BubbleBurst.DURATION_MS)) if moving else 1.
            for i in range(3):
                wave = (1 + cos(tau * (self.pulse.currentValue() - i*.16))) / 2 if moving else .5
                painter.setOpacity(ramp * (.32 + .6 * wave))
                radius = 3 + 1.5 * wave
                painter.drawEllipse(QPointF((i-1)*15, 0), radius, radius)

    def describe(self):
        if self.target:
            message = f"松开以直接投送给 {self.target.text()} · {self.target.protocol}"
        elif self.selected:
            message = f"已选择 {len(self.selected)} 台设备"
        else:
            message = "单击选择或拖动框选" if self.devices else ""
        self.hint.setText(message)

    def sync(self, view):
        targets = {t["key"]: t for t in view["targets"]}
        for device in list(self.devices):
            if device.key not in targets:
                self.remove_device(device)
        known = {d.key: d for d in self.devices}
        jobs = {}
        for job in view["jobs"]:
            if not job["incoming"]:
                jobs.setdefault(job.get("target"), job)
        for key, t in targets.items():
            device = known.get(key)
            if not device:
                device = self.add_device(t["name"], t["kind"])
                device.key = key
                device.protocol = PROTOCOL[t["protocol"]]
            if device.text() != t["name"]:
                device.setText(t["name"])
                device.picture = device_icon(t["kind"])
            job = jobs.get(key)
            status, fraction = progress(job) if job else ("", None)
            device.job_status = status if job and job["phase"] in ACTIVE else ""
            if job and job["phase"] not in ACTIVE and getattr(device, "last_result", None) != job["key"]:
                device.last_result = job["key"]
                device.outcome = status
                if not hasattr(device, "fade_result"):
                    device.fade_result = QTimer(device)
                    device.fade_result.setSingleShot(True)
                    device.fade_result.timeout.connect(device.update)
                device.fade_result.start(5500)
            device.fraction = fraction
            detail = f'{t["name"]} · {device.protocol}'
            if job:
                detail += f' · {status} {job["reason"]}'
            device.setToolTip(detail)
            device.setAccessibleName(detail)
            device.update()
        self.describe()


class LiveFiles(Files):
    def __init__(self, devices, submit):
        self.submit = submit
        self.rev = -1
        self.incoming = None
        super().__init__(devices, preview=False)
        self.tag.hide()

    def add_paths(self, paths):
        paths = [str(p) for p in paths]
        if paths:
            self.submit("stage", paths=paths)

    def remove(self, path, row):
        self.submit("remove", path=str(path))

    def summary(self):
        keys = [d.key for d in self.devices.devices if d.isChecked()]
        if self.paths and keys:
            self.submit("send", targets=keys, batch_rev=self.rev)

    def update_queue(self):
        super().update_queue()
        self.review.setText(self.review.text().replace("预览发送", "发送"))

    def request(self, item, offer=False):
        card = QFrame()
        card.setObjectName("file")
        stack = layout(card, vertical=True, margin=(10, 6, 10, 6))
        top = layout()
        name = label(item["name"] + " · " + PROTOCOL[item["protocol"]], 13)
        name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        name.setToolTip(name.text())
        top.addWidget(name, 1)
        key = item["key"]
        if offer:
            for accept, caption in [(False, "拒绝"), (True, "接收")]:
                top.addWidget(button(caption, "action" if accept else "link",
                                     lambda yes=accept: self.submit("answer", offer=key, accept=yes), 28))
        elif item["can_cancel"]:
            top.addWidget(button("取消", "link", lambda: self.submit("cancel", job=key), 28))
        stack.addLayout(top)
        summary = label(("" if offer else progress(item)[0] + " · ") + item["summary"], 13, "muted")
        summary.setWordWrap(True)
        summary.setToolTip(item.get("reason") or summary.text())
        stack.addWidget(summary)
        self.inbox.rows.addWidget(card)

    def sync(self, view):
        if self.rev != view["batch_rev"]:
            self.clear_drag()
            self.rev = view["batch_rev"]
            clear(self.queue.rows)
            self.paths = [Path(f["path"]) for f in view["files"]]
            for path in self.paths:
                self.queue.add_file(path, remove=self.remove)
            self.update_queue()
        incoming = [j for j in view["jobs"] if j["incoming"]]
        if self.incoming == (view["offers"], incoming):
            return
        self.incoming = (view["offers"], incoming)
        clear(self.inbox.rows)
        self.tag.setVisible(bool(view["offers"]))
        self.tag.setText(f'{len(view["offers"])} 待处理')
        for offer in view["offers"]:
            self.request(offer, True)
        for job in incoming:
            if job["paths"]:
                for path in job["paths"]:
                    self.inbox.add_file(Path(path), received=True, created=job["created"])
            else:
                self.request(job)
        self.update_inbox()


class Transfers(AirDrop):
    OFF_MESSAGE = "开启 AirDrop 或在设置中开启 LocalSend 后可选择附近设备"

    def __init__(self, gutter, submit):
        self.submit = submit
        self.demo = False
        super().__init__(gutter, components=(lambda: Duration(self.duration), Peers,
                                            lambda field: LiveFiles(field, submit)))
        self.devices.direct_send.connect(self.direct)
        self.off.setText(self.OFF_MESSAGE)
        self.off.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.empty_message = None
        self.devices.bursts_finished.connect(self.show_empty_state)
        self.power_changed(False)

    def duration(self, mode):
        self.submit("airdrop", mode=mode, allow_wake=not self.demo and mode != "off")

    def direct(self, device, paths):
        self.submit("direct_send", target=device.key, paths=[str(p) for p in paths])

    def show_empty_state(self):
        if not self.devices.isEnabled() or self.devices.bursts:
            return
        message = self.empty_message
        self.devices.set_preparing(message == "")
        if not message:
            self.off_fade.stop()
            self.off.hide()
        elif self.off.isHidden() or self.off.text() != message:
            self.off.setText(message)
            self.show_off_message()

    def sync(self, view):
        self.demo = view["demo"]
        self.controls.sync(view)
        radio = view["radios"]
        on = radio["airdrop"]["enabled"] or radio["localsend"]["enabled"]
        if on != self.devices.isEnabled():
            self.empty_message = None
            self.devices.set_preparing(False)
            self.off.setText(self.OFF_MESSAGE)
            self.power_changed(on)
        self.devices.sync(view)
        if on:
            # Keep startup diagnostics in the tooltip and settings. Only settled
            # messages belong on the device canvas, including actionable errors.
            enabled = [radio[m] for m in PROTOCOL if radio[m]["enabled"]]
            self.empty_message = None if self.devices.devices else ""
            if not self.devices.devices and not any(r.get("preparing") for r in enabled):
                self.empty_message = " · ".join(r["detail"] for r in enabled)
            self.show_empty_state()
        self.files.sync(view)


class History(FileList):
    def __init__(self, gutter, submit):
        super().__init__()
        self.setStyleSheet(STYLES)
        self.rows.setContentsMargins(gutter, 12, gutter, 12)
        self.rows.setSpacing(0)
        self.setAccessibleName("传输记录")
        self.submit = submit
        self.last = None
        self.entries = {}

    def sync(self, view):
        if self.last == view["jobs"]:
            return
        self.last = view["jobs"]
        # Progress events must not destroy the cancel button under the mouse.
        structure = [(j["key"], j["can_cancel"], j["paths"], j["phase"] == "stored") for j in self.last]
        if getattr(self, "structure", None) == structure:
            for job in self.last:
                for row in self.entries[job["key"]]:
                    self.describe(row, job)
            return
        self.structure = structure
        self.entries.clear()
        clear(self.rows)
        if not self.last:
            self.rows.addWidget(label("暂无传输记录", 14, "muted"))
        for job in self.last:
            self.entries[job["key"]] = []
            when = QDateTime.fromSecsSinceEpoch(int(job["created"]))
            for path in job["paths"] or [None]:
                if self.rows.count():
                    divider = QFrame()
                    divider.setObjectName("historyLine")
                    divider.setFixedHeight(1)
                    self.rows.addWidget(divider)
                row = TransferHistory.record(when, job["incoming"], Path(path or "transfer"), "", live=True)
                self.entries[job["key"]].append(row)
                self.describe(row, job)
                if not path:
                    row.title.setAccessibleName(job["summary"])
                    row.title.setToolTip(job["summary"])
                if job["can_cancel"]:
                    row.link.hide()
                    row.layout().addWidget(button("取消", "link",
                                                  lambda key=job["key"]: self.submit("cancel", job=key)))
                elif view["demo"] or not path:
                    row.link.hide()
                    if not view["demo"] and job["phase"] == "stored":
                        row.layout().addWidget(button("打开收件夹", "link", lambda: self.submit("open_folder")))
                self.rows.addWidget(row)

    @staticmethod
    def describe(row, job):
        detail = " · ".join(filter(None, (progress(job)[0], PROTOCOL[job["protocol"]],
                                          job["name"], job["reason"])))
        row.details.setText(detail)
        row.details.setToolTip(detail)
