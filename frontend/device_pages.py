"""Local-only AirPods and Wi-Fi settings for the appledows desktop preview."""

from PySide6.QtCore import (
    QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal,
)
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QFrame, QGraphicsOpacityEffect, QLabel, QLineEdit, QPushButton, QScrollArea,
    QSizePolicy, QSlider, QWidget,
)

if __package__:
    from .discovery import Finder, product_image
    from .airdrop import STYLES, Toggle, button, graphic, label, layout, line_icon, motion_enabled, typeface
else:
    from discovery import Finder, product_image
    from airdrop import STYLES, Toggle, button, graphic, label, layout, line_icon, motion_enabled, typeface


BLUE = "#1967ce"
INK = "#354b64"
CHEVRON = "M9 5l7 7-7 7"
CHECK = "M4 12l5 5L20 6"
SPEAKER_BODY = "M3 9h4l5-4v14l-5-4H3z"
SPEAKER_LOW = SPEAKER_BODY + "M15 9q3 3 0 6"
SPEAKER = SPEAKER_LOW + "M18 6q6 6 0 12"
PAGE_STYLE = STYLES + """
QFrame#group, QPushButton#row { background: #f5f7fa; border-radius: 16px; }
QPushButton#row { padding: 0; }
QPushButton#row:hover, QPushButton#network:hover { background: #ebf1fa; }
QPushButton#network { color: #17232d; padding: 0; border-left: none; border-radius: 9px; }
QPushButton#network:checked { background: transparent; color: #1967ce; }
QPushButton#network:checked:hover { background: #ebf1fa; }
QPushButton#info { padding: 0; text-align: center; border-radius: 16px; }
QPushButton#info:hover { background: #deebff; }
QPushButton#networkAction { background: #f5f7fa; color: #1967ce; padding: 0 18px; border-radius: 16px; }
QPushButton#networkAction:hover { background: #ebf1fa; }
QPushButton#networkAction:pressed { background: #dfedff; }
QPushButton#networkAction:disabled { color: #8293a5; }
QFrame#hairline { background: #dde4ec; }
QDialog { background: #fff; }
QLineEdit { padding: 8px 10px; border: 1px solid #acc7e8; border-radius: 9px; color: #17232d; }
"""


def group():
    card = QFrame()
    card.setObjectName("group")
    return card


def rule():
    divider = QFrame()
    divider.setObjectName("hairline")
    divider.setFixedHeight(1)
    return divider


def glyph(pixmap):
    image = label("")
    image.setPixmap(pixmap)
    image.setAttribute(Qt.WA_TransparentForMouseEvents)
    return image


class SettingsPage(QScrollArea):
    def __init__(self, gutter):
        super().__init__()
        self.setStyleSheet(PAGE_STYLE)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setFocusPolicy(Qt.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.gutter = gutter
        self.setWidget(QWidget())
        self.stack = layout(self.widget(), vertical=True)
        self.stack.setAlignment(Qt.AlignTop)

    def resizeEvent(self, event):
        pad = self.gutter + (18 if self.width() - 2*self.gutter >= 670 else 0)
        self.stack.setContentsMargins(pad, 16, pad, 22)
        super().resizeEvent(event)

    def sheet(self, title):
        dialog = QDialog(self)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.setWindowTitle(title)
        dialog.setFixedWidth(390)
        dialog.setStyleSheet(PAGE_STYLE)
        content = layout(dialog, vertical=True, spacing=14, margin=(22, 18, 22, 20))
        content.addWidget(label(title, 19, weight=QFont.DemiBold))
        return dialog, content


class Battery(QWidget):
    def __init__(self, part, level):
        super().__init__()
        self.part = part
        self.setFixedSize(76, 62)
        self.fade = QVariantAnimation(self)
        self.fade.setDuration(300)
        self.fade.setEasingCurve(QEasingCurve.InOutSine)
        self.fade.setStartValue(0.)
        self.fade.setEndValue(1.)
        self.fade.valueChanged.connect(self.blend)
        self.target = None
        self.reading(level)

    def blend(self, t):
        self.colors = [QColor(*(round(a + (b-a)*t) for a, b in zip(start.getRgb(), end.getRgb())))
                       for start, end in zip(self.origin, self.target)]
        self.update()

    def reading(self, level, charging=None):
        low = level is not None and level <= 20
        target = [QColor("#30c759" if charging else "#e65b54" if low else "#287def"),
                  QColor("#c6efd1" if charging else "#e5e5ea")]
        if target != self.target:
            self.fade.stop()
            self.target = target
            if self.isVisible() and motion_enabled():
                self.origin = self.colors
                self.fade.start()
            else:
                self.colors = target
        self.level = level
        self.charging = charging
        self.text = "—" if level is None else f"{level}%"
        state = {None: "充电状态未知", True: "充电中", False: "未充电"}[charging]
        self.setAccessibleName(f"{self.part}电量 {self.text} · {state}")
        self.setToolTip(self.accessibleName())
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            circle = QRectF(self.width() / 2 - 16, 2, 32, 32)
            p.setPen(QPen(self.colors[1], 3.2))
            p.drawEllipse(circle)
            p.setPen(QPen(self.colors[0], 3.2, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(circle, 90*16, -round((self.level or 0) * 3.6 * 16))
            gray = QColor("#86868b")
            side = {"左耳": "L", "右耳": "R"}.get(self.part)
            badge = 14 if side else 19 if self.part == "充电盒" else 0
            font = typeface(17)
            p.setFont(font)
            width = p.fontMetrics().horizontalAdvance(self.text)
            offset = badge + 5 if badge else 0
            p.translate((self.width() - width - offset) / 2, 50)
            p.setPen(gray)
            p.drawText(QRectF(offset, -12, width, 24), Qt.AlignCenter, self.text)
            p.setPen(Qt.NoPen)
            if side:
                p.setBrush(gray)
                p.drawEllipse(QRectF(0, -7, 14, 14))
                p.setFont(typeface(9, QFont.Bold))
                p.setPen(Qt.white)
                p.drawText(QRectF(0, -7, 14, 14), Qt.AlignCenter, side)
            elif badge:
                p.setBrush(QColor("#e9e9ed"))
                p.drawRoundedRect(QRectF(0, -9.5, 19, 19), 5, 5)
                p.setBrush(Qt.black)
                p.drawRoundedRect(QRectF(2.5, -5.5, 14, 11), 3.5, 3.5)
                p.setBrush(QColor("#e9e9ed"))
                p.drawRect(QRectF(2.5, -2, 14, 1))
                p.drawRoundedRect(QRectF(6.5, -2.4, 6, 1.8), .9, .9)


class ListeningModes(QWidget):
    NAMES = ("通透模式", "自适应", "降噪")

    def __init__(self, preview=True):
        super().__init__()
        self.setFixedHeight(80)
        self.position = 2.
        self.slide = QVariantAnimation(self)
        self.slide.setDuration(210)
        self.slide.setEasingCurve(QEasingCurve.OutCubic)
        self.slide.valueChanged.connect(self.move_indicator)
        self.buttons = QButtonGroup(self)
        row = layout(self)
        for i, name in enumerate(self.NAMES):
            btn = QPushButton()
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(80)
            btn.setStyleSheet("QPushButton { background: transparent; padding: 0; border: none; outline: none; }")
            btn.setAccessibleName(name)
            self.buttons.addButton(btn, i)
            btn.setCheckable(True)
            row.addWidget(btn, 1)
        if preview:
            self.buttons.button(2).setChecked(True)
        self.buttons.idToggled.connect(self.choose)

    def choose(self, index, checked):
        if not checked:
            return
        self.slide.stop()
        if motion_enabled():
            self.slide.setStartValue(self.position)
            self.slide.setEndValue(float(index))
            self.slide.start()
        else:
            self.move_indicator(float(index))

    def move_indicator(self, pos):
        self.position = pos
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#edf1f6"))
            p.drawRoundedRect(QRectF(0, 0, self.width(), 52), 26, 26)
            width = self.width()/3
            p.setBrush(QColor("#ffffff"))
            p.setPen(QPen(QColor("#dde6f1"), 1))
            if self.buttons.checkedId() >= 0:
                p.drawRoundedRect(QRectF(width*self.position+5, 4, width-10, 44), 22, 22)
            p.setFont(typeface(13, QFont.Medium))
            for i, name in enumerate(self.NAMES):
                color = QColor(BLUE if self.buttons.checkedId() == i else "#57687b")
                p.setPen(color)
                p.drawText(QRectF(i*width, 55, width, 23), Qt.AlignCenter, name)
                p.save()
                p.translate((i+.5)*width, 26)
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawEllipse(QPointF(0, -3), 4.4, 4.4)
                p.drawRoundedRect(QRectF(-8, 3.2, 16, 7.5), 3.75, 3.75)
                if i == 0:
                    p.translate(0, -3)
                    for _ in range(9):
                        p.drawEllipse(QPointF(0, -8.5), 1.15, 1.15)
                        p.rotate(40)
                elif i == 1:
                    for x, y, r in ((7, -6, 3.4), (2, -10, 2.1)):
                        p.drawRoundedRect(QRectF(x-r, y-.85, 2*r, 1.7), .85, .85)
                        p.drawRoundedRect(QRectF(x-.85, y-r, 1.7, 2*r), .85, .85)
                else:
                    p.setPen(QPen(color, 2, Qt.SolidLine, Qt.RoundCap))
                    p.setBrush(Qt.NoBrush)
                    p.drawArc(QRectF(-8.6, -11.6, 17.2, 17.2), -35*16, 250*16)
                p.restore()


class Volume(QSlider):
    def __init__(self, preview=True):
        super().__init__(Qt.Horizontal)
        self.setAccessibleName("音量")
        self.setCursor(Qt.PointingHandCursor)
        self.setRange(0, 100)
        if preview:
            self.setValue(44)
        self.setFixedHeight(44)
        self.muted = False
        self.speakers = [line_icon(path, 23, BLUE) for path in (SPEAKER_BODY, SPEAKER_LOW, SPEAKER)]

    def set_muted(self, muted):
        if self.muted != muted:
            self.muted = muted
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setSliderDown(True)
            self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.setValue(round(100 * event.position().x() / self.width()))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setSliderDown(False)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#eef2f7"))
            p.drawRoundedRect(self.rect(), 22, 22)
            x = round(self.width()*self.value()/100)
            p.save()
            p.setClipRect(0, 0, x, self.height())
            p.setBrush(QColor("#cfe4ff"))
            p.drawRoundedRect(self.rect(), 22, 22)
            p.restore()
            waves = 0 if self.muted or not self.value() else 1 if self.value() < 30 else 2
            p.drawPixmap(16, 10, self.speakers[waves])
            if self.hasFocus():
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor("#72a8ed"), 1.5))
                p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 21, 21)


class AirPods(SettingsPage):
    subpage_requested = Signal(object)
    OPTIONS = {
        "音频与路径": ("音频输出", ("AirPods Pro", "电脑扬声器"), SPEAKER),
        "入耳检测": ("摘耳暂停", ("关闭", "开启"), "M5 12a7 7 0 1 1 12 5l-2 3a4 4 0 0 1-7-2M9 12a3 3 0 1 1 5 2l-2 2"),
    }

    def __init__(self, gutter, preview=True):
        super().__init__(gutter)
        self.setAccessibleName("AirPods")
        self.subpage = SubPage(gutter, back_label="返回 AirPods")
        self.panel = QWidget()
        self.detail_stack = layout(self.panel, vertical=True)
        self.detail_stack.setAlignment(Qt.AlignTop)
        self.finder = Finder()
        self.stack.setAlignment(Qt.Alignment())
        self.stack.addWidget(self.panel)
        self.stack.addWidget(self.finder)
        self.finder.hide()
        self.finder.dismissed.connect(self.show_controls)
        self.finder.hero.clicked.connect(self.scan)
        self.finder.chosen.connect(self.pick_device)
        self.finder.bluetooth.setVisible(not preview)
        self.cells = {}
        self.settings = {}
        devices = layout()
        devices.addStretch(1)
        for part, width, level in (("耳机", 160, 20), ("充电盒", 156, 88)):
            cell = layout(vertical=True, spacing=6)
            art = glyph(product_image(width, case=part == "充电盒"))
            art.setFixedHeight(118)
            art.setAlignment(Qt.AlignCenter)
            cell.addWidget(art, 0, Qt.AlignCenter)
            levels = layout()
            levels.addStretch()
            parts = [part] if preview or part == "充电盒" else ["左耳", "右耳"]
            for key in parts:
                battery = self.cells[key] = Battery(key, level if preview else None)
                levels.addWidget(battery)
            levels.addStretch()
            cell.addLayout(levels)
            devices.addLayout(cell, 3)
        devices.addStretch(1)
        self.detail_stack.addLayout(devices)
        self.detail_stack.addSpacing(16)
        self.rename = button("", "row", self.edit_name, 50)
        line = layout(self.rename, spacing=10, margin=(20, 0, 16, 0))
        line.addWidget(label("名称", 15), 1)
        self.name = label("演示 AirPods Pro" if preview else "未连接", 15, "muted")
        self.rename.setAccessibleName("名称 " + self.name.text())
        line.addWidget(self.name)
        line.addWidget(glyph(line_icon(CHEVRON, 16, "#8595a6")))
        self.detail_stack.addWidget(self.rename)
        self.detail_stack.addSpacing(18)
        self.mode_title = label("聆听模式", 14, "muted", QFont.DemiBold)
        self.detail_stack.addWidget(self.mode_title)
        self.detail_stack.addSpacing(9)
        self.modes = ListeningModes(preview)
        self.detail_stack.addWidget(self.modes)
        self.detail_stack.addSpacing(15)
        header = layout()
        self.audio_title = label("音量", 14, "muted", QFont.DemiBold)
        header.addWidget(self.audio_title, 1)
        self.volume = Volume(preview)
        self.percent = label(f"{self.volume.value()}%" if preview else "—", 14, "muted")
        self.volume.valueChanged.connect(lambda value: self.percent.setText(f"{value}%"))
        header.addWidget(self.percent)
        self.detail_stack.addLayout(header)
        self.detail_stack.addSpacing(9)
        self.detail_stack.addWidget(self.volume)
        self.detail_stack.addSpacing(22)
        options = group()
        rows = layout(options, vertical=True)
        actions = {key: data[2] for key, data in self.OPTIONS.items()}
        actions["音频流转"] = "M3 8h17l-4-4M21 16H4l4 4"
        actions["搜索耳机"] = "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0M15 15l6 6"
        self.actions = {}
        for i, (title, icon) in enumerate(actions.items()):
            if preview and title in self.OPTIONS:
                self.settings[title] = self.OPTIONS[title][1][0]
            if i:
                inset = layout(margin=(56, 0, 20, 0))
                inset.addWidget(rule())
                rows.addLayout(inset)
            if title == "搜索耳机":
                callback = self.open_search
            elif title == "音频流转":
                callback = lambda: self.open_routing()
            else:
                callback = lambda key=title: self.configure(key)
            action = self.actions[title] = button("", "row", callback, 50)
            action.setAccessibleName(title)
            row = layout(action, spacing=13, margin=(16, 0, 16, 0))
            badge = glyph(line_icon(icon, 18, BLUE))
            badge.setFixedSize(28, 28)
            badge.setAlignment(Qt.AlignCenter)
            badge.setStyleSheet("background: #e1edff; border-radius: 8px;")
            row.addWidget(badge)
            action.caption = label(title, 15)
            row.addWidget(action.caption, 1)
            if title == "入耳检测":
                self.ear_state = label("左耳 · 右耳", 13, "muted")
                self.ear_details = "左右耳均已入耳" if preview else ""
                row.addWidget(self.ear_state)
            elif title == "音频流转":
                self.route_state = label("已关闭", 13, "muted")
                row.addWidget(self.route_state)
            row.addWidget(glyph(line_icon(CHEVRON, 16, "#8595a6")))
            rows.addWidget(action)
        self.detail_stack.addWidget(options)

    def show_controls(self):
        self.finder.hide()
        self.panel.show()
        self.verticalScrollBar().setValue(0)

    def show_search(self, can_return):
        if self.finder.isHidden() or self.finder.closing:
            self.finder.reset()
            self.panel.hide()
            self.finder.show()
            self.verticalScrollBar().setValue(0)
        self.finder.back.setVisible(can_return)

    def open_subpage(self, page=None):
        self.subpage_requested.emit(page or self.subpage)

    def open_routing(self):
        self.subpage.clear()
        self.subpage.set_title("音频流转")
        card = group()
        box = layout(card, vertical=True, margin=(20, 14, 20, 14))
        note = label("连接真实耳机后可在多设备间自动切换音频。", 14, "muted")
        note.setWordWrap(True)
        box.addWidget(note)
        self.subpage.stack.addWidget(card)
        self.open_subpage()

    def open_search(self):
        self.show_search(True)
        self.scan()

    def scan(self):
        self.finder.set_state(True, False, "")
        QTimer.singleShot(900, self, self.preview_results)

    def preview_results(self):
        if not self.finder.isHidden() and not self.finder.closing:
            self.finder.update_devices({"demo": dict(kind="paired", name=self.name.text(), active=True)})
            self.finder.set_state(False, False, "离线预览 · 点击耳机返回")

    def pick_device(self, key):
        self.finder.dismiss()

    def edit_name(self):
        self.subpage.clear()
        self.subpage.set_title("耳机名称")
        card = group()
        box = layout(card, vertical=True, spacing=10, margin=(20, 16, 20, 16))
        entry = QLineEdit(self.name.text())
        entry.setAccessibleName("耳机名称")
        entry.setMaxLength(24)
        entry.setFont(typeface(15))
        entry.selectAll()
        box.addWidget(entry)
        self.subpage.stack.addWidget(card)

        def save():
            self.name.setText(entry.text().strip())
            self.rename.setAccessibleName("名称 " + self.name.text())
            self.subpage.dismiss()

        done = button("完成", "action", save, 44)
        done.setDefault(True)
        entry.textChanged.connect(lambda text: done.setEnabled(bool(text.strip())))
        entry.returnPressed.connect(lambda: done.isEnabled() and save())
        self.subpage.stack.addWidget(done)
        self.open_subpage()

    def configure(self, key):
        title, choices, _ = self.OPTIONS[key]
        self.subpage.clear()
        self.subpage.set_title(title)
        if key == "入耳检测":
            status_card = group()
            status_box = layout(status_card, margin=(20, 0, 20, 0))
            caption = label("佩戴状态", 15)
            caption.setFixedHeight(50)
            status_box.addWidget(caption, 1)
            status_box.addWidget(label(self.ear_details, 15, "muted"))
            self.subpage.stack.addWidget(status_card)

        def select(value):
            self.settings[key] = value
            self.subpage.dismiss()

        card = group()
        rows = layout(card, vertical=True, margin=(20, 2, 20, 2))
        for i, choice in enumerate(choices):
            if i:
                rows.addWidget(rule())
            option = button("", "network", lambda value=choice: select(value), 50)
            option.setCheckable(True)
            selected = choice == self.settings[key]
            option.setChecked(selected)
            row = layout(option, spacing=10)
            text = label(choice, 15)
            if selected:
                text.setStyleSheet(f"color: {BLUE};")
            row.addWidget(text, 1)
            if selected:
                row.addWidget(glyph(line_icon(CHECK, 20, BLUE)))
            rows.addWidget(option)
        self.subpage.stack.addWidget(card)
        self.open_subpage()


def signal_icon(level, color=INK, size=21):
    arcs = ("M9 15.4a4.6 4.6 0 0 1 6 0", "M5.8 12a9 9 0 0 1 12.4 0",
            "M2.4 8.4a14.4 14.4 0 0 1 19.2 0")
    svg = f'<circle cx="12" cy="18.5" r="1.65" fill="{color}"/>'
    for i, path in enumerate(arcs):
        stroke = color if i < level else "#cdd6e0"
        svg += f'<path d="{path}" fill="none" stroke="{stroke}" stroke-width="2.5" stroke-linecap="round"/>'
    return graphic(svg, size)


class NetworkTitle(QLabel):
    def __init__(self):
        super().__init__()
        self.setTextFormat(Qt.PlainText)
        self.setFont(typeface(23, QFont.DemiBold))
        self.setContentsMargins(12, 0, 12, 0)
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.ssid = ""

    def set_ssid(self, name):
        self.ssid = name
        self.setAccessibleName(name)
        self.setText(self.fontMetrics().elidedText(name, Qt.ElideMiddle, self.contentsRect().width()))
        self.setToolTip(name if self.text() != name else "")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.set_ssid(self.ssid)


class SubPage(SettingsPage):
    """In-window secondary page matching NetworkDetail styling."""
    closed = Signal()

    def __init__(self, gutter, title="", back_label="返回"):
        super().__init__(gutter)
        self._opened = False
        self.stack.setSpacing(17)
        self.header = QWidget()
        self.header.setFixedHeight(88)
        bar = layout(self.header)
        self.back = button("", "wifiBack", self.dismiss, 44)
        self.back.setFixedWidth(44)
        self.back.setAccessibleName(back_label)
        self.back.setToolTip(f"{back_label} (Esc)")
        self.back.setIcon(QIcon(line_icon("M15 5L8 12l7 7", 24, INK)))
        self.back.setIconSize(QSize(24, 24))
        self.back.setStyleSheet("""
            QPushButton { padding: 0; text-align: center; border-radius: 22px;
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #f6f9fd,stop:1 #eaf1fa); }
            QPushButton:hover { background: #dfedff; }
            QPushButton:pressed { background: #cedff6; }
        """)
        bar.addWidget(self.back)
        self.title_label = NetworkTitle()
        bar.addWidget(self.title_label, 1)
        bar.addSpacing(self.back.width())
        self.header.hide()
        self.hide()
        effect = QGraphicsOpacityEffect(self.widget())
        effect.setOpacity(1.)
        self.widget().setGraphicsEffect(effect)
        self.fade = QPropertyAnimation(effect, b"opacity", self)
        self.fade.setDuration(210)
        self.fade.setStartValue(0.)
        self.fade.setEndValue(1.)
        self.fade.setEasingCurve(QEasingCurve.OutCubic)
        self.set_title(title)

    def set_title(self, title):
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.title_label.set_ssid(title)

    def _clear_layout(self, target):
        while target.count():
            item = target.takeAt(0)
            if widget := item.widget():
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
            elif child := item.layout():
                self._clear_layout(child)
                child.deleteLater()

    def clear(self):
        self._clear_layout(self.stack)

    def dismiss(self):
        if self._opened:
            self._opened = False
            self.closed.emit()

    def accept(self):
        self.dismiss()

    def close(self):
        self.dismiss()
        return True

    def showEvent(self, event):
        super().showEvent(event)
        self.verticalScrollBar().setValue(0)
        if motion_enabled():
            self.fade.start()


class NetworkDetail(SettingsPage):
    """The list and this page have independent scroll positions."""

    def __init__(self, gutter, owner):
        super().__init__(gutter)
        self.setAccessibleName("网络详情")
        self.stack.setSpacing(17)
        self.header = QWidget()
        self.header.setFixedHeight(88)
        bar = layout(self.header)
        self.back = button("", "wifiBack", owner.close_details, 44)
        self.back.setFixedWidth(44)
        self.back.setAccessibleName("返回无线局域网")
        self.back.setToolTip("返回无线局域网 (Esc)")
        self.back.setIcon(QIcon(line_icon("M15 5L8 12l7 7", 24, INK)))
        self.back.setIconSize(QSize(24, 24))
        self.back.setStyleSheet("""
            QPushButton { padding: 0; text-align: center; border-radius: 22px;
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #f6f9fd,stop:1 #eaf1fa); }
            QPushButton:hover { background: #dfedff; }
            QPushButton:pressed { background: #cedff6; }
        """)
        bar.addWidget(self.back)
        self.name = NetworkTitle()
        bar.addWidget(self.name, 1)
        bar.addSpacing(self.back.width())

        self.forget = button("忽略此网络", "networkAction", owner.confirm_forget, 50)
        self.stack.addWidget(self.forget)
        self.preferences = group()
        prefs = layout(self.preferences, vertical=True, margin=(20, 0, 20, 0))
        self.auto_row = QWidget()
        row = layout(self.auto_row, margin=(0, 7, 0, 7))
        row.addWidget(label("自动加入", 15), 1)
        self.auto = Toggle()
        self.auto.setAccessibleName("自动加入")
        self.auto.clicked.connect(owner.change_auto)
        row.addWidget(self.auto)
        prefs.addWidget(self.auto_row)
        self.password_rule = rule()
        prefs.addWidget(self.password_rule)
        self.password = QPushButton()
        self.password.setAccessibleName("使用新密码加入")
        self.password.setCursor(Qt.PointingHandCursor)
        self.password.setFixedHeight(50)
        password_row = layout(self.password, spacing=6)
        password_row.addWidget(label("密码", 15), 1)
        password_row.addWidget(label("使用新密码加入", 15, "muted"))
        password_row.addWidget(glyph(line_icon(CHEVRON, 16, "#8393a6")))
        prefs.addWidget(self.password)
        self.stack.addWidget(self.preferences)

        facts = group()
        rows = layout(facts, vertical=True, margin=(20, 0, 20, 0))
        self.status = label("", 15, "muted")
        self.security = label("", 15, "muted")
        self.signal = label("", 15, "muted")
        self.strength = glyph(signal_icon(3))
        for title, value in (("连接状态", self.status), ("安全性", self.security), ("信号强度", self.signal)):
            if rows.count():
                rows.addWidget(rule())
            line = layout(spacing=8)
            caption = label(title, 15)
            caption.setFixedHeight(50)
            line.addWidget(caption, 1)
            if value is self.signal:
                line.addWidget(self.strength)
            line.addWidget(value)
            rows.addLayout(line)
        self.stack.addWidget(facts)
        self.connection = button("", "networkAction", owner.change_connection, 50)
        self.stack.addWidget(self.connection)
        for action in (self.forget, self.connection):
            action.setFont(typeface(15, QFont.Medium))
        self.message = label("", 14, "muted")
        self.message.setContentsMargins(20, 0, 20, 0)
        self.message.setWordWrap(True)
        self.stack.addWidget(self.message)
        effect = QGraphicsOpacityEffect(self.widget())
        effect.setOpacity(1.)
        self.widget().setGraphicsEffect(effect)
        self.fade = QPropertyAnimation(effect, b"opacity", self)
        self.fade.setDuration(210)
        self.fade.setStartValue(0.)
        self.fade.setEndValue(1.)
        self.fade.setEasingCurve(QEasingCurve.OutCubic)

    def showEvent(self, event):
        super().showEvent(event)
        self.verticalScrollBar().setValue(0)
        if motion_enabled():
            self.fade.start()

    def display(self, name, active, security, signal, level, *, auto=None, supported=True,
                new_password=False, busy=False, message=""):
        self.name.set_ssid(name)
        self.status.setText("已连接" if active else "未连接")
        self.status.setStyleSheet("color: #1967ce;" if active else "")
        self.security.setText(security)
        self.signal.setText(signal)
        self.strength.setVisible(bool(level))
        self.strength.setPixmap(signal_icon(level, BLUE))
        self.forget.setVisible(auto is not None)
        self.preferences.setVisible(auto is not None or new_password)
        self.auto_row.setVisible(auto is not None)
        self.password_rule.setVisible(auto is not None and new_password)
        self.auto.setChecked(bool(auto))
        self.connection.setVisible(active or supported)
        self.connection.setText("断开连接" if active else "加入网络")
        self.password.setVisible(new_password)
        self.message.setText(message)
        self.message.setVisible(bool(message))
        self.widget().setEnabled(not busy)


class WiFi(SettingsPage):
    detail_changed = Signal(bool)
    subpage_requested = Signal(object)
    NETWORKS = {
        "Studio Demo": 3, "Demo Guest": 2, "Demo Cafe": 2, "Demo Library": 1,
        "Demo Home": 2, "Demo Office": 3, "Demo Garden": 2,
    }

    def __init__(self, gutter):
        super().__init__(gutter)
        self.setAccessibleName("无线局域网")
        self.current = next(iter(self.NETWORKS), None)
        self.last_network = self.current
        self.auto_join = {self.current, "Demo Office"} if self.current else set()
        self.saved = set(self.auto_join)
        self.selected = None
        self.detail = NetworkDetail(gutter, self)
        self.subpage = SubPage(gutter, back_label="返回无线局域网")
        self.edit = button("编辑", "editNetworks", self.edit_networks, 36)
        self.edit.setFont(typeface(14, QFont.Medium))
        self.edit.setStyleSheet("""
            QPushButton { color: #1967ce; background: #edf4ff; border-radius: 13px; padding: 0 16px; }
            QPushButton:hover { background: #deebff; }
        """)
        card = group()
        overview = layout(card, vertical=True, margin=(20, 18, 20, 0))
        logo = glyph(signal_icon(3, "#ffffff", 30))
        logo.setFixedSize(48, 48)
        logo.setAlignment(Qt.AlignCenter)
        logo.setStyleSheet("border-radius: 13px; background: qlineargradient(x1:0,y1:0,x2:0,y2:1,"
                           "stop:0 #429bff,stop:1 #1673ed);")
        overview.addWidget(logo)
        overview.addSpacing(10)
        overview.addWidget(label("无线局域网", 19, weight=QFont.DemiBold))
        overview.addSpacing(4)
        intro = layout(spacing=4)
        text = label("查看可用网络，管理自动加入设置。", 14, "muted")
        intro.addWidget(text)
        intro.addWidget(button("进一步了解…", "link", self.learn, 28))
        intro.addStretch()
        self.source = label("", 13, "muted")
        self.source.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.source.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        intro.addWidget(self.source)
        overview.addLayout(intro)
        overview.addSpacing(11)
        overview.addWidget(rule())
        power = layout(margin=(0, 8, 0, 8))
        power.addWidget(label("无线局域网", 15), 1)
        self.power = Toggle()
        self.power.setAccessibleName("开启无线局域网")
        self.power.setToolTip("仅切换预览中的无线局域网")
        power.addWidget(self.power)
        overview.addLayout(power)
        self.connected = QWidget()
        self.connected_list = layout(self.connected, vertical=True)
        overview.addWidget(self.connected)
        self.stack.addWidget(card)
        self.other_title = label("其他网络", 14, "muted", QFont.DemiBold)
        self.other_title.setContentsMargins(20, 21, 0, 10)
        self.stack.addWidget(self.other_title)
        self.others = group()
        self.other_list = layout(self.others, vertical=True, margin=(20, 1, 20, 1))
        self.stack.addWidget(self.others)
        self.rows = {ssid: self.network_row(ssid) for ssid in self.NETWORKS}
        if self.NETWORKS:
            self.power.toggled.connect(self.toggle_power)
        self.refresh()

    def network_row(self, ssid):
        row = QWidget()
        column = layout(row, vertical=True)
        row.divider = rule()
        column.addWidget(row.divider)
        line = layout(spacing=13)
        row.network_key = ssid
        row.join = button(ssid, "network", lambda: self.connect_to(row.network_key), 46)
        row.join.setFont(typeface(15))
        line.addWidget(row.join, 1)
        row.mark = glyph(line_icon(CHECK, 20, BLUE))
        line.addWidget(row.mark)
        lock = glyph(graphic(f'<rect x="5" y="10" width="14" height="11" rx="2.5" fill="{INK}"/>'
                             f'<path d="M8 11V7a4 4 0 0 1 8 0v4" fill="none" stroke="{INK}" stroke-width="2.2"/>', 17))
        row.lock = lock
        lock.setAccessibleName("加密网络")
        line.addWidget(lock)
        row.level = self.NETWORKS[ssid]
        strength = row.strength = glyph(signal_icon(row.level))
        strength.setAccessibleName(f"信号 {self.NETWORKS[ssid]} 格")
        line.addWidget(strength)
        row.info = button("", "info", lambda: self.details(row.network_key), 34)
        row.info.setFixedWidth(34)
        row.info.setIcon(QIcon(line_icon("M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 11v5M12 8v.1", 24, BLUE)))
        row.info.setIconSize(QSize(24, 24))
        row.info.setAccessibleName(ssid + " 网络详情")
        row.info.setToolTip("查看网络详情")
        line.addWidget(row.info)
        column.addLayout(line)
        row.setFixedHeight(54)
        return row

    def toggle_power(self, enabled):
        if enabled:
            if self.last_network in self.auto_join:
                self.current = self.last_network
        else:
            self.last_network = self.current
            self.current = None
        self.refresh()

    def refresh(self):
        on = self.power.isChecked()
        self.connected.setVisible(on and self.current is not None)
        self.other_title.setVisible(on)
        self.others.setVisible(on)
        for ssid, row in self.rows.items():
            active = ssid == self.current
            target = self.connected_list if active else self.other_list
            if row.parentWidget() is not target.parentWidget():
                target.addWidget(row)
                row.show()
            row.mark.setVisible(active)
            row.join.setAccessibleName(("已连接 " if active else "加入 ") + ssid)
        for i in range(self.other_list.count()):
            self.other_list.itemAt(i).widget().divider.setVisible(i > 0)
        if self.current:
            self.rows[self.current].divider.show()

    def connect_to(self, ssid):
        if ssid == self.current:
            self.details(ssid)
            return
        self.current = ssid
        self.saved.add(ssid)
        self.refresh()

    def open_subpage(self, page=None):
        self.subpage_requested.emit(page or self.subpage)

    def learn(self):
        self.subpage.clear()
        self.subpage.set_title("无线局域网")
        card = group()
        box = layout(card, vertical=True, margin=(20, 14, 20, 14))
        message = label("点击网络名称模拟加入，点击右侧信息按钮查看信号和自动加入设置。"
                        "这些操作只在预览窗口内生效，不会更改电脑的网络连接。", 14, "muted")
        message.setWordWrap(True)
        box.addWidget(message)
        self.subpage.stack.addWidget(card)
        self.open_subpage()

    def auto_switch(self, content, ssid, title):
        line = layout(margin=(0, 7, 0, 7))
        caption = label(title, 15)
        caption.setFixedHeight(40)
        line.addWidget(caption, 1)
        toggle = Toggle()
        toggle.setAccessibleName("自动加入 " + ssid)
        toggle.setChecked(ssid in self.auto_join)
        toggle.toggled.connect(lambda on: self.auto_join.add(ssid) if on else self.auto_join.discard(ssid))
        line.addWidget(toggle)
        content.addLayout(line)

    def edit_networks(self):
        self.subpage.clear()
        self.subpage.set_title("自动加入")
        card = group()
        rows = layout(card, vertical=True, margin=(20, 0, 20, 0))
        for ssid in self.NETWORKS:
            if ssid in self.saved:
                if rows.count():
                    rows.addWidget(rule())
                self.auto_switch(rows, ssid, ssid)
        self.subpage.stack.addWidget(card)
        self.open_subpage()

    def details(self, key):
        self.selected = self.rows[key]
        self.refresh_details()
        self.detail_changed.emit(True)

    def close_details(self):
        if self.selected is not None:
            self.selected = None
            self.detail_changed.emit(False)

    def refresh_details(self):
        ssid = self.selected.network_key
        level = self.NETWORKS[ssid]
        self.detail.display(ssid, ssid == self.current, "WPA2", f"{level} 格", level,
                            auto=ssid in self.auto_join if ssid in self.saved else None)

    def change_auto(self, enabled):
        ssid = self.selected.network_key
        (self.auto_join.add if enabled else self.auto_join.discard)(ssid)

    def change_connection(self):
        ssid = self.selected.network_key
        if ssid == self.current:
            self.current = None
            self.refresh()
        else:
            self.connect_to(ssid)
        self.refresh_details()

    def confirm_forget(self):
        selected = self.selected
        dialog, content = self.detail.sheet("忽略此网络？")
        text = label(f"将删除“{self.detail.name.ssid}”的已保存配置，当前连接可能会断开。", 14, "muted")
        text.setWordWrap(True)
        content.addWidget(text)

        def confirm():
            dialog.accept()
            if self.selected is selected:
                self.forget_network()

        actions = layout(spacing=10)
        actions.addWidget(button("取消", "link", dialog.reject, 36))
        actions.addStretch()
        actions.addWidget(button("忽略此网络", "action", confirm, 36))
        content.addLayout(actions)
        dialog.open()

    def forget_network(self):
        ssid = self.selected.network_key
        self.saved.discard(ssid)
        self.auto_join.discard(ssid)
        if self.current == ssid:
            self.current = None
        self.refresh()
        self.close_details()
