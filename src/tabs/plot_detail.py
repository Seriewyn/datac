"""Select representative samples for dense on-screen curves."""

from array import array
from bisect import bisect_left
from dataclasses import dataclass
from math import isfinite

import numpy as np


class SampleOverview:
    """Cache extrema for completed blocks of an append-only series."""

    block_size = 64
    fanout = 2

    def __init__(self):
        self.levels = []

    @staticmethod
    def _summarize(values, indices):
        first = last = low = high = gap = None
        for index in indices:
            if first is None:
                first = index
            last = index
            value = values[index]
            if not isfinite(value):
                if gap is None:
                    gap = index
            else:
                if low is None or value < values[low]:
                    low = index
                if high is None or value > values[high]:
                    high = index
        return tuple(sorted({index for index in (first, last, low, high, gap) if index is not None}))

    def indices(self, values, start, stop, budget):
        """Return ordered representatives plus both endpoints of the visible window."""
        if stop - start <= budget:
            return range(start, stop)
        groups = max(1, budget // 5)
        size = (stop - start + groups - 1) // groups
        if size < self.block_size:
            selected = {start, stop - 1}
            for index in range(start, stop, size):
                selected.update(self._summarize(values, range(index, min(stop, index + size))))
            return sorted(selected)
        level = 0
        size = self.block_size
        blocks = [(size, self._blocks(values, level, size, stop))]
        while (stop - start) > size * max(1, budget // 5):
            level += 1
            size *= self.fanout
            blocks.append((size, self._blocks(values, level, size, stop)))

        selected = [start]
        index = start
        while index < stop:
            for size, summaries in reversed(blocks):
                if index % size == 0 and index + size <= stop:
                    selected.extend(summaries[index // size])
                    index += size
                    break
            else:
                end = min(stop, (index // self.block_size + 1) * self.block_size)
                selected.extend(self._summarize(values, range(index, end)))
                index = end
        selected.append(stop - 1)
        return sorted(set(selected))

    def _blocks(self, values, level, size, stop):
        if level == len(self.levels):
            self.levels.append([])
        blocks = self.levels[level]
        for block in range(len(blocks), stop // size):
            if level == 0:
                indices = range(block * size, (block + 1) * size)
            else:
                children = self.levels[level - 1][block * self.fanout:(block + 1) * self.fanout]
                indices = (index for child in children for index in child)
            blocks.append(self._summarize(values, indices))
        return blocks


@dataclass(frozen=True)
class CurveSamples:
    """Prepare a fixed window of append-only samples without touching Qt objects."""
    times: array
    values: array
    sampled_indices: array | None
    overview: SampleOverview
    start: int
    stop: int
    unit: float
    exponent: int
    budget: int | None
    transform: tuple = ("", False, (False, False))
    screen_window: tuple | None = None
    resumed_indices: array | None = None
    reference_scale: tuple[float, float] | None = None
    channel_offsets: array | None = None

    def _sample_range(self):
        if self.sampled_indices is None:
            return self.start, self.stop
        start = bisect_left(self.sampled_indices, self.start)
        stop = bisect_left(self.sampled_indices, self.stop, lo=start)
        if self.budget is not None and 0 < start < stop and self.sampled_indices[start] != self.start:
            # The sweep just before the window can belong to another instrument.
            # Keep this curve's own preceding point so the line reaches the left edge.
            start -= 1
        return start, stop

    def pause_edges(self, start, stop):
        """Return the two neighbouring sample indices at each resume within this window."""
        if not self.resumed_indices or self.transform[0]:
            return np.empty(0, dtype=int)
        first = bisect_left(self.resumed_indices, start + 1)
        last = bisect_left(self.resumed_indices, stop, lo=first)
        resumed = np.asarray(self.resumed_indices[first:last], dtype=int)
        return np.union1d(resumed - 1, resumed)

    def prepare(self):
        start, stop = self._sample_range()
        sampled = self.sampled_indices
        edges = self.pause_edges(start, stop)
        if self.budget is not None and stop - start > self.budget:
            indices = self.overview.indices(self.values, start, stop, self.budget)
            # Keep the first segment intact when drawing through the window edge.
            indices = np.union1d(indices, np.concatenate(([start, start + 1], edges)))
            y = np.fromiter((self.values[index] for index in indices), dtype=float, count=len(indices))
        else:
            indices = range(start, stop)
            y = np.asarray(self.values[start:stop])
        source_indices = indices if sampled is None else (sampled[index] for index in indices)
        if isinstance(source_indices, range) and self.channel_offsets is None:
            x = np.asarray(self.times[start:stop])
        else:
            offsets = self.channel_offsets
            x = np.fromiter((self.times[index] + (offsets[index] if offsets is not None else 0)
                             for index in source_indices), dtype=float, count=len(indices))
        keep = edges - start
        if not isinstance(indices, range) and edges.size:
            keep = np.searchsorted(indices, edges)
        x = x / self.unit
        if self.reference_scale is not None:
            y = reference_samples(y, *self.reference_scale)
        elif self.exponent:
            y = normalize_samples(y, self.exponent)
        x, y = map_plot_samples(x, y, *self.transform)
        if self.screen_window is not None:
            x, y = screen_samples(x, y, *self.screen_window, keep=keep)
        return (x, y), keep


def normalize_samples(values, exponent):
    """Keep the divisor representable for the smallest subnormal values."""
    if exponent < -323:
        return values * 1e308 * 1e16
    return values / 10.0 ** exponent


def reference_samples(values, reference, scale):
    """Express a measurement as divisions relative to the reference line."""
    with np.errstate(over="ignore", invalid="ignore"):
        return (values - reference) / scale


def map_plot_samples(x, y, mode, subtract_mean, log_axes):
    """Apply the graph's coordinate transforms before screen reduction."""
    if not len(x):
        return x, y
    if mode in ("derivative", "phase"):
        with np.errstate(divide="ignore", invalid="ignore"):
            slope = np.diff(y) / np.diff(x)
        x, y = (y if mode == "phase" else x)[:-1], slope
    else:
        if subtract_mean:
            y = y - np.mean(y)
        if mode == "fft":
            if len(x) == 1 or x[-1] == x[0]:
                x, y = np.array([0.0]), np.array([abs(np.mean(y))])
            else:
                spacing = np.diff(x)
                if np.any(np.abs(spacing - spacing[0]) > abs(spacing[0]) / 1000):
                    uniform = np.linspace(x[0], x[-1], len(x))
                    y = np.interp(uniform, x, y)
                interval = (x[-1] - x[0]) / (len(x) - 1)
                x, y = np.fft.rfftfreq(len(y), interval), np.abs(np.fft.rfft(y) / len(y))
            if log_axes[0]:
                x, y = x[1:], y[1:]
    mapped = []
    for coordinates, logarithmic in zip((x, y), log_axes):
        if logarithmic:
            with np.errstate(divide="ignore", invalid="ignore"):
                coordinates = np.log10(coordinates)
            coordinates[~np.isfinite(coordinates)] = np.nan
        mapped.append(coordinates)
    return tuple(mapped)


def average_plot_samples(curves):
    """Average traces whose sampling coordinates match exactly."""
    x_values = mean = None
    count = 0
    for x, y in curves:
        if y is None or not y.size:
            continue
        if mean is None:
            x_values, mean = x, y.astype(float, copy=True)
            count = 1
        elif not np.array_equal(x, x_values):
            return None
        else:
            count += 1
            mean *= (count - 1) / count
            mean += y / count
    return (x_values, mean) if mean is not None else None


def prepare_plot_samples(windows, average_window):
    """Calculate an exact average before reducing its display samples and inputs."""
    prepared = [window.prepare() for window in windows]
    curves = [curve for curve, _ in prepared]
    if average_window is None:
        return curves, None
    edges = [keep for _, keep in prepared]
    average = average_plot_samples(curves)
    if average is not None:
        average = screen_samples(*average, *average_window, keep=np.unique(np.concatenate(edges)))
    return [screen_samples(*curve, *average_window, keep=keep)
            for curve, keep in zip(curves, edges)], average


def _extreme_indices(values, block_size):
    """Keep the original sample indices of each block's minimum and maximum."""
    padding = (-len(values)) % block_size
    blocks = np.pad(np.asarray(values, dtype=float), (0, padding),
                    constant_values=np.nan).reshape(-1, block_size)
    offsets = np.arange(len(blocks)) * block_size
    finite = np.isfinite(blocks)
    present = finite.any(axis=1)
    low = np.argmin(np.where(finite, blocks, np.inf), axis=1)
    high = np.argmax(np.where(finite, blocks, -np.inf), axis=1)
    return (offsets + low)[present], (offsets + high)[present]


def _sample_indices(x, y, budget, ordered):
    """Keep endpoints, extrema in acquisition order, and both sides of data gaps."""
    if len(x) <= budget:
        return np.arange(len(x))
    points_per_block = 4 if ordered else 6
    block_size = (len(x) * points_per_block + budget - 1) // budget
    starts = np.arange(0, len(x), block_size)
    ends = np.minimum(starts + block_size, len(x)) - 1
    arrays = [starts, ends, *_extreme_indices(y, block_size)]
    if not ordered:
        arrays.extend(_extreme_indices(x, block_size))
    finite = np.isfinite(x) & np.isfinite(y)
    boundaries = np.flatnonzero(finite[1:] != finite[:-1])
    gap_budget = budget // 4
    if boundaries.size > gap_budget:
        boundaries = boundaries[np.linspace(0, boundaries.size - 1, num=gap_budget, dtype=int)]
    arrays.extend((boundaries, boundaries + 1))
    return np.unique(np.concatenate(arrays))


def _phase_window(x, y, budget, x_range, y_range):
    """Keep exact segments when only a small portion of an unordered curve is visible."""
    finite = np.isfinite(x) & np.isfinite(y)
    hits = finite[:-1] & finite[1:]
    inside = finite.copy()
    for coordinates, (low, high) in ((x, x_range), (y, y_range)):
        hits &= (np.maximum(coordinates[:-1], coordinates[1:]) >= low)
        hits &= (np.minimum(coordinates[:-1], coordinates[1:]) <= high)
        inside &= (coordinates >= low) & (coordinates <= high)
    inside[:-1] |= hits
    inside[1:] |= hits
    visible = np.flatnonzero(inside)
    if visible.size >= budget:
        return None

    # Isolated extrema retain the full curve's bounds when the view is reset.
    anchors = [np.array([0, len(x) - 1]), *_extreme_indices(x, len(x)), *_extreme_indices(y, len(y))]
    indices = np.unique(np.concatenate((visible, *anchors)))
    connected = (indices[1:] == indices[:-1] + 1) & hits[indices[:-1]]
    breaks = np.flatnonzero(~connected) + 1
    return (np.insert(x[indices].astype(float), breaks, np.nan),
            np.insert(y[indices].astype(float), breaks, np.nan))


def screen_samples(x, y, budget, x_range=None, y_range=None, *, keep=()):
    """Reduce only the drawn data, retaining all original detail in a sparse zoom."""
    if len(x) <= budget:
        return x, y
    ordered = np.isfinite(x).all() and np.all(x[:-1] <= x[1:])
    if not ordered and x_range is not None and y_range is not None and not len(keep):
        window = _phase_window(x, y, budget, x_range, y_range)
        if window is not None:
            return window
    if x_range is None or not ordered:
        indices = _sample_indices(x, y, budget, ordered)
    else:
        start = max(0, int(np.searchsorted(x, x_range[0], side="left")) - 1)
        stop = min(len(x), int(np.searchsorted(x, x_range[1], side="right")) + 1)
        # Keep off-screen extrema to preserve auto-ranging and the curve's edge segments.
        left = _sample_indices(x[:start], y[:start], 2, ordered=True)
        center = start + _sample_indices(x[start:stop], y[start:stop], budget, ordered=True)
        right = stop + _sample_indices(x[stop:], y[stop:], 2, ordered=True)
        indices = np.concatenate((left, center, right))
    if len(keep):
        indices = np.union1d(indices, keep)
    shown_x, shown_y = x[indices], y[indices]
    missing = np.flatnonzero(~(np.isfinite(x) & np.isfinite(y)))
    if missing.size:
        # If reduction skipped every missing sample in a gap, keep the line broken.
        skipped_gaps = np.diff(np.searchsorted(missing, indices)) > 0
        finite = np.isfinite(shown_x) & np.isfinite(shown_y)
        breaks = np.flatnonzero(skipped_gaps & finite[:-1] & finite[1:]) + 1
        if breaks.size:
            shown_x = np.insert(shown_x.astype(float, copy=False), breaks, np.nan)
            shown_y = np.insert(shown_y.astype(float, copy=False), breaks, np.nan)
    return shown_x, shown_y
