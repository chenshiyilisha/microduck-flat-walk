#!/usr/bin/env python3
"""板级只读侦察一键工具：权限矩阵 + 部署前置 + 暴露面。

用法：
  PY md_board_recon.py                 # 连接板子，只读探测，落证据
  PY md_board_recon.py --json PATH     # 同时把完整 facts 写到指定路径
  PY md_board_recon.py --judge-file F  # 离线判定已有 facts JSON
  PY md_board_recon.py --selftest      # 7 负对照 + 1 CLI 真跑，共 8 项

判据来源（一手）：
  .upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full/configd/src/main.rs:112-131
    may_mutate 只匹配 peer.uid() 或 peer.gid()（**主组**），不匹配 supplementary groups。
  .upstream/.../mediad/src/frame.rs:34-36  GROUP="robot"（文件系统权限看 supplementary groups）。
口令从 .workbuddy/credentials.local.md 读取，只进内存，不进 argv / 日志 / 证据。
"""
import argparse
import copy
import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
CRED = WORKSPACE / ".workbuddy" / "credentials.local.md"
REMOTE = HERE / "md_board_recon_board.py"
EVIDENCE = WORKSPACE / ".workbuddy" / "evidence" / "board-recon-20261204" / "board-recon.json"

SOURCE_NOTE = ("configd::PeerPolicy::may_mutate 只认 uid 或主 gid；"
               "supplementary groups 不算 --allow-group")


def load_cred():
    text = CRED.read_text(encoding="utf-8")
    pm = re.search(r"^-\s*口令：`?([^`\n]+)`?\s*$", text, re.M)
    tm = re.search(r"^-\s*目标：`?(\w+)@([\d.]+)`?", text, re.M)
    if not pm or not tm:
        raise RuntimeError("credential_parse_failed")
    password = pm.group(1).strip()
    user, host = tm.group(1), tm.group(2)
    return password, user, host


def judge(facts):
    sockets = facts.get("sockets") or {}
    users = facts.get("users") or {}
    cfg = facts.get("configd") or {}
    media = sockets.get("media") or {}
    if not media.get("exists") or not cfg.get("exec_start") or not users:
        return {"verdict": "UNVERIFIED_INCOMPLETE",
                "reason": "缺少 socket/configd ExecStart/用户实读值",
                "recommendation": "重跑板级只读探测", "source_note": SOURCE_NOTE}

    try:
        mode = int(media.get("mode", 0))
    except (TypeError, ValueError):
        return {"verdict": "UNVERIFIED_INCOMPLETE", "reason": "socket mode 非数字",
                "recommendation": "重跑板级只读探测", "source_note": SOURCE_NOTE}
    group = media.get("group")
    allow_users = set(cfg.get("allow_user") or [])
    allow_groups = set(cfg.get("allow_group") or [])

    evaluated = {}
    for name, u in users.items():
        if not u.get("exists"):
            continue
        media_read = bool(mode & 0o040) and group in (u.get("groups") or [])
        mutate = u.get("user") in allow_users or u.get("pgroup") in allow_groups
        evaluated[name] = {"media_read": media_read, "configd_mutate": mutate,
                           "ready": media_read and mutate}

    if not evaluated:
        return {"verdict": "UNVERIFIED_INCOMPLETE", "reason": "没有可评估的现存用户",
                "recommendation": "重跑板级只读探测", "source_note": SOURCE_NOTE}

    ready = [n for n, v in evaluated.items() if v["ready"]]
    if ready:
        verdict = "READY_NO_SERVICE_CHANGE"
        recommendation = "以 %s 用户运行扫码进程；无需改 upstream service" % ready[0]
    else:
        verdict = "NEEDS_SERVICE_CHANGE"
        btd = evaluated.get("btd") or {}
        radxa = evaluated.get("radxa") or {}
        if btd.get("configd_mutate") and not btd.get("media_read"):
            recommendation = ("把 btd 加入 robot 补充组（usermod -aG robot btd）："
                              "保留 configd 现有 --allow-user btd，不改 upstream service；"
                              "注意 --allow-group 只认主组，补充组不算")
        elif radxa.get("media_read") and not radxa.get("configd_mutate"):
            recommendation = "给 configd 加 --allow-user <专用用户> 或 --allow-group <该用户主组>；不建议直接放行 sudo 用户 radxa"
        elif not any(v["media_read"] for v in evaluated.values()):
            recommendation = "扫码用户须加入 robot 组（或 media.sock group 改掉）"
        else:
            recommendation = "调整 configd 放行：--allow-user 或 --allow-group（主组才生效）"
    return {"verdict": verdict, "recommendation": recommendation,
            "evaluated": evaluated, "source_note": SOURCE_NOTE}


def exposure(facts):
    lst = facts.get("listeners") or {}
    rows = lst.get("webrtc") or []
    lan = [r for r in rows if "0.0.0.0:8443" in r or "*:8443" in r or "[::]:8443" in r]
    if lan:
        ws = "LAN_EXPOSED_PLAINTEXT_WS"
    elif rows:
        ws = "LISTENING_NOT_LAN"
    else:
        ws = "NOT_LISTENING"
    selected = lst.get("selected") or []
    http_rows = [r for r in selected if "0.0.0.0:8080" in r or "*:8080" in r
                 or "[::]:8080" in r]
    http = "LAN_EXPOSED_CONSOLE_HTTP" if http_rows else "NOT_LAN_CONSOLE"
    ble = facts.get("ble") or {}
    lines = ble.get("lines") or []
    pairable = next((ln.split(":", 1)[1].strip() for ln in lines
                     if ln.strip().startswith("Pairable:")), "UNKNOWN")
    discoverable = next((ln.split(":", 1)[1].strip() for ln in lines
                         if ln.strip().startswith("Discoverable:")), "UNKNOWN")
    return {"webrtc": ws, "http": http, "ble_pairable": pairable,
            "ble_discoverable": discoverable}


def summarize(facts, judged, exp):
    media = (facts.get("sockets") or {}).get("media") or {}
    cfg = facts.get("configd") or {}
    deps = facts.get("deps") or {}
    print("[media] mode=%s group=%s" % (oct(media.get("mode", 0)), media.get("group")))
    print("[config] allow_user=%s allow_group=%s" %
          (",".join(cfg.get("allow_user") or []) or "-",
           ",".join(cfg.get("allow_group") or []) or "-"))
    evaluated = judged.get("evaluated") or {}
    for name in ("btd", "radxa", "robot"):
        v = evaluated.get(name)
        if v:
            print("[user] %s media_read=%s configd_mutate=%s" %
                  (name, "Y" if v["media_read"] else "N",
                   "Y" if v["configd_mutate"] else "N"))
    print("[deps] zxingcpp=%s numpy=%s PIL=%s" %
          ("Y" if deps.get("zxingcpp") else "N",
           "Y" if deps.get("numpy") else "N", "Y" if deps.get("PIL") else "N"))
    print("[exposure] webrtc=%s http=%s ble_pairable=%s ble_discoverable=%s" %
          (exp["webrtc"], exp["http"], exp["ble_pairable"], exp["ble_discoverable"]))
    print("[verdict] %s  next=%s" % (judged["verdict"], judged["recommendation"]))


def probe(json_path=None):
    password, user, host = load_cred()
    try:
        import paramiko
    except ImportError as e:
        raise RuntimeError("paramiko_missing_in_this_interpreter: %s" % e)

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(host, username=user, password=password, timeout=20)
        sftp = client.open_sftp()
        sftp.put(str(REMOTE), "/tmp/md_board_recon_board.py")

        stdin, stdout, stderr = client.exec_command(
            "sudo -S -p '' python3 -u /tmp/md_board_recon_board.py", timeout=90)
        stdin.write(password + "\n")
        stdin.flush()
        stdin.channel.shutdown_write()
        out = stdout.read().decode("utf-8", "replace")
        err = stderr.read().decode("utf-8", "replace")
        rc = stdout.channel.recv_exit_status()
        sftp.close()
    finally:
        password = None
        client.close()

    if rc != 0:
        raise RuntimeError("board_probe_rc_%d: %s" % (rc, err[-300:]))
    start = out.find("{")
    if start < 0:
        raise RuntimeError("board_probe_no_json: %s" % err[-300:])
    facts = json.loads(out[start:])
    judged = judge(facts)
    exp = exposure(facts)
    facts["verdict"] = judged
    facts["exposure"] = exp
    facts["provenance"] = "BOARD_READONLY_RECON"
    facts["collected_at_utc"] = datetime.now(timezone.utc).isoformat()

    target = Path(json_path) if json_path else EVIDENCE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(facts, ensure_ascii=False, indent=2, sort_keys=True),
                      encoding="utf-8")
    summarize(facts, judged, exp)
    print("[evidence] %s" % target)
    return 0


def baseline_facts():
    return {
        "sockets": {"media": {"exists": True, "mode": 0o660, "group": "robot"}},
        "users": {
            "btd": {"exists": True, "user": "btd", "pgroup": "btd",
                    "groups": ["btd", "robot"]},
            "robot": {"exists": True, "user": "robot", "pgroup": "robot",
                      "groups": ["robot"]},
        },
        "configd": {"exec_start": "configd --allow-user btd", "allow_user": ["btd"],
                    "allow_group": []},
        "listeners": {
            "webrtc": ["LISTEN 0 128 0.0.0.0:8443 0.0.0.0:* users:((\"mediad\"))"],
            "selected": ["LISTEN 0 128 0.0.0.0:8080 0.0.0.0:* users:((\"mediad\"))"],
        },
        "ble": {"lines": ["Powered: yes", "Discoverable: no", "Pairable: no"]},
    }


def selftest():
    checks = []

    def add(name, mutate, expected):
        f = copy.deepcopy(baseline_facts())
        mutate(f)
        got = judge(f)["verdict"]
        checks.append((name, got == expected, "%s -> %s (want %s)" % (name, got, expected)))

    add("baseline", lambda f: None, "READY_NO_SERVICE_CHANGE")
    add("btd_without_robot_group", lambda f: f["users"]["btd"].update(groups=["btd"]),
        "NEEDS_SERVICE_CHANGE")
    add("btd_added_robot_group_ready", lambda f: (
        f["users"]["btd"].update(groups=["btd", "robot"])),
        "READY_NO_SERVICE_CHANGE")
    add("remove_btd_allow", lambda f: f["configd"].update(allow_user=[]),
        "NEEDS_SERVICE_CHANGE")
    add("media_group_not_in_users", lambda f: f["sockets"]["media"].update(group="nogroup"),
        "NEEDS_SERVICE_CHANGE")
    add("media_mode_0600", lambda f: f["sockets"]["media"].update(mode=0o600),
        "NEEDS_SERVICE_CHANGE")
    add("supplementary_group_not_enough", lambda f: (
        f["configd"].update(allow_user=[], allow_group=["robot"]),
        f["users"]["robot"].update(pgroup="users", groups=["users", "robot"])),
        "NEEDS_SERVICE_CHANGE")
    add("primary_group_robot_ready", lambda f: (
        f["configd"].update(allow_user=[], allow_group=["robot"]),
        f["users"]["btd"].update(groups=["btd"]),
        f["users"]["robot"].update(pgroup="robot", groups=["robot"])),
        "READY_NO_SERVICE_CHANGE")
    add("missing_socket", lambda f: f["sockets"]["media"].update(exists=False),
        "UNVERIFIED_INCOMPLETE")

    def add_exp(name, mutate, key, expected):
        f = copy.deepcopy(baseline_facts())
        mutate(f)
        got = exposure(f)[key]
        checks.append((name, got == expected, "%s -> %s (want %s)" % (name, got, expected)))

    add_exp("webrtc_lan_exposed", lambda f: None, "webrtc", "LAN_EXPOSED_PLAINTEXT_WS")
    add_exp("webrtc_loopback", lambda f: f["listeners"].update(
        webrtc=["LISTEN 0 128 127.0.0.1:8443 0.0.0.0:*"]), "webrtc",
        "LISTENING_NOT_LAN")
    add_exp("webrtc_not_listening", lambda f: f["listeners"].update(webrtc=[]),
            "webrtc", "NOT_LISTENING")
    add_exp("ble_pairable_on", lambda f: f["ble"].update(lines=["Pairable: yes"]),
            "ble_pairable", "yes")
    add_exp("console_lan_exposed", lambda f: None, "http", "LAN_EXPOSED_CONSOLE_HTTP")
    add_exp("console_loopback", lambda f: f["listeners"].update(
        selected=["LISTEN 0 128 127.0.0.1:8080 0.0.0.0:*"]), "http", "NOT_LAN_CONSOLE")

    with tempfile.TemporaryDirectory() as td:
        fixture = Path(td) / "facts.json"
        fixture.write_text(json.dumps(baseline_facts()), encoding="utf-8")
        p = subprocess.run([sys.executable, str(Path(__file__).resolve()),
                            "--judge-file", str(fixture)],
                           capture_output=True, text=True, timeout=30)
        ok = p.returncode == 0 and "READY_NO_SERVICE_CHANGE" in p.stdout
        checks.append(("cli_judge_file", ok, "rc=%d out=%s" %
                       (p.returncode, p.stdout.strip()[:120])))

    failed = [n for n, ok, _ in checks if not ok]
    if failed:
        for name, ok, detail in checks:
            print("%s %s" % ("PASS" if ok else "FAIL", detail))
        print("SELFTEST %d/%d PASS FAILED=%s" %
              (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d PASS" % (len(checks), len(checks)))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", dest="json_path")
    ap.add_argument("--judge-file")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if args.judge_file:
        facts = json.loads(Path(args.judge_file).read_text(encoding="utf-8"))
        judged = judge(facts)
        exp = exposure(facts)
        summarize(facts, judged, exp)
        return 0
    try:
        return probe(args.json_path)
    except Exception as e:
        print("RECON_FAIL %s: %s" % (type(e).__name__, str(e)[:300]))
        return 2


if __name__ == "__main__":
    sys.exit(main())
