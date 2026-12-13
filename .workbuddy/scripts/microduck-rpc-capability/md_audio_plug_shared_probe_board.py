#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧实测：临时 ALSA 配置定义 plug->dsnoop 共享 PCM，验证 KWS 原生 dsnoop
与 pet 风格 S16/1ch 客户端能否共存。仅写 /tmp 临时文件，finally 清理并恢复 robotd。
"""
import json
import os
import subprocess
import time

CONF = "/tmp/md_shared_asound_test.conf"
FILES = ["/tmp/md_plug_a.raw", "/tmp/md_plug_b.raw"]
CONF_BODY = """</usr/share/alsa/alsa.conf>
pcm.md_mic_shared {
    type plug
    slave.pcm "dsnoop:CARD=aic3104,DEV=0"
}
"""


def sh(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[-1500:], "err": p.stderr.strip()[-800:]}
    except Exception as e:
        return {"rc": -1, "out": "", "err": repr(e)[:250]}


def cleanup():
    for f in [CONF] + FILES:
        try:
            os.remove(f)
        except OSError:
            pass


def pair(env_cmd_a, env_cmd_b):
    pa = subprocess.Popen(env_cmd_a, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    pb = subprocess.Popen(env_cmd_b, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        oa, ea = pa.communicate(timeout=24)
        ob, eb = pb.communicate(timeout=24)
        rc_a, rc_b = pa.returncode, pb.returncode
    except subprocess.TimeoutExpired:
        pa.kill(); pb.kill()
        oa, ea = pa.communicate(); ob, eb = pb.communicate()
        rc_a, rc_b = 124, 124
    sizes = []
    for f in FILES:
        try:
            sizes.append(os.path.getsize(f))
        except OSError:
            sizes.append(0)
    return {
        "client_a": {"rc": rc_a, "out": (oa or "")[-600:], "err": (ea or "")[-600:]},
        "client_b": {"rc": rc_b, "out": (ob or "")[-600:], "err": (eb or "")[-600:]},
        "sizes": sizes,
        "both_rc0_and_nonempty": rc_a == 0 and rc_b == 0 and all(v > 0 for v in sizes),
    }


def main():
    out = {"kind": "AUDIO_PLUG_SHARED_PROBE_BOARD", "conf_body": CONF_BODY}
    cleanup()
    stopped = False
    try:
        with open(CONF, "w", encoding="utf-8", newline="\n") as f:
            f.write(CONF_BODY)
        stopped = sh("systemctl stop robotd", timeout=60)["rc"] == 0
        for _ in range(20):
            r = sh("ps -eo cmd | grep '[a]record' | head -5")
            if "arecord" not in r["out"]:
                break
            time.sleep(0.5)
        out["arecord_after_stop"] = sh("ps -eo pid,user,cmd | grep '[a]record' | head -5")
        env = "ALSA_CONFIG_PATH=%s" % CONF
        out["plug_shared_pair"] = pair(
            "%s LANG=C arecord -D dsnoop:CARD=aic3104,DEV=0 -f S32_LE -c 2 -r 16000 -d 2 -q %s 2>&1" % (env, FILES[0]),
            "%s LANG=C arecord -D md_mic_shared -f S16_LE -c 1 -r 16000 -d 2 -q %s 2>&1" % (env, FILES[1]),
        )
    finally:
        cleanup()
        if stopped:
            out["start_robotd"] = sh("systemctl start robotd && systemctl is-active robotd", timeout=60)
            time.sleep(3)
        out["health_after"] = sh("robotctl health 2>&1 | head -12", timeout=30)
        out["arecord_after_restore"] = sh("ps -eo pid,user,ppid,cmd | grep '[a]record' | head -5")
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
