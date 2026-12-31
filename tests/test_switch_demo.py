"""The 0.7.1 experimental desktop uses real commands with simulated ear snapshots."""
import os
import sys
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication
from main import arguments
from frontend.desktop import MainWindow
from poddesk.core import Desk
from poddesk.ear.routing import empty_route


@pytest.fixture
def screen(tmp_path):
    app = QApplication.instance() or QApplication([])
    desk = Desk(tmp_path, lambda *_: None)
    view = desk.view()
    view["radios"]["ear"]["enabled"] = True
    route = empty_route()
    route.update(service_version="0.7.0", service_capabilities=["smart_routing_v1", "scoped_did"],
                 connected_devices=["local"], current_audio_source="idle")
    view["pods"].update(source="aap", link="ready", epoch="first", name="AirPods Pro",
                        model="AirPods Pro", in_ear=[True, True], smart_switch=route,
                        devices=[dict(kind="paired", key="other", selected=False, name="Other"),
                                 dict(kind="paired", key="pair", selected=True, active=True,
                                      connected=True, name="AirPods Pro", model="AirPods Pro")])
    actions = []
    window = MainWindow(actions.append, switch_demo=True)
    window.show()
    window.render(view)
    window.navigate("pods")
    app.processEvents()
    window.switch.entry.click()
    app.processEvents()
    actions.clear()
    yield window, view, actions
    window.switch.dialog.close()
    window.close()
    desk.close()
    window.deleteLater()
    app.processEvents()


def test_first_enable_is_manual_even_before_ownership_report(screen):
    w, view, calls = screen
    ui = w.switch
    assert "测试版" in w.windowTitle() and ui.dialog.isVisible()
    assert not hasattr(ui, "enable")
    assert not hasattr(ui, "auto_claim") and not hasattr(ui, "auto_release")
    ui._auto_enabled = None
    w.render(view)
    w.render(view)
    assert calls == [dict(op="smart_switch", device="pair", epoch="first", action="configure",
                          settings=dict(smart_switch_enabled=True, pause_other=True, auto_claim=False,
                                        auto_release=False, release_when_idle=False, auto_reconnect=False))]
    route = view["pods"]["smart_switch"]
    route.update(enabled=True, state="connected_idle")
    route["settings"].update(calls[0]["settings"])
    w.render(view)
    assert ui.pause_other.isChecked() and not ui.claim.isEnabled() and ui.disconnect.isEnabled()
    ui.pause_other.click()
    assert ui.pause_other.isChecked()
    ui.idle.click()
    assert [c["settings"] for c in calls[1:]] == [{"pause_other": False}, {"release_when_idle": True}]
    ui.disconnect.click()
    assert calls[-1] == dict(op="smart_switch", action="disconnect", device="pair", epoch="first")


def test_live_handoff_call_guard_and_selection_change(screen):
    w, view, calls = screen
    ui = w.switch
    p = view["pods"]
    r = p["smart_switch"]
    r.update(enabled=True, supported=True, connected_devices=["remote", "local"], call_active=False,
             ownership="other", current_audio_source="remote", state="playing_remote")
    w.render(view)
    assert "2 台" in ui.devices.text() and "其他设备" in ui.source.text()
    ui.claim.click()
    assert calls[-1] == dict(op="smart_switch", action="claim", device="pair", epoch="first")
    r.update(state="call_protected", call_active=True)
    w.render(view)
    assert not any(b.isEnabled() for b in (ui.claim, ui.release, ui.disconnect))
    r.update(state="playing_local", call_active=False, ownership="local", current_audio_source="local")
    p["epoch"] = "second"
    w.render(view)
    ui.release.click()
    assert calls[-1] == dict(op="smart_switch", action="release", device="pair", epoch="second")
    p["devices"][1]["key"] = "replacement"
    w.render(view)
    assert not ui.dialog.isVisible() and len(calls) == 2


def test_return_hint_follows_ownership_then_source(screen):
    w, view, _ = screen
    route = view["pods"]["smart_switch"]
    route.update(enabled=True, supported=True, connected_devices=["local", "remote"],
                 call_active=False, ownership="local", state="releasing", return_status="requested")
    w.render(view)
    assert "正在让出" in w.switch.hint.text()
    route.update(ownership="other", state="cooldown", return_status="released")
    w.render(view)
    assert "已让出" in w.switch.hint.text() and "继续播放" in w.switch.hint.text()
    assert "0.7.5" in w.switch.hint.text()
    route.update(current_audio_source="remote")
    w.render(view)
    assert "已报告其他设备为音源" in w.switch.hint.text()
    assert "0.7.5" not in w.switch.hint.text()


def test_copy_history_is_manual_and_does_not_issue_commands(screen, monkeypatch):
    w, view, calls = screen
    copied = []
    monkeypatch.setattr(QApplication, "clipboard", lambda: SimpleNamespace(setText=copied.append))
    route = view["pods"]["smart_switch"]
    route.update(enabled=True, route_history=["+0.0s claim", "+2.0s return_audio"])
    w.render(view)
    assert not copied
    w.switch.copy.click()
    assert len(copied) == 1 and "appledows" in copied[0] and "return_audio" in copied[0] and "0.7.0" in copied[0]
    assert not calls


def test_dual_connected_without_did_warns_user(screen):
    w, view, _ = screen
    ui = w.switch
    route = view["pods"]["smart_switch"]
    route.update(enabled=True, supported=True, connected_devices=["remote", "local"],
                 call_active=False, did_applied=False, state="connected_idle")
    w.render(view)
    assert "未应用兼容标识" in ui.hint.text() and "断开 Windows 连接" in ui.hint.text()
    route["did_applied"] = True
    w.render(view)
    assert "未应用兼容标识" not in ui.hint.text()


def test_disconnect_preserves_manual_reconnect_and_disable(screen):
    w, view, calls = screen
    ui = w.switch
    p = view["pods"]
    p.update(epoch="", source="windows", link="paired")
    p["devices"][1].update(active=False, connected=False)
    p["smart_switch"] = dict(empty_route(), enabled=True, state="error", last_error="peer_link_lost")
    w.render(view)
    assert not ui.entry.isHidden() and not w.pods.finder.isHidden() and ui.dialog.isVisible() and "断开" in ui.hint.text()
    assert not ui.claim.isEnabled() and not ui.pause_other.isEnabled()
    ui.reconnect.click()
    assert calls == [dict(op="attach", device="pair")]


def test_legacy_and_offline_do_not_issue_commands(screen):
    w, view, calls = screen
    ui = w.switch
    view["pods"].pop("smart_switch")
    w.render(view)
    assert "服务" in ui.hint.text() and not ui.pause_other.isEnabled()
    view["demo"] = True
    w.render(view)
    assert not ui.dialog.isVisible() and ui.entry.isVisible() and not ui.pause_other.isEnabled()
    ui.entry.click()
    ui.pause_other.click()
    assert not any(c["op"] == "smart_switch" for c in calls)


def test_audio_routing_is_permanent_row_in_standard_window(tmp_path):
    app = QApplication.instance() or QApplication([])
    calls = []
    window = MainWindow(calls.append)
    try:
        window.show()
        window.navigate("pods")
        app.processEvents()
        assert list(window.pods.actions) == ["音频与路径", "入耳检测", "音频流转", "搜索耳机"]
        assert window.switch.entry is window.pods.actions["音频流转"]
        assert window.switch.summary is window.pods.route_state
        assert window.switch.dialog.windowTitle() == "音频流转"
        assert "实验" not in window.switch.dialog.windowTitle()
        assert window.switch.entry.isVisible() or not window.pods.panel.isVisible()
    finally:
        window.switch.dialog.close()
        window.close()
        window.deleteLater()
        app.processEvents()


def test_secondary_settings_open_in_window_without_blocking_navigation(screen):
    w, view, _ = screen
    # 音频流转 is already open from the fixture as an in-window SubPage.
    assert w.switch.dialog.isVisible() and QApplication.activeModalWidget() is None
    assert w.switch.dialog.header.isVisible() and w.switch.dialog.back.isVisible()
    assert not w.title.isVisible()
    # Sidebar navigation immediately leaves the subpage without closing a modal dialog.
    w.navigate("send")
    assert not w.switch.dialog.isVisible() and w.title.isVisible() and w.airdrop.isVisible()
    # 入耳检测 and 音频输出 also open as in-window SubPages.
    w.navigate("pods")
    w.pods.actions["入耳检测"].click()
    assert w.pods.subpage.isVisible() and w.pods.subpage.windowTitle() == "入耳检测"
    assert QApplication.activeModalWidget() is None
    w.pods.subpage.back.click()
    assert not w.pods.subpage.isVisible() and w.pods.isVisible()
    view["audio"] = dict(outputs=[dict(key="a", name="AirPods Pro"), dict(key="b", name="Speakers")],
                         current="a", volume=50, muted=False, issue="")
    w.render(view)
    w.pods.actions["音频与路径"].click()
    assert w.pods.subpage.isVisible() and w.pods.subpage.windowTitle() == "音频输出"
    assert QApplication.activeModalWidget() is None
    # Wi-Fi 已保存网络 opens in-window and refreshes cleanly.
    w.navigate("wifi")
    assert not w.pods.subpage.isVisible()
    wifi_view = dict(view, wifi=dict(view["wifi"], source="Windows", power=True, manage=True, busy="",
                                     profiles=[dict(name="Home", key="p1", auto=True),
                                               dict(name="Office", key="p2", auto=False)]))
    w.render(wifi_view)
    w.wifi.edit.click()
    assert w.wifi.subpage.isVisible() and w.wifi.subpage.windowTitle() == "已保存网络"
    assert QApplication.activeModalWidget() is None
    w.wifi.subpage.back.click()
    assert not w.wifi.subpage.isVisible() and w.wifi.isVisible()


def test_test_build_opens_real_ear_page_without_changing_regular_start(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["appledows.exe"])
    args = arguments(switch_demo=True)
    assert args.page == "pods" and args.switch_demo
    assert not args.demo and not args.scenario and not args.screenshot
    assert arguments().page == "send" and not arguments().switch_demo


def test_demo_click_reaches_rust_and_only_the_selected_ear_worker(screen, tmp_path):
    w, view, _ = screen
    worker_calls = []
    fake = SimpleNamespace(start=lambda: None, close=lambda: None, smart=lambda *c: worker_calls.append(c))
    desk = Desk(tmp_path, lambda *_: None, factory=lambda *_: fake)
    try:
        desk.dispatch(dict(op="toggle", module="ear", enabled=True))
        desk.receive("ear", desk.generations["ear"], dict(event="pods", pods=view["pods"]))
        w.dispatch = desk.dispatch
        w.switch._auto_enabled = None
        w.render(desk.view())
        assert len(worker_calls) == 1
        key, epoch, action, settings = worker_calls[0]
        assert (key, epoch, action) == ("pair", "first", "configure")
        assert settings["smart_switch_enabled"] and settings["pause_other"] and not settings["auto_claim"]
        view["pods"]["smart_switch"].update(enabled=True, lease_ready=True, state="connected_idle")
        desk.receive("ear", desk.generations["ear"], dict(event="pods", pods=view["pods"]))
        w.render(desk.view())
        assert w.switch.prepare.isVisible() and w.switch.prepare.isEnabled()
        w.switch.prepare.click()
        assert worker_calls[-1] == ("pair", "first", "prepare_dual", {})
        w.switch.pause_other.click()
        assert worker_calls[-1] == ("pair", "first", "configure", {"pause_other": True})
        w.switch.dialog.accept()
        w.navigate("send")
        assert not w.switch.entry.isVisible()
        w.navigate("pods")
        assert w.switch.entry.isVisible()
    finally:
        desk.close()

