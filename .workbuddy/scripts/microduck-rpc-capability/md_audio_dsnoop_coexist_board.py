#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读实测（临时停/启 robotd，不碰 torque/HOME/0x0B）：
A) 两个 dsnoop 原生 S32_LE/2ch 客户端能否并存；
B) KWS 原生 dsnoop + pet 用 plug:dsnoop 的 S16_LE/1ch 能否并存。
finally 必恢复 robotd，并回读 health。零固件写、零配置写。
"""
import json
import os
import subprocess
import time

RAW_DSNOOP = "dsnoop:CARD=aic3104,DEV=0"
PLUG_DSNOOP = "plug:dsnoop:CARD=aic3104,DEV=0"
FILES = ["/tmp/md_coexist_a1.raw", "/tmp/md_coexist_a2.raw",
         "/tmp/md_coexist_b1.raw", "/tmp/md_coexist_b2.raw"]


def sh(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[-1200:], "err": p.stderr.strip()[-1200:]}
    except Exception as e:
        return {"rc": -1, "out": "", "err": repr(e)[:250]}


def cleanup():
    for f in FILES:
        try:
            os.remove(f)
        except OSError:
            pass


def record(dev, fmt, ch, path, dur=2):
    cmd = "arecord -D %s -f %s -c %s -r 16000 -d %d -q %s 2>&1" % (dev, fmt, ch, dur, path)
    return sh(cmd, timeout=dur + 12)


def pair(cmd_a, cmd_b):
    """同时启动两个录音命令，等两者结束，回读文件大小。"""
    pa = subprocess.Popen(cmd_a, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    pb = subprocess.Popen(cmd_b, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        oa, ea = pa.communicate(timeout=20)
        ob, eb = pb.communicate(timeout=20)
        rc_a, rc_b = pa.returncode, pb.returncode
    except subprocess.TimeoutExpired:
        pa.kill(); pb.kill()
        oa, ea = pa.communicate(); ob, eb = pb.communicate()
        rc_a, rc_b = 124, 124
    sizes = {}
    for f in FILES:
        try:
            sizes[os.path.basename(f)] = os.path.getsize(f)
        except OSError:
            sizes[os.path.basename(f)] = 0
    return {
        "client_a": {"rc": rc_a, "out": (oa or "")[-500:], "err": (ea or "")[-500:]},
        "client_b": {"rc": rc_b, "out": (ob or "")[-500:], "err": (eb or "")[-500:]},
        "sizes": sizes,
        "both_rc0_and_nonempty": rc_a == 0 and rc_b == 0 and all(
            v > 0 for k, v in sizes.items() if ("a" in k or "b" in k)),
    }


def main():
    out = {"kind": "AUDIO_DSNOOP_COEXIST_BOARD"}
    cleanup()
    stopped = False
    try:
        st = sh("systemctl stop robotd && systemctl is-active robotd || true", timeout=60)
        stopped = True
        out["stop_robotd"] = st
        # 等 pet arecord 退出，避免 plughw 仍被占
        for _ in range(20):
            r = sh("ps -eo cmd | grep '[a]record' | head -5", timeout=10)
            if "arecord" not in r["out"]:
                break
            time.sleep(0.5)
        out["arecord_after_stop"] = sh("ps -eo pid,user,cmd | grep '[a]record' | head -5")
        out["test_native_pair"] = pair(
            "LANG=C arecord -D %s -f S32_LE -c 2 -r 16000 -d 2 -q %s 2>&1" % (RAW_DSNOOP, FILES[0]),
            "LANG=C arecord -D %s -f S32_LE -c 2 -r 16000 -d 2 -q %s 2>&1" % (RAW_DSNOOP, FILES[1]),
        )
        cleanup()
        out["test_kws_plus_petplug"] = pair(
            "LANG=C arecord -D %s -f S32_LE -c 2 -r 16000 -d 2 -q %s 2>&1" % (RAW_DSNOOP, FILES[2]),
            "LANG=C arecord -D %s -f S16_LE -c 1 -r 16000 -d 2 -q %s 2>&1" % (PLUG_DSNOOP, FILES[3]),
        )
    finally:
        cleanup()
        if stopped:
            out["start_robotd"] = sh("systemctl start robotd && systemctl is-active robotd", timeout=60)
            time.sleep(3)
        out["health_after"] = sh("robotctl health 2>&1 | head -30", timeout=30)
        out["arecord_after_restore"] = sh("ps -eo pid,user,ppid,cmd | grep '[a]record' | head -5")
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
