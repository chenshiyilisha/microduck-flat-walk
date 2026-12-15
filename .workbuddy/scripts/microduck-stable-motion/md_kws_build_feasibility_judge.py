#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KWS worker 编译可行性判据（纯离线，零板写、零 intent、零刷机）。

背景（2026-12-12）：一度因 ldconfig/pkg-config 查不到 sherpa-onnx、WSL 缺
cmake/ninja/protoc，误判"KWS worker 无法离线编译"。一手查证纠正该误判：
sherpa-onnx Rust crate v2.0.4 的 sys build.rs 不依赖本地 cmake/protoc，而是
自动从官方 release 下载预编译 aarch64 静态库（libsherpa-onnx-core.a 等），
crate 自带 KeywordSpotter / KeywordSpotterConfig KWS API（keywords_file 或
keywords_buf）。实测 WSL `cargo check --target aarch64-unknown-linux-gnu` 成功。

本判据把"可行"从结论固化为可复核证据：核一手 release/crate API 落盘 JSON、
crate 源码逐字锚、以及实测编译产物清单。任何一项不满足都不能翻绿——
防止把"ldconfig 查不到"重新误判成"不可行"，也防止把"可编译"冒充"听懂唤醒词"。
"""
import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
EV = ROOT / ".workbuddy/evidence/sherpa-crate-probe"
CRATE = EV / "sherpa-onnx-2.0.4"
SYS = EV / "sherpa-onnx-sys-2.0.4"

RELEASE = "https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/tags/v2.0.4"
ASSET_STATIC = "sherpa-onnx-v2.0.4-linux-aarch64-static-lib.tar.bz2"
ASSET_SHA = "c0bf26fb6bee71201992fed8b331d5788041f95c5a38697f10d4926787502916"
ASSET_SIZE = 23947180
CRATE_VER = "2.0.4"
# 实测预编译库清单（build.rs 下载解包后 WSL target/ 下实见）
PREBUILT_LIBS = [
    "libsherpa-onnx-core.a", "libsherpa-onnx-c-api.a", "libsherpa-onnx-cxx-api.a",
    "libonnxruntime.a", "libsherpa-onnx-fst.a", "libkaldi-decoder-core.a",
    "libkaldi-native-fbank-core.a", "libutf8proc.a",
]
# crate 源码逐字锚（一手）
KWS_ANCHORS = [
    ("kws.rs", "pub struct KeywordSpotterConfig"),
    ("kws.rs", "pub keywords_file: Option<String>,"),
    ("kws.rs", "pub keywords_buf: Option<String>,"),
    ("kws.rs", "pub struct KeywordResult {"),
]
SYS_ANCHORS = [
    ("build.rs", "sherpa-onnx-v{version}-linux-aarch64-static-lib.tar.bz2"),
    ("build.rs", "const RELEASE_BASE_URL: &str = \"https://github.com/k2-fsa/sherpa-onnx/releases/download\";"),
]


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _loadj(name):
    return json.loads((EV / name).read_text(encoding="utf-8"))


def build_checks(rel, crate_meta, sys_meta, kws_src, sys_build, prebuilt_present,
                 buildcheck_log):
    c = []

    def ck(name, ok, got=None, exp=None):
        c.append({"name": name, "ok": bool(ok), "got": got, "exp": exp})

    assets = {a["name"]: a for a in rel.get("assets", [])}
    a = assets.get(ASSET_STATIC)
    ck("release_tag_v2_0_4", rel.get("tag_name") == "v" + CRATE_VER,
       rel.get("tag_name"), "v" + CRATE_VER)
    ck("aarch64_static_asset_present", a is not None)
    ck("asset_sha256", (a or {}).get("digest") == "sha256:" + ASSET_SHA,
       (a or {}).get("digest"), "sha256:" + ASSET_SHA)
    ck("asset_size", (a or {}).get("size") == ASSET_SIZE,
       (a or {}).get("size"), ASSET_SIZE)
    ck("crate_sherpa_version", (crate_meta.get("version") or {}).get("num") == CRATE_VER,
       (crate_meta.get("version") or {}).get("num"), CRATE_VER)
    ck("crate_sys_version", (sys_meta.get("version") or {}).get("num") == CRATE_VER,
       (sys_meta.get("version") or {}).get("num"), CRATE_VER)
    for fn, anchor in KWS_ANCHORS:
        ck("kws_anchor_" + anchor.split("(")[0].replace(" ", "_")[:28],
           anchor in kws_src.get(fn, ""))
    for fn, anchor in SYS_ANCHORS:
        ck("sys_anchor_" + ("static_lib" if "static-lib" in anchor else "base_url"),
           anchor in sys_build.get(fn, ""))
    ck("no_cmake_in_build_deps", "cmake" not in sys_build.get("_cargo_orig", ""))
    ck("no_protoc_in_build_deps", "protoc" not in sys_build.get("_cargo_orig", ""))
    ck("prebuilt_libs_downloaded", all(lib in prebuilt_present for lib in PREBUILT_LIBS),
       [lib for lib in PREBUILT_LIBS if lib not in prebuilt_present], [])
    ck("cross_check_finished", "Finished `dev` profile" in buildcheck_log,
       "Finished `dev` profile" in buildcheck_log, True)
    ck("cross_check_no_error", "[ERROR]" not in buildcheck_log and "error: could not compile" not in buildcheck_log)
    return c


def selftest():
    checks = []

    def ck(name, ok):
        checks.append({"name": name, "ok": bool(ok)})

    rel = {"tag_name": "v2.0.4", "assets": [
        {"name": ASSET_STATIC, "digest": "sha256:" + ASSET_SHA, "size": ASSET_SIZE}]}
    cm = {"version": {"num": "2.0.4"}}
    sm = {"version": {"num": "2.0.4"}}
    kws = {}
    for fn, a in KWS_ANCHORS:
        kws[fn] = kws.get(fn, "") + a + "\n"
    sb = {}
    for fn, a in SYS_ANCHORS:
        sb[fn] = sb.get(fn, "") + a + "\n"
    sb["_cargo_orig"] = "[build-dependencies]\nbzip2 = \"0.4\"\ntar = \"0.4\"\nureq = \"2.12\"\nzip = \"9\"\n"
    libs = set(PREBUILT_LIBS)
    log = "Compiling sherpa-onnx-sys v2.0.4\nFinished `dev` profile [unoptimized]"
    base = build_checks(rel, cm, sm, kws, sb, libs, log)
    ck("baseline_all_pass", all(c["ok"] for c in base))

    def run(**kw):
        args = dict(rel=rel, crate_meta=cm, sys_meta=sm, kws_src=kws, sys_build=sb,
                    prebuilt_present=libs, buildcheck_log=log)
        args.update(kw)
        return build_checks(**args)

    ck("neg_wrong_sha", not all(c["ok"] for c in run(rel={"tag_name": "v2.0.4", "assets": [
        {"name": ASSET_STATIC, "digest": "sha256:" + "0" * 64, "size": ASSET_SIZE}]})))
    ck("neg_asset_missing", not all(c["ok"] for c in run(rel={"tag_name": "v2.0.4", "assets": []})))
    ck("neg_kws_anchor_gone", not all(c["ok"] for c in run(
        kws_src={fn: "" for fn in kws})))
    ck("neg_sys_static_anchor_gone", not all(c["ok"] for c in run(
        sys_build={**sb, "build.rs": ""})))
    ck("neg_cmake_requirement", not all(c["ok"] for c in run(
        sys_build={**sb, "_cargo_orig": "[build-dependencies]\ncmake = \"0.1\"\n"})))
    ck("neg_prebuilt_lib_missing", not all(c["ok"] for c in run(
        prebuilt_present=libs - {"libsherpa-onnx-core.a"})))
    ck("neg_cross_check_failed", not all(c["ok"] for c in run(
        buildcheck_log="error: could not compile sherpa")))
    ck("check_count_ge_16", len(base) >= 16)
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

    rel = _loadj("release_v2.0.4.json")
    cm = _loadj("crate_sherpa.json")
    sm = _loadj("crate_sys.json")
    kws = {"kws.rs": (CRATE / "src/kws.rs").read_text(encoding="utf-8")}
    sb = {
        "build.rs": (SYS / "build.rs").read_text(encoding="utf-8"),
        "_cargo_orig": (SYS / "Cargo.toml.orig").read_text(encoding="utf-8"),
    }
    # 实测产物清单由 WSL 验证时落盘（本判据离线核对该清单）
    plist = EV / "prebuilt_libs.txt"
    libs = set(plist.read_text(encoding="utf-8").split()) if plist.exists() else set()
    blog = EV / "cross_check.log"
    log = blog.read_text(encoding="utf-8") if blog.exists() else ""
    checks = build_checks(rel, cm, sm, kws, sb, libs, log)
    ok = all(c["ok"] for c in checks)
    facts = {
        "provenance": "KWS_BUILD_FEASIBILITY_JUDGE",
        "kind": "OFFLINE_FEASIBILITY_JUDGE",
        "verified": "2026-12-12",
        "sources": {
            "release": RELEASE,
            "crate_sherpa": "https://crates.io/api/v1/crates/sherpa-onnx/2.0.4",
            "crate_sys": "https://crates.io/api/v1/crates/sherpa-onnx-sys/2.0.4",
            "crate_src": "crates.io sherpa-onnx-2.0.4.crate / sherpa-onnx-sys-2.0.4.crate",
        },
        "correction": (
            "误判纠正：ldconfig/pkg-config 查不到 sherpa-onnx + WSL 缺 cmake/ninja/protoc "
            "≠ 不可编译。sherpa-onnx-sys build.rs 从官方 release 拉预编译 aarch64 静态库，"
            "不需要本地 cmake/protoc；实测 WSL cargo check --target aarch64 成功。"
        ),
        "checks": checks,
        "n_checks": len(checks),
        "n_pass": sum(1 for c in checks if c["ok"]),
        "n_fail": sum(1 for c in checks if not c["ok"]),
        "safety": {"board_write": False, "flash": False, "intent": False,
                   "torque": False, "sound": False, "suspend": False},
        "honesty": (
            "可编译 ≠ 听懂唤醒词：本判据只证明 KWS worker 的 Rust 编译链可用"
            "（crate 有 KeywordSpotter API + 官方预编译 aarch64 静态库 + 实测交叉编译通过）。"
            "真实唤醒词识别、误唤醒率、功耗仍须模型部署到板 + 现场人声验证；"
            "本轮未改固件未刷机、零 intent 零上力。"
        ),
        "verdict": "KWS_BUILD_FEASIBLE" if ok else "KWS_BUILD_UNVERIFIED",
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
