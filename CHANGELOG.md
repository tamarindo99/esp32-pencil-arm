# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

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
