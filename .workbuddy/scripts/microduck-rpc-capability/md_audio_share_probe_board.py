#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：查清 capture 共享前提——robotd 实际配置 [audio] 真实值、ALSA dsnoop 定义、
可用 PCM 列表。用于判断「pet-detect 独占 plughw 与 KWS dsnoop 抢同一 mic」能否安全解开。
零副作用：只读配置文件 / arecord -L / aplay -l，不改配置、不重启服务、不 kill 进程。"""
import json
import re
import subprocess


def sh(cmd, t=20):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return {"stdout": p.stdout.strip()[:4000], "stderr": p.stderr.strip()[:800], "rc": p.returncode}
    except Exception as e:
        return {"stdout": "", "stderr": "ERR:" + str(e)[:200], "rc": -1}


def audio_section(path):
    """提取 toml 里 [audio] 段到下一个 [section]，只返回非注释的配置行。"""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except Exception as e:
        return {"error": str(e)[:200], "lines": []}
    cap, out = False, []
    for i, ln in enumerate(lines, 1):
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            if cap:
                break
            cap = (s == "[audio]")
            continue
        if cap and s and not s.startswith("#"):
            out.append({"line": i, "text": s})
    return {"path": path, "active_lines": out}


def main():
    cfg_paths = [
        "/etc/robot/feetech-ft5/robotd.toml",   # robotd 实际读（cmdline+drop-in 双证）
        "/etc/robot/robotd.toml",               # mediad/robotctl configure 读
    ]
    cfgs = [audio_section(p) for p in cfg_paths]

    # ALSA 全局配置里 dsnoop 定义（pcm.dsnoop / pcm.<name> { type dsnoop }）
    alsa_cfgs = {}
    for p in ["/etc/asound.conf", "/usr/share/alsa/alsa.conf.d/50-asound.conf"]:
        r = sh("cat %s 2>/dev/null" % p)
        alsa_cfgs[p] = r["stdout"]

    out = {
        "kind": "AUDIO_CAPTURE_SHARE_PROBE_BOARD",
        "robotd_audio_configs": cfgs,
        "alsa_conf_has_dsnoop": {p: ("dsnoop" in t) for p, t in alsa_cfgs.items()},
        "alsa_conf_snippets": alsa_cfgs,
        "arecord_L": sh("arecord -L 2>/dev/null"),           # 可用 PCM 名（含 dsnoop/plughw）
        "aplay_l": sh("arecord -l 2>/dev/null"),             # 物理 capture 设备
        "dsnoop_test_open": sh(
            "timeout 3 arecord -D dsnoop:CARD=aic3104,DEV=0 -f S16_LE -r 16000 -c 1 -t raw "
            "/dev/null 2>&1; echo RC=$?"),                   # 当前 dsnoop 能否打开（arecord 占着时）
        "arecord_process": sh("ps -eo pid,ppid,cmd | grep '[a]record' "),
    }
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
