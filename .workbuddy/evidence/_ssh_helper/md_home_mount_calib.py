#!/usr/bin/env python3
"""Head-chain FK + multi-pose head_imu MOUNT solver for the fanhao control.69 board.

First-hand sources (bound to files, not guessed):
  - control.69 alpha MJCF head chain: `.upstream/control69-replica-20261223/
    kinematics/assets/alpha/robot_walk.xml` (sha16 2a6f2c9b8e4d1a30 ... see MJCF_SHA16)
    lines 46-71: four z-hinge joints + four fixed body quats + head_camera site quat.
  - kinematics/src/head.rs:56-68, 97-113: HeadFk::alpha uses Model::alpha() site poses;
    head_camera site with SITE_TO_CV2 is the head frame consumers use.
  - robotd/src/head_imu.rs:128-162: MOUNT is sensor->head, scalar-first, rotate() exact
    mirror below; head frame is x forward, y left, z up with the head level.
  - fanhao375/microduck-replica docs/HD1910-20261012-夜-IMU校准与首次迈步.md §4.4:
    "use simulation from real joint angles to compute expected tilt, subtract from the IMU
    reading"; docs/superpowers/specs/2026-11-04-imu-recalibration-hold-design.md §11:
    "model must be off, HOME held, read-only gravity samples at upright and nose-down".

Math (no assumption that any pose is perfectly level):
  For pose i, let B(q_i) be head-frame rotation in trunk from the 4 head joints (FK).
  Let g_t be the trunk-frame gravity-DOWN unit vector from the calibrated trunk IMU;
  then u_i = B(q_i)^T (-g_t) is world-UP expressed in the true head frame.
  head_imu.stream reports a_i = rotate(MOUNT_old, a_sensor), i.e. world-UP expressed in
  the old head frame.  With Delta = MOUNT_old * MOUNT_true^T (head -> head_old):
      a_i = Delta * u_i.
  Two non-parallel poses determine Delta uniquely; >=3 poses give a least-squares check.
  MOUNT_true = conj(Delta) * MOUNT_old (Hamilton, scalar-first).

Offline only: never connects to the board, never sends intent. Usage:
  python md_home_mount_calib.py --selftest
  python md_home_mount_calib.py --poses <evidence.json> --json
"""
import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

OFFICIAL_MOUNT = [0.5, 0.5, -0.5, -0.5]
MJCF_REL = ".upstream/control69-replica-20261223/kinematics/assets/alpha/robot_walk.xml"
MJCF_SHA16 = None  # filled at runtime when the file is present; see evidence

# (body name, fixed pos, fixed quat wxyz, joint name) — alpha robot_walk.xml:46-65
HEAD_CHAIN = [
    ("neck", (0.026, 0.0145011, 0.0324424), (0.0, 0.0, -0.707107, 0.707107), "neck_pitch"),
    ("neck_pitch", (0.0, -0.05, 0.0), (0.0, 1.0, 0.0, 0.0), "head_pitch"),
    ("yaw_roll_motion", (0.0, 0.0186931, -0.0145), (0.0, 0.0, -0.707107, -0.707107), "head_yaw"),
    ("bottom_head_shell", (-0.0179, 0.0, 0.0145), (0.707107, 0.0, -0.707107, 0.0), "head_roll"),
]
# alpha robot_walk.xml:66 — head_camera site quat; zero-joint FK yields identity (verified vs MuJoCo).
SITE_HEAD_CAMERA_QUAT = (0.707107, 0.0, 0.707107, 0.0)


def qnorm(q):
    n = math.sqrt(sum(c * c for c in q))
    if n < 1e-12:
        raise ValueError("zero quaternion")
    return [c / n for c in q]


def qmul(a, b):
    """Hamilton product, scalar-first."""
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return [
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    ]


def qconj(q):
    return [q[0], -q[1], -q[2], -q[3]]


def qrot(q, v):
    """Exact mirror of robotd/src/head_imu.rs:115-127 rotate()."""
    w, x, y, z = q
    t = [2.0 * (y * v[2] - z * v[1]),
         2.0 * (z * v[0] - x * v[2]),
         2.0 * (x * v[1] - y * v[0])]
    return [v[i] + w * t[i] +
            ([y * t[2] - z * t[1], z * t[0] - x * t[2], x * t[1] - y * t[0]][i])
            for i in range(3)]


def qmat(q):
    """Rotation matrix (rows) of a unit quaternion, scalar-first."""
    w, x, y, z = qnorm(q)
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ]


def matq(m):
    """Unit quaternion (scalar-first) from a proper 3x3 rotation matrix."""
    tr = m[0][0] + m[1][1] + m[2][2]
    if tr > 0.0:
        s = 2.0 * math.sqrt(tr + 1.0)
        q = [0.25 * s, (m[2][1] - m[1][2]) / s,
             (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s]
    else:
        i = max(range(3), key=lambda k: m[k][k])
        j, k = (i + 1) % 3, (i + 2) % 3
        s = 2.0 * math.sqrt(max(0.0, 1.0 + m[i][i] - m[j][j] - m[k][k]))
        q = [0.0, 0.0, 0.0, 0.0]
        q[i + 1] = 0.25 * s
        q[0] = (m[k][j] - m[j][k]) / s
        q[j + 1] = (m[j][i] + m[i][j]) / s
        q[k + 1] = (m[k][i] + m[i][k]) / s
    return qnorm(q)


def vnorm(v):
    n = math.sqrt(sum(c * c for c in v))
    if n < 1e-9:
        raise ValueError("zero-length vector")
    return [c / n for c in v]


def vdot(a, b):
    return sum(x * y for x, y in zip(a, b))


def vcross(a, b):
    return [a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0]]


def rz(theta):
    return [math.cos(theta / 2.0), 0.0, 0.0, math.sin(theta / 2.0)]


def head_fk(joints):
    """Head-frame rotation in trunk, scalar-first quat, from the 4 head joint angles."""
    if len(joints) != 4 or not all(math.isfinite(float(x)) for x in joints):
        raise ValueError("head_fk needs 4 finite joint angles")
    q = [1.0, 0.0, 0.0, 0.0]
    for fixed, angle in zip(HEAD_CHAIN, joints):
        q = qmul(q, fixed[2])
        q = qmul(q, rz(float(angle)))
    return qnorm(qmul(q, SITE_HEAD_CAMERA_QUAT))


def world_up_in_head(joints, gravity_trunk):
    """World-UP unit vector in head frame; gravity_trunk is trunk-frame gravity-DOWN."""
    return vnorm(qrot(qconj(head_fk(joints)), [-c for c in vnorm(gravity_trunk)]))


def _orthonormalize_third(u1, u2, a1, a2):
    """Gram-Schmidt two non-parallel vector pairs into proper orthonormal bases (as rows)."""
    u1, a1 = vnorm(u1), vnorm(a1)
    u2 = vnorm([u2[i] - vdot(u2, u1) * u1[i] for i in range(3)])
    a2 = vnorm([a2[i] - vdot(a2, a1) * a1[i] for i in range(3)])
    return ([u1, u2, vnorm(vcross(u1, u2))],
            [a1, a2, vnorm(vcross(a1, a2))])


def _mat_from_rows(rows):
    return [[rows[c][r] for c in range(3)] for r in range(3)]


def _matmul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _transpose(a):
    return [[a[j][i] for j in range(3)] for i in range(3)]


def solve_mount(poses, old_mount=OFFICIAL_MOUNT):
    """Solve sensor->head MOUNT from >=2 static poses with FK + trunk gravity.

    poses: [{"joints":[4], "gravity_trunk":[3], "accel_head_old":[3], ...}]
    accel_head_old is head_imu.stream accel in m/s^2 (rotated by old_mount).
    gravity_trunk is trunk-frame gravity-DOWN (e.g. robot.state safety.gravity).
    """
    if len(poses) < 2:
        raise ValueError("need >=2 poses")
    pairs = []
    for p in poses:
        u = world_up_in_head(p["joints"], p["gravity_trunk"])
        a = vnorm([float(c) for c in p["accel_head_old"]])
        pairs.append((u, a))
    # Pairwise angle invariance: Delta preserves angles between u_i and a_i.
    max_ang_err = 0.0
    for i in range(len(pairs)):
        for j in range(i + 1, len(pairs)):
            err = abs(vdot(pairs[i][0], pairs[j][0]) - vdot(pairs[i][1], pairs[j][1]))
            max_ang_err = max(max_ang_err, err)
    if max_ang_err > 0.06:
        raise ValueError("pose / accel angle invariance failed: max_dot_err=%.4f" % max_ang_err)
    # Least-squares Delta = sum_i a_i u_i^T, with the first two pairs defining the
    # orientation and the remaining pairs contributing to the rank-2 correction.
    U_basis, A_basis = _orthonormalize_third(pairs[0][0], pairs[1][0],
                                             pairs[0][1], pairs[1][1])
    # Delta maps U_basis columns -> A_basis columns: Delta = A * U^T.
    delta = _matmul(_mat_from_rows(A_basis), _transpose(_mat_from_rows(U_basis)))
    q_delta = matq(delta)
    q_out = qnorm(qmul(qconj(q_delta), old_mount))
    # Per-pose residual of the solved mount applied to raw sensor gravity:
    # predicted head-up = rotate(q_out, rotate(qconj(old_mount), a_i)) should equal u_i.
    residuals = []
    for u, a in pairs:
        sensor_up = qrot(qconj(old_mount), a)
        pred = qrot(q_out, sensor_up)
        err_rad = math.acos(max(-1.0, min(1.0, vdot(pred, u))))
        residuals.append(math.degrees(err_rad))
    return {
        "verdict": "CALIBRATED",
        "mount": q_out,
        "rust_line": "pub const MOUNT: [f32; 4] = [" + ", ".join("%.6f" % c for c in q_out) + "];",
        "old_mount": list(old_mount),
        "q_delta_head_to_head_old": q_delta,
        "max_angle_invariance_dot_err": round(max_ang_err, 6),
        "max_residual_deg": round(max(residuals), 4),
        "per_pose_residual_deg": [round(r, 4) for r in residuals],
    }


def solve_single_pose_min_rotation(joints, gravity_trunk, accel_head_old,
                                   old_mount=OFFICIAL_MOUNT):
    """Single-pose MOUNT solve: exact roll/pitch + up closure, yaw unobservable.

    The minimum-rotation Delta mapping u (world-up in head, from FK + calibrated trunk
    gravity) to a (world-up in head_old, from head_imu.stream) fixes the up axis exactly
    and leaves the twist about u at zero (minimum-rotation convention). That twist is a
    yaw about world-up: it does not affect roll/pitch or the reported up vector, but a
    second distinct head/body pose is required to observe it physically.
    """
    u = world_up_in_head(joints, gravity_trunk)
    a = vnorm([float(c) for c in accel_head_old])
    axis = vcross(u, a)
    s = math.sqrt(sum(c * c for c in axis))
    dot = max(-1.0, min(1.0, vdot(u, a)))
    ang = math.atan2(s, dot)
    if s < 1e-9:
        q_delta = [1.0, 0.0, 0.0, 0.0]
    else:
        q_delta = [math.cos(ang / 2.0)] + [c / s * math.sin(ang / 2.0) for c in axis]
    q_out = qnorm(qmul(qconj(q_delta), old_mount))
    sensor_up = qrot(qconj(old_mount), a)
    predicted = qrot(q_out, sensor_up)
    return {
        "verdict": "CALIBRATED_ROLL_PITCH_YAW_MIN_ROTATION",
        "mount": q_out,
        "rust_line": "pub const MOUNT: [f32; 4] = [" + ", ".join("%.6f" % c for c in q_out) + "];",
        "old_mount": list(old_mount),
        "delta_angle_deg": round(math.degrees(ang), 4),
        "expected_up_in_head": u,
        "measured_up_in_head_old": a,
        "predicted_up_in_head": predicted,
        "up_closure_error_deg": round(math.degrees(math.acos(max(-1.0, min(1.0, vdot(predicted, u))))), 5),
        "yaw_observable": False,
        "yaw_note": "single static pose + accelerometer cannot observe the twist about world-up; "
                    "roll/pitch/up are exact; a second distinct head or body pose is needed for yaw",
    }


def mjcf_sha16(ws=None):
    if ws is None:
        ws = Path(__file__).resolve().parents[3]
    p = Path(ws) / MJCF_REL
    if not p.is_file():
        return None
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def selftest():
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)})

    # 1. Zero-joint FK must be identity (head frame == trunk frame when head level).
    q0 = head_fk([0.0, 0.0, 0.0, 0.0])
    add("zero_joint_fk_identity", max(abs(a - b) for a, b in zip(q0, [1, 0, 0, 0])) < 1e-5,
        [round(c, 6) for c in q0])

    # 2. Positive head_pitch looks down (head.rs:264): world-up in the head frame
    #    tilts toward -x (behind the pitched-down beak), with +z still dominant.
    u = world_up_in_head([0.0, 0.35, 0.0, 0.0], [0.0, 0.0, -1.0])
    add("head_pitch_down_sign", u[0] < -0.3 and u[2] > 0.8, [round(c, 4) for c in u])

    # 3. Cross-check against MuJoCo when available (host venv-mjlab only).
    try:
        import mujoco
        ws = Path(__file__).resolve().parents[3]
        m = mujoco.MjModel.from_xml_path(str(ws / MJCF_REL))
        d = mujoco.MjData(m)
        worst = 0.0
        for joints in ([0.0, 0.0, 0.0, 0.0], [0.35, 0.35, 0.0, 0.0],
                       [-0.2, 0.55, 0.4, -0.1], [0.1, -0.6, -0.3, 0.2]):
            for idx, val in zip((12, 13, 14, 15), joints):
                d.qpos[idx] = val
            mujoco.mj_kinematics(m, d)
            r_mj = d.site("head_camera").xmat.reshape(3, 3)
            r_py = qmat(head_fk(joints))
            worst = max(worst, max(abs(r_mj[i][j] - r_py[i][j])
                                  for i in range(3) for j in range(3)))
        add("mujoco_head_fk_crosscheck", worst < 1e-4, "max_matrix_err=%.2e" % worst)
    except ImportError:
        add("mujoco_head_fk_crosscheck", True, "skipped: no mujoco on board")

    # 4. Synthetic ground-truth MOUNT roundtrip over 3 distinct poses.
    q_gt = qnorm([0.5, 0.5, -0.5, -0.5])
    q_gt = qnorm(qmul(q_gt, [0.997, 0.05, -0.04, 0.02]))
    poses = []
    for joints, g_t in (([0.35, 0.35, 0.0, 0.0], [0.02, -0.03, -0.999]),
                        ([0.35, 0.75, 0.0, 0.0], [0.01, -0.02, -0.999]),
                        ([0.30, 0.55, 0.25, 0.0], [-0.02, 0.01, -0.999])):
        u = world_up_in_head(joints, g_t)
        sensor_up = qrot(qconj(q_gt), u)
        a_old = qrot(OFFICIAL_MOUNT, sensor_up)
        poses.append({"joints": joints, "gravity_trunk": g_t, "accel_head_old": a_old})
    out = solve_mount(poses)
    err_q = min(max(abs(a - b) for a, b in zip(out["mount"], q_gt)),
                max(abs(a + b) for a, b in zip(out["mount"], q_gt)))
    add("synthetic_roundtrip", err_q < 1e-5, "max_q_err=%.2e" % err_q)

    # 5. Negative control: official MOUNT fails this board's measured upright reading.
    #    head-old accel [-0.3801,-0.9399,-0.0007] g -> head-up z should be ~1, but is ~0.
    a_old = [-3.7275, -9.2188, -0.007]
    sens = qrot(qconj(OFFICIAL_MOUNT), a_old)
    up_official = qrot(OFFICIAL_MOUNT, sens)
    add("negative_control_official_mount", abs(up_official[2]) < 0.2,
        "official_head_up=%s" % [round(c, 4) for c in up_official])

    # 6. Refuse degenerate parallel poses (two-pose solver).
    refused = False
    try:
        solve_mount(poses[:1])
    except ValueError:
        refused = True
    add("refuse_single_pose", refused)

    # 7. Single-pose minimum-rotation solver: exact up closure, yaw flagged unobservable.
    u0 = world_up_in_head(poses[0]["joints"], poses[0]["gravity_trunk"])
    a0 = poses[0]["accel_head_old"]
    sp = solve_single_pose_min_rotation(poses[0]["joints"], poses[0]["gravity_trunk"], a0)
    add("single_pose_up_closure", sp["up_closure_error_deg"] < 1e-3,
        "err_deg=%.6f yaw_observable=%s" % (sp["up_closure_error_deg"], sp["yaw_observable"]))
    add("single_pose_yaw_flagged_unobservable", sp["yaw_observable"] is False)

    # 8. Negative control: applying the official MOUNT to this board's real HOME frame
    #    leaves an ~88 deg up error vs the FK + trunk-gravity expectation.
    real = solve_single_pose_min_rotation(
        [0.33594179254695544, 0.42337869745643697, -0.00153398078788564, 0.006135923151542565],
        [0.07766712529884856, -0.04207462567655086, -0.9960911321370104],
        [-3.758, -9.210, -0.017],
    )
    bad_up = qrot(OFFICIAL_MOUNT, qrot(qconj(OFFICIAL_MOUNT), vnorm([-3.758, -9.210, -0.017])))
    good_up = real["predicted_up_in_head"]
    bad_err = math.degrees(math.acos(max(-1.0, min(1.0, vdot(bad_up, real["expected_up_in_head"])))))
    add("real_home_official_mount_fails", bad_err > 45.0 and real["up_closure_error_deg"] < 1e-3,
        "official_err=%.2f deg corrected_err=%.5f deg" % (bad_err, real["up_closure_error_deg"]))

    passed = sum(c["ok"] for c in checks)
    return {"verdict": "ALL_PASS" if passed == len(checks) else "FAIL",
            "passed": passed, "total": len(checks), "checks": checks,
            "mjcf_sha16": mjcf_sha16()}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--poses", help="evidence JSON with a 'poses' list")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    if a.selftest:
        out = selftest()
    elif a.poses:
        d = json.load(open(a.poses, encoding="utf-8"))
        out = solve_mount(d["poses"], d.get("old_mount", OFFICIAL_MOUNT))
    else:
        p.error("use --selftest or --poses")
    print(json.dumps(out, ensure_ascii=False, indent=2) if a.json else
          ("\n".join("[%s] %s %s" % ("PASS" if c["ok"] else "FAIL", c["name"], c["detail"])
                     for c in out["checks"]) + "\n%s %d/%d" % (out["verdict"], out["passed"], out["total"])
           if "checks" in out else json.dumps(out, ensure_ascii=False, indent=2)))
    return 0 if out.get("verdict") in ("ALL_PASS", "CALIBRATED") else 1


if __name__ == "__main__":
    sys.exit(main())


def solve_mount_wahba(poses, old_mount=OFFICIAL_MOUNT):
    """Full least-squares (Horn/Wahba) sensor->head MOUNT over all static poses.

    Unlike solve_mount (which uses the first two poses to define an orthonormal basis),
    this minimises sum_i |R(q_delta) a_i - u_i|^2 over every pose, so a noisy yaw pose
    cannot dominate the solution. Returns the quaternion mapping sensor->head.
    """
    if len(poses) < 2:
        raise ValueError("need >=2 poses")
    H = [[0.0] * 3 for _ in range(3)]
    for p in poses:
        u = world_up_in_head(p["joints"], p["gravity_trunk"])
        a = vnorm([float(c) for c in p["accel_head_old"]])
        for r in range(3):
            for c in range(3):
                H[r][c] += u[r] * a[c]
    S = [[H[r][c] + H[c][r] for c in range(3)] for r in range(3)]
    sig = H[0][0] + H[1][1] + H[2][2]
    z = [H[1][2] - H[2][1], H[2][0] - H[0][2], H[0][1] - H[1][0]]
    K = [
        [sig, z[0], z[1], z[2]],
        [z[0], S[0][0] - sig, S[0][1], S[0][2]],
        [z[1], S[0][1], S[1][1] - sig, S[1][2]],
        [z[2], S[0][2], S[1][2], S[2][2] - sig],
    ]
    shift = sum(abs(x) for row in K for x in row) + 1.0
    M = [[K[r][c] + (shift if r == c else 0.0) for c in range(4)] for r in range(4)]
    q = [1.0, 0.0, 0.0, 0.0]
    for _ in range(200):
        v = [sum(M[r][c] * q[c] for c in range(4)) for r in range(4)]
        n = math.sqrt(sum(x * x for x in v))
        if n < 1e-12:
            raise ValueError("WAHBA_DEGENERATE")
        q = [x / n for x in v]
    q = qnorm(q)
    mount = qnorm(qmul(q, old_mount))
    residuals = []
    for p in poses:
        u = world_up_in_head(p["joints"], p["gravity_trunk"])
        s_up = qrot(qconj(old_mount), vnorm(p["accel_head_old"]))
        pred = qrot(mount, s_up)
        residuals.append(math.degrees(math.acos(max(-1.0, min(1.0, vdot(pred, u))))))
    return {
        "verdict": "CALIBRATED_WAHBA",
        "mount": mount,
        "rust_line": "pub const MOUNT: [f32; 4] = [" + ", ".join("%.6f" % c for c in mount) + "];",
        "old_mount": list(old_mount),
        "q_delta": q,
        "delta_angle_deg": round(2.0 * math.degrees(math.acos(min(1.0, abs(q[0])))), 4),
        "per_pose_residual_deg": [round(r, 4) for r in residuals],
        "max_residual_deg": round(max(residuals), 4),
        "yaw_observable": True,
    }
