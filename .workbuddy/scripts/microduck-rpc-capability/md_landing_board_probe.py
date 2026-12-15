#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可落地项·板级只读探针（零副作用）：候选提示字段在板可读性 + bootcount 归因边界。

经 md_board_runner 上传板上执行，只做两件事：
  1) robot.health 只读快照：确认 F01/F02/F04/F05/F06 候选功能依赖的一手字段在本板真实可读；
  2) bootcount 归因核查：确认本板 counter 是否可读（fw_printenv/mtd/env 文件/cmdline）。

纪律：
  - COLLECTED ≠ PASS：字段读到只证明"可监测"，不证明任何提示功能已实现；
  - Absent≠证据：bootcount counter 读不到 → 归因 UNVERIFIED，绝不伪造一个 PASS；
  - 不 intent / 不写寄存器 / 不发声 / 不刷机 / 不动电机。

判定纯函数 landing_verdict + 负对照自检（改坏必红）。
"""
import glob
import json
import os
import socket
import subprocess
import sys

SOCK = "/run/robotd.sock"

# 候选功能依赖的一手字段路径（来自 duck-ipc-proto lib.rs HealthResult，CPU1 查证）
FIELD_PATHS = {
    "battery.volts": ("battery", "volts"),
    "battery.percent": ("battery", "percent"),
    "bus.consecutive_errors": ("bus", "consecutive_errors"),
    "bus.startup_failures": ("bus", "startup_failures"),
    "imu.consecutive_stale_blocks": ("imu", "consecutive_stale_blocks"),
    "imu.ready": ("imu", "ready"),
    "motors.max_c": ("motors", "max_c"),
    "motors.hottest": ("motors", "hottest"),
    "cpu_temp_c": ("cpu_temp_c",),
    "control_loop.achieved_hz": ("control_loop", "achieved_hz"),
}
FIELD_TO_CANDIDATE = {
    "motors.max_c": "F01_servo_overtemp",
    "motors.hottest": "F01_servo_overtemp",
    "imu.consecutive_stale_blocks": "F02_imu_frozen",
    "bus.consecutive_errors": "F04_bus_startup",
    "bus.startup_failures": "F04_bus_startup",
    "motors.max_c": "F05_servo_overcurrent",
    "cpu_temp_c": "F06_soc_overheat",
}


def run(cmd, timeout=10):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": (p.stdout or "").strip()[:800]}
    except Exception as e:
        return {"rc": -1, "out": "%s: %s" % (type(e).__name__, e)}


def read(path):
    try:
        return open(path, encoding="utf-8", errors="replace").read().strip()[:400]
    except Exception:
        return None


def rpc(method, timeout=3):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        f = s.makefile("rwb")
        f.write((json.dumps({"jsonrpc": "2.0", "id": 1, "method": method},
                            separators=(",", ":")) + "\n").encode())
        f.flush()
        line = f.readline()
        s.close()
        return json.loads(line.decode("utf-8", "replace")) if line else None
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, e)}


def get_path(d, path):
    cur = d
    for k in path:
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


def health_shape_ok(reply):
    """JSON-RPC {id,jsonrpc,result} 形状；旧 health.get('status') 形状必假。"""
    if not isinstance(reply, dict):
        return False
    h = reply.get("result")
    if not isinstance(h, dict) or h.get("healthy") is not True:
        return False
    loop = h.get("control_loop") or {}
    return isinstance(loop.get("ticks"), (int, float)) and loop["ticks"] > 0


def landing_verdict(facts):
    """纯函数判决：字段可读 + counter 读不到被正确标注 = 落地只读完成。

    任何 UNVERIFIED 输入、counter 谎报可读、字段缺失 → 非 LANDING_BOARD_OK。
    """
    if facts.get("health_ok") is not True:
        return "LANDING_BOARD_UNVERIFIED"
    presence = facts.get("field_presence") or {}
    if not all(presence.get(k) is True for k in FIELD_PATHS):
        return "LANDING_BOARD_FIELDS_MISSING"
    # counter 若被标为可读但无 counter 值，是自相矛盾的假绿
    if facts.get("bootcount_counter_readable") is True and not facts.get("bootcount_counter_value"):
        return "LANDING_BOARD_COUNTER_CONTRADICTION"
    # 真相是 counter 读不到；此时归因必须显式标为 UNVERIFIED
    if facts.get("bootcount_counter_readable") is False:
        if facts.get("attribution") != "UNVERIFIED_COUNTER_UNREADABLE":
            return "LANDING_BOARD_ATTRIBUTION_LIE"
        return "LANDING_BOARD_OK"
    # counter 真读到 → 也允许，但归因必须写 COUNTER_READABLE
    if facts.get("attribution") == "COUNTER_READABLE":
        return "LANDING_BOARD_OK"
    return "LANDING_BOARD_UNVERIFIED"


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s -> %r (want %r)" % (name, got, want)))

    good_health = {"id": 1, "jsonrpc": "2.0", "result": {
        "healthy": True, "control_loop": {"ticks": 991}}}
    ck("health_shape_ok", health_shape_ok(good_health), True)
    ck("health_old_status_rejected", health_shape_ok({"status": "OK"}), False)
    ck("health_no_result", health_shape_ok({"healthy": True}), False)

    fp = {k: True for k in FIELD_PATHS}
    base = {"health_ok": True, "field_presence": fp,
            "bootcount_counter_readable": False,
            "attribution": "UNVERIFIED_COUNTER_UNREADABLE"}
    ck("verdict_good_unreadable", landing_verdict(base), "LANDING_BOARD_OK")
    ck("get_path_nested", get_path({"a": {"b": 7}}, ("a", "b")), 7)
    ck("get_path_missing", get_path({"a": {}}, ("a", "b")), None)

    # 负对照：每个改坏必非 OK
    mut_health = dict(base); mut_health["health_ok"] = False
    ck("neg_health", landing_verdict(mut_health) == "LANDING_BOARD_OK", False)
    mut_field = dict(base); f2 = dict(fp); f2["imu.consecutive_stale_blocks"] = False
    mut_field["field_presence"] = f2
    ck("neg_field_missing", landing_verdict(mut_field) == "LANDING_BOARD_OK", False)
    mut_lie = dict(base); mut_lie["attribution"] = "PASS_COUNTER_ZERO"
    ck("neg_attribution_lie", landing_verdict(mut_lie) == "LANDING_BOARD_OK", False)
    mut_contra = dict(base); mut_contra["bootcount_counter_readable"] = True
    ck("neg_counter_contradiction", landing_verdict(mut_contra) == "LANDING_BOARD_OK", False)
    mut_readable_ok = dict(base)
    mut_readable_ok["bootcount_counter_readable"] = True
    mut_readable_ok["bootcount_counter_value"] = 3
    mut_readable_ok["attribution"] = "COUNTER_READABLE"
    ck("counter_readable_allowed", landing_verdict(mut_readable_ok), "LANDING_BOARD_OK")

    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d PASS" % (len(checks), len(checks)))
    return 0


def collect():
    health = rpc("robot.health")
    res = health.get("result") if isinstance(health, dict) else None
    hok = health_shape_ok(health)

    field_presence = {}
    field_values = {}
    for name, path in FIELD_PATHS.items():
        v = get_path(res, path)
        field_presence[name] = v is not None
        field_values[name] = v

    # bootcount counter 可读性核查（全只读）
    fw = run(["fw_printenv"])
    counter_lines = [ln for ln in fw["out"].splitlines()
                     if any(k in ln.lower() for k in ("bootcount", "bootlimit"))]
    mtd = run(["cat", "/proc/mtd"])
    has_mtd_part = any(ln.strip() and not ln.startswith("dev:") for ln in mtd["out"].splitlines())
    env_files = glob.glob("/boot/*env*") + glob.glob("/etc/fw_env.config")
    cmdline = read("/proc/cmdline") or ""
    counter_readable = bool(counter_lines) or bool(env_files) and fw["rc"] == 0
    counter_value = None
    for ln in counter_lines:
        if ln.startswith("bootcount="):
            try:
                counter_value = int(ln.split("=", 1)[1].strip())
            except ValueError:
                pass

    facts = {
        "provenance": "LANDING_BOARD_READONLY_PROBE",
        "field_paths": {k: list(v) for k, v in FIELD_PATHS.items()},
        "field_presence": field_presence,
        "field_values": field_values,
        "candidate_map": FIELD_TO_CANDIDATE,
        "health_ok": hok,
        "control_status": {
            "healthy": (res or {}).get("healthy"),
            "achieved_hz": ((res or {}).get("control_loop") or {}).get("achieved_hz"),
            "n_servos": len(((res or {}).get("motors") or {}).get("temps_c") or []) or None,
        },
        "bootcount": {
            "fw_printenv_rc": fw["rc"],
            "fw_printenv_counter_lines": counter_lines,
            "mtd_has_partitions": has_mtd_part,
            "mtd_sample": mtd["out"][:200],
            "env_files": env_files,
            "cmdline_has_bootcount": "bootcount" in cmdline.lower(),
        },
        "bootcount_counter_readable": counter_readable,
        "bootcount_counter_value": counter_value,
        "attribution": ("COUNTER_READABLE" if counter_readable
                        else "UNVERIFIED_COUNTER_UNREADABLE"),
        "side_effects": "NONE (read-only health + /proc + /boot); no intent/no write/no sound/no flash",
    }
    facts["verdict"] = landing_verdict(facts)
    return facts


def main():
    if "--selftest" in sys.argv:
        return selftest()
    facts = collect()
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))
    return 0 if facts["verdict"] == "LANDING_BOARD_OK" else 4


if __name__ == "__main__":
    sys.exit(main())
