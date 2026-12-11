#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读 sftp 下载板上 policy.onnx 到本地（指纹锚 + 口令不进 argv/日志）。

用法：
  PY md_fetch_onnx_board.py --remote /opt/robot/.../policy.onnx \
      --out <local_dir>/policy.onnx [--expect-sha <sha256>]
输出单行 JSON：{ok, remote, local, bytes, sha256, sha_match, hostkey}

只读：仅 get 文件，不写板、不改配置/寄存器、不启 policy。
"""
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
HOST = "192.168.50.216"
ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"
# 目录名 = 完整 sha256 的前 32 位（板级实证 1cbf8730eadd75a5704332c9f3c10f60）
REMOTE_WHITELIST = re.compile(r"^/opt/robot/feetech-ft5-r5/models/[0-9a-f]{32}/policy\.onnx$")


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


def selftest():
    checks = []
    def ck(n, got, want):
        checks.append((n, got == want, "%s got=%r want=%r" % (n, got, want)))
    ck("whitelist_real", bool(REMOTE_WHITELIST.match(
        "/opt/robot/feetech-ft5-r5/models/" + "a" * 32 + "/policy.onnx")), True)
    ck("whitelist_reject_sha64", bool(REMOTE_WHITELIST.match(
        "/opt/robot/feetech-ft5-r5/models/" + "a" * 64 + "/policy.onnx")), False)
    ck("whitelist_reject_tmp", bool(REMOTE_WHITELIST.match("/tmp/policy.onnx")), False)
    ck("whitelist_reject_traversal", bool(REMOTE_WHITELIST.match(
        "/opt/robot/feetech-ft5-r5/models/../../etc/passwd")), False)
    ck("whitelist_reject_short_hash", bool(REMOTE_WHITELIST.match(
        "/opt/robot/feetech-ft5-r5/models/abc/policy.onnx")), False)
    ck("whitelist_reject_other_name", bool(REMOTE_WHITELIST.match(
        "/opt/robot/feetech-ft5-r5/models/" + "a" * 32 + "/bad.onnx")), False)
    failed = [n for n, ok, _ in checks if not ok]
    for n, ok, d in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", d))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d PASS" % (len(checks), len(checks)))
    return 0


def main(argv):
    if "--selftest" in argv:
        return selftest()
    ap = argparse.ArgumentParser(description="只读下载板上 policy.onnx")
    ap.add_argument("--remote", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--expect-sha")
    a = ap.parse_args(argv)
    if not REMOTE_WHITELIST.match(a.remote):
        print(json.dumps({"ok": False, "error": "remote_path_not_whitelisted", "remote": a.remote}))
        return 3
    password, user, host = load_cred()
    try:
        import paramiko
    except ImportError as e:
        print(json.dumps({"ok": False, "error": "paramiko_missing", "detail": str(e)}))
        return 4
    hk = {"v": None}
    class Pinned(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            got = fp(key)
            hk["v"] = "MATCH" if got == ANCHOR else "MISMATCH"
            if got != ANCHOR:
                raise paramiko.SSHException("HOSTKEY_MISMATCH")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(Pinned())
    try:
        client.connect(host, username=user, password=password, look_for_keys=False,
                       allow_agent=False, timeout=15, banner_timeout=15, auth_timeout=15)
        sftp = client.open_sftp()
        sftp.get(a.remote, str(out))
        sftp.close()
    finally:
        password = None
        client.close()
    data = out.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    res = {"ok": True, "remote": a.remote, "local": str(out), "bytes": len(data),
           "sha256": sha, "sha_match": (a.expect_sha is None or sha == a.expect_sha),
           "hostkey": hk["v"]}
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["sha_match"] and hk["v"] == "MATCH" else 5


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
