#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only board-side gate preflight for B (ID30 probe) and G (ToF intent).

B: runs the deployed `probe_sit_backfall_id30.py --check-gate` on the board,
   which checks tilt<=25 / ID30 five fields / head_imu gz / autonomous off /
   approved sitstand SHA in service. Never calls --run.
G: reads one `robot.state` notification (10 Hz) + policies + mode and calls
   the board's own `md_perception_decision_bridge.gate_ok` with an empty ring
   state, so ring_* reasons are explicitly marked as NOT_SAMPLED rather than
   mistaken for a board fault.

Pure read-only: no RPC writes, no enable, no intent, no board files modified.
"""
import argparse
import base64
import hashlib
import inspect
import json
import re
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROBE_SRC = HERE / "probe_sit_backfall_id30.py"
PROBE_SHA = hashlib.sha256(PROBE_SRC.read_bytes()).hexdigest()
PROBE_PATH = "/usr/local/lib/md-perception-ring/probe_sit_backfall_id30.py"

G_PY = r'''
import sys, json, socket, time
sys.path.insert(0, "/usr/local/lib/md-perception-ring")
import md_perception_decision_bridge as br, md_realtime_intent_consumer as c
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.settimeout(3)
s.connect("/run/robotd.sock")
s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "robot.subscribe",
                       "params": {"hz": 10}}) + "\n").encode())
fp = s.makefile("rb")
last = None
end = time.time() + 1.5
while time.time() < end:
    line = fp.readline()
    if not line:
        break
    try:
        m = json.loads(line)
    except ValueError:
        continue
    if m.get("method") == "robot.state":
        last = m.get("params") or {}
        break
s.close()
pf = c.rpc_read("/run/robotd.sock", "robot.policies")
mf = c.rpc_read("/run/robotd.sock", "robot.mode")
norm = br.normalize_robot_state(last, (pf or {}).get("result"), (mf or {}).get("result"))
ok, why = br.gate_ok(norm, {}, True)
print(json.dumps({"normalized": norm, "gate_ok": ok, "reasons": why,
                  "ring_state_sampled": False}))
'''


def _run(cli, cmd, timeout=40):
    import md_body_explore_fetch as f
    rc, o, e = f.run(cli, cmd, timeout=timeout)
    if rc != 0:
        raise RuntimeError("BOARD_RC=%s %s" % (rc, e[:200]))
    return o


def collect():
    import md_body_explore_fetch as f
    cli = f.connect()
    try:
        b = base64.b64encode(G_PY.encode()).decode()
        b_gate = _run(cli, "cd /usr/local/lib/md-perception-ring && "
                      "python3 probe_sit_backfall_id30.py --check-gate", 45)
        b_sha = _run(cli, "sha256sum " + PROBE_PATH, 20).split()[0]
        b_g = _run(cli, "echo %s | base64 -d | python3 -" % b, 30)
    finally:
        cli.close()
    dec = json.JSONDecoder()
    probe = dec.raw_decode(b_gate[b_gate.find("{"):])[0]
    g = dec.raw_decode(b_g[b_g.find("{"):])[0]
    g["reasons"] = [r for r in g["reasons"] if not r.startswith("ring_")]
    g["ring_note"] = ("ring_state was not sampled by this preflight; ring_not_ok/ring_stale "
                      "excluded rather than reported as board faults")
    return {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "B_probe": {
            "verdict": probe["verdict"], "reasons": probe["reasons"],
            "tilt_deg": probe["state"]["tilt"], "id30": probe["state"]["id30"],
            "gz": probe["gz"], "sitstand_toml": probe["sitstand_toml"],
            "script_sha256": b_sha, "script_matches_local": b_sha == PROBE_SHA,
        },
        "G_intent": g,
    }


def judge_probe(tilt, id30, gz, autonomous_off):
    out = []
    if tilt > 25.0:
        out.append("NOT_UPRIGHT")
    keys = ("goal_raw", "position_raw", "load_raw", "goal_rad", "position_rad")
    if not id30 or not all(id30.get(k) is not None for k in keys):
        out.append("ID30_FIELDS_MISSING")
    if gz is None:
        out.append("HEAD_IMU_GZ_UNAVAILABLE")
    if not autonomous_off:
        out.append("AUTONOMOUS_NOT_OFF")
    return out


def selftest():
    checks = []
    ck = lambda name, ok: checks.append({"name": name, "ok": bool(ok)})
    id30 = {"goal_raw": 348, "position_raw": 348, "load_raw": 0,
            "goal_rad": -2.6077, "position_rad": -2.6077}
    ck("probe_all_pass", not judge_probe(16.94, id30, 0.8312, True))
    ck("probe_upright_red", "NOT_UPRIGHT" in judge_probe(26.0, id30, 0.8312, True))
    ck("probe_id30_red", "ID30_FIELDS_MISSING" in judge_probe(
        16.94, dict(id30, load_raw=None), 0.8312, True))
    ck("probe_gz_red", "HEAD_IMU_GZ_UNAVAILABLE" in judge_probe(16.94, id30, None, True))
    ck("probe_autonomy_red", "AUTONOMOUS_NOT_OFF" in judge_probe(16.94, id30, 0.8312, False))
    src = inspect.getsource(collect) + G_PY
    ck("read_only_no_writes", not re.search(
        r"\b(robot\.enable|robot\.relax|robot\.autonomous|robot\.do|sit_toggle|open\([^)]*['\"]w)", src))
    ck("probe_sha_is_hex64", len(PROBE_SHA) == 64 and
       all(c in "0123456789abcdef" for c in PROBE_SHA))
    return {"ok": all(c["ok"] for c in checks), "passed": sum(c["ok"] for c in checks),
            "total": len(checks), "checks": checks}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=str(HERE.parent / "board_gate_preflight.json"))
    a = ap.parse_args()
    if a.selftest:
        r = selftest()
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1
    r = collect()
    Path(a.out).write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
