#!/usr/bin/env python3
"""主机侧：上传受控刷机脚本与新 binary，执行后落证据。口令只进 stdin。"""
import argparse
import base64
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "microduck-rpc-capability"))
import md_board_runner as br  # noqa: E402

BOARD_SCRIPT = HERE / "md_lowbat_apply_board.py"
REMOTE_SCRIPT = "/tmp/md_lowbat_apply_board.py"
REMOTE_BINARY = "/tmp/robotd-lowbat-aarch64"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", required=True)
    ap.add_argument("--sha256", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()

    binary = Path(args.binary)
    if not binary.is_file():
        print("ERROR: binary_missing", file=sys.stderr)
        return 2
    password, user, host = br.load_cred()
    import paramiko

    class Pinned(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            got = br.fp(key)
            print("HOSTKEY " + ("MATCH" if got == br.ANCHOR else "MISMATCH"))
            if got != br.ANCHOR:
                raise paramiko.SSHException("HOSTKEY_MISMATCH")

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(Pinned())
    rc, out, err = -1, "", ""
    try:
        client.connect(host, username=user, password=password, look_for_keys=False,
                       allow_agent=False, timeout=20, banner_timeout=20, auth_timeout=20)
        sftp = client.open_sftp()
        sftp.put(str(BOARD_SCRIPT), REMOTE_SCRIPT)
        # Upload even in verify-only: the board must hash the exact bytes it would flash.
        sftp.put(str(binary), REMOTE_BINARY)
        tail = " --verify-only" if args.verify_only else ""
        cmd = ("sudo -S -p '' python3 -u %s --new-sha %s%s"
               % (REMOTE_SCRIPT, args.sha256.lower(), tail))
        stdin, so, se = client.exec_command(cmd, timeout=300)
        stdin.write(password + "\n")
        stdin.flush()
        stdin.channel.shutdown_write()
        out = so.read().decode("utf-8", "replace")
        err = se.read().decode("utf-8", "replace")
        rc = so.channel.recv_exit_status()
        sftp.close()
    finally:
        password = None
        client.close()

    raw = br.extract_json(out)
    payload = None
    if raw:
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = {"status": "BAD_JSON", "raw": raw[:1000]}
    else:
        payload = {"status": "NO_JSON", "stdout": out[:1000]}
    payload.update({
        "runner_rc": rc,
        "stderr": err[:1000],
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
        "binary_sha256_expected": args.sha256.lower(),
        "verify_only": args.verify_only,
    })
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2),
                              encoding="utf-8")
    print("[evidence] " + args.out)
    print(json.dumps({k: payload.get(k) for k in ("status", "runner_rc", "installed_sha256",
                                                 "expected_sha256", "rpc_after")},
                     ensure_ascii=False, sort_keys=True))
    return 0 if payload.get("status") in ("PRECHECK_OK", "FLASH_OK",
                                          "FLASH_BINARY_OK_RPC_UNVERIFIED") else 4


if __name__ == "__main__":
    sys.exit(main())
