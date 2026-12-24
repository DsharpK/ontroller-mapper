"""State shared from the engine process to the GUI process (one shared-memory block)."""

from __future__ import annotations

import ctypes
from multiprocessing import shared_memory

STATUS_STARTING, STATUS_NOT_FOUND, STATUS_BUSY, STATUS_CONNECTED, STATUS_ERROR = range(5)
LAT_RING = 2048


class State(ctypes.Structure):
    _fields_ = [
        ("heartbeat", ctypes.c_uint32),
        ("status", ctypes.c_int32),
        ("error_code", ctypes.c_uint32),
        ("mapping", ctypes.c_uint8),       # mapping switched on
        ("active", ctypes.c_uint8),        # output currently allowed (foreground check)
        ("lever_ready", ctypes.c_uint8),   # profile has a lever calibration
        ("buttons", ctypes.c_uint16),
        ("lever_raw", ctypes.c_uint16),
        ("lever_counts", ctypes.c_int32),  # -512..511 as sent by the firmware
        ("lever_pos", ctypes.c_int32),     # continuous (unwrapped) position
        ("mapped_x", ctypes.c_int32),
        ("packets", ctypes.c_uint64),
        ("bad_packets", ctypes.c_uint32),
        ("outputs", ctypes.c_uint64),
        ("press_count", ctypes.c_uint32 * 16),
        ("lat_index", ctypes.c_uint32),
        ("lat_ns", ctypes.c_uint32 * LAT_RING),  # packet received -> injection finished
        ("fg_process", ctypes.c_char * 64),
    ]


class SharedState:
    def __init__(self, name: str | None = None):
        if name is None:
            self.shm = shared_memory.SharedMemory(create=True, size=ctypes.sizeof(State))
            self.owner = True
        else:
            self.shm = shared_memory.SharedMemory(name=name)
            self.owner = False
        self.s = State.from_buffer(self.shm.buf)
        if self.owner:
            ctypes.memset(ctypes.addressof(self.s), 0, ctypes.sizeof(State))

    @property
    def name(self) -> str:
        return self.shm.name

    def latencies_us(self) -> list[float]:
        s = self.s
        n = min(s.lat_index, LAT_RING)
        return [s.lat_ns[i] / 1000 for i in range(n)]

    def close(self) -> None:
        del self.s
        try:
            self.shm.close()
        except BufferError:
            # another thread still holds the view; the OS frees the mapping at process exit
            self.shm.close = lambda: None
        if self.owner:
            self.shm.unlink()
