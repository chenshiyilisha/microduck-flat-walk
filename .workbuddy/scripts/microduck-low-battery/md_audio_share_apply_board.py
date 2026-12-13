#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧：受控安装 audio-share 固件 + ALSA 共享 capture PCM + robotd 显式 capture_device。
验备份→验架构/标记→安装→写配置→重启→health/进程/共存实测。--verify-only 只预检。
"""
import argparse
import hashlib
import json
import os
import socket
import subprocess
import time

SOCK = "/run/robotd.sock"
BACKUP = "/home/radxa/microduck-audio-share-backup-20261213"
MANIFEST = os.path.join(BACKUP, "manifest.json")
NEW = "/tmp/robotd-audio-share-aarch64"
TARGET = "/opt/robot/fanhao/robotd"
CFG = "/etc/robot/feetech-ft5/robotd.toml"
ASOUND = "/etc/asound.conf"
PCM_DEF = (
    "pcm.md_mic_shared {\n"
    "    type plug\n"
    "    slave.pcm \"dsnoop:CARD=aic3104,DEV=0\"\n"
    "}\n"
)
MARKERS = [
    "imu frozen warning: queued one alarm",
    "low battery warning: queued one alarm",
    "wake greet: client returned after idle",
    "proximity: subscribed to depth stream",
]


def run(cmd, timeout=180):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return {"cmd": cmd, "rc": p.returncode, "out": p.stdout or "", "err": p.stderr or ""}
    except Exception as e:
        return {"cmd": cmd, "rc": -1, "out": "", "err": "%s: %s" % (type(e).__name__, e)}


def sha(path):
    if not os.path.isfile(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def elf_aarch64(path):
    with open(path, "rb") as f:
        h = f.read(20)
    if len(h) < 20 or h[:4] != b"\x7fELF":
        return {"ok": False, "reason": "not_elf"}
    machine = int.from_bytes(h[18:20], "little")
    return {"ok": h[4] == 2 and machine == 183, "elf_class": h[4],
            "e_machine": machine, "reason": "aarch64" if (h[4] == 2 and machine == 183) else "wrong_arch"}


def rpc(method, timeout=3):
    payload = {"jsonrpc": "2.0", "id": 1, "method": method}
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


def health_ok(reply):
    h = reply.get("result") if isinstance(reply, dict) else None
    if not isinstance(h, dict) or h.get("healthy") is not True:
        return False
    loop = h.get("control_loop") or {}
    bus = h.get("bus") or {}
    return isinstance(loop.get("ticks"), (int, float)) and loop["ticks"] > 0 and bus.get("consecutive_errors", 1) == 0


def verify_backup():
    if not os.path.isfile(MANIFEST):
        return {"ok": False, "reason": "manifest_missing"}
    m = json.load(open(MANIFEST, encoding="utf-8"))
    bad = []
    for item in m.get("items", []):
        if item.get("status") != "BACKED_UP":
            continue
        got = sha(item.get("archive"))
        if got != item.get("archive_sha256") or not item.get("archive_bytes"):
            bad.append({"path": item.get("path"), "want": item.get("archive_sha256"), "got": got})
    return {"ok": not bad, "manifest_sha256": sha(MANIFEST), "bad": bad,
            "live_exe": m.get("live_exe"), "live_exe_sha256": m.get("live_exe_sha256")}


def upsert_toml_key(path, section, key, value):
    """幂等插入 `"key" = value` 到 [section] 后；LF 写回。返回 changed。"""
    raw = path_read(path)
    text = raw.decode("utf-8")
    needle = '"%s" = %s' % (key, value)
    if needle in text:
        return False, "already_present"
    lines = text.splitlines(keepends=True)
    out, inserted = [], False
    for ln in lines:
        out.append(ln)
        if not inserted and ln.strip() in ("[%s]" % section, '["%s"]' % section):
            out.append(needle + "\n")
            inserted = True
    if not inserted:
        return False, "section_missing"
    path_write(path, "".join(out).encode("utf-8"))
    return True, "inserted"


def path_read(path):
    with open(path, "rb") as f:
        return f.read()


def path_write(path, data):
    with open(path, "wb") as f:
        f.write(data)


def ensure_asound_pcm():
    if not os.path.exists(ASOUND):
        path_write(ASOUND, PCM_DEF.encode("utf-8"))
        return {"created": True, "appended": False, "sha256": sha(ASOUND)}
    text = path_read(ASOUND).decode("utf-8")
    if "pcm.md_mic_shared" in text:
        return {"created": False, "appended": False, "sha256": sha(ASOUND)}
    sep = "" if text.endswith("\n") else "\n"
    path_write(ASOUND, (text + sep + "\n" + PCM_DEF).encode("utf-8"))
    return {"created": False, "appended": True, "sha256": sha(ASOUND)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--new-sha", required=True)
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()

    bv = verify_backup()
    new_sha = sha(NEW)
    blob = run("strings %s" % NEW, timeout=120).get("out") or ""
    result = {
        "provenance": "AUDIO_SHARE_FIRMWARE_APPLY",
        "backup_verify": bv,
        "new_binary": NEW,
        "new_sha256": new_sha,
        "expected_sha256": args.new_sha.lower(),
        "target": TARGET,
        "markers": {m: (m in blob) for m in MARKERS},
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
    result["all_markers_ok"] = all(result["markers"].values())
    if not result["all_markers_ok"]:
        result["status"] = "MARKERS_FAIL"
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return
    if args.verify_only:
        result["status"] = "PRECHECK_OK"
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return

    result["rpc_before"] = {"health": rpc("robot.health")}
    st = run("stat -c '{} {} {}' {}".format("%a", "%U", "%G", TARGET))
    if st["rc"] != 0:
        result.update(status="STAT_FAIL", stat=st)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return
    mode, owner, group = (st["out"].strip().split() + ["", "", ""])[:3]
    result["target_mode_owner"] = {"mode": mode, "owner": owner, "group": group}

    stopped = run("systemctl stop robotd", timeout=60)
    result["stop"] = {"rc": stopped["rc"], "err": stopped["err"][:300]}
    if stopped["rc"] != 0:
        result["status"] = "STOP_FAIL"
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return

    ok = True
    inst = run("install -m %s -o %s -g %s %s %s" % (mode, owner, group, NEW, TARGET), timeout=120)
    result["install"] = {"rc": inst["rc"], "err": inst["err"][:300]}
    installed_sha = sha(TARGET)
    result["installed_sha256"] = installed_sha
    ok = ok and inst["rc"] == 0 and installed_sha == args.new_sha.lower()

    result["asound"] = ensure_asound_pcm()
    changed, why = upsert_toml_key(CFG, "audio", "capture_device", '"md_mic_shared"')
    result["config"] = {"path": CFG, "changed": changed, "reason": why, "sha256": sha(CFG)}
    ok = ok and result["config"]["reason"] in ("already_present", "inserted")

    started = run("systemctl start robotd", timeout=60)
    result["start"] = {"rc": started["rc"], "err": started["err"][:300]}
    ok = ok and started["rc"] == 0
    post = None
    for _ in range(15):
        time.sleep(3)
        h = rpc("robot.health")
        active = run("systemctl is-active robotd")["out"].strip()
        post = {"health": h, "active": active, "health_ok": health_ok(h)}
        if health_ok(h):
            break
    result["rpc_after"] = post
    ok = ok and bool(post and post.get("active") == "active" and post.get("health_ok"))
    result["arecord_proc"] = run("ps -eo pid,user,ppid,cmd | grep '[a]record' | head -5")
    result["pet_marker"] = run("journalctl -u robotd --since '3 minutes ago' --no-pager 2>/dev/null | grep 'petting detection listening' | tail -3")
    # pet 已占 md_mic_shared；第二个 plug 客户端能 rc=0 即证明共存生效
    result["second_client"] = run("arecord -D md_mic_shared -f S16_LE -c 1 -r 16000 -d 1 -q /dev/null 2>&1; echo RC=$?", timeout=20)
    result["second_client_ok"] = "RC=0" in result["second_client"]["out"]
    result["status"] = "FLASH_OK" if ok and "md_mic_shared" in result["arecord_proc"]["out"] and result["second_client_ok"] else "POSTCHECK_FAIL"
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
