#!/usr/bin/env python3
"""MicroDuck 只读工具箱 MCP server（stdio, JSON-RPC 2.0 最小子集）。

严格遵循项目一手判据 mcp-exposure-audit.json:
  decision = NO_WRITE_MCP / READONLY_DEFERRED
  "若未来有需求，须独立 server + 白名单只读 + 人工确认，不复用写句柄"

本 server 满足全部四条：
  1. 独立 server（不复用任何 robotd/写句柄）
  2. 白名单只读（4 个 tool 全是 query；evidence_read 限 registry 声明的证据路径）
  3. 人工确认：默认不注册到 mcp.json，须用户显式 Trust 才激活
  4. 不复用写句柄：无任何 paramiko/SSH/intent/torque 代码路径

不依赖 mcp SDK（venv 无 mcp 库），用 stdlib 实现 MCP 2025-06-18
initialize / tools/list / tools/call 三条消息。

安全：
- 只服务 stdio；不监听网络端口
- evidence_read 路径必须落在 registry tools[].evidence 白名单内，否则拒绝
- 不返回凭据/口令/argv 敏感字段
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGISTRY = HERE / "tool-registry.json"
ROOT = HERE.parents[2]  # .workbuddy/scripts/microduck-toolbox -> repo root

PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "microduck-toolbox-readonly", "version": "1.0.0"}

TOOLS = [
    {
        "name": "toolbox_list",
        "description": "列出全部 MicroDuck 工具（id/access/名称）。只读查询台账，不执行工具。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "toolbox_find",
        "description": "按关键词或触发词定位工具，返回匹配的 id 与名称。",
        "inputSchema": {
            "type": "object",
            "properties": {"kw": {"type": "string", "description": "关键词，如 配网/ToF/gate"}},
            "required": ["kw"],
        },
    },
    {
        "name": "toolbox_describe",
        "description": "返回某工具的完整调用命令、证据路径、只读/写板边界。仅查询，不执行。",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string", "description": "工具 id，如 stable-motion"}},
            "required": ["id"],
        },
    },
    {
        "name": "evidence_read",
        "description": "读取已落盘的证据 JSON 摘要（verdict/n_pass/n_fail/level）。路径须在台账白名单内。",
        "inputSchema": {
            "type": "object",
            "properties": {"evidence": {"type": "string", "description": "台账中登记的 evidence 相对路径"}},
            "required": ["evidence"],
        },
    },
]


def load_registry() -> dict:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def allowed_evidence(reg: dict) -> set[str]:
    out = set()
    pools = [reg["tools"], reg.get("reference_tools", []),
             reg.get("training_ready_tools", [])]
    for pool in pools:
        for t in pool:
            ev = t.get("evidence", "")
            if ev:
                out.add(ev)
    # 目录型证据：允许其下 .json 文件
    return out


def resolve_evidence(reg: dict, rel: str) -> Path | None:
    """白名单校验：rel 必须是登记的 evidence 路径之一（或其目录下的 .json）。"""
    allowed = allowed_evidence(reg)
    if rel not in allowed:
        # 目录白名单：rel 形如 dir/x.json，父目录在 allowed 且以 / 结尾语义
        for a in allowed:
            if a.endswith("/") and rel.startswith(a) and rel.endswith(".json"):
                return ROOT / rel
            if a.rstrip("/") + "/" in rel and rel.endswith(".json"):
                return ROOT / rel
        return None
    return ROOT / rel


def call_tool(name: str, args: dict) -> dict:
    """返回 MCP content 数组。所有分支只读。"""
    reg = load_registry()
    if name == "toolbox_list":
        lines = ["%s | %s | %s" % (t["id"], t["access"], t["name"]) for t in reg["tools"]]
        return {"content": [{"type": "text", "text": "\n".join(lines)}]}
    if name == "toolbox_find":
        # 与 md_toolbox.find_tools 保持同一语义：空格/逗号分词 AND（2026-12-14 修）。
        # 内联而非 import，保持 MCP 单文件只读、无外部依赖；selftest 有 CLI/MCP 一致性对照。
        # 2026-12-17 补：同时检索 reference_tools（借鉴/参考判据，不进门禁），标注 reference。
        # 2026-12-19 补：training_ready_tools（训练计划/脚本/安装器/证据）默认可检索，
        # 标注 training-ready；不进门禁 tools 数组，门禁计数不变。
        kw = (args.get("kw") or args.get("query") or "").strip().lower()
        words = [w for w in kw.replace(",", " ").replace("，", " ").split() if w]
        hits = []
        if words:
            pool = [(t, "") for t in reg["tools"]]
            pool += [(t, " [reference/非门禁]") for t in reg.get("reference_tools", [])]
            pool += [(t, " [training-ready/非门禁]") for t in reg.get("training_ready_tools", [])]
            for t, tag in pool:
                blob = " ".join([t["id"], t["name"], " ".join(t.get("triggers", []))]).lower()
                if kw in blob or all(w in blob for w in words):
                    hits.append((t, tag))
        text = "\n".join("%s | %s%s" % (t["id"], t["name"], tag) for t, tag in hits) or "NO_MATCH"
        return {"content": [{"type": "text", "text": text}]}
    if name == "toolbox_describe":
        tid = args.get("id") or ""
        t = next((x for x in reg["tools"] if x["id"] == tid), None)
        tag = ""
        if not t:
            t = next((x for x in reg.get("reference_tools", []) if x["id"] == tid), None)
            if t:
                tag = " [reference/非门禁]"
        if not t:
            t = next((x for x in reg.get("training_ready_tools", []) if x["id"] == tid), None)
            if t:
                tag = " [training-ready/非门禁]"
        if not t:
            return {"content": [{"type": "text", "text": "NOT_FOUND %s" % tid}], "isError": True}
        text = "\n".join([
            "[%s] %s%s" % (t["id"], t["name"], tag),
            "access : %s" % t["access"],
            "cmd    : %s" % t["cmd"],
            "evidence: %s" % t.get("evidence", "-"),
        ])
        return {"content": [{"type": "text", "text": text}]}
    if name == "evidence_read":
        rel = args.get("evidence") or ""
        p = resolve_evidence(reg, rel)
        if p is None:
            return {"content": [{"type": "text", "text": "EVIDENCE_NOT_WHITELISTED %s" % rel}],
                    "isError": True}
        if not p.exists():
            return {"content": [{"type": "text", "text": "EVIDENCE_NOT_FOUND %s" % rel}],
                    "isError": True}
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            return {"content": [{"type": "text", "text": "EVIDENCE_UNREADABLE %s" % type(e).__name__}],
                    "isError": True}
        keys = ["verdict", "level", "n_pass", "n_fail", "can_actuate", "decision"]
        summary = {k: d[k] for k in keys if k in d}
        return {"content": [{"type": "text", "text": json.dumps(summary, ensure_ascii=False)}]}
    return {"content": [{"type": "text", "text": "UNKNOWN_TOOL %s" % name}], "isError": True}


def dispatch(msg: dict) -> dict | None:
    method = msg.get("method")
    mid = msg.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        }}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name") or ""
        args = params.get("arguments") or {}
        try:
            result = call_tool(name, args)
        except Exception as e:
            result = {"content": [{"type": "text", "text": "ERROR %s: %s" % (type(e).__name__, str(e)[:120])}],
                      "isError": True}
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    if method == "notifications/initialized" or method.startswith("notifications/"):
        return None
    if mid is not None:
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32601, "message": "method not found: %s" % method}}
    return None


def selftest() -> int:
    """负对照自检：验证所有 tool 只读、白名单拒绝生效。"""
    checks = []

    def add(name, cond):
        checks.append((name, bool(cond)))

    names = [t["name"] for t in TOOLS]
    add("four_readonly_tools", len(names) == 4)
    add("no_write_tool", not any(w in n for n in names
                                 for w in ("write", "apply", "enable", "torque", "connect", "exec")))
    add("evidence_read_is_query", "evidence_read" in names)
    add("init_has_protocol", dispatch({"method": "initialize", "id": 1})["result"]["protocolVersion"] == PROTOCOL_VERSION)
    tools_resp = dispatch({"method": "tools/list", "id": 2})
    add("tools_list_returns_4", len(tools_resp["result"]["tools"]) == 4)
    add("unknown_method_rejected", dispatch({"method": "bogus", "id": 3})["error"]["code"] == -32601)
    add("notification_no_reply", dispatch({"method": "notifications/initialized"}) is None)
    add("find_gate", "stable-motion" in dispatch({"method": "tools/call", "id": 4,
        "params": {"name": "toolbox_find", "arguments": {"kw": "gate"}}})["result"]["content"][0]["text"])
    add("find_sim_truth", "sim-truth" in dispatch({"method": "tools/call", "id": 9,
        "params": {"name": "toolbox_find", "arguments": {"kw": "ankle_right"}}})["result"]["content"][0]["text"])
    sim_ev = dispatch({"method": "tools/call", "id": 10,
        "params": {"name": "toolbox_describe", "arguments": {"id": "sim-truth"}}})
    add("describe_sim_truth", "sim-truth" in sim_ev["result"]["content"][0]["text"] and
        not sim_ev["result"].get("isError"))
    add("find_bimo_via_mcp", "sim-truth" in dispatch({"method": "tools/call", "id": 11,
        "params": {"name": "toolbox_find", "arguments": {"kw": "Bimo"}}})["result"]["content"][0]["text"])
    add("find_cpg_via_mcp", "sim-truth" in dispatch({"method": "tools/call", "id": 12,
        "params": {"name": "toolbox_find", "arguments": {"kw": "CPG"}}})["result"]["content"][0]["text"])
    add("find_toddlerbot_via_mcp", "sim-truth" in dispatch({"method": "tools/call", "id": 15,
        "params": {"name": "toolbox_find", "arguments": {"kw": "ToddlerBot"}}})["result"]["content"][0]["text"])
    add("find_fetch_via_mcp", "official-fetch" in dispatch({"method": "tools/call", "id": 13,
        "params": {"name": "toolbox_find", "arguments": {"kw": "查资料"}}})["result"]["content"][0]["text"])
    # 多词 AND + CLI/MCP 一致性（2026-12-14）：防止 CLI 修了 MCP 没修的分裂
    multi = dispatch({"method": "tools/call", "id": 16,
        "params": {"name": "toolbox_find", "arguments": {"kw": "标定 SOP 真人"}}})["result"]["content"][0]["text"]
    add("find_multiword_via_mcp", "kws-field-calibration-sop" in multi and multi.count("\n") == 0)
    add("find_query_alias", "kws-field-calibration-sop" in dispatch({"method": "tools/call", "id": 17,
        "params": {"name": "toolbox_find", "arguments": {"query": "标定 SOP 真人"}}})["result"]["content"][0]["text"])
    # 2026-12-15：平地放手站稳 SOP —— MCP 也能定位（CLI/MCP 一致性对照）
    add("find_flat_stand_via_mcp", "flat-stand-sop" in dispatch({"method": "tools/call", "id": 18,
        "params": {"name": "toolbox_find", "arguments": {"kw": "平地放手"}}})["result"]["content"][0]["text"])
    add("find_flat_stand_multi_via_mcp", "flat-stand-sop" in dispatch({"method": "tools/call", "id": 19,
        "params": {"name": "toolbox_find", "arguments": {"kw": "init 卡住 mje"}}})["result"]["content"][0]["text"])
    add("describe_flat_stand_via_mcp", "md_flat_stand_sop.py" in dispatch({"method": "tools/call", "id": 20,
        "params": {"name": "toolbox_describe", "arguments": {"id": "flat-stand-sop"}}})["result"]["content"][0]["text"])
    add("find_four_evidence_via_mcp", "four-evidence-consistency" in dispatch({"method": "tools/call", "id": 21,
        "params": {"name": "toolbox_find", "arguments": {"kw": "四份证据 口径一致性"}}})["result"]["content"][0]["text"])
    add("find_fullscale_trend_via_mcp", "fullscale-trend-audit" in dispatch({"method": "tools/call", "id": 22,
        "params": {"name": "toolbox_find", "arguments": {"kw": "全标量趋势 课程冻结"}}})["result"]["content"][0]["text"])
    add("find_ckpt_onnx_via_mcp", "ckpt-onnx-integrity" in dispatch({"method": "tools/call", "id": 23,
        "params": {"name": "toolbox_find", "arguments": {"kw": "续训产物 onnx闭环"}}})["result"]["content"][0]["text"])
    add("find_pilot_progress_via_mcp", "pilot-progress" in dispatch({"method": "tools/call", "id": 24,
        "params": {"name": "toolbox_find", "arguments": {"kw": "试点进度 判决就绪度"}}})["result"]["content"][0]["text"])
    add("find_pilot_schedule_via_mcp", "pilot-schedule" in dispatch({"method": "tools/call", "id": 25,
        "params": {"name": "toolbox_find", "arguments": {"kw": "试点排期 停训窗口"}}})["result"]["content"][0]["text"])
    add("find_xgoduck_kws_via_mcp", "xgoduck-kws-contrast" in dispatch({"method": "tools/call", "id": 26,
        "params": {"name": "toolbox_find", "arguments": {"kw": "量产KWS对照 唤醒模型许可证"}}})["result"]["content"][0]["text"])
    add("find_xgoduck_control_stack_via_mcp", "xgoduck-control-stack" in dispatch({"method": "tools/call", "id": 27,
        "params": {"name": "toolbox_find", "arguments": {"kw": "量产控制架构 硬件零位 执行器瓶颈 对照"}}})["result"]["content"][0]["text"])
    add("find_xgoduck_safety_recovery_via_mcp", "xgoduck-safety-recovery" in dispatch({"method": "tools/call", "id": 28,
        "params": {"name": "toolbox_find", "arguments": {"kw": "跌倒恢复 堵转过流 AEC自唤醒 ToF避障 对照"}}})["result"]["content"][0]["text"])
    add("find_xgoduck_stance_imu_via_mcp", "xgoduck-stance-imu" in dispatch({"method": "tools/call", "id": 29,
        "params": {"name": "toolbox_find", "arguments": {"kw": "站立IMU 重力融合 增益只读 对照"}}})["result"]["content"][0]["text"])
    add("find_xgoduck_symmetry_via_mcp", "xgoduck-symmetry" in dispatch({"method": "tools/call", "id": 30,
        "params": {"name": "toolbox_find", "arguments": {"kw": "mirror_loss 数据增广 镜像损失 路线相反"}}})["result"]["content"][0]["text"])
    add("find_community11_via_mcp", "community11-fresh-audit" in dispatch({"method": "tools/call", "id": 31,
        "params": {"name": "toolbox_find", "arguments": {"kw": "11仓 最新 深挖"}}})["result"]["content"][0]["text"])
    add("find_pet_detect_via_mcp", "pet-detect-feasibility" in dispatch({"method": "tools/call", "id": 32,
        "params": {"name": "toolbox_find", "arguments": {"kw": "pet-detect 可行性 听摸 worker"}}})["result"]["content"][0]["text"])
    add("find_repos_contract_via_mcp", "repos-contract-audit" in dispatch({"method": "tools/call", "id": 33,
        "params": {"name": "toolbox_find", "arguments": {"kw": "11仓 契约 交叉审计"}}})["result"]["content"][0]["text"])
    add("find_license_matrix_via_mcp", "license-matrix" in dispatch({"method": "tools/call", "id": 34,
        "params": {"name": "toolbox_find", "arguments": {"kw": "许可证 矩阵 非商业"}}})["result"]["content"][0]["text"])
    add("find_pitfall_docs_via_mcp", "pitfall-docs-coverage" in dispatch({"method": "tools/call", "id": 35,
        "params": {"name": "toolbox_find", "arguments": {"kw": "踩坑 文档 覆盖 映射"}}})["result"]["content"][0]["text"])
    add("find_two_repos_via_mcp", "two-repos-deepdive-20261216" in dispatch({"method": "tools/call", "id": 36,
        "params": {"name": "toolbox_find", "arguments": {"kw": "OpenMicroDuck easyduck"}}})["result"]["content"][0]["text"])
    add("find_model_artifact_lineage_via_mcp", "model-artifact-lineage-20261216" in dispatch({"method": "tools/call", "id": 37,
        "params": {"name": "toolbox_find", "arguments": {"kw": "模型工件 血缘 一等工件"}}})["result"]["content"][0]["text"])
    add("find_sign_matrix_via_mcp", "sign-matrix-portability-20261216" in dispatch({"method": "tools/call", "id": 38,
        "params": {"name": "toolbox_find", "arguments": {"kw": "符号矩阵 可移植 J S"}}})["result"]["content"][0]["text"])
    add("find_official_layout_heading_via_mcp", "official-layout-heading-20261216" in dispatch({"method": "tools/call", "id": 39,
        "params": {"name": "toolbox_find", "arguments": {"kw": "官方 65D 61D mouth heading"}}})["result"]["content"][0]["text"])
    fetch_ev = dispatch({"method": "tools/call", "id": 14,
        "params": {"name": "toolbox_describe", "arguments": {"id": "official-fetch"}}})
    add("describe_fetch_via_mcp", "official-fetch" in fetch_ev["result"]["content"][0]["text"] and
        not fetch_ev["result"].get("isError"))
    add("describe_unknown_is_error", dispatch({"method": "tools/call", "id": 5,
        "params": {"name": "toolbox_describe", "arguments": {"id": "no_such"}}})["result"].get("isError") is True)
    # 2026-12-17：reference_tools（借鉴/参考判据，不进139门禁）MCP 也可检索 + 负对照
    reg = load_registry()
    add("mcp_has_8_reference_tools", len(reg.get("reference_tools", [])) == 8)
    add("mcp_ref_not_in_gate", not any(
        t["id"] in {x["id"] for x in reg.get("reference_tools", [])}
        for t in reg["tools"]))
    add("mcp_find_ref_command_lease", "mozi-command-lease" in dispatch({"method": "tools/call", "id": 40,
        "params": {"name": "toolbox_find", "arguments": {"kw": "命令租约"}}})["result"]["content"][0]["text"])
    add("mcp_find_ref_direction_table", "mozi-direction-table-fault" in dispatch({"method": "tools/call", "id": 41,
        "params": {"name": "toolbox_find", "arguments": {"kw": "方向表 防呆"}}})["result"]["content"][0]["text"])
    add("mcp_find_ref_obs_layers", "rhoban-observation-layers" in dispatch({"method": "tools/call", "id": 42,
        "params": {"name": "toolbox_find", "arguments": {"kw": "三层观测"}}})["result"]["content"][0]["text"])
    add("mcp_find_ref_verdict_e2e", "verdict-chain-e2e-rehearsal" in dispatch({"method": "tools/call", "id": 43,
        "params": {"name": "toolbox_find", "arguments": {"kw": "判决链 演练"}}})["result"]["content"][0]["text"])
    ref_desc = dispatch({"method": "tools/call", "id": 44,
        "params": {"name": "toolbox_describe", "arguments": {"id": "mozi-golden-onnx"}}})
    add("mcp_describe_ref", "mozi-golden-onnx" in ref_desc["result"]["content"][0]["text"] and
        not ref_desc["result"].get("isError"))
    add("mcp_ref_find_tagged", "[reference/非门禁]" in dispatch({"method": "tools/call", "id": 45,
        "params": {"name": "toolbox_find", "arguments": {"kw": "三层观测"}}})["result"]["content"][0]["text"])
    # 2026-12-18：头颈重校→走路里程碑一键查（MCP 只读）
    add("mcp_find_headneck_walk", "headneck-walk-milestone" in dispatch({"method": "tools/call", "id": 46,
        "params": {"name": "toolbox_find", "arguments": {"kw": "头颈 重校 走路"}}})["result"]["content"][0]["text"])
    # 2026-12-18：本机 BLE 配网客户端一键查
    add("mcp_find_ble_provision", "ble-noise-client" in dispatch({"method": "tools/call", "id": 47,
        "params": {"name": "toolbox_find", "arguments": {"kw": "蓝牙配网 BLE连板 duck-6a07"}}})["result"]["content"][0]["text"])
    # 2026-12-18：连板/网络排障方法论一键查（MCP 只读）
    add("mcp_find_board_link", "board-link-diagnose" in dispatch({"method": "tools/call", "id": 48,
        "params": {"name": "toolbox_find", "arguments": {"kw": "连板失败 ping通但SSH不通 深信服"}}})["result"]["content"][0]["text"])
    # 2026-12-18：Kotlin/App BLE 一致性一键查
    add("mcp_find_kotlin_parity", "kotlin-ble-parity" in dispatch({"method": "tools/call", "id": 49,
        "params": {"name": "toolbox_find", "arguments": {"kw": "Kotlin有问题吗 App侧BLE nonce"}}})["result"]["content"][0]["text"])
    # 2026-12-18：App 板 IP 默认值纠错一键查
    add("mcp_find_app_board_ip", "app-board-ip-fix" in dispatch({"method": "tools/call", "id": 50,
        "params": {"name": "toolbox_find", "arguments": {"kw": "app要更新吗 板IP默认值 写死假IP"}}})["result"]["content"][0]["text"])
    # 2026-12-18：PC 控制台开源借鉴一键查
    add("mcp_find_pc_console_borrow", "pc-console-borrow" in dispatch({"method": "tools/call", "id": 51,
        "params": {"name": "toolbox_find", "arguments": {"kw": "把能借鉴的都借鉴过来 控制台范式落地"}}})["result"]["content"][0]["text"])
    # 2026-12-18：Echo-RoboWorld 外部借鉴审计一键查
    add("mcp_find_echorw_borrow", "echorw-borrow" in dispatch({"method": "tools/call", "id": 52,
        "params": {"name": "toolbox_find", "arguments": {"kw": "Echo-RoboWorld 能借鉴的借鉴进来 外部印证"}}})["result"]["content"][0]["text"])
    # 2026-12-19：training_ready_tools（MCP 只读查询，不进门禁 tools）
    add("mcp_tr_section", len(load_registry().get("training_ready_tools", [])) == 14)
    add("mcp_find_tr_plan", "training-plan-20261219" in dispatch({"method": "tools/call", "id": 53,
        "params": {"name": "toolbox_find", "arguments": {"kw": "训练计划 不计时间成本"}}})["result"]["content"][0]["text"])
    add("mcp_find_tr_hop", "training-ready-p6d" in dispatch({"method": "tools/call", "id": 54,
        "params": {"name": "toolbox_find", "arguments": {"kw": "小跳 happy-hop 离地35mm"}}})["result"]["content"][0]["text"])
    add("mcp_tr_find_tagged", "[training-ready/非门禁]" in dispatch({"method": "tools/call", "id": 55,
        "params": {"name": "toolbox_find", "arguments": {"kw": "训练计划"}}})["result"]["content"][0]["text"])
    tr_desc = dispatch({"method": "tools/call", "id": 56,
        "params": {"name": "toolbox_describe", "arguments": {"id": "training-ready-p6a"}}})
    add("mcp_describe_tr", "training-ready-p6a" in tr_desc["result"]["content"][0]["text"]
        and not tr_desc["result"].get("isError")
        and "[training-ready/非门禁]" in tr_desc["result"]["content"][0]["text"])
    add("mcp_tr_evidence_whitelisted",
        ".workbuddy/evidence/training-ready-20261219/consolidation-verdict.json"
        in allowed_evidence(load_registry()))
    # 2026-12-19：L3 语音控制动作（并入 kws-decision-gate）
    add("mcp_find_l3_voice", "kws-decision-gate" in dispatch({"method": "tools/call", "id": 57,
        "params": {"name": "toolbox_find", "arguments": {"kw": "L3 语音控制 喊坐下起来走"}}})["result"]["content"][0]["text"])
    # 2026-12-20：L3 中间层语音 bridge
    add("mcp_find_l3_bridge", "kws-decision-gate" in dispatch({"method": "tools/call", "id": 58,
        "params": {"name": "toolbox_find", "arguments": {"kw": "L3中间层 语音bridge KWS_HIT转intent"}}})["result"]["content"][0]["text"])
    # 2026-12-19：L3 最优形态（多关键词同表/命令词表/per-keyword冷却/latch吞命令修复）
    add("mcp_find_l3_optimal", "kws-decision-gate" in dispatch({"method": "tools/call", "id": 59,
        "params": {"name": "toolbox_find", "arguments": {"kw": "命令词分worker伪需求 多关键词同表 per-keyword冷却 latch吞命令修复"}}})["result"]["content"][0]["text"])
    # 2026-12-19：L3 传输层离线契约
    add("mcp_find_l3_transport", "kws-decision-gate" in dispatch({"method": "tools/call", "id": 60,
        "params": {"name": "toolbox_find", "arguments": {"kw": "KWS传输层契约 AF_UNIX事件通道 worker单向client 专属socket落板"}}})["result"]["content"][0]["text"])
    # 2026-12-19：L3 落板代码草案
    add("mcp_find_l3_flash_draft", "kws-decision-gate" in dispatch({"method": "tools/call", "id": 61,
        "params": {"name": "toolbox_find", "arguments": {"kw": "落板代码草案 kwsd消费者 逐命令runbook"}}})["result"]["content"][0]["text"])
    # 2026-12-19：L3 编译验证 + ROOT 坑修复
    add("mcp_find_l3_compile", "kws-decision-gate" in dispatch({"method": "tools/call", "id": 62,
        "params": {"name": "toolbox_find", "arguments": {"kw": "编译验证 ROOT坑"}}})["result"]["content"][0]["text"])
    # 2026-12-19：L3 落板 dry_run 实跑
    add("mcp_find_l3_flash_run", "kws-decision-gate" in dispatch({"method": "tools/call", "id": 63,
        "params": {"name": "toolbox_find", "arguments": {"kw": "落板实跑 dry_run链路"}}})["result"]["content"][0]["text"])
    # 负对照：evidence_read 越权路径必须拒绝
    r = dispatch({"method": "tools/call", "id": 6,
                  "params": {"name": "evidence_read", "arguments": {"evidence": ".workbuddy/credentials.local.md"}}})
    add("neg_credential_path_rejected", r["result"].get("isError") is True and
        "NOT_WHITELISTED" in r["result"]["content"][0]["text"])
    r2 = dispatch({"method": "tools/call", "id": 7,
                   "params": {"name": "evidence_read", "arguments": {"evidence": "/etc/shadow"}}})
    add("neg_abs_path_rejected", r2["result"].get("isError") is True)
    # 负对照：白名单工具真读 PASS
    r3 = dispatch({"method": "tools/call", "id": 8,
                   "params": {"name": "evidence_read",
                              "arguments": {"evidence": ".workbuddy/evidence/mcp-exposure-audit.json"}}})
    add("pos_whitelisted_evidence_ok", "MCP_EXPOSURE_DEFERRED_OK" in r3["result"]["content"][0]["text"])
    # 源码无写能力：查真实 import/调用模式，不用裸字符串（docstring 会自匹配假红）
    src = Path(__file__).read_text(encoding="utf-8")

    add("find_duck_ai_via_mcp", "duck-ai" in dispatch({"method": "tools/call", "id": 80,
        "params": {"name": "toolbox_find", "arguments": {"kw": "duck-ai"}}})["result"]["content"][0]["text"])
    add("find_android_app_ai_via_mcp", "android-app-ai" in dispatch({"method": "tools/call", "id": 81,
        "params": {"name": "toolbox_find", "arguments": {"kw": "android-app-ai"}}})["result"]["content"][0]["text"])
    add("describe_duck_ai_via_mcp", "duck-ai" in dispatch({"method": "tools/call", "id": 82,
        "params": {"name": "toolbox_describe", "arguments": {"id": "duck-ai"}}})["result"]["content"][0]["text"])
    add("find_debug_harness_via_mcp", "debug-harness" in dispatch({"method": "tools/call", "id": 83,
        "params": {"name": "toolbox_find", "arguments": {"kw": "写前守卫"}}})["result"]["content"][0]["text"])
    add("no_paramiko_import", not re.search(r"^\s*(import|from)\s+paramiko\b", src, re.M))
    add("no_socket_listen_call", not re.search(r"\.(bind|listen)\(", src))

    n_pass = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print("[%s] %s" % ("PASS" if ok else "FAIL", name))
    print("SELFTEST %d/%d PASS" % (n_pass, len(checks)))
    return 0 if n_pass == len(checks) else 3


def serve():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = dispatch(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
