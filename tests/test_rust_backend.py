"""Boundary and scheduler tests for the compiled desktop backend, without radio I/O."""
from queue import Queue
from threading import Event
from unittest.mock import Mock

import pytest

from poddesk import wifi
from poddesk._backend import Controller
from poddesk.core import Desk
from poddesk.ear.protocol import Nearby
from poddesk.runtime import Runtime


@pytest.fixture
def desk(tmp_path):
    model = Desk(tmp_path, None, factory=Mock(), clock=lambda: 0)
    assert isinstance(model._state, Controller)
    model.dispatch(dict(op="airdrop", mode="always"))
    yield model
    model.close()


def emit(desk, **event):
    desk.receive("airdrop", desk.generations["airdrop"], event)


def answer(desk, i, accept=True):
    emit(desk, event="offer", key=str(i), name="test", summary="file")
    desk.dispatch(dict(op="answer", offer=next(iter(desk.offers)), accept=accept))


def test_history_retention_never_evicts_active_jobs(desk):
    answer(desk, 0)
    for i in range(1, 105):
        answer(desk, i, False)
    assert len(desk.view()["jobs"]) == 101 and desk.active()
    emit(desk, event="job", key="0", phase="stored", paths=[])
    assert len(desk.view()["jobs"]) == 100 and not desk.active()


def test_duplicate_progress_and_reordered_frames_do_not_force_redraw(desk):
    answer(desk, 1)
    frame = dict(event="job", key="1", phase="receiving", done=12, total=100, can_cancel=True)
    emit(desk, **frame)
    version = desk.revision
    for update in ({}, {"done": 2}, {"phase": "asking"}, {"phase": "sending"}, {"phase": "invalid"}):
        emit(desk, **(frame | update))
    assert desk.revision == version
    key = desk.view()["jobs"][0]["key"]
    desk.dispatch(dict(op="cancel", job=key))
    emit(desk, **(frame | {"done": 33}))
    assert not desk.view()["jobs"][0]["can_cancel"]
    emit(desk, event="job", key="1", phase="stored", paths=["example.txt"])
    view = desk.view()
    view["jobs"][0]["paths"].clear()
    view["jobs"][0]["phase"] = "cancelled"
    assert desk.view()["jobs"][0]["paths"] == ["example.txt"]
    assert desk.view()["jobs"][0]["phase"] == "stored"


def test_snapshots_and_adapter_payloads_are_independent(desk):
    desk.dispatch(dict(op="toggle", module="ear", enabled=True))
    msg = dict(event="pods", pods=dict(devices=[dict(name="耳机", key="a")]))
    desk.receive("ear", desk.generations["ear"], msg)
    msg["pods"]["devices"].clear()
    view = desk.view()
    view["pods"]["devices"][0]["name"] = "changed"
    view["pods"]["in_ear"][0] = True
    assert desk.view()["pods"]["devices"][0]["name"] == "耳机"
    assert desk.view()["pods"]["in_ear"] == [None, None]


def test_deadlines_track_notice_countdown_and_link(desk):
    assert desk.next_deadline() is None
    desk.dispatch(dict(op="airdrop", mode="off"))
    desk.dispatch(dict(op="airdrop", mode="5min", allow_wake=True))
    emit(desk, event="awdl", state="ready")
    assert desk.next_deadline() == 1
    desk.now = lambda: 1.1
    desk.tick()
    assert desk.next_deadline() == 1.5
    emit(desk, event="awdl", state="up")
    assert desk.next_deadline() == 2
    desk.now = lambda: 300
    desk.tick()
    assert desk.airdrop_mode == "off" and desk.next_deadline() == 306
    desk.now = lambda: 306
    desk.tick()
    assert desk.next_deadline() is None


def test_idle_runtime_blocks_and_wakes_on_command(tmp_path):
    runtime = Runtime(tmp_path, factory=Mock())
    waits = Queue()
    ready = Event()
    runtime.on_ready = ready.set
    original = runtime.mailbox.get
    runtime.mailbox = Mock(wraps=runtime.mailbox)

    def get(timeout):
        waits.put(timeout)
        return original(timeout=timeout)

    runtime.mailbox.get.side_effect = get
    runtime.thread.start()
    try:
        assert waits.get(timeout=2) is None
        assert ready.is_set() and not runtime.read()["demo"]
        ready.clear()
        runtime.dispatch(dict(op="airdrop", mode="always"))
        assert ready.wait(2)
        assert runtime.read()["airdrop_mode"] == "always"
    finally:
        runtime.stop()
    assert not runtime.thread.is_alive()


def test_network_keys_are_scoped_to_security_profile_and_scan():
    session = wifi.Session(True, None)
    home = wifi.Network("Home", "open", 70)
    other = wifi.Network("Home", "wpa2-psk", 40, True, "Private")
    changed = wifi.Network("Home", "wpa2-psk", 91, True, "Private")
    different = wifi.Network("Home", "wpa2-psk", 92, True, "Work")

    def keys(rows, preserve):
        return [r["key"] for r in session._snapshot(None, rows, preserve, "scan")["networks"]]

    old = keys([home, other], False)
    assert keys([home, changed], True) == old[::-1]
    assert keys([different], True)[0] not in old
    assert set(old).isdisjoint(keys([home, other], False))
    with pytest.raises(wifi.WifiError):
        wifi.match([other, changed], other)
    with pytest.raises(wifi.WifiError):
        wifi.match([different], other)
    session.close()


def test_broadcast_cap_expires_untrusted_identities():
    nearby = Nearby()
    payload = bytes.fromhex("07 19 01 24 20 24 90 46 00") + bytes(18)
    for i in range(40):
        nearby.observe((1 << 46) + i, True, payload, 0)
    assert len(nearby.devices(1)) == 32
    old = nearby.devices(1)[0]["key"]
    nearby.observe(1 << 46, True, payload, 45)
    assert len(nearby.devices(45)) == 1
    assert nearby.devices(45)[0]["key"] != old
    assert nearby.view(45, old)["source"] == "none"
