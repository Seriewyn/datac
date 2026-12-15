"""Keep far-offscreen curve vertices out of the paint engine at deep zoom."""

from math import ceil

import numpy as np
import pyqtgraph as pg
from pyqtgraph.graphicsItems.ScatterPlotItem import SymbolAtlas, drawSymbol
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QPainterPath

from tabs.plot_detail import screen_samples


SAFE_OFFSCREEN_DISTANCE = 4096
SAMPLES_PER_PIXEL = 2
MIN_SCREEN_SAMPLES = 512


def _clipped_segments(x, y, rect, connect):
    """Clip line segments to a rectangle without changing their slope."""
    valid = np.isfinite(x) & np.isfinite(y)
    if isinstance(connect, str) and connect == "all" and not valid.all():
        x, y = x[valid], y[valid]
        valid = np.ones(x.size, dtype=bool)
    candidates = valid[:-1] & valid[1:]
    if isinstance(connect, np.ndarray):
        candidates &= connect[:candidates.size]
    elif connect == "pairs":
        candidates[1::2] = False

    for coordinates, lower, upper in ((x, rect.left(), rect.right()), (y, rect.top(), rect.bottom())):
        candidates &= np.maximum(coordinates[:-1], coordinates[1:]) >= lower
        candidates &= np.minimum(coordinates[:-1], coordinates[1:]) <= upper
    indices = np.flatnonzero(candidates)
    if not indices.size:
        return

    starts = np.column_stack((x[indices], y[indices]))
    ends = np.column_stack((x[indices + 1], y[indices + 1]))
    delta = ends - starts
    # Intersect the interval of valid segment positions for each axis.
    enter = np.zeros(indices.size)
    leave = np.ones(indices.size)
    for axis, lower, upper in ((0, rect.left(), rect.right()), (1, rect.top(), rect.bottom())):
        moving = delta[:, axis] != 0
        first = (lower - starts[moving, axis]) / delta[moving, axis]
        last = (upper - starts[moving, axis]) / delta[moving, axis]
        enter[moving] = np.maximum(enter[moving], np.minimum(first, last))
        leave[moving] = np.minimum(leave[moving], np.maximum(first, last))
    intersects = enter <= leave
    clipped_starts = starts + delta * enter[:, None]
    clipped_ends = ends.copy()
    shortened = leave < 1
    clipped_ends[shortened] = starts[shortened] + delta[shortened] * leave[shortened, None]
    for index, start, end in zip(indices[intersects], clipped_starts[intersects], clipped_ends[intersects]):
        yield index, QPointF(*start), QPointF(*end)


class ClippedPlotCurve(pg.PlotCurveItem):
    """Use a pixel-space clipped path when a curve extends far beyond the viewport."""

    def paint(self, painter, option, widget):
        view = self.getViewBox()
        transform = painter.worldTransform()
        if view is None or not transform.isScaling() or transform.isRotating() or self.opts["stepMode"]:
            super().paint(painter, option, widget)
            return

        visible = transform.mapRect(self.mapRectFromItem(view, view.boundingRect()))
        safe = visible.adjusted(-SAFE_OFFSCREEN_DISTANCE, -SAFE_OFFSCREEN_DISTANCE,
                                SAFE_OFFSCREEN_DISTANCE, SAFE_OFFSCREEN_DISTANCE)
        if safe.contains(transform.mapRect(self.boundingRect())):
            super().paint(painter, option, widget)
            return

        x, y = self.getData()
        if x is None or x.size < 2:
            return

        # Clip just beyond the visible area so caps and joins stay outside the plot.
        clip = visible.adjusted(-16, -16, 16, 16)
        pixel_x = x * transform.m11() + transform.dx()
        pixel_y = y * transform.m22() + transform.dy()
        path = QPainterPath()
        previous_index, previous_end = -2, None
        for index, start, end in _clipped_segments(pixel_x, pixel_y, clip, self.opts["connect"]):
            if index != previous_index + 1 or start != previous_end:
                path.moveTo(start)
            path.lineTo(end)
            previous_index, previous_end = index, end
        if path.isEmpty():
            return

        antialias = (self.opts["antialias"] if self._exportOpts is False
                     else self._exportOpts.get("antialias", True))
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, antialias)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.opts["compositionMode"] is not None:
            painter.setCompositionMode(self.opts["compositionMode"])
        for pen in (self.opts["shadowPen"], self.opts["pen"]):
            if pen is not None and pen.style() != Qt.PenStyle.NoPen:
                painter.setPen(pen)
                painter.drawPath(path)
        painter.restore()


class RasterSymbolAtlas(SymbolAtlas):
    """Cache graph markers without antialiasing them."""

    def _extend(self, styles):
        images = []
        for key, (symbol, size, pen, brush) in styles.items():
            side = ceil(self._dpr * (size + max(ceil(pen.widthF()), 1)))
            image = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(self._dpr)
            image.fill(Qt.GlobalColor.transparent)
            with QPainter(image) as painter:
                painter.translate(side / (2 * self._dpr), side / (2 * self._dpr))
                drawSymbol(painter, symbol, size, pen, brush)
            images.append((key, image))
        self._extendFromData([(key, pg.functions.ndarray_from_qimage(image)) for key, image in images])


class GraphCurve(pg.PlotDataItem):
    """Show the full sample data while clipping only the painted line."""

    def __init__(self, *, optimize_display=True, **options):
        self.optimize_display = optimize_display
        self.screen_sample_limit = None
        self._prepared_coordinates = False
        self._prepared_screen = False
        self._building_display = False
        self._screen_cache = None
        super().__init__()
        self.scatter.fragmentAtlas = RasterSymbolAtlas()
        self.curve.setParentItem(None)
        self.curve = ClippedPlotCurve()
        self.curve.setParentItem(self)
        self.curve.sigClicked.connect(self.sigClicked)
        self._detail_timer = QTimer(self, singleShot=True)
        self._detail_timer.timeout.connect(self._refresh_screen_samples)
        self.visibleChanged.connect(self._refresh_screen_samples)
        self.setData(dynamicRangeLimit=None, **options)

    def _auto_screen_detail(self):
        return (self.optimize_display and not self._prepared_screen
                and self.opts["downsample"] == 1 and not self.opts["autoDownsample"])

    def _screen_detail_key(self, view):
        budget = max(MIN_SCREEN_SAMPLES, int(view.width()) * SAMPLES_PER_PIXEL)
        if self.screen_sample_limit is not None:
            budget = min(budget, self.screen_sample_limit)
        ranges = tuple(None if automatic else tuple(limits)
                       for automatic, limits in zip(view.autoRangeEnabled(), view.viewRange()))
        return budget, ranges

    def _getDisplayDataset(self):
        if self._prepared_coordinates and self._datasetMapped is None:
            # The graph worker has already mapped these coordinates. Qt still
            # owns the display dataset and any user-selected downsampling.
            self._datasetMapped = self._dataset
        dataset = super()._getDisplayDataset()
        if not self._building_display:
            return dataset
        if dataset is None or getattr(dataset, "connect", None) is not None or not self._auto_screen_detail():
            self._screen_cache = None
            return dataset
        view = self.getViewBox()
        if view is None:
            return dataset
        key = self._screen_detail_key(view)
        budget, ranges = key
        if len(dataset.x) <= budget:
            self._screen_cache = None
            return dataset
        cached = self._screen_cache
        if cached is not None and cached[0] is dataset and cached[1] == key:
            return cached[2]
        x, y = screen_samples(dataset.x, dataset.y, budget, *ranges)
        rendered = type(dataset)(x, y)
        self._screen_cache = (dataset, key, rendered)
        return rendered

    def set_prepared_data(self, x, y, *, screen_prepared=False):
        self._prepared_coordinates = True
        self._prepared_screen = screen_prepared
        self.setData(x, y)

    def updateItems(self, styleUpdate=True):
        self._building_display = True
        try:
            super().updateItems(styleUpdate=styleUpdate)
        finally:
            self._building_display = False

    def viewRangeChanged(self, vb=None, ranges=None, changed=None):
        super().viewRangeChanged(vb, ranges, changed)
        self._schedule_screen_refresh()

    def viewTransformChanged(self):
        super().viewTransformChanged()
        self._schedule_screen_refresh()

    def _schedule_screen_refresh(self):
        if self._screen_cache is not None and self._auto_screen_detail():
            view = self.getViewBox()
            if view is not None and self._screen_cache[1] != self._screen_detail_key(view):
                self._detail_timer.start()

    def _refresh_screen_samples(self):
        if self.isVisible() and self._dataset is not None and self._auto_screen_detail():
            self.updateItems(styleUpdate=False)

    def set_screen_sample_limit(self, limit):
        if limit != self.screen_sample_limit:
            self.screen_sample_limit = limit
            if self._dataset is not None and self._auto_screen_detail():
                self._detail_timer.start()

    def set_display_optimization(self, enabled):
        if self.optimize_display != enabled:
            self.optimize_display = enabled
            self.updateItems(styleUpdate=False)

    def clear(self):
        self._screen_cache = None
        super().clear()
