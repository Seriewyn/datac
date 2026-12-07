"""Select representative samples for dense on-screen curves."""

import numpy as np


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
    extremes_per_block = 2 if ordered else 4
    block_size = (len(x) * extremes_per_block + budget - 1) // budget
    arrays = [np.array([0, len(x) - 1]), *_extreme_indices(y, block_size)]
    if not ordered:
        arrays.extend(_extreme_indices(x, block_size))
    finite = np.isfinite(x) & np.isfinite(y)
    boundaries = np.flatnonzero(finite[1:] != finite[:-1])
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


def screen_samples(x, y, budget, x_range=None, y_range=None):
    """Reduce only the drawn data, retaining all original detail in a sparse zoom."""
    ordered = np.isfinite(x).all() and np.all(x[:-1] <= x[1:])
    if not ordered and x_range is not None and y_range is not None:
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
    return x[indices], y[indices]
