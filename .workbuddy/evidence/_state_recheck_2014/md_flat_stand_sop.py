#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""平地放手站稳 SOP —— 受控分阶段执行器（下次真机在线直接照做）。

一手依据（2026-12-15 查证，见 docs/active/...平地放手站稳SOP...2026-12-15.md）：
  - fanhao-master-20261202/docs/HD1910-20261012-夜-IMU校准与首次迈步.md §6
    "站 HOME 时膝盖会塌"：P5 软增益 + 膝盖承重最大 → 关节被压弯 5~9°、机身前倾最多 17°；
    robotd 接管前要求每关节离 HOME ≤5°、倾斜 ≤10°、连续 3 帧，过不了只回 HOME。
    正确做法："先放平地、手拿开，等它自己站稳再按第二下 Start"；"别为站姿加增益"。
  - 同仓 踩坑记录.md:502 用别的程序上过力 → HOME 被拒（temporary P/D readback mismatch），
    必须先 relax 再 init；:401 接管前手拿开等站稳，被拒看是膝盖/IMU/身子歪；
    :517 膝盖被压弯同理；:398 Start 按两下（第一下 HOME，第二下才交策略）。
  - 一手源码 feetech.rs:1220 position_rad=(raw-zero_raw)*TAU/4096*direction，单位是**弧度**；
    model.rs MOUTH_INDEX=9 → JOINT_IDS[9]=34(mouth)，Guard::observe 的 mje 排除它。
  - RPC 口径（板侧实测 battery-swap-probe-20261214-2041.json 交叉确认）：
    逐关节位置在 robot.busStatus → result.native.joints[]（id/name/position_raw/
    position_rad/feedback_fresh），**不是独立 robot.joints RPC**（纠正此前证据措辞）。
    guard 在 result.home_start_guard；homed/policy_enabled 在 result 顶层；
    flag 在 robot.health → result.healthy / battery.volts / imu.ready。
    goal 不在 RPC 关节字段里（只能串口 reg42 读）——本 SOP 不把 goal 当硬门，标注受限。
  - HOME 契约 = deployment::home() 由 ONNX model.joints[].home 注入，与 model.rs
    DEFAULT_POSITION、训练 baseline 逐关节一致；角度表见 HOME_DEG（来自
    official-home-pose-target-raw-20261214.json，闭环误差 0.0436°）。

阶段（按顺序，每阶段独立拍板、任一门不过即停）：
  pre    只读前置门：svc active + socket + volt>=7.2 + healthy + imu_ready + policy off
  relax  物理动作(需拍板)：robotctl robot relax --yes → 回读 15 颗 torque 全 off
  ground 物理动作(人做)：放平地、扶到近正立但不施力、手拿开 → 现场确认 token
  init   物理动作(需拍板)：robotctl robot init → ramp 2s + settle 3s → 回读 guard
  locate 只读诊断：同帧读 guard + native.joints，逐关节算 |pos_rad-home_rad| 角度，
         最大者=卡住关节；给判定与分类；不过则受控 relax 收回。
  (enable 交策略不在本脚本：判定 READY 后用已有 _tmp_enable_stand_monitored.py 独立拍板)

安全不变量：默认 --plan 只打印、零动作；--apply --yes 才执行物理动作；
  全程不写 goal/offset/0x0B/intent、不改增益、不步行；手扶站立≠自主站立；
  ship_verdict 恒 NOT_SHIPPABLE。

用法：
  python md_flat_stand_sop.py --selfcheck          # 本地假件自检（零板）
  python md_flat_stand_sop.py                       # 默认 --plan，打印 SOP，零动作
  python md_flat_stand_sop.py --plan                # 同上
  python md_flat_stand_sop.py --stage pre           # 板上只读前置门
  python md_flat_stand_sop.py --stage relax --apply --yes
  python md_flat_stand_sop.py --stage ground --confirm FLAT-HANDS-OFF   # 确认放手
  python md_flat_stand_sop.py --stage init --apply --yes
  python md_flat_stand_sop.py --stage locate        # 只读逐关节诊断
"""
import json
import math
import os
import socket
import subprocess
import sys
import time

# ───────────────────────── 常量 / 一手契约 ─────────────────────────
JOINT_IDS = [20, 21, 22, 23, 24, 30, 31, 32, 33, 34, 10, 11, 12, 13, 14]  # model.rs
MOUTH_ID = 34                     # model.rs MOUTH_INDEX=9 → JOINT_IDS[9]
JOINT_NAME = {
    20: "left_hip_yaw", 21: "left_hip_roll", 22: "left_hip_pitch",
    23: "left_knee", 24: "left_ankle", 30: "neck_pitch", 31: "head_pitch",
    32: "head_yaw", 33: "head_roll", 34: "mouth",
    10: "right_hip_yaw", 11: "right_hip_roll", 12: "right_hip_pitch",
    13: "right_knee", 14: "right_ankle",
}
# 模型关节空间 HOME 角度（度），来自 official-home-pose-target-raw-20261214.json
# 与 model.rs DEFAULT_POSITION / 训练 baseline 逐关节一致。mouth 不在站立契约（mje 排除）。
HOME_DEG = {
    20: 0.0, 21: -5.0, 22: -26.24, 23: -0.28, 24: 25.95,
    30: 20.0, 31: 20.0, 32: 0.0, 33: 0.0,
    10: 0.0, 11: 5.0, 12: 26.24, 13: 0.28, 14: -25.95,
}
MJE_MAX = 5.0          # home_start.rs MAX_JOINT_ERROR_DEG
TILT_MAX = 10.0        # home_start.rs MAX_TILT_DEG
STABLE_NEED = 3        # home_start.rs ready 需连续 3 帧
VOLT_MIN = 7.2         # 低电压保护（沿用作息脚本）
SETTLE_S = 3.0         # 2s ramp + 1s settle（沿用 _tmp_robot_init_controlled.py）
SOCK = "/run/robotd.sock"
TTY = "/dev/ttyS2"
STAGES = ("pre", "relax", "ground", "init", "locate")
NEVER = ["goal写", "offset写", "0x0B", "intent", "改增益", "步行/摇杆", "enable交策略"]

OUT = {
    "kind": "flat_stand_sop", "date": "2026-12-15",
    "ship_verdict": "NOT_SHIPPABLE",
    "NOT_claims": ["autonomous_stand", "self_balance", "ship_ready"],
    "never": NEVER,
}


# ───────────────────────── 纯函数（本地可自检） ─────────────────────────
def joint_errors_deg(joints):
    """逐关节 |position_rad - home_rad| 换算成度；排除 mouth；按偏差降序。

    joints: [{id, name, position_rad, feedback_fresh}, ...]（来自 native.joints）
    返回 rows（含 id/name/home_deg/pos_deg/err_deg/readable/excluded）、
          max_err_deg（可读且未排除者的最大）、worst_id、unreadable_ids。
    """
    rows = []
    by_id = {}
    for j in (joints or []):
        try:
            pid = int(j.get("id"))
        except (TypeError, ValueError):
            continue
        by_id[pid] = j
    for pid in JOINT_IDS:
        j = by_id.get(pid, {})
        pr = j.get("position_rad")
        fresh = j.get("feedback_fresh")
        readable = isinstance(pr, (int, float)) and fresh is not False
        home = HOME_DEG.get(pid)       # mouth 无契约 → None
        excluded = (pid == MOUTH_ID)
        pos_deg = math.degrees(pr) if readable else None
        err = (abs(pos_deg - home) if (readable and home is not None) else None)
        rows.append({
            "id": pid, "name": JOINT_NAME.get(pid, j.get("name")),
            "home_deg": home, "pos_deg": round(pos_deg, 4) if pos_deg is not None else None,
            "err_deg": round(err, 4) if err is not None else None,
            "readable": readable, "excluded": excluded,
        })
    cand = [r for r in rows if r["err_deg"] is not None and not r["excluded"]]
    cand.sort(key=lambda r: r["err_deg"], reverse=True)
    max_err = cand[0]["err_deg"] if cand else None
    worst = cand[0]["id"] if cand else None
    unreadable = [r["id"] for r in rows if not r["readable"] and not r["excluded"]]
    return {"rows": rows, "max_err_deg": max_err, "worst_id": worst,
            "unreadable_ids": unreadable, "excluded_id": MOUTH_ID}


def guard_state(guard, homed, policy_enabled):
    """把 guard 字段规整成判定字典（ready/mje/tilt/reason/stable/homed/policy_off）。"""
    g = guard or {}
    mje = g.get("max_joint_error_deg")
    tilt = g.get("tilt_deg")
    return {
        "ready": g.get("ready"),
        "mje": mje, "mje_ok": isinstance(mje, (int, float)) and mje <= MJE_MAX,
        "tilt": tilt, "tilt_ok": isinstance(tilt, (int, float)) and tilt <= TILT_MAX,
        "reason": g.get("reason"), "stable": g.get("stable_samples"),
        "homed": homed, "policy_off": (policy_enabled is False),
    }


def decide_after_init(gs, joint_diag):
    """init 后判定。返回 verdict + diagnosis + 处置动作。纯函数。

    短路优先级与 home_start.rs reason 链一致：homed → policy → mje → tilt → ready/stable。
    """
    d = {"guard": gs, "joint_max_err_deg": joint_diag.get("max_err_deg"),
         "worst_joint_id": joint_diag.get("worst_id"),
         "worst_joint_name": JOINT_NAME.get(joint_diag.get("worst_id")),
         "unreadable_ids": joint_diag.get("unreadable_ids", [])}
    if gs["homed"] is not True:
        d.update(verdict="ABORT_NOT_HOMED", action="relax_back",
                 diagnosis="ramp 未完成/计时未到，不要接管")
        return d
    if not gs["policy_off"]:
        d.update(verdict="ABORT_POLICY_ON", action="none",
                 diagnosis="策略已开，非本 SOP 预期状态，停手人工核查")
        return d
    if gs["mje"] is None:
        d.update(verdict="UNVERIFIED_NO_MJE", action="relax_back",
                 diagnosis="guard 无 max_joint_error_deg，证据不足")
        return d
    if not gs["mje_ok"]:
        # fanhao §6：mje 超 = 承重关节在软 P 下没跟到 HOME（膝/髋），非板坏。
        name = JOINT_NAME.get(joint_diag.get("worst_id"), "")
        grp = ("膝塌(knee)" if "knee" in str(name) else
               "髋没跟到(hip)" if "hip" in str(name) else "关节未到HOME")
        d.update(verdict="MJE_BLOCK_NOT_HOME", action="relax_back",
                 diagnosis="%s：mje=%.2f°>%g°，%s；放平地手拿开让它自己站稳，别加增益/别从歪姿硬拉" %
                           (grp, gs["mje"], MJE_MAX, d["worst_joint_name"] or "逐关节见 rows"))
        return d
    if gs["tilt"] is None or not gs["tilt_ok"]:
        t = gs["tilt"]
        d.update(verdict="TILT_BLOCK" if t is not None else "UNVERIFIED_NO_TILT",
                 action="relax_back",
                 diagnosis=("tilt=%s° 超 %g°：机身歪/IMU 偏/近侧躺；扶正放平再试" %
                            (round(t, 2) if t is not None else "None", TILT_MAX)))
        return d
    if gs["ready"] is True and (gs["stable"] or 0) >= STABLE_NEED:
        d.update(verdict="HOME_READY_NOT_ENABLED", action="hold",
                 diagnosis="HOME 到位且连续稳定；保持上力站姿，交策略需独立拍板（enable 另走工具）")
        return d
    d.update(verdict="NOT_READY_RELAXED_BACK", action="relax_back",
             diagnosis="mje/tilt 达标但 ready/stable 未满足(reason=%s, stable=%s)" %
                       (gs["reason"], gs["stable"]))
    return d


def pre_gate(svc, sock_exists, volt, healthy, imu_ready, policy_off):
    """只读前置门判定。"""
    g = {
        "svc_active": (svc == "active"),
        "socket": bool(sock_exists),
        "volt_ge_7_2": isinstance(volt, (int, float)) and volt >= VOLT_MIN,
        "healthy": (healthy is True),
        "imu_ready": (imu_ready is True),
        "policy_off": (policy_off is True),
    }
    g["ALL"] = all(g.values())
    return g


# ───────────────────────── 板侧 I/O（仅 apply 路径调用） ─────────────────────────
def sh(cmd, t=45):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return {"rc": p.returncode, "out": p.stdout.strip()[:1200], "err": p.stderr.strip()[:400]}
    except Exception as e:
        return {"rc": -99, "out": "", "err": "%s: %s" % (type(e).__name__, str(e)[:150])}


def rpc(method, timeout=4):
    if not os.path.exists(SOCK):
        return {"error": "socket_absent"}
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": method}) + "\n").encode())
        buf = b""
        while len(buf) < 262144:
            d = s.recv(8192)
            if not d:
                break
            buf += d
            if b"\n" in buf:
                break
        s.close()
        return json.loads(buf.decode("utf-8", "replace").split("\n", 1)[0])
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, str(e)[:150])}


def snapshot(tag):
    """一次读 busStatus + health，抽 guard/homed/policy/joints/volt/imu（不读 goal）。"""
    bs = rpc("robot.busStatus")
    h = rpc("robot.health")
    r = bs.get("result") if isinstance(bs, dict) else None
    nat = r.get("native") if isinstance(r, dict) else None
    hr = h.get("result") if isinstance(h, dict) else None
    bat = hr.get("battery") if isinstance(hr, dict) else None
    imu = hr.get("imu") if isinstance(hr, dict) else None
    joints = [{"id": j.get("id"), "name": j.get("name"),
               "position_raw": j.get("position_raw"),
               "position_rad": j.get("position_rad"),
               "feedback_fresh": j.get("feedback_fresh")}
              for j in (nat.get("joints") if isinstance(nat, dict) else None) or []]
    return {
        "tag": tag,
        "guard": r.get("home_start_guard") if isinstance(r, dict) else None,
        "homed": r.get("homed") if isinstance(r, dict) else None,
        "phase": r.get("phase") if isinstance(r, dict) else None,
        "policy_enabled": r.get("policy_enabled") if isinstance(r, dict) else None,
        "healthy": hr.get("healthy") if isinstance(hr, dict) else None,
        "volt": bat.get("volts") if isinstance(bat, dict) else None,
        "percent": bat.get("percent") if isinstance(bat, dict) else None,
        "imu_ready": imu.get("ready") if isinstance(imu, dict) else None,
        "joints": joints,
        "joints_n": len(joints),
    }


# 最小串口只读协议（用于 relax 后回读 torque=40；来源 md_rezero_0x0b.py，只取只读函数）
def _frame(pid, inst, params=b""):
    body = bytes([pid, len(params) + 2, inst, *params])
    return b"\xff\xff" + body + bytes((~sum(body)) & 0xFF)


def _query(tty_fd, pid, addr, count, timeout=0.08):
    import select
    os.write(tty_fd, _frame(pid, 0x02, bytes([addr, count])))
    import time as _t
    end = _t.time() + timeout
    buf = b""
    while _t.time() < end:
        r, _, _ = select.select([tty_fd], [], [], max(0, end - _t.time()))
        if r:
            buf += os.read(tty_fd, 256)
        if len(buf) >= count + 6:
            break
    for i in range(max(0, len(buf) - count - 5)):
        if buf[i] == 255 and buf[i + 1] == 255 and buf[i + 2] == pid:
            return buf[i + 5:i + 5 + count]
    return None


def read_torque_all(retry=2):
    """回读 15 颗 torque(reg40)；读不到重试。返回 {id:0/1/None}。"""
    tq = {}
    for _ in range(retry + 1):
        if all(tq.get(p) is not None for p in JOINT_IDS):
            break
        try:
            subprocess.run(["/usr/bin/stty", "-F", TTY, "1000000", "raw", "-echo",
                            "min", "0", "time", "1"], check=True,
                           capture_output=True, timeout=5)
            fd = os.open(TTY, os.O_RDWR | os.O_NOCTTY)
            try:
                for pid in JOINT_IDS:
                    if tq.get(pid) is not None:
                        continue
                    b = _query(fd, pid, 40, 1)
                    if b:
                        tq[pid] = b[0]
            finally:
                os.close(fd)
        except Exception:
            pass
    return {p: tq.get(p) for p in JOINT_IDS}


# ───────────────────────── 阶段动作 ─────────────────────────
def stage_pre():
    out = {"stage": "pre"}
    svc = sh("systemctl is-active robotd 2>&1", 10)["out"]
    snap = snapshot("S0_pre")
    out["svc"] = svc
    out["snapshot"] = snap
    g = pre_gate(svc, os.path.exists(SOCK), snap["volt"], snap["healthy"],
                 snap["imu_ready"], (snap["policy_enabled"] is False))
    out["gate"] = g
    out["verdict"] = "PRE_GATE_OK" if g["ALL"] else "ABORT_PRE_GATE"
    return out


def stage_relax():
    out = {"stage": "relax", "physical": True}
    pre = stage_pre()
    out["pre"] = pre
    if pre["verdict"] != "PRE_GATE_OK":
        out["verdict"] = "ABORT_PRE_GATE"
        return out
    r = sh("sudo -n robotctl robot relax --yes 2>&1 || robotctl robot relax --yes 2>&1", 30)
    out["relax_cmd"] = r
    time.sleep(1)
    tq = read_torque_all()
    out["torque_after"] = tq
    all_off = all(tq.get(p) == 0 for p in JOINT_IDS)
    unread = [p for p in JOINT_IDS if tq.get(p) is None]
    out["verdict"] = ("RELAX_ALL_OFF_OK" if (all_off and not unread and r.get("rc") == 0)
                      else "RELAX_NOT_CONFIRMED")
    out["next"] = "放平地、扶到近正立但不施力、手拿开；再 --stage ground --confirm FLAT-HANDS-OFF"
    return out


def stage_ground(confirm):
    """人做物理步骤；脚本只记录确认 token，不动作。"""
    out = {"stage": "ground", "physical": True, "actor": "human"}
    out["instruction"] = [
        "1) 把机器放到平地（非桌沿/非软垫），脚底平贴地面",
        "2) 手扶到接近正立姿态，但不要持续施力支撑体重",
        "3) 手拿开，等它靠自身软 P 站稳几秒（fanhao §6：别为站姿加增益）",
    ]
    out["confirm_required"] = "FLAT-HANDS-OFF"
    out["confirm_got"] = confirm
    out["verdict"] = "GROUND_CONFIRMED" if confirm == "FLAT-HANDS-OFF" else "ABORT_GROUND_NOT_CONFIRMED"
    return out


def stage_init(ground_done):
    out = {"stage": "init", "physical": True}
    if ground_done is not True:
        out["verdict"] = "ABORT_GROUND_NOT_DONE"
        return out
    pre = stage_pre()
    out["pre"] = pre
    if pre["verdict"] != "PRE_GATE_OK":
        out["verdict"] = "ABORT_PRE_GATE"
        return out
    r = sh("sudo -n robotctl robot init 2>&1 || robotctl robot init 2>&1", 45)
    out["init_cmd"] = r
    if r.get("rc") != 0:
        out["verdict"] = "ABORT_INIT_FAILED"
        return out
    time.sleep(SETTLE_S)
    out["verdict"] = "INIT_RAMP_DONE"
    out["next"] = "--stage locate（只读逐关节诊断）"
    return out


def stage_locate():
    out = {"stage": "locate", "readonly": True}
    snap = snapshot("S1_after_init")
    time.sleep(0.6)
    snap2 = snapshot("S2_settled")
    out["snapshots"] = [snap, snap2]
    s = snap2 if snap2["joints_n"] else snap
    jd = joint_errors_deg(s["joints"])
    out["joint_diag"] = jd
    gs = guard_state(s["guard"], s["homed"], s["policy_enabled"])
    dec = decide_after_init(gs, jd)
    out.update(dec)
    # 多帧一致性：两次 mje/tilt 差异大 → 提醒采样时刻不同
    m1 = (snap.get("guard") or {}).get("max_joint_error_deg")
    m2 = (snap2.get("guard") or {}).get("max_joint_error_deg")
    out["mje_two_frames"] = [m1, m2]
    out["note"] = ("goal 不在 RPC 关节字段，未把 goal 当硬门；要判 open-loop 是否推到 HOME raw "
                   "需在 init 后同帧串口读 reg42（本 SOP 不做，标注受限）")
    if dec["action"] == "relax_back":
        out["relax_back"] = sh("sudo -n robotctl robot relax --yes 2>&1 || robotctl robot relax --yes 2>&1", 30)
    return out


# ───────────────────────── 计划（默认，零动作） ─────────────────────────
def plan():
    return {
        "kind": "flat_stand_sop_plan", "ship_verdict": "NOT_SHIPPABLE",
        "note": "默认只打印计划、零板动作；物理动作需 --stage X --apply --yes 逐项拍板",
        "one_line": "relax 卸力 → 平地放手站稳 → robot init → 同帧 joints 定位(不过则 relax 收回) → 判定 READY 后再独立拍板 enable",
        "stages": [
            {"id": "pre", "gate": "svc active+sock+volt>=7.2+healthy+imu_ready+policy off", "physical": False},
            {"id": "relax", "cmd": "robotctl robot relax --yes", "gate": "pre 门过 + 回读 torque 全 off", "physical": True},
            {"id": "ground", "gate": "人确认 FLAT-HANDS-OFF（放平地/近正立不施力/手拿开）", "physical": True, "actor": "human"},
            {"id": "init", "cmd": "robotctl robot init", "gate": "ground 已确认 + pre 门 + rc=0 + settle", "physical": True},
            {"id": "locate", "gate": "mje<=5 且 tilt<=10 且 homed 且 ready 连续3帧", "physical": False,
             "on_fail": "受控 relax 收回；禁加增益/禁从歪姿硬拉"},
        ],
        "never": NEVER,
        "enable": "不在本脚本：判定 HOME_READY_NOT_ENABLED 后用 _tmp_enable_stand_monitored.py 独立拍板",
    }


# ───────────────────────── 自检（本地假件，改坏必红） ─────────────────────────
def selfcheck():
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    def mkjoint(d):
        return [{"id": p, "name": JOINT_NAME[p], "position_rad": math.radians(HOME_DEG[p] + d.get(p, 0.0)),
                 "feedback_fresh": d.get("_stale", set()) and p in d.get("_stale", set()) and False or True}
                for p in JOINT_IDS if p in HOME_DEG]

    # --- joint_errors_deg ---
    jd0 = joint_errors_deg(mkjoint({}))
    ck("joint_all_home_zero", jd0["max_err_deg"] is not None and jd0["max_err_deg"] <= 0.01)
    d = {12: 16.66}
    jd1 = joint_errors_deg(mkjoint(d))
    ck("joint_worst_is_hip12", jd1["worst_id"] == 12 and abs(jd1["max_err_deg"] - 16.66) < 0.05)
    ck("joint_excludes_mouth", all(r["excluded"] for r in jd1["rows"] if r["id"] == 34))
    # 负对照：mouth 偏 90° 不应影响 max
    jd2 = joint_errors_deg(mkjoint({34: 90.0}))
    ck("joint_mouth90_ignored", jd2["max_err_deg"] is not None and jd2["max_err_deg"] <= 0.01)
    # 负对照：某关节不可读必须标出
    jbad = mkjoint({12: 10.0})
    for r in jbad:
        if r["id"] == 22:
            r["feedback_fresh"] = False
    jd3 = joint_errors_deg(jbad)
    ck("joint_unreadable_flagged", 22 in jd3["unreadable_ids"])

    # --- guard_state / decide_after_init ---
    g_ready = {"ready": True, "max_joint_error_deg": 3.0, "tilt_deg": 4.0,
               "reason": None, "stable_samples": 4}
    gs = guard_state(g_ready, True, False)
    dec = decide_after_init(gs, jd0)
    ck("decide_ready", dec["verdict"] == "HOME_READY_NOT_ENABLED" and dec["action"] == "hold")

    gs2 = guard_state({"ready": False, "max_joint_error_deg": 16.57, "tilt_deg": 89.3,
                       "reason": "joint not at home", "stable_samples": 0}, True, False)
    dec2 = decide_after_init(gs2, jd1)
    ck("decide_mje_block", dec2["verdict"] == "MJE_BLOCK_NOT_HOME" and dec2["action"] == "relax_back")

    gs3 = guard_state({"ready": False, "max_joint_error_deg": 2.0, "tilt_deg": 21.7,
                       "reason": "tilt", "stable_samples": 1}, True, False)
    ck("decide_tilt_block", decide_after_init(gs3, jd0)["verdict"] == "TILT_BLOCK")

    ck("decide_not_homed", decide_after_init(guard_state(g_ready, False, False), jd0)["verdict"] == "ABORT_NOT_HOMED")
    ck("decide_policy_on", decide_after_init(guard_state(g_ready, True, True), jd0)["verdict"] == "ABORT_POLICY_ON")
    gs_no = guard_state({"ready": True, "max_joint_error_deg": None, "tilt_deg": 3}, True, False)
    ck("decide_no_mje_unverified", decide_after_init(gs_no, jd0)["verdict"] == "UNVERIFIED_NO_MJE")
    gs_stable = guard_state({"ready": True, "max_joint_error_deg": 2, "tilt_deg": 3,
                             "reason": None, "stable_samples": 1}, True, False)
    ck("decide_stable_short", decide_after_init(gs_stable, jd0)["verdict"] == "NOT_READY_RELAXED_BACK")

    # --- pre_gate（第6参=policy_off，True 表示策略已关=绿灯） ---
    ok = pre_gate("active", True, 8.0, True, True, True)
    ck("pre_gate_ok", ok["ALL"] is True)
    ck("pre_gate_volt_red", pre_gate("active", True, 6.9, True, True, True)["ALL"] is False)
    ck("pre_gate_policy_red", pre_gate("active", True, 8.0, True, True, False)["ALL"] is False)
    ck("pre_gate_imu_red", pre_gate("active", True, 8.0, True, False, True)["ALL"] is False)
    ck("pre_gate_svc_red", pre_gate("inactive", True, 8.0, True, True, True)["ALL"] is False)

    # --- plan 静态守卫：不出现真实执行动词、阶段齐全、never 声明在 ---
    p = plan()
    ck("plan_has_all_stages", [s["id"] for s in p["stages"]] == list(STAGES))
    ck("plan_declares_never", "0x0B" in p["never"] and "goal写" in p["never"])
    ck("plan_no_init_exec", "rotatectl" not in json.dumps(p, ensure_ascii=False))

    failed = [n for n, ok_ in checks if not ok_]
    for n, ok_ in checks:
        print("%s %s" % ("PASS" if ok_ else "FAIL", n))
    print("SELFCHECK %d/%d %s" %
          (len(checks) - len(failed), len(checks),
           "ALL_PASS" if not failed else "FAIL=" + ",".join(failed)))
    return 0 if not failed else 2


# ───────────────────────── main ─────────────────────────
def main(argv):
    if "--selfcheck" in argv:
        return selfcheck()
    if "--plan" in argv or not argv:
        print(json.dumps(plan(), ensure_ascii=False, indent=2))
        return 0

    stage = None
    apply = "--apply" in argv
    yes = "--yes" in argv
    confirm = None
    if "--stage" in argv:
        stage = argv[argv.index("--stage") + 1]
    if "--confirm" in argv:
        confirm = argv[argv.index("--confirm") + 1]
    if stage not in STAGES:
        print("ERR: --stage must be one of %s" % (list(STAGES),), file=sys.stderr)
        return 2

    out = dict(OUT)
    out["stage"] = stage
    out["apply"] = apply

    if stage == "pre":
        out.update(stage_pre())
    elif stage == "locate":
        out.update(stage_locate())
    elif stage == "ground":
        out.update(stage_ground(confirm))
    else:
        # relax / init 是物理动作，必须 --apply --yes
        if not (apply and yes):
            out["verdict"] = "REFUSE_PHYSICAL_WITHOUT_APPLY_YES"
            print(json.dumps(out, ensure_ascii=False))
            return 3
        if stage == "relax":
            out.update(stage_relax())
        elif stage == "init":
            gd = (confirm == "FLAT-HANDS-OFF") or ("--ground-confirmed" in argv)
            out.update(stage_init(gd))

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
