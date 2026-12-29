"""Offscreen UI integration tests. All peers and playback use the offline adapters."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QLineEdit
from poddesk.core import Desk
from poddesk.ui import MainWindow


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def panel(app, tmp_path):
    time = [1.0]
    events = []
    desk = Desk(tmp_path, lambda *args: events.append(args), clock=lambda: time[0])
    calls = []

    def pump(t=0):
        time[0] += t
        desk.tick()
        while events:
            desk.receive(*events.pop(0))
        window.render(desk.view())
        for _ in range(3):
            app.processEvents()

    def dispatch(cmd):
        calls.append(cmd)
        desk.dispatch(cmd)
        pump()

    window = MainWindow(dispatch)
    desk.dispatch(dict(op="demo", enabled=True))
    window.show()
    pump()
    yield window, desk, pump, calls
    desk.close()
    window.hide()
    window.deleteLater()
    app.processEvents()


def control(window, name):
    return next(b for b in window.findChildren(QPushButton)
                if b.isVisible() and b.accessibleName() == name)


def texts(window):
    return [b.text() for b in window.findChildren(QLabel) if b.isVisible()]


def test_wifi_navigation_refresh_join_and_disconnect(panel, monkeypatch):
    from poddesk import wifi
    monkeypatch.setattr(wifi, "select_provider", lambda: pytest.fail("live Wi-Fi in demo"))
    w, desk, pump, calls = panel
    control(w, "Wi-Fi").click()
    pump()
    assert calls == [dict(op="wifi", action="scan")]
    assert desk.wifi["current"] == "工作室 5G" and "书房" in texts(w)
    old = desk.wifi["networks"][0]["key"]
    control(w, "刷新 Wi-Fi").click()
    pump()
    assert old != desk.wifi["networks"][0]["key"]
    control(w, "连接 书房").click()
    pump()
    assert not any(e.isVisible() for e in w.findChildren(QLineEdit))
    assert calls[-1]["action"] == "connect"
    assert desk.wifi["current"] == "书房"
    control(w, "断开连接").click()
    pump()
    assert not desk.wifi["current"] and "未连接" in texts(w)


def test_wifi_password_stays_masked_and_clears_when_leaving(panel, app):
    from poddesk.wifi import Network
    w, desk, pump, calls = panel
    w.dispatch = calls.append
    w.navigate("wifi")
    view = desk.view()
    view["demo"] = False
    view["wifi"].update(source="AirDrop 并发模式", networks=[Network("Home", "wpa2-psk", 90).public("new")])
    w.render(view)
    app.processEvents()
    control(w, "连接 Home").click()
    app.processEvents()
    editor = w.wifi_panel.editor
    assert editor.echoMode() == QLineEdit.Password
    editor.setText("short")
    control(w, "使用密码连接").click()
    app.processEvents()
    assert not any(c.get("action") == "connect" for c in calls)
    editor.setText("only-a-test")
    w.render(view | {"notice": "other update"})
    assert w.wifi_panel.editor is editor and editor.text() == "only-a-test"
    w.navigate("send")
    assert not editor.text()


def test_send_and_cancel_on_first_click_without_repeat(panel):
    w, desk, pump, calls = panel
    assert not control(w, "发送文件").isEnabled()
    control(w, "我的 iPad · AirDrop").click()
    pump()
    control(w, "发送文件").click()
    pump()
    assert [cmd["op"] for cmd in calls] == ["send"]
    assert not control(w, "发送文件").isEnabled()
    control(w, "发送文件").click()
    pump(1.8)
    assert len(calls) == len(desk.jobs) == 1
    assert not desk.files
    cancel = control(w, "取消")
    pump(.3)
    assert control(w, "取消") is cancel
    control(w, "取消").click()
    pump()
    assert [cmd["op"] for cmd in calls] == ["send", "cancel"]
    pump(10)
    assert next(iter(desk.jobs.values()))["phase"] == "cancelled"


def test_stale_target_disables_send(panel):
    w, desk, pump, calls = panel
    control(w, "我的 iPad · AirDrop").click()
    pump()
    desk.receive("airdrop", desk.generations["airdrop"], {"event": "gone", "key": "peer"})
    pump()
    assert w.selected is None and not control(w, "发送文件").isEnabled()
    assert not calls and len(desk.files) == 2


def test_receive_before_case_and_switch_page(panel):
    w, desk, pump, calls = panel
    w.resize(800, 535)
    desk.dispatch(dict(op="scenario", name="overlap"))
    pump()
    control(w, "工作室 PC · LocalSend").click()
    w.navigate("pods")
    pump()
    assert not any("已开盒" in t for t in texts(w))
    control(w, "拒绝").click()
    pump()
    assert any("已开盒" in t for t in texts(w))
    control(w, "关闭提示").click()
    pump(1)
    assert not any("已开盒" in t for t in texts(w))
    control(w, "通透").click()
    pump()
    assert "等待耳机回报 · 通透" in texts(w)
    pump(2)
    assert "耳机回报 · 通透" in texts(w)
    w.navigate("send")
    pump()
    assert w.selected and len(desk.files) == 2
    assert [c["op"] for c in calls] == ["answer", "mode"]


def test_readonly_and_unconfirmed(panel):
    w, desk, pump, calls = panel
    desk.dispatch(dict(op="scenario", name="readonly"))
    w.navigate("pods")
    pump()
    assert "0%" in texts(w) and "—" in texts(w)
    assert not control(w, "自适应").isEnabled()
    desk.dispatch(dict(op="scenario", name="unconfirmed"))
    w.navigate("send")
    pump()
    control(w, "我的 iPad · AirDrop").click()
    pump()
    control(w, "发送文件").click()
    pump()
    pump(4)
    assert "等待回执" in texts(w)
    pump(2)
    w.navigate("history")
    pump()
    assert "未收到回执" in texts(w) and "已发送" not in texts(w)
    assert len(calls) == 1


def test_ear_picker_select_search_and_connection(panel):
    w, desk, pump, calls = panel
    w.navigate("pods")
    pump()
    assert "选择蓝牙耳机" in texts(w) and "已配对  ·  2" in texts(w) and "附近设备  ·  1" in texts(w)
    control(w, "搜索附近蓝牙设备").click()
    assert not control(w, "搜索附近蓝牙设备").isEnabled()
    pump(2)
    assert control(w, "搜索附近蓝牙设备").isEnabled()
    control(w, "选择 工作室耳机").click()
    assert desk.pods["link"] == "paired" and not desk.pods["cells"]
    assert not control(w, "降噪").isEnabled()
    control(w, "连接 工作室耳机").click()
    assert calls[-1] == dict(op="attach", device="two")
    assert desk.pods["link"] == "ready" and desk.pods["name"] == "工作室耳机"
    assert [c["op"] for c in calls] == ["ear_search", "ear_select", "attach"]
    assert control(w, "降噪").isEnabled()


@pytest.mark.parametrize("connected,action", [(False, "连接"), (True, "连接控制")])
def test_ear_toggle_and_attach_are_immediate(panel, connected, action):
    from types import SimpleNamespace
    w, desk, pump, calls = panel
    desk.dispatch(dict(op="demo", enabled=False))
    attached = []
    device = dict(key="x", name="测试耳机", kind="paired", control=True, connected=connected)
    desk.factory = lambda m, folder, emit: SimpleNamespace(
        start=lambda: emit(dict(event="pods", pods=dict(devices=[device]))),
        attach=attached.append,
        close=lambda: None)
    w.navigate("settings")
    pump()
    control(w, "开启 蓝牙耳机").click()
    pump()
    assert calls == [dict(op="toggle", module="ear", enabled=True)]
    w.navigate("pods")
    pump()
    control(w, action + " 测试耳机").click()
    pump()
    assert len(calls) == 2
    assert calls[-1] == dict(op="attach", device="x") and attached == ["x"]
    w.navigate("settings")
    pump()
    control(w, "关闭 蓝牙耳机").click()
    pump()
    assert calls[-1] == dict(op="toggle", module="ear", enabled=False)


def test_settings_localsend_starts_on_first_click(panel):
    w, desk, pump, calls = panel
    desk.dispatch(dict(op="demo", enabled=False))
    w.navigate("settings")
    pump()
    from types import SimpleNamespace
    desk.factory = lambda *args: SimpleNamespace(start=lambda: None, close=lambda: None)
    assert any("可信局域网" in t for t in texts(w))
    control(w, "开启 LocalSend").click()
    pump()
    assert calls == [dict(op="toggle", module="localsend", enabled=True)]
    assert "localsend" in desk.players


def choose_airdrop(window, text):
    control(window, "AirDrop 允许时长").click()
    menu = window.airdrop_menu
    assert menu.isVisible()
    assert [action.text() for action in menu.actions()] == ["常开", "15分钟", "关闭"]
    assert [a.data() for a in menu.actions() if a.isChecked()] == [window.state["airdrop_mode"]]
    action = next(a for a in menu.actions() if a.text() == text)
    QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())
    assert not menu.isVisible()


def test_airdrop_choices_and_conditional_reconnect(panel, monkeypatch):
    from types import SimpleNamespace
    from poddesk import radio
    w, desk, pump, calls = panel
    desk.dispatch(dict(op="demo", enabled=False))
    desk.factory = lambda m, folder, emit: SimpleNamespace(
        start=lambda: emit(dict(event="awdl", state="ready")), close=lambda: None)
    wakes = []
    monkeypatch.setattr(radio.Radio, "wake", lambda self: wakes.append(1) or True)
    w.navigate("settings")
    pump()
    assert not calls and not wakes and any("Wi-Fi" in t for t in texts(w))
    choose_airdrop(w, "常开")
    pump()
    assert not wakes
    assert calls == [dict(op="airdrop", mode="always", allow_wake=True)]
    assert "常开" in control(w, "AirDrop 允许时长").text()
    pump(2)
    assert wakes == [1] and desk.awdl == "waiting"
    assert not any(b.isVisible() and b.text() in ("唤醒接口", "重新连接") for b in w.findChildren(QPushButton))
    pump(16)
    control(w, "重新连接").click()
    pump()
    assert calls[-1] == dict(op="wake") and wakes == [1, 1]
    desk.receive("airdrop", desk.generations["airdrop"], dict(event="awdl", state="up"))
    pump()
    assert wakes == [1, 1] and desk.awdl == "linked"
    choose_airdrop(w, "关闭")
    pump()
    assert desk.awdl == "off"


def test_airdrop_countdown_runs_off_page_and_does_not_dismiss_menu(panel):
    w, desk, pump, calls = panel
    w.navigate("settings")
    pump()
    choose_airdrop(w, "15分钟")
    assert "剩余 15:00" in texts(w) and not calls[-1]["allow_wake"]
    control(w, "AirDrop 允许时长").click()
    pump(1)
    assert w.airdrop_menu.isVisible() and "剩余 14:59" in texts(w)
    w.airdrop_menu.close()
    w.navigate("send")
    pump(899)
    w.navigate("settings")
    pump()
    assert "关闭" in control(w, "AirDrop 允许时长").text()
    assert "airdrop" not in desk.players
    assert set(desk.players) == {"localsend", "ear"}


def test_media_direct_action_uses_current_headset_epoch(panel, app):
    w, desk, pump, calls = panel
    w.navigate("pods")
    pump()
    assert "摘耳暂停" not in texts(w)
    # Inject authoritative device views and capture commands without using the OS.
    w.dispatch = calls.append
    view = desk.view()
    view["demo"] = False
    view["pods"].update(source="aap", epoch="first", default_output=False)
    w.render(view)
    app.processEvents()
    control(w, "开启摘耳暂停").click()
    app.processEvents()
    assert calls == [dict(op="media", epoch="first", enabled=True)]
    second = dict(view, pods=dict(view["pods"], epoch="second", default_output=True))
    w.render(second)
    app.processEvents()
    control(w, "开启摘耳暂停").click()
    app.processEvents()
    assert len(calls) == 2 and calls[-1] == dict(op="media", epoch="second", enabled=True)
    w.render(dict(view, pods=dict(second["pods"], media=True, media_issue="播放器不可用")))
    app.processEvents()
    assert "播放器不可用" in texts(w)
    control(w, "关闭摘耳暂停").click()
    assert calls[-1] == dict(op="media", epoch="second", enabled=False)


def test_auto_show_controls_once_per_windows_connection(panel):
    w, desk, pump, calls = panel
    desk.dispatch(dict(op="demo", enabled=False))
    pump()
    view = desk.view()
    view["radios"]["ear"]["enabled"] = True
    view["pods"].update(source="aap", link="syncing", epoch="new", devices=[
        dict(kind="paired", key="paired", model="AirPods Pro", name="AirPods", audio=True,
             selected=True, connected=True, active=True, control=True)])
    w.render(view)
    assert w.page == "pods" and not calls
    w.navigate("history")
    w.render(dict(view, pods=dict(view["pods"], link="ready")))
    assert w.page == "history"
    w.render(desk.view())
    w.render(view)
    assert w.page == "pods"


def test_standby_can_be_disabled_and_does_not_override_manual_start(panel):
    from types import SimpleNamespace
    w, desk, pump, calls = panel
    desk.dispatch(dict(op="demo", enabled=False))
    starts = []
    desk.factory = lambda m, folder, emit: SimpleNamespace(
        start=lambda standby=False: starts.append(standby), close=lambda: None)
    desk.dispatch(dict(op="follow_ear"))
    first = desk.generations["ear"]
    w.navigate("pods")
    pump()
    control(w, "手动连接").click()
    assert starts == [True, False]
    w.navigate("settings")
    pump()
    control(w, "关闭 蓝牙耳机").click()
    desk.receive("ear", first, dict(event="pods", pods=dict(source="aap", link="ready")))
    pump(10)
    assert "ear" not in desk.players and desk.pods["source"] == "none"


@pytest.mark.parametrize("network", ["saved", "open", "owe"])
def test_wifi_no_password_needed_connects_directly(panel, app, network):
    from poddesk.wifi import Network
    w, desk, pump, calls = panel
    w.dispatch = calls.append
    w.navigate("wifi")
    view = desk.view()
    view["demo"] = False
    row = Network("Test", "wpa2-psk" if network == "saved" else network,
                  70, saved=network == "saved").public("one")
    view["wifi"].update(networks=[row])
    w.render(view)
    app.processEvents()
    calls.clear()
    control(w, "连接 Test").click()
    assert calls == [dict(op="wifi", action="connect", key="one", password="")]
    assert w.wifi_panel.editor is None


def test_saved_wifi_allows_password_replacement_without_extra_confirmation(panel, app):
    from poddesk.wifi import Network
    w, desk, pump, calls = panel
    w.dispatch = calls.append
    w.navigate("wifi")
    view = desk.view()
    view["demo"] = False
    view["wifi"].update(networks=[Network("Test", "wpa2-psk", 80, saved=True).public("one")])
    w.render(view)
    app.processEvents()
    calls.clear()
    control(w, "输入新密码 Test").click()
    app.processEvents()
    editor = w.wifi_panel.editor
    assert not calls and editor.echoMode() == QLineEdit.Password
    editor.setText("test-only")
    QTest.keyClick(editor, Qt.Key_Return)
    assert not editor.text()
    assert calls == [dict(op="wifi", action="connect", key="one", password="test-only")]


def test_demo_switch_is_immediate(panel):
    w, desk, pump, calls = panel
    control(w, "退出演示").click()
    assert not desk.demo and not desk.files
    control(w, "体验演示").click()
    assert desk.demo and [cmd["op"] for cmd in calls] == ["demo", "demo"]


def test_tray_exit_is_direct_even_during_transfer(monkeypatch):
    from types import SimpleNamespace
    from main import Desktop, QMessageBox
    monkeypatch.setattr(QMessageBox, "question", lambda *args: pytest.fail("unexpected exit prompt"))
    quits = []
    desktop = SimpleNamespace(latest={"jobs": [{"phase": "sending"}]}, closing=False,
                              app=SimpleNamespace(quit=lambda: quits.append(True)))
    Desktop.quit(desktop)
    assert desktop.closing and quits == [True]
