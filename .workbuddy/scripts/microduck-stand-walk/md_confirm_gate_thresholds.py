#!/usr/bin/env python3
"""control.48 阈值上板只读确认 —— 连板但零写操作、零服务重启。

目的：把此前一直标 UNVERIFIED 的「板上 control.48 是否沿用 control.43 的
home_start 阈值」变成可执行的只读取证。核心洞察（来自 kissqy control.43 一手
源码 robotd/src/home_start.rs:122-163）：

  能靠板载二进制 strings/grep -a 确认的（阈值数字内嵌在 reason 文本里）：
    - 关节误差 5°   -> "关节实际位置尚未到 HOME（允许误差 5°）"
    - 机身倾斜 10°  -> "机身未直立（倾斜超过 10° 或 IMU 无效）"
    - 连续 3 帧     -> "正在确认实际 HOME 和直立姿态（连续 3 帧）"
  不能靠 strings 确认的（纯编译常量，不进文本）：
    - MAX_AGE 80ms（Duration::from_millis(80)）
    - MOUTH_INDEX=9（排除嘴）
    - 短路顺序 / stable 累加算法
  这几项只能标 UNVERIFIED，禁止用 control.43 数值冒充 control.48 已验证。

版本边界：control.48 真源码已可得（kissqy/Microduck-kissqy@0791fcd，
存 .upstream/control48-source-20261202/），其 home_start 阈值 5/10/3/80ms/排除嘴
与 control.43 源码级逐字相同。本工具补的是「板上实际二进制是否就是这份源码、
运行时是否按此执行」——文本命中 + sha256 + deployment-info 三者齐才确认；
仍不替代重校后实测触发 gate。详见 docs/active/microduck-control48真源码核对-阈值同源与verify-imu分支-2026-12-02.md。

口令走 stdin，不进 argv、不落盘；只读 grep -a / sha256sum / deployment-info。

出处：
  robotd/src/home_start.rs:7-10,122-163（阈值常量 + reason 文本，control.43）
  docs/active/microduck-主程序切换fanhao-control48-2026-12-01.md:67,28
    （板载二进制 /opt/robot/fanhao/robotd，deployment-info=replica-imu-verify-control.48）

用法（paramiko 只在项目 .venv-mjlab 里）：
  printf '%s\\n' '<password>' | $PY md_confirm_gate_thresholds.py
  MD_HOST=192.168.50.216 ... （默认即该 IP）
  $PY md_confirm_gate_thresholds.py --selfcheck
  $PY md_confirm_gate_thresholds.py --check-dump <strings-or-grep dump>  # 离线回放
  $PY md_confirm_gate_thresholds.py --check-gate-report <busstatus.ndjson>  # 运行时容差

退出码：0=三项阈值文本+四条 gate 全确认；3=部分/UNVERIFIED；2=NOT_READY；4=SSH/指纹失败。
"""
import json
import math
import os
import sys
import time

import paramiko

from md_preflight_rezero import ANCHOR, fp, run  # 单一权威：主机指纹与只读执行器

HOST = os.environ.get("MD_HOST", "192.168.50.216")
USER = os.environ.get("MD_BOARD_USER", "radxa")
ROBOTD = os.environ.get("MD_ROBOTD", "/opt/robot/fanhao/robotd")

# 板载二进制身份（切换记录：sha256 e5ff7fb4…，7,275,792 B）
EXPECT_SHA256_PREFIX = "e5ff7fb4"
EXPECT_DEPLOY_INFO = "replica-imu-verify-control.48"

# 阈值 reason 文本：数字内嵌 => strings/grep -a 可证（control.43 一手，control.48 待本工具确认）
THRESHOLD_TEXTS = {
    "max_joint_error_5deg": "关节实际位置尚未到 HOME（允许误差 5°）",
    "max_tilt_10deg": "机身未直立（倾斜超过 10° 或 IMU 无效）",
    "stable_samples_3": "正在确认实际 HOME 和直立姿态（连续 3 帧）",
}
# 四条 gate 的报错文本（存在性可证，阈值语义仍以 trigger 实测为准）
GATE_TEXTS = {
    "r17_policy_start": "R17 policy start refused",
    "limits_exclude_home": "limits exclude official home angle",
    "zero_outside_4095": "calculated zero is outside 0..4095",
    "pd_readback_mismatch": "temporary P/D readback mismatch",
}
# 纯编译常量，字符串里没有，必须 UNVERIFIED
COMPILE_ONLY = {
    "max_age_ms": "MAX_AGE=Duration::from_millis(80) — reason 文本不含 80，需实测触发",
    "mouth_excluded": "MOUTH_INDEX=9 — 无文本，需源码对应版本或实测",
    "short_circuit_order": "Conditions 短路顺序 — 无文本，需源码对应版本",
    "stable_accumulate": "stable 累加/清零算法 — 无文本，需源码对应版本",
}

# 2026-12-02 最后一次深挖：control.48 本体把整个 home_start::Report 挂进 busStatus
# 顶层（robotd/src/raw_stream.rs:79-82,116-154；home_start.rs:23-38 Serialize）。
# 两个容差是运行时可序列化字段，不必 grep 二进制就能读板上实际值。
# 注意：80ms / 排除嘴 / 短路顺序仍是编译常量，不能因为本项 CONFIRMED 就翻绿。
RUNTIME_EXPECTED_TOLERANCES = {
    "joint_tolerance_deg": 5.0,
    "tilt_tolerance_deg": 10.0,
}


def judge_threshold_texts(text):
    """在 strings dump 中找三条阈值 reason；每条 CONFIRMED / ABSENT。"""
    if not isinstance(text, str) or not text.strip():
        return {k: "UNVERIFIED" for k in THRESHOLD_TEXTS}
    out = {}
    for k, needle in THRESHOLD_TEXTS.items():
        out[k] = "CONFIRMED" if needle in text else "ABSENT"
    return out


def judge_gate_texts(text):
    """四条 gate 报错文本存在性；无 dump 则 UNVERIFIED。"""
    if not isinstance(text, str) or not text.strip():
        return {k: "UNVERIFIED" for k in GATE_TEXTS}
    out = {}
    for k, needle in GATE_TEXTS.items():
        out[k] = "CONFIRMED" if needle in text else "ABSENT"
    return out


def judge_sha256(text):
    """sha256sum 输出必须以 e5ff7fb4 开头；识别不出 UNVERIFIED。"""
    if not isinstance(text, str):
        return "UNVERIFIED"
    line = text.strip().splitlines()[0] if text.strip() else ""
    parts = line.split()
    if not parts or len(parts[0]) != 64:
        return "UNVERIFIED"
    return "MATCH" if parts[0].lower().startswith(EXPECT_SHA256_PREFIX) else "MISMATCH"


def judge_deploy_info(text):
    """deployment-info 必须含 replica-imu-verify-control.48。"""
    if not isinstance(text, str) or not text.strip():
        return "UNVERIFIED"
    return "MATCH" if EXPECT_DEPLOY_INFO in text else "MISMATCH"


def _gate_reports(entries):
    """从 md_capture_busstatus 的 NDJSON 记录（或裸 busStatus）里抽 home_start_guard。

    只认 status=OK 的回包；字段缺失不猜。返回 [(bus, report), ...]。
    """
    if isinstance(entries, dict):
        entries = [entries]
    if not isinstance(entries, list):
        return []
    out = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if entry.get("status") not in (None, "OK"):
            continue
        bus = entry.get("result") if "result" in entry else entry
        if not isinstance(bus, dict):
            continue
        report = bus.get("home_start_guard")
        if isinstance(report, dict):
            out.append((bus, report))
    return out


def judge_runtime_gate_report(entries):
    """读板上运行时 home_start::Report 的容差字段 —— 比 grep 二进制强一档。

    出处：control.48 本体 robotd/src/home_start.rs:9-12,23-38；raw_stream.rs:79-82。
    判据只覆盖两个 **序列化容差**；ready/reason/stable_samples 只作现场状态记录，
    不能据此宣布五项判据 PASS，也不能替代 80ms/排除嘴的实测触发。
    """
    pairs = _gate_reports(entries)
    out = {
        "source": "robot.busStatus.home_start_guard (runtime report)",
        "samples_with_report": len(pairs),
        "missing_field_samples": False,
        "verdict": "UNVERIFIED",
        "observed_tolerances": [],
        "conflicts": [],
        "gate_ready_samples": 0,
        "last_report": None,
        "last_enable_refusal": None,
        "boundary": "只确认运行时容差 5°/10°；80ms、排除嘴、短路顺序仍 UNVERIFIED",
    }
    if not pairs:
        return out
    missing_field = False
    for bus, report in pairs:
        observed = {}
        for key, want in RUNTIME_EXPECTED_TOLERANCES.items():
            v = report.get(key)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                missing_field = True
                continue
            observed[key] = float(v)
            if abs(float(v) - want) > 1e-6:
                out["conflicts"].append({"key": key, "got": float(v), "want": want})
        if observed:
            out["observed_tolerances"].append(observed)
        if report.get("ready") is True:
            out["gate_ready_samples"] += 1
        state = {k: report.get(k) for k in (
            "ready", "reason", "stable_samples", "max_joint_error_deg", "tilt_deg")}
        state["observed_tolerances"] = observed
        out["last_report"] = state
        refusal = bus.get("last_enable_refusal")
        if isinstance(refusal, str) and refusal:
            out["last_enable_refusal"] = refusal
    out["missing_field_samples"] = missing_field
    if out["conflicts"]:
        out["verdict"] = "CONFLICT"
    elif out["observed_tolerances"] and not missing_field:
        out["verdict"] = "RUNTIME_CONFIRMED"
    return out


def selfcheck():
    checks = []
    good_text = "\n".join(list(THRESHOLD_TEXTS.values()) + list(GATE_TEXTS.values()))
    t = judge_threshold_texts(good_text)
    checks.append(("threshold_all_5_10_3", all(v == "CONFIRMED" for v in t.values())))
    checks.append(("neg_threshold_empty", all(
        v == "UNVERIFIED" for v in judge_threshold_texts("").values())))
    checks.append(("neg_threshold_4deg", judge_threshold_texts(
        "关节实际位置尚未到 HOME（允许误差 4°）")["max_joint_error_5deg"] == "ABSENT"))
    checks.append(("neg_threshold_11deg", judge_threshold_texts(
        "机身未直立（倾斜超过 11°）")["max_tilt_10deg"] == "ABSENT"))
    checks.append(("neg_threshold_2frames", judge_threshold_texts(
        "正在确认实际 HOME 和直立姿态（连续 2 帧）")["stable_samples_3"] == "ABSENT"))
    g = judge_gate_texts(good_text)
    checks.append(("gate_all_four", all(v == "CONFIRMED" for v in g.values())))
    checks.append(("neg_gate_missing_one", judge_gate_texts(
        "R17 policy start refused\nlimits exclude official home angle\n"
        "calculated zero is outside 0..4095")["pd_readback_mismatch"] == "ABSENT"))
    checks.append(("neg_gate_noise", judge_gate_texts(
        "unrelated binary noise")["r17_policy_start"] == "ABSENT"))
    checks.append(("sha_match", judge_sha256(
        "e5ff7fb429fd0dfb762eb4da1bcc5a26b48b6d2dfdae4bb4904213e37e022ed0  robotd") == "MATCH"))
    checks.append(("neg_sha_mismatch", judge_sha256(
        "a" * 64 + "  robotd") == "MISMATCH"))
    checks.append(("neg_sha_garbage", judge_sha256("grep: no such file") == "UNVERIFIED"))
    checks.append(("deploy_match", judge_deploy_info(
        "release=replica-imu-verify-control.48") == "MATCH"))
    checks.append(("neg_deploy_mismatch", judge_deploy_info(
        "release=replica-imu-verify-control.43") == "MISMATCH"))
    checks.append(("neg_deploy_empty", judge_deploy_info("") == "UNVERIFIED"))
    checks.append(("compile_only_unverified", all(
        k in COMPILE_ONLY for k in ("max_age_ms", "mouth_excluded"))))

    def rt(**kw):
        report = {"joint_tolerance_deg": 5.0, "tilt_tolerance_deg": 10.0,
                  "ready": False, "reason": "关节实际位置尚未到 HOME（允许误差 5°）",
                  "stable_samples": 0, "max_joint_error_deg": None, "tilt_deg": None}
        report.update(kw)
        return {"status": "OK", "result": {"home_start_guard": report,
                                           "last_enable_refusal": "固件总线尚未就绪：x"}}

    checks.append(("runtime_gate_tolerances_confirmed",
                   judge_runtime_gate_report([rt()])["verdict"] == "RUNTIME_CONFIRMED"))
    checks.append(("runtime_ready_false_not_overclaimed",
                   judge_runtime_gate_report([rt(ready=False)])
                   ["verdict"] == "RUNTIME_CONFIRMED"))
    checks.append(("runtime_state_recorded",
                   judge_runtime_gate_report([rt(ready=True, stable_samples=3)])
                   ["gate_ready_samples"] == 1))
    checks.append(("runtime_refusal_recorded",
                   "固件总线尚未就绪" in judge_runtime_gate_report([rt()])
                   ["last_enable_refusal"]))
    checks.append(("neg_runtime_joint_4deg",
                   judge_runtime_gate_report([rt(joint_tolerance_deg=4.0)])
                   ["verdict"] == "CONFLICT"))
    checks.append(("neg_runtime_tilt_11deg",
                   judge_runtime_gate_report([rt(tilt_tolerance_deg=11.0)])
                   ["verdict"] == "CONFLICT"))
    checks.append(("neg_runtime_missing_field",
                   judge_runtime_gate_report([{"status": "OK", "result":
                                               {"home_start_guard": {"ready": True}}}])
                   ["verdict"] == "UNVERIFIED"))
    checks.append(("neg_runtime_bad_reply_not_evidence",
                   judge_runtime_gate_report([
                       {"status": "RPC_ERROR", "result": {"home_start_guard": {
                           "joint_tolerance_deg": 4.0, "tilt_tolerance_deg": 11.0}}},
                       rt()])["verdict"] == "RUNTIME_CONFIRMED"))
    checks.append(("neg_runtime_no_report",
                   judge_runtime_gate_report([{"status": "OK", "result": {"mode": "motion"}}])
                   ["verdict"] == "UNVERIFIED"))
    ok = all(p for _, p in checks)
    for name, p in checks:
        print("%-30s %s" % (name, "PASS" if p else "FAIL"))
    print("SELFCHECK %d/%d %s" % (sum(1 for _, p in checks if p), len(checks),
                                  "ALL_PASS" if ok else "FAIL"))
    return 0 if ok else 2


def verdict_of(report):
    """三项阈值 + 四条 gate 全 CONFIRMED 且二进制身份 MATCH => THRESHOLDS_CONFIRMED。"""
    t = report["threshold_texts"]
    g = report["gate_texts"]
    conf = all(v == "CONFIRMED" for v in t.values()) and all(v == "CONFIRMED" for v in g.values())
    ident = report["sha256"] == "MATCH" and report["deploy_info"] == "MATCH"
    if conf and ident and report["hostkey_match"]:
        return "THRESHOLDS_CONFIRMED"
    if any(v == "ABSENT" for v in list(t.values()) + list(g.values())) or \
       report["sha256"] == "MISMATCH" or report["deploy_info"] == "MISMATCH":
        return "MISMATCH"
    return "UNVERIFIED"


def build_report(dump, sha_text, deploy_text, hostkey):
    report = {
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "host": HOST,
        "robotd_path": ROBOTD,
        "hostkey": hostkey,
        "hostkey_match": hostkey == ANCHOR,
        "read_only": True,
        "sha256": judge_sha256(sha_text),
        "deploy_info": judge_deploy_info(deploy_text),
        "threshold_texts": judge_threshold_texts(dump),
        "gate_texts": judge_gate_texts(dump),
        "compile_only_unverified": COMPILE_ONLY,
        "version_boundary": (
            "字符串存在只证明阈值数字内嵌在 control.48 二进制；"
            "运行时是否按此执行仍需重校后实测触发 gate。"),
    }
    report["verdict"] = verdict_of(report)
    report["next_step"] = (
        "三项阈值+四条 gate 已确认；可再用 --check-gate-report <busstatus.ndjson> "
        "读运行时容差；80ms/排除嘴仍 UNVERIFIED，上板重校零位后按执行单触发 gate 实测。"
        if report["verdict"] == "THRESHOLDS_CONFIRMED"
        else "先核对板载二进制版本/指纹或 grep -a dump；不要据此写寄存器。")
    return report


def collect(c):
    """全部只读：grep -a 二进制找文本，sha256sum 取指纹，deployment-info 取版本。"""
    dump_cmd = (
        "for s in '关节实际位置尚未到 HOME（允许误差 5°）' "
        "'机身未直立（倾斜超过 10° 或 IMU 无效）' "
        "'正在确认实际 HOME 和直立姿态（连续 3 帧）' "
        "'R17 policy start refused' 'limits exclude official home angle' "
        "'calculated zero is outside 0..4095' 'temporary P/D readback mismatch'; do "
        "grep -aF \"$s\" %s 2>/dev/null && echo \"FOUND: $s\"; done || true"
    ) % ROBOTD
    _, dump = run(c, dump_cmd, tag="GATE_TEXTS")
    _, sha = run(c, "sha256sum %s 2>&1 || true" % ROBOTD, tag="SHA256")
    _, info = run(c, "%s deployment-info 2>&1 | head -20 || true" % ROBOTD,
                  tag="DEPLOY_INFO")
    return dump, sha, info


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if "--selfcheck" in argv:
        return selfcheck()
    if "--emit-contract" in argv:
        print(json.dumps({"threshold_texts": THRESHOLD_TEXTS, "gate_texts": GATE_TEXTS,
                          "compile_only_unverified": COMPILE_ONLY}, ensure_ascii=False, indent=2))
        return 0
    if "--check-gate-report" in argv:
        i = argv.index("--check-gate-report")
        if i + 1 >= len(argv):
            print("MISSING_GATE_REPORT_PATH")
            return 2
        path = argv[i + 1]
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        try:
            entries = json.loads(text)
        except ValueError:
            entries = []
            for line in text.splitlines():
                if line.strip():
                    entries.append(json.loads(line))
        report = judge_runtime_gate_report(entries)
        report["file"] = path
        report["next_step"] = (
            "运行时容差 5°/10° 已确认；仍须重校零位后实测触发才能确认 80ms/排除嘴。"
            if report["verdict"] == "RUNTIME_CONFIRMED"
            else "字段缺失或冲突：先核对 busStatus 原始回包与板上二进制版本，不要据此写寄存器。")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return {"RUNTIME_CONFIRMED": 0, "CONFLICT": 2, "UNVERIFIED": 3}[report["verdict"]]

    if "--check-dump" in argv:
        i = argv.index("--check-dump")
        if i + 1 >= len(argv):
            print("MISSING_DUMP_PATH")
            return 2
        with open(argv[i + 1], encoding="utf-8", errors="replace") as f:
            dump = f.read()
        report = build_report(dump, "", "", ANCHOR)
        report["hostkey"] = "OFFLINE_REPLAY"
        report["hostkey_match"] = True
        report["sha256"] = judge_sha256(dump) if "  robotd" in dump else "UNVERIFIED"
        report["deploy_info"] = judge_deploy_info(dump) if EXPECT_DEPLOY_INFO in dump else "UNVERIFIED"
        report["verdict"] = verdict_of(report)
        # verdict 变了，next_step 必须跟着重算，否则全命中仍提示"先核对"误导现场
        report["next_step"] = (
            "离线回放：三项阈值+四条 gate 文本命中；可用 --check-gate-report 从 busStatus "
            "回包读运行时容差，但仍需上板实测触发确认 80ms/排除嘴。"
            if report["verdict"] == "THRESHOLDS_CONFIRMED"
            else "离线回放未全命中；检查 dump 是否含完整 sha256sum / deployment-info / grep 输出。")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return {"THRESHOLDS_CONFIRMED": 0, "MISMATCH": 2, "UNVERIFIED": 3}[report["verdict"]]

    pw = sys.stdin.readline().rstrip("\r\n")
    if not pw:
        print("NO_CREDENTIAL")
        return 2
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        c.connect(HOST, username=USER, password=pw, look_for_keys=False,
                  allow_agent=False, timeout=12, banner_timeout=12, auth_timeout=12)
    except Exception as e:
        print("SSH_CONNECT_FAIL %s: %s" % (type(e).__name__, str(e)[:200]))
        return 4
    try:
        actual = fp(c.get_transport().get_remote_server_key())
        if actual != ANCHOR:
            print("HOSTKEY_MISMATCH %s" % actual)
            return 4
        dump, sha, info = collect(c)
        report = build_report(dump, sha, info, actual)
        print("\n===== CONTROL48_THRESHOLD_REPORT =====", flush=True)
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
        print("READ_ONLY_CHECK_DONE; no register written, no service restarted", flush=True)
        return {"THRESHOLDS_CONFIRMED": 0, "MISMATCH": 2, "UNVERIFIED": 3}[report["verdict"]]
    finally:
        c.close()


if __name__ == "__main__":
    sys.exit(main())
