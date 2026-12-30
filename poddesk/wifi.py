"""Wi-Fi selection, validated service access, and per-scan network identities."""
from dataclasses import dataclass
from copy import copy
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
    auto: bool | None = None
    connected: bool = False

    def public(self, key):
        return dict(key=key, name=self.name, connected=self.connected, auto=self.auto, profile=self.profile or self.name, signal=self.quality, saved=self.saved,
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
                                supported=sec in PERSONAL | {"open", "owe"}, auto=item.get("auto") if saved else None))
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
        self.power = True
        self.manage = False
        self.profiles = {}

    def observe(self, state):
        self.manage = type(state.get("stationEnabled")) is bool
        self.power = state.get("stationEnabled", True)
        self.profiles = {item["ssid"]: item["auto"] for item in state.get("known", [])
                         if isinstance(item, dict) and valid_name(item.get("ssid"))
                         and type(item.get("auto")) is bool}
        return service_networks(state) if self.power else (None, [])

    def manage_station(self, action, target, value, stop, progress):
        with radio.service_pipe(self.pid) as (h, _, state):
            if not self.available(state) or type(state.get("stationEnabled")) is not bool:
                raise WifiError("请先升级 appledows 无线服务至 0.6.0")
            old = self.profiles
            self.observe(state)
            if action == "power":
                cmd = {"do": "wifi-power", "on": value}
            else:
                if target not in old or self.profiles.get(target) != old[target]:
                    raise WifiError("已保存网络发生变化，请刷新")
                cmd = {"do": "wifi-" + action, "ssid": target}
                if action == "auto":
                    cmd["on"] = value
            if stop.is_set():
                raise WifiError("已取消")
            radio.write_frame(h, json.dumps(cmd, ensure_ascii=False).encode() + b"\n")
        for _ in range(300):
            if stop.wait(.1):
                raise WifiError("已取消")
            with radio.service_pipe(self.pid) as (_, _, state):
                if not self.available(state):
                    continue
                result = self.observe(state)
                if action == "power" and value and self.power and state.get("scanning") and progress:
                    progress(*result)
                if (action == "power" and self.power == value and (not value or not state.get("scanning"))
                        or action == "auto" and self.profiles.get(target) == value
                        or action == "forget" and target not in self.profiles):
                    return result
        raise WifiError("未收到无线服务确认，请刷新")

    @staticmethod
    def available(state):
        return (state.get("mode") == "concurrent" and state.get("effectiveMode", "concurrent") == "concurrent"
                and state.get("modeChanging", False) is False and state.get("radio") == "on")

    def run(self, action, target, password, previous, stop, progress=None):
        if action in ("power", "auto", "forget"):
            return self.manage_station(action, target, password, stop, progress)
        with radio.service_pipe(self.pid) as (h, pid, state):
            if not self.available(state):
                raise WifiError("无线模式已变化，请刷新网络列表")
            current, rows = self.observe(state)
            if action == "status" or action == "scan" and not self.power:
                return current, rows
            if not self.power:
                raise WifiError("无线局域网已关闭")
            if action == "scan":
                if progress:
                    progress(current, rows)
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
        scanning = action == "scan"
        started = state.get("scanning") is True
        for step in range(240 if scanning else 100):
            if stop.wait(.1 if scanning else .4):
                raise WifiError("已取消")
            with radio.service_pipe(self.pid) as (_, _, state):
                # The same service restarts its radio during a station change.
                # Wait through this transition without submitting the password again.
                if (action != "scan" and state.get("mode") == "concurrent"
                        and state.get("radio") in ("starting", "off")):
                    continue
                if not self.available(state):
                    raise WifiError("无线服务正在切换，请稍后刷新")
                current, rows = self.observe(state)
                if action == "scan":
                    started |= state.get("scanning") is True
                    if (started or step >= 4) and state.get("scanning") is False:
                        return current, rows
                    if progress:
                        progress(current, rows)
                elif action == "connect":
                    if current == target.name:
                        return current, rows
                    if state.get("wifi") == "failed" and step > 2:
                        raise WifiError("连接失败，请检查密码、信号和网络安全类型")
                elif not current and not state.get("ssid") and state.get("wifi") in ("", "disconnected", "off", "idle"):
                    return current, rows
        raise WifiError("无线服务未在预期时间内确认，请刷新查看最新状态")


def _warm_cache(cancel):
    # Some radios return all BSS events together after a long sweep. Seed only
    # the service's own volatile cache. Never wake a radio or touch Windows WLAN.
    try:
        with radio.service_pipe() as (handle, _, state):
            if (Concurrent.available(state) and state.get("stationEnabled") is True
                    and state.get("wifi") in ("", "idle", "disconnected") and not state.get("ssid")
                    and state.get("networks") == [] and state.get("scanning") is False
                    and not cancel.is_set()):
                radio.write_frame(handle, b'{"do":"wifi-scan"}\n')
    except (ValueError, OSError):
        # Optional service. Opening the page performs the normal provider check.
        return


def warm_cache():
    cancel = threading.Event()
    threading.Thread(target=_warm_cache, args=(cancel,), daemon=True, name="appledows Wi-Fi cache").start()
    return cancel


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
        self.power = self.manage = True
        self.profiles = {"工作室 5G": True, "书房": False}
        self.current = "工作室 5G"
        self.nets = [Network("工作室 5G", "wpa2/3-psk", 96, True),
                     Network("书房", "wpa2-psk", 82, True),
                     Network("云杉公寓", "wpa3-sae", 68),
                     Network("访客网络", "open", 46), Network("楼下咖啡馆", "wpa2-psk", 30)]

    def run(self, action, target, password, previous, stop, progress=None):
        if action == "power":
            self.power = password
            if not self.power:
                self.current = None
        elif action == "auto":
            self.profiles[target] = password
        elif action == "forget":
            self.profiles.pop(target, None)
            if target == self.current:
                self.current = None
        elif action == "connect":
            self.profiles.setdefault(target.name, False)
            self.current = target.name
        elif action == "disconnect":
            self.current = None
        from dataclasses import replace
        return self.current, [replace(n, saved=n.name in self.profiles,
                                      auto=self.profiles.get(n.name)) for n in self.nets] if self.power else []


def empty():
    return dict(source="", current=None, networks=[], busy="", issue="", power=None, manage=False, profiles=[])


class Session:
    """Exactly one outstanding command. Only the worker holds backend-specific handles."""
    def __init__(self, demo, emit):
        self.demo = demo
        self.emit = emit
        self.provider = Demo() if demo else None
        self.stop = threading.Event()
        self.rows = {}
        self.profiles = {}
        self.current = None
        self.published = None

    def take_over(self, previous):
        # A read-only scan can be retired without waiting for the OS. Use only
        # its last published immutable tables, never the in-flight request.
        self.published = previous.published
        if self.published:
            provider, self.rows, self.profiles, self.current = self.published
            self.provider = copy(provider)

    def _snapshot(self, current, rows, preserve, busy):
        old = {(n.name, n.security, n.profile, n.saved): k
               for k, n in self.rows.items()} if preserve else {}
        self.rows = {}
        ordered = sorted(rows, key=lambda n: (n.quality is None, -(n.quality or 0), n.name.casefold(), n.security))
        for n in ordered:
            identity = (n.name, n.security, n.profile, n.saved)
            self.rows[old.pop(identity, None) or uuid4().hex] = n
        profiles = self.provider.profiles
        prior = {name: k for k, name in self.profiles.items()} if preserve else {}
        self.profiles = {prior.get(name) or uuid4().hex: name for name in profiles}
        self.current = current
        self.published = (copy(self.provider), self.rows, self.profiles, current)
        return dict(source=self.provider.label, power=self.provider.power, manage=self.provider.manage,
                    current=current, busy=busy, issue="",
                    profiles=[dict(key=k, name=name, auto=profiles[name]) for k, name in self.profiles.items()],
                    networks=[n.public(k) for k, n in self.rows.items()])

    def start(self, action, key, password):
        if self.demo:
            self._execute(action, key, password if action in ("power", "auto") else "")
        else:
            threading.Thread(target=self._execute, args=(action, key, password),
                             daemon=True, name="appledows Wi-Fi").start()

    def _execute(self, action, key, password):
        result = empty()
        latest = None
        try:
            if action in ("scan", "status") and not self.demo:
                previous = self.provider
                self.provider = select_provider()
                # Never carry network/profile keys over to a different adapter or service process.
                if (type(previous) is not type(self.provider)
                        or getattr(previous, "pid", None) != getattr(self.provider, "pid", None)
                        or bytes(getattr(previous, "guid", b"")) != bytes(getattr(self.provider, "guid", b""))):
                    self.rows = {}
                    self.profiles = {}
            target = self.rows.get(key)
            if action in ("auto", "forget"):
                target = self.profiles.get(key)
                if not target:
                    raise WifiError("已保存网络发生变化，请刷新")
            if not self.provider or (action == "connect" and not target):
                raise WifiError("网络已变化，请先刷新")
            if action == "disconnect" and (not self.current or key != self.current):
                raise WifiError("连接已变化，请刷新后重试")
            if action == "connect" and not self.demo:
                check_password(target, password)

            def progress(current, rows):
                nonlocal latest
                if self.stop.is_set():
                    raise WifiError("已取消")
                sample = (current, rows, self.provider.power, self.provider.profiles)
                if sample != latest:
                    self.emit(self._snapshot(current, rows, latest is not None, "scan"))
                    latest = sample

            current, rows = self.provider.run(action, target, password, self.current, self.stop, progress)
            result = self._snapshot(current, rows, action == "status" or latest is not None, "")
        except WifiError as exc:
            result["issue"] = str(exc)
        except Exception:
            result["issue"] = "无法读取无线网络，请检查无线服务后刷新"
        if result["issue"] and latest is not None and self.published:
            # A timeout does not mean the user turned off Wi-Fi.
            self.take_over(self)
            result = self._snapshot(self.current, list(self.rows.values()), True, "") | {"issue": result["issue"]}
        elif result["issue"]:
            self.published = None
            self.rows = {}
            self.profiles = {}
            self.current = None
        if not self.stop.is_set():
            self.emit(result)

    def close(self):
        self.stop.set()
