#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pool multi-batch five-pose head_imu calibration into one absolute MOUNT quaternion.

Why (2026-12-24 closed): each batch's `accel_head_mean_mps2` is already transformed by
the board's MOUNT in service AT CAPTURE TIME.  Solving batches with a single `old`
silently mixes frames (12-23 calib batch was captured under PRE_CALIB_MOUNT, later
batches under IN_SERVICE_MOUNT) and produced a spurious 5.5 deg batch disagreement.
Undo EACH batch's own capture-time MOUNT to recover raw sensor vectors, then run one
global Kabsch to obtain the absolute sensor->head MOUNT quaternion.

First-hand: md_calib_head_solve_kabsch.py (Horn 4x4 / Jacobi Kabsch, synthetic
recovery 0.0 deg), fanhao docs/HD1910-20261012-夜-IMU校准与首次迈步.md §4.4-§4.6
(five-pose HOME FK reference, <=5 deg residual criterion).

Usage:
  python md_mount_yaw_pooled_solve.py --selftest
  python md_mount_yaw_pooled_solve.py --out ../mount_yaw_pooled_20261224.json
"""
import argparse
import json
import math
import sys
from pathlib import Path

import md_calib_head_solve_kabsch as k
import md_home_mount_calib as cal

PRE_CALIB_MOUNT = k.PRE_CALIB_MOUNT
IN_SERVICE_MOUNT = k.IN_SERVICE_MOUNT
OFFICIAL_MOUNT = k.OFFICIAL_MOUNT
EV = Path(__file__).resolve().parent.parent  # .workbuddy/evidence/

# (name, file, MOUNT in service at capture time)
BATCHES = [
    ("1223_calib", "calib_head_multipose_board_20261223.json", PRE_CALIB_MOUNT),
    ("1223_verify", "calib_head_verify_board_20261223.json", IN_SERVICE_MOUNT),
    ("1224_b3", "calib_head_batch3_20261224.json", IN_SERVICE_MOUNT),
    ("1224_b4", "calib_head_batch4_20261224.json", IN_SERVICE_MOUNT),
]


def load_batches(specs=BATCHES):
    out = []
    for name, fname, old in specs:
        p = EV / fname
        data = json.loads(p.read_text(encoding="utf-8"))
        poses = [x for x in data["poses"] if x.get("ok")]
        out.append((name, old, poses))
    return out


def pairs_of(poses, old, refs=None):
    refs = k.default_refs() if refs is None else refs
    out = []
    for p in poses:
        s_raw = cal.vnorm(p["accel_head_mean_mps2"])
        s_sensor = cal.qrot(cal.qconj(old), s_raw)
        for ref in refs:
            out.append((s_sensor, k.expected_up(p, ref)))
    return out


def residual_deg(poses, old, q, refs=None):
    refs = k.default_refs() if refs is None else refs
    out = {}
    for ref in refs:
        angs = []
        for p in poses:
            s_sensor = cal.qrot(cal.qconj(old), cal.vnorm(p["accel_head_mean_mps2"]))
            u = k.expected_up(p, ref)
            v = cal.qrot(q, s_sensor)
            dot = max(-1.0, min(1.0, sum(a * b for a, b in zip(v, u))))
            angs.append(math.degrees(math.acos(dot)))
        out[ref] = {"mean_deg": round(sum(angs) / len(angs), 4),
                    "max_deg": round(max(angs), 4),
                    "per_pose_deg": [round(a, 4) for a in angs]}
    return out


def solve(specs=BATCHES):
    batches = load_batches(specs)
    all_pairs = []
    per_batch = {}
    for name, old, poses in batches:
        pr = pairs_of(poses, old)
        all_pairs.extend(pr)
        q, _, sv = k.kabsch_rot(pr)
        per_batch[name] = {"mount": [round(x, 6) for x in q],
                           "singular_values": [round(x, 5) for x in sv],
                           "n_poses": len(poses)}
    q_all, _, sv_all = k.kabsch_rot(all_pairs)
    names = list(per_batch)
    angles = {}
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            angles[f"{names[i]}__{names[j]}"] = round(
                k.angle_deg(per_batch[names[i]]["mount"], per_batch[names[j]]["mount"]), 4)
    scores = {}
    for name, old, poses in batches:
        scores[name] = residual_deg(poses, old, q_all)
    return {
        "method": "pooled_multi_batch_full_3d_horn_kabsch_capture_time_mount_undo",
        "mount": [round(x, 6) for x in q_all],
        "singular_values": [round(x, 5) for x in sv_all],
        "condition_number": round(sv_all[0] / sv_all[-1], 2),
        "n_batches": len(batches),
        "n_poses": sum(len(p) for _, _, p in batches),
        "n_pairs": len(all_pairs),
        "per_batch_solve": per_batch,
        "pairwise_angle_deg": angles,
        "max_pairwise_angle_deg": max(angles.values()),
        "pooled_residuals_deg": scores,
        "max_residual_deg": max(v["max_deg"] for sc in scores.values() for v in sc.values()),
        "in_service_mount": IN_SERVICE_MOUNT,
        "official_mount_negative_control": residual_deg(
            batches[-1][2], batches[-1][1], OFFICIAL_MOUNT),
    }


def selftest():
    r = solve()
    checks = [
        ("four_batches", r["n_batches"] == 4 and r["n_poses"] == 20),
        ("rank3_observable", r["condition_number"] < 1000),
        ("pairwise_under_5deg", r["max_pairwise_angle_deg"] < 5.0),
        ("max_residual_under_5deg", r["max_residual_deg"] <= 5.0),
        ("pooled_beats_in_service", r["max_residual_deg"] < 6.0),
        ("official_mount_red", max(v["max_deg"] for v in r["official_mount_negative_control"].values()) > 45.0),
        ("unit_quat", abs(sum(x * x for x in r["mount"]) - 1.0) < 1e-4),
        ("kabsch_synthetic_exact", k.selftest()),
    ]
    for name, ok in checks:
        print(("[PASS] " if ok else "[FAIL] ") + name)
    print("SELFTEST %d/%d %s" % (sum(x[1] for x in checks), len(checks),
                                  "ALL_PASS" if all(x[1] for x in checks) else "FAIL"))
    return all(x[1] for x in checks)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.selftest:
        return 0 if selftest() else 1
    r = solve()
    text = json.dumps(r, ensure_ascii=False, indent=2) + "\n"
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
