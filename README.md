# ONTROLLER Mapper

[한국어 ReadMe](README.ko.md)

> A Windows tool that reads a DAO ONTROLLER, a controller for arcade rhythm games, over WinUSB (read-only) while leaving it in WinUSB mode, and maps its buttons and analog lever to keyboard and mouse input.

This program reads the DAO ONTROLLER **in its current WINUSB mode, as it is**, and converts it to keyboard and mouse input.
It does not touch the controller firmware or the official option tool at all, so the WINUSB / Keyboard / HID modes stay as they are.

| Item | Details |
|---|---|
| Language | Python 3.10 or later, standard library only (ctypes, tkinter, multiprocessing) |
| Size | About 1,960 lines of Python, 21 unit tests |
| Target | Windows |
| Work period | 2026-12-23 |
| How it was built | Written by directing Claude Code in natural language (see [below](#how-it-was-built)) |

## Why it was made

In WinUSB mode, this controller can be read only by its dedicated game. To use it in other games as well, the controller mode has to be changed, and then it has to be changed back every time the original game is played. Converting only the input on the PC side, without touching the mode, removes that hassle.

## Running

Double-click `run_mapper.bat` (Python 3.12, no additional installation).

On the first run, the profile `profiles\기본.json` ("기본" means "default") is created. Default assignments:

| Controller | Output |
|---|---|
| Left 1 (L1) | A |
| Left 2 (L2) | S |
| Right 1 (R1) | Left mouse click |
| Right 2 (R2) | Right mouse click |
| Lever | Mouse X (after calibration) |

## Moving to another folder or another PC

Copy the whole folder (no absolute paths; profiles and settings are stored inside the folder).
The other PC only needs Python 3.10 or later (the python.org installer, which includes tkinter), and no controller driver installation is needed (Windows recognizes WINUSB mode automatically).
If the screen resolution or scaling is different, redo only **화면 범위 지정** ("Set screen range"). The lever calibration can be used as it is if the controller is the same.

## First-time setup steps

1. **레버 보정…** ("Lever calibration…"): move the lever from the left end → the right end 3 times, then press "저장하고 닫기" ("Save and close"). Always start **from the left**.
   If the direction is detected the wrong way round, press "방향 반전" ("Reverse direction").
2. **화면 범위 지정…** ("Set screen range…"): put the mouse cursor at the position that should correspond to "레버 왼쪽 끝" ("lever left end") and press any controller button (or the space bar),
   then press once more at the position for "오른쪽 끝" ("right end"). You can also edit the values directly in the number fields.
3. **버튼 배정…** ("Button assignment…"): when you press a controller button, the corresponding row lights up. Press "키 지정" ("Assign key") and then a keyboard key (with the keyboard in English input mode),
   or choose left click, right click and so on. Esc, Tab, F10 and Alt, which cannot be assigned by pressing them, are chosen from the list on the right.
4. (Optional) **이 프로그램이 앞에 있을 때만 동작** ("Work only when this program is in front"): if you enter the name of the game's executable (for example `game.exe`), input is converted only while that window is in front.
5. **매핑 시작** ("Start mapping").

Settings are applied and saved as soon as they are changed. You can create and use a separate profile for each game.

## Turning on / off

- The "매핑 시작/정지" ("Start/stop mapping") button in the window
- `Ctrl+Alt+F12` (from anywhere)
- Holding `TEST(FN1) + SERVICE(FN2)` on the controller for 1 second

When mapping stops, all keys and buttons that were held down are released. Opening the calibration, range setting or button assignment window turns mapping off automatically.

## Options

| Item | Description |
|---|---|
| 끝 여유 ("End margin") | Lets the cursor reach the edge of the screen even when the lever is tilted this much (in ADC units) short of its end (default 3) |
| 떨림 억제 ("Jitter suppression") | Additional jitter removal (default 0 = off; the firmware already applies averaging and 2-stage hysteresis) |
| 부드럽게 ("Smooth") | One-Euro smoothing. Movement becomes smoother but slightly later (default off) |
| 세로(Y) ("Vertical (Y)") | "그대로 둠" ("Leave as is") = keeps the current cursor height / "고정" ("Fixed") = the specified Y / "레버 따라 이동" ("Move with the lever") = moves between the left-end Y and the right-end Y in proportion to the lever (diagonal or vertical movement). Selected automatically when the two points in the screen range setting have different heights |
| 이동 방식 ("Movement method") | "일반" ("Normal", default) = tells Windows that the mouse has moved. Works in most games / "커서 위치만 바꾸기" ("Change cursor position only") = moves only the cursor coordinates. Try it only when the cursor jumps or does not move with the normal method |

## Things to know

- **It cannot be used at the same time as the game the controller was made for.** Only one program can open the WinUSB input, so while the mapper is running, that game cannot open the controller.
  Close the mapper window when you play that game. It can run at the same time as the official option tool (measured on the real device).
- **If you redo the lever calibration in the official option tool**, the lever centre value changes, so the mapper's lever calibration must be redone as well.
- The lever resolution is 1 ADC unit. If the screen range is wider than the lever's full travel range (shown as "범위" ("Range") in the calibration window), one step becomes several pixels.
- If the game is run with administrator rights, the mapper must also be run with administrator rights for the input to be delivered.
- Nothing is drawn on the screen. The lever and button indicators are visible only inside the mapper window.

## Latency (measured on the real device on this PC, 2026-12-23)

- Controller → PC: a 7-byte packet every 1ms (median interval 1.000ms, maximum 1.18ms)
- Time added by the mapper (input injection → arrival at the Windows input system): key median 0.04ms / 99% 0.16ms, click 0.08 / 0.43ms, cursor movement 0.04 / 0.19ms
- The bottom of the mapper window continuously shows the conversion processing time during actual use.

## Diagnostics

```
python -m ontroller_mapper.probe 3      # check the packet format, rate, button and lever values for 3 seconds
python -m unittest discover -s tests -t .
```

Engine errors are recorded in `mapper.log`.

## Structure

| Path | Role |
|---|---|
| `ontroller_mapper/device/packet.py` | WINUSB packet parsing (`DDT`, button bits, 16-bit lever) |
| `ontroller_mapper/device/winusb_backend.py` | Finding, opening and reading the device (only reads endpoint 0x84) |
| `ontroller_mapper/device/fake.py` | Fake device for tests |
| `ontroller_mapper/output/sendinput.py` | Key and mouse input injection |
| `ontroller_mapper/filters.py` | Lever calculation and filters |
| `ontroller_mapper/engine.py` | Conversion engine (separate process, high priority) |
| `ontroller_mapper/gui/` | Settings window |
| `profiles/*.json` | Profiles |

Other input devices (for example HID mode) can be supported by adding a backend of the same shape (`open/read/abort/close`, `buf`) to `device/`.

## Packet format (firmware V043, WINUSB mode)

| Byte | Content |
|---|---|
| 0–2 | `44 44 54` ("DDT") |
| 3 | `0x40` + L1 bit5, L2 bit4, L3 bit3, R1 bit2, R2 bit1, R3 bit0 |
| 4 | Left wall bit7, right wall bit6, left menu bit5, right menu bit4, TEST bit3, SERVICE bit2 |
| 5–6 | Lever = `0x8000 + 64 × (ADC − 보정 중심)` (big-endian; "보정 중심" is the calibration centre) |

The names of the buttons other than L1 to R3 are guesses. They can be checked with the live display in the mapper window.

## Design decisions

| Decision | Reason |
|---|---|
| Nothing is written to the device (only reads the interrupt IN endpoint) | To avoid changing the firmware settings and the calibration values of the official option tool |
| The conversion engine runs in a process separate from the window, at high priority | So that drawing the window does not slow down input conversion. State is passed to the window through one block of shared memory |
| Reads are blocking | Packets that arrive at 1ms intervals are processed as soon as they arrive |
| The jitter suppression and smoothing filters are off by default | The firmware already applies averaging and hysteresis, so turning them on only adds latency |
| Settings and profiles are stored inside the program folder, with no absolute paths | So that the whole folder can be moved to another PC and used there |
| The engine is tested with a fake device (`device/fake.py`) and a recording output | So that the conversion logic can be verified even without the controller |

## How it was built

The code was written by explaining the requirements in natural language to Claude Code (Anthropic's coding agent). The plan approved before implementation is in [`docs/PLAN.md`](docs/PLAN.md) (Korean). It records the reason for choosing the PC program approach after comparing it with adding a mode to the firmware, the latency criterion (99% of added latency under 1ms) and the alternatives if it is not met, and the verification items for each stage.

- What I decided: the controller mode and the firmware must not be touched, it must run without additional installation, it must be usable after moving the whole folder, and the latency must be checkable in numbers
- What Claude Code did: observing the packets the device sends (`probe`) and writing up the format, design and implementation, writing the unit tests, measuring the latency, writing this document
- How it was checked: 21 unit tests (packet parsing, lever calculation, saving and loading profiles, the engine's button and lever conversion and its handling of disconnection) and the values measured on the real controller (the "Latency" section above)

## Not in this repository

- The run log (`mapper.log`)
- The controller firmware and the official tools (this program neither uses nor modifies them)
