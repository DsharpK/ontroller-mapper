"""Main window. The engine runs in a separate process; this window only shows state
and edits the profile (changes are saved and applied immediately)."""

from __future__ import annotations

import copy
import json
import multiprocessing as mp
import os
import statistics
import time
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from .. import __version__, profile as prof, winapi
from ..device import packet
from ..engine import engine_main
from ..shared import (STATUS_BUSY, STATUS_CONNECTED, STATUS_ERROR, STATUS_NOT_FOUND, STATUS_STARTING, SharedState)
from .dialogs import BindingDialog, CalibrationDialog, LeverBar, ScreenRangeDialog

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SETTINGS = os.path.join(BASE, "settings.json")
LOG = os.path.join(BASE, "mapper.log")

STATUS_TEXT = {
    STATUS_STARTING: ("시작 중…", "#888"),
    STATUS_NOT_FOUND: ("컨트롤러 없음 — WINUSB 모드로 연결되어 있는지 확인하세요", "#c05000"),
    STATUS_BUSY: ("컨트롤러 사용 중 — 컨트롤러를 쓰는 다른 프로그램을 닫으세요", "#c05000"),
    STATUS_CONNECTED: ("연결됨", "#20a020"),
    STATUS_ERROR: ("연결 오류 — 다시 연결하는 중", "#c00000"),
}


def load_settings() -> dict:
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_settings(d: dict) -> None:
    with open(SETTINGS, "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=2)


class App:
    def __init__(self):
        winapi.set_dpi_aware()
        self.root = tk.Tk()
        dpi = winapi.user32.GetDpiForWindow(self.root.winfo_id()) or 96
        self.root.tk.call("tk", "scaling", dpi / 72)
        self.scale = dpi / 96
        self.root.title(f"ONTROLLER 매퍼 {__version__}")
        self.root.resizable(False, False)
        style = ttk.Style(self.root)
        for f in ("TLabel", "TButton", "TCheckbutton", "TRadiobutton", "TLabelframe.Label"):
            style.configure(f, font=("Malgun Gothic", 9))

        self.settings = load_settings()
        names = prof.list_profiles()
        sw, sh = winapi.primary_screen()
        if not names:
            prof.save(prof.default_profile("기본", sw, sh))
            names = prof.list_profiles()
        cur = self.settings.get("profile")
        self.profile = prof.load(cur if cur in names else names[0])

        self.state = SharedState()
        ctx = mp.get_context("spawn")
        self.conn, child = ctx.Pipe()
        self.proc = ctx.Process(target=engine_main, args=(child, self.state.name, self.profile, False, LOG), daemon=True)
        self.proc.start()

        self._save_job = None
        self._build()
        self._load_into_widgets()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._tick()

    # ---------------------------------------------------------------- layout
    def _build(self):
        r = self.root
        pad = {"padx": 10, "pady": 4}

        top = ttk.Frame(r)
        top.pack(fill="x", **pad)
        self.status_lbl = tk.Label(top, text="", font=("Malgun Gothic", 10, "bold"), anchor="w")
        self.status_lbl.pack(side="left")
        self.rate_var = tk.StringVar()
        ttk.Label(top, textvariable=self.rate_var).pack(side="right")

        pf = ttk.Frame(r)
        pf.pack(fill="x", **pad)
        ttk.Label(pf, text="프로필").pack(side="left")
        self.profile_box = ttk.Combobox(pf, state="readonly", width=24)
        self.profile_box.pack(side="left", padx=6)
        self.profile_box.bind("<<ComboboxSelected>>", lambda e: self._switch_profile(self.profile_box.get()))
        ttk.Button(pf, text="새로 만들기", command=self._new_profile).pack(side="left", padx=2)
        ttk.Button(pf, text="복제", command=self._copy_profile).pack(side="left", padx=2)
        ttk.Button(pf, text="삭제", command=self._delete_profile).pack(side="left", padx=2)

        run = ttk.Frame(r)
        run.pack(fill="x", **pad)
        self.run_btn = tk.Button(run, text="매핑 시작", width=14, font=("Malgun Gothic", 11, "bold"), command=self._toggle_mapping)
        self.run_btn.pack(side="left")
        self.run_var = tk.StringVar()
        ttk.Label(run, textvariable=self.run_var, justify="left").pack(side="left", padx=10)

        live = ttk.LabelFrame(r, text="실시간 상태 (이 창 안에서만 표시)")
        live.pack(fill="x", **pad)
        self.bar = LeverBar(live, width=int(560 * self.scale), height=int(46 * self.scale))
        self.bar.pack(padx=8, pady=(6, 2))
        self.lever_var = tk.StringVar()
        ttk.Label(live, textvariable=self.lever_var).pack(anchor="w", padx=8)
        grid = ttk.Frame(live)
        grid.pack(fill="x", padx=8, pady=6)
        self.btn_labels = []
        for idx, bid, name in packet.BUTTONS:
            f = tk.Frame(grid, bd=1, relief="solid", bg="#333")
            f.grid(row=idx // 6, column=idx % 6, padx=2, pady=2, sticky="nsew")
            a = tk.Label(f, text=name, bg="#333", fg="#ddd", font=("Malgun Gothic", 8), width=13)
            a.pack()
            b = tk.Label(f, text="", bg="#333", fg="#9cf", font=("Malgun Gothic", 9, "bold"))
            b.pack()
            self.btn_labels.append((f, a, b, bid))

        lev = ttk.LabelFrame(r, text="레버")
        lev.pack(fill="x", **pad)
        row = ttk.Frame(lev)
        row.pack(fill="x", padx=8, pady=4)
        ttk.Button(row, text="레버 보정…", command=self._calibrate).pack(side="left")
        self.calib_var = tk.StringVar()
        ttk.Label(row, textvariable=self.calib_var).pack(side="left", padx=8)
        row2 = ttk.Frame(lev)
        row2.pack(fill="x", padx=8, pady=(0, 6))
        self.lever_on = tk.BooleanVar()
        ttk.Checkbutton(row2, text="레버로 마우스 X 이동", variable=self.lever_on, command=self._from_widgets).pack(side="left")
        ttk.Button(row2, text="방향 반전", command=self._swap_lever).pack(side="left", padx=8)
        ttk.Label(row2, text="끝 여유").pack(side="left")
        self.margin = tk.IntVar()
        ttk.Spinbox(row2, from_=0, to=50, width=4, textvariable=self.margin, command=self._from_widgets).pack(side="left", padx=(2, 8))
        ttk.Label(row2, text="떨림 억제").pack(side="left")
        self.deadband = tk.IntVar()
        ttk.Spinbox(row2, from_=0, to=50, width=4, textvariable=self.deadband, command=self._from_widgets).pack(side="left", padx=(2, 8))
        self.smooth = tk.BooleanVar()
        ttk.Checkbutton(row2, text="부드럽게(약간 지연)", variable=self.smooth, command=self._from_widgets).pack(side="left")

        cur = ttk.LabelFrame(r, text="마우스 커서")
        cur.pack(fill="x", **pad)
        row = ttk.Frame(cur)
        row.pack(fill="x", padx=8, pady=4)
        ttk.Button(row, text="화면 범위 지정…", command=self._screen_range).pack(side="left")
        ttk.Label(row, text="  X 왼쪽").pack(side="left")
        self.x_left = tk.IntVar()
        ttk.Spinbox(row, from_=-20000, to=20000, width=7, textvariable=self.x_left, command=self._from_widgets).pack(side="left", padx=2)
        ttk.Label(row, text="X 오른쪽").pack(side="left")
        self.x_right = tk.IntVar()
        ttk.Spinbox(row, from_=-20000, to=20000, width=7, textvariable=self.x_right, command=self._from_widgets).pack(side="left", padx=2)
        row2 = ttk.Frame(cur)
        row2.pack(fill="x", padx=8, pady=(0, 6))
        ttk.Label(row2, text="세로(Y):").pack(side="left")
        self.y_mode = tk.StringVar()
        ttk.Radiobutton(row2, text="그대로 둠", value="keep", variable=self.y_mode, command=self._from_widgets).pack(side="left", padx=4)
        ttk.Radiobutton(row2, text="고정", value="fixed", variable=self.y_mode, command=self._from_widgets).pack(side="left")
        self.y_fixed = tk.IntVar()
        ttk.Spinbox(row2, from_=-20000, to=20000, width=7, textvariable=self.y_fixed, command=self._from_widgets).pack(side="left", padx=4)
        ttk.Radiobutton(row2, text="레버 따라 이동: 왼쪽 끝 Y", value="line", variable=self.y_mode, command=self._from_widgets).pack(side="left", padx=(8, 0))
        self.y_left = tk.IntVar()
        ttk.Spinbox(row2, from_=-20000, to=20000, width=7, textvariable=self.y_left, command=self._from_widgets).pack(side="left", padx=2)
        ttk.Label(row2, text="오른쪽 끝 Y").pack(side="left")
        self.y_right = tk.IntVar()
        ttk.Spinbox(row2, from_=-20000, to=20000, width=7, textvariable=self.y_right, command=self._from_widgets).pack(side="left", padx=2)
        row3 = ttk.Frame(cur)
        row3.pack(fill="x", padx=8, pady=(0, 6))
        ttk.Label(row3, text="이동 방식").pack(side="left")
        self.method = ttk.Combobox(row3, state="readonly", width=34, values=["일반 (권장, 대부분의 게임)", "커서 위치만 바꾸기 (일반이 안 될 때)"])
        self.method.pack(side="left", padx=4)
        self.method.bind("<<ComboboxSelected>>", lambda e: self._from_widgets())
        for v in (self.x_left, self.x_right, self.y_fixed, self.y_left, self.y_right, self.margin, self.deadband):
            v.trace_add("write", lambda *a: self._from_widgets())

        bt = ttk.LabelFrame(r, text="버튼 · 동작 조건")
        bt.pack(fill="x", **pad)
        row = ttk.Frame(bt)
        row.pack(fill="x", padx=8, pady=4)
        ttk.Button(row, text="버튼 배정…", command=self._bindings).pack(side="left")
        ttk.Label(row, text="   이 프로그램이 앞에 있을 때만 동작:").pack(side="left")
        self.process = tk.StringVar()
        ttk.Entry(row, textvariable=self.process, width=18).pack(side="left", padx=4)
        self.process.trace_add("write", lambda *a: self._from_widgets())
        ttk.Button(row, text="3초 후 현재 창", command=self._grab_process).pack(side="left")
        row2 = ttk.Frame(bt)
        row2.pack(fill="x", padx=8, pady=(0, 6))
        self.toggle_var = tk.StringVar()
        ttk.Label(row2, textvariable=self.toggle_var).pack(side="left")

        foot = ttk.Frame(r)
        foot.pack(fill="x", padx=10, pady=(2, 8))
        self.lat_var = tk.StringVar()
        ttk.Label(foot, textvariable=self.lat_var).pack(side="left")

    # ------------------------------------------------------ profile <-> widgets
    def _load_into_widgets(self):
        p = self.profile
        self._loading = True
        names = prof.list_profiles()
        self.profile_box.configure(values=names)
        self.profile_box.set(p["name"])
        lv, cu = p["lever"], p["cursor"]
        self.lever_on.set(lv["enabled"])
        self.margin.set(lv["end_margin"])
        self.deadband.set(lv["deadband"])
        self.smooth.set(lv["smoothing"])
        self.x_left.set(cu["x_left"])
        self.x_right.set(cu["x_right"])
        self.y_mode.set(cu["y_mode"])
        self.y_fixed.set(cu["y_fixed"])
        self.y_left.set(cu["y_left"])
        self.y_right.set(cu["y_right"])
        self.method.current(1 if cu["method"] == "setcursorpos" else 0)
        self.process.set(p["activation"]["process"])
        t = p["toggle"]
        combo = " + ".join(dict((b, n) for _, b, n in packet.BUTTONS).get(c, c) for c in t["combo"])
        self.toggle_var.set(f"매핑 켜기/끄기: {t['hotkey']}  또는  {combo} 를 {t['combo_hold_ms'] / 1000:g}초 누르기")
        self._update_calib_text()
        self._loading = False

    def _update_calib_text(self):
        lv = self.profile["lever"]
        if prof.lever_calibrated(self.profile):
            self.calib_var.set(f"왼쪽 끝 {lv['left']} / 오른쪽 끝 {lv['right']}  (범위 {abs(lv['right'] - lv['left'])})")
        else:
            self.calib_var.set("보정 안 됨 — 레버 보정을 먼저 하세요 (보정 전에는 레버가 마우스를 움직이지 않음)")

    def _from_widgets(self):
        if getattr(self, "_loading", False):
            return
        p = self.profile
        try:
            p["lever"]["enabled"] = bool(self.lever_on.get())
            p["lever"]["end_margin"] = int(self.margin.get())
            p["lever"]["deadband"] = int(self.deadband.get())
            p["lever"]["smoothing"] = bool(self.smooth.get())
            p["cursor"]["x_left"] = int(self.x_left.get())
            p["cursor"]["x_right"] = int(self.x_right.get())
            p["cursor"]["y_mode"] = self.y_mode.get()
            p["cursor"]["y_fixed"] = int(self.y_fixed.get())
            p["cursor"]["y_left"] = int(self.y_left.get())
            p["cursor"]["y_right"] = int(self.y_right.get())
        except (tk.TclError, ValueError):
            return  # half-typed number
        p["cursor"]["method"] = "setcursorpos" if self.method.current() == 1 else "sendinput"
        p["activation"]["process"] = self.process.get().strip()
        self._changed()

    def _changed(self):
        self.conn.send(("profile", copy.deepcopy(self.profile)))
        if self._save_job:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(400, self._save_now)

    def _save_now(self):
        self._save_job = None
        prof.save(self.profile)
        self.settings["profile"] = self.profile["name"]
        save_settings(self.settings)

    # ---------------------------------------------------------------- actions
    def _set_mapping(self, on: bool):
        self.conn.send(("mapping", on))

    def _toggle_mapping(self):
        self._set_mapping(not self.state.s.mapping)

    def _observe_only(self):
        """Dialogs that read the controller must not trigger outputs."""
        self._set_mapping(False)

    def _calibrate(self):
        self._observe_only()
        d = CalibrationDialog(self)
        self.root.wait_window(d)
        if d.result:
            self.profile["lever"]["left"], self.profile["lever"]["right"] = d.result
            self._update_calib_text()
            self._changed()

    def _swap_lever(self):
        lv = self.profile["lever"]
        lv["left"], lv["right"] = lv["right"], lv["left"]
        self._update_calib_text()
        self._changed()

    def _screen_range(self):
        self._observe_only()
        d = ScreenRangeDialog(self)
        self.root.wait_window(d)
        if d.result:
            x1, y1, x2, y2 = d.result
            self._loading = True
            self.x_left.set(x1)
            self.x_right.set(x2)
            self.y_left.set(y1)
            self.y_right.set(y2)
            self.y_fixed.set(y1)
            # two points at clearly different heights mean a diagonal / vertical path
            if abs(y2 - y1) > 20:
                self.y_mode.set("line")
            elif self.y_mode.get() == "line":
                self.y_mode.set("fixed")
            self._loading = False
            self._from_widgets()

    def _bindings(self):
        self._observe_only()
        d = BindingDialog(self, self.profile["buttons"])
        self.root.wait_window(d)
        if d.result:
            self.profile["buttons"] = d.result
            self._changed()

    def _grab_process(self):
        def grab():
            name = winapi.window_process_name(winapi.foreground_window())
            if name and name.lower() not in ("python.exe", "pythonw.exe"):
                self.process.set(name)
            else:
                messagebox.showinfo("동작 조건", "게임 창을 앞에 두지 않았습니다. 다시 시도하세요.", parent=self.root)
        messagebox.showinfo("동작 조건", "확인을 누른 뒤 3초 안에 게임 창을 클릭해 앞으로 가져오세요.", parent=self.root)
        self.root.after(3000, grab)

    def _switch_profile(self, name: str):
        if self._save_job:
            self.root.after_cancel(self._save_job)
            self._save_now()
        self.profile = prof.load(name)
        self._load_into_widgets()
        self._changed()

    def _new_profile(self, base: dict | None = None):
        name = simpledialog.askstring("프로필", "새 프로필 이름:", parent=self.root)
        if not name:
            return
        if name in prof.list_profiles():
            messagebox.showerror("프로필", "같은 이름이 이미 있습니다.", parent=self.root)
            return
        if base is None:
            sw, sh = winapi.primary_screen()
            p = prof.default_profile(name, sw, sh)
        else:
            p = copy.deepcopy(base)
            p["name"] = name
        prof.save(p)
        self._switch_profile(name)

    def _copy_profile(self):
        self._new_profile(self.profile)

    def _delete_profile(self):
        names = prof.list_profiles()
        if len(names) <= 1:
            messagebox.showinfo("프로필", "마지막 프로필은 삭제할 수 없습니다.", parent=self.root)
            return
        if messagebox.askyesno("프로필", f"'{self.profile['name']}' 프로필을 삭제할까요?", parent=self.root):
            prof.delete(self.profile["name"])
            self._switch_profile([n for n in names if n != self.profile["name"]][0])

    # ---------------------------------------------------------------- refresh
    def _tick(self):
        s = self.state.s
        text, color = STATUS_TEXT.get(s.status, ("?", "#888"))
        if not self.proc.is_alive():
            text, color = ("변환 엔진이 멈췄습니다 — mapper.log 를 확인하세요", "#c00000")
        self.status_lbl.configure(text=text, fg=color)

        now = time.perf_counter()
        pk = s.packets
        prev_t, prev_pk = getattr(self, "_rate_mark", (now, pk))
        if now - prev_t >= 1.0:
            self.rate_var.set(f"수신 {(pk - prev_pk) / (now - prev_t):.0f}/초")
            self._rate_mark = (now, pk)
        elif not hasattr(self, "_rate_mark"):
            self._rate_mark = (now, pk)

        on = bool(s.mapping)
        self.run_btn.configure(text="매핑 정지" if on else "매핑 시작", bg="#c04040" if on else "#40a040", fg="white")
        if not on:
            self.run_var.set("정지됨 (컨트롤러 입력이 키보드·마우스로 바뀌지 않음)")
        elif s.active:
            self.run_var.set("실행 중")
        else:
            self.run_var.set(f"대기 중 — '{self.profile['activation']['process']}' 창이 앞에 있을 때만 동작")

        lv = self.profile["lever"]
        cal = prof.lever_calibrated(self.profile)
        pos = s.lever_counts
        if cal:
            mid = (lv["left"] + lv["right"]) / 2
            from ..filters import to_window
            pos = to_window(pos, mid)
            self.bar.center = mid
        else:
            self.bar.center = 0
        self.bar.draw(pos, lv["left"] if cal else None, lv["right"] if cal else None)
        self.lever_var.set(f"레버 값 {pos}" + (f"   →  커서 X {s.mapped_x}" if cal and lv["enabled"] else ""))

        mask = s.buttons
        for idx, (f, a, b, bid) in enumerate(self.btn_labels):
            down = bool(mask & (1 << idx))
            bg = "#2f7a2f" if down else "#333"
            if f.cget("bg") != bg:
                f.configure(bg=bg)
                a.configure(bg=bg)
                b.configure(bg=bg)
            t = prof.action_label(self.profile["buttons"][bid])
            if b.cget("text") != t:
                b.configure(text=t)

        lat = self.state.latencies_us()
        if lat:
            lat.sort()
            p99 = lat[min(len(lat) - 1, int(len(lat) * 0.99))]
            self.lat_var.set(f"변환 처리 시간 (최근 {len(lat)}회): 중앙값 {statistics.median(lat):.0f}µs · 99% {p99:.0f}µs · 최대 {lat[-1]:.0f}µs")
        else:
            self.lat_var.set("변환 처리 시간: 아직 출력 없음")
        self.root.after(50, self._tick)

    def close(self):
        if self._save_job:
            self.root.after_cancel(self._save_job)
            self._save_now()
        try:
            self.conn.send(("quit",))
        except OSError:
            pass
        self.proc.join(2)
        if self.proc.is_alive():
            self.proc.terminate()
        self.root.destroy()
        self.state.close()

    def run(self):
        self.root.mainloop()


def main():
    App().run()
