#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主机侧：受控替换板上 KWS worker（live 每秒新建 stream → 官方单 stream 滚动喂入修正），带备份与回滚。

一手依据（2026-12-13）：
  - sherpa-onnx 官方 python-api-examples/keyword-spotter-from-microphone.py：
    循环外 create_stream() 一次、每 100ms chunk accept_waveform 到同一 stream、
    while is_ready 内 decode/get_result、命中后 reset 同一 stream。
  - 旧 worker(1953245a) live 模式每秒 create_stream() 新建、帧间无状态，
    多字唤醒词被 1s 边界切碎 → 真人喊话 184 帧零命中（kws-realvoice-positivecontrol-20261213.json）。
  - 本地切帧对照（kws-framing-loss-local-20261213.json）：整段 zh_3 命中"文森特卡索/法国"、
    zh_5 命中"周望军/落实"；切 1s 逐段新建 stream 各只剩 1 词 → 坐实切帧漏检。

阶段：
  --stage apply     : 备份现役 worker → 上传新 worker → 板上校验 sha → 跑官方 wav 正对照 → 落证据
  --stage rollback  : 用备份恢复现役 worker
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
NEW_BIN = WS / ".workbuddy/evidence/kws-worker-framing-fix-20261213/md-kws-worker-framing-fix-aarch64"
OLD_SHA = "1953245a7c8edd2a4a284dec6f4ba1c0a06663020cf80b35b73e6ef96b3edee1"
NEW_SHA = "e1f1d0bfff66388b3bdde059360bdb883a4b27dcb81a9d57829143da6a38b88f"
BACKUP = "/opt/robot/kws/md-kws-worker.pre-framing-1953245a"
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
    payload = {"kind": "KWS_WORKER_FRAMING_FIX", "stage": args.stage,
               "old_sha": OLD_SHA, "new_sha": NEW_SHA, "verified": "2026-12-13"}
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
            # 0) 前置：板上现役 worker 必须是预期旧 sha，防止在错误基线上替换
            rc0, sha0, _ = sudo("sha256sum %s" % WORKER)
            payload["pre_sha_on_board"] = sha0.strip()
            payload["pre_sha_matches_expected"] = OLD_SHA in sha0
            if OLD_SHA not in sha0:
                payload["abort"] = "PRE_SHA_MISMATCH"
                print("ABORT pre_sha mismatch: " + sha0.strip(), file=sys.stderr)
                sftp.close()
                return 3
            # 1) 备份旧 worker（若备份已存在则不覆盖）
            rc, out, err = sudo("[ -f %s ] || cp -p %s %s" % (BACKUP, WORKER, BACKUP))
            payload["backup_rc"] = rc
            rc2, shaout, _ = sudo("sha256sum %s %s" % (WORKER, BACKUP))
            payload["sha_after_backup"] = shaout.strip()
            # 2) 上传新 worker
            sftp.put(str(NEW_BIN), WORKER)
            rc3, _, _ = sudo("chmod +x %s" % WORKER)
            payload["upload_rc"] = rc3
            # 3) 板上校验新 sha + 跑官方 wav 正对照（回归：wav 模式不受 framing 改动影响）
            rc4, shaout2, _ = sudo("sha256sum %s" % WORKER)
            payload["new_sha_on_board"] = shaout2.strip()
            payload["new_sha_matches"] = NEW_SHA in shaout2
            sftp.put(str(POS_LOCAL_SCRIPT), POS_SCRIPT)
            stdin, so, se = client.exec_command(
                "MD_KWS_MODEL_DIR='/opt/robot/kws/model' MD_KWS_MODEL_TAG='int8-framing-fix' python3 -u " + POS_SCRIPT,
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
