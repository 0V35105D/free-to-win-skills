"""Connected regions and dilation in numpy, with scipy used for labelling when it is installed."""
from __future__ import annotations

import numpy as np

try:
    from scipy import ndimage as _ndimage
except ImportError:
    _ndimage = None


def label(mask: np.ndarray, diagonal: bool = True) -> tuple[np.ndarray, int]:
    """Labels 1..n of the connected components (8- or 4-connected), numbered in scan order."""
    if _ndimage is not None:
        return _ndimage.label(mask, np.ones((3, 3)) if diagonal else None)
    return _label_runs(mask, diagonal)


def _label_runs(mask: np.ndarray, diagonal: bool) -> tuple[np.ndarray, int]:
    height, width = mask.shape
    padded = np.zeros((height, width + 2), np.int8)
    padded[:, 1:-1] = mask
    step = np.diff(padded, axis=1)
    rows, starts = np.nonzero(step == 1)
    ends = np.nonzero(step == -1)[1]
    parent = list(range(len(rows)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first = np.searchsorted(rows, np.arange(height + 1))
    reach = 1 if diagonal else 0
    s, e = starts.tolist(), ends.tolist()
    for y in range(1, height):
        above, above_end = int(first[y - 1]), int(first[y])
        for run in range(int(first[y]), int(first[y + 1])):
            while above < above_end and e[above] + reach <= s[run]:
                above += 1
            other = above
            while other < above_end and s[other] < e[run] + reach:
                a, b = find(other), find(run)
                if a != b:
                    parent[max(a, b)] = min(a, b)
                other += 1
    roots = np.array([find(i) for i in range(len(rows))], np.int64)
    unique, index = np.unique(roots, return_inverse=True)
    flat = np.zeros(height * width + 1, np.int64)
    np.add.at(flat, rows * width + starts, index + 1)
    np.add.at(flat, rows * width + ends, -(index + 1))
    return np.cumsum(flat)[:-1].reshape(height, width).astype(np.int32), len(unique)


def border_connected(mask: np.ndarray) -> np.ndarray:
    """The part of ``mask`` that reaches the image border through 4-neighbours."""
    labels, count = label(mask, diagonal=False)
    keep = np.zeros(count + 1, bool)
    for edge in (labels[0], labels[-1], labels[:, 0], labels[:, -1]):
        keep[edge] = True
    keep[0] = False
    return keep[labels]


def dilate(mask: np.ndarray, radius: int = 1, diagonal: bool = True) -> np.ndarray:
    """Grow by ``radius`` pixels in a square (or, without diagonals, a diamond)."""
    out = mask
    for _ in range(radius):
        p = np.pad(out, 1)
        across = p[:, 1:-1] | p[:, :-2] | p[:, 2:]
        if diagonal:
            out = across[1:-1] | across[:-2] | across[2:]
        else:
            out = across[1:-1] | p[:-2, 1:-1] | p[2:, 1:-1]
    return out


def bbox(mask: np.ndarray) -> tuple[int, int, int, int] | None:
    """Half-open (x0, y0, x1, y1) of the True pixels."""
    ys, xs = np.flatnonzero(mask.any(1)), np.flatnonzero(mask.any(0))
    return (int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1) if len(xs) else None


def merge_rects(mask: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Disjoint (x, y, w, h) rectangles covering exactly the True cells."""
    padded = np.zeros((mask.shape[0], mask.shape[1] + 2), np.int8)
    padded[:, 1:-1] = mask
    step = np.diff(padded, axis=1)
    done, active = [], {}
    for y in range(mask.shape[0]):
        runs = set(zip(np.flatnonzero(step[y] == 1).tolist(), np.flatnonzero(step[y] == -1).tolist()))
        for run in [run for run in active if run not in runs]:
            top = active.pop(run)
            done.append((run[0], top, run[1] - run[0], y - top))
        for run in runs:
            active.setdefault(run, y)
    done += [(run[0], top, run[1] - run[0], mask.shape[0] - top) for run, top in active.items()]
    return sorted(done, key=lambda r: (r[1], r[0]))
