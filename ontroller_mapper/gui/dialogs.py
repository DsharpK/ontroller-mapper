"""Calibration, screen-range and button-binding windows."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .. import filters, winapi
from ..device import packet
from ..profile import action_label

LEVER_SPAN = 1024  # counts shown across the bar


class LeverBar(tk.Canvas):
    """Horizontal bar: lever position plus optional left/right markers."""

    def __init__(self, master, width=520, height=46, **kw):
        super().__init__(master, width=width, height=height, bg="#202020", highlightthickness=0, **kw)
        self.w, self.h = width, height
        self.center = 0.0

    def _px(self, v: float) -> float:
        return self.w / 2 + (v - self.center) * (self.w - 20) / LEVER_SPAN

    def draw(self, pos, left=None, right=None, lo=None, hi=None):
        self.delete("all")
        h = self.h
        self.create_line(self.w / 2, 4, self.w / 2, h - 4, fill="#444")
        if lo is not None and hi is not None:
            self.create_rectangle(self._px(min(lo, hi)), h * 0.35, self._px(max(lo, hi)), h * 0.65, fill="#2d5a88", outline="")
        for v, label, col in ((left, "왼쪽", "#e0a040"), (right, "오른쪽", "#40c0e0")):
            if v is not None:
                x = self._px(v)
                self.create_line(x, 2, x, h - 2, fill=col, width=2)
                self.create_text(x, 9, text=label, fill=col, font=("Malgun Gothic", 8))
        if pos is not None:
            x = self._px(pos)
            self.create_rectangle(x - 4, h * 0.25, x + 4, h * 0.75, fill="#ffffff", outline="")


class CalibrationDialog(tk.Toplevel):
    """Same flow as the vendor tool: left end, right end, three times, save and quit."""

    ROUNDS = 3
    MIN_TRAVEL = 60  # counts from the start before a direction is accepted

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("레버 보정")
        self.resizable(False, False)
        self.transient(app.root)
        self.grab_set()
        self.result = None
        self.unwrap = filters.Unwrapper()
        ttk.Label(self, text="레버를 왼쪽 끝까지 → 오른쪽 끝까지 움직이세요. 3회 반복합니다.\n반드시 왼쪽부터 시작하세요.",
                  justify="left").pack(padx=14, pady=(12, 6), anchor="w")
        self.bar = LeverBar(self)
        self.bar.pack(padx=14, pady=4)
        self.step_var = tk.StringVar()
        ttk.Label(self, textvariable=self.step_var, font=("Malgun Gothic", 11, "bold")).pack(padx=14, pady=4, anchor="w")
        self.info_var = tk.StringVar()
        ttk.Label(self, textvariable=self.info_var).pack(padx=14, anchor="w")
        row = ttk.Frame(self)
        row.pack(fill="x", padx=14, pady=12)
        self.save_btn = ttk.Button(row, text="저장하고 닫기", command=self._save, state="disabled")
        self.save_btn.pack(side="right")
        ttk.Button(row, text="취소", command=self.destroy).pack(side="right", padx=6)
        ttk.Button(row, text="다시 하기", command=self._reset).pack(side="left")
        self._reset()
        self._tick()

    def _reset(self):
        self.unwrap = filters.Unwrapper()
        self.start = None
        self.sign = 0          # +1 / -1: direction of the user's "left"
        self.lo = self.hi = None
        self.phase = "left"    # 'left' | 'right'
        self.visits = 0        # completed end visits (left and right each count)
        self.save_btn.configure(state="disabled")

    def _tick(self):
        if not self.winfo_exists():
            return
        s = self.app.state.s
        pos = self.unwrap.update(s.lever_counts)
        if self.start is None:
            self.start = pos
        if self.sign == 0 and abs(pos - self.start) >= self.MIN_TRAVEL:
            self.sign = 1 if pos > self.start else -1
        if self.sign:
            self.lo = pos if self.lo is None else min(self.lo, pos)
            self.hi = pos if self.hi is None else max(self.hi, pos)
            left_end = self.hi if self.sign > 0 else self.lo
            right_end = self.lo if self.sign > 0 else self.hi
            span = abs(self.hi - self.lo)
            # Count a visit when the lever reaches (within 15 % of the range) the end it was sent to,
            # and is clearly on that side of where calibration started.
            mid = (self.lo + self.hi) / 2
            from_start = (pos - self.start) * self.sign  # > 0 = left side
            near = max(span * 0.15, 8)
            if self.phase == "left" and from_start >= self.MIN_TRAVEL and abs(pos - left_end) <= near:
                self.phase, self.visits = "right", self.visits + 1
            elif self.phase == "right" and from_start <= -self.MIN_TRAVEL and abs(pos - right_end) <= near:
                self.phase, self.visits = "left", self.visits + 1
            done = self.visits >= 2 * self.ROUNDS
            if done:
                self.step_var.set("완료 — '저장하고 닫기'를 누르세요")
                self.save_btn.configure(state="normal")
            else:
                rnd = self.visits // 2 + 1
                self.step_var.set(f"{rnd}/{self.ROUNDS}회: {'왼쪽' if self.phase == 'left' else '오른쪽'} 끝까지")
            self.info_var.set(f"현재 {pos}   왼쪽 끝 {left_end}   오른쪽 끝 {right_end}   범위 {span}")
            self.bar.center = mid
            self.bar.draw(pos, left_end, right_end)
        else:
            self.step_var.set("1/3회: 왼쪽 끝까지")
            self.info_var.set(f"현재 {pos}")
            self.bar.center = self.start
            self.bar.draw(pos)
        self.after(8, self._tick)

    def _save(self):
        left = self.hi if self.sign > 0 else self.lo
        right = self.lo if self.sign > 0 else self.hi
        # keep the stored values inside one 1024-count window around 0
        shift = 1024 * round(((left + right) / 2) / 1024)
        self.result = (left - shift, right - shift)
        self.destroy()


class ScreenRangeDialog(tk.Toplevel):
    """Record the cursor X for the lever's left and right ends."""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("화면 범위 지정")
        self.resizable(False, False)
        self.transient(app.root)
        self.attributes("-topmost", True)
        self.grab_set()
        self.points = []
        self.result = None
        self.last_counts = list(app.state.s.press_count)
        ttk.Label(self, text="마우스 커서를 원하는 위치에 두고, 컨트롤러의 아무 버튼이나 누르세요.\n"
                             "(이 창이 선택된 상태에서 스페이스바를 눌러도 됩니다)", justify="left").pack(padx=14, pady=(12, 6), anchor="w")
        self.step_var = tk.StringVar()
        ttk.Label(self, textvariable=self.step_var, font=("Malgun Gothic", 11, "bold")).pack(padx=14, anchor="w")
        self.cur_var = tk.StringVar()
        ttk.Label(self, textvariable=self.cur_var).pack(padx=14, pady=4, anchor="w")
        self.rec_var = tk.StringVar()
        ttk.Label(self, textvariable=self.rec_var).pack(padx=14, anchor="w")
        row = ttk.Frame(self)
        row.pack(fill="x", padx=14, pady=12)
        self.save_btn = ttk.Button(row, text="저장하고 닫기", command=self._save, state="disabled")
        self.save_btn.pack(side="right")
        ttk.Button(row, text="취소", command=self.destroy).pack(side="right", padx=6)
        ttk.Button(row, text="다시 하기", command=self._reset).pack(side="left")
        self.bind("<space>", lambda e: self._capture())
        self._reset()
        self._tick()

    def _reset(self):
        self.points = []
        self.save_btn.configure(state="disabled")
        self._update_text()

    def _update_text(self):
        names = ["레버 왼쪽 끝에 대응할 위치", "레버 오른쪽 끝에 대응할 위치"]
        if len(self.points) < 2:
            self.step_var.set(f"{len(self.points) + 1}/2: {names[len(self.points)]}")
        else:
            self.step_var.set("완료 — '저장하고 닫기'를 누르세요")
        self.rec_var.set("   ".join(f"{n.split(' 끝')[0].replace('레버 ', '')}: X={x}, Y={y}" for n, (x, y) in zip(names, self.points)))

    def _capture(self):
        if len(self.points) < 2:
            self.points.append(winapi.cursor_pos())
            self._update_text()
            if len(self.points) == 2:
                self.save_btn.configure(state="normal")

    def _tick(self):
        if not self.winfo_exists():
            return
        counts = list(self.app.state.s.press_count)
        if counts != self.last_counts:
            self.last_counts = counts
            self._capture()
        x, y = winapi.cursor_pos()
        self.cur_var.set(f"현재 커서: X={x}, Y={y}")
        self.after(16, self._tick)

    def _save(self):
        (x1, y1), (x2, y2) = self.points
        self.result = (x1, y1, x2, y2)
        self.destroy()


SPECIAL_KEYS = {
    "Shift_R": (0xA1, 0x36, False), "Shift_L": (0xA0, 0x2A, False),
    "Control_R": (0xA3, 0x1D, True), "Control_L": (0xA2, 0x1D, False),
    "Alt_R": (0xA5, 0x38, True), "Alt_L": (0xA4, 0x38, False),
}


def _key_action(vk: int, label: str) -> dict:
    scan, ext = winapi.vk_to_scan(vk)
    return {"type": "key", "vk": vk, "scan": scan, "ext": ext, "label": label}


# Choices in the right-hand drop-down: mouse buttons, plus keys this window cannot
# capture by pressing them (Esc cancels the capture, Tab/F10/Alt are taken by Windows).
OTHER_ACTIONS = {
    "가운데 클릭": {"type": "mouse", "button": "middle"},
    "마우스 뒤로": {"type": "mouse", "button": "x1"},
    "마우스 앞으로": {"type": "mouse", "button": "x2"},
    "Esc": _key_action(0x1B, "Esc"),
    "Tab": _key_action(0x09, "Tab"),
    "F10": _key_action(0x79, "F10"),
    "왼쪽 Alt": {"type": "key", "vk": 0xA4, "scan": 0x38, "ext": False, "label": "Alt_L"},
    "오른쪽 Alt": {"type": "key", "vk": 0xA5, "scan": 0x38, "ext": True, "label": "Alt_R"},
}


class BindingDialog(tk.Toplevel):
    """Assign a keyboard key or mouse button to each controller button."""

    def __init__(self, app, buttons: dict):
        super().__init__(app.root)
        self.app = app
        self.title("버튼 배정")
        self.resizable(False, False)
        self.transient(app.root)
        self.grab_set()
        self.buttons = {k: dict(v) for k, v in buttons.items()}
        self.result = None
        self.waiting = None
        self.last_counts = list(app.state.s.press_count)
        ttk.Label(self, text="컨트롤러 버튼을 누르면 해당 줄이 표시됩니다. '키 지정'을 누른 뒤 키보드 키를 누르세요.\n"
                             "키를 지정할 때는 한/영 입력이 영문 상태여야 합니다. Esc·Tab·F10·Alt는 오른쪽 목록에서 고르세요.", justify="left").grid(row=0, column=0, columnspan=8, padx=12, pady=(10, 6), sticky="w")
        self.rows = {}
        for r, (idx, bid, name) in enumerate(packet.BUTTONS, start=1):
            ind = tk.Label(self, text="●", fg="#555")
            ind.grid(row=r, column=0, padx=(12, 2))
            ttk.Label(self, text=name, width=14).grid(row=r, column=1, sticky="w")
            lab = ttk.Label(self, text="", width=14)
            lab.grid(row=r, column=2, sticky="w")
            ttk.Button(self, text="키 지정", width=8, command=lambda b=bid: self._wait_key(b)).grid(row=r, column=3, padx=2, pady=1)
            ttk.Button(self, text="좌클릭", width=7, command=lambda b=bid: self._set(b, {"type": "mouse", "button": "left"})).grid(row=r, column=4, padx=2)
            ttk.Button(self, text="우클릭", width=7, command=lambda b=bid: self._set(b, {"type": "mouse", "button": "right"})).grid(row=r, column=5, padx=2)
            other = ttk.Combobox(self, width=12, state="readonly", values=list(OTHER_ACTIONS))
            other.grid(row=r, column=6, padx=2)
            other.bind("<<ComboboxSelected>>", lambda e, b=bid, w=other: self._other(b, w))
            ttk.Button(self, text="지우기", width=6, command=lambda b=bid: self._set(b, {"type": "none"})).grid(row=r, column=7, padx=(2, 12))
            self.rows[bid] = (ind, lab, idx)
        self.msg = tk.StringVar()
        ttk.Label(self, textvariable=self.msg, foreground="#c05000").grid(row=20, column=0, columnspan=8, padx=12, sticky="w")
        bar = ttk.Frame(self)
        bar.grid(row=21, column=0, columnspan=8, sticky="ew", padx=12, pady=10)
        ttk.Button(bar, text="저장하고 닫기", command=self._save).pack(side="right")
        ttk.Button(bar, text="취소", command=self.destroy).pack(side="right", padx=6)
        self.bind("<KeyPress>", self._key)
        self._refresh()
        self._tick()

    def _refresh(self):
        for bid, (ind, lab, idx) in self.rows.items():
            lab.configure(text=action_label(self.buttons[bid]))

    def _set(self, bid, action):
        self.buttons[bid] = action
        self.waiting = None
        self.msg.set("")
        self._refresh()

    def _other(self, bid, widget):
        action = dict(OTHER_ACTIONS[widget.get()])
        widget.set("")
        self._set(bid, action)

    def _wait_key(self, bid):
        self.waiting = bid
        self.msg.set(f"'{dict((b, n) for _, b, n in packet.BUTTONS)[bid]}'에 배정할 키보드 키를 누르세요 (Esc = 취소)")
        self.focus_force()

    def _key(self, e):
        if not self.waiting:
            return
        if e.keysym == "Escape":
            self.waiting = None
            self.msg.set("")
            return
        if e.keycode == 229:
            self.msg.set("한글 입력 상태입니다. 한/영 키로 영문으로 바꾼 뒤 다시 누르세요.")
            return
        if e.keysym in SPECIAL_KEYS:
            vk, scan, ext = SPECIAL_KEYS[e.keysym]
        else:
            vk = e.keycode
            scan, ext = winapi.vk_to_scan(vk)
        if not scan:
            self.msg.set("이 키는 배정할 수 없습니다.")
            return
        label = e.keysym.upper() if len(e.keysym) == 1 else e.keysym
        self._set(self.waiting, {"type": "key", "vk": vk, "scan": scan, "ext": ext, "label": label})
        return "break"

    def _tick(self):
        if not self.winfo_exists():
            return
        s = self.app.state.s
        mask = s.buttons
        for bid, (ind, lab, idx) in self.rows.items():
            ind.configure(fg="#30d030" if mask & (1 << idx) else "#555")
        self.after(16, self._tick)

    def _save(self):
        self.result = self.buttons
        self.destroy()
