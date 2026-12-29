"""Compare local SVG concepts at display and sidebar sizes. No saved selection."""
import sys
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFont, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from .preview import APP_NAME, Preview, font


CONCEPTS = ("圆肩", "弧缺", "叶窗", "流窗", "窗影", "切面")
DIRECTORY = Path(__file__).with_name("concepts")


def tile(number, name, icon):
    button = QPushButton()
    button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    button.setAccessibleName(f"{number:02} {name}")
    button.setFocusPolicy(Qt.TabFocus)
    column = QVBoxLayout(button)
    column.setContentsMargins(22, 16, 22, 22)
    column.setSpacing(0)
    caption = QLabel(f"{number:02}   {name}")
    caption.setFont(font(14))
    caption.setStyleSheet("color: #50636a")
    column.addWidget(caption)
    column.addStretch(2)
    symbol = QLabel()
    symbol.setPixmap(icon.pixmap(QSize(140, 140), 2.0))
    column.addWidget(symbol, 0, Qt.AlignCenter)
    column.addStretch(3)
    brand = QHBoxLayout()
    brand.setSpacing(9)
    brand.addStretch()
    mark = QLabel()
    mark.setPixmap(icon.pixmap(QSize(36, 36), 3.0))
    brand.addWidget(mark)
    word = QLabel(APP_NAME)
    word.setFont(font(22, QFont.Bold))
    brand.addWidget(word)
    brand.addStretch()
    column.addLayout(brand)
    for label in button.findChildren(QLabel):
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
    return button


class Gallery(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("appledows · 图标对比    |    点击或按 1–6 查看侧栏效果")
        self.setWindowIcon(QIcon(str(DIRECTORY / "04.svg")))
        self.resize(1022, 641)
        self.setMinimumSize(780, 525)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setFocus()
        self.setObjectName("gallery")
        self.setStyleSheet("""
            #gallery { background: #dce3ed; }
            QLabel { background: transparent; color: #17232d; }
            QPushButton { background: white; border: 2px solid transparent; }
            QPushButton:hover { background: #f3f7fe; }
            QPushButton:focus { border-color: #4285da; }
            QPushButton:pressed { background: #e2edff; }
        """)
        self.preview = Preview()
        self.preview.setParent(self, Qt.Window)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(1)
        for i, name in enumerate(CONCEPTS):
            number = i + 1
            icon = QIcon(str(DIRECTORY / f"{number:02}.svg"))
            button = tile(number, name, icon)
            grid.addWidget(button, i // 3, i % 3)
            button.clicked.connect(lambda checked=False, n=number: self.show_concept(n))
            for target in (self, self.preview):
                QShortcut(QKeySequence(str(number)), target, activated=button.click)
        QShortcut(QKeySequence("Escape"), self.preview, activated=self.preview.close)

    def show_concept(self, number):
        self.preview.set_logo(DIRECTORY / f"{number:02}.svg")
        self.preview.setWindowTitle(
            f"appledows · {number:02} {CONCEPTS[number - 1]}    |    1–6 切换    Esc 返回")
        self.preview.show()
        self.preview.raise_()
        self.preview.activateWindow()

    def closeEvent(self, event):
        self.preview.close()
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    gallery = Gallery()
    gallery.show()
    sys.exit(app.exec())
