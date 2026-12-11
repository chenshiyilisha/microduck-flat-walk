#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
md_health_forensics.py — robotctl health --json 板载行为只读取证（2026-12-02）

来源：.workbuddy/evidence/posture_pre/posture_pre.health.json
      这是 12-01 10:29 UTC 从真板抓的 health 回包，之前从未被分析。
本工具把其中可直接判定的板载行为固化为判据，上线后抓新 health 用同一口径复核。

只读：不连板、不写寄存器、不判五项、不翻 ship_verdict。

判据（core，决定 verdict）：
  H1 IMU      ready=true 且 consecutive_stale_blocks/stale_blocks 存在且 <25 / ==0
              （字段带 serde default：缺失 -> UNVERIFIED，绝不把 0 当健康）
  H2 电压     battery.volts >= 7.2 -> OK；< -> FAIL(LOW)；缺失/非数 -> UNVERIFIED
  H3 控制环   achieved_hz>=45 且 missed==0 且 ticks>0 -> OK
  H4 总线     consecutive_errors==0 且 startup_failures==0 -> OK

观测（informational，不进 verdict）：
  H5 updaterd  unit active 且无 socket error -> READY；否则 INACTIVE（推送前须拉起）
  H6 healthy   robot.healthy=true 但仍有 unit inactive/service error -> PARTIAL
  H7 origins   robotd 与各 daemon 的 exe/version/revision（混合来源观测）
  H8 frames    meta.frames==0 -> NO_FRAMES（无 monitor 帧，不能判五项）

用法：
  $PY md_health_forensics.py --health <health.json> [--meta <meta.json>]
  $PY md_health_forensics.py --selfcheck
"""
import argparse
import copy
import json
import math
import os
import sys

VOLT_MIN = 7.2
HZ_MIN = 45.0
STALE_FROZEN = 25

BASE = {
    "robot": {
        "healthy": True,
        "battery": {"volts": 7.967518164032955, "percent": 85.46988525205975},
        "control_loop": {"target_hz": 50.0, "achieved_hz": 49.953886168968616,
                         "ticks": 28300, "missed": 0, "last_tick_age_ms": 7},
        "bus": {"consecutive_errors": 0, "startup_failures": 0},
        "imu": {"ready": True, "stale_blocks": 0, "consecutive_stale_blocks": 0},
    },
    "software": {
        "services": [
            {"name": "updaterd", "version": None, "revision": None,
             "error": "cannot reach updaterd at /run/updaterd.sock: No such file or directory"},
            {"name": "robotd", "version": "0.15.1", "revision": None},
        ],
        "units": [
            {"unit": "updaterd.service", "state": "inactive"},
            {"unit": "robotd.service", "state": "active",
             "identity": {"service": "robotd", "version": "0.15.1",
                          "exe": "/opt/robot/fanhao/robotd", "pid": 1031}},
        ],
        "warnings": ["updaterd could not be asked what it is running"],
    },
    "remote": {"state": "signed_out", "since": 1796047210},
}
BASE_META = {"frames": 0, "host": "192.168.50.216",
             "commands": ["robotctl monitor --json", "robotctl health --json"]}


def _num(v):
    if isinstance(v, bool):
        return None
    if not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def _sub(d, key):
    v = d.get(key) if isinstance(d, dict) else None
    return v if isinstance(v, dict) else {}


def check_imu(h):
    imu = _sub(_sub(h, "robot"), "imu")
    c = _num(imu.get("consecutive_stale_blocks"))
    s = _num(imu.get("stale_blocks"))
    ready = imu.get("ready")
    if c is None or s is None:
        return "UNVERIFIED", "stale 字段缺失/非数（serde default，0 不等于健康）"
    if c >= STALE_FROZEN:
        return "FAIL", "FROZEN: consecutive_stale_blocks=%d >= %d" % (int(c), STALE_FROZEN)
    if ready is None:
        return "UNVERIFIED", "imu.ready 缺失"
    if ready is not True:
        return "FAIL", "imu.ready=%r" % (ready,)
    if s != 0:
        return "FAIL", "stale_blocks=%d != 0" % int(s)
    return "OK", "ready=true, stale_blocks=0, consecutive_stale_blocks=%d" % int(c)


def check_voltage(h):
    b = _sub(_sub(h, "robot"), "battery")
    v = _num(b.get("volts"))
    if v is None:
        return "UNVERIFIED", "battery.volts 缺失/非数（healthy=true 不代表电压够）"
    if v < VOLT_MIN:
        return "FAIL", "LOW: volts=%.4f < %.1f" % (v, VOLT_MIN)
    return "OK", "volts=%.4f >= %.1f" % (v, VOLT_MIN)


def check_loop(h):
    cl = _sub(_sub(h, "robot"), "control_loop")
    hz = _num(cl.get("achieved_hz"))
    missed = _num(cl.get("missed"))
    ticks = _num(cl.get("ticks"))
    if hz is None or missed is None or ticks is None:
        return "UNVERIFIED", "control_loop 字段缺失/非数"
    if hz < HZ_MIN or missed != 0 or ticks <= 0:
        return "FAIL", "achieved_hz=%.3f missed=%d ticks=%d" % (hz, int(missed), int(ticks))
    return "OK", "achieved_hz=%.3f missed=%d ticks=%d" % (hz, int(missed), int(ticks))


def check_bus(h):
    bus = _sub(_sub(h, "robot"), "bus")
    ce = _num(bus.get("consecutive_errors"))
    sf = _num(bus.get("startup_failures"))
    if ce is None or sf is None:
        return "UNVERIFIED", "bus 字段缺失/非数"
    if ce != 0 or sf != 0:
        return "FAIL", "consecutive_errors=%d startup_failures=%d" % (int(ce), int(sf))
    return "OK", "consecutive_errors=0 startup_failures=0"


def observe_updaterd(h):
    sw = _sub(h, "software")
    units = sw.get("units") if isinstance(sw.get("units"), list) else []
    ups = [u for u in units if isinstance(u, dict) and u.get("unit") == "updaterd.service"]
    if not ups:
        return "UNVERIFIED", "units 无 updaterd.service"
    state = ups[0].get("state")
    svcs = sw.get("services") if isinstance(sw.get("services"), list) else []
    err = None
    for s in svcs:
        if isinstance(s, dict) and s.get("name") == "updaterd" and s.get("error"):
            err = s["error"]
            break
    if state == "active" and not err:
        return "READY", "state=active 且无 socket error"
    return "INACTIVE", "state=%r error=%s（推送前须 enable --now 并确认 is-active）" % (
        state, "有" if err else "无")


def observe_healthy(h):
    robot = _sub(h, "robot")
    sw = _sub(h, "software")
    problems = []
    units = sw.get("units") if isinstance(sw.get("units"), list) else []
    for u in units:
        if isinstance(u, dict) and u.get("state") != "active":
            problems.append("%s:state=%s" % (u.get("unit"), u.get("state")))
    svcs = sw.get("services") if isinstance(sw.get("services"), list) else []
    for s in svcs:
        if isinstance(s, dict) and s.get("error"):
            problems.append("%s:error" % s.get("name"))
    if robot.get("healthy") is True and problems:
        return "PARTIAL", "robot.healthy=true 但 " + "; ".join(problems)
    if not problems:
        return "CLEAN", "healthy 覆盖的所有 unit/service 正常"
    return "DEGRADED", "; ".join(problems)


def observe_origins(h):
    sw = _sub(h, "software")
    units = sw.get("units") if isinstance(sw.get("units"), list) else []
    out = []
    for u in units:
        if not isinstance(u, dict):
            continue
        ident = u.get("identity")
        if isinstance(ident, dict):
            out.append({"unit": u.get("unit"), "exe": ident.get("exe"),
                        "version": ident.get("version"), "revision": ident.get("revision")})
    return out


def observe_frames(meta):
    if not isinstance(meta, dict):
        return "UNVERIFIED", "无 meta，帧数未知"
    n = meta.get("frames")
    if not isinstance(n, int) or isinstance(n, bool):
        return "UNVERIFIED", "meta.frames 缺失/非整数"
    if n == 0:
        return "NO_FRAMES", "meta.frames=0：无 monitor 帧，不能判五项"
    return "AVAILABLE", "meta.frames=%d" % n


def judge(h, meta=None):
    if not isinstance(h, dict):
        h = {}
    core_fns = {
        "H1_imu": check_imu,
        "H2_voltage": check_voltage,
        "H3_control_loop": check_loop,
        "H4_bus": check_bus,
    }
    checks = {}
    for name, fn in core_fns.items():
        state, detail = fn(h)
        checks[name] = {"state": state, "detail": detail}
    states = [v["state"] for v in checks.values()]
    if any(s == "FAIL" for s in states):
        verdict = "FAIL"
    elif any(s == "UNVERIFIED" for s in states):
        verdict = "UNVERIFIED"
    else:
        verdict = "OK"

    us, ud = observe_updaterd(h)
    hs, hd = observe_healthy(h)
    fs, fd = observe_frames(meta)
    return {
        "verdict": verdict,
        "checks": checks,
        "observations": {
            "H5_updaterd": {"state": us, "detail": ud},
            "H6_healthy_scope": {"state": hs, "detail": hd},
            "H7_service_origins": observe_origins(h),
            "H8_monitor_frames": {"state": fs, "detail": fd},
        },
        "note": "只读；不判五项、不翻 ship_verdict；core=H1..H4，其余为观测。",
    }


def selfcheck():
    checks = []

    def jj(h=None, meta=None):
        return judge(copy.deepcopy(BASE) if h is None else h,
                     copy.deepcopy(BASE_META) if meta is None else meta)

    r = jj()
    checks.append(("fixture_H1_ok", r["checks"]["H1_imu"]["state"] == "OK"))
    checks.append(("fixture_H2_ok", r["checks"]["H2_voltage"]["state"] == "OK"))
    checks.append(("fixture_H3_ok", r["checks"]["H3_control_loop"]["state"] == "OK"))
    checks.append(("fixture_H4_ok", r["checks"]["H4_bus"]["state"] == "OK"))
    checks.append(("fixture_verdict_ok", r["verdict"] == "OK"))
    checks.append(("fixture_H5_inactive", r["observations"]["H5_updaterd"]["state"] == "INACTIVE"))
    checks.append(("fixture_H6_partial", r["observations"]["H6_healthy_scope"]["state"] == "PARTIAL"))
    checks.append(("fixture_H8_no_frames",
                   r["observations"]["H8_monitor_frames"]["state"] == "NO_FRAMES"))

    # 负对照：改坏必须变红
    h = copy.deepcopy(BASE)
    h["robot"]["imu"]["consecutive_stale_blocks"] = 30
    checks.append(("neg_stale_frozen", jj(h)["checks"]["H1_imu"]["state"] == "FAIL"))
    h = copy.deepcopy(BASE)
    del h["robot"]["imu"]["consecutive_stale_blocks"]
    checks.append(("neg_missing_stale_unverified",
                   jj(h)["checks"]["H1_imu"]["state"] == "UNVERIFIED"))
    h = copy.deepcopy(BASE)
    h["robot"]["imu"]["ready"] = False
    checks.append(("neg_ready_false", jj(h)["checks"]["H1_imu"]["state"] == "FAIL"))
    h = copy.deepcopy(BASE)
    h["robot"]["battery"]["volts"] = 6.5
    rr = jj(h)
    checks.append(("neg_low_voltage", rr["checks"]["H2_voltage"]["state"] == "FAIL"))
    checks.append(("neg_low_voltage_verdict_fail", rr["verdict"] == "FAIL"))
    h = copy.deepcopy(BASE)
    h["robot"]["control_loop"]["missed"] = 2
    checks.append(("neg_missed_loop", jj(h)["checks"]["H3_control_loop"]["state"] == "FAIL"))
    h = copy.deepcopy(BASE)
    h["robot"]["bus"]["startup_failures"] = 1
    checks.append(("neg_startup_failures", jj(h)["checks"]["H4_bus"]["state"] == "FAIL"))
    h = copy.deepcopy(BASE)
    h["software"]["units"][0]["state"] = "active"
    h["software"]["services"][0]["error"] = None
    checks.append(("neg_updaterd_ready", jj(h)["observations"]["H5_updaterd"]["state"] == "READY"))
    checks.append(("neg_frames_available",
                   jj(None, {"frames": 5})["observations"]["H8_monitor_frames"]["state"] == "AVAILABLE"))
    checks.append(("neg_non_dict_unverified", jj([])["verdict"] == "UNVERIFIED"))

    passed = sum(1 for _, p in checks if p)
    print("SELFCHECK %d/%d" % (passed, len(checks)))
    for name, p in checks:
        if not p:
            print("  FAIL:", name)
    return 0 if passed == len(checks) else 3


def load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def main(argv):
    ap = argparse.ArgumentParser(description="robotctl health 板载行为只读取证")
    ap.add_argument("--health", help="robotctl health --json 的回包文件")
    ap.add_argument("--meta", help="抓帧 meta.json（可选，用于判 monitor 帧数）")
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args(argv)
    if a.selfcheck:
        return selfcheck()
    if not a.health:
        ap.print_usage(sys.stderr)
        return 2
    try:
        h = load_json(a.health)
    except Exception as e:
        print(json.dumps({"verdict": "UNVERIFIED", "error": "health 读取失败: %s" % e},
                         ensure_ascii=False))
        return 3
    meta = None
    if a.meta:
        try:
            meta = load_json(a.meta)
        except Exception:
            meta = None
    rep = judge(h, meta)
    rep["health_file"] = os.path.abspath(a.health)
    if a.meta:
        rep["meta_file"] = os.path.abspath(a.meta)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["verdict"] != "FAIL" else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
