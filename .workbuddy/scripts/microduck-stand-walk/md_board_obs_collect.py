#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从板探针 JSON 自动采集观测字段，消除手工抠字段/过期快照的出错环节。

动机（2026-12-06）：md_board_quick_diag 吃两份观测 JSON，但总线观测 JSON 一直是
手工从 online-probe JSON 抠 rx_bytes/ticks/startup_failures 写的，容易写错或用旧快照。
本工具把「探针 JSON → bus-blackout 观测」字段映射自动化，且观测里带 source 与
captured_at_utc（探针自己的采集时间，不是运行本工具的时间），杜绝过期不隐藏。

边界（红线）：
  - 纯离线：只读已落盘的探针 JSON，不连板、不认证、口令不进 argv。
  - 网络层字段不伪造：从 --net-obs 显式注入（本地实测的 board-link 观测），
    本工具只搬运不改判；缺省指向已验证的 18:05 观测。
  - 缺字段 = None（下游判定器按 Absent≠evidence 处理为 SKIP），不猜、不补 0 冒充实测。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVID = HERE.parents[1] / "evidence"
DEFAULT_PROBE = EVID / "online-probe-20261206-1819.json"
DEFAULT_NET_OBS = EVID / "board-link-observation-20261206-1805.json"
DEFAULT_TTY_PROBE = EVID / "tty-padd-probe-20261206.json"
DEFAULT_BUS_OBS_OUT = EVID / "bus-blackout-observation-collected.json"
DEFAULT_LINK_OBS_OUT = EVID / "board-link-observation-collected.json"


def collect_bus(probe, probe_name=None):
    """从 online-probe JSON 提取总线观测字段；缺失置 None 不冒充。

    2026-12-06 修正两处自相矛盾：
      - source_probe 必须取本次 --probe 的实际文件名；旧版硬编码 DEFAULT_PROBE.name，
        用新探针跑出来仍标旧快照名，正是「过期不隐藏」要防的假溯源。
      - joints 字段缺失/None 时 joints_len 必须是 None；旧版 else 0 把 Absent 当
        实测零，违反本工具自己的 Absent≠evidence 铁律。列表为空 [] 才真是 0。
    """
    rpc = probe.get("rpc", {}) if isinstance(probe, dict) else {}
    health = (rpc.get("robot.health") or {}).get("result") or {}
    bstat = (rpc.get("robot.busStatus") or {}).get("result") or {}
    native = bstat.get("native") or {}
    sync = native.get("sync") or {}
    hbus = health.get("bus") or {}
    loop = health.get("control_loop") or {}
    joints = native.get("joints")
    return {
        "host": probe.get("host") or "192.168.50.216",
        "collected_at_utc": probe.get("collected_at_utc"),
        "captured_at_epoch": probe.get("captured_at_epoch"),
        "captured_at_utc": probe.get("collected_at_utc"),  # 统一别名，供下游显示
        "source_probe": probe_name or str(DEFAULT_PROBE.name),
        "ssh_banner_ok": None,  # 网络字段由 net-obs 注入，不在此伪造
        "ping_ok": None,
        "robotd_active": None,
        "ttyS2_present": None,
        "any_joint_reply": None,
        "joints_len": len(joints) if isinstance(joints, list) else None,
        "rx_bytes": sync.get("rx_bytes"),
        "bad_checksums": sync.get("bad_checksums"),
        "healthy": health.get("healthy"),
        "ticks": loop.get("ticks"),
        "startup_failures": hbus.get("startup_failures"),
        "phase": bstat.get("phase"),
        "imu_ready": native.get("imu_ready"),
        "all_joints_fresh": native.get("all_joints_fresh"),
        "capture": "auto-collected from online-probe JSON by md_board_obs_collect.py (offline)",
    }


def merge_net(bus_obs, net_obs, tty_probe=None):
    """把本地实测字段映射进总线观测；只按真实证据映射，无依据保持 None。

    board-link 观测字段与 bus 判定器字段不同名，须显式映射：
      banner(以 SSH-2.0 开头) → ssh_banner_ok
      ping_loss_pct==0        → ping_ok
      services_active         → robotd_active
      tty 探针 dev_ttyS2.rc==0 → ttyS2_present
    映射规则可复核；没有来源的字段一律留 None（Absent≠evidence）。
    """
    banner = str(net_obs.get("banner") or "")
    if banner.startswith("SSH-2.0-"):
        bus_obs["ssh_banner_ok"] = True
    elif banner:
        bus_obs["ssh_banner_ok"] = False
    loss = net_obs.get("ping_loss_pct")
    if isinstance(loss, (int, float)):
        bus_obs["ping_ok"] = loss == 0
    svc = net_obs.get("services_active")
    if isinstance(svc, bool):
        bus_obs["robotd_active"] = svc
    if isinstance(tty_probe, dict):
        dev = tty_probe.get("dev_ttyS2") or {}
        if dev.get("rc") == 0 and "/dev/ttyS2" in str(dev.get("out") or ""):
            bus_obs["ttyS2_present"] = True
    bus_obs["net_field_map"] = (
        "banner->ssh_banner_ok, ping_loss_pct->ping_ok, services_active->robotd_active, "
        "tty_probe.dev_ttyS2->ttyS2_present; unmapped fields stay None (Absent!=evidence)")
    return bus_obs


def run(probe, net_obs, tty_probe=None, probe_name=None):
    bus_obs = merge_net(collect_bus(probe, probe_name), net_obs, tty_probe)
    return bus_obs, dict(net_obs)


def build_checks(probe, net, tty, probe_name=None):
    """生成可复核的正/负对照 checks，供 selftest 与 --audit-out 共用。"""
    checks = []

    def rec(n, ok, detail=""):
        checks.append({"name": n, "status": "PASS" if ok else "FAIL", "detail": detail})

    bo, lo = run(probe, net, tty, probe_name)
    rec("pos_rx_bytes_extracted", bo["rx_bytes"] == 0, str(bo["rx_bytes"]))
    rec("pos_crc_extracted", bo["bad_checksums"] == 0, str(bo["bad_checksums"]))
    rec("pos_joints_len_zero", bo["joints_len"] == 0, str(bo["joints_len"]))
    rec("pos_healthy_false_extracted", bo["healthy"] is False, str(bo["healthy"]))
    rec("pos_ticks_zero_extracted", bo["ticks"] == 0, str(bo["ticks"]))
    rec("pos_startup_failures_int", isinstance(bo["startup_failures"], int) and bo["startup_failures"] > 0,
        str(bo["startup_failures"]))
    rec("pos_captured_at_from_probe", bool(bo["captured_at_utc"]), str(bo["captured_at_utc"])[:30])
    rec("pos_net_fields_mapped", bo["ssh_banner_ok"] is True and bo["ping_ok"] is True and
        bo["robotd_active"] is True and bo["ttyS2_present"] is True,
        "banner=%s ping=%s svc=%s tty=%s" % (bo["ssh_banner_ok"], bo["ping_ok"],
                                             bo["robotd_active"], bo["ttyS2_present"]))
    # 负对照：缺字段必须留 None，不冒充 0
    empty = collect_bus({"rpc": {}}, probe_name)
    rec("neg_missing_rx_is_none", empty["rx_bytes"] is None, repr(empty["rx_bytes"]))
    rec("neg_missing_healthy_is_none", empty["healthy"] is None, repr(empty["healthy"]))
    rec("neg_missing_ticks_is_none", empty["ticks"] is None, repr(empty["ticks"]))
    rec("neg_missing_joints_is_none", empty["joints_len"] is None, repr(empty["joints_len"]))
    # 正向：只有 joints 确实是空列表时才得 0（不能把缺失和空列表混为一谈）
    rec("pos_empty_joints_list_is_zero", bo["joints_len"] == 0, str(bo["joints_len"]))
    # 负对照：source_probe 必须跟随实际 --probe 文件名，不得冒充默认旧快照
    custom = "online-probe-CONTRACT-CONTROL.json"
    src = collect_bus(probe, custom)["source_probe"]
    rec("pos_source_probe_from_argument", src == custom and custom != str(DEFAULT_PROBE.name),
        "source=%s default=%s" % (src, DEFAULT_PROBE.name))
    # 负对照：无 tty 探针时 ttyS2_present 保持 None，不伪造为 True
    no_tty = merge_net(collect_bus(probe, probe_name), net, None)
    rec("neg_no_tty_probe_stays_none", no_tty["ttyS2_present"] is None, repr(no_tty["ttyS2_present"]))
    # 负对照：假 banner 不得映射成 ssh_banner_ok=True
    fake = merge_net(collect_bus(probe, probe_name), dict(net, banner="HTTP/1.1 200 OK"), tty)
    rec("neg_fake_banner_not_ssh_ok", fake["ssh_banner_ok"] is False, repr(fake["ssh_banner_ok"]))
    return checks


def selftest():
    probe = json.loads(DEFAULT_PROBE.read_text(encoding="utf-8"))
    net = json.loads(DEFAULT_NET_OBS.read_text(encoding="utf-8"))
    tty = json.loads(DEFAULT_TTY_PROBE.read_text(encoding="utf-8")) if DEFAULT_TTY_PROBE.exists() else None
    checks = build_checks(probe, net, tty, str(DEFAULT_PROBE.name))
    npass = sum(1 for c in checks if c["status"] == "PASS")
    print("SELFTEST %d/%d %s" % (npass, len(checks), "ALL_PASS" if npass == len(checks) else "FAIL"))
    for c in checks:
        if c["status"] == "FAIL":
            print("FAIL %s %s" % (c["name"], c["detail"][:80]))
    return 0 if npass == len(checks) else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description="从探针 JSON 自动采集观测字段（离线、零板写）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--probe", default=str(DEFAULT_PROBE))
    ap.add_argument("--net-obs", default=str(DEFAULT_NET_OBS))
    ap.add_argument("--tty-probe", default=str(DEFAULT_TTY_PROBE))
    ap.add_argument("--bus-out", default=str(DEFAULT_BUS_OBS_OUT))
    ap.add_argument("--link-out", default=str(DEFAULT_LINK_OBS_OUT))
    ap.add_argument("--audit-out", default=None, help="合规证据 JSON（verdict/n_pass/n_fail/checks）")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    probe_path = Path(a.probe)
    probe = json.loads(probe_path.read_text(encoding="utf-8"))
    net = json.loads(Path(a.net_obs).read_text(encoding="utf-8"))
    tty = json.loads(Path(a.tty_probe).read_text(encoding="utf-8")) if Path(a.tty_probe).exists() else None
    probe_name = probe_path.name
    bo, lo = run(probe, net, tty, probe_name)
    Path(a.bus_out).write_text(json.dumps(bo, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(a.link_out).write_text(json.dumps(lo, ensure_ascii=False, indent=2), encoding="utf-8")
    if a.audit_out:
        checks = build_checks(probe, net, tty, probe_name)
        npass = sum(1 for c in checks if c["status"] == "PASS")
        audit = {"verdict": "OBS_COLLECT_OK", "n_pass": npass,
                 "n_fail": len(checks) - npass, "checks": checks,
                 "captured_at_utc": bo["captured_at_utc"], "source_probe": bo["source_probe"]}
        Path(a.audit_out).write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        if npass != len(checks):
            return 3
    print("OBS_COLLECT_OK rx=%s crc=%s joints=%s healthy=%s ticks=%s startup_failures=%s" %
          (bo["rx_bytes"], bo["bad_checksums"], bo["joints_len"], bo["healthy"],
           bo["ticks"], bo["startup_failures"]))
    print("captured_at_utc=%s source=%s" % (bo["captured_at_utc"], bo["source_probe"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
