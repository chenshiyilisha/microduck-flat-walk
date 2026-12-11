#!/usr/bin/env python3
"""
HOME ramp 起点构型与限位跳变审计（纯静态，零板写、零物理动作）。

回答一个此前未量化的问题：从板上当前零位（样机指纹）线性插值到 HOME 的
2s ramp，起点构型是什么、是否已经超出权威机械限位、首帧会被 target_raw()
硬钳多少度。

一手依据（全部本地副本，禁止转述当一手）：
1. control48 `duck-control/src/feetech.rs:1220 position_rad(raw)`
   = (raw - zero_raw) * TAU/4096 * direction；:1228 target_raw() 先 clamp 到
   [min_rad,max_rad] 再算 raw，返回是否 clamp；:1319 validate() 强制 15 关节。
2. control48 `duck-control/src/model.rs:284 DEFAULT_POSITION`（固件 HOME）。
3. mjlab `microduck_constants.py:85 HOME_FRAME.joint_pos` 14 项与
   DEFAULT_POSITION 逐项相同（注释指 STAND keyframe）——训练/部署同源。
4. MJCF `robot_allcollisions.xml` joint range 独立佐证（neck_pitch 上限 60°、
   head_pitch 90°），与标定表 [min_rad,max_rad] 同向。
5. control48 `robotd/src/main.rs:127 HOME_RAMP=2s`、:1730 homing_target()
   逐关节线性插值，函数体无 collision/path_plan。

判据：
  A 数据完整：preflight 15 joints + toml 15 joints + 名字一一对应。
  B 误差复现：用 zero_raw/direction/HOME 反推 max_joint_error_deg，
    与板级 home_start_guard.max_joint_error_deg 差 < 0.05°（本板精确命中 133.54）。
  C 限位超限：逐关节判 cur 是否落在 [lo,hi]；超限关节列名字与超出量；
    首帧跳变 = |cur - clamp(cur)|；MuJoCo jnt_range 独立佐证超限。
  D HOME 双源一致：HOME_FRAME 14 项 == DEFAULT_POSITION 14 项（mouth 不在 policy）。
  E 源码不变量：position_rad 公式、target_raw clamp、HOME_RAMP=2s、
    线性插值、无路径规划、validate 15 关节。

负对照（selftest 必须全红）：改 raw 破坏 133.54 复现、改 toml 限位掩盖超限、
改 HOME 数组、删 clamp、删 validate、删 ramp 线性插值、往 ramp 注入 path_plan、
改 HOME_FRAME 破坏双源一致、删 MuJoCo range、少一个关节。

用法：
  python md_home_ramp_kinematic_audit.py --selftest
  python md_home_ramp_kinematic_audit.py \
      --preflight <rezero-preflight.json> \
      --calibration-toml <hd1910-calibration.local.toml> \
      --model-rs <firmware/duck-control/src/model.rs> \
      --main-rs <firmware/robotd/src/main.rs> \
      --feetech-rs <firmware/duck-control/src/feetech.rs> \
      --mjlab-py <microduck_constants.py> \
      --mjcf-xml <robot_allcollisions.xml> \
      --json <out.json>
"""
import argparse
import json
import math
import re
import sys
import tempfile
import os

TAU = 2.0 * math.pi
MOUTH_INDEX = 9
NUM_JOINTS = 15
# 一手：control48 model.rs:284 DEFAULT_POSITION（= 固件 HOME = 训练 HOME_FRAME）
DEFAULT_POSITION = [
    0.0, -0.0873, -0.4579, -0.0049, 0.453, 0.3491, 0.3491, 0.0, 0.0, 0.0,
    0.0, 0.0873, 0.4579, 0.0049, -0.453,
]
JOINT_NAMES = [
    "left_hip_yaw", "left_hip_roll", "left_hip_pitch", "left_knee", "left_ankle",
    "neck_pitch", "head_pitch", "head_yaw", "head_roll", "mouth",
    "right_hip_yaw", "right_hip_roll", "right_hip_pitch", "right_knee", "right_ankle",
]


def _load(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def _json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


# ── 一手文本最小样本（selftest 用；必须与真源码的 regex 锚点一致）──────────
_MIN_FEETECH = r"""
pub fn position_rad(&self, raw: i32) -> f64 {
    (f64::from(raw) - f64::from(self.zero_raw)) * TAU / 4096.0 * f64::from(self.direction)
}
pub fn target_raw(&self, radians: f64) -> Result<(u16, bool)> {
    let bounded = radians.clamp(min, max);
    Ok((self.raw_position(bounded).round() as u16, bounded != radians))
}
pub fn validate(&self) -> Result<()> {
    if self.joints.len() != NUM_JOINTS { return Err(error("count")); }
    Ok(())
}
"""
_MIN_MAIN = r"""
const HOME_RAMP: Duration = Duration::from_secs(2);
fn homing_target(&self, now: Instant) -> Option<[f64; NUM_JOINTS]> {
    let t = now.duration_since(*since).as_secs_f64() / HOME_RAMP.as_secs_f64();
    for (i, slot) in target.iter_mut().enumerate() {
        *slot = from[i] + (duck_control::deployment::home()[i] - from[i]) * t;
    }
    Some(target)
}
"""
_MIN_MODEL_RS = r"""
pub const DEFAULT_POSITION: [f64; NUM_JOINTS] = {
    [
        0.0, -0.0873, -0.4579, -0.0049, 0.453, 0.3491, 0.3491, 0.0, 0.0, 0.0, 0.0, 0.0873, 0.4579,
        0.0049, -0.453,
    ]
};
"""
_MIN_MJLAB = r"""
HOME_FRAME = EntityCfg.InitialStateCfg(
    joint_pos={
        r".*hip_yaw.*": 0.0,
        r".*left_hip_roll.*": -0.0873,
        r".*right_hip_roll.*": 0.0873,
        r".*left_hip_pitch.*": -0.4579,
        r".*right_hip_pitch.*": 0.4579,
        r".*left_knee.*": -0.0049,
        r".*right_knee.*": 0.0049,
        r".*left_ankle.*": 0.4530,
        r".*right_ankle.*": -0.4530,
        r".*neck_pitch.*": 0.3491,
        r".*head_pitch.*": 0.3491,
        r".*head_yaw.*": 0.0,
        r".*head_roll.*": 0.0,
    },
    joint_vel={".*": 0.0},
)
"""
_MIN_XML = r"""
<joint axis="0 0 1" name="neck_pitch" type="hinge" range="-1.5707963267948974 1.0471975511965967" class="chosen_actuator"/>
<joint axis="0 0 1" name="head_pitch" type="hinge" range="-1.5707963267948966 1.5707963267948966" class="chosen_actuator"/>
"""


def _good_toml():
    # 与真板一致：zero_raw=2048，direction=-1，权威表限位
    lim = {
        "left_hip_yaw": (-0.4363323129985824, 0.5235987755982988),
        "left_hip_roll": (-0.3839724354387525, 0.3839724354387525),
        "left_hip_pitch": (-1.5707963267948966, 1.5707963267948966),
        "left_knee": (-1.5707963267948966, 1.5707963267948966),
        "left_ankle": (-1.2217304763960306, 1.2217304763960306),
        "neck_pitch": (-1.5707963267948966, 1.2217304763960306),  # [-90,70]
        "head_pitch": (-1.5707963267948966, 1.5707963267948966),   # [-90,90]
        "head_yaw": (-2.9670597283903604, 2.9670597283903604),
        "head_roll": (-0.3490658503988659, 0.3490658503988659),
        "mouth": (-0.08726646259971647, 0.5235987755982988),
        "right_hip_yaw": (-0.5235987755982988, 0.4363323129985824),
        "right_hip_roll": (-0.3839724354387525, 0.3839724354387525),
        "right_hip_pitch": (-1.5707963267948966, 1.5707963267948966),
        "right_knee": (-1.5707963267948966, 1.5707963267948966),
        "right_ankle": (-1.2217304763960306, 1.2217304763960306),
    }
    s = "motion_enabled = false\n"
    for i, n in enumerate(JOINT_NAMES):
        s += "\n[[joints]]\nname = \"%s\"\nid = %d\nzero_raw = 2048\ndirection = -1\ncalibrated = true\nmin_rad = %r\nmax_rad = %r\n" % (
            n, 20 + i, lim[n][0], lim[n][1])
    return s


# 真板 raw（rezero-preflight.json 2026-12-04 抓）
_GOOD_RAW = [2020, 2068, 1102, 1027, 2051, 336, 301, 3251, 2077, 2046,
             2083, 1995, 2978, 3030, 2027]
_GOOD_ERR = 133.54


def _good_pre(err=_GOOD_ERR, raw=None):
    return {
        "rpc": {"robot.busStatus": {"result": {
            "home_start_guard": {"max_joint_error_deg": err},
            "native": {"joints": [
                {"name": n, "position_raw": r} for n, r in zip(JOINT_NAMES, raw or _GOOD_RAW)
            ]},
        }}}
    }


# ── 解析一手结构 ───────────────────────────────────────────────────────────
def _parse_toml(txt):
    cfg = {}
    for b in re.findall(r"\[\[joints\]\]\s*(.*?)(?=\n\[\[|\Z)", txt, re.S):
        nm = re.search(r'name\s*=\s*"([^"]+)"', b)
        zr = re.search(r"zero_raw\s*=\s*(\d+)", b)
        dr = re.search(r"direction\s*=\s*(-?\d+)", b)
        lo = re.search(r"min_rad\s*=\s*([-\d.]+)", b)
        hi = re.search(r"max_rad\s*=\s*([-\d.]+)", b)
        if not all((nm, zr, dr, lo, hi)):
            continue
        cfg[nm.group(1)] = dict(zero=int(zr.group(1)), direction=int(dr.group(1)),
                                lo=float(lo.group(1)), hi=float(hi.group(1)))
    return cfg


def _parse_pre(pre):
    try:
        r = pre["rpc"]["robot.busStatus"]["result"]
    except (KeyError, TypeError):
        return None, None
    js = r.get("native", {}).get("joints") or r.get("joints") or []
    raw = [(j.get("name"), j.get("position_raw")) for j in js]
    err = (r.get("home_start_guard") or {}).get("max_joint_error_deg")
    return raw, err


def _parse_default_position(src):
    m = re.search(r"DEFAULT_POSITION[^=]*=\s*\{\s*\[(.*?)\]\s*\}", src, re.S)
    if not m:
        return None
    try:
        return [float(x) for x in re.findall(r"[-+]?\d*\.?\d+(?:e[-+]?\d+)?", m.group(1))]
    except ValueError:
        return None


def _parse_home_frame(src):
    m = re.search(r"HOME_FRAME\s*=\s*EntityCfg\.InitialStateCfg\(\s*joint_pos=\{(.*?)\}\s*,", src, re.S)
    if not m:
        return None
    return [(p, float(v)) for p, v in re.findall(r'"([^"]+)"\s*:\s*([-\d.]+)', m.group(1))]


def _parse_mjcf_ranges(src):
    out = {}
    for nm, rg in re.findall(r'<joint[^>]*name="([^"]+)"[^>]*range="([-\d.eE+ ]+)"', src):
        v = rg.split()
        if len(v) == 2:
            try:
                out[nm] = (float(v[0]), float(v[1]))
            except ValueError:
                pass
    return out


def _home_frame_values(patterns, names):
    """mjlab first-match-wins：pattern 用 re.search 逐条匹配 joint 名。"""
    vals = {}
    for n in names:
        for p, v in patterns:
            try:
                if re.search(p.replace(".*", ".*"), n):
                    vals[n] = v
                    break
            except re.error:
                continue
    return vals


def audit(pre, toml_txt, model_rs, main_rs, feetech_rs, mjlab_py, mjcf_xml):
    ck = []
    add = lambda n, ok, d="": ck.append({
        "name": n, "status": "PASS" if ok else "FAIL", "detail": str(d)[:240]})

    cfg = _parse_toml(toml_txt)
    raw, board_err = _parse_pre(pre)
    dp = _parse_default_position(model_rs)
    hf = _parse_home_frame(mjlab_py)
    ranges = _parse_mjcf_ranges(mjcf_xml)

    # ── A 数据完整 ────────────────────────────────────────────────────────
    add("data_board_15_joints", raw is not None and len(raw) == NUM_JOINTS,
        "preflight joints=%s" % (len(raw) if raw else None))
    add("data_toml_15_joints", len(cfg) == NUM_JOINTS, "toml joints=%d" % len(cfg))
    add("data_names_match", raw is not None and all(n in cfg for n, _ in (raw or [])),
        "all board joint names found in calibration.toml")
    add("data_board_err_present", isinstance(board_err, (int, float)),
        "home_start_guard.max_joint_error_deg=%s" % board_err)

    # ── B 133.54 复现 ─────────────────────────────────────────────────────
    cur = {}
    if raw and cfg:
        for n, r in raw:
            if n in cfg:
                c = cfg[n]
                cur[n] = (int(r) - c["zero"]) * TAU / 4096.0 * c["direction"]
    home = dp or DEFAULT_POSITION
    if len(home) == NUM_JOINTS and len(cur) == NUM_JOINTS:
        errs = [(JOINT_NAMES[i], abs((cur[JOINT_NAMES[i]] - home[i]) * 180.0 / math.pi))
                for i in range(NUM_JOINTS) if JOINT_NAMES[i] != "mouth"]
        worst, calc = max(errs, key=lambda x: x[1])
    else:
        calc, worst, errs = None, None, []
    add("reproduce_max_error", calc is not None and isinstance(board_err, (int, float))
        and abs(calc - board_err) < 0.05,
        "calc=%.2f board=%s worst=%s" % (calc or -1, board_err, worst))
    add("reproduce_worst_is_head_pitch", worst == "head_pitch", "worst=%s" % worst)

    # ── C 限位超限 + 首帧跳变 ─────────────────────────────────────────────
    out = []
    for n, a in cur.items():
        c = cfg[n]
        if not (c["lo"] <= a <= c["hi"]):
            clamped = min(max(a, c["lo"]), c["hi"])
            out.append(dict(joint=n, deg=round(math.degrees(a), 2),
                            hi_deg=round(math.degrees(c["hi"]), 2),
                            lo_deg=round(math.degrees(c["lo"]), 2),
                            jump_deg=round(abs(math.degrees(a - clamped)), 2)))
    out.sort(key=lambda x: -x["jump_deg"])
    add("out_of_limit_detected", len(out) >= 2,
        "out=%s" % [(x["joint"], x["jump_deg"]) for x in out])
    add("out_of_limit_head_pair",
        {x["joint"] for x in out} >= {"neck_pitch", "head_pitch"},
        "names=%s" % [x["joint"] for x in out])
    add("first_frame_clamp_large", bool(out) and out[0]["jump_deg"] > 60,
        "max jump=%.2f deg" % (out[0]["jump_deg"] if out else 0))
    # MuJoCo range 独立佐证：至少一个超限关节在 MJCF 里也越界（或上限更严）
    corrob = []
    for x in out:
        rg = ranges.get(x["joint"])
        if rg:
            hi_deg = math.degrees(rg[1])
            if x["deg"] > hi_deg:
                corrob.append((x["joint"], round(hi_deg, 1)))
    add("mjcf_range_corroborates", bool(corrob), "mjcf out=%s" % corrob)
    add("mjcf_ranges_parsed", len(ranges) >= 2, "parsed=%d" % len(ranges))

    # ── D HOME 双源一致 ───────────────────────────────────────────────────
    add("home_frame_parsed", hf is not None and len(hf) >= 12,
        "patterns=%d" % (len(hf) if hf else 0))
    if hf:
        hv = _home_frame_values(hf, JOINT_NAMES)
        diffs = [(n, round(hv[n] - DEFAULT_POSITION[i], 6))
                 for i, n in enumerate(JOINT_NAMES)
                 if n != "mouth" and n in hv and abs(hv[n] - DEFAULT_POSITION[i]) > 1e-4]
    else:
        diffs = [("unparsed", None)]
    add("home_frame_matches_firmware", not diffs, "diffs=%s" % diffs[:5])

    # ── E 源码不变量 ──────────────────────────────────────────────────────
    add("src_position_rad",
        bool(re.search(r"\(f64::from\(raw\) - f64::from\(self\.zero_raw\)\) \* TAU / 4096\.0 \* f64::from\(self\.direction\)", feetech_rs)),
        "position_rad formula in feetech.rs")
    add("src_target_raw_clamp", bool(re.search(r"radians\.clamp\(min,\s*max\)", feetech_rs)),
        "target_raw clamps before raw_position")
    add("src_validate_15", bool(re.search(r"joints\.len\(\)\s*!=\s*NUM_JOINTS", feetech_rs)),
        "validate enforces 15 joints")
    add("src_home_ramp_2s", bool(re.search(r"HOME_RAMP:\s*Duration\s*=\s*Duration::from_secs\(2\)", main_rs)),
        "HOME_RAMP = 2s")
    body = re.search(r"fn homing_target\([^)]*\)[^{]*\{(.*?)\n\}", main_rs, re.S)
    btxt = body.group(1) if body else ""
    add("src_homing_linear", bool(re.search(r"from\[i\]\s*\+\s*\([^)]*home\(\)\[i\]\s*-\s*from\[i\]\)\s*\*\s*t", btxt)),
        "per-joint linear interpolation")
    add("src_homing_no_pathplan",
        not bool(re.search(r"collision|path_plan|trajectory|obstacle", btxt, re.I)),
        "no path planning in homing_target body")

    hard = ("FAIL",)
    verdict = "HOME_RAMP_KINEMATIC_AUDIT_FAIL" if any(x["status"] in hard for x in ck) \
        else "HOME_RAMP_KINEMATIC_AUDIT_OK"
    return {
        "verdict": verdict, "checks": ck,
        "n_pass": sum(x["status"] == "PASS" for x in ck),
        "n_fail": sum(x["status"] == "FAIL" for x in ck),
        "reproduced_max_error_deg": round(calc, 3) if calc is not None else None,
        "board_max_error_deg": board_err,
        "out_of_limit": out,
        "max_first_frame_clamp_deg": out[0]["jump_deg"] if out else 0.0,
        "mjcf_corroboration": corrob,
    }


def selftest():
    base = audit(_good_pre(), _good_toml(), _MIN_MODEL_RS, _MIN_MAIN,
                 _MIN_FEETECH, _MIN_MJLAB, _MIN_XML)
    muts = []

    def mk(pre=None, toml=None, model=None, main=None, feat=None, mjlab=None, xml=None):
        return (pre or _good_pre(), toml or _good_toml(), model or _MIN_MODEL_RS,
                main or _MIN_MAIN, feat or _MIN_FEETECH, mjlab or _MIN_MJLAB,
                xml or _MIN_XML)

    badraw = list(_GOOD_RAW)
    badraw[6] += 40  # head_pitch raw 改坏 → 133.54 不再复现
    cases = [
        ("raw_break_13354", lambda: mk(pre=_good_pre(raw=badraw))),
        ("board_err_changed", lambda: mk(pre=_good_pre(err=2.0))),
        ("toml_limit_widened", lambda: mk(toml=_good_toml().replace(
            "min_rad = -1.5707963267948966\nmax_rad = 1.2217304763960306",
            "min_rad = -6.283185307179586\nmax_rad = 6.283185307179586", 1))),
        ("home_array_changed", lambda: mk(model=_MIN_MODEL_RS.replace("0.3491, 0.3491", "0.0, 0.0"))),
        ("home_frame_changed", lambda: mk(mjlab=_MIN_MJLAB.replace('r".*head_pitch.*": 0.3491', 'r".*head_pitch.*": 0.2'))),
        ("clamp_removed", lambda: mk(feat=_MIN_FEETECH.replace(
            "radians.clamp(min, max)", "radians"))),
        ("validate_removed", lambda: mk(feat=_MIN_FEETECH.replace(
            "self.joints.len() != NUM_JOINTS", "false"))),
        ("ramp_linear_removed", lambda: mk(main=_MIN_MAIN.replace(
            "from[i] + (duck_control::deployment::home()[i] - from[i]) * t", "home_cache[i]"))),
        ("pathplan_injected", lambda: mk(main=_MIN_MAIN.replace(
            "let t = now", "let collision = 1;\n    let t = now"))),
        ("mjcf_range_removed", lambda: mk(xml=_MIN_XML.replace('range="-1.5707963267948966 1.5707963267948966"', ''))),
        ("joint_missing", lambda: mk(pre=_good_pre(raw=_GOOD_RAW[:-1]))),
    ]
    for name, fn in cases:
        r = audit(*fn())
        muts.append((name, r["verdict"] == "HOME_RAMP_KINEMATIC_AUDIT_FAIL"))
    ok = base["verdict"] == "HOME_RAMP_KINEMATIC_AUDIT_OK" and all(v for _, v in muts)
    print(json.dumps({
        "selftest": ok, "base": base["verdict"],
        "negative_controls": muts,
        "n_pass": base["n_pass"], "n_fail": base["n_fail"],
        "reproduced": base["reproduced_max_error_deg"],
        "max_jump_deg": base["max_first_frame_clamp_deg"],
    }, ensure_ascii=False))
    return 0 if ok else 2


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--preflight")
    ap.add_argument("--calibration-toml")
    ap.add_argument("--model-rs")
    ap.add_argument("--main-rs")
    ap.add_argument("--feetech-rs")
    ap.add_argument("--mjlab-py")
    ap.add_argument("--mjcf-xml")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    miss = [k for k, v in vars(a).items()
            if k in ("preflight", "calibration_toml", "model_rs", "main_rs",
                     "feetech_rs", "mjlab_py", "mjcf_xml") and not v]
    if miss:
        print("missing: " + ",".join(miss), file=sys.stderr)
        return 2
    r = audit(_json(a.preflight), _load(a.calibration_toml), _load(a.model_rs),
              _load(a.main_rs), _load(a.feetech_rs), _load(a.mjlab_py),
              _load(a.mjcf_xml))
    out = json.dumps(r, ensure_ascii=False, indent=1)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            f.write(out + "\n")
    print(out)
    return 0 if r["verdict"] == "HOME_RAMP_KINEMATIC_AUDIT_OK" else 3


if __name__ == "__main__":
    sys.exit(main())
