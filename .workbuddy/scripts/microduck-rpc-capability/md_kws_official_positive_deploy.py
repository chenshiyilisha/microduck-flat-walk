#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主机侧：上传 sherpa 官方真人 test_wavs + keywords 到板 /opt/robot/kws/positive/，
然后跑板级正对照脚本 md_kws_official_positive_board.py，落证据。

安全：只新增 positive/ 样本目录（可回滚 rm -rf positive/），不改现有 /opt/robot/kws/model
      与 worker，不刷机、不设自启、不碰 robotd/torque/intent。口令仅 stdin、hostkey 固定。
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
POS_LOCAL = (WS / ".workbuddy" / "evidence" / "kws-positive-control-20261213"
             / "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20" / "test_wavs")
BOARD_SCRIPT = HERE / "md_kws_official_positive_board.py"
REMOTE_DIR = "/opt/robot/kws/positive"
REMOTE_SCRIPT = "/tmp/md_kws_official_positive_board.py"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--rollback", action="store_true")
    ap.add_argument("--model-tag", default="int8", choices=["int8", "fp32"],
                    help="int8=板上现有 model/; fp32=上传并重测 model-fp32/")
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
    payload = {"kind": "OFFICIAL_POSITIVE_CONTROL_DEPLOY", "verified": "2026-12-13"}
    try:
        client.connect(host, username=user, password=password, look_for_keys=False,
                       allow_agent=False, timeout=20, banner_timeout=20, auth_timeout=20)
        sftp = client.open_sftp()
        if args.rollback:
            cmd = "rm -rf " + REMOTE_DIR
            stdin, so, se = client.exec_command("sudo -S -p '' bash -c \"%s\"" % cmd, timeout=40)
            stdin.write(password + "\n"); stdin.flush(); stdin.channel.shutdown_write()
            payload["rolled_back"] = so.channel.recv_exit_status() == 0
            sftp.close()
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        # 建目录并 chown 给当前用户（/opt/robot root:root 755）
        mk = "mkdir -p %s && chown -R %s:%s %s" % (REMOTE_DIR, user, user, REMOTE_DIR)
        stdin, so, se = client.exec_command("sudo -S -p '' bash -c \"%s\"" % mk, timeout=30)
        stdin.write(password + "\n"); stdin.flush(); stdin.channel.shutdown_write()
        mrc = so.channel.recv_exit_status()
        if mrc != 0:
            print("ERROR mkdir rc=%d %s" % (mrc, se.read().decode("utf-8", "replace")[:200]), file=sys.stderr)
            return 3
        # 上传官方 keywords.txt + 所有真人 wav（只读样本）
        files = ["keywords.txt"] + sorted(p.name for p in POS_LOCAL.glob("*.wav"))
        for name in files:
            src = POS_LOCAL / name
            if not src.is_file():
                print("ERROR missing local: " + str(src), file=sys.stderr)
                return 2
            sftp.put(str(src), REMOTE_DIR + "/" + name)
        # fp32 A/B：上传 fp32 模型到独立目录 model-fp32/（不覆盖现有 model/）
        chosen_model_dir = REMOTE_DIR + "/../model"
        chosen_tag = "int8"
        if args.model_tag == "fp32":
            fp32_local = WS / ".workbuddy" / "evidence" / "kws-positive-control-20261213" / "model-fp32"
            fp32_remote = "/opt/robot/kws/model-fp32"
            mkdir_fp = "mkdir -p %s && chown -R %s:%s %s" % (fp32_remote, user, user, fp32_remote)
            stdin, so, se = client.exec_command("sudo -S -p '' bash -c \"%s\"" % mkdir_fp, timeout=30)
            stdin.write(password + "\n"); stdin.flush(); stdin.channel.shutdown_write()
            if so.channel.recv_exit_status() != 0:
                print("ERROR mkdir fp32", file=sys.stderr)
                return 3
            for p in sorted(fp32_local.iterdir()):
                if p.is_file():
                    sftp.put(str(p), fp32_remote + "/" + p.name)
            payload["fp32_uploaded"] = [p.name for p in sorted(fp32_local.iterdir()) if p.is_file()]
            chosen_model_dir = fp32_remote
            chosen_tag = "fp32"
        # 上传板级正对照脚本
        sftp.put(str(BOARD_SCRIPT), REMOTE_SCRIPT)
        payload["uploaded"] = files
        payload["upload_count"] = len(files)
        payload["model_tag"] = chosen_tag
        # 跑板级脚本（普通用户即可，只读现有 worker + 样本），环境变量切模型目录
        cmd = "MD_KWS_MODEL_DIR='%s' MD_KWS_MODEL_TAG='%s' python3 -u %s" % (
            chosen_model_dir, chosen_tag, REMOTE_SCRIPT)
        stdin, so, se = client.exec_command(cmd, timeout=600)
        out = so.read().decode("utf-8", "replace")
        err = se.read().decode("utf-8", "replace")
        rc = so.channel.recv_exit_status()
        sftp.close()
        payload["runner_rc"] = rc
        try:
            result = json.loads([ln for ln in out.splitlines() if ln.strip().startswith("{")][-1])
            payload["result"] = result
        except Exception:
            payload["parse_error"] = out[-500:]
            payload["stderr"] = err[-500:]
    finally:
        password = None
        client.close()
    payload["collected_at_utc"] = datetime.now(timezone.utc).isoformat()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("OUT " + args.out)
    r = payload.get("result", {})
    print("VERDICT %s hits=%s/%s" % (r.get("verdict"), r.get("total_hits"), r.get("total_wavs")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
