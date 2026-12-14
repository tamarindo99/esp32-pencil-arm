"""Checks the drawing math without any hardware attached."""

import math

import pytest

from draw import LIFT, PRESS, Arm, build, layout

GEOMETRIES = [(7.5, 6, 13.5, 1.0), (7, 10, 16, 1.0), (6, 8, 14, 1.0), (9, 11, 19, 0.95), (5, 10, 14, 1.05)]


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
    arm = Arm(7.5, 6, 13.5, 1.0)
    down = [p for p in build(arm) if abs(p[2] + PRESS) < 1e-9]
    line = [p for p in down if abs(p[1]) < 1e-9]
    circle = [p for p in down if p[1] > 0.1]
    assert len(line) > 40 and len(circle) > 150
    # Radial line: base never turns, so plan-view deviation is exactly zero.
    assert {round(arm.angles(*p)[0], 9) for p in line} == {90.0}
    xs = [p[0] for p in line]
    assert xs == sorted(xs, reverse=True)  # drawn in one direction (backlash stays loaded)
    x_near, x_far, cx, cy, R = layout(arm)
    assert math.isclose(min(xs), x_near) and math.isclose(max(xs), x_far)
    radii = [math.hypot(p[0] - cx, p[1] - cy) for p in circle]
    assert max(radii) - min(radii) < 1e-9 and math.isclose(radii[0], R)


def test_motion_is_smooth():
    arm = Arm(7.5, 6, 13.5, 1.0)
    pts = build(arm)
    assert max(math.dist(a, b) for a, b in zip(pts, pts[1:], strict=False)) < 0.15  # cm per 20 ms sample
    assert all(p[2] <= LIFT + 1e-9 for p in pts)


def test_unreachable_geometry_is_rejected():
    with pytest.raises(SystemExit):
        Arm(20, 5, 5, 1.0)


@pytest.mark.parametrize("speed", [0.3, 1.2, 3.0, 6.0])
def test_speed_changes_timing_not_shape(speed):
    arm = Arm(7.5, 6, 13.5, 1.0)
    pts = build(arm, speed)
    assert all(0 <= v <= 180 for p in pts for v in arm.angles(*p))
    down = [p for p in pts if abs(p[2] + PRESS) < 1e-9]
    line = [p[0] for p in down if abs(p[1]) < 1e-9]
    ref = [p[0] for p in build(arm) if abs(p[2] + PRESS) < 1e-9 and abs(p[1]) < 1e-9]
    assert math.isclose(min(line), min(ref), abs_tol=1e-9) and math.isclose(max(line), max(ref), abs_tol=1e-9)
    _, _, cx, cy, R = layout(arm)
    radii = [math.hypot(p[0] - cx, p[1] - cy) for p in down if p[1] > 0.1]
    assert max(radii) - min(radii) < 1e-9 and math.isclose(radii[0], R)


def test_slack_compensation_leads_each_joint_in_its_direction_of_travel():
    from draw import compensate

    arm = Arm(7.5, 6, 13.5, 1.0)
    raw = [arm.angles(*p) for p in build(arm)]
    assert compensate(raw, 0) == raw
    out = compensate(raw, 2.0)
    for j in range(3):
        offs = [o[j] - r[j] for o, r in zip(out, raw, strict=True)]
        assert max(map(abs, offs)) <= 1.0 + 1e-9
        assert (
            max(abs(b - a) for a, b in zip(offs, offs[1:], strict=False)) <= 2.0 / 3 + 1e-9
        )  # ramped, no jump
        for k in range(len(raw) - 1):
            delta = raw[k + 1][j] - raw[k][j]
            if abs(delta) > 0.01 and abs(offs[k]) > 0.999:  # settled, clearly moving
                assert (offs[k] > 0) == (delta > 0)
    # The radial line keeps a constant base angle, so it stays straight.
    line = [
        o[0] for o, p in zip(out, build(arm), strict=True) if abs(p[2] + PRESS) < 1e-9 and abs(p[1]) < 1e-9
    ]
    assert max(line) - min(line) < 1e-9


@pytest.mark.parametrize("geo", GEOMETRIES)
def test_drawing_sits_close_to_the_base_and_stays_on_the_paper(geo):
    arm = Arm(*geo)
    down = [p for p in build(arm) if abs(p[2] + PRESS) < 1e-9]
    reach = [math.hypot(p[0], p[1]) for p in down]
    assert min(reach) >= arm.min_reach(-PRESS)  # elbow keeps its 3 deg margin on the paper
    x_near, x_far, cx, cy, R = layout(arm)
    far = max(x_far, math.hypot(cx, cy) + R)  # line's far end or the circle's far side
    assert max(reach) <= far + 1e-9 and math.isclose(max(reach), far, abs_tol=1e-3)


def test_default_arm_keeps_every_joint_off_its_end_stops():
    arm = Arm(7.5, 6, 13.5, 1.0)  # draw.py defaults (the reference arm's measurements)
    for p in build(arm):
        assert all(3 <= v <= 177 for v in arm.angles(*p)), p
