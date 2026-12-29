"""Simulated WinRT radios only. No calls to the machine's radio controls."""
import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from winrt.windows.devices.radios import RadioAccessStatus as Access, RadioKind as Kind, RadioState as State

from poddesk.ear import Ear, windows


def fake_radios(state):
    wifi = SimpleNamespace(kind=Kind.WI_FI, state=State.OFF, set_state_async=AsyncMock())
    bt = SimpleNamespace(kind=Kind.BLUETOOTH, state=state, set_state_async=AsyncMock(return_value=Access.ALLOWED))
    api = SimpleNamespace(get_radios_async=AsyncMock(return_value=[wifi, bt]),
                          request_access_async=AsyncMock(return_value=Access.ALLOWED))
    return api, bt, wifi


def test_waits_for_actual_bluetooth_state_and_never_touches_wifi():
    api, bt, wifi = fake_radios(State.OFF)
    actions = []

    async def delayed_on(value):
        assert value == State.ON
        actions.append("request")
        asyncio.get_running_loop().call_soon(setattr, bt, "state", State.ON)
        return Access.ALLOWED

    bt.set_state_async.side_effect = delayed_on
    error = asyncio.run(windows._power_on(api, threading.Event(), lambda: actions.append("opening")))
    assert not error and bt.state == State.ON and actions == ["opening", "request"]
    wifi.set_state_async.assert_not_awaited()


def test_accepted_request_without_state_change_times_out():
    api, bt, _ = fake_radios(State.OFF)
    with pytest.raises(TimeoutError):
        asyncio.run(asyncio.wait_for(windows._power_on(api, threading.Event(), lambda: None), .05))
    bt.set_state_async.assert_awaited_once_with(State.ON)


@pytest.mark.parametrize("state", [State.ON, State.DISABLED, State.UNKNOWN, None])
def test_only_off_can_request_bluetooth_access(state):
    api, bt, wifi = fake_radios(state)
    if state is None:
        api.get_radios_async.return_value = [wifi]
    result = asyncio.run(windows._power_on(api, threading.Event(), lambda: pytest.fail("unexpected switch")))
    assert bool(result) == (state != State.ON)
    api.request_access_async.assert_not_awaited()
    bt.set_state_async.assert_not_awaited()
    wifi.set_state_async.assert_not_awaited()


@pytest.mark.parametrize("denied_at", ["permission", "switch", "cancel"])
def test_denied_or_cancelled_does_not_claim_success(denied_at):
    api, bt, _ = fake_radios(State.OFF)
    stop = threading.Event()
    if denied_at == "permission":
        api.request_access_async.return_value = Access.DENIED_BY_USER
    elif denied_at == "switch":
        bt.set_state_async.return_value = Access.DENIED_BY_SYSTEM
    else:
        api.request_access_async.side_effect = lambda: stop.set() or Access.ALLOWED
    result = asyncio.run(windows._power_on(api, stop, lambda: None))
    if denied_at != "cancel":
        assert "蓝牙不可用" in result
    assert bt.set_state_async.await_count == int(denied_at == "switch")


def test_power_failure_then_manual_recovery_and_delayed_watcher(monkeypatch):
    events = []
    ear = Ear(events.append)
    requests = []
    reads = []

    def power(stop, opening):
        reads.append(True)
        if opening:
            requests.append(True)
            opening()
        return "蓝牙不可用，系统拒绝" if len(reads) < 3 else ""

    class Watcher:
        ready = False

        def __init__(self, submit):
            assert len(reads) == 3

        def active(self):
            return self.ready

        def close(self):
            pytest.fail("watcher was closed before it could start")

    monkeypatch.setattr(windows, "ensure_bluetooth", power)
    monkeypatch.setattr(windows, "Watcher", Watcher)
    ear._watch(0)
    ear._publish(0)
    assert events[0]["detail"] == "正在打开系统蓝牙…"
    assert "蓝牙不可用" in ear._status and "系统拒绝" in ear._previous["issue"]
    ear._watch(ear._next_scan)
    ear._watch(ear._next_scan)
    earliest = ear._ble_deadline - 1
    ear._watch(earliest)
    ear._publish(earliest)
    assert ear._previous["link"] == "starting" and "不可用" not in ear._status
    ear._ble.ready = True
    ear._watch(earliest + .1)
    ear._publish(earliest + .1)
    assert "监听" in ear._status and len(requests) == 1
