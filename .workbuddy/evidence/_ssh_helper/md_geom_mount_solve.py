#!/usr/bin/env python3
"""Solve head_imu MOUNT from HOME-pose board evidence using pure leg+head kinematics.

Why geometric gravity instead of the trunk IMU: on this board the ID200 trunk IMU
has a ~4.05 deg lateral mounting offset relative to the foot-flat geometric vertical
(2026-12-23 first-hand cross-check). Using `safety.gravity` directly makes MOUNT
absorb that offset, producing a ~7 deg residual after a body-pose change. The
foot-flat FK reference (fanhao docs/HD1910-20261012-夜-IMU校准与首次迈步.md §4.4)
depends only on the alpha MJCF kinematic skeleton, which is identical body-for-body
to the fanhao replica XML (verified 2026-12-23), never on mass/inertia/weights.

Usage:
  python md_geom_mount_solve.py --evidence <board_capture.json> --json [--out mount.json]
  python md_geom_mount_solve.py --selftest

CRITICAL (2026-12-23 error 97): the baseline passed to solve_single_pose_min_rotation
MUST be the MOUNT that was ACTIVE when `accel_head_mean_mps2` was streamed, not the
pre-flash `old_mount` field stored in the probe evidence. Passing the wrong baseline
silently yields a ~87 deg mount. `--current-mount auto` reads `pub const MOUNT` from
the local head_imu.rs; explicit `w,x,y,z` overrides it.
"""
import argparse
import json
import math
import re
import sys
from pathlib import Path

import mujoco
import numpy as np

import md_home_mount_calib as cal

HERE = Path(__file__).resolve().parent
WS = HERE.parents[2]
MJCF = WS / ".upstream/control69-replica-20261223/kinematics/assets/alpha/robot_walk.xml"
# fanhao sim_home_tilt.py HOME14 (official STAND / HOME pose with flat feet)
HOME14 = {
    "left_hip_yaw": 0.0, "left_hip_roll": -0.0873, "left_hip_pitch": -0.4579,
    "left_knee": -0.0049, "left_ankle": 0.453,
    "neck_pitch": 0.3491, "head_pitch": 0.3491, "head_yaw": 0.0, "head_roll": 0.0,
    "right_hip_yaw": 0.0, "right_hip_roll": 0.0873, "right_hip_pitch": 0.4579,
    "right_knee": 0.0049, "right_ankle": -0.453,
}
FEET = ("left_foot", "right_foot")
HEAD_IMU_RS = HERE.parent / "b-control69-65d-20261223/robotd/src/head_imu.rs"
MOUNT_RE = re.compile(r"pub const MOUNT:\s*\[f32;\s*4\]\s*=\s*\[([^\]]+)\]")


def active_mount_from_source(path=HEAD_IMU_RS):
    """Read the MOUNT quaternion currently compiled into head_imu.rs."""
    m = MOUNT_RE.search(Path(path).read_text(encoding="utf-8"))
    if not m:
        raise ValueError("MOUNT_CONST_NOT_FOUND")
    q = [float(x.strip()) for x in m.group(1).split(",")]
    if len(q) != 4 or abs(math.sqrt(sum(x*x for x in q)) - 1.0) > 1e-3:
        raise ValueError("MOUNT_CONST_INVALID")
    return q


def geometric_gravity_trunk(joints15):
    """Trunk-frame gravity-DOWN from foot-flat FK; 15-joint board order (mouth at 9)."""
    m = mujoco.MjModel.from_xml_path(str(MJCF))
    d = mujoco.MjData(m)
    names = [m.joint(i).name for i in range(m.njnt) if m.jnt_type[i] != 0]
    j14 = list(joints15[:9]) + list(joints15[10:])
    real = dict(zip(names, j14))

    def poses(qmap):
        q = np.zeros(m.nq)
        q[3:7] = [1, 0, 0, 0]
        for n, v in qmap.items():
            q[m.jnt_qposadr[m.joint(n).id]] = v
        d.qpos[:] = q
        mujoco.mj_kinematics(m, d)
        return {f: d.site(f).xmat.reshape(3, 3).copy() for f in FEET}

    ref = poses(HOME14)
    cur = poses(real)
    gs = []
    for f in FEET:
        # R_world_base * R_base_foot = R_ref_foot (flat on floor)
        r_wb = ref[f] @ cur[f].T
        gs.append(r_wb.T @ np.array([0.0, 0.0, -1.0]))
    return cal.vnorm([sum(g[i] for g in gs) / len(gs) for i in range(3)]), \
        [cal.vnorm([float(x) for x in g]) for g in gs]


def solve(evidence, current_mount=None):
    j15 = [float(x) for x in evidence["joints15"]]
    j_head = j15[5:9]
    a_head = [float(x) for x in evidence["accel_head_mean_mps2"]]
    g_imu = cal.vnorm([float(x) for x in evidence["gravity_trunk"]])
    g_geom, per_foot = geometric_gravity_trunk(j15)
    cur = list(current_mount) if current_mount is not None else active_mount_from_source()
    sol = cal.solve_single_pose_min_rotation(j_head, g_geom, a_head, cur)
    a_unit = cal.vnorm(a_head)
    u_geom = cal.world_up_in_head(j_head, g_geom)
    u_imu = cal.world_up_in_head(j_head, g_imu)
    err_geom = math.degrees(math.acos(max(-1.0, min(1.0, cal.vdot(a_unit, u_geom)))))
    err_imu = math.degrees(math.acos(max(-1.0, min(1.0, cal.vdot(a_unit, u_imu)))))
    # Independent back-substitution in the sensor frame (not a restatement of sol).
    sensor_up = cal.qrot(cal.qconj(cur), a_unit)
    back = cal.qrot(sol["mount"], sensor_up)
    back_err = math.degrees(math.acos(max(-1.0, min(1.0, cal.vdot(back, u_geom)))))
    return {
        "verdict": "CALIBRATED" if (sol["up_closure_error_deg"] < 0.05 and back_err < 0.05) else "FAIL",
        "method": "HOME_pose_foot_flat_FK_geometric_gravity",
        "mjcf": str(MJCF),
        "mjcf_sha16": cal.mjcf_sha16(WS),
        "current_mount": cur,
        "joints15": j15,
        "head_joints_rad": j_head,
        "accel_head_mps2": a_head,
        "gravity_trunk_imu_g": g_imu,
        "gravity_trunk_geom_g": g_geom,
        "per_foot_geom_g": [[round(float(x), 5) for x in g] for g in per_foot],
        "imu_vs_geom_deg": round(math.degrees(math.acos(max(-1.0, min(1.0, cal.vdot(g_imu, g_geom))))), 4),
        "residual_vs_geom_deg": round(err_geom, 4),
        "residual_vs_imu_deg": round(err_imu, 4),
        "backsub_vs_geom_deg": round(back_err, 5),
        "solution": sol,
        "mount": sol["mount"],
        "rust_line": sol["rust_line"],
        "yaw_observable": False,
    }


def selftest():
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)})

    ev = json.load(open(HERE.parent / "mount_crosscheck_board_20261223.json", encoding="utf-8"))
    cur = active_mount_from_source()
    add("current_mount_read", abs(sum(x*x for x in cur) - 1.0) < 1e-3, [round(x, 6) for x in cur])
    out = solve(ev, cur)
    add("backsub_zero", out["backsub_vs_geom_deg"] < 0.05, out["backsub_vs_geom_deg"])
    add("verdict_calibrated", out["verdict"] == "CALIBRATED", out["verdict"])
    # Negative control: synthesize a stream measured under OFFICIAL_MOUNT, then solve
    # with the WRONG baseline (q_cur). Back-substitution must fail loudly.
    u_geom = cal.world_up_in_head(ev["joints15"][5:9], out["gravity_trunk_geom_g"])
    s_up_true = cal.qrot(cal.qconj(cur), cal.vnorm(ev["accel_head_mean_mps2"]))
    a_official = cal.qrot(cal.OFFICIAL_MOUNT, s_up_true)
    bad = cal.solve_single_pose_min_rotation(ev["joints15"][5:9],
                                             out["gravity_trunk_geom_g"],
                                             a_official, cur)
    bad_err = math.degrees(math.acos(max(-1.0, min(1.0, cal.vdot(
        cal.qrot(bad["mount"], s_up_true), u_geom)))))
    add("negative_wrong_baseline_red", bad_err > 30.0, round(bad_err, 4))
    ok = all(c["ok"] for c in checks)
    return {"ok": ok, "passed": sum(c["ok"] for c in checks),
            "total": len(checks), "checks": checks}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--evidence")
    p.add_argument("--out")
    p.add_argument("--current-mount", default="auto",
                   help="'auto' reads head_imu.rs, or four comma-separated floats w,x,y,z")
    p.add_argument("--json", action="store_true")
    p.add_argument("--selftest", action="store_true")
    a = p.parse_args()
    if a.selftest:
        r = selftest()
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r["ok"] else 1
    if not a.evidence:
        p.error("--evidence is required unless --selftest")
    cur = None if a.current_mount == "auto" else [float(x) for x in a.current_mount.split(",")]
    ev = json.load(open(a.evidence, encoding="utf-8"))
    out = solve(ev, cur)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2) if a.json else
          json.dumps({k: v for k, v in out.items() if k not in ("joints15", "solution")},
                     ensure_ascii=False, indent=2))
    return 0 if out["verdict"] == "CALIBRATED" else 1


if __name__ == "__main__":
    sys.exit(main())
