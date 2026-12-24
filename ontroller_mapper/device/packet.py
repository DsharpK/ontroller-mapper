"""Decoding of the ONTROLLER WINUSB-mode input packet (firmware V043).

Layout (7 bytes on interrupt IN endpoint 0x84, sent every 1 ms):
  [0..2] 'D' 'D' 'T'
  [3]    0x40 | L1 bit5, L2 bit4, L3 bit3, R1 bit2, R2 bit1, R3 bit0
  [4]    L-side bit7, R-side bit6, L-menu bit5, R-menu bit4, TEST bit3, SERVICE bit2
  [5..6] lever, 16-bit big-endian: 0x8000 + 64 * (adc - calibrated centre), mod 65536

Button names other than L1..R3 are inferred from the bit meanings in the
open-source IO implementation cited in docs/PLAN.md; the GUI shows live
indicators so they can be checked.
"""

from __future__ import annotations

# index, id, Korean label
BUTTONS = [
    (0, "L1", "왼쪽 1 (L1)"),
    (1, "L2", "왼쪽 2 (L2)"),
    (2, "L3", "왼쪽 3 (L3)"),
    (3, "R1", "오른쪽 1 (R1)"),
    (4, "R2", "오른쪽 2 (R2)"),
    (5, "R3", "오른쪽 3 (R3)"),
    (6, "LSIDE", "왼쪽 벽면"),
    (7, "RSIDE", "오른쪽 벽면"),
    (8, "LMENU", "왼쪽 메뉴"),
    (9, "RMENU", "오른쪽 메뉴"),
    (10, "TEST", "TEST (FN1)"),
    (11, "SERVICE", "SERVICE (FN2)"),
]
BUTTON_IDS = [b[1] for b in BUTTONS]
BUTTON_INDEX = {b[1]: b[0] for b in BUTTONS}

_BITS = [
    (3, 0x20), (3, 0x10), (3, 0x08), (3, 0x04), (3, 0x02), (3, 0x01),
    (4, 0x80), (4, 0x40), (4, 0x20), (4, 0x10), (4, 0x08), (4, 0x04),
]


def _table(byte_index: int) -> list[int]:
    t = [0] * 256
    for v in range(256):
        m = 0
        for i, (bi, bit) in enumerate(_BITS):
            if bi == byte_index and v & bit:
                m |= 1 << i
        t[v] = m
    return t


TABLE3 = _table(3)
TABLE4 = _table(4)

PACKET_LEN = 7
LEVER_CENTER = 0x8000
LEVER_STEP = 64  # one ADC count


def is_valid(buf, n: int) -> bool:
    return n >= PACKET_LEN and buf[0] == 0x44 and buf[1] == 0x44 and buf[2] == 0x54


def buttons_mask(b3: int, b4: int) -> int:
    return TABLE3[b3] | TABLE4[b4]


def lever_counts(hi: int, lo: int) -> int:
    """Lever offset from the firmware centre in ADC counts, in -512..511."""
    v = (hi << 8) | lo
    s = v - LEVER_CENTER
    return s >> 6  # low 6 bits are always 0


def parse(buf, n: int):
    """(mask, lever_raw16, lever_counts) or None for a packet that is not 'DDT'."""
    if not is_valid(buf, n):
        return None
    return buttons_mask(buf[3], buf[4]), (buf[5] << 8) | buf[6], lever_counts(buf[5], buf[6])


def build(mask: int, counts: int) -> bytes:
    """Inverse of parse(); used by tests and the fake device."""
    b3, b4 = 0x40, 0
    for i, (bi, bit) in enumerate(_BITS):
        if mask & (1 << i):
            if bi == 3:
                b3 |= bit
            else:
                b4 |= bit
    v = (LEVER_CENTER + counts * LEVER_STEP) & 0xFFFF
    return bytes([0x44, 0x44, 0x54, b3, b4, v >> 8, v & 0xFF])
