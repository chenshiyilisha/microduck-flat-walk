#!/usr/bin/env python3
"""板侧：低电补丁 robotd 的受控替换。先验备份，再替换，再回读。"""
import argparse
import hashlib
import json
import os
import socket
import subprocess
import time

SOCK = "/run/robotd.sock"
BACKUP = "/home/radxa/microduck-lowbat-backup-20261212"
MANIFEST = os.path.join(BACKUP, "manifest.json")
NEW = "/tmp/robotd-lowbat-aarch64"
TARGET = "/opt/robot/fanhao/robotd"


def run(cmd, timeout=180):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"cmd": cmd, "rc": p.returncode, "out": p.stdout or "", "err": p.stderr or ""}
    except Exception as e:
        return {"cmd": cmd, "rc": -1, "out": "", "err": "%s: %s" % (type(e).__name__, e)}


def sha(path):
    if not os.path.isfile(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def elf_aarch64(path):
    """Pure-Python ELF check: no `file` command needed on the board."""
    with open(path, "rb") as f:
        h = f.read(20)
    if len(h) < 20 or h[:4] != b"\x7fELF":
        return {"ok": False, "reason": "not_elf"}
    elf_class = h[4]
    machine = int.from_bytes(h[18:20], "little")
    return {
        "ok": elf_class == 2 and machine == 183,
        "elf_class": elf_class,
        "e_machine": machine,
        "reason": "aarch64" if elf_class == 2 and machine == 183 else "wrong_arch",
    }


def rpc(method, params=None, timeout=3):
    payload = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        payload["params"] = params
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        f = s.makefile("rwb")
        f.write((json.dumps(payload, separators=(",", ":")) + "\n").encode())
        f.flush()
        raw = f.readline().decode("utf-8", "replace").strip()
        s.close()
        if not raw:
            return {"status": "EMPTY_REPLY"}
        obj = json.loads(raw)
        if "error" in obj:
            return {"status": "RPC_ERROR", "error": obj["error"]}
        return {"status": "OK", "result": obj.get("result")}
    except Exception as e:
        return {"status": "TRANSPORT_ERROR", "detail": "%s: %s" % (type(e).__name__, str(e)[:160])}


def verify_backup():
    m = json.load(open(MANIFEST, encoding="utf-8"))
    bad = []
    for item in m.get("items", []):
        if item.get("status") != "BACKED_UP":
            continue
        arc = item.get("archive")
        got = sha(arc)
        if got != item.get("archive_sha256") or not item.get("archive_bytes"):
            bad.append({"path": item.get("path"), "want": item.get("archive_sha256"), "got": got})
    return {"ok": not bad, "manifest_sha256": sha(MANIFEST), "bad": bad,
            "live_exe": m.get("live_exe"), "live_exe_sha256": m.get("live_exe_sha256")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--new-sha", required=True)
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()

    bv = verify_backup()
    new_sha = sha(NEW)
    result = {
        "provenance": "LOW_BATTERY_FIRMWARE_APPLY",
        "backup_verify": bv,
        "new_binary": NEW,
        "new_sha256": new_sha,
        "expected_sha256": args.new_sha.lower(),
        "target": TARGET,
    }
    if not bv["ok"] or new_sha != args.new_sha.lower():
        result["status"] = "PRECHECK_FAIL"
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return
    arch = elf_aarch64(NEW)
    result["elf"] = arch
    if not arch["ok"]:
        result["status"] = "ARCH_FAIL"
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return
    if args.verify_only:
        result["status"] = "PRECHECK_OK"
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return

    result["rpc_before"] = {"policies": rpc("robot.policies"), "health": rpc("robot.health")}
    st = run(["stat", "-c", "%a %U %G", TARGET])
    if st["rc"] != 0:
        result.update(status="STAT_FAIL", stat=st)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return
    mode, owner, group = (st["out"].strip().split() + ["", "", ""])[:3]
    result["target_mode_owner"] = {"mode": mode, "owner": owner, "group": group}

    stopped = run(["systemctl", "stop", "robotd"])
    result["stop"] = {"rc": stopped["rc"], "err": stopped["err"][:300]}
    if stopped["rc"] != 0:
        result["status"] = "STOP_FAIL"
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return

    inst = run(["install", "-m", mode, "-o", owner, "-g", group, NEW, TARGET])
    result["install"] = {"rc": inst["rc"], "err": inst["err"][:300]}
    installed_sha = sha(TARGET)
    result["installed_sha256"] = installed_sha
    if inst["rc"] != 0 or installed_sha != new_sha:
        result["status"] = "REPLACE_FAIL"
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return

    started = run(["systemctl", "start", "robotd"])
    result["start"] = {"rc": started["rc"], "err": started["err"][:300]}
    post = None
    for _ in range(15):
        time.sleep(3)
        h = rpc("robot.health", timeout=3)
        active = run(["systemctl", "is-active", "robotd"])["out"].strip()
        post = {"health": h, "active": active}
        if h.get("status") == "OK":
            break
    result["rpc_after"] = post
    active_ok = bool(post and post.get("active") == "active")
    rpc_ok = bool(post and post.get("health", {}).get("status") == "OK")
    if started["rc"] == 0 and active_ok and rpc_ok:
        result["status"] = "FLASH_OK"
    elif started["rc"] == 0 and active_ok:
        result["status"] = "FLASH_BINARY_OK_RPC_UNVERIFIED"
    else:
        result["status"] = "FLASH_FAIL"
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
