"""Turn djay's beats into a Serato beatgrid.

Serato's grid is a list of markers, each on a downbeat, with a whole number of beats to
the next marker; between two markers the beats are evenly spaced, and the last marker
gives the BPM for the rest of the track. djay's Fluid Beatgrid is a list of beat times
that can drift. So a marker is placed on a downbeat wherever the tempo has moved enough
that evenly spaced beats would miss djay's by more than TOLERANCE; where the tempo holds
steady, one marker covers many bars.
"""
from __future__ import annotations

import math

from .djay import DjayGrid
from .serato import BeatGrid

# Largest gap allowed between a Serato beat and djay's beat. djay's beat times come from
# 105 frames-per-second analysis (about 9.5 ms per frame).
TOLERANCE = 0.010


def straight(grid: DjayGrid, bpm: float | None = None, offset: float = 0.0) -> BeatGrid:
    """One marker, at djay's first downbeat, for a straight grid at `bpm`."""
    bpm = bpm or grid.bpm
    period = 60.0 / bpm
    # Phase of the grid that best fits all of djay's beats (circular mean).
    s = sum(math.sin(2 * math.pi * b / period) for b in grid.beats)
    c = sum(math.cos(2 * math.pi * b / period) for b in grid.beats)
    phase = (math.atan2(s, c) / (2 * math.pi) % 1.0) * period
    downbeat = grid.beats[grid.first_downbeat]
    first = phase + round((downbeat - phase) / period) * period
    while first + offset < 0:
        first += period * grid.beats_per_bar
    return BeatGrid([], first + offset, bpm)


def _fits(beats: list[float], s: int, e: int, tol: float) -> bool:
    t0, step = beats[s], (beats[e] - beats[s]) / (e - s)
    return all(abs(beats[i] - (t0 + (i - s) * step)) <= tol for i in range(s + 1, e))


def fluid(grid: DjayGrid, offset: float = 0.0, tol: float = TOLERANCE) -> BeatGrid:
    """Markers on downbeats that follow djay's beats within `tol` seconds."""
    beats, bpb = grid.beats, grid.beats_per_bar
    last = len(beats) - 1
    s = grid.first_downbeat
    if s >= last:
        return straight(grid, offset=offset)
    markers = []
    while True:
        # Farthest end (a later downbeat, or the last beat) that still fits. Ends are
        # tried by doubling the number of bars, then narrowed down.
        ends = list(range(s + bpb, last, bpb)) + [last]
        lo, hi = 0, 1
        while hi < len(ends) and _fits(beats, s, ends[hi], tol):
            lo, hi = hi, hi * 2
        hi = min(hi, len(ends) - 1)
        if hi > lo and _fits(beats, s, ends[hi], tol):
            lo = hi
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if _fits(beats, s, ends[mid], tol):
                lo = mid
            else:
                hi = mid
        good = lo
        e = ends[good]
        if e == last:
            bpm = 60.0 * (e - s) / (beats[e] - beats[s])
            return BeatGrid(markers, beats[s] + offset, bpm)
        markers.append((beats[s] + offset, e - s))
        s = e


def describe(g: BeatGrid | None) -> str:
    if g is None:
        return "(none)"
    if not g.markers:
        return f"{g.bpm:.2f} BPM from {g.position:.3f}s"
    tempos = [60.0 * n / (q - p) for (p, n), q in
              zip(g.markers, [m[0] for m in g.markers[1:]] + [g.position])] + [g.bpm]
    return f"{len(g.markers) + 1} markers, {min(tempos):.1f}-{max(tempos):.1f} BPM"
