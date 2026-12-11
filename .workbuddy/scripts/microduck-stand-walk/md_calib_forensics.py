#!/usr/bin/env python3
"""离线标定取证器 —— 不连板子，只吃已记录的一手快照。

回答三个问题：
  1. 板上的 hd1910-calibration.toml 是不是 kissqy 样机标定（2281/2176 指纹）？
  2. 按这份标定算出的 15 关节角，离 fanhao/HD1910 官方 HOME 有多远？
  3. 「当前站姿就是 0」这一指令与一手约定是否冲突？正确重采路径是什么？

一手出处（2026-12-02 核实，raw.githubusercontent.com/fanhao375/microduck-replica@master）：
  - 踩坑记录.md:178-186  「装 kissqy 的 R17，会把他样机的零位当成你的标定」
    原文列样机零位「2281、2176……」，方向全 −1，imu_mount_verified=true。
  - docs/HD1910-20261012-kissqy镜像R1分析.md:43  同一指纹复述。
  - 踩坑记录.md:140-148  HD-1910 不认扭矩写 128，只能用 0x0B 位置校准；
    关扭矩到校准完成不要 sleep（实测颈部掉 80 步 ≈ 7°）。
  - 调试记录.md:266      站姿不是零点；官方 DEFAULT_POSITION 是零点上的偏移。
  - 踩坑记录.md:400      接管门槛：每关节离 HOME ≤5°、倾斜 ≤10°、连续 3 帧。
  - tools/FeeTech_HD1910M_Servo/src/registers.rs:120-121,138,150
    min-angle/max-angle 0..4094/4095；pos-offset ±4095（BIT15 方向位）；goal-pos 单圈。

数据快照来自 docs/active/microduck-站立-全自动尝试与阻断报告-2026-12-01.md 的 20:07
15 关节表。zero_raw 是标定常量、与姿态无关，故指纹判定不依赖抓帧时刻。
观测 raw 仅用于角度重算演示，不能替代重新抓帧。

用法：
  python md_calib_forensics.py                # 完整报告
  python md_calib_forensics.py --check         # 只给判定码
  python md_calib_forensics.py --selfcheck     # 自检（含负对照）
  python md_calib_forensics.py --from-calibration-status <capture.ndjson> [--toml <copy>]

退出码：0=工具正常；2=自检失败；3=判定为样机标定（供门禁串联用）。
"""
import json
import math
import sys

TWO_PI = 2.0 * math.pi
TICKS_PER_TURN = 4096

# 板上标定快照（20:07 bus-status 读回），顺序按官方 [20..24,30..34,10..14]
# 字段：id, name, zero_raw, direction, observed_raw, home_rad
SNAPSHOT = [
    (20, "left_hip_yaw",   2281, -1,  1952,  0.000),
    (21, "left_hip_roll",  2176, -1,  3998, -0.087),
    (22, "left_hip_pitch", 1977, -1,  -134, -0.458),
    (23, "left_knee",      1392, -1,  4007, -0.005),
    (24, "left_ankle",     1893, -1,   135,  0.453),
    (30, "neck_pitch",     2644, -1,  2776,  0.349),
    (31, "head_pitch",     2421, -1,   878,  0.349),
    (32, "head_yaw",       1952, -1,   167,  0.000),
    (33, "head_roll",      1588, -1,  3812,  0.000),
    (34, "mouth",          1372, -1,  3786,  0.000),
    (10, "right_hip_yaw",  2024, -1,  1990,  0.000),
    (11, "right_hip_roll", 1760, -1,   447,  0.087),
    (12, "right_hip_pitch",1799, -1,   319,  0.458),
    (13, "right_knee",     1908, -1,  1020,  0.005),
    (14, "right_ankle",    1611, -1,  2640, -0.453),
]

# fanhao 一手文档点名的样机零位锚点。命中 >=2 个即判疑似；
# 2281/2176 是文档原文逐字列出的前两个值，1372/1599 是另一处点名的端点/头关节。
SAMPLE_MARKERS = {20: 2281, 21: 2176, 34: 1372, 33: 1599}

# 官方站姿 raw 目标（servo-web 站-2026-09-20.json，zero=2048/dir=-1 的样机口径）。
# 用途是「把机器摆成官方站姿」的机械参考，不是本机重采后的目标 raw。
STAND_RAW_REFERENCE = {
    20: 2173, 21: 1958, 22: 2030, 23: 1852, 24: 1866,
    30: 1568, 31: 1793, 32: 2048, 33: 2046, 34: 2047,
    10: 1996, 11: 2137, 12: 1759, 13: 2061, 14: 2202,
}


def position_rad(raw, zero_raw, direction):
    """fanhao/kissqy 同一公式：rad = dir × (raw − zero) × 2π/4096。"""
    return direction * (raw - zero_raw) * TWO_PI / TICKS_PER_TURN


def home_raw(zero_raw, direction, home_rad):
    """反解官方 HOME 对应的编码器读数（可能是小数/越界）。"""
    return zero_raw + (home_rad / direction) * TICKS_PER_TURN / TWO_PI


def fingerprint(snapshot):
    z = {sid: zero for sid, _n, zero, _d, _r, _h in snapshot}
    hits = []
    for sid, expected in SAMPLE_MARKERS.items():
        actual = z.get(sid)
        if actual is None:
            continue
        # ID33 在两份一手文档里分别是 1599（R17 安装）和样机其它值，
        # 允许 ±15 counts 的装配/版本差；2281/2176/1372 要求精确命中。
        tol = 15 if sid == 33 else 0
        if abs(actual - expected) <= tol:
            hits.append({"id": sid, "expected": expected, "actual": actual, "tol": tol})
    suspected = len(hits) >= 2
    return {
        "verdict": "SAMPLE_CALIB_SUSPECTED" if suspected else "NOT_MATCHED",
        "hits": hits,
        "rule": ">=2 个一手样机零位锚点命中；2281/2176/1372 精确，ID33 ±15",
    }


def angle_report(snapshot):
    rows = []
    for sid, name, zero, direction, raw, hrad in snapshot:
        rad = position_rad(raw, zero, direction)
        deg = math.degrees(rad)
        hdeg = math.degrees(hrad)
        target = home_raw(zero, direction, hrad)
        feasible = 0.0 <= target <= TICKS_PER_TURN - 1
        rows.append({
            "id": sid,
            "joint": name,
            "zero_raw": zero,
            "direction": direction,
            "observed_raw": raw,
            "angle_deg": round(deg, 2),
            "home_deg": round(hdeg, 2),
            "error_deg": round(deg - hdeg, 2),
            "home_raw_needed": round(target, 1),
            "home_raw_in_12bit": feasible,
        })
    return rows


def stand_is_zero_conflict():
    """用户「当前站姿=0」与一手约定的冲突检查（静态判据，不依赖抓帧）。"""
    # 调试记录.md:266：髋 pitch ±26°、踝 ∓26°、颈和头 pitch +20° 是 DEFAULT_POSITION 偏移。
    nonzero_home = [sid for sid, _n, _z, _d, _r, hrad in SNAPSHOT
                    if abs(math.degrees(hrad)) > 5.0]
    return {
        "verdict": "CONFLICT" if nonzero_home else "NO_CONFLICT",
        "joints_with_nonzero_home_deg": nonzero_home,
        "reason": "站姿关节角非零（髋/踝/颈/头），把站姿写成 zero 会吞掉 DEFAULT_POSITION，"
                  "固件 'limits exclude official home angle' 必然拒；见 fanhao 调试记录.md:266",
        "correct_zero_definition": "零位 = 官方 DEFAULT_POSITION 之外的机械基准；"
                                   "先摆官方站姿，再用 0x0B 把当前位置校准到 2048，"
                                   "然后 TOML 里写 zero_raw=2048、direction=-1、HOME 角为偏移。",
    }


def recalibration_workorder():
    return [
        "0. 停机、15 颗卸力，做备份：/etc/robot/feetech-ft5/hd1910-calibration.toml → 带时间戳副本。",
        "1. 用 servo-web 把机器摆到官方站姿（servo-web/poses/站-2026-09-20.json；"
        "见 fanhao 踩坑记录：servo-web 的站姿与官方 HOME 是同一组角度）。",
        "2. 对每颗舵机走 0x0B 位置校准（不带参数=校成 2048）："
        "tools/servo-web/feetech.py:222 calibrate_to(sid, value=None)。"
        "不要写扭矩开关 128 —— HD-1910 固件 3.46 不支持，应答成功但 offset 不变。",
        "3. 关扭矩到校准完成之间不要 sleep；实测颈部等几十毫秒会掉 80 步（约 7°）。"
        "校完立刻回读位置 + 偏移寄存器 31（pos-offset）确认，别信应答里的成功。",
        "4. 15 颗都校完后写 TOML：zero_raw=2048、direction=-1、"
        "按官方 HOME 角填 min_rad/max_rad，imu_mount_verified 需重新确认（样机值不可继承）。",
        "5. 按 rad=(raw−zero)×dir×2π/4096 复算 15 关节角，跟实物逐项对照；"
        "对得上再 motion_enabled=true 和 HOME。",
        "6. 验收门槛：每关节离 HOME ≤5°、机身倾斜 ≤10°、连续 3 帧（fanhao 踩坑记录.md:400）。",
    ]


def build_report(snapshot=SNAPSHOT):
    fp = fingerprint(snapshot)
    rows = angle_report(snapshot)
    conflict = stand_is_zero_conflict()
    out_of_range = [r for r in rows if not r["home_raw_in_12bit"]]
    over5 = [r for r in rows if abs(r["error_deg"]) > 5.0]
    return {
        "tool": "md_calib_forensics",
        "data_source": "docs/active/microduck-站立-全自动尝试与阻断报告-2026-12-01.md §15 关节实测（20:07）",
        "primary_sources": [
            "fanhao375/microduck-replica 踩坑记录.md:178-186（样机零位 2281、2176……）",
            "fanhao375/microduck-replica 踩坑记录.md:140-148（0x0B 校准、不要 sleep）",
            "fanhao375/microduck-replica 调试记录.md:266（站姿不是零点）",
            "fanhao375/microduck-replica tools/FeeTech_HD1910M_Servo/src/registers.rs:120-121,138,150",
        ],
        "fingerprint": fp,
        "stand_as_zero": conflict,
        "joint_count": len(rows),
        "joints_over_5deg": len(over5),
        "home_raw_out_of_12bit": [r["id"] for r in out_of_range],
        "joints": rows,
        "recalibration_workorder": recalibration_workorder(),
        "verdict": ("CALIBRATION_BASELINE_INVALID" if fp["verdict"] == "SAMPLE_CALIB_SUSPECTED"
                    else "BASELINE_NOT_IDENTIFIED"),
        "ship_verdict": "NOT_SHIPPABLE",
        "live_hardware_accessed": False,
    }


def print_report(rep):
    fp = rep["fingerprint"]
    print("=== 指纹 ===")
    print("判定:", fp["verdict"], "|", fp["rule"])
    for h in fp["hits"]:
        print("  命中 ID%-3d 一手=%-5d 实测=%-5d tol=%d" %
              (h["id"], h["expected"], h["actual"], h["tol"]))
    print("\n=== 站姿=0 冲突 ===")
    print("判定:", rep["stand_as_zero"]["verdict"])
    print("  非零 HOME 关节:", rep["stand_as_zero"]["joints_with_nonzero_home_deg"])
    print("  ", rep["stand_as_zero"]["reason"])
    print("\n=== 角度重算（20:07 快照）===")
    print("  ID  名称                 zero  dir   观测raw   角度°   HOME°   误差°  HOME所需raw  12位内")
    for r in rep["joints"]:
        print("  %-3d %-18s %5d %3d %8d %8.2f %8.2f %8.2f %11.1f  %s" %
              (r["id"], r["joint"], r["zero_raw"], r["direction"], r["observed_raw"],
               r["angle_deg"], r["home_deg"], r["error_deg"], r["home_raw_needed"],
               "OK" if r["home_raw_in_12bit"] else "OUT"))
    print("\n  超 5° 关节数: %d/15 ; HOME raw 越界: %s" %
          (rep["joints_over_5deg"], rep["home_raw_out_of_12bit"]))
    print("\n=== 正确重采作业单 ===")
    for line in rep["recalibration_workorder"]:
        print(" ", line)
    print("\n总判定:", rep["verdict"], "| ship_verdict=", rep["ship_verdict"],
          "| live_hardware_accessed=", rep["live_hardware_accessed"])


def selfcheck():
    """带负对照：改坏样本必须变红。"""
    checks = []

    # 正例：原快照应命中样机指纹
    pos = fingerprint(SNAPSHOT)
    checks.append(("positive_sample_fingerprint", pos["verdict"] == "SAMPLE_CALIB_SUSPECTED"))

    # 负对照 1：把三个强锚点改成 2048，必须不再命中
    clean = []
    for row in SNAPSHOT:
        sid, name, zero, direction, raw, hrad = row
        if sid in (20, 21, 34):
            zero = 2048
        clean.append((sid, name, zero, direction, raw, hrad))
    neg = fingerprint(clean)
    checks.append(("negative_control_clean_calib", neg["verdict"] == "NOT_MATCHED"))

    # 换算自检：zero=2048, dir=-1, raw=1024 → 角度应为 +90°
    checks.append(("rad_formula_sign", abs(position_rad(1024, 2048, -1) - math.pi / 2) < 1e-12))
    # 负对照：方向取 +1 时符号必须翻转
    checks.append(("rad_formula_direction_negative_control",
                   abs(position_rad(1024, 2048, +1) + math.pi / 2) < 1e-12))

    # HOME raw 反解自检：zero=2048, dir=-1, home=+0.349 rad → raw < 2048 且在 12 位内
    h = home_raw(2048, -1, 0.349)
    checks.append(("home_raw_in_range", 0 <= h <= 4095))
    # 负对照：1.5π 对应 3072 counts，raw 应为负（越界）。
    # 注意 π 恰好落在 raw=0，是边界内，不能拿来当越界负对照（第一次自检就踩了这个坑）。
    h_bad = home_raw(2048, -1, math.pi * 1.5)
    checks.append(("home_raw_out_of_range_negative_control", not (0 <= h_bad <= 4095)))

    # 站姿=0 冲突：官方 HOME 有非零关节，必须判冲突
    checks.append(("stand_zero_conflict", stand_is_zero_conflict()["verdict"] == "CONFLICT"))

    # TOML 现场入口：样机值必须变红，改回 2048 必须变绿
    import tempfile, os
    with tempfile.TemporaryDirectory() as td:
        sample = os.path.join(td, "sample.toml")
        with open(sample, "w", encoding="utf-8") as f:
            f.write("[[joints]]\nid = 20\nzero_raw = 2281\ndirection = -1\n\n")
            f.write("[[joints]]\nid = 21\nzero_raw = 2176\ndirection = -1\n")
        checks.append(("toml_sample_fingerprint",
                       toml_fingerprint(sample)["verdict"] == "SAMPLE_CALIB_SUSPECTED"))
        clean = os.path.join(td, "clean.toml")
        with open(clean, "w", encoding="utf-8") as f:
            f.write("[[joints]]\nid = 20\nzero_raw = 2048\ndirection = -1\n\n")
            f.write("[[joints]]\nid = 21\nzero_raw = 2048\ndirection = -1\n")
        checks.append(("toml_clean_negative_control",
                       toml_fingerprint(clean)["verdict"] == "NOT_MATCHED"))

    # calibration-status 现场快照：正例 + 负对照
    import tempfile

    def mk_status(overrides=None):
        joints = [{"id": sid, "name": "j%d" % sid, "zero_raw": 2048,
                   "direction": -1, "calibrated": True,
                   "min_rad": -1.0, "max_rad": 1.0}
                  for sid in sorted(EXPECTED_JOINT_IDS)]
        cal = {"motion_enabled": False, "imu_mount_verified": True,
               "imu_bus_protocol": "feetech", "imu_mount_quat": [1, 0, 0, 0],
               "joints": joints}
        st = {"calibration_path": "/etc/robot/feetech-ft5/hd1910-calibration.toml",
              "calibration": cal, "uncalibrated_joints": [], "imu_source": "bus",
              "motion_validation": None, "note": "capture test"}
        if overrides:
            st.update(overrides)
        return st

    def status_verdict(st, local=None, wrap=True):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "status.ndjson")
            rows = [{"status": "OK", "result": st}] if wrap else st
            with open(p, "w", encoding="utf-8") as f:
                json.dump(rows, f, ensure_ascii=False)
            return calibration_status_fingerprint(p, local)["verdict"]

    checks.append(("calib_status_clean", status_verdict(mk_status()) == "CALIB_OK"))
    sample = mk_status()
    for j in sample["calibration"]["joints"]:
        if j["id"] == 20:
            j["zero_raw"] = 2281
        if j["id"] == 21:
            j["zero_raw"] = 2176
        if j["id"] == 34:
            j["zero_raw"] = 1372
    checks.append(("calib_status_sample_fingerprint",
                   status_verdict(sample) == "SAMPLE_CALIB_SUSPECTED"))
    bad = mk_status({"uncalibrated_joints": ["22"]})
    checks.append(("neg_calib_uncalibrated_joint",
                   status_verdict(bad) == "CALIB_FAIL"))
    bad = mk_status({"motion_validation": "limits exclude official home angle"})
    checks.append(("neg_calib_motion_validation",
                   status_verdict(bad) == "CALIB_FAIL"))
    bad = mk_status()
    bad["calibration"]["imu_bus_protocol"] = "auto"
    checks.append(("neg_calib_protocol_auto", status_verdict(bad) == "CALIB_FAIL"))
    bad = mk_status()
    bad["calibration"]["imu_mount_verified"] = False
    checks.append(("neg_calib_mount_unverified", status_verdict(bad) == "CALIB_FAIL"))
    bad = mk_status()
    del bad["calibration_path"]
    checks.append(("neg_calib_missing_path", status_verdict(bad) == "UNVERIFIED"))
    checks.append(("neg_calib_bad_reply_ignored",
                   status_verdict({"status": "RPC_ERROR", "result": None},
                                  wrap=False) == "UNVERIFIED"))
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "local.toml")
        with open(p, "w", encoding="utf-8") as f:
            f.write("[[joints]]\nid = 20\nzero_raw = 999\ndirection = -1\n")
        checks.append(("neg_calib_local_toml_mismatch",
                       status_verdict(mk_status(), local=p) == "CALIB_FAIL"))

    ok = True
    for name, passed in checks:
        print("  %-42s %s" % (name, "PASS" if passed else "FAIL"))
        ok = ok and passed
    print("SELFCHECK", "ALL_PASS" if ok else "FAILED", "(%d/%d)" %
          (sum(1 for _, p in checks if p), len(checks)))
    return 0 if ok else 2


def load_toml(path):
    """从 hd1910-calibration.toml 的本地副本读出 (id, name, zero_raw, direction)。

    只取标定常量，不取观测 raw / HOME（TOML 里没有当前姿态），
    因此 --toml 模式只做指纹判定，不做角度重算。
    """
    blocks, cur = [], {}
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if line.startswith("[[joints]]"):
                if cur:
                    blocks.append(cur)
                cur = {}
                continue
            if line.startswith("[") and not line.startswith("[["):
                if cur:
                    blocks.append(cur)
                    cur = {}
                continue
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            cur[key.strip()] = val.split("#", 1)[0].strip()
    if cur:
        blocks.append(cur)
    out = []
    for b in blocks:
        if "id" not in b or "zero_raw" not in b:
            continue
        out.append((int(b["id"]), b.get("name", "").strip('"'),
                    int(b["zero_raw"]), int(b.get("direction", "-1"))))
    return out


def toml_fingerprint(path):
    joints = load_toml(path)
    z = {sid: zero for sid, _n, zero, _d in joints}
    hits = []
    for sid, expected in SAMPLE_MARKERS.items():
        actual = z.get(sid)
        if actual is None:
            continue
        tol = 15 if sid == 33 else 0
        if abs(actual - expected) <= tol:
            hits.append({"id": sid, "expected": expected, "actual": actual, "tol": tol})
    return {"joint_count": len(joints), "verdict": "SAMPLE_CALIB_SUSPECTED"
            if len(hits) >= 2 else "NOT_MATCHED", "hits": hits,
            "note": "只判标定文件，不含姿态；角度重算请用 20:07 快照模式"}


EXPECTED_JOINT_IDS = {20, 21, 22, 23, 24, 30, 31, 32, 33, 34, 10, 11, 12, 13, 14}


def _load_json_entries(path):
    """接受单份 JSON 对象/数组，或 md_capture_calibration 的 NDJSON。"""
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    try:
        obj = json.loads(text)
    except ValueError:
        entries = []
        for line in text.splitlines():
            if line.strip():
                entries.append(json.loads(line))
        return entries
    return obj if isinstance(obj, list) else [obj]


def _ok_calibration_status(entries):
    """只认 OK 回包且带 calibration_path 的结果；坏回包不作证据。"""
    out = []
    for e in entries:
        if not isinstance(e, dict) or e.get("status") not in (None, "OK"):
            continue
        result = e.get("result") if "result" in e else e
        if isinstance(result, dict) and "calibration_path" in result:
            out.append(result)
    return out


def calibration_status_fingerprint(path, local_toml=None):
    """判 robot.busCommand calibration-status —— 板上内存中的零位/方向/IMU 真值。

    一手字段（control.48 feetech_commissioning.rs:360-379；feetech.rs:1141-1218）：
      calibration_path / calibration{ motion_enabled, imu_mount_verified,
      imu_bus_protocol, imu_mount_quat, joints[] } / uncalibrated_joints /
      imu_source / motion_validation。注意 imu_mount 子对象仅 module IMU 才有；
      bus IMU 的 mount 是 calibration 顶层字段。
    这是**启动/最近一次 capture/verify-imu 后的内存缓存**，改盘上 TOML 不重启仍读旧值。
    """
    rows = _ok_calibration_status(_load_json_entries(path))
    rep = {
        "source": "robot.busCommand calibration-status (read-only memory snapshot)",
        "verdict": "UNVERIFIED", "samples": len(rows), "checks": {},
        "observed": {}, "note": "字段缺失一律 UNVERIFIED，不拿缺省当 PASS",
    }
    if not rows:
        rep["checks"]["calibration_path"] = "UNVERIFIED"
        return rep
    st = rows[-1]
    cal = st.get("calibration") if isinstance(st.get("calibration"), dict) else None
    joints = cal.get("joints") if cal and isinstance(cal.get("joints"), list) else None
    rep["observed"] = {
        "calibration_path": st.get("calibration_path"),
        "imu_source": st.get("imu_source"),
        "motion_validation": st.get("motion_validation"),
        "uncalibrated_joints": st.get("uncalibrated_joints"),
        "motion_enabled": cal.get("motion_enabled") if cal else None,
        "imu_mount_verified": cal.get("imu_mount_verified") if cal else None,
        "imu_bus_protocol": cal.get("imu_bus_protocol") if cal else None,
    }

    ck = rep["checks"]
    ck["calibration_path"] = "PASS" if isinstance(st.get("calibration_path"), str) \
        and st["calibration_path"] else "UNVERIFIED"
    if joints is None:
        ck["joints"] = "UNVERIFIED"
    else:
        ids = [j.get("id") for j in joints if isinstance(j, dict)]
        zeros = [j.get("zero_raw") for j in joints if isinstance(j, dict)]
        dirs = [j.get("direction") for j in joints if isinstance(j, dict)]
        ck["joint_count"] = "PASS" if len(joints) == 15 else "FAIL"
        ck["joint_ids"] = "PASS" if len(ids) == 15 and set(ids) == EXPECTED_JOINT_IDS else "FAIL"
        ck["zero_raw_range"] = "PASS" if len(zeros) == 15 and all(
            isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 4095
            for v in zeros) else "FAIL"
        ck["direction_sign"] = "PASS" if len(dirs) == 15 and all(
            v in (-1, 1) for v in dirs) else "FAIL"
        calibrated = [j.get("calibrated") for j in joints if isinstance(j, dict)]
        ck["calibrated"] = "PASS" if len(calibrated) == 15 and all(
            v is True for v in calibrated) else "FAIL"
        hits = []
        for sid, expected in SAMPLE_MARKERS.items():
            for j in joints:
                if isinstance(j, dict) and j.get("id") == sid:
                    actual = j.get("zero_raw")
                    tol = 15 if sid == 33 else 0
                    if isinstance(actual, int) and abs(actual - expected) <= tol:
                        hits.append({"id": sid, "expected": expected,
                                     "actual": actual, "tol": tol})
        rep["sample_marker_hits"] = hits

    missing = st.get("uncalibrated_joints")
    ck["uncalibrated_joints"] = "PASS" if isinstance(missing, list) and not missing \
        else ("UNVERIFIED" if missing is None else "FAIL")
    mv = st.get("motion_validation")
    ck["motion_validation"] = "PASS" if mv is None else ("UNVERIFIED" if "motion_validation"
                                                         not in st else "FAIL")
    source = st.get("imu_source")
    if cal and source == "bus":
        ck["imu_mount_verified"] = "PASS" if cal.get("imu_mount_verified") is True else "FAIL"
        proto = cal.get("imu_bus_protocol")
        ck["imu_bus_protocol"] = "FAIL" if str(proto).lower() == "auto" else (
            "PASS" if isinstance(proto, str) else "UNVERIFIED")
    elif isinstance(st.get("imu_mount"), dict):
        ck["imu_mount_verified"] = "PASS" if st["imu_mount"].get("verified") is True else "FAIL"
        ck["imu_bus_protocol"] = "NOT_APPLICABLE"
    else:
        ck["imu_mount_verified"] = "UNVERIFIED"
        ck["imu_bus_protocol"] = "UNVERIFIED"

    if local_toml and joints is not None:
        local = {sid: (zero, d) for sid, _n, zero, d in load_toml(local_toml)}
        live = {j["id"]: (j.get("zero_raw"), j.get("direction"))
                for j in joints if isinstance(j, dict) and "id" in j}
        ck["local_toml_matches_live"] = "PASS" if local and local == live else "FAIL"

    if len(rep.get("sample_marker_hits", [])) >= 2:
        rep["verdict"] = "SAMPLE_CALIB_SUSPECTED"
    elif any(v == "UNVERIFIED" for v in ck.values()):
        rep["verdict"] = "UNVERIFIED"
    elif any(v == "FAIL" for v in ck.values()):
        rep["verdict"] = "CALIB_FAIL"
    else:
        rep["verdict"] = "CALIB_OK"
    return rep


def main(argv):
    if "--selfcheck" in argv:
        return selfcheck()
    if "--from-calibration-status" in argv:
        i = argv.index("--from-calibration-status")
        if i + 1 >= len(argv):
            print("MISSING_CALIBRATION_STATUS_PATH")
            return 2
        local = argv[argv.index("--toml") + 1] if "--toml" in argv \
            and argv.index("--toml") + 1 < len(argv) else None
        rep = calibration_status_fingerprint(argv[i + 1], local)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return {"CALIB_OK": 0, "NOT_MATCHED": 0, "UNVERIFIED": 3,
                "CALIB_FAIL": 2, "SAMPLE_CALIB_SUSPECTED": 3}[rep["verdict"]]
    if "--toml" in argv:
        i = argv.index("--toml")
        if i + 1 >= len(argv):
            print("MISSING_TOML_PATH"); return 2
        rep = toml_fingerprint(argv[i + 1])
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 3 if rep["verdict"] == "SAMPLE_CALIB_SUSPECTED" else 0
    rep = build_report()
    if "--check" in argv:
        print(rep["verdict"], rep["fingerprint"]["verdict"],
              rep["stand_as_zero"]["verdict"])
    else:
        print_report(rep)
    return 3 if rep["fingerprint"]["verdict"] == "SAMPLE_CALIB_SUSPECTED" else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
