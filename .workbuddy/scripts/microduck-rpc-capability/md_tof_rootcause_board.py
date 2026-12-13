#!/usr/bin/env python3
"""板侧只读：抓 ToF 失效定性的三条一手快照（i2cdetect / 0x6a 对照 / journalctl）。

2026-12-13 换电池后复检。三条命令全部只读，不写寄存器/不碰 torque/不发 intent。
据此把 docs/active/microduck-ToF失效根因一手诊断-2026-12-13.md §4 的候选 A/B
从 UNVERIFIED 收敛为定性结论：
- i2cdetect -y 3：0x29 在否（芯片物理应答）；0x6a IMU 在否（总线健康对照）。
- i2cget 0x6a 读真值：全 0 ⇒ 总线被拉死（12-03 那个模式），非 0 ⇒ 总线健康。
- journalctl -u tofd：no ToF sensor=open 失败(强候选A)；lost the sensor/
  stopped answering=取帧循环失败(候选A)；无报错但无帧=候选B(半死占用)。

输出一行 JSON。所有命令 timeout 受限；失败如实标记，不编造。
"""
import json
import re
import subprocess

CMDS = {
    "i2cdetect": ["i2cdetect", "-y", "3"],
    "imu_6a_probe": ["i2cget", "-y", "3", "0x6a", "0x00"],
    "tofd_journal": ["journalctl", "-u", "tofd", "-n", "40", "--no-pager", "-o", "cat"],
    "tofd_active": ["systemctl", "is-active", "tofd"],
}


def run(argv, timeout=8):
    try:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, text=True, errors="replace")
        return {"rc": p.returncode, "out": (p.stdout or "")[:4000],
                "err": (p.stderr or "")[:800]}
    except subprocess.TimeoutExpired:
        return {"rc": -99, "out": "", "err": "TIMEOUT"}
    except Exception as e:
        return {"rc": -98, "out": "", "err": "%s:%s" % (type(e).__name__, str(e)[:120])}


def parse_i2cdetect(out):
    """解析 i2cdetect 表：报告 0x29 / 0x52 / 0x6a / 0x18 是否出现。
    表格里 '--' 表示无应答，'UU' 表示内核占用，十六进制地址表示有应答。"""
    addrs = {}
    for line in out.splitlines():
        m = re.match(r"^\s*([0-9a-f]{2}):\s+(.*)$", line)
        if not m:
            continue
        base = int(m.group(1), 16)
        for i, tok in enumerate(m.group(2).split()):
            if tok == "--":
                continue
            addr = base + i
            if tok == "UU":
                addrs["0x%02x" % addr] = "UU"
            elif re.fullmatch(r"[0-9a-f]{2}", tok):
                addrs["0x%02x" % addr] = "ACK"
    return {k: addrs.get(k, "ABSENT") for k in ("0x29", "0x52", "0x6a", "0x18")}


def classify(snap):
    """据一手快照判候选 A/B/C。返回 (verdict, reason, modes)。

    modes 列出 journal 中出现的**全部**证据模式，避免优先级截断丢信息
    （本次真机同时出现 open 失败与取帧失败两种 A 模式）。纯函数、可负对照。
    """
    addrs = snap["i2cdetect_addrs"]
    imu = snap["imu_6a"]
    journal = snap["journal_low"]
    tof29 = addrs.get("0x29", "ABSENT")
    modes = []
    # 总线拉死模式：0x6a IMU 读全 0（12-03 接错线特征）
    bus_stuck = imu["rc"] == 0 and re.fullmatch(r"0x00", imu["out"].strip())
    if bus_stuck:
        modes.append("BUS_STUCK")
    if "no tof sensor" in journal or "nothing answered" in journal:
        modes.append("A_OPEN_FAIL")
    if "lost the sensor" in journal or "stopped answering" in journal:
        modes.append("A_FRAME_LOSS")

    # 主 verdict 优先级：总线拉死 > open失败 > 取帧失败 > 总线无芯片 > 半死占用 > 不定
    if bus_stuck:
        v, why = "BUS_STUCK", "0x6a 读全0=总线拉死(12-03模式)，非单ToF故障"
    elif "A_OPEN_FAIL" in modes:
        v, why = "CANDIDATE_A_OPEN_FAIL", "open失败(no ToF sensor/nothing answered)=候选A供电/接线"
    elif "A_FRAME_LOSS" in modes:
        v, why = "CANDIDATE_A_FRAME_LOSS", "取帧循环失败(lost/stopped answering)=候选A运行中退化"
    elif tof29 == "ACK":
        v, why = "CANDIDATE_B_OCCUPANCY", "0x29 ACK在总线但无帧无报错=候选B(tofd半死占用)"
    elif tof29 in ("ABSENT", "UU"):
        v, why = "CANDIDATE_A_NO_CHIP", "0x29 %s=芯片不在总线=候选A(未上电/接线/损坏)" % tof29
    else:
        v, why = "INDETERMINATE", "日志与总线快照不足以定性，需现场人工判读"
    return v, why, modes


def selftest():
    """纯函数负对照：改坏判决必红。"""
    checks = []
    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})
    base_imu = {"rc": -98, "out": "", "err": "tool absent"}
    def snap(journal, imu=None, addr="ABSENT"):
        return {"i2cdetect_addrs": {"0x29": addr}, "imu_6a": imu or base_imu,
                "journal_low": journal.lower()}
    # 真绿：open失败
    v, _, m = classify(snap("tofd: no ToF sensor ... nothing answered at 0x52"))
    ck("open_fail", v == "CANDIDATE_A_OPEN_FAIL" and "A_OPEN_FAIL" in m, "open失败→候选A")
    # 真绿：取帧失败
    v, _, m = classify(snap("tofd: lost the sensor error=the sensor stopped answering"))
    ck("frame_loss", v == "CANDIDATE_A_FRAME_LOSS" and "A_FRAME_LOSS" in m, "取帧失败→候选A退化")
    # 负对照：两种模式都在时 modes 必须都列出（不丢信息）——本次真机场景
    v, _, m = classify(snap("lost the sensor stopped answering ... no ToF sensor nothing answered"))
    ck("both_modes_listed", "A_OPEN_FAIL" in m and "A_FRAME_LOSS" in m,
       "两种A模式共存⇒modes全列出(不因优先级丢信息)")
    # 负对照：总线拉死时 0x6a 全0 优先于任何日志
    v, _, m = classify(snap("lost the sensor", imu={"rc": 0, "out": "0x00\n"}))
    ck("bus_stuck_priority", v == "BUS_STUCK" and "BUS_STUCK" in m,
       "0x6a全0⇒总线拉死优先(12-03模式)")
    # 负对照：芯片在总线+无A证据⇒候选B(不得误报A)
    v, _, m = classify(snap("serving tof.stream", addr="ACK"))
    ck("candidate_b", v == "CANDIDATE_B_OCCUPANCY" and not m,
       "0x29 ACK且无A证据⇒候选B，不误报A")
    return checks


def main():
    snap = {"captured": "board", "commands": {}}
    for name, argv in CMDS.items():
        snap["commands"][name] = run(argv)
    snap["i2cdetect_addrs"] = parse_i2cdetect(snap["commands"]["i2cdetect"]["out"])
    snap["imu_6a"] = snap["commands"]["imu_6a_probe"]
    snap["journal_low"] = snap["commands"]["tofd_journal"]["out"].lower()
    snap["tofd_active"] = snap["commands"]["tofd_active"]["out"].strip()
    verdict, reason, modes = classify(snap)
    snap["verdict"] = verdict
    snap["reason"] = reason
    snap["modes"] = modes
    # 保留 journal 全文（4000 上限）供人工复核，避免截断丢证据
    snap["journal_full"] = snap["commands"]["tofd_journal"]["out"]
    del snap["journal_low"]
    print(json.dumps(snap, ensure_ascii=False))


if __name__ == "__main__":
    import sys as _sys
    if "--selftest" in _sys.argv:
        checks = selftest()
        ok = sum(1 for c in checks if c["ok"])
        for c in checks:
            print("[%s] %s: %s" % ("PASS" if c["ok"] else "FAIL", c["name"], c["desc"]))
        print("SELFTEST %d/%d %s" % (ok, len(checks), "ALL_PASS" if ok == len(checks) else "FAIL"))
        _sys.exit(0 if ok == len(checks) else 1)
    main()
