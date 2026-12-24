import ctypes
import os
import tempfile
import threading
import unittest
from unittest import mock

from ontroller_mapper import filters, profile as prof
from ontroller_mapper.device import packet
from ontroller_mapper.device.fake import FakeDevice
from ontroller_mapper.engine import Engine, parse_hotkey
from ontroller_mapper.shared import State

# Real packets captured from the controller (firmware V043, WINUSB mode).
REAL_IDLE = bytes.fromhex("44445440" "00" "75c0")


class PacketTests(unittest.TestCase):
    def test_real_idle_packet(self):
        mask, raw, counts = packet.parse(REAL_IDLE, 7)
        self.assertEqual(mask, 0)
        self.assertEqual(raw, 0x75C0)
        self.assertEqual(counts, -41)

    def test_rejects_other_packets(self):
        self.assertIsNone(packet.parse(b"\x44\x4c\x01\x00\x00\x00\x00", 7))
        self.assertIsNone(packet.parse(REAL_IDLE, 6))

    def test_build_roundtrip_every_button(self):
        for idx, bid, _ in packet.BUTTONS:
            for counts in (-512, -41, 0, 1, 511):
                m, _, c = packet.parse(packet.build(1 << idx, counts), 7)
                self.assertEqual((m, c), (1 << idx, counts), bid)

    def test_bit_layout(self):
        # byte 3 bit 5 = L1, byte 4 bit 2 = SERVICE
        self.assertEqual(packet.buttons_mask(0x40 | 0x20, 0), 1 << packet.BUTTON_INDEX["L1"])
        self.assertEqual(packet.buttons_mask(0x40, 0x04), 1 << packet.BUTTON_INDEX["SERVICE"])
        self.assertEqual(packet.buttons_mask(0x40, 0), 0)  # constant 0x40 is not a button


class LeverTests(unittest.TestCase):
    def test_unwrap_across_wrap(self):
        u = filters.Unwrapper()
        seq = [500, 510, -510, -500]  # crossing +511 -> -512
        out = [u.update(v) for v in seq]
        self.assertEqual(out, [500, 510, 514, 524])

    def test_to_window(self):
        self.assertEqual(filters.to_window(-510, 400), 514)
        self.assertEqual(filters.to_window(-41, 0), -41)
        self.assertEqual(filters.to_window(100, -300), 100)

    def test_lever_to_x_both_directions(self):
        # left end has the larger value (vendor convention) or the smaller one
        for left, right in ((300, -300), (-300, 300)):
            self.assertEqual(filters.lever_to_x(left, left, right, 0, 100, 900), 100)
            self.assertEqual(filters.lever_to_x(right, left, right, 0, 100, 900), 900)
            self.assertEqual(filters.lever_to_x(0, left, right, 0, 100, 900), 500)
            # beyond the ends is clamped
            self.assertEqual(filters.lever_to_x(left * 2, left, right, 0, 100, 900), 100)

    def test_end_margin_reaches_edge_early(self):
        self.assertEqual(filters.lever_to_x(-297, -300, 300, 3, 0, 1000), 0)
        self.assertEqual(filters.lever_to_x(297, -300, 300, 3, 0, 1000), 1000)

    def test_deadband(self):
        d = filters.Deadband(2)
        self.assertEqual([d.update(v) for v in (0, 1, 2, 5, 4, 3)], [0, 0, 0, 3, 3, 3])


class ProfileTests(unittest.TestCase):
    def test_save_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(prof, "PROFILE_DIR", td):
            p = prof.default_profile("테스트")
            p["lever"]["left"], p["lever"]["right"] = 320, -310
            prof.save(p)
            self.assertIn("테스트", prof.list_profiles())
            q = prof.load("테스트")
            self.assertEqual(q, prof.normalize(p))
            self.assertTrue(prof.lever_calibrated(q))
            prof.delete("테스트")
            self.assertEqual(prof.list_profiles(), [])

    def test_normalize_fills_missing(self):
        p = prof.normalize({"name": "x", "cursor": {"x_left": 5}})
        self.assertEqual(p["cursor"]["x_left"], 5)
        self.assertIn("y_mode", p["cursor"])
        self.assertEqual(len(p["buttons"]), len(packet.BUTTONS))

    def test_arrow_keys_are_extended(self):
        from ontroller_mapper import winapi
        for vk in (0x25, 0x26, 0x27, 0x28, 0x2E, 0x24):
            self.assertTrue(winapi.vk_to_scan(vk)[1], hex(vk))
        self.assertFalse(winapi.vk_to_scan(0x1B)[1])  # Esc
        self.assertFalse(winapi.vk_to_scan(0x41)[1])  # A

    def test_old_profile_arrow_fixup(self):
        p = prof.normalize({"name": "x", "buttons": {"L3": {"type": "key", "scan": 0x4B, "ext": False, "label": "Left"}}})
        self.assertTrue(p["buttons"]["L3"]["ext"])

    def test_dropdown_keys(self):
        from ontroller_mapper.gui.dialogs import OTHER_ACTIONS
        self.assertEqual(OTHER_ACTIONS["Esc"]["scan"], 0x01)
        self.assertTrue(OTHER_ACTIONS["오른쪽 Alt"]["ext"])

    def test_hotkey_parse(self):
        self.assertEqual(parse_hotkey("Ctrl+Alt+F12"), (0x3, 0x7B))
        self.assertIsNone(parse_hotkey("Ctrl+Alt"))


class RecordingInjector:
    def __init__(self):
        self.events, self._pending = [], []

    def refresh_screen(self):
        pass

    def key(self, scan, ext, down):
        self._pending.append(("key", scan, down))

    def mouse_button(self, name, down):
        self._pending.append(("mouse", name, down))

    def move_abs(self, x, y):
        self._pending.append(("move", x))

    def flush(self):
        self.events.extend(self._pending)
        n = len(self._pending)
        self._pending = []
        return n


class EngineTests(unittest.TestCase):
    def run_engine(self, frames, mapping=True, profile=None):
        st = State()
        inj = RecordingInjector()
        holder = {}
        eng = Engine(st, device_factory=lambda: FakeDevice(frames, 0, on_done=lambda: holder["e"].stop()), injector=inj)
        holder["e"] = eng
        p = profile or prof.default_profile()
        p["toggle"]["hotkey"] = ""
        with mock.patch("ontroller_mapper.winapi.cursor_pos", return_value=(0, 777)):
            eng.set_profile(p)
            eng.set_mapping(mapping)
            t = threading.Thread(target=eng.run)
            t.start()
            t.join(5)
        self.assertFalse(t.is_alive())
        return st, inj.events

    def test_buttons_to_outputs(self):
        L1, R1 = 1 << packet.BUTTON_INDEX["L1"], 1 << packet.BUTTON_INDEX["R1"]
        frames = [(0, 0), (L1, 0), (L1 | R1, 0), (R1, 0), (0, 0)]
        st, ev = self.run_engine(frames)
        self.assertEqual(ev, [("key", 0x1E, True), ("mouse", "left", True), ("key", 0x1E, False), ("mouse", "left", False)])
        self.assertEqual(st.press_count[packet.BUTTON_INDEX["L1"]], 1)
        self.assertGreater(st.lat_index, 0)

    def test_no_output_when_mapping_off(self):
        L1 = 1 << packet.BUTTON_INDEX["L1"]
        st, ev = self.run_engine([(0, 0), (L1, 0), (0, 0)], mapping=False)
        self.assertEqual(ev, [])
        self.assertEqual(st.press_count[packet.BUTTON_INDEX["L1"]], 1)

    def test_held_key_released_on_disconnect(self):
        L1 = 1 << packet.BUTTON_INDEX["L1"]
        st, ev = self.run_engine([(0, 0), (L1, 0)])
        self.assertEqual(ev, [("key", 0x1E, True), ("key", 0x1E, False)])

    def test_lever_moves_only_on_change(self):
        p = prof.default_profile()
        p["lever"]["left"], p["lever"]["right"] = 300, -300
        p["lever"]["end_margin"] = 0
        p["cursor"]["x_left"], p["cursor"]["x_right"] = 1000, 1600
        frames = [(0, 300), (0, 300), (0, 0), (0, 0), (0, -300)]
        st, ev = self.run_engine(frames, profile=p)
        self.assertEqual(ev, [("move", 1000), ("move", 1300), ("move", 1600)])

    def test_lever_diagonal_line(self):
        p = prof.default_profile()
        p["lever"]["left"], p["lever"]["right"] = 300, -300
        p["lever"]["end_margin"] = 0
        c = p["cursor"]
        c["x_left"], c["x_right"], c["y_left"], c["y_right"], c["y_mode"] = 1000, 1000, 200, 800, "line"
        st = State()
        moves = []
        inj = RecordingInjector()
        inj.move_abs = lambda x, y: moves.append((x, y))
        holder = {}
        eng = Engine(st, device_factory=lambda: FakeDevice([(0, 300), (0, 0), (0, -300)], 0, on_done=lambda: holder["e"].stop()), injector=inj)
        holder["e"] = eng
        p["toggle"]["hotkey"] = ""
        eng.set_profile(p)
        eng.set_mapping(True)
        t = threading.Thread(target=eng.run)
        t.start()
        t.join(5)
        self.assertEqual(moves, [(1000, 200), (1000, 500), (1000, 800)])

    def test_toggle_combo(self):
        combo = (1 << packet.BUTTON_INDEX["TEST"]) | (1 << packet.BUTTON_INDEX["SERVICE"])
        p = prof.default_profile()
        p["toggle"]["combo_hold_ms"] = 0
        st, ev = self.run_engine([(0, 0), (combo, 0), (combo, 0), (0, 0)], mapping=False, profile=p)
        self.assertEqual(st.mapping, 1)


if __name__ == "__main__":
    unittest.main()
