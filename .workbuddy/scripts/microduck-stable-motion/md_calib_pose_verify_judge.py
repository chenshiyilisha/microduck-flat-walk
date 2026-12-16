#!/usr/bin/env python3
"""现场「人工核对 zero_raw 与折叠实物」判据化（2026-12-16）。

背景 / 缺口
-----------
状态卡 §0c（2026-12-15）标注一个未处理发现：板上标定已非样机 2281/2176 指纹，
`md_preflight_rezero` 因此输出 `NO_SAMPLE_FINGERPRINT -> CHECK_MANUAL_CALIB`
并打印「先人工核对 zero_raw 与实物」——但这一步此前**纯靠现场人肉眼**，
没有任何判据把「实测折叠姿态 + 当前 zero_raw/direction」做成可复核 go/no-go。
上一轮 `md_stand_walk_readiness` 的 R6 里 sample_fingerprint=null 即此 UNVERIFIED 来源。

一手依据（全部逐字锚，selfcheck 验证未漂移）
---------------------------------------------
1. fanhao375/microduck-replica 踩坑记录.md:181：
   「角度 = (读数 − 零位) × 方向 × 2π/4096 ... 跟实物姿势对上了才能上力。没对之前别点 HOME。」
2. 同文档 :515：「摔狠了、碰过 IMU、换过线以后 ... 偏差超过 1°～2° 就重新校准。」
3. md_rezero_0x0b.py:711：「fold=摆官方折叠校成FOLD_TARGETS(TOML zero，fanhao推荐)」
   —— fold 基准下，0x0B 校准把当前折叠姿态写为 zero，故 TOML zero_raw == FOLD_TARGETS，
      正确的 zero_raw 下折叠姿态反算角 θ≈0。
4. md_rezero_0x0b.py:58-59 / md_calib_forensics.py:65-69：FOLD_TARGETS 与站姿 raw 参考。
5. md_rezero_0x0b.py:53：`CALIB_TOL = 2`（一手 server.py:497，校准到位容差 2 步）。
6. fanhao directions.json / 踩坑记录.md:138：15 颗方向全 −1。

判据命题
---------
现场摆官方折叠姿态（趴平、膝贴大腿、头颈摆正），实测 15 关节 raw，连同当前
calibration 的 zero_raw/direction 送入。用一手公式反算每关节角 θ_i。若 zero_raw
正确（在该折叠基准校准过），则所有 θ_i 应接近 0（≤ 一手容差）；若 zero_raw 仍是
样机值/坏值，某些 θ_i 会显著偏离 0 甚至超机械限位。

  - FOLD_POSE_ZERO_CONSISTENT : 全部关节在容差内 → 可继续（≠零位已校、≠可上力）
  - FOLD_POSE_ZERO_MISMATCH   : 有关节超容差/超限位/样机指纹命中 → 停，先重校
  - UNVERIFIED                : 缺 raw / 缺 zero_raw / 关节数≠15 / 坏输入（Absent not evidence）

诚实边界（恒真，不随 verdict 变）
---------------------------------
can_claim_zero_calibrated / can_claim_stands / can_claim_walks / can_claim_pose_correct 恒 false。
本判据是「人工核对」的**辅助证据**：过了只说明「折叠实测与当前 zero 配置自洽」，
不等于零位已物理校正、不等于站得稳/走得动、不等于可上力/HOME。
全程离线只读，零板写零 intent 零 torque 零 HOME 零 0x0B，ship_verdict=NOT_SHIPPABLE。

用法
----
  python md_calib_pose_verify_judge.py --selftest
  python md_calib_pose_verify_judge.py --input FOLD_POSE.json [--out OUT.json] [--json]
  python md_calib_pose_verify_judge.py --example > FOLD_POSE.example.json

FOLD_POSE.json 格式：
  {
    "basis": "fold",
    "observed_raw": {"20":1952,"21":3998,...},   # 现场折叠实测 15 关节读数
    "zero_raw":     {"20":1025,"21":2176,...},   # 当前 calibration.toml 的 zero_raw
    "direction":    {"20":-1,"21":-1,...}         # 当前 direction（缺省按全 -1）
  }
"""
import argparse
import json
import math
import sys
from pathlib import Path

TWO_PI = 2.0 * math.pi
TICKS = 4096

IDS = [20, 21, 22, 23, 24, 30, 31, 32, 33, 34, 10, 11, 12, 13, 14]
NAMES = {
    20: "left_hip_yaw", 21: "left_hip_roll", 22: "left_hip_pitch",
    23: "left_knee", 24: "left_ankle", 30: "neck_pitch", 31: "head_pitch",
    32: "head_yaw", 33: "head_roll", 34: "mouth", 10: "right_hip_yaw",
    11: "right_hip_roll", 12: "right_hip_pitch", 13: "right_knee",
    14: "right_ankle",
}

# 一手锚：fold 基准校准后的 zero_raw（md_rezero_0x0b.py:58-59）
FOLD_ZERO = {pid: 2048 for pid in IDS}
FOLD_ZERO.update({22: 1025, 23: 1025, 12: 3071, 13: 3071})

# 一手锚：样机（kissqy R17 / fanhao 复刻镜像）错误 zero 指纹（踩坑记录.md:178-186、
# md_calib_forensics.py:61）。命中即判「仍是样机标定未换自己的」。
SAMPLE_ZERO = {20: 2281, 21: 2176, 34: 1372, 33: 1599}

# 一手容差：踩坑记录.md:515「偏差超过 1°～2° 就重新校准」。取 2° 作硬门，
# 1°~2° 之间记 WARN（软提示，不单独翻红，避免装配/打印件公差误伤）。
TOL_HARD_DEG = 2.0
TOL_SOFT_DEG = 1.0
# 机械限位（rad）：一手权威表 [min_rad,max_rad] 的宽口径边界，仅用于抓「反算角物理不可能」。
# 取 ±100° 作为 15 关节通用包络（fanhao 调试记录：腿目标打满 ±90°~±100° 属失控量级）。
LIMIT_DEG = 100.0

# 逐字一手锚（selfcheck 真读源文件验证，抹掉/改动一手文件即 FAIL）
# 路径相对本仓库根（由 selftest 从 __file__ 上溯定位）。
ANCHORS = [
    ("pitfall_angle_formula", "microduck-software/.upstream/replica/踩坑记录.md",
     "角度 = (读数 − 零位) × 方向 × 2π/4096"),
    ("pitfall_2deg", "microduck-software/.upstream/replica/踩坑记录.md",
     "偏差超过 1°～2° 就重新校准"),
    ("dir_all_minus1", "microduck-software/.upstream/replica/踩坑记录.md",
     "15 颗方向全取 −1"),
    ("fold_basis", ".workbuddy/scripts/microduck-stand-walk/md_rezero_0x0b.py",
     "fold=摆官方折叠校成FOLD_TARGETS(TOML zero，fanhao推荐)"),
    ("fold_22_23", ".workbuddy/scripts/microduck-stand-walk/md_rezero_0x0b.py",
     "FOLD_TARGETS.update({22: 1025, 23: 1025, 12: 3071, 13: 3071})"),
    ("calib_tol_2", ".workbuddy/scripts/microduck-stand-walk/md_rezero_0x0b.py",
     "CALIB_TOL = 2"),
]


def _repo_root():
    # 本文件在 <root>/.workbuddy/scripts/microduck-stable-motion/
    p = Path(__file__).resolve()
    for _ in range(4):
        p = p.parent
    return p


def _anchor_ok(rel_path, needle):
    """真读一手源文件，验证逐字锚在位（不是常量非空假自检）。"""
    try:
        txt = (_repo_root() / rel_path).read_text(encoding="utf-8", errors="replace")
        return needle in txt
    except OSError:
        return False


def _deg(raw, zero, direction):
    """一手公式 θ=(raw−zero)×dir×2π/4096，转角度。"""
    return math.degrees(direction * (raw - zero) * TWO_PI / TICKS)


def _as_int_map(obj):
    if not isinstance(obj, dict):
        return None
    out = {}
    for k, v in obj.items():
        try:
            out[int(k)] = int(v)
        except (ValueError, TypeError):
            return None
    return out


def judge(payload):
    checks = []
    rows = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    if not isinstance(payload, dict):
        return _finish("UNVERIFIED", checks, {}, [
            {"name": "input_type", "status": "UNVERIFIED",
             "detail": "输入不是 JSON 对象"}])

    obs = _as_int_map(payload.get("observed_raw"))
    zero = _as_int_map(payload.get("zero_raw"))
    dirs = _as_int_map(payload.get("direction"))
    basis = str(payload.get("basis", "")).strip().lower()

    if obs is None:
        add("observed_raw_present", "UNVERIFIED", "缺/坏 observed_raw（Absent not evidence）")
    if zero is None:
        add("zero_raw_present", "UNVERIFIED", "缺/坏 zero_raw（Absent not evidence）")
    if obs is None or zero is None:
        return _finish("UNVERIFIED", checks, {}, [])

    # direction 缺省按一手全 -1（踩坑记录.md:138）
    if dirs is None:
        dirs = {pid: -1 for pid in IDS}
        add("direction_default", "PASS", "direction 缺省 → 一手全 -1")
    else:
        add("direction_present", "PASS", "direction 由现场配置提供")

    # 关节完整性：必须覆盖 15 关节且无幽灵 ID（一手 IDS）
    missing = [pid for pid in IDS if pid not in obs or pid not in zero]
    extra = [pid for pid in obs if pid not in IDS]
    if missing or extra:
        add("joint_set_complete", "UNVERIFIED",
            "关节不齐或缺项：missing=%s extra=%s" % (missing, extra))
        return _finish("UNVERIFIED", checks, {}, [])
    add("joint_set_complete", "PASS", "15 关节齐全，无幽灵 ID")

    # basis 提示（折叠基准才适用「θ≈0」命题；非 fold 只记软提示不硬判）
    if basis and basis != "fold":
        add("basis_fold", "UNVERIFIED",
            "basis=%s 非 fold；本判据命题仅对官方折叠基准成立" % basis)
        return _finish("UNVERIFIED", checks, {}, [])
    add("basis_fold", "PASS", "basis=fold（或缺省按 fold 处理）")

    # 样机指纹命中 → 直接 MISMATCH（仍是 kissqy/fanhao 样机标定）
    sample_hits = []
    for pid, expected in SAMPLE_ZERO.items():
        tol = 15 if pid == 33 else 0  # 与 md_calib_forensics.fingerprint 一致
        if abs(zero.get(pid, -99999) - expected) <= tol:
            sample_hits.append({"id": pid, "expected": expected, "actual": zero[pid]})
    if len(sample_hits) >= 2:
        add("sample_zero_fingerprint", "FAIL",
            "命中样机 zero 指纹 >=2：%s（先换成自己的 zero/dir 再核对）" % sample_hits)
    else:
        add("sample_zero_fingerprint", "PASS",
            "未命中样机 zero 指纹（hits=%d）" % len(sample_hits))

    # 逐关节反算 θ，分硬门/软提示/限位
    hard = []
    soft = []
    limit = []
    for pid in IDS:
        th = _deg(obs[pid], zero[pid], dirs.get(pid, -1))
        rows.append({
            "id": pid, "joint": NAMES[pid], "observed_raw": obs[pid],
            "zero_raw": zero[pid], "direction": dirs.get(pid, -1),
            "theta_deg": round(th, 3),
        })
        if abs(th) > LIMIT_DEG:
            limit.append({"id": pid, "theta_deg": round(th, 2)})
        elif abs(th) > TOL_HARD_DEG:
            hard.append({"id": pid, "theta_deg": round(th, 2)})
        elif abs(th) > TOL_SOFT_DEG:
            soft.append({"id": pid, "theta_deg": round(th, 2)})

    if limit:
        add("theta_within_limit", "FAIL",
            "反算角超机械包络 ±%.0f°（物理不可能，zero 必错）：%s" % (LIMIT_DEG, limit))
    else:
        add("theta_within_limit", "PASS", "全部关节反算角在 ±%.0f° 内" % LIMIT_DEG)

    if hard:
        add("theta_near_fold_zero", "FAIL",
            "折叠姿态下 |θ|>%.1f°（一手 1~2° 容差）：%s" % (TOL_HARD_DEG, hard))
    else:
        add("theta_near_fold_zero", "PASS",
            "全部关节折叠反算角 |θ|≤%.1f°" % TOL_HARD_DEG)

    if soft:
        add("theta_soft_warn", "UNVERIFIED",
            "1°~2° 软提示区（不单独翻红，现场目视复核）：%s" % soft)
    else:
        add("theta_soft_warn", "PASS", "无关节落在 1°~2° 软提示区")

    stats = {
        "n_joints": len(rows),
        "tol_hard_deg": TOL_HARD_DEG,
        "tol_soft_deg": TOL_SOFT_DEG,
        "limit_deg": LIMIT_DEG,
        "max_abs_theta_deg": round(max((abs(r["theta_deg"]) for r in rows), default=0.0), 3),
        "sample_hits": sample_hits,
        "rows": rows,
    }
    return _finish("FOLD_POSE_ZERO_CONSISTENT", checks, stats, [])


def _finish(_verdict, checks, stats, extra):
    all_checks = list(checks) + list(extra)
    n_fail = sum(1 for c in all_checks if c["status"] == "FAIL")
    n_unver = sum(1 for c in all_checks if c["status"] == "UNVERIFIED")
    verdict = _verdict
    if n_fail:
        verdict = "FOLD_POSE_ZERO_MISMATCH"
    elif n_unver:
        verdict = "UNVERIFIED"
    return {
        "verdict": verdict,
        "n_pass": sum(1 for c in all_checks if c["status"] == "PASS"),
        "n_fail": n_fail,
        "n_unverified": n_unver,
        "checks": all_checks,
        "stats": stats,
        "can_claim_zero_calibrated": False,
        "can_claim_stands": False,
        "can_claim_walks": False,
        "can_claim_pose_correct": False,
        "can_claim_can_power_on": False,
        "ship_verdict": "NOT_SHIPPABLE",
        "note": ("辅助证据：通过仅表示折叠实测与当前 zero 配置自洽；"
                 "≠零位已校、≠可上力/HOME、≠站得稳/走得动。现场须目视确认后按执行单操作。"),
    }


def _synth_fold(*, zero=None, break_pid=None, drop_raw=None, wrong_dir_pid=None,
                sample=False, raw_offset=0):
    """合成现场折叠实测：正确 zero==FOLD_ZERO 时，实测 raw 应≈zero → θ≈0。"""
    z = dict(FOLD_ZERO)
    if sample:
        z[20] = SAMPLE_ZERO[20]
        z[21] = SAMPLE_ZERO[21]
    obs = {pid: z[pid] + raw_offset for pid in IDS}
    dirs = {pid: -1 for pid in IDS}
    if break_pid is not None:
        obs[break_pid] = z[break_pid] + 40  # ≈ +35°，硬门必红
    if wrong_dir_pid is not None:
        dirs[wrong_dir_pid] = 1
    p = {"basis": "fold", "observed_raw": obs, "zero_raw": z, "direction": dirs}
    if drop_raw is not None:
        p["observed_raw"].pop(drop_raw, None)
    if zero is not None:
        p["zero_raw"] = zero
    return p


def selftest() -> int:
    checks = []

    def add(name, ok):
        checks.append((name, bool(ok)))

    # 一手锚完整：真读一手源文件验证逐字原文在位（抹掉/改动即 FAIL，非假自检）
    for tag, rel, needle in ANCHORS:
        add("anchor_" + tag, _anchor_ok(rel, needle))

    r = judge(_synth_fold())
    add("clean_fold_consistent",
        r["verdict"] == "FOLD_POSE_ZERO_CONSISTENT" and r["n_fail"] == 0)

    # 负对照 1：一颗 raw 偏 40 步 → θ≈35° 超 2° 硬门 → MISMATCH
    bad = judge(_synth_fold(break_pid=22))
    add("neg_broken_angle_mismatch", bad["verdict"] == "FOLD_POSE_ZERO_MISMATCH" and
        any(c["name"] == "theta_near_fold_zero" and c["status"] == "FAIL"
            for c in bad["checks"]))

    # 负对照 2：样机 zero 指纹命中 → MISMATCH
    samp = judge(_synth_fold(sample=True, raw_offset=0))
    add("neg_sample_fingerprint_mismatch",
        samp["verdict"] == "FOLD_POSE_ZERO_MISMATCH" and
        any(c["name"] == "sample_zero_fingerprint" and c["status"] == "FAIL"
            for c in samp["checks"]))

    # 负对照 3：缺一颗 raw → UNVERIFIED（不假判 PASS）
    miss = judge(_synth_fold(drop_raw=21))
    add("neg_missing_raw_unverified", miss["verdict"] == "UNVERIFIED")

    # 负对照 4：非 fold 基准 → UNVERIFIED（命题不适用）
    nf = judge({**_synth_fold(), "basis": "pose"})
    add("neg_nonfold_unverified", nf["verdict"] == "UNVERIFIED")

    # 负对照 5：完全错误 zero（全 2048，而 fold 应为 1025/3071）→ 髋俯仰/膝 θ≈90° → MISMATCH
    wrongzero = {pid: 2048 for pid in IDS}
    wz = judge(_synth_fold(zero=wrongzero))
    add("neg_wrong_zero_all2048_mismatch",
        wz["verdict"] == "FOLD_POSE_ZERO_MISMATCH")

    # can_claim 恒 false（即使干净判也不可宣称）
    add("claims_always_false",
        all(not r[k] for k in ("can_claim_zero_calibrated", "can_claim_stands",
                                "can_claim_walks", "can_claim_pose_correct",
                                "can_claim_can_power_on")))

    ok = sum(1 for _n, v in checks if v)
    for name, v in checks:
        print("  %-4s %s" % ("PASS" if v else "FAIL", name))
    print("SELFTEST %d/%d %s" % (ok, len(checks), "ALL_PASS" if ok == len(checks) else "FAILED"))
    return 0 if ok == len(checks) else 2


def main():
    ap = argparse.ArgumentParser(description="现场折叠姿态↔zero_raw 人工核对判据化")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--input", help="现场折叠实测 JSON（见 --example）")
    ap.add_argument("--example", action="store_true", help="打印输入样例到 stdout")
    ap.add_argument("--out", help="结果 JSON 落盘路径")
    ap.add_argument("--json", action="store_true", help="stdout 打印完整 JSON")
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if a.example:
        print(json.dumps(_synth_fold(), ensure_ascii=False, indent=2))
        return 0
    if not a.input:
        print("需 --input 或 --selftest 或 --example", file=sys.stderr)
        return 1

    try:
        payload = json.loads(Path(a.input).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        payload = None
        err = str(e)
    r = judge(payload) if payload is not None else _finish(
        "UNVERIFIED", [], {}, [{"name": "file_readable", "status": "UNVERIFIED",
                                "detail": "读不到/解析不了: %s" % err}])
    text = json.dumps(r, ensure_ascii=False, indent=2)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    if a.json:
        print(text)
    else:
        print("VERDICT %s PASS %d FAIL %d UNVERIFIED %d claims_all_false" %
              (r["verdict"], r["n_pass"], r["n_fail"], r["n_unverified"]))
        for c in r["checks"]:
            if c["status"] in ("FAIL", "UNVERIFIED"):
                print("  %s %s %s" % (c["status"], c["name"], c["detail"][:110]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
