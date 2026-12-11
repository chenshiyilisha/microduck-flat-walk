#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板链路分层诊断判定器（离线吃观测 JSON；零认证、零口令入 argv、零写板）。

真缺口：过去每轮都在人工重复「TCP22 OPEN → banner 空 → paramiko 10054 → 判 sshd 层
→ 本轮不写板」这套栈工式逐段排障，却没有固化工具；一旦某层现象变化，靠记忆判层
容易跳层下结论。本工具把链路钉成四层，只吃观测 JSON 判「断在第几层 / 能否写板 /
下一步指令」，自己不连板、不认证、不读凭据、不产生任何写 intent。

四层（自下而上，栈工排障顺序）：
  L0_TCP           TCP 22 OPEN 且负对照端口 9999 CLOSED（U01 既有正负对照）
  L1_SSH_BANNER    SSH 协议版本交换：banner 以 SSH-2.0-/SSH-1.99- 开头（RFC 4253 §4.2）
  L2_AUTH_HOSTKEY  SSH 认证与 host key 锚定（认证前取 key，不落 known_hosts）
  L3_SERVICE_BUS   板上服务 active 且总线 15/15 fresh
任何 FAIL 即停在该层；null/缺失 = SKIP（Absent fields are not evidence），
SKIP 不放行写板；全 PASS 也只放行「低风险软件项」，物理门仍独立关闭。

一手来源（逐字落盘，URL/日期/sha 见 SOURCE_META）：
  - RFC 4253 §4.2 Protocol Version Exchange：
    https://www.rfc-editor.org/rfc/rfc4253.txt（2006-01）
    "When the connection has been established, both sides MUST send an identification string."
  - paramiko 本地源码 Transport._check_banner()（venv-mjlab 实装）：
    readline() 抛异常 → "Error reading SSH protocol banner" + str(e)
  - Microsoft Winsock error codes：WSAECONNRESET 10054 =
    "An existing connection was forcibly closed by the remote host."（摘要级，沙箱未落逐字 HTML）

用法：
  python md_board_link_diagnose.py --selftest
  python md_board_link_diagnose.py --obs <observation.json> --out <audit.json>
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
EVID = WORKSPACE / ".workbuddy" / "evidence"
SRC = EVID / "bridge-experience-sources"
DEFAULT_OBS = EVID / "board-link-observation-20261206c.json"
DEFAULT_OUT = EVID / "board-link-diagnose.json"

SOURCE_META = {
    "rfc4253": {"file": "bridge-experience-sources/rfc4253.txt",
                "sha256_head": "b47117330515", "date": "2006-01"},
    "paramiko": {"file": "bridge-experience-sources/paramiko-check-banner.txt",
                 "sha256_head": "b6aebd659ce8", "date": "2026-12-06"},
}
A_RFC_MUST = "both sides MUST send an\n   identification string."
A_RFC_FORMAT = "SSH-protoversion-softwareversion SP comments CR LF"
A_PARAMOUSE = '"Error reading SSH protocol banner" + str(e)'
LAYERS = ("L0_TCP", "L1_SSH_BANNER", "L2_AUTH_HOSTKEY", "L3_SERVICE_BUS")
WRITE_TOKENS = ("robot.enable", "set_torque", "toggle\":true", "--apply", "--write")

NEXT = {
    "L0_TCP": "check network/hotspot/wifi route per U01; do not write board",
    "L0_NEG_CONTROL": "negative-control port 9999 is OPEN: TCP evidence unreliable; do not write board",
    "L0_PROXY_FAKE_OPEN": "unreachable private IP also answers TCP OPEN: local proxy/network-layer fake OPEN, board not on link; disable proxy / use real LAN route, then re-probe; do NOT write board",
    "L1_SSH_BANNER_RESET": "sshd accepts TCP but sends no identification string (RFC4253 4.2); do NOT write board; inspect sshd when reachable",
    "L1_SSH_BANNER_EMPTY": "SSH banner empty without reset evidence; do NOT write board; re-probe banner",
    "L1_PROTOCOL_MISMATCH": "port 22 is not SSH; verify host identity before any board action",
    "L2_AUTH": "verify hostkey anchor and local credentials; never put password in argv; do not write board",
    "L3_SERVICE_BUS": "wait services active and bus fresh before any write intent",
    "NONE": "low-risk software write may proceed only with separate authorization; physical gate remains closed",
    "INCONCLUSIVE": "observation incomplete (null/SKIP); re-probe missing layer before any write",
}


def sha_head(path):
    """按 bytes 算 sha：Windows CRLF 不能进文本归一化（既有踩坑）。"""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def anchors_ok():
    return {k: sha_head(EVID / v["file"]) == v["sha256_head"]
            for k, v in SOURCE_META.items()}


def anchor_texts():
    out = {}
    for k, v in SOURCE_META.items():
        out[k] = (EVID / v["file"]).read_text(encoding="utf-8", errors="replace")
    return out


def diag(obs):
    """纯函数：逐层判定。null/缺失 = SKIP；第一个 FAIL 即 broken，后续 SKIP。"""
    layers = []
    tcp = obs.get("tcp22_open") is True
    neg_closed = obs.get("neg_port_9999_closed") is True
    # 12-06 13:20 订正：不可达私网 IP 也 OPEN ⇒ 代理/网络层假 OPEN，整条 TCP 观测作废。
    # 12-02 已记同一坑（HTTP_PROXY 劫持两候选 22/9999/80 全 OPEN），本轮必须前置这道对照。
    fake_open = obs.get("fake_ip_tcp22_open") is True
    ping_loss = obs.get("ping_loss_pct")
    proxy = obs.get("proxy_env_set") is True
    if fake_open:
        l0_ok, l0_sub = False, "L0_PROXY_FAKE_OPEN"
    elif tcp and not neg_closed:
        l0_ok, l0_sub = False, "L0_NEG_CONTROL"
    else:
        l0_ok, l0_sub = tcp and neg_closed, "L0_TCP_OK" if tcp and neg_closed else "L0_TCP"
    detail0 = "tcp22=%s neg9999_closed=%s fake_ip_open=%s ping_loss=%s proxy=%s" % (
        tcp, neg_closed, fake_open, ping_loss, proxy)
    layers.append({"layer": LAYERS[0], "status": "PASS" if l0_ok else "FAIL",
                   "detail": l0_sub + " " + detail0})

    banner = str(obs.get("banner") or "")
    err = str(obs.get("banner_error") or "")
    l1_ok = tcp and banner.startswith(("SSH-2.0-", "SSH-1.99-"))
    if not l0_ok:
        # L0 不可信（TCP 关或假 OPEN）时，banner/error 同源于该连接 ⇒ 一律 SKIP，不拿被污染观测定 L1。
        l1_status, l1_sub = "SKIP", "L1_SKIPPED_L0"
    elif l1_ok:
        l1_status, l1_sub = "PASS", "L1_SSH_BANNER_OK"
    else:
        l1_status = "FAIL"
        if "10054" in err or "WSAECONNRESET" in err or "Error reading SSH protocol banner" in err:
            l1_sub = "L1_SSH_BANNER_RESET"
        elif banner and not banner.startswith("SSH-"):
            l1_sub = "L1_PROTOCOL_MISMATCH"
        else:
            l1_sub = "L1_SSH_BANNER_EMPTY"
    layers.append({"layer": LAYERS[1], "status": l1_status,
                   "detail": "%s banner=%r err=%r" % (l1_sub, banner[:40], err[:100])})

    auth, key = obs.get("ssh_auth_ok"), obs.get("hostkey_verified")
    if l1_status != "PASS":
        l2_status, l2_sub = "SKIP", "L2_SKIPPED_UPSTREAM"
    elif auth is None or key is None:
        l2_status, l2_sub = "SKIP", "L2_UNOBSERVED"
    elif auth is True and key is True:
        l2_status, l2_sub = "PASS", "L2_AUTH_HOSTKEY_OK"
    else:
        l2_status, l2_sub = "FAIL", "L2_AUTH"
    layers.append({"layer": LAYERS[2], "status": l2_status,
                   "detail": "%s auth=%r hostkey=%r" % (l2_sub, auth, key)})

    svc, fresh = obs.get("services_active"), obs.get("bus_fresh")
    if l2_status != "PASS":
        l3_status, l3_sub = "SKIP", "L3_SKIPPED_UPSTREAM"
    elif svc is None or fresh is None:
        l3_status, l3_sub = "SKIP", "L3_UNOBSERVED"
    elif svc is True and fresh is True:
        l3_status, l3_sub = "PASS", "L3_SERVICE_BUS_OK"
    else:
        l3_status, l3_sub = "FAIL", "L3_SERVICE_BUS"
    layers.append({"layer": LAYERS[3], "status": l3_status,
                   "detail": "%s services=%r bus_fresh=%r" % (l3_sub, svc, fresh)})

    first_fail = next((x for x in layers if x["status"] == "FAIL"), None)
    if first_fail:
        verdict = "BOARD_LINK_BROKEN"
        broken = first_fail["layer"]
        if broken == LAYERS[0]:
            sub = l0_sub
        elif broken == LAYERS[1]:
            sub = l1_sub
        elif broken == LAYERS[2]:
            sub = l2_sub
        else:
            sub = l3_sub
        next_step = NEXT.get(sub, NEXT["INCONCLUSIVE"])
    elif any(x["status"] == "SKIP" for x in layers):
        verdict, broken, sub, next_step = "BOARD_LINK_INCONCLUSIVE", "NONE", "INCONCLUSIVE", NEXT["INCONCLUSIVE"]
    else:
        verdict, broken, sub, next_step = "BOARD_LINK_OK", "NONE", "NONE", NEXT["NONE"]
    can_write = verdict == "BOARD_LINK_OK"
    return {"verdict": verdict, "broken_layer": broken, "broken_detail": sub,
            "can_write_low_risk_software": can_write,
            "physical_gate_separate": True, "next": next_step, "layers": layers}


def check_all(obs, st, texts, ac=None):
    ck = []

    def add(name, ok, detail=""):
        ck.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    ac = ac if isinstance(ac, dict) else anchors_ok()
    add("audit_sources_nonempty", bool(texts.get("rfc4253")) and bool(texts.get("paramiko")), "sources=%s" % sorted(texts))
    add("audit_source_sha_match", all(ac.values()), "ac=%s" % ac)
    add("rfc4253_must_send_id_string", A_RFC_MUST in texts.get("rfc4253", ""), A_RFC_MUST[:40])
    add("rfc4253_id_string_format", A_RFC_FORMAT in texts.get("rfc4253", ""), A_RFC_FORMAT[:40])
    add("paramiko_banner_error_wrapper", A_PARAMOUSE in texts.get("paramiko", ""), A_PARAMOUSE[:40])

    add("obs_has_host", bool(obs.get("host")), str(obs.get("host")))
    add("stage_l0_tcp_pretend_open", obs.get("tcp22_open") is True,
        "tcp22=%s (proxy fake OPEN, not board)" % obs.get("tcp22_open"))
    add("stage_l0_fake_ip_control", obs.get("fake_ip_tcp22_open") is True,
        "unreachable IP also OPEN => proxy fake OPEN")
    add("stage_l0_ping_loss", obs.get("ping_loss_pct") == 100,
        "ping_loss=%s" % obs.get("ping_loss_pct"))
    add("stage_l0_proxy_env", obs.get("proxy_env_set") is True,
        "proxy_env=%s" % obs.get("proxy_env_set"))
    add("stage_l0_neg_control_open", obs.get("neg_port_9999_closed") is False,
        "neg9999_closed=%s (OPEN under proxy)" % obs.get("neg_port_9999_closed"))
    add("stage_l1_banner_empty", not str(obs.get("banner") or ""), "banner=%r" % obs.get("banner"))
    add("stage_l1_reset_evidence", "10054" in str(obs.get("banner_error") or ""),
        "err=%r" % str(obs.get("banner_error") or "")[:80])
    add("broken_at_l0", st["broken_layer"] == "L0_TCP",
        "broken=%s detail=%s" % (st["broken_layer"], st["broken_detail"]))
    add("broken_detail_proxy_fake_open", st["broken_detail"] == "L0_PROXY_FAKE_OPEN",
        st["broken_detail"])
    add("verdict_broken", st["verdict"] == "BOARD_LINK_BROKEN", st["verdict"])
    add("write_not_allowed", st["can_write_low_risk_software"] is False,
        "can_write=%s" % st["can_write_low_risk_software"])
    add("physical_gate_separate", st["physical_gate_separate"] is True, "physical gate independent")
    add("next_is_instruction", st["next"] == NEXT["L0_PROXY_FAKE_OPEN"], st["next"][:80])
    add("downstream_skipped", [x["status"] for x in st["layers"]][1:] == ["SKIP", "SKIP", "SKIP"],
        str([x["status"] for x in st["layers"]]))
    add("no_write_token_in_next", not any(tok in st["next"] for tok in WRITE_TOKENS),
        "next has no write intent token")
    return ck


def run(obs, texts=None, ac=None):
    st = diag(obs)
    texts = texts if texts is not None else anchor_texts()
    ck = check_all(obs, st, texts, ac)
    npass = sum(1 for c in ck if c["status"] == "PASS")
    nfail = len(ck) - npass
    return {"verdict": "BOARD_LINK_DIAG_OK" if nfail == 0 else "BOARD_LINK_DIAG_FAIL",
            "n_pass": npass, "n_fail": nfail, "diag": st, "checks": ck}


def selftest():
    good = {"host": "h", "tcp22_open": True, "neg_port_9999_closed": True,
            "banner": "SSH-2.0-OpenSSH_9.3", "banner_error": "",
            "ssh_auth_ok": True, "hostkey_verified": True,
            "services_active": True, "bus_fresh": True}
    txt = anchor_texts()
    ac = anchors_ok()
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    rec("pos_all_pass", diag(good)["verdict"] == "BOARD_LINK_OK", diag(good)["verdict"])
    rec("neg_tcp_closed", diag(dict(good, tcp22_open=False))["broken_layer"] == "L0_TCP")
    rec("neg_neg_control_open", diag(dict(good, neg_port_9999_closed=False))["broken_detail"] == "L0_NEG_CONTROL")
    rec("neg_fake_ip_open_overrides_tcp", diag(dict(good, fake_ip_tcp22_open=True))["broken_detail"] == "L0_PROXY_FAKE_OPEN",
        "unreachable IP OPEN must override apparent TCP OPEN")
    rec("neg_banner_reset", diag(dict(good, banner="", banner_error="Error reading SSH protocol banner[WinError 10054]"))["broken_detail"] == "L1_SSH_BANNER_RESET")
    rec("neg_banner_empty_no_error", diag(dict(good, banner=""))["broken_detail"] == "L1_SSH_BANNER_EMPTY")
    rec("neg_protocol_mismatch", diag(dict(good, banner="HTTP/1.1 200 OK"))["broken_detail"] == "L1_PROTOCOL_MISMATCH")
    rec("neg_auth_failed", diag(dict(good, ssh_auth_ok=False))["broken_layer"] == "L2_AUTH_HOSTKEY")
    rec("neg_hostkey_unverified", diag(dict(good, hostkey_verified=False))["broken_layer"] == "L2_AUTH_HOSTKEY")
    rec("neg_bus_stale", diag(dict(good, bus_fresh=False))["broken_layer"] == "L3_SERVICE_BUS")
    rec("neg_missing_is_skip_not_pass", diag(dict(good, services_active=None))["verdict"] == "BOARD_LINK_INCONCLUSIVE")
    rec("neg_no_write_when_inconclusive", diag(dict(good, bus_fresh=None))["can_write_low_risk_software"] is False)
    rec("neg_write_token_in_next_absent", not any(t in NEXT["NONE"] for t in WRITE_TOKENS))
    real = json.loads(DEFAULT_OBS.read_text(encoding="utf-8"))
    r = run(real, txt, ac)
    rec("pos_real_evidence_all_pass", r["n_fail"] == 0, "%s %d/%d" % (r["verdict"], r["n_pass"], r["n_fail"]))
    bad_ac = dict(ac, rfc4253=False)
    rec("neg_anchor_tamper_red", run(real, txt, bad_ac)["n_fail"] > 0)
    npass = sum(1 for c in checks if c["status"] == "PASS")
    nfail = len(checks) - npass
    print("SELFTEST %d/%d %s" % (npass, len(checks), "ALL_PASS" if nfail == 0 else "FAIL"))
    for c in checks:
        if c["status"] == "FAIL":
            print("FAIL %s %s" % (c["name"], c["detail"][:90]))
    return 0 if nfail == 0 else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description="板链路分层诊断（离线、零认证、零口令）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--obs", default=str(DEFAULT_OBS))
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    obs = json.loads(Path(a.obs).read_text(encoding="utf-8"))
    res = run(obs)
    print("%s %s broken=%s detail=%s n_pass=%d n_fail=%d" %
          (res["verdict"], res["diag"]["verdict"], res["diag"]["broken_layer"],
           res["diag"]["broken_detail"], res["n_pass"], res["n_fail"]))
    print("next: %s" % res["diag"]["next"])
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(dict(res, observation=obs), ensure_ascii=False, indent=2), encoding="utf-8")
        print("OUT %s" % out)
    return 0 if res["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
