"""Integration tests for connection state, discovery animations and empty pages."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton

from frontend import airdrop, discovery, transfers
from frontend.desktop import MainWindow
from poddesk.core import Desk
from poddesk.drop import Drop
from poddesk.wifi import Network


@pytest.fixture
def screen(tmp_path):
    app = QApplication.instance() or QApplication([])
    actions = []
    desk = Desk(tmp_path, lambda *_: None)
    view = desk.view()
    window = MainWindow(actions.append)
    window.show()
    window.render(view)
    window.navigate("pods")
    app.processEvents()
    yield window, view, actions
    window.close()
    desk.close()
    window.deleteLater()
    app.processEvents()


def test_broadcast_stays_in_search_and_only_paired_ears_attach(screen):
    w, view, calls = screen
    f = w.pods.finder
    assert f.isVisible() and not w.pods.volume.isVisible()
    f.scan.click()
    assert calls[-1] == {"op": "ear_search"}
    p = view["pods"]
    p.update(source="ble", link="nearby", searching=True, devices=[
        dict(kind="broadcast", key="a", name="AirPods Pro"),
        dict(kind="paired", key="b", name="AirPods Pro"),
        dict(kind="found", key="c", name="其他耳机"),
        dict(kind="paired", key="d", name="键盘", audio=False)])
    view["radios"]["ear"]["enabled"] = True
    w.pods.sync(view)
    assert not f.scan.isEnabled() and set(f.bubbles) == {"a", "b", "c"}
    p["searching"] = False
    w.pods.sync(view)
    assert f.isVisible() and f.scan.isEnabled()
    f.bubbles["a"].click()
    assert calls[-1] == dict(op="ear_select", device="a")
    f.bubbles["c"].click()
    assert calls[-1] == dict(op="bluetooth_settings")
    f.bubbles["b"].click()
    assert calls[-1] == dict(op="attach", device="b")
    p["devices"] = p["devices"][1:]
    w.pods.sync(view)
    assert "a" not in f.bubbles


def test_channel_loss_returns_to_pairing_until_new_report(screen):
    w, view, _ = screen
    page = w.pods
    p = view["pods"]
    p.update(source="aap", link="ready", epoch="one", name="AirPods Pro", model="AirPods Pro")
    page.sync(view)
    assert page.panel.isVisible()
    p.update(source="windows", link="linked", epoch="", issue="耳机通道已关闭，请重新连接",
             devices=[dict(key="a", name="AirPods Pro", kind="paired", selected=True,
                           connected=True, control=True, active=False)])
    page.sync(view)
    assert page.finder.hero.isVisible() and not page.panel.isVisible()
    assert not page.finder.back.isVisible()
    p.update(source="aap", link="syncing", epoch="two", issue="")
    page.sync(view)
    assert page.finder.isVisible()
    p.update(link="ready")
    page.sync(view)
    assert page.panel.isVisible()


def test_ear_detection_follows_live_session(screen):
    w, view, calls = screen
    page = w.pods
    p = view["pods"]
    p.update(source="aap", link="ready", epoch="one", name="耳机", in_ear=[True, False])
    page.sync(view)
    assert page.panel.isVisible() and not page.finder.isVisible()
    assert list(page.actions) == ["音频与路径", "入耳检测", "音频流转", "搜索耳机"]
    assert page.ear_state.text() == "左耳 · 右耳"
    page.actions["入耳检测"].click()
    assert "右耳未入耳" in page.reading.text()
    page.pause.click()
    assert calls[-1] == dict(op="media", epoch="one", enabled=True)
    assert not page.pause.isChecked()
    p.update(in_ear=[True, True], media=True)
    page.sync(view)
    assert page.pause.isChecked() and "右耳已入耳" in page.reading.text()
    assert page.ear_state.text() == "左耳 · 右耳"
    p.update(epoch="two", media=False)
    page.sync(view)
    assert page.pause is None
    page.actions["搜索耳机"].click()
    assert page.finder.isVisible() and calls[-1] == dict(op="ear_search")
    page.finder.back.click()
    assert page.panel.isVisible()
    p.update(link="disconnected", epoch="")
    page.sync(view)
    assert page.finder.isVisible() and not page.finder.back.isVisible()


def test_ear_bursts_finish_in_place_and_reconnect_can_interrupt(screen, monkeypatch):
    w, view, _ = screen
    f = w.pods.finder
    p = view["pods"]
    p.update(link="paired", devices=[dict(key="a", kind="paired", name="耳机")])
    w.pods.sync(view)
    QApplication.processEvents()
    monkeypatch.setattr(airdrop, "motion_enabled", lambda: True)
    monkeypatch.setattr(discovery, "motion_enabled", lambda: True)
    p.update(devices=[])
    w.pods.sync(view)
    burst, = f.effects
    burst.animation.setCurrentTime(burst.animation.duration())
    QApplication.processEvents()
    title_pos = f.title.pos()
    p.update(link="ready", source="aap", epoch="one")
    w.pods.sync(view)
    burst, = f.effects
    burst.animation.setCurrentTime(160)
    QApplication.processEvents()
    assert f.title.pos() == title_pos and 0 < f.title.graphicsEffect().opacity() < 1
    p.update(link="disconnected", epoch="")
    w.pods.sync(view)
    assert not f.closing and not f.effects and f.hero.isVisible()
    assert f.title.graphicsEffect().opacity() == 1.


def test_empty_inbox_and_wireless_source(screen):
    w, view, _ = screen
    w.navigate("send")
    QApplication.processEvents()
    files = w.airdrop.files
    assert files.empty_inbox.isVisible() and not files.inbox.isVisible()
    for field in ("icon", "hint"):
        a, b = (getattr(prompt, field) for prompt in (files.empty_inbox, files.send_prompt))
        assert abs(a.mapTo(files, QPoint()).y() - b.mapTo(files, QPoint()).y()) <= 1
    view["offers"] = [dict(name="测试", protocol="airdrop", key="offer", summary="example.png")]
    files.sync(view)
    assert not files.empty_inbox.isVisible() and files.inbox.isVisible()
    files.sync(view | {"offers": []})
    assert files.empty_inbox.isVisible()
    w.navigate("wifi")
    network = view["wifi"] | dict(source="AirDrop 并发模式", power=True, manage=True)
    w.wifi.sync(network)
    QApplication.processEvents()
    source = w.wifi.source
    assert source.isVisible() and source.text() == network["source"] and not w.wifi.status.text()
    assert source.mapTo(w, QPoint()).y() < w.wifi.power.mapTo(w, QPoint()).y()
    w.wifi.sync(network | {"issue": "连接失败"})
    assert w.wifi.status.text() == "连接失败" and source.text() == network["source"]


def test_wifi_detail_tracks_network_and_profile_across_refreshes(screen):
    w, view, calls = screen
    w.navigate("wifi")
    page, detail = w.wifi, w.wifi.detail
    net = Network("工作室", "wpa2-psk", 87, True, "工作室 2").public("first")
    profile = dict(name="工作室 2", key="saved", auto=True)
    state = view["wifi"] | dict(source="Windows", power=True, manage=True, current="工作室",
                                networks=[net], profiles=[profile])
    page.sync(state)
    page.rows["first"].info.click()
    QApplication.processEvents()
    assert w.page == "wifi" and detail.isVisible() and not page.isVisible()
    assert detail.name.text() == "工作室" and detail.status.text() == "已连接"
    assert detail.signal.text() == "87%" and not detail.password.isVisible()
    assert detail.auto.isChecked() and detail.forget.isVisible()
    detail.auto.click()
    assert calls[-1] == dict(op="wifi", action="auto", key="saved", enabled=False)
    assert detail.auto.isChecked()
    page.sync(state | dict(busy="auto"))
    assert not detail.connection.isEnabled() and detail.back.isEnabled()
    page.sync(state | dict(profiles=[profile | dict(auto=False)]))
    assert not detail.auto.isChecked() and detail.connection.isEnabled()
    detail.connection.click()
    assert calls[-1] == dict(op="wifi", action="disconnect", key="工作室")
    assert detail.status.text() == "已连接"
    state.update(current=None, networks=[net | dict(key="second", signal=52)],
                 profiles=[profile | dict(key="latest")])
    page.sync(state)
    assert detail.status.text() == "未连接" and detail.signal.text() == "52%"
    detail.connection.click()
    assert calls[-1] == dict(op="wifi", action="connect", key="second")
    assert detail.password.isVisible()
    detail.password.click()
    dialog = QApplication.activeModalWidget()
    assert dialog.findChild(QLineEdit).echoMode() == QLineEdit.Password
    dialog.reject()
    detail.forget.click()
    dialog = QApplication.activeModalWidget()
    dialog.reject()
    assert calls[-1]["action"] == "connect"
    detail.forget.click()
    QApplication.activeModalWidget().findChild(QPushButton, "action").click()
    assert calls[-1] == dict(op="wifi", action="forget", key="latest")
    page.sync(state | dict(manage=False, issue="网络管理不可用"))
    assert not detail.auto.isVisible() and not detail.forget.isVisible()
    assert detail.message.text() == "网络管理不可用"
    page.sync(state | dict(networks=[Network("工作室", "open", 72).public("other")]))
    assert page.isVisible() and not detail.isVisible() and page.edit.isVisible()


def test_wifi_detail_hides_unavailable_controls_and_returns_to_list(screen):
    w, view, calls = screen
    w.navigate("wifi")
    w.resize(800, 535)
    page, detail = w.wifi, w.wifi.detail
    nets = [Network(str(i), "open", 64).public(str(i)) for i in range(12)]
    nets.append(Network("公司", "802.1x", None).public("work"))
    page.sync(view["wifi"] | dict(source="Windows", power=True, manage=True, networks=nets,
                                 profiles=[dict(name="公司", key="other", auto=True)]))
    QApplication.processEvents()
    bar = page.verticalScrollBar()
    pos = bar.maximum()
    bar.setValue(pos)
    page.rows["work"].info.click()
    QApplication.processEvents()
    assert detail.signal.text() == "未知" and not detail.strength.isVisible()
    assert not any(c.isVisible() for c in (detail.password, detail.forget, detail.auto, detail.connection))
    assert "暂不支持" in detail.message.text()
    QTest.keyClick(w, Qt.Key_Escape)
    QApplication.processEvents()
    assert page.isVisible() and bar.value() == pos and pos > 0
    page.rows["11"].info.click()
    assert detail.connection.isVisible() and not detail.preferences.isVisible()
    detail.connection.click()
    assert calls[-1] == dict(op="wifi", action="connect", key="11")
    w.navigate("pods")
    assert not detail.isVisible() and not detail.header.isVisible()
    w.navigate("wifi")
    assert page.isVisible() and page.selected is None and w.title.text() == "Wi-Fi"


def test_airdrop_no_peers_fades_only_after_receiving_is_ready(screen, tmp_path, monkeypatch):
    w, _, _ = screen
    w.navigate("send")
    page = w.airdrop
    monkeypatch.setattr(airdrop, "motion_enabled", lambda: True)
    monkeypatch.setattr(transfers, "motion_enabled", lambda: True)
    monkeypatch.setattr(Drop, "start", lambda self: None)
    events = []
    desk = Desk(tmp_path, lambda *args: events.append(args), factory=Drop)

    def sync():
        page.sync(desk.view())
        while events:
            desk.receive(*events.pop(0))
            page.sync(desk.view())

    try:
        desk.dispatch(dict(op="airdrop", mode="15min", allow_wake=True))
        worker = desk.players["airdrop"]
        worker._detail("正在检查接口", preparing=True)
        worker._frame(dict(event="ready", ask=True))
        worker._frame(dict(event="link", up=True))
        sync()
        assert page.off.isHidden() and page.devices.preparing
        page.devices.pulse.setCurrentTime(600)
        assert not page.devices.grab().isNull()
        worker._frame(dict(event="receiving", on=True))
        sync()
        assert page.off.text() == "AWDL 接收已开启" and not page.devices.preparing
        assert page.off.graphicsEffect().opacity() == 0
        fade = page.off_fade
        fade.setCurrentTime(fade.duration() // 2)
        worker._frame(dict(event="link", up=True))
        worker._frame(dict(event="receiving", on=True))
        sync()
        assert page.off.text() == "AWDL 接收已开启"
        assert page.off.graphicsEffect().opacity() == pytest.approx(.5)
        fade.setCurrentTime(fade.duration())
        sync()
        assert page.off.graphicsEffect().opacity() == 1
        worker._frame(dict(event="link", up=False))
        sync()
        assert "已断开" in page.off.text()
        worker._frame(dict(event="receiving", on=True))
        sync()
        assert page.off.text() == "AWDL 接收已开启"
    finally:
        desk.close()


def test_airdrop_empty_message_waits_for_last_burst_and_cancels_on_power_off(screen, monkeypatch):
    w, view, _ = screen
    w.navigate("send")
    page = w.airdrop
    radio = view["radios"]["airdrop"]
    radio.update(enabled=True, detail="接收就绪")
    view["targets"] = [dict(key="phone", protocol="airdrop", kind="phone", name="手机")]
    page.sync(view)
    monkeypatch.setattr(airdrop, "motion_enabled", lambda: True)
    view["targets"] = []
    page.sync(view)
    assert page.off.isHidden()
    effect, = page.devices.bursts
    effect.animation.setCurrentTime(effect.animation.duration())
    assert page.off.isVisible() and page.off.text() == "接收就绪"
    radio.update(preparing=True)
    page.sync(view)
    assert page.off.isHidden()
    radio.update(enabled=False)
    page.sync(view)
    page.off_fade.setCurrentTime(page.off_fade.duration())
    assert not page.devices.preparing and page.off.text() == page.OFF_MESSAGE
