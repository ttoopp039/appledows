"""Deterministic Wi-Fi timing and page interaction without hardware."""
import os
from contextlib import contextmanager
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from frontend.networks import Networks
from poddesk import wifi, wlan, radio
from poddesk.core import Desk


class Clock:
    elapsed = 0

    def wait(self, delay):
        self.elapsed += delay
        return False

    def is_set(self):
        return False


def test_windows_first_result_before_scan_finishes(monkeypatch):
    provider = object.__new__(wlan.Windows)
    provider.guid = wlan.GUID()
    provider.manage = provider.power = True
    provider.profiles = {}
    provider._profiles = Mock()
    provider._power = Mock()
    clock = Clock()
    seen = []

    def read(*args):
        rows = [wifi.Network("Weak", "open", 25)]
        if clock.elapsed >= .25:
            rows.append(wifi.Network("Strong", "open", 90))
        return None, rows

    provider._list = read

    @contextmanager
    def client():
        yield Mock(WlanScan=lambda *a: 0), 1

    monkeypatch.setattr(wlan, "client", client)
    monkeypatch.setattr(wifi, "select_provider", lambda: provider)
    session = wifi.Session(False, lambda result: seen.append((clock.elapsed, result)))
    session.stop = clock
    session._execute("scan", None, "")
    visible = [(t, row) for t, row in seen if row["networks"]]
    assert visible[0][0] < .25
    assert visible[0][1]["busy"] == "scan"
    assert [n["name"] for n in visible[-1][1]["networks"]] == ["Strong", "Weak"]
    assert not visible[-1][1]["busy"]


def test_concurrent_live_and_cancel(monkeypatch):
    clock = Clock()
    seen = []
    @contextmanager
    def pipe(pid=None):
        nets = [dict(ssid="West", security="open", dbm=-78)]
        if clock.elapsed >= .2:
            nets.append(dict(ssid="East", security="open", dbm=-54))
        yield 1, 10, dict(mode="concurrent", radio="on", stationEnabled=True,
                          scanning=clock.elapsed < 1.5, networks=nets)

    monkeypatch.setattr(radio, "service_pipe", pipe)
    session = wifi.Session(False, lambda result: seen.append((clock.elapsed, result)))
    session.stop = clock
    session._execute("scan", None, "")
    assert seen[0][0] < .2
    assert seen[1][0] < .6 and seen[1][1]["busy"] == "scan"
    assert [n["name"] for n in seen[1][1]["networks"]] == ["East", "West"]
    assert not seen[-1][1]["busy"]


def test_power_can_preempt_read_and_ignore_late_scan(tmp_path, monkeypatch):
    operations, events = [], []
    monkeypatch.setattr(wifi.Session, "start", lambda self, *args: operations.append((self, *args)))
    model = Desk(tmp_path, lambda *e: events.append(e))
    model.dispatch(dict(op="wifi", action="scan"))
    scan = operations[0][0]
    model.dispatch(dict(op="wifi", action="power", enabled=False))
    assert [op[1] for op in operations] == ["scan", "power"]
    assert scan.stop.is_set()
    operations[1][0].emit(wifi.empty() | dict(power=False))
    scan.emit(wifi.empty() | dict(power=True))
    for event in events:
        model.receive(*event)
    assert model.wifi["power"] is False
    model.close()


def test_rows_update_in_place_and_switch_works_while_scanning():
    app = QApplication.instance() or QApplication([])
    commands = []
    page = Networks(32, lambda op, **kw: commands.append(dict(op=op, **kw)))
    page.show()
    first = wifi.Network("West", "open", 11).public("one")
    second = wifi.Network("East", "open", 89).public("two")
    state = wifi.empty() | dict(power=True, manage=True, busy="scan", networks=[first])
    page.sync(state)
    row = page.rows["one"]
    page.sync(state | dict(networks=[second, first]))
    app.processEvents()
    assert page.rows["one"] is row
    assert page.other_list.itemAt(0).widget() is page.rows["two"]
    page.power.click()
    assert commands == [dict(op="wifi", action="power", enabled=False)]
    page.close()



def test_prefetch_only_when_idle_and_empty(monkeypatch):
    state = dict(mode="concurrent", radio="on", stationEnabled=True, wifi="", scanning=False, networks=[])
    writes = []

    @contextmanager
    def pipe():
        yield 4, 10, state

    monkeypatch.setattr(radio, "service_pipe", pipe)
    monkeypatch.setattr(radio, "write_frame", lambda _, data: writes.append(data))
    cancel = wifi.threading.Event()
    for field, value in (("stationEnabled", False), ("wifi", "connected"), ("wifi", "connecting"),
                         ("scanning", True), ("networks", [{}]), ("radio", "off"), ("modeChanging", True)):
        original = state.get(field)
        state[field] = value
        wifi._warm_cache(cancel)
        if original is None:
            del state[field]
        else:
            state[field] = original
    assert not writes
    wifi._warm_cache(cancel)
    cancel.set()
    wifi._warm_cache(cancel)
    assert writes == [b'{"do":"wifi-scan"}\n']


def test_manual_scan_supersedes_warmup(tmp_path, monkeypatch):
    warm = Mock()
    monkeypatch.setattr(wifi, "warm_cache", warm)
    monkeypatch.setattr(wifi.Session, "start", lambda *_: None)
    model = Desk(tmp_path, lambda *_: None)
    model.dispatch(dict(op="wifi", action="warmup"))
    model.dispatch(dict(op="wifi", action="scan"))
    warm.return_value.set.assert_called_once_with()
    assert model.wifi["busy"] == "scan"
    model.close()
