"""Scripted stand-in for WinUsbDevice (tests and development without the controller)."""

from __future__ import annotations

import ctypes
import time

from . import packet


class FakeDevice:
    def __init__(self, frames, period_s: float = 0.001, on_done=None):
        """frames: iterable of (mask, lever_counts)."""
        self.frames = iter(frames)
        self.period = period_s
        self.on_done = on_done
        self.buf = (ctypes.c_ubyte * 64)()
        self.path = "fake"

    def open(self):
        pass

    def read(self) -> int:
        try:
            mask, counts = next(self.frames)
        except StopIteration:
            if self.on_done:
                self.on_done()
                self.on_done = None
            time.sleep(self.period)
            return 0
        if self.period:
            time.sleep(self.period)
        data = packet.build(mask, counts)
        ctypes.memmove(self.buf, data, len(data))
        return len(data)

    def abort(self):
        pass

    def close(self):
        pass
