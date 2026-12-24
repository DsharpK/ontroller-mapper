"""Diagnostics: read the controller for a few seconds and report what arrives.

    python -m ontroller_mapper.probe [seconds]

Only reads endpoint 0x84. Close the vendor options tool / game first.
"""

from __future__ import annotations

import sys
import time

from .device import packet
from .device.winusb_backend import DeviceError, WinUsbDevice


def main() -> int:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 3.0
    dev = WinUsbDevice()
    try:
        dev.open()
    except DeviceError as e:
        msg = {
            "not_found": "컨트롤러를 찾지 못했습니다 (WINUSB 모드인지 확인).",
            "busy": "장치가 사용 중입니다. 옵션 툴이나 게임을 닫으세요.",
        }.get(e.kind, "장치를 열지 못했습니다.")
        print(f"{msg}  [{e}]")
        return 2
    print("opened:", dev.path)
    shown = 0
    n_ok = n_bad = n_timeout = 0
    lens = {}
    masks = set()
    lever_min = lever_max = None
    gaps = []
    t_end = time.perf_counter() + seconds
    last = None
    try:
        while time.perf_counter() < t_end:
            n = dev.read()
            now = time.perf_counter_ns()
            if n == 0:
                n_timeout += 1
                continue
            if last is not None:
                gaps.append(now - last)
            last = now
            lens[n] = lens.get(n, 0) + 1
            p = packet.parse(dev.buf, n)
            if shown < 5:
                print("packet:", bytes(dev.buf[:n]).hex(" "))
                shown += 1
            if p is None:
                n_bad += 1
                continue
            n_ok += 1
            mask, raw, counts = p
            masks.add(mask)
            lever_min = counts if lever_min is None else min(lever_min, counts)
            lever_max = counts if lever_max is None else max(lever_max, counts)
    finally:
        dev.close()
    gaps.sort()
    print(f"packets ok={n_ok} bad={n_bad} timeouts={n_timeout} lengths={lens}")
    if gaps:
        g = lambda q: gaps[min(len(gaps) - 1, int(len(gaps) * q))] / 1e6
        print(f"rate {n_ok / seconds:.0f}/s; gap ms median {g(.5):.3f} p99 {g(.99):.3f} max {gaps[-1] / 1e6:.3f}")
    print("button masks seen:", sorted(hex(m) for m in masks))
    print(f"lever counts min {lever_min} max {lever_max}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
