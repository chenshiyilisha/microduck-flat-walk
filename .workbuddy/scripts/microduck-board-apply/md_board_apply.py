#!/usr/bin/env python3
"""本地一键上板器：btd 加 robot 组 + 装扫码依赖 + 部署 5 模块 + 只读验收。

用法：
  PY md_board_apply.py --preflight   # 只看前置，不写板
  PY md_board_apply.py --apply       # 实际写入并验收，落证据
  PY md_board_apply.py --judge-file F
  PY md_board_apply.py --selftest    # 10 负对照 + CLI 真跑

写入边界：只动 btd 补充组、/opt/robot/wifi-qr/ 与其中 .venv；
不碰 configd.service / robotd.toml / 寄存器 / BLE PIN / 8080、8443。
口令从 credentials.local.md 读入内存，不进 argv / 日志 / 证据。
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
QR_DIR = WORKSPACE / ".workbuddy" / "scripts" / "microduck-wifi-qr"
REMOTE = HERE / "md_board_apply_board.py"
EVIDENCE = WORKSPACE / ".workbuddy" / "evidence" / "board-apply-20261204" / "apply-report.json"
MODULES = (
    "md_wifi_qr_parse.py", "md_wifi_qr_decode.py", "md_wifi_qr_ipc.py",
    "md_wifi_qr_state.py", "md_wifi_qr_run.py", "verify_board.py",
)


def load_cred():
    text = CRED.read_text(encoding="utf-8")
    pm = re.search(r"^-\s*口令：`?([^`\n]+)`?\s*$", text, re.M)
    tm = re.search(r"^-\s*目标：`?(\w+)@([\d.]+)`?", text, re.M)
    if not pm or not tm:
        raise RuntimeError("credential_parse_failed")
    return pm.group(1).strip(), tm.group(1), tm.group(2)


def judge(report):
    steps = report.get("steps") or {}
    verify = report.get("verify") or {}
    deployed = report.get("deployed") or {}
    board = {}
    raw = verify.get("board", {}).get("out")
    if raw:
        try:
            board = json.loads(raw[raw.find("{"):])
        except Exception:
            board = {}
    checks = {
        "usermod_rc0": (steps.get("usermod") or {}).get("rc") == 0,
        "robot_group": "robot" in (report.get("btd_groups_after") or []),
        "six_files": len(deployed) == len(MODULES) and all(
            isinstance(v, str) and len(v) == 64 for v in deployed.values()),
        "venv_rc0": (steps.get("venv") or {}).get("rc") == 0,
        "deps_installed": ((steps.get("pip") or {}).get("rc") == 0 or
                           (steps.get("pip_mirror") or {}).get("rc") == 0),
        "deps_import": "IMPORT_OK" in ((verify.get("deps") or {}).get("out") or ""),
        "net_status": isinstance(board.get("net_status"), dict) and
                      "error" not in board["net_status"],
        "media_frame": isinstance(board.get("frame"), dict) and
                       "error" not in board["frame"],
        "qr_parse": (board.get("parse") or {}).get("ok") is True,
        "qr_decode_import": board.get("decode_import") == "OK",
    }
    verdict = "APPLY_OK" if all(checks.values()) else "APPLY_PARTIAL"
    return {"verdict": verdict, "checks": checks,
            "failed": [k for k, v in checks.items() if not v]}


def summarize(report, judged=None):
    steps = report.get("steps") or {}
    pre = report.get("preflight") or {}
    print("[preflight] btd_groups=%s setpriv=%s" %
          (",".join(pre.get("btd_groups_before") or []) or "-",
           "Y" if pre.get("setpriv") else "N"))
    if steps:
        print("[usermod] rc=%s groups_after=%s" %
              ((steps.get("usermod") or {}).get("rc"),
               ",".join(report.get("btd_groups_after") or []) or "-"))
        print("[pip] rc=%s mirror_rc=%s" %
              ((steps.get("pip") or {}).get("rc"),
               (steps.get("pip_mirror") or {}).get("rc") if "pip_mirror" in steps else "-"))
    verify = report.get("verify") or {}
    raw = verify.get("board", {}).get("out")
    if raw:
        try:
            board = json.loads(raw[raw.find("{"):])
        except Exception:
            board = {}
        f = board.get("frame") or {}
        if board.get("hello_raw") is not None:
            print("[hello] %s" % json.dumps(board["hello_raw"], ensure_ascii=False))
        print("[verify] deps=%s net=%s frame=%s parse=%s decode=%s" %
              ("OK" if "IMPORT_OK" in ((verify.get("deps") or {}).get("out") or "")
               else "FAIL",
               (board.get("net_status") or {}).get("state", "ERROR"),
               "%sx%s/rot%s" % (f.get("width"), f.get("height"), f.get("rotate"))
               if "width" in f else "ERROR",
               "OK" if (board.get("parse") or {}).get("ok") else "FAIL",
               "OK" if board.get("decode_import") == "OK" else "FAIL"))
    if judged:
        print("[verdict] %s failed=%s" %
              (judged["verdict"], ",".join(judged["failed"]) or "-"))


def remote(mode, json_path=None):
    password, user, host = load_cred()
    try:
        import paramiko
    except ImportError as e:
        raise RuntimeError("paramiko_missing: %s" % e)

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(host, username=user, password=password, timeout=20)
        sftp = client.open_sftp()
        try:
            sftp.mkdir("/tmp/md-wifi-qr-src")
        except IOError:
            pass
        sftp.put(str(REMOTE), "/tmp/md_board_apply_board.py")
        for mod in MODULES:
            local = QR_DIR / mod if (QR_DIR / mod).exists() else HERE / mod
            if not local.exists():
                raise RuntimeError("missing_local_module: %s" % mod)
            sftp.put(str(local), "/tmp/md-wifi-qr-src/" + mod)

        cmd = "sudo -S -p '' python3 -u /tmp/md_board_apply_board.py"
        if mode == "apply":
            cmd += " --apply"
        elif mode == "verify":
            cmd += " --verify"
        stdin, stdout, stderr = client.exec_command(cmd, timeout=600)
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
        raise RuntimeError("remote_rc_%d: %s" % (rc, err[-400:]))
    start = out.find("{")
    if start < 0:
        raise RuntimeError("no_json: %s" % err[-400:])
    report = json.loads(out[start:])
    judged = judge(report) if mode == "apply" else None
    summarize(report, judged)
    if mode == "apply":
        report["verdict"] = judged
        report["collected_at_utc"] = datetime.now(timezone.utc).isoformat()
        target = Path(json_path) if json_path else EVIDENCE
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True),
                          encoding="utf-8")
        print("[evidence] %s" % target)
        return 0 if judged["verdict"] == "APPLY_OK" else 2
    return 0


def baseline():
    return {
        "btd_groups_after": ["btd", "robot"],
        "steps": {
            "usermod": {"rc": 0}, "venv": {"rc": 0}, "pip": {"rc": 0},
        },
        "deployed": {n: "a" * 64 for n in MODULES},
        "verify": {
            "deps": {"out": "IMPORT_OK"},
            "board": {"out": json.dumps({
                "net_status": {"state": "connected", "ssid": "Home", "ip4": "192.168.50.216"},
                "frame": {"width": 1280, "height": 720, "rotate": 90, "sha256_16": "abc"},
                "parse": {"ok": True, "auth": "WPA"},
                "decode_import": "OK",
            })},
        },
    }


def selftest():
    checks = []

    def add(name, mutate, expected):
        r = copy.deepcopy(baseline())
        mutate(r)
        got = judge(r)["verdict"]
        checks.append((name, got == expected, "%s -> %s (want %s)" % (name, got, expected)))

    add("baseline", lambda r: None, "APPLY_OK")
    add("usermod_fail", lambda r: r["steps"]["usermod"].update(rc=1), "APPLY_PARTIAL")
    add("group_missing", lambda r: r.update(btd_groups_after=["btd"]), "APPLY_PARTIAL")
    add("file_missing", lambda r: r["deployed"].pop(MODULES[0]), "APPLY_PARTIAL")
    add("venv_fail", lambda r: r["steps"]["venv"].update(rc=1), "APPLY_PARTIAL")
    add("pip_fail", lambda r: (r["steps"].update(pip={"rc": 1}),
                               r["steps"].update(pip_mirror={"rc": 1})), "APPLY_PARTIAL")
    add("deps_import_fail", lambda r: r["verify"]["deps"].update(out=""), "APPLY_PARTIAL")
    add("net_status_fail", lambda r: r["verify"]["board"].update(
        out=json.dumps({"net_status": {"error": "EACCES"}})), "APPLY_PARTIAL")
    add("frame_fail", lambda r: r["verify"]["board"].update(
        out=json.dumps({"frame": {"error": "EACCES"}})), "APPLY_PARTIAL")
    add("decode_fail", lambda r: r["verify"]["board"].update(
        out=json.dumps({"decode_import": "FAIL"})), "APPLY_PARTIAL")

    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "report.json"
        f.write_text(json.dumps(baseline()), encoding="utf-8")
        p = subprocess.run([sys.executable, str(Path(__file__).resolve()),
                            "--judge-file", str(f)],
                           capture_output=True, text=True, timeout=30)
        ok = p.returncode == 0 and "APPLY_OK" in p.stdout
        checks.append(("cli_judge_file", ok, "rc=%d %s" %
                       (p.returncode, p.stdout.strip()[:100])))

    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    print("SELFTEST %d/%d PASS%s" %
          (len(checks) - len(failed), len(checks),
           "" if not failed else " FAILED=" + ",".join(failed)))
    return 2 if failed else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--preflight", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--judge-file")
    ap.add_argument("--json")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if args.judge_file:
        r = json.loads(Path(args.judge_file).read_text(encoding="utf-8"))
        summarize(r, judge(r))
        return 0
    mode = "apply" if args.apply else ("verify" if args.verify else "preflight")
    try:
        return remote(mode, args.json)
    except Exception as e:
        print("APPLY_FAIL %s: %s" % (type(e).__name__, str(e)[:300]))
        return 2


if __name__ == "__main__":
    sys.exit(main())
