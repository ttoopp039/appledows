"""Small vector illustrations painted at the current screen's device scale."""
from functools import lru_cache

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QWidget

INK = "#162f36"
TEAL = "#097566"
MUTED = "#5d7479"
MINT = "#8cf2ce"

PATHS = {
    "share": "M3 8h17l-5-5M21 16H4l5 5",
    "audio": "M4 14v-3a8 8 0 0 1 16 0v3M7 13H4a1 1 0 0 0-1 1v4a2 2 0 0 0 2 2h2zM17 13h3a1 1 0 0 1 1 1v4a2 2 0 0 1-2 2h-2z",
    "clock": "M3 5v5h5M3 10a9 9 0 1 1 2 8M12 7v5l3 2",
    "tune": "M3 7h5m6 0h7M3 17h9m6 0h3M8 7a3 3 0 1 0 6 0a3 3 0 1 0-6 0M12 17a3 3 0 1 0 6 0a3 3 0 1 0-6 0",
    "logo": "M4 18V8a2 2 0 1 1 4 0v6a4 4 0 0 0 8 0V8a2 2 0 1 1 4 0v10M12 4v7",
    "file": "M5 2h9l5 5v15H5zM14 2v6h5M9 12h6M9 16h4",
    "send": "M3 10L21 3l-7 18-3-8-8-3zM11 13L21 3",
    "check": "M4 12l5 5L20 6",
    "close": "M6 6l12 12M6 18L18 6",
    "plus": "M5 12h14M12 5v14",
    "right": "M10 6l6 6-6 6",
    "down": "M6 9l6 6 6-6",
    "wifi": "M2 8a16 16 0 0 1 20 0M5 12a11 11 0 0 1 14 0M8 16a6 6 0 0 1 8 0M11.5 20a.5.5 0 1 0 1 0a.5.5 0 1 0-1 0",
    "lock": "M7 10V7a5 5 0 0 1 10 0v3M5 10h14v11H5zM12 14v3",
    "save": "M3 14v6h18v-6M12 3v12m-5-5l5 5 5-5",
    "radio": "M9 21l3-9 3 9M8 16a6 6 0 1 1 8 0M5 19a10 10 0 1 1 14 0",
    "tablet": "M4 3h16v18H4zM10 18h4",
    "folder": "M2 19V5h7l2 3h10v11z",
    "refresh": "M3 5v5h5M21 19v-5h-5M3 10a9 9 0 0 1 17-3M21 14a9 9 0 0 1-17 3",
    "warning": "M12 3l10 17H2zM12 9v4m0 3v.2",
}


@lru_cache(maxsize=96)
def icon(name, colour=TEAL, side=20):
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
    <path d="{PATHS[name]}" stroke="{colour}" stroke-width="1.8"
          stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>"""
    pix = QPixmap(side * 3, side * 3)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    pix.setDevicePixelRatio(3)
    return QIcon(pix)


def glyph(name, colour=TEAL, side=20):
    label = QLabel()
    label.setFixedSize(side, side)
    label.setPixmap(icon(name, colour, side).pixmap(QSize(side, side), 3.0))
    return label


FOLDER = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 170 92">
<defs>
 <linearGradient id="g" x2=".55" y2="1"><stop stop-color="#77e3c8"/><stop offset="1" stop-color="#21a691"/></linearGradient>
</defs>
<ellipse cx="86" cy="80" rx="50" ry="5" fill="#d3eee5"/>
<path d="M46 67V23q0-6 6-6h20l10 9h34q6 0 6 6v35z" fill="#087467"/>
<rect x="59" y="11" width="53" height="56" rx="5" fill="#a7dfd1" transform="rotate(-8 85 39)"/>
<g transform="rotate(8 85 39)"><rect x="63" y="7" width="48" height="60" rx="5" fill="white" stroke="#b2dcd0"/>
<path d="M72 17h26m-26 6h15" stroke="#b8dcd4" stroke-width="3" stroke-linecap="round"/></g>
<path d="M42 40q-1-6 5-6h77q6 0 5 6l-6 31q-1 6-8 6H56q-6 0-8-6z" fill="url(#g)"/>
<path d="M85 46v19M76 55l9-9 9 9" stroke="white" stroke-linecap="round" stroke-linejoin="round" stroke-width="4" fill="none"/>
<path d="M21 25h10m-5-5v10M141 56h8m-4-4v8" stroke="#77cbb4" stroke-width="2" stroke-linecap="round"/>
<circle cx="139" cy="20" r="3" fill="#eebd5a"/><circle cx="29" cy="62" r="2" fill="#6ac5b3"/>
</svg>"""

PODS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 260 160">
<defs>
<linearGradient id="shell" x2=".7" y2=".8"><stop stop-color="white"/><stop offset=".55" stop-color="#fafdfd"/><stop offset="1" stop-color="#c0d6d4"/></linearGradient>
<linearGradient id="stem" x2="1" y2=".04"><stop stop-color="#b8cdcd"/><stop offset=".4" stop-color="white"/><stop offset="1" stop-color="#b1caca"/></linearGradient>
<g id="bud">
<rect x="-10" y="0" width="20" height="74" rx="10" fill="url(#stem)"/>
<path d="M-9 67q9 4 18 0" stroke="#9bb0b1" stroke-width="2" fill="none"/>
<path d="M-25-20c32-28 54 0 41 23C7 21-3 32-23 21Q-48 7-25-20" fill="url(#shell)"/>
<ellipse cx="-26" cy="2" rx="10" ry="16" fill="#233a40" transform="rotate(20 -26 2)"/>
<rect x="-7" y="-19" width="16" height="5" rx="2.5" fill="#29414a" transform="rotate(19)"/>
<rect x="-7" y="30" width="3.4" height="20" rx="2" fill="#b8c6c5"/>
</g></defs>
<g fill="none" stroke="#a4dfd1"><ellipse cx="130" cy="88" rx="119" ry="58"/>
<ellipse cx="130" cy="88" rx="96" ry="47"/></g>
<g fill="#79b8aa" fill-opacity=".23"><ellipse cx="76" cy="135" rx="24" ry="4"/>
<ellipse cx="176" cy="134" rx="23" ry="4"/></g>
<use href="#bud" transform="translate(98 54) rotate(21)"/>
<use href="#bud" transform="translate(157 51) scale(-1 1) rotate(16)"/>
</svg>""".replace('href=', 'xlink:href=').replace('<svg ', '<svg xmlns:xlink="http://www.w3.org/1999/xlink" ')


class Art(QWidget):
    def __init__(self, svg, width, height):
        super().__init__()
        self.setFixedSize(width, height)
        self.renderer = QSvgRenderer(QByteArray(svg.encode()), self)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        self.renderer.render(painter)
        painter.end()
