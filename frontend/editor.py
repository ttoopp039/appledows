"""Local layout annotations. Run with python -m frontend.editor [--airpods]."""
import argparse
import json
import sys
from pathlib import Path
from typing import NamedTuple

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
    QPushButton, QStackedLayout, QVBoxLayout, QWidget,
)

from .preview import APP_NAME, DROP_TABS, Preview, font, set_taskbar_icon, symbol


DRAFTS = Path(__file__).with_name(".drafts")
BLUE = QColor("#1967ce")
HANDLES = {
    "lt": Qt.SizeFDiagCursor, "t": Qt.SizeVerCursor, "rt": Qt.SizeBDiagCursor,
    "r": Qt.SizeHorCursor, "rb": Qt.SizeFDiagCursor, "b": Qt.SizeVerCursor,
    "lb": Qt.SizeBDiagCursor, "l": Qt.SizeHorCursor,
}


class Region(NamedTuple):
    # Coordinates are fractions of the content area, excluding the rail and header.
    bounds: tuple
    note: str = ""


def handles(r):
    x, y = r.center().x(), r.center().y()
    return dict(lt=r.topLeft(), t=QPointF(x, r.top()), rt=r.topRight(),
                r=QPointF(r.right(), y), rb=r.bottomRight(), b=QPointF(x, r.bottom()),
                lb=r.bottomLeft(), l=QPointF(r.left(), y))


class Canvas(QWidget):
    changed = Signal()
    selected = Signal()
    created = Signal()

    def __init__(self, name, saved):
        super().__init__()
        self.setAccessibleName(name + "框选画布")
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CrossCursor)
        self.regions = [Region(tuple(item["bounds"]), item["note"]) for item in saved]
        self.index = len(self.regions) - 1
        self.undo_stack = []
        self.redo_stack = []
        self.drag = None
        self.pending = None

    def pixels(self, region):
        x, y, w, h = region.bounds
        return QRectF(x * self.width(), y * self.height(), w * self.width(), h * self.height())

    def select(self, index):
        self.index = index
        self.update()
        self.selected.emit()

    def commit(self, regions, index):
        self.undo_stack.append((self.regions, self.index))
        self.undo_stack = self.undo_stack[-100:]
        self.redo_stack.clear()
        self.regions = regions
        self.select(index)
        self.changed.emit()

    def history(self, redo=False):
        source, target = self.undo_stack, self.redo_stack
        if redo:
            source, target = target, source
        if source and not self.drag:
            target.append((self.regions, self.index))
            self.regions, index = source.pop()
            self.select(index)
            self.changed.emit()

    def remove(self):
        i = self.index
        if i >= 0 and not self.drag:
            regions = self.regions[:i] + self.regions[i+1:]
            self.commit(regions, min(i, len(regions) - 1))

    def set_note(self, text):
        if self.index >= 0:
            self.regions[self.index] = self.regions[self.index]._replace(note=text)
            self.update()
            self.changed.emit()

    def hit(self, pos):
        if self.index >= 0:
            for edge, point in handles(self.pixels(self.regions[self.index])).items():
                if (pos - point).manhattanLength() <= 9:
                    return self.index, edge
        for i in reversed(range(len(self.regions))):
            if self.pixels(self.regions[i]).contains(pos):
                return i, "move"
        return -1, "new"

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        pos = event.position()
        i, mode = self.hit(pos) if not event.modifiers() & Qt.ShiftModifier else (-1, "new")
        if i >= 0:
            self.select(i)
        self.drag = (mode, pos, self.pixels(self.regions[i]) if i >= 0 else QRectF())

    def mouseMoveEvent(self, event):
        pos = event.position()
        if not self.drag:
            _, mode = self.hit(pos)
            self.setCursor(HANDLES.get(mode, Qt.SizeAllCursor if mode == "move" else Qt.CrossCursor))
            return
        mode, start, initial = self.drag
        width, height = self.width(), self.height()
        x = max(0., min(pos.x(), width))
        y = max(0., min(pos.y(), height))
        r = QRectF(initial)
        if mode == "new":
            r = QRectF(start, QPointF(x, y)).normalized()
        elif mode == "move":
            delta = pos - start
            r.moveTo(max(0., min(r.x() + delta.x(), width - r.width())),
                     max(0., min(r.y() + delta.y(), height - r.height())))
        else:
            if "l" in mode:
                r.setLeft(max(0., min(x, r.right() - 20)))
            if "r" in mode:
                r.setRight(min(width, max(x, r.left() + 20)))
            if "t" in mode:
                r.setTop(max(0., min(y, r.bottom() - 20)))
            if "b" in mode:
                r.setBottom(min(height, max(y, r.top() + 20)))
        self.pending = r
        self.update()

    def mouseReleaseEvent(self, event):
        if not self.drag or event.button() != Qt.LeftButton:
            return
        mode, start, initial = self.drag
        self.mouseMoveEvent(event)
        r = self.pending
        self.pending = self.drag = None
        self.update()
        if (event.position() - start).manhattanLength() < 3 or r == initial:
            if mode == "new":
                self.select(-1)
            return
        if mode == "new" and min(r.width(), r.height()) < 20:
            return
        bounds = (r.x()/self.width(), r.y()/self.height(),
                  r.width()/self.width(), r.height()/self.height())
        if mode == "new":
            self.commit(self.regions + [Region(bounds)], len(self.regions))
            self.created.emit()
        else:
            updated = self.regions.copy()
            updated[self.index] = updated[self.index]._replace(bounds=bounds)
            self.commit(updated, self.index)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.pending = self.drag = None
            self.select(-1)
        elif event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.remove()
        elif event.matches(QKeySequence.Undo):
            self.history()
        elif event.matches(QKeySequence.Redo):
            self.history(True)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.fillRect(self.rect(), Qt.white)
            p.setPen(QPen(QColor("#dce4ef"), 1.6, Qt.SolidLine, Qt.RoundCap))
            for y in range(12, self.height(), 24):
                for x in range(12, self.width(), 24):
                    p.drawPoint(x, y)
            if not self.regions and not self.pending:
                p.setPen(BLUE)
                p.setFont(font(18))
                p.drawText(self.rect().translated(0, -17), Qt.AlignCenter, "按住鼠标拖动，框选区域")
                p.setPen(QColor("#64747c"))
                p.setFont(font(14))
                p.drawText(self.rect().translated(0, 16), Qt.AlignCenter, "在左侧写下这个区域要放的内容")
            creating = self.pending is not None and self.drag[0] == "new"
            for i, region in enumerate(self.regions):
                active = i == self.index and not creating
                r = self.pending if active and self.pending is not None else self.pixels(region)
                self.draw_region(p, r, i + 1, region.note, active)
            if creating:
                self.draw_region(p, self.pending, len(self.regions) + 1, "", True)

    def draw_region(self, p, r, number, note, active):
        p.save()
        p.setPen(QPen(BLUE if active else QColor("#83abd9"), 2 if active else 1.3))
        p.setBrush(QColor(42, 121, 223, 26 if active else 12))
        p.drawRoundedRect(r, 6, 6)
        p.save()
        p.setClipRect(r)
        p.setFont(font(13))
        p.setPen(Qt.NoPen)
        p.setBrush(BLUE if active else QColor("#527398"))
        badge = QRectF(r.x() + 9, r.y() + 9, 26, 23)
        if r.height() < 42 or r.width() < 44:
            badge.moveCenter(r.center())
        p.drawRoundedRect(badge, 6, 6)
        p.setPen(Qt.white)
        p.drawText(badge, Qt.AlignCenter, str(number))
        p.setPen(QColor("#204569"))
        p.setFont(font(14))
        if r.width() > 82 and r.height() >= 42:
            p.drawText(r.adjusted(44, 10, -8, -6), Qt.AlignLeft | Qt.TextWrapAnywhere,
                       note or f"区域 {number}")
        p.restore()
        if active:
            p.setBrush(Qt.white)
            p.setPen(QPen(BLUE, 1.5))
            for point in handles(r).values():
                p.drawRoundedRect(QRectF(point.x()-4, point.y()-4, 8, 8), 2, 2)
        p.restore()


class Editor(Preview):
    def __init__(self, directory=DRAFTS, *, airpods=False):
        super().__init__(show_airdrop=False)
        section = "pods" if airpods else "send"
        name = self.nav[section].accessibleName()
        self.setWindowTitle(f"{APP_NAME} · {name} 框选编辑")
        self.setMinimumHeight(620)
        self.directory = directory / "airpods" if airpods else directory
        self.path = self.directory / "layout.json"
        data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.pages = QStackedLayout(self.body)
        self.pages.setContentsMargins(0, 0, 0, 0)
        self.empty = QWidget()
        self.pages.addWidget(self.empty)
        self.canvases = {}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.autosave)
        pages = {section: name} if airpods else DROP_TABS
        for key, title in pages.items():
            canvas = Canvas(title, data.get("pages", {}).get(key, []))
            self.pages.addWidget(canvas)
            self.canvases[key] = canvas
            canvas.changed.connect(self.modified)
            canvas.selected.connect(self.refresh)
            canvas.created.connect(self.focus_note)
        self.panel = self.make_panel()
        self.rail_layout.insertWidget(self.rail_layout.count() - 2, self.panel)
        self.page_changed.connect(self.switch)
        self.navigate(section)
        QShortcut(QKeySequence.Save, self, activated=self.save)

    def make_panel(self):
        panel = QFrame()
        panel.setObjectName("tools")
        panel.setStyleSheet("""
            #tools { border-top: 1px solid #dce3e7; }
            #tools QPushButton { font: 13px "Microsoft YaHei UI"; padding: 0;
                text-align: center; border-radius: 7px; background: #e6ebef; }
            #tools QPushButton:hover { background: #dbe8f9; }
            #tools QPushButton:disabled { color: #93a0aa; background: #edf0f2; }
            #tools QPushButton:focus { border-color: #4285da; }
            #tools QPlainTextEdit { font: 14px "Microsoft YaHei UI"; padding: 5px;
                background: white; border: 1px solid #d5dee3; border-radius: 8px; color: #17232d; }
            #tools QPlainTextEdit:focus { border-color: #2476e4; }
            #tools QPushButton#save { background: #1967ce; color: white; font-weight: bold; }
            #tools QPushButton#save:hover { background: #105ab6; }
        """)
        stack = QVBoxLayout(panel)
        stack.setContentsMargins(4, 14, 4, 0)
        stack.setSpacing(10)

        def button(row, label, callback):
            b = QPushButton(label)
            b.setFixedHeight(32)
            b.clicked.connect(lambda: callback())
            row.addWidget(b)
            return b

        title_row = QHBoxLayout()
        self.caption = QLabel()
        self.caption.setFont(font(14))
        title_row.addWidget(self.caption, 1)
        for direction, icon, hint in ((-1, "previous", "上一个区域"), (1, "next", "下一个区域")):
            b = button(title_row, "", lambda d=direction: self.cycle(d))
            b.setIcon(symbol(icon, 16))
            b.setFixedSize(26, 26)
            b.setToolTip(hint)
            b.setAccessibleName(hint)
        stack.addLayout(title_row)
        self.note = QPlainTextEdit()
        self.note.setMinimumHeight(68)
        self.note.setMaximumHeight(126)
        self.note.setTabChangesFocus(True)
        self.note.setAccessibleName("区域说明")
        self.note.textChanged.connect(lambda: self.canvas.set_note(self.note.toPlainText()))
        stack.addWidget(self.note)
        actions = QHBoxLayout()
        self.undo = button(actions, "撤销", lambda: self.canvas.history())
        self.redo = button(actions, "重做", lambda: self.canvas.history(True))
        self.delete = button(actions, "删除", lambda: self.canvas.remove())
        stack.addLayout(actions)
        save = button(stack, "保存框选", self.save)
        save.setObjectName("save")
        save.setFixedHeight(38)
        save.setToolTip("保存框选和说明  Ctrl+S")
        self.status = QLabel("拖动框可移动，拖动边角可缩放。按住 Shift 可在框内画新框。")
        self.status.setWordWrap(True)
        self.status.setFont(font(12))
        self.status.setStyleSheet("color: #53666f;")
        self.status.setMinimumHeight(52)
        stack.addWidget(self.status)
        return panel

    def switch(self, page):
        editing = page in self.canvases
        self.panel.setVisible(editing)
        self.pages.setCurrentWidget(self.canvases.get(page, self.empty))
        if editing:
            self.canvas = self.canvases[page]
            self.refresh()

    def focus_note(self):
        self.note.setFocus()

    def cycle(self, step):
        count = len(self.canvas.regions)
        if count:
            self.canvas.select((self.canvas.index + step) % count)

    def refresh(self):
        c = self.canvas
        i = c.index
        self.caption.setText(f"区域 {i+1} / {len(c.regions)}" if i >= 0 else "框选编辑")
        self.delete.setEnabled(i >= 0)
        self.undo.setEnabled(bool(c.undo_stack))
        self.redo.setEnabled(bool(c.redo_stack))
        with QSignalBlocker(self.note):
            self.note.setEnabled(i >= 0)
            self.note.setPlaceholderText("这个位置想放什么？" if i >= 0 else "请先在右侧画框或选中已有区域")
            self.note.setPlainText(c.regions[i].note if i >= 0 else "")

    def modified(self):
        self.status.setText("拖动框可移动，拖动边角可缩放。按住 Shift 可在框内画新框。")
        self.timer.start(300)

    def write_layout(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        data = {
            "canvas_px": [self.body.width(), self.body.height()],
            "bounds_format": "x, y, width, height as fractions from top left",
            "pages": {key: [region._asdict() for region in canvas.regions]
                      for key, canvas in self.canvases.items()},
        }
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        temp.replace(self.path)

    def autosave(self):
        try:
            self.write_layout()
        except OSError:
            self.status.setText("自动保存失败，请点击保存框选重试。")

    def save(self):
        if not any(c.regions for c in self.canvases.values()):
            self.status.setText("先在右侧拖出一个框，再保存。")
            return
        self.timer.stop()
        try:
            self.write_layout()
            for key, canvas in self.canvases.items():
                path = self.directory / f"{key}.png"
                if canvas.regions:
                    canvas.resize(self.body.size())
                    if not canvas.grab().save(str(path)):
                        raise OSError(f"无法保存 {path.name}")
                else:
                    path.unlink(missing_ok=True)
        except OSError as error:
            QMessageBox.warning(self, "保存失败", str(error))
            return
        self.status.setText("已保存到本机。回到对话发送「生成」，即可按框选制作。")

    def closeEvent(self, event):
        if self.timer.isActive():
            self.timer.stop()
            self.autosave()
        super().closeEvent(event)


if __name__ == "__main__":
    if sys.platform == "win32":
        from ctypes import windll
        windll.shell32.SetCurrentProcessExplicitAppUserModelID("appledows.Desktop.Editor")
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    parser = argparse.ArgumentParser()
    parser.add_argument("--airpods", action="store_true", help="打开 AirPods 框选画布")
    window = Editor(airpods=parser.parse_args(app.arguments()[1:]).airpods)
    set_taskbar_icon(window)
    window.show()
    sys.exit(app.exec())
