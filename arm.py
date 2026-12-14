"""Talk to the arm_serial firmware over USB serial.

Opening a USB serial port resets most ESP32 boards (DTR/RTS are wired to EN/BOOT), which
cuts servo PWM and drops the arm. So one long-lived *server* holds the port open and
everything else talks to it over a localhost TCP socket:

    uv run arm.py serve                    # terminal 1: keep it running
    uv run arm.py "P"                      # terminal 2: query angles
    uv run arm.py "M 19:80 21:120" "sleep 1" "M 19:90 21:90"

Options for `serve`:  --port COM5 | /dev/cu.usbserial-0001   (default: auto-detect)
Environment:          ARM_SERIAL_PORT  overrides auto-detect
                      ARM_TCP_PORT     localhost port for the server (default 47265)

Pins: 18 base, 19 shoulder, 21 elbow, 22 claw.
"""

from __future__ import annotations

import os
import re
import socket
import sys
import time

BAUD = 115200

# Exactly the firmware's command grammar. The server drops a connection on the first line
# that doesn't match, so a web page can't drive the arm by POSTing to 127.0.0.1 (an HTTP
# request's first line, e.g. "POST / HTTP/1.1", never matches, so its body is never read).
_NUM = r"\d{1,3}(?:\.\d+)?"
VALID_CMD = re.compile(
    rf"^(?:M(?: \d{{1,2}}:{_NUM})+|V \d{{1,3}}|D(?: \d{{1,2}})?|P|B"
    rf"|A \d{{1,4}} {_NUM} {_NUM} {_NUM}|R \d{{1,3}})$"
)


def is_valid_command(cmd: str) -> bool:
    return bool(VALID_CMD.match(cmd))


QUICK_TIMEOUT = 2.0  # s; A, B, D, P, V are answered within milliseconds
PROBE_AFTER = 3.0  # s of silence during an M or R before checking the port still receives
MOVE_TIMEOUT = 600.0  # s; the longest possible R (6000 samples x 100 ms) fits easily


ADDR = ("127.0.0.1", int(os.environ.get("ARM_TCP_PORT", "47265")))

# USB-to-serial chips found on ESP32 dev boards: CP210x, CH340/CH9102, FTDI, ESP32-S2/S3 native.
KNOWN_VIDS = {0x10C4, 0x1A86, 0x0403, 0x303A}


def find_port() -> str:
    """Pick the ESP32's serial port on macOS, Windows or Linux."""
    if os.environ.get("ARM_SERIAL_PORT"):
        return os.environ["ARM_SERIAL_PORT"]
    from serial.tools import list_ports

    ports = list(list_ports.comports())
    matches = [p.device for p in ports if p.vid in KNOWN_VIDS]
    if sys.platform == "darwin":
        # macOS lists each device twice (tty.* and cu.*); cu.* is the one to open.
        matches = [m for m in matches if "/cu." in m] or matches
    if len(matches) == 1:
        return matches[0]
    listing = "\n  ".join(f"{p.device}  ({p.description})" for p in ports) or "(none)"
    why = "No ESP32-looking serial port found" if not matches else f"Several candidates: {matches}"
    sys.exit(f"{why}. Pass --port or set ARM_SERIAL_PORT. Ports seen:\n  {listing}")


def _read_reply(s, timeout: float) -> str:
    """Read lines until one starts with OK/ERR. Accumulates partial lines: readline()
    returns early on its own timeout, and a reply split across two reads would be lost."""
    end = time.time() + timeout
    buf = b""
    while time.time() < end:
        buf += s.readline()
        if not buf.endswith(b"\n"):
            continue
        line = buf.decode(errors="replace").strip()
        buf = b""
        if line.startswith(("OK", "ERR")):
            return line
    return "ERR timeout"


def _open_board(port: str):
    import serial

    s = serial.Serial(port, BAUD, timeout=0.2)
    # The board may be rebooting because we just opened the port. Don't accept clients
    # until it actually answers a command.
    for _ in range(10):
        s.write(b"P\n")
        if _read_reply(s, 1.0).startswith("OK"):
            s.reset_input_buffer()
            return s
    sys.exit(f"Board on {port} is not answering. Is arm_serial flashed? Is the port in use?")


def exchange(s, cmd: str, reopen):
    """Send one command and return (reply, serial handle to use from now on).

    On macOS with a CP2102, servo motion sometimes leaves the open port deaf: the board
    still receives and executes commands, but its replies never arrive, until the port is
    reopened (which doesn't reset the board: the servos stay powered). So:
    - a quick command with no reply within QUICK_TIMEOUT returns "ERR timeout" on a fresh
      handle; the client resends it (every command but R is safe to resend);
    - an M or R that's silent for PROBE_AFTER gets a fresh handle and a queued P. The board
      reads that P only once the move has finished, and answers with the same
      "OK <angles>" line the move would have sent, so a lost move reply is recovered.
    """
    # Drop anything left over from an earlier command whose reply came too late, so it
    # can't be taken as the answer to this one.
    s.reset_input_buffer()
    s.write((cmd + "\n").encode())
    if cmd[0] not in "MR":
        reply = _read_reply(s, QUICK_TIMEOUT)
        if reply == "ERR timeout":
            s = reopen(s)
        return reply, s
    reply = _read_reply(s, PROBE_AFTER)
    if reply != "ERR timeout":
        return reply, s
    s = reopen(s)
    s.write(b"P\n")
    reply = _read_reply(s, MOVE_TIMEOUT)
    # If the move's own reply got through after all, the P's answer follows immediately.
    _read_reply(s, 0.3)
    if reply == "ERR timeout":
        s = reopen(s)
    return reply, s


def serve(port: str | None = None) -> None:
    import serial

    def reopen(old):
        print("reopening the serial port", flush=True)
        old.close()
        return serial.Serial(port, BAUD, timeout=0.2)

    port = port or find_port()
    s = _open_board(port)

    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind(ADDR)
    except OSError as e:
        sys.exit(f"Can't listen on {ADDR[0]}:{ADDR[1]} ({e}). Another server running? Set ARM_TCP_PORT.")
    srv.listen(1)
    print(f"serving {port} on {ADDR[0]}:{ADDR[1]}  (Ctrl+C to stop)", flush=True)
    while True:
        conn, _ = srv.accept()
        with conn, conn.makefile("rw") as f:
            for cmd in f:
                cmd = cmd.strip()
                if not cmd:
                    continue
                if not is_valid_command(cmd):
                    print(f"rejected {cmd[:60]!r}; closing connection", flush=True)
                    f.write("ERR invalid command\n")
                    f.flush()
                    break
                reply, s = exchange(s, cmd, reopen)
                print(f"{cmd} -> {reply}", flush=True)
                f.write(reply + "\n")
                f.flush()


def connect():
    try:
        return socket.create_connection(ADDR, timeout=180)
    except ConnectionRefusedError:
        sys.exit("Arm server isn't running. Start it first:  uv run arm.py serve")


def run(cmds: list[str]) -> None:
    with connect() as c, c.makefile("rw") as f:
        for cmd in cmds:
            if cmd.startswith("sleep "):
                time.sleep(float(cmd.split()[1]))
                continue
            f.write(cmd + "\n")
            f.flush()
            print(f"> {cmd}  ->  {f.readline().strip()}")


def main() -> None:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
    elif args[0] == "serve":
        port = args[args.index("--port") + 1] if "--port" in args else None
        serve(port)
    else:
        run(args)


if __name__ == "__main__":
    main()
