#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧：用 sherpa 官方真人 test_wavs + 官方 keywords.txt 跑 KWS 正对照（纯只读）。

一手来源：sherpa-onnx 官方 release
  sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.bz2 (sha 68447f4f… 校验一致)
  官方 'Test the model' 段用这些 wav + 这个 keywords.txt 展示命中
  (zh_3→周望军/文森特卡索/法国, zh_4→蒋友伯/女儿, zh_5→落实, en_0→LIGHT_UP, en_1→LOVELY_CHILD)。

目的：把"真人喊话能否命中"从 UNVERIFIED 推进——用官方已知能命中的真人录音，
      在**我方板上 worker(int8 模型)** 复现，验证模型+关键词+解码链在 aarch64 板上真能命中。
      若命中 → KWS 正对照 PASS(官方样本)，我方合成 TTS 零命中为 TTS 声学问题；
      若零命中 → 如实 NO_HIT，int8 量化/解码链差异待查，不假造 PASS。

安全：只用 /opt/robot/kws 现有 worker + 新传的 positive/ 样本目录，不改部署、
      不设自启、不碰 robotd/torque/intent、不接线到动作。输出单行 JSON。
"""
import glob
import json
import os
import subprocess

BASE = "/opt/robot/kws"
BIN = BASE + "/md-kws-worker"
POS = BASE + "/positive"
MODEL = BASE + "/model"
KW = POS + "/keywords.txt"
# A/B 对照：MODEL_DIR 环境变量可切到 model-fp32（默认现有 int8 model）。
MODEL = os.environ.get("MD_KWS_MODEL_DIR", MODEL)
MODEL_TAG = os.environ.get("MD_KWS_MODEL_TAG", "int8")


def run(cmd, timeout=60):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[:2000], "err": p.stderr.strip()[:600]}
    except Exception as e:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(e).__name__, str(e)[:200])}


def parse_events(stdout):
    hits, none = [], 0
    for ln in stdout.splitlines():
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            ev = json.loads(ln)
        except Exception:
            continue
        if ev.get("event") == "KWS_HIT":
            hits.append({"keyword": ev.get("keyword"), "tokens": ev.get("tokens")})
        elif ev.get("event") == "KWS_NONE":
            none += 1
    return hits, none


def main():
    out = {
        "kind": "OFFICIAL_TEST_WAV_POSITIVE_CONTROL_BOARD",
        "model_tag": MODEL_TAG,
        "model_dir": MODEL,
        "bin": os.path.isfile(BIN),
        "kw_exists": os.path.isfile(KW),
        "model_exists": os.path.isdir(MODEL),
    }
    results = []
    if out["bin"] and out["kw_exists"] and out["model_exists"]:
        for wav in sorted(glob.glob(POS + "/*.wav")):
            cmd = "%s --model %s --keywords %s --wav %s --threads 1" % (BIN, MODEL, KW, wav)
            r = run(cmd, timeout=60)
            hits, none = parse_events(r["out"])
            results.append({
                "wav": os.path.basename(wav),
                "rc": r["rc"],
                "hits": hits,
                "none_events": none,
                "stderr_head": r["err"][:200],
                "ok": r["rc"] == 0,
            })
    out["wavs"] = results
    out["total_wavs"] = len(results)
    out["wavs_ok"] = sum(1 for x in results if x["ok"])
    out["total_hits"] = sum(len(x["hits"]) for x in results)
    unique_keywords = sorted({h["keyword"] for x in results for h in x["hits"]})
    out["unique_keywords"] = unique_keywords
    # 判据：全部 wav 跑通(rc=0) 且至少命中官方 10 个关键词中的若干个
    out["verdict"] = (
        "OFFICIAL_POSITIVE_PASS" if (out["wavs_ok"] == out["total_wavs"] > 0 and out["total_hits"] > 0)
        else "OFFICIAL_POSITIVE_NO_HIT" if (out["wavs_ok"] == out["total_wavs"] > 0)
        else "OFFICIAL_POSITIVE_INCOMPLETE"
    )
    out["honesty"] = (
        "官方真人录音在我方板上 worker(int8)命中→证明模型/关键词/解码链 aarch64 可用；"
        "不等于用户现场喊话命中、不等于误唤醒率、不等于功耗；未接线到动作。"
    )
    out["safety"] = {
        "autostart": False, "touches_robotd": False, "torque": False,
        "intent": False, "config_change": False, "flash": False,
    }
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
