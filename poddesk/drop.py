"""One explicitly enabled NekoDrop JSONL worker per protocol, without the desktop host.

Each Drop is single-use. Public keys only address its own live tables. No launcher
fallback, discovery by name, implicit accept, or automatic resubmission.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from uuid import uuid4

import psutil

from .engine import ENGINE, verified
from .files import Item, _check_local

_MAX_FRAME = 8 * 1024 * 1024
_TERMINAL = {"sent", "stored", "partial", "declined", "cancelled", "unconfirmed", "failed"}


def _text(value, fallback: str, limit: int = 64) -> str:
    if not isinstance(value, str):
        return fallback
    # Peer-controlled labels must not be able to hide suffixes with bidi controls.
    text = "".join(c for c in value[:512] if unicodedata.category(c)[0] != "C")
    return " ".join(text.split())[:limit].replace("<", "＜").replace(">", "＞") or fallback


def _summary(frame: dict) -> str:
    files = frame.get("files")
    parts = []
    if isinstance(files, list) and files:
        names = [_text(row.get("name"), "文件") for row in files[:2] if isinstance(row, dict)]
        parts.append("、".join(names) + ("…" if len(files) > 2 else "") + f"（{len(files)} 个文件）")
    links = frame.get("links")
    if isinstance(links, int) and links > 0:
        parts.append(f"{links} 条链接")
    return " · ".join(parts) or "共享内容"


def _result(frame: dict) -> tuple[str, str]:
    """Only final engine events count, never progress or command submission."""
    state = frame.get("state")
    reason = frame.get("reason")
    if reason == "unconfirmed" or (state in ("sent", "done") and frame.get("confirmed") is False):
        return "unconfirmed", "未收到最终回执，请向对方核实后再决定是否重发"
    if state in ("sent", "done"):
        if frame.get("allFilesSent") is False:
            return "partial", "仅部分文件送达，请核对收件端"
        return "sent", ""
    if state in ("declined", "refused") or reason == "declined":
        return "declined", "请求被拒绝或已到期"
    if state == "cancelled" or reason == "cancelled":
        return "cancelled", "传输已取消"
    if state in ("asking", "sending", "finishing"):
        return state, ""
    reason = str(reason).lower()
    if reason in ("receiver_changed", "peer_gone", "gone") or "certificate" in reason:
        return "failed", "收件设备已改变或离线，请重新选择"
    if "space" in reason or "disk" in reason:
        return "failed", "无法预留磁盘空间，请检查剩余容量"
    if "pin" in reason:
        return "failed", "暂不支持对方要求的 PIN 码"
    if "timeout" in reason or "timed out" in reason:
        return "failed", "传输超时，请核对对方是否收到"
    return "failed", "未能完成传输，请检查连接并核实对方是否收到"


@dataclass(frozen=True)
class _Target:
    key: str
    handle: str
    name: str
    kind: str


def device_kind(frame):
    for field in ("deviceType", "kind", "model", "deviceModel", "type", "name"):
        value = str(frame.get(field, "")).lower()
        for kind, words in (
            ("tablet", ("ipad", "tablet")),
            ("phone", ("iphone", "phone", "mobile")),
            ("laptop", ("macbook", "laptop", "notebook")),
            ("desktop", ("desktop", "imac", "mac mini", "mac pro", "computer", " pc")),
        ):
            if any(word in value for word in words):
                return kind
    return "unknown"


class Drop:
    def __init__(self, protocol: str, folder: str, emit: Callable[[dict], None]):
        if protocol not in ("airdrop", "localsend"):
            raise ValueError("不支持的协议")
        self.protocol = protocol
        self.folder = Path(folder)
        self._emit = emit
        self._lock = threading.RLock()
        self._proc = None
        self._threads = []
        self._closed = False
        self._stopped = False
        self._targets: dict[str, _Target] = {}   # roster id -> current selection
        self._offers: dict[str, str] = {}         # request id -> public key
        self._receiving: dict[str, str] = {}      # accepted request id -> job
        self._sending: dict[str, str] = {}        # wire id -> job
        self._seen_jobs = set()
        self._status = ""

    def _preflight(self):
        if not ENGINE.is_absolute() or not ENGINE.is_file() or ENGINE.is_symlink():
            raise ValueError("内置投送引擎缺失，请重新解压完整安装包")
        _check_local(ENGINE)
        if self.protocol == "airdrop" and ENGINE.with_name("lan-share-only").exists():
            raise ValueError("当前引擎仅支持局域网传输")
        for proc in psutil.process_iter(["name"]):
            name = (proc.info["name"] or "").lower()
            if name in {"nekodrop.exe", "nekodrop-gpui.exe", f"nekodrop-{self.protocol}.exe"}:
                raise ValueError("请先退出原 NekoDrop 客户端，避免重复接收")
            if name == "nekodrop-engine.exe":
                try:
                    if proc.cmdline()[1:2] == [self.protocol]:
                        raise ValueError("该协议已由其他程序使用")
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    # The installed SYSTEM service may also use this executable.
                    continue

    def _profile(self):
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        if not local.is_absolute():
            raise ValueError("找不到当前用户的数据目录")
        return local / "PodDesk" / "engines" / self.protocol

    def _args(self, profile: Path):
        args = [str(ENGINE), self.protocol, "--name", "appledows"]
        if self.protocol == "airdrop":
            return args + ["--outdir", str(self.folder), "--keys", str(profile / "identity")]
        return args + ["--folder", str(self.folder), "--data", str(profile / "identity")]

    def start(self):
        with self._lock:
            if self._closed or self._proc is not None:
                raise ValueError("请重新创建传输会话")
            self._preflight()
            profile = self._profile()
            _check_local(self.folder / "received")
            _check_local(profile / "identity" / "key")
            _check_local(profile / "temp" / "preview")
            # Neither ambient credentials nor NekoDrop account, profile and preview
            # directories are needed. Use the normal user account for OS-level APIs.
            env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMPUTERNAME",
                                             "PROGRAMDATA", "USERPROFILE") if k in os.environ}
            env.update(LOCALAPPDATA=str(profile), NEKODROP_BLE_STANDBY="0",
                       TEMP=str(profile / "temp"), TMP=str(profile / "temp"))
            try:
                (profile / "temp").mkdir(parents=True, exist_ok=True)
                (profile / "identity").mkdir(exist_ok=True)
                self.folder.mkdir(parents=True, exist_ok=True)
                with verified(ENGINE):
                    self._proc = subprocess.Popen(
                        self._args(profile), cwd=profile, env=env,
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
            except OSError as exc:
                raise ValueError("无法准备收件目录或启动传输引擎") from exc
            for fn in (self._read, self._diagnostics):
                thread = threading.Thread(target=fn, name=f"{self.protocol}-{fn.__name__}", daemon=True)
                thread.start()
                self._threads.append(thread)
        try:
            with self._lock:
                if self.protocol == "localsend":
                    self._write({"do": "config", "values": {"takeAll": False, "discoverable": True}})
                    if not self._status:
                        self._detail("正在发现设备 · 仅在可信局域网使用")
                elif not self._status:
                    self._detail("正在检查 AirDrop 引擎和 awdl0 接口", preparing=True)
                self._write({"do": "look", "on": True})
        except Exception:
            self.close()
            raise

    def _write(self, command: dict):
        if self._closed or self._stopped or self._proc is None or self._proc.poll() is not None:
            raise ValueError("传输引擎已停止")
        data = json.dumps(command, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
        if len(data) > _MAX_FRAME:
            raise ValueError("文件清单过长，请分批发送")
        # A hung protocol worker must not block the shared controller indefinitely.
        timeout = threading.Timer(3, self._proc.kill)
        timeout.daemon = True
        timeout.start()
        try:
            self._proc.stdin.write(data)
            self._proc.stdin.flush()
        except OSError as exc:
            raise ValueError("传输通道已断开，请核实收件端") from exc
        finally:
            timeout.cancel()

    def send(self, job: str, target: str, paths: list[str]):
        if not paths:
            raise ValueError("请先添加文件")
        try:
            files = [str(Item.read(path).path) for path in paths]
        except OSError as exc:
            raise ValueError("待发文件已不可用") from exc
        with self._lock:
            peer = next((p for p in self._targets.values() if p.key == target), None)
            if not peer:
                raise ValueError("收件设备已改变，请重新选择")
            if not job or job in self._seen_jobs:
                raise ValueError("该发送请求已处理")
            wire = uuid4().hex
            self._write({"do": "send", "id": wire, "peer": peer.handle, "files": files})
            self._sending[wire] = job
            self._seen_jobs.add(job)

    def answer(self, offer: str, accept: bool):
        with self._lock:
            raw = next((raw for raw, key in self._offers.items() if key == offer), None)
            if not raw or type(accept) is not bool:
                raise ValueError("收件请求已失效")
            self._write({"do": "answer", "id": raw, "accept": accept})
            del self._offers[raw]
            self._receiving[raw] = offer

    def cancel(self, job: str):
        with self._lock:
            for table in (self._sending, self._receiving):
                for raw, key in table.items():
                    if key == job:
                        self._write({"do": "cancel", "id": raw})
                        return  # Only the engine knows whether the commit already won.
            raise ValueError("该传输已结束")

    def _detail(self, message: str, *, preparing=False):
        if self._status != message:
            self._status = message
            self._emit({"event": "status", "detail": message, "preparing": preparing})

    def _remove(self, raw: str):
        peer = self._targets.pop(raw, None)
        if peer:
            self._emit({"event": "gone", "key": peer.key})

    def _remember(self, raw: str, frame: dict):
        if self.protocol == "airdrop":
            handle = frame.get("targetId")
            if not isinstance(handle, str) or not handle.startswith("airdrop:") or len(handle) <= 8:
                self._remove(raw)
                self._detail("引擎缺少可锁定的收件人标识，请更新 appledows")
                return
        else:
            if not raw.startswith("ls:") or frame.get("pinnedTls") is False:
                self._remove(raw)
                self._detail("已忽略缺少有效标识或仅支持明文的收件端")
                return
            # Old workers accept ls: only. Never retry a failed pinned selector as ls:.
            handle = "pinned:" + raw if frame.get("pinnedTls") is True else raw
        name = _text(frame.get("name"), "未命名设备")
        kind = device_kind(frame)
        old = self._targets.get(raw)
        if old and (old.handle, old.name, old.kind) == (handle, name, kind):
            return
        self._remove(raw)
        peer = _Target(uuid4().hex, handle, name, kind)
        self._targets[raw] = peer
        self._emit({"event": "peer", "key": peer.key, "name": name, "kind": kind})

    def _job(self, key, frame, phase, reason=""):
        event = dict(event="job", key=key, phase=phase, reason=reason, can_cancel=phase not in _TERMINAL)
        if phase == "stored":
            # Only use final engine names, never the names from an offer.
            names = frame.get("names", frame.get("paths"))
            paths = []
            if isinstance(names, list):
                for name in names[:500]:
                    if not isinstance(name, str) or not name:
                        continue
                    path = self.folder / name
                    try:
                        if path.parent == self.folder:
                            paths.append(str(Item.read(str(path)).path))
                    except (ValueError, OSError):
                        continue
            event["paths"] = paths
        for field in ("done", "total"):
            if type(frame.get(field)) is int and 0 <= frame[field] <= 2**63 - 1:
                event[field] = frame[field]
        self._emit(event)

    def _frame(self, frame: dict):
        """Called serially by the single stdout reader under _lock."""
        event, raw = frame.get("event"), frame.get("id")
        if self.protocol == "airdrop":
            if event == "ready":
                if frame.get("ask") is not True:
                    raise ValueError("收件确认未开启")
                self._emit(dict(event="awdl", state="ready"))
            elif event == "link" and type(frame.get("up")) is bool:
                # Link updates can replace the controller's last receiving status.
                self._status = ""
                self._emit(dict(event="awdl", state="up" if frame["up"] else "down"))
                if not frame["up"]:
                    for old in list(self._targets):
                        self._remove(old)
            elif event == "receiving":
                if frame.get("on") is True:
                    self._emit(dict(event="awdl", state="up"))
                    self._detail("AWDL 接收已开启")
                elif frame.get("on") is False:
                    self._detail("接收未就绪，请检查 AWDL 连接或端口")
        if not isinstance(raw, str) or not 0 < len(raw) <= 512:
            return
        if event == "peer":
            self._remember(raw, frame)
        elif event == "peer_gone":
            self._remove(raw)
        elif event == "asked":
            if raw in self._offers or raw in self._receiving:
                return
            if frame.get("waits") is not True:
                raise ValueError("非交互收件请求")
            key = self._offers[raw] = uuid4().hex
            self._emit(dict(event="offer", key=key, name=_text(frame.get("sender"), "未知设备"),
                            summary=_summary(frame)))
        elif event == "send" and raw in self._sending:
            phase, reason = _result(frame)
            key = self._sending[raw]
            if phase in _TERMINAL:
                del self._sending[raw]
            self._job(key, frame, phase, reason)
        elif event in ("answered", "incoming", "stored", "lost"):
            if raw in self._offers:
                if event in ("answered", "lost"):
                    self._emit(dict(event="expired", key=self._offers.pop(raw)))
                return
            key = self._receiving.get(raw)
            if not key:
                return
            reason = ""
            if event == "answered" and frame.get("how") != "accepted":
                phase = "declined"
            elif event == "stored":
                phase = "stored"
            elif event == "lost":
                phase, reason = _result({"reason": frame.get("reason")})
            else:
                phase = "receiving"
            if phase in _TERMINAL:
                del self._receiving[raw]
            self._job(key, frame, phase, reason)

    def _read(self):
        error = "传输引擎已停止，请检查安装或端口占用"
        try:
            while line := self._proc.stdout.readline(_MAX_FRAME + 1):
                if len(line) > _MAX_FRAME:
                    raise ValueError("frame too large")
                data = json.loads(line)
                if not isinstance(data, dict):
                    raise ValueError("invalid frame")
                if data.get("event") == "fatal":
                    error = "无法初始化传输身份，请检查本机凭据目录"
                    break
                with self._lock:
                    self._frame(data)
        except (ValueError, RecursionError, OSError):
            error = "引擎数据无效或版本不兼容，已停止该协议"
        finally:
            if self._proc.poll() is None and not self._closed:
                self._proc.kill()
            with self._lock:
                self._stopped = True
                if not self._closed:
                    self._emit(dict(event="stopped", detail=error))

    def _diagnostics(self):
        # Never forward identity details, file names or untrusted protocol logs.
        try:
            while line := self._proc.stderr.readline(8192):
                if self.protocol == "localsend":
                    with self._lock:
                        if b"AddressAlreadyInUse" in line or b"Receiving is off" in line:
                            self._detail("端口被占用，当前仅能发送")
                        elif b"discovery unavailable" in line:
                            self._detail("无法发现设备，请检查局域网与端口")
        except (OSError, ValueError):
            pass

    def close(self):
        with self._lock:
            if self._closed:
                return
            proc = self._proc
            if proc is not None and proc.poll() is None:
                try:
                    self._write({"do": "quit"})
                except ValueError:
                    pass
            self._closed = True
        if proc is None:
            return
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
        for thread in self._threads:
            if thread is not threading.current_thread():
                thread.join(timeout=1)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                stream.close()
            except OSError:
                pass
