"""Session-only AirPods controls for the hardware test build."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect

from poddesk import __version__
from .airdrop import Toggle, button, label, layout
from .device_pages import SubPage, group, rule

STATES = dict(disabled="已关闭", disconnected="已断开", connecting="正在同步",
              connected_idle="已连接", playing_local="电脑播放中", playing_remote="其他设备播放中",
              claiming="正在接管", releasing="正在让出", call_protected="通话保护中",
              cooldown="冷却中", error="请检查连接")
SOURCES = dict(local="本电脑", remote="其他设备", idle="空闲")
OWNERS = dict(local="本电脑", other="其他设备")
PAUSE = dict(local_requested="正在暂停电脑播放器…", local_paused="已确认电脑播放器暂停。",
             local_unconfirmed="电脑播放器未确认暂停，请检查是否仍在播放。",
             peer_requested="已请求手机让出音频，等待播放状态更新。",
             peer_stream_stopped="对端报告音频流已停止，请在手机上核对播放器。",
             peer_unconfirmed="未确认手机暂停，请在手机上检查播放进度。")
ERRORS = {
    "peer_link_lost": "其他设备加入后，电脑连接已断开。请先保留手机播放。",
    "audio_busy": "电脑仍有音频活动，请先暂停播放或结束通话。",
    "not_ready": "请戴好耳机，等待耳机报告音源和归属。",
    "audio_unavailable": "无法读取电脑音频，请检查系统声音设置后重新开启。",
    "ownership_timeout": "耳机未确认归属变化，请检查两端连接。",
    "playback_unconfirmed": "尚未确认电脑出声，请检查默认输出并实听。",
    "local_call": "电脑正在使用麦克风或通话，已暂停切换。",
    "remote_call": "其他设备正在通话，已暂停切换。",
}


def error_hint(code):
    if code in ERRORS:
        return ERRORS[code]
    if code.startswith("pause_"):
        return "未确认播放器已暂停，请手动暂停，注意外放。"
    if code.startswith("output_"):
        return "请在「音频与路径」中核对 AirPods 立体声输出。"
    if code.startswith(("disconnect_", "reconnect_")):
        return "连接操作未完成，请在 Windows 蓝牙设置中核对。"
    if code.startswith(("service_", "lease_")):
        return "无法使用流转服务，请检查版本并退出其他耳机控制端。"
    return "操作未完成，请检查设备连接和当前播放状态。"


class SmartSwitch:
    def __init__(self, page):
        self.page = page
        self.key = None
        self._auto_enabled = None
        self.entry = page.actions["音频流转"]
        self.summary = page.route_state
        page.open_routing = self.open

        self.dialog = SubPage(page.gutter, "音频流转", "返回 AirPods")
        stack = self.dialog.stack
        panel = group()
        box = layout(panel, vertical=True, margin=(20, 0, 20, 0))
        self.status = self.reading(box, "流转状态")
        self.devices = self.reading(box, "耳机报告的连接", divided=True)
        self.source = self.reading(box, "音源  /  归属", divided=True)
        self.output = self.reading(box, "电脑输出", divided=True)
        self.service = self.reading(box, "蓝牙服务", divided=True)
        stack.addWidget(panel)
        self.hint = label("", 13, "muted")
        self.hint.setContentsMargins(20, 0, 20, 0)
        self.hint.setWordWrap(True)
        stack.addWidget(self.hint)
        controls = layout(spacing=12)
        self.prepare = button("准备双连接（断开并重连一次）", "action",
                              lambda: self.send("prepare_dual"), 44)
        controls.addWidget(self.prepare, 1)
        self.claim = button("切换至本电脑", "action", lambda: self.send("claim"), 44)
        self.release = button("让出音频", "networkAction", lambda: self.send("release"), 44)
        self.release.setToolTip("尝试暂停电脑媒体，保留 Windows 蓝牙连接")
        for item in (self.claim, self.release):
            controls.addWidget(item, 1)
        stack.addLayout(controls)
        options_card = group()
        options = layout(options_card, vertical=True, margin=(20, 0, 20, 0))
        self.pause_other = self.option(options, "新播放优先，尝试暂停另一端", "pause_other")
        self.pause_other.setToolTip("双连接时独立生效。电脑暂停或静音后自动让出音频，保留蓝牙连接。")
        options.addWidget(rule())
        self.idle = self.option(options, "电脑空闲 90 秒后断开连接", "release_when_idle")
        stack.addWidget(options_card)
        guard_note = label("通话保护和通知过滤始终开启。退出程序后重置。", 13, "muted")
        guard_note.setContentsMargins(20, 0, 20, 0)
        stack.addWidget(guard_note)
        footer = layout(spacing=12)
        self.disconnect = button("断开 Windows 连接", "networkAction", lambda: self.send("disconnect"), 44)
        self.disconnect.setToolTip("先暂停电脑播放，断开后 Windows 可能切到扬声器")
        self.reconnect = button("重新连接", "networkAction", self.attach, 44)
        footer.addWidget(self.disconnect)
        footer.addWidget(self.reconnect)
        footer.addStretch()
        self.copy = button("复制记录", "networkAction", self.copy_history, 44)
        self.copy.setToolTip("仅复制本次连接最近 24 条流转变化，不含设备地址或应用名")
        footer.addWidget(self.copy)
        stack.addLayout(footer)
        # A status refresh must never move Enter focus to a routing action.
        for item in self.dialog.findChildren(type(self.claim)):
            item.setAutoDefault(False)

    @staticmethod
    def toggle(row, name, callback):
        item = Toggle()
        item.setChecked(False)
        item.setAccessibleName(name)
        item.clicked.connect(callback)
        row.addWidget(item)
        return item

    @staticmethod
    def reading(box, name, divided=False):
        if divided:
            box.addWidget(rule())
        row = layout()
        caption = label(name, 15)
        caption.setFixedHeight(46)
        row.addWidget(caption, 1)
        value = label("", 15, "muted")
        row.addWidget(value)
        box.addLayout(row)
        return value

    def option(self, box, name, field):
        row = layout(margin=(0, 7, 0, 7))
        caption = label(name, 15)
        caption.setFixedHeight(36)
        row.addWidget(caption, 1)
        item = self.toggle(row, name, lambda on: self.configure(on, field))
        effect = QGraphicsOpacityEffect(item)
        item.setGraphicsEffect(effect)
        box.addLayout(row)
        return item

    def open(self):
        self.copy.setText("复制记录")
        self.page.open_subpage(self.dialog)

    def copy_history(self):
        route = self.page.p.get("smart_switch", {})
        if route.get("enabled") and route.get("route_history"):
            caps = ",".join(route.get("service_capabilities", []))
            header = f"appledows {__version__} · PodDeskBluetooth {route.get('service_version')} ({caps})"
            QApplication.clipboard().setText("\n".join([header, *route["route_history"]]))
            self.copy.setText("已复制")

    def configure(self, on, field="smart_switch_enabled"):
        settings = {field: on}
        if field == "smart_switch_enabled" and on:
            settings.update(pause_other=True, auto_claim=False, auto_release=False,
                            release_when_idle=False, auto_reconnect=False)
        self.sync()  # Keep the last confirmed settings until the worker replies.
        self.send("configure", settings=settings)

    def send(self, action, **kwargs):
        if self.key and not self.page.demo and self.dialog.isVisible():
            self.page.submit("smart_switch", device=self.key, epoch=self.page.p["epoch"], action=action, **kwargs)

    def attach(self):
        if self.key and not self.page.demo and self.dialog.isVisible():
            self.page.submit("attach", device=self.key)

    def sync(self):
        p = self.page.p
        r = p.get("smart_switch", {})
        pair = next((d for d in p["devices"] if d.get("kind") == "paired" and d.get("selected")), {})
        key = pair.get("key")
        if self.page.demo:
            if self.key is not None:
                self.dialog.close()
            self.key = None
            self._auto_enabled = None
            self.summary.setText("离线演示")
            self.status.setText("离线演示")
            self.devices.setText("演示设备")
            self.source.setText("—")
            self.output.setText("未监听")
            self.service.setText("离线演示")
            for item in (self.pause_other, self.idle):
                item.setChecked(False)
                item.setEnabled(False)
                if item.graphicsEffect():
                    item.graphicsEffect().setOpacity(.45)
            for item in (self.claim, self.release, self.prepare, self.disconnect, self.reconnect, self.copy):
                item.setEnabled(False)
            self.hint.setText("离线演示中无法开启音频流转，请退出离线演示并连接真实耳机。")
            self.hint.setToolTip("")
            return
        if key != self.key:
            self.dialog.close()
        self.key = key
        enabled = r.get("enabled", False)
        ready = bool(key and pair.get("active") and p["source"] == "aap" and p["link"] == "ready"
                     and p["epoch"])
        capable = ready and "smart_routing_v1" in r.get("service_capabilities", [])
        if capable and not enabled and not r.get("last_error"):
            target_session = (key, p["epoch"])
            if self._auto_enabled != target_session:
                self._auto_enabled = target_session
                self.page.submit(
                    "smart_switch",
                    device=key,
                    epoch=p["epoch"],
                    action="configure",
                    settings=dict(
                        smart_switch_enabled=True,
                        pause_other=True,
                        auto_claim=False,
                        auto_release=False,
                        release_when_idle=False,
                        auto_reconnect=False,
                    ),
                )
        elif not key:
            self._auto_enabled = None
        state = r.get("state", "disabled")
        connected = pair.get("connected", False)
        busy = state in ("claiming", "releasing", "connecting") or p.get("connecting", False)
        call = r.get("call_active")
        preparing = r.get("preparing_dual", False)
        busy = busy or preparing
        active = enabled and capable and not busy
        self.copy.setEnabled(enabled and bool(r.get("route_history")))
        for item, field in ((self.pause_other, "pause_other"), (self.idle, "release_when_idle")):
            item.setEnabled(enabled and capable)
            item.graphicsEffect().setOpacity(1 if item.isEnabled() else .45)
            item.setChecked(enabled and r.get("settings", {}).get(field, False))
        self.claim.setEnabled(active and call is False and r.get("supported", False)
                              and True in p["in_ear"])
        self.release.setEnabled(
            active
            and call is not True
            and (
                r.get("ownership") == "local"
                or (r.get("ownership") == "unknown" and r.get("current_audio_source") == "local")
            )
        )
        self.disconnect.setVisible(connected or not key)
        self.disconnect.setEnabled(active and call is not True and not r.get("local_playing"))
        self.reconnect.setVisible(bool(key and not connected))
        self.reconnect.setEnabled(bool(key and not connected and not busy))
        devices = r.get("connected_devices", [])
        count = len(devices)
        single = devices == ["local"]
        needs_setup = enabled and connected and capable and single and not r.get("did_applied")
        self.prepare.setVisible(needs_setup or preparing)
        self.prepare.setEnabled(needs_setup and active and r.get("lease_ready", False)
                                and r.get("current_audio_source") == "idle" and call is not True
                                and not r.get("local_playing") and True in p["in_ear"])
        self.claim.setVisible(not needs_setup and not preparing)
        self.release.setVisible(not needs_setup and not preparing)
        parts = ["本电脑"] if "local" in devices else []
        if "remote" in devices:
            parts.append(f"其他设备 × {devices.count('remote')}")
        self.devices.setText(f"{count} 台 · " + "、".join(parts) if parts else "未报告")
        source = SOURCES.get(r.get("current_audio_source"), "未知")
        owner = OWNERS.get(r.get("ownership"), "未知")
        self.source.setText(source + "  /  " + owner)
        output = "播放已核验" if r.get("playback_verified") else (
            "立体声已匹配" if r.get("endpoint_verified") else "未确认")
        if r.get("local_playing") and not r.get("playback_verified"):
            output = "有音频 · " + output
        self.output.setText(output if enabled else "未监听")
        version = r.get("service_version")
        did = "已应用兼容标识" if r.get("did_applied") else "未确认兼容标识"
        self.service.setText(f"{version} · {did}" if version else "未协商")
        if not connected and enabled and r.get("last_link_did") is not None:
            self.service.setText("上次连接 · " + ("已应用兼容标识" if r["last_link_did"] else "未确认兼容标识"))
        status = STATES.get(state, "未知")
        if state == "cooldown":
            status += f" {r.get('cooldown_remaining', 0)} 秒"
        if preparing:
            status = "正在准备双连接"
        elif p.get("connecting"):
            status = "正在连接"
        elif not connected and enabled:
            status = "电脑已断开"
        elif call and enabled:
            status = "通话保护中"
        self.status.setText(status)
        self.summary.setText(f"{count} 台 · {status}" if enabled and count else status)
        error = r.get("last_error")
        if preparing or (enabled and p.get("connecting")):
            hint = "正在重新连接电脑，等电脑连接完成后再操作手机。"
        elif enabled and not connected and r.get("last_link_did") is False:
            hint = "电脑已断开，上次未确认兼容标识。请暂停手机播放后点「重新连接」。"
        elif error:
            hint = error_hint(error)
            if error == "service_rejected" and version in ("0.7.0", "0.7.2", "0.7.3", "0.7.4"):
                hint += f" 当前为 {version} 蓝牙服务；请确认升级至 0.7.5 服务以在未收到首次归属报告前解锁双向流转。"
        elif not ready:
            hint = ("请先在电脑上连接已配对的 AirPods，等待电量和佩戴状态更新。"
                    if not enabled else "等待电脑重新连接。手机正在播放时，请先保留手机连接。")
        elif not capable:
            hint = "当前蓝牙服务未提供音频流转能力。请检查服务版本，普通耳机控制仍可使用。"
        elif not enabled:
            hint = "正在为当前耳机开启音频流转…"
        elif call:
            hint = "正在通话或使用麦克风，暂不切换。"
        elif needs_setup:
            hint = ("请暂停两端播放并戴好耳机，再点「准备双连接」。等待已应用兼容标识后再选手机。"
                    if r.get("lease_ready") else "正在等待蓝牙服务确认本次授权，暂时不要连接手机。")
        elif "local" not in devices:
            hint = "等待耳机报告电脑连接，请暂时不要在手机上切换。"
        elif "remote" not in devices:
            hint = "已应用兼容标识。现在请在 iPhone 上选择同一副耳机，观察连接数是否保持两台。"
        elif not r.get("supported"):
            hint = "等待耳机报告音源和归属。尚不能确认双向切换。"
        elif True not in p["in_ear"]:
            hint = "请戴好耳机，等待入耳状态更新。"
        elif r.get("return_status") == "requested":
            hint = "电脑已暂停或静音，正在让出音频，保持蓝牙连接。"
        elif r.get("return_status") == "released":
            hint = ("电脑已让出音频，耳机已报告其他设备为音源。" if r.get("current_audio_source") == "remote"
                    else "电脑已让出音频。请在手机上继续播放原视频，查看音源是否切换。")
            if version in ("0.7.0", "0.7.2", "0.7.3", "0.7.4") and r.get("current_audio_source") != "remote":
                hint += f" 当前为 {version} 蓝牙服务；建议确认升级至 0.7.5 服务（可在未收到首次归属报告前解锁双向接管与让出）。"
        elif "remote" in devices and not r.get("did_applied"):
            hint = "当前连接未应用兼容标识，可能导致手机无法自动暂停或切回手机无声。请先点「断开 Windows 连接」，再点「重新连接」即可应用。"
        elif self.pause_other.isChecked():
            hint = PAUSE.get(r.get("pause_status"), "电脑暂停或静音后会主动让出音频。手机能否自动暂停取决于系统和应用。")
        else:
            hint = "让出音频会保留蓝牙连接。切换至本电脑会尝试更改默认输出。"
        if not error and p.get("issue") and (ready or (enabled and not connected and p["link"] != "paired")):
            hint = p["issue"]
        self.hint.setText(hint)
        self.hint.setToolTip(error or "")
