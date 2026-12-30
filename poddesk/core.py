"""Single-writer application model. Only immutable copies go to the native UI."""
from __future__ import annotations

import copy
import math
import os
import time
import uuid
from collections import OrderedDict
from contextlib import ExitStack, suppress
from pathlib import Path

from .files import Item, hold
from . import wifi, audio, history

DURATIONS = {f"{n}min": n * 60 for n in range(5, 31, 5)}

MODULES = ("airdrop", "localsend", "ear")
MODES = ("anc", "adaptive", "transparency", "off")
FINAL = frozenset(("sent", "stored", "partial", "declined", "cancelled", "unconfirmed", "failed", "interrupted"))
PROGRESS = {"queued": 0, "asking": 1, "sending": 2, "receiving": 2, "finishing": 3}


def token():
    return uuid.uuid4().hex


def empty_pods():
    return dict(source="none", link="unavailable", epoch="", name="", model="", cells=[],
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
    def __init__(self, folder: Path, post, factory=native, clock=time.monotonic):
        self.folder = folder
        self.factory = factory
        self.post = post
        self.now = clock
        self.revision = 0
        self.batch = 0
        self.demo = False
        self.players = {}
        self.generations = {}
        self.status = {m: "未开启" for m in MODULES}
        self.targets = {}
        self.offers = {}
        self.jobs = {}
        self.job_ids = {}
        self.leases = {}
        self.pods = empty_pods()
        self.files = []
        self.notice = ""
        self.deadline = 0
        self.seen = OrderedDict()
        self.media = None
        self.media_error = ""
        self.radio = None
        self.awdl = "off"
        self.awdl_preparing = False
        self.awdl_due = 0
        self.airdrop_mode = "off"
        self.airdrop_until = None
        self.airdrop_seconds = None
        self.wifi = wifi.empty()
        self.wifi_session = None
        self.wifi_warmup = None
        self.audio = audio.empty()
        self.history = None
        self.audio_session = None

    def restore_history(self, path):
        self.history = path
        try:
            self.jobs = history.read(path, FINAL, token)
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
            self.history = None
            self.tell("无法读取本地记录，已保留原文件，当前仅显示本次传输")

    def view(self):
        def public(rows):
            return [{k: v for k, v in row.items() if not k.startswith("_")} for row in rows]

        draining = self.airdrop_mode == "off" and "airdrop" in self.players
        radios = {m: dict(enabled=m in self.players, detail=self.status[m]) for m in MODULES}
        radios["airdrop"]["preparing"] = self.awdl_preparing
        if draining:
            radios["airdrop"] = dict(enabled=False, detail="已停止新投送，正在完成当前传输")
        return copy.deepcopy(dict(
            demo=self.demo, wifi=self.wifi, audio=self.audio, batch_rev=self.batch, files=[i.as_view() for i in self.files],
            airdrop_mode=self.airdrop_mode, airdrop_seconds=self.airdrop_seconds,
            awdl=self.awdl, can_wake=self.awdl == "retry" and not self.active() and not self.offers,
            targets=public(t for t in self.targets.values() if not draining or t["protocol"] != "airdrop"),
            offers=public(self.offers.values()),
            jobs=public(sorted(reversed(self.jobs.values()), key=lambda j: j["created"], reverse=True)),
            pods=dict(self.pods, media=self.media is not None, media_issue=self.media_error), notice=self.notice,
            folder=str(self.folder), radios=radios))

    def tell(self, msg):
        self.notice = msg
        self.deadline = self.now() + 6
        self.revision += 1

    def tick(self):
        self._check_airdrop_time()
        if self.awdl in ("starting", "probing", "waiting") and self.now() >= self.awdl_due:
            if self.awdl == "starting":
                self._wireless("expired", "AirDrop 引擎启动超时，请关闭后重试")
            elif self.awdl == "waiting" or self.now() > self.awdl_due + 3:
                self._wireless("retry", "AWDL 仍未连接，请检查无线模式、网卡和驱动")
            else:
                self._wake()
        if self.radio and (self.active("airdrop") or any(
                r["protocol"] == "airdrop" for r in self.offers.values())):
            try:
                self.radio.touch()
            except ValueError as exc:
                self.tell(str(exc))
        if self.media:
            self.media.update(self.pods)
        if self.notice and self.now() >= self.deadline:
            self.tell("")
        if self.demo:
            for player in list(self.players.values()):
                player.tick()

    def active(self, module=None):
        return any(j["phase"] not in FINAL and (module is None or j["protocol"] == module)
                   for j in self.jobs.values())

    def _set_airdrop(self, mode, allow_wake):
        if mode not in ("always", "off") and mode not in DURATIONS:
            raise ValueError("请选择 AirDrop 允许时长")
        if mode == "off":
            self._close_airdrop()
            return
        if self.wifi["busy"] not in ("", "scan", "status"):
            raise ValueError("Wi-Fi 正在切换，请稍后开启 AirDrop")
        self._cancel_warmup()
        self._start("airdrop", allow_wake=allow_wake)
        self.airdrop_mode = mode
        self.airdrop_seconds = DURATIONS.get(mode)
        self.airdrop_until = self.now() + self.airdrop_seconds if self.airdrop_seconds else None

    def _check_airdrop_time(self):
        if self.airdrop_until is None:
            return
        remaining = math.ceil(self.airdrop_until - self.now())
        if remaining <= 0:
            self._close_airdrop()
            self.tell("AirDrop 定时已到，已停止新投送")
        elif remaining != self.airdrop_seconds:
            self.airdrop_seconds = remaining
            self.revision += 1

    def _decline_airdrop(self, raw):
        # An offer can expire in the worker before the refusal reaches it.
        with suppress(ValueError, OSError):
            self.players["airdrop"].answer(raw, False)

    def _close_airdrop(self):
        if not self.active("airdrop"):
            self._stop("airdrop")
            return
        # The worker owns both the listener and any transfers being committed.
        # Refuse new requests until the last job has a definitive result.
        self.airdrop_mode = "off"
        self.airdrop_until = self.airdrop_seconds = None
        for key, offer in list(self.offers.items()):
            if offer["protocol"] == "airdrop":
                self.offers.pop(key)
                self._decline_airdrop(offer["_raw"])

    def _wireless(self, state, detail, timeout=0):
        self.awdl = state
        self.awdl_preparing = state in ("starting", "passive", "probing", "waiting", "linked")
        self.awdl_due = self.now() + timeout
        self.status["airdrop"] = detail
        self.revision += 1

    def _link(self, state):
        if state == "ready":
            # The worker only emits a link event on change. Allow its first scan
            # to finish before using the one-shot permission from the switch.
            if self.awdl == "starting" and self.now() < self.awdl_due:
                self._wireless("probing", "正在检测 AWDL 无线接口…", 1.5)
            elif self.awdl in ("passive", "expired", "starting"):
                self._wireless("retry", "等待可用的 AWDL 无线接口")
        elif state == "up" and self.awdl != "linked":
            self._wireless("linked", "AWDL 已连接，正在准备接收")
        elif state == "down" and self.awdl == "linked":
            self.radio = None
            self._wireless("retry", "AWDL 已断开，可重新连接")

    def _wake(self):
        if self.demo or "airdrop" not in self.players or self.awdl not in ("probing", "retry"):
            return
        if self.active() or self.offers or self.wifi["busy"]:
            self._wireless("retry", "有传输或收件请求，暂不切换无线接口")
            return
        from .radio import Radio, ServiceUnavailable
        self.radio = self.radio or Radio(clock=self.now)
        try:
            requested = self.radio.wake()
        except ServiceUnavailable as exc:
            self._wireless("blocked", str(exc))
            return
        except ValueError as exc:
            self._wireless("retry", str(exc))
            return
        self._wireless("waiting", "已请求唤醒，等待 AWDL 连接…" if requested
                       else "无线服务正在运行，等待 AWDL 连接…", 15)

    def _start(self, m, allow_wake=False, *, standby=False):
        if m in self.players:
            return
        self.status[m] = "正在连接…"
        if m == "ear" and not self.demo:
            self.pods["link"] = "starting"
            self.status[m] = "正在检查系统蓝牙…"
        if m == "airdrop" and not self.demo:
            self._wireless("starting" if allow_wake else "passive", "正在启动 AirDrop 引擎…", 10)
        gen = self.generations[m] = token()

        def emit(event):
            self.post(m, gen, event)

        try:
            if self.demo:
                from .demo import Replay
                instance = Replay(m, emit, self.now)
            else:
                instance = self.factory(m, self.folder, emit)
            self.players[m] = instance
            if standby:
                self.pods["link"] = "waiting"
                self.status[m] = "等待 Windows 连接 AirPods"
                instance.start(standby=True)
            else:
                instance.start()
            if m == "airdrop":
                self.airdrop_mode = "always"
        except Exception:
            self._stop(m, "启动失败")
            raise

    def _stop(self, m, detail="未开启"):
        if m == "airdrop":
            self.airdrop_mode = "off"
            self.airdrop_until = self.airdrop_seconds = None
            self.radio = None
            self.awdl = "off"
            self.awdl_preparing = False
            self.awdl_due = 0
        if m == "ear":
            self._stop_media()
        self.generations.pop(m, None)
        player = self.players.pop(m, None)
        self.status[m] = detail
        if player:
            with suppress(Exception):
                player.close()
        for items in (self.targets, self.offers):
            for key in [k for k, row in items.items() if row["protocol"] == m]:
                items.pop(key)
        for job in list(self.jobs.values()):
            if job["protocol"] == m and job["phase"] not in FINAL:
                self._update(job, dict(phase="interrupted", reason="引擎中断，请先核实对方是否收到"))
        if m == "ear":
            self.pods = empty_pods()

    def _stop_media(self):
        if self.media:
            self.media.close()
            self.media = None
        self.media_error = ""

    def _media(self, cmd):
        p = self.pods
        if (self.demo or p["source"] != "aap" or not p["epoch"] or p["epoch"] != cmd["epoch"]
                or p["link"] != "ready" or p.get("ear_detection") is False):
            raise ValueError("仅在真实耳机会话已就绪且入耳检测可用时才能开启")
        self._stop_media()
        if cmd["enabled"] is True:
            from .media import Media
            gen = self.generations["ear"]
            def failed():
                self.post("ear", gen, {"event": "media_error", "epoch": p["epoch"]})
            self.media = Media(p["epoch"], failed)
            self.media.update(p)

    def _cancel_warmup(self):
        if self.wifi_warmup:
            self.wifi_warmup.set()
            self.wifi_warmup = None

    def _wifi(self, cmd):
        action = cmd["action"]
        if action == "warmup":
            if (not self.demo and not self.wifi_session and not self.wifi_warmup
                    and not self.active() and not self.offers and self.awdl == "off"):
                self.wifi_warmup = wifi.warm_cache()
            return
        self._cancel_warmup()
        if action not in ("scan", "status", "connect", "disconnect", "power", "auto", "forget"):
            raise ValueError("不支持的 Wi-Fi 操作")
        if action in ("power", "auto") and type(cmd.get("enabled")) is not bool:
            raise ValueError("请选择开关状态")
        if action not in ("scan", "status") and self.awdl in ("starting", "probing", "waiting"):
            raise ValueError("请等待无线接口就绪")
        busy = self.wifi["busy"]
        if busy and (busy not in ("scan", "status") or action == "status" or busy == action):
            if action in ("scan", "status"):
                return
            raise ValueError("请等待当前 Wi-Fi 操作完成")
        if not self.demo and (self.active() or self.offers):
            raise ValueError("请在投送和来件请求处理完毕后操作 Wi-Fi")
        if not self.wifi_session or busy:
            previous = self.wifi_session
            if previous:
                previous.close()
            gen = self.generations["wifi"] = token()
            self.wifi_session = wifi.Session(self.demo, lambda result: self.post(
                "wifi", gen, dict(event="wifi", result=result)))
            if previous:
                self.wifi_session.take_over(previous)
        self.wifi = dict(self.wifi, busy=action, issue="")
        try:
            value = cmd.get("password", "") if action == "connect" else cmd.get("enabled")
            self.wifi_session.start(action, cmd.get("key"), value)
        except Exception:
            self.wifi = dict(self.wifi, busy="", issue="无法启动 Wi-Fi 操作")

    def _audio(self, cmd):
        if not self.audio_session:
            gen = self.generations["audio"] = token()
            self.audio_session = audio.Session(self.demo, lambda result: self.post(
                "audio", gen, dict(event="audio", result=result)))
        self.audio_session.submit(cmd)

    def close(self):
        self.generations.pop("audio", None)
        if self.audio_session:
            self.audio_session.close()
            self.audio_session = None
        self.audio = audio.empty()
        self._cancel_warmup()
        self.generations.pop("wifi", None)
        if self.wifi_session:
            self.wifi_session.close()
            self.wifi_session = None
        self.wifi = wifi.empty()
        for m in list(self.players):
            self._stop(m)
        for lease in self.leases.values():
            lease.close()
        self.leases.clear()

    def _reset(self, demo):
        if self.active() or self.offers or self.wifi["busy"] not in ("", "status", "scan"):
            raise ValueError("请等当前任务完成或取消后再切换")
        self.close()
        self.files.clear()
        self.jobs.clear()
        self.job_ids.clear()
        self.batch += 1
        self.demo = demo
        if self.history and not demo:
            self.restore_history(self.history)
        if demo:
            from .demo import samples
            self.files = samples()
            for m in MODULES:
                self._start(m)
        self.tell("演示模式 · 不会访问设备或传输文件" if demo else "已退出演示，所有连接已关闭")

    def dispatch(self, cmd):
        self._check_airdrop_time()
        self.revision += 1
        cid = cmd.get("id") or token()
        if cid in self.seen:
            return
        self.seen[cid] = True
        if len(self.seen) > 1024:
            self.seen.popitem(last=False)
        try:
            self._command(cmd)
        except ValueError as exc:
            self.tell(str(exc))
        except OSError:
            self.tell("无法访问文件或设备，请检查路径、占用状态和访问权限")
        except (KeyError, TypeError):
            self.tell("操作对象已失效，请重新选择")

    def _command(self, cmd):
        op = cmd["op"]
        if op == "demo":
            if cmd["enabled"] != self.demo:
                self._reset(cmd["enabled"] is True)
        elif op == "scenario":
            if not self.demo:
                raise ValueError("请先开启演示")
            name = cmd["name"]
            if name not in ("overlap", "unconfirmed", "switch", "readonly", "headphone", "offline"):
                raise ValueError("未知演示场景")
            self._reset(True)
            for instance in self.players.values():
                instance.scenario(name)
            if name == "unconfirmed":
                self.tell("演示 · 选中任意目标发送，模拟最终回执丢失")
        elif op == "audio":
            self._audio(cmd)
        elif op == "sound_settings":
            if not self.demo:
                os.startfile("ms-settings:sound")
        elif op == "wifi":
            self._wifi(cmd)
        elif op == "airdrop":
            self._set_airdrop(cmd["mode"], cmd.get("allow_wake") is True)
        elif op == "toggle":
            m = cmd["module"]
            if m not in MODULES:
                raise ValueError("不支持的模块")
            if m == "airdrop":
                self._set_airdrop("always" if cmd["enabled"] is True else "off",
                                  cmd.get("allow_wake") is True)
            elif cmd["enabled"] is True:
                if m == "ear" and self.pods["link"] == "waiting":
                    self._stop(m)
                self._start(m, allow_wake=cmd.get("allow_wake") is True)
            else:
                if self.active(m):
                    raise ValueError("仍有进行中的传输，请先完成或取消")
                self._stop(m)
        elif op == "wake":
            if self.awdl != "retry":
                raise ValueError("当前无需重新连接无线接口")
            self._wake()
        elif op == "open_folder":
            if self.demo:
                raise ValueError("演示模式没有实际接收文件")
            self.folder.mkdir(parents=True, exist_ok=True)
            os.startfile(self.folder)
        elif op == "stage":
            paths = cmd["paths"]
            if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
                raise ValueError("请选择文件")
            items = {i.path: i for i in self.files}
            for path in paths:
                item = Item.read(path)
                items.setdefault(item.path, item)
            if len(items) > 500:
                raise ValueError("请分批发送，每次最多 500 项")
            if len(items) != len(self.files):
                self.files = list(items.values())
                self.batch += 1
        elif op in ("clear", "remove"):
            self.files = [] if op == "clear" else [i for i in self.files if str(i.path) != cmd["path"]]
            self.batch += 1
        elif op in ("send", "direct_send"):
            self._send(cmd)
        elif op == "answer":
            self._answer(cmd)
        elif op == "cancel":
            j = self.jobs[cmd["job"]]
            if j["phase"] in FINAL or not j["can_cancel"]:
                raise ValueError("任务已结束或正在处理取消")
            self.players[j["protocol"]].cancel(j["_raw"])
            j["can_cancel"] = False
            j["_cancelling"] = True
            self.tell("已请求取消，等待引擎结果")
        elif op == "bluetooth_settings":
            if self.demo or "ear" not in self.players:
                raise ValueError("请在真实模式下开启耳机功能")
            os.startfile("ms-settings:bluetooth")
        elif op == "follow_ear":
            if not self.demo:
                self._start("ear", standby=True)
        elif op == "ear_search":
            if self.pods["link"] == "waiting":
                self._stop("ear")
            self._start("ear")
            self.players["ear"].search()
        elif op in ("attach", "ear_select"):
            device = next((d for d in self.pods["devices"] if d["key"] == cmd["device"]), None)
            if not device:
                raise ValueError("耳机已不在列表中")
            if device.get("kind", "paired") == "paired" and device.get("audio", True):
                if op == "attach":
                    self.players["ear"].attach(cmd["device"])
                else:
                    self.players["ear"].select(cmd["device"])
            elif op == "ear_select" and device.get("kind") == "broadcast":
                self.players["ear"].select(cmd["device"])
            else:
                raise ValueError("请先在 Windows 中配对蓝牙耳机")
        elif op == "media":
            self._media(cmd)
        elif op == "mode":
            p = self.pods
            if (p["source"] != ("demo" if self.demo else "aap") or p["link"] != "ready"
                    or not p["epoch"] or p["epoch"] != cmd["epoch"] or p["pending"]
                    or cmd["mode"] not in MODES or cmd["mode"] not in p["allowed"]):
                raise ValueError("耳机会话已变更或该模式不可用")
            self.players["ear"].set_mode(p["epoch"], cmd["mode"])
            p["pending"] = cmd["mode"]
        else:
            raise ValueError("不支持的操作")

    def _send(self, cmd):
        if self.wifi["busy"] not in ("", "scan", "status"):
            raise ValueError("Wi-Fi 正在切换，请稍后发送")
        direct = cmd["op"] == "direct_send"
        if direct:
            paths = cmd["paths"]
            if not isinstance(paths, list) or not 1 <= len(paths) <= 500:
                raise ValueError("每次请选择 1 至 500 个文件")
            items = [Item.read(path) for path in dict.fromkeys(paths)]
            keys = [cmd["target"]]
        else:
            if not self.files or cmd["batch_rev"] != self.batch:
                raise ValueError("待发批次已变化，请检查文件后重新发送")
            items = list(self.files)
            keys = list(dict.fromkeys(cmd["targets"])) if "targets" in cmd else [cmd["target"]]
        if not keys or any(k not in self.targets for k in keys):
            raise ValueError("目标已离线或发生变化，请重新选择")
        if self.airdrop_mode == "off" and any(self.targets[k]["protocol"] == "airdrop" for k in keys):
            raise ValueError("AirDrop 已关闭")
        if any(j.get("target") in keys and j["phase"] not in FINAL for j in self.jobs.values()):
            raise ValueError("目标设备已有进行中的投送，请等待完成")
        paths = [str(i.path) for i in items]
        summary = items[0].path.name
        if len(items) > 1:
            summary += f" 等 {len(items)} 个文件"
        submitted = 0
        for key in keys:
            target = self.targets[key]
            m, raw = target["protocol"], token()
            lease = ExitStack()
            try:
                if not self.demo:
                    lease = hold(items)
                self.players[m].send(raw, target["_raw"], paths.copy())
            except Exception as exc:
                lease.close()
                reason = str(exc) if isinstance(exc, ValueError) else "无法提交，请核实设备和文件"
                job = self._job(m, raw, target["name"], summary, False)
                job.update(target=key, paths=paths)
                self._update(job, dict(phase="failed", reason=reason))
                continue
            job = self._job(m, raw, target["name"], summary, False)
            job.update(target=key, paths=paths, total=sum(i.size for i in items))
            self.leases[job["key"]] = lease
            submitted += 1
        if submitted and not direct:
            self.files.clear()
            self.batch += 1
        if not submitted:
            self.tell(reason)
        elif submitted != len(keys):
            self.tell("部分任务未能提交，请查看传输记录，避免重复发送")
        else:
            self.tell("已提交发送，等待对方响应")

    def _answer(self, cmd):
        offer = self.offers[cmd["offer"]]
        m, raw = offer["protocol"], offer["_raw"]
        accept = cmd["accept"] is True
        if accept and self.wifi["busy"] not in ("", "scan", "status"):
            raise ValueError("Wi-Fi 正在切换，请稍后接收")
        self.players[m].answer(raw, accept)
        self.offers.pop(offer["key"])
        j = self._job(m, raw, offer["name"], offer["summary"], True)
        if not accept:
            self._update(j, dict(phase="declined"))

    def _job(self, m, raw, name, summary, incoming):
        key = token()
        job = dict(key=key, created=time.time(), paths=[], name=name, protocol=m, summary=summary, incoming=incoming,
                   phase="queued", done=0, total=None, reason="", can_cancel=False, _raw=raw)
        self.jobs[key] = job
        self.job_ids[(m, raw)] = key
        return job

    def _update(self, job, e):
        if job["phase"] in FINAL:
            return
        phase = e["phase"]
        if phase not in FINAL and PROGRESS.get(phase, -1) < PROGRESS[job["phase"]]:
            return
        if (phase in ("sent", "sending", "partial") and job["incoming"]
                or phase in ("stored", "receiving") and not job["incoming"]):
            return
        if e.get("reason") == "unconfirmed":
            phase = "unconfirmed"
        if phase == "stored":
            job["paths"] = list(e.get("paths", []))
        job["phase"] = phase
        job["done"] = max(job["done"], e.get("done") or 0)
        job["total"] = e.get("total") or job["total"]
        job["can_cancel"] = bool(phase not in FINAL and not job.get("_cancelling")
                                 and e.get("can_cancel", job["can_cancel"]))
        job["reason"] = e.get("reason") or ""
        if phase == "unconfirmed":
            job["reason"] = "未收到最终回执，请先向对方核实"
        if phase in FINAL:
            lease = self.leases.pop(job["key"], None)
            if lease:
                lease.close()
            self.job_ids.pop((job["protocol"], job["_raw"]), None)
            finished = [k for k, j in self.jobs.items() if j["phase"] in FINAL]
            for key in finished[:-100]:
                self.jobs.pop(key)
            if self.history and not self.demo:
                try:
                    history.save(self.history, self.jobs, FINAL)
                except (ValueError, OSError):
                    self.tell("无法保存传输记录，请检查用户目录")

    def receive(self, m, generation, e):
        if m == "airdrop":
            self._check_airdrop_time()
        if not generation or self.generations.get(m) != generation:
            return
        self.revision += 1
        kind = e["event"]
        if m == "audio" and kind == "audio":
            self.audio = e["result"]
            if self.audio.get("issue") and not self.notice:
                self.tell(self.audio["issue"])
        elif m == "wifi" and kind == "wifi":
            self.wifi = e["result"]
            if self.wifi.get("issue"):
                self.tell(self.wifi["issue"])
        elif m == "airdrop" and kind == "offer" and self.airdrop_mode == "off":
            self._decline_airdrop(e["key"])
        elif kind == "awdl" and m == "airdrop" and not self.demo:
            self._link(e.get("state"))
        elif kind == "status":
            self.status[m] = e["detail"]
            if m == "airdrop":
                self.awdl_preparing = e.get("preparing", False)
        elif kind == "stopped":
            self._stop(m, e["detail"])
            self.tell(e["detail"])
        elif m == "ear":
            if kind == "pods":
                self.pods = empty_pods() | copy.deepcopy(e["pods"])
                if self.media:
                    if (self.pods["epoch"] != self.media.epoch or self.pods["link"] != "ready"
                            or self.pods.get("ear_detection") is False):
                        self._stop_media()
                    else:
                        self.media.update(self.pods)
            elif kind == "media_error" and self.media and self.media.epoch == e["epoch"]:
                self._stop_media()
                self.media_error = "无法控制当前播放器，已停用联动"
        elif kind in ("peer", "gone", "offer", "expired"):
            rows = self.targets if kind in ("peer", "gone") else self.offers
            raw = e["key"]
            key = next((k for k, r in rows.items() if r["_raw"] == raw and r["protocol"] == m), None)
            if kind in ("gone", "expired"):
                rows.pop(key, None)
            elif (m, raw) not in self.job_ids:
                key = key or token()
                rows[key] = dict(key=key, _raw=raw, name=e["name"], protocol=m)
                if kind == "peer":
                    rows[key]["kind"] = e.get("kind", "unknown")
                if kind == "offer":
                    rows[key]["summary"] = e["summary"]
        elif kind == "job":
            key = self.job_ids.get((m, e["key"]))
            if key:
                self._update(self.jobs[key], e)
                if m == "airdrop" and self.airdrop_mode == "off" and not self.active(m):
                    self._stop(m)
