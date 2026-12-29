"""No live SSIDs, password store, radio service, or WLAN changes in these tests."""
from contextlib import contextmanager
import ctypes as c
import json
from xml.etree import ElementTree

import pytest

from poddesk import wifi, wlan, radio
from poddesk.core import Desk


def state(**changes):
    return dict(mode="concurrent", radio="on", wifi="", ssid="", scanning=False, networks=[
        dict(ssid="测试", security="wpa2-psk", dbm=-61, saved=False),
        dict(ssid="Other", security="open", dbm=-72, saved=False),
        dict(ssid="Library", security="wpa2/3-psk", dbm=-50, saved=True),
    ]) | changes


class Clock:
    def wait(self, duration):
        return False

    def is_set(self):
        return False


@pytest.fixture
def service(monkeypatch):
    snapshots = []
    messages = []

    @contextmanager
    def pipe(expected=None):
        assert expected in (None, 17)
        yield 99, 17, snapshots.pop(0) if snapshots else state()

    def write(handle, data):
        assert handle == 99 and data.endswith(b"\n")
        messages.append(json.loads(data))
    monkeypatch.setattr(radio, "service_pipe", pipe)
    monkeypatch.setattr(radio, "write_frame", write)
    results = []
    session = wifi.Session(False, results.append)
    session.stop = Clock()
    session._execute("scan", None, "")
    assert messages.pop() == {"do": "wifi-scan"}
    return session, results, snapshots, messages


@pytest.mark.parametrize("name,secret", [("测试", "test&<only>"), ("Other", ""), ("Library", "")])
def test_selection_and_disconnect_are_confirmed_by_service(service, name, secret):
    session, results, snapshots, messages = service
    rows = results[-1]["networks"]
    assert [r["name"] for r in rows] == ["Library", "测试", "Other"]
    target = next(r for r in rows if r["name"] == name)
    snapshots.extend([state(), state(radio="starting"), state(wifi="joining", ssid=name),
                      state(wifi="connected", ssid=name)])
    session._execute("connect", target["key"], secret)
    assert results[-1]["current"] == name and not snapshots
    assert messages[-1]["do"] == "wifi-connect" and messages[-1]["ssid"] == name
    assert messages[-1].get("password", "") == secret
    if secret:
        assert secret not in repr(results) and secret not in repr(session.rows)
    snapshots.extend([state(wifi="connected", ssid=name), state(radio="starting"), state()])
    session._execute("disconnect", name, "")
    assert not results[-1]["current"] and messages[-1] == {"do": "wifi-disconnect"}


@pytest.mark.parametrize("case", ["stale", "downgrade", "mode", "wrong_current", "invalid_password", "unknown"])
def test_no_write_if_selection_is_unsafe(service, case):
    session, results, snapshots, messages = service
    key = results[-1]["networks"][1]["key"]
    if case == "stale":
        session._execute("scan", None, "")
        messages.clear()
    if case == "downgrade":
        snapshots.append(state(networks=[dict(ssid="测试", security="open")]))
    if case == "mode":
        snapshots.append(state(mode="dedicated"))
    if case == "wrong_current":
        snapshots.append(state(wifi="connected", ssid="Different"))
    session._execute("connect", "fake" if case == "unknown" else key,
                     "tiny" if case == "invalid_password" else "dummy_network_key")
    assert not messages and results[-1]["issue"] and not results[-1]["current"]


def test_timeout_does_not_claim_success_or_repeat_join(service):
    session, results, _, messages = service
    session._execute("connect", results[-1]["networks"][1]["key"], "dummy_network_key")
    assert len(messages) == 1 and not results[-1]["current"] and results[-1]["issue"]
    assert "dummy_network_key" not in repr(results)


def test_bad_names_and_unknown_security_are_not_joinable():
    _, rows = wifi.service_networks(state(networks=[
        dict(ssid=ssid, security="unknown") for ssid in ["", "a\nb", "a\0", "\u202ec", "长"*12, "normal"]]))
    assert len(rows) == 1 and not rows[0].public("k")["supported"]


def test_native_list_and_in_memory_profile():
    assert c.sizeof(wlan.Available) == 628
    row = wlan.Available()
    row.flags, row.profile = 3, "profile"
    raw = "A&B".encode()
    row.ssid.length = len(raw)
    row.ssid.value[:len(raw)] = raw
    row.bss, row.auth, row.secure, row.cipher = 1, 7, 1, 4
    row.quality, row.connectable = 97, 1
    current, rows = wlan.networks([row])
    assert current == "A&B" and rows[0].saved and rows[0].quality == 97
    profile = wlan.temporary_profile(rows[0], "example&<test>")
    xml = ElementTree.fromstring(profile)
    assert xml.findtext("{*}name") == current
    assert xml.findtext(".//{*}keyMaterial") == "example&<test>"
    assert xml.findtext(".//{*}authentication") == "WPA2PSK"
    assert "sharedKey" not in wlan.temporary_profile(wifi.Network("guest", "open", 40), "")
    with pytest.raises(wifi.WifiError):
        wlan.check(5)


def test_demo_boundary_drops_old_wifi_result(tmp_path, monkeypatch):
    pending = []
    monkeypatch.setattr(wifi.Session, "start", lambda self, *args: pending.append(self.emit))
    events = []
    model = Desk(tmp_path, lambda *e: events.append(e))
    model.dispatch(dict(op="wifi", action="scan"))
    model.dispatch(dict(op="wifi", action="scan"))
    assert len(pending) == 1
    model.dispatch(dict(op="demo", enabled=True))
    pending[0](dict(current="late"))
    for event in events:
        model.receive(*event)
    assert model.wifi == wifi.empty()
    model.close()


@pytest.mark.parametrize("saved", [True, False])
def test_native_requests_are_bound_to_the_selected_adapter(monkeypatch, saved):
    row = wifi.Network("Office", "wpa2-psk", 95, saved, "existing" if saved else "")
    adapter = object.__new__(wlan.Windows)
    adapter.guid = wlan.GUID()
    snapshots = iter([(None, [row]), ("Office", [row]), ("Office", [row]), (None, [row])])
    adapter._list = lambda *_: next(snapshots)
    actions = []

    class Api:
        def WlanConnect(self, handle, guid, args, unused):
            assert c.addressof(guid._obj) == c.addressof(adapter.guid)
            params = args._obj
            assert params.mode == (0 if saved else 1)
            assert (params.profile == "existing") if saved else ("WLANProfile" in params.profile)
            actions.append("join")
            return 0

        def WlanDisconnect(self, handle, guid, unused):
            assert c.addressof(guid._obj) == c.addressof(adapter.guid)
            actions.append("leave")
            return 0

    @contextmanager
    def fake_client():
        yield Api(), 5
    monkeypatch.setattr(wlan, "client", fake_client)
    assert adapter.run("connect", row, "" if saved else "dummy_pass", None, Clock())[0] == "Office"
    assert adapter.run("disconnect", None, "", "Office", Clock())[0] is None
    assert actions == ["join", "leave"]
