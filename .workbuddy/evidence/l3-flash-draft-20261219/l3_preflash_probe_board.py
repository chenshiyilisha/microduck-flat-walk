#!/usr/bin/env python3
"""板侧只读预检：L3 落板前确认 model 目录/原 worker 进程/surface-gate.json/dsnoop 设备。
只打印一行 JSON，不写任何文件、不动任何服务。"""
import json
import os
import subprocess


def sh(cmd, timeout=15):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return {"rc": r.returncode, "out": r.stdout.strip()[:1500], "err": r.stderr.strip()[:400]}
    except Exception as e:
        return {"error": "%s:%s" % (type(e).__name__, e)}


def line(label, cmd):
    return sh(cmd)


facts = {
    "tool": "l3_preflash_probe",
    "opt_kws": line("opt_kws", "ls -la /opt/robot/kws/ 2>&1 | head -40"),
    "model_dir": line("model_dir", "ls -la /opt/robot/kws/model/ 2>&1 | head -20"),
    "model_files": line("model_files", "find /opt/robot/kws/model -maxdepth 1 -type f -printf '%f %s\\n' 2>/dev/null | sort"),
    "worker_proc": line("worker_proc", "ps aux | grep -E 'md-kws-worker|arecord' | grep -v grep || echo NO_WORKER_PROC"),
    "surface_gate": line("surface_gate", "ls -la /etc/robot/kws/surface-gate.json 2>&1; test -r /etc/robot/kws/surface-gate.json && echo GATE_READABLE || echo GATE_MISSING"),
    "kws_units": line("kws_units", "systemctl list-unit-files 'kws*.service' --no-pager 2>&1 | grep -E 'kwsd|kws-worker|UNIT' || echo NO_KWS_UNITS"),
    "kwsd_user": line("kwsd_user", "id kwsd 2>&1 || echo NO_KWSD_USER"),
    "dsnoop": line("dsnoop", "arecord -L 2>/dev/null | grep -i dsnoop | head -5 || echo NO_DSNOOP"),
    "run_kwsd": line("run_kwsd", "ls -la /run/kwsd/ 2>&1 || echo NO_RUN_KWSD"),
    "uname": line("uname", "uname -a"),
}
print(json.dumps(facts, ensure_ascii=False))
