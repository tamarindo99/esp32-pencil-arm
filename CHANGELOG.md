# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed
- **Firmware protocol:** `A` now takes a slot index (`A <i> <base> <shoulder> <elbow>`), so a
  resent sample replaces slot `i` instead of adding a duplicate. Reflash `arm_serial`; the
  old 3-number form is rejected.
- `M` moves (standing up, the glide to the first sample, parking) ease in and out with a
  minimum-jerk profile at 20 ms frames, instead of 1° steps at constant speed.
- Default drawing speed raised from 1.2 to 3 cm/s, which stops the up-and-down jitter
  caused by the SG90 dead band. New `draw.py --speed` option.
- Default arm dimensions are now the reference arm's measured ones (`--H 7.5 --L1 6
  --L2 13.5`; previously 7 / 10 / 16, which put every pose in the wrong place).
- The drawing sits much closer to the base (7.6–11 cm): a 3 cm line drawn inward and a
  3 cm circle started on its far side, so the run-ups happen where the arm has room.
- Slack (backlash/dead-band) compensation at joint reversals, `--slack` (default 0.75°):
  the circle no longer comes out square-ish.
- Lighter pencil pressure, `--press` (default 0.2 cm, was 0.4): less stick-slip chatter.

### Fixed
- A single serial reply lost on the USB link no longer aborts a drawing after a 120 s wait.
  The server allows 2 s for commands that don't move the arm, clears stale input before
  each command, and reopens the port when a reply doesn't arrive. A move (`M`/`R`) that's
  silent for 3 s gets a fresh handle and a queued `P`, which the board answers once the move
  has finished, so a lost move reply is recovered too. `draw.py` resends samples and other
  safe commands (never `R`) until the board confirms them.

## [0.1.0] - 2026-12-13

### Added
- `arm_serial` ESP32 firmware: text command protocol over USB serial, smooth
  interpolated moves, per-servo power off, trajectory buffer with fixed-rate playback.
- Claw grip limit (`GRIP_MIN` = 40°): servos can't sense force, so the claw can't be
  commanded tight enough to stall and overheat.
- `arm.py`: serial server that keeps the board from resetting between commands,
  auto-detects the serial port on macOS, Windows and Linux, and works as a command-line
  client. It only forwards lines that match the firmware's command grammar and drops the
  connection otherwise, so a web page can't drive the arm through the browser.
- `draw.py`: inverse kinematics, a radial straight line and a circle in one continuous
  run with minimum-jerk timing and backlash-aware lead-ins; calibration flags.
- Hardware-free tests of the drawing math; CI on macOS, Windows and Linux plus firmware
  compilation.

[Unreleased]: https://github.com/tamarindo99/esp32-pencil-arm/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/tamarindo99/esp32-pencil-arm/releases/tag/v0.1.0
