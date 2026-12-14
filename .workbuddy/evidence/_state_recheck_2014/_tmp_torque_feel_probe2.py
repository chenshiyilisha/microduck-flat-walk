"""只读探针 v2：带重试，只读 torque(40)+力矩限制(48-49)+pos(56)。确认 robotd active 下能否可靠读。纯只读零写。"""
import json, os, subprocess, sys, time
sys.path.insert(0, "/tmp")
import md_rezero_0x0b as core

LOG = {"kind": "torque_feel_probe2", "date": "2026-12-14", "retries": 4,
       "never": ["任何寄存器写", "torque写", "goal写", "offset写", "init", "enable", "relax"]}

def sh(cmd, t=20):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return {"rc": p.returncode, "out": p.stdout.strip()[:600], "err": p.stderr.strip()[:300]}
    except Exception as e:
        return {"rc": -98, "out": "", "err": str(e)[:200]}

LOG["svc_robotd"] = sh("systemctl is-active robotd 2>&1")["out"]
LOG["health_short"] = sh("robotctl health 2>&1 | grep -E 'battery|bus|imu|loop'")["out"]

def read_all_retry():
    """每轮对全 ID 读 torque/limit/pos；读到就记，缺的下一轮补，最多 4 轮。"""
    data = {pid: {"torque": None, "limit": None, "pos": None} for pid in core.IDS}
    seen = []
    for rnd in range(4):
        tty = core.Tty("/dev/ttyS2")
        try:
            for pid in core.IDS:
                d = data[pid]
                if d["torque"] is None:
                    t = core.query(tty, pid, core.REG_TORQUE, 1)
                    if t: d["torque"] = t[0]
                if d["limit"] is None:
                    lm = core.query(tty, pid, 48, 2)
                    if lm: d["limit"] = lm[0] | (lm[1] << 8)
                if d["pos"] is None:
                    p = core.query(tty, pid, core.REG_POS, 2)
                    if p: d["pos"] = core.signed_mag(p[0], p[1])
        finally:
            tty.close()
        seen.append({"round": rnd + 1,
                     "torque_got": sum(1 for pid in core.IDS if data[pid]["torque"] is not None),
                     "limit_got": sum(1 for pid in core.IDS if data[pid]["limit"] is not None),
                     "pos_got": sum(1 for pid in core.IDS if data[pid]["pos"] is not None)})
        if all(data[pid]["torque"] is not None and data[pid]["limit"] is not None for pid in core.IDS):
            break
        time.sleep(0.3)
    LOG["read_progress"] = seen
    LOG["joints"] = [{"id": pid, **data[pid]} for pid in core.IDS]
    return data

d = read_all_retry()
tq = [d[pid]["torque"] for pid in core.IDS]
lm = [d[pid]["limit"] for pid in core.IDS]
LOG["torque_readable"] = all(v is not None for v in tq)
LOG["all_torque_off"] = all(v == 0 for v in tq) if LOG["torque_readable"] else None
LOG["any_torque_on"] = any(v not in (0, None) for v in tq)
LOG["limit_readable"] = all(v is not None for v in lm)
LOG["distinct_limits"] = sorted(set(v for v in lm if v is not None))
LOG["note"] = "纯只读。torque25? 若仍大量 None 则证实 robotd active 下 ttyS2 单条读不可靠,需停服。"

print(json.dumps(LOG, ensure_ascii=False))
