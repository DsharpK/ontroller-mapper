"""Conversion engine: controller packets -> keyboard / mouse input.

Runs in its own process (see engine_main) so the GUI never delays it. The read
is blocking, so each packet is handled as soon as it arrives.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import gc
import threading
import time
import traceback

from . import filters, profile as prof, winapi
from .device import packet
from .device.winusb_backend import DeviceError, WinUsbDevice
from .output.sendinput import Injector
from .shared import (LAT_RING, STATUS_BUSY, STATUS_CONNECTED, STATUS_ERROR, STATUS_NOT_FOUND, SharedState)

perf_ns = time.perf_counter_ns

MOD = {"ALT": 0x1, "CTRL": 0x2, "CONTROL": 0x2, "SHIFT": 0x4, "WIN": 0x8}
MOD_NOREPEAT = 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """'Ctrl+Alt+F12' -> (modifiers, vk)."""
    if not text:
        return None
    mods, vk = 0, None
    for part in text.replace(" ", "").split("+"):
        u = part.upper()
        if u in MOD:
            mods |= MOD[u]
        elif len(u) >= 2 and u[0] == "F" and u[1:].isdigit():
            vk = 0x6F + int(u[1:])
        elif len(u) == 1 and u.isalnum():
            vk = ord(u)
        elif u in ("PAUSE", "BREAK"):
            vk = 0x13
        elif u in ("SCROLLLOCK", "SCROLL"):
            vk = 0x91
        else:
            return None
    return (mods, vk) if vk else None


class HotkeyThread(threading.Thread):
    def __init__(self, text: str, callback):
        super().__init__(daemon=True)
        self.spec = parse_hotkey(text)
        self.callback = callback
        self.tid = 0
        self.ok = False

    def run(self):
        if not self.spec:
            return
        self.tid = winapi.kernel32.GetCurrentThreadId()
        u = winapi.user32
        self.ok = bool(u.RegisterHotKey(None, 1, self.spec[0] | MOD_NOREPEAT, self.spec[1]))
        msg = wt.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                self.callback()
        u.UnregisterHotKey(None, 1)

    def quit(self):
        if self.tid:
            winapi.user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)


class Engine:
    def __init__(self, state, device_factory=WinUsbDevice, injector: Injector | None = None):
        self.s = state
        self.device_factory = device_factory
        self.inj = injector or Injector()
        self._stop = threading.Event()
        self._dev = None
        self.want_mapping = False
        self.mapping = False
        self.profile = None
        self._compiled = None
        self.hotkey = None

    # ---- control (called from other threads) -------------------------------
    def set_profile(self, p: dict) -> None:
        p = prof.normalize(p)
        actions = [None] * len(packet.BUTTONS)
        for idx, bid, _ in packet.BUTTONS:
            a = p["buttons"].get(bid, {})
            if a.get("type") == "key" and a.get("scan"):
                actions[idx] = ("key", int(a["scan"]), bool(a.get("ext")))
            elif a.get("type") == "mouse" and a.get("button") in ("left", "right", "middle", "x1", "x2"):
                actions[idx] = ("mouse", a["button"])
        lv, cur = p["lever"], p["cursor"]
        ready = lv["enabled"] and prof.lever_calibrated(p)
        combo = 0
        for bid in p["toggle"].get("combo") or []:
            if bid in packet.BUTTON_INDEX:
                combo |= 1 << packet.BUTTON_INDEX[bid]
        self._compiled = {
            "actions": actions,
            "lever_ready": ready,
            "left": lv["left"], "right": lv["right"],
            "mid": ((lv["left"] + lv["right"]) / 2) if ready else 0,
            "margin": float(lv.get("end_margin") or 0),
            "deadband": filters.Deadband(float(lv.get("deadband") or 0)),
            "smooth": filters.OneEuro(float(lv["smooth_min_cutoff"]), float(lv["smooth_beta"])) if lv.get("smoothing") else None,
            "x_left": int(cur["x_left"]), "x_right": int(cur["x_right"]),
            "y_fixed": int(cur["y_fixed"]) if cur["y_mode"] == "fixed" else None,
            "y_line": (int(cur["y_left"]), int(cur["y_right"])) if cur["y_mode"] == "line" else None,
            "setcursor": cur.get("method") == "setcursorpos",
            "process": (p["activation"].get("process") or "").strip().lower(),
            "combo": combo,
            "combo_hold_ns": int(p["toggle"].get("combo_hold_ms", 1000)) * 1_000_000,
        }
        self.s.lever_ready = 1 if ready else 0
        self._resync = True
        hk = p["toggle"].get("hotkey") or ""
        if self.hotkey is None or getattr(self.hotkey, "text", None) != hk:
            if self.hotkey:
                self.hotkey.quit()
            self.hotkey = HotkeyThread(hk, self.toggle)
            self.hotkey.text = hk
            self.hotkey.start()
        self.profile = p

    def set_mapping(self, on: bool) -> None:
        self.want_mapping = bool(on)

    def toggle(self) -> None:
        self.want_mapping = not self.want_mapping

    def stop(self) -> None:
        self._stop.set()
        dev = self._dev
        if dev:
            dev.abort()
        if self.hotkey:
            self.hotkey.quit()

    # ---- main loop -----------------------------------------------------------
    def run(self) -> None:
        s = self.s
        while not self._stop.is_set():
            dev = self.device_factory()
            try:
                dev.open()
            except DeviceError as e:
                s.status = {"not_found": STATUS_NOT_FOUND, "busy": STATUS_BUSY}.get(e.kind, STATUS_ERROR)
                s.error_code = e.code
                s.heartbeat += 1
                self._sync_mapping_flag()
                self._stop.wait(1.0)
                continue
            self._dev = dev
            s.status = STATUS_CONNECTED
            s.error_code = 0
            try:
                self._loop(dev)
            except DeviceError as e:
                s.status = STATUS_ERROR
                s.error_code = e.code
            finally:
                self._release_all()
                self._dev = None
                dev.close()
            if not self._stop.is_set():
                self._stop.wait(0.5)

    def _sync_mapping_flag(self):
        if self.want_mapping != self.mapping:
            self.mapping = self.want_mapping
            self.s.mapping = 1 if self.mapping else 0

    def _release_all(self) -> None:
        held = getattr(self, "_held", None)
        if held:
            acts = self._compiled["actions"]
            for i in list(held):
                self._emit(acts[i], False)
            held.clear()
            self.inj.flush()

    def _emit(self, act, down: bool) -> None:
        if act is None:
            return
        if act[0] == "key":
            self.inj.key(act[1], act[2], down)
        else:
            self.inj.mouse_button(act[1], down)

    def _loop(self, dev) -> None:
        s = self.s
        inj = self.inj
        buf = dev.buf
        read = dev.read
        parse = packet.parse
        unwrap = filters.Unwrapper()
        self._held = held = set()
        prev_mask = 0
        out_prev = 0
        last_x = None
        active = False
        combo_since = None
        combo_fired = False
        fg_hwnd = -1
        fg_ok = True
        next_fg = 0
        next_screen = 0
        stop = self._stop
        while not stop.is_set():
            n = read()
            if n == 0:
                continue
            t0 = perf_ns()
            p = parse(buf, n)
            if p is None:
                s.bad_packets += 1
                continue
            mask, raw, counts = p
            c = self._compiled
            s.packets += 1
            s.buttons = mask
            s.lever_raw = raw
            s.lever_counts = counts
            s.lever_pos = unwrap.update(counts)

            changed = mask ^ prev_mask
            if changed:
                pressed = changed & mask
                i = 0
                while pressed:
                    if pressed & 1:
                        s.press_count[i] += 1
                    pressed >>= 1
                    i += 1
                prev_mask = mask

            # hold-to-toggle button combo
            combo = c["combo"]
            if combo and (mask & combo) == combo:
                if combo_since is None:
                    combo_since = t0
                elif not combo_fired and t0 - combo_since >= c["combo_hold_ns"]:
                    self.want_mapping = not self.want_mapping
                    combo_fired = True
            else:
                combo_since = None
                combo_fired = False

            # periodic checks (foreground window, screen size)
            if t0 >= next_fg:
                next_fg = t0 + 100_000_000
                hwnd = winapi.foreground_window()
                if hwnd != fg_hwnd:
                    fg_hwnd = hwnd
                    name = winapi.window_process_name(hwnd)
                    s.fg_process = name.encode("utf-8", "replace")[:63]
                    fg_name = name.lower()
                    fg_ok = (not c["process"]) or fg_name == c["process"]
                elif c["process"]:
                    fg_ok = s.fg_process.decode("utf-8", "replace").lower() == c["process"]
                else:
                    fg_ok = True
                if t0 >= next_screen:
                    next_screen = t0 + 2_000_000_000
                    inj.refresh_screen()
                s.heartbeat += 1

            if self.want_mapping != self.mapping:
                if not self.want_mapping:
                    self._release_all()
                self.mapping = self.want_mapping
                s.mapping = 1 if self.mapping else 0
                self._resync = True

            now_active = self.mapping and fg_ok
            if now_active != active:
                if not now_active:
                    self._release_all()
                active = now_active
                s.active = 1 if active else 0
                self._resync = True
            if not active:
                continue

            sent = False
            if self._resync:
                # Do not replay buttons that were already down when output started.
                self._resync = False
                out_prev = mask
                last_x = None
            diff = mask ^ out_prev
            if diff:
                acts = c["actions"]
                i = 0
                d = diff
                while d:
                    if d & 1:
                        act = acts[i]
                        if act is not None:
                            if mask & (1 << i):
                                self._emit(act, True)
                                held.add(i)
                                sent = True
                            elif i in held:
                                self._emit(act, False)
                                held.discard(i)
                                sent = True
                    d >>= 1
                    i += 1
                out_prev = mask

            if c["lever_ready"]:
                pos = filters.to_window(counts, c["mid"])
                pos = c["deadband"].update(pos)
                sm = c["smooth"]
                if sm is not None:
                    pos = sm.update(pos, t0 / 1e9)
                t = filters.lever_to_t(pos, c["left"], c["right"], c["margin"])
                x = int(round(c["x_left"] + t * (c["x_right"] - c["x_left"])))
                yl = c["y_line"]
                ly = int(round(yl[0] + t * (yl[1] - yl[0]))) if yl else None
                if (x, ly) != last_x:
                    last_x = (x, ly)
                    s.mapped_x = x
                    y = ly if ly is not None else c["y_fixed"]
                    if y is None:
                        y = winapi.cursor_pos()[1]
                    if c["setcursor"]:
                        winapi.user32.SetCursorPos(x, y)
                    else:
                        inj.move_abs(x, y)
                    sent = True

            if sent:
                inj.flush()
                s.outputs += 1
                k = s.lat_index
                s.lat_ns[k % LAT_RING] = min(perf_ns() - t0, 0xFFFFFFFF)
                s.lat_index = k + 1


def engine_main(conn, shm_name: str, profile_dict: dict, mapping: bool, log_path: str | None = None) -> None:
    """Entry point of the engine process."""
    winapi.set_dpi_aware()
    winapi.raise_priority()
    st = SharedState(shm_name)
    eng = Engine(st.s)
    try:
        eng.set_profile(profile_dict)
        eng.set_mapping(mapping)

        def commands():
            try:
                while True:
                    msg = conn.recv()
                    if msg[0] == "profile":
                        eng.set_profile(msg[1])
                    elif msg[0] == "mapping":
                        eng.set_mapping(msg[1])
                    elif msg[0] == "quit":
                        break
            except (EOFError, OSError):
                pass
            eng.stop()

        threading.Thread(target=commands, daemon=True).start()
        gc.collect()
        gc.freeze()
        gc.disable()
        eng.run()
    except Exception:
        if log_path:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(traceback.format_exc())
        raise
    finally:
        eng.stop()
        del eng
        st.close()
