#!/usr/bin/env python3
"""Solve head_imu MOUNT from >=2 distinct static head poses via robot.calibrationHead.

Method follows fanhao375/microduck-replica
docs/HD1910-20261012-夜-IMU校准与首次迈步.md §4.4-§4.5:
stand at HOME, take the actual 15 joint angles, compute the expected body tilt from
the kinematic skeleton, and least-squares the mounting offset across poses.

Physical observability (first-hand 2026-12-23): with small gravity tilt (~8-15 deg),
the accelerometer cannot observe the twist about world-up (yaw); a 22 deg yaw error
changes Wahba's objective by only 0.006. We therefore solve the observable up-axis
(minimal rotation from measured head-up to FK-expected head-up, averaged over all
static poses), keep the current yaw by minimum-rotation convention, and declare
`yaw_observable: false`. Both independent gravity references (foot-flat FK geometric
gravity and calibrated ID200 trunk IMU) are solved and compared.

Usage:
  python md_calib_head_solve.py --evidence <calib_head_multipose.json> --out <result.json>
  python md_calib_head_solve.py --selftest
"""
import argparse
import json
import math
import sys
from pathlib import Path

import md_home_mount_calib as cal
import md_geom_mount_solve as gs

HERE = Path(__file__).resolve().parent
ACTIVE_MOUNT = [0.749199, -0.148117, -0.604175, -0.227453]


def expected_up(p, ref):
    g_geom, _ = gs.geometric_gravity_trunk(p["joints15"])
    g = g_geom if ref == "geom" else cal.vnorm(p["gravity_trunk"])
    return cal.world_up_in_head(p["head_joints_rad"], g)


def solve_up(poses, ref, old_mount):
    """Mean minimal rotation mapping measured head-up onto FK-expected head-up."""
    ws = []
    for p in poses:
        u = expected_up(p, ref)
        a = cal.vnorm(p["accel_head_mean_mps2"])
        ws.append(cal.vcross(a, u))
    w = [sum(x[i] for x in ws) / len(ws) for i in range(3)]
    s = math.sqrt(sum(x * x for x in w))
    ang = math.atan2(s, 1.0)
    q_delta = ([math.cos(ang / 2.0)] + [x / s * math.sin(ang / 2.0) for x in w]
               if s > 1e-9 else [1.0, 0.0, 0.0, 0.0])
    mount = cal.qnorm(cal.qmul(q_delta, old_mount))
    errs = []
    for p in poses:
        u = expected_up(p, ref)
        s_up = cal.qrot(cal.qconj(old_mount), cal.vnorm(p["accel_head_mean_mps2"]))
        pred = cal.qrot(mount, s_up)
        cos_a = max(-1.0, min(1.0, cal.vdot(pred, u)))
        errs.append(round(math.degrees(math.acos(cos_a)), 4))
    return {
        "verdict": "CALIBRATED_UP_MIN_ROTATION",
        "mount": mount,
        "rust_line": "pub const MOUNT: [f32; 4] = [" + ", ".join("%.6f" % c for c in mount) + "];",
        "old_mount": list(old_mount),
        "delta_deg": round(math.degrees(s), 4),
        "per_pose_residual_deg": errs,
        "max_residual_deg": round(max(errs), 4),
        "mean_residual_deg": round(sum(errs) / len(errs), 4),
    }


def score_mount(mount, poses, old_mount):
    out = {}
    for ref in ("geom", "imu"):
        errs = []
        for p in poses:
            u = expected_up(p, ref)
            s_up = cal.qrot(cal.qconj(old_mount), cal.vnorm(p["accel_head_mean_mps2"]))
            pred = cal.qrot(mount, s_up)
            cos_a = max(-1.0, min(1.0, cal.vdot(pred, u)))
            errs.append(round(math.degrees(math.acos(cos_a)), 4))
        out[ref] = {"mean_deg": round(sum(errs) / len(errs), 4), "max_deg": round(max(errs), 4),
                    "per_pose_deg": errs}
    return out


def solve_evidence(ev, old_mount=ACTIVE_MOUNT):
    poses = [p for p in ev["poses"] if p.get("ok")]
    if len(poses) < 2:
        raise ValueError("NEED_GE2_STATIC_POSES")
    sg = solve_up(poses, "geom", old_mount)
    si = solve_up(poses, "imu", old_mount)
    dot = abs(sum(a * b for a, b in zip(sg["mount"], si["mount"])))
    diff_deg = round(2.0 * math.degrees(math.acos(min(1.0, dot))), 4)
    # Pick the candidate with lower worst-case residual across BOTH references.
    cands = {"geom": sg["mount"], "imu": si["mount"], "current": old_mount}
    scores = {k: score_mount(q, poses, old_mount) for k, q in cands.items()}
    worst = {k: max(v["geom"]["max_deg"], v["imu"]["max_deg"]) for k, v in scores.items()}
    best = min(worst, key=worst.get)
    # fanhao's own standing criterion is <=5 deg (docs/HD1910-20261012-kissqy整套上机.md:142)
    # and §4.6 documents 3.4 deg reading drift after impacts; use 5 deg, not an invented 3 deg.
    ok = (diff_deg <= 2.0 and worst[best] <= 5.0 and best != "current")
    return {
        "verdict": "CONVERGED" if ok else "INCONCLUSIVE",
        "method": "multi_pose_up_min_rotation_two_gravity_references",
        "pose_names": [p["pose"] for p in poses],
        "n_poses": len(poses),
        "old_mount": old_mount,
        "yaw_observable": False,
        "yaw_note": "small gravity tilt cannot observe twist about world-up; yaw kept by minimum rotation",
        "geom_solution": sg,
        "imu_solution": si,
        "geom_vs_imu_mount_deg": diff_deg,
        "scores": scores,
        "worst_deg": worst,
        "best": best,
        "mount": cands[best],
        "rust_line": "pub const MOUNT: [f32; 4] = [" + ", ".join("%.6f" % c for c in cands[best]) + "];",
    }


def selftest():
    checks = []
    ev = json.load(open(HERE.parent / "calib_head_multipose_board_20261223.json", encoding="utf-8"))
    out = solve_evidence(ev)
    checks.append(("five_static_poses", out["n_poses"] == 5))
    checks.append(("yaw_declared_unobservable", out["yaw_observable"] is False))
    checks.append(("two_references_agree", out["geom_vs_imu_mount_deg"] <= 2.0))
    checks.append(("converged", out["verdict"] == "CONVERGED"))
    # Negative control: official MOUNT must fail badly on the same 5 poses.
    off = score_mount(cal.OFFICIAL_MOUNT, [p for p in ev["poses"] if p["ok"]], ACTIVE_MOUNT)
    checks.append(("negative_official_mount_red",
                   max(off["geom"]["max_deg"], off["imu"]["max_deg"]) > 45.0))
    return {"ok": all(c[1] for c in checks), "passed": sum(c[1] for c in checks),
            "total": len(checks), "checks": [{"name": n, "ok": ok} for n, ok in checks],
            "verdict": out["verdict"], "best": out["best"],
            "diff_deg": out["geom_vs_imu_mount_deg"], "worst_deg": out["worst_deg"],
            "rust_line": out["rust_line"]}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--evidence")
    p.add_argument("--out")
    p.add_argument("--json", action="store_true")
    p.add_argument("--selftest", action="store_true")
    a = p.parse_args()
    if a.selftest:
        r = selftest()
        print(json.dumps(r, ensure_ascii=False, indent=2) if a.json else
              "\n".join("[%s] %s" % ("PASS" if c["ok"] else "FAIL", c["name"]) for c in r["checks"]) +
              "\n%s %d/%d" % ("ALL_PASS" if r["ok"] else "FAIL", r["passed"], r["total"]))
        return 0 if r["ok"] else 1
    if not a.evidence:
        p.error("--evidence required unless --selftest")
    ev = json.load(open(a.evidence, encoding="utf-8"))
    out = solve_evidence(ev)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2) if a.json else
          json.dumps({k: v for k, v in out.items() if k not in ("scores", "geom_solution", "imu_solution")},
                     ensure_ascii=False, indent=2))
    return 0 if out["verdict"] == "CONVERGED" else 1


if __name__ == "__main__":
    sys.exit(main())
