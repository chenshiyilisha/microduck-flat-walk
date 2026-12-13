#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主机侧：受控替换板上 KWS worker（tail-padding 解码修正），带备份与回滚。

一手依据：sherpa 官方 rust-api-examples/examples/keyword_spotter.rs
  在 accept_waveform 后追加 0.5s 静音 tail_padding，decode 循环内每步 get_result + 命中 reset。
  旧 worker(e425cae2) 无 tail padding 且 get_result 在循环外只调一次 → 官方真人 wav 全 KWS_NONE。
  本地 x64 新 worker(dadf7734) 用官方 wav 已复现官方命中(zh_3→文森特卡索/法国 等)。

阶段：
  --stage apply     : 备份旧 worker → 上传新 worker → 跑官方 wav 正对照 → 落证据
  --stage rollback  : 用备份恢复旧 worker
安全：不刷固件、不设自启、不碰 robotd/torque/intent、不改配置。只换 /opt/robot/kws/md-kws-worker。
口令仅 stdin、hostkey 固定。
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import md_board_runner as br  # noqa: E402

WS = HERE.parents[2]
NEW_BIN = WS / ".workbuddy/evidence/kws-worker-src/target/aarch64-unknown-linux-gnu/release/md-kws-worker"
OLD_SHA = "e425cae2dad3fd14299fc3c38c86f42562c0a8d12716f25546207db3285a0f1f"
BACKUP = "/opt/robot/kws/md-kws-worker.pre-tailpad-e425cae2"
WORKER = "/opt/robot/kws/md-kws-worker"
POS_SCRIPT = "/tmp/md_kws_official_positive_board.py"
POS_LOCAL_SCRIPT = HERE / "md_kws_official_positive_board.py"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["apply", "rollback"])
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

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
    payload = {"kind": "KWS_WORKER_TAILPAD_FIX", "stage": args.stage,
               "old_sha": OLD_SHA, "verified": "2026-12-13"}
    try:
        client.connect(host, username=user, password=password, look_for_keys=False,
                       allow_agent=False, timeout=20, banner_timeout=20, auth_timeout=20)
        sftp = client.open_sftp()

        def sudo(cmd, timeout=60):
            stdin, so, se = client.exec_command("sudo -S -p '' bash -c \"%s\"" % cmd, timeout=timeout)
            stdin.write(password + "\n"); stdin.flush(); stdin.channel.shutdown_write()
            out = so.read().decode("utf-8", "replace")
            err = se.read().decode("utf-8", "replace")
            return so.channel.recv_exit_status(), out, err

        if args.stage == "apply":
            if not NEW_BIN.is_file():
                print("ERROR new bin missing", file=sys.stderr)
                return 2
            # 1) 备份旧 worker（若备份已存在则不覆盖，保留最初 e425cae2）
            rc, out, err = sudo("[ -f %s ] || cp -p %s %s" % (BACKUP, WORKER, BACKUP))
            payload["backup_rc"] = rc
            rc2, shaout, _ = sudo("sha256sum %s %s" % (WORKER, BACKUP))
            payload["sha_after_backup"] = shaout.strip()
            # 2) 上传新 worker（普通用户可写，/opt/robot/kws 属 radxa）
            sftp.put(str(NEW_BIN), WORKER)
            rc3, _, _ = sudo("chmod +x %s" % WORKER)
            payload["upload_rc"] = rc3
            # 3) 板上校验新 sha + 跑官方 wav 正对照
            rc4, shaout2, _ = sudo("sha256sum %s" % WORKER)
            payload["new_sha_on_board"] = shaout2.strip()
            sftp.put(str(POS_LOCAL_SCRIPT), POS_SCRIPT)
            stdin, so, se = client.exec_command(
                "MD_KWS_MODEL_DIR='/opt/robot/kws/model' MD_KWS_MODEL_TAG='int8-fixed' python3 -u " + POS_SCRIPT,
                timeout=600)
            out5 = so.read().decode("utf-8", "replace")
            err5 = se.read().decode("utf-8", "replace")
            rc5 = so.channel.recv_exit_status()
            payload["pos_runner_rc"] = rc5
            try:
                payload["positive_result"] = json.loads(
                    [ln for ln in out5.splitlines() if ln.strip().startswith("{")][-1])
            except Exception:
                payload["pos_parse_error"] = out5[-500:]
                payload["pos_stderr"] = err5[-500:]
        elif args.stage == "rollback":
            rc, out, err = sudo("[ -f %s ] && cp -p %s %s" % (BACKUP, BACKUP, WORKER))
            payload["rollback_rc"] = rc
            rc2, shaout, _ = sudo("sha256sum %s" % WORKER)
            payload["sha_after_rollback"] = shaout.strip()
        sftp.close()
    finally:
        password = None
        client.close()
    payload["collected_at_utc"] = datetime.now(timezone.utc).isoformat()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("OUT " + args.out)
    pr = payload.get("positive_result", {})
    if pr:
        print("VERDICT %s hits=%s/%s keywords=%s" % (
            pr.get("verdict"), pr.get("total_hits"), pr.get("total_wavs"), pr.get("unique_keywords")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
