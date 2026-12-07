"""A scrollable legend that paints labels and formulas in the graph scene."""

import pyqtgraph as pg
from pyqtgraph.graphicsItems.ScatterPlotItem import drawSymbol
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import QGraphicsProxyWidget, QScrollBar, QSizePolicy

from tabs.math_text import MATH_TEXT_SIZE, formula_path


LEGEND_HEIGHT = 72
SCROLLBAR_SIZE = 14
COLUMN_SPACING = 12
GRAPH_TEXT_SIZE = MATH_TEXT_SIZE + 1


class GraphLegend(pg.GraphicsWidget):
    """Paint curve samples and cached label outlines in a scrollable plot legend."""
    curve_menu_requested = Signal(object, object)

    def __init__(self):
        """Set the legend dimensions, font and scroll bars."""
        super().__init__()
        self.entries = []
        self.highlighted_curve = None
        self.text_color = QColor()
        self.font = QFont()
        self.font.setPixelSize(GRAPH_TEXT_SIZE)
        self.row_height = 22
        self.column_widths = []
        self.body = QRectF()
        self.setMinimumHeight(LEGEND_HEIGHT)
        self.setMaximumHeight(LEGEND_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.vertical, self.vertical_proxy = self._scrollbar(Qt.Orientation.Vertical)
        self.horizontal, self.horizontal_proxy = self._scrollbar(Qt.Orientation.Horizontal)

    def _scrollbar(self, orientation):
        """Create a scroll bar hosted inside the graphics scene."""
        bar = QScrollBar(orientation)
        bar.setSingleStep(self.row_height)
        bar.valueChanged.connect(lambda _: self.update())
        proxy = QGraphicsProxyWidget(self)
        proxy.setWidget(bar)
        proxy.setZValue(1)
        proxy.hide()
        return bar, proxy

    def set_entries(self, curves):
        """Measure the labels and arrange the visible curves in columns."""
        metrics = QFontMetricsF(self.font)
        self.entries = []
        heights = [max(22, metrics.height() + 4)]
        for curve, text in curves:
            path = formula_path(text)
            if path is None:
                width = metrics.horizontalAdvance(text)
            else:
                bounds = path.boundingRect()
                width = bounds.width()
                heights.append(bounds.height() + 6)
            self.entries.append((curve, text, path, width + 29))
        self.row_height = max(heights)
        self._layout_entries()

    def set_text_color(self, color):
        """Set the text color and repaint the legend."""
        self.text_color = color
        self.update()

    def resizeEvent(self, event):
        """Recompute column and scrollbar geometry after resizing."""
        super().resizeEvent(event)
        if hasattr(self, "horizontal"):
            self._layout_entries()

    @property
    def content_width(self):
        """Return the width of all columns including spacing."""
        return sum(self.column_widths) + COLUMN_SPACING * max(0, len(self.column_widths) - 1)

    @property
    def content_height(self):
        """Return the height of all legend rows."""
        columns = len(self.column_widths)
        return ((len(self.entries) + columns - 1) // columns) * self.row_height if columns else 0

    def _fit_columns(self, width):
        """Choose how many legend columns fit in the given width."""
        self.column_widths = []
        if not self.entries:
            return
        smallest_entry = min(entry[3] for entry in self.entries)
        capacity = int((width + COLUMN_SPACING) // (smallest_entry + COLUMN_SPACING))
        max_columns = min(len(self.entries), max(1, capacity))
        for count in range(max_columns, 0, -1):
            self.column_widths = [max(entry[3] for entry in self.entries[column::count])
                                  for column in range(count)]
            if self.content_width <= width:
                break

    def _layout_entries(self):
        """Determine the scrollable viewport and scrollbar ranges."""
        width, height = self.size().width(), self.size().height()
        self._fit_columns(width)
        vertical = self.content_height > height
        if vertical:
            self._fit_columns(max(0, width - SCROLLBAR_SIZE))
        horizontal = self.content_width > width - (SCROLLBAR_SIZE if vertical else 0)
        if horizontal and not vertical and self.content_height > height - SCROLLBAR_SIZE:
            vertical = True
            self._fit_columns(max(0, width - SCROLLBAR_SIZE))
        body_width = max(0, width - (SCROLLBAR_SIZE if vertical else 0))
        body_height = max(0, height - (SCROLLBAR_SIZE if horizontal else 0))
        self.body = QRectF(0, 0, body_width, body_height)
        self.vertical_proxy.setGeometry(QRectF(body_width, 0, SCROLLBAR_SIZE, body_height))
        self.horizontal_proxy.setGeometry(QRectF(0, body_height, body_width, SCROLLBAR_SIZE))
        self.vertical.setPageStep(int(body_height))
        self.horizontal.setPageStep(int(body_width))
        self.vertical.setRange(0, max(0, int(self.content_height - body_height + 0.999)))
        self.horizontal.setRange(0, max(0, int(self.content_width - body_width + 0.999)))
        self.vertical_proxy.setVisible(vertical)
        self.horizontal_proxy.setVisible(horizontal)
        self.update()

    def wheelEvent(self, event):
        """Scroll the legend vertically when it contains hidden rows."""
        if self.vertical.maximum() and event.delta():
            bar = self.vertical
            bar.setValue(bar.value() - round(event.delta() / 120 * self.row_height))
            event.accept()
        else:
            super().wheelEvent(event)

    def curve_at(self, scene_position):
        """Find the legend entry under the pointer, accounting for scroll offsets."""
        position = self.mapFromScene(scene_position)
        if not self.body.contains(position):
            return None
        x = position.x() + self.horizontal.value()
        y = position.y() + self.vertical.value()
        row = int(y // self.row_height)
        columns = len(self.column_widths)
        for column, width in enumerate(self.column_widths):
            if 0 <= x < width:
                index = row * columns + column
                if index < len(self.entries) and x < self.entries[index][3]:
                    return self.entries[index][0]
                return None
            x -= width + COLUMN_SPACING
        return None

    def mouseClickEvent(self, event):
        """Open the curve menu when a legend entry is right-clicked."""
        if event.button() == Qt.MouseButton.RightButton:
            curve = self.curve_at(event.scenePos())
            if curve is not None:
                event.accept()
                self.curve_menu_requested.emit(curve, event.screenPos().toPoint())

    def paint(self, painter, *args):
        """Draw the visible part of the legend at the current scroll position."""
        painter.save()
        painter.setClipRect(self.body, Qt.ClipOperation.IntersectClip)
        painter.translate(-self.horizontal.value(), -self.vertical.value())
        self.draw_entries(painter, self.vertical.value(), self.body.height())
        painter.restore()

    def draw_entries(self, painter, top=0, height=None):
        """Draw the entire legend for exports, or only visible rows on screen."""
        if not self.entries:
            return
        painter.save()
        painter.setFont(self.font)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        columns = len(self.column_widths)
        offsets = [0]
        for width in self.column_widths[:-1]:
            offsets.append(offsets[-1] + width + COLUMN_SPACING)
        for index, (curve, text, formula, entry_width) in enumerate(self.entries):
            row, column = divmod(index, columns)
            y = row * self.row_height
            if height is not None and (y + self.row_height < top or y > top + height):
                continue
            x = offsets[column]
            center = y + self.row_height / 2
            if height is not None and curve is self.highlighted_curve:
                highlight = QColor(self.text_color)
                highlight.setAlpha(42)
                painter.fillRect(QRectF(x, y, entry_width, self.row_height), highlight)
            opts = curve.opts
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            painter.setPen(opts["pen"])
            painter.drawLine(QPointF(x + 2, center), QPointF(x + 22, center))
            if opts["symbol"] is not None:
                painter.save()
                painter.translate(x + 12, center)
                drawSymbol(painter, opts["symbol"], opts["symbolSize"], opts["symbolPen"], opts["symbolBrush"])
                painter.restore()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            if formula is None:
                painter.setPen(self.text_color)
                text_rect = QRectF(x + 27, y, self.column_widths[column] - 27, self.row_height)
                painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
            else:
                bounds = formula.boundingRect()
                painter.save()
                painter.translate(x + 27 - bounds.left(), center - bounds.center().y())
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(self.text_color)
                painter.drawPath(formula)
                painter.restore()
        painter.restore()
