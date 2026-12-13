#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：查 ALSA dsnoop 默认定义、进程 UID、插件可用性。零写配置/零服务改动。"""
import json
import subprocess


def sh(cmd, timeout=15):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "stdout": p.stdout.strip()[:4000], "stderr": p.stderr.strip()[:1000]}
    except Exception as e:
        return {"rc": -1, "stdout": "", "stderr": repr(e)[:200]}


def main():
    out = {"kind": "ALSA_SHARED_CAPTURE_PROBE_BOARD"}
    out["whoami"] = sh("id")
    out["robotd_proc"] = sh("ps -o pid,user,cmd -C robotd 2>/dev/null | head -5")
    out["arecord_proc"] = sh("ps -eo pid,user,ppid,cmd | grep '[a]record' | head -10")
    out["alsa_conf_dsnoop"] = sh("grep -n -A28 -B2 '^pcm\\.dsnoop' /usr/share/alsa/alsa.conf 2>/dev/null")
    out["alsa_conf_dmix"] = sh("grep -n -A24 -B2 '^pcm\\.dmix' /usr/share/alsa/alsa.conf 2>/dev/null | head -60")
    out["alsa_conf_plug"] = sh("grep -n -A20 -B2 '^pcm\\.plug' /usr/share/alsa/alsa.conf 2>/dev/null | head -60")
    out["conf_d_files"] = sh("ls -1 /usr/share/alsa/alsa.conf.d/ 2>/dev/null | head -40")
    out["conf_d_grep"] = sh("grep -R -n -E 'dsnoop|ipc_key_add_uid|type[[:space:]]+plug' /usr/share/alsa/alsa.conf.d/ /etc/asound.conf 2>/dev/null | head -60")
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
