#!/usr/bin/env python3
"""L3 落板 host 执行器：sftp 上传所有产物 → sudo 跑板侧脚本 → 落证据。
口令从 credentials.local.md 读一次进内存，不进 argv/日志/证据。host key pin。
用法：
  PY l3_flash_host.py deploy   # 上传+部署（不启动服务）
  PY l3_flash_host.py verify   # 启动+dry_run 链路验证
  PY l3_flash_host.py rollback # 回滚
"""
import base64
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import paramiko

HERE = Path(__file__).resolve().parent
# HERE = <repo>/.workbuddy/evidence/l3-flash-draft-20261219 (目录，不含文件名)
# parents[0]=evidence [1]=.workbuddy [2]=<repo> —— 与 consumer 的 parents[3] 差一级，
# 因 consumer 用 __file__（含文件名）。这里必须用 parents[2]。
ROOT = HERE.parents[2]
assert (ROOT / ".workbuddy/credentials.local.md").is_file(), "ROOT miscalculated: no credentials at %s" % ROOT
CRED = ROOT / ".workbuddy/credentials.local.md"
STAGE = "/tmp/l3-flash-stage-20261219"
ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"


def load_cred():
    t = CRED.read_text(encoding="utf-8")
    pm = re.search(r"^-\s*口令：`?([^`\n]+)`?\s*$", t, re.M)
    tm = re.search(r"^-\s*目标：`?(\w+)@([\d.]+)`?", t, re.M)
    if not pm or not tm:
        raise RuntimeError("credential_parse_failed")
    return pm.group(1).strip(), tm.group(1), tm.group(2)


def fp(k):
    return "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(k.get_base64())).digest()).decode().rstrip("=")


class Pinned(paramiko.MissingHostKeyPolicy):
    def missing_host_key(self, client, hostname, key):
        got = fp(key)
        print("HOSTKEY " + ("MATCH" if got == ANCHOR else "MISMATCH"))
        if got != ANCHOR:
            raise paramiko.SSHException("HOSTKEY_MISMATCH")


# host 本地产物 → 板上暂存目录文件名
UPLOADS = {
    HERE / "md-kws-worker-l3-aarch64": "md-kws-worker",  # 新编译草案产物 sha 845c3bf7…（非旧 e1f1d0bf）
    ROOT / ".workbuddy/evidence/l3-command-keywords-20261219.txt": "keywords-l3.txt",
    HERE / "surface-gate-dryrun-placeholder.json": "surface-gate-dryrun-placeholder.json",
    ROOT / ".workbuddy/evidence/l3-flash-draft-20261219/kwsd_consumer.py": "kwsd_consumer.py",
    ROOT / ".workbuddy/scripts/microduck-rpc-capability/md_voice_bridge.py": "md_voice_bridge.py",
    ROOT / ".workbuddy/scripts/microduck-rpc-capability/md_voice_command_gate.py": "md_voice_command_gate.py",
    ROOT / ".workbuddy/scripts/microduck-rpc-capability/md_kws_transport_contract.py": "md_kws_transport_contract.py",
    ROOT / ".workbuddy/scripts/microduck-stable-motion/md_kws_wake_bridge_judge.py": "md_kws_wake_bridge_judge.py",
    ROOT / ".workbuddy/evidence/rpc-capability-20261204/ai-intent-surface.json": "ai-intent-surface.json",
    HERE / "kwsd.service": "kwsd.service",
    HERE / "kws-worker.service": "kws-worker.service",
    HERE / "l3_deploy_board.py": "l3_deploy_board.py",
    HERE / "l3_verify_board.py": "l3_verify_board.py",
    HERE / "l3_rollback_board.py": "l3_rollback_board.py",
}

MODE = {"deploy": "l3_deploy_board.py", "verify": "l3_verify_board.py", "rollback": "l3_rollback_board.py"}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in MODE:
        print("usage: l3_flash_host.py deploy|verify|rollback")
        return 2
    mode = sys.argv[1]
    script = MODE[mode]
    # 只上传当前模式和 deploy 需要的；verify/rollback 用板上已部署的脚本，但也重传保证最新
    password, user, host = load_cred()
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(Pinned())
    try:
        client.connect(host, username=user, password=password, look_for_keys=False,
                       allow_agent=False, timeout=15, banner_timeout=15, auth_timeout=15)
        sftp = client.open_sftp()
        try:
            sftp.mkdir(STAGE)
        except IOError:
            pass
        uploaded = []
        for local, name in UPLOADS.items():
            if not local.exists():
                print("MISSING_LOCAL %s" % local)
                return 3
            # verify/rollback 只需板侧脚本，不必重传所有产物；但重传无害且幂等
            sftp.put(str(local), STAGE + "/" + name)
            uploaded.append(name)
        remote = STAGE + "/" + script
        stdin, so, se = client.exec_command("sudo -S -p '' python3 -u %s" % remote, timeout=700)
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

    i = out.find("{")
    blob = out[i:] if i >= 0 else ""
    result = {"mode": mode, "host_rc": rc, "uploaded": uploaded,
              "asof": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "stderr_tail": err[-500:]}
    try:
        result["board"] = json.loads(blob) if blob else None
    except Exception as e:
        result["board_parse_error"] = str(e)
        result["board_raw"] = blob[-800:]
    outp = ROOT / (".workbuddy/evidence/l3-flash-%s-20261219.json" % mode)
    outp.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("[evidence] %s" % outp)
    print("[host_rc] %d" % rc)
    if result.get("board"):
        print("[verdict] %s" % result["board"].get("verdict"))
    else:
        print("[no_board_json] stderr=%s" % err[-300:])
    return 0 if rc == 0 else 4


if __name__ == "__main__":
    sys.exit(main())
