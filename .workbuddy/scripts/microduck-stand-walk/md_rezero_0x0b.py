#!/usr/bin/env python3
"""HD-1910 逐颗 0x0B 重校零位 —— 默认 dry-run，写 EEPROM 需显式 --apply --yes。

一手依据（2026-12-02 核）：
  - fanhao375/microduck-replica tools/servo-web/feetech.py:222-232
    calibrate_to(sid, value=None)：0x0B，无参数=校成 2048，params 为 <H value。
  - 同仓 踩坑记录.md:140-148
    HD-1910 固件 3.46 不认「扭矩开关写 128」中位校准；关扭矩到校准完成
    中间不要 sleep（颈部实测掉 80 步≈7°）；校完立刻回读位置和偏移，
    别信应答里的成功；校准后把目标写成新读数再开扭矩。
  - 同仓 tools/FeeTech_HD1910M_Servo/src/registers.rs:138,148,150
    reg31 pos-offset ±4095（BIT15 方向位）、reg40 torque-switch、reg42 goal-pos。
  - 同仓 tools/servo-web/README.md 0.9.0/0.15.0 版本记录（2026-12-02 补核）：
    ①判据必须看「偏移寄存器变没变」，不能看「读数等于目标」——飞特不支持的操作照样回成功；
    ②关扭矩后必须回读确认真的关了，否则 0x0B 在扭矩开着时执行会满速拉；
    ③reg31/42/46 是符号-幅值（BIT15 方向位），负数写补码会被当成 -32763 撞限位；
    ④目标位置永远写当前读数、绝不写目标值；扭矩只关几毫秒（颈部掉 0.62 步/ms）；
    ⑤开扭矩前必须先把目标对准当前位置，否则展开腿后开扭矩会甩回折叠。

协议帧 / 读写函数照搬 /e/tmp/md_hd1910_readonly_stdlib.py（只读版），
本脚本只新增写指令，且默认不执行。termios 仅在 Tty 构造时导入 →
Windows 本地可 import 做纯协议自检，不碰串口。

用法：
  板上（robotd 必须停、串口空闲）：
    python3 md_rezero_0x0b.py --port /dev/ttyS2 --dry-run
    python3 md_rezero_0x0b.py --port /dev/ttyS2 --apply --yes
    python3 md_rezero_0x0b.py --port /dev/ttyS2 --rollback /tmp/md-rezero-backup-*.json --yes
  本地自检：
    python md_rezero_0x0b.py --selfcheck

安全：口令不进本脚本；所有写操作先备份 reg31/reg55 原值到 /tmp；
      负对照 ID99 必须不应答，否则中止。
"""
import json
import os
import struct
import sys
import time

IDS = [20, 21, 22, 23, 24, 30, 31, 32, 33, 34, 10, 11, 12, 13, 14]
PING, READ, WRITE, CALIBRATE = 0x01, 0x02, 0x03, 0x0B
REG_OFFSET, REG_TORQUE, REG_GOAL, REG_POS, REG_LOCK = 31, 40, 42, 56, 55
# 🔴 2026-12-02 语义纠偏：41=加速度(u8)、46=运行速度(u16)，一手 registers.rs:149,152。
# 旧版写成 REG_SPEED=41/REG_ACCEL=46（名字反了），下发值碰巧对但恢复限速时写反
# 会导致 46(速度)=0 停转。现按一手正名，所有引用点同步。
REG_ACC, REG_SPEED = 41, 46
# 一手 server.py:253-264 release_speed()：收尾必须放开限速（41=0 最大加速度；46=3000 满速）。
# reg41/46 是 SramControl（registers.rs:149,152 掉电丢失），但本次上电期间不恢复会让
# 重校后的舵机一直慢速（accel 10、speed 200），走路异常且无报错——信号"看起来合理"的静默 bug。
MAX_SPEED_REG = 3000
CALIB_TOL = 2                      # 一手 server.py:497：校准后读数离目标 ≤2 步算到位
OFFSET_LIMIT = 2047                # 一手 server.py:499：偏移安全量程

# 一手 servo-web/README.md「官方折叠（头颈摆正）」基准（±全 −1）：
#   22/23 = 1025、12/13 = 3071，其余 2048；校完零点就是官方 2048。
# 折叠靠机械接触定位（膝折到踝贴大腿舵机），比站姿靠眼睛摆可复现，fanhao 标「推荐」。
FOLD_TARGETS = {pid: 2048 for pid in IDS}
FOLD_TARGETS.update({22: 1025, 23: 1025, 12: 3071, 13: 3071})

# 确认提示必须随基准切换：fold 是「趴平折叠」，pose 是「站姿有人托住」。
# 旧版 fold 也提示站姿，现场可能按错姿态——这是安全问题，不是文案问题。
HOLD_PROMPT = {
    "pose": "确认已摆官方站姿且有人托住？输入 HOLDING 继续: ",
    "fold": "确认已摆官方折叠姿态（鸭子趴平、膝贴大腿舵机、头颈摆正）？输入 HOLDING 继续: ",
}


def frame(pid, inst, params=b""):
    body = bytes([pid, len(params) + 2, inst, *params])
    return b"\xff\xff" + body + bytes([(~sum(body)) & 0xFF])


def signed_mag(lo, hi):
    """解码：BIT15 是方向位（符号-幅值，不是补码）。一手 feetech.py:50-52 sign15。"""
    v = lo | (hi << 8)
    return -(v & 0x7FFF) if v & 0x8000 else v


def encode_mag(v):
    """编码：符号-幅值。一手 README 0.9.0：负数写补码会被当成 -32763 撞限位。

    reg31/42/46 用 BIT15=方向位、低 15 位=幅值；-100 -> 0x8064，不是 0xFF9C。
    幅值限到 ±2047（一手 README 0.9.0「偏移量程收到 ±2047」）。
    🔴 仅供 reg31 offset 用：reg46 速度量程是 ±32767（registers.rs:152），
    满速 3000 会被这里裁成 2047 —— 恢复限速必须用 encode_mag_full()。
    """
    if v is None:
        raise ValueError("encode_mag(None)")
    mag = max(-2047, min(2047, int(v)))
    return (0x8000 | abs(mag)) if mag < 0 else mag


def encode_mag_full(v):
    """符号-幅值，不限 2047：一手 server.py:264 enc_sm(3000) 恢复限速用。
    reg46 一手 registers.rs:152 min/max = ±32767，3000 在量程内。
    """
    if v is None:
        raise ValueError("encode_mag_full(None)")
    mag = max(-32767, min(32767, int(v)))
    return (0x8000 | abs(mag)) if mag < 0 else mag


def query(tty, pid, addr, count, timeout=0.06):
    buf = tty.xfer(frame(pid, READ, bytes([addr, count])), count + 6, timeout)
    for i in range(len(buf) - count - 5):
        if buf[i] == 255 and buf[i + 1] == 255 and buf[i + 2] == pid:
            pkt = buf[i:i + count + 6]
            if len(pkt) == count + 6:
                return pkt[5:5 + count]
    return None


def write_bytes(tty, pid, addr, payload):
    return tty.xfer(frame(pid, WRITE, bytes([addr, *payload])), 6)


def write_u8(tty, pid, addr, value):
    return write_bytes(tty, pid, addr, [value & 0xFF])


def write_u16(tty, pid, addr, value):
    lo, hi = struct.pack("<H", value & 0xFFFF)
    return write_bytes(tty, pid, addr, [lo, hi])


def status_byte(buf):
    """应答 FF FF ID LEN ERR ... CHECKSUM -> ERR；无有效应答返回 None。"""
    # 空缓冲/短帧必须安全返回 None（自检负对照会喂 b""）
    for i in range(max(0, len(buf) - 4)):
        if i + 4 >= len(buf):
            break
        if buf[i] == 255 and buf[i + 1] == 255 and buf[i + 3] >= 2:
            return buf[i + 4]
    return None


def calibrate(tty, pid, value=None):
    """0x0B；无参数=校成 2048（一手 feetech.py:222）。返回应答 err 或 None。"""
    params = b"" if value is None else struct.pack("<H", value & 0xFFFF)
    return status_byte(tty.xfer(frame(pid, CALIBRATE, params), 6))


class Tty:
    def __init__(self, path, baud=1000000):
        import subprocess
        subprocess.run(["/usr/bin/stty", "-F", path, str(baud), "raw", "-echo",
                        "min", "0", "time", "1"], check=True)
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY)

    def xfer(self, tx, expect, timeout=0.06):
        import select
        os.write(self.fd, tx)
        buf = b""
        end = time.time() + timeout
        while time.time() < end:
            r, _, _ = select.select([self.fd], [], [], max(0, end - time.time()))
            if r:
                buf += os.read(self.fd, 256)
            if len(buf) >= expect:
                break
        return buf

    def close(self):
        os.close(self.fd)


def snapshot(tty, ids=IDS):
    """只读快照：pos(56)、offset(31)、lock(55)、torque(40)。

    2026-12-02 修复：旧版不读 reg40，导致 was_on=before.get("torque")!=0
    恒为 True（None != 0），finally 会把原本关扭矩的舵机重新上电——现场
    为安全先卸力再校准时这是致命的。现在真读 reg40；读不到返回 None，
    调用方必须停手，不得假设扭矩状态。
    """
    out = {}
    for pid in ids:
        p = query(tty, pid, REG_POS, 2)
        off = query(tty, pid, REG_OFFSET, 2)
        lock = query(tty, pid, REG_LOCK, 1)
        tq = query(tty, pid, REG_TORQUE, 1)
        out[pid] = {
            "pos": signed_mag(p[0], p[1]) if p else None,
            "offset": signed_mag(off[0], off[1]) if off else None,
            "lock": lock[0] if lock else None,
            "torque": tq[0] if tq else None,
        }
    return out


def backup_path():
    return "/tmp/md-rezero-backup-%s.json" % time.strftime("%Y%m%d-%H%M%S")


def do_rezero(tty, apply=False, require_hold=True, basis="pose"):
    """按一手 server.py:623-710 的顺序逐颗校准（只借方法/判据，不复制源码）。

    basis="pose"：摆官方站姿，每颗 0x0B 校成 2048，TOML 用 --centered-at home 反算 zero_raw。
    basis="fold"：摆官方折叠（fanhao 推荐，机械接触可复现），逐颗校成 FOLD_TARGETS，
                  TOML 用 --centered-at zero（全 2048）。

    dry-run 只打印指令，不写任何寄存器。
    一手安全网（本轮 12-02 补）：限速 → 解锁 → 扭矩开着读 pre → 关扭矩并**回读确认真关**
      → 0x0B → 判「偏移变没变」→ 目标写当前读数（不是 target）→ 扭矩复原 → finally 加锁。
    """
    targets = FOLD_TARGETS if basis == "fold" else {pid: 2048 for pid in IDS}
    plan = []
    for pid in IDS:
        target = targets[pid]
        plan.append({
            "id": pid,
            "steps": [
                "slow down accel(41)=10 / speed(46)=200  [一手 registers.rs:149,152]",
                "unlock(55)=0",
                "read pos(56)/offset(31)/lock(55) with torque ON (pre)",
                "write torque-switch(40)=0, then READ BACK must be 0",
                "0x0B calibrate_to(%d) -> %d" % (pid, target),
                "read offset(31) IMMEDIATELY; judge OFFSET_CHANGED (not pos==target)",
                "write goal-pos(42)=CURRENT pos (never the target value)",
                "restore torque(40), lock(55)=1, release speed(41=0,46=3000)",
            ],
        })
    if not apply:
        return {"mode": "DRY_RUN", "actions": plan, "basis": basis, "targets": targets,
                "note": "零写操作；真正执行需 --apply --yes，且必须先备份"}

    # 写操作前置：负对照 ID99 必须不应答
    # 2026-12-03：negative_control 以前是无条件字面量 "PASS"，而 md_rezero_fold
    # 把该字段当硬门禁 ⇒ 门禁为空。现在由探针结果派生，并单独回传证据。
    neg = tty.xfer(frame(99, PING), 6)
    neg_ok = b"\xff\xff\x63" not in neg
    if not neg_ok:
        raise RuntimeError("NEGATIVE_CONTROL_FAIL: ghost ID99 answered; abort")
    if require_hold:
        ans = input(HOLD_PROMPT[basis]).strip()
        if ans != "HOLDING":
            raise RuntimeError("HOLD_CONFIRM_FAIL abort")

    before = snapshot(tty)
    path = backup_path()
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"created": time.strftime("%F %T"), "port": "ttyS2",
                   "before": before}, fh, ensure_ascii=False, indent=2)
    print("BACKUP", path, flush=True)

    results = []
    for pid in IDS:
        # 🔴 2026-12-02 修复：必须逐颗重取 target。旧版只在 dry-run 的循环里
        # 赋过 target，apply 循环直接复用残留值（IDS[-1]=14 的 2048），导致
        # fold 基准下 22/23/12/13 四颗特殊目标全部没执行、15 颗都校成 2048。
        # dry-run 打印的是正确 plan，所以静态看 dry-run 发现不了。
        target = targets[pid]
        row = {"id": pid, "before": before[pid], "target": target}
        tq_state = before[pid].get("torque")
        if tq_state is None:
            # 读不到 reg40 就停手：不能假设扭矩状态。原来 None != 0 → True，
            # 会在本已关扭矩的舵机上于 finally 重新上电。
            row["status"] = "FAIL"
            row["why"] = "TORQUE_STATE_UNKNOWN: reg40 readback failed; abort"
            results.append(row)
            print("FAIL id=%d %s" % (pid, row["why"]), flush=True)
            break
        was_on = tq_state != 0
        old_off = before[pid].get("offset")
        try:
            # 安全网 1：校准期间限速（一手 server.py:635-636）。写失败不致命，继续但有记录。
            write_u8(tty, pid, REG_ACC, 10)
            write_u16(tty, pid, REG_SPEED, 200)
            write_u8(tty, pid, REG_LOCK, 0)            # 解锁，允许改 EEPROM
            # 安全网 2：扭矩开着读 pre = 人摆好的真实位置（不是校完的位置）
            p0 = query(tty, pid, REG_POS, 2)
            pre = signed_mag(p0[0], p0[1]) if p0 else None
            row["pre"] = pre
            # 安全网 3：关扭矩后**回读确认真关了**。这包丢了 0x0B 会在扭矩开着时执行→满速拉。
            if was_on:
                write_u8(tty, pid, REG_TORQUE, 0)
                t = query(tty, pid, REG_TORQUE, 1)
                if t is None or t[0] != 0:
                    write_u8(tty, pid, REG_TORQUE, 0)  # 一手：重发一次再回读
                    t = query(tty, pid, REG_TORQUE, 1)
                if t is None or t[0] != 0:
                    raise RuntimeError("TORQUE_OFF_NOT_CONFIRMED")
            err = calibrate(tty, pid, target)          # 0x0B → target，不 sleep
            p = query(tty, pid, REG_POS, 2)             # 立刻回读
            off = query(tty, pid, REG_OFFSET, 2)
            new_pos = signed_mag(p[0], p[1]) if p else None
            new_off = signed_mag(off[0], off[1]) if off else None
            row.update({"err": err, "pos_after": new_pos, "offset_after": new_off})
            if new_pos is None or new_off is None or err not in (0, None):
                raise RuntimeError("FAIL_READBACK err=%s pos=%s off=%s" %
                                   (err, new_pos, new_off))
            # 安全网 4：判据是「偏移寄存器变没变」，不是「读数等于 target」。
            # 一手 server.py:650：changed or abs(pre-target)<=2（本来就在目标也算对）。
            changed = (old_off is None) or (new_off != old_off)
            already = (pre is not None and abs(pre - target) <= CALIB_TOL)
            row["offset_changed"] = changed
            row["already_at_target"] = already
            if not (changed or already):
                raise RuntimeError("OFFSET_UNCHANGED AND NOT_AT_TARGET")
            # 安全网 5：目标永远写**当前读数**，绝不写 target 值（写错也不会拉关节）。
            # 🔴 2026-12-14 根因修复：reg42 goal 一手量程 ±32767（registers.rs:150），
            # 必须用 encode_mag_full。旧用 encode_mag（±2047，只给 reg31 offset 用）
            # 会把 fold 目标 3071 clamp 成 2047（中立）→ 一上力右腿就被拉回伸直。
            write_u16(tty, pid, REG_GOAL, encode_mag_full(new_pos))
            row["status"] = "PASS"
        except Exception as e:
            row["status"] = "FAIL"
            row["why"] = str(e)
            results.append(row)
            print("FAIL id=%d %s" % (pid, e), flush=True)
            break
        finally:
            # 不管成功失败都要：目标对准当前读数 → 扭矩复原 → 加锁（一手 server.py:684-697）。
            try:
                p = query(tty, pid, REG_POS, 2)
                if p:
                    write_u16(tty, pid, REG_GOAL, encode_mag_full(signed_mag(p[0], p[1])))
                if was_on:
                    write_u8(tty, pid, REG_TORQUE, 1)
            except Exception as e:
                row["cleanup_error"] = str(e)
            write_u8(tty, pid, REG_LOCK, int(before[pid].get("lock") if
                     before[pid].get("lock") in (0, 1) else 1))
            # 🔴 一手 server.py:699 finally release_speed([i])：放开限速。
            # 只写 41/46 两寄存器，绝不碰 goal(42)——一手 server.py:258-259 明写
            # 旧版 41..47 连写会把旧目标写回去，收尾刚对准的 goal 会被破坏。
            # 用 try 包住：恢复失败记 cleanup_error，但不能覆盖上面更重要的错误。
            try:
                write_u8(tty, pid, REG_ACC, 0)
                write_u16(tty, pid, REG_SPEED, encode_mag_full(MAX_SPEED_REG))
                row["speed_released"] = True
            except Exception as e:
                row["speed_release_error"] = str(e)
        results.append(row)
        print("OK id=%d off %s -> %s pos=%s changed=%s" %
              (pid, old_off, row.get("offset_after"), row.get("pos_after"),
               row.get("offset_changed")), flush=True)
    return {"mode": "APPLIED", "backup": path, "results": results,
            "basis": basis, "toml_centered_at": "zero" if basis == "fold" else "home",
            "negative_control": "PASS" if neg_ok else "FAIL",
            "negative_control_detail": {
                "probe": "PING_ID99",
                "answered": not neg_ok,
                "reply_hex": neg.hex() if isinstance(neg, (bytes, bytearray)) else str(neg),
            },
            "persistence_note": "0x0B 应答/回读 PASS ≠ 掉电持久；必须断电 10s 再上电回读 offset 逐颗比对"}


def do_rollback(tty, backup_file, apply=False):
    data = json.load(open(backup_file, encoding="utf-8"))
    before = data["before"]
    if not apply:
        return {"mode": "DRY_RUN_ROLLBACK", "restore_offsets":
                {k: v.get("offset") for k, v in before.items()}, "no_write": True}
    out = []
    for pid in IDS:
        sid = str(pid)
        if sid not in before or before[sid]["offset"] is None:
            out.append({"id": pid, "status": "SKIP_NO_BACKUP"}); continue
        # 一手 registers.rs:159：reg55 lock 默认 1 = 掉电不保存；直接写 reg31 会丢。
        # 一手 feetech.py:281-287 set_id 的顺序：unlock(55=0) -> 写 -> lock(55=1)。
        # 恢复成备份里的原 lock 值，不擅自改用户锁状态。
        old_lock = before[sid].get("lock")
        # 🔴 2026-12-02 修复：与 apply 路径同型的「擅自上扭矩」bug。
        # snapshot() 已记录 reg40；备份里 torq=0 的舵机回滚后必须保持关。
        # 回滚发生在校准失败、姿态可能没摆好的时刻，无条件上力比 apply 更危险。
        # torque=None（备份没读到）同样不得上力：不得假设状态。
        tq_state = before[sid].get("torque")
        if tq_state is None:
            out.append({"id": pid, "status": "FAIL",
                        "why": "TORQUE_STATE_UNKNOWN_IN_BACKUP: refuse to power on"})
            continue
        was_on = tq_state != 0
        write_u8(tty, pid, REG_TORQUE, 0)
        write_u8(tty, pid, REG_LOCK, 0)
        # 一手 README 0.9.0：reg31 是符号-幅值，负数写补码会被当成 -32763 撞限位。
        write_u16(tty, pid, REG_OFFSET, encode_mag(before[sid]["offset"]))
        write_u8(tty, pid, REG_LOCK, int(old_lock) if old_lock in (0, 1) else 1)
        # 一手 README 0.9.0 第⑤条：开扭矩前必须先把目标对准当前读数，
        # 否则恢复偏移后开扭矩，舵机会朝旧 goal 甩。这里和 apply 的 finally 同口径。
        cur = query(tty, pid, REG_POS, 2)
        if cur:
            write_u16(tty, pid, REG_GOAL, encode_mag_full(signed_mag(cur[0], cur[1])))
        if was_on:
            write_u8(tty, pid, REG_TORQUE, 1)
        back = query(tty, pid, REG_OFFSET, 2)
        out.append({"id": pid, "status": "RESTORED",
                    "target_offset": before[sid]["offset"],
                    "offset_readback": signed_mag(back[0], back[1]) if back else None,
                    "lock_restored": old_lock,
                    "torque_restored": was_on,
                    "goal_aligned_before_torque": bool(cur),
                    "pos_after": signed_mag(cur[0], cur[1]) if cur else None})
    return {"mode": "ROLLED_BACK", "from": backup_file, "results": out,
            "note": "回滚后必须断电重启舵机回读 offset 确认持久，再重启 robotd 核对 health"}


def do_verify_persist(tty, backup_file):
    """断电重启后回读 offset，与 0x0B 后的备份逐颗比对。
    注意 backup_file 是 --apply 时生成的「校前」快照；这里要的是「校后」offset，
    所以调用方传 --apply 报告里的 offset_after 归档文件；本函数吃同结构 {before:{id:{offset}}}。"""
    data = json.load(open(backup_file, encoding="utf-8"))
    # 优先吃 --apply 报告（results[].offset_after）；也兼容 before/offsets 结构
    ref = {}
    if isinstance(data.get("results"), list):
        for r in data["results"]:
            if isinstance(r, dict) and r.get("offset_after") is not None:
                ref[str(r["id"])] = {"offset": r["offset_after"]}
    if not ref:
        ref = data.get("before") or data.get("offsets") or {}
    now = snapshot(tty)
    rows = []
    for pid in IDS:
        sid = str(pid)
        want = ref.get(sid, {}).get("offset")
        got = now.get(pid, {}).get("offset")
        status = ("UNVERIFIED" if want is None or got is None
                  else "PASS" if abs(int(want) - int(got)) <= 2 else "FAIL")
        rows.append({"id": pid, "expected_offset": want, "readback_offset": got,
                     "status": status})
    statuses = [r["status"] for r in rows]
    verdict = ("UNVERIFIED" if "UNVERIFIED" in statuses
               else "FAIL" if "FAIL" in statuses else "PASS")
    return {"mode": "PERSIST_VERIFY", "from": backup_file, "results": rows,
            "verdict": verdict,
            "note": "PASS 只说明 offset 掉电保持；不等于站立通过"}


def selfcheck():
    checks = []
    src = open(os.path.abspath(__file__), encoding="utf-8").read()
    # 一手 0x0B 帧：无参数 body=[ID,2,0x0B]；ID14 -> FF FF 0E 02 0B E4
    checks.append(("frame_calibrate_noarg", frame(14, CALIBRATE) == b"\xff\xff\x0e\x02\x0b\xe4"))
    # 带参数 2048：FF FF 0E 04 0B 00 08 DA
    checks.append(("frame_calibrate_2048",
                   frame(14, CALIBRATE, struct.pack("<H", 2048)) ==
                   b"\xff\xff\x0e\x04\x0b\x00\x08\xda"))
    # 负对照：指令改成 0x0A，帧必须不同
    checks.append(("frame_negative_control", frame(14, CALIBRATE) != frame(14, 0x0A)))
    # 读位置帧 body=[ID,4,2,56,2]；sum=0x4E -> checksum=0xB1（首版手算成 0xAF，已纠）
    checks.append(("frame_read_pos", frame(14, READ, bytes([56, 2])) == b"\xff\xff\x0e\x04\x02\x38\x02\xb1"))
    # 有符号解码：-21 = 0x8015（BIT15 置位）；0xFFEB 是 -32747，不是 -21
    checks.append(("signed_mag_negative", signed_mag(0x15, 0x80) == -21))
    checks.append(("signed_mag_positive", signed_mag(0x08, 0x00) == 8))
    # 编码负对照：符号-幅值 -21 -> 0x8015；补码 0xFFEB 是错误写法（一手 README 0.9.0）
    checks.append(("encode_mag_negative", encode_mag(-21) == 0x8015))
    checks.append(("encode_mag_negative_control", encode_mag(-21) != 0xFFEB))
    checks.append(("encode_mag_clamp", encode_mag(-9999) == 0x87FF))
    checks.append(("encode_mag_roundtrip", signed_mag(encode_mag(-123) & 0xFF,
                                                       encode_mag(-123) >> 8) == -123))
    # 应答 err 解析 + 负对照（无应答）
    checks.append(("status_byte_ok", status_byte(b"\xff\xff\x0e\x03\x00\xf4") == 0))
    checks.append(("status_byte_negative_control", status_byte(b"") is None))
    # dry-run 必须声明零写
    rep = do_rezero(None, apply=False)
    checks.append(("dry_run_no_write", rep["mode"] == "DRY_RUN" and
                   all("steps" in x for x in rep["actions"])))
    # 折叠基准目标表按一手：22/23=1025、12/13=3071、其余2048；且 TOML 配 zero
    checks.append(("fold_targets_22_23", FOLD_TARGETS[22] == 1025 and FOLD_TARGETS[23] == 1025))
    checks.append(("fold_targets_12_13", FOLD_TARGETS[12] == 3071 and FOLD_TARGETS[13] == 3071))
    checks.append(("fold_targets_others", all(FOLD_TARGETS[p] == 2048 for p in
                   (20, 21, 24, 30, 31, 32, 33, 34, 10, 11, 14))))
    fold_plan = do_rezero(None, apply=False, basis="fold")
    checks.append(("fold_toml_centered_zero",
                   fold_plan["basis"] == "fold" and
                   all("1025" in x["steps"][4] for x in fold_plan["actions"] if x["id"] == 22)))
    checks.append(("fold_negative_control", fold_plan["targets"][22] != fold_plan["targets"][20]))
    # 确认提示必须跟基准走；fold 提示站姿会让人摆错姿态，是安全问题。
    checks.append(("hold_prompt_fold_not_pose",
                   "折叠" in HOLD_PROMPT["fold"] and "站姿" not in HOLD_PROMPT["fold"]))
    checks.append(("hold_prompt_pose", "站姿" in HOLD_PROMPT["pose"]))
    checks.append(("hold_prompt_dispatched_by_basis",
                   "input(HOLD_PROMPT[basis])" in src))
    # 持久性复核：无回读必须 UNVERIFIED，不能假判 PASS
    class DeadTty:
        def xfer(self, tx, expect, timeout=0.06):
            return b""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "_selfcheck_empty_applied.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"results": [{"id": i, "offset_after": 2048} for i in IDS]}, fh)
    try:
        v = do_verify_persist(DeadTty(), path)
        checks.append(("persist_no_readback_unverified", v["verdict"] == "UNVERIFIED"))
    finally:
        os.remove(path)
    # 静态守卫：回滚写 reg31 前必须 unlock/restore lock（一手 feetech.py:281-287）
    checks.append(("rollback_unlock_guard",
                   "REG_LOCK, 0" in src and "REG_LOCK, int(old_lock)" in src))
    # 一手 server.py:640/650/666 三条安全网必须在源码里，防将来被简化掉
    checks.append(("torque_off_readback_guard",
                   "TORQUE_OFF_NOT_CONFIRMED" in src and
                   "t = query(tty, pid, REG_TORQUE, 1)" in src))
    checks.append(("offset_changed_judge_guard",
                   "OFFSET_UNCHANGED AND NOT_AT_TARGET" in src and
                   "abs(pre - target) <= CALIB_TOL" in src))
    # 负对照字面量拆开构造，避免守卫扫到自己（同型于「源码禁含 --selftest 字面」）
    goal_prefix = "REG_" + "GOAL, "
    bad_writes = [goal_prefix + x for x in ("2048", "target)", "CALIB_TOL")]
    checks.append(("goal_current_pos_guard",
                   "write_u16(tty, pid, REG_GOAL, encode_mag_full(new_pos))" in src and
                   not any(bad in src for bad in bad_writes)))
    checks.append(("finally_cleanup_guard",
                   "finally:" in src and "REG_TORQUE, 1" in src and
                   "REG_GOAL, encode_mag_full(signed_mag(p[0], p[1]))" in src))
    # 🔴 2026-12-14 根因负对照：reg42 goal 量程 ±32767，fold 目标 3071 必须原样写。
    # 旧版用 encode_mag（±2047）把它裁成 2047（中立）→ 一上力右腿被拉回伸直。
    # 若有人把 goal 写回 encode_mag，这条 + 上面的守卫同时必红。
    checks.append(("goal_full_range_no_clamp",
                   encode_mag_full(3071) == 3071 and encode_mag(3071) == 2047 and
                   signed_mag(encode_mag_full(3071) & 0xFF,
                              encode_mag_full(3071) >> 8) == 3071))
    # 字面量拆开构造，避免守卫扫到自己
    bad_goal_call = "REG_GOAL, encode_" + "mag("
    checks.append(("goal_no_encode_mag_raw_guard",
                   bad_goal_call not in src and
                   "REG_GOAL, encode_mag_full(" in src))

    # 🔴 2026-12-02 新负对照：静态字面量守卫抓不到「apply 循环 target 残留」
    # 和「was_on 恒 True」——这两条只在真跑 apply 时才显形。用一个假 TTY 跑
    # 完整 apply 路径（零真实串口、零真实硬件），断言：
    #   a) fold 基准下 15 颗实际下发的 0x0B 目标与 FOLD_TARGETS 逐颗一致
    #   b) 校前 torque=0 的舵机，finally 不得写 torque=1（不擅自上电）
    #   c) torque 回读 None 时必须 FAIL 停手，不假设状态
    def _fake_reply(pid, inst, params, state):
        def pkt(data):
            body = bytes([pid, len(data) + 2, 0]) + data  # ERR=0
            return b"\xff\xff" + body + bytes([(~sum(body)) & 0xFF])
        if inst == READ:
            addr = params[0] if params else 0
            cnt = params[1] if len(params) > 1 else 1
            if addr == REG_POS:
                # 校后 pos 逼近该关节目标（让 offset_changed/already 判据可通过）
                return pkt(struct.pack("<H", state.get(pid, {}).get("target", 2048)))
            if addr == REG_OFFSET:
                # 校后 offset 变化：每颗用目标值映射一个不同偏移，确保 changed=True
                return pkt(struct.pack("<H", 100 + pid + state.get(pid, {}).get("calib_n", 0)))
            if addr == REG_TORQUE:
                return pkt(b"\x00")       # 校前扭矩关：was_on 应为 False
            if addr == REG_LOCK:
                return pkt(b"\x01")
            return pkt(bytes(cnt))
        return pkt(b"")                    # WRITE/CALIBRATE 通用成功应答

    class FakeTty:
        def __init__(self, basis):
            self.calib_targets = []        # (pid, value)
            self.torque_writes = []        # (pid, value)
            self.reg_writes = []           # (pid, addr, value) 全量，供限速恢复/负对照核对
            self.basis = basis
            self.state = {}                # pid -> {"target":.., "calib_n":..}

        def xfer(self, tx, expect=6, timeout=0.06):
            if len(tx) < 6 or tx[0] != 0xFF or tx[1] != 0xFF:
                return b""
            pid, ln, inst = tx[2], tx[3], tx[4]
            if pid == 99:                  # 负对照幽灵 ID 不应答
                return b""
            params = tx[5:5 + max(0, ln - 2)]
            if inst == CALIBRATE:
                val = struct.unpack("<H", params[:2])[0] if len(params) >= 2 else 2048
                self.calib_targets.append((pid, val))
                # 0x0B 后该关节状态变化：目标记下、offset 步进（供 changed 判据）
                self.state[pid] = {"target": val,
                                   "calib_n": self.state.get(pid, {}).get("calib_n", 0) + 1}
            if inst == WRITE and params:
                # WRITE 帧 body=[pid, LEN, inst, addr, data...]；这里 params 是 addr+data。
                addr = params[0]
                data = params[1:]
                # u8 寄存器数据 1 字节；u16 是 [lo,hi] 符号-幅值。
                val = (data[0] | (data[1] << 8)) if len(data) > 1 else (data[0] if data else None)
                self.reg_writes.append((pid, addr, val))
                if addr == REG_TORQUE:
                    self.torque_writes.append((pid, val))
            return _fake_reply(pid, inst, params, self.state)

    # 🔴 2026-12-03：旧版 negative_control 字段是字面量 "PASS"，fold 门禁因此为空。
    # 这里用「会应答的幽灵 ID99」真跑 apply，必须零写入即中止；这是写路径负对照，
    # 静态守卫抓不到。
    class GhostTty(FakeTty):
        def xfer(self, tx, expect=6, timeout=0.06):
            if len(tx) >= 5 and tx[2] == 99:
                return frame(99, 0)   # 合法 PING 应答：ERR=0
            return super().xfer(tx, expect, timeout)

    import tempfile
    tmpdir = tempfile.mkdtemp(prefix="md-rezero-selftest-")
    orig_backup = backup_path
    globals()["backup_path"] = lambda: os.path.join(tmpdir, "backup.json")
    try:
        ft = FakeTty("fold")
        rep = do_rezero(ft, apply=True, require_hold=False, basis="fold")
        got = dict(ft.calib_targets)
        checks.append(("apply_fold_targets_per_joint",
                       len(ft.calib_targets) == len(IDS) and
                       all(got.get(p) == FOLD_TARGETS[p] for p in IDS) and
                       got.get(22) == 1025 and got.get(12) == 3071))
        checks.append(("apply_no_unwanted_torque_on",
                       all(v == 0 for _, v in ft.torque_writes)))  # 校前关→不得写1
        checks.append(("apply_fold_negative_control",
                       got.get(22) != 2048 and got.get(12) != 2048))  # 若仍残留必红
        # 🔴 2026-12-14 根因真跑负对照：12/13 fold 目标 3071 的 goal 写入必须保留
        # 3071，不得被旧 encode_mag(±2047) 裁成 2047（=中立 → 上力把腿拉直）。
        goal_vals = [v for (p, a, v) in ft.reg_writes if a == REG_GOAL]
        checks.append(("apply_goal_full_range_3071",
                       3071 in goal_vals and 2047 not in goal_vals))
        # 一手 server.py:699 finally release_speed：每颗收尾必须放开限速 41=0/46=3000
        acc_zero = {(p, v) for p, a, v in ft.reg_writes if a == REG_ACC}
        spd_max = {(p, v) for p, a, v in ft.reg_writes if a == REG_SPEED}
        checks.append(("apply_speed_released",
                       all((p, 0) in acc_zero and (p, MAX_SPEED_REG) in spd_max
                           for p in IDS)))
        checks.append(("apply_speed_reported",
                       all(r.get("speed_released") is True for r in rep["results"])))
        checks.append(("apply_negative_control_derived",
                       rep.get("negative_control") == "PASS" and
                       rep.get("negative_control_detail", {}).get("answered") is False))
        ghost = GhostTty("fold")
        ghost_raised = False
        try:
            do_rezero(ghost, apply=True, require_hold=False, basis="fold")
        except RuntimeError as e:
            ghost_raised = "NEGATIVE_CONTROL_FAIL" in str(e)
        checks.append(("neg_ghost_apply_no_writes",
                       ghost_raised and not ghost.calib_targets and not ghost.reg_writes))
        # 负对照：encode_mag 会把 3000 裁成 2047（offset 量程），速度恢复必须用 full
        checks.append(("speed_encode_not_clamped",
                       encode_mag(MAX_SPEED_REG) == 2047 and
                       encode_mag_full(MAX_SPEED_REG) == 3000 and
                       "encode_mag_full(MAX_SPEED_REG)" in src))
    finally:
        globals()["backup_path"] = orig_backup
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)

    # 🔴 2026-12-02 第二轮：rollback 路径真跑负对照（同型于 apply 的擅自上扭矩）。
    # backup 里 torque=0 的舵机回滚不得写 torque=1；torque=None 必须 FAIL 停手；
    # 上扭矩前必须先写 goal=当前读数。三条都必须真跑 do_rollback 才显形。
    import tempfile as _tf
    rdir = _tf.mkdtemp(prefix="md-rollback-selftest-")
    try:
        # A) 校前全关扭矩：15 颗 torque=0 → 回滚不得有 torque=1 写入
        bk0 = os.path.join(rdir, "bk_off.json")
        with open(bk0, "w", encoding="utf-8") as fh:
            json.dump({"before": {str(p): {"offset": 100 + p, "lock": 1, "torque": 0,
                                           "pos": 2048} for p in IDS}}, fh)
        ft0 = FakeTty("fold")
        rep0 = do_rollback(ft0, bk0, apply=True)
        checks.append(("rollback_no_unwanted_torque_on",
                       all(v == 0 for _, v in ft0.torque_writes) and
                       all(r.get("torque_restored") is False for r in rep0["results"])))
        checks.append(("rollback_goal_aligned",
                       all(r.get("goal_aligned_before_torque") is True
                           for r in rep0["results"])))
        # B) 校前全开扭矩：回滚必须恢复 torque=1
        bk1 = os.path.join(rdir, "bk_on.json")
        with open(bk1, "w", encoding="utf-8") as fh:
            json.dump({"before": {str(p): {"offset": 100 + p, "lock": 1, "torque": 1,
                                           "pos": 2048} for p in IDS}}, fh)
        ft1 = FakeTty("fold")
        rep1 = do_rollback(ft1, bk1, apply=True)
        checks.append(("rollback_restores_torque_on",
                       any(v == 1 for _, v in ft1.torque_writes) and
                       all(r.get("torque_restored") is True for r in rep1["results"])))
        # 真写序负对照：一手 README 0.9.0 第⑤条——开扭矩前必须先把 goal 对准当前读数。
        # 旧自检只看函数自报的 goal_aligned_before_torque 布尔，改坏写序仍绿。
        def goal_before_torque_on(tty):
            return all(
                max([i for i, (p, a, v) in enumerate(tty.reg_writes)
                     if p == pid and a == REG_GOAL], default=-1) <
                min([i for i, (p, a, v) in enumerate(tty.reg_writes)
                     if p == pid and a == REG_TORQUE and v == 1], default=10**9)
                for pid in IDS)
        checks.append(("rollback_goal_write_order", goal_before_torque_on(ft1)))
        # C) 备份 torque=None：不得假设状态上力，必须 FAIL
        bkn = os.path.join(rdir, "bk_none.json")
        with open(bkn, "w", encoding="utf-8") as fh:
            json.dump({"before": {str(p): {"offset": 100 + p, "lock": 1, "torque": None,
                                           "pos": 2048} for p in IDS}}, fh)
        ftn = FakeTty("fold")
        repn = do_rollback(ftn, bkn, apply=True)
        checks.append(("rollback_unknown_torque_refuses",
                       not any(v == 1 for _, v in ftn.torque_writes) and
                       all(r.get("status") == "FAIL" for r in repn["results"])))
    finally:
        import shutil
        shutil.rmtree(rdir, ignore_errors=True)

    ok = True
    for name, p in checks:
        print("  %-38s %s" % (name, "PASS" if p else "FAIL"))
        ok = ok and p
    print("SELFCHECK", "ALL_PASS" if ok else "FAILED", "(%d/%d)" %
          (sum(1 for _, p in checks if p), len(checks)))
    return 0 if ok else 2


def main(argv):
    if "--selfcheck" in argv:
        return selfcheck()
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/ttyS2")
    ap.add_argument("--baud", type=int, default=1000000)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--rollback", metavar="BACKUP_JSON")
    ap.add_argument("--verify-persist", metavar="APPLIED_REPORT_JSON")
    ap.add_argument("--basis", choices=("pose", "fold"), default="pose",
                    help="pose=摆站姿校成2048(TOML home)；fold=摆官方折叠校成FOLD_TARGETS(TOML zero，fanhao推荐)")
    a = ap.parse_args(argv)
    if a.rollback:
        if not a.yes:
            sys.exit("REFUSE: rollback needs --yes")
        tty = Tty(a.port, a.baud)
        try:
            rep = do_rollback(tty, a.rollback, apply=True)
        finally:
            tty.close()
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        # 2026-12-03：旧版无条件 return 0，备份 torque=None/写失败的 FAIL 被吞。
        ok = all(r.get("status") in ("RESTORED", "SKIP_NO_BACKUP")
                 for r in rep.get("results", []))
        return 0 if ok and rep.get("results") else 3
    if a.verify_persist:
        tty = Tty(a.port, a.baud)
        try:
            rep = do_verify_persist(tty, a.verify_persist)
        finally:
            tty.close()
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["verdict"] == "PASS" else 3
    if not a.apply:
        print(json.dumps(do_rezero(None, apply=False, basis=a.basis),
                         ensure_ascii=False, indent=2))
        return 0
    if not a.yes:
        sys.exit("REFUSE: --apply needs --yes (EEPROM write)")
    tty = Tty(a.port, a.baud)
    try:
        rep = do_rezero(tty, apply=True, basis=a.basis)
    finally:
        tty.close()
    # 落盘「校后」报告：断电重启后用 --verify-persist 吃它比对 offset
    applied = "/tmp/md-rezero-applied-%s.json" % time.strftime("%Y%m%d-%H%M%S")
    with open(applied, "w", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=2)
    print("APPLIED_REPORT", applied, flush=True)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if all(r["status"] == "PASS" for r in rep["results"]) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
