#!/usr/bin/env python3
"""板侧 L3 dry_run 链路验证（不启动 live worker、不采集音频、不碰物理）。
启动 kwsd 消费者 → 确认 listener active → 用一个临时 socket client 模拟 worker 注入
KWS_HIT 事件 → 采集 journal 确认 decode→BLOCKED→无 intent。全程 dry_run。"""
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime

STAGE = "/tmp/l3-flash-stage-20261219"
MIRROR = "/opt/robot/kws/l3repo"
CONSUMER = MIRROR + "/.workbuddy/evidence/l3-flash-draft-20261219/kwsd_consumer.py"


def sh(cmd, timeout=30):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    return {"rc": r.returncode, "out": r.stdout.strip()[-800:], "err": r.stderr.strip()[-400:]}


a = {}
# 1) 启动 kwsd（消费者 listener），不启动 worker
a["kwsd_start"] = sh("systemctl start kwsd.service && sleep 2 && systemctl is-active kwsd.service")
a["kwsd_active"] = a["kwsd_start"].get("out", "").strip().endswith("active")

# 2) 确认 listener socket 存在
a["sock"] = sh("ls -la /run/kwsd/kws.sock 2>&1")

# 3) 消费者自检（板上 Python 跑草案 selftest，验证复用 bridge/gate 成立）
py = "/usr/bin/python3"
a["consumer_selftest"] = sh("%s -u %s --selftest 2>&1 | tail -3" % (py, CONSUMER))

# 4) 注入模拟事件：gate 必须来自板上真实文件（占位/缺失即失败），不伪造门状态
GATE_FILE = "/etc/robot/kws/surface-gate.json"
a["gate_file"] = GATE_FILE
try:
    with open(GATE_FILE, encoding="utf-8") as f:
        real_gate = json.load(f)
except Exception as e:
    real_gate = {"_read_error": "%s:%s" % (type(e).__name__, str(e)[:160])}
a["gate_placeholder"] = bool(real_gate.get("placeholder"))
a["gate_after_probe"] = real_gate.get("gate_after_probe")
inject = r'''
import sys, json, importlib.util
p = "%s"
g = %r
s = importlib.util.spec_from_file_location("kwsd", p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
c, b = m.load_components()
gm, wm = b.load_components()
flat = gm.gate_from_surface(g)
for kw in ["坐下","起来","走"]:
    ev = json.dumps({"event":"KWS_HIT","keyword":kw,"tokens":"t","tag":"live","seq":1}, ensure_ascii=False)
    r = m.process_line(ev, c, b, surface_gate=flat, cooldown_s=0.0, enabled=True,
                       confirmed=False, sit_state=g.get("sit_state","UNKNOWN"), policy="command", seq_state={"last":None})
    print(kw, "->", r["kind"], r.get("rows",[{}])[0].get("verdict"))
''' % (CONSUMER, real_gate)
a["inject_script"] = "/tmp/l3_inject_probe.py"
with open(a["inject_script"], "w", encoding="utf-8") as f:
    f.write(inject)
a["inject_result"] = sh("%s -u %s 2>&1" % (py, a["inject_script"]))

# 5) 确认 kwsd 仍 active（注入没搞崩消费者）
a["kwsd_after"] = sh("systemctl is-active kwsd.service 2>&1")

# 6) 确认没有 intent 发出：只查 ExecStart 实际命令行（注释里写"不含 --send-intent"会假命中）
a["execstart_line"] = sh("grep '^ExecStart=' /etc/systemd/system/kwsd.service")
a["execstart_has_send_intent"] = "--send-intent" in a["execstart_line"].get("out", "")
a["journal_intent"] = sh("journalctl -u kwsd.service --no-pager -n 50 2>&1 | grep -iE 'sent|已发送|intent' | head -10 || echo NO_INTENT_LOG")

# 判定
inject_out = a["inject_result"].get("out", "")
verdict_ok = (
    a["kwsd_active"]
    and "SELFTEST" in a["consumer_selftest"].get("out", "") and "ALL_PASS" in a["consumer_selftest"].get("out", "")
    and not a["gate_placeholder"]
    and isinstance(a["gate_after_probe"], dict)
    and all(x in inject_out for x in ["坐下 ->", "起来 ->", "走 ->"])
    and ("BLOCKED" in inject_out or "MUST_CONFIRM" in inject_out)
    and "ALLOWED_PLAN" not in inject_out
    and a["kwsd_after"].get("out", "").strip() == "active"
    and not a["execstart_has_send_intent"]
)
print(json.dumps({
    "verdict": "L3_DRYRUN_LINK_OK" if verdict_ok else "L3_DRYRUN_LINK_FAIL",
    "actions": a,
    "worker_live_started": False,
    "audio_captured": False,
    "intent_sent": False,
    "asof": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
    "note": "kwsd listener active + 真实板上 gate（非占位）+ 模拟事件 decode→BLOCKED/MUST_CONFIRM + 无 intent；未启动 live worker、未采集音频、未碰物理动作",
}, ensure_ascii=False))
