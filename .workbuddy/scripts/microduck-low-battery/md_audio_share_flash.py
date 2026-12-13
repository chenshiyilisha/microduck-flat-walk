#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Audio-share 固件受控刷机（主机侧）：口令仅 stdin，上传板侧脚本+binary，落证据。
阶段：--stage backup（备份） / --stage verify（预检） / --stage flash（真替换+配置）。
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "microduck-rpc-capability"))
import md_board_runner as br  # noqa: E402

BIN = ".workbuddy/evidence/audio-share-firmware-20261213/robotd-audio-share-aarch64"
STAGES = {
    "backup": (HERE / "md_audio_share_backup_board.py", "/tmp/md_audio_share_backup_board.py", None, None, 300),
    "verify": (HERE / "md_audio_share_apply_board.py", "/tmp/md_audio_share_apply_board.py",
               Path(BIN), "/tmp/robotd-audio-share-aarch64", 300),
    "flash": (HERE / "md_audio_share_apply_board.py", "/tmp/md_audio_share_apply_board.py",
              Path(BIN), "/tmp/robotd-audio-share-aarch64", 300),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=list(STAGES))
    ap.add_argument("--sha256", default="")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    local_script, remote_script, binary, remote_binary, timeout = STAGES[args.stage]
    if binary is not None:
        ws = HERE.parents[2]
        binary = ws / str(binary).lstrip("/")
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
        sftp.put(str(local_script), remote_script)
        if binary is not None:
            if not binary.is_file():
                print("ERROR binary_missing", file=sys.stderr)
                return 2
            sftp.put(str(binary), remote_binary)
        extra = ""
        if args.stage in ("verify", "flash"):
            extra = " --new-sha %s" % args.sha256.lower()
            if args.stage == "verify":
                extra += " --verify-only"
        cmd = "sudo -S -p '' python3 -u %s%s" % (remote_script, extra)
        stdin, so, se = client.exec_command(cmd, timeout=timeout)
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
    payload = json.loads(raw) if raw else {"status": "NO_JSON", "stdout": out[:1000]}
    payload.update({
        "runner_rc": rc,
        "stage": args.stage,
        "stderr": err[:800],
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
        "binary_sha256_expected": args.sha256.lower() if args.sha256 else None,
    })
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
                              encoding="utf-8")
    print("[evidence] " + args.out)
    print(json.dumps({k: payload.get(k) for k in
                      ("status", "runner_rc", "stage", "installed_sha256", "expected_sha256",
                       "backup_verify", "config", "arecord_proc", "second_client_ok", "rpc_after")},
                     ensure_ascii=False, sort_keys=True)[:2000])
    want = {"backup": None, "verify": "PRECHECK_OK", "flash": "FLASH_OK"}[args.stage]
    if want is None:
        return 0 if rc == 0 else 4
    return 0 if payload.get("status") == want else 4


if __name__ == "__main__":
    sys.exit(main())
