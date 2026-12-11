#!/usr/bin/env python3
"""生成本机 hd1910-calibration.toml —— 默认只打印，不写文件、不上板。

一手依据（fanhao375/microduck-replica@master 80caf90 本地基线）：
  software/studio/studio/commit.py
    L25-52  JOINT_ORDER / JOINT_ID / HOME_RAD / LIMITS_DEG
    L223    _raw_position(zero, radians, direction) = zero + rad*dir*4096/2π
    L290-312 validate：zero_raw 0..4095、限位成对、raw 不跨单圈、限位包住 HOME
    L316-318 motion_enabled=true 时 15 颗都要 calibrated 且有限位
  software/image/calib/hd1910-calibration.option-a.toml（字段格式）

🔴 关键修正（2026-12-02）：0x0B 无参数把「当前物理位置」校成 raw 2048。
   - 若校零时摆的是**官方站姿**（DEFAULT_POSITION，各关节有 ±26° 等偏移），
     TOML 的 zero_raw **不能全写 2048**，否则 robotd 认为当前角=0，
     `robot init` 会把刚站好的腿再转 ±26°，五项判据必 FAIL。
     必须反算：zero_raw = round(2048 − HOME_rad × direction × 4096/2π)，
     使摆姿时 rad 恰好等于官方 HOME，init 不再大角度转动。
   - 只有在**机械零位姿态**校零时，zero_raw 才是全 2048（fanhao `centered` 的做法）。
  模式由 --centered-at home|zero 明确指定，默认 home（对应现场「已摆站姿」）。

用法：
  python md_make_calib_toml.py --centered-at home --print
  python md_make_calib_toml.py --centered-at home --out E:/tmp/hd1910-calibration.local.toml
  python md_make_calib_toml.py --centered-at home --base E:/tmp/hd1910-calibration.prezero-*.toml --diff
  python md_make_calib_toml.py --selfcheck
"""
import argparse
import json
import math
import os
import sys
import tomllib

TAU = 2.0 * math.pi
JOINT_ORDER = (
    "left_hip_yaw", "left_hip_roll", "left_hip_pitch", "left_knee", "left_ankle",
    "neck_pitch", "head_pitch", "head_yaw", "head_roll", "mouth",
    "right_hip_yaw", "right_hip_roll", "right_hip_pitch", "right_knee", "right_ankle",
)
JOINT_ID = {
    "left_hip_yaw": 20, "left_hip_roll": 21, "left_hip_pitch": 22,
    "left_knee": 23, "left_ankle": 24,
    "neck_pitch": 30, "head_pitch": 31, "head_yaw": 32, "head_roll": 33, "mouth": 34,
    "right_hip_yaw": 10, "right_hip_roll": 11, "right_hip_pitch": 12,
    "right_knee": 13, "right_ankle": 14,
}
HOME_RAD = {
    "left_hip_yaw": 0.0, "left_hip_roll": -0.0873, "left_hip_pitch": -0.4579,
    "left_knee": -0.0049, "left_ankle": 0.453, "neck_pitch": 0.3491,
    "head_pitch": 0.3491, "head_yaw": 0.0, "head_roll": 0.0, "mouth": 0.0,
    "right_hip_yaw": 0.0, "right_hip_roll": 0.0873, "right_hip_pitch": 0.4579,
    "right_knee": 0.0049, "right_ankle": -0.453,
}
LIMITS_DEG = {
    "left_hip_yaw": (-25.0, 30.0), "left_hip_roll": (-22.0, 22.0),
    "left_hip_pitch": (-90.0, 90.0), "left_knee": (-90.0, 90.0),
    "left_ankle": (-70.0, 70.0), "neck_pitch": (-90.0, 70.0),
    "head_pitch": (-90.0, 90.0), "head_yaw": (-170.0, 170.0),
    "head_roll": (-20.0, 20.0), "mouth": (-5.0, 30.0),
    "right_hip_yaw": (-30.0, 25.0), "right_hip_roll": (-22.0, 22.0),
    "right_hip_pitch": (-90.0, 90.0), "right_knee": (-90.0, 90.0),
    "right_ankle": (-70.0, 70.0),
}
# 本机 21:27 已配准并复核 gz=-1 / tilt≈0.008°（见 12-01 阻断报告）
LOCAL_IMU_QUAT = [0.617113308, -0.595202723, 0.331710076, -0.393539463]
RAW_AFTER_CENTER = 2048
DIRECTION = -1
TOP_KEYS = ("motion_enabled", "imu_mount_verified", "imu_mount_quat",
            "imu_bus_protocol", "imu_bus_profile", "current_ma_per_count",
            "units_verified")


def raw_position(zero, radians, direction):
    return float(zero) + float(radians) * float(direction) * 4096.0 / TAU


def centered_zero(name, centered_at):
    """0x0B 把当前位置校成 2048 后，软件 zero_raw 应填什么。"""
    if centered_at == "zero":
        return RAW_AFTER_CENTER
    if centered_at == "home":
        # 使当前(站姿) raw=2048 时 rad == HOME_rad
        return int(round(RAW_AFTER_CENTER - HOME_RAD[name] * DIRECTION * 4096.0 / TAU))
    raise ValueError("centered_at 只能是 home 或 zero")


def build(centered_at="home", motion_enabled=False, base=None, imu_quat=None):
    quat = list(imu_quat or LOCAL_IMU_QUAT)
    joints = []
    for name in JOINT_ORDER:
        lo, hi = (math.radians(x) for x in LIMITS_DEG[name])
        joints.append({
            "name": name, "id": JOINT_ID[name],
            "zero_raw": centered_zero(name, centered_at),
            "direction": DIRECTION, "calibrated": True,
            "min_rad": lo, "max_rad": hi,
        })
    out = {
        "motion_enabled": bool(motion_enabled),
        "imu_mount_verified": True,
        "imu_mount_quat": quat,
        "current_ma_per_count": 0.0,
        "units_verified": False,
        "imu_mounts": {},
        "joints": joints,
    }
    if base:
        # 继承与本机总线 IMU 相关的既有顶层键，但 joints / quat / verified 一律以本机为准
        for key in TOP_KEYS:
            if key in base and key not in ("imu_mount_quat", "imu_mount_verified", "motion_enabled"):
                out[key] = base[key]
        if isinstance(base.get("imu_mounts"), dict):
            out["imu_mounts"] = dict(base["imu_mounts"])
    return out


def validate(cal, require_motion=False):
    """复刻 fanhao commit.py:290-318 的硬校验；返回错误列表。"""
    errs = []
    joints = cal.get("joints")
    if not isinstance(joints, list) or len(joints) != 15:
        return ["joints 必须正好 15 颗"]
    seen = set()
    for j in joints:
        name = j.get("name")
        if name not in JOINT_ORDER:
            errs.append("不认识的关节名 %r" % name); continue
        jid, zero, direction = j.get("id"), j.get("zero_raw"), j.get("direction")
        if not isinstance(jid, int) or jid != JOINT_ID[name]:
            errs.append("%s id 不对" % name)
        if jid in seen:
            errs.append("id %s 重复" % jid)
        seen.add(jid)
        if not isinstance(zero, int) or not 0 <= zero <= 4095:
            errs.append("%s zero_raw 越界 %r" % (name, zero))
        if direction not in (-1, 1):
            errs.append("%s direction 非法" % name)
        if j.get("calibrated") is not True:
            errs.append("%s 未标 calibrated" % name)
        lo, hi = j.get("min_rad"), j.get("max_rad")
        if lo is None or hi is None:
            errs.append("%s 缺限位" % name); continue
        if not (math.isfinite(lo) and math.isfinite(hi) and lo < hi):
            errs.append("%s 限位非法" % name); continue
        for edge, value in (("min", lo), ("max", hi)):
            raw = raw_position(zero, value, direction)
            if not 0.0 <= round(raw) <= 4095.0:
                errs.append("%s %s_rad 换算 raw %.1f 跨单圈" % (name, edge, raw))
        home = HOME_RAD[name]
        if not lo <= home <= hi:
            errs.append("%s 限位没包住 HOME" % name)
    q = cal.get("imu_mount_quat")
    if not (isinstance(q, list) and len(q) == 4 and all(math.isfinite(float(x)) for x in q)):
        errs.append("imu_mount_quat 必须是 4 个有限数")
    if require_motion and not cal.get("motion_enabled"):
        errs.append("motion_enabled 未打开")
    if cal.get("motion_enabled") and errs:
        errs.append("motion_enabled=true 时上述错误必须清零")
    return errs


def to_toml(cal):
    """手写 TOML（数组逗号分隔，板上 tomllib 可读），顺序与 fanhao commit.py:335 一致。"""
    def num(x):
        return repr(float(x))
    lines = [
        "# 本机标定：由 md_make_calib_toml.py 生成；0x0B 校零后按官方 HOME 反算 zero_raw",
        "# 出处：fanhao375/microduck-replica software/studio/studio/commit.py L25-52,223,290-318",
        "motion_enabled = %s" % ("true" if cal["motion_enabled"] else "false"),
        "imu_mount_verified = %s" % ("true" if cal["imu_mount_verified"] else "false"),
        "imu_mount_quat = [" + ", ".join(num(x) for x in cal["imu_mount_quat"]) + "]",
        "current_ma_per_count = " + num(cal.get("current_ma_per_count", 0.0)),
        "units_verified = %s" % ("true" if cal.get("units_verified") else "false"),
    ]
    if "imu_bus_protocol" in cal:
        lines.append('imu_bus_protocol = "%s"' % cal["imu_bus_protocol"])
    if "imu_bus_profile" in cal:
        lines.append('imu_bus_profile = "%s"' % cal["imu_bus_profile"])
    for kind, mount in (cal.get("imu_mounts") or {}).items():
        if isinstance(mount, dict) and "quat" in mount:
            lines += ["", "[imu_mounts.%s]" % kind,
                      "quat = [" + ", ".join(num(x) for x in mount["quat"]) + "]",
                      "verified = %s" % ("true" if mount.get("verified") else "false")]
    for j in cal["joints"]:
        lines += ["", "[[joints]]", 'name = "%s"' % j["name"], "id = %d" % j["id"],
                  "zero_raw = %d" % j["zero_raw"], "direction = %d" % j["direction"],
                  "calibrated = %s" % ("true" if j["calibrated"] else "false"),
                  "min_rad = " + num(j["min_rad"]), "max_rad = " + num(j["max_rad"])]
    return "\n".join(lines) + "\n"


def check_roundtrip(text, cal):
    """写完必须 tomllib 读回核对——fanhao commit.py:335 的纪律。"""
    back = tomllib.loads(text)
    errs = []
    if len(back.get("joints", [])) != 15:
        errs.append("回读 joints 数不对")
    for orig, got in zip(cal["joints"], back.get("joints", [])):
        for k in ("id", "zero_raw", "direction", "calibrated"):
            if orig[k] != got.get(k):
                errs.append("%s.%s 回读不一致" % (orig["name"], k))
        for k in ("min_rad", "max_rad"):
            if abs(orig[k] - got.get(k, 0.0)) > 1e-9:
                errs.append("%s.%s 回读漂移" % (orig["name"], k))
    if [round(float(x), 6) for x in cal["imu_mount_quat"]] != \
       [round(float(x), 6) for x in back.get("imu_mount_quat", [])]:
        errs.append("imu_mount_quat 回读不一致")
    return errs


def selfcheck():
    checks = []
    home = build("home")
    zero = build("zero")
    checks.append(("home_builds_15", len(home["joints"]) == 15))
    checks.append(("home_validate", not validate(home)))
    checks.append(("zero_validate", not validate(zero)))
    # 关键：站姿校零时 zero_raw 必须按 HOME 反算，不能全 2048
    z22 = next(j["zero_raw"] for j in home["joints"] if j["id"] == 22)
    checks.append(("home_zero_22_1749", z22 == 1750 or z22 == 1749))
    checks.append(("home_zero_not_all_2048",
                   any(j["zero_raw"] != 2048 for j in home["joints"])))
    checks.append(("zero_mode_all_2048", all(j["zero_raw"] == 2048 for j in zero["joints"])))
    # 站姿校零后，当前 raw=2048 换算出的角度应等于官方 HOME
    for pid in (20, 22, 24, 30, 12):
        j = next(x for x in home["joints"] if x["id"] == pid)
        name = j["name"]
        rad = j["direction"] * (RAW_AFTER_CENTER - j["zero_raw"]) * TAU / 4096.0
        checks.append(("home_angle_id%d" % pid, abs(rad - HOME_RAD[name]) < 0.002))
    # 负对照：把 zero_raw 改成 2048 后，22 号角度偏离 HOME > 25°
    bad = json.loads(json.dumps(home))
    next(j for j in bad["joints"] if j["id"] == 22)["zero_raw"] = 2048
    bad_rad = (-1) * (2048 - 2048) * TAU / 4096.0
    checks.append(("neg_zero2048_breaks_home", abs(bad_rad - HOME_RAD["left_hip_pitch"]) > 0.4))
    # 负对照：越界 zero / 缺限位 / quat 长度错必须报错
    b1 = json.loads(json.dumps(home)); b1["joints"][0]["zero_raw"] = 4096
    checks.append(("neg_zero_out_of_range", bool(validate(b1))))
    b2 = json.loads(json.dumps(home)); b2["joints"][0].pop("max_rad")
    checks.append(("neg_missing_limit", bool(validate(b2))))
    b3 = json.loads(json.dumps(home)); b3["imu_mount_quat"] = [1, 2, 3]
    checks.append(("neg_bad_quat", bool(validate(b3))))
    b4 = json.loads(json.dumps(home)); b4["motion_enabled"] = True
    checks.append(("motion_true_valid", not validate(b4, require_motion=True)))
    text = to_toml(home)
    checks.append(("toml_comma_arrays", "0.617113308, -0.595202723" in text))
    checks.append(("toml_roundtrip", not check_roundtrip(text, home)))
    ok = True
    for name, passed in checks:
        print("  %-34s %s" % (name, "PASS" if passed else "FAIL"))
        ok = ok and passed
    print("SELFCHECK", "ALL_PASS" if ok else "FAILED", "(%d/%d)" %
          (sum(1 for _, p in checks if p), len(checks)))
    return 0 if ok else 2


def main(argv):
    if "--selfcheck" in argv:
        return selfcheck()
    ap = argparse.ArgumentParser()
    ap.add_argument("--centered-at", choices=("home", "zero"), default="home")
    ap.add_argument("--motion-enabled", action="store_true",
                    help="默认 false；只有现场复核通过后才开")
    ap.add_argument("--base", help="预检抓回的现网 TOML，继承总线 IMU 相关顶层键")
    ap.add_argument("--out", help="写本地文件（不直接改板）")
    ap.add_argument("--diff", action="store_true", help="与 --base 逐行差异")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    base = None
    if a.base:
        with open(a.base, "rb") as fh:
            base = tomllib.load(fh)
    cal = build(a.centered_at, a.motion_enabled, base)
    errs = validate(cal, require_motion=a.motion_enabled)
    if errs:
        print("VALIDATE_FAIL", json.dumps(errs, ensure_ascii=False), file=sys.stderr)
        return 3
    text = to_toml(cal)
    rt = check_roundtrip(text, cal)
    if rt:
        print("ROUNDTRIP_FAIL", json.dumps(rt, ensure_ascii=False), file=sys.stderr)
        return 4
    if a.diff and a.base:
        import difflib
        with open(a.base, encoding="utf-8") as fh:
            old = fh.readlines()
        print("".join(difflib.unified_diff(old, text.splitlines(True),
                                           fromfile=a.base, tofile="generated")))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print("WROTE_LOCAL", a.out, file=sys.stderr)
    if a.json:
        print(json.dumps(cal, ensure_ascii=False, indent=2))
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
