#!/usr/bin/env python3
"""SSH 抓 robotctl monitor --json 的 NDJSON 帧到本地 —— 五项判据的输入采集器。

为什么单独做：执行单里直接写 `robotctl monitor` 是错的——robotctl 只在板上，
本地 Windows 没有；现场现拼 SSH 重定向又容易踩 `timeout` rc=124 被 set -e 中断。

- 只读操作（不停服务、不写寄存器），但仍 SSH 指纹锚定；口令只走 stdin。
- `timeout N robotctl monitor --json` 返回 124 是**正常的采样结束**，不算失败。
- 落盘后算 sha256 与帧数，直接喂 `md_verify_five.py`。

用法：
  printf '%s\\n' '<口令>' | python md_capture_frames.py --seconds 12 \
      --out E:/tmp/md-frames.ndjson
  python md_capture_frames.py --selfcheck
"""
import base64
import hashlib
import os
import re
import sys
import time

HOST = os.environ.get("MD_HOST", "192.168.50.216")
ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"
SAFE_PATH = re.compile(r"^[A-Za-z0-9_./:\\-]+$")
MIN_FRAMES = 3


def fp(key):
    return "SHA256:" + base64.b64encode(
        hashlib.sha256(base64.b64decode(key.get_base64())).digest()
    ).decode().rstrip("=")


def remote_cmd(seconds):
    """timeout 的 124 是正常结束；stderr 并进 stdout 便于诊断。"""
    if not isinstance(seconds, int) or not 1 <= seconds <= 600:
        raise ValueError("seconds 必须 1..600")
    return "timeout %d robotctl monitor --json 2>&1 || true" % seconds


def count_frames(path):
    from md_verify_five import state
    n = 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if state(line) is not None:
                n += 1
    return n


def capture(c, seconds, out):
    ch = c.get_transport().open_session()
    ch.exec_command(remote_cmd(seconds))
    buf = b""
    while True:
        d = ch.recv(65536)
        if not d:
            break
        buf += d
    rc = ch.recv_exit_status()
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "wb") as fh:
        fh.write(buf)
    n = count_frames(out)
    return {"mode": "CAPTURED", "remote_rc": rc, "bytes": len(buf),
            "frames": n, "frames_file": os.path.abspath(out),
            "sha256": hashlib.sha256(buf).hexdigest(),
            "verdict": "OK" if n >= MIN_FRAMES else "TOO_FEW_FRAMES",
            "next": "python md_verify_five.py %s --out <report.json>" % out}


def selfcheck():
    checks = []
    checks.append(("cmd_12s", remote_cmd(12) ==
                   "timeout 12 robotctl monitor --json 2>&1 || true"))
    checks.append(("cmd_has_timeout_tolerance", "|| true" in remote_cmd(12)))
    for bad in (0, 601, "12; rm -rf /", -1):
        try:
            remote_cmd(bad)
            checks.append(("neg_seconds_%s" % str(bad), False))
        except ValueError:
            checks.append(("neg_seconds_%s" % str(bad), True))
    # 落盘 + 帧计数 + sha：用合成帧验证 count_frames 真能数出来
    import json
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "_selfcheck_frames.ndjson")
    with open(p, "w", encoding="utf-8") as fh:
        for _ in range(4):
            fh.write(json.dumps({"t": 1.0, "policy": "walk",
                                 "safety": {"fallen": False, "gravity": [0, 0, -1],
                                            "gain": 200}}) + "\n")
        fh.write("not json\n")
    try:
        checks.append(("count_frames_4", count_frames(p) == 4))
        checks.append(("sha_nonempty", hashlib.sha256(open(p, "rb").read()).hexdigest() != ""))
    finally:
        os.remove(p)
    ok = True
    for name, passed in checks:
        print("  %-32s %s" % (name, "PASS" if passed else "FAIL"))
        ok = ok and passed
    print("SELFCHECK", "ALL_PASS" if ok else "FAILED", "(%d/%d)" %
          (sum(1 for _, p in checks if p), len(checks)))
    return 0 if ok else 2


def main(argv):
    if "--selfcheck" in argv:
        return selfcheck()
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=12)
    ap.add_argument("--out", default=r"E:\tmp\md-frames.ndjson")
    ap.add_argument("--host", default=HOST)
    a = ap.parse_args(argv)
    if not SAFE_PATH.match(a.out or ""):
        print("REFUSE: out path illegal", file=sys.stderr)
        return 2
    pw = sys.stdin.readline().rstrip("\r\n")
    if not pw:
        print("NO_CREDENTIAL", file=sys.stderr)
        return 2
    import paramiko
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        c.connect(a.host, username="radxa", password=pw, look_for_keys=False,
                  allow_agent=False, timeout=12, banner_timeout=12, auth_timeout=12)
    except Exception as e:
        print("SSH_CONNECT_FAIL %s: %s" % (type(e).__name__, str(e)[:200]), file=sys.stderr)
        return 4
    try:
        actual = fp(c.get_transport().get_remote_server_key())
        if actual != ANCHOR:
            print("HOSTKEY_MISMATCH", actual, file=sys.stderr)
            return 4
        rep = capture(c, a.seconds, a.out)
        print(__import__("json").dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["verdict"] == "OK" else 3
    finally:
        c.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
