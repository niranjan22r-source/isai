"""ISAI — a lightweight, Linux-native music player.

Session 1 entry point: creates the application shell only. The music
library, playback controls, and other features arrive in later sessions.
"""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QVBoxLayout,
    QWidget,
)

APP_NAME = "ISAI"
WINDOW_TITLE = "ISAI Music Player"
DEFAULT_WINDOW_WIDTH = 1100
DEFAULT_WINDOW_HEIGHT = 720
MINIMUM_WINDOW_WIDTH = 720
MINIMUM_WINDOW_HEIGHT = 480

STYLE_SHEET = """
QMainWindow {
    background-color: #121212;
}

QWidget#centralWidget {
    background-color: #121212;
}

QLabel#appTitle {
    color: #f2f2f2;
    font-size: 48px;
    font-weight: 600;
    letter-spacing: 12px;
}

QLabel#appSubtitle {
    color: #8a8a8a;
    font-size: 13px;
    letter-spacing: 3px;
}
"""


class MainWindow(QMainWindow):
    """The minimal application shell for ISAI."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(WINDOW_TITLE)
        self.resize(DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT)
        self.setMinimumSize(MINIMUM_WINDOW_WIDTH, MINIMUM_WINDOW_HEIGHT)

        central_widget = QWidget(self)
        central_widget.setObjectName("centralWidget")

        layout = QVBoxLayout(central_widget)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(8)
        layout.addStretch(1)

        title_label = QLabel(APP_NAME, central_widget)
        title_label.setObjectName("appTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title_label)

        subtitle_label = QLabel("MUSIC PLAYER", central_widget)
        subtitle_label.setObjectName("appSubtitle")
        subtitle_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(subtitle_label)

        layout.addStretch(1)

        self.setCentralWidget(central_widget)
        self.setStyleSheet(STYLE_SHEET)


def create_application(argv: list[str] | None = None) -> QApplication:
    """Create or return the single QApplication instance."""
    existing = QApplication.instance()
    if existing is not None:
        return existing

    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    return app


def main() -> int:
    app = create_application()
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
