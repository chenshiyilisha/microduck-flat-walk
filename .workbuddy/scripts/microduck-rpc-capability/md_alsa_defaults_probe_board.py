#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json, subprocess

def sh(c, t=15):
    p = subprocess.run(c, shell=True, capture_output=True, text=True, timeout=t)
    return {"rc": p.returncode, "stdout": p.stdout.strip()[:5000], "stderr": p.stderr.strip()[:500]}

def main():
    out = {"kind": "ALSA_DEFAULTS_PROBE_BOARD"}
    for k in ("ipc_key", "ipc_gid", "ipc_perm", "dmix.format", "dmix.rate", "dsnoop.card", "dsnoop.device"):
        out[k] = sh("grep -n -A4 'defaults.pcm.%s' /usr/share/alsa/alsa.conf 2>/dev/null | head -20" % k)
    out["audio_group"] = sh("getent group audio; id radxa")
    print(json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    main()
