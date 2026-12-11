#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：核查 control48 实际加载的 policy 目录（feetech-ft5-r5/models）是否带 contract。

对比两组：
  A) seed-v5（schema-2 策略集，被 robotd.toml 的 walk/stand 指向）—— 无 contract
  B) /opt/robot/feetech-ft5-r5/models/<sha>/（sitstand/ground_pick/kick/roulade）—— 待查
输出单层 JSON。
"""
import glob
import json
import os

FEETECH_MODELS = "/opt/robot/feetech-ft5-r5/models"


def inspect_dir(d):
    entries = []
    try:
        entries = sorted(os.listdir(d))
    except Exception as e:
        entries = ["<err:%s>" % str(e)[:60]]
    cp = os.path.join(d, "deployment-contract.json")
    c = {"exists": os.path.isfile(cp)}
    if c["exists"]:
        try:
            j = json.load(open(cp, encoding="utf-8"))
            c["keys"] = sorted(j.keys()) if isinstance(j, dict) else None
            c["schema"] = j.get("schema") if isinstance(j, dict) else None
            c["task"] = j.get("task") if isinstance(j, dict) else None
        except Exception as e:
            c["error"] = str(e)[:100]
    return {"dir": d, "entries": entries, "contract": c,
            "has_onnx": any(x.endswith(".onnx") for x in entries)}


def main():
    groups = []
    for d in sorted(glob.glob(os.path.join(FEETECH_MODELS, "*"))):
        if os.path.isdir(d):
            groups.append(inspect_dir(d))
    # roller 特殊路径
    roller = "/opt/robot/feetech-ft5-r5/roller/standup"
    if os.path.isdir(roller):
        groups.append(inspect_dir(roller))
    facts = {
        "provenance": "BOARD_POLICY_DIRS_READONLY",
        "feetech_models_root": FEETECH_MODELS,
        "root_exists": os.path.isdir(FEETECH_MODELS),
        "groups": groups,
        "n_with_contract": sum(1 for g in groups if g["contract"]["exists"]),
        "n_total": len(groups),
        "note": "只读；未改任何文件。",
    }
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
