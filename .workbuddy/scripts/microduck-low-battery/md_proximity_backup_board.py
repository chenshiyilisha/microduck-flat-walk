#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Proximity 决策层刷机前板侧全量备份：固化现役 wake-greet 固件与配置。只读+打包，不写 flash。
逻辑与 md_f02_backup_board.py 相同，仅 DEST/provenance 改为 proximity 回滚点。"""
import hashlib
import json
import os
import subprocess
import time

DEST = "/home/radxa/microduck-proximity-backup-20261213"
TARGETS = [
    "/opt/robot/fanhao",
    "/opt/robot/feetech-ft5-r5",
    "/etc/robot/feetech-ft5",
]
LIVE_EXE = "/opt/robot/fanhao/robotd"


def run(cmd, timeout=300):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"cmd": cmd, "rc": p.returncode, "out": p.stdout or "", "err": p.stderr or ""}
    except Exception as e:
        return {"cmd": cmd, "rc": -1, "out": "", "err": "%s: %s" % (type(e).__name__, e)}


def sha(path):
    if not path or not os.path.isfile(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main():
    os.makedirs(DEST, exist_ok=True)
    live_sha = sha(LIVE_EXE)
    manifest = {
        "provenance": "PROXIMITY_FIRMWARE_PREFLASH_BACKUP",
        "created_at_epoch": time.time(),
        "dest": DEST,
        "live_exe": LIVE_EXE,
        "live_exe_sha256": live_sha,
        "items": [],
    }
    for target in TARGETS:
        if not os.path.exists(target):
            manifest["items"].append({"path": target, "status": "ABSENT"})
            continue
        name = target.strip("/").replace("/", "__")
        archive = os.path.join(DEST, name + ".tar.gz")
        r = run(["tar", "czf", archive, "-C", os.path.dirname(target), os.path.basename(target)])
        manifest["items"].append({
            "path": target,
            "status": "BACKED_UP" if r["rc"] == 0 else "TAR_FAILED",
            "archive": archive,
            "archive_bytes": os.path.getsize(archive) if os.path.isfile(archive) else 0,
            "archive_sha256": sha(archive),
            "tar_rc": r["rc"],
            "tar_stderr": r["err"][:300],
        })
    st = run(["systemctl", "show", "robotd", "-p", "ActiveState", "-p", "NRestarts",
              "-p", "ExecMainStartTimestamp"])
    manifest["service"] = st["out"]
    manifest_path = os.path.join(DEST, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, sort_keys=True)
    print(json.dumps(manifest, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
