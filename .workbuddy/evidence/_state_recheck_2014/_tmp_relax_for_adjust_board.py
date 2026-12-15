"""现场请求"松一点微调"→ 受控卸力（robotctl robot relax），回读确认全舵机 torque=off。
只断关节力：不动 goal/offset/0x0B/HOME/intent/policy，不 init/不 enable。
relax 后 robotd 保持运行（control loop 在，但 torque off），用户可手掰微调姿态。
"""
import json, os, subprocess, sys
sys.path.insert(0, "/tmp")
import md_rezero_0x0b as core

LOG = {"kind": "relax_for_rezero", "date": "2026-12-14",
       "reason": "用户判定原固化站姿不对、扶稳后请求卸力重摆——松开 HOME 位上力关节供重新摆姿",
       "never": ["goal写", "offset写", "0x0B", "HOME置位", "intent", "policy load", "init", "enable", "寄存器写"]}


def sh(cmd, t=25):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return {"rc": p.returncode, "out": p.stdout.strip()[:1500], "err": p.stderr.strip()[:500]}
    except subprocess.TimeoutExpired:
        return {"rc": -99, "out": "TIMEOUT", "err": "exceeded %ss" % t}
    except Exception as e:
        return {"rc": -98, "out": "", "err": str(e)[:200]}


def torque_snapshot(tag, retry=2):
    """读 torque40；读不到重试 retry 次（沿用 md_torque_off_safe 的回读经验，避免瞬时串口干扰）。"""
    tq = {}
    for attempt in range(retry + 1):
        tty = core.Tty("/dev/ttyS2")
        try:
            for pid in core.IDS:
                if tq.get(pid) is not None:
                    continue
                t = core.query(tty, pid, core.REG_TORQUE, 1)
                if t:
                    tq[pid] = t[0]
        finally:
            tty.close()
        if all(tq.get(pid) is not None for pid in core.IDS):
            break
    LOG.setdefault("torque_snapshots", []).append({"tag": tag, "torque": tq, "attempts": attempt + 1})
    return tq


# 前置只读
LOG["boot_id"] = sh("cat /proc/sys/kernel/random/boot_id")["out"]
LOG["svc_robotd"] = sh("systemctl is-active robotd 2>&1")["out"]
LOG["sock"] = os.path.exists("/run/robotd.sock")
LOG["before"] = torque_snapshot("before_relax")

# 执行官方 relax --yes（--help 一手确认：relax 是回 limp 的唯一方式，机器人会瘫倒；
# 用户现场扶着微调正是此场景；不加 --yes 会被 CLI 安全确认门拦下，见前一次证据 rc=2）
relax = sh("sudo -n robotctl robot relax --yes 2>&1 || robotctl robot relax --yes 2>&1", t=30)
LOG["relax_cmd"] = relax

# 回读确认
import time
time.sleep(1)
LOG["after"] = torque_snapshot("after_relax")

tq = LOG["after"]
all_off = all(v == 0 for v in tq.values()) if all(v is not None for v in tq.values()) else False
any_unreadable = any(v is None for v in tq.values())
LOG["all_torque_off"] = all_off
LOG["any_unreadable"] = any_unreadable
LOG["verdict"] = "RELAX_ALL_OFF_OK" if (all_off and not any_unreadable and relax.get("rc") == 0) else "RELAX_NOT_CONFIRMED"
LOG["note"] = "torque off 后用户可手掰微调姿态；微调完回'摆好了'再重新走 guard 校验。全程未写 goal/offset/0x0B/HOME/intent。"

print(json.dumps(LOG, ensure_ascii=False))
