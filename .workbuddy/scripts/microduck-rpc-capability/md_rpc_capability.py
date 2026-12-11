#!/usr/bin/env python3
"""只读 RPC 能力面探测主控：把第①层能力从「上游有」升级为「板上真有/没有」。

用法：
  PY md_rpc_capability.py                        # 连板上板只读探测，落证据
  PY md_rpc_capability.py --json PATH            # 指定证据路径
  PY md_rpc_capability.py --judge-file F         # 离线判定已有 facts JSON
  PY md_rpc_capability.py --selftest             # 负对照 + CLI 真跑

判据：
  - 负对照（假方法）必须 METHOD_NOT_FOUND，否则整份证据无效（EVIDENCE_INVALID）。
  - 每个候选方法：OK / METHOD_NOT_FOUND / RPC_ERROR_PRECONDITION / TRANSPORT_ERROR ...
  - OK 或 RPC_ERROR_PRECONDITION 都算「板上路由存在」（后者是前置条件不满足，
    例如没 load policy，但方法本身被 dispatch 了）。METHOD_NOT_FOUND 算「板上无」。
口令从 credentials.local.md 读一次进内存，sftp 上传板侧脚本，口令 stdin 一次读入，
不进 argv / 日志 / 证据。SSH 主机指纹锚定，与 md_capture_busstatus.py 一致。
"""
import argparse
import base64
import copy
import hashlib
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
REMOTE = HERE / "md_rpc_capability_board.py"
EVIDENCE = WORKSPACE / ".workbuddy" / "evidence" / "rpc-capability-20261204" / "rpc-capability.json"

HOST = "192.168.50.216"
ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"
REMOTE_PATH = "/tmp/md_rpc_capability_board.py"

# 候选方法（与板侧脚本一致）—— 用于判定「板上应有」的对照表
CANDIDATES = [
    "system.info", "system.services", "system.pairingPin",
    "robot.skills", "robot.health", "robot.model", "robot.policies",
    "robot.state", "robot.busStatus", "robot.safeToRestart", "robot.modelApi",
    "hello", "net.status", "pad.status", "detector.check",
]


def load_cred():
    text = CRED.read_text(encoding="utf-8")
    pm = re.search(r"^-\s*口令：`?([^`\n]+)`?\s*$", text, re.M)
    if not pm:
        raise RuntimeError("credential_parse_failed")
    return pm.group(1).strip()


def fp(key):
    raw = base64.b64decode(key.get_base64())
    return "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")


def classify_method(r):
    st = r.get("status")
    if st in ("OK", "RPC_ERROR_PRECONDITION"):
        return "BOARD_PRESENT"
    if st == "METHOD_NOT_FOUND":
        return "BOARD_ABSENT"
    if st == "WRONG_DAEMON":
        return "WRONG_SOCKET"
    return "UNVERIFIED"


def judge(facts):
    neg = facts.get("negative_control") or {}
    methods = facts.get("methods") or []
    neg_ok = neg.get("status") == "METHOD_NOT_FOUND"
    if not neg_ok:
        return {"verdict": "EVIDENCE_INVALID",
                "reason": "negative control did not yield METHOD_NOT_FOUND: %s" % neg.get("status"),
                "negative_control": neg,
                "source_note": "假方法负对照必须失败，否则无法区分「方法不存在」与「探测失效」"}
    if not methods:
        return {"verdict": "UNVERIFIED_EMPTY", "reason": "no methods probed"}

    present, absent, wrong_socket, unverified = [], [], [], []
    detail = {}
    for r in methods:
        name = r.get("method")
        verdict = classify_method(r)
        detail[name] = {"verdict": verdict, "status": r.get("status"),
                        "socket": r.get("socket"), "code": r.get("code"),
                        "message": r.get("message")}
        if verdict == "BOARD_PRESENT":
            present.append(name)
        elif verdict == "BOARD_ABSENT":
            absent.append(name)
        elif verdict == "WRONG_SOCKET":
            wrong_socket.append(name)
        else:
            unverified.append(name)

    return {"verdict": "BOARD_CAPABILITY_MAPPED",
            "board_present": sorted(present), "board_absent": sorted(absent),
            "wrong_socket": sorted(wrong_socket), "unverified": sorted(unverified),
            "detail": detail, "negative_control": neg.get("status"),
            "source_note": (
                "OK / RPC_ERROR_PRECONDITION = 板上路由存在；"
                "METHOD_NOT_FOUND(unknown method) = 该 daemon 真没有；"
                "WRONG_DAEMON(is not served by) = 问错 socket，需换 daemon 重探；"
                "负对照已通过")}


def summarize(facts, judged):
    print("[negative_control] %s" % (facts.get("negative_control") or {}).get("status"))
    for name in CANDIDATES:
        d = (judged.get("detail") or {}).get(name) or {}
        if d:
            print("[%-22s] %-18s status=%s code=%s" %
                  (name, d.get("verdict"), d.get("status"), d.get("code")))
    print("[verdict] %s" % judged.get("verdict"))
    print("[present] %s" % ", ".join(judged.get("board_present") or []) or "-")
    print("[absent ] %s" % ", ".join(judged.get("board_absent") or []) or "-")
    print("[wrong_sock] %s" % ", ".join(judged.get("wrong_socket") or []) or "-")


def probe(json_path=None):
    password = load_cred()
    try:
        import paramiko
    except ImportError as e:
        raise RuntimeError("paramiko_missing_in_this_interpreter: %s" % e)

    class Pinned(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            got = fp(key)
            print("HOSTKEY " + ("MATCH" if got == ANCHOR else "MISMATCH"))
            if got != ANCHOR:
                raise paramiko.SSHException("HOSTKEY_MISMATCH")

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(Pinned())
    try:
        client.connect(HOST, username="radxa", password=password, look_for_keys=False,
                       allow_agent=False, timeout=15, banner_timeout=15, auth_timeout=15)
        sftp = client.open_sftp()
        sftp.put(str(REMOTE), REMOTE_PATH)
        _, so, se = client.exec_command("python3 -u %s" % REMOTE_PATH, timeout=60)
        out = so.read().decode("utf-8", "replace")
        err = se.read().decode("utf-8", "replace")
        rc = so.channel.recv_exit_status()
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
    facts["judgement"] = judged
    facts["provenance"] = "BOARD_RPC_CAPABILITY_READONLY"
    facts["collected_at_utc"] = datetime.now(timezone.utc).isoformat()

    target = Path(json_path) if json_path else EVIDENCE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(facts, ensure_ascii=False, indent=2, sort_keys=True),
                      encoding="utf-8")
    summarize(facts, judged)
    print("[evidence] %s" % target)
    return 0 if judged["verdict"] != "EVIDENCE_INVALID" else 3


def baseline_facts():
    return {
        "negative_control": {"status": "METHOD_NOT_FOUND"},
        "methods": [
            {"method": "system.info", "status": "OK", "socket": "/run/configd.sock",
             "result": {"name": "duck"}},
            {"method": "robot.health", "status": "OK", "socket": "/run/robotd.sock",
             "result": {"healthy": True}},
            {"method": "robot.skills", "status": "METHOD_NOT_FOUND",
             "socket": "/run/robotd.sock"},
            {"method": "robot.busStatus", "status": "OK", "socket": "/run/robotd.sock",
             "result": {}},
            {"method": "detector.check", "status": "RPC_ERROR_PRECONDITION", "code": -32000,
             "socket": "/run/robotd.sock"},
            {"method": "net.status", "status": "WRONG_DAEMON",
             "message": "net.status is not served by robotd", "socket": "/run/robotd.sock"},
        ],
    }


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s -> %s (want %s)" % (name, got, want)))

    base = baseline_facts()
    j = judge(base)
    ck("baseline_verdict", j["verdict"], "BOARD_CAPABILITY_MAPPED")
    ck("baseline_present", j["board_present"],
       ["detector.check", "robot.busStatus", "robot.health", "system.info"])
    ck("baseline_absent", j["board_absent"], ["robot.skills"])
    ck("baseline_wrong_socket", j["wrong_socket"], ["net.status"])
    ck("wrong_daemon_not_absent", "net.status" not in j["board_absent"], True)

    bad = copy.deepcopy(base)
    bad["negative_control"]["status"] = "OK"
    ck("neg_control_ok_invalid", judge(bad)["verdict"], "EVIDENCE_INVALID")

    bad2 = copy.deepcopy(base)
    bad2["negative_control"]["status"] = "TRANSPORT_ERROR"
    ck("neg_control_transport_invalid", judge(bad2)["verdict"], "EVIDENCE_INVALID")

    bad3 = copy.deepcopy(base)
    bad3["negative_control"] = {}
    ck("neg_control_missing_invalid", judge(bad3)["verdict"], "EVIDENCE_INVALID")

    empty = copy.deepcopy(base)
    empty["methods"] = []
    ck("empty_methods_unverified", judge(empty)["verdict"], "UNVERIFIED_EMPTY")

    ck("classify_ok", classify_method({"status": "OK"}), "BOARD_PRESENT")
    ck("classify_precondition", classify_method({"status": "RPC_ERROR_PRECONDITION"}),
       "BOARD_PRESENT")
    ck("classify_notfound", classify_method({"status": "METHOD_NOT_FOUND"}), "BOARD_ABSENT")
    ck("classify_wrong_daemon", classify_method({"status": "WRONG_DAEMON"}), "WRONG_SOCKET")
    ck("classify_transport", classify_method({"status": "TRANSPORT_ERROR"}), "UNVERIFIED")

    with tempfile.TemporaryDirectory() as td:
        fixture = Path(td) / "facts.json"
        fixture.write_text(json.dumps(base), encoding="utf-8")
        p = subprocess.run([sys.executable, str(Path(__file__).resolve()),
                            "--judge-file", str(fixture)],
                           capture_output=True, text=True, timeout=30)
        ok = p.returncode == 0 and "BOARD_CAPABILITY_MAPPED" in p.stdout
        checks.append(("cli_judge_file", ok, "rc=%d out=%s" %
                       (p.returncode, p.stdout.strip()[:140])))

    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    if failed:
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
        summarize(facts, judged)
        return 0
    try:
        return probe(args.json_path)
    except Exception as e:
        print("RPC_CAPABILITY_FAIL %s: %s" % (type(e).__name__, str(e)[:300]))
        return 2


if __name__ == "__main__":
    sys.exit(main())
