"""Lever signal handling: wrap-safe counts, optional deadband and One-Euro smoothing.

The firmware already averages 300 ADC samples and applies a 2-count hysteresis,
so both filters here are off by default (no added latency).
"""

from __future__ import annotations

import math


def unwrap_step(prev: int, cur: int) -> int:
    """Signed change between two lever readings taken modulo 1024 counts."""
    return ((cur - prev + 512) & 1023) - 512


def to_window(counts: int, mid: float) -> int:
    """Express counts (-512..511, modulo 1024) in the 1024-wide window centred on mid."""
    return int(((counts - mid + 512) % 1024) - 512 + mid) if mid else counts


class Unwrapper:
    """Continuous lever position over time (used while calibrating)."""

    def __init__(self):
        self.prev = None
        self.value = 0

    def update(self, counts: int) -> int:
        if self.prev is None:
            self.value = counts
        else:
            self.value += unwrap_step(self.prev, counts)
        self.prev = counts
        return self.value


class Deadband:
    """Ignore reversals smaller than `width` counts (output trails input by `width`)."""

    def __init__(self, width: float):
        self.width = width
        self.out = None

    def update(self, x: float) -> float:
        if self.out is None or self.width <= 0:
            self.out = x
        elif x > self.out + self.width:
            self.out = x - self.width
        elif x < self.out - self.width:
            self.out = x + self.width
        return self.out


class OneEuro:
    """One-Euro filter (Casiez et al. 2012); t in seconds."""

    def __init__(self, min_cutoff: float = 1.0, beta: float = 0.05, d_cutoff: float = 1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.x = self.dx = self.t = None

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        r = 2 * math.pi * cutoff * dt
        return r / (r + 1)

    def update(self, x: float, t: float) -> float:
        if self.x is None:
            self.x, self.dx, self.t = x, 0.0, t
            return x
        dt = max(t - self.t, 1e-4)
        self.t = t
        dx = (x - self.x) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        self.dx = a_d * dx + (1 - a_d) * self.dx
        cutoff = self.min_cutoff + self.beta * abs(self.dx)
        a = self._alpha(cutoff, dt)
        self.x = a * x + (1 - a) * self.x
        return self.x


def lever_to_t(pos: float, left: float, right: float, margin: float) -> float:
    """Lever position as 0.0 (left end) .. 1.0 (right end), clamped."""
    span = right - left
    if span == 0:
        return 0.0
    sign = 1 if span > 0 else -1
    lo, hi = left + sign * margin, right - sign * margin
    if (hi - lo) * sign <= 0:
        lo, hi = left, right
    t = (pos - lo) / (hi - lo)
    return 0.0 if t < 0 else 1.0 if t > 1 else t


def lever_to_x(pos: float, left: float, right: float, margin: float, x_left: int, x_right: int) -> int:
    """Linear map of the lever position to a screen X, clamped to [x_left, x_right]."""
    return int(round(x_left + lever_to_t(pos, left, right, margin) * (x_right - x_left)))
