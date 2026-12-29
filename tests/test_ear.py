"""Offline ear protocol, failure and IPC tests. Never open a radio or system service."""
from collections import deque
import json
import multiprocessing
from queue import Queue
import time

import pytest

from poddesk.ear import Channel, Ear, windows
from poddesk.ear.protocol import HEADER, Nearby, Session, external


def packet(code, *body):
    return HEADER + bytes([code, 0, *body])


def mode(value):
    return packet(9, 13, value, 0, 0, 0)


def ready():
    s = Session(0x2024, "AirPods Pro", 0)
    s.receive(packet(8, 2), 0)
    s.receive(packet(6, 0, 0), 0)
    s.receive(mode(3), 0)
    return s


def test_optimistic_write_cannot_confirm_and_old_epoch_cannot_send():
    writes = []
    s = ready()
    assert s.view(.99)["link"] == "syncing"
    assert s.view(1)["link"] == "ready"
    with pytest.raises(ValueError):
        s.request(ready().epoch, "anc", writes.append, 1)
    assert not writes
    s.request(s.epoch, "anc", writes.append, 1)
    assert writes == [mode(2)]
    assert s.view(1)["reported"] == s.view(1)["shown"] == "transparency"
    assert s.view(1)["pending"] == "anc"
    with pytest.raises(ValueError):
        s.request(s.epoch, "adaptive", writes.append, 1)
    s.receive(mode(3), 2)
    assert s.view(2)["pending"] == "anc"
    s.receive(mode(2), 3)
    assert s.view(3)["reported"] == "anc" and not s.view(3)["pending"]
    assert not s.view(3)["issue"]


def test_late_identical_value_and_write_failure():
    s = ready()
    s.request(s.epoch, "transparency", lambda _: None, 1)
    s.receive(mode(3), 1.2)
    assert not s.pending
    s.request(s.epoch, "anc", lambda _: None, 2)
    s.receive(mode(2), 7.1)
    late = s.view(7.1)
    assert "未收到" in late["issue"] and late["pending"] is None and late["reported"] == "anc"

    def fail(_):
        raise OSError
    with pytest.raises(OSError):
        s.request(s.epoch, "adaptive", fail, 8)
    assert s.pending is None and s.reported == "anc"


def test_capabilities_and_wearing():
    s = ready()
    assert s.view(1)["ear_detection"] is None
    s.receive(packet(9, 10, 2), 1)
    assert s.view(1)["ear_detection"] is False
    s.receive(packet(6, 1, 0), 1)
    assert s.view(1)["in_ear"] == [True, False]
    assert s.allowed(1) == ["transparency"]
    s.receive(packet(9, 0x1B, 1), 1)
    assert set(s.allowed(1)) == {"anc", "transparency", "adaptive"}
    s.receive(packet(9, 0x34, 1), 1)
    assert "off" in s.allowed(1)
    s.receive(packet(6, 4, 2), 1)
    assert s.allowed(1) == []
    s = Session(0x200A, "Max", 0)
    s.receive(mode(2), 1)
    assert "adaptive" not in s.allowed(3)
    assert s.view(3)["cells"][0]["part"] == "headphone"


def test_order_role_zero_missing_and_truncation():
    s = Session(0x2027, "AA", 0)
    battery = packet(4, 3, 2, 1, 0, 1, 0, 4, 1, 80, 4, 0, 8, 1, 99, 2, 0)
    for n in range(len(battery)):
        s.receive(battery[:n], 1)
    assert not s.cells
    s.receive(battery, 1)
    s.receive(packet(6, 0, 1), 1)
    assert s.view(1)["in_ear"] == [False, True]
    s.receive(packet(8, 1), 1)
    s.receive(battery, 2)
    v = s.view(2)
    assert v["in_ear"] == [True, False]
    assert [c["pct"] for c in v["cells"]] == [None, 0, 99]
    assert [c["charging"] for c in v["cells"]] == [None, True, False]
    with pytest.raises(ValueError):
        s.tick(60)


def test_ble_is_scoped_untrusted_and_stale_not_disconnected():
    r = Nearby()
    a = 1 << 46
    sample = bytes.fromhex("07 19 01 24 20 24 90 46 00") + bytes(18)
    for n in range(len(sample)):
        r.observe(a, True, sample[:n], 0)
    r.observe(a, False, sample, 0)
    r.observe(0, True, sample, 0)
    assert r.view(0)["source"] == "none"
    r.observe(a, True, sample, 0)
    view = r.view(0)
    assert [c["pct"] for c in view["cells"]] == [0, 90, 60]
    assert view["cells"][2]["charging"]
    event = view["case_event"]
    assert event
    r.observe(a, True, sample, 3)
    assert r.view(3)["case_event"] == event
    assert not r.view(12)["case_event"]
    assert r.view(20)["link"] == "stale"
    r.observe(a + 1, True, sample, 21)
    assert not r.view(21)["cells"]
    r.observe(a, True, sample, 68)
    assert r.view(68)["case_event"] != event


def test_external_is_read_only_and_rejects_old_process(tmp_path):
    data = dict(version=1, connected=True, heartRate=100, battery={"left": 0},
                listeningMode="noiseCancellation", charging={"left": False})
    p = tmp_path / "state.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    v = windows.read_snapshot(p, 0)
    assert not v["reported"] and not v["allowed"] and not v["epoch"]
    assert [c["pct"] for c in v["cells"]] == [0, None, None]
    assert v["shown"] == "anc" and "heartRate" not in v
    with pytest.raises(ValueError):
        windows.read_snapshot(p, p.stat().st_mtime + 1)
    assert not external(data | {"connected": False})["cells"]
    with pytest.raises(ValueError):
        external(data | {"version": 2})


def test_untrusted_lid_does_not_change_active_device(monkeypatch):
    events = []
    ear = Ear(events.append)
    ear._channel = Channel(None, 0x2024, "我的耳机", 0)
    ear._address = 10
    s = ear._channel.session
    s.receive(packet(4, 1, 4, 1, 83, 2, 0), 0)
    s.receive(mode(2), 0)
    monkeypatch.setattr(windows, "default_output", lambda _: False)
    sample = bytes.fromhex("07 19 01 24 20 24 90 46 00") + bytes(18)
    ear._nearby.observe(1 << 46, True, sample, 1)
    ear._publish(2)
    p = events[-1]["pods"]
    assert p["source"] == "aap" and p["name"] == "我的耳机"
    assert p["cells"][0]["pct"] == 83 and p["case_event"] and "未核实" in p["case_hint"]
    ear._publish(14)
    assert not events[-1]["pods"]["case_event"]


def test_only_aap_service_nodes_are_targets():
    node = r"BTHENUM\{74EC2172-0BAD-4D01-8F77-997B2BE0722A}_VID&0001004c_PID&2014\1&0&112233AABBCC_C00000000"
    assert windows.service_ids([node]) == {0x112233AABBCC: 0x2014}
    assert not windows.service_ids([node.replace("74EC", "XX")])


class FakePipe:
    def __init__(self, addr=0):
        self.frames = deque()
        self.writes = []
        self.closed = False

    def read(self):
        return self.frames.popleft() if self.frames else None

    def write(self, data):
        self.writes.append(data)

    def close(self):
        self.closed = True


def test_open_handshake_and_queued_mode_before_write():
    p = FakePipe()
    ch = Channel(p, 0x2014, "test", 0)
    p.frames.extend([bytes([2, 0, 0, 0, 0]), bytes([0, 1])])
    ch.pump(0)
    assert len(p.writes) == 1
    p.frames.extend(b"\x00" + x for x in (packet(8, 1), packet(6, 0, 0), mode(3)))
    ch.pump(1)
    assert len(p.writes) == 3
    p.frames.append(b"\x00" + mode(2))
    ch.request(ch.session.epoch, "anc", 2)
    assert ch.session.reported == "anc" and ch.session.pending is None
    assert len(p.writes) == 3
    ch.request(ch.session.epoch, "transparency", 2.5)
    assert ch.session.pending == "transparency"
    p.frames.append(b"\x00" + mode(2))
    ch.pump(3)
    assert ch.session.pending == "transparency"
    p.frames.append(b"\x00" + mode(3))
    ch.pump(3.5)
    assert ch.session.pending is None
    p.frames.append(bytes([1, 0, 0, 0, 0]))
    with pytest.raises(ValueError):
        ch.pump(4)


def test_preserve_reports_during_handshake_delay():
    pipe = FakePipe()
    ch = Channel(pipe, 0x2024, "test", 0)
    pipe.frames.extend([bytes([2, 0, 0, 0, 0]), b"\0" + mode(2),
                        b"\0" + packet(8, 1), b"\0" + packet(6, 0, 0)])
    ch.pump(0)
    assert ch.phase == "settling"
    assert ch.session.view(0)["in_ear"] == [True, True]
    ch.pump(.2)
    assert ch.session.view(1.2)["reported"] == "anc"
    assert "transparency" in ch.session.view(1.2)["allowed"]


def test_busy_is_not_retried():
    p = FakePipe()
    ch = Channel(p, 0x2027, "test", 0)
    p.frames.append(bytes([2, 170, 0, 0, 0]))
    with pytest.raises(ValueError, match="占用"):
        ch.pump(1)
    assert not p.writes


def test_windows_message_framing_on_local_test_pipe():
    a, b = multiprocessing.Pipe()
    try:
        adapter = windows.Pipe.__new__(windows.Pipe)
        adapter.handle = a.fileno()
        assert adapter.read() is None
        adapter.write(mode(2))
        assert b.recv_bytes() == mode(2)
        b.send_bytes(mode(3))
        b.send_bytes(mode(1))
        assert adapter.read() == mode(3)
        assert adapter.read() == mode(1)
    finally:
        a.close()
        b.close()


def test_service_handshake_on_verified_mock_endpoint(monkeypatch):
    import os
    import _winapi
    from uuid import uuid4

    path = "\\\\.\\pipe\\PodDeskTest-" + uuid4().hex
    server = _winapi.CreateNamedPipe(path, _winapi.PIPE_ACCESS_DUPLEX | _winapi.FILE_FLAG_OVERLAPPED,
                                    _winapi.PIPE_TYPE_MESSAGE | _winapi.PIPE_READMODE_MESSAGE,
                                    1, 4096, 4096, 0, 0)
    client = None
    create = _winapi.CreateFile

    def redirect(name, *args):
        assert name == r"\\.\pipe\PodDeskBluetooth.Aap"
        return create(path, *args)

    monkeypatch.setattr(windows.win, "CreateFile", redirect)
    monkeypatch.setattr(windows, "service_pid", lambda: (os.getpid(), "PodDeskBluetooth.Aap"))
    try:
        client = windows.Pipe(0xAABBCCDD0011)
        incoming = windows.Pipe.__new__(windows.Pipe)
        incoming.handle = server
        assert incoming.read() == bytes.fromhex("41 50 11 00 DD CC BB AA 00 00")
        incoming.write(bytes([2, 0, 0, 0, 0]))
        assert client.read() == bytes([2, 0, 0, 0, 0])
    finally:
        if client:
            client.close()
        _winapi.CloseHandle(server)


def test_default_output_requires_real_matching_containers(monkeypatch):
    for a, b, match in ((None, None, False), (bytes(16), bytes(16), False),
                        (b"A" * 16, b"B" * 16, False), (b"A" * 16, b"A" * 16, True)):
        monkeypatch.setattr(windows, "_paired_container", lambda _: a)
        monkeypatch.setattr(windows, "_render_container", lambda: b)
        assert windows.default_output(1) is match


def test_worker_attaches_automatically_and_releases(monkeypatch):
    calls = []
    events = Queue()

    class NoRadio:
        def __init__(self, submit):
            pass

        def active(self):
            return True

        def close(self):
            pass

    def factory(address):
        calls.append(FakePipe(address))
        return calls[-1]

    monkeypatch.setattr(windows, "Pipe", factory)
    monkeypatch.setattr(windows, "Watcher", NoRadio)
    monkeypatch.setattr(windows, "ensure_bluetooth", lambda stop, opening: "")
    monkeypatch.setattr(windows, "external_state", lambda: None)
    monkeypatch.setattr(windows, "service_pid", lambda: 1)
    monkeypatch.setattr(windows, "devices", lambda: {7: windows.Device("test", True, True, 0x2024)})
    ear = Ear(events.put)

    def next_view():
        end = time.monotonic() + 2
        while time.monotonic() < end:
            event = events.get(timeout=2)
            if event["event"] == "pods":
                return event["pods"]
        pytest.fail("missing view")

    ear.start()
    try:
        view = next_view()
        assert view["devices"][0]["active"] and view["devices"][0]["selected"]
        assert view["link"] == "syncing"
        assert len(calls) == 1
    finally:
        ear.close()
    assert calls[0].closed


def inventory(monkeypatch, pairs, service=None):
    monkeypatch.setattr(windows, "devices", lambda: pairs)
    monkeypatch.setattr(windows, "external_state", lambda: None)
    monkeypatch.setattr(windows, "service_pid", lambda: service)
    monkeypatch.setattr(windows, "default_output", lambda addr: False)
    ear = Ear(lambda _: None)
    ear._ble_ready = True
    ear._refresh()
    return ear


def test_paired_selection_survives_silent_case_and_acl_changes(monkeypatch):
    pairs = {10: windows.Device("我的耳机", False, True, 0x2024)}
    ear = inventory(monkeypatch, pairs)
    ear._nearby.observe(1 << 46, True, bytes.fromhex("071901242024904600") + bytes(18), 1)
    ear._publish(1)
    key = ear._previous["devices"][0]["key"]
    ear._select(key)
    ear._publish(2)
    assert ear._previous["source"] == "windows" and not ear._previous["cells"]
    pairs[10] = windows.Device("我的耳机", True, True, 0x2024)
    ear._refresh()
    ear._publish(60)
    assert ear._previous["name"] == "我的耳机" and ear._previous["link"] == "linked"
    assert ear._previous["devices"][0]["key"] == key and not ear._channel
    assert not ear._previous["allowed"] and len(ear._previous["devices"]) == 1
    pairs.clear()
    with pytest.raises(ValueError):
        ear._select(key, True)


def test_confirmed_reconnect_waits_for_exact_pair_and_keeps_in_ear_session(monkeypatch):
    from concurrent.futures import Future
    pairs = {10: windows.Device("AirPods", False, True, 0x2024),
             11: windows.Device("AirPods", True, True, 0x2024)}
    ear = inventory(monkeypatch, pairs, 1)
    pending, called = Future(), []
    monkeypatch.setattr("poddesk.ear._background", lambda fn, a: called.append(a) or pending)
    monkeypatch.setattr(windows, "Pipe", lambda a: called.append(a) or FakePipe(a))
    rows = ear._list(0)
    assert rows[0]["name"] != rows[1]["name"]
    key = next(d["key"] for d in rows if not d["connected"])
    ear._select(key, True)
    pending.set_result(None)
    ear._poll(time.monotonic())
    assert not ear._channel and called == [10]
    pairs[10] = pairs[11]
    ear._refresh()
    ear._poll(time.monotonic())
    assert called == [10, 10]
    ear._channel.session = ready()
    ear._publish(65)
    assert ear._previous["in_ear"] == [True, True] and "anc" in ear._previous["allowed"]
    ear._select(rows[0]["key"])
    assert not ear._channel and ear._selected == 11


def test_nearby_preview_cannot_open_control(monkeypatch):
    ear = inventory(monkeypatch, {}, 1)
    now = time.monotonic()
    for i in [0, 1]:
        ear._nearby.observe((1 << 46) + i, True, bytes.fromhex("071901242024904600") + bytes(18), now)
    key = ear._list(now)[1]["key"]
    ear._select(key)
    ear._publish(now)
    assert ear._previous["source"] == "ble" and ear._previous["cells"]
    with pytest.raises(ValueError):
        ear._select(key, True)
    ear._publish(now + 46)
    assert not ear._previous["devices"] and not ear._previous["cells"]


def test_inquiry_expires_and_ignores_paired_duplicates(monkeypatch):
    from concurrent.futures import Future
    d = windows.Device("BT", False, True, None)
    ear = inventory(monkeypatch, {1: d})
    task = Future()
    monkeypatch.setattr("poddesk.ear._background", lambda *args: task)
    ear._act(("search",))
    ear._publish(0)
    assert ear._previous["searching"]
    task.set_result({1: d, 2: d})
    ear._poll(2)
    assert [r["kind"] for r in ear._list(2)] == ["paired", "found"]
    ear._poll(48)
    assert len(ear._list(48)) == 1


def test_waits_for_windows_before_starting_control(monkeypatch):
    events, opened, observations = Queue(), [], []
    known = windows.Device("Headset", True, True, 0x2024)
    # A matching name, a saved pair and a nearby audio device are not a link.
    pairs = {1: windows.Device("AirPods", True, True, None),
             2: windows.Device("Headset", False, True, 0x2024)}
    def read():
        observations.append(True)
        return pairs.copy()
    monkeypatch.setattr(windows, "devices", read)
    monkeypatch.setattr(windows, "service_pid", lambda: 1)
    monkeypatch.setattr(windows, "external_state", lambda: None)
    monkeypatch.setattr(windows, "reconnect", lambda *_: pytest.fail("must not initiate pairing"))
    monkeypatch.setattr(windows, "ensure_bluetooth", lambda stop, opening: "disabled" if opening is None else pytest.fail())
    monkeypatch.setattr(windows, "Pipe", lambda a: opened.append(a) or FakePipe(a))
    ear = Ear(events.put)
    ear.start(standby=True)
    try:
        for _ in range(50):
            if observations:
                break
            time.sleep(.01)
        assert observations and not opened
        pairs[2] = known
        event = events.get(timeout=3)
        while event["event"] != "pods":
            event = events.get(timeout=2)
        assert opened == [2] and event["pods"]["link"] == "syncing"
    finally:
        ear.close()


def test_control_follows_link_and_respects_manual_pair_and_external_owner(monkeypatch):
    linked = windows.Device("AirPods", True, True, 0x2024)
    offline = windows.Device("AirPods", False, True, 0x2024)
    pairs = {1: linked, 2: linked}
    ear = inventory(monkeypatch, pairs, 1)
    opened = []
    monkeypatch.setattr(windows, "Pipe", lambda address: opened.append(address) or FakePipe(address))
    ear._follow(1)
    assert not opened
    monkeypatch.setattr(windows, "default_output", lambda a: a == 2)
    ear._follow(2)
    first = ear._channel.pipe
    ear._follow(4)
    assert opened == [2]
    ear._select(ear._pairs[1][0])
    assert first.closed
    ear._follow(5)
    assert opened == [2, 1]
    pairs[1] = offline
    ear._refresh()
    ear._follow(6)
    assert not ear._channel and opened == [2, 1]
    pairs[1] = linked
    monkeypatch.setattr(windows, "external_state", lambda: {})
    ear._refresh()
    ear._follow(7)
    assert not ear._channel
    monkeypatch.setattr(windows, "external_state", lambda: None)
    ear._refresh()
    ear._follow(8)
    assert opened == [2, 1, 1]
    ear._disconnect()


def test_auto_control_throttles_failures_and_resets_on_new_connection(monkeypatch):
    pairs = {5: windows.Device("AirPods", True, True, 0x2024)}
    ear = inventory(monkeypatch, pairs, 1)
    opened = []
    def fail(address):
        opened.append(address)
        raise OSError
    monkeypatch.setattr(windows, "Pipe", fail)
    for now in range(60):
        try:
            ear._follow(now)
        except OSError:
            ear._disconnect("unavailable")
    assert opened == [5] * 4
    pairs[5] = windows.Device("AirPods", False, True, 0x2024)
    ear._refresh()
    ear._follow(61)
    pairs[5] = windows.Device("AirPods", True, True, 0x2024)
    ear._refresh()
    monkeypatch.setattr(windows, "Pipe", FakePipe)
    ear._follow(62)
    assert ear._channel and not ear._warning
    ear._disconnect()
