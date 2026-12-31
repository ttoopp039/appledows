"""Opt-in routing adapter. The ear thread is the only AAP writer."""
import asyncio
from collections import deque
import queue
import threading
import time

from . import windows
from ..media import RoutePause
from .._backend import WakeIntent

DEFAULTS = dict(smart_switch_enabled=False, pause_other=False, auto_claim=True, auto_release=True, auto_reconnect=False,
                ignore_notifications=True, release_when_idle=True, idle_release_timeout=90)


def empty_route():
    return dict(enabled=False, supported=False, state="disabled", current_audio_source="unknown",
                ownership="unknown", local_playing=False, remote_playing=None, call_active=None,
                connected_devices=[], cooldown_remaining=0, last_error="", service_capabilities=[],
                service_version=None, settings=DEFAULTS.copy(), endpoint_verified=False,
                did_applied=False, playback_verified=False, peer_streaming=None, pause_status="", return_status="",
                preparing_dual=False, last_link_did=None, lease_ready=False, route_history=[])


def _active_media(manager):
    current = manager.get_current_session()
    try:
        sessions = list(manager.get_sessions())
    except Exception:
        sessions = [current] if current is not None else []
    def playing(session):
        return session is not None and int(session.get_playback_info().playback_status) == 4
    if playing(current):
        return current, True
    for session in sessions:
        if playing(session):
            return session, True
    return current, False


def _pause_target(manager, expected):
    active, playing = _active_media(manager)
    if playing:
        return active
    try:
        sessions = list(manager.get_sessions())
    except Exception:
        sessions = []
    if expected in sessions or manager.get_current_session() == expected:
        return expected
    return active


class Monitor:
    """Single COM apartment per enabled ear session. No COM objects leave this thread."""
    def __init__(self, address):
        self.address = address
        self.stopped = threading.Event()
        self._reset_lock = threading.Lock()
        self._reset_mode = None
        self.actions = queue.SimpleQueue()
        self.sample = self.result = None
        self.pause_on_exit = False
        self.failure = False
        threading.Thread(target=self.run, name="appledows-route", daemon=True).start()

    def request_a2dp_reset(self, mode="wake"):
        with self._reset_lock:
            self._reset_mode = mode

    def close(self):
        self.stopped.set()
        self.actions.put(None)

    def run(self):
        try:
            import winrt.runtime as runtime
            runtime.init_apartment(runtime.MTA)
            try:
                asyncio.run(self.listen())
            finally:
                runtime.uninit_apartment()
        except Exception:
            self.failure = True

    async def listen(self):
        from ..audio import reset_a2dp_stream, route_audio
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
        manager = await asyncio.wait_for(Manager.request_async(), 4)
        container = windows._paired_container(self.address)
        pause = RoutePause()
        request = None
        player = None
        changed_at = 0
        wake_tokens = []
        def _on_media_change(*_):
            self.actions.put(("wake",))
        try:
            wake_tokens.append((manager.remove_current_session_changed,
                                manager.add_current_session_changed(_on_media_change)))
        except Exception:
            pass
        try:
            wake_tokens.append((manager.remove_sessions_changed,
                                manager.add_sessions_changed(_on_media_change)))
        except Exception:
            pass
        try:
            while not self.stopped.is_set():
                active, busy, capture, target, defaults, muted = route_audio(container)
                previous = player
                player, media = _active_media(manager)
                if previous != player:
                    changed_at = time.monotonic()
                now = time.monotonic()
                pause.observe(player, now)
                self.sample = (now, (active, media, busy, capture, target), defaults, muted)
                with self._reset_lock:
                    reset_mode, self._reset_mode = self._reset_mode, None
                if reset_mode and not capture and target and not self.stopped.is_set():
                    if reset_mode == "release" and not active and not media and busy:
                        reset_a2dp_stream(container)
                    elif reset_mode == "wake" and active:
                        reset_a2dp_stream(container)
                if request == ("wake",):
                    request = None
                    continue
                if request:
                    action, base, deadline, valid = request
                    ok = False
                    try:
                        if not capture and not self.stopped.is_set() and now < deadline and valid():
                            if action == "pause":
                                # The queued action belongs to the sampled player. A new
                                # foreground session must not inherit the old pause.
                                ok = target and changed_at <= base and await asyncio.wait_for(
                                    pause.pause_confirmed(player, now, lambda: _pause_target(manager, player), valid), 1.5)
                            elif action == "output":
                                ok = route_audio(container, base)[3]
                                if ok and not self.stopped.is_set() and valid():
                                    await asyncio.wait_for(pause.resume(manager.get_current_session(),
                                                                       time.monotonic()), 1)
                            elif action == "reconnect" and defaults == base and active and media:
                                if await asyncio.wait_for(pause.pause(player, now), 1) and valid():
                                    if (not self.stopped.is_set() and not route_audio(container)[2]
                                            and time.monotonic() < deadline and valid()):
                                        windows.reconnect(self.address)
                                        ok = True
                            elif action == "disconnect" and not busy and not media:
                                windows.release_audio(self.address)
                                ok = True
                    except (OSError, RuntimeError, ValueError, asyncio.TimeoutError):
                        pass
                    self.result = (action, ok)
                    request = None
                    continue
                try:
                    request = self.actions.get(timeout=0.10 if busy or media else 0.20)
                except queue.Empty:
                    pass
        finally:
            for remove, token in wake_tokens:
                try:
                    remove(token)
                except Exception:
                    pass
        # Abrupt physical loss can race a phone joining in the same AAP drain.
        # Only pause the sampled player, never a new foreground session.
        if (self.pause_on_exit and player is not None and self.sample
                and time.monotonic() - self.sample[0] < 1.5
                and player == manager.get_current_session()):
            await asyncio.wait_for(pause.pause(player, time.monotonic()), 1)


class Routing:
    """Lease survives an ACL release, but never a selection change or service restart."""
    def __init__(self):
        self.settings = DEFAULTS.copy()
        self.address = self.endpoint = self.lease = None
        self.leased = False
        self.last_link_did = None
        self.error = ""
        self.reset()

    def reset(self):
        if getattr(self, "monitor", None):
            self.monitor.close()
        self.monitor = self.epoch = self.output_base = None
        self.command = self.waiting = ""
        self.preparing = False
        self.reconnect_at = 0
        self.send_after_pause = False
        self.query_at = self.greet_at = self.last_sample = self.verify_at = 0
        self.wake = self.fallback = None
        self.rejoining = self.allow_wake = False
        self.greeted = False
        self.queries = 0
        self.pause_status = ""
        self.peer_until = self.pause_until = self.return_until = 0
        self.return_confirmed = False
        self.wake_a2dp_at = self.wake_a2dp_until = self.last_a2dp_reset = 0
        self.wake_a2dp_done = False
        self.saw_idle_bus = True
        self.last_ownership = None
        self.history = deque(maxlen=24)
        self.history_state = None

    def _reset_a2dp(self, now, mode="wake"):
        if self.monitor and now - self.last_a2dp_reset >= 1.5:
            self.last_a2dp_reset = now
            fn = getattr(self.monitor, "request_a2dp_reset", None)
            if fn:
                try:
                    fn(mode)
                except TypeError:
                    fn()

    def close(self, error=""):
        self.reset()
        if self.lease:
            try:
                self.lease.close()
            except OSError:
                pass
        self.lease = self.address = self.endpoint = None
        self.leased = False
        self.last_link_did = None
        self.settings = DEFAULTS.copy()
        self.error = error

    def link_lost(self, channel, now):
        if (not self.monitor or self.epoch != channel.session.epoch or self.verify_at
                or self.waiting == "disconnect" or self.wake):
            return
        route = channel.session.route_view(now)
        self.last_link_did = route["did_applied"]
        sample = self.monitor.sample
        if "remote" in route["connected_devices"]:
            self.error = "peer_link_lost"
        # The peer start and loss can arrive in one drain before the next policy step.
        peer_playing = (self.settings["pause_other"] and route["supported"]
                        and sorted(route["connected_devices"]) == ["local", "remote"]
                        and route["remote_playing"] and route["call_active"] is False
                        and route["new_peer_media"])
        if sample and now - sample[0] < 1.5 and (self.settings["auto_release"] or peer_playing):
            active, media, _, capture, target = sample[1]
            self.monitor.pause_on_exit = (target and active and media and not capture
                                          and route["call_active"] is not True)
        self.reset()

    def configure(self, address, channel, epoch, action, settings, now):
        if settings.get("smart_switch_enabled") is False:
            self.close()
            if channel:
                channel.session.route_reset()
            return
        if not channel or channel.session.epoch != epoch or channel.phase != "active":
            raise ValueError("流转会话已失效")
        session = channel.session
        caps = session.route_view(now)["service_capabilities"]
        if "smart_routing_v1" not in caps or channel.pipe.endpoint[1] != "PodDeskBluetooth.Aap":
            raise ValueError("当前服务不支持智能流转，请检查蓝牙服务版本和耳机型号")
        if self.address is None:
            if settings.get("smart_switch_enabled") is not True:
                raise ValueError("请先启用智能流转")
            self.endpoint = channel.pipe.endpoint
            self.lease = windows.Pipe(address, lease_pid=self.endpoint[0])
            self.address = address
            self.lease_deadline = now + 3
        if address != self.address or self.endpoint != channel.pipe.endpoint:
            raise ValueError("流转设备已变更")
        if action == "configure":
            if settings.get("pause_other") is False:
                self.pause_status = ""
                self.peer_until = 0
            self.settings.update(settings)
        elif self.waiting or self.command or self.verify_at or self.reconnect_at:
            raise ValueError("正在处理上次流转操作")
        else:
            self.command = action
            self.command_until = now + 3
        self.error = ""

    def view(self, channel, now):
        view = empty_route()
        if channel:
            view.update(channel.session.route_view(now))
        view.pop("new_peer_media", None)  # internal signal for link_lost only
        view["settings"] = self.settings.copy()
        view["route_history"] = list(self.history)
        view["preparing_dual"] = self.preparing or bool(self.reconnect_at)
        view["lease_ready"] = self.leased
        view["last_link_did"] = self.last_link_did
        view["pause_status"] = self.pause_status if now < self.pause_until else ""
        if now < self.return_until and view["supported"] and view["call_active"] is False:
            if self.return_confirmed and view["ownership"] == "other":
                view["return_status"] = "released"
            elif view["state"] == "releasing":
                view["return_status"] = "requested"
        view["enabled"] = self.address is not None
        if not view["enabled"]:
            view["state"] = "disabled"
            view.update(local_playing=False, cooldown_remaining=0, endpoint_verified=False,
                        playback_verified=False, last_error="")
        elif not channel:
            view["state"] = "connecting" if self.rejoining or self.reconnect_at else "disconnected"
        elif not self.monitor or not self.leased:
            view["state"] = "connecting"
        elif self.waiting == "disconnect" or self.verify_at:
            view["state"] = "releasing"
        if self.error:
            view["last_error"] = self.error
            if view["enabled"]:
                view["state"] = "error"
        return view

    def _record(self, now, view, action, audio, muted):
        # Only fixed policy labels and flags. Never include the sample's endpoint IDs.
        active, media, busy, capture, target = audio
        state = (active, media, busy, muted, target, capture, view["call_active"],
                 len(view["connected_devices"]), view["current_audio_source"], view["ownership"],
                 view["peer_streaming"], view["state"], view["last_error"], self.pause_status)
        if not action and state == self.history_state:
            return
        self.history_state = state
        self.history.append(
            f"+{now - self.started:.1f}s {action or '-'} {view['state']} "
            f"pc={int(active)} media={int(media)} busy={int(busy)} mute={int(muted)} "
            f"target={int(target)} call={view['call_active']} n={len(view['connected_devices'])} "
            f"source={view['current_audio_source']} owner={view['ownership']} peer={view['peer_streaming']} "
            f"{self.pause_status} {view['last_error']}".rstrip())

    def _submit(self, action, now, sampled_at=None):
        self.waiting = action
        self.deadline = now + (8 if action in ("disconnect", "reconnect") else 2)
        monitor = self.monitor
        def valid():
            return self.monitor is monitor and self.waiting == action and not self.blocked
        base = sampled_at if action == "pause" else self.output_base
        monitor.actions.put((action, base, self.deadline, valid))

    def _offline(self, channel, connected, now):
        if self.monitor.failure:
            self.close("audio_unavailable")
            return
        if self.rejoining:
            if now > self.join_until:
                self.close("reconnect_timeout")
                return
            if self.waiting:
                if not self.monitor.result:
                    return
                _, ok = self.monitor.result
                self.monitor.result = None
                self.waiting = ""
                if not ok:
                    self.close("reconnect_failed")
            return
        if connected or channel:
            self.reset()
            return
        sample = self.monitor.sample
        if not sample or now - sample[0] > 1.5:
            return
        when, (active, media, _, call, target), defaults = sample[:3]
        if target:
            return
        if self.fallback is None:
            self.fallback = defaults
        if defaults != self.fallback:
            self.reset()
            return
        if self.wake.sample(when, active, media, call):
            self.rejoining = True
            self.join_until = now + 16
            self.output_base = defaults
            self._submit("reconnect", now)

    def tick(self, channel, connected, now):
        if self.address is None:
            return
        msg = self.lease.read()
        if not self.leased:
            if msg is None and now < self.lease_deadline:
                return
            if msg != b"\xf5\x01\x01":
                self.close("lease_failed")
                return
            self.leased = True
        if self.reconnect_at:
            if connected or channel:
                self.reconnect_at = 0
            elif now >= self.reconnect_at:
                # Consumed once by Ear after a fresh service and selection check.
                due, self.reconnect_at = self.reconnect_at, 0
                if now - due < 2:
                    return True
                self.error = "reconnect_timeout"
                return
            else:
                return
        if self.wake:
            self._offline(channel, connected, now)
            if not self.rejoining or self.waiting or not channel or not connected:
                return
        if self.verify_at or (self.waiting == "disconnect" and not connected):
            if not connected:
                verified = self.verify_at or (self.monitor and self.monitor.result == ("disconnect", True))
                if not verified and now < self.deadline:
                    return
                if verified and self.preparing:
                    self.reset()
                    self.reconnect_at = now + 1
                elif verified and self.allow_wake and self.monitor and self.settings["auto_reconnect"]:
                    self.wake = WakeIntent(now)
                    self.verify_at = 0
                    self.waiting = ""
                    self.epoch = None
                    self.monitor.result = None
                else:
                    self.reset()
            elif now >= self.verify_at:
                self.close("disconnect_timeout")
            return
        if self.waiting == "disconnect" and not channel:
            if now >= self.deadline:
                self.close("disconnect_timeout")
            return
        if not connected or not channel:
            if self.monitor:
                self.reset()
            return
        session = channel.session
        if channel.phase != "active" or session.first_report is None or now - session.first_report < 1:
            return
        view = session.route_view(now)
        if self.endpoint != channel.pipe.endpoint or not view["service_capabilities"]:
            self.close("service_changed")
            return
        if self.epoch != session.epoch:
            if self.epoch:
                self.reset()
            self.epoch = session.epoch
            self.last_link_did = None
            session.route_reset()
            if not self.rejoining:
                self.monitor = Monitor(self.address)
            else:
                self.greeted = False
                self.queries = 0
                self.query_at = 0
            self.started = now
            self.error = ""
        if self.monitor.failure:
            self.close("audio_unavailable")
            return
        sample = self.monitor.sample
        if sample is None or now - sample[0] > 1.5:
            if now - (sample[0] if sample else self.started) > 5:
                self.close("audio_unavailable")
            return
        when, audio, defaults = sample[:3]
        muted = len(sample) > 3 and sample[3]
        self.blocked = audio[3] or (view["call_active"] is True and view["current_audio_source"] != "remote")
        if self.peer_until:
            if sorted(view["connected_devices"]) != ["local", "remote"] or view["call_active"] is not False:
                self.peer_until = 0
                self.pause_status = ""
            elif now >= self.peer_until:
                self.peer_until = 0
                self.pause_status = "peer_unconfirmed"
            elif view["peer_streaming"] is False and self.peer_was_streaming is not False:
                self.peer_until = 0
                self.pause_status = "peer_stream_stopped"
        if self.waiting:
            if self.waiting == "output" and (
                (view["ownership"] != "local"
                 and not (view["ownership"] == "unknown" and view["current_audio_source"] == "local"))
                or view["call_active"] is not False
            ):
                self.blocked = True
            result = self.monitor.result
            if not result and now < self.deadline:
                return
            if not result:
                self.close(self.waiting + "_timeout")
                return
            self.monitor.result = None
            action, ok = result
            self.waiting = ""
            if action == "disconnect":
                if ok:
                    self.verify_at = now + 10
                else:
                    self.close("disconnect_failed")
                return
            if action == "pause" and self.pause_status == "local_requested":
                self.pause_status = "local_paused" if ok else "local_unconfirmed"
            if not ok:
                self.error = action + "_failed"
            if self.send_after_pause:
                self.send_after_pause = False
                if not self.blocked and view["ownership"] != "other":
                    channel.pipe.write(b"\xf4\x01\x03")
                return
            if action == "output" and not ok and view["ownership"] == "local" and not self.blocked:
                self.command, self.command_until = "release", now + 2
        if self.rejoining and view["supported"]:
            self.rejoining = False
            self.wake = None
            if (self.settings["auto_reconnect"] and self.settings["auto_claim"]
                    and view["call_active"] is False and not audio[3] and (audio[4] or defaults == self.fallback)):
                self.command, self.command_until = "claim", now + 2
            else:
                self.error = "reconnect_blocked"
        if self.command and now > self.command_until:
            self.command = ""
            self.error = "command_timeout"
        if self.command == "claim":
            self.output_base = defaults
        opts = self.settings
        options = (opts["auto_claim"], opts["auto_release"], opts["ignore_notifications"],
                   opts["release_when_idle"], opts["idle_release_timeout"])
        self.last_ownership = view["ownership"]
        if not audio[2]:
            self.saw_idle_bus = True
        elif not audio[0] and (view["current_audio_source"] == "remote" or view["ownership"] == "other"):
            self.saw_idle_bus = False
        # Step on new audio, AAP changes or commands. Do not debounce one repeated sample.
        marker = (when, channel.sequence, opts["pause_other"])
        if sorted(view["connected_devices"]) != ["local", "remote"]:
            self.greeted = False
        if not self.command and marker == self.last_sample:
            return
        self.last_sample = marker
        manual = bool(self.command)
        preparing = self.command == "prepare_dual"
        action = session.route_step(now, self.epoch, self.command, audio, options, opts["pause_other"], muted)
        self.command = ""
        if action in ("claim", "return_audio", "release", "pause"):
            self.peer_until = self.pause_until = 0
            if action != "pause":
                self.return_until = 0
        if action == "confirmed" and now < self.return_until:
            self.return_confirmed = True
        if action == "confirmed" and not self.wake_a2dp_done and now < self.wake_a2dp_until:
            self.wake_a2dp_at = min(self.wake_a2dp_at, now + 0.25)
        if action == "return_audio":
            self.return_confirmed = False
            self.error = ""
            self.wake_a2dp_at = self.wake_a2dp_until = 0
            self.return_until = now + 12
            channel.pipe.write(b"\xf4\x01\x03")
            if (not audio[0] and not audio[1] and audio[2] and audio[4] and not audio[3]
                    and view["ownership"] != "other" and view["current_audio_source"] != "remote"):
                self._reset_a2dp(now, "release")
        elif action == "claim":
            self.error = ""
            if not self.saw_idle_bus:
                self.wake_a2dp_at = now + 0.8
                self.wake_a2dp_until = now + 3.5
                self.wake_a2dp_done = False
            else:
                self.wake_a2dp_at = self.wake_a2dp_until = 0
                self.wake_a2dp_done = True
            self.saw_idle_bus = False
            channel.pipe.write(b"\xf4\x01\x02")
            if (not manual and opts["pause_other"] and audio[1] and view["remote_playing"]
                    and sorted(view["connected_devices"]) == ["local", "remote"]):
                self.pause_status = "peer_requested"
                self.pause_until = now + 12
                self.peer_until = now + 4
                self.peer_was_streaming = view["peer_streaming"]
        elif action in ("release", "pause"):
            self.wake_a2dp_at = self.wake_a2dp_until = 0
            if audio[4] and audio[1]:
                self.send_after_pause = action == "release"
                self.peer_until = 0
                self.pause_until = now + 12
                self.pause_status = "local_requested" if opts["pause_other"] else ""
                self._submit("pause", now, when)
            elif action == "release":
                channel.pipe.write(b"\xf4\x01\x03")
                if (not audio[0] and not audio[1] and audio[2] and audio[4] and not audio[3]
                        and view["ownership"] != "other" and view["current_audio_source"] != "remote"):
                    self._reset_a2dp(now, "release")
        elif action in ("output", "disconnect"):
            if action == "disconnect":
                self.preparing = preparing
                self.allow_wake = not manual and audio[4] and opts["auto_claim"]
            self._submit(action, now)
        elif not action and not self.blocked and now >= self.greet_at:
            if self.queries < 2 and now >= self.query_at and not view["connected_devices"]:
                channel.pipe.write(b"\xf4\x01\x00")
                self.queries += 1
                self.query_at = now + 3
                self.greet_at = now + .3
            elif not self.greeted and sorted(view["connected_devices"]) == ["local", "remote"]:
                channel.pipe.write(b"\xf4\x01\x01")
                self.greeted = True
        post = session.route_view(now)
        if self.wake_a2dp_at and not self.wake_a2dp_done and not self.waiting and not self.blocked:
            sep_free = (
                post["ownership"] == "local"
                or (post["ownership"] == "unknown"
                    and post["peer_streaming"] is False
                    and post["current_audio_source"] != "remote")
            )
            if (now >= self.wake_a2dp_until or post["current_audio_source"] == "local"
                    or post["state"] == "error" or post["call_active"] is True
                    or not audio[4]):
                self.wake_a2dp_at = self.wake_a2dp_until = 0
            elif now >= self.wake_a2dp_at and sep_free and audio[0] and audio[4] and not audio[3]:
                self.wake_a2dp_done = True
                self.wake_a2dp_at = self.wake_a2dp_until = 0
                self._reset_a2dp(now, "wake")
        self._record(now, post, action, audio, muted)
