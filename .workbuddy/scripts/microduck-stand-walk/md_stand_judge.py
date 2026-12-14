"""站立/迈步执行器的判据纯函数 —— 单一权威，可离线自测（含负对照）。

设计原则（项目铁律）：
  - 判据独立于被测值：不拿"读数存在"当"状态正确"。
  - 不用"恒真兜底 or"（`'x' in text or 'y' not in text` 这种后者几乎恒真，等于永远 PASS）。
  - 缺数据 -> UNVERIFIED，不假判 PASS 也不假判 FAIL。
  - 阈值单一权威在调用方传入（TILT_LIMIT/FALL_LIMIT/MIN_VOLT/MIN_DISP）。

一手依据：docs/active/microduck-站立与迈步实测作业单-2026-12-01.md
         + ft1910/robotctl/src/monitor.rs + duck-ipc-proto/src/lib.rs
纯函数、无副作用、不连板，便于 CLI selftest 直接测。
"""
import re, math


def judge_health(text, min_volt=7.2):
    """robotctl health 文本 -> dict。修正三个假绿：degraded 不算 healthy、IMU 必须明确 ready、电压必须显式抓到。"""
    low = (text or "").lower()
    healthy = ("healthy" in low and "unhealthy" not in low and "degraded" not in low)
    # 只有明确 imu ready 才算；orientation frozen / imu fault / 缺失都算不就绪。
    # 2026-12-14 修正假红：robotctl health 文本把字段对齐成 "imu       ready"（多空格），
    # 连续子串 "imu ready" 匹配不到 -> 板上真 ready 却被判 FAIL（见 cmdcompat-probe-20261214-2052.json）。
    # 改用 \s+ 兼容 1..N 个空格/换行，仍严格排除 frozen/fault。
    imu_ready = (bool(re.search(r"\bimu\s+ready\b", low)) and "orientation frozen" not in low
                 and "imu fault" not in low)
    mv = re.findall(r"(\d+\.\d+)\s*V", text or "")
    volt = float(mv[0]) if mv else None
    return dict(healthy=healthy, imu_ready=imu_ready,
                volt=volt, volt_ok=(volt is not None and volt >= min_volt),
                volt_candidates=mv[:6])


def judge_serial(text):
    """fuser -v /dev/ttyS2 输出 -> (独占且是 robotd?, 说明)。
    修正：原 `'robotd' in o or 'python' not in o` 后者恒真。现在必须出现 robotd 且无其它进程名。"""
    low = (text or "").lower()
    if not low.strip():
        return False, "no fuser output (串口无占用者)"
    has_robotd = "robotd" in low
    others = [n for n in ("python", "fanhao", "stty", "minicom", "cat") if n in low]
    ok = has_robotd and not others
    return ok, "robotd=%s others=%s" % (has_robotd, others or "none")


def judge_no_readonly_flag(text):
    """ps 输出 -> bool。修正：空串时 `'--read-only' not in ''` 恒真 → 必须抓到 robotd 进程行。"""
    low = (text or "").lower()
    lines = [ln for ln in low.splitlines() if "robotd" in ln]
    if not lines:
        return False, "未抓到 robotd 进程行（不能凭空判 PASS）"
    bad = [f for f in ("--read-only", "--commissioning") if any(f in ln for ln in lines)]
    if bad:
        return False, "robotd 带只读标志: " + ",".join(bad)
    return True, "robotd 进程存在且无 --read-only/--commissioning"


def judge_policy(rc, text):
    """robotctl policy list -> bool。修正：原 `rc==0 or 'read-only' not in o` 后者恒真。"""
    low = (text or "").lower()
    return rc == 0 and "read-only" not in low and "denied" not in low and "error" not in low


def judge_cmds(robot_help, policy_help):
    """--help 文本 -> dict。板上版本可能与源码副本不同，命令缺失必须停。"""
    have = [x for x in ("init", "enable", "relax") if re.search(r"\b" + x + r"\b", robot_help or "")]
    return dict(robot=have, robot_ok=(len(have) == 3),
                policy_load=("load" in (policy_help or "")))


def judge_tilt(samples, tilt_limit=3.0, fall_limit=45.0):
    """站立采样 -> dict。
    修正最关键假绿：旧版把「急停线 45°」当成站立门槛，44° 也 PASS 还放行迈步。
    现在 within 严格用 tilt_limit(3°)，fall_limit 只用于急停。
    新增 picked_up：人把鸭子提起来不算站稳。
    """
    tilts = [(s.get("pitch"), s.get("roll")) for s in samples if s.get("pitch") is not None]
    if not tilts:
        return dict(verdict="UNVERIFIED", n=0, max_tilt=None,
                    within=False, no_fall=False, emergency=False,
                    reason="无 gravity 读数 -> monitor json 字段待核实（不假判 PASS）")
    # 🔴 2026-12-03：解析层不再把缺失 fallen/picked_up 默认成 False。
    # 这里必须把「没采到」标 UNVERIFIED，避免同一帧在 md_verify_five 与站立链路结论相反。
    miss_fallen = sum(1 for s in samples if s.get("fallen") is None)
    miss_picked = sum(1 for s in samples if s.get("picked_up") is None)
    if miss_fallen or miss_picked:
        return dict(verdict="UNVERIFIED", n=len(tilts), max_tilt=None,
                    within=False, no_fall=False, emergency=False,
                    missing_fallen=miss_fallen, missing_picked=miss_picked,
                    reason="fallen 缺%d帧 / picked_up 缺%d帧 -> UNVERIFIED（不把缺失当没摔倒）" %
                           (miss_fallen, miss_picked))
    max_tilt = max(max(abs(p), abs(r)) for p, r in tilts)
    fallen_n = sum(1 for s in samples if s.get("fallen"))
    picked_n = sum(1 for s in samples if s.get("picked_up"))
    within = max_tilt <= tilt_limit
    no_fall = (fallen_n == 0 and picked_n == 0)
    emergency = (max_tilt > fall_limit or not no_fall)
    if within and no_fall:
        verdict = "PASS"
    else:
        verdict = "FAIL"
    return dict(verdict=verdict, n=len(tilts), max_tilt=max_tilt,
                fallen_n=fallen_n, picked_n=picked_n,
                within=within, no_fall=no_fall, emergency=emergency,
                tilt_limit=tilt_limit, fall_limit=fall_limit)


def judge_displacement(samples, min_disp=0.05):
    """迈步采样 -> dict。odom 全程恒0 -> UNVERIFIED（项目已知 odom 曾恒0，需拍视频），不假判 FAIL。"""
    pos_list = [s.get("pos") for s in samples
                if s.get("pos") and len(s["pos"]) >= 2]
    if len(pos_list) < 2:
        return dict(verdict="UNVERIFIED", disp=None, n=len(pos_list),
                    reason="odom 读数缺失/不足2帧，字段待核实（不假判 PASS/FAIL）")
    try:
        p0 = (float(pos_list[0][0]), float(pos_list[0][1]))
        pf = (float(pos_list[-1][0]), float(pos_list[-1][1]))
    except (TypeError, ValueError, IndexError):
        return dict(verdict="UNVERIFIED", disp=None, n=len(pos_list),
                    reason="odom 坐标非数值，不假判")
    moved = any(abs(float(p[0]) - p0[0]) > 1e-6 or abs(float(p[1]) - p0[1]) > 1e-6
                for p in pos_list)
    if not moved:
        return dict(verdict="UNVERIFIED", disp=0.0, n=len(pos_list),
                    reason="odom 全程恒0 -> UNVERIFIED（项目已知 odom 曾恒0，需拍视频人工判）")
    disp = math.hypot(pf[0] - p0[0], pf[1] - p0[1])
    return dict(verdict=("PASS" if disp >= min_disp else "FAIL"), disp=disp,
                n=len(pos_list), min_disp=min_disp)


if __name__ == "__main__":
    """CLI selftest：正例 + 针对已发现假绿的负对照（改坏必红）。"""
    ok = tot = 0
    def chk(name, cond, detail=""):
        global ok, tot
        tot += 1; ok += 1 if cond else 0
        print("  [%s] %-26s %s" % ("PASS" if cond else "FAIL", name, detail), flush=True)

    # ---- health：正例 ----
    h = judge_health("robot healthy\nbattery 7.80 V (62%)\nbus ok\nimu ready", 7.2)
    chk("health_pos", h["healthy"] and h["imu_ready"] and h["volt_ok"],
        "healthy=%s imu=%s volt=%s" % (h["healthy"], h["imu_ready"], h["volt"]))
    # 2026-12-14 正对照：板上真实 health 文本是多空格对齐 "imu       ready"，
    # 旧连续子串匹配会假红；正则 \s+ 必须兼容。证据 cmdcompat-probe-20261214-2052.json。
    h = judge_health("robot healthy\n  loop 50.0 Hz\n  bus ok\n  imu       ready\n  battery 7.89 V (80%)", 7.2)
    chk("health_multispace_imu", h["healthy"] and h["imu_ready"] and h["volt_ok"],
        "多空格对齐 imu       ready 必须判 ready (板上真文本)")
    # ---- health：负对照（原代码会误判的三种）----
    h = judge_health("robot degraded\nbattery 7.80 V\nimu ready", 7.2)
    chk("neg_degraded", not h["healthy"], "degraded 必须不算 healthy")
    h = judge_health("robot healthy\nbattery 7.80 V\norientation frozen", 7.2)
    chk("neg_imu_frozen", not h["imu_ready"], "orientation frozen 必须 imu_ready=False")
    h = judge_health("robot healthy\nbattery 6.85 V\nimu ready", 7.2)
    chk("neg_low_volt", not h["volt_ok"], "6.85V < 7.2V 必须拦")
    h = judge_health("robot healthy\nimu ready", 7.2)
    chk("neg_no_volt", not h["volt_ok"], "无电压读数必须拦（不拿缺省当PASS）")

    # ---- serial：正例 + 负对照 ----
    ok_s, det = judge_serial("COMMAND\n/dev/ttyS2: root 19837 f.... robotd")
    chk("serial_pos", ok_s, det)
    ok_s, det = judge_serial("COMMAND\n/dev/ttyS2: root 19837 f.... robotd root 99 f.... python")
    chk("neg_serial_others", not ok_s, det)
    ok_s, det = judge_serial("")
    chk("neg_serial_empty", not ok_s, det)

    # ---- no_readonly_flag：正例 + 负对照（空输出恒真假绿）----
    ok_r, det = judge_no_readonly_flag("10115 ?  Ss  /opt/robot/robotd --config x")
    chk("readonly_pos", ok_r, det)
    ok_r, det = judge_no_readonly_flag("")
    chk("neg_readonly_empty", not ok_r, "ps 空输出不能假判 PASS")
    ok_r, det = judge_no_readonly_flag("10115 ?  Ss  /opt/robot/robotd --read-only")
    chk("neg_readonly_flag", not ok_r, "带 --read-only 必须拦")
    ok_r, det = judge_no_readonly_flag("some unrelated process")
    chk("neg_readonly_norob", not ok_r, "无 robotd 行必须拦")

    # ---- policy：正例 + 负对照 ----
    chk("policy_pos", judge_policy(0, "slot0: seed-v5\nslot1: self-trained"), "rc=0")
    chk("neg_policy_rc", not judge_policy(1, "slot0: seed-v5"), "rc!=0 必须拦")
    chk("neg_policy_ro", not judge_policy(0, "denied: read-only mode"), "read-only 必须拦")

    # ---- cmds：正例 + 负对照（板上版本可能缺命令）----
    cm = judge_cmds("robot init enable relax rest", "policy load list")
    chk("cmds_pos", cm["robot_ok"] and cm["policy_load"], str(cm))
    cm = judge_cmds("robot init rest", "policy load list")
    chk("neg_cmds_missing", not cm["robot_ok"], "缺 enable/relax 必须拦")

    # ---- tilt：正例 + 最关键负对照（44° 原代码会 PASS）----
    def sl(p=0.0, r=0.0, fallen=False, picked=False, pos=None, g=True):
        return dict(pitch=(p if g else None), roll=r, fallen=fallen,
                    picked_up=picked, pos=pos)
    t = judge_tilt([sl(2.0, -1.5), sl(1.0, 0.5)], 3.0, 45.0)
    chk("tilt_pos", t["verdict"] == "PASS" and t["within"], "max=%.2f" % t["max_tilt"])
    t = judge_tilt([sl(44.0)], 3.0, 45.0)
    chk("neg_tilt_44deg", (not t["within"]) and t["verdict"] == "FAIL",
        "44° 必须 FAIL（原 max(3,45) 会误 PASS 并放行迈步）")
    t = judge_tilt([sl(1.0, fallen=True)], 3.0, 45.0)
    chk("neg_tilt_fallen", (not t["no_fall"]) and t["emergency"],
        "fallen 必须触发急停")
    t = judge_tilt([sl(1.0, picked=True)], 3.0, 45.0)
    chk("neg_tilt_picked", (not t["no_fall"]) and t["verdict"] == "FAIL",
        "picked_up 必须不算站稳（原代码没查）")
    t = judge_tilt([sl(g=False)], 3.0, 45.0)
    chk("neg_tilt_no_g", t["verdict"] == "UNVERIFIED" and not t["within"],
        "无 gravity -> UNVERIFIED 不假判 PASS")
    t = judge_tilt([sl(50.0)], 3.0, 45.0)
    chk("neg_tilt_emergency", t["emergency"], ">45° 必须急停")
    t = judge_tilt([dict(sl(1.0), fallen=None)], 3.0, 45.0)
    chk("neg_tilt_missing_fallen_unverified",
        t["verdict"] == "UNVERIFIED" and t.get("missing_fallen") == 1,
        "fallen 缺失 -> UNVERIFIED（旧版默认 False 会假判没摔倒）")
    t = judge_tilt([dict(sl(1.0), picked_up=None)], 3.0, 45.0)
    chk("neg_tilt_missing_picked_unverified",
        t["verdict"] == "UNVERIFIED" and t.get("missing_picked") == 1,
        "picked_up 缺失 -> UNVERIFIED")

    # ---- displacement：正例 + 负对照 ----
    d = judge_displacement([dict(pos=[0, 0, 0]), dict(pos=[0.2, 0.1, 0])], 0.05)
    chk("disp_pos", d["verdict"] == "PASS", "disp=%.3f" % d["disp"])
    d = judge_displacement([dict(pos=[0, 0, 0]), dict(pos=[0, 0, 0, ])], 0.05)
    chk("neg_disp_zero", d["verdict"] == "UNVERIFIED", "odom 恒0 -> UNVERIFIED 不假判 FAIL")
    d = judge_displacement([dict(pos=[0, 0, 0]), dict(pos=[0.01, 0, 0])], 0.05)
    chk("neg_disp_short", d["verdict"] == "FAIL", "位移不足必须 FAIL")
    d = judge_displacement([], 0.05)
    chk("neg_disp_none", d["verdict"] == "UNVERIFIED", "无采样 -> UNVERIFIED")

    print("SELFTEST %d/%d %s" % (ok, tot, "ALL_PASS" if ok == tot else "FAIL"), flush=True)
    raise SystemExit(0 if ok == tot else 1)
