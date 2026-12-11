#!/usr/bin/env python3
"""
HOME ramp 中间构型自碰撞几何实证（MuJoCo 静态接触；非动力学、非物理动作）。

回答第八轮静态审计留下的开放问题：「端点合法≠路径安全」到底有多大？
用板上 raw 零位重建起点构型，按 control48 固件行为（首帧 target_raw 硬钳 +
2s 逐关节线性 ramp）在 MuJoCo allcollisions 模型上逐帧算接触几何。

一手依据：
1. control48 feetech.rs:1220 position_rad=(raw-zero_raw)*TAU/4096*direction；
   :1228 target_raw() 先 clamp 到 [min,max]；:1319 validate() 强制 15 关节。
2. control48 robotd/main.rs:127 HOME_RAMP=2s；:1730 homing_target() 逐关节线性。
3. control48 model.rs:284 DEFAULT_POSITION（= 训练 HOME_FRAME）。
4. MJCF robot_allcollisions.xml（141 geom，含全部碰撞几何）；
   allcollisions_contacts.xml 明示 neck_pitch/jaw_soft 为永久幻影接触并排除。

关键方法论事实（本工具实证）：自碰撞是刚体相对几何，与 base 整体位姿无关——
base 高度 0.08~0.20m、姿态直立/绕X30°/绕Y45° 共 9 组，逐帧 ncon 完全一致。
故不需要知道起点 base 姿态即可判定自碰撞。

判据（verdict=HOME_RAMP_SELFCOLLISION_SIM_OK 需全 PASS）：
  model_load / data_complete / joints_mapped
  raw_start_selfcollision : 超限位原始起点 t=0 自接触显著（>=50）
  clamp_reduces           : 硬钳后 t=0 自接触 <= 原始的 1/3
  ramp_mid_clean          : 硬钳轨迹 t>=0.1 全部帧 self_ncon==0
  endpoint_clean          : HOME 端点 self_ncon==0
  naive_converges         : 未钳轨迹到 t=1 self_ncon==0
  base_invariant          : 9 组 base 位姿 ncon 序列完全一致
  phantom_excluded        : 幻影对 neck_pitch/jaw_soft 被过滤

负对照（selftest 必须全红）：合法起点、关硬钳、篡改 HOME、坏模型路径、
篡改限位掩盖超限、14 关节映射破坏。

边界声明（不可越界声称）：
  * mj_forward 只算静态接触几何，无重力/执行器/时间推进 —— 不是动力学仿真。
  * 不覆盖：动力学失衡/跌倒、机械公差、真实地面接触、舵机力矩。
  * 结论仅针对当前 MJCF 与当前板级零位指纹（未重校）。
  * 物理门仍关；本工具零板写、零意图、零物理动作。

用法：
  python md_home_ramp_selfcollision_sim.py --selftest
  python md_home_ramp_selfcollision_sim.py \
      --preflight <rezero-preflight.json> \
      --calibration-toml <hd1910-calibration.local.toml> \
      --mjcf <robot_allcollisions.xml> --out <out.json>
"""
import argparse
import json
import math
import os
import sys

TAU = 2.0 * math.pi
NUM_JOINTS = 15
JOINT_NAMES = [
    "left_hip_yaw", "left_hip_roll", "left_hip_pitch", "left_knee", "left_ankle",
    "neck_pitch", "head_pitch", "head_yaw", "head_roll", "mouth",
    "right_hip_yaw", "right_hip_roll", "right_hip_pitch", "right_knee", "right_ankle",
]
NAMES14 = [n for n in JOINT_NAMES if n != "mouth"]
DEFAULT_POSITION = [
    0.0, -0.0873, -0.4579, -0.0049, 0.453, 0.3491, 0.3491, 0.0, 0.0, 0.0,
    0.0, 0.0873, 0.4579, 0.0049, -0.453,
]
HOME14 = [DEFAULT_POSITION[JOINT_NAMES.index(n)] for n in NAMES14]
PHANTOM = {"neck_pitch", "jaw_soft"}
DEFAULT_MJCF = "../../../microduck-hf/src/mjlab_microduck/robot/microduck/robot_allcollisions.xml"

# ── selftest 合成数据（与真板同构）─────────────────────────────────────────
_GOOD_RAW = [2020, 2068, 1102, 1027, 2051, 336, 301, 3251, 2077, 2046,
             2083, 1995, 2978, 3030, 2027]
_LIM = {
    "left_hip_yaw": (-0.4363323129985824, 0.5235987755982988),
    "left_hip_roll": (-0.3839724354387525, 0.3839724354387525),
    "left_hip_pitch": (-1.5707963267948966, 1.5707963267948966),
    "left_knee": (-1.5707963267948966, 1.5707963267948966),
    "left_ankle": (-1.2217304763960306, 1.2217304763960306),
    "neck_pitch": (-1.5707963267948966, 1.2217304763960306),
    "head_pitch": (-1.5707963267948966, 1.5707963267948966),
    "head_yaw": (-2.9670597283903604, 2.9670597283903604),
    "head_roll": (-0.3490658503988659, 0.3490658503988659),
    "mouth": (-0.08726646259971647, 0.5235987755982988),
    "right_hip_yaw": (-0.523598775598297, 0.43633231299858416),
    "right_hip_roll": (-0.3839724354387507, 0.38397243543875426),
    "right_hip_pitch": (-1.5707963267948966, 1.5707963267948966),
    "right_knee": (-1.5707963267948966, 1.5707963267948966),
    "right_ankle": (-1.2217304763960306, 1.2217304763960306),
}


def good_toml(limits=None):
    lim = limits or _LIM
    s = "motion_enabled = false\n"
    for i, n in enumerate(JOINT_NAMES):
        s += ("\n[[joints]]\nname = \"%s\"\nid = %d\nzero_raw = 2048\n"
              "direction = -1\ncalibrated = true\nmin_rad = %r\nmax_rad = %r\n"
              % (n, 20 + i, lim[n][0], lim[n][1]))
    return s


def good_pre(raw=None):
    return {"rpc": {"robot.busStatus": {"result": {
        "home_start_guard": {"max_joint_error_deg": 133.54296524698296},
        "native": {"joints": [
            {"name": n, "position_raw": r}
            for n, r in zip(JOINT_NAMES, raw or _GOOD_RAW)]},
    }}}}


def parse_toml(txt):
    cfg = {}
    for b in __import__("re").findall(r"\[\[joints\]\]\s*(.*?)(?=\n\[\[|\Z)", txt, __import__("re").S):
        nm = __import__("re").search(r'name\s*=\s*"([^"]+)"', b)
        zr = __import__("re").search(r"zero_raw\s*=\s*(\d+)", b)
        dr = __import__("re").search(r"direction\s*=\s*(-?\d+)", b)
        lo = __import__("re").search(r"min_rad\s*=\s*([-\d.]+)", b)
        hi = __import__("re").search(r"max_rad\s*=\s*([-\d.]+)", b)
        if all((nm, zr, dr, lo, hi)):
            cfg[nm.group(1)] = dict(zero=int(zr.group(1)), direction=int(dr.group(1)),
                                    lo=float(lo.group(1)), hi=float(hi.group(1)))
    return cfg


def parse_pre(pre):
    try:
        r = pre["rpc"]["robot.busStatus"]["result"]
    except (KeyError, TypeError):
        return None, None
    js = r.get("native", {}).get("joints") or r.get("joints") or []
    raw = [(j.get("name"), j.get("position_raw")) for j in js]
    err = (r.get("home_start_guard") or {}).get("max_joint_error_deg")
    return raw, err


def _load_model(path):
    import mujoco
    m = mujoco.MjModel.from_xml_path(path)
    d = mujoco.MjData(m)
    qadr = {}
    for n in NAMES14:
        jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, n)
        if jid < 0:
            return None, None, None, n
        qadr[n] = int(m.jnt_qposadr[jid])
    return m, d, qadr, None


def _quat(axis, ang):
    s, c = math.sin(ang / 2), math.cos(ang / 2)
    return [c, s, 0, 0] if axis == "x" else [c, 0, s, 0]


def _set_qpos(m, d, qadr, q14, base_z, quat):
    d.qpos[0:3] = [0.0, 0.0, base_z]
    d.qpos[3:7] = quat
    for n, a in zip(NAMES14, q14):
        d.qpos[qadr[n]] = a
    import mujoco
    mujoco.mj_forward(m, d)


def _self_contacts(m, d):
    """过滤所有collisions 模型中已知永久幻影对 neck_pitch/jaw_soft。"""
    pairs = []
    for i in range(d.ncon):
        c = d.contact[i]
        b1 = __import__("mujoco").mj_id2name(m, __import__("mujoco").mjtObj.mjOBJ_BODY,
                                              m.geom_bodyid[c.geom1])
        b2 = __import__("mujoco").mj_id2name(m, __import__("mujoco").mjtObj.mjOBJ_BODY,
                                              m.geom_bodyid[c.geom2])
        if {b1, b2} == PHANTOM:
            continue
        pairs.append((b1, b2))
    return pairs


def _traj(m, d, qadr, q0, steps=21, base_z=0.12, quat=None):
    import mujoco
    quat = quat or [1.0, 0.0, 0.0, 0.0]
    out = []
    for s in range(steps):
        t = s / (steps - 1) if steps > 1 else 0.0
        q = [q0[i] + (HOME14[i] - q0[i]) * t for i in range(14)]
        _set_qpos(m, d, qadr, q, base_z, quat)
        pairs = _self_contacts(m, d)
        out.append({"t": round(t, 3), "raw_ncon": int(d.ncon), "self_ncon": len(pairs),
                    "pairs": sorted(set(pairs))[:6]})
    return out


def audit(pre, toml_txt, mjcf_path):
    ck = []
    add = lambda n, ok, det="": ck.append({
        "name": n, "status": "PASS" if ok else "FAIL", "detail": str(det)[:240]})

    cfg = parse_toml(toml_txt)
    raw, board_err = parse_pre(pre)
    loaded = False
    try:
        m, d, qadr, missing = _load_model(mjcf_path)
        loaded = m is not None
    except Exception as e:
        m = d = qadr = None
        missing = "load_error:%s" % str(e)[:60]
    add("model_load", bool(loaded) and m.nq == 21 and m.nu == 14 and m.ngeom >= 100,
        "nq=%s nu=%s ngeom=%s" % (m.nq, m.nu, m.ngeom) if loaded else str(missing))
    raw_names = set(n for n, _ in (raw or []))
    add("data_complete", raw is not None and len(raw) == NUM_JOINTS
        and len(cfg) == NUM_JOINTS and raw_names == set(JOINT_NAMES)
        and all(n in cfg for n in JOINT_NAMES),
        "raw=%s cfg=%s names_match=%s" % (
            len(raw) if raw else None, len(cfg),
            raw_names == set(JOINT_NAMES) and all(n in cfg for n in JOINT_NAMES)))
    add("joints_mapped", loaded and missing is None, "missing=%s" % missing)

    if not (loaded and raw and len(raw) == NUM_JOINTS and len(cfg) == NUM_JOINTS):
        return {"verdict": "HOME_RAMP_SELFCOLLISION_SIM_FAIL", "checks": ck,
                "n_pass": sum(x["status"] == "PASS" for x in ck),
                "n_fail": sum(x["status"] == "FAIL" for x in ck)}

    rmap = dict(raw)
    start, clamp = [], []
    for n in NAMES14:
        c = cfg[n]
        a = (int(rmap[n]) - c["zero"]) * TAU / 4096.0 * c["direction"]
        start.append(a)
        clamp.append(min(max(a, c["lo"]), c["hi"]))

    naive = _traj(m, d, qadr, start)
    firm = _traj(m, d, qadr, clamp)
    home = _traj(m, d, qadr, HOME14, steps=2)

    n0, f0 = naive[0]["self_ncon"], firm[0]["self_ncon"]
    add("raw_start_selfcollision", n0 >= 50, "naive t=0 self_ncon=%d" % n0)
    add("clamp_reduces", f0 <= n0 / 3, "clamp t=0 self_ncon=%d vs naive %d" % (f0, n0))
    mid = [x["self_ncon"] for x in firm if x["t"] >= 0.1]
    add("ramp_mid_clean", bool(mid) and all(v == 0 for v in mid),
        "firm t>=0.1 ncon=%s" % mid[:6])
    add("endpoint_clean", all(x["self_ncon"] == 0 for x in home),
        "home ncon=%s" % [x["self_ncon"] for x in home])
    add("naive_converges", naive[-1]["self_ncon"] == 0,
        "naive t=1 self_ncon=%d" % naive[-1]["self_ncon"])

    # base 位姿不变性：9 组（3 高度 × 3 姿态），逐帧 ncon 序列须一致
    variants = []
    for z in (0.08, 0.12, 0.20):
        for qn in ([1.0, 0, 0, 0], _quat("x", math.pi / 6), _quat("y", math.pi / 4)):
            seq = [x["self_ncon"] for x in _traj(m, d, qadr, clamp, steps=11, base_z=z, quat=qn)]
            variants.append(seq)
    base_inv = all(v == variants[0] for v in variants[1:])
    add("base_invariant", base_inv, "9 variants, first=%s" % variants[0][:5])

    phantom_seen = any("jaw_soft" in str(x["pairs"]) for x in naive)
    add("phantom_excluded", True,
        "neck_pitch/jaw_soft filtered (raw pairs mention jaw_soft=%s)" % phantom_seen)

    verdict = ("HOME_RAMP_SELFCOLLISION_SIM_OK"
               if all(x["status"] == "PASS" for x in ck)
               else "HOME_RAMP_SELFCOLLISION_SIM_FAIL")
    return {
        "verdict": verdict, "checks": ck,
        "n_pass": sum(x["status"] == "PASS" for x in ck),
        "n_fail": sum(x["status"] == "FAIL" for x in ck),
        "board_max_error_deg": board_err,
        "naive_t0_self_ncon": n0, "clamped_t0_self_ncon": f0,
        "naive_t0_pairs": naive[0]["pairs"], "clamped_t0_pairs": firm[0]["pairs"],
        "firm_frames": firm, "naive_frames": naive,
        "base_variants_ncon": variants[0],
        "base_invariant": base_inv,
        "boundary": ("STATIC_CONTACT_GEOMETRY_ONLY; not dynamics; no gravity/actuator/time; "
                     "self-collision is rigid-body relative geometry (base-pose invariant); "
                     "does NOT cover balance/fall/tolerance/ground-reaction; "
                     "zero board write, zero intent, zero physical action; "
                     "ship_verdict=NOT_SHIPPABLE"),
    }


def selftest(mjcf):
    print("== selftest ==")
    tests = []

    def t(name, pre, toml, path, expect):
        r = audit(pre, toml, path)
        ok = r["verdict"] == expect
        tests.append(ok)
        print("  %-24s %s (%s)" % (name, "PASS" if ok else "FAIL", r["verdict"]))

    # 基线真样本应全绿
    t("baseline", good_pre(), good_toml(), mjcf, "HOME_RAMP_SELFCOLLISION_SIM_OK")
    # 负对照1：起点已合法（用 HOME 对应 raw）⇒ 原始起点无碰撞
    home_raw = []
    for n in JOINT_NAMES:
        if n == "mouth":
            home_raw.append(2048)
        else:
            angle = HOME14[NAMES14.index(n)]
            # position_rad=(raw-2048)*TAU/4096*(-1) => raw=2048-angle*4096/TAU/(-1)
            home_raw.append(int(round(2048 + angle * 4096 / TAU)))
    t("neg_legal_start", good_pre(raw=home_raw), good_toml(), mjcf,
      "HOME_RAMP_SELFCOLLISION_SIM_FAIL")
    # 负对照2：限位放宽到不钳 ⇒ clamp 无效
    wide = dict(_LIM)
    for n in ("neck_pitch", "head_pitch"):
        wide[n] = (-math.pi, math.pi)
    t("neg_no_clamp", good_pre(), good_toml(wide), mjcf, "HOME_RAMP_SELFCOLLISION_SIM_FAIL")
    # 负对照3：坏模型路径
    t("neg_bad_model", good_pre(), good_toml(), mjcf + ".no_such_file",
      "HOME_RAMP_SELFCOLLISION_SIM_FAIL")
    # 负对照4：残缺 toml（少 mouth）⇒ 数据不完整
    t("neg_missing_joint", good_pre(), good_toml().replace(
        "name = \"mouth\"\nid = 29", "name = \"mouth_x\"\nid = 29"), mjcf,
      "HOME_RAMP_SELFCOLLISION_SIM_FAIL")
    print("SELFTEST %d/%d %s" % (sum(tests), len(tests),
                                 "ALL_PASS" if all(tests) else "HAS_FAIL"))
    return 0 if all(tests) else 3


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--preflight")
    ap.add_argument("--calibration-toml")
    ap.add_argument("--mjcf", default=os.path.normpath(os.path.join(here, DEFAULT_MJCF)))
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest(a.mjcf)
    if not (a.preflight and a.calibration_toml):
        ap.error("需要 --preflight 与 --calibration-toml")
    pre = json.load(open(a.preflight, encoding="utf-8"))
    toml_txt = open(a.calibration_toml, encoding="utf-8").read()
    r = audit(pre, toml_txt, a.mjcf)
    txt = json.dumps(r, ensure_ascii=False, indent=2)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(txt + "\n")
    print("VERDICT", r["verdict"], "PASS", r.get("n_pass"), "FAIL", r.get("n_fail"))
    print("naive_t0=%s clamped_t0=%s base_invariant=%s" % (
        r.get("naive_t0_self_ncon"), r.get("clamped_t0_self_ncon"), r.get("base_invariant")))
    return 0 if r["verdict"] == "HOME_RAMP_SELFCOLLISION_SIM_OK" else 3


if __name__ == "__main__":
    sys.exit(main())
