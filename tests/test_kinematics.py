"""Checks the drawing math without any hardware attached."""

import math

import pytest

from draw import LIFT, PRESS, Arm, build

GEOMETRIES = [(7, 10, 16, 1.0), (6, 8, 14, 1.0), (9, 11, 19, 0.95), (5, 10, 14, 1.05)]


def forward(arm: Arm, base: float, s: float, e: float):
    """Servo angles -> pencil tip (x, y, z). Inverse of Arm.angles."""
    az = math.radians((base - 90) / arm.kbase)
    a1 = math.radians(90 - s)
    b = math.radians(e - arm.E0)
    r = arm.L1 * math.sin(a1) + arm.L2 * math.sin(a1 + b)
    z = arm.H + arm.L1 * math.cos(a1) + arm.L2 * math.cos(a1 + b)
    return r * math.cos(az), r * math.sin(az), z


@pytest.mark.parametrize("geo", GEOMETRIES)
def test_inverse_kinematics_round_trips(geo):
    arm = Arm(*geo)
    for p in build(arm):
        assert math.dist(p, forward(arm, *arm.angles(*p))) < 1e-9


@pytest.mark.parametrize("geo", GEOMETRIES)
def test_touch_pose_is_on_the_surface(geo):
    arm = Arm(*geo)
    _, _, z = forward(arm, 90, 55, 165)
    assert abs(z) < 1e-9


@pytest.mark.parametrize("geo", GEOMETRIES)
def test_every_sample_is_within_servo_range(geo):
    arm = Arm(*geo)
    for p in build(arm):
        assert all(0 <= v <= 180 for v in arm.angles(*p))


def test_line_is_perfectly_straight_and_circle_is_round():
    arm = Arm(7, 10, 16, 1.0)
    down = [p for p in build(arm) if abs(p[2] + PRESS) < 1e-9]
    line = [p for p in down if abs(p[1]) < 1e-9]
    circle = [p for p in down if p[1] > 0.1]
    assert len(line) > 50 and len(circle) > 200
    # Radial line: base never turns, so plan-view deviation is exactly zero.
    assert {round(arm.angles(*p)[0], 9) for p in line} == {90.0}
    xs = [p[0] for p in line]
    assert xs == sorted(xs)  # drawn in one direction (backlash stays loaded)
    x_a = min(p[0] for p in line)
    cx = math.sqrt((x_a + 3.0) ** 2 - 4.5**2)
    radii = [math.hypot(p[0] - cx, p[1] - 4.5) for p in circle]
    assert max(radii) - min(radii) < 1e-9


def test_motion_is_smooth():
    arm = Arm(7, 10, 16, 1.0)
    pts = build(arm)
    assert max(math.dist(a, b) for a, b in zip(pts, pts[1:], strict=False)) < 0.15  # cm per 20 ms sample
    assert all(p[2] <= LIFT + 1e-9 for p in pts)


def test_unreachable_geometry_is_rejected():
    with pytest.raises(SystemExit):
        Arm(20, 5, 5, 1.0)
