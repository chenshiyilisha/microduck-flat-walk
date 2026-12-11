#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：核验 VelStand(1cbf8730...) contract/manifest/onnx 三者是否自洽。

判断能否作为 walk/stand 槽位的健康 policy 来源。零写操作。输出单行 JSON。
"""
import hashlib
import json
import os

D = "/opt/robot/feetech-ft5-r5/models/1cbf8730eadd75a5704332c9f3c10f60"


def sha256(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for c in iter(lambda: fh.read(1 << 20), b""):
                h.update(c)
        return h.hexdigest()
    except Exception as e:
        return "ERR:%s" % str(e)[:80]


def load(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception as e:
        return {"_error": "%s: %s" % (type(e).__name__, str(e)[:120])}


def main():
    c = load(os.path.join(D, "deployment-contract.json"))
    m = load(os.path.join(D, "manifest.json"))
    onnx = os.path.join(D, "policy.onnx")
    onnx_sha = sha256(onnx) if os.path.isfile(onnx) else None
    keys = ("schema", "task", "slot", "role", "robot_mode", "control_hz",
            "input_dim", "output_dim", "target_firmware", "required_policy_settings",
            "hardware_adapter_required", "hardware_calibration", "deployment_verified",
            "previous_action_observation", "action_filter", "inference_action_scale",
            "trained_action_scale", "onnx_metadata")
    csel = {k: c[k] for k in keys if isinstance(c, dict) and k in c}
    msel = {k: m[k] for k in ("schema_version", "model_api", "obs_len", "action_len",
                             "onnx_sha256", "task", "robot") if isinstance(m, dict) and k in m}
    # 板上 manifest 是否像单模型 export manifest
    manifest_onnx_sha = m.get("onnx_sha256") if isinstance(m, dict) else None
    facts = {
        "provenance": "BOARD_VELSTAND_CONTRACT_READONLY",
        "dir": D,
        "contract": csel,
        "manifest": msel,
        "manifest_keys": sorted(m.keys()) if isinstance(m, dict) else None,
        "onnx_sha256_actual": onnx_sha,
        "manifest_sha_matches_onnx": (manifest_onnx_sha == onnx_sha) if manifest_onnx_sha else None,
        "manifest_task_matches_contract": (
            m.get("task") == c.get("task")) if (isinstance(m, dict) and isinstance(c, dict)) else None,
        "has_manifest_sha_field": bool(manifest_onnx_sha),
        "note": "只读；未改任何文件。sha/task 绑定按 deployment.rs Contract::load() 规则核对。",
    }
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
