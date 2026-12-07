"""Cached MathText rendering for channel labels."""

from functools import lru_cache
from math import ceil
import re

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import (
    QStyle, QStyledItemDelegate, QStyleOption, QStyleOptionViewItem, QToolTip, QWidget,
)


MATH_TEXT_SIZE = 14

_DOUBLE_DOLLARS = re.compile(r"(?<!\\)\$\$(.+?)(?<!\\)\$\$")


def _normalize_math(text):
    """Convert double dollar delimiters to Matplotlib MathText delimiters."""
    return _DOUBLE_DOLLARS.sub(lambda match: f"${match.group(1)}$", text)


@lru_cache(maxsize=256)
def _formula_path(text, math_fontfamily=None):
    """Parse and cache the glyph outlines for a valid MathText label."""
    if len(re.findall(r"(?<!\\)\$", text)) < 2:
        return None
    try:
        from matplotlib.font_manager import FontProperties
        from matplotlib.path import Path
        from matplotlib.textpath import TextPath

        glyphs = TextPath((0, 0), text, size=MATH_TEXT_SIZE,
                          prop=FontProperties(family="DejaVu Sans", math_fontfamily=math_fontfamily),
                          usetex=False)
    except (ImportError, ValueError):
        return None
    path = QPainterPath()
    for vertices, code in glyphs.iter_segments():
        points = [QPointF(x, -y) for x, y in zip(vertices[::2], vertices[1::2])]
        if code == Path.MOVETO:
            path.moveTo(points[0])
        elif code == Path.LINETO:
            path.lineTo(points[0])
        elif code == Path.CURVE3:
            path.quadTo(*points)
        elif code == Path.CURVE4:
            path.cubicTo(*points)
        elif code == Path.CLOSEPOLY:
            path.closeSubpath()
    return path if not path.isEmpty() else None


def formula_path(text, math_fontfamily=None):
    """Return a cached outline for the label when it contains supported math."""
    return _formula_path(_normalize_math(text), math_fontfamily)


def draw_formula_path(painter, path, rect, color, preferred_scale, *, elide=False):
    """Draw a formula and optionally clip it horizontally with an ellipsis."""
    if rect.isEmpty():
        return
    bounds = path.boundingRect()
    scale = min(preferred_scale, rect.height() / bounds.height())
    content = QRectF(rect)
    if bounds.width() * scale > rect.width():
        if elide:
            ellipsis = "…"
            ellipsis_width = painter.fontMetrics().horizontalAdvance(ellipsis)
            content.setRight(max(content.left(), content.right() - ellipsis_width))
            painter.save()
            painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
            painter.setPen(color)
            painter.drawText(rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, ellipsis)
            painter.restore()
        else:
            scale = rect.width() / bounds.width()

    left = content.left() + max(0, (content.width() - bounds.width() * scale) / 2)
    painter.save()
    painter.setClipRect(content, Qt.ClipOperation.IntersectClip)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(left, content.center().y())
    painter.scale(scale, scale)
    painter.translate(-bounds.left(), -bounds.center().y())
    painter.fillPath(path, color)
    painter.restore()


def matplotlib_label(text):
    """Prepare a legend label for Matplotlib and escape invalid formula delimiters."""
    normalized = _normalize_math(text)
    if _formula_path(normalized) is not None:
        return normalized
    # Keep invalid formulas readable in Matplotlib too.
    return re.sub(r"(?<!\\)\$", r"\\\$", text)


class ChannelNameDelegate(QStyledItemDelegate):
    """Draw MathText in read-only channel cells using vector outlines."""
    def paint(self, painter, option, index):
        """Paint formulas with the cell's selection colors and preserve ordinary text rendering."""
        path = formula_path(index.data() or "")
        if path is None:
            super().paint(painter, option, index)
            return

        cell = QStyleOptionViewItem(option)
        self.initStyleOption(cell, index)
        cell.text = ""
        view = cell.widget
        style = view.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, cell, painter, view)
        role = (QPalette.ColorRole.HighlightedText if cell.state & QStyle.StateFlag.State_Selected
                else QPalette.ColorRole.Text)
        draw_formula_path(painter, path, cell.rect.adjusted(4, 2, -4, -2),
                          cell.palette.color(role), 0.84 * cell.fontMetrics.height() / MATH_TEXT_SIZE)


class ChannelTooltip(QWidget):
    """Display the nearest reading and render its channel label without rasterizing the formula."""
    PADDING = 5

    def __init__(self, parent):
        """Create a tooltip that does not take pointer or keyboard focus."""
        super().__init__(parent, Qt.WindowType.ToolTip | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFont(QToolTip.font())
        self.name = self.reading = ""
        self.path = None

    def show_reading(self, position, name, reading):
        """Update the reading and position the tooltip within the active screen."""
        if (name, reading) != (self.name, self.reading):
            self.name, self.reading = name, reading
            self.path = formula_path(name)
            metrics = self.fontMetrics()
            if self.path is None:
                title_width = metrics.horizontalAdvance(name)
                self.title_height = metrics.height()
            else:
                bounds = self.path.boundingRect()
                title_width = ceil(bounds.width())
                self.title_height = max(metrics.height(), ceil(bounds.height()))
            self.resize(max(title_width, metrics.horizontalAdvance(reading)) + 2 * self.PADDING,
                        self.title_height + metrics.height() + 2 * self.PADDING)
            self.update()

        anchor = position + QPoint(14, 20)
        screen = QGuiApplication.screenAt(position)
        if screen is not None:
            area = screen.availableGeometry()
            if anchor.y() + self.height() > area.bottom() + 1:
                anchor.setY(max(area.top(), position.y() - self.height() - 6))
            anchor.setX(max(area.left(), min(anchor.x(), area.right() - self.width() + 1)))
        self.move(anchor)
        if not self.isVisible():
            self.show()

    def paintEvent(self, event):
        """Paint the themed tooltip panel, channel label and measurement."""
        palette = QToolTip.palette()
        option = QStyleOption()
        option.initFrom(self)
        option.palette = palette
        color = palette.color(QPalette.ColorGroup.Inactive, QPalette.ColorRole.ToolTipText)
        padding = self.PADDING
        metrics = self.fontMetrics()
        with QPainter(self) as painter:
            self.style().drawPrimitive(QStyle.PrimitiveElement.PE_PanelTipLabel, option, painter, self)
            painter.setPen(color)
            if self.path is None:
                painter.drawText(padding, padding + metrics.ascent(), self.name)
            else:
                bounds = self.path.boundingRect()
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.translate(padding - bounds.left(), padding + self.title_height / 2 - bounds.center().y())
                painter.fillPath(self.path, color)
                painter.restore()
            painter.drawText(padding, padding + self.title_height + metrics.ascent(), self.reading)
