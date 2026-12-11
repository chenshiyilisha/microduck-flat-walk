#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OpenMV 开源对照判定器（离线，零板写）。

一手来源（2026-12-08 查证）：
  openmv/openmv README.md       https://raw.githubusercontent.com/openmv/openmv/master/README.md
                                sha256 c13775bfc834cbb72e805de4dee45b8c9b630179e50ad3e676a2191c1024a41f
  zxing-cpp LICENSE             https://raw.githubusercontent.com/zxing-cpp/zxing-cpp/master/LICENSE
                                sha256 c6596eb7be8581c18be736c846fb9173b69eccf6ef94c5135893ec56bd92ba08
  own: pollen-v0.15.1-full/docs/design/architecture.md, md_wifi_qr_decode.py, md_tof_calib.py

分层：AUDIT / OUR_STRENGTH / SAME / DIFFERENT。铁律：UNVERIFIED≠PASS；一手原文逐字落盘，
WebFetch 摘要不作锚；selftest 构造逐字照抄真源；负对照改坏必红；sum(layers)==n_pass。
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT_DEFAULT = HERE.parents[2]
EVID_DIR_NAME = "openmv-contrast-20261208"

SRC = {
    "openmv_readme": {
        "url": "https://raw.githubusercontent.com/openmv/openmv/master/README.md",
        "evidence": "openmv-README.md",
        "sha256": "c13775bfc834cbb72e805de4dee45b8c9b630179e50ad3e676a2191c1024a41f",
        "local": None,
    },
    "zxingcpp_license": {
        "url": "https://raw.githubusercontent.com/zxing-cpp/zxing-cpp/master/LICENSE",
        "evidence": "zxingcpp-LICENSE",
        "sha256": "c6596eb7be8581c18be736c846fb9173b69eccf6ef94c5135893ec56bd92ba08",
        "local": None,
    },
    "our_decode": {
        "url": "local: .workbuddy/scripts/microduck-wifi-qr/md_wifi_qr_decode.py",
        "evidence": None,
        "sha256": None,
        "local": ".workbuddy/scripts/microduck-wifi-qr/md_wifi_qr_decode.py",
    },
    "our_arch": {
        "url": "local: .upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full/docs/design/architecture.md",
        "evidence": None,
        "sha256": None,
        "local": ".upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full/docs/design/architecture.md",
    },
    "our_tof": {
        "url": "local: .workbuddy/scripts/microduck-tof-wire/md_tof_calib.py",
        "evidence": None,
        "sha256": None,
        "local": ".workbuddy/scripts/microduck-tof-wire/md_tof_calib.py",
    },
}

# 判据锚：全部逐字照抄落盘真源，禁止简化措辞。
A = {
    "gpl_zbar": "Some image library code is licensed under the GPL. This includes AGAST, LSD, and ZBAR.",
    "gpl_optout": "GPL code can be completely disabled in a build by defining `OMV_NO_GPL` in the `imlib_config.h` files.",
    "rpc_result": "With the RPC Library you can easily get image processing results, stream RAW or JPG image data",
    "rpc_motor": "have the OpenMV Cam control another Microcontroller for lower-level hardware control like driving motors.",
    "ae3_npu": "dual Ethos-U55 NPUs",
    "ae3_sensor": "an 8×8 distance sensor",
    "ae3_stm32": "powered by the STM32N6 microcontroller",
    "ae3_micropython": "OpenMV cameras are programmable in Python3",
    "apache": "Apache License",
    "apache_ver": "Version 2.0, January 2004",
    "our_zxing": "import zxingcpp",
    "our_zxing_doc": "zxingcpp 解码",
    "our_venv": "microduck-software/.venv-mjlab",
    "arch_intent": "- **Intents, not motor writes.** Remote clients send velocity, gaze target,",
    "arch_not_raw": "never raw joint commands.",
    "arch_authoritative": "`robotd` remains authoritative on fall",
    "our_tof_sensor": '"sensor": "VL53L5CX"',
}

LAYERS = {"AUDIT": 3, "OUR_STRENGTH": 1, "SAME": 2, "DIFFERENT": 3}


def has(text, needle):
    return needle in (text or "")


def check_all(t, sha_ok=True):
    ck = []

    def add(name, layer, ok, detail):
        ck.append({"name": name, "layer": layer, "status": "PASS" if ok else "FAIL",
                   "detail": detail})

    # AUDIT(3)：一手锚齐备且逐字命中；sha 按字节校验由调用方给出。
    add("sources_present", "AUDIT",
        all((t.get(k) or "").strip() for k in SRC) and sha_ok,
        "5 一手源非空且 sha256 匹配" if sha_ok else "sha256 mismatch")
    add("openmv_anchor_verbatim", "AUDIT",
        has(t.get("openmv_readme"), A["gpl_zbar"])
        and has(t.get("openmv_readme"), A["rpc_motor"])
        and has(t.get("openmv_readme"), A["ae3_sensor"]),
        "README 含 GPL/RPC/AE3 三条逐字锚")
    add("our_anchor_verbatim", "AUDIT",
        has(t.get("our_arch"), A["arch_intent"])
        and has(t.get("our_decode"), A["our_zxing"])
        and has(t.get("our_tof"), A["our_tof_sensor"]),
        "本地 architecture / decode / tof 三条逐字锚")

    # OUR_STRENGTH(1)：许可证边界。OpenMV QR 走 GPL ZBAR（需 OMV_NO_GPL 关），
    # 我们走 Apache-2.0 的 zxingcpp，不需要 GPL 豁免 —— 不是缺失，是更强。
    add("license_boundary_avoided", "OUR_STRENGTH",
        has(t.get("openmv_readme"), A["gpl_zbar"])
        and has(t.get("openmv_readme"), A["gpl_optout"])
        and has(t.get("zxingcpp_license"), A["apache"])
        and has(t.get("zxingcpp_license"), A["apache_ver"])
        and has(t.get("our_decode"), A["our_zxing"])
        and has(t.get("our_decode"), A["our_zxing_doc"])
        and not has(t.get("our_decode"), "import zbar"),
        "我们 zxingcpp(Apache-2.0) 避开 OpenMV 的 GPL ZBAR")

    # SAME(2)：RPC 分层与我们的 intent 分层核心同构。
    add("rpc_layer_isomorphism", "SAME",
        has(t.get("openmv_readme"), A["rpc_result"])
        and has(t.get("openmv_readme"), A["rpc_motor"])
        and has(t.get("our_arch"), A["arch_intent"])
        and has(t.get("our_arch"), A["arch_not_raw"]),
        "视觉结果外送/电机留主控 ≡ Intents, not motor writes")
    add("authority_on_safety", "SAME",
        has(t.get("our_arch"), A["arch_authoritative"])
        and has(t.get("openmv_readme"), A["rpc_motor"]),
        "安全裁决权保留在主控，与 OpenMV 主控分工同构")

    # DIFFERENT(3)：设计取向不同，非缺陷、非缺失。
    add("ae3_integrated_vs_distributed", "DIFFERENT",
        has(t.get("openmv_readme"), A["ae3_npu"])
        and has(t.get("openmv_readme"), A["ae3_sensor"])
        and has(t.get("our_tof"), A["our_tof_sensor"]),
        "AE3 一体化 8×8+NPU vs 我们独立 VL53L5CX，能力同层拓扑不同")
    add("stack_layer_mismatch", "DIFFERENT",
        has(t.get("openmv_readme"), A["ae3_stm32"])
        and has(t.get("openmv_readme"), A["ae3_micropython"])
        and has(t.get("our_decode"), A["our_venv"]),
        "OpenMV=STM32/MicroPython，我们=Linux/Python venv，不可整搬")
    add("no_transplant_claim", "DIFFERENT",
        has(t.get("openmv_readme"), A["ae3_npu"])
        and has(t.get("our_tof"), A["our_tof_sensor"])
        and has(t.get("our_arch"), A["arch_intent"]),
        "借鉴结论仅作选型/设计信号，不构成移植或板写动作")

    failed = [c["name"] for c in ck if c["status"] == "FAIL"]
    n_pass = len(ck) - len(failed)
    layers = {k: sum(1 for c in ck if c["layer"] == k) for k in LAYERS}
    verdict = "OPENMV_CONTRAST_OK" if not failed else "OPENMV_CONTRAST_FAIL"
    if sum(layers.values()) != len(ck) or layers != LAYERS:
        verdict = "OPENMV_LAYER_COUNT_BUG"
    return {"verdict": verdict, "n_pass": n_pass, "n_fail": len(failed),
            "layers": layers, "checks": ck, "failed": failed}


def _selftest_texts():
    # 逐字照抄落盘真源，禁止简化措辞。
    readme = (
        "# The Open-Source Machine Vision Project\n"
        "The OpenMV project brings machine vision to beginners with a user-friendly, open-source platform. OpenMV cameras are programmable in Python3 and feature advanced AI capabilities, including support for TensorFlow, ST Edge AI, and NPU acceleration through ARM Ethos-U55 and ST Neural-ART.\n"
        "The OpenMV-N6 is powered by the STM32N6 microcontroller, which features a 1GHz/600 GOPS NPU, hardware H.264 encoding, high-speed USB, ISP, GPU, and a high-speed μSD card slot.\n"
        "The OpenMV-AE3 is our smallest and most energy-efficient camera yet powered by the Alif Ensemble E3, with dual-core processors and dual Ethos-U55 NPUs. This ultra-low-power device can run YOLO models at 30 FPS while drawing only 0.25 W, and it consumes just 2.5 mW in deep sleep mode. It features a 1MP high-frame-rate color global shutter camera, an IMU, a microphone, an 8×8 distance sensor, and connectivity options such as high-speed USB, WiFi/BLE, and QWIIC—making it ideal for battery-powered AI vision applications.\n"
        "With the RPC Library you can easily get image processing results, stream RAW or JPG image data, or have the OpenMV Cam control another Microcontroller for lower-level hardware control like driving motors.\n"
        "Most of the code in the repository is licensed under the MIT license, with the following exceptions:\n"
        "* Some image library code is licensed under the GPL. This includes AGAST, LSD, and ZBAR. GPL code can be completely disabled in a build by defining `OMV_NO_GPL` in the `imlib_config.h` files.\n"
    )
    lic = (
        "                                 Apache License\n"
        "                           Version 2.0, January 2004\n"
        "                        http://www.apache.org/licenses/\n"
    )
    decode = (
        '"""QR 解码封装：UYVY 灰度 + zxingcpp 解码，含真实编解码对拍。\n'
        "依赖：microduck-software/.venv-mjlab（zxingcpp + numpy + PIL 已验证存在）。\n"
        "import zxingcpp\n"
    )
    arch = (
        "  threshold, `robotd` stops the robot on its own. Non-negotiable: networks\n"
        "  partition, LLMs stall mid-inference, laptops sleep.\n"
        "- **Intents, not motor writes.** Remote clients send velocity, gaze target,\n"
        '  "sit" — never raw joint commands. `robotd` remains authoritative on fall\n'
        "  detection, joint/thermal limits, and safe poses.\n"
    )
    tof = '               "frame_count": nframes, "stream": {"sensor": "VL53L5CX"}}\n'
    return {"openmv_readme": readme, "zxingcpp_license": lic, "our_decode": decode,
            "our_arch": arch, "our_tof": tof}


def selftest():
    base = _selftest_texts()
    results = []

    def run(t=None, sha_ok=True):
        return check_all(t if t is not None else base, sha_ok=sha_ok)

    def neg(name, key, needle, repl, expect):
        t = dict(base)
        assert needle in t[key], "anchor missing: %s / %s" % (key, needle)
        t[key] = t[key].replace(needle, repl, 1)
        assert t[key] != base[key], "tamper ineffective: %s" % name
        r = run(t=t)
        ok = any(c["name"] == expect and c["status"] == "FAIL" for c in r["checks"])
        results.append((name, ok))

    r0 = run()
    results.append(("base_ok", r0["n_fail"] == 0
                    and r0["verdict"] == "OPENMV_CONTRAST_OK"
                    and sum(r0["layers"].values()) == r0["n_pass"]))

    neg("neg_gpl_zbar_tampered", "openmv_readme", A["gpl_zbar"], "TAMPERED_GPL",
        "license_boundary_avoided")
    neg("neg_gpl_optout_tampered", "openmv_readme", A["gpl_optout"], "TAMPERED_OPTOUT",
        "license_boundary_avoided")
    neg("neg_apache_tampered", "zxingcpp_license", A["apache"], "MIT License",
        "license_boundary_avoided")
    neg("neg_our_zxing_to_zbar", "our_decode", A["our_zxing"], "import zbar",
        "license_boundary_avoided")
    neg("neg_rpc_motor_tampered", "openmv_readme", A["rpc_motor"], "TAMPERED_RPC",
        "rpc_layer_isomorphism")
    neg("neg_arch_intent_tampered", "our_arch", A["arch_intent"], "- **TAMPERED**",
        "rpc_layer_isomorphism")
    neg("neg_arch_not_raw_tampered", "our_arch", A["arch_not_raw"], "raw joint commands allowed.",
        "rpc_layer_isomorphism")
    neg("neg_tof_sensor_tampered", "our_tof", A["our_tof_sensor"], '"sensor": "TAMPERED"',
        "ae3_integrated_vs_distributed")
    neg("neg_ae3_sensor_tampered", "openmv_readme", A["ae3_sensor"], "a 1×1 distance sensor",
        "ae3_integrated_vs_distributed")
    neg("neg_stm32_tampered", "openmv_readme", A["ae3_stm32"], "powered by TAMPERED",
        "stack_layer_mismatch")
    results.append(("neg_sha_tampered", run(sha_ok=False)["n_fail"] > 0))

    r_layer = run(t={k: v for k, v in base.items()})
    results.append(("pos_layers_exact", all(
        c["status"] == "PASS" for c in r_layer["checks"])
        and r_layer["layers"] == LAYERS))

    n_ok = sum(1 for _, ok in results if ok)
    print("SELFTEST %d/%d ALL_%s" % (n_ok, len(results),
                                     "PASS" if n_ok == len(results) else "FAIL"))
    for name, ok in results:
        print("  %s %s" % ("PASS" if ok else "FAIL", name))
    return 0 if n_ok == len(results) else 3


def load_real(root):
    root = Path(root).resolve()
    ev = root / ".workbuddy" / "evidence" / EVID_DIR_NAME
    texts, sha_ok, meta = {}, True, {}
    for key, spec in SRC.items():
        p = ev / spec["evidence"] if spec["evidence"] else root / spec["local"]
        if not p.exists():
            texts[key] = ""
            sha_ok = False
            meta[key] = {"path": str(p), "exists": False}
            continue
        raw = p.read_bytes()
        texts[key] = raw.decode("utf-8", errors="replace")
        m = {"path": str(p), "exists": True, "bytes": len(raw),
             "sha256": hashlib.sha256(raw).hexdigest()}
        if spec["sha256"]:
            m["sha256_expected"] = spec["sha256"]
            m["sha_match"] = m["sha256"] == spec["sha256"]
            sha_ok = sha_ok and m["sha_match"]
        meta[key] = m
    return texts, sha_ok, meta


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--root", default=str(ROOT_DEFAULT))
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    if args.selftest:
        return selftest()

    texts, sha_ok, meta = load_real(args.root)
    r = check_all(texts, sha_ok=sha_ok)
    r["sources"] = meta
    r["evidence_dir"] = str(Path(args.root).resolve() / ".workbuddy" / "evidence" / EVID_DIR_NAME)
    r["note"] = ("借鉴结论仅作选型/设计信号；未移植 OpenMV 代码、未写板、未提交 git；"
                 "AE3 8x8 传感器型号未核实，按 UNVERIFIED 处理。")
    out = Path(args.out) if args.out else (Path(args.root).resolve()
                                           / ".workbuddy" / "evidence" / EVID_DIR_NAME
                                           / "openmv-contrast-judge.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")

    print("VERDICT %s PASS %d FAIL %d" % (r["verdict"], r["n_pass"], r["n_fail"]))
    for name, layer in (("sources_present", "AUDIT"), ("license_boundary_avoided", "OUR_STRENGTH"),
                        ("rpc_layer_isomorphism", "SAME"), ("ae3_integrated_vs_distributed", "DIFFERENT")):
        c = next((x for x in r["checks"] if x["name"] == name), None)
        if c:
            print("[%s] %s %s" % (layer, name, c["status"]))
    for c in r["checks"]:
        if c["status"] == "FAIL":
            print("  FAIL", c["name"], c["detail"][:120])
    print("OUT", str(out))
    return 0 if r["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
