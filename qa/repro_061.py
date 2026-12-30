"""Opt-in regression checks. No device, service or system setting is accessed."""
import os
from copy import deepcopy

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QPushButton

from frontend.desktop import MainWindow
from poddesk import wifi, wlan
from poddesk.core import Desk
from poddesk.drop import Drop
from poddesk.ear import Ear, windows
from poddesk.ear.protocol import external


@pytest.fixture
def ui(tmp_path):
    app = QApplication.instance() or QApplication([])
    calls = []
    model = Desk(tmp_path, lambda *_: None)
    w = MainWindow(calls.append)
    w.poll.stop()
    w.show()
    w.render(model.view())
    app.processEvents()
    try:
        yield w, calls
    finally:
        if modal := app.activeModalWidget():
            modal.reject()
        w.close()
        w.deleteLater()
        model.close()
        app.processEvents()


@pytest.mark.parametrize("interrupt_status", [False, True])
@pytest.mark.parametrize("action", ["power", "connect"])
def test_preempt_reads(tmp_path, monkeypatch, interrupt_status, action):
    # Pause the reads after the first completed scan but before their first result.
    events = []
    model = Desk(tmp_path, lambda *args: events.append(args))
    monkeypatch.setattr(wifi, "select_provider", wifi.Demo)

    def start(self, op, key, value):
        if op not in ("scan", "status") or not model.wifi["source"]:
            self._execute(op, key, value)

    def send(op, **params):
        model.dispatch(dict(op="wifi", action=op, **params))
        while events:
            model.receive(*events.pop(0))

    monkeypatch.setattr(wifi.Session, "start", start)
    try:
        send("scan")
        target = next(n for n in model.wifi["networks"] if n["open"])
        if interrupt_status:
            send("status")
            assert model.wifi["busy"] == "status"
        send("scan")
        assert model.wifi["busy"] == "scan"
        if action == "power":
            send("power", enabled=False)
            assert model.wifi["power"] is False, model.wifi["issue"]
        else:
            send("connect", key=target["key"])
            assert model.wifi["current"] == target["name"], model.wifi["issue"]
    finally:
        model.close()


@pytest.mark.parametrize("open_quality", [25, 90])
def test_same_ssid(ui, open_quality):
    w, _ = ui
    w.navigate("wifi")
    rows = []
    for connected, quality in [(True, 50), (False, open_quality)]:
        row = wlan.Available()
        row.ssid.length = 4
        row.ssid.value[:4] = b"Home"
        row.bss = row.connectable = 1
        row.quality = quality
        if connected:
            row.flags, row.profile = 3, "Home"
            row.auth, row.secure, row.cipher = 7, 1, 4
        else:
            row.auth = 1
        rows.append(row)
    current, nets = wlan.networks(rows)
    session = wifi.Session(False, lambda *_: None)
    session.provider = wifi.Demo()
    session.provider.profiles = {"Home": True}
    try:
        w.wifi.sync(session._snapshot(current, nets, False, ""))
        w.wifi.rows[w.wifi.current].info.click()
        assert w.wifi.detail.security.text() == "WPA2"
        assert w.wifi.detail.signal.text() == "50%"
    finally:
        session.close()


def test_forget_needs_confirmation_from_editor(ui):
    w, calls = ui
    w.navigate("wifi")
    w.wifi.sync(wifi.empty() | dict(source="Windows WLAN", power=True, manage=True,
                                    profiles=[dict(key="saved", name="Home", auto=True)]))
    w.wifi.edit.click()
    dialog = QApplication.activeModalWidget()
    next(b for b in dialog.findChildren(QPushButton) if b.text() == "忘记").click()
    assert not any(c.get("action") == "forget" for c in calls), calls
    QApplication.activeModalWidget().reject()
    assert not any(c.get("action") == "forget" for c in calls)
    next(b for b in dialog.findChildren(QPushButton) if b.text() == "忘记").click()
    QApplication.activeModalWidget().accept()
    assert [c["key"] for c in calls if c.get("action") == "forget"] == ["saved"]


@pytest.mark.parametrize("show_busy", [True, False])
def test_reenter_wifi_after_success(ui, show_busy):
    w, calls = ui
    w.navigate("wifi")
    assert calls[-1]["action"] == "scan"
    if show_busy:
        w.render(w.state | {"wifi": wifi.empty() | {"busy": "scan"}})
    # Runtime.read returns only the latest snapshot, even for a fast scan.
    result = wifi.empty() | dict(source="Windows WLAN", power=True, manage=True,
                                 networks=[wifi.Network("Home", "open", 80).public("one")])
    w.render(w.state | {"wifi": result})
    w.navigate("send")
    w.navigate("wifi")
    assert calls[-1]["action"] == "status"


@pytest.mark.parametrize("local", [False, True])
def test_airdrop_initializing_without_targets(ui, local):
    w, _ = ui
    view = deepcopy(w.state)
    view["radios"]["airdrop"].update(enabled=True, detail="正在启动", preparing=True)
    view["radios"]["localsend"].update(enabled=local, detail="正在发现设备")
    w.render(view)
    assert w.airdrop.devices.preparing, w.airdrop.off.text()
    assert w.airdrop.off.isHidden()


@pytest.mark.parametrize("early_failure", [False, True])
def test_airdrop_reports_receiving_failure(monkeypatch, tmp_path, early_failure):
    events = []
    monkeypatch.setattr(Drop, "start", lambda self: None)
    model = Desk(tmp_path, lambda *args: events.append(args), factory=Drop, clock=lambda: 0)
    try:
        model.dispatch(dict(op="airdrop", mode="always", allow_wake=True))
        worker = model.players["airdrop"]
        worker._frame(dict(event="ready", ask=True))
        if early_failure:
            worker._frame(dict(event="receiving", on=False))
        worker._frame(dict(event="link", up=True))
        worker._frame(dict(event="receiving", on=False))
        while events:
            model.receive(*events.pop(0))
        model.now = lambda: 3600
        model.tick()
        status = model.view()["radios"]["airdrop"]
        assert not status.get("preparing") and "未就绪" in status["detail"], status
    finally:
        model.close()


def test_search_shows_why_another_client_prevents_attachment(ui, monkeypatch):
    w, calls = ui
    w.navigate("pods")
    monkeypatch.setattr(windows, "devices", lambda: {7: windows.Device("Pair B", False, True, 0x2024)})
    monkeypatch.setattr(windows, "service_pid", lambda: None)
    monkeypatch.setattr(windows, "external_state",
                        lambda: external(dict(version=1, connected=True, name="Pair A")))
    ear = Ear(lambda _: None)
    ear._refresh()
    ear._publish(1)
    view = deepcopy(w.state)
    view["radios"]["ear"]["enabled"] = True
    view["pods"].update(ear._previous)
    w.render(view)
    w.pods.actions["搜索耳机"].click()
    key = ear._previous["devices"][0]["key"]
    w.pods.finder.bubbles[key].click()
    assert calls[-1] == {"op": "attach", "device": key}
    # Mirror the worker's exception-to-snapshot path without starting its thread.
    with pytest.raises(ValueError, match="退出其他耳机控制端") as exc:
        ear._act(("attach", key))
    ear._warning = str(exc.value)
    ear._publish(2)
    w.render(view | {"pods": view["pods"] | ear._previous})
    assert any(label.isVisible() and "退出其他耳机控制端" in label.text()
               for label in (w.pods.finder.hint, w.pods.info, w.notice)), w.pods.finder.hint.text()
