"""Wi-Fi selection, validated service access, and per-scan network identities."""
from dataclasses import dataclass
import json
import threading
import unicodedata
from uuid import uuid4

from . import radio


class WifiError(ValueError):
    """Only these local, non-sensitive messages can be presented in the UI."""


SECURITY = {"open": "开放网络", "owe": "增强开放网络", "wpa2-psk": "WPA2",
            "wpa2/3-psk": "WPA2 / WPA3", "wpa3-sae": "WPA3",
            "802.1x": "企业网络", "wep": "WEP / WPA"}
PERSONAL = {"wpa2-psk", "wpa2/3-psk", "wpa3-sae"}


def valid_name(name):
    return (isinstance(name, str) and bool(name.strip())
            and not any(unicodedata.category(c).startswith("C") or c in "\u2028\u2029" for c in name)
            and len(name.encode("utf-8")) <= 32)


@dataclass(frozen=True)
class Network:
    name: str
    security: str
    quality: int | None
    saved: bool = False
    profile: str = ""
    supported: bool = True

    def public(self, key):
        return dict(key=key, name=self.name, signal=self.quality, saved=self.saved,
                    security=SECURITY.get(self.security, "其他安全类型"),
                    password=self.security in PERSONAL, open=self.security == "open",
                    supported=self.supported and (self.security in PERSONAL | {"open", "owe"} or self.saved))


def check_password(net, password):
    if not isinstance(password, str) or any(c in password for c in "\0\r\n"):
        raise WifiError("密码含无效字符")
    if not net.public("")["supported"]:
        raise WifiError("暂不支持此网络的安全类型")
    if net.security not in PERSONAL:
        if password:
            raise WifiError("网络安全类型已变化，请刷新")
        return
    if net.saved and not password:
        return
    if len(password) == 64 and net.security != "wpa3-sae" and all(c in "0123456789abcdefABCDEF" for c in password):
        return
    if not 8 <= len(password.encode("utf-16-le")) // 2 <= 63:
        raise WifiError("请输入 8 至 63 个字符的 Wi-Fi 密码")


def service_networks(state):
    if not isinstance(state.get("networks"), list):
        raise WifiError("无线服务未提供网络列表，请检查版本")
    current = state.get("ssid") if state.get("wifi") == "connected" else None
    current = current if valid_name(current) else None
    rows = []
    for item in state["networks"][:512]:
        if not isinstance(item, dict) or not valid_name(item.get("ssid")):
            continue
        dbm = item.get("dbm")
        quality = max(1, min(100, (dbm + 100) * 2)) if type(dbm) is int and -127 <= dbm < 0 else None
        sec = item.get("security")
        saved = item.get("saved") is True
        if isinstance(sec, str):
            rows.append(Network(item["ssid"], sec, quality, saved,
                                supported=sec in PERSONAL | {"open", "owe"}))
    return current, rows


def match(rows, target):
    matches = [r for r in rows if r.name == target.name and r.security == target.security
               and r.profile == target.profile and r.saved == target.saved and r.supported]
    if len(matches) != 1:
        raise WifiError("网络已变化，请刷新后重新选择")
    return matches[0]


class Concurrent:
    label = "AirDrop 并发模式"

    def __init__(self, pid):
        self.pid = pid

    @staticmethod
    def available(state):
        return (state.get("mode") == "concurrent" and state.get("effectiveMode", "concurrent") == "concurrent"
                and state.get("modeChanging", False) is False and state.get("radio") == "on")

    def run(self, action, target, password, previous, stop):
        with radio.service_pipe(self.pid) as (h, pid, state):
            if not self.available(state):
                raise WifiError("无线模式已变化，请刷新网络列表")
            current, rows = service_networks(state)
            if action == "scan":
                cmd = {"do": "wifi-scan"}
            elif current != previous:
                raise WifiError("当前连接已变化，请先刷新")
            elif action == "disconnect" and current:
                cmd = {"do": "wifi-disconnect"}
            elif action == "connect":
                net = match(rows, target)
                check_password(net, password)
                cmd = {"do": "wifi-connect", "ssid": net.name, "hidden": False}
                if password:
                    cmd["password"] = password
                if not net.saved:
                    cmd["auto"] = False
            else:
                raise WifiError("当前连接已变化，请先刷新")
            if stop.is_set():
                raise WifiError("已取消")
            if action != "scan" or not state.get("scanning"):
                radio.write_frame(h, json.dumps(cmd, ensure_ascii=False).encode() + b"\n")
            del password, cmd
        # Never treat submitting a command as proof of a connection.
        for step in range(60 if action == "scan" else 100):
            if stop.wait(0.4):
                raise WifiError("已取消")
            with radio.service_pipe(self.pid) as (_, _, state):
                # The same service restarts its radio during a station change.
                # Wait through this transition without submitting the password again.
                if (action != "scan" and state.get("mode") == "concurrent"
                        and state.get("radio") in ("starting", "off")):
                    continue
                if not self.available(state):
                    raise WifiError("无线服务正在切换，请稍后刷新")
                current, rows = service_networks(state)
                if action == "scan":
                    if step >= 1 and state.get("scanning") is False:
                        return current, rows
                elif action == "connect":
                    if current == target.name:
                        return current, rows
                    if state.get("wifi") == "failed" and step > 2:
                        raise WifiError("连接失败，请检查密码、信号和网络安全类型")
                elif not current and not state.get("ssid") and state.get("wifi") in ("", "disconnected", "off", "idle"):
                    return current, rows
        raise WifiError("无线服务未在预期时间内确认，请刷新查看最新状态")


def select_provider():
    from .wlan import Windows
    reason = ""
    try:
        with radio.service_pipe() as (_, pid, state):
            if Concurrent.available(state):
                return Concurrent(pid)
            reason = "无线网卡未处于可用的并发模式，请检查无线服务"
    except ValueError:
        pass
    try:
        return Windows()
    except WifiError as exc:
        if reason:
            raise WifiError(reason) from exc
        raise


class Demo:
    label = "离线演示"

    def __init__(self):
        self.current = "工作室 5G"
        self.nets = [Network("工作室 5G", "wpa2/3-psk", 96, True),
                     Network("书房", "wpa2-psk", 82, True),
                     Network("云杉公寓", "wpa3-sae", 68),
                     Network("访客网络", "open", 46), Network("楼下咖啡馆", "wpa2-psk", 30)]

    def run(self, action, target, password, previous, stop):
        if action == "connect":
            self.current = target.name
        elif action == "disconnect":
            self.current = None
        return self.current, self.nets


def empty():
    return dict(source="", current=None, networks=[], busy="", issue="")


class Session:
    """Exactly one outstanding command. Only the worker holds backend-specific handles."""
    def __init__(self, demo, emit):
        self.demo = demo
        self.emit = emit
        self.provider = Demo() if demo else None
        self.stop = threading.Event()
        self.rows = {}
        self.current = None

    def start(self, action, key, password):
        if self.demo:
            self._execute(action, key, "")
        else:
            threading.Thread(target=self._execute, args=(action, key, password),
                             daemon=True, name="PodDesk Wi-Fi").start()

    def _execute(self, action, key, password):
        result = empty()
        try:
            if action == "scan" and not self.demo:
                self.provider = select_provider()
            target = self.rows.get(key)
            if not self.provider or (action == "connect" and not target):
                raise WifiError("网络已变化，请先刷新")
            if action == "disconnect" and (not self.current or key != self.current):
                raise WifiError("连接已变化，请刷新后重试")
            if action == "connect" and not self.demo:
                check_password(target, password)
            current, rows = self.provider.run(action, target, password, self.current, self.stop)
            self.current = current
            self.rows = {uuid4().hex: n for n in sorted(rows, key=lambda n: -(n.quality or 0))}
            result.update(source=self.provider.label, current=current,
                          networks=[n.public(k) for k, n in self.rows.items()])
        except WifiError as exc:
            result["issue"] = str(exc)
        except Exception:
            result["issue"] = "无法读取无线网络，请检查无线服务后刷新"
        if result["issue"]:
            self.rows = {}
            self.current = None
        if not self.stop.is_set():
            self.emit(result)

    def close(self):
        self.stop.set()
