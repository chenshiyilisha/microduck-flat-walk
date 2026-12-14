"""现场请求'把当前摆好的位置固定' → 上力锁定（torque on + goal 对准 + 漂移回滚）。
与 md_torque_on_verify.py 区别：姿态门不是 fold 专用，而是"锁定当前位"——
不校验具体姿态值，只要求 torque off + 每颗 goal 已对准当前 pos（goal-align 刚做完）。
安全链（全过才写 torque=1，任一不过零写中止）：
  1) service gate: robotd inactive + ttyS2 free
  2) torque gate: 15 颗全部 torque=0
  3) goal gate: 每颗 |goal-pos| <= goal_tol(2) —— goal 已对准当前物理位
  4) 写 torque=1 后立即回读：torque 全 1 + pos 不漂移(drift_tol=6)
     漂移/未确认 → 自动回滚卸力(reg40=0)，verdict=*_ROLLED_BACK
刻意不做：不写 goal/offset/intent/0x0B、不改力矩限制 reg48、不 init/enable/policy。
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.environ.get("MD_CORE_DIR", HERE))
import md_rezero_0x0b as core

GOAL_TOL = 2      # goal-align 写的是精确当前位，容差仅 2 raw
DRIFT_TOL = 6     # 上力瞬间不应拉动；6 raw ≈ 0.05° 量级，留串口抖动余量


def decide(core, tty, cfg=None):
    cfg = cfg or {"goal_tol": GOAL_TOL, "drift_tol": DRIFT_TOL}
    ids = list(core.IDS)
    out = {"kind": "lock_pose_torque_on", "verdict": "ABORT_UNKNOWN",
           "cfg": cfg, "gates": {}, "writes": [], "rollback": []}
    g = out["gates"]

    # 幽灵负对照（任何写之前）
    neg = tty.xfer(core.frame(99, core.PING), 6)
    neg_ok = b"\xff\xff\x63" not in neg
    g["negative_control"] = neg_ok
    out["negative_control_detail"] = {"probe": "PING_ID99", "answered": not neg_ok,
                                       "reply_hex": neg.hex() if isinstance(neg, (bytes, bytearray)) else str(neg)}
    if not neg_ok:
        out["verdict"] = "ABORT_NEGATIVE_CONTROL"
        return out

    before = core.snapshot(tty)
    out["before"] = before
    present = all(isinstance(before.get(p, {}).get("pos"), int) for p in ids)
    g["all_readable"] = present
    if not present:
        out["verdict"] = "ABORT_UNREADABLE"
        return out

    # torque gate
    tqs = {p: before.get(p, {}).get("torque") for p in ids}
    g["torque_off"] = all(tqs[p] == 0 for p in ids)
    out["torque_before"] = tqs
    if not g["torque_off"]:
        out["verdict"] = "ABORT_TORQUE_NOT_OFF"
        out["torque_on_ids"] = [p for p in ids if tqs[p] != 0]
        return out

    # goal gate：goal 必须对准当前物理位
    goal_bad = []
    goals = {}
    for p in ids:
        raw = core.query(tty, p, core.REG_GOAL, 2)
        goal = core.signed_mag(raw[0], raw[1]) if raw else None
        goals[p] = goal
        pos = before[p]["pos"]
        if goal is None or abs(goal - pos) > cfg["goal_tol"]:
            goal_bad.append({"id": p, "goal": goal, "pos": pos})
    g["goal_aligned"] = (len(goal_bad) == 0)
    out["goals"] = goals
    out["goal_bad"] = goal_bad
    if not g["goal_aligned"]:
        out["verdict"] = "ABORT_GOAL_MISALIGN"
        return out

    # ---- 全门通过：上力 ----
    for p in ids:
        core.write_u8(tty, p, core.REG_TORQUE, 1)
        out["writes"].append([p, 1])

    after = core.snapshot(tty)
    out["after"] = after
    g["after_torque_on"] = all(after.get(p, {}).get("torque") == 1 for p in ids)
    drift = []
    for p in ids:
        p0 = before[p]["pos"]
        p1 = after.get(p, {}).get("pos")
        if not isinstance(p1, int) or abs(p1 - p0) > cfg["drift_tol"]:
            drift.append({"id": p, "before": p0, "after": p1})
    g["no_drift"] = (len(drift) == 0)
    out["drift"] = drift

    if not (g["after_torque_on"] and g["no_drift"]):
        for p in ids:
            core.write_u8(tty, p, core.REG_TORQUE, 0)
            out["rollback"].append([p, 0])
        out["verdict"] = ("LOCK_DRIFT_ROLLED_BACK" if not g["no_drift"]
                          else "LOCK_NOT_CONFIRMED_ROLLED_BACK")
        return out

    out["verdict"] = "LOCK_STABLE"
    return out


def _service_status():
    import subprocess
    def sh(c):
        try:
            return subprocess.run(c, shell=True, capture_output=True, text=True,
                                  timeout=10).stdout.strip()
        except Exception:
            return ""
    active = sh("systemctl is-active robotd")
    fuser = sh("fuser /dev/ttyS2 2>/dev/null; echo RC=$?")
    return (active == "inactive"), fuser.endswith("RC=1"), {"robotd": active, "fuser": fuser}


def board_main():
    out = {"kind": "lock_pose_torque_on_board", "port": "/dev/ttyS2"}
    inactive, free, detail = _service_status()
    out["service"] = detail
    if not (inactive and free):
        out["verdict"] = "ABORT_SERVICE_GATE"
        out["reason"] = detail
        print(json.dumps(out, ensure_ascii=False))
        return
    tty = core.Tty("/dev/ttyS2")
    try:
        rep = decide(core, tty)
        out.update(rep)
    finally:
        try:
            tty.close()
        except Exception:
            pass
    print(json.dumps(out, ensure_ascii=False))


def selfcheck():
    """本地假件自检：正常链 + 负对照 + 边界，改坏必红。"""
    class FakeCore:
        IDS = list(core.IDS)
        REG_GOAL = core.REG_GOAL
        REG_TORQUE = core.REG_TORQUE
        PING = core.PING
        signed_mag = staticmethod(core.signed_mag)
        frame = staticmethod(core.frame)
        def __init__(self, *, goals_ok=True, torque_off=True, unreadable=None,
                     drift=False, ghost=False, goal_off_by=None):
            self.state = {}
            for p in self.IDS:
                pos = 2000 + p
                goal = pos if goals_ok else (pos - 100)
                if goal_off_by is not None and p == self.IDS[0]:
                    goal = pos + goal_off_by
                if unreadable == p:
                    pos = None
                self.state[p] = {"pos": pos, "goal": goal,
                                  "torque": 0 if torque_off else 1}
            self.drift = drift
            self.ghost = ghost
            self.torque_writes = []
        def snapshot(self, tty):
            return {p: {"pos": v["pos"], "torque": v["torque"]}
                    for p, v in self.state.items()}
        def query(self, tty, pid, addr, count):
            v = self.state.get(pid)
            if not v or v["pos"] is None:
                return None
            if addr == self.REG_GOAL:
                g = v["goal"]
                return (core.encode_mag_full(g) & 0xFF, core.encode_mag_full(g) >> 8)
            return None
        def write_u8(self, tty, pid, addr, value):
            self.torque_writes.append((pid, addr, value))
            if addr == self.REG_TORQUE:
                self.state[pid]["torque"] = value
                if value == 1 and self.drift and pid == self.IDS[0]:
                    self.state[pid]["pos"] -= 50
        def xfer(self, tx, expect=6, timeout=0.06):
            if self.ghost and len(tx) >= 3 and tx[2] == 99:
                return b"\xff\xff\x63\x02\x00\x9a"
            return b""

    checks = []
    def ck(n, c): checks.append((n, bool(c)))

    ft = FakeCore()
    r = decide(ft, ft)
    ck("happy_locked", r["verdict"] == "LOCK_STABLE" and
       all(v == 1 for _, _, v in ft.torque_writes))
    ft2 = FakeCore(goals_ok=False)
    r2 = decide(ft2, ft2)
    ck("goal_misalign_zero_write", r2["verdict"] == "ABORT_GOAL_MISALIGN" and ft2.torque_writes == [])
    ft3 = FakeCore(torque_off=False)
    r3 = decide(ft3, ft3)
    ck("torque_not_off_zero_write", r3["verdict"] == "ABORT_TORQUE_NOT_OFF" and ft3.torque_writes == [])
    ft4 = FakeCore(ghost=True)
    r4 = decide(ft4, ft4)
    ck("ghost_zero_write", r4["verdict"] == "ABORT_NEGATIVE_CONTROL" and ft4.torque_writes == [])
    ft5 = FakeCore(unreadable=core.IDS[0])
    r5 = decide(ft5, ft5)
    ck("unreadable_abort", r5["verdict"] == "ABORT_UNREADABLE" and ft5.torque_writes == [])
    ft6 = FakeCore(drift=True)
    r6 = decide(ft6, ft6)
    ck("drift_rollback", "ROLLED_BACK" in r6["verdict"] and
       all(v == 0 for _, _, v in ft6.torque_writes[-len(core.IDS):]))
    # 边界：goal 偏差 == goal_tol 应通过，> 应拒
    ft7 = FakeCore(goal_off_by=GOAL_TOL)
    r7 = decide(ft7, ft7)
    ck("goal_tol_boundary_pass", r7["verdict"] == "LOCK_STABLE")

    failed = [n for n, ok in checks if not ok]
    for n, ok in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", n))
    print("SELFCHECK %d/%d %s" % (len(checks) - len(failed), len(checks),
                                  "ALL_PASS" if not failed else "FAIL=" + ",".join(failed)))
    return 0 if not failed else 2


if __name__ == "__main__":
    if "--selfcheck" in sys.argv:
        sys.exit(selfcheck())
    # board main: 复用 md_torque_on_verify 的 service gate 判定
    out = {"kind": "lock_pose_torque_on_board", "port": "/dev/ttyS2"}
    inactive, free, detail = _service_status()
    out["service"] = detail
    if not (inactive and free):
        out["verdict"] = "ABORT_SERVICE_GATE"
        out["reason"] = detail
        print(json.dumps(out, ensure_ascii=False))
        raise SystemExit(0)
    tty = core.Tty("/dev/ttyS2")
    try:
        out.update(decide(core, tty))
    finally:
        try:
            tty.close()
        except Exception:
            pass
    print(json.dumps(out, ensure_ascii=False))
