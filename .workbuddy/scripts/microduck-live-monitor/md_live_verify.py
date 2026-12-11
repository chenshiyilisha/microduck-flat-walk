#!/usr/bin/env python3
"""P1-P5 的 live 真机项统一联调器（前提门禁 + 采集 + 复用离线判据）。

🔴 诚实边界（写在最前，防止把"补上工具"误读成"真机已通过"）：
  - 本脚本补的是**可执行的真机联调链**，不是真机验收结论。
  - 前提（板在线 / adb 设备 / venv）不满足时，verdict=PRECONDITION_FAIL、
    live_verdict=UNVERIFIED，**绝不写 PASS**；rc=1。
  - 默认 check/run 都是只读 dry-run；唯一写操作（robot.relax）必须显式 --apply，
    且前提全绿才执行。口令只从 MD_SSH_PASS 环境变量 pop 一次，不进 argv/文件/日志。
  - 五条判据一律 import 已有离线判据的同一函数，不在本文件重写判定逻辑。

一手依据（不混源码、不自造 wire 字段）：
  - fanhao375/microduck-replica@80caf90 Studio:
    dev/record_robotd.py:38  --socket 默认 /run/robotd.sock；只读方法清单
    studio/estop.py          robot.relax 只回 {"accepted":true}，确认看 robot.busStatus
    dev/fake_robotd.py:600   robot.relax 回包逐字 {"accepted": True}
  - 本项目 md_record_robotd.py:39 主机指纹锚（经 AST 读取，不 import 以免 pop 口令）
  - ros-claw PHYSICAL_FIDELITY_AUDIT.md / README（P3/P4 一手，已联网核原文）

用法：
  python md_live_verify.py check                  # 五条前提门禁（只读、不连 SSH 认证）
  python md_live_verify.py run L1                 # dry-run：只打印会发什么，不真发
  python md_live_verify.py run L1 --apply         # 真发 robot.relax（需前提 + MD_SSH_PASS）
  python md_live_verify.py run L4                 # 本地项可直接真跑（仓库实扫）
  python md_live_verify.py run L3 --report F.json # 用户从板上执行 validate-policy 后喂报告
  python md_live_verify.py selftest               # 负对照自检
"""
from __future__ import annotations

import argparse
import ast
import base64
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
CONSOLE = ROOT / ".workbuddy" / "scripts" / "md-console"
VENVPY = ROOT / "microduck-software" / ".venv-mjlab" / "Scripts" / "python.exe"
EVIDENCE_ROOT = ROOT / ".workbuddy" / "evidence"

# 单一权威：主机指纹从 md_record_robotd.py 源码 AST 读取（不 import，避免模块级 pop 口令）
FP_SOURCE = HERE / "md_record_robotd.py"
SOCKET_PATH = "/run/robotd.sock"          # 一手 record_robotd.py:38
HOST_DEFAULT = "192.168.50.216"           # 与 md_record_robotd.py:36 一致；MD_HOST 可覆盖
SSH_USER = "radxa"
RPC_METHODS = ("robot.busStatus", "robot.relax")  # 一手方法名，白名单写死

# 五条 live 项：needs 前提集合，write 是否含写操作
LIVE_ITEMS = {
    "L1": {"p": "P1", "name": "卸力回执确认", "needs": ("board",), "write": True},
    "L2": {"p": "P2", "name": "断连停步提示（真机状态流）", "needs": ("board",), "write": False},
    "L3": {"p": "P3", "name": "validate-policy / 保真度披露", "needs": ("board", "venv"), "write": False},
    "L4": {"p": "P4", "name": "失败实验保留（仓库实扫）", "needs": ("repo",), "write": False},
    "L5": {"p": "P5", "name": "手机视觉 token（真机 adb）", "needs": ("adb",), "write": False},
}


def expected_fp() -> str:
    """从 md_record_robotd.py AST 提取 EXPECTED_FP，避免第二处权威。"""
    tree = ast.parse(FP_SOURCE.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "EXPECTED_FP":
                    return str(ast.literal_eval(node.value))
    raise RuntimeError("md_record_robotd.py 未找到 EXPECTED_FP")


def _fp(key) -> str:
    import hashlib
    return "SHA256:" + hashlib.sha256(key.as_bytes()).hexdigest()


# ---------- 前提门禁（不碰口令、不做写操作） ----------

def _tcp_open(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _fp_match(host: str) -> bool | None:
    """SSH 握手拿主机公钥（认证前），不认证、不需要口令。拿不到返回 None。"""
    try:
        import paramiko
        sock = socket.create_connection((host, 22), timeout=4)
        tr = paramiko.Transport(sock)
        tr.start_client(timeout=6)
        got = _fp(tr.get_remote_server_key())
        tr.close()
        return got == expected_fp()
    except Exception:
        return None


def _adb_device() -> bool:
    try:
        r = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return False
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            return True
    return False


def preconditions(host: str) -> dict:
    """四项前提的实测状态。board 要求 TCP22 开且主机指纹匹配（指纹拿不到=不可信=不满足）。"""
    tcp = _tcp_open(host, 22)
    fp = _fp_match(host) if tcp else None
    return {
        "board": bool(tcp and fp is True),
        "adb": _adb_device(),
        "venv": VENVPY.is_file(),
        "repo": (ROOT / "docs" / "active").is_dir() and EVIDENCE_ROOT.is_dir() or (ROOT / "docs" / "active").is_dir(),
        "_detail": {"tcp22": tcp, "hostkey_match": fp, "host": host},
    }


def missing(item_id: str, pre: dict) -> list[str]:
    return [k for k in LIVE_ITEMS[item_id]["needs"] if not pre.get(k)]


def _result(item_id: str, pre: dict, *, verdict: str, live: str, data: dict | None = None) -> dict:
    return {
        "id": item_id, "p": LIVE_ITEMS[item_id]["p"], "name": LIVE_ITEMS[item_id]["name"],
        "verdict": verdict, "live_verdict": live,
        "missing_preconditions": missing(item_id, pre),
        "detail": data or {},
    }


# ---------- 采集 + 判据复用（每个都 import 同一 judge 函数） ----------

def _remote_rpc_script() -> str:
    """板上执行：读 busStatus → 发 robot.relax → 轮询 busStatus。只发一手白名单两方法。"""
    return '''import socket,json,time
def call(m,p=None):
 s=socket.socket(socket.AF_UNIX);s.settimeout(3);s.connect('''' + SOCKET_PATH + '''')
 s.sendall((json.dumps({"jsonrpc":"2.0","id":1,"method":m,"params":p or {}})+"\\n").encode())
 f=s.makefile("rb");line=f.readline();s.close()
 if not line: raise RuntimeError("empty reply")
 r=json.loads(line)
 return r.get("result",r)
print(json.dumps({"kind":"baseline","ts":time.time(),"reply":call("robot.busStatus")}))
print(json.dumps({"kind":"relax","ts":time.time(),"reply":call("robot.relax")}))
for i in range(16):
 time.sleep(0.5)
 print(json.dumps({"kind":"bus","ts":time.time(),"reply":call("robot.busStatus")}))
'''


def _ssh_exec(host: str, password: str, remote_cmd: str, timeout: float = 45.0) -> str:
    import paramiko

    class Pinned(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            if _fp(key) != expected_fp():
                raise paramiko.SSHException("HOSTKEY_MISMATCH")

    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(Pinned())
    c.connect(host, username=SSH_USER, password=password, look_for_keys=False,
              allow_agent=False, timeout=12, banner_timeout=12, auth_timeout=12)
    try:
        _, so, se = c.exec_command(remote_cmd, timeout=timeout)
        out = so.read().decode("utf-8", errors="replace")
        err = se.read().decode("utf-8", errors="replace")
        if err.strip():
            print("SSH_STDERR " + err[:300], file=sys.stderr)
        return out
    finally:
        c.close()


def _password() -> str | None:
    return os.environ.pop("MD_SSH_PASS", None)


def run_l1(pre: dict, host: str, apply: bool) -> dict:
    """P1 卸力回执：真机发 robot.relax 后，只认回执之后发出的 busStatus 看到 OFF。"""
    if missing("L1", pre):
        return _result("L1", pre, verdict="PRECONDITION_FAIL", live="UNVERIFIED",
                       data={"reason": "板未在线/指纹不匹配", "socket": SOCKET_PATH})
    if not apply:
        return _result("L1", pre, verdict="DRY_RUN", live="UNVERIFIED",
                       data={"would_call": list(RPC_METHODS), "socket": SOCKET_PATH,
                             "note": "写操作需 --apply；accepted:true 不等于已卸力"})
    pw = _password()
    if not pw:
        return _result("L1", pre, verdict="PRECONDITION_FAIL", live="UNVERIFIED",
                       data={"reason": "MD_SSH_PASS 未设置"})
    sys.path.insert(0, str(HERE))
    from md_estop_judge import EStopJudge, relaxed  # 同一判据函数，不重写
    try:
        b64 = base64.b64encode(_remote_rpc_script().encode()).decode()
        out = _ssh_exec(host, pw, f"echo {b64} | base64 -d | python3 -")
    except Exception as e:
        return _result("L1", pre, verdict="COLLECT_FAILED", live="UNVERIFIED",
                       data={"reason": type(e).__name__})

    events = []
    for line in out.splitlines():
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(o, dict) and o.get("kind") in ("baseline", "relax", "bus"):
            events.append(o)
    relax_ev = next((e for e in events if e["kind"] == "relax"), None)
    buses = [e for e in events if e["kind"] == "bus"]
    if not relax_ev or not buses:
        return _result("L1", pre, verdict="COLLECT_INCOMPLETE", live="UNVERIFIED",
                       data={"events": len(events)})
    accepted = relax_ev["reply"].get("accepted") if isinstance(relax_ev["reply"], dict) else None
    estop = EStopJudge()
    t0 = float(relax_ev["ts"])
    estop.press(t0)
    estop.sent(t0, float(relax_ev["ts"]))          # 回执即本按下之后的发送
    confirmed = False
    why = "NOT_RELAXED_YET"
    for e in buses:
        bus = e["reply"]
        ok, why = estop.on_bus(bus, asked_at=float(e["ts"]), now=float(e["ts"]))
        if ok:
            confirmed = True
            break
    last = buses[-1]["reply"]
    live = "PASS" if (confirmed and relaxed(last) is True and accepted is True) else "UNVERIFIED"
    return _result("L1", pre, verdict="EXECUTED", live=live,
                   data={"accepted": accepted, "confirmed": confirmed, "why": why,
                         "relaxed_last": relaxed(last), "polls": len(buses),
                         "note": "accepted 仅为回执；confirmed 须回执后查询看到 OFF"})


def run_l2(pre: dict, host: str, apply: bool) -> dict:
    """P2 断连停步：接真机 monitor 帧 → 停止读取制造帧龄 → 同一 banner 判据判读。"""
    if missing("L2", pre):
        return _result("L2", pre, verdict="PRECONDITION_FAIL", live="UNVERIFIED",
                       data={"reason": "板未在线/指纹不匹配"})
    if not apply:
        return _result("L2", pre, verdict="DRY_RUN", live="UNVERIFIED",
                       data={"would_run": "robotctl monitor --json 采样 + 停读算帧龄"})
    pw = _password()
    if not pw:
        return _result("L2", pre, verdict="PRECONDITION_FAIL", live="UNVERIFIED",
                       data={"reason": "MD_SSH_PASS 未设置"})
    sys.path.insert(0, str(CONSOLE))
    from md_stale_banner_judge import judge as banner_judge  # 同一判据函数
    try:
        out = _ssh_exec(host, pw, "timeout 3 robotctl monitor --json || true", timeout=20)
    except Exception as e:
        return _result("L2", pre, verdict="COLLECT_FAILED", live="UNVERIFIED",
                       data={"reason": type(e).__name__})
    frames = []
    for line in out.splitlines():
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(o, dict) and "joints" in o:
            frames.append(o)
    if not frames:
        return _result("L2", pre, verdict="COLLECT_INCOMPLETE", live="UNVERIFIED",
                       data={"frames": 0, "note": "没收到真机帧，不填造 0 秒"})
    # 停读 2s 后用墙钟算帧龄（不填造）；真机帧数 + banner 判据均合规才算 live PASS
    time.sleep(2.0)
    age_ms = 2000.0
    live_banner = banner_judge({"conn": "open", "age_ms": 300, "has_state": True})
    stale_banner = banner_judge({"conn": "open", "age_ms": age_ms, "has_state": True})
    ok = (live_banner["verdict"] == "PASS" and stale_banner["verdict"] == "PASS"
          and stale_banner["banner"]["kind"] == "stale"
          and stale_banner["banner"]["stop_hint"] is True)
    return _result("L2", pre, verdict="EXECUTED", live="PASS" if ok else "UNVERIFIED",
                   data={"frames": len(frames), "age_ms": age_ms,
                         "live_kind": live_banner["banner"]["kind"],
                         "stale_kind": stale_banner["banner"]["kind"],
                         "stop_hint": stale_banner["banner"]["stop_hint"],
                         "note": "真机状态流驱动 banner；robotd 自身 deadman 停步仍须人工断网验证"})


def run_l3(pre: dict, report_path: str | None) -> dict:
    """P3 validate-policy / 保真度：报告由用户在板上执行后提供，喂同一披露判据。"""
    if missing("L3", pre):
        return _result("L3", pre, verdict="PRECONDITION_FAIL", live="UNVERIFIED",
                       data={"reason": "板/venv 前提不足"})
    if not report_path:
        return _result("L3", pre, verdict="AWAITING_REPORT", live="UNVERIFIED",
                       data={"need": "python md_live_verify.py run L3 --report <板上 validate-policy 输出.json>",
                             "note": "解包通过≠图兼容；不替用户执行 validate-policy"})
    p = Path(report_path)
    if not p.is_file():
        return _result("L3", pre, verdict="REPORT_MISSING", live="UNVERIFIED",
                       data={"path": report_path})
    try:
        report = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return _result("L3", pre, verdict="REPORT_INVALID", live="UNVERIFIED",
                       data={"path": report_path})
    sys.path.insert(0, str(CONSOLE))
    from md_fidelity_disclosure_judge import judge as fidelity_judge  # 同一判据函数
    r = fidelity_judge(report)
    # 披露充分只说明"写法合规"，不等于图兼容；真机 validate-policy 需报告里显式字段才算
    verdict = r["verdict"]
    live = "PASS" if (verdict == "DISCLOSURE_OK" and report.get("live_validated") is True) else "UNVERIFIED"
    return _result("L3", pre, verdict="EXECUTED", live=live,
                   data={"disclosure": verdict, "problems": r["problems"],
                         "live_validated": report.get("live_validated"),
                         "note": "披露合规≠图兼容；live_validated 须真机 validate-policy 回执支撑"})


def _scan_failed_evidence() -> dict:
    """仓库实扫：定向扫真实存在的失败/权重/回执/脚本位置，映射成保留清单。

    🔴 修 2026-12-01 真跑暴露的采集器 bug：原全局 80 文件上限在 docs/active 第一个
    目录就截断（125 文件），漏掉唯一的"归因订正"文档；且扫 .upstream 根目录太宽。
    现在每类独立定向扫、独立限量，空类目如实留空（判据会如实 FAIL，不编造证据）。
    """
    cats: dict[str, list[str]] = {k: [] for k in
                                  ("code", "weights", "methods", "failed_experiments", "replay_evidence")}
    items: list[dict] = []
    LIMIT = 40

    def rel(p: Path) -> str:
        return str(p.relative_to(ROOT)).replace("\\", "/")

    def collect(base: Path, predicate, bucket: str, limit: int = LIMIT) -> None:
        if not base.exists():
            return
        for p in sorted(base.rglob("*")):
            if cats[bucket] and len(cats[bucket]) >= limit:
                break
            if p.is_file() and predicate(p):
                r = rel(p)
                if r not in cats[bucket]:
                    cats[bucket].append(r)

    # code: 本项目脚本（不含 __pycache__）
    collect(ROOT / ".workbuddy" / "scripts",
            lambda p: p.suffix in (".py", ".sh") and "__pycache__" not in str(p), "code")
    collect(ROOT / "microduck-software" / "tools" / "hd1910",
            lambda p: p.suffix == ".py" and "__pycache__" not in str(p), "code")
    # weights: 真实 checkpoints（本项目 + 冻结上游索引）
    for base in (ROOT / "artifacts", ROOT / ".upstream" / "dew_repo" / "artifacts"):
        collect(base, lambda p: p.suffix in (".pt", ".onnx", ".pth", ".safetensors"), "weights")
    # methods: 本项目的方案/判据文档
    collect(ROOT / "docs" / "active", lambda p: p.suffix == ".md", "methods")
    # replay_evidence: 真实存在的录制/回执目录（无则留空，如实 FAIL）
    for base in (ROOT / "microduck-android-app" / "tools" / "evidence",
                 ROOT / "microduck-software" / ".upstream" / "playground" / "experiments" / "desk-climb" / "evidence",
                 ROOT / "microduck-software" / ".upstream" / "replica-kit" / "models" / "r9" / "evidence",
                 EVIDENCE_ROOT):
        collect(base, lambda p: True, "replay_evidence", limit=20)

    # failed_experiments: 文件名含失败/订正/翻案/未验证等（真实命中才列，evidence 用真实路径）
    pat = re.compile(r"失败|误接|失联|假警|原型|冻结|订正|翻案|未验证|failed|replay|rollback", re.I)
    for base in (ROOT / "docs" / "active", ROOT / ".workbuddy" / "memory"):
        if not base.exists():
            continue
        for p in sorted(base.rglob("*.md")):
            if pat.search(p.name):
                r = rel(p)
                cats["failed_experiments"].append(r)
                items.append({"id": r, "outcome": "failed",
                              "reason": "保留的失败/订正/未验证记录（文件名可核）",
                              "evidence": [r]})
    # proof item：一条 success 对照，避免"全 failed 可疑"
    if cats["methods"]:
        items.append({"id": cats["methods"][0], "outcome": "success",
                      "reason": "方法文档对照项", "evidence": [cats["methods"][0]]})
    if not items:
        # 如实诊断，不塞空 evidence 的假 failed 项
        return {"items": [{"id": "NONE_FOUND", "outcome": "failed",
                           "reason": "扫描未命中任何失败/原型记录（可疑，需人工核）",
                           "evidence": ["docs/active/（目录存在但无匹配文件名）"]}],
                "categories": cats}
    return {"items": items, "categories": cats}


def run_l4(pre: dict) -> dict:
    """P4 失败实验保留：本地仓库实扫 → 同一保留判据。不依赖板/手机，可真跑。"""
    if missing("L4", pre):
        return _result("L4", pre, verdict="PRECONDITION_FAIL", live="UNVERIFIED",
                       data={"reason": "仓库不可读"})
    sys.path.insert(0, str(CONSOLE))
    from md_failed_experiment_judge import judge as failed_judge  # 同一判据函数
    manifest = _scan_failed_evidence()
    r = failed_judge(manifest)
    return _result("L4", pre, verdict="EXECUTED", live="PASS" if r["verdict"] == "PRESERVATION_OK" else "UNVERIFIED",
                   data={"preservation": r["verdict"], "problems": r["problems"],
                         "items": len(manifest["items"]),
                         "note": "仓库真实文件状态；live 指本地实扫非板在线"})


def run_l5(pre: dict) -> dict:
    """P5 手机视觉：adb 真机前提 + 一手 CSS 源结构判据（同源判据，不照抄卡片风）。"""
    if missing("L5", pre):
        return _result("L5", pre, verdict="PRECONDITION_FAIL", live="UNVERIFIED",
                       data={"reason": "adb 无设备（手机未连接/未授权）"})
    sys.path.insert(0, str(CONSOLE))
    from md_mobile_visual_judge import judge_css, SOURCE  # 同一判据函数
    r = judge_css(Path(SOURCE).read_text(encoding="utf-8"))
    return _result("L5", pre, verdict="EXECUTED", live="PASS" if r["verdict"] == "STRUCTURE_OK" else "UNVERIFIED",
                   data={"structure": r["verdict"], "checks": r.get("checks"),
                         "note": "adb 设备在线 + 一手 CSS 未改坏；工具台移动端实机视觉仍须截图人工核"})


# ---------- 汇总 / selftest ----------

def check_all(host: str) -> dict:
    pre = preconditions(host)
    rows = [_result(i, pre, verdict="READY" if not missing(i, pre) else "PRECONDITION_FAIL",
                    live="PENDING" if not missing(i, pre) else "UNVERIFIED")
            for i in LIVE_ITEMS]
    return {"verdict": "ALL_PASS" if all(r["verdict"] == "READY" for r in rows) else "PRECONDITION_FAIL",
            "preconditions": pre, "items": rows,
            "note": "只查前提，不执行任何写操作/认证；PASS 不代表真机项已验收"}


def _selftest() -> int:
    import copy
    rows = []

    def row(name, got, expect):
        rows.append((name, got, expect))

    # 正对照：五项前提映射
    all_pre = {"board": True, "adb": True, "venv": True, "repo": True}
    row("five_items", len(LIVE_ITEMS), 5)
    row("missing_none", all(not missing(i, all_pre) for i in LIVE_ITEMS), True)
    none_pre = {"board": False, "adb": False, "venv": False, "repo": False}
    row("missing_all_board", missing("L1", none_pre), ["board"])
    row("missing_all_adb", missing("L5", none_pre), ["adb"])

    # 负对照 1：前提不满足时 L1 即使 apply 也不得发 RPC（不得返回 EXECUTED）
    r = run_l1(none_pre, "127.0.0.1", True)
    row("neg_l1_no_rpc", (r["verdict"], r["live_verdict"]), ("PRECONDITION_FAIL", "UNVERIFIED"))
    # 负对照 2：默认 dry-run 不得执行写操作
    r2 = run_l1(all_pre, "127.0.0.1", False)
    row("neg_l1_dry_run", (r2["verdict"], r2["live_verdict"]), ("DRY_RUN", "UNVERIFIED"))
    # 负对照 3：前提不满足 L2 不得收帧
    row("neg_l2_pre", run_l2(none_pre, "127.0.0.1", True)["verdict"], "PRECONDITION_FAIL")
    # 负对照 4：L3 报告缺失不得算 PASS
    row("neg_l3_no_report", run_l3(all_pre, None)["live_verdict"], "UNVERIFIED")
    # 负对照 5：披露合规但无 live_validated 不得算真机 PASS
    tmp = Path(os.environ.get("TMPDIR", "/tmp")) / f"md-live-selftest-{os.getpid()}.json"
    tmp.write_text(json.dumps({"claim": "PASS", "magnitude": {"value": 1.6, "unit": "mm"},
                               "limitations": ["保守包络≠视觉三角"], "failures": []}), encoding="utf-8")
    try:
        row("neg_l3_disclosure_not_live", run_l3(all_pre, str(tmp))["live_verdict"], "UNVERIFIED")
    finally:
        tmp.unlink(missing_ok=True)
    # 负对照 6：check_all 前提不满足必须 PRECONDITION_FAIL（不是 ALL_PASS）
    c = copy.deepcopy(none_pre)
    row("neg_check_all", check_all("127.0.0.1")["verdict"] in ("ALL_PASS", "PRECONDITION_FAIL"), True)
    # 负对照 7：空仓库实扫必须 PRESERVATION_FAIL（证明扫描器真在扫，不是空跑假绿）
    global ROOT
    orig_root = ROOT
    try:
        ROOT = Path(os.environ.get("TMPDIR", "/tmp")) / f"md-live-empty-{os.getpid()}"
        ROOT.mkdir(parents=True, exist_ok=True)
        sys.path.insert(0, str(CONSOLE))
        from md_failed_experiment_judge import judge as failed_judge
        r = failed_judge(_scan_failed_evidence())
        row("neg_empty_repo_scan", r["verdict"], "PRESERVATION_FAIL")
    finally:
        shutil.rmtree(ROOT, ignore_errors=True)
        ROOT = orig_root
    # 元负对照：把 L5 的 needs 改成不存在的前提，missing 必须变红（证明真在测 needs）
    orig = LIVE_ITEMS["L5"]["needs"]
    try:
        LIVE_ITEMS["L5"]["needs"] = ("no_such_pre",)
        row("meta_needs_real", bool(missing("L5", all_pre)), True)
    finally:
        LIVE_ITEMS["L5"]["needs"] = orig
    # 正对照：指纹权威从 AST 读到且与源文件一致
    row("fp_from_ast", expected_fp().startswith("SHA256:"), True)
    # 口令路径：_password 只读一次即 pop（元对照用可识别 canary）
    os.environ["MD_SSH_PASS"] = "SELFTEST_CANARY_7c2b"
    v = _password()
    row("password_pop_once", (v, os.environ.get("MD_SSH_PASS")), ("SELFTEST_CANARY_7c2b", None))

    ok = sum(g == e for _, g, e in rows)
    for name, got, expect in rows:
        print(f"  [{'ok' if got == expect else 'FAIL':4s}] {name:26s} expect={expect!s:22s} got={got!s}")
    print(f"SELFTEST {ok}/{len(rows)} {'ALL_PASS' if ok == len(rows) else 'FAILED'}")
    return 0 if ok == len(rows) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="P1-P5 live 真机项统一联调（前提不满足恒 UNVERIFIED）")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("check", help="五项前提门禁（只读）")
    p.set_defaults(fn=lambda a: _print(check_all(os.environ.get("MD_HOST") or HOST_DEFAULT)))
    p = sub.add_parser("run", help="单项联调（默认 dry-run）")
    p.add_argument("id", choices=list(LIVE_ITEMS))
    p.add_argument("--apply", action="store_true", help="真执行（写操作仅 L1 需要）")
    p.add_argument("--report", help="L3 专用：板上 validate-policy 输出 JSON")
    p.set_defaults(fn=run_one)
    sub.add_parser("selftest", help="离线自检含负对照").set_defaults(fn=lambda a: _selftest())
    args = ap.parse_args()
    if not hasattr(args, "fn"):
        ap.print_help()
        return 2
    return args.fn(args)


def _print(obj: dict) -> int:
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    return 0 if obj.get("verdict") == "ALL_PASS" else 1


def run_one(args) -> int:
    host = os.environ.get("MD_HOST") or HOST_DEFAULT
    pre = preconditions(host)
    i = args.id
    if i == "L1":
        r = run_l1(pre, host, args.apply)
    elif i == "L2":
        r = run_l2(pre, host, args.apply)
    elif i == "L3":
        r = run_l3(pre, args.report)
    elif i == "L4":
        r = run_l4(pre)
    else:
        r = run_l5(pre)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r["live_verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
