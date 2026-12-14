# Contributing

Thanks for helping! Bug reports, photos of drawings, calibration values for other arms,
Windows/Linux test reports and code changes are all welcome.

By taking part you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Reporting a problem

Open an [issue](https://github.com/tamarindo99/esp32-pencil-arm/issues/new/choose) and
include:

- your OS, board (and its USB chip: CP2102, CH340, …), and servo model
- the exact command you ran and its full output
- for drawing problems: a photo of the result with a ruler beside it, and the `draw.py`
  flags you used. A photo shows what went wrong much better than a description.

## Making a change

1. Fork the repo and create a branch: `git checkout -b fix-claw-limit`.
2. Set up (see the [README](README.md#install-the-software) for installing `uv` and
   `arduino-cli`):
   ```bash
   uv sync --group dev
   ```
3. Make your change. Keep it focused: one fix or feature per pull request.
4. Check it:
   ```bash
   uv run --group dev ruff format .
   uv run --group dev ruff check .
   uv run --group dev pytest
   arduino-cli compile --fqbn esp32:esp32:esp32 firmware/arm_serial
   ```
5. If you touched the drawing math (`draw.py`), add or update a test in `tests/`.
   The tests run without hardware, using forward kinematics as the reference.
6. If you changed behaviour, update the README and add a line under **Unreleased** in
   [CHANGELOG.md](CHANGELOG.md).
7. Open a pull request and fill in the template. Say what you tested on real hardware
   and what you didn't.

## Ground rules for the code

- **Don't remove safety limits** (claw `GRIP_MIN`, the servo range checks) without
  discussing it in an issue first. They exist because hardware got hurt.
- **Firmware commands stay line-based text** answered by exactly one `OK …`/`ERR …`
  line. `arm.py` relies on that.
- **Python stays cross-platform**: no hard-coded serial port names, no shell-specific
  calls.
- Prefer extending an existing helper over adding a second way of doing the same thing.

## Sharing calibration for a different arm

If you got a different arm kit drawing well, open an issue titled
`Calibration: <kit name>` with your `--H --L1 --L2 --kbase --touch` values, servo
directions, and a photo. We'll collect them in the README.
