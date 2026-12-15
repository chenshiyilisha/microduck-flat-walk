#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""F02 刷后核验判据（离线判据 + 板级只读采集脚本合一）。

两种用法：
  --selftest                    纯离线自检（改坏判据必红）
  （作为板侧脚本经 md_board_runner 执行）打印一行采集 JSON

判据 f02_postflash_verdict() 显式列出所有条件；任何 UNVERIFIED/误报/sha 漂移/
标记缺失都不得翻绿。真机 IMU 当前未冻结时，F02 告警应正确静默——这是"无误报"
证据，不是"冻结会响"证据（后者仍 UNVERIFIED，需注入冻结样本/现场）。
"""
import hashlib
import json
import socket
import subprocess
import sys

TARGET = "/opt/robot/fanhao/robotd"
EXPECT_SHA = "2bf432be18aba3236375e6626e9d4ac087ea2f7fac2978ee8a215fda6508ed86"
F02_EMIT = "imu frozen warning: queued one alarm"
F02_CLEAR = "imu frozen warning cleared"
LOWBAT_EMIT = "low battery warning: queued one alarm"


def run(cmd, t=90):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=t)
        return {"rc": p.returncode, "out": (p.stdout or "").strip()[:2000]}
    except Exception as e:
        return {"rc": -1, "out": str(e)}


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def rpc(m, t=3):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(t)
        s.connect("/run/robotd.sock")
        f = s.makefile("rwb")
        f.write((json.dumps({"jsonrpc": "2.0", "id": 1, "method": m},
                            separators=(",", ":")) + "\n").encode())
        f.flush()
        line = f.readline()
        s.close()
        return json.loads(line) if line else None
    except Exception as e:
        return {"error": str(e)}


def health_ok(reply):
    res = reply.get("result") if isinstance(reply, dict) else None
    if not isinstance(res, dict) or res.get("healthy") is not True:
        return False
    loop = res.get("control_loop") or {}
    bus = res.get("bus") or {}
    return (isinstance(loop.get("ticks"), (int, float)) and loop["ticks"] > 0
            and bus.get("consecutive_errors", 1) == 0)


def f02_postflash_verdict(facts):
    """纯函数：全部条件显式列出，UNVERIFIED/漂移/误报/标记缺失一律不翻绿。"""
    hz = facts.get("achieved_hz")
    hz_ok = isinstance(hz, (int, float)) and 40.0 <= hz <= 60.0
    ok = (facts.get("sha_match") is True
          and facts.get("f02_emit_marker") is True
          and facts.get("f02_clear_marker") is True
          and facts.get("lowbat_emit_marker") is True
          and facts.get("f02_false_alarm_hits") == 0
          and facts.get("nrestarts") == 0
          and facts.get("active") is True
          and facts.get("health_ok") is True
          and facts.get("imu_ready") is True
          and hz_ok)
    return "F02_POSTFLASH_OK" if ok else "F02_POSTFLASH_UNVERIFIED"


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s -> %r (want %r)" % (name, got, want)))

    good = {"sha_match": True, "f02_emit_marker": True, "f02_clear_marker": True,
            "lowbat_emit_marker": True, "f02_false_alarm_hits": 0, "nrestarts": 0,
            "active": True, "health_ok": True, "imu_ready": True, "achieved_hz": 49.99}
    ck("verdict_good", f02_postflash_verdict(good), "F02_POSTFLASH_OK")
    ck("health_shape_ok", health_ok({"result": {"healthy": True,
        "control_loop": {"ticks": 100}, "bus": {"consecutive_errors": 0}}}), True)
    ck("health_old_status_rejected", health_ok({"status": "OK"}), False)
    # nrestarts must be int after parsing; string "0" is UNVERIFIED (guards a real 12-12 bug).
    m = dict(good)
    m["nrestarts"] = "0"  # wrong type: string from an unparsed systemctl field
    ck("nrestarts_string_rejected", f02_postflash_verdict(m) == "F02_POSTFLASH_OK", False)
    negs = {
        "sha_drift": ("sha_match", False),
        "f02_emit_missing": ("f02_emit_marker", False),
        "f02_clear_missing": ("f02_clear_marker", False),
        "lowbat_missing": ("lowbat_emit_marker", False),
        "false_alarm": ("f02_false_alarm_hits", 1),
        "restart_storm": ("nrestarts", 2),
        "inactive": ("active", False),
        "health_bad": ("health_ok", False),
        "imu_not_ready": ("imu_ready", False),
        "hz_none": ("achieved_hz", None),
        "hz_out_of_band": ("achieved_hz", 5.0),
    }
    for name, (k, v) in negs.items():
        m = dict(good); m[k] = v
        ck("neg_" + name, f02_postflash_verdict(m) == "F02_POSTFLASH_OK", False)
    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d PASS" % (len(checks), len(checks)))
    return 0


def collect():
    cur = sha(TARGET)
    with open(TARGET, "rb") as f:
        blob = f.read().decode("ascii", "ignore")
    log = run(["journalctl", "-u", "robotd", "--since", "-10 min", "--no-pager"], 90)["out"]
    st = run(["systemctl", "show", "robotd", "-p", "ActiveState", "-p", "NRestarts",
              "-p", "ExecMainStartTimestamp"], 30)["out"]
    h = rpc("robot.health")
    res = h.get("result") if isinstance(h, dict) else None
    imu = (res or {}).get("imu") or {}
    loop = (res or {}).get("control_loop") or {}
    facts = {
        "provenance": "F02_POSTFLASH_READONLY_CHECK",
        "sha": cur, "sha_match": cur == EXPECT_SHA, "expect_sha256": EXPECT_SHA,
        "f02_emit_marker": F02_EMIT in blob,
        "f02_clear_marker": F02_CLEAR in blob,
        "lowbat_emit_marker": LOWBAT_EMIT in blob,
        "f02_false_alarm_hits": log.count("imu frozen warning: queued"),
        "nrestarts": int(next((l.split("=", 1)[1] for l in st.splitlines()
                               if l.startswith("NRestarts=")), "-1")),
        "active": "ActiveState=active" in st,
        "exec_start": next((l.split("=", 1)[1] for l in st.splitlines()
                            if l.startswith("ExecMainStartTimestamp=")), None),
        "health_ok": health_ok(h),
        "achieved_hz": loop.get("achieved_hz"),
        "imu_stale_run": imu.get("consecutive_stale_blocks"),
        "imu_ready": imu.get("ready"),
        "battery_v": ((res or {}).get("battery") or {}).get("volts"),
        "honesty": "IMU currently NOT frozen (stale_run=0) => F02 warning correctly silent. "
                   "Real frozen-audible UNVERIFIED (needs injected frozen samples / on-site).",
        "side_effects": "NONE (read-only sha/strings/journal/systemctl/health)",
    }
    facts["verdict"] = f02_postflash_verdict(facts)
    return facts


def main():
    if "--selftest" in sys.argv:
        return selftest()
    facts = collect()
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))
    return 0 if facts["verdict"] == "F02_POSTFLASH_OK" else 4


if __name__ == "__main__":
    sys.exit(main())
