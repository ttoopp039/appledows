"""Python adapter host for the single-writer Rust controller."""
from __future__ import annotations

import os
import time
import uuid
from contextlib import ExitStack, suppress
from pathlib import Path

try:
    from ._backend import Controller, FINAL
except ModuleNotFoundError as error:
    raise ImportError("请先使用当前 Python 运行 build_backend.py 编译 Rust 后端") from error

from . import audio, history, wifi
from .files import Item, hold

MODES = ("anc", "adaptive", "transparency", "off")


def token():
    return uuid.uuid4().hex


def empty_pods():
    from .ear.routing import empty_route
    return dict(smart_switch=empty_route(), source="none", link="unavailable", epoch="", name="", model="", cells=[],
                in_ear=[None, None], reported=None, shown=None, allowed=[], pending=None,
                case_event="", issue="", devices=[])


def native(module, folder, emit):
    if module == "ear":
        from .ear import Ear
        return Ear(emit)
    from .drop import Drop
    folder.mkdir(parents=True, exist_ok=True)
    return Drop(module, str(folder), emit)


class Desk:
    """Own OS resources. The controller borrows this host for each operation.

    Adapter callbacks must post to the mailbox and never re-enter the controller.
    """
    _token = staticmethod(token)
    _wall_time = staticmethod(time.time)

    def __init__(self, folder: Path, post, factory=native, clock=time.monotonic):
        self._state = Controller()
        self.folder, self.post, self.factory, self.now = folder, post, factory, clock
        self.players = {}
        self.leases = {}
        self.files = []
        self.history = None
        self.pods = empty_pods()
        self.media = self.radio = None
        self.media_error = ""
        self.wifi = wifi.empty()
        self.wifi_session = self.wifi_warmup = None
        self.audio = audio.empty()
        self.audio_session = None

    def __getattr__(self, name):
        if name in ("generations", "status", "notice", "batch", "demo", "awdl", "airdrop_mode",
                    "airdrop_seconds", "jobs", "targets", "offers"):
            return getattr(self._state, name)
        raise AttributeError(name)

    @property
    def revision(self):
        return self._state.revision

    def active(self, module=None):
        return self._state.active(module)

    def tell(self, message):
        self._state.tell(message, self.now())

    def view(self):
        return self._state.view(self)

    def tick(self):
        self._state.tick(self, self.now())

    def next_deadline(self):
        due = self._state.next_deadline(self)
        if self.media:
            refresh = self.now() + 0.2
            due = refresh if due is None else min(due, refresh)
        if self._state.demo:
            for replay in self.players.values():
                if replay.queue:
                    when = replay.queue[0][0]
                    due = when if due is None else min(due, when)
        return due

    def dispatch(self, cmd):
        try:
            self._state.dispatch(self, cmd, self.now())
        except ValueError as exc:
            self.tell(str(exc))
        except OSError:
            self.tell("无法访问文件或设备，请检查路径、占用状态和访问权限")
        except (KeyError, TypeError, OverflowError):
            self.tell("操作对象已失效，请重新选择")

    def receive(self, module, generation, event):
        if generation:
            self._state.receive(self, module, generation, event, self.now())

    def close(self):
        self._state.close(self, self.now())

    def restore_history(self, path):
        self.history = path
        try:
            self._state.restore(self._read_history())
        except ValueError as exc:
            self.tell(str(exc))

    def _read_history(self):
        try:
            return history.read(self.history, FINAL, token)
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
            self.history = None
            raise ValueError("无法读取本地记录，已保留原文件，当前仅显示本次传输") from None

    def _save(self, jobs):
        try:
            history.save(self.history, jobs, FINAL)
            return True
        except (ValueError, OSError):
            return False

    def _reset_files(self, demo):
        self.files.clear()
        if demo:
            from .demo import samples
            self.files = samples()
        elif self.history:
            return self._read_history()

    def _files_view(self):
        return [item.as_view() for item in self.files]

    def _stage(self, cmd):
        if cmd["op"] == "clear":
            self.files.clear()
        elif cmd["op"] == "remove":
            self.files = [i for i in self.files if str(i.path) != cmd["path"]]
        else:
            paths = cmd["paths"]
            if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
                raise ValueError("请选择文件")
            items = {i.path: i for i in self.files}
            for path in paths:
                item = Item.read(path)
                items.setdefault(item.path, item)
                if len(items) > 500:
                    raise ValueError("请分批发送，每次最多 500 项")
            if len(items) == len(self.files):
                return False
            self.files = list(items.values())
        return True

    def _prepare(self, cmd, direct):
        items = self.files
        if direct:
            paths = cmd["paths"]
            if not isinstance(paths, list) or not 1 <= len(paths) <= 500:
                raise ValueError("每次请选择 1 至 500 个文件")
            items = [Item.read(path) for path in dict.fromkeys(paths)]
        summary = items[0].path.name
        if len(items) > 1:
            summary += f" 等 {len(items)} 个文件"
        return items, [str(i.path) for i in items], summary, sum(i.size for i in items)

    def _submit(self, module, raw, job, peer, items, paths, demo):
        with ExitStack() as lease:
            if not demo:
                lease.enter_context(hold(items))
            self.players[module].send(raw, peer, paths)
            self.leases[job] = lease.pop_all()

    def _release(self, key):
        lease = self.leases.pop(key, None)
        if lease:
            lease.close()

    def _open(self, op):
        if op == "open_folder":
            self.folder.mkdir(parents=True, exist_ok=True)
            os.startfile(self.folder)
        else:
            os.startfile({"bluetooth_settings": "ms-settings:bluetooth", "sound_settings": "ms-settings:sound"}[op])

    def _start(self, module, generation, demo, standby):
        def emit(event):
            self.post(module, generation, event)
        if demo:
            from .demo import Replay
            instance = Replay(module, emit, self.now)
        else:
            instance = self.factory(module, self.folder, emit)
        self.players[module] = instance
        if standby:
            instance.start(standby=True)
        else:
            instance.start()

    def _stop(self, module):
        if module == "airdrop":
            self.radio = None
        if module == "ear":
            self._stop_media()
            self.pods = empty_pods()
        player = self.players.pop(module, None)
        if player:
            with suppress(Exception):
                player.close()

    def _tick(self, demo):
        if self.media:
            self.media.update(self.pods)
        if demo:
            for player in self.players.values():
                player.tick()

    def _stop_media(self):
        if self.media:
            self.media.close()
            self.media = None
        self.media_error = ""

    def _media(self, enabled, generation):
        self._stop_media()
        if enabled:
            from .media import Media
            epoch = self.pods["epoch"]

            def failed():
                self.post("ear", generation, {"event": "media_error", "epoch": epoch})
            self.media = Media(epoch, failed)
            self.media.update(self.pods)

    def _media_error(self, epoch):
        if self.media and self.media.epoch == epoch:
            self._stop_media()
            self.media_error = "无法控制当前播放器，已停用联动"

    def _pods(self, pods):
        self.pods = empty_pods() | pods
        if self.media:
            if (self.pods["epoch"] != self.media.epoch or self.pods["link"] != "ready"
                    or self.pods.get("ear_detection") is False):
                self._stop_media()
            else:
                self.media.update(self.pods)

    def _wake(self):
        from .radio import Radio, ServiceUnavailable
        self.radio = self.radio or Radio(clock=self.now)
        try:
            requested = self.radio.wake()
        except ServiceUnavailable as exc:
            return "blocked", str(exc)
        except ValueError as exc:
            return "retry", str(exc)
        return "waiting", "已请求唤醒，等待 AWDL 连接…" if requested else "无线服务正在运行，等待 AWDL 连接…"

    def _touch(self):
        try:
            self.radio.touch()
        except ValueError as exc:
            return str(exc)

    def _warmup(self):
        if not self.wifi_warmup:
            self.wifi_warmup = wifi.warm_cache()

    def _cancel_warmup(self):
        if self.wifi_warmup:
            self.wifi_warmup.set()
            self.wifi_warmup = None

    def _wifi(self, cmd, demo, generation):
        if not self.wifi_session or self.wifi["busy"]:
            previous = self.wifi_session
            if previous:
                previous.close()
            self.wifi_session = wifi.Session(demo, lambda result: self.post(
                "wifi", generation, dict(event="wifi", result=result)))
            if previous:
                self.wifi_session.take_over(previous)
        action = cmd["action"]
        self.wifi = dict(self.wifi, busy=action, issue="")
        try:
            value = cmd.get("password", "") if action == "connect" else cmd.get("enabled")
            self.wifi_session.start(action, cmd.get("key"), value)
            return True
        except Exception:
            self.wifi = dict(self.wifi, busy="", issue="无法启动 Wi-Fi 操作")
            return False

    def _audio(self, cmd, demo, generation):
        if not self.audio_session:
            self.audio_session = audio.Session(demo, lambda result: self.post(
                "audio", generation, dict(event="audio", result=result)))
        self.audio_session.submit(cmd)

    def _close_sessions(self):
        if self.audio_session:
            self.audio_session.close()
            self.audio_session = None
        self.audio = audio.empty()
        self._cancel_warmup()
        if self.wifi_session:
            self.wifi_session.close()
            self.wifi_session = None
        self.wifi = wifi.empty()
