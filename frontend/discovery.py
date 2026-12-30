"""AirPods discovery surface. Device keys are scoped to the current snapshot."""
from pathlib import Path

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

if __package__:
    from .airdrop import BubbleButton, BubbleBurst, button, label, layout, line_icon, motion_enabled, typeface
else:
    from airdrop import BubbleButton, BubbleBurst, button, label, layout, line_icon, motion_enabled, typeface


def product_image(width, *, case=False):
    products = QPixmap(str(Path(__file__).with_name("airpods-pro.png")))
    region = (880, 144, 808, 602) if case else (88, 254, 698, 400)
    image = products.copy(*region).scaledToWidth(width * 3, Qt.SmoothTransformation)
    image.setDevicePixelRatio(3)
    return image


class EarBubble(BubbleButton):
    def __init__(self, parent, *, hero=False):
        super().__init__(parent)
        self.hero = hero
        self.setFixedSize(QSize(244, 228) if hero else QSize(156, 142))
        self.delay_ms = 0
        policy = self.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.setSizePolicy(policy)
        self.image = product_image(140)
        self.headset = line_icon("M4 15v-3a8 8 0 0 1 16 0v3M4 13h3v8H5q-2 0-2-2v-4q0-2 1-2"
                                 "M20 13h-3v8h2q2 0 2-2v-4q0-2-1-2", 38, "#3c679c")
        self.headband = False
        self.detail = ""
        self.busy = False
        self.wave = QVariantAnimation(self)
        self.wave.setDuration(1500)
        self.wave.setLoopCount(-1)
        self.wave.setStartValue(0.)
        self.wave.setEndValue(1.)
        self.wave.valueChanged.connect(lambda _: self.update())

    def bubble(self):
        return QRectF(48, 38, 148, 148) if self.hero else QRectF(36, 7, 84, 84)

    def set_busy(self, busy):
        self.busy = busy
        if busy and self.isVisible() and motion_enabled():
            if self.wave.state() != QVariantAnimation.Running:
                self.wave.start()
        else:
            self.wave.stop()
        self.update()

    def showEvent(self, event):
        self.appear(self.delay_ms)
        self.set_busy(self.busy)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.wave.stop()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            circle = self.bubble()
            center = circle.center()
            radius = circle.width()/2
            p.setOpacity(min(1., self.progress))
            p.save()
            p.translate(center)
            p.scale(self.progress, self.progress)
            if self.hero:
                for i in range(2):
                    t = ((self.wave.currentValue() + i/2) % 1 if self.busy else (.42, .9)[i])
                    p.setPen(QPen(QColor(93, 162, 244, round((1-t)*92 + 16)), 1.5))
                    r = radius + 35*t
                    p.drawEllipse(QPointF(), r, r)
            hover = self.isEnabled() and (self.underMouse() or self.hasFocus())
            if self.isDown():
                p.scale(.95, .95)
            gradient = QRadialGradient(-radius*.28, -radius*.47, radius*1.55)
            gradient.setColorAt(0, QColor("#ffffff"))
            gradient.setColorAt(.62, QColor("#dfedff" if hover else "#eaf3ff"))
            gradient.setColorAt(1, QColor("#a7cfff" if hover else "#c1dcff"))
            p.setBrush(gradient)
            p.setPen(QPen(QColor("#448ff0" if hover else "#c6dffc"), 1.5 if hover else 1))
            p.drawEllipse(QPointF(), radius, radius)
            if self.headband:
                p.drawPixmap(-19, -19, self.headset)
            else:
                w = round(radius * 1.48)
                h = round(w * self.image.height() / max(1, self.image.width()))
                p.drawPixmap(QRect(-w//2, -h//2, w, h), self.image)
            p.restore()
            if not self.hero:
                p.setFont(typeface(14, QFont.DemiBold))
                p.setPen(QColor("#172b43"))
                title = p.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width()-6)
                p.drawText(QRect(0, 96, self.width(), 21), Qt.AlignCenter, title)
                p.setFont(typeface(12))
                p.setPen(QColor("#1967ce" if self.isEnabled() else "#728398"))
                p.drawText(QRect(0, 118, self.width(), 20), Qt.AlignCenter, self.detail)


class Finder(QWidget):
    chosen = Signal(str)
    dismissed = Signal()
    bluetooth_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setAccessibleName("搜索耳机")
        self.bubbles = {}
        self.effects = set()
        self.closing = False
        body = layout(self, vertical=True)
        self.back = button("返回当前耳机", "link", self.dismiss)
        self.back.hide()
        body.addWidget(self.back, 0, Qt.AlignLeft)
        body.addStretch(2)
        self.hero = EarBubble(self, hero=True)
        self.hero.setAccessibleName("搜索附近的耳机")
        body.addWidget(self.hero, 0, Qt.AlignCenter)
        self.title = label("连接 AirPods", 22, weight=QFont.DemiBold)
        body.addWidget(self.title, 0, Qt.AlignCenter)
        body.addSpacing(8)
        self.hint = label("", 14, "muted")
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setWordWrap(True)
        body.addWidget(self.hint)
        body.addSpacing(20)
        actions = layout(spacing=12)
        actions.setAlignment(Qt.AlignCenter)
        self.scan = button("搜索耳机", "action", lambda: self.hero.click(), 40)
        self.scan.setIcon(QIcon(line_icon("M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0M15 15l6 6", 17, "#ffffff")))
        self.scan.setFixedWidth(128)
        actions.addWidget(self.scan)
        self.bluetooth = button("蓝牙设置", "link", self.bluetooth_requested.emit, 40)
        actions.addWidget(self.bluetooth)
        body.addLayout(actions)
        body.addSpacing(24)
        self.results = QWidget()
        body.addWidget(self.results)
        body.addStretch(3)
        self.fades = []
        for item in (self.title, self.hint, self.back, self.scan, self.bluetooth):
            fade = QGraphicsOpacityEffect(item)
            fade.setOpacity(1.)
            item.setGraphicsEffect(fade)
            self.fades.append(fade)
        self.set_state(False, False, "")

    def fade_out(self, progress):
        for fade in self.fades:
            fade.setOpacity(max(0., 1 - progress*1.6))

    def set_state(self, searching, connecting, issue):
        busy = searching or connecting
        self.hero.setEnabled(not busy)
        self.hero.set_busy(busy)
        self.scan.setEnabled(not busy)
        self.scan.setText("搜索中…" if searching else "搜索耳机")
        self.title.setText("正在连接耳机" if connecting else "正在搜索附近的耳机" if searching
                           else "附近的耳机" if self.bubbles else "连接 AirPods")
        self.hint.setText(issue or ("请让耳机靠近这台电脑" if busy else
                          "选择下方的耳机，首次连接请先在 Windows 蓝牙设置中配对" if self.bubbles else
                          "打开充电盒，将耳机靠近这台电脑"))

    def retire(self, bubble):
        if bubble.isVisible() and bubble.progress > 0 and motion_enabled():
            effect = BubbleBurst(bubble)
            self.effects.add(effect)
            if bubble is self.hero:
                effect.animation.valueChanged.connect(self.fade_out)
            effect.animation.finished.connect(lambda: self.finished(effect))
            effect.show()
            effect.animation.start()
        bubble.hide()

    def finished(self, effect):
        self.effects.remove(effect)
        effect.hide()
        effect.deleteLater()
        if self.closing and not self.effects:
            self.dismissed.emit()
        elif not self.effects:
            self.arrange()

    def dismiss(self):
        if self.closing:
            return
        self.closing = True
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.retire(self.hero)
        for bubble in self.bubbles.values():
            self.retire(bubble)
        if not self.effects:
            self.dismissed.emit()

    def reset(self):
        self.closing = False
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        self.fade_out(0.)
        for effect in list(self.effects):
            effect.animation.stop()
            self.finished(effect)
        self.hero.show()
        for bubble in self.bubbles.values():
            bubble.show()
        self.arrange()

    def update_devices(self, devices, connecting=False):
        for key in self.bubbles.keys() - devices.keys():
            bubble = self.bubbles.pop(key)
            self.retire(bubble)
            bubble.deleteLater()
        for key, d in devices.items():
            bubble = self.bubbles.get(key)
            if bubble is None:
                bubble = self.bubbles[key] = EarBubble(self.results)
                bubble.delay_ms = min(len(self.bubbles)-1, 5)*50
                bubble.clicked.connect(lambda _, k=key: self.chosen.emit(k))
            bubble.setText(d["name"])
            bubble.headband = "Max" in d["name"] or "头戴" in d["name"]
            if d["kind"] == "paired":
                bubble.detail = "已连接 · 连接控制" if d.get("connected") else "已配对 · 连接"
                if d.get("active"):
                    bubble.detail = "当前耳机"
            elif d["kind"] == "broadcast":
                bubble.detail = "附近广播 · 查看" if not d.get("stale") else "广播已过期"
            else:
                bubble.detail = "前往配对"
            bubble.setEnabled(not connecting and not d.get("stale"))
            bubble.setAccessibleName(d["name"] + " · " + bubble.detail)
            bubble.setToolTip(bubble.accessibleName())
            bubble.update()
        self.arrange()

    def resizeEvent(self, event):
        self.arrange()

    def arrange(self):
        if self.effects:
            return
        columns = max(1, self.width() // 156)
        count = len(self.bubbles)
        rows = (count + columns - 1) // columns
        self.results.setFixedHeight(rows * 154)
        for i, bubble in enumerate(self.bubbles.values()):
            row, col = divmod(i, columns)
            length = min(columns, count - row*columns)
            bubble.move((self.width()-length*156)//2 + col*156, row*154)
            if not self.closing and bubble.isHidden():
                bubble.show()
