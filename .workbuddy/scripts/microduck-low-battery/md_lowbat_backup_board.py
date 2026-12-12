#!/usr/bin/env python3
"""板侧只读备份：写 flash 前固化现役固件与配置。运行完打印一行 JSON。"""
import hashlib
import json
import os
import subprocess
import time

DEST = "/home/radxa/microduck-lowbat-backup-20261212"
TARGETS = [
    "/opt/robot/fanhao",
    "/opt/robot/feetech-ft5-r5",
    "/etc/robot/feetech-ft5",
]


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
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main():
    os.makedirs(DEST, exist_ok=True)
    manifest = {
        "provenance": "LOW_BATTERY_FIRMWARE_PREFLASH_BACKUP",
        "created_at_epoch": time.time(),
        "dest": DEST,
        "items": [],
    }
    for target in TARGETS:
        if not os.path.exists(target):
            manifest["items"].append({"path": target, "status": "ABSENT"})
            continue
        name = target.strip("/").replace("/", "__")
        archive = os.path.join(DEST, name + ".tar.gz")
        r = run(["tar", "czf", archive, "-C", os.path.dirname(target), os.path.basename(target)])
        item = {
            "path": target,
            "status": "BACKED_UP" if r["rc"] == 0 else "TAR_FAILED",
            "archive": archive,
            "archive_bytes": os.path.getsize(archive) if os.path.isfile(archive) else 0,
            "archive_sha256": sha(archive),
            "tar_rc": r["rc"],
            "tar_stderr": r["err"][:400],
        }
        manifest["items"].append(item)
    live = run(["bash", "-lc",
                "pid=$(pgrep -x robotd | head -1); readlink -f /proc/$pid/exe 2>/dev/null || true"])
    manifest["live_exe"] = (live["out"] or "").strip() or None
    manifest["live_exe_sha256"] = sha(manifest["live_exe"])
    manifest["systemctl"] = run(
        ["systemctl", "show", "robotd", "-p", "ExecStart", "-p", "ActiveState", "-p", "MainPID"]
    )["out"].strip()
    mp = os.path.join(DEST, "manifest.json")
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, sort_keys=True, indent=2)
    ok = all(i.get("status") == "BACKED_UP" and i.get("archive_bytes", 0) > 0
             for i in manifest["items"] if i.get("status") != "ABSENT")
    print(json.dumps({
        "status": "BACKUP_OK" if ok else "BACKUP_FAIL",
        "dest": DEST,
        "manifest": mp,
        "manifest_sha256": sha(mp),
        "live_exe": manifest["live_exe"],
        "live_exe_sha256": manifest["live_exe_sha256"],
        "items": [{k: i.get(k) for k in ("path", "status", "archive_bytes", "archive_sha256")}
                  for i in manifest["items"]],
        "systemctl": manifest["systemctl"],
    }, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
