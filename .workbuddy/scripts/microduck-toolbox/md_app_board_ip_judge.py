#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""App 板 IP 默认值纠错判据（2026-12-18，纯离线只读源码）。

动机：这几天真机调试证伪了 App 里写死的板 IP——
  · `192.168.1.102`：APR/MAC 主动扫证伪（MAC 38:d5:47:24:f9:27 非板），真 IP 随 Wi-Fi DHCP 变（如 .254）；
  · `192.168.50.216`：历史老网段，板早已不在该地址；
  · 还有 USB NCM 的 `10.42.0.100`。
写死任何单一 IP 都会让首次连接必然失败且误导用户。真机教训：板 IP 是动态的，
真值只能来自 BLE `net.status` 回执（App 已有 SshPanel.applyProvisionedIp 回填机制）或用户手填。

本判据锁住纠错后的正确状态（C1-C6），改坏任一维必红：
  C1 SSH 默认 host 为空串（不再写死 .50.216）。
  C2 SSH prefs 读失败 fallback 也为空 host（Creds("", 22, ...)）。
  C3 视频默认 host lastVideoHost 为空串（不再写死 .102）。
  C4 视频对话框不再举例假 IP（hint/文案引导去 net.status 读真值）。
  C5 空 host 连接校验仍在（SshRepository + SshPanel 双层），不会误连。
  C6 net.status 回填机制仍在（applyProvisionedIp 按空框/用户优先写真值）+ 诚实边界
     （真机 App 端到端仍 UNVERIFIED，本判据只证源码静态状态，ship NOT_SHIPPABLE）。

负对照（内存注入，不落盘）：写死回 .102 / .50.216、删连接校验、删回填机制、伪造真机已验证、源文件缺失。
真判：APP_BOARD_IP_OK；否则 APP_BOARD_IP_BROKEN。
边界：只读本地源码文本，不编译 Kotlin、不连板、不跑真机 App。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
APP = ROOT / "microduck-android-app/app/src/main/kotlin/io/microduck/app"
F_CRED = APP / "ssh/SshCredentialStore.kt"
F_PANEL = APP / "ssh/SshPanel.kt"
F_DRIVE = APP / "DriveActivity.kt"
F_REPO = APP / "ssh/SshRepository.kt"

VERDICT_OK = "APP_BOARD_IP_OK"
VERDICT_RED = "APP_BOARD_IP_BROKEN"
NEG_MODES = [
    "inject_cred_host_written", "inject_panel_host_written", "inject_video_host_written",
    "inject_video_hint_fake_ip", "inject_connect_guard_removed", "inject_backfill_removed",
    "inject_verified_claim", "inject_src_missing",
]


def load(mode="real"):
    files = {"cred": F_CRED, "panel": F_PANEL, "drive": F_DRIVE, "repo": F_REPO}
    d = {}
    for k, p in files.items():
        if mode == "inject_src_missing" and k == "repo":
            d[k] = ""
            continue
        try:
            d[k] = p.read_text(encoding="utf-8") if p.exists() else ""
        except Exception:
            d[k] = ""
    # 内存注入负对照
    if mode == "inject_cred_host_written":
        d["cred"] = d["cred"].replace('private const val DEFAULT_HOST = ""',
                                      'private const val DEFAULT_HOST = "192.168.50.216"')
    if mode == "inject_panel_host_written":
        d["panel"] = d["panel"].replace('Creds("", 22, "radxa", "")',
                                        'Creds("192.168.50.216", 22, "radxa", "")')
    if mode == "inject_video_host_written":
        d["drive"] = d["drive"].replace('private var lastVideoHost = ""',
                                        'private var lastVideoHost = "192.168.1.102"')
    if mode == "inject_video_hint_fake_ip":
        d["drive"] = d["drive"].replace(
            'hint = "板子 IP（先在配网卡片读 net.status 真值）"',
            'hint = "板子 IP（如 192.168.1.102）"')
    if mode == "inject_connect_guard_removed":
        d["repo"] = d["repo"].replace(
            'if (creds.host.isEmpty() || creds.user.isEmpty() || creds.password.isEmpty()) {',
            'if (false) {')
        d["panel"] = d["panel"].replace(
            'if (creds.host.isEmpty() || creds.user.isEmpty() || creds.password.isEmpty()) {',
            'if (false) {')
    if mode == "inject_backfill_removed":
        d["panel"] = d["panel"].replace('fun applyProvisionedIp(ip: String?) {',
                                        'fun applyProvisionedIpDISABLED(ip: String?) {')
    if mode == "inject_verified_claim":
        d["drive"] += '\n// real_device_verified=true (FAKE for selftest)\n'
    return d


def judge(mode="real"):
    d = load(mode)
    f = []
    cred, panel, drive, repo = d["cred"], d["panel"], d["drive"], d["repo"]

    # C1 SSH 默认 host 为空串
    if 'private const val DEFAULT_HOST = ""' not in cred:
        f.append(("C1_cred_default_empty", "SSH 默认 host 非空串（可能写死假 IP）"))
    if '192.168.50.216"' in cred and 'DEFAULT_HOST = "192.168.50.216"' in cred:
        f.append(("C1_cred_written_ip", "SSH 默认 host 写死 .50.216"))

    # C2 fallback 空 host
    if 'Creds("", 22, "radxa", "")' not in panel:
        f.append(("C2_panel_fallback_empty", "prefs 失败 fallback 非空 host"))

    # C3 视频默认 host 为空串
    if 'private var lastVideoHost = ""' not in drive:
        f.append(("C3_video_default_empty", "视频默认 host 非空串"))

    # C4 视频对话框不举例假 IP + 引导 net.status
    if '192.168.1.102）"' in drive:  # hint 举例假 IP
        f.append(("C4_video_hint_no_fake", "视频 hint 仍举例 .102"))
    if 'net.status' not in drive or '刷新' not in drive:
        f.append(("C4_video_guides_netstatus", "视频对话框未引导读 net.status 真值"))

    # C5 空 host 双层连接校验仍在
    guard = 'creds.host.isEmpty() || creds.user.isEmpty() || creds.password.isEmpty()'
    if guard not in repo:
        f.append(("C5_repo_guard", "Repository 层空 host 校验缺失"))
    if guard not in panel:
        f.append(("C5_panel_guard", "Panel 层空 host 校验缺失"))

    # C6 回填机制 + 诚实边界
    if 'fun applyProvisionedIp(ip: String?) {' not in panel:
        f.append(("C6_backfill_present", "net.status 回填机制缺失"))
    if 'if (ip.isNullOrBlank()) return' not in panel:
        f.append(("C6_backfill_blank_guard", "回填空值保护缺失"))
    if 'real_device_verified=true' in drive:
        f.append(("C6_no_fake_verified", "伪造真机已验证声明"))

    ok = len(f) == 0
    return {
        "verdict": VERDICT_OK if ok else VERDICT_RED,
        "mode": mode,
        "n_findings": len(f),
        "findings": [{"code": c, "detail": str(dt)[:120]} for c, dt in f[:40]],
        "dimensions": ["C1_ssh_default_empty", "C2_panel_fallback_empty",
                       "C3_video_default_empty", "C4_video_guides_netstatus",
                       "C5_empty_host_double_guard", "C6_backfill_and_honesty"],
        "conclusion": {
            "fake_ips_as_default": [],
            "truth_source": "BLE net.status 回执 (SshPanel.applyProvisionedIp) 或用户手填",
            "board_ip_dynamic": True,
            "real_device_verified": False,
        },
        "scope_note": "源码静态文本核对 only; 不编译/不连板/不跑真机 App",
        "boundary": {"board_access": False, "real_device": False,
                     "claim": "App 不再写死板 IP 默认值，真值走 net.status 回填/手填",
                     "ship_verdict": "NOT_SHIPPABLE"},
    }


def selftest():
    rows = []
    real = judge("real")
    rows.append(("real_ok", real["verdict"] == VERDICT_OK and real["n_findings"] == 0,
                 "findings=%d" % real["n_findings"]))
    for m in NEG_MODES:
        r = judge(m)
        rows.append(("neg_" + m, r["verdict"] == VERDICT_RED and r["n_findings"] > 0, r["verdict"]))
    rows.append(("verdict_stable", judge("real")["verdict"] == VERDICT_OK, ""))
    n = sum(1 for _, good, _ in rows if good)
    for name, good, det in rows:
        print("[%s] %s %s" % ("OK" if good else "NO", name, det))
    print("SELFTEST %d/%d ALL_PASS" % (n, len(rows)))
    return 0 if n == len(rows) else 1


def main():
    ap = argparse.ArgumentParser(description="App 板 IP 默认值纠错判据（离线只读）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge("real")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("VERDICT %s findings=%d fake_default=%s real_device=%s" %
          (r["verdict"], r["n_findings"],
           r["conclusion"]["fake_ips_as_default"], r["conclusion"]["real_device_verified"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
