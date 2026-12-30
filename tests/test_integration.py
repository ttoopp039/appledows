"""Exercise the production widgets, queue and controller with isolated devices."""
import os
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton

import main
from frontend.desktop import MainWindow
from poddesk import audio, wifi, wlan
from poddesk.core import Desk, empty_pods
from poddesk.drop import Drop
from poddesk.runtime import Runtime


class Worker:
    def __init__(self, module, folder, emit):
        self.emit, self.sent, self.answers = emit, [], []

    def start(self, **kwargs):
        self.standby = kwargs.get("standby", False)

    def close(self):
        pass

    def send(self, job, target, paths):
        if target == "denied":
            raise ValueError("已离线")
        self.sent.append((job, target, paths))

    def answer(self, *args):
        self.answers.append(args)


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def model(tmp_path):
    queue = []
    d = Desk(tmp_path, lambda *e: queue.append(e), factory=Worker)
    d.restore_history(tmp_path / "history.json")

    def step():
        d.tick()
        while queue:
            d.receive(*queue.pop(0))
        return d.view()
    d.step = step
    yield d
    d.close()


@pytest.mark.parametrize("minutes", range(5, 31, 5))
def test_duration_clicks_and_expiry(app, model, minutes):
    now = [0]
    model.now = lambda: now[0]
    w = MainWindow(model.dispatch)
    w.show()
    w.render(model.step())
    app.processEvents()
    c = w.airdrop.controls
    assert not c.power.isChecked() and not w.airdrop.devices.devices
    c.minutes.setValue(minutes // 5)
    c.minutes.activated.emit()
    w.render(model.step())
    assert c.power.isChecked() and model.airdrop_seconds == minutes * 60
    assert not c.timer.isActive()
    w.navigate("history")
    now[0] += minutes * 60
    w.render(model.step())
    assert not c.power.isChecked()
    c.always.click()
    w.render(model.step())
    assert model.airdrop_mode == "always" and c.power.isChecked()
    w.close()


def test_same_name_independent_tasks_direct_drop_and_history(app, model, tmp_path):
    w = MainWindow(model.dispatch)
    w.show()
    w.render(model.step())
    w.airdrop.controls.always.click()
    drop = model.players["airdrop"]
    for key in ("one", "two", "denied"):
        drop.emit(dict(event="peer", key=key, name="同名设备", kind="phone"))
    queued, direct = tmp_path / "queued", tmp_path / "direct"
    for path in (queued, direct):
        path.write_bytes(b"fixture")
    w.airdrop.files.add_paths([queued])
    w.render(model.step())
    field = w.airdrop.devices
    for device in field.devices:
        device.click()
    field.direct_send.emit(field.devices[1], (direct,))
    w.render(model.step())
    assert drop.sent[0][1:] == ("two", [str(direct)])
    assert len(field.selected) == 3 and w.airdrop.files.paths == [queued]
    drop.emit(dict(event="job", key=drop.sent[0][0], phase="sent"))
    w.render(model.step())
    w.airdrop.files.review.click()
    w.render(model.step())
    assert len(drop.sent) == 3 and len(model.leases) == 2 and not model.files
    assert all(args[2] == [str(queued)] for args in drop.sent[1:])
    drop.emit(dict(event="job", key=drop.sent[1][0], phase="sending", done=2, total=4))
    drop.emit(dict(event="job", key=drop.sent[2][0], phase="unconfirmed"))
    w.render(model.step())
    assert field.devices[0].fraction == .5 and len(model.leases) == 1
    drop.emit(dict(event="gone", key="two"))
    drop.emit(dict(event="job", key=drop.sent[1][0], phase="sent"))
    drop.emit(dict(event="offer", key="rx", name="发送方", summary="文件"))
    w.render(model.step())
    assert len(field.devices) == 2
    next(b for b in w.airdrop.files.inbox.findChildren(QPushButton) if b.text() == "接收").click()
    assert drop.answers == [("rx", True)]
    drop.emit(dict(event="job", key="rx", phase="stored", paths=[str(direct)]))
    w.render(model.step())
    w.navigate("history")
    assert not model.leases
    restored = Desk(tmp_path, None, factory=Worker)
    restored.restore_history(model.history)
    jobs = restored.view()["jobs"]
    assert jobs[0]["incoming"] and jobs[0]["paths"] == [str(direct)]
    assert [j["phase"] for j in jobs] == ["stored", "failed", "unconfirmed", "sent", "sent"]
    assert not any("target" in j or "_raw" in j for j in jobs)
    w.close()


def test_store_rejects_outside_root_and_missing_names(tmp_path):
    emit = []
    root = tmp_path / "inbox"
    root.mkdir()
    outside = tmp_path / "other"
    outside.touch()
    worker = Drop("airdrop", str(root), emit.append)
    worker._receiving["ask"] = "job"
    worker._frame(dict(event="stored", id="ask", names=["../other", "absent", str(outside)]))
    assert emit[0]["phase"] == "stored" and emit[0]["paths"] == []


def test_threaded_runtime_roundtrip_and_recovery(app, tmp_path):
    runtime = Runtime(tmp_path, factory=Worker)
    w = MainWindow(runtime.dispatch)
    runtime.dispatch(dict(op="demo", enabled=True))
    runtime.thread.start()
    w.show()

    def wait_for(predicate):
        for _ in range(140):
            if view := runtime.read():
                w.render(view)
            if w.state and predicate():
                return
            QTest.qWait(20)
        pytest.fail("no matching snapshot")

    try:
        wait_for(lambda: len(w.airdrop.devices.devices) == 2)
        w.navigate("pods")
        wait_for(lambda: w.pods.volume.value() == 44 and w.pods.volume.isEnabled())
        w.pods.modes.buttons.button(0).click()
        assert w.pods.modes.buttons.checkedId() == 0
        wait_for(lambda: w.pods.p.get("pending") == "transparency")
        assert w.pods.modes.buttons.checkedId() == 0
        wait_for(lambda: w.pods.p["reported"] == "transparency" and not w.pods.p["pending"])
        w.pods.volume.setValue(32)
        wait_for(lambda: w.state["audio"]["volume"] == 32)
        w.navigate("wifi")
        wait_for(lambda: len(w.wifi.rows) == 5)
        target = next(k for k, n in w.wifi.items.items() if not n["saved"] and n["password"])
        name = w.wifi.items[target]["name"]
        w.wifi.rows[target].join.click()
        dialog = QApplication.activeModalWidget()
        entry = dialog.findChild(QLineEdit)
        assert entry.echoMode() == QLineEdit.Password
        entry.setText("isolated-fixture")
        dialog.findChild(QPushButton, "action").click()
        wait_for(lambda: w.state["wifi"]["current"] == name)
        assert "isolated-fixture" not in repr(w.state)
        w.wifi.power.click()
        wait_for(lambda: w.state["wifi"]["power"] is False)
        w.wifi.power.click()
        wait_for(lambda: w.state["wifi"]["power"] is True)
        runtime.dispatch(dict(op="scenario", name="offline"))
        wait_for(lambda: not w.airdrop.devices.devices and not w.pods.p["cells"])
        assert not w.pods.modes.buttons.checkedButton()
        runtime.dispatch(dict(op="scenario", name="readonly"))
        wait_for(lambda: w.pods.p["link"] == "linked")
        assert w.pods.cells["左耳"].level == 0 and w.pods.cells["右耳"].level is None
        assert not w.pods.modes.buttons.button(0).isEnabled()
    finally:
        w.close()
        runtime.stop()
    assert not runtime.thread.is_alive()


def test_normal_start_tray_restore_and_exit(app, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "QStandardPaths", Mock())
    main.QStandardPaths.writableLocation.return_value = str(tmp_path)
    monkeypatch.setattr(main, "Runtime", lambda folder, **opts: Runtime(folder, factory=Worker, **opts))
    warmup = Mock()
    monkeypatch.setattr(wifi, "warm_cache", warmup)
    monkeypatch.setattr(main, "QSystemTrayIcon", Mock())
    monkeypatch.setattr(main, "set_taskbar_icon", lambda w: None)
    args = SimpleNamespace(screenshot=None, demo=False, scenario=None, page="send")
    desktop = main.Desktop(app, args)
    try:
        for _ in range(60):
            QTest.qWait(15)
            if desktop.latest:
                break
        assert desktop.runtime.model.players["ear"].standby
        assert not desktop.latest["demo"] and not desktop.latest["targets"]
        assert not desktop.widget.wifi.rows and not desktop.widget.airdrop.files.paths
        desktop.widget.close()
        assert not desktop.widget.isVisible()
        desktop.restore()
        assert desktop.widget.isVisible()
        desktop.closing = True
        desktop.widget.close()
    finally:
        desktop.stop()
    desktop.tray.hide.assert_called_once()
    warmup.assert_called_once_with()
    warmup.return_value.set.assert_called_once_with()
    assert not desktop.runtime.thread.is_alive()


def test_mode_accepts_latest_click_before_ack(app, model):
    calls = []
    w = MainWindow(calls.append)
    view = model.view()
    pods = dict(view["pods"], link="ready", source="aap", epoch="session",
                reported="anc", allowed=["anc", "transparency", "adaptive"])
    w.render(view | {"pods": pods})
    group = w.pods.modes.buttons
    group.button(0).click()
    group.button(1).click()
    assert group.checkedId() == 1
    w.render(view | {"pods": dict(pods, pending="transparency", allowed=[])})
    group.button(2).click()
    assert group.checkedId() == 2
    assert [c["mode"] for c in calls if c["op"] == "mode"] == ["transparency"]
    result = view | {"pods": dict(pods, reported="transparency")}
    w.render(result)
    w.render(result)
    assert group.checkedId() == 2
    assert [c["mode"] for c in calls if c["op"] == "mode"] == ["transparency", "anc"]
    w.close()


@pytest.mark.parametrize("pending", [False, True])
def test_mode_rolls_back_on_failure(app, model, pending):
    calls = []
    w = MainWindow(calls.append)
    view = model.view()
    pods = dict(view["pods"], link="ready", source="aap", epoch="session",
                reported="anc", allowed=["anc", "transparency"])
    w.render(view | {"pods": pods})
    group = w.pods.modes.buttons
    group.button(0).click()
    assert calls[-1]["mode"] == "transparency"
    w.render(view | {"pods": pods})
    assert group.checkedId() == 0
    if pending:
        w.render(view | {"pods": dict(pods, pending="transparency", allowed=[])})
        assert group.checkedId() == 0
    w.render(view | {"pods": dict(pods, issue="发送失败")})
    assert group.checkedId() == 2 and group.button(0).isEnabled()
    w.close()


def test_paired_reconnect_unknown_and_stale(app, model):
    cmd = []
    w = MainWindow(cmd.append)
    w.show()
    v = model.view()
    v["pods"].update(name="测试耳机", link="ready", source="aap", epoch="session", model="Pro",
                     cells=[dict(part="left", pct=0, charging=True, stale=True)],
                     devices=[dict(key="k", selected=True, connected=True, kind="paired", model="Pro", name="测试耳机")])
    w.render(v)
    assert w.page == "pods" and w.pods.cells["左耳"].level is None
    w.navigate("settings")
    w.render(v)
    assert w.page == "settings"
    w.render(model.view())
    w.render(v)
    assert w.page == "pods"
    w.close()


@pytest.mark.parametrize("action,enabled", [("power", False), ("auto", True), ("forget", None)])
def test_concurrent_management_must_be_confirmed(monkeypatch, action, enabled):
    initial = dict(radio="on", mode="concurrent", stationEnabled=True, networks=[],
                   known=[dict(ssid="Demo", auto=False)], scanning=False)
    changed = initial | (dict(stationEnabled=False) if action == "power" else
                         dict(known=[] if action == "forget" else [dict(ssid="Demo", auto=True)]))
    messages = []

    @contextmanager
    def pipe(pid=None):
        yield 1, 4, changed if messages else initial
    monkeypatch.setattr(wifi.radio, "service_pipe", pipe)
    monkeypatch.setattr(wifi.radio, "write_frame", lambda h, data: messages.append(data))
    results = []
    session = wifi.Session(False, results.append)
    session.stop = Mock(is_set=lambda: False, wait=lambda n: False)
    session._execute("status", None, None)
    session._execute(action, results[0]["profiles"][0]["key"], enabled)
    assert len(messages) == 1 and not results[-1]["issue"]
    assert results[-1]["power"] == changed["stationEnabled"]
    assert [p["auto"] for p in results[-1]["profiles"]] == [p["auto"] for p in changed["known"]]


def test_audio_failure_is_not_success(monkeypatch):
    results = []
    monkeypatch.setattr(audio, "read_audio", Mock(side_effect=OSError))
    session = audio.Session(False, results.append)
    session.submit(dict(action="volume", key="stale", value=22))
    for _ in range(100):
        if results:
            break
        session.stopped.wait(.01)
    session.close()
    assert results[0]["volume"] is None and results[0]["issue"]


def test_invalid_history_is_preserved(model):
    path = model.history
    path.write_text("{broken", encoding="utf-8")
    model.restore_history(path)
    assert model.history is None and model.notice and path.read_bytes() == b"{broken"


def test_windows_power_round_trip_with_mock_phy(monkeypatch):
    native = object.__new__(wlan.Windows)
    native.guid = wlan.GUID()
    state = wlan.Phy(0, 1, 1)
    monkeypatch.setattr(wlan, "radio_states", lambda *args: [state])
    api = Mock()

    def write(handle, guid, opcode, size, data, unused):
        assert opcode == 4 and guid._obj is native.guid
        state.software = data._obj.software
        return 0

    api.WlanSetInterface.side_effect = write
    stop = Mock(wait=lambda _: False, is_set=lambda: False)
    for on in (False, True):
        native._power(api, 1, on, stop)
        assert native.power is on
    state.hardware = 2
    with pytest.raises(wifi.WifiError):
        native._power(api, 1, True, stop)


def test_windows_profile_updates_preserve_protected_data(monkeypatch):
    native = object.__new__(wlan.Windows)
    native.guid = wlan.GUID()
    native.flags = {"Demo": (False, 2)}
    profiles = dict(native.flags)
    monkeypatch.setattr(wlan, "read_profiles", lambda *args: dict(profiles))
    xml = "<connectionMode>manual</connectionMode><protected>true</protected>"
    monkeypatch.setattr(wlan, "profile_xml", lambda *args: xml)
    api = Mock()

    def write(handle, guid, flags, profile, acl, overwrite, reserved, reason):
        assert flags == 2 and profile.value == xml.replace("manual", "auto")
        profiles["Demo"] = (True, 2)
        return 0

    api.WlanSetProfile.side_effect = write
    api.WlanDeleteProfile.side_effect = lambda *args: profiles.clear() or 0
    native._manage(api, 1, "auto", "Demo", True)
    assert native.profiles["Demo"]
    native._manage(api, 1, "forget", "Demo", None)
    assert not native.profiles


def test_missing_engine_can_be_retried(app, model):
    class Missing(Worker):
        def start(self):
            raise ValueError("引擎缺失")

    model.factory = Missing
    w = MainWindow(model.dispatch)
    w.show()
    w.render(model.step())
    w.airdrop.controls.power.click()
    w.render(model.step())
    assert not w.airdrop.controls.power.isChecked() and "缺失" in w.notice.text()
    model.factory = Worker
    w.airdrop.controls.power.click()
    w.render(model.step())
    assert w.airdrop.controls.power.isChecked()
    w.close()
