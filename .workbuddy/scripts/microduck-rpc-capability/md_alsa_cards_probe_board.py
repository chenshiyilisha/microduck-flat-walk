#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json, subprocess

def sh(c, t=15):
    try:
        p = subprocess.run(c, shell=True, capture_output=True, text=True, timeout=t)
        return {"rc": p.returncode, "stdout": p.stdout.strip()[:6000], "stderr": p.stderr.strip()[:600]}
    except Exception as e:
        return {"rc": -1, "stdout": "", "stderr": repr(e)[:200]}

def main():
    out = {"kind": "ALSA_CARDS_DSNOOP_PROBE_BOARD"}
    out["grep"] = sh("grep -R -n -A30 'pcm\\.dsnoop' /usr/share/alsa/cards/ /usr/share/alsa/pcm/ 2>/dev/null | head -160")
    out["cards_files"] = sh("ls -1 /usr/share/alsa/cards/ /usr/share/alsa/pcm/ 2>/dev/null | head -80")
    print(json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    main()
