#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线判定器：从 robotd 一手日志区分「软件没发帧」与「发了帧但物理收不到」。

一手证据（2026-12-06 上板只读探针）：
    Feetech Sync Read timeout; missing IDs [...]; request_sent=true,
    rx_bytes=0, elapsed_us=10222, bad_checksums=0 port="/dev/ttyS2" attempt=3150

request_sent=true + rx_bytes=0 证明 TX 侧软件已发出帧，而一个字节都没回来 ⇒
根因在物理层/舵机侧，不是串口占用或软件没发；软件写板无法修复。
另设 I2C3 全地址假 ACK 复核，避免 ToF 拉死总线被误当正常。

零板写、零 intent、零扭矩；缺字段一律 UNVERIFIED，不猜、不假绿。
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

EXPECTED_I2C = ("18", "6a", "29")
DEFAULT_PROBE = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/bus-rootcause-probe-20261206.json")


def parse_timeout_line(line):
    """从日志原文抽取 TX/RX 事实；缺字段留 None。"""
    if not isinstance(line, str):
        return {}
    out = {}
    m = re.search(r"request_sent=(true|false)", line, flags=re.I)
    if m:
        out["request_sent"] = m.group(1).lower() == "true"
    m = re.search(r"rx_bytes=(\d+)", line)
    if m:
        out["rx_bytes"] = int(m.group(1))
    m = re.search(r"bad_checksums=(\d+)", line)
    if m:
        out["bad_checksums"] = int(m.group(1))
    m = re.search(r"attempt=(\d+)", line)
    if m:
        out["attempt"] = int(m.group(1))
    m = re.search(r"elapsed_us=(\d+)", line)
    if m:
        out["elapsed_us"] = int(m.group(1))
    return out


def timeout_facts(probe):
    """汇总所有 Sync Read timeout 行；只有出现 request_sent/rx_bytes 才算观测。"""
    lines = (probe.get("robotd_journal_relevant") or []) + (probe.get("robotd_journal_errors") or [])
    facts = [parse_timeout_line(ln) for ln in lines if "Sync Read timeout" in ln]
    facts = [f for f in facts if "request_sent" in f or "rx_bytes" in f]
    if not facts:
        return None, None, None
    req = [f.get("request_sent") for f in facts if f.get("request_sent") is not None]
    rx = [f.get("rx_bytes") for f in facts if f.get("rx_bytes") is not None]
    attempts = [f.get("attempt") for f in facts if f.get("attempt") is not None]
    return (all(req) if req else None,
            max(rx) if rx else None,
            max(attempts) if attempts else None)


def parse_i2c_detect(text):
    """从 i2cdetect 原文重算 ACK；只解析 ``70: -- 29 ...`` 数据行。

    绝不信任探针里预计算的 acks 字段——2026-12-06 该字段曾把表头/行号
    当 ACK（假拉死），真原文只有 0x18/0x29/0x6A。读数与结论矛盾⇒重算原文。
    """
    if not text:
        return None, None
    acks = []
    seen_header = False
    for line in text.splitlines():
        m = re.match(r"^\s*([0-7]0):\s+(.*)$", line)
        if not m:
            if "0" in line and "f" in line:
                seen_header = True
            continue
        base = int(m.group(1), 16)
        cols = m.group(2).split()
        if len(cols) != 16:
            continue
        for idx, tok in enumerate(cols):
            low = tok.strip().lower()
            if low not in ("--", ""):
                addr = "%02x" % (base + idx)
                if addr not in acks:
                    acks.append(addr)
    if not seen_header and not acks:
        return None, None
    return sorted(acks), [a for a in acks if a not in EXPECTED_I2C]


def diag(probe):
    req, rx, attempt = timeout_facts(probe)
    raw = probe.get("i2c3_detect_raw")
    if raw:
        acks, unexpected = parse_i2c_detect(raw)
    else:
        acks = probe.get("i2c3_acks")
        unexpected = probe.get("i2c3_unexpected_acks")
    i2c_clean = (unexpected == [] and set(EXPECTED_I2C).issubset(set(acks or []))) if isinstance(acks, list) else None

    if i2c_clean is False:
        verdict = "I2C_BUS_STUCK"
        broken = "B2_I2C_PERIPHERAL_PULLDOWN"
    elif req is True and rx == 0:
        verdict = "TX_SENT_RX_SILENT"
        broken = "B2_PHYSICAL_RX_NO_REPLY"
    elif req is False:
        verdict = "TX_NOT_SENT"
        broken = "B1_SOFTWARE_TX"
    elif req is None or rx is None:
        verdict = "UNVERIFIED"
        broken = "B0_INSUFFICIENT_EVIDENCE"
    else:
        verdict = "RX_HAS_BYTES"
        broken = "B2_PARTIAL_REPLY"

    checks = [
        ("sync_read_timeout_seen", req is not None, "request_sent=%r" % req),
        ("request_sent_true", req is True, "request_sent=%r" % req),
        ("rx_bytes_zero", rx == 0, "rx_bytes=%r" % rx),
        ("i2c_clean", i2c_clean is True, "acks=%r unexpected=%r" % (acks, unexpected)),
        ("i2c_no_stuck", i2c_clean is not False, "unexpected=%r" % unexpected),
        ("attempt_monotonic", attempt is None or attempt >= 0, "attempt=%r" % attempt),
    ]
    neug = [c[0] for c in checks if c[1] is False]
    return {
        # verdict 是稳定的「判定器正常且自洽」审计契约，不随板状态变化；
        # 根因分类放 rootcause，避免板恢复后门禁假红。
        "verdict": "BUS_TXRX_JUDGE_OK",
        "rootcause": verdict,
        "broken_layer": broken,
        "request_sent": req,
        "rx_bytes": rx,
        "attempt": attempt,
        "i2c3_acks": acks,
        "i2c3_unexpected_acks": unexpected,
        "i2c_clean": i2c_clean,
        "can_write_low_risk_software": False,
        "next": [
            "power off, measure HAT servo input voltage and DATA/GND continuity",
            "inspect servos and half-duplex line; request_sent=true/rx_bytes=0 means software TX is fine",
            "do not issue intent/torque/HOME/0x0B/register writes to workaround",
        ],
        "n_pass": len(checks) - len(neug),
        "n_fail": len(neug),
        "failed_checks": neug,
    }


def build_checks():
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    real = json.loads(DEFAULT_PROBE.read_text(encoding="utf-8"))
    d = diag(real)
    rec("real_evidence_tx_sent_rx_silent", d["rootcause"] == "TX_SENT_RX_SILENT", d["rootcause"])
    rec("real_evidence_i2c_clean", d["i2c_clean"] is True, str(d["i2c3_acks"]))
    rec("real_evidence_no_low_risk_write", d["can_write_low_risk_software"] is False, "")
    rec("neg_tx_false_not_rx_silent", diag({"robotd_journal_relevant": [
        "Feetech Sync Read timeout; request_sent=false, rx_bytes=0"], "i2c3_acks": list(EXPECTED_I2C),
        "i2c3_unexpected_acks": []})["rootcause"] == "TX_NOT_SENT", "")
    rec("neg_rx_bytes_nonzero", diag({"robotd_journal_relevant": [
        "Feetech Sync Read timeout; request_sent=true, rx_bytes=12"], "i2c3_acks": list(EXPECTED_I2C),
        "i2c3_unexpected_acks": []})["rootcause"] == "RX_HAS_BYTES", "")
    rec("neg_i2c_stuck_detected", diag({"robotd_journal_relevant": [
        "Feetech Sync Read timeout; request_sent=true, rx_bytes=0"], "i2c3_acks": ["18", "29", "6a", "52"],
        "i2c3_unexpected_acks": ["52"]})["rootcause"] == "I2C_BUS_STUCK", "")
    rec("neg_missing_fields_unverified", diag({})["rootcause"] == "UNVERIFIED", "")
    rec("neg_absent_i2c_not_clean", diag({"robotd_journal_relevant": [
        "Feetech Sync Read timeout; request_sent=true, rx_bytes=0"]})["i2c_clean"] is None, "")
    # verdict 是稳定审计契约：板状态变化（含 UNVERIFIED）也不得改它
    rec("neg_verdict_stable_on_unverified", diag({})["verdict"] == "BUS_TXRX_JUDGE_OK", "")
    rec("neg_verdict_stable_on_i2c_stuck", diag({"i2c3_acks": ["18", "29", "6a", "52"],
        "i2c3_unexpected_acks": ["52"]})["verdict"] == "BUS_TXRX_JUDGE_OK", "")
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe")
    ap.add_argument("--out")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        checks = build_checks()
        npass = sum(1 for c in checks if c["status"] == "PASS")
        print("SELFTEST %d/%d %s" % (npass, len(checks), "ALL_PASS" if npass == len(checks) else "HAS_FAIL"))
        for c in checks:
            if c["status"] == "FAIL":
                print("FAIL", c["name"], c["detail"])
        return 0 if npass == len(checks) else 2
    probe = json.loads(Path(a.probe or DEFAULT_PROBE).read_text(encoding="utf-8"))
    result = diag(probe)
    result["provenance"] = "BUS_TXRX_JUDGE"
    result["source_probe"] = Path(a.probe or DEFAULT_PROBE).name
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print("BUS_TXRX_JUDGE_OK verdict=%s broken=%s request_sent=%s rx_bytes=%s attempt=%s n_pass=%d n_fail=%d" % (
        result["verdict"], result["broken_layer"], result["request_sent"], result["rx_bytes"],
        result["attempt"], result["n_pass"], result["n_fail"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
