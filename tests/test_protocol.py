"""The server only forwards lines that match the firmware's grammar."""

import math

import pytest

from arm import is_valid_command
from draw import DT, Arm, build


@pytest.mark.parametrize(
    "cmd",
    ["P", "B", "D", "D 22", "V 20", "R 20", "M 18:90", "M 18:90 19:55.5 21:167", "A 90.00 55.12 165.40"],
)
def test_accepts_firmware_commands(cmd):
    assert is_valid_command(cmd)


@pytest.mark.parametrize(
    "line",
    [
        "POST / HTTP/1.1",
        "GET / HTTP/1.1",
        "Host: 127.0.0.1:47265",
        "Content-Type: text/plain",
        "M",
        "M 18:90;D",
        "M 18:-5",
        "A 1 2",
        "V twenty",
        "P extra",
        "",
    ],
)
def test_rejects_anything_else(line):
    assert not is_valid_command(line)


def test_everything_draw_py_sends_is_valid():
    arm = Arm(7, 10, 16, 1.0)
    for p in build(arm):
        assert is_valid_command("A {:.2f} {:.2f} {:.2f}".format(*arm.angles(*p)))
    for cmd in ["V 20", "M 18:90 19:90 21:90", "B", "V 25", f"R {int(DT * 1000)}"]:
        assert is_valid_command(cmd)
    assert math.isclose(DT, 0.02)
