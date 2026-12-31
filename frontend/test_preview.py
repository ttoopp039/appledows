"""Run from the project root with python -m pytest frontend."""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QIcon, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton

from frontend.preview import Preview, TASKBAR_LOGO
from frontend.editor import Editor


def drag(canvas, a, b):
    QTest.mousePress(canvas, Qt.LeftButton, pos=QPoint(*a))
    QTest.mouseMove(canvas, QPoint(*b))
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=QPoint(*b))


def test_layout_drawing_and_history(tmp_path):
    app = QApplication.instance() or QApplication([])
    window = Editor(tmp_path)
    window.show()
    app.processEvents()
    c = window.canvas
    drag(c, (310, 200), (40, 30))
    assert window.note.hasFocus()
    window.note.setPlainText("附近的设备")
    drag(c, (100, 120), (150, 180))
    assert c.pixels(c.regions[0]).getRect() == pytest.approx((90, 90, 270, 170))
    drag(c, (360, 260), (430, 320))
    assert c.pixels(c.regions[0]).getRect() == pytest.approx((90, 90, 340, 230))
    window.delete.click()
    assert not c.regions
    window.undo.click()
    assert window.note.toPlainText() == "附近的设备"
    window.redo.click()
    assert not c.regions
    window.close()


def test_layout_save_both_tabs_and_reopen(tmp_path):
    app = QApplication.instance() or QApplication([])
    window = Editor(tmp_path)
    window.show()
    app.processEvents()
    for key, note in (("send", "投送区"), ("history", "历史列表")):
        window.navigate(key)
        app.processEvents()
        drag(window.canvas, (25, 70), (330, 310))
        window.note.setPlainText(note)
    window.navigate("pods")
    assert not window.panel.isVisible()
    window.navigate("send")
    assert window.note.toPlainText() == "投送区"
    window.save()
    window.close()
    data = json.loads((tmp_path / "layout.json").read_text(encoding="utf-8"))
    for page in ("send", "history"):
        assert not QImage(str(tmp_path / f"{page}.png")).isNull()
        assert len(data["pages"][page]) == 1
    restored = Editor(tmp_path)
    restored.resize(850, 650)
    restored.show()
    app.processEvents()
    assert restored.note.toPlainText() == "投送区"
    assert list(restored.canvas.regions[0].bounds) == data["pages"]["send"][0]["bounds"]
    restored.navigate("history")
    assert restored.note.toPlainText() == "历史列表"
    restored.close()


def test_airpods_editor_keeps_airdrop_draft_separate(tmp_path):
    app = QApplication.instance() or QApplication([])
    drop = tmp_path / "layout.json"
    original = '{"pages":{"send":[{"bounds":[0,0,0.5,0.5],"note":"原稿"}]}}'
    drop.write_text(original, encoding="utf-8")
    window = Editor(tmp_path, airpods=True)
    window.show()
    app.processEvents()
    assert window.page == "pods" and window.nav["pods"].isChecked()
    assert not window.tabs.isVisible() and window.panel.isVisible()
    assert not window.canvas.regions
    drag(window.canvas, (40, 60), (350, 180))
    assert window.note.hasFocus()
    window.note.setPlainText("耳机和充电盒")
    window.navigate("send")
    assert not window.panel.isVisible()
    window.navigate("pods")
    assert window.note.toPlainText() == "耳机和充电盒"
    QTest.keyClick(window.note, Qt.Key_S, Qt.ControlModifier)
    draft = tmp_path / "airpods"
    assert not QImage(str(draft / "pods.png")).isNull()
    data = json.loads((draft / "layout.json").read_text(encoding="utf-8"))
    assert list(data["pages"]) == ["pods"]
    assert data["canvas_px"] == [784, 671]
    window.note.setPlainText("新说明")
    window.close()
    restored = Editor(tmp_path, airpods=True)
    assert restored.note.toPlainText() == "新说明"
    restored.close()
    assert drop.read_text(encoding="utf-8") == original


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    preview = Preview()
    preview.show()
    app.processEvents()
    yield preview
    preview.close()
    preview.deleteLater()
    app.processEvents()


def test_brand(window):
    assert window.windowTitle().startswith("appledows")
    assert any(label.text() == "appledows" for label in window.findChildren(QLabel))
    for size in (16, 36, 64):
        assert not window.windowIcon().pixmap(size, size).isNull()


def test_taskbar_variant_matches_color_silhouette(window):
    color = window.windowIcon().pixmap(100, 100).toImage()
    silver = QIcon(str(TASKBAR_LOGO)).pixmap(100, 100).toImage()
    assert not silver.isNull()
    assert color.convertToFormat(QImage.Format_Alpha8) == silver.convertToFormat(QImage.Format_Alpha8)
    for x, y in ((26, 40), (71, 40), (26, 76), (68, 76), (60, 11)):
        assert color.pixelColor(x, y).saturation() > 100
        assert silver.pixelColor(x, y).saturation() < 80


def test_concept_gallery(window):
    from frontend.gallery import Gallery

    gallery = Gallery()
    gallery.show()
    QApplication.processEvents()
    try:
        QTest.mouseClick(gallery.layout().itemAt(0).widget(), Qt.LeftButton)
        QApplication.processEvents()
        assert gallery.preview.isVisible()
        seen = set()
        for n in range(1, 7):
            QTest.keyClick(gallery.preview, str(n))
            QApplication.processEvents()
            assert f"{n:02}" in gallery.preview.windowTitle()
            image = gallery.preview.mark.pixmap().toImage()
            assert not image.isNull()
            seen.add(bytes(image.constBits()))
        assert len(seen) == 6
        QTest.keyClick(gallery.preview, Qt.Key_Escape)
        assert not gallery.preview.isVisible()
        assert gallery.isVisible()
    finally:
        gallery.close()


def test_airdrop_tabs(window):
    assert [b.accessibleName() for b in window.nav.values()] == [
        "AirDrop", "AirPods", "Wi-Fi", "设置"]
    assert window.page == "send" and window.tab_buttons["send"].isChecked()
    for page in ("history", "history", "send", "history"):
        QTest.mouseClick(window.tab_buttons[page], Qt.LeftButton)
        assert window.page == page and window.title.text() == "AirDrop"
        assert window.nav["send"].isChecked()
        assert [k for k, b in window.tab_buttons.items() if b.isChecked()] == [page]
    QTest.mouseClick(window.nav["send"], Qt.LeftButton)
    assert window.page == "send"


@pytest.mark.parametrize("size", [(800, 535), (1060, 760)])
def test_history_mixes_directions_and_reveals_each_folder(window, monkeypatch, size):
    from frontend import airdrop
    opened = []
    monkeypatch.setattr(airdrop.QDesktopServices, "openUrl", lambda url: opened.append(url) or True)
    window.resize(*size)
    window.tab_buttons["history"].click()
    QApplication.processEvents()
    history = window.history
    assert history.isVisible() and not window.airdrop.isVisible()
    names = sorted(history.findChildren(airdrop.FileName), key=lambda name: name.parentWidget().y())
    assert len(names) == 4
    times = []
    for name, direction in zip(names, ["接收", "发送", "接收", "发送"]):
        row = name.parentWidget()
        assert history.rect().contains(row.geometry())
        assert name.path.is_file() and name.accessibleName() == name.path.name
        assert name.text().endswith(name.path.suffix)
        assert name.toolTip() == str(name.path)
        labels = row.findChildren(QLabel)
        badge = next(item.parentWidget() for item in labels if item.text() == direction)
        assert badge.width() == badge.height() and badge.geometry().right() < name.x()
        stamp = next(item for item in labels if item.text().count("-") == 2 and ":" in item.text())
        times.append(stamp.text())
        link = row.findChild(QPushButton, "link")
        assert stamp.geometry().right() < link.x() and link.text() == "打开所在位置"
        QTest.mouseClick(link, Qt.LeftButton)
        assert opened[-1] == QUrl.fromLocalFile(str(name.path.parent))
    assert times == sorted(times, reverse=True) and len(set(times)) == 4
    window.tab_buttons["send"].click()
    assert not history.isVisible() and window.airdrop.isVisible()


def test_airdrop_switch_timer_and_continuous(window, monkeypatch):
    from frontend import airdrop
    clock = [30.]
    monkeypatch.setattr(airdrop, "monotonic", lambda: clock[0])
    page = window.airdrop
    c = page.controls
    c.always.click()
    assert c.always.isChecked() and not c.timer.isActive()
    for i in range(6):
        x = 12 + round(i * (c.minutes.width()-24) / 5)
        QTest.mouseClick(c.minutes, Qt.LeftButton, pos=QPoint(x, 15))
        assert c.minutes.value() == i + 1
        assert c.deadline == clock[0] + (i + 1) * 300
        assert not c.always.isChecked()
    page.devices.devices[0].click()
    window.navigate("history")
    clock[0] += 1800
    c.tick()
    assert not c.power.isChecked() and not page.devices.selected
    window.navigate("send")
    assert page.off.isVisible() and not page.devices.isVisible()
    QTest.mouseClick(c.power, Qt.LeftButton)
    assert c.power.isChecked() and c.timer.isActive() and page.devices.isVisible()


def test_closed_airdrop_opens_on_same_or_new_tick_and_continuous(window):
    controls = window.airdrop.controls
    for tick in (3, 6):
        controls.power.click()
        assert not controls.power.isChecked()
        x = 12 + round((tick - 1) * (controls.minutes.width() - 24) / 5)
        QTest.mouseClick(controls.minutes, Qt.LeftButton, pos=QPoint(x, 15))
        assert controls.power.isChecked() and controls.timer.isActive()
        assert controls.minutes.value() == tick and not controls.always.isChecked()
    for _ in range(2):
        controls.power.click()
        QTest.mouseClick(controls.always, Qt.LeftButton)
        assert controls.power.isChecked() and controls.always.isChecked()
        assert controls.status.text() == "持续开启" and not controls.timer.isActive()
    controls.always.click()
    assert controls.timer.isActive() and not controls.always.isChecked()


def test_off_slider_fades_and_stays_interactive(window):
    c = window.airdrop.controls
    c.power.click()
    assert not c.minutes.timed and c.minutes.isEnabled()
    c.minutes.fade.setCurrentTime(c.minutes.fade.duration())
    assert c.minutes.thumb_opacity == 0.
    QTest.mouseClick(c.minutes, Qt.LeftButton, pos=QPoint(12, 15))
    c.minutes.fade.setCurrentTime(c.minutes.fade.duration())
    assert c.minutes.timed and c.minutes.thumb_opacity == 1.
    assert c.power.isChecked() and c.minutes.value() == 1


def test_device_click_and_group_selection(window):
    area = window.airdrop.devices
    first = area.devices[0]
    for state in (True, False):
        QTest.mouseClick(first, Qt.LeftButton)
        assert first.isChecked() == state
    # A marquee starting over a device must also work.
    drag(area.devices[1], (3, 3), (area.devices[1].width()-3, area.height()-40))
    assert area.selected == ["iPad Air", "iMac"]
    drag(area, (1, 1), (area.width()-1, area.height()-1))
    assert len(area.selected) == 5
    drag(area, (area.width()-1, area.height()-1), (1, 1))
    assert not area.selected


@pytest.mark.parametrize("size", [(800, 535), (1060, 760), (1440, 900)])
def test_marquee_reaches_workspace_edges(window, size):
    window.resize(*size)
    QApplication.processEvents()
    page = window.airdrop
    field = page.devices
    left = window.nav["send"].parentWidget().width()
    right = window.width() - 1
    top = page.controls.mapTo(window, QPoint(0, page.controls.height())).y()
    bottom = page.files.mapTo(window, QPoint()).y() - 1
    assert window.childAt(QPoint(left - 1, top)) is not field
    assert window.childAt(QPoint(left, top - 1)) is not field
    assert window.childAt(QPoint(right, bottom + 1)) is not field
    for x, y in ((left, top), (right, bottom), (right, top), (left, bottom)):
        start = QPoint(x, y)
        end = QPoint(left + right - x, top + bottom - y)
        receiver = window.childAt(start)
        assert receiver is field
        # QTest treats the null point as the default widget center.
        a = receiver.mapFrom(window, start)
        b = receiver.mapFrom(window, end)
        if a.isNull():
            a.setX(1)
        if b.isNull():
            b.setX(1)
        QTest.mousePress(receiver, Qt.LeftButton, pos=a)
        QTest.mouseMove(receiver, b)
        assert field.band.isVisible()
        assert field.band.width() >= right - left
        assert field.band.height() == bottom - top + 1
        QTest.mouseRelease(receiver, Qt.LeftButton, pos=b)
        assert len(field.selected) == (5 if y == top else 0)
        assert not field.band.isVisible()


def test_departing_device_bursts_without_moving_others(window, monkeypatch):
    from frontend import airdrop
    monkeypatch.setattr(airdrop, "motion_enabled", lambda: True)
    field = window.airdrop.devices
    device, other = field.devices[:2]
    device.click()
    other.click()
    pos = device.mapTo(window, device.bubble().center().toPoint())
    remaining = [d.geometry() for d in field.devices[1:]]
    field.highlight_target(device)
    field.remove_device(device)
    assert field.target is None and field.target_at(pos) is None
    assert field.selected == [other.text()]
    assert [d.geometry() for d in field.devices] == remaining
    effect, = field.bursts
    assert effect.picture.toImage().pixelColor(0, 0).alpha() == 0
    effect.animation.setCurrentTime(140)
    assert effect.isVisible() and not effect.grab().isNull()
    effect.animation.setCurrentTime(effect.animation.duration())
    assert not field.bursts and field.isEnabled()


def test_power_off_bursts_and_quick_restart(window, monkeypatch):
    from frontend import airdrop
    monkeypatch.setattr(airdrop, "motion_enabled", lambda: True)
    page = window.airdrop
    field = page.devices
    field.devices[0].click()
    QTest.mousePress(field, Qt.LeftButton, pos=QPoint(2, 2))
    QTest.mouseMove(field, QPoint(140, 125))
    assert field.band.isVisible()
    page.controls.power.click()
    QTest.mouseRelease(field, Qt.LeftButton, pos=QPoint(140, 125))
    assert not field.band.isVisible() and field.origin is None
    assert not field.selected and not field.isEnabled()
    assert len(field.bursts) == 5 and not page.off.isVisible()
    for effect in list(field.bursts):
        effect.animation.setCurrentTime(effect.animation.duration())
    assert page.off.isVisible() and not field.isVisible()
    fade = page.off_fade
    assert fade.duration() == effect.animation.duration()
    assert page.off.graphicsEffect().opacity() == 0.
    fade.setCurrentTime(fade.duration() // 2)
    assert page.off.graphicsEffect().opacity() == pytest.approx(.5)
    page.controls.power.click()
    assert not page.off.isVisible() and fade.state() == fade.State.Stopped
    for device in field.devices:
        device.set_progress(1.)
    page.controls.power.click()
    assert len(field.bursts) == 5
    page.controls.always.click()
    assert not field.bursts and not page.off.isVisible()
    assert field.isEnabled() and all(d.isVisible() for d in field.devices)


def test_bubble_hit_area_and_new_device(window):
    field = window.airdrop.devices
    first = field.devices[0]
    assert first.hitButton(first.bubble().center().toPoint())
    assert not first.hitButton(first.bubble().topLeft().toPoint())
    first.click()
    new = field.add_device("新设备", "tablet")
    assert new.isVisible()
    assert field.selected == [first.text()]
    QTest.mouseClick(new, Qt.LeftButton)
    assert field.selected == [first.text(), "新设备"]
    assert not new.geometry().intersects(first.geometry())


def test_file_columns_keep_inbox_on_left(window, tmp_path):
    files = window.airdrop.files
    assert files.inbox.x() < files.zone.x()
    item = tmp_path / "demo.txt"
    item.touch()
    files.add_paths([item])
    QApplication.processEvents()
    assert files.inbox.x() < files.queue.x()
    assert files.inbox.x() < files.review.x()


def test_window_drop_and_remove(window, tmp_path):
    path = tmp_path / "本地文件.txt"
    path.write_text("unchanged")
    payload = QMimeData()
    payload.setUrls([QUrl.fromLocalFile(str(p)) for p in [path, path, tmp_path]])
    for page in ("wifi", "history", "send"):
        window.navigate(page)
        pos = QPoint(15, 45)
        enter = QDragEnterEvent(pos, Qt.CopyAction, payload, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(window, enter)
        if page == "wifi":
            assert not enter.isAccepted()
            continue
        assert enter.isAccepted()
        drop = QDropEvent(pos, Qt.CopyAction, payload, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(window, drop)
        assert drop.isAccepted() and window.page == "send"
    files = window.airdrop.files
    assert files.paths == [path] and not files.zone.isVisible()
    assert not files.review.isEnabled()
    window.airdrop.devices.devices[1].click()
    assert files.review.isEnabled()
    files.queue.findChild(QPushButton, "remove").click()
    assert not files.paths and files.zone.isVisible()
    assert path.read_text() == "unchanged"


def test_drag_preview_cards_cancel_and_commit(window, tmp_path):
    files = window.airdrop.files
    a, b, c = (tmp_path / f"{name}.txt" for name in "abc")
    for path in (a, b, c):
        path.touch()
    files.add_paths([a])
    payload = QMimeData()
    payload.setUrls([QUrl.fromLocalFile(str(p)) for p in [a, b, b, c]])
    pos = QPoint(800, 500)
    for cancel in (True, False):
        enter = QDragEnterEvent(pos, Qt.CopyAction, payload, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(window, enter)
        QApplication.processEvents()
        assert files.paths == [a] and len(files.drag_rows) == 2
        assert files.queue.rows.count() == 3
        assert not files.review.isEnabled()
        assert all(row.height() == files.inbox.rows.itemAt(0).widget().height()
                   for row in files.drag_rows)
        if cancel:
            QApplication.sendEvent(window, QDragLeaveEvent())
            assert files.paths == [a] and files.queue.rows.count() == 1
        else:
            QApplication.sendEvent(window, QDropEvent(pos, Qt.CopyAction, payload, Qt.LeftButton, Qt.NoModifier))
            assert files.paths == [a, b, c] and files.queue.rows.count() == 3
        assert not files.drag_rows


def test_direct_drop_uses_only_released_files_and_device(window, tmp_path):
    page = window.airdrop
    field, files = page.devices, page.files
    queued, first, second = [tmp_path / f"{n}.txt" for n in range(3)]
    for path in (queued, first, second):
        path.touch()
    files.add_paths([queued])
    field.devices[0].click()
    field.devices[1].click()
    target = field.devices[2]
    pos = target.mapTo(window, target.bubble().center().toPoint())
    calls = []
    field.direct_send.connect(lambda device, paths: calls.append((device, paths)))
    for incoming in ((first, second, first, tmp_path), (queued,)):
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(p)) for p in incoming])
        args = (Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(window, QDragEnterEvent(QPoint(25, 25), *args))
        QApplication.sendEvent(window, QDragMoveEvent(pos, *args))
        assert target.drop_target
        drop = QDropEvent(pos, *args)
        QApplication.sendEvent(window, drop)
        assert drop.isAccepted() and not target.drop_target
        assert not files.drag_rows and files.paths == [queued]
        assert field.selected == ["iPhone 15 Pro", "iPad Air"]
        assert QApplication.activeModalWidget() is None
    assert calls == [(target, (first, second)), (target, (queued,))]


def test_drag_outside_bubble_or_after_power_off_does_not_send(window, tmp_path):
    field = window.airdrop.devices
    target = field.devices[0]
    path = tmp_path / "local.txt"
    path.touch()
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(path))])
    args = (Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
    pos = target.mapTo(window, target.bubble().center().toPoint())
    calls = []
    field.direct_send.connect(lambda *args: calls.append(args))
    QApplication.sendEvent(window, QDragEnterEvent(pos, *args))
    assert target.drop_target
    QApplication.sendEvent(window, QDragLeaveEvent())
    assert not target.drop_target
    QApplication.sendEvent(window, QDragEnterEvent(pos, *args))
    corner = target.mapTo(window, target.bubble().topLeft().toPoint())
    QApplication.sendEvent(window, QDropEvent(corner, *args))
    assert window.airdrop.files.paths == [path]
    QApplication.sendEvent(window, QDragEnterEvent(pos, *args))
    window.airdrop.controls.power.click()
    QApplication.sendEvent(window, QDropEvent(pos, *args))
    assert not calls and not target.drop_target


def test_open_received_folder(window, monkeypatch):
    from frontend import airdrop
    opened = []
    monkeypatch.setattr(airdrop.QDesktopServices, "openUrl", lambda url: opened.append(url) or True)
    inbox = window.airdrop.files.inbox
    links = inbox.findChildren(QPushButton, "link")
    assert links
    for link in links:
        link.click()
        assert opened[-1] == QUrl.fromLocalFile(link.toolTip())


@pytest.mark.parametrize("size", [(800, 535), (1060, 760), (1440, 900)])
def test_rail_and_section_layout(window, size):
    window.resize(*size)
    gear = window.nav["settings"]
    assert not gear.text() and not gear.icon().isNull() and gear.toolTip()
    assert gear.x() < 24 and gear.y() + gear.height() == window.height() - 16
    for key in ("pods", "wifi", "settings", "send"):
        QTest.mouseClick(window.nav[key], Qt.LeftButton)
        QApplication.processEvents()
        assert window.page == key
        assert window.title.text() == window.nav[key].accessibleName()
        assert [k for k, b in window.nav.items() if b.isChecked()] == [key]
        assert window.tabs.isVisible() == (key == "send")
        if key == "send":
            assert window.title.geometry().right() < window.tabs.x()
        elif key == "settings":
            assert {b for b in window.findChildren(QPushButton) if b.isVisible()} == set(window.nav.values())
        else:
            page = getattr(window, key)
            assert page.isVisible() and page.width() == size[0] - 212
            assert window.wifi.edit.isVisible() == (key == "wifi")
            assert page.horizontalScrollBar().maximum() == 0
            if size[1] == 535:
                assert page.verticalScrollBar().maximum() > 0
        assert window.airdrop.isVisible() == (key == "send")
        assert window.pods.isVisible() == (key == "pods")
        assert window.wifi.isVisible() == (key == "wifi")


def test_airpods_mode_name_volume_and_settings(window):
    window.navigate("pods")
    page = window.pods
    QApplication.processEvents()
    assert page.modes.buttons.checkedId() == 2
    for index in (0, 2, 1):
        QTest.mouseClick(page.modes.buttons.button(index), Qt.LeftButton)
        assert page.modes.buttons.checkedId() == index
        assert page.modes.position == index
    drag(page.volume, (2, 20), (page.volume.width()//4, 20))
    assert page.volume.value() == 25 and page.percent.text() == "25%"
    QTest.keyClick(page.volume, Qt.Key_Right)
    assert page.volume.value() == 26
    QTest.mouseClick(page.rename, Qt.LeftButton)
    assert QApplication.activeModalWidget() is None and page.subpage.isVisible()
    entry = page.subpage.findChild(QLineEdit)
    entry.setText("   ")
    assert not page.subpage.findChild(QPushButton, "action").isEnabled()
    entry.setText("我的耳机")
    QTest.keyClick(entry, Qt.Key_Return)
    assert page.name.text() == "我的耳机" and not page.subpage.isVisible()
    for title, (_, choices, _) in page.OPTIONS.items():
        row = next(b for b in page.findChildren(QPushButton) if b.accessibleName() == title)
        row.click()
        assert QApplication.activeModalWidget() is None and page.subpage.isVisible()
        options = page.subpage.findChildren(QPushButton, "network")
        assert options[0].isChecked()
        options[1].click()
        assert page.settings[title] == choices[1] and not page.subpage.isVisible()
    window.navigate("send")
    window.navigate("pods")
    assert page.name.text() == "我的耳机" and page.volume.value() == 26
    assert page.modes.buttons.checkedId() == 1


def test_wifi_selection_power_edit_and_details(window):
    from frontend.airdrop import Toggle
    window.navigate("wifi")
    page = window.wifi
    QApplication.processEvents()
    initial = page.current
    assert page.rows[initial].mark.isVisible()
    assert page.other_list.count() == 6
    page.power.click()
    assert page.current is None and not page.connected.isVisible() and not page.others.isVisible()
    page.power.click()
    assert page.current == initial
    target = "Demo Guest"
    page.rows[target].join.click()
    QApplication.processEvents()
    assert page.current == target and page.connected_list.count() == 1
    assert page.rows[target].mark.isVisible() and not page.rows[initial].mark.isVisible()
    assert page.other_list.count() == 6
    page.edit.click()
    assert QApplication.activeModalWidget() is None and page.subpage.isVisible()
    auto = next(t for t in page.subpage.findChildren(Toggle) if t.accessibleName().endswith(target))
    auto.click()
    page.subpage.accept()
    assert not page.subpage.isVisible()
    assert target in page.auto_join
    page.power.click()
    page.power.click()
    assert page.current == target
    for expected in (None, target):
        page.rows[target].info.click()
        assert not QApplication.activeModalWidget()
        assert page.detail.name.text() == target and page.detail.isVisible()
        assert not window.title.isVisible() and not page.edit.isVisible()
        page.detail.connection.click()
        assert page.current == expected
        page.detail.back.click()
        assert window.title.isVisible() and page.edit.isVisible()
        assert page.other_list.count() + page.connected_list.count() == len(page.NETWORKS)
    assert window.airdrop.controls.power.isChecked()


def test_keyboard(window):
    for key, page in [(Qt.Key_2, "pods"), (Qt.Key_3, "wifi"), (Qt.Key_Comma, "settings"),
                      (Qt.Key_H, "history"), (Qt.Key_1, "send")]:
        QTest.keyClick(window, key, Qt.ControlModifier)
        assert window.page == page
    QTest.keyClick(window, Qt.Key_Tab)
    assert window.nav["send"].hasFocus()
    QTest.keyClick(window.focusWidget(), Qt.Key_Tab)
    QTest.keyClick(window.focusWidget(), Qt.Key_Space)
    assert window.page == "pods"
