#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：核查 policy releases 目录布局与 deployment-contract 缺失真相。

零写操作：只 find/ls/stat/cat 只读；输出单行 JSON。
背景：robot.health.reason 报
  policy unavailable: /opt/robot/policies/releases/seed-v5/deployment-contract.json
  No such file or directory
需要确认：releases 下到底有哪些 release、哪个有/没有 contract、
robotd 配置的 active policy 指向哪里、有无 ONNX/manifest 等配套文件。
"""
import glob
import json
import os
import subprocess

ROOT = "/opt/robot/policies"


def run(cmd, timeout=12):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[:4000], "err": p.stderr.strip()[:400]}
    except Exception as e:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(e).__name__, str(e)[:160])}


def tree_lines(root, maxdepth=4):
    out = run("find %s -maxdepth %d -printf '%%y %%p\\n' 2>/dev/null | sort" % (root, maxdepth))
    return out


def contract_inspect(path):
    if not os.path.isfile(path):
        return {"path": path, "exists": False}
    try:
        d = json.load(open(path, encoding="utf-8"))
        af = d.get("action_filter") if isinstance(d, dict) else None
        return {"path": path, "exists": True, "size": os.path.getsize(path),
                "keys": sorted(d.keys()) if isinstance(d, dict) else None,
                "schema": d.get("schema") if isinstance(d, dict) else None,
                "task": d.get("task") if isinstance(d, dict) else None,
                "prev_action": (af or {}).get("previous_action_observation") if isinstance(af, dict) else None}
    except Exception as e:
        return {"path": path, "exists": True, "error": "%s: %s" % (type(e).__name__, str(e)[:160])}


def main():
    releases = sorted(glob.glob(os.path.join(ROOT, "releases", "*")))
    rel = []
    for r in releases:
        entries = []
        try:
            entries = sorted(os.listdir(r))
        except Exception as e:
            entries = ["<listdir_error:%s>" % str(e)[:80]]
        rel.append({
            "path": r,
            "is_dir": os.path.isdir(r),
            "entries": entries,
            "contract": contract_inspect(os.path.join(r, "deployment-contract.json")),
            "onnx_files": [os.path.basename(x) for x in glob.glob(os.path.join(r, "*.onnx"))],
            "json_files": [os.path.basename(x) for x in glob.glob(os.path.join(r, "*.json"))],
        })
    facts = {
        "provenance": "BOARD_POLICY_RELEASES_READONLY",
        "root": ROOT,
        "root_exists": os.path.isdir(ROOT),
        "root_tree": tree_lines(ROOT, maxdepth=3),
        "releases": rel,
        "seed_v5_contract": contract_inspect(os.path.join(ROOT, "releases", "seed-v5", "deployment-contract.json")),
        "robotd_toml_policy_lines": run(
            "grep -nEi 'policy|release|seed|contract|model' "
            "/etc/robot/feetech-ft5/robotd.toml 2>/dev/null").get("out"),
        "note": "只读 find/ls/stat/cat；未改任何 policy 文件/配置。",
    }
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
