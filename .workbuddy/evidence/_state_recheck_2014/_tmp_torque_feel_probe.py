"""只读探针：查当前 torque/goal/pos/reg48力矩限制/电压/姿态，供'稍微紧一点'方案判断。
纯只读：不写任何寄存器、不 init/enable/relax、不碰 offset/0x0B/HOME/intent。
"""
import json, os, subprocess, sys, time
sys.path.insert(0, "/tmp")
import md_rezero_0x0b as core

LOG = {"kind": "torque_feel_probe", "date": "2026-12-14",
       "reason": "用户现场请求'稍微紧一点,太松了不好调整'——只读探明当前状态与力矩寄存器现值",
       "never": ["任何寄存器写", "torque写", "goal写", "offset写", "0x0B", "HOME", "intent", "init", "enable", "relax"]}


def sh(cmd, t=20):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return {"rc": p.returncode, "out": p.stdout.strip()[:2000], "err": p.stderr.strip()[:400]}
    except subprocess.TimeoutExpired:
        return {"rc": -99, "out": "TIMEOUT", "err": "exceeded %ss" % t}
    except Exception as e:
        return {"rc": -98, "out": "", "err": str(e)[:200]}


LOG["boot_id"] = sh("cat /proc/sys/kernel/random/boot_id")["out"]
LOG["svc_robotd"] = sh("systemctl is-active robotd 2>&1")["out"]
LOG["sock"] = os.path.exists("/run/robotd.sock")
LOG["health"] = sh("robotctl health 2>&1")

# 幽灵负对照
tty = core.Tty("/dev/ttyS2")
neg_answered = False
try:
    neg = tty.xfer(core.frame(99, core.PING), 6)
    neg_answered = b"\xff\xff\x63" in neg
    LOG["negative_control_ghost99_answered"] = neg_answered
    LOG["negative_control"] = "FAIL" if neg_answered else "PASS"
    rows = []
    for pid in core.IDS:
        t = core.query(tty, pid, core.REG_TORQUE, 1)
        g = core.query(tty, pid, core.REG_GOAL, 2)
        p = core.query(tty, pid, core.REG_POS, 2)
        lim_pd = core.query(tty, pid, 48, 4)   # reg48-51: 力矩限制(2B)+P+D
        rows.append({
            "id": pid,
            "torque": t[0] if t else None,
            "goal": core.signed_mag(g[0], g[1]) if g else None,
            "pos": core.signed_mag(p[0], p[1]) if p else None,
            "goal_minus_pos": (core.signed_mag(g[0], g[1]) - core.signed_mag(p[0], p[1])) if (g and p) else None,
            "limit_raw": list(lim_pd) if lim_pd else None,
            "torque_limit": (lim_pd[0] | (lim_pd[1] << 8)) if lim_pd and len(lim_pd) >= 2 else None,
            "kp": lim_pd[2] if lim_pd and len(lim_pd) >= 3 else None,
            "kd": lim_pd[3] if lim_pd and len(lim_pd) >= 4 else None,
        })
    LOG["joints"] = rows
finally:
    tty.close()

tq = [r["torque"] for r in LOG.get("joints", [])]
LOG["all_torque_off"] = all(v == 0 for v in tq) if all(v is not None for v in tq) else None
LOG["any_torque_on"] = any(v not in (0, None) for v in tq)
LOG["note"] = "纯只读。力矩限制现值=reg48低字节|reg49高字节<<8；1000=V167满力矩默认。"

print(json.dumps(LOG, ensure_ascii=False))
