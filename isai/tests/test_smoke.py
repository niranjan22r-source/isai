"""Smoke tests for the ISAI Session 1 foundation.

Run with:
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path

# Keep the GUI tests headless and independent of the desktop session.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel

import main

PROJECT_ROOT = Path(__file__).resolve().parent.parent
_app: QApplication | None = None


def setUpModule() -> None:
    global _app
    _app = QApplication.instance() or main.create_application([])


class TestEnvironment(unittest.TestCase):
    def test_pyside6_imports(self) -> None:
        import PySide6
        from PySide6 import QtCore, QtWidgets

        self.assertTrue(PySide6.__version__)
        self.assertTrue(QtCore.qVersion())
        self.assertIsNotNone(QtWidgets.QMainWindow)

    def test_qt_multimedia_imports(self) -> None:
        from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer

        device_descriptions = [
            device.description() for device in QMediaDevices.audioOutputs()
        ]
        self.assertIsInstance(device_descriptions, list)

        # Constructing the playback objects proves the multimedia plugin loads.
        player = QMediaPlayer()
        audio_output = QAudioOutput()
        player.setAudioOutput(audio_output)
        self.assertIsNotNone(player)
        player.deleteLater()
        audio_output.deleteLater()


class TestProjectStructure(unittest.TestCase):
    def test_required_paths_exist(self) -> None:
        required = [
            "main.py",
            "requirements.txt",
            "README.md",
            "DEVELOPMENT_LOG.md",
            ".gitignore",
            "core/__init__.py",
            "ui/__init__.py",
            "services/__init__.py",
            "assets/icons",
            "assets/images",
            "assets/fonts",
            "assets/styles",
            "data/cache",
            "tests",
        ]
        missing = [path for path in required if not (PROJECT_ROOT / path).exists()]
        self.assertEqual(missing, [], f"Missing project paths: {missing}")


class TestMainWindow(unittest.TestCase):
    def test_window_configuration(self) -> None:
        window = main.MainWindow()
        try:
            self.assertEqual(window.windowTitle(), "ISAI Music Player")
            self.assertEqual(window.size().width(), main.DEFAULT_WINDOW_WIDTH)
            self.assertEqual(window.size().height(), main.DEFAULT_WINDOW_HEIGHT)

            central_widget = window.centralWidget()
            self.assertIsNotNone(central_widget)
            labels = central_widget.findChildren(QLabel)
            texts = {label.text() for label in labels}
            self.assertEqual(texts, {"ISAI", "MUSIC PLAYER"})
        finally:
            window.close()

    def test_application_starts_and_stops(self) -> None:
        assert _app is not None
        self.assertTrue(_app.quitOnLastWindowClosed())

        window = main.MainWindow()
        window.show()
        QTimer.singleShot(100, _app.quit)
        exit_code = _app.exec()
        window.close()

        self.assertEqual(exit_code, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
