#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MicroDuck 只读审计统一 CLI（白名单 / 参数列表调用 / 真 rc / 负对照自检）。

规范来源：
- Python subprocess 官方 stdlib：优先传参数序列；shell=True 需自行转义，默认不隐式调用 shell。
  https://docs.python.org/3/library/subprocess.html#security-considerations
- Agent Skills spec（配套 Skill）：SKILL.md 必需 name/description，目录可含 references/。
  https://agentskills.io/specification
- MCP spec 2025-06-18 + 本项目 md_mcp_exposure_judge.py：写类 intent 不暴露 MCP；本 CLI 不新增 MCP server。
  MCP 2025-06-18「Security Considerations」客户端 SHOULD: prompt for user confirmation on
  sensitive operations / show tool inputs / validate tool results / implement timeouts for
  tool calls / log tool usage for audit purposes。本 CLI 是本地只读工具网关，对齐后两项：
  子进程真超时 + 调用审计日志；原页 https://modelcontextprotocol.io/specification/2025-06-18/server/tools
  （查证 2026-12-06；沙箱直连原文失败，仅经可信抓取通道读取，未把摘要当逐字锚）。

铁律：UNVERIFIED≠PASS、COLLECTED≠PASS、accepted≠物理动作；本 CLI 仅执行离线判定脚本与
读取已落盘证据，不连板、不发 intent、不写寄存器、不启 torque。
"""
import argparse
import copy
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
EVID = WORKSPACE / ".workbuddy" / "evidence"
RPC_EVID = EVID / "rpc-capability-20261204"
STAND = WORKSPACE / ".workbuddy" / "scripts" / "microduck-stand-walk"
RPCB = WORKSPACE / ".workbuddy" / "scripts" / "microduck-rpc-capability"
FW = WORKSPACE / ".upstream" / "control48-source-20261202" / "microduck-hd1910" / "firmware"
MJLAB = WORKSPACE / "microduck-software" / ".venv-mjlab" / "Lib" / "site-packages" / "mjlab"

DEFAULT_OUT = EVID / "audit-cli-contract.json"
DEFAULT_TIMEOUT = 180.0
AUDIT_LOG = EVID / "audit-cli-invocations.jsonl"
FORBIDDEN_TOKENS = ("--write", "--apply", "robot.enable", "set_torque", "toggle\":true",
                    "md_board_runner", "paramiko", "sudo -s", "--no-sudo", "--push-dir")
SHELL_META = (";", "&&", "|", "`", "$()", ">")


def p(*parts):
    return WORKSPACE.joinpath(*parts)


AUDITS = {
    "action-obs": {
        "script": STAND / "md_action_obs_safety_audit.py",
        "args": ["--contract", RPC_EVID / "velstand-contract-full.json",
                 "--toml-snapshot", RPC_EVID / "robotd-toml-files.json",
                 "--source-root", p(".upstream", "firmware-deep-dive-20261202", "pollen-v0.15.1-full"),
                 "--mjlab-root", MJLAB,
                 "--json", RPC_EVID / "action-obs-safety-audit.json"],
        "evidence": RPC_EVID / "action-obs-safety-audit.json",
        "verdict": "ACTION_OBS_SAFETY_AUDIT_OK", "n_pass": 28,
        "topic": "动作观测闭环 + 安全门（obs[34:48]=raw policy output）",
    },
    "onnx-bound": {
        "script": STAND / "md_onnx_action_bound_audit.py",
        "args": ["--onnx", RPC_EVID / "velstand-policy.onnx",
                 "--contract", RPC_EVID / "velstand-contract-full.json",
                 "--json", RPC_EVID / "onnx-action-bound-audit.json"],
        "evidence": RPC_EVID / "onnx-action-bound-audit.json",
        "verdict": "ONNX_BOUND_UNBOUNDED_FEEDBACK_STABLE", "n_pass": 9,
        "topic": "ONNX 输出数学无界 + raw 反馈经验稳定",
    },
    "intent-escalation": {
        "script": STAND / "md_intent_gate_escalation_audit.py",
        "args": ["--main-rs", FW / "robotd" / "src" / "main.rs",
                 "--preflight", RPC_EVID / "rezero-preflight.json",
                 "--online-probe", RPC_EVID / "online-probe-post-repair.json",
                 "--gateway", RPCB / "md_ai_control_gateway.py",
                 "--json", RPC_EVID / "intent-gate-escalation-audit.json"],
        "evidence": RPC_EVID / "intent-gate-escalation-audit.json",
        "verdict": "INTENT_ESCALATION_STATIC_PROVEN", "n_pass": 25,
        "topic": "enable toggle 升级路径（静态证明，未上板实测）",
    },
    "joint-limit": {
        "script": STAND / "md_joint_limit_authority_audit.py",
        "args": ["--feetech-rs", FW / "duck-control" / "src" / "feetech.rs",
                 "--commission-rs", FW / "robotd" / "src" / "feetech_commissioning.rs",
                 "--main-rs", FW / "robotd" / "src" / "main.rs",
                 "--calibration-toml", EVID / "rezero-20261202-190255" / "hd1910-calibration.local.toml",
                 "--preflight", RPC_EVID / "rezero-preflight.json",
                 "--health-json", RPC_EVID / "cli-health-post-repair.json",
                 "--json", RPC_EVID / "joint-limit-authority-audit.json"],
        "evidence": RPC_EVID / "joint-limit-authority-audit.json",
        "verdict": "JOINT_LIMIT_AUTHORITY_PRESENT_HOMEPATH_UNPLANNED", "n_pass": 27,
        "topic": "关节限位权威表存在，但 HOME ramp 无路径规划",
    },
    "home-ramp-kinematic": {
        "script": STAND / "md_home_ramp_kinematic_audit.py",
        "args": ["--preflight", RPC_EVID / "rezero-preflight.json",
                 "--calibration-toml", EVID / "rezero-20261202-190255" / "hd1910-calibration.local.toml",
                 "--model-rs", FW / "duck-control" / "src" / "model.rs",
                 "--main-rs", FW / "robotd" / "src" / "main.rs",
                 "--feetech-rs", FW / "duck-control" / "src" / "feetech.rs",
                 "--mjlab-py", p("microduck-software", ".upstream", "hd1910m", "microduck_rl",
                                 "src", "mjlab_microduck", "robot", "microduck_constants.py"),
                 "--mjcf-xml", p("microduck-software", ".upstream", "hd1910m", "microduck_rl",
                                 "src", "mjlab_microduck", "robot", "microduck", "robot_allcollisions.xml"),
                 "--json", RPC_EVID / "home-ramp-kinematic-audit.json"],
        "evidence": RPC_EVID / "home-ramp-kinematic-audit.json",
        "verdict": "HOME_RAMP_KINEMATIC_AUDIT_OK", "n_pass": 19,
        "topic": "HOME ramp 起点静态重建 + 首帧硬钳跳变",
    },
    "ps5-feasibility": {
        "script": STAND / "md_ps5_remote_feasibility_judge.py",
        "args": ["--probe", EVID / "ps5-pad-stack-probe.json",
                 "--gilrs-db", p(".upstream", "firmware-deep-dive-20261202", ".cargo-home-wsl",
                                 "registry", "src", "index.crates.io-1949cf8c6b5b557f",
                                 "gilrs-0.11.2", "SDL_GameControllerDB", "gamecontrollerdb.txt"),
                 "--cargo", EVID / "control48-padd-Cargo.toml",
                 "--out", EVID / "ps5-remote-feasibility.json"],
        "evidence": EVID / "ps5-remote-feasibility.json",
        "verdict": "PS5_BOARD_NOT_PAIRED", "n_pass": 9,
        "topic": "PS5 栈兼容但板未配对；真遥控仍 plan-only",
    },
    "home-ramp-selfcollision": {
        "script": STAND / "md_home_ramp_selfcollision_sim.py",
        "args": ["--preflight", RPC_EVID / "rezero-preflight.json",
                 "--calibration-toml", EVID / "rezero-20261202-190255" / "hd1910-calibration.local.toml",
                 "--out", EVID / "home-ramp-selfcollision-sim.json"],
        "evidence": EVID / "home-ramp-selfcollision-sim.json",
        "verdict": "HOME_RAMP_SELFCOLLISION_SIM_OK", "n_pass": 10,
        "topic": "MuJoCo 静态自碰撞几何；非动力学",
    },
    "opensource-gap": {
        "script": STAND / "md_opensource_gap_judge.py",
        "args": ["--probe", EVID / "opensource-gap-probe.json",
                 "--model-rs", FW / "duck-control" / "src" / "model.rs",
                 "--main-rs", FW / "robotd" / "src" / "main.rs",
                 "--deploy-toml", FW / "deploy" / "robotd.toml",
                 "--out", EVID / "opensource-gap-audit.json"],
        "evidence": EVID / "opensource-gap-audit.json",
        "verdict": "OPENSOURCE_GAP_AUDIT_OK", "n_pass": 10,
        "topic": "EasyDuck / ROS2 / Acc-CBF-QP 开源对照",
    },
    "bus-fault": {
        "script": STAND / "md_bus_fault_semantics_judge.py",
        "args": ["--probe", EVID / "opensource-gap-probe.json",
                 "--feetech", FW / "duck-control" / "src" / "feetech.rs",
                 "--main-rs", FW / "robotd" / "src" / "main.rs",
                 "--toml", FW / "deploy" / "robotd.toml",
                 "--out", EVID / "bus-fault-semantics-audit.json"],
        "evidence": EVID / "bus-fault-semantics-audit.json",
        "verdict": "BUS_FAULT_SEMANTICS_AUDIT_OK", "n_pass": 13,
        "topic": "总线故障语义开源对照",
    },
    "estop-fault-domain": {
        "script": STAND / "md_estop_fault_domain_judge.py",
        "args": ["--probe", EVID / "opensource-gap-probe.json",
                 "--safety-rs", EVID / "control48-safety.rs",
                 "--main-rs", FW / "robotd" / "src" / "main.rs",
                 "--gateway", STAND / "md_ps5_remote_gateway.py",
                 "--out", EVID / "estop-fault-domain-audit.json"],
        "evidence": EVID / "estop-fault-domain-audit.json",
        "verdict": "ESTOP_FAULT_DOMAIN_AUDIT_OK", "n_pass": 20,
        "topic": "软件 stop 是 functional stop，非硬件 E-Stop",
    },
    "update-gate": {
        "script": STAND / "md_update_gate_rollback_judge.py",
        "args": ["--probe", EVID / "opensource-gap-probe.json",
                 "--design-md", EVID / "control48-updater-design.md",
                 "--updater-toml", EVID / "control48-updater.toml",
                 "--main-rs", FW / "robotd" / "src" / "main.rs",
                 "--toml", FW / "deploy" / "robotd.toml",
                 "--out", EVID / "update-gate-rollback-audit.json"],
        "evidence": EVID / "update-gate-rollback-audit.json",
        "verdict": "UPDATE_GATE_ROLLBACK_AUDIT_OK", "n_pass": 21,
        "topic": "发布/回滚三值语义 + 挂起镜像盲区",
    },
    "zero-calibration": {
        "script": STAND / "md_zero_calibration_judge.py",
        "args": ["--probe", EVID / "online-probe-round10.json",
                 "--lerobot", EVID / "lerobot-motors-bus-calibration.py",
                 "--feetech", FW / "duck-control" / "src" / "feetech.rs",
                 "--rezero-doc", p("docs", "active", "microduck-站立失败根因复盘-fanhao固件与样机标定-2026-12-02.md"),
                 "--fold-py", STAND / "md_rezero_fold.py",
                 "--out", EVID / "zero-calibration-audit.json"],
        "evidence": EVID / "zero-calibration-audit.json",
        "verdict": "ZERO_CALIBRATION_AUDIT_OK", "n_pass": 16,
        "topic": "零位标定：lerobot 回读比对 vs 配置布尔位",
    },
    "mcp-exposure": {
        "script": STAND / "md_mcp_exposure_judge.py",
        "args": ["--spec-md", EVID / "mcp-spec-tools-raw.html",
                 "--intent-audit", RPC_EVID / "intent-gate-escalation-audit.json",
                 "--gate-probe", RPC_EVID / "ai-intent-surface.json",
                 "--out", EVID / "mcp-exposure-audit.json"],
        "evidence": EVID / "mcp-exposure-audit.json",
        "verdict": "MCP_EXPOSURE_DEFERRED_OK", "n_pass": 8,
        "topic": "MCP 暴露适用性：写类 intent 不暴露，只读无第二客户端暂不做",
    },
    "agent-context-safety": {
        "script": STAND / "md_agent_context_safety_judge.py",
        "args": ["--out", EVID / "agent-context-safety-audit.json"],
        "evidence": EVID / "agent-context-safety-audit.json",
        "verdict": "AGENT_CONTEXT_SAFETY_AUDIT_OK", "n_pass": 22,
        "topic": "Agent 上下文最小面/时效标注/工具护栏开源对照（Anthropic+LangGraph+MCP）",
    },
    "journald-persist": {
        "script": STAND / "md_journald_persist_judge.py",
        "args": ["--out", EVID / "journald-persist-audit.json"],
        "evidence": EVID / "journald-persist-audit.json",
        "verdict": "JOURNALD_PERSIST_OK", "n_pass": 15,
        "topic": "journald 持久化低风险写板（0x0B 证据链前置），不碰舵机/intent",
    },
    "stale-context": {
        "script": STAND / "md_stale_context_judge.py",
        "args": ["--out", EVID / "stale-context-audit.json"],
        "evidence": EVID / "stale-context-audit.json",
        "verdict": "STALE_CONTEXT_JUDGE_OK", "n_pass": 15,
        "topic": "AI 快照过期不隐藏（栈工实证+Anthropic 时效信号），v3 显式 age_days/freshness",
    },
    "plan-freshness": {
        "script": STAND / "md_plan_freshness_judge.py",
        "args": ["--plan", RPC_EVID / "ai-control-plan.json",
                 "--surface", RPC_EVID / "ai-intent-surface.json",
                 "--out", EVID / "plan-freshness-audit.json"],
        "evidence": EVID / "plan-freshness-audit.json",
        "verdict": "PLAN_FRESHNESS_OK", "n_pass": 15,
        "topic": "AI 计划绑定证据指纹与 asof，STALE 禁止重放（plan-only 仍 dry-run）",
    },
    "board-link": {
        "script": STAND / "md_board_link_diagnose.py",
        "args": ["--obs", EVID / "board-link-observation-20261206c.json",
                 "--out", EVID / "board-link-diagnose.json"],
        "evidence": EVID / "board-link-diagnose.json",
        "verdict": "BOARD_LINK_DIAG_OK", "n_pass": 21,
        "topic": "栈工式逐段排障固化：不可达 IP 对照识别代理假 OPEN，L0 断链即停；避免把假 TCP OPEN 当板在线",
    },
    "bus-blackout": {
        "script": STAND / "md_bus_blackout_judge.py",
        "args": ["--obs", EVID / "bus-blackout-observation-20261206.json",
                 "--out", EVID / "bus-blackout-audit-20261206.json"],
        "evidence": EVID / "bus-blackout-audit-20261206.json",
        "verdict": "BUS_BLACKOUT_JUDGE_OK", "n_pass": 15,
        "topic": "整机总线静默分层归因：rx_bytes=0 全 ID 静默判硬件/供电域、根因标 UNVERIFIED，物理门保持关",
    },
    "board-quick-diag": {
        "script": STAND / "md_board_quick_diag.py",
        "args": ["--out", EVID / "board-quick-diag.json"],
        "evidence": EVID / "board-quick-diag.json",
        "verdict": "BOARD_QUICK_DIAG_OK", "n_pass": 10,
        "topic": "上电后一键两层只读诊断：网络层+总线层聚合结论，归类区分网络断/总线静默，物理门恒关",
    },
    "board-obs-collect": {
        "script": STAND / "md_board_obs_collect.py",
        "args": ["--bus-out", str(EVID / "bus-blackout-observation-collected.json"),
                 "--link-out", str(EVID / "board-link-observation-collected.json"),
                 "--audit-out", str(EVID / "board-obs-collect-audit.json")],
        "evidence": EVID / "board-obs-collect-audit.json",
        "verdict": "OBS_COLLECT_OK", "n_pass": 16,
        "topic": "从探针 JSON 自动采集观测字段，消除手工抠字段/过期快照，字段映射可复核、缺字段留 None",
    },
    "tty-console": {
        "script": STAND / "md_tty_console_judge.py",
        "args": ["--probe", EVID / "tty-console-probe-20261206.json",
                 "--out", EVID / "tty-console-judge.json"],
        "evidence": EVID / "tty-console-judge.json",
        "verdict": "TTY_CONSOLE_JUDGE_OK", "n_pass": 12,
        "topic": "排除 ttyS2 被 kernel console/getty 占用导致舵机全静默；只判运行期证据，不改 bootloader",
    },
    "bus-txrx": {
        "script": STAND / "md_bus_txrx_judge.py",
        "args": ["--probe", EVID / "bus-rootcause-probe-20261206.json",
                 "--out", EVID / "bus-txrx-judge.json"],
        "evidence": EVID / "bus-txrx-judge.json",
        "verdict": "BUS_TXRX_JUDGE_OK", "n_pass": 6,
        "topic": "robotd 一手日志区分软件没发帧与发了帧物理收不到；I2C 原文重算防表头假 ACK；TX_SENT_RX_SILENT 锁物理层、零写板",
    },
    "bus-regression": {
        "script": STAND / "md_bus_regression_judge.py",
        "args": ["--out", EVID / "bus-regression-judge.json"],
        "evidence": EVID / "bus-regression-judge.json",
        "verdict": "BUS_REGRESSION_JUDGE_OK", "n_pass": 8,
        "topic": "总线状态相变检测：新鲜度不等于状态有效性，healthy→silent 相变令旧 healthy 快照失效，禁止 AI 据此误判",
    },
    "blackbox-write-gate": {
        "script": STAND / "md_blackbox_write_gate_judge.py",
        "args": ["--out", EVID / "blackbox-write-gate.json"],
        "evidence": EVID / "blackbox-write-gate.json",
        "verdict": "BLACKBOX_WRITE_GATE_OK", "n_pass": 6,
        "topic": "黑匣子写板前置闸门：subscribe 存在但 unhealthy/总线无数据时拒装；审计契约与业务 blocker 分离，装服务永不自动写",
    },
    "bus-intermittent": {
        "script": STAND / "md_bus_intermittent_judge.py",
        "args": ["--silent", str(EVID / "online-probe-20261206-1943.json"),
                 "--delta", str(EVID / "uart-counter-delta-20261206.json"),
                 "--recover", str(EVID / "health-now-20261206.json"),
                 "--out", str(EVID / "bus-intermittent-judge.json")],
        "evidence": EVID / "bus-intermittent-judge.json",
        "verdict": "BUS_INTERMITTENT_JUDGE_OK", "n_pass": 8,
        "topic": "间歇性总线历史判定：层语义区分 kernel rx != app rx_bytes；原始 UART 增量采样晚于恢复时间，静默段根因已被 evidence-window 判定器降级，不得单独引用",
    },
    "evidence-window": {
        "script": STAND / "md_evidence_window_judge.py",
        "args": ["--out", str(EVID / "evidence-window-judge.json")],
        "evidence": EVID / "evidence-window-judge.json",
        "verdict": "EVIDENCE_WINDOW_JUDGE_OK", "n_pass": 13,
        "topic": "证据时间窗必须覆盖被断言状态：恢复后的 UART 增量不能证明静默段字节进内核；旧翻案结论降级 UNVERIFIED；间歇性断连时间线进一步被 clock-epoch 判定器订正为墙钟跳跃；健康基线单读者零板写",
    },
    "clock-epoch": {
        "script": STAND / "md_clock_epoch_judge.py",
        "args": ["--clock", str(EVID / "clock-jump-20261206.json"),
                 "--phase", str(EVID / "phase-timeline-20261206.json"),
                 "--out", str(EVID / "clock-epoch-judge.json")],
        "evidence": EVID / "clock-epoch-judge.json",
        "verdict": "CLOCK_EPOCH_JUDGE_OK", "n_pass": 16,
        "topic": "墙钟校准时间基准：板无有效 RTC(2017)+fake-hwclock 虚假 13:11，NTP 17:47:47 一次性校时(+16581s)；校准前 journal 时间戳不可用于物理归因；真实开机 17:47:09、单次长等待≈1h58m 后 19:45:16 握手成功(NRestarts=0/takeoff=1)，间歇循环降级 UNVERIFIED",
    },
    "boot-contrast": {
        "script": STAND / "md_boot_contrast_judge.py",
        "args": ["--history", str(EVID / "boot-history-20261206.json"),
                 "--epoch", str(EVID / "clock-epoch-judge.json"),
                 "--out", str(EVID / "boot-contrast-judge.json")],
        "evidence": EVID / "boot-contrast-judge.json",
        "verdict": "BOOT_CONTRAST_JUDGE_OK", "n_pass": 13,
        "topic": "跨 boot 启动对照：历史 boot takeoff 时 open_wait=0 开机即成功，本次 boot open_wait 219 次 attempt 0→6540(≈1h49m 与真实 1h58m 互证)；定性为本次启动期舵机总线无响应(非设计使然)，根因供电时序 vs 固件握手仍 UNVERIFIED，物理门全关",
    },
    "startup-error": {
        "script": STAND / "md_startup_error_judge.py",
        "args": ["--startup", str(EVID / "startup-error-20261206.json"),
                 "--recovery", str(EVID / "recovery-window-20261206.json"),
                 "--out", str(EVID / "startup-error-judge.json")],
        "evidence": EVID / "startup-error-judge.json",
        "verdict": "STARTUP_ERROR_JUDGE_OK", "n_pass": 8,
        "topic": "启动等待 error 归因：218 条 waiting 全部 reg40 扭矩回读 Sync Read 超时、missing IDs 稳定全 15 舵机、request_sent=true/rx_bytes=0/bad_checksums=0(应用层语义非物理零信号)、恢复窗口 journal 无伴随硬件事件；排除标定/串口分支，物理根因仍 UNVERIFIED，零板写",
    },
    "blackbox-installed": {
        "script": STAND / "md_blackbox_installed_judge.py",
        "args": ["--out", str(EVID / "blackbox-installed-judge.json")],
        "evidence": EVID / "blackbox-installed-judge.json",
        "verdict": "BLACKBOX_INSTALLED_JUDGE_OK", "n_pass": 10,
        "topic": "黑匣子落板安装验收：两服务 active+enabled、run/health/journal 三类文件真含数据、零 intent(move.applied=0)、回滚脚本在；只读验收永不自动装；用户单次授权",
    },
}


def is_under(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def timeout_seconds(raw):
    """纯函数：超时必须为正数；None 才用默认值。拒绝 0/负数/非数字。"""
    if raw is None:
        return DEFAULT_TIMEOUT
    try:
        val = float(raw)
    except (TypeError, ValueError):
        raise ValueError("timeout_must_be_number: %r" % (raw,))
    if not (val > 0) or val != val or val in (float("inf"), float("-inf")):
        raise ValueError("timeout_must_be_positive_finite: %r" % (raw,))
    return val


def audit_log_path(raw=None):
    """纯函数：审计日志只允许 .jsonl 且落在证据目录内。"""
    path = Path(raw) if raw else AUDIT_LOG
    if path.suffix.lower() != ".jsonl" or not is_under(path, EVID):
        raise ValueError("audit_log_must_be_jsonl_under_evidence: %s" % path)
    return path


def run_subprocess(argv, timeout):
    """统一子进程入口：参数列表调用 + 真超时；不拼 shell 字符串。

    返回 dict：rc/out/err/timed_out/seconds。超时 rc 固定 4，不与判定脚本 rc 混用。
    """
    started = datetime.now(timezone.utc)
    try:
        res = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        timed_out = False
        rc, out, err = res.returncode, res.stdout or "", res.stderr or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        rc = 4
        out = exc.stdout or ""
        err = exc.stderr or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        if isinstance(err, bytes):
            err = err.decode("utf-8", "replace")
        err = (err + "\nAUDIT_TIMEOUT after %.3fs" % timeout)[-4000:]
    seconds = (datetime.now(timezone.utc) - started).total_seconds()
    return {"rc": rc, "out": out, "err": err, "timed_out": timed_out,
            "seconds": round(seconds, 3)}


def make_audit_record(name, phase, result):
    """纯函数：最小调用审计记录，不含 argv/口令/板地址。"""
    verdict = parse_verdict_line(result.get("out", ""))[0]
    return {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "name": name,
        "phase": phase,
        "rc": int(result["rc"]),
        "timed_out": bool(result["timed_out"]),
        "seconds": float(result["seconds"]),
        "verdict": verdict,
    }


def write_audit_record(name, phase, result, log_path=None):
    target = audit_log_path(log_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    rec = make_audit_record(name, phase, result)
    with target.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
    return rec


def registry_strings():
    out = []
    for name, spec in AUDITS.items():
        out.append(str(spec["script"]))
        out.append(str(spec["evidence"]))
        out.extend(str(x) for x in spec["args"])
    return out


def resolve_audit(name):
    if name not in AUDITS:
        raise KeyError("audit_not_in_allowlist: %s" % name)
    return AUDITS[name]


def parse_verdict_line(text):
    m = re.search(r"VERDICT\s+([A-Z0-9_]+)\s+PASS\s+(\d+)\s+FAIL\s+(\d+)", text or "")
    if not m:
        return None, None, None
    return m.group(1), int(m.group(2)), int(m.group(3))


def check_evidence_obj(name, spec, obj):
    """纯函数：校验已落盘证据对象；不读文件、不写文件。"""
    checks = []

    def add(suffix, ok, detail):
        checks.append({"name": "%s:%s" % (name, suffix),
                       "status": "PASS" if ok else "FAIL", "detail": detail})

    got = obj.get("verdict")
    add("verdict", got == spec["verdict"],
        "got=%r want=%r" % (got, spec["verdict"]))
    checks_list = obj.get("checks") or []
    n_pass = obj.get("n_pass")
    n_fail = obj.get("n_fail")
    if n_pass is None or n_fail is None:
        n_pass = sum(1 for c in checks_list if c.get("status") == "PASS")
        n_fail = sum(1 for c in checks_list if c.get("status") == "FAIL")
    add("n_fail", n_fail == 0, "got=%r want=0" % (n_fail,))
    add("n_pass", n_pass == spec["n_pass"],
        "got=%r want=%r" % (n_pass, spec["n_pass"]))
    has_fail = any(c.get("status") == "FAIL" for c in checks_list)
    add("checks_no_fail", not has_fail,
        "FAIL checks=%d" % sum(1 for c in checks_list if c.get("status") == "FAIL"))
    return checks


def load_ai_gateway():
    """加载既有 AI 网关模块（只读裁决函数），避免复制规则导致分叉。"""
    path = RPCB / "md_ai_control_gateway.py"
    spec = importlib.util.spec_from_file_location("md_ai_control_gateway", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_ai_context(surface, evidence_path=None, today=None):
    """从已落盘意图面生成极简 AI 控制上下文：只给 plan-only 白名单与阻塞项。

    时效/来源必须显式标注：这是离线证据，不是执行时的环境 ground truth。
    依据 Anthropic《Building effective agents》(2024-12-19)：agents must gain
    "ground truth" from the environment at each step, and pause at blockers。
    next 由 blockers 推导，避免硬编码步骤在门控变化时误导 AI 做无关动作。

    v3：显式过期告警（栈工「过期不隐藏：静默返回旧数据比查不到更糟」）。
    asof 只有日期没有年龄，AI 会把昨天甚至上周的离线快照当实时事实。
    加 age_days/freshness，STALE 时 next 前置 re-probe，避免照旧快照行动。
    today 可注入以便负对照自检（不依赖真实系统日期）。
    """
    gw = load_ai_gateway()
    gate = gw.gate_from_surface(surface)
    allowed, blocked = [], []
    for name in gw.INTENTS:
        verdict = gw.evaluate(name, gate)["verdict"]
        if verdict == "PLAN_ONLY":
            allowed.append(name)
        elif verdict == "BLOCKED":
            blocked.append(name)
    blockers = []
    if not gate.get("safe_to_actuate"):
        for key in ("torque_enabled", "homed", "policy_enabled", "all_joints_fresh"):
            if not gate.get(key):
                blockers.append(key)
    src = Path(evidence_path) if evidence_path else RPC_EVID / "ai-intent-surface.json"
    asof = "unknown"
    age_days = None
    freshness = "UNKNOWN"
    try:
        mtime = datetime.fromtimestamp(src.stat().st_mtime, timezone.utc)
        asof = mtime.strftime("%Y-%m-%d")
        ref = today or datetime.now(timezone.utc).date()
        age_days = max(0, (ref - mtime.date()).days)
        freshness = "STALE" if age_days >= 2 else "FRESH"
    except (OSError, TypeError):
        pass
    if gate.get("safe_to_actuate"):
        nxt = ["re-probe live board before any intent"]
    else:
        nxt = []
        if not gate.get("all_joints_fresh"):
            nxt.append("wait bus fresh before any calibration")
        nxt.append("fold 0x0B re-zero (human pose)")
        if not gate.get("homed"):
            nxt.append("HOME")
        if not gate.get("policy_enabled") or not gate.get("torque_enabled"):
            nxt.append("five checks then re-probe gate")
    # 过期不隐藏：STALE 快照必须在 next 最前面要求重新探测，不能让 AI 照旧快照行动。
    if freshness == "STALE":
        nxt.insert(0, "re-probe live board: snapshot is %d days old" % age_days)
    return {
        "v": 3,
        "mode": "PLAN_ONLY_NO_BOARD_WRITE",
        "gate_ok": bool(gate.get("safe_to_actuate")),
        "blockers": blockers,
        "allow": sorted(allowed),
        "blocked": sorted(blocked),
        "next": nxt,
        "asof": asof,
        "age_days": age_days,
        "freshness": freshness,
        "ground": "offline_evidence",
        "ship": "NOT_SHIPPABLE",
    }


def ai_context(out=None):
    surface_path = RPC_EVID / "ai-intent-surface.json"
    surface = json.loads(surface_path.read_text(encoding="utf-8"))
    ctx = build_ai_context(surface, surface_path)
    text = json.dumps(ctx, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    if out:
        target = safe_out(out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(ctx, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                          encoding="utf-8")
        print("[evidence] %s" % target)
    print(text)
    print("VERDICT AI_CONTEXT_PLAN_ONLY chars=%d tokens_est=%d" %
          (len(text), (len(text) + 3) // 4))
    return 0


def contract_checks():
    """CLI 自身契约自检：白名单、路径、无写意图 token、解析器、负对照。"""
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    strings = registry_strings()
    low = [s.lower() for s in strings]
    add("registry_not_empty", len(AUDITS) >= 13, "audits=%d" % len(AUDITS))
    add("registry_scripts_exist", all(Path(v["script"]).is_file() for v in AUDITS.values()),
        "missing=%s" % [k for k, v in AUDITS.items() if not Path(v["script"]).is_file()])
    add("registry_paths_under_workspace", all(is_under(s, WORKSPACE) for s in strings),
        "outside=%d" % sum(1 for s in strings if not is_under(s, WORKSPACE)))
    add("registry_evidence_under_evidence",
        all(is_under(v["evidence"], EVID) for v in AUDITS.values()),
        "outside=%d" % sum(1 for v in AUDITS.values() if not is_under(v["evidence"], EVID)))
    hits = sorted({tok for tok in FORBIDDEN_TOKENS if any(tok in s for s in low)})
    add("registry_no_board_write_tokens", not hits, "hits=%s" % hits)
    metas = sorted({m for m in SHELL_META if any(m in s for s in strings)})
    add("registry_no_shell_metachars", not metas, "hits=%s" % metas)
    add("resolve_known", resolve_audit("mcp-exposure")["verdict"] == "MCP_EXPOSURE_DEFERRED_OK")
    try:
        resolve_audit("__not_an_audit__")
        unknown_rejected = False
    except KeyError:
        unknown_rejected = True
    add("resolve_unknown_rejected", unknown_rejected, "unknown name must raise KeyError")
    ok_v = parse_verdict_line("VERDICT X_OK PASS 8 FAIL 0\n")
    add("verdict_parser_accepts", ok_v == ("X_OK", 8, 0), "got=%r" % (ok_v,))
    bad_v = parse_verdict_line("VERDICT X_OK PASS 7 FAIL 1\n")
    add("verdict_parser_detects_fail", bad_v == ("X_OK", 7, 1) and bad_v[2] != 0,
        "got=%r" % (bad_v,))
    tampered = {"verdict": "WRONG", "n_pass": 0, "n_fail": 0, "checks": []}
    tr = check_evidence_obj("tamper", {"verdict": "X_OK", "n_pass": 8}, tampered)
    add("evidence_tamper_detected",
        any(c["status"] == "FAIL" and c["name"].endswith(":verdict") for c in tr),
        "tampered verdict must go FAIL")
    # 真门禁用 CWD 从仓库外调用时暴露：PS5 judge 默认路径必须相对脚本自身。
    pj = STAND / "md_ps5_remote_judge.py"
    try:
        pj_text = pj.read_text(encoding="utf-8")
        add("ps5_judge_defaults_script_relative",
            'default="../../evidence/' not in pj_text and
            "os.path.normpath(os.path.join(HERE" in pj_text,
            "defaults must be script-relative, not CWD-relative")
    except Exception as exc:
        add("ps5_judge_defaults_script_relative", False,
            "%s: %s" % (type(exc).__name__, str(exc)[:120]))
    # AI 控制面：只暴露极简 plan-only 上下文，且不能因门开输出可执行写调用。
    surface_path = RPC_EVID / "ai-intent-surface.json"
    try:
        surface = json.loads(surface_path.read_text(encoding="utf-8"))
        # 2026-12-08 日期漂移修复：next 序列断言须锚在证据 mtime 当天，
        # 否则系统日期一过 2 天就 STALE、next[0] 被 re-probe 前缀顶掉而假红。
        try:
            ref_date = datetime.fromtimestamp(surface_path.stat().st_mtime,
                                              timezone.utc).date()
        except OSError:
            ref_date = date(2026, 12, 5)
        ctx = build_ai_context(surface)
        ctx_text = json.dumps(ctx, ensure_ascii=False, separators=(",", ":"))
        add("ai_context_plan_only",
            ctx["mode"] == "PLAN_ONLY_NO_BOARD_WRITE" and ctx["gate_ok"] is False,
            "mode=%s gate_ok=%r" % (ctx["mode"], ctx["gate_ok"]))
        add("ai_context_blocks_motion",
            "walk_forward" in ctx["blocked"] and "stand_up" in ctx["blocked"]
            and "quack" in ctx["allow"],
            "allow=%s blocked=%s" % (ctx["allow"], ctx["blocked"]))
        add("ai_context_token_budget", len(ctx_text) <= 1200,
            "chars=%d" % len(ctx_text))
        add("ai_context_no_write_tokens",
            not any(tok in ctx_text for tok in ("robot.enable", "set_torque",
                                                "toggle\":true", "--apply")),
            "compact context must not carry write intents")
        opened = copy.deepcopy(surface)
        opened["gate_after_probe"].update(safe_to_actuate=True, torque_enabled=True,
                                          homed=True, policy_enabled=True)
        ctx_open = build_ai_context(opened, today=ref_date)
        add("ai_context_gate_open_still_dryrun",
            ctx_open["mode"] == "PLAN_ONLY_NO_BOARD_WRITE" and
            "robot.enable" not in json.dumps(ctx_open, ensure_ascii=False),
            "even open gate must stay plan-only")
        add("ai_context_marks_offline_ground",
            ctx.get("ground") == "offline_evidence" and
            bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(ctx.get("asof")))),
            "ground=%s asof=%s" % (ctx.get("ground"), ctx.get("asof")))
        stale = copy.deepcopy(surface)
        stale["gate_after_probe"].update(safe_to_actuate=False, torque_enabled=True,
                                         homed=True, policy_enabled=True,
                                         all_joints_fresh=False)
        ctx_stale = build_ai_context(stale, today=ref_date)
        add("ai_context_next_tracks_fresh",
            ctx_stale["next"][0] == "wait bus fresh before any calibration" and
            "fold 0x0B re-zero (human pose)" not in ctx_stale["next"][:1],
            "next=%s" % (ctx_stale["next"],))
        add("ai_context_open_gate_demands_reprobe",
            ctx_open["next"] == ["re-probe live board before any intent"],
            "next=%s" % (ctx_open["next"],))
        # 过期不隐藏（栈工实证）：v3 必须带 age_days/freshness，STALE 时 next 前置重探。
        # 用可注入 today 做负对照，不依赖真实系统日期。
        old_day = date(2099, 1, 1)   # 相对 2026 证据 → 极旧 → 必 STALE
        ctx_old = build_ai_context(surface, today=old_day)
        add("ai_context_stale_forces_reprobe",
            ctx_old["freshness"] == "STALE"
            and ctx_old["age_days"] is not None and ctx_old["age_days"] >= 2
            and ctx_old["next"][0].startswith("re-probe live board: snapshot is"),
            "freshness=%s age=%s next0=%s" %
            (ctx_old["freshness"], ctx_old["age_days"], ctx_old["next"][0]))
        # fresh 侧：today 等于证据 mtime 当天 → FRESH，且不得插入 re-probe 前缀。
        try:
            ref_date = datetime.fromtimestamp(surface_path.stat().st_mtime,
                                              timezone.utc).date()
        except OSError:
            ref_date = date(2026, 12, 5)
        ctx_fresh = build_ai_context(surface, today=ref_date)
        add("ai_context_fresh_no_false_stale",
            ctx_fresh["freshness"] == "FRESH" and ctx_fresh["age_days"] == 0
            and not ctx_fresh["next"][0].startswith("re-probe live board: snapshot is"),
            "freshness=%s age=%s" % (ctx_fresh["freshness"], ctx_fresh["age_days"]))
        add("ai_context_carries_age",
            ctx["age_days"] is not None and ctx["freshness"] in ("FRESH", "STALE"),
            "age=%s freshness=%s" % (ctx["age_days"], ctx["freshness"]))
    except Exception as exc:
        for n in ("ai_context_plan_only", "ai_context_blocks_motion",
                  "ai_context_token_budget", "ai_context_no_write_tokens",
                  "ai_context_gate_open_still_dryrun", "ai_context_marks_offline_ground",
                  "ai_context_next_tracks_fresh", "ai_context_open_gate_demands_reprobe",
                  "ai_context_stale_forces_reprobe", "ai_context_fresh_no_false_stale",
                  "ai_context_carries_age"):
            add(n, False, "%s: %s" % (type(exc).__name__, str(exc)[:120]))
    # MCP 2025-06-18 Security Considerations：客户端 SHOULD implement timeouts
    # for tool calls / log tool usage for audit purposes。本 CLI 对齐：真超时 + 最小审计。
    add("timeout_default_positive",
        timeout_seconds(None) == DEFAULT_TIMEOUT and DEFAULT_TIMEOUT > 0,
        "default=%.1f" % DEFAULT_TIMEOUT)
    invalid = (0, -1, "abc", float("inf"), float("nan"))
    rejected = []
    for bad in invalid:
        try:
            timeout_seconds(bad)
        except ValueError:
            rejected.append(True)
        else:
            rejected.append(False)
    add("timeout_rejects_invalid", all(rejected),
        "rejected=%s/%s" % (sum(rejected), len(invalid)))
    fast = run_subprocess([sys.executable, "-c", "print('ok')"], 10)
    slow = run_subprocess([sys.executable, "-c", "import time; time.sleep(0.4)"], 0.05)
    add("subprocess_timeout_enforced",
        fast["rc"] == 0 and not fast["timed_out"] and
        slow["timed_out"] and slow["rc"] == 4,
        "fast_rc=%d slow_timeout=%s slow_rc=%d" %
        (fast["rc"], slow["timed_out"], slow["rc"]))
    add("audit_log_path_scoped",
        audit_log_path() == AUDIT_LOG and is_under(AUDIT_LOG, EVID) and
        AUDIT_LOG.suffix.lower() == ".jsonl",
        "log=%s" % AUDIT_LOG)
    try:
        audit_log_path(str(EVID.parent / "outside.jsonl"))
        outside_rejected = False
    except ValueError:
        outside_rejected = True
    add("audit_log_rejects_outside", outside_rejected,
        "jsonl outside evidence must be rejected")
    rec = make_audit_record("selftest-audit", "run",
                            {"rc": 0, "timed_out": False, "seconds": 0.1,
                             "out": "VERDICT X_OK PASS 1 FAIL 0"})
    add("audit_record_minimal",
        rec["verdict"] == "X_OK" and rec["name"] == "selftest-audit" and
        not any(k in rec for k in ("argv", "password", "口令", "host", "paramiko")),
        "keys=%s" % sorted(rec))
    src = Path(__file__).read_text(encoding="utf-8")
    run_src = src.split("\ndef run_audit(")[1].split("\ndef run_all(")[0]
    add("run_audit_wires_timeout",
        "run_subprocess(" in run_src and "timeout_seconds(" in run_src and
        "write_audit_record(" in run_src and "subprocess.run(" not in run_src,
        "run_audit must route through timeout+audit helpers")
    return checks


def report_checks(checks):
    n_pass = sum(1 for c in checks if c["status"] == "PASS")
    n_fail = len(checks) - n_pass
    return n_pass, n_fail


def selftest():
    checks = contract_checks()
    n_pass, n_fail = report_checks(checks)
    print("SELFTEST %d/%d ALL_%s" % (n_pass, len(checks), "PASS" if n_fail == 0 else "FAIL"))
    for c in checks:
        print("  %s %s %s" % (c["status"], c["name"], c["detail"]))
    return 0 if n_fail == 0 else 3


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_out(raw):
    out = Path(raw) if raw else DEFAULT_OUT
    if out.suffix.lower() != ".json" or not is_under(out, EVID):
        raise ValueError("out_must_be_json_under_evidence: %s" % out)
    return out


def verify_evidence(out):
    checks = contract_checks()
    audit_rows = []
    for name, spec in AUDITS.items():
        path = Path(spec["evidence"])
        add = lambda suffix, ok, detail: checks.append({
            "name": "%s:%s" % (name, suffix), "status": "PASS" if ok else "FAIL",
            "detail": detail})
        if not path.is_file():
            add("exists", False, "missing=%s" % path)
            audit_rows.append({"name": name, "exists": False})
            continue
        add("exists", True, str(path))
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            add("json_parse", False, "%s: %s" % (type(exc).__name__, str(exc)[:120]))
            audit_rows.append({"name": name, "exists": True, "json_parse": False})
            continue
        add("json_parse", True, "")
        checks.extend(check_evidence_obj(name, spec, obj))
        audit_rows.append({"name": name, "exists": True, "json_parse": True,
                           "verdict": obj.get("verdict"), "sha256": sha256_file(path)})
    n_pass, n_fail = report_checks(checks)
    verdict = "AUDIT_CLI_CONTRACT_OK" if n_fail == 0 else "AUDIT_CLI_CONTRACT_FAIL"
    blob = {
        "tool": "md_audit_cli",
        "verdict": verdict,
        "n_pass": n_pass,
        "n_fail": n_fail,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "workspace": str(WORKSPACE),
        "audits": audit_rows,
        "checks": checks,
        "boundary": "offline evidence only; no board connection, no intent, no torque, no register write",
    }
    out = safe_out(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(blob, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print("VERDICT %s PASS %d FAIL %d" % (verdict, n_pass, n_fail))
    print("[evidence] %s" % out)
    for c in checks:
        if c["status"] == "FAIL":
            print("  FAIL %s %s" % (c["name"], c["detail"][:160]))
    return 0 if n_fail == 0 else 3


def _tail(text, limit=1600):
    return text[-limit:] if len(text) > limit else text


def run_audit(name, timeout=None, log_path=None):
    spec = resolve_audit(name)
    script = str(spec["script"])
    limit = timeout_seconds(timeout)
    sel = run_subprocess([sys.executable, "-u", script, "--selftest"], limit)
    write_audit_record(name, "selftest", sel, log_path)
    print("===== %s selftest rc=%d timed_out=%s =====" %
          (name, sel["rc"], sel["timed_out"]))
    print(_tail(sel["out"] or sel["err"]))
    if sel["timed_out"]:
        print("AUDIT_TIMEOUT name=%s phase=selftest seconds=%.3f" % (name, limit))
        return 4
    if sel["rc"] != 0:
        return sel["rc"]
    argv = [sys.executable, "-u", script] + [str(x) for x in spec["args"]]
    res = run_subprocess(argv, limit)
    write_audit_record(name, "run", res, log_path)
    print("===== %s run rc=%d timed_out=%s =====" % (name, res["rc"], res["timed_out"]))
    print(_tail(res["out"] or res["err"]))
    if res["timed_out"]:
        print("AUDIT_TIMEOUT name=%s phase=run seconds=%.3f" % (name, limit))
        return 4
    if res["rc"] != 0:
        return res["rc"]
    if spec["verdict"] not in res["out"]:
        print("VERDICT_TOKEN_MISSING want=%s" % spec["verdict"])
        return 3
    return 0


def run_all(timeout=None, log_path=None):
    rc = 0
    for name in AUDITS:
        one = run_audit(name, timeout=timeout, log_path=log_path)
        print("[run-all] %s rc=%d" % (name, one))
        if one != 0:
            rc = one
    return rc


def run_gate():
    gate = STAND / "selftest_all.sh"
    res = subprocess.run(["bash", str(gate)], cwd=str(WORKSPACE))
    print(_tail(res.stdout or ""))
    return res.returncode


def list_audits():
    for name, spec in AUDITS.items():
        print("%-24s %-52s %s" % (name, spec["verdict"], spec["evidence"]))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--selftest", action="store_true")
    g.add_argument("--list", action="store_true")
    g.add_argument("--run", metavar="NAME")
    g.add_argument("--run-all", action="store_true")
    g.add_argument("--verify-evidence", action="store_true")
    g.add_argument("--ai-context", action="store_true",
                   help="输出极简 plan-only AI 控制上下文（只读，不连板）")
    g.add_argument("--gate", action="store_true")
    ap.add_argument("--out", help="verify-evidence 输出 JSON（必须在 .workbuddy/evidence/ 下）")
    ap.add_argument("--timeout", default=None,
                    help="子进程超时秒数（正数，默认 %.0f）；超时 rc=4" % DEFAULT_TIMEOUT)
    ap.add_argument("--audit-log", default=None,
                    help="调用审计 .jsonl 路径（必须在 .workbuddy/evidence/ 下）")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if args.list:
        return list_audits()
    if args.run:
        try:
            return run_audit(args.run, timeout=args.timeout, log_path=args.audit_log)
        except (KeyError, ValueError) as exc:
            print("AUDIT_NOT_ALLOWED %s" % exc, file=sys.stderr)
            return 2
    if args.run_all:
        try:
            return run_all(timeout=args.timeout, log_path=args.audit_log)
        except ValueError as exc:
            print("AUDIT_CONFIG_INVALID %s" % exc, file=sys.stderr)
            return 2
    if args.verify_evidence:
        return verify_evidence(args.out)
    if args.ai_context:
        return ai_context(args.out)
    if args.gate:
        return run_gate()
    return 2


if __name__ == "__main__":
    sys.exit(main())
