"""Wi-Fi controls. Passwords only live in the active editor and the submitted command."""
from PySide6.QtWidgets import QLineEdit, QWidget, QVBoxLayout

from .art import INK, MUTED, TEAL, glyph
from .parts import badge, box, button, font, label, put, replace, row, rule


def signal_text(value):
    if value is None:
        return "信号未知"
    strength = "强" if value >= 70 else "良好" if value >= 45 else "弱"
    return f"信号{strength}  {value}%"


def network_info(net):
    return "  ·  ".join([net["security"], signal_text(net["signal"])]
                       + (["已保存"] if net["saved"] else []))


class WifiPanel(QWidget):
    def __init__(self, dispatch):
        super().__init__()
        QVBoxLayout(self).setContentsMargins(0, 0, 0, 0)
        self.dispatch = dispatch
        self.signature = None
        self.selected = None
        self.editor = None

    def render(self, state, demo):
        if self.signature == (state, demo):
            return
        self.signature = state, demo
        self._expand(None)

    def clear_password(self):
        if self.editor is not None:
            self.editor.clear()
            self.editor = None

    def _join(self, net):
        _, demo = self.signature
        if self.selected == net["key"]:
            self._expand(None)
        elif not demo and net["password"] and not net["saved"]:
            self._expand(net["key"])
        else:
            self.dispatch("wifi", action="connect", key=net["key"], password="")

    def _expand(self, key):
        self.clear_password()
        self.selected = key
        state, demo = self.signature
        busy = state["busy"]
        current = state["current"]
        connected = next((n for n in state["networks"] if n["name"] == current), None)
        desc = {"scan": "正在搜索附近的网络…", "connect": "正在连接，请稍候…",
                "disconnect": "正在断开连接…"}.get(busy)
        if not desc:
            desc = network_info(connected) if connected else (
                "已连接 Wi-Fi" if current else "从下方列表选择网络")
        body = box(space=16)
        status = box(margin=18, space=10, style="card")
        title = label("当前连接", 14, MUTED, True)
        put(status, put(row(), title, 1, badge(state["source"]) if state["source"] else None))
        summary = put(box(space=4), label(current or ("状态未知" if state["issue"] else "未连接"), 19,
                                          INK, True, elide=True), label(desc, 13, MUTED, wrap=True))
        disconnect = button("断开连接", lambda: self.dispatch("wifi", action="disconnect", key=current),
                            "quiet", enabled=not busy) if current else None
        put(status, put(row(space=15), glyph("wifi", TEAL if current else MUTED, 32),
                        (summary, 1), disconnect))
        put(body, status)
        if state["issue"]:
            put(body, put(row(14, 10, "alert"), glyph("warning", "#89540d"),
                          (label(state["issue"], 13, "#805717", wrap=True), 1)))
        nearby = [n for n in state["networks"] if n["name"] != current]
        listing = box(margin=18, space=12, style="card")
        refresh = button("刷新中…" if busy == "scan" else "刷新", lambda: self.dispatch("wifi", action="scan"),
                         symbol="refresh", enabled=not busy, alt="刷新 Wi-Fi")
        put(listing, put(row(), label("可用网络", 16, INK, True), label(str(len(nearby)), 13, MUTED), 1, refresh))
        if not nearby:
            hint = "正在搜索附近的 Wi-Fi…" if busy else "未发现其他网络，请点击刷新重试"
            put(listing, rule(), label(hint, 13, MUTED, wrap=True))
        for net in nearby:
            name = net["name"]
            detail = put(box(space=3), label(name, 15, INK, True, elide=True),
                         label(network_info(net), 13, MUTED, wrap=True))
            selected = net["key"] == key
            action = button("取消" if selected else "连接" if net["supported"] else "不支持",
                            lambda n=net: self._join(n),
                            "quiet" if selected else "", enabled=not busy and net["supported"],
                            alt=("取消 " if selected else "连接 ") + name)
            edit_password = None
            if not demo and not selected and net["supported"] and net["saved"] and net["password"]:
                edit_password = button("输入新密码", lambda k=net["key"]: self._expand(k),
                                       "quiet", enabled=not busy, alt="输入新密码 " + name)
            put(listing, rule(), put(row(space=14), glyph("wifi", TEAL if (net["signal"] or 0) >= 45 else MUTED),
                                     (detail, 1), None if net["open"] else glyph("lock", MUTED, 16), edit_password, action))
            if selected:
                put(listing, self._join_controls(net, state["source"]))
        put(body, listing, 1)
        replace(self, body)
        if self.editor is not None:
            self.editor.setFocus()

    def _join_controls(self, net, source):
        panel = box(margin=(34, 0, 0, 4), space=7)
        controls = row()
        error = label("", 12, "#a24b2b", wrap=True)
        error.hide()
        self.editor = QLineEdit()
        self.editor.setAccessibleName("Wi-Fi 密码")
        self.editor.setEchoMode(QLineEdit.Password)
        self.editor.setMaxLength(64)
        self.editor.setFont(font(14))
        self.editor.setPlaceholderText("留空使用已保存的密码" if net["saved"] else "输入 Wi-Fi 密码")
        self.editor.setClearButtonEnabled(True)
        put(controls, (self.editor, 1))
        if source == "AirDrop 并发模式":
            put(panel, label("无线服务会记住此网络的连接信息。", 12, MUTED, wrap=True))

        def connect():
            if self.selected != net["key"] or self.editor is None:
                return
            password = self.editor.text()
            if not (net["saved"] and not password):
                raw_key = len(password) == 64 and net["security"] != "WPA3" and all(
                    c in "0123456789abcdefABCDEF" for c in password)
                if not raw_key and not 8 <= len(password.encode("utf-16-le")) // 2 <= 63:
                    error.setText("请输入 8 至 63 个字符的密码")
                    error.show()
                    return
            self.clear_password()
            self.selected = None
            self.dispatch("wifi", action="connect", key=net["key"], password=password)

        self.editor.returnPressed.connect(connect)
        put(controls, button("连接", connect, "primary", alt="使用密码连接"))
        return put(panel, controls, error)
