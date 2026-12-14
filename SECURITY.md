# Security Policy

## Supported versions

Only the latest commit on `main` gets fixes.

## What counts as a security issue here

This project runs on your own computer and an ESP32 on USB. The parts that matter:

- `arm.py serve` listens on **127.0.0.1 only** (port 47265 by default) with no
  authentication. Any program on the same computer can send it commands and move the
  arm. Anything that would expose it beyond localhost, or let a remote party drive the
  arm, is a security issue.
- Firmware input handling: a serial command that crashes the ESP32, overflows a buffer,
  or gets around a safety limit (such as the claw's `GRIP_MIN`).

## Reporting

Please **don't open a public issue** for security problems. Report privately through
GitHub: go to the repository's **Security** tab and choose **Report a vulnerability**
(<https://github.com/tamarindo99/esp32-pencil-arm/security/advisories/new>). Only you and
the maintainers can see the report.

Include what you found, how to reproduce it, and what it lets someone do. You should get
a reply within 7 days. Once a fix is ready, you'll be credited in the release notes
unless you'd rather not be.
