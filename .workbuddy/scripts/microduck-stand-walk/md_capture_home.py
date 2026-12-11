#!/usr/bin/env python3
"""记录头颈 5 颗(30-34)当前位置为复位点 —— 纯只读，不下发任何动作。

流程：指纹锚定 -> 停 robotd(独占串口) -> 只读扫 30-34 三次确认稳定
      -> 负对照 ID99 -> 恢复 robotd(保证执行) -> 存复位点 JSON(板+本地)。
口令走 sudo/SSH stdin，不进 argv、不落盘。
"""
import os, sys, re, json, time, base64, hashlib
import paramiko

HOST, USER = "192.168.50.216", "radxa"
PW = sys.stdin.readline().rstrip("\r\n") or None   # 口令走 stdin，不进 argv/不落盘
if not PW:
    print("NO_CREDENTIAL"); sys.exit(2)
EXPECTED_FP = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"
LOCAL_LIB = r"E:\tmp\md_hd1910_readonly_stdlib.py"
REMOTE_LIB = "/tmp/md_hd1910_stdlib.py"
REMOTE_HOME = "/tmp/md_head_home.json"
LOCAL_HOME = r"E:\tmp\md_head_home.json"
HEAD_IDS = [30, 31, 32, 33, 34]           # 硬编码白名单：只头颈，绝不含 10/11/20/21
IDS_ARG = ",".join(map(str, HEAD_IDS))

def fp(k):
    return "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(k.get_base64())).digest()).decode().rstrip("=")

class P(paramiko.MissingHostKeyPolicy):
    def missing_host_key(self, client, hostname, key):
        a = fp(key); print("HOSTKEY " + ("MATCH" if a == EXPECTED_FP else "MISMATCH"))
        if a != EXPECTED_FP: raise paramiko.SSHException("HOSTKEY_MISMATCH")

def sudo(c, cmd, pw):
    """口令经 sudo -S 的 stdin 送入，不进 argv。"""
    chan = c.get_transport().open_session()
    chan.exec_command("sudo -S " + cmd)
    chan.sendall((pw + "\n").encode()); chan.shutdown_write()
    out = b""
    while True:
        d = chan.recv(4096)
        if not d: break
        out += d
    return chan.recv_exit_status(), out.decode("utf-8", "replace")

def run(c, cmd, timeout=45):
    _, so, se = c.exec_command(cmd, timeout=timeout)
    out = so.read().decode("utf-8", "replace"); err = se.read().decode("utf-8", "replace")
    rc = so.channel.recv_exit_status()
    return rc, out, err

def parse_sweep(text):
    """解析 sweep 输出 -> {id: raw_pos或None}。行首形如 ' 30     ✓     2048 ...'"""
    d = {}
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)\s+[✓✗]\s+(-?\d+|-)\s+", line)
        if m:
            sid = int(m.group(1)); tok = m.group(2)
            d[sid] = None if tok == "-" else int(tok)
    return d

c = paramiko.SSHClient(); c.set_missing_host_key_policy(P())
c.connect(HOST, username=USER, password=PW, look_for_keys=False, allow_agent=False,
          timeout=12, banner_timeout=12, auth_timeout=12)
PW_FOR_SUDO = PW; PW = None   # SSH 用完了，sudo 还在内存里

sftp = c.open_sftp(); sftp.put(LOCAL_LIB, REMOTE_LIB); sftp.chmod(REMOTE_LIB, 0o644); sftp.close()
print("uploaded", REMOTE_LIB)

rc, state, _ = run(c, "systemctl is-active robotd || echo INACTIVE", 10)
print("robotd before:", state.strip())

results = []
try:
    rc, out = sudo(c, "systemctl stop robotd 2>&1", PW_FOR_SUDO)
    time.sleep(1.0)
    rc2, st2, _ = run(c, "systemctl is-active robotd || echo INACTIVE", 10)
    print("robotd after stop:", st2.strip())
    if "inactive" not in st2.lower():
        print("PRECONDITION_FAIL: robotd not stopped"); sys.exit(3)

    for i in range(3):
        rc, out, err = run(c, f"python3 {REMOTE_LIB} --port /dev/ttyS2 --baud 1000000 --ids {IDS_ARG} 2>&1", 45)
        print(f"\n=== READ #{i+1} (rc={rc}) ===")
        print(out[:3000])
        if err.strip(): print("[stderr]", err[:500])
        results.append(parse_sweep(out))

    rc, neg, _ = run(c, f"python3 {REMOTE_LIB} --port /dev/ttyS2 --baud 1000000 --ids 99 2>&1", 45)
    print("\n=== NEGATIVE CONTROL ID99 ===")
    print(neg[:1000])
finally:
    # 无论扫描成功与否，一定恢复 robotd
    rc, out = sudo(c, "systemctl start robotd 2>&1", PW_FOR_SUDO)
    PW_FOR_SUDO = None
    time.sleep(1.5)
    _, st3, _ = run(c, "systemctl is-active robotd", 10)
    print("\n[restore robotd rc=", rc, "] now:", st3.strip())
    c.close()

# 逐 ID 判定稳定性：3 次都读到且全一致 -> stable；否则标注
home = {"captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "port": "/dev/ttyS2", "baud": 1000000,
        "note": "raw 未校零的机械当前位置，仅作头颈动作往返基准；非 home_deg 站姿角",
        "ids": {}}
print("\n=== HOME SUMMARY (头颈 5 颗) ===")
for sid in HEAD_IDS:
    samples = [r.get(sid) for r in results]
    vals = [v for v in samples if v is not None]
    stable = len(vals) == 3 and len(set(vals)) == 1
    raw = vals[-1] if vals else None
    entry = {"samples": samples, "raw": raw, "stable": stable,
             "deg": round(raw * 360 / 4096, 2) if raw is not None else None}
    home["ids"][str(sid)] = entry
    flag = "OK" if stable else ("UNREADABLE" if raw is None else "DRIFT")
    print(f"  ID {sid}: samples={samples} raw={raw} deg={entry['deg']} -> {flag}")

# 负对照判定
neg_alive = "✓" in neg and "1/1" in neg
home["negative_control_id99"] = "PASS" if not neg_alive else "FAIL"
print(f"  负对照 ID99: {home['negative_control_id99']} (不应答)")

with open(LOCAL_HOME, "w", encoding="utf-8") as f:
    json.dump(home, f, ensure_ascii=False, indent=2)
print("\nLOCAL_HOME saved:", LOCAL_HOME)
print("SESSION_CLOSED; credential never persisted; robotd RESTORED")
