#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A6 robot.state 硬门的方法学复核判据（纯离线、零连板、零 intent、零刷机、零写板）。

2026-12-17 用户"攻 A6 硬门"。既有 total-readiness-verdict 把 A6 标为
HARD_BLOCKER_CONFIRMED，依据是"板上 fanhao control.48 未 dispatch robot.state
(-32601 unknown method)，而 autod tick 依赖 policy/fallen/move.source/... 输入契约"。

本工具一手复核发现这个方法学错配：
1. autod 的 state 输入走 `Call::RobotSubscribe` 长连接订阅流（main.rs:322/5146），
   在通知里读 `request.as_state()`（main.rs:370），as_state() 解析 method ==
   ROBOT_STATE 的**通知帧**；autod 全程**不发起** `robot.state` 方法调用
   （main.rs 全部 proto::Call:: 引用已核，无 RobotState）。
2. 板上 `robot.subscribe` 实证 PRESENT：blackbox-feasibility-20261206 用非法参数
   探得 -32602 "unknown field ..., expected hz"（方法存在且校验参数），假方法
   对照 -32601 "unknown method"（不存在）——探测有效。
3. `robot.state` 板证 ABSENT 属实（rpc-capability-v3 -32601），但它只是**一次性
   快照方法**，与 autod 用的**订阅流**是两条不同通道。方法缺失 ≠ 流缺失。

因此 A6 原判据把"state 方法缺失"当成"autod 输入契约不满足"是错配。
真正待验的是：robot.subscribe 流**实际推送的字段齐全度**——从未抓帧证实。
本判据诚实输出：前提错配 + 字段齐全度 UNVERIFIED（不假绿、不翻成 PASS）。

一手依据（查证 2026-12-17，均本地一手，不推演）：
- autod/src/main.rs L181-199 Latest / L373-395 subscribe / L322 RobotSubscribe /
  L370 as_state；Call 引用全集无 RobotState。
- autod/src/obstacle.rs L95-120 Sample::of 消费 joints/safety.gravity/odom。
- duck-ipc-proto/src/lib.rs L1393-1403 ROBOT_SUBSCRIBE vs ROBOT_STATE 两个方法常量；
  L2857-2862 as_state 按 method=="robot.state" 解析通知。
- control48 robotd/src/main.rs L5146-5154 RobotSubscribe dispatch → state_tx.subscribe()。
- 板证 blackbox-feasibility-20261206-1950.json：subscribe PRESENT(-32602)/假方法 ABSENT(-32601)。
- 板证 rpc-capability-20261204/rpc-capability-v3.json：robot.state ABSENT(-32601)。

判定口径：
- A6_STREAM_ABSENT_HARD_BLOCK   连 robot.subscribe 流都没有 ⇒ 真硬门成立
- A6_PREMISE_MISMATCH_UNVERIFIED 流在、autod 只用流、state 方法缺失 ⇒ 原硬门前提错配，
                                  字段齐全度未抓帧 ⇒ UNVERIFIED（当前离线真判结果）
- A6_FIELDS_INCOMPLETE           抓帧证实缺字段 ⇒ 输入契约真不满足（需现场补）
- A6_FIELDS_COMPLETE             抓帧证实字段齐全 ⇒ 前提错配且流可用（可进入下一门）

诚实边界：纯离线，读历史板证 JSON + 静态源码锚；不连板、不抓真帧、不发 intent、
不刷机。字段齐全度的最终结论必须现场抓一帧 robot.subscribe 推送再做，本判据只把
"门的性质"从错误的位置修正到正确的位置。ship_verdict=NOT_SHIPPABLE 不变。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
EVIDENCE_DIR = ROOT / ".workbuddy/evidence"
OUT_DEFAULT = EVIDENCE_DIR / "deploy-prep-20261217/a6-subscribe-contract-verdict.json"

SUBSCRIBE_PROBE = EVIDENCE_DIR / "blackbox-feasibility-20261206-1950.json"
RPC_V3 = EVIDENCE_DIR / "rpc-capability-20261204/rpc-capability-v3.json"
AUTOD_MAIN = EVIDENCE_DIR / "autod-build-20261216/ws-main/autod/src/main.rs"
AUTOD_SAMPLE = EVIDENCE_DIR / "autod-build-20261216/ws-main/autod/src/obstacle.rs"

# autod Latest(main.rs L373-395) + Sample(obstacle.rs L103-119) 消费的 robot.state 字段。
# 每一项 = (键名, state 路径, 语义, autod 用途)
REQUIRED_FIELDS = (
    ("policy", "state.policy", "当前策略标签", "standing()/seated()/off() 分类"),
    ("fallen", "state.safety.fallen", "跌倒标志", "Recovery 状态机触发起身"),
    ("gravity", "state.safety.gravity", "重力投影", "obstacle::Sample 姿态"),
    ("source", "state.movement.source", "移动来源", "pad 接管检测 == padd"),
    ("limited_by", "state.movement.limited_by", "限制来源", "deadman 判定"),
    ("hearing", "state.hearing", "声音计数/抚摸", "声音反应/self-audio gating"),
    ("autonomous", "state.autonomous", "自主开关", "整个 autod 会话开关"),
    ("laser", "state.laser", "激光跟踪态", "laser 开关同步"),
    ("soccer", "state.soccer", "足球模式态", "soccer 接管/避让"),
    ("odom", "state.odom.position/yaw", "里程计位姿", "obstacle 世界坐标 pairing"),
    ("joints", "state.joints[head4]", "头颈关节角", "Sample.head / ToF pose pairing"),
    ("t_ns", "state.t_ns", "单调时钟", "与 TofFrame.t_ns 同轴配对"),
    ("t", "state.t", "运行时钟", "robotd 实例身份"),
)

SOURCES = {
    "autod_main": {
        "path": ".workbuddy/evidence/autod-build-20261216/ws-main/autod/src/main.rs",
        "anchor": "L322 RobotSubscribe / L370 as_state / L373-395 Latest / 无 Call::RobotState",
        "date": "2026-12-17",
    },
    "autod_sample": {
        "path": ".workbuddy/evidence/autod-build-20261216/ws-main/autod/src/obstacle.rs",
        "anchor": "L95-120 Sample::of 消费 joints/safety.gravity/odom",
        "date": "2026-12-17",
    },
    "proto_methods": {
        "path": ".workbuddy/evidence/autod-build-20261216/ws-main/duck-ipc-proto/src/lib.rs",
        "anchor": "L1393 ROBOT_SUBSCRIBE / L1403 ROBOT_STATE / L2857-2862 as_state",
        "date": "2026-12-17",
    },
    "subscribe_probe": {
        "path": ".workbuddy/evidence/blackbox-feasibility-20261206-1950.json",
        "anchor": "subscribe PRESENT -32602 expected hz / fake -32601 unknown method",
        "date": "2026-12-06",
    },
    "rpc_v3": {
        "path": ".workbuddy/evidence/rpc-capability-20261204/rpc-capability-v3.json",
        "anchor": "robot.state -32601 METHOD_NOT_FOUND",
        "date": "2026-12-04",
    },
}


def autod_uses_stream_only(main_src: str, sample_src: str) -> bool:
    """autod 只用订阅流拿 state、不发起 robot.state 方法调用。"""
    uses_subscribe = "Call::RobotSubscribe" in main_src and "as_state()" in main_src
    no_state_call = "Call::RobotState" not in main_src and "RobotState(" not in main_src
    consumes_fields = "state.policy" in main_src or "state.safety.fallen" in main_src
    return uses_subscribe and no_state_call and consumes_fields


def classify_probe(entry: dict) -> str:
    """从 RPC 探测条目判 PRESENT/ABSENT/-32602 参数错误也算存在。"""
    code = entry.get("code")
    msg = str(entry.get("message", ""))
    cls = entry.get("classification", "")
    if cls == "PRESENT":
        return "PRESENT"
    if cls == "ABSENT":
        return "ABSENT"
    if code == -32601 or "unknown method" in msg.lower():
        return "ABSENT"
    if code == -32602 or "expected" in msg.lower() or "invalid" in msg.lower():
        return "PRESENT"  # 方法存在，只是参数错
    return "UNVERIFIED"


# 真实板上 robot.subscribe 帧有三种已实证形态，字段名/嵌套与 autod 的 state.*
# 契约不同。字段齐全度必须跨形态识别，否则现场抓真帧会被误判为 INCOMPLETE。
#   A. autod as_state() 在内存构造的 state.* 嵌套契约（REQUIRED_FIELDS.path）
#   B. 原始订阅通知帧 {"jsonrpc","method","params": {...扁平字段...}}
#      —— 实证 md-monitor-post-enable.ndjson：params.policy/fallen/gravity/
#         odom/joints/t_ns/t/...（字段直接挂 params 下，扁平命名）
#   C. robotctl monitor --json 顶层扁平帧 —— 实证 duck-rec-50hz-20261211.ndjson：
#      顶层 policy/joints/t，嵌套 safety.fallen/gravity、move.limited_by。
#   D. 2026-12-17 真机抓帧实证（a6-subscribe.ndjson，method=robot.state）：
#      params.* 下**嵌套** safety.fallen/gravity、move.limited_by（非扁平 params.fallen，
#      也非顶层 safety.fallen）——形态 B 的嵌套变体，原先三种别名都不命中会误报缺字段。
# 每类字段给"别名路径组"，任一形态命中即算存在；全不命中才算缺失。
FIELD_ALIASES = {
    "policy":     ("state.policy", "params.policy", "policy"),
    "fallen":     ("state.safety.fallen", "params.safety.fallen", "params.fallen", "safety.fallen", "fallen"),
    "gravity":    ("state.safety.gravity", "params.safety.gravity", "params.gravity", "safety.gravity", "gravity"),
    "source":     ("state.movement.source", "movement.source", "params.move.source", "params.source", "move.source", "source"),
    "limited_by": ("state.movement.limited_by", "movement.limited_by", "params.move.limited_by", "params.limited_by", "move.limited_by", "limited_by"),
    "hearing":    ("state.hearing", "params.hearing", "hearing"),
    "autonomous": ("state.autonomous", "params.autonomous", "autonomous"),
    "laser":      ("state.laser", "params.laser", "laser"),
    "soccer":     ("state.soccer", "params.soccer", "soccer"),
    "odom":       ("state.odom.position", "params.odom", "odom"),
    "joints":     ("state.joints", "params.joints", "joints"),
    "t_ns":       ("state.t_ns", "params.t_ns", "t_ns"),
    "t":          ("state.t", "params.t", "t"),
}


def _dig(frame, dotted):
    """按点分路径取值，存在即 True（不要求值非空，只核字段存在）。"""
    cur = frame
    for p in dotted.split("."):
        if isinstance(cur, dict) and p in cur:
            cur = cur[p]
        else:
            return False
    return True


def field_completeness(frame):
    """给定一帧 robot.subscribe 推送的 state dict，返回 (verdict, missing)。

    兼容三种实证帧形态（见 FIELD_ALIASES 注释）：autod state.* 契约 /
    {jsonrpc,method,params} 原始通知帧 / robotctl monitor 顶层扁平帧。
    任一别名命中即该字段存在；跨形态全不命中才列入 missing。空帧 UNVERIFIED。
    """
    if not isinstance(frame, dict) or not frame:
        return "UNVERIFIED", [f[0] for f in REQUIRED_FIELDS]
    missing = []
    for key, path, _, _ in REQUIRED_FIELDS:
        aliases = FIELD_ALIASES.get(key, (path, key))
        if not any(_dig(frame, a) for a in aliases):
            missing.append(key)
    if missing:
        return "INCOMPLETE", missing
    return "COMPLETE", []


def judge_premise(stream_present: bool, method_absent: bool, uses_stream_only: bool,
                  frame=None):
    """A6 前提判决。顺序固定：先流门，再字段门。"""
    if not stream_present:
        return "A6_STREAM_ABSENT_HARD_BLOCK"
    fv, _ = field_completeness(frame)
    if not uses_stream_only:
        # autod 若真调用 state 方法，方法缺失才是硬门；此处非本板情形。
        return "A6_STREAM_ABSENT_HARD_BLOCK" if method_absent else "A6_FIELDS_COMPLETE"
    if fv == "COMPLETE":
        return "A6_FIELDS_COMPLETE"
    if fv == "INCOMPLETE":
        return "A6_FIELDS_INCOMPLETE"
    return "A6_PREMISE_MISMATCH_UNVERIFIED"


def load_evidence():
    """读历史板证 + 静态源码锚，返回判定输入。缺文件返回 None，不假绿。"""
    try:
        probe = json.loads(SUBSCRIBE_PROBE.read_text(encoding="utf-8"))
        v3 = json.loads(RPC_V3.read_text(encoding="utf-8"))
        main_src = AUTOD_MAIN.read_text(encoding="utf-8")
        sample_src = AUTOD_SAMPLE.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    sub = classify_probe(probe.get("subscribe", {}))
    fake = classify_probe(probe.get("fake_method_control", {}))
    # v3.results 里找 robot.state
    state_cls = "UNKNOWN"
    results = v3.get("results", v3.get("methods", []))
    if isinstance(results, list):
        for r in results:
            if isinstance(r, dict) and r.get("method") == "robot.state":
                state_cls = classify_probe(r)
    elif isinstance(results, dict) and "robot.state" in results:
        state_cls = classify_probe(results["robot.state"])
    return {
        "subscribe": sub,
        "fake_control": fake,
        "state_method": state_cls,
        "uses_stream_only": autod_uses_stream_only(main_src, sample_src),
        "probe_valid": fake == "ABSENT" and sub == "PRESENT",
        "file_based": True,
    }


def selftest():
    checks = []

    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})

    # 一手锚：autod 源码片段（真实结构片段，非外部依赖）
    fake_main = ("Call::RobotSubscribe(SubscribeParams{hz:None}); request.as_state(); "
                 "let latest = Latest { policy: state.policy, fallen: state.safety.fallen, "
                 "source: state.movement.source, autonomous: state.autonomous };")
    fake_sample = "Sample::of(state) joints/safety.gravity/odom"
    ck("autod_stream_only_static", autod_uses_stream_only(fake_main, fake_sample),
       "autod 只订阅 RobotSubscribe + as_state，无 RobotState 方法调用")
    # 负对照1：若 autod 真调用 state 方法，不算 stream-only
    with_state_call = fake_main + " Call::RobotState(RobotStateParams{});"
    ck("negative_state_call_detected", not autod_uses_stream_only(with_state_call, fake_sample),
       "负对照：autod 若调用 RobotState 方法则 stream-only 判假")
    # 负对照2：只有订阅没有字段消费不算
    ck("negative_no_field_consumption",
       not autod_uses_stream_only("Call::RobotSubscribe as_state()", fake_sample),
       "负对照：只订阅不消费字段不算 autod 输入链")

    # 探测口径：-32602 参数错误 = PRESENT，-32601 unknown method = ABSENT
    ck("param_error_is_present",
       classify_probe({"code": -32602, "message": "unknown field x, expected hz"}) == "PRESENT",
       "-32602 expected hz = 方法存在（参数错）")
    ck("unknown_method_is_absent",
       classify_probe({"code": -32601, "message": 'unknown method "robot.state"'}) == "ABSENT",
       "-32601 unknown method = 方法不存在")
    ck("classified_present_honored", classify_probe({"classification": "PRESENT"}) == "PRESENT",
       "证据显式 PRESENT 分类被采信")
    ck("classified_absent_honored", classify_probe({"classification": "ABSENT"}) == "ABSENT",
       "证据显式 ABSENT 分类被采信")

    # 核心方法学翻案：方法缺失但流在 ⇒ 不是流硬门，是 UNVERIFIED
    ck("premise_mismatch_unverified",
       judge_premise(True, True, True) == "A6_PREMISE_MISMATCH_UNVERIFIED",
       "state方法缺失+subscribe流在+autod只用流 ⇒ 前提错配 UNVERIFIED（不假绿不翻PASS）")
    # 负对照3：连流都没有 ⇒ 真硬门
    ck("stream_absent_is_hard_block",
       judge_premise(False, True, True) == "A6_STREAM_ABSENT_HARD_BLOCK",
       "负对照：subscribe 流 absent ⇒ A6 真硬门成立")
    # 负对照4：autod 若真依赖 state 方法且方法缺失 ⇒ 硬门
    ck("method_dependency_is_hard_block",
       judge_premise(True, True, False) == "A6_STREAM_ABSENT_HARD_BLOCK",
       "负对照：autod 真调用 state 方法且缺失 ⇒ 硬门")

    # 字段齐全度：空帧 UNVERIFIED、缺字段 INCOMPLETE、齐全 COMPLETE
    full = {f[0]: {} for f in REQUIRED_FIELDS}
    # 用真实路径结构造齐全帧
    full = {
        "policy": "walk", "safety": {"fallen": False, "gravity": [0, 0, 1]},
        "movement": {"source": None, "limited_by": []},
        "hearing": {"petting": False, "noises": 0, "voices": 0},
        "autonomous": True, "laser": None, "soccer": None,
        "odom": {"position": [0, 0, 0], "yaw": 0},
        "joints": [0.0] * 14, "t_ns": 1000, "t": 1.0,
    }
    fv, miss = field_completeness(full)
    ck("full_frame_complete", fv == "COMPLETE" and not miss, "字段齐全帧 ⇒ COMPLETE")
    fv, miss = field_completeness({"policy": "walk"})
    ck("sparse_frame_incomplete", fv == "INCOMPLETE" and "fallen" in miss,
       "稀疏帧 ⇒ INCOMPLETE 且列出缺失字段")
    fv, miss = field_completeness(None)
    ck("no_frame_unverified", fv == "UNVERIFIED" and len(miss) == len(REQUIRED_FIELDS),
       "无抓帧 ⇒ UNVERIFIED（不冒充 COMPLETE）")
    ck("full_frame_judged_complete",
       judge_premise(True, True, True, full) == "A6_FIELDS_COMPLETE",
       "抓帧字段齐全 ⇒ A6_FIELDS_COMPLETE（正对照）")
    ck("sparse_frame_judged_incomplete",
       judge_premise(True, True, True, {"policy": "walk"}) == "A6_FIELDS_INCOMPLETE",
       "抓帧字段缺失 ⇒ A6_FIELDS_INCOMPLETE")

    # 真实帧形态回归（2026-12-17 用历史 ndjson 实证，防现场抓帧误判）
    # 形态B：原始订阅通知帧 {jsonrpc,method,params}，字段挂 params.* 扁平。
    notify = {"jsonrpc": "2.0", "method": "robot.state",
              "params": {k: {} for k, _, _, _ in REQUIRED_FIELDS}}
    fv, miss = field_completeness(notify)
    ck("notify_params_flat_complete", fv == "COMPLETE" and not miss,
       "原始通知帧 params.* 扁平字段齐全 ⇒ COMPLETE（不误判 missing）")
    # 形态C：robotctl monitor 顶层扁平帧，safety.*/move.* 嵌套。
    monitor = {"t": 1.0, "t_ns": 1000, "policy": "walk",
               "safety": {"fallen": False, "gravity": [0, 0, 1]},
               "move": {"source": "padd", "limited_by": []},
               "hearing": {}, "autonomous": True, "laser": None, "soccer": None,
               "odom": {"position": [0, 0, 0]}, "joints": [0.0] * 14}
    fv, miss = field_completeness(monitor)
    ck("monitor_flat_nested_complete", fv == "COMPLETE" and not miss,
       "monitor 顶层帧 safety.*/move.* 嵌套齐全 ⇒ COMPLETE（limited_by 不再误判）")
    # 形态D：2026-12-17 真机抓帧 method=robot.state，params.safety.*/params.move.* 嵌套。
    # 正对照：这些字段齐在，只有 v60+ 字段(source/hearing/autonomous/laser/soccer)真缺。
    live = {"jsonrpc": "2.0", "method": "robot.state", "params": {
        "policy": "held", "joints": [0.0] * 15, "t": 58.0, "t_ns": 72702655364,
        "odom": {"position": [0, 0, 0], "yaw": 0.0},
        "safety": {"fallen": True, "gravity": [0, 0, 1]},
        "move": {"limited_by": ["deadman"], "applied": [], "requested": []}}}
    fv, miss = field_completeness(live)
    ck("live_params_nested_no_false_missing",
       fv == "INCOMPLETE" and
       not any(k in miss for k in ("policy", "fallen", "gravity", "limited_by", "joints", "t", "t_ns", "odom")) and
       all(k in miss for k in ("source", "hearing", "autonomous", "laser", "soccer")),
       "真机帧 params.safety.*/move.* 嵌套字段不误列缺（只有 v60+ 真缺）")
    # 负对照5：历史真帧（duck-rec-50hz，无 odom/t_ns/hearing/autonomous/laser/soccer）
    # 应 INCOMPLETE 且这些缺失被点名； policy/fallen/gravity/limited_by/joints/t 不得误列。
    hist = {"t": 597.95, "policy": "held",
            "move": {"limited_by": ["deadman"]},
            "joints": [0.0] * 15,
            "safety": {"fallen": False, "gravity": [0, 0, -1]}, "wall": 1796985608.0}
    fv, miss = field_completeness(hist)
    ck("historic_frame_no_false_missing",
       fv == "INCOMPLETE" and "odom" in miss and "t_ns" in miss and
       not any(k in miss for k in ("policy", "fallen", "gravity", "limited_by", "joints", "t")),
       "历史真帧缺 odom/t_ns 但已有字段不误列（现场判决可信）")

    # 一手来源齐全
    ck("sources_have_anchors", all(s.get("anchor") and s.get("date") for s in SOURCES.values()),
       "所有一手结论带源码锚+查证日期")
    ck("required_fields_covers_latest", len(REQUIRED_FIELDS) == 13,
       "autod Latest+Sample 13 类字段全部纳入齐全度检查")

    n = len(checks)
    ok = sum(1 for c in checks if c["ok"])
    return checks, ok, n


def judge(frame=None):
    checks, ok, n = selftest()
    ev = load_evidence()
    if ev is None:
        verdict = "EVIDENCE_UNAVAILABLE"
        premise = {"subscribe": "UNKNOWN", "state_method": "UNKNOWN",
                   "uses_stream_only": None, "probe_valid": False}
    else:
        premise = {k: ev[k] for k in ("subscribe", "state_method", "uses_stream_only", "probe_valid")}
        verdict = judge_premise(
            ev["subscribe"] == "PRESENT",
            ev["state_method"] == "ABSENT",
            ev["uses_stream_only"],
            frame,
        )
    fv, miss = field_completeness(frame)
    out = {
        "verdict": verdict,
        "date": "2026-12-17",
        "kind": "A6 robot.state 硬门方法学复核：subscribe 流 vs state 方法",
        "n_ok": ok, "n_checks": n, "checks": checks,
        "premise": premise,
        "field_completeness": {"verdict": fv, "missing": miss},
        "required_fields": [
            {"key": k, "state_path": p, "meaning": m, "autod_use": u}
            for k, p, m, u in REQUIRED_FIELDS
        ],
        "core_finding": (
            "autod 的 state 输入走 robot.subscribe 订阅流(as_state 解析 method==robot.state 的"
            "通知帧)，全程不调用 robot.state 方法；板证 subscribe PRESENT(-32602 expected hz)"
            "而 state 方法 ABSENT(-32601)。A6 原判据把 state 方法缺失当 autod 输入契约不满足"
            "是方法学错配。真正待验 = subscribe 流实际推送字段齐全度，从未抓帧。"
        ),
        "verdict_meaning": {
            "A6_STREAM_ABSENT_HARD_BLOCK": "连 subscribe 流都没有，原硬门成立",
            "A6_PREMISE_MISMATCH_UNVERIFIED": "流在+autod只用流+state方法缺失 ⇒ 前提错配，"
                                              "字段齐全度未抓帧 UNVERIFIED（当前离线真判）",
            "A6_FIELDS_INCOMPLETE": "抓帧证实缺字段 ⇒ 输入契约真不满足，现场需补",
            "A6_FIELDS_COMPLETE": "抓帧证实字段齐全 ⇒ 可进入下一门",
        },
        "ground_truth_still_needed": [
            "现场抓一帧 robot.subscribe 推送，逐字段核 13 类是否齐全（本判据的唯一真门）",
            "确认 fanhao control.48 的 state 帧是否含 autonomous/hearing/laser/soccer（v60+ 字段）",
            "autod 部署仍须 --head-pitch-sign direct（A1 头向，独立于本门）",
        ],
        "not_proven": [
            "subscribe 流真能推帧（只证方法存在+参数校验，未抓真帧）",
            "推送字段齐全度（从未抓帧）",
            "autod 端到端自主运行（物理门/A1/走路均未完成）",
        ],
        "sources": SOURCES,
        "safety": {"board_write": False, "flash": False, "intent": False, "torque": False,
                   "servo": False, "frame_captured": frame is not None,
                   "note": "纯离线读历史板证+静态源码锚；不连板不抓真帧不发 intent"},
        "ship_verdict": "NOT_SHIPPABLE",
        "ship_verdict_reason": "A6 门性质被修正为字段齐全度未验证（非原 state 方法硬门）；"
                               "但字段未抓帧、A1/走路/物理门未过，ship 不变",
    }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--frame", help="可选：一帧 robot.subscribe state JSON 文件（现场抓帧后再喂）")
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    a = ap.parse_args()
    if a.selftest:
        checks, ok, n = selftest()
        for c in checks:
            print(f"[{'PASS' if c['ok'] else 'FAIL'}] {c['name']}: {c['desc']}")
        print(f"SELFTEST {ok}/{n} {'ALL_PASS' if ok == n else 'FAIL'}")
        return 0 if ok == n else 1
    frame = None
    if a.frame:
        frame = json.loads(pathlib.Path(a.frame).read_text(encoding="utf-8"))
    out = judge(frame)
    pathlib.Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8", newline="\n")
    print(f"{out['verdict']} {out['n_ok']}/{out['n_checks']} -> {a.out}")
    return 0 if out["n_ok"] == out["n_checks"] else 1


if __name__ == "__main__":
    sys.exit(main())
