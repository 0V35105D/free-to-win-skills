"""Find one gait cycle in a run of frames from its repeat period and the harmonics of that period."""
from __future__ import annotations

from typing import Any

import numpy as np

from ..core.io import InputError
from ..core.publish import check
from ..sheet.qc import frame_distances

DEPTH = 0.15          # a minimum within this share of the profile's range of the deepest is the repeat
HARMONIC = 0.25       # ... and one within this share joins the least-squares fit
MIN_PERIODICITY = 0.3  # how far the repeat must dip below the profile's mean
MAX_JOIN = 0.5        # difference between a window's first frame and the frame after it, in median steps


def lag_profile(distance: np.ndarray, longest: int) -> np.ndarray:
    """Mean distance between frames ``lag`` apart, for lag 0..longest."""
    return np.array([np.diagonal(distance, lag).mean() for lag in range(longest + 1)])


def _subframe(profile: np.ndarray, lag: int) -> float:
    """The lag of the parabola through a minimum and its neighbours."""
    if lag + 1 >= len(profile):
        return float(lag)
    left, middle, right = profile[lag - 1:lag + 2]
    bend = left - 2 * middle + right
    return lag + (float(np.clip(0.5 * (left - right) / bend, -0.5, 0.5)) if bend > 0 else 0.0)


def find_period(distance: np.ndarray, shortest: int = 4) -> dict[str, Any]:
    """Stride period in frames. The two steps of a stride look alike, so half the period also dips;
    only a dip about as deep as the deepest is a full repeat. Its multiples k then refine it:
    T = sum(k * lag_k) / sum(k * k)."""
    n = len(distance)
    longest = n - 2
    if longest < shortest + 1:
        raise InputError(f"{n} frames are too few to show a repeat; use --whole for a finished cycle")
    profile = lag_profile(distance, longest)
    body = profile[shortest - 1:]
    mean, low = float(body.mean()), float(profile[shortest:].min())
    minima = [lag for lag in range(shortest, longest + 1)
              if profile[lag] <= profile[lag - 1] and (lag == longest or profile[lag] < profile[lag + 1])]
    if not minima or mean <= 0:
        return {"period": 0.0, "periodicity": 0.0, "harmonics": []}
    span = max(float(body.max()) - low, 1e-12)
    first = next((lag for lag in minima if profile[lag] - low <= DEPTH * span), minima[0])
    base = _subframe(profile, first)
    harmonics = [(1, base)]
    k = 2
    while k * base <= longest + 0.5:
        near = [lag for lag in minima if abs(lag - k * base) <= max(1, 0.15 * base)]
        if near:
            lag = min(near, key=lambda item: profile[item])
            if profile[lag] - low <= HARMONIC * span:
                harmonics.append((k, _subframe(profile, lag)))
        k += 1
    period = sum(k * lag for k, lag in harmonics) / sum(k * k for k, _ in harmonics)
    return {"period": round(period, 3), "periodicity": round(1 - float(profile[first]) / mean, 3),
            "harmonics": [[k, round(lag, 3)] for k, lag in harmonics]}


def gait_loop(frames: np.ndarray, shortest: int = 4) -> tuple[list[int], list[dict[str, Any]], dict[str, Any]]:
    """Frame indices of the best single cycle, the checks, and the measured period."""
    distance = frame_distances(frames)
    found = find_period(distance, shortest)
    length = int(round(found["period"]))
    checks = [check("repeats", found["periodicity"] >= MIN_PERIODICITY, found["periodicity"], MIN_PERIODICITY)]
    if checks[0]["status"] == "fail" or length < 2 or length >= len(frames):
        return [], checks, found
    step = float(np.median([distance[i, i + 1] for i in range(len(frames) - 1)]))
    # a window loops when the frame that really follows it looks like its first frame
    start = min(range(len(frames) - length), key=lambda s: (round(float(distance[s, s + length]), 6), s))
    miss = float(distance[start, start + length] / max(step, 1e-9))
    checks.append(check("loop-join", miss <= MAX_JOIN, round(miss, 3), MAX_JOIN))
    return list(range(start, start + length)), checks, {**found, "start": start, "length": length}
