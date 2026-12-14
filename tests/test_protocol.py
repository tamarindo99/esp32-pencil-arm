"""The server only forwards lines that match the firmware's grammar."""

import math

import pytest

import arm
from arm import exchange, is_valid_command
from draw import DT, Arm, build, upload


@pytest.mark.parametrize(
    "cmd",
    [
        "P",
        "B",
        "D",
        "D 22",
        "V 20",
        "R 20",
        "M 18:90",
        "M 18:90 19:55.5 21:167",
        "A 0 90.00 55.12 165.40",
        "A 1144 90 55 165",
    ],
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
        "A 90.00 55.12 165.40",
        "A 1.5 90 55 165",
        "V twenty",
        "P extra",
        "",
    ],
)
def test_rejects_anything_else(line):
    assert not is_valid_command(line)


def test_everything_draw_py_sends_is_valid():
    arm = Arm(7.5, 6, 13.5, 1.0)
    sent = []
    upload(
        lambda c: sent.append(c) or ("OK cleared" if c == "B" else f"OK {len(sent) - 1}"),
        [arm.angles(*p) for p in build(arm)],
    )
    assert len(sent) == len(build(arm)) + 1
    for cmd in sent:
        assert is_valid_command(cmd)
    for cmd in ["V 20", "M 18:90 19:90 21:90", "B", "V 25", f"R {int(DT * 1000)}"]:
        assert is_valid_command(cmd)
    assert math.isclose(DT, 0.02)


class FlakyBoard:
    """Mimics arm_serial's B/A handling; drops the given exchange numbers either on the way
    in (command never arrives) or on the way out (command runs, reply is lost)."""

    def __init__(self, lose_cmd=(), lose_reply=()):
        self.traj, self.n = [], 0
        self.lose_cmd, self.lose_reply = set(lose_cmd), set(lose_reply)

    def exchange(self, cmd):
        self.n += 1
        if self.n in self.lose_cmd:
            return "ERR timeout"
        if cmd == "B":
            self.traj.clear()
            reply = "OK cleared"
        else:
            _, i, *v = cmd.split()
            i = int(i)
            assert i <= len(self.traj), "firmware would answer ERR bad index"
            del self.traj[i:]
            self.traj.append(tuple(float(x) for x in v))
            reply = f"OK {len(self.traj)}"
        return "ERR timeout" if self.n in self.lose_reply else reply


@pytest.mark.parametrize(
    "lost",
    [{}, {"lose_cmd": [5, 300]}, {"lose_reply": [5, 300]}, {"lose_cmd": [9], "lose_reply": [10, 11, 746]}],
)
def test_upload_survives_lost_lines_without_duplicates_or_gaps(lost):
    arm = Arm(7.5, 6, 13.5, 1.0)
    samples = [arm.angles(*p) for p in build(arm)]
    board = FlakyBoard(**lost)
    upload(board.exchange, samples)
    assert board.traj == [tuple(round(v, 2) for v in s) for s in samples]


def test_upload_gives_up_on_a_dead_link():
    board = FlakyBoard(lose_cmd=range(2, 10_000))
    with pytest.raises(SystemExit):
        upload(board.exchange, [(90, 90, 90)] * 3)


class FakePort:
    """A serial handle on a fake board. A 'deaf' handle delivers nothing the board sends,
    which is what the real CP2102 port does after a stall."""

    def __init__(self, board, deaf=False):
        self.board, self.deaf, self.rx, self.closed = board, deaf, [], False
        board.port = self

    def reset_input_buffer(self):
        self.rx.clear()

    def write(self, data):
        for line in data.decode().splitlines():
            for reply in self.board.handle(line):
                if not self.deaf:
                    self.rx.append(reply.encode() + b"\n")

    def readline(self):
        return self.rx.pop(0) if self.rx else b""

    def close(self):
        self.closed = True


class MovingBoard:
    angles = "OK 18:90 19:90 21:90 22:90(off)"

    def __init__(self, move_reply_survives_reopen=False):
        self.survives, self.pending, self.port = move_reply_survives_reopen, None, None

    def handle(self, line):
        if line[0] in "MR":  # the move's reply is sent once it finishes; a stalled port loses it
            self.pending = self.angles
            return [self.angles]
        if line == "P":
            return ([self.pending] if self.survives and self.pending else []) + [self.angles]
        return ["OK speed 20 ms/deg"]


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(arm, "QUICK_TIMEOUT", 0.05)
    monkeypatch.setattr(arm, "PROBE_AFTER", 0.05)
    monkeypatch.setattr(arm, "MOVE_TIMEOUT", 0.2)


def reopener(board):
    def reopen(old):
        old.close()
        return FakePort(board)

    return reopen


def test_healthy_port_is_kept(fast):
    board = MovingBoard()
    s = FakePort(board)
    assert exchange(s, "M 18:90", reopener(board)) == (MovingBoard.angles, s)
    assert exchange(s, "V 20", reopener(board)) == ("OK speed 20 ms/deg", s)


@pytest.mark.parametrize("survives", [False, True])
def test_move_reply_lost_on_a_deaf_port_is_recovered_with_a_probe(fast, survives):
    board = MovingBoard(move_reply_survives_reopen=survives)
    deaf = FakePort(board, deaf=True)
    reply, s = exchange(deaf, "R 20", reopener(board))
    assert reply == MovingBoard.angles
    assert deaf.closed and s is not deaf and not s.deaf
    assert s.rx == []  # a second OK (move reply + probe answer) must not be left behind


def test_quick_command_on_a_deaf_port_times_out_and_gets_a_fresh_port(fast):
    board = MovingBoard()
    deaf = FakePort(board, deaf=True)
    reply, s = exchange(deaf, "V 20", reopener(board))
    assert reply == "ERR timeout" and deaf.closed and not s.deaf
    assert exchange(s, "V 20", reopener(board)) == ("OK speed 20 ms/deg", s)
