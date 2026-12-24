#!/usr/bin/env python3
"""MicroDuck 统一工具箱 CLI —— 台账单一入口。

把 15 个 microduck-* 工具目录收敛成一条命令：定位工具、给出真实调用命令、
证据路径、只读/写板边界。AI 不再翻 209 份文档。

规范来源（省 token 四形态 + 台账）：
- 脚本=逻辑本体（本文件，--json/--list/--selftest）
- CLI=一句话入口（本文件）
- Skill=~/.workbuddy/skills/microduck-toolbox（触发词+判定规则）
- MCP=mcp_server.py（只读查询，默认不注册）
- 台账=tool-registry.json（机器可读单一索引）

铁律：UNVERIFIED≠PASS；本 CLI 只查询台账，不连板、不发 intent、不写寄存器。
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGISTRY = HERE / "tool-registry.json"
ROOT = "E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"

# 2026-12-24 用户立规「常用的东西要记下来，别每次用的时候花时间找，浪费token」：
# 高频路径/入口/环境常量内置进 CLI，一次 --quick 全拿到，不翻文档、不猜路径。
# 安全：绝不写明文密码（板凭据见用户级 MEMORY.md，脚本从 MD_SSH_PASS 读）。
QUICK = {
    "ROOT": ROOT,
    "PY": ROOT + "/microduck-software/.venv-mjlab/Scripts/python.exe",
    "TOOLBOX": ROOT + "/.workbuddy/scripts/microduck-toolbox/md_toolbox.py",
    "PITFALLS": ROOT + "/.workbuddy/evidence/_ssh_helper/md_pitfalls.py --find KW",
    "BOARD_PROBE": ROOT + "/.workbuddy/evidence/_ssh_helper/md_board_probe.py",
    "WSL_BUILD": ROOT + "/.workbuddy/evidence/_ssh_helper/md_wsl_build.py --env|--build control69",
    "PIPELINE": ROOT + "/.workbuddy/evidence/_ssh_helper/md_official_adapted_pipeline.py --status|--plan",
    "SUPINE_TRAIN": ROOT + "/.workbuddy/evidence/_ssh_helper/md_supine_getup_train.py",
    "CROSSCHECK": ROOT + "/.workbuddy/evidence/_ssh_helper/md_community_crosscheck.py",
    "TEACHER_GATE": ROOT + "/.workbuddy/evidence/_ssh_helper/md_hd1910_teacher_gate.py",
    "WSL": "wsl.exe + MicroDuckUbuntu WSL2 2.4.13.0 / kernel 5.15.167.4; idle Stopped != missing; aarch64 firmware only; wsl.exe -d MicroDuckUbuntu -- bash <LF script>",
    "BOARD": "192.168.50.216 为过期网段(12-24 确认不在线); 凭据见用户级 MEMORY.md / MD_SSH_PASS",
    "SOCKETS": "/run/{robotd,configd,media,tofd,padd}.sock",
    "SERVICES": "mediad/tofd/padd/robotd/autod.service",
    "SSOT": "docs/hardware/microduck-最优方案-价格硬件软件-2026-11-06.md",
    "INDEX": "docs/active/microduck-通用能力固化总索引与六层规范-2026-12-24.md",
    "REPORTS": "docs/active/ (官方栈线 / 9仓交叉 / 官方与本板差异 / 固化总索引 均在此)",
    "MEMORY_PROJ": ROOT + "/.workbuddy/memory/MEMORY.md",
    "MEMORY_USER": "~/.workbuddy/user-f161abcf-bcdf-4b1e-82f0-8a601ef5397b-personal/MEMORY.md",
    "APP_AI": ROOT + "/.workbuddy/evidence/_ssh_helper/md_android_app_ai.py --ai-context|--precheck|--cmd ui",
    "DUCK_AI": ROOT + "/.workbuddy/evidence/_ssh_helper/md_duck_ai.py --ai-context|--status|--plan",
    "JAVA_HOME": "E:/软件工具/OpenJdk17  (App assemble 必须 JDK17；默认 Adoptium JRE 无 javac)",
}

ACCESS_RANK = {"offline": 0, "offline-network": 1, "board-read": 2, "mixed": 3, "board-write": 4}


def quick_text() -> str:
    return "\n".join("[quick] %-13s %s" % (k, v) for k, v in QUICK.items())


def load_registry(path: Path = REGISTRY) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data


def _tool_blob(t: dict) -> str:
    return " ".join([
        t["id"], t["dir"], t["name"], " ".join(t.get("triggers", [])),
        t.get("entry", ""), t.get("note", ""),
    ]).lower()


def find_tools(reg: dict, kw: str, include_reference: bool = False,
               include_training: bool = True) -> list[dict]:
    """关键词定位：支持空格分词 AND（每个词都命中才算），兼容原整串子串语义。

    2026-12-14 修正：原实现把整个 kw 当单一子串，AI 用自然语言多词查询
    （如 '标定 SOP 真人'）必返回 0。改为分词 AND，空格/中文逗号皆可分。

    2026-12-17 补：include_reference=True 时把 reference_tools（借鉴/参考判据，
    不进门禁口径）也纳入检索，命中项带 tier=reference 标记。默认 False
    保持原有门禁查询语义/计数不变。

    2026-12-19 补：训练就绪池 training_ready_tools（训练计划/训练脚本/安装器/证据）
    默认纳入检索并打 tier=training-ready；它不进门禁 tools 数组，门禁计数不变。
    include_training=False 可回到纯门禁查询。
    """
    raw = kw.strip().lower()
    if not raw:
        return []
    words = [w for w in raw.replace(",", " ").replace("，", " ").split() if w]
    if not words:
        return []
    hits = []
    pools = list(reg["tools"])
    if include_reference:
        # 复制并打标，避免污染台账本体
        pools += [dict(t, tier="reference") for t in reg.get("reference_tools", [])]
    if include_training:
        pools += [dict(t, tier="training-ready") for t in reg.get("training_ready_tools", [])]
    for t in pools:
        blob = _tool_blob(t)
        # 整串命中优先（保留原语义），否则要求每个分词都命中
        if raw in blob or all(w in blob for w in words):
            hits.append(t)
    return hits


def find_entry(reg: dict, tid: str) -> dict | None:
    """按 id 查条目：门禁 tools → reference_tools → training_ready_tools。"""
    hit = next((t for t in reg["tools"] if t["id"] == tid), None)
    if hit:
        return hit
    hit = next((t for t in reg.get("reference_tools", []) if t["id"] == tid), None)
    if hit:
        return hit
    return next((t for t in reg.get("training_ready_tools", []) if t["id"] == tid), None)


def describe(t: dict, brief: bool = False) -> str:
    """brief=True 省掉 note 长文本（AI 只需 cmd/selftest/evidence），节省 token。"""
    tier = " [reference/非门禁]" if t.get("tier") == "reference" else (
        " [training-ready/非门禁]" if t.get("tier") == "training-ready" else "")
    lines = [
        "[%s] %s%s" % (t["id"], t["name"], tier),
        "  access : %s" % t["access"],
        "  cmd    : %s" % t["cmd"],
        "  selftest: %s" % t.get("selftest", "-"),
    ]
    for k, v in (t.get("common") or {}).items():
        lines.append("  %-9s: %s" % (k, v))
    lines.append("  evidence: %s" % t.get("evidence", "-"))
    if not brief:
        lines.append("  note    : %s" % t.get("note", "-"))
    return "\n".join(lines)


def summarize(reg: dict) -> str:
    tools = reg["tools"]
    by_access = {}
    for t in tools:
        by_access[t["access"]] = by_access.get(t["access"], 0) + 1
    parts = ["%d tools" % len(tools)]
    for k in sorted(by_access, key=lambda x: ACCESS_RANK.get(x, 9)):
        parts.append("%s=%d" % (k, by_access[k]))
    if reg.get("training_ready_tools"):
        parts.append("training_ready=%d" % len(reg["training_ready_tools"]))
    return " / ".join(parts)


# ---------------- selftest (负对照) ----------------
def selftest() -> int:
    reg = load_registry()
    checks = []

    def add(name, cond):
        checks.append((name, bool(cond)))

    add("registry_has_v1_schema", reg.get("schema") == "microduck-tool-registry/v1")
    add("registry_has_tools", len(reg.get("tools", [])) >= 10)
    add("all_tools_have_id", all(t.get("id") for t in reg["tools"]))
    add("all_tools_have_cmd", all(t.get("cmd", "").startswith(("$PY", "bash")) for t in reg["tools"]))
    add("all_tools_have_access", all(t.get("access") in ACCESS_RANK for t in reg["tools"]))
    add("all_tools_have_selftest_key", all("selftest" in t for t in reg["tools"]))
    add("all_tools_have_evidence_key", all("evidence" in t for t in reg["tools"]))
    add("find_by_trigger_gate", any(t["id"] == "stable-motion" for t in find_tools(reg, "gate")))
    add("find_by_trigger_wifi", any(t["id"] == "wifi-qr" for t in find_tools(reg, "配网")))
    add("find_by_trigger_ankle", any(t["id"] == "sim-truth" for t in find_tools(reg, "ankle_right")))
    add("find_by_trigger_twin", any(t["id"] == "sim-truth" for t in find_tools(reg, "数字孪生")))
    add("find_by_trigger_bimo", any(t["id"] == "sim-truth" for t in find_tools(reg, "Bimo")))
    add("find_by_trigger_cpg", any(t["id"] == "sim-truth" for t in find_tools(reg, "傅里叶步态")))
    add("find_by_trigger_toddlerbot", any(t["id"] == "sim-truth" for t in find_tools(reg, "ToddlerBot")))
    add("find_by_trigger_fetch", any(t["id"] == "official-fetch" for t in find_tools(reg, "查资料")))
    add("find_by_trigger_codeload", any(t["id"] == "official-fetch" for t in find_tools(reg, "codeload")))
    # 2026-12-15：平地放手站稳 SOP（站立不稳/init卡/mje超/膝盖塌）
    add("find_flat_stand_by_kw", any(t["id"] == "flat-stand-sop" for t in find_tools(reg, "平地放手")))
    add("find_flat_stand_multiword", any(t["id"] == "flat-stand-sop" for t in find_tools(reg, "init 卡住 mje")))
    add("find_flat_stand_by_knee", any(t["id"] == "flat-stand-sop" for t in find_tools(reg, "膝盖塌")))
    # 2026-12-15 补：一手根因订正四个结论的省token检索（tilt88/开环/卡关节+髋/fanhao塌）
    add("find_flat_by_tilt88", any(t["id"] == "flat-stand-sop" for t in find_tools(reg, "tilt88 侧躺")))
    add("find_flat_by_openloop", any(t["id"] == "flat-stand-sop" for t in find_tools(reg, "init 开环")))
    add("find_flat_by_hip_stall", any(t["id"] == "flat-stand-sop" for t in find_tools(reg, "卡关节 髋")))
    # 2026-12-15 补：base s11 训练结算器
    add("find_base_settle", any(t["id"] == "base-s11-settle" for t in find_tools(reg, "训练结算")))
    add("find_base_settle_ckpt", any(t["id"] == "base-s11-settle" for t in find_tools(reg, "ckpt链 reward趋势")))
    # 2026-12-15 续25：torque触发源收口 + SOP真证据回放
    add("find_torque_source", any(t["id"] == "torque-source-audit" for t in find_tools(reg, "上力触发源")))
    add("find_torque_who", any(t["id"] == "torque-source-audit" for t in find_tools(reg, "torque谁打开的")))
    add("find_sop_replay", any(t["id"] == "sop-replay-real" for t in find_tools(reg, "真数据必拦截")))
    add("find_four_evidence_consistency", any(t["id"] == "four-evidence-consistency" for t in find_tools(reg, "四份证据 口径一致性")))
    # 2026-12-15 续26：全标量趋势审计（课程冻结/同配方）
    add("find_fullscale_trend", any(t["id"] == "fullscale-trend-audit" for t in find_tools(reg, "全标量趋势")))
    add("find_curriculum_frozen", any(t["id"] == "fullscale-trend-audit" for t in find_tools(reg, "课程冻结 同配方续训")))
    # 2026-12-15 续28：续训产物健康 + 导出闭环
    add("find_ckpt_onnx_integrity", any(t["id"] == "ckpt-onnx-integrity" for t in find_tools(reg, "续训产物健康")))
    add("find_onnx_export_closure", any(t["id"] == "ckpt-onnx-integrity" for t in find_tools(reg, "onnx闭环")))
    # 2026-12-15 续29：对称性试点长跑进度/判决就绪度
    add("find_pilot_progress", any(t["id"] == "pilot-progress" for t in find_tools(reg, "试点进度")))
    add("find_pilot_verdict_ready", any(t["id"] == "pilot-progress" for t in find_tools(reg, "判决就绪度")))
    # 2026-12-15 续30：对称性试点排期/节奏（还要跑多久/跨天/停训窗口）
    add("find_pilot_schedule", any(t["id"] == "pilot-schedule" for t in find_tools(reg, "试点排期")))
    add("find_pilot_schedule_multi", any(t["id"] == "pilot-schedule" for t in find_tools(reg, "还要跑多久 跨天")))
    # 2026-12-15 续31：XGO-Duck 量产唤醒词方案对照（许可证分层/双后端/共享麦克风）
    add("find_xgoduck_kws_contrast", any(t["id"] == "xgoduck-kws-contrast" for t in find_tools(reg, "量产KWS对照")))
    add("find_wake_license_layer", any(t["id"] == "xgoduck-kws-contrast" for t in find_tools(reg, "唤醒模型许可证 能借鉴吗 权重")))
    # 2026-12-15 续32：XGO-Duck 量产控制栈对照（分层/硬件零位/BAM 执行器/分级低电）
    add("find_xgoduck_control_stack", any(t["id"] == "xgoduck-control-stack" for t in find_tools(reg, "量产控制架构 100Hz舵机总线")))
    # 2026-12-15 续33：XGO-Duck 量产安全恢复/避障对照（跌倒/堵转/桥接/AEC/ToF）
    add("find_xgoduck_safety_recovery", any(t["id"] == "xgoduck-safety-recovery" for t in find_tools(reg, "跌倒恢复 堵转过流 AEC自唤醒 对照")))
    # 2026-12-15 续34：XGO-Duck 站立IMU/反馈就绪/增益只读对照（IMU标定/重力融合/按关节就绪/增益只读）
    add("find_xgoduck_stance_imu", any(t["id"] == "xgoduck-stance-imu" for t in find_tools(reg, "站立IMU 增益只读 写寄存器 拍板")))
    add("find_xgoduck_symmetry", any(t["id"] == "xgoduck-symmetry" for t in find_tools(reg, "mirror_loss 数据增广 镜像损失 路线相反")))
    add("find_community11", any(t["id"] == "community11-fresh-audit" for t in find_tools(reg, "11仓 最新 深挖")))
    add("find_pet_detect", any(t["id"] == "pet-detect-feasibility" for t in find_tools(reg, "pet-detect 可行性 听摸 worker")))
    add("find_repos_contract", any(t["id"] == "repos-contract-audit" for t in find_tools(reg, "11仓 契约 交叉审计")))
    add("find_license_matrix", any(t["id"] == "license-matrix" for t in find_tools(reg, "许可证 矩阵 非商业")))
    add("find_pitfall_docs", any(t["id"] == "pitfall-docs-coverage" for t in find_tools(reg, "踩坑 文档 覆盖 映射")))
    add("find_two_repos_deepdive", any(t["id"] == "two-repos-deepdive-20261216" for t in find_tools(reg, "OpenMicroDuck easyduck")))
    add("find_model_artifact_lineage", any(t["id"] == "model-artifact-lineage-20261216" for t in find_tools(reg, "模型工件 血缘 一等工件")))
    add("find_sign_matrix", any(t["id"] == "sign-matrix-portability-20261216" for t in find_tools(reg, "符号矩阵 可移植 J S")))
    add("find_official_layout_heading", any(t["id"] == "official-layout-heading-20261216" for t in find_tools(reg, "官方 65D 61D mouth heading")))
    add("find_by_id", any(t["id"] == "audit-cli" for t in find_tools(reg, "audit-cli")))
    # 多词 AND 定位（2026-12-14）：AI 自然语言查询不扑空
    add("find_multiword_and", any(t["id"] == "kws-field-calibration-sop" for t in find_tools(reg, "标定 SOP 真人")))
    add("find_multiword_comma", any(t["id"] == "kws-field-calibration-sop" for t in find_tools(reg, "标定，SOP，真人")))
    add("find_multiword_nomix_red", not any(t["id"] == "wifi-qr" for t in find_tools(reg, "标定 SOP 真人")))
    # brief 描述省 note
    add("describe_brief_omits_note", "note" not in describe(reg["tools"][0], brief=True))
    add("describe_full_has_note", "note    :" in describe(reg["tools"][0], brief=False))
    add("find_empty_returns_none", find_tools(reg, "") == [])
    add("find_nomatch_returns_none", find_tools(reg, "__no_such_tool__") == [])
    add("board_apply_is_write", next(t for t in reg["tools"] if t["id"] == "board-apply")["access"] == "board-write")
    add("audit_cli_is_offline", next(t for t in reg["tools"] if t["id"] == "audit-cli")["access"] == "offline")
    add("describe_has_cmd", "cmd" in describe(reg["tools"][0]))
    add("summary_nonempty", bool(summarize(reg)))

    # 2026-12-24：--quick 常用速查（路径存在性 + 无明文凭据负对照）
    add("quick_has_core_keys", len(QUICK) >= 12 and all(k in QUICK for k in ("ROOT", "PY", "WSL", "BOARD", "TOOLBOX")))
    add("quick_text_has_all", all("[quick] %-13s" % k in quick_text() for k in QUICK))
    add("quick_py_exists", Path(QUICK["PY"]).is_file())
    add("quick_toolbox_exists", Path(QUICK["TOOLBOX"]).is_file())
    # 负对照：quick 文本绝不出现板口令（口令只从环境变量 MD_SSH_PASS 读取，不硬编码进仓）
    _env_pw = os.environ.get("MD_SSH_PASS", "")
    add("quick_no_plaintext_password",
        (not _env_pw or _env_pw not in quick_text())
        and not re.search(r"password\s*[:=]\s*\S+", quick_text(), re.I))
    add("quick_has_app_ai", "APP_AI" in QUICK and "md_android_app_ai.py" in QUICK["APP_AI"])
    add("find_android_app_ai", any(t["id"] == "android-app-ai" for t in find_tools(reg, "控 App")))
    add("find_android_app_jdk", any(t["id"] == "android-app-ai" for t in find_tools(reg, "OpenJdk17")))
    add("quick_has_duck_ai", "DUCK_AI" in QUICK and "md_duck_ai.py" in QUICK["DUCK_AI"])
    add("find_duck_ai", any(t["id"] == "duck-ai" for t in find_tools(reg, "duck-ai")))
    add("find_duck_ai_robot", any(t["id"] == "duck-ai" for t in find_tools(reg, "控真机")))
    add("find_debug_harness", any(t["id"] == "debug-harness" for t in find_tools(reg, "写前守卫")))
    add("find_ai_control_gateway", any(t["id"] == "ai-control-gateway" for t in find_tools(reg, "ai-control-gateway")))
    add("find_ai_control_judge", any(t["id"] == "ai-control-judge" for t in find_tools(reg, "ai-control-judge")))
    neg_quick = dict(QUICK, PY="/nonexistent/python.exe")
    add("neg_quick_bad_py_detected", not Path(neg_quick["PY"]).is_file())

    # 2026-12-17：reference_tools（借鉴/参考判据，不进139门禁）可检索 + 负对照
    add("has_reference_tools_section", len(reg.get("reference_tools", [])) == 8)
    add("ref_all_tagged_non_gate", all(
        t.get("tier") == "reference" and t.get("gated") is False
        for t in reg.get("reference_tools", [])))
    add("ref_not_in_gate_tools", not any(
        t["id"] in {x["id"] for x in reg.get("reference_tools", [])}
        for t in reg["tools"]))
    add("find_ref_command_lease", any(
        t["id"] == "mozi-command-lease" for t in find_tools(reg, "命令租约", include_reference=True)))
    add("find_ref_maturity", any(
        t["id"] == "mozi-deployment-maturity" for t in find_tools(reg, "成熟度标签", include_reference=True)))
    add("find_ref_direction_table", any(
        t["id"] == "mozi-direction-table-fault" for t in find_tools(reg, "方向表 防呆", include_reference=True)))
    add("find_ref_obs_layers", any(
        t["id"] == "rhoban-observation-layers" for t in find_tools(reg, "三层观测", include_reference=True)))
    add("find_ref_reward_curriculum", any(
        t["id"] == "rhoban-reward-curriculum" for t in find_tools(reg, "reward 阶段课程", include_reference=True)))
    add("find_ref_verdict_e2e", any(
        t["id"] == "verdict-chain-e2e-rehearsal" for t in find_tools(reg, "判决链 演练", include_reference=True)))
    add("ref_hidden_without_flag", not any(
        t["id"] == "mozi-command-lease" for t in find_tools(reg, "命令租约")))
    add("describe_ref_has_cmd", "cmd" in describe(dict(reg["reference_tools"][0], tier="reference")))
    add("describe_ref_tagged", "[reference/非门禁]" in describe(dict(reg["reference_tools"][0], tier="reference")))
    add("find_entry_ref", (find_entry(reg, "rhoban-observation-layers") or {}).get("id") == "rhoban-observation-layers")

    # 2026-12-18：头颈重校→首次走路成功证据链（12-17晚里程碑，省token一键查）
    add("find_headneck_walk", any(t["id"] == "headneck-walk-milestone" for t in find_tools(reg, "头颈 重校 走路")))
    add("find_headneck_lift", any(t["id"] == "headneck-walk-milestone" for t in find_tools(reg, "头抬不起来 30号舵机")))
    add("find_walk_success", any(t["id"] == "headneck-walk-milestone" for t in find_tools(reg, "走成功了吗 能走多远")))

    # 2026-12-18：本机 BLE 配网客户端 + Noise 协议栈（省token一键查）
    add("find_ble_provision", any(t["id"] == "ble-noise-client" for t in find_tools(reg, "蓝牙配网 BLE连板 duck-6a07")))
    add("find_noise_stack", any(t["id"] == "ble-noise-offline" for t in find_tools(reg, "Noise协议 NNpsk0 BLE加密握手")))

    # 2026-12-18：连板/网络排障方法论（ping不可信/假OPEN/深信服/VPN劫持/指纹锚）
    add("find_board_link_fail", any(t["id"] == "board-link-diagnose" for t in find_tools(reg, "连板失败 连不上板")))
    add("find_fake_open", any(t["id"] == "board-link-diagnose" for t in find_tools(reg, "ping通但SSH不通 TCP假open")))
    add("find_sangfor_vpn", any(t["id"] == "board-link-diagnose" for t in find_tools(reg, "深信服拦截 VPN劫持路由")))
    add("find_board_ip_fp", any(t["id"] == "board-link-diagnose" for t in find_tools(reg, "板真IP 指纹比对")))

    # 2026-12-18：Kotlin/App BLE 与板端一致性（核 Python 同款 nonce bug）
    add("find_kotlin_parity", any(t["id"] == "kotlin-ble-parity" for t in find_tools(reg, "Kotlin有问题吗 App侧BLE")))
    add("find_kotlin_nonce", any(t["id"] == "kotlin-ble-parity" for t in find_tools(reg, "Kotlin nonce Kotlin加密")))
    # 2026-12-18：App 板 IP 默认值纠错一键查
    add("find_app_board_ip", any(t["id"] == "app-board-ip-fix" for t in find_tools(reg, "app要更新吗 板IP默认值 写死假IP")))
    add("find_app_ip_backfill", any(t["id"] == "app-board-ip-fix" for t in find_tools(reg, "SSH默认主机 视频连不上 net.status回填")))
    # 2026-12-18：PC 控制台开源借鉴一键查
    add("find_pc_console_borrow", any(t["id"] == "pc-console-borrow" for t in find_tools(reg, "其他开源有值得借鉴的吗 把能借鉴的都借鉴过来")))
    add("find_console_paradigm", any(t["id"] == "pc-console-borrow" for t in find_tools(reg, "本地拉了十几个开源项目 控制台范式落地")))
    # 2026-12-18：Echo-RoboWorld 外部借鉴审计一键查
    add("find_echorw_borrow", any(t["id"] == "echorw-borrow" for t in find_tools(reg, "Echo-RoboWorld 能借鉴的借鉴进来 外部印证")))
    add("find_echorw_default_deny", any(t["id"] == "echorw-borrow" for t in find_tools(reg, "默认拒绝审计门 显式approved 视频世界模型范式")))
    # 2026-12-19：L3 语音控制动作（并入 kws-decision-gate，不新增工具）
    add("find_l3_voice_command", any(t["id"] == "kws-decision-gate" for t in find_tools(reg, "L3 语音控制 喊坐下起来走")))
    add("find_l3_sit_toggle", any(t["id"] == "kws-decision-gate" for t in find_tools(reg, "sit_toggle 坐起 语义错位")))
    add("find_l3_bridge", any(t["id"] == "kws-decision-gate" for t in find_tools(reg, "L3中间层 语音bridge KWS_HIT转intent")))
    add("find_l3_optimal", any(t["id"] == "kws-decision-gate" for t in find_tools(reg, "命令词分worker伪需求 多关键词同表 per-keyword冷却 latch吞命令修复")))
    # 2026-12-19：L3 传输层离线契约（stdout 消费链缺口有解，并入 kws-decision-gate）
    add("find_l3_transport", any(t["id"] == "kws-decision-gate" for t in find_tools(reg, "KWS传输层契约 AF_UNIX事件通道 worker单向client 专属socket落板")))
    # 2026-12-19：L3 落板代码草案（可执行草案+runbook，并入 kws-decision-gate）
    add("find_l3_flash_draft", any(t["id"] == "kws-decision-gate" for t in find_tools(reg, "落板代码草案 kwsd消费者 逐命令runbook")))
    # 2026-12-19：L3 编译验证 + ROOT 坑修复（并入 kws-decision-gate）
    add("find_l3_compile", any(t["id"] == "kws-decision-gate" for t in find_tools(reg, "编译验证 ROOT坑")))
    # 2026-12-19：L3 落板 dry_run 实跑（并入 kws-decision-gate）
    add("find_l3_flash_run", any(t["id"] == "kws-decision-gate" for t in find_tools(reg, "落板实跑 dry_run链路")))

    # 2026-12-19：training_ready_tools（训练计划/脚本/安装器/证据，不进门禁 tools）
    add("has_training_ready_section", len(reg.get("training_ready_tools", [])) == 14)
    add("tr_all_tagged_non_gate", all(
        t.get("tier") == "training-ready" and t.get("gated") is False
        for t in reg.get("training_ready_tools", [])))
    gate_ids = {x["id"] for x in reg["tools"]}
    ref_ids = {x["id"] for x in reg.get("reference_tools", [])}
    tr_ids = {x["id"] for x in reg.get("training_ready_tools", [])}
    add("tr_not_in_gate_tools", not (tr_ids & gate_ids))
    add("tr_not_in_reference_tools", not (tr_ids & ref_ids))
    add("tr_cmd_offline_or_bash", all(
        t.get("cmd", "").startswith(("$PY", "bash")) for t in reg["training_ready_tools"]))
    add("find_tr_training_plan", any(
        t["id"] == "training-plan-20261219" for t in find_tools(reg, "训练计划 不计时间成本")))
    add("find_tr_preflight", any(
        t["id"] == "training-ready-preflight" for t in find_tools(reg, "训练就绪 总检")))
    add("find_tr_dance", any(
        t["id"] == "training-ready-p6a" for t in find_tools(reg, "P6a 舞蹈")))
    add("find_tr_hop", any(
        t["id"] == "training-ready-p6d" for t in find_tools(reg, "小跳 happy-hop 离地35mm")))
    add("find_tr_plant_gate", any(
        t["id"] == "plant-gate-kp8" for t in find_tools(reg, "plant门 kp8")))
    add("find_tr_source_gate", any(
        t["id"] == "p6-source-gates" for t in find_tools(reg, "源码门 跳台")))
    add("tr_hidden_without_flag", not any(
        t["id"] == "training-plan-20261219"
        for t in find_tools(reg, "训练计划", include_training=False)))
    add("find_entry_tr", (find_entry(reg, "training-ready-p6d") or {}).get("id") == "training-ready-p6d")
    add("describe_tr_tagged", "[training-ready/非门禁]" in describe(
        dict(reg["training_ready_tools"][0], tier="training-ready")))
    add("describe_tr_has_cmd", "cmd" in describe(reg["training_ready_tools"][0]))
    # 2026-12-19 走查回归：plant-gate-kp8 的 cmd 必须指向真正会输出 detected/kp_fw
    # 的 apply_to_live.py --check --json，不能是纯数据模块 plant_spec.py(执行零输出)。
    _pg = next((x for x in reg["training_ready_tools"] if x["id"] == "plant-gate-kp8"), {})
    add("tr_plant_gate_cmd_executable", "apply_to_live.py --check --json" in _pg.get("cmd", ""))
    add("tr_plant_gate_cmd_not_data_module", "plant_spec.py" not in _pg.get("cmd", ""))
    add("tr_plant_gate_common_executable", "apply_to_live.py --check --json" in
        (_pg.get("common", {}).get("检查", "")))

    # 2026-12-19 走查回归：Skill 文档里的命令必须可原样复制执行。
    # 坑1=microduck-toolbox/SKILL.md 用了 $ROOT 却没定义；坑2=把整条命令塞进一个引号；
    # 坑3=microduck-audit-cli/references/commands.md 相对 CLI 路径没先 cd 到仓库根。
    _skills = Path.home() / ".workbuddy" / "skills"
    _tb_doc = _skills / "microduck-toolbox" / "SKILL.md"
    _ac_doc = _skills / "microduck-audit-cli" / "references" / "commands.md"
    _ix_doc = HERE.parents[2] / "docs" / "active" / "microduck-训练就绪六层固化总索引-2026-12-19.md"
    _tb_txt = _tb_doc.read_text(encoding="utf-8") if _tb_doc.exists() else ""
    _ac_txt = _ac_doc.read_text(encoding="utf-8") if _ac_doc.exists() else ""
    _ix_txt = _ix_doc.read_text(encoding="utf-8") if _ix_doc.exists() else ""
    add("skill_quickstart_defines_root", 'ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"' in _tb_txt)
    add("skill_no_whole_command_quote", '"$PY -u $ROOT/' not in _tb_txt)
    add("audit_cli_doc_cds_to_root", 'cd "$ROOT" || exit 1' in _ac_txt)
    add("index_quickstart_points_to_py",
        'T="$ROOT/.workbuddy/scripts/microduck-toolbox/md_toolbox.py"' in _ix_txt)
    add("index_quickstart_not_directory", 'T=".workbuddy/scripts/microduck-toolbox"' not in _ix_txt)

    # 负对照：改坏台账必须变红
    bad = copy.deepcopy(reg)
    bad["tools"][0]["access"] = "__bogus__"
    add("neg_bad_access_rejected", not all(t.get("access") in ACCESS_RANK for t in bad["tools"]))
    bad2 = copy.deepcopy(reg)
    bad2["tools"][0]["cmd"] = "rm -rf /"
    add("neg_bad_cmd_rejected", not all(t.get("cmd", "").startswith(("$PY", "bash")) for t in bad2["tools"]))
    bad3 = copy.deepcopy(reg)
    bad3["tools"] = []
    add("neg_empty_registry_rejected", not (len(bad3.get("tools", [])) >= 10))

    n_pass = sum(1 for _, ok in checks if ok)
    n_fail = len(checks) - n_pass
    for name, ok in checks:
        print("[%s] %s" % ("PASS" if ok else "FAIL", name))
    print("SELFTEST %d/%d PASS" % (n_pass, len(checks)))
    return 0 if n_fail == 0 else 3


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="MicroDuck 统一工具箱：一条命令定位任意工具")
    ap.add_argument("--quick", action="store_true", help="常用路径/命令/环境速查（省 token 零翻找）")
    ap.add_argument("--list", action="store_true", help="列出全部工具（精简）")
    ap.add_argument("--find", metavar="KW", help="按关键词/触发词定位工具")
    ap.add_argument("--describe", metavar="ID", help="返回某工具的完整调用命令")
    ap.add_argument("--brief", action="store_true", help="describe 省掉 note 长文本（省 token）")
    ap.add_argument("--json", action="store_true", help="结构化输出")
    ap.add_argument("--selftest", action="store_true", help="负对照自检（脱板）")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    if args.quick:
        if args.json:
            print(json.dumps(QUICK, ensure_ascii=False, indent=1))
        else:
            print(quick_text())
        return 0

    reg = load_registry()

    if args.find:
        hits = find_tools(reg, args.find, include_reference=True)
        if args.json:
            print(json.dumps({"query": args.find, "n": len(hits),
                              "tools": [t["id"] for t in hits]}, ensure_ascii=False))
        else:
            print("[find] %s -> %d hit(s)" % (args.find, len(hits)))
            for t in hits:
                tag = " [reference/非门禁]" if t.get("tier") == "reference" else (
                    " [training-ready/非门禁]" if t.get("tier") == "training-ready" else "")
                print("  %-32s %s%s" % (t["id"], t["name"], tag))
        return 0 if hits else 2

    if args.describe:
        hit = find_entry(reg, args.describe)
        if not hit:
            print("[describe] NOT_FOUND %s" % args.describe)
            return 2
        if args.json:
            obj = dict(hit)
            if args.brief:
                obj.pop("note", None)
            print(json.dumps(obj, ensure_ascii=False, indent=1))
        else:
            print(describe(hit, brief=args.brief))
        return 0

    # default = --list
    if args.json:
        print(json.dumps({"schema": reg["schema"], "summary": summarize(reg),
                          "tools": reg["tools"]}, ensure_ascii=False, indent=1))
    else:
        print("[toolbox] %s" % summarize(reg))
        for t in reg["tools"]:
            print("  %-22s %-10s %s" % (t["id"], t["access"], t["name"]))
        print("[toolbox] 用 --find KW 定位 / --describe ID 看调用命令")
    return 0


if __name__ == "__main__":
    sys.exit(main())
