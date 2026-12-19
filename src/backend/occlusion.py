"""Check for a newly settled feed row across a map or a loss of HUD detail."""
from bisect import bisect_left
from typing import NamedTuple

import cv2
import numpy as np

from feed_geometry import _ICON, _OCTOPUS, _bar


class _Sample(NamedTuple):
    t: float
    pts: int
    blurred: bool
    rows: tuple | None  # bottom first, None for an ambiguous stack
    score: float


def _stack(hud):
    # Only settled origins, at half resolution as in feed_geometry.icon_rows.
    # Keep a 4-pixel margin at the left to spot unfinished slide-ins.
    strip = cv2.resize(hud[32:292, 392:454], (31, 130), interpolation=cv2.INTER_AREA)
    if cv2.minMaxLoc(strip)[1] < 145:
        return (), 0.
    scores = cv2.matchTemplate(strip, _ICON, cv2.TM_CCOEFF_NORMED)
    octopus = cv2.matchTemplate(strip, _OCTOPUS, cv2.TM_CCOEFF_NORMED)
    cv2.max(scores, octopus, dst=scores)
    rows = {}
    bottom = 0.
    for _ in range(4):
        _, score, _, (i, j) = cv2.minMaxLoc(scores)
        if score < .80:
            break
        scores[max(0, j-10):j+11] = -1
        x, y = 712 + 2*i, 780 + 2*j
        if not _bar(hud, x, y, score >= .88):
            continue
        level = round((996-y)/65)
        if x < 716 or score < .86 or abs(y - (996-65*level)) > 7:
            # Do not confuse a weak, moving or partly obscured icon with
            # an empty feed. A gap between occupied levels is ambiguous too.
            return None, 0.
        a, b = x-320+48, y-748
        glyphs = cv2.resize(hud[b:b+40, a:a+400], (100, 10), interpolation=cv2.INTER_AREA)
        fingerprint = int.from_bytes(np.packbits(glyphs > 144), 'little')
        if fingerprint.bit_count() < 20:
            return None, 0.
        rows[level] = fingerprint
        if level == 0:
            bottom = score
    if rows and max(rows) != len(rows)-1:
        return None, 0.
    return tuple(rows[k] for k in range(len(rows))), bottom


def _same(a, b):
    # Compare lit cells only. Most of every glyph field is black padding.
    return (a ^ b).bit_count() <= .40 * (a.bit_count() + b.bit_count())


def _stable(frames):
    ref = frames[0].rows
    return ref is not None and all(
        f.rows is not None and len(f.rows) == len(ref)
        and all(_same(a, b) for a, b in zip(ref, f.rows))
        for f in frames[1:])


class Recovery:
    """Observe ordered 10 Hz samples. Keep timestamps and compact features only."""

    def __init__(self):
        self.samples = []

    def observe(self, t, pts, hud):
        rows, score = _stack(hud)
        blurred = False
        if rows == ():
            # Full-frame smoothing also erases details outside the icon strip.
            detail = cv2.Laplacian(hud[164:292, 340:920], cv2.CV_16S)
            blurred = cv2.norm(detail, cv2.NORM_L1) < 1.45 * detail.size
        self.samples.append(_Sample(t, pts, blurred, rows, score))

    def recover(self, raw, peaks, maps):
        """Return only additional (visible time, source PTS, score) tuples."""
        frames = self.samples
        if not raw or len(frames) < 7:
            return []
        times = [f.t for f in frames]
        hidden = bytearray(f.blurred for f in frames)
        for start, end in maps:
            i = bisect_left(times, start-.04)
            j = bisect_left(times, end-.04)
            if j > i:
                hidden[i:j] = b'\x01' * (j-i)
        result = []
        raw = sorted(raw)
        slides = sorted(p[0] for p in peaks)
        j = 0
        while (i := hidden.find(b'\x01', j)) >= 0:
            j = hidden.find(b'\x00', i)
            if j < 0:
                break
            if i < 3 or j-i < 2 or times[j]-times[i] > 4.5:
                continue
            before = frames[i-3:i]
            if not _stable(before):
                continue
            # A classifier may stop one or two ticks before the HUD is clear.
            k = j
            while k < min(j+2, len(frames)) and not frames[k].rows:
                k += 1
            after = frames[k:k+3]
            if len(after) < 3 or any(hidden[j:k+3]) or not _stable(after):
                continue
            if any(times[n]-times[n-1] > .16 for n in range(i-2, k+3)):
                continue
            old, new = before[-1].rows, after[0].rows
            # A returning card alone is not new evidence. Demand one new
            # bottom card and verify that every old card moved up one level.
            if len(new) != len(old)+1 or any(not _same(a, b) for a, b in zip(old, new[1:])):
                continue
            # The feed can disappear a few ticks before the map classifier
            # switches on. An identical recent row must not be counted twice.
            recent = frames[max(0, i-7):i]
            if any(_same(new[0], a) for f in recent for a in (f.rows or ())):
                continue
            first = after[0]
            lo = times[i] - .20
            p = bisect_left(slides, lo)
            if p < len(slides) and slides[p] <= first.t + .20:
                continue
            r = bisect_left(raw, lo)
            if r == len(raw) or raw[r] > first.t + .50:
                continue
            raw.pop(r)
            result.append((round(first.t, 6), first.pts, round(min(f.score for f in after), 3)))
        return result
