"""Offline public controller, AAP, media and worker integration."""
import asyncio
from types import SimpleNamespace
import pytest
from poddesk.ear.protocol import Session, HEADER
from poddesk.media import RoutePause


def test_only_our_pause_on_the_same_player_can_resume():
    class Player:
        status = 4
        def get_playback_info(self):
            return SimpleNamespace(playback_status=self.status,
                                   controls=SimpleNamespace(is_play_enabled=True, is_pause_enabled=True))
        async def try_pause_async(self):
            self.status = 5
            return True
        async def try_play_async(self):
            self.status = 4
            return True
    async def exercise():
        owner = RoutePause()
        a, b = Player(), Player()
        await owner.pause(a, 0)
        assert a.status == 5
        b.status = 5
        await owner.resume(b, 1)
        await owner.resume(a, 2)
        assert a.status == b.status == 5
        a.status = 4
        await owner.pause(a, 3)
        await owner.resume(a, 4)
        assert a.status == 4
    asyncio.run(exercise())


PC = bytes(range(1, 7))
PHONE = bytes(range(7, 13))
CAP = bytes([244, 1, 0, 7, 0, 3]) + PC


def linked():
    s = Session(0x2024, "test", 0)
    s.service_event(CAP)
    s.receive(HEADER + bytes([6, 0, 0, 0]), 0)
    s.receive(HEADER + bytes([9, 0, 6, 0, 0, 0, 0]), 0)
    s.receive(HEADER + bytes([46, 0, 1, 0, 2]) + PC + bytes([2, 6]) + PHONE + bytes([1, 0]), 0)
    s.receive(HEADER + bytes([14, 0]) + PHONE[::-1] + bytes([2]), 0)
    return s


def test_capabilities_and_multi_device_snapshot_are_anonymous():
    s = linked()
    v = s.route_view(2)
    assert v['supported'] and v['connected_devices'] == ['local', 'remote']
    assert v['remote_playing'] and v['current_audio_source'] == 'remote'
    assert PC.hex() not in str(v) and PHONE.hex() not in str(v)
    with pytest.raises(ValueError):
        s.route_step(2, linked().epoch, "claim", (True,) * 5, (True,) * 4 + (90,))
    s.receive(HEADER + bytes([46, 0, 1, 0, 3]) + PC + bytes([2, 6]) + PHONE + bytes([1, 0])
              + bytes([9]*6 + [0, 1]), 3)
    assert len(s.route_view(3)['connected_devices']) == 2


def test_legacy_service_no_operations_even_if_reports_exist():
    s = Session(0x2024, "test", 0)
    s.receive(HEADER + bytes([9, 0, 6, 0, 0, 0, 0]), 0)
    assert not s.route_view(1)['service_capabilities']
    assert not s.route_step(2, s.epoch, "claim", (True,) * 5, (True,) * 4 + (90,))


def test_public_dispatch_checks_epoch_selection_and_settings(tmp_path):
    from poddesk.core import Desk
    calls = []
    adapter = SimpleNamespace(start=lambda: None, close=lambda: None, smart=lambda *args: calls.append(args))
    desk = Desk(tmp_path, lambda *args: None, factory=lambda *args: adapter)
    desk.dispatch(dict(op="toggle", module="ear", enabled=True))
    desk.receive("ear", desk.generations["ear"], dict(event="pods", pods=dict(
        epoch="current", source="aap", link="ready", devices=[
            dict(kind="paired", active=True, selected=True, key="pair", model="AirPods")])))
    cmd = dict(op="smart_switch", action="configure", epoch="current", device="pair",
               settings={"smart_switch_enabled": True})
    for bad in ({"epoch": "old"}, {"device": "other"}, {"settings": {"auto_claim": 1}},
                {"settings": {"idle_release_timeout": 3}}, {"settings": {"raw": "aa"}}):
        desk.dispatch(cmd | bad)
    assert not calls
    desk.dispatch(cmd)
    assert calls == [("pair", "current", "configure", {"smart_switch_enabled": True})]
    desk.close()


@pytest.fixture
def route_pair(monkeypatch):
    from collections import deque
    import queue
    from poddesk.ear import Channel, routing
    class Pipe:
        endpoint = (100, "PodDeskBluetooth.Aap")
        def __init__(self, addr=0, lease_pid=None):
            self.messages = deque([bytes([245, 1, 1])] if lease_pid else [])
            self.writes = []
            self.closed = False
        def read(self):
            if self.closed:
                raise OSError
            return self.messages.popleft() if self.messages else None
        def write(self, data):
            self.writes.append(data)
        def close(self):
            self.closed = True
    class Monitor:
        def __init__(self, addr):
            self.actions = queue.SimpleQueue()
            self.failure = self.closed = False
            self.result = None
            self.sample = None
        def close(self):
            self.closed = True
    monkeypatch.setattr(routing.windows, "Pipe", Pipe)
    monkeypatch.setattr(routing, "Monitor", Monitor)
    ch = Channel(Pipe(), 0x2024, "test", 0)
    ch.session = linked()
    ch.phase = "active"
    route = routing.Routing()
    route.configure(17, ch, ch.session.epoch, "configure", {"smart_switch_enabled": True}, 2)
    route.tick(ch, True, 2)
    yield route, ch
    route.close()


def test_manual_claim_verifies_ownership_before_output_and_pauses_before_yield(route_pair):
    r, ch = route_pair
    r.monitor.sample = (3, (False, False, False, False, True), ("pods", "pods"))
    r.configure(17, ch, ch.session.epoch, "claim", {}, 3)
    r.tick(ch, True, 3)
    assert ch.pipe.writes[-1] == bytes([244, 1, 2])
    assert r.monitor.actions.empty()
    ch.pipe.messages.extend([b"\0" + HEADER + bytes([9, 0, 6, 1, 0, 0, 0]),
                             b"\0" + HEADER + bytes([14, 0]) + PC[::-1] + bytes([2])])
    ch.pump(3.2)
    r.tick(ch, True, 3.2)
    assert r.monitor.actions.get_nowait()[0] == "output"
    r.monitor.result = ("output", True)
    r.monitor.sample = (4, (True, True, True, False, True), ("pods", "pods"))
    r.tick(ch, True, 4)
    ch.pipe.messages.append(b"\0" + HEADER + bytes([14, 0]) + PHONE[::-1] + bytes([1]))
    ch.pump(4.2)
    r.tick(ch, True, 4.2)
    assert r.monitor.actions.get_nowait()[0] == "pause"
    assert bytes([244, 1, 3]) not in ch.pipe.writes
    r.monitor.result = ("pause", True)
    r.tick(ch, True, 4.3)
    assert ch.pipe.writes[-1] == bytes([244, 1, 3])
    assert r.view(ch, 4.3)["call_active"]


def test_disabling_cancels_worker_and_rejects_old_epoch(route_pair):
    r, ch = route_pair
    monitor, lease = r.monitor, r.lease
    r.configure(17, ch, ch.session.epoch, "configure", {"smart_switch_enabled": False}, 3)
    assert monitor.closed and lease.closed and not ch.pipe.closed
    assert r.view(ch, 3)["state"] == "disabled"
    with pytest.raises(ValueError):
        r.configure(17, ch, "stale", "claim", {}, 3)
    with pytest.raises(ValueError):
        r.configure(17, ch, ch.session.epoch, "claim", {}, 3)


def _solo(ch):
    ch.session.receive(HEADER + bytes([46, 0, 1, 0, 1]) + PC + bytes([2, 6]), 2)
    ch.session.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([0]), 2)


@pytest.mark.parametrize("cancel", [False, True])
def test_prepare_dual_one_reconnect_only_after_confirmed_release(route_pair, cancel):
    r, ch = route_pair
    _solo(ch)
    r.configure(17, ch, ch.session.epoch, "prepare_dual", {}, 2.1)
    _sample(r, ch, 2.2, False)
    monitor, lease = r.monitor, r.lease
    assert monitor.actions.get_nowait()[0] == "disconnect"
    assert r.view(ch, 2.3)["preparing_dual"]
    monitor.result = ("disconnect", True)
    assert not r.tick(ch, True, 2.4)
    assert not r.tick(None, False, 3.)
    assert r.view(None, 3.)["preparing_dual"] and monitor.closed and not lease.closed
    if cancel:
        r.configure(17, None, "", "configure", {"smart_switch_enabled": False}, 3.1)
    assert not r.tick(None, False, 3.5)
    assert bool(r.tick(None, False, 4.1)) == (not cancel)
    assert not r.tick(None, False, 4.2)
    assert not ch.pipe.writes and not r.wake


@pytest.mark.parametrize("reason", ["already_dual", "activity", "call", "unworn", "missing_source"])
def test_prepare_dual_will_not_cycle_unsafe_session(route_pair, reason):
    r, ch = route_pair
    if reason != "already_dual":
        _solo(ch)
    if reason == "call":
        ch.session.service_event(bytes([3, 1]))
    if reason == "unworn":
        ch.session.receive(HEADER + bytes([6, 0, 2, 2]), 2)
    if reason == "missing_source":
        ch.session.receive(HEADER + bytes([14, 0, 0]), 2)
    r.configure(17, ch, ch.session.epoch, "prepare_dual", {}, 2.1)
    _sample(r, ch, 2.2, reason == "activity")
    assert r.monitor.actions.empty()
    assert not r.view(ch, 2.2)["preparing_dual"]
    assert r.view(ch, 2.2)["last_error"] in ("local_call", "audio_busy", "not_ready")


@pytest.mark.parametrize("change", ["same", "service", "selection"])
def test_prepared_attach_revalidates_authorized_pair_and_service(route_pair, monkeypatch, change):
    from poddesk.ear import Ear, windows
    r, ch = route_pair
    ear = Ear(lambda _: None)
    ear._routing = r
    pair = windows.Device("AirPods", False, True, 0x2024)
    ear._pairs = {17: ("pair", pair), 19: ("other", pair)}
    ear._selected = 19 if change == "selection" else 17
    monkeypatch.setattr(windows, "devices", lambda: {17: pair, 19: pair})
    monkeypatch.setattr(windows, "external_state", lambda: None)
    monkeypatch.setattr(windows, "service_pid", lambda: (101, ch.pipe.endpoint[1])
                        if change == "service" else ch.pipe.endpoint)
    called = []
    monkeypatch.setattr("poddesk.ear._background", lambda fn, a: called.append(a))
    if change == "same":
        ear._select("pair", True, required_lease=r.lease)
        assert called == [17]
    else:
        with pytest.raises(ValueError):
            ear._select("pair", True, required_lease=r.lease)
        assert not called


def test_reconnect_after_idle_needs_fresh_media_and_stable_fallback(route_pair):
    r, ch = route_pair
    r.configure(17, ch, ch.session.epoch, "configure", {"auto_reconnect": True}, 3)
    r.monitor.sample = (2, (False, False, False, False, True), ("pods", "pods"))
    r.tick(ch, True, 2)
    r.monitor.sample = (94, (False, False, False, False, True), ("pods", "pods"))
    r.tick(ch, True, 94)
    assert r.monitor.actions.get_nowait()[0] == "disconnect"
    r.monitor.result = ("disconnect", True)
    r.tick(ch, True, 94.1)
    r.tick(None, False, 95)
    assert r.view(None, 95)["state"] == "disconnected"
    for when, on in [(96, True), (101, True), (103, False), (106, True), (107, True)]:
        r.monitor.sample = (when, (on, on, on, False, False), ("speaker", "speaker"))
        r.tick(None, False, when)
        assert r.monitor.actions.empty() == (when < 107)
    assert r.monitor.actions.get_nowait()[0] == "reconnect"


def test_streaming_relay_from_live_peer_only_and_no_repeated_yield():
    s = linked()
    s.receive(HEADER + bytes([9, 0, 6, 1, 0, 0, 0]), 1)
    s.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([2]), 1)
    audio, options = (True, True, True, False, True), (True, True, True, True, 90)
    def step(t):
        return s.route_step(t, s.epoch, "", audio, options)
    def relay(peer):
        data = b"\x01\xe2\x52hostStreamingState\x43YES\x58otherDeviceAudioCategory\x31\x2d\x01"
        s.receive(HEADER + bytes([17, 0]) + peer[::-1] + len(data).to_bytes(2, "little") + data, 2)
    assert not step(1)
    relay(bytes([9] * 6))
    assert not step(2)
    relay(PHONE)
    assert step(3) == "release"
    relay(PHONE)
    assert not step(4)


def test_unknown_source_and_case_never_authorize_reclaim():
    s = linked()
    def step(t, cmd="claim"):
        return s.route_step(t, s.epoch, cmd, (True, True, True, False, True), (True, True, True, True, 90))
    s.receive(HEADER + bytes([6, 0, 2, 2]), 1)
    assert not step(2)
    s.receive(HEADER + bytes([6, 0, 0, 0]), 3)
    assert not step(4, "")
    s.receive(HEADER + bytes([14, 0]) + PHONE[::-1] + bytes([128]), 4)
    assert not step(5)
    assert not s.route_view(5)["supported"]


def test_sleep_and_new_epoch_cannot_replay_a_queued_claim(route_pair):
    r, ch = route_pair
    r.configure(17, ch, ch.session.epoch, "claim", {}, 2)
    before = r.monitor
    ch.session = linked()
    r.tick(ch, True, 20)
    assert before.closed
    assert bytes([244, 1, 2]) not in ch.pipe.writes
    r.monitor.failure = True
    r.tick(ch, True, 21)
    assert r.view(ch, 21)["last_error"] == "audio_unavailable"
    assert not r.view(ch, 21)["enabled"] and not ch.pipe.closed
    r.configure(17, ch, ch.session.epoch, "configure", {"smart_switch_enabled": True}, 22)
    r.tick(ch, True, 22)
    assert r.view(ch, 22)["enabled"]


def test_live_single_device_shape_shows_source_without_fabricating_ownership():
    s = Session(0x2024, "test", 0)
    s.service_event(CAP)
    s.receive(HEADER + bytes([46, 0, 1, 0, 1]) + PC + bytes([2, 6]), 0)
    s.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([0]), 0)
    view = s.route_view(2)
    assert view["current_audio_source"] == "idle"
    assert view["ownership"] == "unknown" and not view["supported"]
    s.receive(HEADER + bytes([14, 0]) + PHONE[::-1] + bytes([2]), 2)
    assert s.route_view(2)["current_audio_source"] == "unknown"


def test_peer_join_then_link_loss_disarms_old_session_without_reconnecting(route_pair):
    from poddesk.ear import windows
    r, ch = route_pair
    monitor = r.monitor
    monitor.sample = (3, (True, True, True, False, True), ("pods", "pods"))
    monitor.pause_on_exit = False
    ch.pipe.messages.extend([
        b"\0" + HEADER + bytes([46, 0, 1, 0, 1]) + PC + bytes([2, 6]),
        b"\0" + HEADER + bytes([46, 0, 1, 0, 2]) + PHONE + bytes([1, 0]) + PC + bytes([2, 6]),
        bytes([1, 143, 4, 0, 0]),
    ])
    with pytest.raises(windows.LinkLost):
        ch.pump(3.1)
    r.link_lost(ch, 3.1)
    r.tick(None, False, 4)
    assert monitor.closed and monitor.pause_on_exit
    assert r.view(None, 4)["last_error"] == "peer_link_lost"
    assert r.view(None, 4)["last_link_did"] is False
    assert not ch.pipe.writes and monitor.actions.empty()
    assert r.wake is None


def test_multiple_live_peers_without_source_block_claim_and_switching_targets_is_rejected(route_pair):
    r, ch = route_pair
    s = ch.session
    s.receive(HEADER + bytes([46, 0, 1, 0, 3]) + PC + bytes([2, 6]) + PHONE + bytes([1, 0])
              + bytes([9] * 6 + [1, 0]), 2)
    s.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([0]), 2)
    assert len(s.route_view(2)["connected_devices"]) == 3
    with pytest.raises(ValueError):
        r.configure(18, ch, s.epoch, "claim", {}, 3)
    assert not s.route_step(3, s.epoch, "claim", (True, True, True, False, True),
                            (True, True, True, True, 90))
    assert s.route_view(3)["last_error"] == "not_ready"


def test_short_video_gaps_and_simultaneous_takeover_do_not_reclaim():
    s = linked()
    def step(t, on):
        return s.route_step(t, s.epoch, "", (on, on, on, False, True), (True, True, True, True, 90))
    assert not step(1, False)
    assert not step(3, True)
    s.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([0]), 3.1)
    s.receive(HEADER + bytes([14, 0]) + PHONE[::-1] + bytes([2]), 3.5)
    assert step(3.7, True) == "pause"
    for n in range(20):
        assert not step(4 + .5 * n, n % 4 != 0)
    assert not step(15, False)
    assert not step(17, True)
    assert step(18, True) == "claim"


def test_service_restart_drops_authorization_even_for_same_pair(route_pair):
    r, ch = route_pair
    lease, monitor = r.lease, r.monitor
    ch.pipe.endpoint = (101, "PodDeskBluetooth.Aap")
    r.tick(ch, True, 3)
    assert not r.view(ch, 3)["enabled"]
    assert monitor.closed and lease.closed and not ch.pipe.closed
    assert not ch.pipe.writes


def test_auto_claim_is_rolled_back_if_output_changed_during_handoff():
    s = linked()
    def step(t, on, target=True):
        return s.route_step(t, s.epoch, "", (on, on, on, False, target), (True, True, True, True, 90))
    assert not step(1, False)
    assert not step(3, True)
    assert step(4, True) == "claim"
    s.receive(HEADER + bytes([9, 0, 6, 1, 0, 0, 0]), 4.1)
    assert step(4.2, True, False) == "release"
    assert s.route_view(4.2)["last_error"] == "output_changed"


def _media_rule(r, ch, now=2):
    r.configure(17, ch, ch.session.epoch, "configure", dict(
        pause_other=True, auto_claim=False, auto_release=False, release_when_idle=False), now)


def _sample(r, ch, t, on):
    r.monitor.sample = (t, (on, on, on, False, True), ("pods", "pods"))
    r.tick(ch, True, t)


@pytest.mark.parametrize("confirmed", [True, False])
def test_phone_start_pauses_sampled_player_before_release_and_reports_status(route_pair, confirmed):
    r, ch = route_pair
    _media_rule(r, ch)
    ch.session.receive(HEADER + bytes([9, 0, 6, 1, 0, 0, 0]), 2)
    ch.session.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([2]), 2)
    _sample(r, ch, 2.1, True)
    ch.session.receive(HEADER + bytes([14, 0]) + PHONE[::-1] + bytes([2]), 3)
    _sample(r, ch, 3, True)
    assert r.monitor.actions.get_nowait()[:2] == ("pause", 3)
    assert r.view(ch, 3)["pause_status"] == "local_requested"
    assert b"\xf4\x01\x03" not in ch.pipe.writes
    r.monitor.result = ("pause", confirmed)
    r.tick(ch, True, 3.25)
    assert ch.pipe.writes[-1] == b"\xf4\x01\x03"
    view = r.view(ch, 3.25)
    assert view["pause_status"] == ("local_paused" if confirmed else "local_unconfirmed")
    assert view["last_error"] == ("" if confirmed else "pause_failed")
    _sample(r, ch, 3.5, True)
    assert r.monitor.actions.empty()


@pytest.mark.parametrize("report", [True, False])
def test_new_pc_media_requests_peer_handoff_without_inventing_an_iphone_pause(route_pair, report):
    r, ch = route_pair
    _media_rule(r, ch)
    for t, on in [(2.1, False), (2.6, True), (3.3, True)]:
        _sample(r, ch, t, on)
    assert ch.pipe.writes.count(b"\xf4\x01\x02") == 1
    assert r.view(ch, 3.3)["pause_status"] == "peer_requested"
    ch.session.receive(HEADER + bytes([9, 0, 6, 1, 0, 0, 0]), 3.4)
    ch.session.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([2]), 3.5)
    _sample(r, ch, 3.6, True)
    assert r.view(ch, 3.6)["pause_status"] == "peer_requested"
    if report:
        data = b"\x01\xe1\x52hostStreamingState\x42NO"
        ch.session.receive(HEADER + bytes([17, 0]) + PHONE[::-1] + len(data).to_bytes(2, "little") + data, 4)
    for t in (4.1, 5.2, 6.3, 7.5):
        _sample(r, ch, t, True)
    assert r.view(ch, 7.5)["pause_status"] == ("peer_stream_stopped" if report else "peer_unconfirmed")
    assert ch.pipe.writes.count(b"\xf4\x01\x02") == 1
    assert r.monitor.actions.empty()
    r.configure(17, ch, ch.session.epoch, "configure", {"pause_other": False}, 8)
    assert not r.view(ch, 8)["pause_status"]


@pytest.mark.parametrize("muted", [False, True])
def test_return_to_same_phone_after_pc_playback_without_second_phone_start(route_pair, muted):
    r, ch = route_pair
    _media_rule(r, ch)
    # The same phone app stays open. No new streaming announcement follows the claim.
    for t, on in [(2.1, False), (2.6, True), (3.3, True)]:
        _sample(r, ch, t, on)
    assert ch.pipe.writes.count(bytes([244, 1, 2])) == 1
    ch.session.receive(HEADER + bytes([9, 0, 6, 1, 0, 0, 0]), 3.4)
    ch.session.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([2]), 3.5)
    _sample(r, ch, 3.6, True)
    _sample(r, ch, 3.9, True)
    assert r.view(ch, 3.9)["playback_verified"]
    # Browser retains a WASAPI client even when paused. A muted player may still be PLAYING.
    def quiet(t):
        r.monitor.sample = (t, (False, muted, True, False, True), ("pods", "pods"), muted)
        r.tick(ch, True, t)
    for t in (4., 4.3, 4.7):
        quiet(t)
    release = bytes([244, 1, 3])
    assert release not in ch.pipe.writes
    quiet(5.6)
    assert ch.pipe.writes[-1] == release
    assert r.view(ch, 5.6)["state"] == "releasing"
    assert r.monitor.actions.empty()
    ch.session.receive(HEADER + bytes([9, 0, 6, 0, 0, 0, 0]), 5.7)
    quiet(5.8)
    assert r.view(ch, 5.8)["return_status"] == "released"
    ch.session.receive(HEADER + bytes([14, 0]) + PHONE[::-1] + bytes([2]), 6)
    quiet(6.1)
    if muted:
        assert r.monitor.actions.get_nowait()[0] == "pause"
        r.monitor.result = ("pause", True)
    for t in (6.5, 7., 12.):
        _sample(r, ch, t, False)
    assert ch.pipe.writes.count(release) == 1
    assert ch.pipe.writes.count(bytes([244, 1, 2])) == 1
    assert r.monitor.actions.empty()
    assert r.view(ch, 12.)["current_audio_source"] == "remote"
    # A genuine subsequent PC play can still take the next turn.
    _sample(r, ch, 13., True)
    _sample(r, ch, 13.7, True)
    assert ch.pipe.writes.count(bytes([244, 1, 2])) == 2


@pytest.mark.parametrize("master,clients,active,muted", [
    (True, [True], False, True),          # endpoint mute while the app meter moves
    (False, [None], False, True),         # muted app
    (False, [None, True], True, False),   # another app still plays
    (False, [False], False, False),       # quiet scene
    (False, [], False, False),            # closed client
])
def test_route_sample_distinguishes_mute_from_quiet_audio(monkeypatch, master, clients, active, muted):
    from contextlib import nullcontext
    from poddesk import audio
    from poddesk.ear import windows
    monkeypatch.setattr(audio, "_enumerator", lambda: nullcontext((None, None)))
    monkeypatch.setattr(audio, "_endpoints", lambda enum, flow: [] if flow else ["pods"])
    monkeypatch.setattr(audio, "_defaults", lambda *_: ("pods", "pods"))
    monkeypatch.setattr(audio, "endpoint_id", lambda _, d: d)
    monkeypatch.setattr(windows, "_endpoint_container", lambda *_: b"container")
    monkeypatch.setattr(audio, "_stereo", lambda *_: True)
    monkeypatch.setattr(audio, "_endpoint_muted", lambda _: master)
    monkeypatch.setattr(audio, "_sessions", lambda _: iter(clients))
    result = audio.route_audio(b"container")
    assert result == (active, bool(clients), False, True, ("pods", "pods"), muted)


@pytest.mark.parametrize("mode", ["no_ack", "source_only", "quick_pause"])
def test_same_app_return_when_ownership_and_audio_are_out_of_sync(route_pair, mode):
    r, ch = route_pair
    _media_rule(r, ch)
    for t, on in [(2.1, False), (2.6, True), (3.3, True)]:
        _sample(r, ch, t, on)
    if mode != "source_only":
        ch.session.receive(HEADER + bytes([9, 0, 6, 1, 0, 0, 0]), 3.4)
    ch.session.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([2]), 3.5)
    _sample(r, ch, 3.6, mode != "quick_pause")
    # The app remains open, with no reply to the first return request.
    for t in (4., 4.6, 5.3, 6., 6.6, 7.2, 7.8, 8.5, 9., 10., 11., 12.):
        _sample(r, ch, t, False)
    assert ch.pipe.writes.count(bytes([244, 1, 3])) == 2
    assert ch.pipe.writes.count(bytes([244, 1, 2])) == 1
    assert r.monitor.actions.empty()
    assert r.view(ch, 12.)["last_error"] == "ownership_timeout"


def test_phone_start_in_same_batch_as_return_ack_pauses_muted_pc_once(route_pair):
    r, ch = route_pair
    _media_rule(r, ch)
    ch.session.receive(HEADER + bytes([9, 0, 6, 1, 0, 0, 0]), 2)
    ch.session.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([2]), 2)
    _sample(r, ch, 2.1, True)

    def muted(t):
        r.monitor.sample = (t, (False, True, True, False, True), ("pods", "pods"), True)
        r.tick(ch, True, t)

    muted(3.)
    muted(4.5)
    assert ch.pipe.writes[-1] == bytes([244, 1, 3])
    ch.session.receive(HEADER + bytes([9, 0, 6, 0, 0, 0, 0]), 4.6)
    ch.session.receive(HEADER + bytes([14, 0]) + PHONE[::-1] + bytes([2]), 4.6)
    muted(4.7)
    assert not r.monitor.actions.empty()
    assert r.monitor.actions.get_nowait()[0] == "pause"
    r.monitor.result = ("pause", True)
    for t in (5., 6., 7., 9.):
        _sample(r, ch, t, False)
    assert r.view(ch, 9.)["return_status"] == "released"
    assert r.monitor.actions.empty()
    assert ch.pipe.writes.count(bytes([244, 1, 3])) == 1


def test_old_ownership_report_cannot_confirm_return_and_trace_is_scoped(route_pair):
    r, ch = route_pair
    _media_rule(r, ch)
    for t, on in [(2.1, False), (2.6, True), (3.3, True)]:
        _sample(r, ch, t, on)
    ch.session.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([2]), 3.4)
    _sample(r, ch, 3.6, True)
    ch.session.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([0]), 4)
    for t in (4., 5.5):
        _sample(r, ch, t, False)
    assert r.view(ch, 5.5)["ownership"] == "other"
    assert r.view(ch, 5.5)["return_status"] == "requested"
    ch.session.receive(HEADER + bytes([9, 0, 6, 0, 0, 0, 0]), 5.6)
    _sample(r, ch, 5.7, False)
    assert r.view(ch, 5.7)["return_status"] == "released"
    assert r.view(ch, 5.7)["current_audio_source"] == "idle"
    for i in range(60):
        _sample(r, ch, 6 + i / 2, False)
    trace = r.view(ch, 36)["route_history"]
    assert 0 < len(trace) <= 24
    for word in ("return_audio", "confirmed"):
        assert word in str(trace)
    for private in (PC.hex(), PHONE.hex(), "pods", ch.session.epoch):
        assert str(private) not in str(trace)
    r.configure(17, ch, ch.session.epoch, "configure", {"smart_switch_enabled": False}, 37)
    assert r.view(ch, 37)["route_history"] == []


def test_ordered_idle_service_requires_negotiation():
    s = Session(0x2024, "test", 0)
    s.service_event(bytes([247, 1, 2]))
    s.service_event(bytes([247, 1, 3]))
    s.service_event(bytes([247, 1, 4]))
    assert not s.route_view(1)["service_capabilities"]
    s.service_event(CAP)
    assert s.route_view(1)["service_version"] == "0.7.0"
    s.service_event(bytes([247, 1, 2]))
    assert s.route_view(2)["service_version"] == "0.7.1"
    assert "ordered_idle_release" in s.route_view(2)["service_capabilities"]
    assert "avdtp_route_hold" not in s.route_view(2)["service_capabilities"]
    s.service_event(bytes([247, 1, 3]))
    assert s.route_view(3)["service_version"] == "0.7.2"
    assert "avdtp_route_hold" in s.route_view(3)["service_capabilities"]
    assert "roster_v2" not in s.route_view(3)["service_capabilities"]
    s.service_event(bytes([247, 1, 4]))
    assert s.route_view(4)["service_version"] == "0.7.3"
    assert "roster_v2" in s.route_view(4)["service_capabilities"]
    assert not s.route_view(4)["did_applied"]

    s4 = Session(0x2024, "test", 0)
    s4.service_event(CAP)
    s4.service_event(bytes([247, 1, 2]))
    s4.service_event(bytes([247, 1, 4]))
    v4 = s4.route_view(2)
    assert v4["service_version"] == "0.7.4"
    assert "ordered_idle_release" in v4["service_capabilities"]
    assert "roster_v2" in v4["service_capabilities"]
    assert "avdtp_route_hold" not in v4["service_capabilities"]

    s4.service_event(bytes([247, 1, 5]))
    v5 = s4.route_view(3)
    assert v5["service_version"] == "0.7.5"
    assert "known_without_owns" in v5["service_capabilities"]
    assert "avdtp_route_hold" not in v5["service_capabilities"]


def test_roster_info1_above_2_and_non_default_flags_keep_dual_devices():
    s = linked()
    # Non-[1, 0] flags and info1=3/4 observed on real AirPods during handoff
    s.receive(HEADER + bytes([46, 0, 2, 0, 2]) + PC + bytes([3, 6]) + PHONE + bytes([4, 0]), 1)
    v = s.route_view(2)
    assert v["connected_devices"] == ["local", "remote"]
    assert v["supported"]
    assert v["current_audio_source"] == "remote"


def test_multi_cycle_loop_and_re_greet_and_non_301_ios_category(route_pair):
    r, ch = route_pair
    _media_rule(r, ch)
    # Initial dual connection greets once.
    _sample(r, ch, 2.0, False)
    assert ch.pipe.writes.count(b"\xf4\x01\x01") == 1
    # Phone sends hostStreamingState=YES with iOS category 0x01C9 (457).
    ios_media = b"\x01\xe2\x52hostStreamingState\x43YES\x58otherDeviceAudioCategory\x31\xc9\x01"
    ch.session.receive(HEADER + bytes([17, 0]) + PHONE[::-1] + len(ios_media).to_bytes(2, "little") + ios_media, 2.1)
    assert ch.session.route_view(2.1)["peer_streaming"] is True
    # Process phone streaming announcement (sets 5s anti-thrash cooldown until 7.1s).
    _sample(r, ch, 2.1, False)
    # Cycle 1: After cooldown, PC plays -> claims -> confirmed -> PC pauses -> releases -> confirmed.
    _sample(r, ch, 7.2, True)
    _sample(r, ch, 7.9, True)
    assert ch.pipe.writes.count(b"\xf4\x01\x02") == 1
    ch.session.receive(HEADER + bytes([9, 0, 6, 1, 0, 0, 0]), 8.0)
    ch.session.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([2]), 8.0)
    _sample(r, ch, 8.1, True)
    _sample(r, ch, 8.3, False)
    _sample(r, ch, 9.6, False)
    assert ch.pipe.writes.count(b"\xf4\x01\x03") == 1
    ch.session.receive(HEADER + bytes([9, 0, 6, 0, 0, 0, 0]), 9.7)
    _sample(r, ch, 9.8, False)
    assert r.view(ch, 9.8)["return_status"] == "released"
    # Cycle 2: PC plays again shortly after voluntary release (short 1s cooldown) -> claims -> pauses -> releases again.
    _sample(r, ch, 10.9, True)
    _sample(r, ch, 11.6, True)
    assert ch.pipe.writes.count(b"\xf4\x01\x02") == 2
    ch.session.receive(HEADER + bytes([9, 0, 6, 1, 0, 0, 0]), 11.7)
    ch.session.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([2]), 11.7)
    _sample(r, ch, 11.8, True)
    _sample(r, ch, 12.0, False)
    _sample(r, ch, 13.3, False)
    assert ch.pipe.writes.count(b"\xf4\x01\x03") == 2
    ch.session.receive(HEADER + bytes([9, 0, 6, 0, 0, 0, 0]), 13.4)
    _sample(r, ch, 13.5, False)
    assert r.view(ch, 13.5)["return_status"] == "released"
    # Peer leaves and rejoins on the same AAP epoch -> PC re-greets.
    ch.session.receive(HEADER + bytes([46, 0, 1, 0, 1]) + PC + bytes([2, 6]), 14.0)
    _sample(r, ch, 14.1, False)
    ch.session.receive(HEADER + bytes([46, 0, 1, 0, 2]) + PC + bytes([2, 6]) + PHONE + bytes([1, 0]), 14.2)
    ch.session.receive(HEADER + bytes([14, 0]) + PHONE[::-1] + bytes([0]), 14.2)
    _sample(r, ch, 14.3, False)
    assert ch.pipe.writes.count(b"\xf4\x01\x01") == 2


def test_paused_pc_accepts_immediate_phone_resume_during_grace_period(route_pair):
    r, ch = route_pair
    _media_rule(r, ch)
    ch.session.receive(HEADER + bytes([9, 0, 6, 1, 0, 0, 0]), 2)
    ch.session.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([2]), 2)
    _sample(r, ch, 2.1, True)
    _sample(r, ch, 3, False)
    ch.session.receive(HEADER + bytes([14, 0]) + PHONE[::-1] + bytes([2]), 3.1)
    _sample(r, ch, 3.2, False)
    assert ch.pipe.writes[-1] == bytes([244, 1, 3])
    assert r.monitor.actions.empty()


def test_pause_confirmation_requires_original_player_and_paused_status():
    class SessionPlayer:
        status = 4
        attempts = 0

        def get_playback_info(self):
            return SimpleNamespace(playback_status=self.status, controls=SimpleNamespace(is_pause_enabled=True))

        async def try_pause_async(self):
            self.attempts += 1
            return True

    async def check():
        policy = RoutePause()
        player, replacement = SessionPlayer(), SessionPlayer()
        assert not await policy.pause_confirmed(player, 2, lambda: replacement, lambda: True)
        assert player.attempts == replacement.attempts == 0
        assert not await policy.pause_confirmed(player, 3, lambda: player, lambda: True)
        assert player.attempts == 1 and policy.owned is None
        asyncio.get_running_loop().call_later(.02, setattr, player, "status", 5)
        assert await policy.pause_confirmed(player, 4, lambda: player, lambda: True)
        assert policy.owned is player

    asyncio.run(check())


def test_demo8_unknown_ownership_sequence_releases_and_reclaims(route_pair):
    r, ch = route_pair
    r.close()
    s = Session(0x2024, "test", 0)
    s.service_event(CAP)
    s.service_event(bytes([247, 1, 2]))
    s.service_event(bytes([247, 1, 4]))
    s.service_event(bytes([247, 1, 5]))
    s.receive(HEADER + bytes([6, 0, 0, 0]), 0)
    # Unrelated 0x09 config report sets first_report without sending 0x09 0x06 ownership
    s.receive(HEADER + bytes([9, 0, 13, 1, 0, 0, 0]), 0)
    ch.session = s
    ch.phase = "active"
    r.configure(17, ch, s.epoch, "configure",
                dict(smart_switch_enabled=True, pause_other=True,
                     auto_claim=False, auto_release=False, release_when_idle=False), 1.0)
    r.tick(ch, True, 1.0)
    # n=2, source=idle, peer=False, NO 0x09 0x06 ownership packet ever sent
    s.receive(HEADER + bytes([46, 0, 1, 0, 2]) + PC + bytes([2, 6]) + PHONE + bytes([1, 0]), 1.5)
    s.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([0]), 1.5)
    idle_peer = b"\x01\xe2\x52hostStreamingState\x42NO\x58otherDeviceAudioCategory\x30\x64"
    s.receive(HEADER + bytes([17, 0]) + PHONE[::-1] + len(idle_peer).to_bytes(2, "little") + idle_peer, 1.6)
    _sample(r, ch, 2.0, False)
    assert s.route_view(2.0)["ownership"] == "unknown"
    assert s.route_view(2.0)["supported"] is True
    # PC starts playing
    s.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([2]), 2.1)
    _sample(r, ch, 2.2, True)
    # Phone sends hostStreamingState=YES with iOS category 0x01C9 (457)
    ios_media = b"\x01\xe2\x52hostStreamingState\x43YES\x58otherDeviceAudioCategory\x31\xc9\x01"
    s.receive(HEADER + bytes([17, 0]) + PHONE[::-1] + len(ios_media).to_bytes(2, "little") + ios_media, 3.0)
    _sample(r, ch, 3.1, True)
    assert r.monitor.actions.get_nowait()[0] == "pause"
    r.monitor.result = ("pause", True)
    _sample(r, ch, 3.2, False)
    assert bytes([244, 1, 3]) in ch.pipe.writes
    # Phone becomes active source without 0x09 0x06
    s.receive(HEADER + bytes([14, 0]) + PHONE[::-1] + bytes([2]), 3.5)
    _sample(r, ch, 3.6, False)
    # After cooldown, PC plays again -> claims
    _sample(r, ch, 8.5, True)
    _sample(r, ch, 9.2, True)
    assert bytes([244, 1, 2]) in ch.pipe.writes


def test_pause_target_tracks_non_current_session_and_accepts_stopped():
    from poddesk.ear.routing import _pause_target

    class SessionPlayer:
        def __init__(self, status=4):
            self.status = status
            self.attempts = 0

        def get_playback_info(self):
            return SimpleNamespace(playback_status=self.status, controls=SimpleNamespace(is_pause_enabled=True))

        async def try_pause_async(self):
            self.attempts += 1
            return True

    class FakeManager:
        def __init__(self, current, sessions):
            self._current = current
            self._sessions = sessions

        def get_current_session(self):
            return self._current

        def get_sessions(self):
            return self._sessions

    async def check():
        idle_current = SessionPlayer(status=5)
        douyin_or_browser = SessionPlayer(status=4)
        mgr = FakeManager(idle_current, [idle_current, douyin_or_browser])
        policy = RoutePause()
        # Once the non-current session pauses (5), _pause_target still returns it
        asyncio.get_running_loop().call_later(.02, setattr, douyin_or_browser, "status", 5)
        ok = await policy.pause_confirmed(douyin_or_browser, 1, lambda: _pause_target(mgr, douyin_or_browser), lambda: True)
        assert ok and policy.owned is douyin_or_browser
        # Status 3 (STOPPED) also counts as stopped without arming resume ownership
        stopped_player = SessionPlayer(status=4)
        mgr2 = FakeManager(idle_current, [idle_current, stopped_player])
        asyncio.get_running_loop().call_later(.02, setattr, stopped_player, "status", 3)
        ok2 = await policy.pause_confirmed(stopped_player, 2, lambda: _pause_target(mgr2, stopped_player), lambda: True)
        assert ok2 and policy.owned is None

    asyncio.run(check())


def test_bidirectional_a2dp_reset_triggers_on_release_and_stuck_claim_only(route_pair):
    r, ch = route_pair
    resets = []
    _media_rule(r, ch)
    r.monitor.request_a2dp_reset = lambda mode="wake": resets.append(mode)
    # Case 1: busy stayed True across remote playback; claim while ownership is still "other"
    # must NOT reset (prevents AVDTP error 0x13 SEP_IN_USE).
    r.monitor.sample = (2.1, (False, False, True, False, True), ("pods", "pods"), False)
    r.tick(ch, True, 2.1)
    for t, on in [(2.6, True), (3.3, True)]:
        _sample(r, ch, t, on)
    assert bytes([244, 1, 2]) in ch.pipe.writes
    _sample(r, ch, 4.2, True)
    assert not resets
    # Once ownership confirms local while source is still remote, wake fires once.
    ch.session.receive(HEADER + bytes([9, 0, 6, 1, 0, 0, 0]), 4.3)
    _sample(r, ch, 4.6, True)
    assert resets == ["wake"]
    # Case 2: when PC pauses and is silent (active=False, media=False, busy=True) while local owns,
    # return_audio triggers release reset once.
    ch.session.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([2]), 4.7)
    _sample(r, ch, 4.8, True)
    def paused_busy(t):
        r.monitor.sample = (t, (False, False, True, False, True), ("pods", "pods"), False)
        r.tick(ch, True, t)
    paused_busy(4.9)
    paused_busy(6.3)
    assert ch.pipe.writes[-1] == bytes([244, 1, 3])
    assert resets == ["wake", "release"]

    # When ownership is already "other", NO release reset fires.
    resets.clear()
    ch.session.receive(HEADER + bytes([9, 0, 6, 0, 0, 0, 0]), 6.4)
    ch.session.receive(HEADER + bytes([14, 0]) + PHONE[::-1] + bytes([2]), 6.4)
    paused_busy(6.5)
    assert not resets

    # Case 3: healthy busy=False -> True transition before claim must NOT trigger wake
    # even if AirPods haven't sent 0x0E (PC, 2) yet.
    _sample(r, ch, 6.8, False)
    _sample(r, ch, 11.8, True)
    _sample(r, ch, 12.5, True)
    ch.session.receive(HEADER + bytes([9, 0, 6, 1, 0, 0, 0]), 12.6)
    _sample(r, ch, 13.5, True)
    assert not resets



@pytest.mark.parametrize("start", [True, False])
def test_priority_link_loss_only_pauses_for_unprocessed_phone_start(route_pair, start):
    r, ch = route_pair
    _media_rule(r, ch)
    ch.session.receive(HEADER + bytes([9, 0, 6, 1, 0, 0, 0]), 2)
    ch.session.receive(HEADER + bytes([14, 0]) + PC[::-1] + bytes([2]), 2)
    _sample(r, ch, 2.1, True)
    monitor = r.monitor
    monitor.pause_on_exit = False
    if start:
        ch.session.receive(HEADER + bytes([14, 0]) + PHONE[::-1] + bytes([2]), 2.3)
    r.link_lost(ch, 2.4)
    assert monitor.closed and monitor.pause_on_exit is start

