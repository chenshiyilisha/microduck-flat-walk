#!/usr/bin/env python3
"""站立 / 迈步实测执行器 —— 板子上线且充电、摆正着地后运行。

用法（口令走 stdin，不进 argv/不落盘）：
  printf 'PASSWORD\\n' | PY .venv-mjlab/Scripts/python.exe -u md_stand_walk.py <阶段>
  阶段：A(只读预检) / B(站立) / C(迈步) / ALL(A过才B,B过才C)
  环境变量：MD_HOST=<ip>（默认 192.168.50.216）
            MD_ALLOW_UNHEALTHY=1（仅阶段A调试用，正式不放）

安全设计（把踩过的坑固化）：
  - 指纹锚定，不符即停；口令 stdin，sudo -S；不落盘、不进日志。
  - 阶段A 自动判据（healthy/imu ready/电压/串口/policy/命令help/journal），全绿才放行B。
  - 阶段B enable 后每 2s 从 robotctl monitor --json 读 gravity/fallen/odom，
    前倾/右倾用 asin 反推（与 sim_home_tilt.py 同口径），30s 判 ±3°+fallen。
    超阈值自动 `robot enable --off`（受控收回，不卸力、不摔机）。
  - 阶段C 低速短时，位移跨度用 odom.position；若 odom 恒0 -> 标 UNVERIFIED 不假判。
  - finally 兜底：任何异常都尝试 `robot enable --off`，再打印现场供人工复核。
  - 不自造命令：init/enable/relax/load 的存在性由阶段A的 --help 复核，缺则停。

判据来源：docs/active/microduck-站立与迈步实测作业单-2026-12-01.md
         + 一手 ft1910/robotctl/src/{main.rs,monitor.rs} + cheatsheet.md
"""
import sys, os, re, json, time, base64, hashlib, math, paramiko
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from md_state_parse import parse_state_line   # 单一权威解析函数
from md_stand_judge import (judge_health, judge_serial, judge_policy, judge_cmds,
                            judge_tilt, judge_displacement,
                            judge_no_readonly_flag)  # 单一权威判据

STAGE = (sys.argv[1] if len(sys.argv) > 1 else "A").upper()
assert STAGE in ("A", "B", "C", "SELFTEST", "ALL"), STAGE
if STAGE == "SELFTEST":
    # 跑解析 + 判据两个模块的 CLI 自测（同一份权威代码，不连板、不读口令）。
    # 两个模块 __main__ 都用 SystemExit 报退出码，必须逐个捕获否则第一个就终止进程。
    import runpy
    rc_total = 0
    for mod in ("md_state_parse", "md_stand_judge"):
        print("--- SELFTEST %s ---" % mod, flush=True)
        try:
            runpy.run_module(mod, run_name="__main__")
        except SystemExit as e:
            rc_total |= (e.code or 0)
    print("ALL_SELFTESTS rc=%d %s" % (rc_total, "ALL_PASS" if rc_total == 0 else "FAIL"), flush=True)
    sys.exit(rc_total)

PW = sys.stdin.readline().rstrip("\r\n")
if not PW:
    sys.exit("NO_CREDENTIAL (口令须走 stdin)")
HOST = os.environ.get("MD_HOST", "192.168.50.216")
ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"

MIN_VOLT = 7.2          # 阶段A电压门槛（低于先充电）
TILT_LIMIT = 3.0        # 站立允许倾角 ±3°（作业单）
FALL_LIMIT = 45.0       # 超过此倾角视为猛冲/摔倒，立即急停
STAND_SEC = 30          # 站立观察时长
SAMPLE_INTERVAL = 2.0   # 采样间隔
WALK_SEC = 8            # 迈步单次时长（一手 nominal 8s）
WALK_VX = 0.15          # 低速起步 m/s
MIN_DISP = 0.05         # 位移跨度判据下限 5cm

class Result:
    def __init__(self):
        self.stages = {}
    def set(self, name, ok, detail):
        self.stages[name] = (bool(ok), detail)
        print("  [%s] %-28s %s" % ("PASS" if ok else "FAIL", name, detail), flush=True)
    def all_ok(self):
        return all(v[0] for v in self.stages.values())

R = Result()
CONNECTED = False
ENABLED_BY_US = False

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
try:
    c.connect(HOST, username="radxa", password=PW, timeout=15,
              look_for_keys=False, allow_agent=False)
    CONNECTED = True
except Exception as e:
    sys.exit("SSH_CONNECT_FAIL %s: %s" % (type(e).__name__, str(e)[:200]))

rk = c.get_transport().get_remote_server_key()
fp = "SHA256:" + base64.b64encode(hashlib.sha256(rk.asbytes()).digest()).decode().rstrip("=")
print("FINGERPRINT", fp, "ANCHOR_MATCH", fp == ANCHOR, flush=True)
if fp != ANCHOR:
    c.close()
    sys.exit("FINGERPRINT_MISMATCH_ABORT")

def run(cmd, sudo=False, timeout=20):
    ch = c.get_transport().open_session()
    if sudo:
        ch.exec_command("sudo -S bash -c " + repr(cmd))
        ch.sendall((PW + "\n").encode()); ch.shutdown_write()
    else:
        ch.exec_command(cmd)
    buf = b""
    deadline = time.time() + timeout
    while True:
        if ch.recv_ready():
            d = ch.recv(65536)
            if not d: break
            buf += d
        elif time.time() > deadline:
            ch.close()
            return -99, buf.decode("utf-8", "replace") + "\n[TIMEOUT]"
        else:
            time.sleep(0.05)
    return ch.recv_exit_status(), buf.decode("utf-8", "replace")

def safe_off():
    """受控收回策略（不卸力、不摔机）。只有确认 rc=0 才清标志。

    2026-12-03 加固：旧版无论 rc 都清 ENABLED_BY_US，导致 finally 兜底不再重试，
    机器可能保持 enabled 而脚本显示已收回。现在返回 bool，失败时保留标志。
    """
    global ENABLED_BY_US
    try:
        rc, o = run("sudo robotctl robot enable --off", sudo=True, timeout=15)
        print("[SAFE_OFF] rc=%d %s" % (rc, o.strip()[:200]), flush=True)
        if rc != 0:
            print("[SAFE_OFF_FAIL_KEEP_FLAG] rc=%d；finally 将重试" % rc, flush=True)
            return False
        ENABLED_BY_US = False
        return True
    except Exception as e:
        print("[SAFE_OFF_FAIL]", type(e).__name__, str(e)[:150], flush=True)
        return False

# ---------- 阶段 A 只读预检 ----------
def stage_a():
    print("\n===== 阶段 A · 只读预检（不上力）=====", flush=True)
    rc, o = run("systemctl is-active robotd; systemctl show -p MainPID --value robotd")
    R.set("A_robotd_active", "active" in o.lower(), "robotd=" + o.strip().replace("\n", "/"))

    rc, o = run("ps -eo pid,args | grep '[r]obotd' | head -5")
    ro_ok, ro_det = judge_no_readonly_flag(o)
    R.set("A_no_readonly_flag", ro_ok, ro_det)

    rc, o = run("robotctl health 2>&1", timeout=25)
    health = o.strip()
    print("  --- health 原文 ---\n" + health[:900], flush=True)
    hj = judge_health(health, MIN_VOLT)   # 单一权威判据（degraded/imu/电压 全部严格）
    R.set("A_health_healthy", hj["healthy"],
          health.splitlines()[0][:100] if health else "empty")
    R.set("A_imu_ready", hj["imu_ready"], "health 明确 imu ready 且无 orientation frozen")
    R.set("A_voltage", hj["volt_ok"],
          "volt=%s (min %.1f, candidates=%s)" % (hj["volt"], MIN_VOLT, hj["volt_candidates"]))

    rc, o = run("fuser -v /dev/ttyS2 2>&1", sudo=True)
    ser_ok, ser_det = judge_serial(o)
    R.set("A_serial_exclusive", ser_ok, ser_det)

    rc, o = run("robotctl policy list 2>&1", timeout=25)
    R.set("A_policy_list", judge_policy(rc, o),
          "rc=%d %s" % (rc, o.strip().replace("\n", " ")[:120]))

    # 命令复核（关键：板上版本可能与源码副本不同）
    rc, o = run("robotctl robot --help 2>&1", timeout=20)
    robot_help = o
    rc, o = run("robotctl policy --help 2>&1", timeout=20)
    cmds = judge_cmds(robot_help, o)
    R.set("A_cmd_robot", cmds["robot_ok"], "robot subcmds found: " + ",".join(cmds["robot"]))
    R.set("A_cmd_policy_load", cmds["policy_load"],
          "policy load present" if cmds["policy_load"] else "load MISSING")

    rc, o = run("journalctl -u robotd --since '-120 sec' --no-pager 2>&1 | tail -60", sudo=True)
    bad = [k for k in ("requires FT6", "orientation frozen", "startup_failures") if k.lower() in o.lower()]
    R.set("A_journal_clean", not bad, "bad patterns: " + (",".join(bad) if bad else "none"))
    return R.all_ok()

# ---------- 从 monitor --json 采样（解析函数 import 自 md_state_parse，单一权威） ----------
def sample_state(seconds, interval):
    """开一个 monitor --json 会话读 seconds 秒，返回 (samples, raw_text)。"""
    ch = c.get_transport().open_session()
    ch.exec_command("timeout %d robotctl monitor --json 2>&1" % (seconds + 3))
    buf = b""; t0 = time.time()
    while time.time() - t0 < seconds + 1:
        if ch.recv_ready():
            buf += ch.recv(65536)
        else:
            time.sleep(0.1)
    try:
        ch.close()
    except Exception:
        pass
    out = buf.decode("utf-8", "replace")
    samples = [s for line in out.splitlines() if (s := parse_state_line(line))]
    return samples, out

# ---------- 阶段 B 站立 ----------
def stage_b():
    print("\n===== 阶段 B · 站立（人扶着，先 init 再 enable）=====", flush=True)
    print("⚠️  确认：机器已摆正着地、手扶住但不持续托着、已充电≥%.1fV" % MIN_VOLT, flush=True)
    rc, o = run("sudo robotctl robot init", sudo=True, timeout=30)
    print("  [init] rc=%d %s" % (rc, o.strip()[:400]), flush=True)
    R.set("B_init", rc == 0 and "FT6" not in o, "init rc=%d, no FT6 error" % rc)
    if not R.stages["B_init"][0]:
        safe_off(); return False

    rc, o = run("sudo robotctl robot enable", sudo=True, timeout=20)
    global ENABLED_BY_US
    ENABLED_BY_US = (rc == 0)
    print("  [enable] rc=%d %s" % (rc, o.strip()[:300]), flush=True)
    R.set("B_enable", rc == 0, "enable rc=%d" % rc)
    if not ENABLED_BY_US:
        return False

    print("  [站立观察 %ds，每 %.0fs 采样]..." % (STAND_SEC, SAMPLE_INTERVAL), flush=True)
    samples, raw = sample_state(STAND_SEC, SAMPLE_INTERVAL)
    print("  采到 %d 帧（原始前3行）：" % len(samples), flush=True)
    for line in raw.splitlines()[:3]:
        print("    " + line[:220], flush=True)
    tj = judge_tilt(samples, TILT_LIMIT, FALL_LIMIT)   # 单一权威判据（strict 3°，非 45°）
    tilts = [(s["pitch"], s["roll"]) for s in samples if s["pitch"] is not None]
    print("  倾角样例(前5)=%s 峰值=%s° fallen帧=%d picked帧=%d verdict=%s" %
          ([(round(p, 2), round(r, 2)) for p, r in tilts[:5]],
           ("%.2f" % tj["max_tilt"]) if tj["max_tilt"] is not None else "None",
           tj.get("fallen_n", 0), tj.get("picked_n", 0), tj["verdict"]), flush=True)
    if tj["verdict"] == "UNVERIFIED":
        R.set("B_tilt", False, tj["reason"] + " -> 拒绝进 C")
        safe_off(); return False
    R.set("B_no_fall", tj["no_fall"],
          "fallen=%d picked_up=%d" % (tj["fallen_n"], tj["picked_n"]))
    R.set("B_tilt_within", tj["within"],
          "max|tilt|=%s° (strict limit %.1f°; 急停线 %.1f°)" %
          (("%.2f" % tj["max_tilt"]) if tj["max_tilt"] is not None else "None",
           TILT_LIMIT, FALL_LIMIT))
    if tj["emergency"]:
        print("  🔴 触发急停阈值（fallen / picked_up / >%.0f°）-> robot enable --off" % FALL_LIMIT,
              flush=True)
        safe_off()
    return tj["verdict"] == "PASS"

# ---------- 阶段 C 迈步 ----------
def stage_c():
    print("\n===== 阶段 C · 迈步（低速短距，位移跨度判据）=====", flush=True)
    b_ok = R.stages.get("B_tilt_within", (False,))[0] and R.stages.get("B_no_fall", (False,))[0]
    if not b_ok:
        R.set("C_precondition", False, "阶段B未全过（倾角/fallen/picked_up），拒绝迈步")
        return False
    # 🔴 一手确认（cheatsheet + main.rs RobotCommand）：robotctl 没有下发速度的命令，
    #    走路速度来自手柄摇杆。CLI 只有 `robot do <skill>` 一次性技能。不自造 --velocity。
    print("  ⚠️  速度由手柄摇杆下发（CLI 无 velocity 命令）。请你低速轻推左摇杆前进，", flush=True)
    print("      人扶在旁、随时准备松手（deadman）或 Start 按住 1.5s 受控回 HOME。", flush=True)
    print("      脚本只采 odom 跨度 + fallen，不发任何速度指令。", flush=True)
    print("  [采样 %ds，请在此期间轻推摇杆]..." % WALK_SEC, flush=True)
    # 位移跨度用 odom：监测整段的首尾 position
    samples, raw = sample_state(WALK_SEC, 2)
    # 2026-12-03：None 表示字段没采到，不能当「没摔倒」。
    missing_fallen = sum(1 for s in samples if s.get("fallen") is None)
    if missing_fallen:
        R.set("C_no_fall", False, "UNVERIFIED: fallen 缺失 %d 帧（不把缺失当没摔倒）" % missing_fallen)
    else:
        falls = [s for s in samples if s["fallen"] is True]
        R.set("C_no_fall", not falls, "fallen frames=%d" % len(falls))
    dj = judge_displacement(samples, MIN_DISP)   # 单一权威判据（恒0 -> UNVERIFIED）
    if dj["verdict"] == "UNVERIFIED":
        R.set("C_displacement", False, "UNVERIFIED: " + dj["reason"])
    else:
        R.set("C_displacement", dj["verdict"] == "PASS",
              "odom 跨度=%s m (min %.2f，采样%d帧)" %
              (("%.3f" % dj["disp"]) if dj["disp"] is not None else "None",
               MIN_DISP, dj["n"]))
    print("  [迈步原始前3行]", flush=True)
    for line in raw.splitlines()[:3]:
        print("    " + line[:220], flush=True)
    safe_off()  # 迈步结束自动收回（受控，不卸力）
    # 摔倒即失败；位移 UNVERIFIED 不冒充 PASS，返回 False 让汇总里如实显示
    return R.stages["C_no_fall"][0] and R.stages["C_displacement"][0]

ok_final = True
try:
    if STAGE in ("A", "ALL"):
        ok_a = stage_a()
        if not ok_a:
            print("\n[A 未全绿 -> 停止，不进 B/C。先解前置：充电/摆正/查串口]", flush=True)
            sys.exit(4)
    if STAGE in ("B", "ALL"):
        ok_b = stage_b()
        if not ok_b:
            ok_final = False
            if STAGE == "ALL":
                print("\n[B 未通过 -> 不进 C]", flush=True)
                sys.exit(5)
    if STAGE in ("C", "ALL"):
        # 2026-12-03 加固：旧版丢弃 stage_c() 返回值，摔倒/位移 UNVERIFIED 仍 rc=0。
        ok_final = bool(stage_c()) and ok_final
finally:
    if ENABLED_BY_US:
        safe_off()
    try:
        c.close()
    except Exception:
        pass
    print("\n=== 结果汇总 ===", flush=True)
    for k, (ok, detail) in R.stages.items():
        print("  %-24s %s  %s" % (k, "PASS" if ok else "FAIL", detail), flush=True)
    print("DONE stage=%s host=%s (凭据未落盘)" % (STAGE, HOST), flush=True)

# 2026-12-03：B 单跑失败、C/ALL 失败都必须给外层可观测的非零退出码。
sys.exit(0 if ok_final else 6)
