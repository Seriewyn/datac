# Copyright (C) 2022 The Qt Company Ltd.
# SPDX-License-Identifier: LicenseRef-Qt-Commercial OR BSD-3-Clause
"""Launch the DATAC desktop application."""

from __future__ import annotations


import sys

from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QFontInfo
from PySide6.QtWidgets import QApplication
from mainwindow import MainWindow
from tabs.graph_legend import GRAPH_TEXT_SIZE
from ui.appearance import application_icon


def main():
    """Create the main window and return the Qt event loop exit code."""
    app = QApplication(sys.argv)
    font = app.font()
    if QFontInfo(font).pixelSize() < GRAPH_TEXT_SIZE:
        font.setPixelSize(GRAPH_TEXT_SIZE)
        app.setFont(font)
    if sys.platform.startswith("linux"):
        desktop_id = "io.github.seriewyn.datac"
        if QStandardPaths.locate(QStandardPaths.StandardLocation.ApplicationsLocation, f"{desktop_id}.desktop"):
            app.setDesktopFileName(desktop_id)
    app.setWindowIcon(application_icon())
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
