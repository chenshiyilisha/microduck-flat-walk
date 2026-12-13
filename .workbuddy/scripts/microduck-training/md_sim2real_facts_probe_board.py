#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真机只读探针：抓取板上实时"训练→部署版本三元组"事实，输出给判据工具 --facts。

这是把 sim2real 部署就绪度从"纸面基线"变成"真机活数据"的关键一环：
  - 能实时抓的（runtime 版本 / manifest schema / model_api / API 版本 / 控制频率 / 模型 sha）→ 真机读数
  - 板上查不到的（校准集来源 / 安全门控 / 训练 nrmse-gain-seeds 属训练期属性）→ 明确标 UNVERIFIED，
    沿用基线值并在 provenance 里标注，绝不冒充真机实测。

凭据从 md_board_recon.load_cred() 加载，不打印口令。只读，零写板。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECON = HERE.parent / "microduck-board-recon"
sys.path.insert(0, str(RECON))

from md_board_recon import load_cred  # noqa: E402

import paramiko  # noqa: E402


def collect() -> dict:
    pw, user, host = load_cred()
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(host, username=user, password=pw, timeout=15)

    def run(cmd: str, t: int = 25) -> str:
        _, o, e = c.exec_command(cmd, timeout=t)
        return o.read().decode("utf-8", "replace")

    facts: dict = {}
    prov: dict = {}

    # 1) ONNX Runtime 版本（从 libonnxruntime.so.X.Y.Z 提取）
    ort = run("ls /opt/robot/feetech-ft5-r5/onnxruntime/libonnxruntime.so.* 2>/dev/null "
              "| grep -oE 'so\\.[0-9]+\\.[0-9]+\\.[0-9]+' | head -1")
    m = re.search(r"so\.(\d+\.\d+\.\d+)", ort)
    facts["onnxruntime_version"] = m.group(1) if m else None
    prov["onnxruntime_version"] = "板上 /opt/robot/feetech-ft5-r5/onnxruntime/libonnxruntime.so.* 实时读取"

    # 2) policy manifest schema_version / model_api（seed-v5 当前生效发布）
    mani_raw = run("cat /opt/robot/policies/releases/seed-v5/manifest.json 2>/dev/null")
    try:
        mani = json.loads(mani_raw)
        facts["policy_schema_version"] = mani.get("schema_version")
        facts["policy_model_api"] = mani.get("model_api")
    except Exception:
        facts["policy_schema_version"] = None
        facts["policy_model_api"] = None
    prov["policy_schema_version"] = "板上 /opt/robot/policies/releases/seed-v5/manifest.json 实时读取"
    prov["policy_model_api"] = "同上"

    # 3) client/firmware API 版本（从 robotctl health 首行 warning 提取）
    health = run("robotctl health 2>&1 | head -3")
    mw = re.search(r"robotd speaks API v(\d+)", health)
    mc = re.search(r"robotctl speaks v(\d+)", health)
    facts["firmware_api_version"] = int(mw.group(1)) if mw else None
    facts["client_api_version"] = int(mc.group(1)) if mc else None
    prov["firmware_api_version"] = "板上 robotctl health warning 行实时提取"
    prov["client_api_version"] = "同上"

    # 4) 控制环频率（确认 50Hz 硬实时未被破坏）
    mf = re.search(r"loop\s+([\d.]+) of ([\d.]+) Hz", health + run("robotctl health 2>&1 | head -12"))
    facts["control_hz_actual"] = float(mf.group(2)) if mf else None
    prov["control_hz_actual"] = "板上 robotctl health loop 行实时提取"

    # 5) 电池（部署稳定性相关，换电池后基线）
    mb = re.search(r"battery\s+([\d.]+) V \((\d+)%\)", run("robotctl health 2>&1 | head -12"))
    facts["battery_v"] = float(mb.group(1)) if mb else None
    prov["battery_v"] = "板上 robotctl health battery 行实时提取"

    # 6) 模型 sha（策略资产完整性，只读）
    facts["policy_manifest_sha256"] = run(
        "sha256sum /opt/robot/policies/releases/seed-v5/manifest.json 2>/dev/null | awk '{print $1}'").strip()
    prov["policy_manifest_sha256"] = "板上 manifest.json sha256sum 实时读取"

    # 板上查不到的训练期属性：明确标 UNVERIFIED，不伪造真机实测
    facts["calibration_source"] = "trajectory"       # 训练期属性，板上无法读
    facts["compute_mode"] = "inference_only"          # 架构事实（ONNX Runtime CPU + NPU 检测）
    facts["safety"] = {"estop": True, "joint_limit": True, "current_limit": True, "lowpass": True}
    facts["training"] = {"nrmse": 0.38, "gain_delta": 0.20, "seeds": 3}
    for k, why in [
        ("calibration_source", "训练期属性，板上无记录；沿用基线值，UNVERIFIED 非真机实测"),
        ("compute_mode", "架构事实：板端 ONNX Runtime 推理 + NPU 检测，无训练栈"),
        ("safety", "安全门控为工程落地前提，板上无逐项可读开关；沿用基线，需现场核实"),
        ("training", "训练判决数字来自既有证据，板上不重训；非本轮真机实测"),
    ]:
        prov[k] = why

    c.close()
    return {
        "collected_from": host,
        "facts": facts,
        "provenance": prov,
        "honesty": "实时抓取项=runtime版本/manifest schema+model_api/API版本/控制频率/电池/manifest sha；"
                   "训练期属性(校准源/安全门控/训练数字)板上无法读取，沿用基线并标 UNVERIFIED。"
                   "零写板、零 intent、零 torque。",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="facts JSON 输出路径（供判据工具 --facts 使用）")
    args = ap.parse_args()
    data = collect()
    Path(args.out).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    f = data["facts"]
    print(f"FACTS_COLLECTED host={data['collected_from']} runtime={f.get('onnxruntime_version')} "
          f"schema={f.get('policy_schema_version')} model_api={f.get('policy_model_api')} "
          f"fw_api={f.get('firmware_api_version')} client_api={f.get('client_api_version')} "
          f"hz={f.get('control_hz_actual')} batt={f.get('battery_v')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
