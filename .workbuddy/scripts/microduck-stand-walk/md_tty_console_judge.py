#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ttyS2 console/getty 占用判定器（离线吃板上只读探针 JSON，零板写）。

一手依据（2026-12-06 查证）：
- Radxa 官方 ZERO 3 hardware-interface：UART2_M0（Pin8/Pin10 = /dev/ttyS2）
  是 debug serial / U-Boot console，默认 1500000n8，不建议当普通 UART。
- 同页给出正常使用该口的条件：更新系统/bootloader、把 /etc/default/u-boot
  prompt/timeout 设 0 并 u-boot-update；本判定器只核查运行期内核 console
  与 getty，不替用户改 bootloader。
- 开源踩坑记录：kernel console 或 agetty 蹲在 ttyS2 时，舵机 Sync Read
  全 ID 超时且 rx_bytes=0，与当前现象同形，必须先排除再判硬件域。

铁律：UNVERIFIED≠PASS；缺字段留 None/SKIP，不把没观测当无冲突；
本工具不连板、不认证、不写板、不发 intent。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVID = HERE.parents[1] / "evidence"
DEFAULT_PROBE = EVID / "tty-console-probe-20261206.json"
DEFAULT_OUT = EVID / "tty-console-judge.json"

WRITE_TOKENS = ("systemctl", "u-boot-update", "set_torque", "robot.enable", "0x0B", "HOME")


def lines(probe, path):
    v = (probe.get("boot_files") or {}).get(path)
    return v if isinstance(v, list) else []


def diag(probe):
    """纯函数：按运行期证据判定 ttyS2 是否被 console/getty 占用。"""
    tokens = probe.get("console_tokens")
    dmesg = probe.get("dmesg_tty_console_lines")
    getty = probe.get("getty_processes")
    active = str(probe.get("serial_getty_active") or "")
    enabled = str(probe.get("serial_getty_enabled") or "")

    kernel_console_ttys2 = isinstance(tokens, list) and any(
        str(t).startswith("console=ttyS2") for t in tokens)
    dmesg_console_ttys2 = isinstance(dmesg, list) and any(
        "console [ttyS2]" in line for line in dmesg)
    getty_running = isinstance(getty, list) and len(getty) > 0
    getty_unit = active == "active" or enabled == "enabled"

    armbian = " ".join(lines(probe, "/boot/armbianEnv.txt"))
    extlinux = " ".join(lines(probe, "/boot/extlinux/extlinux.conf"))
    overlay_ok = "uart2-m0" in armbian or "rk3568-uart2-m0.dtbo" in extlinux
    node_seen = isinstance(dmesg, list) and any("ttyS2 at MMIO" in line for line in dmesg)

    observed = (tokens is not None and dmesg is not None and
                probe.get("serial_getty_active") is not None and
                probe.get("serial_getty_enabled") is not None)
    if not observed:
        verdict, next_step = "TTY_CONSOLE_INCONCLUSIVE", (
            "re-probe ttyS2 console/getty: observation incomplete; do not write board")
    elif kernel_console_ttys2 or dmesg_console_ttys2 or getty_running or getty_unit:
        verdict, next_step = "TTY_CONSOLE_OCCUPIED", (
            "do not write board; review ttyS2 console/getty configuration with user approval")
    elif not overlay_ok or not node_seen:
        verdict, next_step = "TTY_OVERLAY_OR_NODE_MISSING", (
            "check rsetup UART2-M0 overlay and /dev/ttyS2; do not write board")
    else:
        verdict, next_step = "TTY_CONSOLE_CLEAR", (
            "console/getty rule-out complete; continue bus-domain diagnosis; do not write board")

    return {
        "verdict": verdict,
        "console_conflict": verdict == "TTY_CONSOLE_OCCUPIED",
        "kernel_console_ttys2": kernel_console_ttys2,
        "dmesg_console_ttys2": dmesg_console_ttys2,
        "getty_running": getty_running,
        "getty_unit": getty_unit,
        "overlay_ok": overlay_ok,
        "ttyS2_node_seen": node_seen,
        "observation_complete": observed,
        "physical_gate_separate": True,
        "next": next_step,
    }


def run(probe, out=None):
    d = diag(probe)
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    add("probe_provenance", probe.get("provenance") == "BOARD_TTY_CONSOLE_READONLY_PROBE",
        str(probe.get("provenance")))
    add("observation_complete", d["observation_complete"] is True,
        str(d["observation_complete"]))
    add("overlay_uart2_present", d["overlay_ok"] is True,
        "armbian/extlinux overlay evidence")
    add("ttyS2_node_seen", d["ttyS2_node_seen"] is True, str(d["ttyS2_node_seen"]))
    add("kernel_console_not_ttys2", d["kernel_console_ttys2"] is False,
        str(probe.get("console_tokens")))
    add("dmesg_no_console_on_ttys2", d["dmesg_console_ttys2"] is False,
        str(d["dmesg_console_ttys2"]))
    add("serial_getty_unit_off", d["getty_unit"] is False,
        "active=%s enabled=%s" % (probe.get("serial_getty_active"),
                                  probe.get("serial_getty_enabled")))
    add("no_getty_process", d["getty_running"] is False, str(d["getty_running"]))
    add("no_console_conflict", d["console_conflict"] is False, str(d["console_conflict"]))
    add("verdict_clear", d["verdict"] == "TTY_CONSOLE_CLEAR", d["verdict"])
    add("next_is_instruction", d["next"].startswith("console/getty rule-out"), d["next"][:60])
    add("next_no_write_token", not any(t in d["next"] for t in WRITE_TOKENS), d["next"][:60])

    n_pass = sum(1 for c in checks if c["status"] == "PASS")
    res = {"verdict": "TTY_CONSOLE_JUDGE_OK", "diag": d, "checks": checks,
           "n_pass": n_pass, "n_fail": len(checks) - n_pass}
    if out:
        p = Path(out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(dict(res, probe=probe), ensure_ascii=False, indent=2),
                     encoding="utf-8")
    return res


def selftest():
    probe = json.loads(DEFAULT_PROBE.read_text(encoding="utf-8"))
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    rec("pos_clear", diag(probe)["verdict"] == "TTY_CONSOLE_CLEAR")
    rec("neg_kernel_console", diag(dict(probe, console_tokens=["console=ttyS2,1500000n8"]))[
        "verdict"] == "TTY_CONSOLE_OCCUPIED")
    rec("neg_dmesg_console", diag(dict(probe, dmesg_tty_console_lines=[
        "printk: console [ttyS2] enabled"]))["verdict"] == "TTY_CONSOLE_OCCUPIED")
    rec("neg_getty_process", diag(dict(probe, getty_processes=["123 agetty ttyS2"]))[
        "verdict"] == "TTY_CONSOLE_OCCUPIED")
    rec("neg_getty_unit", diag(dict(probe, serial_getty_active="active"))[
        "verdict"] == "TTY_CONSOLE_OCCUPIED")
    rec("neg_overlay_absent", diag(dict(probe, boot_files={
        "/boot/armbianEnv.txt": [], "/boot/extlinux/extlinux.conf": []}))[
        "verdict"] == "TTY_OVERLAY_OR_NODE_MISSING")
    rec("neg_observation_missing", diag({"provenance": "BOARD_TTY_CONSOLE_READONLY_PROBE"})[
        "verdict"] == "TTY_CONSOLE_INCONCLUSIVE")
    rec("pos_real_evidence", run(probe)["n_fail"] == 0)

    n_pass = sum(1 for c in checks if c["status"] == "PASS")
    print("SELFTEST %d/%d %s" % (n_pass, len(checks),
                                 "ALL_PASS" if n_pass == len(checks) else "FAIL"))
    for c in checks:
        if c["status"] == "FAIL":
            print("FAIL %s %s" % (c["name"], c["detail"][:80]))
    return 0 if n_pass == len(checks) else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description="ttyS2 console/getty 占用判定（离线、零板写）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--probe", default=str(DEFAULT_PROBE))
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    probe = json.loads(Path(a.probe).read_text(encoding="utf-8"))
    res = run(probe, a.out)
    print("%s %s conflict=%s n_pass=%d n_fail=%d" %
          (res["verdict"], res["diag"]["verdict"], res["diag"]["console_conflict"],
           res["n_pass"], res["n_fail"]))
    print("next: %s" % res["diag"]["next"])
    return 0 if res["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
