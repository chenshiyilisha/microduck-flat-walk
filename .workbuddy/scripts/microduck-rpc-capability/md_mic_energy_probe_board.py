#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：采集麦克风音频并计算能量(RMS/峰值)，确认 live 链路真的收到声音。

用途：KWS 真人喊话 0 命中时，区分两类根因：
  A) 麦克风没采到人声（arecord/dsnoop 链路给的是静音）→ 能量≈0
  B) 采到了人声但 KWS 没识别（词表/发音/阈值）→ 能量明显>静音基线

流程：先采 3s 静音基线，再采 12s（窗口内请人对麦克风喊话），分段算 RMS/峰值。
纯只读：只调 arecord 读音频到内存，不写文件、不碰 robotd/torque/intent、不设自启。
输出单行 JSON。
"""
import array
import json
import math
import struct
import subprocess
import sys

DEV = "dsnoop:CARD=aic3104,DEV=0"


def capture(seconds, rate=16000):
    """arecord 采 S16_LE mono，返回 f32 幅度样本列表。"""
    p = subprocess.run(
        ["arecord", "-D", DEV, "-f", "S16_LE", "-c", "1", "-r", str(rate), "-q",
         "-d", str(seconds)],
        capture_output=True, timeout=seconds + 20,
    )
    raw = p.stdout
    n = len(raw) // 2
    a = array.array("h")
    a.frombytes(raw[: n * 2])
    return [abs(x) / 32768.0 for x in a], p.returncode, p.stderr.decode("utf-8", "replace")[-200:]


def stats(samples):
    if not samples:
        return {"n": 0, "rms": 0.0, "peak": 0.0}
    rms = math.sqrt(sum(x * x for x in samples) / len(samples))
    return {"n": len(samples), "rms": round(rms, 6), "peak": round(max(samples), 6)}


def main():
    out = {"kind": "MIC_ENERGY_PROBE_BOARD", "device": DEV}
    if "--selftest" in sys.argv:
        checks = []
        s0 = stats([])
        checks.append(("empty", s0["rms"] == 0.0 and s0["n"] == 0, str(s0)))
        s1 = stats([0.0] * 100)
        checks.append(("silence", s1["rms"] == 0.0, str(s1)))
        s2 = stats([0.5] * 100)
        checks.append(("tone", abs(s2["rms"] - 0.5) < 1e-6 and s2["peak"] == 0.5, str(s2)))
        failed = [n for n, ok, _ in checks if not ok]
        for n, ok, d in checks:
            print(("PASS" if ok else "FAIL") + " " + d)
        print("SELFTEST %d/%d PASS" % (len(checks) - len(failed), len(checks)))
        return 2 if failed else 0

    # 静音基线 3s
    base, rc0, err0 = capture(3)
    out["baseline_3s"] = stats(base)
    out["baseline_rc"] = rc0
    # 喊话窗口 12s，按 3s 分段看能量随时间变化
    voice, rc1, err1 = capture(12)
    out["voice_total"] = stats(voice)
    out["voice_rc"] = rc1
    seg = 3 * 16000
    out["voice_segments_3s"] = [stats(voice[i:i + seg]) for i in range(0, len(voice), seg)]
    out["err"] = (err0 + err1)[-200:]
    b = out["baseline_3s"]["rms"]
    out["voice_rms_max"] = max((s["rms"] for s in out["voice_segments_3s"]), default=0.0)
    out["above_baseline"] = round(out["voice_rms_max"] / b, 2) if b > 1e-6 else None
    out["verdict"] = (
        "VOICE_DETECTED" if (b <= 1e-6 and out["voice_rms_max"] > 1e-4) or
        (b > 1e-6 and out["voice_rms_max"] > b * 2) else "NO_VOICE_ENERGY"
    )
    out["note"] = ("能量只证明麦克风收到声压变化，不证明是keyword人声；"
                   "VOICE_DETECTED 后仍 0 命中则指向词表/发音/阈值；纯只读未接线到动作。")
    out["safety"] = {"sets_autostart": False, "touches_robotd": False,
                     "touches_torque": False, "sends_intent": False, "writes_file": False}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
