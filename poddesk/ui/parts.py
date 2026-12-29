"""Visual primitives shared by the appledows panels."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from .art import INK, TEAL, MINT, MUTED, icon

STYLES = """
QMainWindow, #canvas { background: #f3f6f7; }
QLineEdit { padding: 7px 11px; border-radius: 7px; border: 1px solid #bfd1d2; color:#162f36; background:white; }
QLineEdit:focus { border: 1px solid #097566; }
#rail { background:#102f36; }
QFrame#card { background: white; border:1px solid #e0e8e8; border-radius:15px; }
QFrame#mint { background: #dcf5ee; border-radius:15px; }
QFrame#alert { background:#fff3da; border:1px solid #f7e3b4; border-radius:12px; }
QFrame#railcard { background:#1e4046; border-radius:12px; }
QFrame#rule { background: #e7eded; }
QMenu#airdropMenu { background: white; color:#17383e; border:1px solid #d5e6e3; padding:5px; }
QMenu#airdropMenu::item { padding:8px 24px 8px 32px; border-radius:5px; }
QMenu#airdropMenu::item:selected { background:#e4f4ef; color:#087563; }
QMenu#airdropMenu::item:checked { color:#087563; font-weight:bold; }
QScrollArea, QScrollArea > QWidget > QWidget { background:transparent; border:0; }
QScrollBar:vertical { width: 6px; background: transparent; }
QScrollBar::handle:vertical { background: #c6d6d6; min-height: 24px; border-radius:3px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
QPushButton { border: 1px solid transparent; border-radius: 8px; color: #097566;
              padding: 6px 12px; background: #eaf6f2; }
QPushButton:hover { background: #d8efe8; }
QPushButton:pressed { background: #c9e7df; }
QPushButton#primary { color:white; background:#087563; padding:8px 18px; }
QPushButton#primary:hover { background:#045d50; }
QPushButton#primary:pressed { background:#024338; }
QPushButton#quiet { background: transparent; color:#536a71; padding:4px 7px; }
QPushButton#quiet:hover { background: #eef4f3; color:#0a6a5f; }
QPushButton#nav { color:#bfd1d2; text-align:left; background:transparent; padding:11px 14px; }
QPushButton#nav:hover { background:#1e4046; }
QPushButton#nav:checked { background:#23534f; color:#8cf2ce; }
QPushButton#railButton { color:#d8edeb; background: #21444b; }
QPushButton#railButton:hover { background: #2b5158; }
QPushButton#drop { background:#f5fbf9; border:1px dashed #9bcdbc; border-radius:12px; }
QPushButton#drop:hover { background:#e2f6ee; border-color:#159579; }
QPushButton#choice { text-align:left; background:white; border:1px solid #dce5e5; }
QPushButton#choice:hover { border-color:#98ccbf; background:#f5fbf9; }
QPushButton#choice:checked { background:#ebfaf4; border:1px solid #0f9278; }
QPushButton#primary:disabled, QPushButton:disabled { background:#edf1f1; color:#718486; }
QPushButton:focus, QPushButton#nav:focus, QPushButton#choice:focus, QPushButton#drop:focus {
    border: 2px solid #249aaa;
}
QProgressBar { border:0; background:#d9e9e6; border-radius:3px; }
QProgressBar::chunk { background:#1ba584; border-radius:3px; }
"""


def font(size, bold=False):
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(size)
    f.setBold(bold)
    return f


def box(horizontal=False, margin=0, space=10, style=""):
    widget = QFrame() if style else QWidget()
    widget.setObjectName(style)
    layout = (QHBoxLayout if horizontal else QVBoxLayout)(widget)
    layout.setContentsMargins(*((margin,) * 4 if isinstance(margin, int) else margin))
    layout.setSpacing(space)
    return widget


def row(*args, **kwargs):
    return box(True, *args, **kwargs)


def put(widget, *items):
    for item in items:
        if isinstance(item, int):
            widget.layout().addStretch(item)
        elif isinstance(item, tuple):
            widget.layout().addWidget(*item)
        elif item is not None:
            widget.layout().addWidget(item)
    return widget


def replace(panel, content):
    old = panel.layout().takeAt(0)
    if old:
        old.widget().hide()
        old.widget().deleteLater()
    if content:
        panel.layout().addWidget(content)
    panel.setVisible(bool(content))


def scroll(child):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setFrameShape(QFrame.NoFrame)
    area.setWidget(child)
    return area


class Elided(QLabel):
    """Use the available width without letting untrusted names resize the window."""
    def __init__(self, value):
        super().__init__()
        self.value = value
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setAccessibleName(value)

    def resizeEvent(self, event):
        text = self.fontMetrics().elidedText(self.value, Qt.ElideMiddle, self.width())
        self.setText(text)
        super().resizeEvent(event)


def label(text, size=13, colour=INK, bold=False, *, elide=False, wrap=False):
    value = " ".join(str(text).splitlines())
    result = Elided(value) if elide else QLabel()
    result.setTextFormat(Qt.PlainText)
    if not elide:
        result.setText(value)
    result.setFont(font(size, bold))
    result.setMinimumHeight(size + 7)
    result.setWordWrap(wrap)
    result.setStyleSheet(f"color:{colour}; background:transparent;")
    return result


def badge(text, colour=TEAL, bg="#e3f4ee"):
    chip = label(text, 12, colour, True)
    chip.setAlignment(Qt.AlignCenter)
    chip.setStyleSheet(f"background:{bg}; color:{colour}; padding:4px 9px; border-radius:7px;")
    chip.setFixedHeight(28)
    return chip


def button(text, callback, style="", symbol=None, *, enabled=True, alt=""):
    b = QPushButton(text)
    b.setObjectName(style)
    b.setAccessibleName(alt or text.strip())
    b.setFont(font(14 if style in ("nav", "primary") else 13, style != "quiet"))
    b.setCursor(Qt.PointingHandCursor)
    b.setEnabled(enabled)
    if symbol:
        c = {"nav": MINT, "primary": "#ffffff", "quiet": MUTED}.get(style, TEAL)
        b.setIcon(icon(symbol, c))
        b.setIconSize(QSize(18, 18))
    b.clicked.connect(lambda _checked=False: callback())
    return b


def rule():
    line = QFrame()
    line.setObjectName("rule")
    line.setFixedHeight(1)
    return line


def fill(b, child):
    layout = QVBoxLayout(b)
    layout.setContentsMargins(0, 0, 0, 0)
    child.setAttribute(Qt.WA_TransparentForMouseEvents)
    layout.addWidget(child)
    return b


def size_text(n):
    if n is None:
        return "大小未知"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
