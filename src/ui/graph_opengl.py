"""Use a hardware OpenGL viewport when Qt can create one."""

import logging

from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QGuiApplication, QOffscreenSurface, QOpenGLContext
from PySide6.QtOpenGLWidgets import QOpenGLWidget


LOG = logging.getLogger(__name__)
GL_RENDERER = 0x1F01
SOFTWARE_RENDERERS = ("llvmpipe", "softpipe", "swrast", "software", "swiftshader", "gdi generic")


def _renderer_name():
    """Query the renderer before switching away from the working raster viewport."""
    if QGuiApplication.platformName() in ("offscreen", "minimal", "vnc"):
        return ""
    context = QOpenGLContext()
    if not context.create():
        return ""
    surface = QOffscreenSurface()
    surface.setFormat(context.format())
    surface.create()
    if not surface.isValid() or not context.makeCurrent(surface):
        return ""
    try:
        renderer = context.functions().glGetString(GL_RENDERER)
        if isinstance(renderer, bytes):
            return renderer.decode(errors="replace")
        return renderer or ""
    finally:
        context.doneCurrent()


class GraphOpenGLViewport(QOpenGLWidget):
    unavailable = Signal()

    def __init__(self):
        super().__init__()
        surface_format = self.format()
        surface_format.setSamples(0)
        self.setFormat(surface_format)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self, self._check_context)

    def _check_context(self):
        if not self.isValid():
            self.unavailable.emit()


def hardware_viewport():
    """Return a Qt OpenGL viewport when the renderer is hardware-backed."""
    try:
        renderer = _renderer_name()
    except (AttributeError, RuntimeError, TypeError):
        renderer = ""
    if not renderer or any(software in renderer.casefold() for software in SOFTWARE_RENDERERS):
        LOG.warning("Graph OpenGL acceleration unavailable. Using the CPU renderer.")
        return None
    LOG.info("Graph OpenGL renderer: %s", renderer)
    return GraphOpenGLViewport()
