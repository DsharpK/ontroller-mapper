"""Profiles: button bindings, lever calibration, screen range and options (JSON)."""

from __future__ import annotations

import copy
import json
import os
import re

from .device.packet import BUTTON_IDS
from .winapi import EXTENDED_KEYSYMS

PROFILE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "profiles")
SCHEMA_VERSION = 1

# Action shapes:
#   {"type": "none"}
#   {"type": "key", "scan": 30, "ext": false, "label": "A"}
#   {"type": "mouse", "button": "left" | "right" | "middle" | "x1" | "x2"}
MOUSE_LABELS = {"left": "마우스 좌클릭", "right": "마우스 우클릭", "middle": "마우스 가운데", "x1": "마우스 뒤로", "x2": "마우스 앞으로"}


def action_label(a: dict) -> str:
    t = a.get("type", "none")
    if t == "key":
        return a.get("label") or f"키 {a.get('scan')}"
    if t == "mouse":
        return MOUSE_LABELS.get(a.get("button"), "마우스")
    return "—"


def default_profile(name: str = "기본", screen_w: int = 1920, screen_h: int = 1080) -> dict:
    buttons = {b: {"type": "none"} for b in BUTTON_IDS}
    buttons["L1"] = {"type": "key", "scan": 0x1E, "ext": False, "label": "A"}
    buttons["L2"] = {"type": "key", "scan": 0x1F, "ext": False, "label": "S"}
    buttons["R1"] = {"type": "mouse", "button": "left"}
    buttons["R2"] = {"type": "mouse", "button": "right"}
    return {
        "version": SCHEMA_VERSION,
        "name": name,
        "buttons": buttons,
        "lever": {
            "enabled": True,
            "left": None,        # lever counts at the left end stop (from calibration)
            "right": None,       # lever counts at the right end stop
            "end_margin": 3,     # counts before each end stop that already map to the edge
            "deadband": 0,       # extra jitter suppression in counts (0 = off)
            "smoothing": False,  # One-Euro smoothing
            "smooth_min_cutoff": 2.0,
            "smooth_beta": 0.02,
        },
        "cursor": {
            "x_left": 0,
            "x_right": screen_w - 1,
            "y_mode": "keep",    # 'keep' = leave Y where it is, 'fixed' = y_fixed, 'line' = y_left..y_right with the lever
            "y_fixed": screen_h // 2,
            "y_left": screen_h // 2,
            "y_right": screen_h // 2,
            "method": "sendinput",  # 'sendinput' (absolute) | 'setcursorpos'
        },
        "activation": {"process": ""},  # e.g. 'game.exe'; empty = always
        "toggle": {"hotkey": "Ctrl+Alt+F12", "combo": ["TEST", "SERVICE"], "combo_hold_ms": 1000},
    }


def normalize(p: dict) -> dict:
    """Fill missing keys from the defaults (forward compatible loading)."""
    base = default_profile(p.get("name", "기본"))
    out = copy.deepcopy(base)
    for k, v in p.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    for b in BUTTON_IDS:
        a = out["buttons"].setdefault(b, {"type": "none"})
        # fix-up: arrow keys etc. saved without the extended flag (mapper 1.0.0)
        if a.get("type") == "key" and a.get("label") in EXTENDED_KEYSYMS:
            a["ext"] = True
    out["version"] = SCHEMA_VERSION
    return out


def lever_calibrated(p: dict) -> bool:
    lv = p["lever"]
    return lv["left"] is not None and lv["right"] is not None and abs(lv["right"] - lv["left"]) >= 10


def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "profile"


def path_for(name: str) -> str:
    return os.path.join(PROFILE_DIR, _safe(name) + ".json")


def list_profiles() -> list[str]:
    if not os.path.isdir(PROFILE_DIR):
        return []
    names = []
    for f in sorted(os.listdir(PROFILE_DIR)):
        if f.lower().endswith(".json"):
            try:
                with open(os.path.join(PROFILE_DIR, f), encoding="utf-8") as fh:
                    names.append(json.load(fh).get("name") or f[:-5])
            except (OSError, ValueError):
                continue
    return names


def load(name: str) -> dict:
    with open(path_for(name), encoding="utf-8") as fh:
        return normalize(json.load(fh))


def save(p: dict) -> str:
    os.makedirs(PROFILE_DIR, exist_ok=True)
    path = path_for(p["name"])
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(p, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return path


def delete(name: str) -> None:
    try:
        os.remove(path_for(name))
    except FileNotFoundError:
        pass
