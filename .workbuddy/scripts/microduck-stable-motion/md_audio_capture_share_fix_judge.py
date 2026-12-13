#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""音频 capture 争用修复判定（源码锚 + ALSA 一手 + 板上共存实测 + KWS live 复验）。

修复内容：robotd 新增 [audio] capture_device 显式配置项；板上 /etc/asound.conf 定义
plug -> dsnoop 共享 PCM；pet worker 经 md_mic_shared 读 S16/1ch，KWS 仍走 dsnoop
原生 S32/2ch；二者共享同一 aic3104 capture subdevice，不再 Device busy。

本判据只做证据自洽，不连板、不写板、不发 intent、不碰 torque/物理门。
来源 URL + 查证日期 2026-12-13 逐条落 sources。
"""
import argparse
import hashlib
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
EV = os.path.join(ROOT, ".workbuddy", "evidence")

FW = ".upstream/control48-full/Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b/microduck-hd1910/firmware"
EXPECT_SHA = {
    "params": "c2c2a23da3be9f8d34be8354c6cae7579e6d735f377fcb9c5895c49b8c6dcd33",
    "registry": "4f09009c6af346247511ba0ca1b2dda40a65766a80ea606db5d38378627a739b",
    "edit": "a9ad400f065cfaaef01d96dbddde1924d5cf5e5fa8aa4fe3ae32b4019ce12999",
    "main": "8bf5662db89056a2132354db07e1568f4404f0fc8742bea258edd4c9411cadc0",
    "worker": "e4c50deb28795d86f032527bf58e7e95d119bd75e99a8f61cf8fcd79f21ad614",
    "alsa_doc": "74a08ff1952fb6d1c0cd120ba06b11fac755f138813193fd9dae07c9965d828f",
    "dsnoop_conf": "115fddb45323a15b8b63b8c76b415f96e73695db7c65fe875e3854f03bc24671",
    "alsa_defaults": "34d961eca86b13cca7bafa2ae8e815a8c8bbfbf006e754d0a51350653b89f316",
    "plug_probe": "c2cb25580ae16519b057279e70a097041f2c57ef3297267560fc49cb9466eb62",
    "flash": "24106e9327aa912245cbd57b7c6677643415a3d35d56712d2cd543e781b525c3",
    "kws_verify": "30357d5c1f8282dbd4315968c1844d7211238cbc08ab15fe361c63b90df73a9b",
}
REL = {
    "params": FW + "/robotd-params/src/lib.rs",
    "registry": FW + "/robotd-params/src/registry.rs",
    "edit": FW + "/robotd-params/src/edit.rs",
    "main": FW + "/robotd/src/main.rs",
    "worker": FW + "/pet-detect/src/worker.rs",
    "alsa_doc": ".workbuddy/evidence/audio-capture-contention-20261213/alsa-pcm-plugins.html",
    "dsnoop_conf": ".workbuddy/evidence/alsa-dsnoop-conf-20261213.json",
    "alsa_defaults": ".workbuddy/evidence/alsa-defaults-probe-20261213.json",
    "plug_probe": ".workbuddy/evidence/audio-plug-shared-probe-20261213.json",
    "flash": ".workbuddy/evidence/audio-share-flash-apply2-20261213.json",
    "kws_verify": ".workbuddy/evidence/kws-verify-after-audio-share-20261213.json",
}
FRAGMENTS = {
    "params_explicit": "if let Some(device) = &self.capture_device {",
    "params_legacy": 'format!("{},0", self.device)',
    "params_test": "explicit_capture_device_overrides_playback_derivation",
    "registry_key": '"audio.capture_device"',
    "proximity_key": '"proximity.enabled"',
    "edit_section": '"proximity",',
    "main_spawn": "alsa_device: params.audio.capture_device()",
    "worker_args": '"-D", device, "-f", "S16_LE", "-r", "16000", "-c", "1", "-t", "raw"',
    "alsa_split": "splits one capture stream to more",
    "alsa_concurrent": "reading the shared capture buffer from many clients concurrently",
    "alsa_ipc_uid": "ipc_key_add_uid BOOL",
    "dsnoop_conf_key": "defaults.pcm.ipc_key",
    "defaults_key": "defaults.pcm.ipc_key 5678293",
    "defaults_gid": "defaults.pcm.ipc_gid audio",
    "defaults_perm": "defaults.pcm.ipc_perm 0660",
}
EXPECTED_BINARY_SHA = "db940b6a2cc2e23401a58e5317af5a17653378dc3e42991c45f7eaecfa2ec69e"
SOURCES = [
    {"kind": "ALSA 官方文档(一手)", "url": "https://www.alsa-project.org/alsa-doc/alsa-lib/pcm_plugins.html",
     "date": "2026-12-13", "sha256": EXPECT_SHA["alsa_doc"],
     "claim": "dsnoop 把一路 capture 分给多客户端并发读；ipc_key_add_uid 为 per-user 隔离选项"},
    {"kind": "板上 ALSA 一手配置", "path": REL["dsnoop_conf"], "date": "2026-12-13", "sha256": EXPECT_SHA["dsnoop_conf"],
     "claim": "dsnoop.conf 用固定 defaults.pcm.ipc_key/ipc_gid/ipc_perm，无 ipc_key_add_uid ⇒ root/radxa 可共享"},
    {"kind": "板上 ALSA 一手默认值", "path": REL["alsa_defaults"], "date": "2026-12-13", "sha256": EXPECT_SHA["alsa_defaults"],
     "claim": "ipc_key=5678293, ipc_gid=audio, ipc_perm=0660；radxa 在 audio 组"},
    {"kind": "板上共存实测", "path": REL["plug_probe"], "date": "2026-12-13", "sha256": EXPECT_SHA["plug_probe"],
     "claim": "KWS 原生 dsnoop S32/2ch + pet 风格 plug->dsnoop S16/1ch 两客户端 rc=0 且均有字节"},
    {"kind": "板上刷机证据", "path": REL["flash"], "date": "2026-12-13", "sha256": EXPECT_SHA["flash"],
     "claim": "robotd sha db940b6a，/etc/asound.conf 与 capture_device 配置落地，pet 仍 listening，第二客户端 RC=0"},
    {"kind": "板上 KWS 复验", "path": REL["kws_verify"], "date": "2026-12-13", "sha256": EXPECT_SHA["kws_verify"],
     "claim": "KWS live 有 KWS_LIVE_START 且读到多帧 KWS_NONE，无 Device busy"},
]


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def capture_share_verdict(clients):
    """clients: [(name, kind)]，kind ∈ dsnoop/plug_dsnoop/plughw/hw。
    返回 (verdict, reason)。plug_dsnoop 与 dsnoop 都落同一 dsnoop slave，可共存；
    plughw/hw 直连会独占唯一 capture subdevice，多客户端时争用。"""
    if not clients:
        return "NO_CAPTURE_CLIENT", "无 capture 客户端"
    kinds = {k for _, k in clients}
    direct = kinds & {"plughw", "hw"}
    if direct:
        if len(clients) > 1:
            return "CONTENTION_DIRECT_PLUGHW_EXCLUSIVE", "存在 plughw/hw 直连，多客户端不可共存"
        return "SINGLE_EXCLUSIVE_OK", "单客户端直连，无争用"
    if kinds <= {"dsnoop", "plug_dsnoop"}:
        return "SHARED_OK", "全部经 dsnoop（plug 包装或原生），共享同一 slave"
    return "UNKNOWN_CAPTURE_KIND", "未知 capture 类型，按证据不足处理"


def judge(texts=None, ev=None, override=None):
    texts = texts or {}
    ev = ev or {}
    override = override or {}
    for k, rel in REL.items():
        p = os.path.join(ROOT, rel)
        if k not in texts:
            texts[k] = open(p, encoding="utf-8", errors="replace").read()
        if k not in ev and p.endswith(".json"):
            ev[k] = json.load(open(p, encoding="utf-8"))
    checks = []

    def ck(name, got, want):
        checks.append({"name": name, "got": got, "want": want, "ok": got == want})

    # 1) 源码/文档 sha 锚
    for k in ("params", "registry", "edit", "main", "worker", "alsa_doc",
              "dsnoop_conf", "alsa_defaults", "plug_probe", "flash", "kws_verify"):
        ck("sha_" + k, sha_file(os.path.join(ROOT, REL[k])), EXPECT_SHA[k])
    # 2) 逐字片段
    for k, frag in FRAGMENTS.items():
        src = "alsa_doc" if k in ("alsa_split", "alsa_concurrent", "alsa_ipc_uid") else \
              "dsnoop_conf" if k == "dsnoop_conf_key" else \
              "alsa_defaults" if k.startswith("defaults_") else \
              "registry" if k in ("registry_key", "proximity_key") else \
              "edit" if k == "edit_section" else \
              "main" if k == "main_spawn" else \
              "worker" if k == "worker_args" else "params"
        ck("frag_" + k, frag in texts[src], True)

    # 3) ALSA 事实
    d = ev["dsnoop_conf"]["stdout"]
    a = ev["alsa_defaults"]["ipc_key"]["stdout"]
    ck("dsnoop_no_ipc_add_uid", "ipc_key_add_uid true" in d, False)
    ck("defaults_fixed_ipc", FRAGMENTS["defaults_key"] in a, True)
    ck("defaults_audio_gid", FRAGMENTS["defaults_gid"] in a, True)
    ck("defaults_perm_0660", FRAGMENTS["defaults_perm"] in a, True)

    # 4) 板上共存实测
    pair = ev["plug_probe"]["plug_shared_pair"]
    ck("plug_pair_clients_ok", pair["client_a"]["rc"] == 0 and pair["client_b"]["rc"] == 0, True)
    ck("plug_pair_bytes_nonempty", pair["both_rc0_and_nonempty"], True)
    v, _ = capture_share_verdict([("pet", "plug_dsnoop"), ("kws", "dsnoop")])
    ck("share_plan", v, "SHARED_OK")
    v_bad, _ = capture_share_verdict([("pet", "plughw"), ("kws", "dsnoop")])
    ck("negative_contention", v_bad, "CONTENTION_DIRECT_PLUGHW_EXCLUSIVE")
    v_none, _ = capture_share_verdict([])
    ck("negative_no_client", v_none, "NO_CAPTURE_CLIENT")

    # 5) 刷机与配置落地
    f = ev["flash"]
    ck("flash_status", f["status"], "FLASH_OK")
    ck("installed_sha", f["installed_sha256"], EXPECTED_BINARY_SHA)
    ck("config_inserted", f["config"]["reason"] in ("inserted", "already_present"), True)
    ck("pet_uses_shared", "md_mic_shared" in f["arecord_proc"]["out"], True)
    ck("pet_still_listening", "petting detection listening" in f["pet_marker"]["out"], True)
    ck("second_client_ok", f["second_client_ok"], True)
    ck("health_after_flash", f["rpc_after"]["health_ok"], True)

    # 6) KWS live 复验
    k = ev["kws_verify"]
    live = k["live_mode_probe"]
    blob = live.get("out", "") + live.get("err", "")
    frames = blob.count("KWS_NONE") + blob.count("KWS_HIT")
    ck("kws_live_started", "KWS_LIVE_START" in live.get("err", ""), True)
    ck("kws_live_frames", frames > 0, True)
    ck("kws_no_device_busy", "Device busy" in blob or "Resource busy" in blob, False)
    ck("kws_worker_sha_unchanged", k["bin_sha256"],
       "1953245a7c8edd2a4a284dec6f4ba1c0a06663020cf80b35b73e6ef96b3edee1")

    for name, want in (override or {}).items():
        ck(name, check_value(checks, name), want)

    n_pass = sum(1 for c in checks if c["ok"])
    n_fail = len(checks) - n_pass
    return {
        "kind": "AUDIO_CAPTURE_SHARE_FIX",
        "verdict": "AUDIO_CAPTURE_SHARE_FIX_OK" if n_fail == 0 else "AUDIO_CAPTURE_SHARE_FIX_FAIL",
        "sources": SOURCES,
        "checks": checks,
        "n_pass": n_pass, "n_checks": len(checks), "n_fail": n_fail,
        "honesty": (
            "修复链路已闭环：pet 与 KWS 共享 capture，KWS live 读到帧且无 Device busy；"
            "但真人喊话命中、误唤醒率、功耗仍 UNVERIFIED。零 intent / 零 torque / 零物理门；"
            "ship_verdict=NOT_SHIPPABLE 不变。"
        ),
    }


def check_value(checks, name):
    for c in checks:
        if c["name"] == name:
            return c["got"]
    return None


def selftest():
    d = judge()
    assert d["verdict"] == "AUDIO_CAPTURE_SHARE_FIX_OK", d["verdict"]
    n = 0

    def bad(label, **kw):
        nonlocal n
        x = judge(**kw)
        assert x["verdict"] == "AUDIO_CAPTURE_SHARE_FIX_FAIL", (label, x["verdict"])
        n += 1

    base = {}
    for k in ("params", "registry", "edit", "main", "worker", "alsa_doc"):
        base[k] = open(os.path.join(ROOT, REL[k]), encoding="utf-8", errors="replace").read()
    t = dict(base)
    t["params"] = t["params"].replace(FRAGMENTS["params_explicit"], "WRONG")
    bad("frag_explicit_tamper", texts=t)
    t = dict(base)
    t["alsa_doc"] = t["alsa_doc"].replace(FRAGMENTS["alsa_split"], "REMOVED")
    bad("alsa_doc_tamper", texts=t)
    ev = {"plug_probe": json.loads(json.dumps(json.load(open(os.path.join(ROOT, REL["plug_probe"]), encoding="utf-8"))))}
    ev["plug_probe"]["plug_shared_pair"]["both_rc0_and_nonempty"] = False
    bad("plug_pair_tamper", ev=ev)
    ev = {"flash": json.loads(json.dumps(json.load(open(os.path.join(ROOT, REL["flash"]), encoding="utf-8"))))}
    ev["flash"]["installed_sha256"] = "0" * 64
    bad("flash_sha_tamper", ev=ev)
    ev = {"flash": json.loads(json.dumps(json.load(open(os.path.join(ROOT, REL["flash"]), encoding="utf-8"))))}
    ev["flash"]["arecord_proc"]["out"] = "arecord -D plughw:aic3104,0"
    bad("pet_not_shared", ev=ev)
    ev = {"kws_verify": json.loads(json.dumps(json.load(open(os.path.join(ROOT, REL["kws_verify"]), encoding="utf-8"))))}
    ev["kws_verify"]["live_mode_probe"]["out"] = ""
    bad("kws_zero_frames", ev=ev)
    ev = {"kws_verify": json.loads(json.dumps(json.load(open(os.path.join(ROOT, REL["kws_verify"]), encoding="utf-8"))))}
    ev["kws_verify"]["live_mode_probe"]["err"] += "Device busy"
    bad("kws_busy", ev=ev)
    ev = {"alsa_defaults": json.loads(json.dumps(json.load(open(os.path.join(ROOT, REL["alsa_defaults"]), encoding="utf-8"))))}
    ev["alsa_defaults"]["ipc_key"]["stdout"] = "defaults.pcm.ipc_key 1\n"
    bad("defaults_ipc_tamper", ev=ev)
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
    print(json.dumps({"verdict": d["verdict"], "n_pass": d["n_pass"],
                      "n_checks": d["n_checks"], "n_fail": d["n_fail"]}, ensure_ascii=False))
    return 0 if d["verdict"] == "AUDIO_CAPTURE_SHARE_FIX_OK" else 4


if __name__ == "__main__":
    raise SystemExit(main())
