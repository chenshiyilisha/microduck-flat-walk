#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板上 50 Hz 原始帧录制（只读订阅 robot.subscribe，零 intent/零 torque/零寄存器写）。

采集器本体 = evidence/wuxianguanghe-contrast-20261211/onboard/duck_rec.py（上游逐字锚，
已核对只发 robot.subscribe、只保留状态字段、无任何控制）。本驱动复用 md_board_runner
的凭据加载 + hostkey 指纹锚；不同点：录制持续写文件，需 sftp 回传 NDJSON。

口令从 credentials.local.md 读一次进内存，不进 argv / 日志 / 证据。

用法：
  PY -u md_duck_rec_capture.py --selftest
  PY -u md_duck_rec_capture.py --secs 15 --out evidence/duck-rec-50hz-20261211.ndjson
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
CRED = WORKSPACE / ".workbuddy" / "credentials.local.md"
DUCK_REC = (WORKSPACE / ".workbuddy" / "evidence" / "wuxianguanghe-contrast-20261211"
            / "onboard" / "duck_rec.py")
HOST = "192.168.50.216"
ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"
REMOTE_REC = "/tmp/duck_rec.py"
REMOTE_OUT = "/tmp/md_duck_rec_capture.ndjson"
DEFAULT_OUT = WORKSPACE / ".workbuddy" / "evidence" / "duck-rec-50hz-20261211.ndjson"


def load_cred():
    text = CRED.read_text(encoding="utf-8")
    pm = re.search(r"^-\s*口令：`?([^`\n]+)`?\s*$", text, re.M)
    tm = re.search(r"^-\s*目标：`?(\w+)@([\d.]+)`?", text, re.M)
    if not pm or not tm:
        raise RuntimeError("credential_parse_failed")
    return pm.group(1).strip(), tm.group(1), tm.group(2)


def fp(key):
    raw = base64.b64decode(key.get_base64())
    return "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")


def build_capture_cmd(secs) -> str:
    """root shell 内录制 + chmod，口令只在 sudo -S stdin 写一次。"""
    return "sudo -S -p '' bash -c 'python3 -u %s %g %s && chmod 644 %s'" % (
        REMOTE_REC, secs, REMOTE_OUT, REMOTE_OUT)


def stats(local_path: Path):
    n = with_fields = rec_error = 0
    ts = []
    with local_path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if "rec_error" in d:
                rec_error += 1
                continue
            n += 1
            imu = d.get("imu") or {}
            if isinstance(imu.get("gravity"), list) and isinstance(imu.get("gyro"), list):
                with_fields += 1
            if isinstance(d.get("t"), (int, float)):
                ts.append(float(d["t"]))
    ts.sort()
    dts = sorted(b - a for a, b in zip(ts, ts[1:]))
    p50 = dts[len(dts) // 2] * 1000.0 if dts else None
    p95 = dts[max(0, int(len(dts) * 0.95) - 1)] * 1000.0 if dts else None
    return {"frames": n, "with_fields": with_fields, "rec_error": rec_error,
            "t_p50_ms": round(p50, 2) if p50 is not None else None,
            "t_p95_ms": round(p95, 2) if p95 is not None else None}


def capture(secs, local_out):
    password, user, host = load_cred()
    try:
        import paramiko
    except ImportError as e:
        raise RuntimeError("paramiko_missing: %s" % e)

    class Pinned(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            got = fp(key)
            print("HOSTKEY " + ("MATCH" if got == ANCHOR else "MISMATCH"))
            if got != ANCHOR:
                raise paramiko.SSHException("HOSTKEY_MISMATCH")

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(Pinned())
    try:
        client.connect(host, username=user, password=password, look_for_keys=False,
                       allow_agent=False, timeout=15, banner_timeout=15, auth_timeout=15)
        sftp = client.open_sftp()
        if not DUCK_REC.exists():
            raise RuntimeError("duck_rec_missing: %s" % DUCK_REC)
        rec_sha16 = hashlib.sha256(DUCK_REC.read_bytes()).hexdigest()[:16]
        sftp.put(str(DUCK_REC), REMOTE_REC)

        cmd = build_capture_cmd(secs)
        stdin, so, se = client.exec_command(cmd, timeout=secs + 40)
        stdin.write(password + "\n")
        stdin.flush()
        stdin.channel.shutdown_write()
        out = so.read().decode("utf-8", "replace")
        err = se.read().decode("utf-8", "replace")
        rc = so.channel.recv_exit_status()
        if rc != 0:
            return {"ok": False, "rc": rc, "out_tail": out[-500:], "err_tail": err[-500:]}

        local_path = Path(local_out)
        local_path.parent.mkdir(parents=True, exist_ok=True)
        sftp.get(REMOTE_OUT, str(local_path))
        sftp.close()
        r = {"ok": True, "rc": rc, "bytes": local_path.stat().st_size,
             "local_out": str(local_path), "duck_rec_sha256_16": rec_sha16,
             "seconds": secs}
        r.update(stats(local_path))
        return r
    finally:
        password = None
        client.close()


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s -> %r (want %r)" % (name, got, want)))

    c = build_capture_cmd(12)
    ck("sudo_stdin", "-S -p ''" in c, True)
    ck("secs_embedded", " 12 " in c, True)
    ck("remote_rec", REMOTE_REC in c, True)
    ck("remote_out", REMOTE_OUT in c, True)
    ck("chmod_included", "chmod 644" in c, True)
    ck("no_shell_injection", all(ch not in c for ch in (";", "|", "`", "$")), True)
    ck("neg_bad_path", "/tmp/wrong.py" in c, False)

    src = DUCK_REC.read_text(encoding="utf-8") if DUCK_REC.exists() else ""
    ck("duck_rec_exists", bool(src), True)
    ck("uses_subscribe", "robot.subscribe" in src, True)
    ck("no_intent", all(k not in src for k in
                        ("robot.enable", "robot.move", "robot.stop", "set_torque")), True)
    ck("no_register_write", "0x0B" not in src and "reg_write" not in src, True)

    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d PASS" % (len(checks), len(checks)))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--secs", type=float, default=15.0)
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    try:
        r = capture(args.secs, Path(args.out).resolve())
    except Exception as e:
        print(json.dumps({"ok": False, "error": repr(e)}, ensure_ascii=False))
        return 3
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r.get("ok") else 4


if __name__ == "__main__":
    sys.exit(main())
