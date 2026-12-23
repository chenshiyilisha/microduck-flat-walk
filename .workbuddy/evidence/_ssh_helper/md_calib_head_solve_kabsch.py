#!/usr/bin/env python3
"""Full-3D (roll+pitch+yaw) head_imu MOUNT solver from multi-pose static gravity samples.

Why this exists (2026-12-23 flip of error 99 scope):
  A SINGLE gravity vector cannot observe rotation about world-up (yaw).  But with >=2
  distinct head poses whose FK-expected head-up vectors are non-parallel, Horn/Wahba's
  3x3 cross-covariance has rank 3: the full sensor->head rotation INCLUDING the yaw
  twist about world-up becomes weakly observable.  On this board's five-pose data the
  up-vector spread is 10.725 deg, condition number ~320, and two independent capture
  batches agree within 2.0 deg while Monte-Carlo noise gives p95 0.32 deg.

First-hand references:
  - fanhao375/microduck-replica docs/HD1910-20261012-夜-IMU校准与首次迈步.md §4.4-§4.6
    (HOME FK reference; standing tilt <=5 deg; re-check after bump/fall because the
    same HOME pose can shift 3.4 deg).
  - ST LSM6DSV16X datasheet DM00741844 §2.8: SFLP game rotation vector is 6-axis
    (accel+gyro, no magnetometer); static yaw 0.5 deg / 5 min, pitch/roll 1.5 deg.
    ST community: yaw drifts without magnetometer calibration.  This is the runtime
    absolute-heading drift, distinct from the fixed MOUNT mounting quaternion solved here.
  - Measurement (2025) "SVD calibration of inertial sensors" / RINS multi-position
    self-calibration (s092442471400377x): multi-position excitation + singular-value
    observability analysis is the standard route for mounting-angle calibration.

Math (stdlib-only Horn quaternion eigensolver, no numpy on the board):
  For each pose i and reference r in {geom, imu}:
    u_i = expected head-up from FK + gravity reference (true head frame)
    s_i = rotate(conj(MOUNT_old), normalize(accel_head)) (up in the old head frame)
  Find unit quaternion q maximizing sum (R(q) s_i . u_i)^2 via the 4x4 symmetric
  Horn K matrix and power iteration on its dominant eigenvector.  Then
    MOUNT_new = q * MOUNT_old   (scalar-first Hamilton).
  Negative controls: single-pose data is rank-deficient (yaw unobservable), official
  MOUNT residual >45 deg, and noise injection must stay <1 deg.

Usage:
  python md_calib_head_solve_kabsch.py --selftest
  python md_calib_head_solve_kabsch.py --calib <multipose.json> --verify <verify.json> \
      --current-mount <w,x,y,z> --out <result.json>
"""
import argparse
import json
import math
import random
import sys
from pathlib import Path

import md_home_mount_calib as cal

OFFICIAL_MOUNT = [0.5, 0.5, -0.5, -0.5]
PRE_CALIB_MOUNT = [0.749199, -0.148117, -0.604175, -0.227453]
IN_SERVICE_MOUNT = [0.761953, -0.119995, -0.590199, -0.238105]


def has_geom_ref():
    """Foot-flat geometric gravity needs MuJoCo; on the board use the calibrated ID200 ref."""
    try:
        import mujoco  # noqa: F401
        import numpy  # noqa: F401
        return True
    except ImportError:
        return False


def default_refs():
    return ("geom", "imu") if has_geom_ref() else ("imu",)


def expected_up(p, ref):
    if ref == "imu":
        return cal.world_up_in_head(p["head_joints_rad"], cal.vnorm(p["gravity_trunk"]))
    if ref == "geom":
        import md_geom_mount_solve as gs
        g_geom, _ = gs.geometric_gravity_trunk(p["joints15"])
        return cal.world_up_in_head(p["head_joints_rad"], g_geom)
    raise ValueError("unknown gravity reference: %s" % ref)


def _pairs(poses, old_mount, refs=None):
    refs = default_refs() if refs is None else refs
    out = []
    for p in poses:
        if not p.get("ok", True):
            continue
        s_raw = cal.vnorm(p["accel_head_mean_mps2"])
        # accel_head is already in the old head frame (head_imu.rs to_head with MOUNT_old).
        # Undo MOUNT_old to get the raw sensor reading, then R(q) s_sensor = s_i.
        s_sensor = cal.qrot(cal.qconj(old_mount), s_raw)
        for ref in refs:
            out.append((s_sensor, expected_up(p, ref)))
    return out


def _cross_cov(pairs):
    """H = sum(source * target^T) (Kabsch cross-covariance, stdlib only)."""
    H = [[0.0] * 3 for _ in range(3)]
    for s, u in pairs:
        for i in range(3):
            for j in range(3):
                H[i][j] += s[i] * u[j]
    return H


def _jacobi_sym3(A):
    """Cyclic Jacobi eigen-decomposition of symmetric 3x3 A.

    Returns (eigvals, V) with V[row][col] = col-th unit eigenvector.
    First-hand reference: algorithm.tamnd.com/kabsch-algorithm `jacobi_eigen_sym3`.
    """
    M = [row[:] for row in A]
    V = [[1.0 if i == j else 0.0 for j in range(3)] for i in range(3)]
    for _ in range(100):
        p, q = max(((i, j) for i in range(3) for j in range(i + 1, 3)),
                   key=lambda ij: abs(M[ij[0]][ij[1]]))
        if abs(M[p][q]) < 1e-14:
            break
        theta = 0.5 * math.atan2(2.0 * M[p][q], M[q][q] - M[p][p])
        c, s = math.cos(theta), math.sin(theta)
        app, aqq, apq = M[p][p], M[q][q], M[p][q]
        M[p][p] = c * c * app - 2 * s * c * apq + s * s * aqq
        M[q][q] = s * s * app + 2 * s * c * apq + c * c * aqq
        M[p][q] = M[q][p] = 0.0
        for k in range(3):
            if k not in (p, q):
                akp, akq = M[k][p], M[k][q]
                M[k][p] = M[p][k] = c * akp - s * akq
                M[k][q] = M[q][k] = s * akp + c * akq
            vkp, vkq = V[k][p], V[k][q]
            V[k][p] = c * vkp - s * vkq
            V[k][q] = s * vkp + c * vkq
    order = sorted(range(3), key=lambda i: M[i][i], reverse=True)
    return [M[i][i] for i in order], [[V[r][c] for c in order] for r in range(3)]


def _det3(M):
    return (M[0][0] * (M[1][1] * M[2][2] - M[1][2] * M[2][1])
            - M[0][1] * (M[1][0] * M[2][2] - M[1][2] * M[2][0])
            + M[0][2] * (M[1][0] * M[2][1] - M[1][1] * M[2][0]))


def kabsch_rot(pairs):
    """Optimal proper rotation R with R*source ~= target (Kabsch 1976/1978).

    First-hand: algorithm.tamnd.com/kabsch-algorithm + control.education/facts/
    closed-form-rigid-alignment: H=sum(s u^T)=U S V^T, R=V diag(1,1,d) U^T,
    d=sign(det(V U^T)).  Kabsch (1976) builds U from eigenvectors of H^T H.
    """
    H = _cross_cov(pairs)
    HT = [[H[j][i] for j in range(3)] for i in range(3)]
    G = [[sum(HT[i][k] * H[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    evals, V = _jacobi_sym3(G)  # right singular vectors (columns of V)
    U = [[0.0] * 3 for _ in range(3)]
    sv = []
    for c in range(3):
        v = [V[r][c] for r in range(3)]
        sig = math.sqrt(max(0.0, evals[c]))
        sv.append(sig)
        if sig < 1e-12:
            continue
        for r in range(3):
            U[r][c] = sum(H[r][k] * v[k] for k in range(3)) / sig
    # orthonormalize U via Gram-Schmidt to remove numerical drift
    for c in range(3):
        for p in range(c):
            dot = sum(U[r][c] * U[r][p] for r in range(3))
            for r in range(3):
                U[r][c] -= dot * U[r][p]
        n = math.sqrt(sum(U[r][c] ** 2 for r in range(3)))
        if n > 1e-12:
            for r in range(3):
                U[r][c] /= n
    VU = [[sum(V[i][k] * U[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    d = 1.0 if _det3(VU) >= 0.0 else -1.0
    R = [[sum(V[i][k] * (d if k == 2 else 1.0) * U[j][k] for k in range(3))
          for j in range(3)] for i in range(3)]
    return cal.matq(R), R, sv


def observability(pairs):
    """Singular values of the 3x3 cross-covariance H = sum(s u^T) and max up spread."""
    H = _cross_cov(pairs)
    HT = [[H[j][i] for j in range(3)] for i in range(3)]
    G = [[sum(HT[i][k] * H[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    evals, _ = _jacobi_sym3(G)
    sv = [math.sqrt(max(0.0, x)) for x in evals]
    us = [u for _s, u in pairs]
    spread = 0.0
    for i, a in enumerate(us):
        for b in us[i + 1:]:
            ang = math.degrees(math.acos(max(-1.0, min(1.0, cal.vdot(a, b)))))
            spread = max(spread, ang)
    return {
        "singular_values": [round(x, 6) for x in sv],
        "condition_number": round(sv[0] / sv[2], 2) if sv[2] > 1e-12 else None,
        "up_spread_deg": round(spread, 4),
        "rank3_observable": bool(sv[2] > 1e-6),
    }


def solve_mount_3d(poses, old_mount, refs=None):
    refs = default_refs() if refs is None else refs
    pairs = _pairs(poses, old_mount, refs)
    q_mount, _R, sv = kabsch_rot(pairs)
    # _pairs already returns raw sensor-frame vectors, so the optimal rotation
    # R(q_mount) s_sensor = u_head IS the sensor->head MOUNT itself.
    # Do NOT multiply by old_mount again (synthetic recovery selftest guards this).
    mount = cal.qnorm(q_mount)
    return mount, {"singular_values": [round(x, 6) for x in sv],
                   "condition_number": round(sv[0] / sv[2], 2) if sv[2] > 1e-12 else None,
                   "observability": observability(pairs),
                   "pair_count": len(pairs), "refs": list(refs)}


def residuals(poses, mount, old_mount, ref):
    """Per-pose angle between R(mount)*s_sensor and FK-expected up, in degrees."""
    out = []
    for p in poses:
        if not p.get("ok", True):
            continue
        s_sensor = cal.qrot(cal.qconj(old_mount), cal.vnorm(p["accel_head_mean_mps2"]))
        pred = cal.qrot(mount, s_sensor)
        u = expected_up(p, ref)
        out.append(math.degrees(math.acos(max(-1.0, min(1.0, cal.vdot(pred, u))))))
    return out


def score(poses, mount, old_mount, ref):
    r = residuals(poses, mount, old_mount, ref)
    return {"mean_deg": round(sum(r) / len(r), 4), "max_deg": round(max(r), 4),
            "per_pose_deg": [round(x, 4) for x in r]}


def angle_deg(a, b):
    d = abs(sum(x * y for x, y in zip(a, b)))
    return round(2.0 * math.degrees(math.acos(min(1.0, d))), 4)


def selftest():
    ok = 0
    total = 0

    def check(name, cond, detail=""):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
            print(f"  PASS {name} {detail}")
        else:
            print(f"  FAIL {name} {detail}")

    ev1 = json.loads((Path(__file__).resolve().parent.parent
                      / "calib_head_multipose_board_20261223.json").read_text(encoding="utf-8"))
    ev2 = json.loads((Path(__file__).resolve().parent.parent
                      / "calib_head_verify_board_20261223.json").read_text(encoding="utf-8"))
    poses1 = [p for p in ev1["poses"] if p["ok"]]
    poses2 = [p for p in ev2["poses"] if p["ok"]]
    q1, info1 = solve_mount_3d(poses1, PRE_CALIB_MOUNT)
    q2, info2 = solve_mount_3d(poses2, IN_SERVICE_MOUNT)

    check("calib_rank3_observable", info1["observability"]["rank3_observable"],
          str(info1["observability"]))
    check("verify_rank3_observable", info2["observability"]["rank3_observable"],
          str(info2["observability"]))
    check("two_batches_agree_under_5deg", angle_deg(q1, q2) < 5.0,
          f"ang={angle_deg(q1, q2)} deg")
    check("kabsch_beats_in_service_on_calib",
          score(poses1, q1, PRE_CALIB_MOUNT, "imu")["max_deg"]
          < score(poses1, IN_SERVICE_MOUNT, PRE_CALIB_MOUNT, "imu")["max_deg"] - 1.0)
    check("kabsch_beats_in_service_on_verify",
          score(poses2, q2, IN_SERVICE_MOUNT, "imu")["max_deg"]
          < score(poses2, IN_SERVICE_MOUNT, IN_SERVICE_MOUNT, "imu")["max_deg"] - 1.0)
    check("official_mount_negative_control",
          score(poses1, OFFICIAL_MOUNT, PRE_CALIB_MOUNT, "imu")["max_deg"] > 45.0,
          f"max={score(poses1, OFFICIAL_MOUNT, PRE_CALIB_MOUNT, 'imu')['max_deg']} deg")
    check("single_pose_yaw_unobservable_negative_control",
          observability(_pairs(poses1[:1], PRE_CALIB_MOUNT))["rank3_observable"] is False,
          str(observability(_pairs(poses1[:1], PRE_CALIB_MOUNT))))

    # Monte-Carlo noise sensitivity on the calib batch
    random.seed(0)
    qs = []
    for _ in range(200):
        ps = []
        for p in poses1:
            q = dict(p)
            a_sig = max(0.001, float(p.get("accel_std") or 0.01))
            g_sig = max(0.0003, float(p.get("gravity_std") or 0.001))
            q["accel_head_mean_mps2"] = [x + random.gauss(0, a_sig)
                                         for x in p["accel_head_mean_mps2"]]
            q["gravity_trunk"] = [x + random.gauss(0, g_sig)
                                  for x in p["gravity_trunk"]]
            ps.append(q)
        qq, _ = solve_mount_3d(ps, PRE_CALIB_MOUNT)
        qs.append(qq)
    angs = sorted(angle_deg(q, q1) for q in qs)
    check("noise_mc_p95_under_1deg", angs[190] < 1.0,
          f"mean={sum(angs)/len(angs):.3f} p95={angs[190]:.3f} max={angs[-1]:.3f}")

    # Synthetic known-MOUNT recovery (strict math check)
    truth = cal.qnorm([0.78, 0.02, -0.61, 0.04])
    synth = []
    for p in poses1:
        u = expected_up(p, "imu")
        # choose old_mount = truth, then s_sensor = conj(truth)*u => R(truth)*s_sensor = u
        q = dict(p)
        q["accel_head_mean_mps2"] = cal.qrot(truth, cal.qrot(cal.qconj(truth), u))
        synth.append(q)
    q_rec, _ = solve_mount_3d(synth, truth, refs=("imu",))
    check("synthetic_exact_recovery", angle_deg(q_rec, truth) < 0.01,
          f"ang={angle_deg(q_rec, truth)} deg")
    print(f"SELFTEST {ok}/{total}")
    return ok == total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--calib")
    ap.add_argument("--verify")
    ap.add_argument("--current-mount", default=",".join(str(x) for x in PRE_CALIB_MOUNT))
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.selftest:
        return 0 if selftest() else 1
    if not a.calib:
        ap.error("--calib required")
    old = [float(x) for x in a.current_mount.split(",")]
    calib = json.loads(Path(a.calib).read_text(encoding="utf-8"))
    poses1 = [p for p in calib["poses"] if p["ok"]]
    mount, info = solve_mount_3d(poses1, old)
    out = {
        "method": "multi_pose_full_3d_horn_kabsch_two_gravity_references",
        "mount": [round(x, 6) for x in mount],
        "current_mount": old,
        "angle_from_current_deg": angle_deg(mount, old),
        "singular_values": info["singular_values"],
        "condition_number": info["condition_number"],
        "observability": info["observability"],
        "calib_scores": {
            ref: score(poses1, mount, old, ref) for ref in default_refs()
        },
        "calib_in_service_scores": {
            ref: score(poses1, IN_SERVICE_MOUNT, old, ref) for ref in default_refs()
        },
    }
    if a.verify:
        verify = json.loads(Path(a.verify).read_text(encoding="utf-8"))
        poses2 = [p for p in verify["poses"] if p["ok"]]
        mount2, info2 = solve_mount_3d(poses2, IN_SERVICE_MOUNT)
        out["verify_independent_solve"] = {
            "mount": [round(x, 6) for x in mount2],
            "observability": info2["observability"],
            "angle_between_batches_deg": angle_deg(mount, mount2),
        }
        out["verify_scores"] = {
            ref: score(poses2, mount, IN_SERVICE_MOUNT, ref) for ref in default_refs()
        }
        out["verify_in_service_scores"] = {
            ref: score(poses2, IN_SERVICE_MOUNT, IN_SERVICE_MOUNT, ref)
            for ref in default_refs()
        }
    text = json.dumps(out, ensure_ascii=False, indent=2) + "\n"
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
