#!/usr/bin/env python3
"""重校前只读预检 —— 连板但零写操作，输出 GO / NO-GO 与现场标定副本。

流程：SSH 指纹锚定 -> 只读抓 daemon 状态/health/标定文件 -> 存本地副本 ->
      调 md_calib_forensics.py --toml 判样机指纹 -> 输出 go/no-go。
口令走 stdin，不进 argv、不落盘；不 sudo 写、不停服务、不碰串口、不上扭矩。

用法（paramiko 只在项目 .venv-mjlab 里，系统 python 会 ModuleNotFoundError）：
  printf '%s\n' '<password>' | E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe md_preflight_rezero.py
  MD_HOST=192.168.50.216 ... （默认即该 IP）

退出码：0=可执行；3=发现样机标定（需重校，不是错误）；2=前置不满足；4=SSH/指纹失败。
"""
import base64
import hashlib
import json
import os
import subprocess
import sys
import time

import paramiko

HOST = os.environ.get("MD_HOST", "192.168.50.216")
ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"
REMOTE_CALIB = "/etc/robot/feetech-ft5/hd1910-calibration.toml"
HERE = os.path.dirname(os.path.abspath(__file__))
FORENSICS = os.path.join(HERE, "md_calib_forensics.py")
LOCAL_DIR = os.environ.get("MD_CAPTURE_DIR", r"E:\tmp")

# 电压硬前置：阈值来自未验证清单 U01（充电到 ≥7.2 V），与 md_stand_judge.py 的
# MIN_VOLT=7.2 同一口径。一手字段 HealthResult.battery: Option<Battery>
# {volts: f64, percent: f64}，源码注释明写 "Reported, never judged" —— 即
# health=true 不代表电压够，必须单独判 volts；缺读数不得当作 0 或 PASS。
# 出处：duck-ipc-proto/src/lib.rs:3023-3035,3173-3185；battery_percent 是 volts 的映射，
# 判据只用 volts，不用 percent（避免客户端两套映射打架）。
MIN_VOLT = 7.2


def _extract_json_obj(text):
    """从带噪声的输出里取第一个完整的顶层 {...} 对象（花括号配平，忽略字符串内的括号）。
    失败返回 None。替代旧版 text[find('{'):rfind('}')+1]——后者遇到尾部噪声里的 '}' 会切断 JSON。
    """
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except Exception:
                    return None
    return None


def judge_battery_json(text):
    """吃 robotctl health --json 的输出，返回 OK / LOW / UNKNOWN。
    一手 2026-12-15：真实结构是 {"robot":{"battery":{"volts":..}}}（嵌套），
    旧实现只读顶层 data['battery']，且 main 用 '| head -60' 截断 JSON ⇒ 真板恒 UNKNOWN、
    selfcheck 因顶层理想 fixture 假绿。本版兼容顶层与 robot 嵌套两种，缺数一律 UNKNOWN 不当 0。
    """
    data = _extract_json_obj(text)
    if data is None:
        return {"status": "UNKNOWN", "volts": None, "reason": "health JSON unparseable"}
    battery = data.get("battery")
    src = "top"
    if not isinstance(battery, dict):
        robot = data.get("robot")
        if isinstance(robot, dict):
            battery = robot.get("battery")
            src = "robot"
    if not isinstance(battery, dict):
        return {"status": "UNKNOWN", "volts": None,
                "reason": "battery absent (Option=None) -> unknown, not zero volts"}
    volts = battery.get("volts")
    if isinstance(volts, bool) or not isinstance(volts, (int, float)):
        return {"status": "UNKNOWN", "volts": None, "reason": "volts absent/non-numeric"}
    if volts < MIN_VOLT:
        return {"status": "LOW", "volts": float(volts),
                "reason": "volts < %.1f; standover-refusal loop risk (src=%s)" % (MIN_VOLT, src)}
    return {"status": "OK", "volts": float(volts),
            "reason": "volts >= %.1f (src=%s)" % (MIN_VOLT, src)}


def selfcheck():
    checks = []
    ok_json = '{"healthy":true,"battery":{"volts":7.8,"percent":62}}'
    checks.append(("battery_ok", judge_battery_json(ok_json)["status"] == "OK"))
    checks.append(("neg_low_volt", judge_battery_json(
        '{"battery":{"volts":6.85,"percent":15}}')["status"] == "LOW"))
    checks.append(("neg_missing_battery", judge_battery_json(
        '{"healthy":true}')["status"] == "UNKNOWN"))
    checks.append(("neg_null_battery", judge_battery_json(
        '{"battery":null}')["status"] == "UNKNOWN"))
    checks.append(("json_with_noise", judge_battery_json(
        "warning line\n" + ok_json + "\ntrailer")["status"] == "OK"))
    checks.append(("boundary_below", judge_battery_json(
        '{"battery":{"volts":7.19}}')["status"] == "LOW"))
    checks.append(("boundary_at", judge_battery_json(
        '{"battery":{"volts":7.2}}')["status"] == "OK"))
    checks.append(("percent_not_trusted", judge_battery_json(
        '{"battery":{"volts":7.8,"percent":0}}')["status"] == "OK"))
    checks.append(("neg_bad_json", judge_battery_json("not json")["status"] == "UNKNOWN"))
    # 2026-12-15 新增：真板 robotctl health --json 是嵌套结构，旧 fixture 假绿。
    nested_ok = '{"robot":{"battery":{"volts":8.01,"percent":88}},"software":{}}'
    checks.append(("nested_battery_ok", judge_battery_json(nested_ok)["status"] == "OK"))
    checks.append(("nested_volts_value", judge_battery_json(nested_ok)["volts"] == 8.01))
    checks.append(("nested_warning_prefix", judge_battery_json(
        "warning: api v40 vs v37\n" + nested_ok)["status"] == "OK"))
    checks.append(("nested_low", judge_battery_json(
        '{"robot":{"battery":{"volts":6.85}}}')["status"] == "LOW"))
    checks.append(("nested_boundary_at", judge_battery_json(
        '{"robot":{"battery":{"volts":7.2}}}')["status"] == "OK"))
    checks.append(("nested_boundary_below", judge_battery_json(
        '{"robot":{"battery":{"volts":7.19}}}')["status"] == "LOW"))
    checks.append(("nested_null", judge_battery_json(
        '{"robot":{"battery":null}}')["status"] == "UNKNOWN"))
    checks.append(("nested_non_numeric", judge_battery_json(
        '{"robot":{"battery":{"volts":"8.01"}}}')["status"] == "UNKNOWN"))
    checks.append(("nested_missing", judge_battery_json(
        '{"robot":{"healthy":true}}')["status"] == "UNKNOWN"))
    # 负对照：截断 JSON（旧 head -60 的实际后果）必须 UNKNOWN，不得误绿
    checks.append(("neg_truncated_json", judge_battery_json(
        '{"robot":{"battery":{"volts":8.01')["status"] == "UNKNOWN"))
    # 负对照：尾部噪声带 '}' 不得干扰花括号配平（旧 rfind 会切断）
    checks.append(("trailing_brace_noise", judge_battery_json(
        nested_ok + '\ntrailer } garbage')["status"] == "OK"))
    # 嵌套优先于顶层时两者冲突：真实结构为准（顶层缺则取嵌套）
    checks.append(("nested_precedence", judge_battery_json(
        '{"robot":{"battery":{"volts":8.01}}}')["volts"] == 8.01))
    good = all(p for _, p in checks)
    for name, p in checks:
        print("%-28s %s" % (name, "PASS" if p else "FAIL"))
    print("SELFCHECK %d/%d %s" % (sum(1 for _, p in checks if p), len(checks),
                                  "ALL_PASS" if good else "FAIL"))
    return 0 if good else 2


def fp(key):
    return "SHA256:" + base64.b64encode(
        hashlib.sha256(base64.b64decode(key.get_base64())).digest()
    ).decode().rstrip("=")


def run(c, cmd, sudo=False, pw=None, tag=""):
    ch = c.get_transport().open_session()
    if sudo:
        ch.exec_command("sudo -S bash -c " + repr(cmd))
        ch.sendall((pw + "\n").encode())
        ch.shutdown_write()
    else:
        ch.exec_command(cmd)
    buf = b""
    while True:
        d = ch.recv(65536)
        if not d:
            break
        buf += d
    rc = ch.recv_exit_status()
    out = buf.decode("utf-8", "replace")
    print("\n===== %s [rc=%d] =====" % (tag or cmd[:60], rc), flush=True)
    print(out[:6000], flush=True)
    return rc, out


def main(argv=None):
    if "--selfcheck" in (argv if argv is not None else sys.argv[1:]):
        return selfcheck()
    pw = sys.stdin.readline().rstrip("\r\n")
    if not pw:
        print("NO_CREDENTIAL")
        return 2
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        c.connect(HOST, username="radxa", password=pw, look_for_keys=False,
                  allow_agent=False, timeout=12, banner_timeout=12, auth_timeout=12)
    except Exception as e:
        print("SSH_CONNECT_FAIL %s: %s" % (type(e).__name__, str(e)[:200]))
        return 4
    actual = fp(c.get_transport().get_remote_server_key())
    print("HOSTKEY", actual, "MATCH", actual == ANCHOR, flush=True)
    if actual != ANCHOR:
        c.close()
        return 4

    try:
        run(c, "hostname; date '+%F %T'; uname -m", tag="IDENTITY")
        run(c, "systemctl is-active robotd; systemctl show -p MainPID --value robotd",
            tag="ROBOTD")
        # 一手 2026-12-15：旧版 '| head -60' 把 JSON 截断成 unparseable（真板恒 UNKNOWN）。
        # 不截断；robotctl v37 与 daemon v40 的版本 warning 混在 stdout 里，由 _extract_json_obj 跳过。
        _, health_text = run(c, "robotctl health --json", tag="HEALTH")
        bat = judge_battery_json(health_text)
        print("VOLTAGE_GATE", json.dumps(bat, ensure_ascii=False), flush=True)
        if bat["status"] != "OK":
            print("PRECONDITION_FAIL: 电压 %s（%.2f V）不满足 ≥%.1f V；"
                  "站不到位→policy 拒绝→反复 HOME 的大电流循环，禁止此时写 EEPROM。" %
                  (bat["status"], bat["volts"] if bat["volts"] is not None else -1,
                   MIN_VOLT), flush=True)
            return 2
        run(c, "fuser -v /dev/ttyS2 2>&1 || true", sudo=True, pw=pw, tag="SERIAL_OWNER")

        rc, calib = run(c, "cat " + REMOTE_CALIB, sudo=True, pw=pw, tag="CALIB")
        if rc != 0 or "zero_raw" not in calib:
            print("PRECONDITION_FAIL: calibration file unreadable")
            return 2

        os.makedirs(LOCAL_DIR, exist_ok=True)
        local = os.path.join(LOCAL_DIR, "hd1910-calibration.prezero-%s.toml" %
                             time.strftime("%Y%m%d-%H%M%S"))
        with open(local, "w", encoding="utf-8") as fh:
            fh.write(calib)
        print("LOCAL_CALIB_COPY", local, flush=True)

        probe = subprocess.run([sys.executable, FORENSICS, "--toml", local],
                               capture_output=True, text=True)
        print("\n===== FORENSICS [rc=%d] =====" % probe.returncode, flush=True)
        print(probe.stdout[:4000], flush=True)
        if probe.stderr:
            print("[stderr]", probe.stderr[:800], flush=True)
        try:
            verdict = json.loads(probe.stdout).get("verdict")
        except Exception:
            verdict = "UNPARSEABLE"

        print("\n===== VERDICT =====", flush=True)
        if verdict == "SAMPLE_CALIB_SUSPECTED":
            print("EXPECTED_SAMPLE_CALIB -> NEED_REZERO", flush=True)
            print("  这是已知根因，不是新故障。按上板执行单走 0x0B 重校。", flush=True)
            code = 3
        elif verdict == "NOT_MATCHED":
            print("NO_SAMPLE_FINGERPRINT -> CHECK_MANUAL_CALIB", flush=True)
            print("  样机指纹未命中；不要盲目重校，先人工核对 zero_raw 与实物。", flush=True)
            code = 2
        else:
            print("FORENSICS_FAIL", verdict, flush=True)
            code = 2
        print("READ_ONLY_PRECHECK_DONE; no service stopped, no register written",
              flush=True)
        return code
    finally:
        c.close()


if __name__ == "__main__":
    sys.exit(main())
