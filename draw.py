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

Usage:  uv run draw.py [--H 7 --L1 10 --L2 16 --kbase 1.0 --touch 55 165 --dry]
"""

import argparse
import math
import sys

from arm import connect

TOUCH_S, TOUCH_E = 55.0, 165.0  # observed: pencil just touching the surface
DT = 0.020  # s between samples (servo PWM period is 20 ms)
PRESS = 0.4  # cm below the surface: light constant contact
LIFT = 1.5  # cm above the surface for travel
V_DRAW = 1.2  # cm/s mean drawing speed (slow = servos keep up)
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


def build(arm):
    r0 = arm.touch_reach
    # The touch reach sits near the inner edge of the workspace (elbow ~180 just inside it),
    # so shapes go slightly outward from it while staying close to the calibration point.
    # Radial line along the base heading (y = 0), drawn outward.
    lead = 0.8  # cm of in-air lead-in along the drawing direction
    L = 5.0
    x_a = max(r0 - 1.0, arm.min_reach(LIFT) + lead)
    x_b = x_a + L
    # Circle beside it, its centre 3 cm beyond the line start (2 cm beyond the touch reach
    # for the default geometry).
    R, cy = 2.0, 4.5
    cx = math.sqrt((x_a + 3.0) ** 2 - cy * cy)

    p = Path((x_a - lead, 0.0, LIFT))
    # Line: land while moving outward (+x), draw, keep moving outward while lifting.
    p.line_to((x_a, 0.0, -PRESS), V_TRAVEL / 2)
    p.dwell(0.15)
    p.line_to((x_b, 0.0, -PRESS), V_DRAW)
    p.dwell(0.15)
    p.line_to((x_b + lead, 0.0, LIFT), V_TRAVEL / 2)

    # Circle: CCW from th0 = -90 deg (nearest the line side). Tangent there is +x.
    th0 = -math.pi / 2
    sx, sy = cx + R * math.cos(th0), cy + R * math.sin(th0)
    p.line_to((sx - lead, sy, LIFT), V_TRAVEL)  # in-air, behind the start point
    p.line_to((sx, sy, -PRESS), V_TRAVEL / 2)  # land moving along the tangent
    p.dwell(0.15)
    overlap = math.radians(20)
    p.arc(cx, cy, R, th0, 2 * math.pi + overlap, -PRESS, V_DRAW)
    th1 = th0 + 2 * math.pi + overlap
    ex, ey = cx + R * math.cos(th1), cy + R * math.sin(th1)
    tx, ty = -math.sin(th1), math.cos(th1)  # CCW tangent: lift while still moving along it
    p.line_to((ex + lead * tx, ey + lead * ty, LIFT), V_TRAVEL / 2)
    return p.pts


def main():
    ap = argparse.ArgumentParser(description="Draw a straight line and a circle with the arm.")
    ap.add_argument("--H", type=float, default=7, help="cm, shoulder pivot height above the paper")
    ap.add_argument("--L1", type=float, default=10, help="cm, shoulder pivot to elbow pivot")
    ap.add_argument("--L2", type=float, default=16, help="cm, elbow pivot to pencil tip")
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
    ap.add_argument("--dry", action="store_true", help="print the plan, don't move the arm")
    a = ap.parse_args()

    arm = Arm(a.H, a.L1, a.L2, a.kbase, tuple(a.touch))
    pts = build(arm)
    samples = [arm.angles(*q) for q in pts]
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

        def send(cmd):
            f.write(cmd + "\n")
            f.flush()
            reply = f.readline().strip()
            if not reply.startswith("OK"):
                sys.exit(f"stopped: {cmd} -> {reply}")
            return reply

        send("V 20")
        send("M 18:90 19:90 21:90")  # stand up (servos may be limp)
        send("B")
        for s in samples:
            send("A {:.2f} {:.2f} {:.2f}".format(*s))
        send("V 25")  # speed of the glide to the first sample
        print(send(f"R {int(DT * 1000)}"))
        send("V 20")
        print(send("M 18:90 19:90 21:90"))  # park upright
    print("done")


if __name__ == "__main__":
    main()
