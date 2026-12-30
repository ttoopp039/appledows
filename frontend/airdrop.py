"""Offline AirDrop interactions for the standalone appledows preview."""
import math
from pathlib import Path
from time import monotonic

from PySide6.QtCore import (
    QDateTime, QEasingCurve, QMimeData, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, Qt, QTimer,
    QUrl, QVariantAnimation, Signal,
)
from PySide6.QtGui import (
    QColor, QDesktopServices, QDrag, QFont, QIcon, QPainter, QPainterPath, QPen,
    QPixmap, QRegion,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QDialog, QFileDialog, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)


STYLES = """
QFrame#controls { background: #f5f7fa; border-radius: 16px; }
QFrame#separator { background: #dde5e8; }
QLabel#muted { color: #667682; }
QLabel#tag { color: #546573; background: #edf1f4; padding: 3px 7px; border-radius: 6px; }
QPushButton#always { background: #e9edf3; color: #45556b; }
QPushButton#always:hover { background: #dee8f7; }
QPushButton#always:checked { background: #dbeaff; color: #155fc3; }
QPushButton#dropzone, QPushButton#dropzone:hover, QPushButton#dropzone:focus,
QPushButton#dropzone:pressed { background: transparent; border: none; padding: 0; }
QPushButton#dropzone:hover QLabel#prompt, QPushButton#dropzone:focus QLabel#prompt { color: #1961be; }
QPushButton#link { padding: 0 2px; border-radius: 5px; color: #1961be; }
QPushButton#link:hover { background: #e4eeff; }
QPushButton#remove { padding: 0; text-align: center; border-radius: 14px; }
QPushButton#remove:hover { background: #e2e8f0; }
QPushButton#remove:pressed { background: #d1dceb; }
QFrame#file { background: #f5f7fa; border-radius: 12px; }
QFrame#received { background: #e7f1ff; border-radius: 14px; }
QFrame#received QLabel { color: #1961be; }
QFrame#sent { background: #eff3f8; border-radius: 14px; }
QFrame#sent QLabel { color: #49617c; }
QFrame#historyLine { background: #e9eef4; }
QPushButton#action { background: #1967ce; color: white; padding: 0 10px; text-align: center; }
QPushButton#action:hover { background: #105ab6; }
QPushButton#action:disabled { background: #e8edf0; color: #778590; }
QScrollArea, QScrollArea > QWidget > QWidget { border: 0; background: transparent; }
QScrollBar:vertical { width: 5px; background: transparent; }
QScrollBar::handle:vertical { background: #c4d0d3; border-radius: 2px; min-height: 24px; }
QScrollBar::sub-line:vertical, QScrollBar::add-line:vertical { height: 0; }
"""


def typeface(size, weight=QFont.Normal):
    f = QFont()
    f.setFamilies(["Segoe UI", "Microsoft YaHei UI"])
    f.setPixelSize(size)
    f.setWeight(weight)
    return f


def label(text, size=14, style="", weight=QFont.Normal):
    item = QLabel()
    item.setTextFormat(Qt.PlainText)
    item.setText(text)
    item.setFont(typeface(size, weight))
    item.setObjectName(style)
    return item


def button(text, style, callback, height=32):
    item = QPushButton(text)
    item.setObjectName(style)
    item.setFont(typeface(13, QFont.Medium))
    item.setFixedHeight(height)
    item.setCursor(Qt.PointingHandCursor)
    item.setFocusPolicy(Qt.TabFocus)
    item.clicked.connect(lambda: callback())
    return item


def layout(parent=None, *, vertical=False, spacing=0, margin=(0, 0, 0, 0)):
    result = (QVBoxLayout if vertical else QHBoxLayout)(parent)
    result.setSpacing(spacing)
    result.setContentsMargins(*margin)
    return result


def graphic(content, width, height=None, view="0 0 24 24"):
    height = height or width
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view}">{content}</svg>'
    pixmap = QPixmap(width * 3, height * 3)
    pixmap.fill(Qt.transparent)
    with QPainter(pixmap) as painter:
        QSvgRenderer(svg.encode()).render(painter)
    pixmap.setDevicePixelRatio(3)
    return pixmap


def line_icon(path, size=20, color="#206bc9"):
    return graphic(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="1.75" '
                   'stroke-linejoin="round" stroke-linecap="round"/>', size)


class Toggle(QAbstractButton):
    def __init__(self):
        super().__init__()
        self.setAccessibleName("开启 AirDrop")
        self.setFixedSize(54, 36)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCheckable(True)
        self.setChecked(True)
        self.offset = 1.
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(160)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(self._move)
        self.toggled.connect(self._animate)

    def _animate(self, on):
        self.animation.stop()
        self.animation.setStartValue(self.offset)
        self.animation.setEndValue(float(on))
        self.animation.start()

    def _move(self, offset):
        self.offset = offset
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#287def" if self.isChecked() else "#c3cbd1"))
            p.drawRoundedRect(QRectF(3, 4, 48, 28), 14, 14)
            knob = QRectF(5 + 20 * self.offset, 6, 24, 24)
            p.setBrush(QColor(0, 0, 0, 35))
            p.drawEllipse(knob.translated(0, 1))
            p.setBrush(QColor("#d9ebff") if self.hasFocus() else Qt.white)
            p.drawEllipse(knob)


class Minutes(QSlider):
    activated = Signal()

    def __init__(self):
        super().__init__(Qt.Horizontal)
        self.setRange(1, 6)
        self.setValue(3)
        self.setPageStep(1)
        self.setAccessibleName("开启时间，每格五分钟")
        self.setFocusPolicy(Qt.TabFocus)
        self.setMinimumWidth(145)
        self.setFixedHeight(48)
        self.setCursor(Qt.PointingHandCursor)
        self.timed = True
        self.thumb_opacity = 1.
        self.fade = QVariantAnimation(self)
        self.fade.setDuration(150)
        self.fade.setEasingCurve(QEasingCurve.OutCubic)
        self.fade.valueChanged.connect(self._fade_thumb)

    def _fade_thumb(self, value):
        self.thumb_opacity = value
        self.update()

    def set_timed(self, timed):
        if self.timed == timed:
            return
        self.timed = timed
        self.fade.stop()
        self.fade.setStartValue(self.thumb_opacity)
        self.fade.setEndValue(float(timed))
        self.fade.start()
        self.update()

    def _choose(self, x):
        self.setValue(1 + round(5 * (x - 12) / (self.width() - 24)))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            previous = self.value()
            self._choose(event.position().x())
            if previous == self.value():
                self.activated.emit()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._choose(event.position().x())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._choose(event.position().x())

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            start, end = 12, self.width() - 12
            step = (end - start) / 5
            blue, grey = QColor("#2476e4"), QColor("#c3cbd1")
            y = 15
            p.setPen(QPen(grey, 4, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(start, y, end, y)
            if self.timed:
                p.setPen(QPen(blue, 4, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(start, y), QPointF(start + step * (self.value()-1), y))
            for i in range(6):
                x = start + step * i
                current = self.timed and self.value() == i + 1
                p.setPen(Qt.NoPen)
                p.setBrush(blue if self.timed and i < self.value() else QColor("#a6b4c4"))
                p.drawEllipse(QPointF(x, y), 3.5, 3.5)
                if self.value() == i + 1 and self.thumb_opacity:
                    p.save()
                    p.setOpacity(self.thumb_opacity)
                    if self.hasFocus() and self.timed:
                        p.setBrush(QColor("#cfe2fe"))
                        p.drawEllipse(QPointF(x, y), 12, 12)
                    p.setPen(QPen(blue if self.timed else grey, 3))
                    p.setBrush(Qt.white)
                    p.drawEllipse(QPointF(x, y), 7, 7)
                    p.restore()
                p.setPen(QColor("#155fc3") if current else QColor("#566771"))
                p.setFont(typeface(12, QFont.Bold if current else QFont.Normal))
                p.drawText(QRectF(x-12, 24, 24, 21), Qt.AlignCenter, str((i+1)*5))


class Controls(QFrame):
    def __init__(self, preview=True):
        super().__init__()
        self.setObjectName("controls")
        self.setFixedHeight(74)
        line = layout(self, spacing=14, margin=(18, 0, 14, 0))
        title = layout(vertical=True, spacing=1)
        title.addWidget(label("开启 AirDrop", 16, weight=QFont.DemiBold))
        self.status = label("", 12, "muted")
        title.addWidget(self.status)
        title.setAlignment(Qt.AlignVCenter)
        line.addLayout(title, 5)
        self.power = Toggle()
        line.addWidget(self.power)
        divider = QFrame()
        divider.setObjectName("separator")
        divider.setFixedSize(1, 36)
        line.addWidget(divider)
        self.unit = label("时长（分钟）", 13, "muted")
        line.addWidget(self.unit)
        self.minutes = Minutes()
        line.addWidget(self.minutes, 5)
        self.always = button("持续", "always", self.choose_always, 36)
        self.always.setCheckable(True)
        self.always.setAccessibleName("持续开启")
        self.always.setToolTip("持续开启，再次点击恢复定时")
        self.always.setIcon(QIcon(line_icon(
            "M12 12C8 5 2 6 2 12S8 19 12 12S22 5 22 12S16 19 12 12", 18)))
        self.always.setFixedWidth(84)
        line.addWidget(self.always)
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.tick)
        self.minutes.valueChanged.connect(self.choose_time)
        self.minutes.activated.connect(self.choose_time)
        self.power.toggled.connect(self.restart)
        if preview:
            self.restart()

    def resizeEvent(self, event):
        self.unit.setText("时长（分钟）" if self.width() >= 620 else "分钟")
        super().resizeEvent(event)

    def choose_time(self):
        self.always.setChecked(False)
        self.enable_or_restart()

    def choose_always(self):
        if not self.power.isChecked():
            # A click while off always requests continuous mode, even if it was
            # also the last active mode before the power switch was turned off.
            self.always.setChecked(True)
        self.enable_or_restart()

    def enable_or_restart(self):
        if self.power.isChecked():
            self.restart()
        else:
            self.power.setChecked(True)

    def restart(self):
        self.timer.stop()
        self.minutes.set_timed(self.power.isChecked() and not self.always.isChecked())
        if not self.power.isChecked():
            self.status.setText("已关闭")
        elif self.always.isChecked():
            self.status.setText("持续开启")
        else:
            self.deadline = monotonic() + self.minutes.value() * 300
            self.timer.start()
            self.tick()

    def tick(self):
        seconds = math.ceil(self.deadline - monotonic())
        if seconds <= 0:
            self.power.setChecked(False)
        else:
            self.status.setText(f"剩余 {seconds // 60:02}:{seconds % 60:02}")


DEVICES = (
    ("iPhone 15 Pro", "phone"),
    ("iPad Air", "tablet"),
    ("MacBook Air", "laptop"),
    ("iMac", "desktop"),
    ("iPhone 13", "phone"),
)


def device_icon(kind):
    if kind not in ("phone", "tablet", "laptop", "desktop"):
        return graphic('<circle cx="32" cy="22" r="17" stroke="#3b506b" stroke-width="2.4" fill="white"/>'
                       '<path d="M26 18a6 6 0 1 1 8 6l-2 3m0 3v2" stroke="#3b506b" stroke-width="2.4" fill="none"/>',
                       64, 46, "0 0 64 46")
    screen, detail = {
        "phone": ('x="21" y="2" width="22" height="42" rx="5"', "M29 5h6M29 41h6"),
        "tablet": ('x="16" y="2" width="32" height="42" rx="4"', "M28 41h8"),
        "laptop": ('x="8" y="8" width="48" height="29" rx="3"', "M3 39h58l-4 2H7Z"),
        "desktop": ('x="6" y="3" width="52" height="33" rx="3"', "M7 30h50M29 36l-1 6h8l-1-6M24 43h16"),
    }[kind]
    return graphic(f"""
      <g stroke="#3b506b" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round">
        <rect {screen} fill="#ffffff"/><path d="{detail}" fill="#d6e4f5"/>
      </g>""", 64, 46, "0 0 64 46")


def motion_enabled():
    return QApplication.platformName() != "offscreen" and QApplication.isEffectEnabled(Qt.UI_General)


class BubbleBurst(QWidget):
    """A non-interactive snapshot so a departing device can be retired immediately."""
    DURATION_MS = 380

    def __init__(self, device):
        super().__init__(device.parentWidget())
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setGeometry(device.geometry().adjusted(-32, -32, 32, 32))
        ratio = device.devicePixelRatioF()
        self.picture = QPixmap(device.size() * ratio)
        self.picture.setDevicePixelRatio(ratio)
        self.picture.fill(Qt.transparent)
        device.render(self.picture, QPoint(), QRegion(), QWidget.DrawChildren)
        self.center = device.bubble().center() + QPointF(32, 32)
        self.radius = device.bubble().width() * min(1., device.progress) / 2
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(self.DURATION_MS)
        self.animation.setStartValue(0.)
        self.animation.setEndValue(1.)
        self.animation.valueChanged.connect(lambda _: self.update())

    def paintEvent(self, event):
        t = self.animation.currentValue()
        # Brief tension, then a hole opens through the film and breaks up the rim.
        burst = max(0., (t - .16) / .84)
        spread = 1 - (1 - burst) ** 3
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            p.translate(self.center)
            if burst < .32:
                p.save()
                scale = 1 + .07 * min(1., t / .16)
                p.scale(scale, scale)
                cut = QPainterPath()
                cut.addRect(QRectF(self.rect()).translated(-self.center))
                hole = self.radius * burst * 4
                cut.addEllipse(QPointF(), hole, hole)
                p.setClipPath(cut)
                p.setOpacity(1 - burst / .32)
                p.drawPixmap(QPointF(32, 32) - self.center, self.picture)
                p.restore()
            if not burst:
                return
            p.setOpacity(min(1., burst * 12) * (1 - burst) ** 1.5)
            rim = self.radius * (1.05 + .24 * spread)
            p.setPen(QPen(QColor("#88baf3"), 1.8 * (1 - burst), Qt.SolidLine, Qt.RoundCap))
            for i in range(6):
                p.drawArc(QRectF(-rim, -rim, 2*rim, 2*rim), (i*60 + 8)*16,
                          round(51 * (1 - spread) * 16))
            p.setPen(Qt.NoPen)
            for i in range(10):
                angle = math.tau * i / 10 + .15 * math.sin(i * 4)
                distance = self.radius + (14 + i * 7 % 15) * spread
                point = QPointF(math.cos(angle), math.sin(angle)) * distance
                point.setY(point.y() + 6 * burst**2)
                size = (1.8 + i % 3 * .65) * (1 - burst)
                p.setBrush(QColor("#5599e7" if i % 2 else "#87bbf4"))
                p.drawEllipse(point, size, size)


class BubbleButton(QAbstractButton):
    """Shared entrance and exit timing for AirDrop and headphone discovery."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.progress = 1.
        self.pop = QVariantAnimation(self)
        self.pop.setDuration(360)
        self.pop.setStartValue(0.)
        self.pop.setEndValue(1.)
        curve = QEasingCurve(QEasingCurve.OutBack)
        curve.setOvershoot(1.25)
        self.pop.setEasingCurve(curve)
        self.pop.valueChanged.connect(self.set_progress)
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self.pop.start)

    def set_progress(self, value):
        self.progress = value
        self.update()

    def appear(self, delay=0):
        self.delay.stop()
        self.pop.stop()
        if not motion_enabled():
            self.set_progress(1.)
            return
        self.set_progress(0.)
        self.delay.start(delay)

    def hideEvent(self, event):
        self.delay.stop()
        self.pop.stop()


class Device(BubbleButton):
    def __init__(self, parent, name, kind):
        super().__init__(parent)
        self.setAccessibleName(name)
        self.setText(name)
        self.setCheckable(True)
        self.setToolTip(name)
        self.picture = device_icon(kind)
        self.drop_target = False
        self.job_status = ""
        self.fraction = None
        self.delivery = QVariantAnimation(self)
        self.delivery.setDuration(2200)
        self.delivery.setStartValue(0.)
        self.delivery.setKeyValueAt(.6, 1.)
        self.delivery.setEndValue(1.)
        self.delivery.valueChanged.connect(lambda _: self.update())
        self.delivery.finished.connect(self.update)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.delivery.stop()

    def bubble(self):
        diameter = max(1, min(self.width() - 10, self.height() - 29))
        return QRectF((self.width() - diameter) / 2, 4, diameter, diameter)

    def on_bubble(self, pos):
        circle = self.bubble()
        delta = QPointF(pos) - circle.center()
        return QPointF.dotProduct(delta, delta) <= (circle.width() / 2) ** 2

    def hitButton(self, pos):
        return self.on_bubble(pos) or (pos.y() > self.bubble().bottom() and self.rect().contains(pos))

    # The field handles pointer gestures, including ones that begin on a device.
    def mousePressEvent(self, event):
        event.ignore()

    def mouseReleaseEvent(self, event):
        event.ignore()

    def mouseMoveEvent(self, event):
        event.ignore()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            checked = self.isChecked()
            blue = QColor("#2476e4")
            circle = self.bubble()
            center = circle.center()
            p.setOpacity(min(1., self.progress))
            p.save()
            p.translate(center)
            p.scale(self.progress, self.progress)
            p.translate(-center)
            active = checked or self.drop_target
            p.setPen(QPen(blue, 3 if self.drop_target else 1.6) if active or self.hasFocus() else Qt.NoPen)
            p.setBrush(QColor("#c1dcff" if self.drop_target else "#dcecff" if checked else
                              "#e7effb" if self.underMouse() else "#f2f5fa"))
            p.drawEllipse(circle)
            height = round(circle.height() * .51)
            target = QRect(0, 0, round(height * 64 / 46), height)
            target.moveCenter(center.toPoint())
            p.drawPixmap(target, self.picture)
            p.restore()
            name = self.text()
            if not self.job_status and hasattr(self, "fade_result") and self.fade_result.isActive():
                name = self.outcome
            if self.job_status and not self.drop_target:
                name = self.job_status
                if self.fraction is not None:
                    p.setPen(QPen(blue, 2.5, Qt.SolidLine, Qt.RoundCap))
                    p.drawArc(circle, 90 * 16, -round(self.fraction * 360 * 16))
            elif self.delivery.state() == QVariantAnimation.Running and not self.drop_target:
                fraction = self.delivery.currentValue()
                p.setPen(QPen(blue, 2.5, Qt.SolidLine, Qt.RoundCap))
                p.drawArc(circle, 90 * 16, -round(fraction * 360 * 16))
                name = "模拟投送中" if fraction < 1 else "模拟完成"
                active = True
            p.setFont(typeface(13, QFont.Medium))
            p.setPen(QColor("#155fc3" if active else "#34444f"))
            name = p.fontMetrics().elidedText(name, Qt.ElideRight, self.width()-2)
            p.drawText(QRect(0, self.height()-22, self.width(), 20), Qt.AlignCenter, name)


class DeviceField(QWidget):
    selection_changed = Signal()
    direct_send = Signal(object, tuple)
    shutdown_finished = Signal()
    bursts_finished = Signal()

    def __init__(self, preview=True):
        super().__init__()
        self.setAccessibleName("附近设备，单击或拖动框选")
        self.setMinimumHeight(152)
        self.setCursor(Qt.CrossCursor)
        self.origin = None
        self.target = None
        self.devices = []
        self.bursts = set()
        self.band = QFrame(self)
        self.band.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.band.setStyleSheet("border: 1px solid #3989d5; background: rgba(60,143,233,38);")
        self.band.hide()
        self.hint = label("", 12, "muted")
        self.hint.setParent(self)
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.selection_changed.connect(self.describe)
        if preview:
            self.direct_send.connect(self.simulate_send)
        self.notice = QTimer(self)
        self.notice.setSingleShot(True)
        self.notice.timeout.connect(self.describe)
        for name, kind in DEVICES if preview else ():
            self.add_device(name, kind)

    def add_device(self, name, kind):
        device = Device(self, name, kind)
        occupied = {d.slot for d in self.devices}
        device.slot = next(i for i in range(len(occupied)+1) if i not in occupied)
        device.toggled.connect(self.selection_changed)
        self.devices.append(device)
        self.arrange()
        self.band.raise_()
        if self.isEnabled():
            device.show()
            if self.isVisible():
                device.appear()
        self.describe()
        return device

    def burst(self, device):
        if device.isVisible() and device.progress > 0 and motion_enabled():
            effect = BubbleBurst(device)
            self.bursts.add(effect)
            effect.animation.finished.connect(lambda: self.finish_burst(effect))
            effect.show()
            effect.animation.start()
        device.hide()

    def finish_burst(self, effect):
        self.bursts.remove(effect)
        effect.hide()
        effect.deleteLater()
        if not self.bursts:
            self.bursts_finished.emit()
            if not self.isEnabled():
                self.shutdown_finished.emit()

    def remove_device(self, device):
        if device not in self.devices:
            return
        self.burst(device)
        if self.target is device:
            self.highlight_target(None)
        self.devices.remove(device)
        device.deleteLater()
        self.arrange()
        self.selection_changed.emit()

    def simulate_departure(self):
        name, kind = DEVICES[-1]
        device = next((d for d in self.devices if d.text() == name), None)
        if self.isEnabled() and device is not None:
            self.remove_device(device)
            QTimer.singleShot(2000, self, lambda: self.add_device(name, kind))

    def shutdown(self):
        self.cancel_selection()
        self.notice.stop()
        self.highlight_target(None)
        self.hint.hide()
        for device in self.devices:
            self.burst(device)
            device.setChecked(False)
        self.setEnabled(False)
        if not self.bursts:
            self.shutdown_finished.emit()

    def reopen(self):
        self.setEnabled(True)
        for effect in list(self.bursts):
            effect.animation.stop()
            self.finish_burst(effect)
        self.hide()
        for device in self.devices:
            device.show()
        self.arrange()
        self.describe()
        self.show()

    @property
    def selected(self):
        return [d.text() for d in self.devices if d.isChecked()]

    def describe(self):
        if self.target:
            self.hint.setText(f"松开以直接投送给 {self.target.text()}  ·  离线模拟")
            return
        if self.notice.isActive():
            self.hint.setText(self.last_send)
            return
        count = len(self.selected)
        self.hint.setText(f"已选择 {count} 台示例设备" if count else "示例设备  ·  单击选择或拖动框选")

    def target_at(self, window_pos):
        if not self.isVisible() or not self.isEnabled():
            return None
        for device in self.devices:
            point = device.mapFrom(self.window(), window_pos)
            if device.isVisible() and device.progress > 0 and device.on_bubble(point):
                return device
        return None

    def highlight_target(self, target):
        if self.target is target:
            return
        if self.target:
            self.target.drop_target = False
            self.target.update()
        self.target = target
        if target:
            target.drop_target = True
            target.update()
        self.describe()

    def simulate_send(self, device, paths):
        self.last_send = f"离线模拟  ·  {len(paths)} 个文件 → {device.text()}"
        self.notice.start(2600)
        self.describe()
        device.delivery.stop()
        device.delivery.start()

    def showEvent(self, event):
        for index, device in enumerate(self.devices):
            if not device.isHidden():
                device.appear(min(index, 5) * 50)

    def hideEvent(self, event):
        self.cancel_selection()

    def cancel_selection(self):
        self.band.hide()
        self.origin = None

    def resizeEvent(self, event):
        self.arrange()

    def arrange(self):
        area = self.contentsRect()
        show_hint = area.height() >= 212
        self.hint.setVisible(show_hint and self.isEnabled())
        self.hint.setGeometry(area.x(), area.bottom()-22, area.width(), 20)
        usable = area.height() - (23 if show_hint else 0)
        center = area.topLeft() + QPoint(area.width()//2, usable//2)
        count = len(self.devices)
        if count <= 7:
            dx = min(184, round(area.width() * .195))
            dy = min(68, usable//4)
            w, h = min(126, dx-2), min(116, usable//2-3)
            offsets = [(0, 0), (-dx, -dy), (dx, -dy), (-dx, dy), (dx, dy),
                       (-2*dx, 0), (2*dx, 0)]
            # Keep the other bubbles in their slots while one bursts.
            if any(d.slot >= len(offsets) for d in self.devices):
                for i, device in enumerate(self.devices):
                    device.slot = i
            offsets = [offsets[d.slot] for d in self.devices]
        else:
            columns = min(count, max(4, area.width()//100, math.ceil(count / max(1, usable//76))))
            rows = math.ceil(count/columns)
            w, h = area.width()//columns, usable//rows
            offsets = []
            for i in range(count):
                row, col = divmod(i, columns)
                length = min(columns, count - row*columns)
                offsets.append(((2*col-length+1)*w//2, (2*row-rows+1)*h//2))
        for d, (x, y) in zip(self.devices, offsets):
            d.setGeometry(center.x()+x-w//2, center.y()+y-h//2, w, h)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.origin = event.position().toPoint()

    def selection_box(self, end):
        # QRect.normalized() drops both endpoints on axes dragged in reverse.
        left, right = sorted((self.origin.x(), end.x()))
        top, bottom = sorted((self.origin.y(), end.y()))
        return QRect(QPoint(left, top), QPoint(right, bottom)).intersected(self.rect())

    def mouseMoveEvent(self, event):
        if self.origin is not None:
            pos = event.position().toPoint()
            if (pos - self.origin).manhattanLength() >= QApplication.startDragDistance():
                self.band.setGeometry(self.selection_box(pos))
                self.band.show()

    def mouseReleaseEvent(self, event):
        if self.origin is None or event.button() != Qt.LeftButton:
            return
        end = event.position().toPoint()
        if (end - self.origin).manhattanLength() < QApplication.startDragDistance():
            for d in self.devices:
                if d.hitButton(self.origin - d.pos()):
                    d.click()
                    break
        else:
            box = self.selection_box(end)
            group = [d for d in self.devices if box.contains(d.pos() + d.bubble().center().toPoint())]
            checked = not all(d.isChecked() for d in group)
            for d in group:
                d.setChecked(checked)
        self.cancel_selection()


FOLDER = "M2 7V5a2 2 0 0 1 2-2h5l2.5 3H20a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2ZM2 9h20"


class FileName(QLabel):
    def __init__(self, path, draggable=False):
        super().__init__()
        self.path = path
        self.draggable = draggable
        self.start = None
        if draggable:
            self.setCursor(Qt.OpenHandCursor)
        self.setTextFormat(Qt.PlainText)
        self.setAccessibleName(path.name)
        self.setToolTip(str(path))
        self.setFont(typeface(14, QFont.DemiBold))
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def resizeEvent(self, event):
        metrics = self.fontMetrics()
        name = self.accessibleName()
        text = metrics.elidedText(name, Qt.ElideMiddle, self.width())
        suffix = Path(name).suffix
        if suffix and not text.endswith(suffix):
            space = self.width() - metrics.horizontalAdvance(suffix)
            if space >= metrics.horizontalAdvance("…"):
                text = metrics.elidedText(name[:-len(suffix)], Qt.ElideRight, space) + suffix
        self.setText(text)

    def mousePressEvent(self, event):
        if self.draggable and event.button() == Qt.LeftButton:
            self.start = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self.start is None or not event.buttons() & Qt.LeftButton:
            return
        if (event.position().toPoint() - self.start).manhattanLength() < QApplication.startDragDistance():
            return
        self.start = None
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(self.path))])
        drag = QDrag(self)
        drag.setMimeData(data)
        drag.setPixmap(self.grab())
        drag.exec(Qt.CopyAction)


def reveal(path):
    if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent))):
        QMessageBox.warning(None, "无法打开所在位置", str(path.parent))


def reveal_button(path):
    link = button("打开所在位置", "link", lambda: reveal(path), 25)
    link.setAutoDefault(False)
    link.setAccessibleName("打开所在位置 " + path.name)
    link.setToolTip(str(path.parent))
    return link


class TransferHistory(QWidget):
    def __init__(self, gutter):
        super().__init__()
        self.setStyleSheet(STYLES)
        self.setAccessibleName("传输记录（示例）")
        column = layout(self, vertical=True, margin=(gutter, 12, gutter, 12))
        here = Path(__file__).parent
        docs = here.parent / "docs"
        now = QDateTime.currentDateTime()
        # Illustrative transfer times, independent of the files' modification times.
        samples = [
            (now.addSecs(-8 * 60), True, here / "appledows.svg", "iPhone 15 Pro"),
            (now.addSecs(-5 * 3600), True, docs / "demo-wifi.png", "MacBook Air"),
            (now.addSecs(-47 * 60), False, docs / "contract.md", "iPad Air"),
            (now.addSecs(-26 * 3600), False, docs / "demo-pods.png", "iMac"),
        ]
        for index, sample in enumerate(sorted(samples, key=lambda item: item[0], reverse=True)):
            if index:
                divider = QFrame()
                divider.setObjectName("historyLine")
                divider.setFixedHeight(1)
                column.addWidget(divider)
            column.addWidget(self.record(*sample))
        column.addStretch()

    @staticmethod
    def record(when, received, path, peer, *, live=False):
        row = QWidget()
        row.setFixedHeight(92)
        line = layout(row, spacing=16, margin=(6, 0, 6, 0))
        badge = QFrame()
        badge.setObjectName("received" if received else "sent")
        badge.setFixedSize(54, 54)
        stack = layout(badge, vertical=True, spacing=2)
        stack.setAlignment(Qt.AlignCenter)
        icon = label("")
        arrow = "M12 3v12m-5-5 5 5 5-5" if received else "M12 15V3M7 8l5-5 5 5"
        icon.setPixmap(line_icon("M3 14v6h18v-6" + arrow, 20, "#1961be" if received else "#49617c"))
        stack.addWidget(icon, 0, Qt.AlignCenter)
        stack.addWidget(label("接收" if received else "发送", 12, weight=QFont.Medium), 0, Qt.AlignCenter)
        line.addWidget(badge)
        info = layout(vertical=True, spacing=5)
        info.setAlignment(Qt.AlignVCenter)
        name = FileName(path)
        name.setFont(typeface(15, QFont.DemiBold))
        info.addWidget(name)
        details = peer if live or not path.is_file() else f"{peer}  ·  {path.stat().st_size / 1024:.1f} KB"
        row.details = label(details, 13, "muted")
        row.details.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        info.addWidget(row.details)
        row.title = name
        line.addLayout(info, 1)
        line.addWidget(label(when.toString("yyyy-MM-dd  HH:mm"), 13, "muted"))
        link = row.link = reveal_button(path)
        link.setFixedHeight(32)
        link.setIcon(QIcon(line_icon(FOLDER, 16, "#1961be")))
        line.addWidget(link)
        return row


class FileList(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMinimumHeight(56)
        self.setWidget(QWidget())
        self.rows = layout(self.widget(), vertical=True, spacing=8)
        self.rows.setAlignment(Qt.AlignTop)

    def add_file(self, path, *, received=False, remove=None, created=None):
        row = QFrame()
        row.setObjectName("file")
        row.setFixedHeight(66)
        line = layout(row, spacing=10, margin=(12, 0, 12, 0))
        image = label("")
        if path.suffix.lower() in (".svg", ".png", ".jpg", ".jpeg", ".webp"):
            image.setPixmap(line_icon("M3 5h18v14H3zM3 16l6-6 5 5 3-3 4 4M16 9h.1", 26, "#447ec2"))
        else:
            image.setPixmap(line_icon("M5 2h9l5 5v15H5zM14 2v6h5M9 12h6M9 16h4", 25, "#657c91"))
        line.addWidget(image)
        info = layout(vertical=True, margin=(0, 8, 0, 7))
        info.addWidget(FileName(path, draggable=remove is not None))
        info.addWidget(reveal_button(path), 0, Qt.AlignRight if received else Qt.AlignLeft)
        line.addLayout(info, 1)
        if received:
            date = QDateTime.fromSecsSinceEpoch(int(created if created is not None else path.stat().st_mtime))
            time = label(date.toString("HH:mm"), 13, "muted")
            time.setToolTip(date.toString("yyyy-MM-dd HH:mm"))
            line.addWidget(time)
        elif remove:
            close = button("", "remove", lambda: remove(path, row), 28)
            close.setFixedWidth(28)
            close.setIcon(QIcon(line_icon("M6 6l12 12M6 18L18 6", 16, "#667682")))
            close.setAccessibleName("移除 " + path.name)
            close.setToolTip("从待发列表移除")
            line.addWidget(close)
        self.rows.addWidget(row)
        return row

    def discard(self, row):
        self.rows.removeWidget(row)
        row.hide()
        row.deleteLater()


class FilePrompt(QWidget):
    def __init__(self, path, title, hint):
        super().__init__()
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        prompt = layout(self, vertical=True, spacing=4)
        prompt.addStretch(2)
        self.icon = label("")
        self.icon.setPixmap(line_icon(path, 38, "#5b82b4"))
        prompt.addWidget(self.icon, 0, Qt.AlignCenter)
        prompt.addWidget(label(title, 15, "prompt", QFont.DemiBold), 0, Qt.AlignCenter)
        self.hint = label(hint, 12, "muted")
        prompt.addWidget(self.hint, 0, Qt.AlignCenter)
        prompt.addStretch(3)


class Files(QWidget):
    def __init__(self, devices, preview=True):
        super().__init__()
        self.devices = devices
        self.paths = []
        self.drag_rows = []
        body = layout(self, spacing=28)
        left = layout(vertical=True, spacing=10)
        right = layout(vertical=True, spacing=10)
        body.addLayout(left, 1)
        body.addLayout(right, 1)
        header = self.heading(right, "发送文件", "M3 10L21 3l-7 18-3-8-8-3zM11 13L21 3")
        self.add_more = button("添加文件", "link", self.pick, 28)
        header.addWidget(self.add_more)
        heading = self.heading(left, "接收文件", "M3 14v6h18v-6M12 3v12m-5-5 5 5 5-5")
        demo = self.tag = label("示例" if preview else "", 12, "tag")
        if preview:
            demo.setToolTip("使用项目内的示例文件，时间为文件修改时间")
        heading.addWidget(demo)

        self.zone = button("", "dropzone", self.pick)
        self.zone.setMinimumHeight(105)
        self.zone.setMaximumHeight(16777215)
        self.zone.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.zone.setAccessibleName("添加待发文件")
        self.send_prompt = FilePrompt(FOLDER, "拖入文件或点击添加", "可拖到窗口内任意位置")
        layout(self.zone).addWidget(self.send_prompt)
        right.addWidget(self.zone, 1)
        self.queue = FileList()
        right.addWidget(self.queue, 1)
        self.review = button("预览发送", "action", self.summary, 36)
        right.addWidget(self.review)
        self.inbox = FileList()
        left.addWidget(self.inbox, 1)
        history = "M3 10a9 9 0 1 1 1.2 7M3 5v5h5M12 7v5l3.5 2"
        self.empty_inbox = FilePrompt(history, "暂无接收记录", "收到的文件会显示在这里")
        left.addWidget(self.empty_inbox, 1)
        here = Path(__file__).parent
        samples = [here / "appledows.svg", here.parent / "docs/demo-wifi.png", here / "DESIGN.md"]
        for path in sorted(filter(Path.is_file, samples), key=lambda p: p.stat().st_mtime, reverse=True) if preview else ():
            self.inbox.add_file(path, received=True)
        self.update_inbox()
        self.devices.selection_changed.connect(self.update_queue)
        self.update_queue()

    def update_inbox(self):
        full = bool(self.inbox.rows.count())
        self.inbox.setVisible(full)
        self.empty_inbox.setVisible(not full)

    def heading(self, column, text, path):
        heading = layout(spacing=8)
        icon = label("")
        icon.setPixmap(line_icon(path, 21))
        heading.addWidget(icon)
        title = label(text, 16, weight=QFont.DemiBold)
        title.setFixedHeight(28)
        heading.addWidget(title, 1)
        column.addLayout(heading)
        return heading

    def resizeEvent(self, event):
        for prompt in (self.empty_inbox, self.send_prompt):
            prompt.icon.setVisible(self.height() > 165)
            prompt.hint.setVisible(self.width() > 500)

    def pick(self):
        files, _ = QFileDialog.getOpenFileNames(self, "选择待发送的文件")
        self.add_paths(map(Path, files))

    def add_paths(self, paths):
        for path in self.new_files(paths):
            self.paths.append(path)
            self.queue.add_file(path, remove=self.remove)
        self.update_queue()

    def new_files(self, paths):
        return [p for p in dict.fromkeys(paths) if p not in self.paths and p.is_file()]

    def preview_drag(self, paths):
        self.clear_drag()
        self.drag_rows = [self.queue.add_file(p) for p in self.new_files(paths)]
        self.update_queue()
        if self.drag_rows:
            self.queue.ensureWidgetVisible(self.drag_rows[0])

    def clear_drag(self):
        for row in self.drag_rows:
            self.queue.discard(row)
        self.drag_rows.clear()
        self.update_queue()

    def remove(self, path, row):
        self.paths.remove(path)
        self.queue.discard(row)
        self.update_queue()

    def update_queue(self):
        dragging = bool(self.drag_rows)
        full = bool(self.paths) or dragging
        self.add_more.setVisible(full and not dragging)
        self.zone.setVisible(not full)
        self.queue.setVisible(full)
        self.review.setVisible(full)
        count = len(self.devices.selected)
        self.review.setEnabled(count > 0 and not dragging)
        if self.devices.target and full:
            self.review.setEnabled(False)
            self.review.setText(f"松开以投送给 {self.devices.target.text()}")
        elif dragging:
            self.review.setText(f"松开以添加 {len(self.drag_rows)} 个文件")
        elif count:
            self.review.setText(f"预览发送   {len(self.paths)} 个文件 → {count} 台设备")
        else:
            self.review.setText("请先选择设备")

    def summary(self):
        confirmation = QDialog(self)
        confirmation.setWindowTitle("投送预览")
        confirmation.setStyleSheet("QDialog { background: white; }")
        column = layout(confirmation, vertical=True, spacing=12, margin=(20, 20, 20, 20))
        targets = label("、".join(self.devices.selected), 15, weight=QFont.DemiBold)
        targets.setWordWrap(True)
        column.addWidget(targets)
        files = FileList()
        for path in self.paths:
            files.add_file(path)
        column.addWidget(files, 1)
        footer = layout()
        footer.addWidget(label("仅供预览，不会发送文件", 13, "muted"), 1)
        close = button("关闭", "action", confirmation.accept)
        close.setDefault(True)
        close.setFocus()
        footer.addWidget(close)
        column.addLayout(footer)
        confirmation.resize(410, 146 + min(len(self.paths), 5) * 74)
        confirmation.exec()
        confirmation.deleteLater()


class AirDrop(QWidget):
    def __init__(self, gutter=0, *, components=None):
        super().__init__()
        self.gutter = gutter
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setStyleSheet(STYLES)
        controls, field, files = components or (Controls, DeviceField, Files)
        self.controls = controls()
        self.devices = field()
        self.off = label("开启 AirDrop 后可选择示例设备", 14, "muted")
        self.off.setAlignment(Qt.AlignCenter)
        opacity = QGraphicsOpacityEffect(self.off)
        self.off.setGraphicsEffect(opacity)
        self.off_fade = QPropertyAnimation(opacity, b"opacity", self)
        self.off_fade.setDuration(BubbleBurst.DURATION_MS)
        self.off_fade.setStartValue(0.)
        self.off_fade.setEndValue(1.)
        self.off_fade.setEasingCurve(QEasingCurve.InOutSine)
        self.off.hide()
        self.files = files(self.devices)
        for widget in (self.controls, self.devices, self.off, self.files):
            widget.setParent(self)
        self.devices.shutdown_finished.connect(self.devices.hide)
        self.devices.shutdown_finished.connect(self.show_off_message)
        if components is None:
            self.controls.power.toggled.connect(self.power_changed)

    def show_off_message(self):
        self.off_fade.stop()
        if self.isVisible() and motion_enabled():
            self.off_fade.start()
        else:
            self.off.graphicsEffect().setOpacity(1.)
        self.off.show()

    def power_changed(self, enabled):
        if enabled:
            self.off_fade.stop()
            self.off.hide()
            self.devices.reopen()
        else:
            self.devices.shutdown()
            self.files.update_queue()

    def resizeEvent(self, event):
        narrow = self.width() - 2 * self.gutter < 670
        top, gap, bottom = (8, 5, 10) if narrow or self.height() < 530 else (15, 10, 24)
        pad = self.gutter + (0 if narrow else 18)
        width = self.width() - 2 * pad
        self.controls.setGeometry(pad, top, width, self.controls.height())
        start = top + self.controls.height()
        available = self.height() - start - bottom - 2 * gap
        end = start + round(available * .48) + 2 * gap
        # The full strip accepts gestures. Only the bubble layout is inset.
        self.devices.setContentsMargins(pad, gap, pad, gap)
        self.devices.setGeometry(0, start, self.width(), end - start)
        self.off.setGeometry(self.devices.geometry())
        self.files.setGeometry(pad, end, width, self.height() - bottom - end)
