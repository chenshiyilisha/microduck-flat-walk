#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KWS 模型制品完整性判据（纯离线、零板写、零 intent、零刷机）。

2026-12-12「把能做的做了」：上一轮只做了许可证澄清 + 模型 clone，但没有
逐文件核对本地 clone 与官方 ModelScope 清单是否一致，也没确认 KWS 运行所需
文件集。本判据把两件事闭环：
 1) 本地 22 个 blob 文件逐个对官方 API 清单的 sha256/size（Windows git checkout
    把文本 LF→CRLF，故二进制按原 sha 匹配、文本按 CRLF→LF 归一化后的 sha 匹配）；
 2) 运行所需文件集 + en.phone 前提纠正：sherpa-onnx KWS 源码原文
    "never builds a BPE encoder ... it does not need bpe_vocab"，本模型 phone-based
    （tokens 是音素 AA0/..，配 g2p.dict），官方清单根本无 en.phone。此前把
    "en.phone 逐文件归属 UNANSWERED" 当作落地阻断是错误前提——对 KWS 它非必需。

诚实边界：完整性 PASS ≠ 声学唤醒可用；未在板上跑 KWS、未测唤醒词/误唤醒，
suspend 后 SoC 停摆仍不能跑 KWS；站立物理门未碰。
"""
import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
EV = ROOT / ".workbuddy/evidence/kws-license-20261212"
MODEL = ROOT / ".workbuddy/evidence/kws-model-20261212/modelscope-zh-en-3M"
LIST = EV / "modelscope_filelist.json"
SRC = EV / "keyword-spotter.cc"

REPO_HEAD = "afc4a534ef85f2db4f84f05ed78eaac385b3387e"
SRC_SHA = "91d3fcef33cf764f8d223d7d1c12cba732ef13cc0afbf98672b8ab27eb598a79"
LIST_SHA = "779fb94095828f0bad616b6ef3345034669ad45d04f44d74ba92761cfc18cbfd"
# sherpa-onnx 源码逐字锚（跨行，含注释前导 " // "）
BPE_ANCHOR = ("// never builds a BPE encoder, so unlike the streaming recognizer it does not\n"
              "// need bpe_vocab.")
# KWS 运行最小三件套（encoder/decoder/joiner 各一组 chunk-8-left-64）+ tokens
RUNTIME_REQUIRED = [
    "onnx/encoder-epoch-13-avg-2-chunk-8-left-64.int8.onnx",
    "onnx/decoder-epoch-13-avg-2-chunk-8-left-64.onnx",
    "onnx/joiner-epoch-13-avg-2-chunk-8-left-64.int8.onnx",
    "data/lang_phone/tokens.txt",
]
TEXT_EXT = {".txt", ".md", ".json", ".dict", ".gitattributes", ".phone", ".yaml", ".yml"}


def _sha256(b):
    return hashlib.sha256(b).hexdigest()


def _read_local(rel):
    p = MODEL / rel
    if not p.exists():
        return None
    return p.read_bytes()


def official_blobs():
    """从官方 API 清单提取 blob 文件 {path: (sha256,size)}；缺字段不猜。"""
    d = json.loads(LIST.read_text(encoding="utf-8"))
    out = {}
    for f in d.get("Data", {}).get("Files", []):
        if f.get("Type") == "blob" and f.get("Path") and f.get("Sha256"):
            out[f["Path"]] = (f["Sha256"], int(f.get("Size", -1)))
    return out, d


def verify_file(rel, exp_sha, exp_size, local_bytes):
    """返回 (ok, mode)。二进制按原 sha；文本按 CRLF→LF 归一化 sha。"""
    if local_bytes is None:
        return False, "MISSING"
    sha = _sha256(local_bytes)
    if sha == exp_sha and len(local_bytes) == exp_size:
        return True, "RAW_SHA"
    if pathlib.PurePosixPath(rel).suffix.lower() in TEXT_EXT or rel.endswith(".gitattributes"):
        norm = local_bytes.replace(b"\r\n", b"\n")
        if _sha256(norm) == exp_sha:
            return True, "LF_NORMALIZED"
    return False, "SHA_MISMATCH"


def build_checks(blobs, verify_map, src_text, head, list_bytes, src_bytes):
    c = []

    def ck(name, ok, got=None, exp=None):
        c.append({"name": name, "ok": bool(ok), "got": got, "exp": exp})

    ck("evidence_list_sha", _sha256(list_bytes) == LIST_SHA, _sha256(list_bytes), LIST_SHA)
    ck("evidence_src_sha", _sha256(src_bytes) == SRC_SHA, _sha256(src_bytes), SRC_SHA)
    ck("official_blob_count_22", len(blobs) == 22, len(blobs), 22)
    ck("local_repo_head", head == REPO_HEAD, head, REPO_HEAD)
    ck("kws_no_bpe_anchor", BPE_ANCHOR in src_text)
    ck("kws_keywords_buf_supported", "keywords_buf" in src_text)
    # 官方清单里没有 en.phone（本模型 phone-based，配 g2p.dict）
    ck("no_en_phone_in_official_list", not any("en.phone" in k for k in blobs))
    ck("g2p_dict_in_official_list", "data/lang_phone/g2p.dict" in blobs)
    # 逐文件完整性
    mism = [r for r, v in verify_map.items() if not v["ok"]]
    ck("all_22_files_integrity", not mism and len(verify_map) == len(blobs),
       {"mismatch": mism, "n_checked": len(verify_map)},
       {"mismatch": [], "n_checked": len(blobs)})
    raw = [r for r, v in verify_map.items() if v["mode"] == "RAW_SHA"]
    norm = [r for r, v in verify_map.items() if v["mode"] == "LF_NORMALIZED"]
    ck("binary_raw_sha_ge_18", len(raw) >= 18, len(raw), ">=18")
    ck("text_lf_norm_ge_3", len(norm) >= 3, len(norm), ">=3")
    missing = [r for r in RUNTIME_REQUIRED if r not in blobs]
    ck("runtime_required_present", not missing, missing, [])
    return c


def selftest():
    checks = []

    def ck(name, ok):
        checks.append({"name": name, "ok": bool(ok)})

    # 恰好 22 个 blob：4 个 RUNTIME_REQUIRED + g2p.dict + 17 个其他 onnx。
    blobs = {}
    for r in RUNTIME_REQUIRED:
        blobs[r] = ("c" * 64, 300)
    blobs["data/lang_phone/g2p.dict"] = ("b" * 64, 200)
    i = 0
    while len(blobs) < 22:
        blobs["onnx/extra_%d.onnx" % i] = ("a" * 64, 100 + i)
        i += 1
    verify = {r: {"ok": True, "mode": "RAW_SHA"} for r in blobs}
    # 3 个文本按 LF 归一化（tokens.txt 必需在其中）——18 raw + 4 norm 满足门槛
    for r in list(verify)[:4]:
        verify[r]["mode"] = "LF_NORMALIZED"
    lb = b"list" * 10
    sb = (BPE_ANCHOR + "\nkeywords_buf").encode("utf-8")
    src_t = sb.decode("utf-8")
    base = build_checks(blobs, verify, src_t, REPO_HEAD, lb, sb)
    # 用与真值一致的 sha 覆盖，保证基线全绿
    global LIST_SHA, SRC_SHA
    saved_l, saved_s = LIST_SHA, SRC_SHA
    LIST_SHA, SRC_SHA = _sha256(lb), _sha256(sb)
    base = build_checks(blobs, verify, src_t, REPO_HEAD, lb, sb)
    ck("baseline_all_pass", all(c["ok"] for c in base))

    def run(mut_blobs=None, mut_verify=None, src=None, head=None, lb_=None, sb_=None):
        return build_checks(mut_blobs or blobs, mut_verify or verify,
                            src if src is not None else src_t,
                            head if head is not None else REPO_HEAD,
                            lb_ if lb_ is not None else lb,
                            sb_ if sb_ is not None else sb)

    v2 = dict(verify)
    bad = list(v2)[0]
    v2[bad] = {"ok": False, "mode": "SHA_MISMATCH"}
    ck("neg_one_file_sha_mismatch", not all(c["ok"] for c in run(mut_verify=v2)))
    b2 = dict(blobs)
    b2.pop(list(b2)[0])
    v3 = {k: v for k, v in verify.items() if k in b2}
    ck("neg_missing_blob", not all(c["ok"] for c in run(mut_blobs=b2, mut_verify=v3)))
    ck("neg_wrong_head", not all(c["ok"] for c in run(head="0" * 40)))
    ck("neg_bpe_anchor_gone", not all(c["ok"] for c in run(src="no bpe mention")))
    ck("neg_en_phone_injected", not all(c["ok"] for c in run(
        mut_blobs={**blobs, "data/lang_phone/en.phone": ("d" * 64, 400)})))
    ck("neg_runtime_file_missing", not all(c["ok"] for c in run(
        mut_blobs={k: v for k, v in blobs.items() if k != RUNTIME_REQUIRED[0]})))
    ck("neg_list_sha_changed", not all(c["ok"] for c in run(lb_=b"tampered")))
    ck("neg_src_sha_changed", not all(c["ok"] for c in run(sb_=b"tampered")))
    b4 = dict(blobs)
    b4.pop("data/lang_phone/g2p.dict", None)
    ck("neg_g2p_dict_missing", not all(c["ok"] for c in run(mut_blobs=b4)))
    ck("check_count_ge_12", len(base) >= 12)
    LIST_SHA, SRC_SHA = saved_l, saved_s
    n = sum(1 for c in checks if c["ok"])
    print("SELFTEST %d/%d %s" % (n, len(checks), "ALL_PASS" if n == len(checks) else "FAIL"))
    for c in checks:
        if not c["ok"]:
            print("  FAIL %s" % c["name"])
    return n == len(checks)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.selftest:
        return 0 if selftest() else 4

    lb = LIST.read_bytes()
    sb = SRC.read_bytes()
    blobs, api = official_blobs()
    verify_map = {}
    for rel, (exp_sha, exp_size) in blobs.items():
        ok, mode = verify_file(rel, exp_sha, exp_size, _read_local(rel))
        verify_map[rel] = {"ok": ok, "mode": mode,
                           "exp_sha": exp_sha, "exp_size": exp_size}
    head_p = MODEL / ".git/refs/heads/master"
    head = head_p.read_text(encoding="utf-8").strip() if head_p.exists() else None
    checks = build_checks(blobs, verify_map, sb.decode("utf-8", "replace"),
                          head, lb, sb)
    ok = all(c["ok"] for c in checks)
    raw = sum(1 for v in verify_map.values() if v["mode"] == "RAW_SHA")
    norm = sum(1 for v in verify_map.values() if v["mode"] == "LF_NORMALIZED")
    facts = {
        "provenance": "KWS_MODEL_INTEGRITY_JUDGE",
        "kind": "OFFLINE_ARTIFACT_INTEGRITY_JUDGE",
        "verified": "2026-12-12",
        "sources": {
            "modelscope_filelist": "https://www.modelscope.cn/api/v1/models/%s/repo/files?Revision=master&Recursive=true"
                                   % "pkufool/icefall-kws-zipformer-zh-en-3M-2025-12-20",
            "sherpa_src": "https://raw.githubusercontent.com/k2-fsa/sherpa-onnx/master/sherpa-onnx/csrc/keyword-spotter.cc",
        },
        "model": {"head": head, "local_path": str(MODEL.relative_to(ROOT)),
                  "n_official_blobs": len(blobs), "n_verified": len(verify_map),
                  "n_raw_sha": raw, "n_lf_normalized": norm},
        "file_verify": verify_map,
        "runtime": {"required": RUNTIME_REQUIRED, "en_phone_required": False,
                    "reason": "phone-based model (tokens=phonemes + g2p.dict); sherpa-onnx KWS never builds a BPE encoder / does not need bpe_vocab"},
        "checks": checks,
        "n_checks": len(checks),
        "n_pass": sum(1 for c in checks if c["ok"]),
        "n_fail": sum(1 for c in checks if not c["ok"]),
        "safety": {"board_write": False, "flash": False, "intent": False,
                   "torque": False, "sound": False, "suspend": False},
        "honesty": (
            "完整性 PASS 只证明本地 clone 与官方 ModelScope 清单逐文件一致（二进制原 sha / 文本 LF 归一化），"
            "以及 KWS 运行所需文件齐全、en.phone 对本 phone-based 模型非必需；"
            "不证明声学唤醒可用：未上板跑 KWS、未测唤醒词/误唤醒/功耗，suspend 后 SoC 停摆不能跑 KWS。"
            "tokens.txt/en.phone 逐文件许可证归属追问在 issue #3802 末条仍 UNANSWERED（商用留档保留该 caveat，"
            "但与完整性是两件事）。站立/HOME/0x0B/低压听感/走路录帧全未做，零 intent 零刷机零板写。"
        ),
        "verdict": "KWS_MODEL_INTEGRITY_OK" if ok else "KWS_MODEL_INTEGRITY_FAIL",
    }
    text = json.dumps(facts, ensure_ascii=False, indent=2, sort_keys=True)
    if args.out:
        p = pathlib.Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        print("[evidence] %s" % p)
    print(text[:2400])
    return 0 if ok else 4


if __name__ == "__main__":
    raise SystemExit(main())
