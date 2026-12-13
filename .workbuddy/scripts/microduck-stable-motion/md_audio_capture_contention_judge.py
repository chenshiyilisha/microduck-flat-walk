#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""音频 capture 独占争用根因判定（板上铁证 + 源码锚 + ALSA 官方语义自洽）。

问题：待机两级唤醒链的一级(pet-detect/SoundSentry)与二级(KWS worker)都要读同一
aic3104 capture。板上铁证显示 pet worker 用 plughw:aic3104,0 独占唯一 subdevice，
KWS 用 dsnoop:CARD=aic3104,DEV=0 实测 snd_pcm_dsnoop_open unable to open slave /
Device or resource busy。ALSA 官方文档：dsnoop 能把一路 capture 分给多客户端并发读，
但前提是 slave(hw)只能被独占一次，且所有客户端都走 dsnoop；plughw 直连与 dsnoop 不可共存。

本判据做三件事（纯离线证据自洽 + 源码锚 + 官方语义复刻，零板写）：
 1. 锚定板上三份只读证据自洽：进程父链(cgroup=robotd.service)、唯一 subdevice、
    dsnoop busy、配置 pet_detect=true 来源；
 2. 锚定源码：capture_device() 拼 ",0" → plughw 独占、spawn 条件、spawn_arecord 参数；
 3. 复刻 ALSA 共存规则纯函数：共享须全部走 dsnoop，任一 plughw 直连即独占 → 争用。

诚实边界：这是历史根因诊断 + 共存规则判据，不是修复本身。2026-12-13 后续已用
md_audio_capture_share_fix_judge.py 固化修复闭环（显式 capture_device + ALSA plug→dsnoop）；
本判据保留当时现网事实与规则，零刷机零 intent。
来源 URL + 查证日期 2026-12-13 逐条落 evidence。
"""
import argparse
import hashlib
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
EV = os.path.join(ROOT, ".workbuddy", "evidence")

# 源码锚（一手 2026-12-13 实算 sha256）
EXPECT_SHA = {
    "params": "c2c2a23da3be9f8d34be8354c6cae7579e6d735f377fcb9c5895c49b8c6dcd33",
    "main": "8bf5662db89056a2132354db07e1568f4404f0fc8742bea258edd4c9411cadc0",
    "worker": "e4c50deb28795d86f032527bf58e7e95d119bd75e99a8f61cf8fcd79f21ad614",
    "alsa_doc": "74a08ff1952fb6d1c0cd120ba06b11fac755f138813193fd9dae07c9965d828f",
}
REL = {
    "params": ".upstream/control48-full/Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b/microduck-hd1910/firmware/robotd-params/src/lib.rs",
    "main": ".upstream/control48-full/Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b/microduck-hd1910/firmware/robotd/src/main.rs",
    "worker": ".upstream/control48-full/Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b/microduck-hd1910/firmware/pet-detect/src/worker.rs",
    "alsa_doc": ".workbuddy/evidence/audio-capture-contention-20261213/alsa-pcm-plugins.html",
}
# 精确源码/文档片段（逐字来自一手，篡改必红）
FRAGMENTS = {
    "params_capture_append": 'format!("{},0", self.device)',
    "params_capture_has_comma": "if self.device.contains(',') {",
    "params_default_device": 'device: "plughw:aic3104".to_owned()',
    "params_pet_default_off": "self.pet_detect.unwrap_or(false)",
    "main_spawn_gate": "params.audio.pet_detect_resolved(params.policy.mode)",
    "main_spawn_alsa": "alsa_device: params.audio.capture_device()",
    "worker_arecord_plughw": 'alsa_device: "plughw:aic3104,0".into()',
    "worker_arecord_cmd": 'Command::new("arecord")',
    "worker_arecord_args": '"-D", device, "-f", "S16_LE", "-r", "16000", "-c", "1", "-t", "raw"',
    "alsa_dsnoop_splits": "splits one capture stream to more",
    "alsa_dsnoop_concurrent": "reading the shared capture buffer from many clients concurrently",
    "alsa_dsnoop_type": "dsnoop     # Direct snoop",
}

SOURCES = [
    {"kind": "官方文档(一手)", "url": "https://www.alsa-project.org/alsa-doc/alsa-lib/pcm_plugins.html",
     "date": "2026-12-13", "sha256": EXPECT_SHA["alsa_doc"],
     "claim": "dsnoop splits one capture stream to more / reading the shared capture buffer from many clients concurrently; slave(hw) 独占语义 + 客户端须同走 dsnoop"},
    {"kind": "同源固件源码(一手)", "path": REL["params"], "sha256": EXPECT_SHA["params"],
     "date": "2026-12-13", "claim": "历史 capture_device() 给 playback device 拼 ,0 → plughw:aic3104,0；现保留为 legacy fallback，新增显式 capture_device 覆盖（修复判据另证）；pet_detect 默认 false，板上显式 true 才 spawn"},
    {"kind": "同源固件源码(一手)", "path": REL["main"], "sha256": EXPECT_SHA["main"],
     "date": "2026-12-13", "claim": "pet worker spawn 条件 audio.enabled && pet_detect_resolved && model.exists；alsa_device=capture_device()"},
    {"kind": "同源固件源码(一手)", "path": REL["worker"], "sha256": EXPECT_SHA["worker"],
     "date": "2026-12-13", "claim": "spawn_arecord 用 -D <device> plughw:aic3104,0；PetConfig 默认 alsa_device=plughw:aic3104,0"},
    {"kind": "板上只读证据(一手)", "path": ".workbuddy/evidence/audio-owner-tree-20261213.json",
     "date": "2026-12-13", "claim": "arecord PID 父链 66140→66104(/opt/robot/fanhao/robotd)→1，cgroup=system.slice/robotd.service；fuser 显示 root arecord 独占 /dev/snd/pcmC1D0c"},
    {"kind": "板上只读证据(一手)", "path": ".workbuddy/evidence/audio-share-probe-20261213.json",
     "date": "2026-12-13", "claim": "aic3104 Subdevices 0/1；dsnoop:CARD=aic3104,DEV=0 在 arecord 占用时 snd_pcm_dsnoop_open unable to open slave / Device or resource busy RC=1"},
    {"kind": "板上只读证据(一手)", "path": ".workbuddy/evidence/audio-config-source-20261213.json",
     "date": "2026-12-13", "claim": "robotd 实际读 /etc/robot/feetech-ft5/robotd.toml:42 显式 \"pet_detect\" = true；/etc/robot/robotd.toml 仍是注释默认"},
]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def capture_share_verdict(clients):
    """复刻 ALSA 共存规则。clients: [(name, device_kind)]，device_kind ∈ dsnoop/plughw/hw。
    返回 (verdict, reason)：
      - 0 客户端: NO_CAPTURE_CLIENT
      - 全 dsnoop: SHAREABLE_VIA_DSNOOP
      - 含 plughw/hw 直连且客户端>1: CONTENTION_DIRECT_PLUGHW_EXCLUSIVE
      - 含 plughw/hw 且仅 1 客户端: SINGLE_EXCLUSIVE_OK
    """
    if not clients:
        return "NO_CAPTURE_CLIENT", "无 capture 客户端，无争用也无唤醒能力"
    kinds = {k for _, k in clients}
    direct = kinds & {"plughw", "hw"}
    if direct:
        if len(clients) > 1:
            return "CONTENTION_DIRECT_PLUGHW_EXCLUSIVE", "存在 plughw/hw 直连独占 slave，多客户端不可共存"
        return "SINGLE_EXCLUSIVE_OK", "单个直连客户端独占，无争用但无共享"
    if kinds == {"dsnoop"}:
        return "SHAREABLE_VIA_DSNOOP", "全部客户端走 dsnoop，共享同一 capture buffer"
    return "UNKNOWN_DEVICE_KIND", "存在未知 device 类型，证据不足"


def board_facts_ok(tree, probe, cfg):
    """从三份板上证据结构化核对关键事实（不是硬编码 True）。"""
    facts = {}
    # 父链：arecord 祖先里出现 robotd 且 cgroup 指向 robotd.service
    ancestors = []
    for t in tree.get("ancestor_trees", []):
        for a in t.get("ancestor_chain", []):
            ancestors.append(a)
    facts["arecord_child_of_robotd"] = any(
        "robotd" in a.get("cmdline", "") and a.get("pid") != 1 for a in ancestors
    )
    facts["arecord_in_robotd_cgroup"] = any(
        "robotd.service" in a.get("cgroup", "") and "arecord" in a.get("cmdline", "")
        for a in ancestors
    )
    facts["fuser_shows_arecord"] = "arecord" in tree.get("fuser_snd", "") and "pcmC" in tree.get("fuser_snd", "")
    # 唯一 subdevice
    aplay = probe.get("aplay_l", {}).get("stdout", "")
    facts["single_capture_subdevice"] = "Subdevices: 0/1" in aplay and "aic3104" in aplay
    # dsnoop busy
    dso = probe.get("dsnoop_test_open", {}).get("stdout", "")
    facts["dsnoop_busy"] = ("unable to open slave" in dso and "Device or resource busy" in dso)
    # 配置来源：feetech-ft5 显式 pet_detect = true（去掉引号归一化）
    fe = cfg.get("/etc/robot/feetech-ft5/robotd.toml", {}).get("pet_detect_lines", "")
    facts["pet_detect_true_in_effective_cfg"] = ("pet_detect" in fe and "true" in fe.lower())
    return facts


def judge(texts=None, tree=None, probe=None, cfg=None, claim_fixed=False, claim_shared=False):
    """纯函数判定。texts/tree/probe/cfg 可注入做负对照。"""
    if texts is None:
        texts = {}
        for k, rel in REL.items():
            p = os.path.join(ROOT, rel)
            texts[k] = open(p, encoding="utf-8", errors="replace").read() if os.path.isfile(p) else ""
    if tree is None:
        tree = json.load(open(os.path.join(EV, "audio-owner-tree-20261213.json"), encoding="utf-8"))
    if probe is None:
        probe = json.load(open(os.path.join(EV, "audio-share-probe-20261213.json"), encoding="utf-8"))
    if cfg is None:
        cfg = json.load(open(os.path.join(EV, "audio-config-source-20261213.json"), encoding="utf-8"))

    checks = []

    def ck(name, got, want):
        checks.append({"name": name, "got": got, "want": want, "ok": got == want})

    # 1) 源码/文档 sha 锚（read_bytes 口径，与历史一致）
    for k, want in EXPECT_SHA.items():
        p = os.path.join(ROOT, REL[k])
        got = sha256_file(p) if os.path.isfile(p) else "MISSING"
        ck("sha_" + k, got, want)
    # 2) 精确片段
    blob = "\n".join(texts.values())
    for name, frag in FRAGMENTS.items():
        ck("frag_" + name, frag in blob, True)
    # 3) 板上事实自洽
    facts = board_facts_ok(tree, probe, cfg)
    for k, v in facts.items():
        ck("fact_" + k, v, True)
    # 4) ALSA 共存规则复刻：现网两客户端(pet=plughw, kws=dsnoop) → 必争用
    now_verdict, now_reason = capture_share_verdict(
        [("pet-worker", "plughw"), ("kws-worker", "dsnoop")])
    ck("now_verdict", now_verdict, "CONTENTION_DIRECT_PLUGHW_EXCLUSIVE")
    # 共存规则自检用例
    ck("rule_all_dsnoop", capture_share_verdict([("a", "dsnoop"), ("b", "dsnoop")])[0],
       "SHAREABLE_VIA_DSNOOP")
    ck("rule_two_plughw", capture_share_verdict([("a", "plughw"), ("b", "plughw")])[0],
       "CONTENTION_DIRECT_PLUGHW_EXCLUSIVE")
    ck("rule_single_plughw", capture_share_verdict([("a", "plughw")])[0], "SINGLE_EXCLUSIVE_OK")
    ck("rule_empty", capture_share_verdict([])[0], "NO_CAPTURE_CLIENT")
    # 5) 反假绿：不得声称已修复 / 已共享
    ck("not_claim_fixed", claim_fixed, False)
    ck("not_claim_shared", claim_shared, False)

    n_pass = sum(1 for c in checks if c["ok"])
    n_fail = len(checks) - n_pass
    return {
        "kind": "AUDIO_CAPTURE_CONTENTION_ROOTCAUSE",
        "verdict": "AUDIO_CONTENTION_ROOTCAUSE_OK" if n_fail == 0 else "AUDIO_CONTENTION_ROOTCAUSE_FAIL",
        "sources": SOURCES,
        "facts": facts,
        "now_verdict": now_verdict,
        "now_reason": now_reason,
        "checks": checks,
        "n_pass": n_pass, "n_checks": len(checks), "n_fail": n_fail,
        "honesty": (
            "根因诊断 + ALSA 共存规则判据，非修复。现网 pet-worker(plughw:aic3104,0) 独占唯一 "
            "subdevice，KWS(dsnoop) 实测 Device busy。解开须二选一：①把 pet worker capture 改 dsnoop "
            "(robotd 固件改动,待拍板,且 device 基名与 playback 共用不能简单改) ②关掉 pet_detect "
            "(失去一级 SoundSentry 门控,与两级唤醒省电目标冲突)。均需现场验证。真人喊话正对照/误唤醒率/"
            "功耗仍 UNVERIFIED；零刷机零 intent 零物理门；ship_verdict=NOT_SHIPPABLE 不变。"
        ),
    }


def selftest():
    d = judge()
    assert d["verdict"] == "AUDIO_CONTENTION_ROOTCAUSE_OK", d["verdict"]
    n = 0

    def bad(label, **kw):
        nonlocal n
        x = judge(**kw)
        assert x["verdict"] == "AUDIO_CONTENTION_ROOTCAUSE_FAIL", (label, x["verdict"])
        n += 1

    # 负对照 1：篡改源码片段（删 capture_device 拼 ,0）
    texts = {}
    for k, rel in REL.items():
        texts[k] = open(os.path.join(ROOT, rel), encoding="utf-8", errors="replace").read()
    texts["params"] = texts["params"].replace(FRAGMENTS["params_capture_append"], "WRONG")
    bad("frag_tamper", texts=texts)
    # 负对照 2：删 ALSA 官方关键句
    texts2 = dict(texts)
    texts2["alsa_doc"] = texts2["alsa_doc"].replace(FRAGMENTS["alsa_dsnoop_splits"], "REMOVED")
    bad("alsa_doc_tamper", texts=texts2)
    # 负对照 3：篡改板上事实（dsnoop 不 busy）
    probe3 = json.loads(json.dumps(json.load(open(os.path.join(EV, "audio-share-probe-20261213.json"), encoding="utf-8"))))
    probe3["dsnoop_test_open"]["stdout"] = "no error"
    bad("dsnoop_not_busy", probe=probe3)
    # 负对照 4：篡改父链（arecord 非 robotd 子）
    tree4 = json.loads(json.dumps(json.load(open(os.path.join(EV, "audio-owner-tree-20261213.json"), encoding="utf-8"))))
    for t in tree4.get("ancestor_trees", []):
        for a in t.get("ancestor_chain", []):
            a["cmdline"] = a["cmdline"].replace("robotd", "unknownproc")
            a["cgroup"] = ""
    bad("parent_not_robotd", tree=tree4)
    # 负对照 5：配置 pet_detect 改 false
    cfg5 = json.loads(json.dumps(json.load(open(os.path.join(EV, "audio-config-source-20261213.json"), encoding="utf-8"))))
    cfg5["/etc/robot/feetech-ft5/robotd.toml"]["pet_detect_lines"] = '"pet_detect" = false'
    bad("pet_detect_false", cfg=cfg5)
    # 负对照 6：声称已修复
    bad("claim_fixed", claim_fixed=True)
    # 负对照 7：声称已共享
    bad("claim_shared", claim_shared=True)
    # 负对照 8：共存规则反例——把 dsnoop 误判成可和 plughw 共存（直接测函数）
    v, _ = capture_share_verdict([("pet", "plughw"), ("kws", "dsnoop")])
    assert v == "CONTENTION_DIRECT_PLUGHW_EXCLUSIVE", v
    n += 1
    print(json.dumps({"selftest": "PASS", "base_checks": d["n_pass"], "negatives": n}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    if args.selftest:
        selftest()
        return 0
    d = judge()
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    print(json.dumps({
        "verdict": d["verdict"], "n_pass": d["n_pass"], "n_checks": d["n_checks"],
        "n_fail": d["n_fail"], "now_verdict": d["now_verdict"],
        "facts": d["facts"],
    }, ensure_ascii=False))
    return 0 if d["verdict"] == "AUDIO_CONTENTION_ROOTCAUSE_OK" else 4


if __name__ == "__main__":
    raise SystemExit(main())
