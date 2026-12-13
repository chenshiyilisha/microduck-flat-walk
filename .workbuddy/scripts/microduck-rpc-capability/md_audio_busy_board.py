#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：列出占用音频的进程与声卡状态（诊断 live KWS Device busy，零副作用）。"""
import json
import subprocess


def sh(cmd, t=15):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return p.stdout.strip()[:2000]
    except Exception as e:
        return "ERR:" + str(e)[:200]


def main():
    out = {
        "kind": "AUDIO_BUSY_DIAGNOSE_BOARD",
        "snd_processes": sh("ps aux | grep -iE 'arecord|pet-detect|mediad|sound|ffmpeg|sox|kws' | grep -v grep"),
        "asound_cards": sh("cat /proc/asound/cards 2>/dev/null"),
        "pcm_devices": sh("cat /proc/asound/pcm 2>/dev/null"),
        "fuser_snd": sh("fuser -v /dev/snd/* 2>&1"),
    }
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
