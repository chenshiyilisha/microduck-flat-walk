#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：读 seed-v5 的 manifest.json / .source，判断 release 来源与 contract 归属。

零写操作。输出单行 JSON。
"""
import hashlib
import json
import os
import subprocess

REL = "/opt/robot/policies/releases/seed-v5"


def run(cmd, timeout=12):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[:2000], "err": p.stderr.strip()[:300]}
    except Exception as e:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(e).__name__, str(e)[:160])}


def sha256(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception as e:
        return "%s: %s" % (type(e).__name__, str(e)[:120])


def read_text(path):
    try:
        return open(path, encoding="utf-8", errors="replace").read()[:4000]
    except Exception as e:
        return "<%s: %s>" % (type(e).__name__, str(e)[:120])


def main():
    manifest_path = os.path.join(REL, "manifest.json")
    mf_raw = read_text(manifest_path)
    mf = None
    try:
        mf = json.loads(mf_raw)
    except Exception:
        pass
    onnx_shas = {}
    for name in sorted(os.listdir(REL)) if os.path.isdir(REL) else []:
        if name.endswith(".onnx"):
            onnx_shas[name] = sha256(os.path.join(REL, name))
    facts = {
        "provenance": "BOARD_POLICY_MANIFEST_READONLY",
        "release": REL,
        "source_marker": read_text(os.path.join(REL, ".source")),
        "manifest_raw": mf_raw,
        "manifest_keys": sorted(mf.keys()) if isinstance(mf, dict) else None,
        "manifest_task": mf.get("task") if isinstance(mf, dict) else None,
        "manifest_onnx_sha256": mf.get("onnx_sha256") if isinstance(mf, dict) else None,
        "manifest_has_contract_field": (
            any("contract" in k.lower() for k in mf.keys()) if isinstance(mf, dict) else None),
        "onnx_sha256_actual": onnx_shas,
        "sha_matches_which": [n for n, s in onnx_shas.items()
                              if isinstance(mf, dict) and s == mf.get("onnx_sha256")],
        "contract_exists": os.path.isfile(os.path.join(REL, "deployment-contract.json")),
        "note": "只读 cat/sha256sum；未改任何文件。manifest.onnx_sha256 指向哪个 onnx 决定 task 归属。",
    }
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
