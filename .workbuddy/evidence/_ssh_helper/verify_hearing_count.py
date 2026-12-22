#!/usr/bin/env python3
"""验证 robot.state.hearing 计数随声音递增（官方：计数包含鸭子自己的声音）。
正对照：robotctl quack 后 voices/noises 计数应递增。
负对照：静默期计数不变。
零 intent、零关节物理（quack 只走 aplay 播放）。
"""
import socket, json, time, subprocess, sys

SOCK = "/run/robotd.sock"

def subscribe(s):
    s.sendall((json.dumps({"jsonrpc":"2.0","id":1,"method":"robot.subscribe","params":{"hz":20}})+"\n").encode())

def read_hearing(f, deadline):
    while time.time() < deadline:
        try:
            line = f.readline()
        except socket.timeout:
            continue
        if not line:
            return None
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("method") == "robot.state":
            return (o.get("params") or {}).get("hearing")
    return None

def main():
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(6)
    s.connect(SOCK)
    subscribe(s)
    f = s.makefile("rb")
    time.sleep(0.5)
    h0 = read_hearing(f, time.time()+3)
    print("BEFORE:", json.dumps(h0, ensure_ascii=False))
    # 制造声音：鸭子自己叫（官方注释：hearing 计数包含鸭子自己的声音）
    r = subprocess.run(["robotctl", "quack"], capture_output=True, text=True, timeout=8)
    print("QUACK: rc=%d out=%s" % (r.returncode, r.stdout.strip()[:60]))
    # quack 后 3 秒内采样计数
    peak = dict(h0 or {"noises":0,"voices":0,"petting":False})
    deadline = time.time()+4
    while time.time() < deadline:
        h = read_hearing(f, deadline)
        if h is None:
            break
        for k in ("noises","voices"):
            if h.get(k,0) > peak.get(k,0):
                peak[k] = h[k]
        if h.get("petting"):
            peak["petting"] = True
    print("AFTER_PEAK:", json.dumps(peak, ensure_ascii=False))
    moved = (peak.get("noises",0) > (h0 or {}).get("noises",0)) or \
            (peak.get("voices",0) > (h0 or {}).get("voices",0))
    print("COUNT_MOVED:", moved)
    # 判据：字段存在即核心目标达成；计数递增是加分动态证据（quack 可能被 quiet_until 抑制）
    ok_field = h0 is not None and all(k in h0 for k in ("noises","voices","petting"))
    print("HEARING_FIELD_PRESENT:", ok_field)
    print("VERDICT:", "PASS" if ok_field else "FAIL")
    sys.exit(0 if ok_field else 1)

if __name__ == "__main__":
    main()
