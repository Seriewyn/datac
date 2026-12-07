# Copyright (C) 2022 The Qt Company Ltd.
# SPDX-License-Identifier: LicenseRef-Qt-Commercial OR BSD-3-Clause
"""Launch the DATAC desktop application."""

from __future__ import annotations


import argparse
import sys

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication
from mainwindow import MainWindow
from ui.appearance import application_icon


def instrument_count(value):
    """Parse a positive number of simulated instruments."""
    try:
        count = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected a positive integer") from exc
    if count < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return count


def main():
    """Create the main window and return the Qt event loop exit code."""
    parser = argparse.ArgumentParser(description="Launch DATAC.")
    parser.add_argument(
        "--simulate", nargs="?", const=1, default=0, type=instrument_count, metavar="COUNT",
        help="Simulate COUNT acquisition instruments (one if COUNT is omitted).",
    )
    parser.add_argument("--graph-opengl", action="store_true", default=True,
                        help="Try hardware OpenGL acceleration for the graph (default).")
    parser.add_argument("--fps", action="store_true", help="Show the graph's repaint rate.")
    options, qt_args = parser.parse_known_args(sys.argv[1:])
    if sys.platform == "darwin":
        from ui.macos import set_application_name

        set_application_name("Datac")
        QApplication.setApplicationName("Datac")
    app = QApplication([sys.argv[0], *qt_args])
    if sys.platform.startswith("linux"):
        desktop_id = "io.github.seriewyn.datac"
        if QStandardPaths.locate(QStandardPaths.StandardLocation.ApplicationsLocation, f"{desktop_id}.desktop"):
            app.setDesktopFileName(desktop_id)
    app.setWindowIcon(application_icon())
    window = MainWindow(simulate=options.simulate, graph_opengl=options.graph_opengl, show_fps=options.fps)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
