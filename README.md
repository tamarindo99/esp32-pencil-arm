# esp32-pencil-arm

Make a small 4-servo robot arm, driven by an ESP32, hold a pencil and draw a **straight
line** and a **circle** in a single continuous run.

[![CI](https://github.com/tamarindo99/esp32-pencil-arm/actions/workflows/ci.yml/badge.svg)](https://github.com/tamarindo99/esp32-pencil-arm/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

```
 laptop (macOS / Windows / Linux)                       ESP32                 arm
 ┌───────────────┐   TCP 127.0.0.1:47265   ┌──────────┐  USB serial  ┌──────────────┐  PWM  ┌────────┐
 │ draw.py       │ ──────────────────────▶ │ arm.py   │ ───────────▶ │ arm_serial   │ ────▶ │ servos │
 │ arm.py "M .." │                         │  serve   │  115200 baud │  firmware    │       │        │
 └───────────────┘                         └──────────┘              └──────────────┘       └────────┘
```

- **`firmware/arm_serial`**: Arduino sketch for the ESP32. It takes simple text commands over
  USB, moves the servos smoothly, and can store a whole drawing and play it back at a
  fixed 50 Hz.
- **`arm.py`**: holds the serial port open (`serve`) and forwards commands to the board.
  You can also use it to send commands by hand.
- **`draw.py`**: works out the joint angles (inverse kinematics) for the line and the
  circle, uploads the trajectory and runs it.

---

## Contents

1. [Hardware](#hardware)
2. [Wiring](#wiring)
3. [Install the software](#install-the-software): [macOS](#macos) · [Windows](#windows) · [Linux](#linux)
4. [Flash the firmware](#flash-the-firmware)
5. [Run it](#run-it)
6. [Calibrate for your arm](#calibrate-for-your-arm)
7. [How it works](#how-it-works)
8. [Serial command reference](#serial-command-reference)
9. [Troubleshooting](#troubleshooting)
10. [Project layout](#project-layout)
11. [Development](#development)
12. [Contributing, conduct, security, license](#contributing-conduct-security-license)

---

## Hardware

| Part | Notes |
|---|---|
| ESP32 dev board | Tested with an ESP32-WROOM-32 DevKit (CP2102 USB chip). A screw-terminal expansion board makes wiring easier. |
| 4 × hobby servos | SG90 / MG90S class (5 V, 50 Hz, 500–2400 µs). |
| 4-DOF desktop arm | Base (turns), shoulder, elbow and a claw that holds the pencil. Any similar 3D-printed kit works. |
| 5 V power supply, ≥ 2 A | **Power the servos from this, not from the ESP32's USB.** Four stalling servos can draw over 2 A. |
| Pencil + paper | A pencil wrapped in a little tape grips better (see [claw force](#safety)). |

### Safety

- **Claw force.** Hobby servos can't sense force: if you command a closed angle smaller than
  the pencil, the servo pushes against it nonstop, heats up and can burn out. The firmware
  therefore **refuses any claw angle tighter than 40°** (`GRIP_MIN`). If 40° doesn't hold
  the pencil, make the pencil thicker with tape. Don't lower the limit.
- **First move.** The first time a servo is powered, it jumps straight to its target,
  because servos can't report where they are. Keep your hands clear when you send the
  first command after a reset.
- **Power.** Connect the 5 V supply's ground to the ESP32's ground. Never feed 5 V into an
  ESP32 GPIO pin.

## Wiring

| Joint | ESP32 GPIO | Direction (as found on the reference arm) |
|---|---|---|
| Base (turns) | **18** | 90° = facing the drawing area |
| Shoulder | **19** | 90° = upright; **lower** angle leans forward |
| Elbow | **21** | **higher** angle bends forward and down |
| Claw | **22** | **lower** angle closes. Never below 40° (enforced). |

Each servo has three wires: signal → its GPIO pin, V+ (red) → 5 V supply +, GND
(brown/black) → 5 V supply −, **and** connect the supply's − to an ESP32 GND pin.

If your arm is assembled differently, a joint may turn the opposite way. Find out with the
[hand-control commands](#move-joints-by-hand) before you run a drawing.

## Install the software

You need three things: **uv** (runs the Python code and installs its dependency,
`pyserial`), **arduino-cli** (compiles and uploads the firmware) and a **USB-serial
driver** if your OS doesn't already have one.

### macOS

```bash
# 1. Homebrew (skip if you already have it): https://brew.sh
brew install uv arduino-cli

# 2. Get the code
git clone https://github.com/tamarindo99/esp32-pencil-arm.git
cd esp32-pencil-arm
```

USB driver: macOS 11+ includes drivers for CP210x and CH34x boards. Plug the board in and
check that a port appears:

```bash
ls /dev/cu.usb*          # e.g. /dev/cu.usbserial-0001
```

### Windows

Run these in **PowerShell** (Windows 10/11):

```powershell
# 1. uv
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# 2. arduino-cli and git
winget install ArduinoSA.CLI
winget install Git.Git

# Close and reopen PowerShell so the new commands are on PATH, then:
git clone https://github.com/tamarindo99/esp32-pencil-arm.git
cd esp32-pencil-arm
```

USB driver: if the board doesn't show up as a COM port in **Device Manager → Ports (COM &
LPT)**, install the driver for the USB chip printed on your board:
- **CP2102 / CP2104**: Silicon Labs "CP210x USB to UART Bridge VCP Drivers"
- **CH340 / CH9102**: WCH "CH341SER" driver

Then:

```powershell
arduino-cli board list   # note the COM port, e.g. COM3
```

### Linux

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
# arduino-cli: https://arduino.github.io/arduino-cli/latest/installation/
curl -fsSL https://raw.githubusercontent.com/arduino/arduino-cli/master/install.sh | sh
sudo usermod -aG dialout "$USER"   # serial port access; log out and back in afterwards
```

### ESP32 board support and servo library (all OSes)

```bash
arduino-cli config init   # skip if you already have a config
arduino-cli config add board_manager.additional_urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli core update-index
arduino-cli core install esp32:esp32      # large download (~1–3 GB); run only ONE install at a time
arduino-cli lib install ESP32Servo
```

Tested with `esp32:esp32` 4.0.0, ESP32Servo 6.0.0 and arduino-cli 1.6.0.

## Flash the firmware

Find your port with `arduino-cli board list`, then (replace the port):

```bash
# macOS / Linux
arduino-cli compile --fqbn esp32:esp32:esp32 firmware/arm_serial
arduino-cli upload  --fqbn esp32:esp32:esp32 -p /dev/cu.usbserial-0001 firmware/arm_serial
```

```powershell
# Windows
arduino-cli compile --fqbn esp32:esp32:esp32 firmware/arm_serial
arduino-cli upload  --fqbn esp32:esp32:esp32 -p COM3 firmware/arm_serial
```

`esp32:esp32:esp32` is the generic "ESP32 Dev Module". If your board is different, run
`arduino-cli board listall esp32` to find its name. If uploading hangs at
`Connecting...`, hold the board's **BOOT** button until writing starts.

> Stop `arm.py serve` before uploading: only one program can use the port at a time.

## Run it

You need **two terminals**, both in the project folder.

**Terminal 1: start the server.** It holds the serial port open so the board doesn't
reset between commands:

```bash
uv run arm.py serve                  # auto-detects the ESP32 port
uv run arm.py serve --port COM3      # or name the port (Windows)
uv run arm.py serve --port /dev/cu.usbserial-0001   # (macOS)
```

The first run installs `pyserial` automatically. Wait for
`serving <port> on 127.0.0.1:47265`.

**Terminal 2: draw:**

```bash
uv run draw.py --dry     # preview only: prints the plan and joint ranges, doesn't move
uv run draw.py           # stands up, draws the line, then the circle, then parks upright
```

A run takes about 30 seconds (most of it uploading the path; the drawing itself is about
10 s): a 3 cm straight line pointing away from the base, then a circle 3 cm across beside
it, both 7.6–11 cm from the base. Options: `--speed` (pencil speed in cm/s, default 3),
`--slack` (servo play compensated, degrees, default 0.75), `--press` (how far below the
paper the pencil aims, cm, default 0.2).

### Move joints by hand

With the server running:

```bash
uv run arm.py "P"                             # current angles ("(off)" = not powered yet)
uv run arm.py "M 18:90 19:90 21:90"           # stand upright
uv run arm.py "V 25" "M 19:80" "sleep 1" "M 19:90"   # slower, lean shoulder 10° forward, then back
uv run arm.py "M 22:110"                      # open the claw (put the pencil in)
uv run arm.py "M 22:45"                       # close it (40 is the tightest allowed)
uv run arm.py "D"                             # power everything off (the arm goes limp!)
```

## Calibrate for your arm

`draw.py` needs to know the arm's shape. The defaults (`--H 7.5 --L1 6 --L2 13.5 --touch
55 165`) are the reference arm's measured dimensions. Wrong lengths put the drawing in the
wrong place and distort the circle, so measure yours:

1. **Find a touching pose.** Put the pencil in the claw. With the base at 90, lower the
   arm in small steps until the tip just touches the paper:
   ```bash
   uv run arm.py "M 18:90 19:75 21:145"
   uv run arm.py "M 19:65 21:155"
   uv run arm.py "M 19:55 21:165"     # ...until it just touches
   ```
   Note the shoulder and elbow angles: that's `--touch SHOULDER ELBOW`.
2. **Measure, in cm:**
   - `--H`: height of the shoulder pivot screw above the paper (shoulder-to-base-top plus
     the base's own height)
   - `--L1`: shoulder pivot screw → elbow pivot screw
   - `--L2`: elbow pivot screw → **pencil tip** (not the claw tip), in a straight line
3. **Preview, then draw:**
   ```bash
   uv run draw.py --H 7.5 --L1 6 --L2 14 --touch 55 165 --dry
   uv run draw.py --H 7.5 --L1 6 --L2 14 --touch 55 165
   ```
4. **Fine-tune from the result:**

   | What you see | Change |
   |---|---|
   | Circle wider side-to-side than front-to-back | lower `--kbase` (e.g. 0.95) |
   | Circle narrower side-to-side | raise `--kbase` (e.g. 1.05) |
   | Line/circle faint or broken at the far end (away from the base) | `--L2` is too short: increase by 0.3–0.5 |
   | Pencil digs in or arm strains at the far end | `--L2` is too long: reduce by 0.3–0.5 |
   | Faint everywhere | raise `--press` (e.g. 0.3), or use a touch pose 1–2° further down (`--touch 54 167`) |
   | Pencil chatters / drags | lower `--press` (e.g. 0.15) |
   | Circle has flat sides, square-ish | raise `--slack` by 0.25 |
   | Little hooks where the circle turns | lower `--slack` by 0.25 |
   | `servo out of range` / `unreachable` | measurements don't fit the touch pose; re-measure |

## How it works

**Inverse kinematics.** From the side, the shoulder and elbow form a two-link arm: the
shoulder leans `a1 = 90 − shoulder°` from vertical, and the elbow bends
`b = elbow° − E0` relative to the upper arm. The pencil tip ends up at

```
reach  = L1·sin(a1) + L2·sin(a1 + b)
height = H + L1·cos(a1) + L2·cos(a1 + b)
```

`draw.py` solves this in reverse with the law of cosines, keeping the solution where the
elbow bends forward. The unknown `E0` (where the elbow servo's zero sits, including the
angle the pencil makes in the claw) is solved from the pose you saw touching the paper.
From above, the base angle is `90 + kbase·atan2(y, x)`.

**Accuracy measures:**
- **Straight line by construction.** The line points straight away from the base, so the
  base servo never moves while it's drawn. From above it can't curve, whatever errors the
  measurements have. It's drawn inward, toward the base: the run-up happens out beyond
  its far end, where the arm has room, and at the near end the pencil only needs to lift
  4 mm straight up. That's what lets the drawing sit close to the base, where the elbow is
  nearly fully folded. The circle starts on its far side for the same reason.
- **One smooth trajectory.** The whole drawing is sampled every 20 ms (the servo's own
  update rate), uploaded to the ESP32 and played back by its clock. There's no
  stop-start between points and no USB timing jitter.
- **Minimum-jerk timing.** Every segment starts and ends with zero velocity and zero
  acceleration, so the arm doesn't wobble. The firmware's own moves (`M`: standing up,
  the glide to the start, parking) use the same ease-in/ease-out profile, updated every
  20 ms with fractional angles.
- **Not too slow.** An SG90 ignores changes smaller than its dead band (about 5–10 µs of
  pulse width, roughly 0.5–1°). Drawn slowly (1.2 cm/s), each joint creeps only 1–2 µs per
  sample, so it sticks and then jumps. The shoulder and elbow jump at different moments,
  which makes the pencil bob up and down. At the default 3 cm/s the servos keep turning
  smoothly. Speed changes only the timing, never the shape.
- **Backlash handling.** Each stroke begins in the air, already moving in the drawing
  direction, so the slack in the servo gears is taken up before the pencil lands. The
  circle overlaps its start by 20° so it closes cleanly.
- **Slack compensation.** Around a circle every joint reverses direction, and an SG90
  then stalls until its gear play and dead band are used up, which gives flat sides and
  a square-ish circle. Each joint is commanded `slack/2` further in its direction of
  travel, and the offset swings over 60 ms at each reversal. Too much gives little hooks.
  0 gave flat sides and 1.5° gave hooks on the reference arm; 0.75° drew a round circle.
- **Light constant pressure.** The pencil aims 0.2 cm below the paper; the arm's
  flexibility turns that into steady contact. At 0.4 cm the friction made the pencil
  stick and slip (chatter).

**Limits.** SG90 servos have about 1° of slack and dead zone, which is roughly 2 mm at the
pencil tip. That sets the floor on precision: expect "clearly a circle", not
compass-perfect.

## Serial command reference

115200 baud, one command per line. Each command is answered with one line, `OK …` or
`ERR …`, once the motion has finished.

| Command | Meaning |
|---|---|
| `M <pin>:<deg> …` | Move the listed servos together, smoothly (e.g. `M 19:80 21:120`) |
| `V <ms>` | Speed for `M`: milliseconds per degree of the biggest move (default 15) |
| `D [pin]` | Power off one servo, or all of them |
| `P` | Report angles (`(off)` = not powered) |
| `B` | Clear the trajectory buffer |
| `A <i> <base> <shoulder> <elbow>` | Set trajectory sample `i` (0 ≤ `i` ≤ current count, max 6000); the count becomes `i+1`. Sending the same line again is harmless, so a sample whose reply got lost can just be resent. |
| `R <ms>` | Glide to the first sample, then play all samples `<ms>` apart |

You can use any serial terminal (Arduino IDE Serial Monitor, PuTTY, `screen`) instead of
`arm.py`. Just remember that opening the port usually resets the board.

## Troubleshooting

| Problem | Fix |
|---|---|
| `No ESP32-looking serial port found` | Check the USB cable (some cables only carry power), install the [driver](#windows), or pass `--port`. |
| `Board ... is not answering` | Flash `firmware/arm_serial`. Close any other program using the port (Arduino IDE Serial Monitor, another `arm.py serve`). |
| `Arm server isn't running` | Start `uv run arm.py serve` in another terminal. |
| `Can't listen on 127.0.0.1:47265` | Another server is already running. Stop it, or set `ARM_TCP_PORT=47300` for both terminals. |
| Upload fails: port busy / `Resource busy` | Stop `arm.py serve` first. |
| Upload hangs at `Connecting....` | Hold **BOOT** on the board until writing starts. |
| Arm goes limp after a while | The ESP32 reset: USB unplugged, or a servo stall drew too much current. Use a separate 5 V supply and share ground. |
| Server prints `reopening the serial port` | Normal during a drawing: any `M`/`R` that's silent for 3 s gets a fresh port handle and a queued `P`, which the board answers once the move is done. Seen on macOS with the CP2102: during or just after servo motion, the open port sometimes stops delivering the board's replies while commands still get through. Reopening fixes it without resetting the board, and `draw.py` resends anything safe to resend (never `R`). If it happens on quick commands a lot, keep the servo wiring away from the USB cable and plug the board straight into the computer, not through a hub. |
| Pencil chatters or bobs up and down while drawing | Servo dead band at low speed. Keep `--speed` at 3 or more. |
| Compile error `xtensa_config.h: No such file` | The ESP32 core install is incomplete (often from two installs at once). Run `arduino-cli core uninstall esp32:esp32` then install again. |
| Claw servo gets hot | It's squeezing too hard. Open it (`M 22:110`) and use a thicker pencil; don't go below 40°. |

## Project layout

```
.
├── arm.py                  serial server + command-line client
├── draw.py                 inverse kinematics + line/circle trajectory
├── firmware/
│   ├── arm_serial/         main ESP32 firmware (4 servos, trajectory playback)
│   └── servo_test/         single-servo sweep on GPIO 13, for checking one servo
├── tests/                  hardware-free tests of the drawing math
├── pyproject.toml          Python project (uv), ruff + pytest config
└── .github/                CI, issue and PR templates
```

## Development

```bash
uv run --group dev pytest           # math tests, no hardware needed
uv run --group dev ruff check .     # lint
uv run --group dev ruff format .    # format
arduino-cli compile --fqbn esp32:esp32:esp32 firmware/arm_serial
```

CI runs the tests on macOS, Windows and Linux and compiles both sketches on every push and
pull request.

**What has been tested on real hardware:** macOS (Apple Silicon) with an ESP32-WROOM-32
(CP2102) and SG90 servos. The Windows and Linux steps use the same tools and are checked
by CI for the Python side, but haven't been tried with a physical arm yet. Reports are
welcome.

## Contributing, conduct, security, license

- How to contribute: [CONTRIBUTING.md](CONTRIBUTING.md)
- Community standards: [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
- Reporting a security problem: [SECURITY.md](SECURITY.md)
- Changes between versions: [CHANGELOG.md](CHANGELOG.md)
- License: [MIT](LICENSE)
