"""Draw a straight line and a circle in one continuous run (needs `uv run arm.py serve` running).

The whole drawing is sampled as one time-parameterised trajectory (every DT ms), uploaded
to the ESP32, and played back at a fixed rate -> smooth motion, no stop/start per point.

Geometry (side view, cm): shoulder pivot H above the drawing surface, on the base axis.
L1 = shoulder pivot -> elbow pivot, L2 = elbow pivot -> pencil tip (straight line).
Servo conventions (found by testing):
  base     (18): 90 = facing the drawing area;  angle = 90 + KBASE * azimuth
  shoulder (19): 90 = straight up, LOWER leans forward   -> lean a1 = 90 - s
  elbow    (21): HIGHER bends forward/down               -> bend  b  = e - E0
  claw     (22): never touched (firmware clamps it to >= 40 to cap grip force)
E0 is solved from a pose seen touching the surface (shoulder 55, elbow 165).

Accuracy design:
  * Line is RADIAL (base fixed): straight in plan view by construction, independent of
    any geometry error. Only pen pressure depends on the model.
  * Every stroke starts with an in-air lead-in moving in the drawing direction, so gear
    backlash is taken up before the pencil lands; the circle overlaps its start by 20 deg.
  * Each segment uses a quintic (minimum-jerk) time profile: zero velocity and
    acceleration at both ends.

Usage:  uv run draw.py [--H 7.5 --L1 6 --L2 13.5 --kbase 1.0 --touch 55 165]
                       [--speed 3 --slack 0.75 --press 0.2 --dry]
"""

import argparse
import math
import sys

from arm import connect

TOUCH_S, TOUCH_E = 55.0, 165.0  # observed: pencil just touching the surface
DT = 0.020  # s between samples (servo PWM period is 20 ms)
PRESS = 0.2  # cm below the surface (default for --press); more drags and chatters
LINE_LEN = 3.0  # cm
CIRCLE_D = 3.0  # cm diameter
NEAR_LIFT = 0.4  # cm the pencil is lifted at the line's near end, close to the base
LIFT = 1.5  # cm above the surface for travel
SLACK = 0.75  # degrees of servo play compensated (default for --slack)
V_DRAW = 3.0  # cm/s mean drawing speed (default for --speed); slower makes SG90s stick-slip
V_TRAVEL = 3.0  # cm/s mean travel speed


def min_jerk(u):
    return u * u * u * (10 - 15 * u + 6 * u * u)


class Arm:
    def __init__(self, H, L1, L2, kbase, touch=(TOUCH_S, TOUCH_E)):
        self.H, self.L1, self.L2, self.kbase = H, L1, L2, kbase
        touch_s, touch_e = touch
        a1 = math.radians(90 - touch_s)
        c = -(H + L1 * math.cos(a1)) / L2
        if not -1 <= c <= 1:
            sys.exit(f"geometry can't reach the surface at the touch pose (cos={c:.2f})")
        b = math.acos(c) - a1
        self.E0 = touch_e - math.degrees(b)
        self.touch_reach = L1 * math.sin(a1) + L2 * math.sin(a1 + b)

    def min_reach(self, z, margin_deg=3.0):
        """Smallest forward reach (cm) at height z keeping every servo margin_deg inside 0..180."""
        r = 0.0
        while r < self.L1 + self.L2:
            try:
                if all(margin_deg <= v <= 180 - margin_deg for v in self.angles(r, 0, z)):
                    return r
            except ValueError:
                pass
            r += 0.05
        sys.exit(f"no reachable point at height {z} cm with this geometry")

    def angles(self, x, y, z):
        """Tip at x forward, y sideways, z height (cm) -> (base, shoulder, elbow) degrees."""
        r, dz = math.hypot(x, y), z - self.H
        d = math.hypot(r, dz)
        L1, L2 = self.L1, self.L2
        cb = (d * d - L1 * L1 - L2 * L2) / (2 * L1 * L2)
        if not -1 <= cb <= 1:
            raise ValueError(f"unreachable point ({x:.1f},{y:.1f},{z:.1f})")
        b = math.acos(cb)
        a1 = math.atan2(r, dz) - math.atan2(L2 * math.sin(b), L1 + L2 * math.cos(b))
        out = (
            90 + self.kbase * math.degrees(math.atan2(y, x)),
            90 - math.degrees(a1),
            self.E0 + math.degrees(b),
        )
        if not all(0 <= v <= 180 for v in out):
            raise ValueError(f"servo out of range {out} at ({x:.1f},{y:.1f},{z:.1f})")
        return out


class Path:
    def __init__(self, start):
        self.pts = [start]

    def _seg(self, f, length, v):
        n = max(2, math.ceil(length / v / DT))
        self.pts += [f(min_jerk(i / n)) for i in range(1, n + 1)]

    def line_to(self, p, v):
        a = self.pts[-1]
        self._seg(lambda u: tuple(a[k] + (p[k] - a[k]) * u for k in range(3)), math.dist(a, p), v)

    def arc(self, cx, cy, R, th0, sweep, z, v):
        self._seg(
            lambda u: (cx + R * math.cos(th0 + sweep * u), cy + R * math.sin(th0 + sweep * u), z),
            abs(sweep) * R,
            v,
        )

    def dwell(self, s):
        self.pts += [self.pts[-1]] * int(s / DT)


def layout(arm):
    """Where the shapes go (cm): (x_near, x_far, cx, cy, R).

    As close to the base as the arm allows. The limit is the elbow folding (~180 deg): the
    nearer the pencil, the less it can be lifted. The radial line ends at x_near, the closest
    point where the pencil can still be lifted NEAR_LIFT straight up. The circle sits beside
    the line, its nearest point 0.4 cm further out than the line's near end.
    """
    x_near = arm.min_reach(NEAR_LIFT) + 0.1
    R, cy = CIRCLE_D / 2, CIRCLE_D / 2 + 2.0  # 2 cm gap between the circle and the line
    cx = math.sqrt((x_near + R + 0.4) ** 2 - cy * cy)
    return x_near, x_near + LINE_LEN, cx, cy, R


def build(arm, v_draw=V_DRAW, press=PRESS):
    lead = 0.8  # cm of in-air lead-in along the drawing direction
    x_near, x_far, cx, cy, R = layout(arm)

    # Radial line (y = 0, base never turns), drawn INWARD: the run-up is out beyond the far
    # end, where there's room to approach from the air, and the pencil lands moving inward.
    p = Path((x_far + lead, 0.0, LIFT))
    p.line_to((x_far, 0.0, -press), V_TRAVEL / 2)
    p.dwell(0.15)
    p.line_to((x_near, 0.0, -press), v_draw)
    p.dwell(0.15)
    p.line_to((x_near, 0.0, NEAR_LIFT), V_TRAVEL / 2)  # straight up: no room to lift higher here

    # Circle: CCW from th0 = 0, its side farthest from the base, where the arm has room to
    # approach from the air (near the base it can barely lift). Tangent there is +y.
    th0 = 0.0
    sx, sy = cx + R * math.cos(th0), cy + R * math.sin(th0)
    p.line_to((sx, sy - lead, LIFT), V_TRAVEL)  # in-air, behind the start point
    p.line_to((sx, sy, -press), V_TRAVEL / 2)  # land moving along the tangent
    p.dwell(0.15)
    overlap = math.radians(20)
    p.arc(cx, cy, R, th0, 2 * math.pi + overlap, -press, v_draw)
    th1 = th0 + 2 * math.pi + overlap
    ex, ey = cx + R * math.cos(th1), cy + R * math.sin(th1)
    tx, ty = -math.sin(th1), math.cos(th1)  # CCW tangent: lift while still moving along it
    p.line_to((ex + lead * tx, ey + lead * ty, LIFT), V_TRAVEL / 2)
    return p.pts


def upload(exchange, samples, tries=5):
    """Store the trajectory on the board. `exchange(cmd)` sends one line, returns the reply.

    A USB-serial line is occasionally lost (about 1 in 2000 seen on the reference arm).
    `A i ...` writes slot i, so a sample whose reply didn't come back is simply sent again:
    the board ends up with exactly these samples, never a duplicate or a gap.
    """
    if exchange("B") != "OK cleared":
        sys.exit("stopped: board didn't clear its trajectory buffer")
    for i, s in enumerate(samples):
        cmd = "A {} {:.2f} {:.2f} {:.2f}".format(i, *s)
        for _ in range(tries):
            reply = exchange(cmd)
            if reply == f"OK {i + 1}":
                break
        else:
            sys.exit(f"stopped: {cmd} -> {reply} ({tries} tries)")


def compensate(samples, slack, ramp=3):
    """Backlash / dead-band compensation for hobby servos.

    An SG90 stops short of its target by about half its dead band plus gear play, on the
    side it came from. When a joint reverses, it sits still until that slack is used up,
    which turns a circle into a lumpy, square-ish shape (each joint reverses twice per lap).
    So each joint is commanded slack/2 further in the direction it is moving; at a reversal
    the offset swings to the other side over `ramp` samples, starting at the turning point.
    """
    if slack <= 0:
        return list(samples)
    n, step = len(samples), slack / ramp
    out = [list(s) for s in samples]
    for j in range(3):
        a = [s[j] for s in samples]
        d, nxt = [0] * n, 0
        for k in range(n - 2, -1, -1):  # direction of the next real move (looks ahead)
            delta = a[k + 1] - a[k]
            if abs(delta) > 1e-6:
                nxt = 1 if delta > 0 else -1
            d[k] = nxt
        last = next((x for x in d if x), 0)
        for k in range(n):  # after the last move, keep the last direction
            d[k] = d[k] or last
            last = d[k]
        off = d[0] * slack / 2
        for k in range(n):
            off += max(-step, min(step, d[k] * slack / 2 - off))
            out[k][j] = a[k] + off
    return [tuple(s) for s in out]


def main():
    ap = argparse.ArgumentParser(description="Draw a straight line and a circle with the arm.")
    ap.add_argument("--H", type=float, default=7.5, help="cm, shoulder pivot height above the paper")
    ap.add_argument("--L1", type=float, default=6, help="cm, shoulder pivot to elbow pivot")
    ap.add_argument("--L2", type=float, default=13.5, help="cm, elbow pivot to pencil tip")
    ap.add_argument(
        "--kbase",
        type=float,
        default=1.0,
        help="base servo scale; lower it if the circle is wider side-to-side than front-to-back",
    )
    ap.add_argument(
        "--touch",
        type=float,
        nargs=2,
        default=(TOUCH_S, TOUCH_E),
        metavar=("SHOULDER", "ELBOW"),
        help="servo angles at which the pencil just touches the paper (base at 90)",
    )
    ap.add_argument(
        "--speed",
        type=float,
        default=V_DRAW,
        help="cm/s pencil speed while drawing; raise it if the arm moves in little jerks",
    )
    ap.add_argument(
        "--slack",
        type=float,
        default=SLACK,
        help="degrees of servo play to compensate; raise it if the circle has flat sides",
    )
    ap.add_argument(
        "--press",
        type=float,
        default=PRESS,
        help="cm the pencil aims below the paper; lower if it chatters, raise if lines are faint",
    )
    ap.add_argument("--dry", action="store_true", help="print the plan, don't move the arm")
    a = ap.parse_args()

    arm = Arm(a.H, a.L1, a.L2, a.kbase, tuple(a.touch))
    if not 0.3 <= a.speed <= 6:
        sys.exit("--speed must be between 0.3 and 6 cm/s")
    if not 0 <= a.slack <= 5:
        sys.exit("--slack must be between 0 and 5 degrees")
    if not 0 <= a.press <= 1:
        sys.exit("--press must be between 0 and 1 cm")
    pts = build(arm, a.speed, a.press)
    samples = compensate([arm.angles(*q) for q in pts], a.slack)
    if not all(0 <= v <= 180 for s in samples for v in s):
        sys.exit("servo out of range after slack compensation; lower --slack")
    lo = [min(s[j] for s in samples) for j in range(3)]
    hi = [max(s[j] for s in samples) for j in range(3)]
    print(
        f"E0={arm.E0:.1f}  touch reach={arm.touch_reach:.1f} cm  samples={len(samples)}"
        f"  duration={len(samples) * DT:.1f}s"
    )
    print(
        f"ranges  base {lo[0]:.1f}-{hi[0]:.1f}  shoulder {lo[1]:.1f}-{hi[1]:.1f}"
        f"  elbow {lo[2]:.1f}-{hi[2]:.1f}"
    )
    if a.dry:
        return

    with connect() as c, c.makefile("rw") as f:

        def exchange(cmd):
            f.write(cmd + "\n")
            f.flush()
            return f.readline().strip()

        def send(cmd):
            # Everything except R (which would draw the whole thing again) sets absolute
            # state, so a command whose reply was lost is safe to send once more.
            for _ in range(1 if cmd.startswith("R") else 3):
                reply = exchange(cmd)
                if reply.startswith("OK"):
                    return reply
            sys.exit(f"stopped: {cmd} -> {reply}")

        send("V 20")
        send("M 18:90 19:90 21:90")  # stand up (servos may be limp)
        upload(exchange, samples)
        send("V 25")  # speed of the glide to the first sample
        print(send(f"R {int(DT * 1000)}"))
        send("V 20")
        print(send("M 18:90 19:90 21:90"))  # park upright
    print("done")


if __name__ == "__main__":
    main()
