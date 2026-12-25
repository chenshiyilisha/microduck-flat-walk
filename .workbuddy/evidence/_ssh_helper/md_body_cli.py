#!/usr/bin/env python3
"""One-command embodied control + perception CLI for the live MicroDuck body.

  python md_body_cli.py --selftest
  python md_body_cli.py sense                      # 5 senses + eye PNG (read-only)
  python md_body_cli.py status                     # live posture/power/guard summary
  python md_body_cli.py plan   '[{"method":"robot.init"}]' --allow-posture
  python md_body_cli.py commit '[{"method":"robot.init"}]' --allow-posture --observe 6
  python md_body_cli.py relax                      # emergency drop power, never gated
  python md_body_cli.py stop                       # emergency zero twist, never gated

Hard gates live on the board in md_body_control.py (API 73); this CLI is a thin
transport. autonomous is hard-refused by the board controller (NOT_SHIPPABLE).
"""
import argparse
import base64
import hashlib
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import md_body_explore_fetch as fetch  # noqa: E402

BOARD_CTRL = "/usr/local/lib/md-perception-ring/md_body_control.py"


def sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def ensure_board_ctrl(cli):
    local = (HERE / "md_body_control.py").read_bytes()
    sftp = cli.open_sftp()
    try:
        try:
            remote = sftp.open(BOARD_CTRL, "rb").read()
        except IOError:
            remote = None
        if remote != local:
            sftp.putfo(__import__("io").BytesIO(local), BOARD_CTRL)
            return {"uploaded": True, "sha16": sha_bytes(local)[:16]}
        return {"uploaded": False, "sha16": sha_bytes(local)[:16]}
    finally:
        sftp.close()


def build_cmd(payload, mode, flags):
    # JSON must be an argv element, not stdin: double-quoted $(...) preserves the
    # embedded double quotes without secondary shell word splitting.
    return ("cd /usr/local/lib/md-perception-ring && "
            "python3 md_body_control.py %s \"$(echo %s | base64 -d)\" %s" % (
                mode, payload, " ".join(flags)))


def board_call(steps, commit, allow, observe=0):
    cli = fetch.connect()
    try:
        up = ensure_board_ctrl(cli)
        flags = []
        for k in ("express", "posture", "motion", "autonomy"):
            if allow.get("allow_" + k):
                flags.append("--allow-" + k)
        if observe:
            flags.append("--observe %d" % observe)
        payload = base64.b64encode(json.dumps(steps).encode()).decode()
        mode = "--commit" if commit else "--plan"
        cmd = build_cmd(payload, mode, flags)
        rc, o, e = fetch.run(cli, cmd, timeout=90)
        try:
            out = json.loads(o.strip().splitlines()[-1])
        except Exception:
            out = {"raw": o[-1000:], "stderr": e[-400:]}
        return {"rc": rc, "board_script": up, **out}
    finally:
        cli.close()


def status():
    cli = fetch.connect()
    try:
        ensure_board_ctrl(cli)
        py = """import sys,json;sys.path.insert(0,"/usr/local/lib/md-perception-ring");import md_body_control as bc;s=bc.live_snapshot();print(json.dumps({"volts":(s["health"].get("battery") or {}).get("volts"),"guard":(s["guard"] or {}).get("verdict"),"tilt_deg":s.get("tilt_deg"),"ready":(s.get("bus").get("home_start_guard") or {}).get("ready"),"guard_reason":(s.get("bus").get("home_start_guard") or {}).get("reason"),"policy_enabled":(s.get("bus") or {}).get("policy_enabled"),"policy":s["state"].get("policy"),"limp":(s["state"].get("safety") or {}).get("limp"),"fallen":(s["state"].get("safety") or {}).get("fallen"),"motors_max_c":(s["health"].get("motors") or {}).get("max_c")},ensure_ascii=False))"""
        b = base64.b64encode(py.encode()).decode()
        rc, o, e = fetch.run(cli, "echo %s | base64 -d | python3 -" % b, timeout=40)
        return {"rc": rc, "status": json.loads(o.strip().splitlines()[-1]) if o.strip() else {"stderr": e[-300:]}}
    finally:
        cli.close()


def selftest():
    checks = []

    def ck(name, cond, detail=""):
        checks.append({"name": name, "ok": bool(cond), "detail": detail})

    ck("probe_selftest", (HERE / "md_body_explore.py").is_file() and fetch.selftest()["ok"])
    import md_body_control as ctrl
    ck("control_selftest", ctrl.selftest()["ok"])
    p = base64.b64encode(b'[{"method":"robot.init"}]').decode()
    c = build_cmd(p, "--plan", ["--allow-posture"])
    ck("plan_json_is_argv_not_stdin",
       "--plan \"$(echo %s | base64 -d)\"" % p in c and "| base64 -d | python3" not in c)
    src = Path(__file__).read_text(encoding="utf-8")
    import re
    ck("no_credentials_in_source", ("MD_SSH_" + "PASS") not in src
       and not re.search("pass" + r"word\s*=\s*['\"]", src))
    ck("board_controller_hard_refuses_autonomy",
       ctrl.LEVEL["robot.autonomous"] == "AUTONOMY"
       and not ctrl.physical_gate("robot.autonomous", {"active": True},
                                  {"guard": {"verdict": "IDLE"}}, {"allow_autonomy": True})[0])
    return {"ok": all(c["ok"] for c in checks), "passed": sum(c["ok"] for c in checks),
            "total": len(checks), "checks": checks}


def main():
    ap = argparse.ArgumentParser(description="Embodied control + perception CLI")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("action", nargs="?", choices=("sense", "status", "plan", "commit", "relax", "stop"))
    ap.add_argument("steps", nargs="?", help='JSON list, e.g. \'[{"method":"robot.init"}]\'')
    ap.add_argument("--tag", default=time.strftime("%Y%m%d-%H%M%S"))
    ap.add_argument("--observe", type=int, default=0)
    ap.add_argument("--allow-express", action="store_true")
    ap.add_argument("--allow-posture", action="store_true")
    ap.add_argument("--allow-motion", action="store_true")
    ap.add_argument("--allow-autonomy", action="store_true", help="hard-refused on board")
    a = ap.parse_args()
    if a.selftest:
        r = selftest()
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1
    allow = {"allow_express": a.allow_express, "allow_posture": a.allow_posture,
             "allow_motion": a.allow_motion, "allow_autonomy": a.allow_autonomy}
    if a.action == "sense":
        sys.argv = [sys.argv[0], "--tag", a.tag]
        return fetch.main()
    if a.action == "status":
        print(json.dumps(status(), ensure_ascii=False, indent=2))
        return 0
    if a.action in ("plan", "commit"):
        if not a.steps:
            ap.error("plan/commit requires a JSON steps argument")
        r = board_call(json.loads(a.steps), a.action == "commit", allow, a.observe)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("rc") == 0 else 2
    if a.action in ("relax", "stop"):
        r = board_call([{"method": "robot." + a.action}], True, {}, 4)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("rc") == 0 else 2
    ap.error("need action: sense | status | plan | commit | relax | stop")


if __name__ == "__main__":
    sys.exit(main())
