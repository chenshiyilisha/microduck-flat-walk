"""只读锁定验证：读 torque(40)/goal(42)/pos(56)/limit(48)，判断目标位是否已锁定。
locked 条件：15/15 torque==1 且每颗 |goal-pos|<=LOCK_TOL。纯只读零写。
"""
import json, os, subprocess, sys, time
sys.path.insert(0, "/tmp")
import md_rezero_0x0b as core

LOCK_TOL = 2
LOG = {"kind": "lock_verify_probe", "date": "2026-12-14", "lock_tol": LOCK_TOL,
       "never": ["任何寄存器写", "torque写", "goal写", "init", "enable", "relax"]}

def sh(cmd, t=15):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return p.stdout.strip()
    except Exception as e:
        return "ERR:" + str(e)[:100]

LOG["svc_robotd"] = sh("systemctl is-active robotd")
LOG["fuser_ttyS2"] = sh("fuser /dev/ttyS2 2>&1; echo RC=$?")

data = {pid: {"torque": None, "goal": None, "pos": None, "limit": None} for pid in core.IDS}
for rnd in range(4):
    tty = core.Tty("/dev/ttyS2")
    try:
        for pid in core.IDS:
            d = data[pid]
            if d["torque"] is None:
                t = core.query(tty, pid, core.REG_TORQUE, 1)
                if t: d["torque"] = t[0]
            if d["goal"] is None:
                g = core.query(tty, pid, core.REG_GOAL, 2)
                if g: d["goal"] = core.signed_mag(g[0], g[1])
            if d["pos"] is None:
                p = core.query(tty, pid, core.REG_POS, 2)
                if p: d["pos"] = core.signed_mag(p[0], p[1])
            if d["limit"] is None:
                lm = core.query(tty, pid, 48, 2)
                if lm: d["limit"] = lm[0] | (lm[1] << 8)
    finally:
        tty.close()
    if all(data[pid]["torque"] is not None and data[pid]["goal"] is not None and data[pid]["pos"] is not None for pid in core.IDS):
        break
    time.sleep(0.3)

rows = []
for pid in core.IDS:
    d = data[pid]
    diff = (d["goal"] - d["pos"]) if (d["goal"] is not None and d["pos"] is not None) else None
    rows.append({"id": pid, **d, "goal_minus_pos": diff})
LOG["joints"] = rows
LOG["all_readable"] = all(r["torque"] is not None and r["goal"] is not None and r["pos"] is not None for r in rows)
LOG["all_torque_on"] = all(r["torque"] == 1 for r in rows)
LOG["all_goal_aligned"] = all(isinstance(r["goal_minus_pos"], int) and abs(r["goal_minus_pos"]) <= LOCK_TOL for r in rows)
LOG["distinct_limits"] = sorted(set(r["limit"] for r in rows if r["limit"] is not None))
LOG["verdict"] = ("LOCKED" if (LOG["all_readable"] and LOG["all_torque_on"] and LOG["all_goal_aligned"])
                  else "NOT_LOCKED")
print(json.dumps(LOG, ensure_ascii=False))
