#!/usr/bin/env python3
"""板子上线一键编排：前置发现 -> 只读抓帧 -> 五项判据 -> ToF 触点 -> (可选)拆盖探针+测距标定/WebRTC。

设计边界（红线，违反即等同历史假绿）：
  1) 本工具**不写任何寄存器、不重烧、不改配置、不启停服务**。只调用既有只读工具。
  2) 口令只从 stdin 读一次，只经 subprocess stdin 传给各 runner；绝不进 argv、
     证据文件、summary、stdout 日志。selftest 用假 runner，零口令零网络。
  3) 每一阶段的 verdict 从 runner 输出里**解析 JSON**，不看 rc 猜结论：
     历史证据 md_tof_calib rc=0 但 verdict=UNVERIFIED、md_verify_five rc=3 但
     报告本身有效。rc 只作为传输层失败信号。
  4) 未跑的阶段写 SKIP + 原因，绝不写 PASS；真机项缺证据写 UNVERIFIED，
     最终 SUMMARY 只能给 COLLECTED / NOT_SHIPPABLE，不升格为 ship PASS。
  5) 候选主机默认含当前已知 192.168.1.102 与历史地址；SSH 指纹锚唯一可信。
  6) 给 --true-mm 时先跑 10 帧拆盖探针；UNVERIFIED/too_few_valid_zones:0
     视为出厂 liner 未拆或窗口被挡，硬停且不进正式标定（与 --stop-on-fail 无关）。

用法：
  printf '<口令>\\n' | PY md_onboard_runbook.py --out E:/tmp/md-onboard-20261203
  PY md_onboard_runbook.py --dry-run                       # 只列计划，不连板不读口令
  PY md_onboard_runbook.py --selfcheck                     # 离线自检 + 负对照
  printf '<口令>\\n' | PY md_onboard_runbook.py --true-mm 400 --out <dir>

退出码：0=全部阶段按预期收集（COLLECTED，非 ship PASS）；
        3=至少一阶段 NOT COLLECTED（失败/UNVERIFIED）；
        4=前置发现或认证失败（未跑任何真机阶段）；
        2=自检失败 / 参数错。
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOF_HERE = os.path.normpath(os.path.join(HERE, "..", "microduck-tof-wire"))
PY = sys.executable

DEFAULT_HOSTS = "192.168.1.102,192.168.50.216,192.168.0.11,microduck.local"
ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"

# 阶段期望：verdict 属于 ok 集合 = OK；明确 UNVERIFIED/FAIL = NOT_COLLECTED；
# 其余不可解析值 = UNPARSEABLE（按 NOT_COLLECTED 处理）。
STAGES = ("discover", "preflight", "frames12", "five12", "busstatus",
          "tof_touch", "tof_cover_probe", "tof_calib", "webrtc")
OK_VERDICTS = {
    "discover": {"FOUND_AUTHENTIC"},
    "preflight": {"EXPECTED_REZERO_NEEDED", "NO_SAMPLE_FINGERPRINT"},
    "frames12": {"CAPTURED"},
    "five12": {"PASS", "FAIL", "UNVERIFIED"},  # 有效判据报告即"已收集"，PASS 另算
    "busstatus": {"CAPTURED"},
    "tof_touch": {"FULL_PASS"},
    # 10 帧拆盖探针：PASS/FAIL 都说明传感器真有有效测距（FAIL 只是真值未摆）；
    # UNVERIFIED/too_few_valid_zones:0 = 出厂 liner 未拆或窗口被挡，必须硬停。
    "tof_cover_probe": {"PASS", "FAIL"},
    "tof_calib": {"PASS", "UNVERIFIED"},
    "webrtc": {"LOCAL_FAKE_ONLY"},
}
SKIP_REASON = {
    "tof_cover_probe": "未给 --true-mm 则不跑 ToF 测距探针",
    "tof_calib": "需用户清遮挡+摆白靶200/400/700mm；未给 --true-mm 则只标 SKIP",
    "webrtc": "板上固件版本未知且真机信令未连通；本工具不宣称 INTEROP_PASS",
}


# ----------------------------- verdict 解析 -----------------------------
def extract_last_json(text):
    """从混排文本里取最后一个可解析的顶层 JSON 对象（dict）。

    历史踩坑：runner 先打印 CONNECT/FINGERPRINT 等日志，再打印 === VERDICT ===
    和 JSON；正则必须容忍跨行与嵌套括号，不能用 r'\\{.*\\}' 单行匹配。
    """
    if not isinstance(text, str):
        return None
    # 从右往左做括号配对，天然跳过内层 {}，取最右边的顶层对象。
    # 历史 bug：从左往右对每个 '{' 都扫一遍，found[-1] 会取到嵌套的内层
    # {"b":1}（例：{"a":{"b":1},"verdict":"FULL_PASS"} 被解析成无 verdict）。
    stack = []
    pairs = []
    in_str = False
    esc = False
    for i in range(len(text) - 1, -1, -1):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "}":
            stack.append(i)
        elif ch == "{":
            if stack:
                end = stack.pop()
                if not stack:
                    pairs.append((i, end))
    for start, end in pairs:
        try:
            obj = json.loads(text[start:end + 1])
            if isinstance(obj, dict):
                return obj
        except (ValueError, TypeError):
            continue
    return None


def verdict_of(text, stage=None):
    """从 runner 输出提取 verdict；找不到 None（绝不猜 PASS）。"""
    obj = extract_last_json(text)
    if not isinstance(obj, dict):
        return None
    v = obj.get("verdict")
    return v if isinstance(v, str) else None


# ----------------------------- runner 适配 -----------------------------
def run_proc(argv, password=None, timeout=300):
    """统一 subprocess；口令只经 stdin，绝不进进程参数/日志。"""
    try:
        p = subprocess.run(argv, input=(password + "\n") if password else None,
                           capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as exc:
        return 124, "TIMEOUT %s" % type(exc).__name__
    except OSError as exc:
        return 127, "SPAWN_FAIL %s: %s" % (type(exc).__name__, str(exc)[:160])


def stage_specs(out_dir, hosts, frames_seconds, bus_samples, true_mm, rounds):
    """返回 [(name, argv, needs_pw, extra_env)]；自检可整体替换掉执行器。"""
    j = lambda n: os.path.join(out_dir, n)
    specs = [
        ("discover", [PY, os.path.join(HERE, "md_board_discover.py"),
                      "--hosts", hosts], False, {}),
        ("preflight", [PY, os.path.join(HERE, "md_preflight_rezero.py")], True, {}),
        ("frames12", [PY, os.path.join(HERE, "md_capture_frames.py"),
                      "--seconds", str(frames_seconds), "--out", j("frames-12s.ndjson")],
         True, {}),
        ("five12", [PY, os.path.join(HERE, "md_verify_five.py"),
                    j("frames-12s.ndjson"), "--out", j("five-12s.json"),
                    "--diagnose"], False, {}),
        ("busstatus", [PY, os.path.join(HERE, "md_capture_busstatus.py"),
                       "--samples", str(bus_samples), "--out", j("busstatus.ndjson")],
         True, {}),
        ("tof_touch", [PY, os.path.join(TOF_HERE, "md_tof_touch.py"),
                       "--rounds", str(rounds)], True, {}),
        ("tof_cover_probe", [PY, os.path.join(TOF_HERE, "md_tof_calib.py"),
                             "--true-mm", str(true_mm), "--target", "white",
                             "--ambient", "dark", "--frames", "10",
                             "--points", j("cover-probe.json")] if true_mm else None,
         True, {}),
        ("tof_calib", [PY, os.path.join(TOF_HERE, "md_tof_calib.py"),
                       "--true-mm", str(true_mm), "--target", "white",
                       "--ambient", "dark", "--frames", "30"] if true_mm else None,
         True, {}),
        ("webrtc", None, False, {}),  # 真机对拍当前无可用 runner，固定 SKIP
    ]
    return specs


def normalize_preflight(rc, text):
    """md_preflight_rezero 输出是文本不是 JSON；命中已知根因即视为已收集。"""
    if rc == 3 and "EXPECTED_SAMPLE_CALIB" in text:
        return "EXPECTED_REZERO_NEEDED"
    if "NO_SAMPLE_FINGERPRINT" in text:
        return "NO_SAMPLE_FINGERPRINT"
    if "VOLTAGE_GATE" in text and "PRECONDITION_FAIL" in text:
        return "PRECONDITION_FAIL"
    return verdict_of(text)


def normalize_frames(rc, text, out_path):
    """抓帧工具 JSON verdict=CAPTURED；额外用文件存在+行数做正对照。"""
    v = verdict_of(text)
    if v != "CAPTURED" or not os.path.exists(out_path):
        return v
    try:
        with open(out_path, "r", encoding="utf-8") as fh:
            n = sum(1 for line in fh if line.strip().startswith("{"))
        return "CAPTURED" if n >= 3 else "TOO_FEW_FRAMES"
    except OSError:
        return "UNREADABLE"


# ----------------------------- 编排主流程 -----------------------------
def execute(specs, out_dir, password, runner, stop_on_fail):
    """runner(argv, needs_pw, env) -> (rc, text, password_used)。

    依赖注入使 selftest 能用假 runner 真跑整个状态机，包括负对照。
    """
    results = {}
    stopped = False
    for name, argv, needs_pw, extra_env in specs:
        if argv is None:
            results[name] = {"verdict": "SKIP", "reason": SKIP_REASON.get(name, "无 runner"),
                              "rc": None, "collected": False}
            continue
        rc, text, used = runner(argv, needs_pw, extra_env)
        stage_out = os.path.join(out_dir, name + ".log")
        with open(stage_out, "w", encoding="utf-8") as fh:
            fh.write(text)
        if name == "preflight":
            v = normalize_preflight(rc, text)
        elif name == "frames12":
            v = normalize_frames(rc, text, os.path.join(out_dir, "frames-12s.ndjson"))
        else:
            v = verdict_of(text)
        if v is None:
            v = "UNPARSEABLE" if rc == 0 else "TRANSPORT_FAIL"
        collected = v in OK_VERDICTS.get(name, set())
        rec = {"verdict": v, "rc": rc, "collected": collected,
               "log": stage_out, "argv": [os.path.basename(a) for a in argv],
               "password_fed": bool(used),
               "five_pass": None}
        if name == "five12":
            obj = extract_last_json(text)
            rec["five_pass"] = bool(obj and obj.get("verdict") == "PASS")
            rec["strict_verdict"] = obj.get("strict_verdict") if obj else None
        results[name] = rec
        # 硬门禁：拆盖探针没收集到有效测距时不进正式标定，哪怕调用方没开
        # --stop-on-fail。出厂 liner 未拆会报 UNVERIFIED/too_few_valid_zones:0，
        # 此时采 30 帧只会得到废点，必须阻断。
        if name == "tof_cover_probe" and not collected:
            stopped = True
            rec["stopped_here"] = True
            rec["blocked_reason"] = "BLOCKED_BY_COVER_OR_NO_TARGET"
            break
        if not collected and stop_on_fail:
            stopped = True
            results[name]["stopped_here"] = True
            break
    return results, stopped


def summarize(results, stopped, out_dir, password_seen):
    ran = {k: v for k, v in results.items() if v["verdict"] != "SKIP"}
    bad = [k for k, v in ran.items() if not v["collected"]]
    five = results.get("five12", {})
    summary = {
        "tool": "md_onboard_runbook",
        "generated_at": time.strftime("%F %T"),
        "out_dir": os.path.abspath(out_dir),
        "stages": results,
        "ran_stages": sorted(ran),
        "skipped_stages": sorted(k for k, v in results.items() if v["verdict"] == "SKIP"),
        "not_collected": bad,
        "stopped_early": stopped,
        "five_pass": five.get("five_pass"),
        "overall": ("COLLECTED" if not bad and not stopped else "NOT_COLLECTED"),
        "ship_verdict": "NOT_SHIPPABLE",
        "note": ("本汇总只表示工具链阶段已按预期收集证据；不代表站立/走路/ToF 标定/"
                 "WebRTC 真机互操作 PASS。五项判据见 five12.five_pass。"),
        "credential_in_artifacts": False,
    }
    if password_seen:
        # 真口令若出现在任一落盘文本里，这是必须阻断的严重 bug（负对照会测）。
        for path in _artifact_files(out_dir):
            try:
                if password_seen in open(path, "r", encoding="utf-8").read():
                    summary["credential_in_artifacts"] = True
                    summary["overall"] = "CREDENTIAL_LEAK"
            except OSError:
                pass
    return summary


def _artifact_files(out_dir):
    if not os.path.isdir(out_dir):
        return []
    return [os.path.join(out_dir, f) for f in os.listdir(out_dir)
            if os.path.isfile(os.path.join(out_dir, f))]


# ----------------------------- 离线自检 -----------------------------
def selftest():
    checks = []
    tmp = os.path.join(os.environ.get("TEMP", "/tmp"), "md-onboard-selftest")
    os.makedirs(tmp, exist_ok=True)
    fake_pw = "SENTINEL_DO_NOT_LEAK"

    def good_runner(argv, needs_pw, env):
        name = os.path.basename(argv[1]) if len(argv) > 1 else argv[0]
        table = {
            "md_board_discover.py": (0, '{"verdict":"FOUND_AUTHENTIC"}'),
            "md_preflight_rezero.py": (3, "EXPECTED_SAMPLE_CALIB -> NEED_REZERO"),
            "md_capture_frames.py": (0, '{"verdict":"CAPTURED","frames":120}'),
            "md_verify_five.py": (3, '{"verdict":"FAIL","strict_verdict":"FAIL"}'),
            "md_capture_busstatus.py": (0, '{"verdict":"CAPTURED"}'),
            "md_tof_touch.py": (0, '{"verdict":"FULL_PASS"}'),
            "md_tof_calib.py": (0, '{"verdict":"UNVERIFIED"}'),
        }
        rc, text = table.get(name, (1, '{"verdict":"NO_RUNNER"}'))
        # 拆盖探针必须给出"传感器有有效测距"的 FAIL（真值未摆），否则会
        # 被新版硬门禁挡住，正对照永远走不通。
        if name == "md_tof_calib.py" and "--frames" in argv:
            frames = argv[argv.index("--frames") + 1]
            if str(frames) == "10":
                rc, text = 0, '{"verdict":"FAIL","samples":80}'
        # 假 runner 也要真落帧文件，否则 normalize_frames 必然 UNREADABLE，
        # 会让"全绿路径"永远不可达（自检必须能把正对照走通）。
        if name == "md_capture_frames.py" and "--out" in argv:
            with open(argv[argv.index("--out") + 1], "w", encoding="utf-8") as fh:
                fh.write('{"state":{"safety":{}}}\n' * 5)
        return rc, text, needs_pw

    specs = stage_specs(tmp, "192.168.1.102", 12, 20, 400, 8)
    results, stopped = execute(specs, tmp, fake_pw, good_runner, False)
    s = summarize(results, stopped, tmp, fake_pw)
    checks.append(("all_stages_collected", s["overall"] == "COLLECTED" and not s["not_collected"]))
    checks.append(("webrtc_always_skip", results["webrtc"]["verdict"] == "SKIP"))
    checks.append(("five_fail_not_pass", s["five_pass"] is False))
    checks.append(("ship_never_promoted", s["ship_verdict"] == "NOT_SHIPPABLE"))
    checks.append(("no_credential_leak", s["credential_in_artifacts"] is False))

    # 负对照 1：ToF verdict 改坏 -> overall 必 NOT_COLLECTED
    def bad_tof(argv, needs_pw, env):
        rc, text, used = good_runner(argv, needs_pw, env)
        if os.path.basename(argv[1]) if len(argv) > 1 else argv[0] == "md_tof_touch.py":
            return rc, '{"verdict":"FAIL"}', used
        return rc, text, used

    r2, st2 = execute(specs, tmp, fake_pw, bad_tof, False)
    s2 = summarize(r2, st2, tmp, fake_pw)
    checks.append(("neg_bad_tof_turns_red", s2["overall"] == "NOT_COLLECTED"
                   and "tof_touch" in s2["not_collected"]))

    # 负对照 1b：带出厂 liner 时探针 UNVERIFIED -> 硬停，绝不跑正式标定
    probe_calls = []

    def blocked_probe(argv, needs_pw, env):
        nm = os.path.basename(argv[1]) if len(argv) > 1 else argv[0]
        probe_calls.append(nm)
        rc, text, used = good_runner(argv, needs_pw, env)
        if nm == "md_tof_calib.py" and "--frames" in argv \
                and str(argv[argv.index("--frames") + 1]) == "10":
            return 0, '{"verdict":"UNVERIFIED","samples":0}', used
        return rc, text, used

    r2b, st2b = execute(specs, tmp, fake_pw, blocked_probe, False)
    s2b = summarize(r2b, st2b, tmp, fake_pw)
    checks.append(("neg_cover_probe_blocks_calib",
                   st2b is True
                   and r2b["tof_cover_probe"].get("blocked_reason") == "BLOCKED_BY_COVER_OR_NO_TARGET"
                   and probe_calls.count("md_tof_calib.py") == 1  # 只有探针，没有正式标定
                   and s2b["overall"] == "NOT_COLLECTED"))

    # 负对照 2：不可解析输出不得猜 PASS
    def unparseable(argv, needs_pw, env):
        return 0, "NO_JSON_HERE", needs_pw

    r3, _ = execute(specs, tmp, fake_pw, unparseable, False)
    checks.append(("neg_unparseable_not_pass",
                   all(v["verdict"] in ("UNPARSEABLE", "SKIP")
                       for v in r3.values())))

    # 负对照 3：stop_on_fail 真停（后续阶段不执行）
    calls = []

    def counting_bad(argv, needs_pw, env):
        calls.append(os.path.basename(argv[1]) if len(argv) > 1 else argv[0])
        return 1, '{"verdict":"TRANSPORT_FAIL"}', needs_pw

    r4, st4 = execute(specs, tmp, fake_pw, counting_bad, True)
    checks.append(("neg_stop_on_fail", st4 and len(calls) == 1
                   and r4["discover"]["stopped_here"] is True))

    # 负对照 4：口令真写进证据目录后，summarize 必须把 overall 压成 CREDENTIAL_LEAK
    leak_probe = os.path.join(tmp, "discover.log")
    with open(leak_probe, "w", encoding="utf-8") as fh:
        fh.write("password=" + fake_pw + "\n")
    leak_summary = summarize(results, stopped, tmp, fake_pw)
    checks.append(("neg_credential_leak_detected",
                   leak_summary["credential_in_artifacts"] is True
                   and leak_summary["overall"] == "CREDENTIAL_LEAK"))
    with open(leak_probe, "w", encoding="utf-8") as fh:
        fh.write("CONNECT ok\n")

    # 真口令不进入任何自检落盘（good_runner 的 password_fed 标记不算内容）
    checks.append(("pw_fed_only_when_needed",
                   results["discover"]["password_fed"] is False
                   and results["preflight"]["password_fed"] is True))

    # 解析正对照：嵌套 JSON + 混排日志
    mixed = 'CONNECT ok\n=== VERDICT ===\n{"a":{"b":1},"verdict":"FULL_PASS"}\n'
    checks.append(("extract_nested_json", verdict_of(mixed) == "FULL_PASS"))
    checks.append(("extract_none_no_false_pass", verdict_of("no json") is None))

    ok = True
    for name, passed in checks:
        print("%-38s %s" % (name, "PASS" if passed else "FAIL"))
        ok = ok and passed
    print("SELFTEST %d/%d %s" % (sum(1 for _, p in checks if p), len(checks),
                                "ALL_PASS" if ok else "FAIL"))
    return 0 if ok else 2


# ----------------------------- CLI -----------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="板子上线一键只读编排（失败不升格为 ship PASS）")
    ap.add_argument("--out", default=None, help="证据目录（默认 E:/tmp/md-onboard-<时间戳>）")
    ap.add_argument("--hosts", default=DEFAULT_HOSTS)
    ap.add_argument("--seconds", type=int, default=12, help="五项抓帧秒数")
    ap.add_argument("--bus-samples", type=int, default=20)
    ap.add_argument("--rounds", type=int, default=8)
    ap.add_argument("--true-mm", type=float, default=None, help="给值才跑 ToF 测距标定")
    ap.add_argument("--stop-on-fail", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="只列计划，不连板不读口令")
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args(argv)
    if a.selfcheck:
        return selftest()

    out_dir = a.out or os.path.join("E:/tmp", "md-onboard-" + time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(out_dir, exist_ok=True)
    specs = stage_specs(out_dir, a.hosts, a.seconds, a.bus_samples, a.true_mm, a.rounds)

    if a.dry_run:
        for name, cmd, needs_pw, _ in specs:
            print("%-12s %s" % (name, " ".join(cmd) if cmd else "SKIP: " + SKIP_REASON.get(name, "")))
        print("DRY_RUN_NO_CREDENTIAL_READ")
        return 0

    password = sys.stdin.readline().rstrip("\r\n")
    if not password:
        print("NO_CREDENTIAL", file=sys.stderr)
        return 2

    def real_runner(cmd, needs_pw, env):
        child_env = dict(os.environ)
        child_env.update(env)
        old = os.environ.get("MD_HOST")
        os.environ["MD_HOST"] = a.hosts.split(",")[0].strip()
        try:
            rc, text = run_proc(cmd, password if needs_pw else None)
        finally:
            if old is None:
                os.environ.pop("MD_HOST", None)
            else:
                os.environ["MD_HOST"] = old
        return rc, text, needs_pw

    results, stopped = execute(specs, out_dir, password, real_runner, a.stop_on_fail)
    summary = summarize(results, stopped, out_dir, password)
    path = os.path.join(out_dir, "runbook-summary.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    password = ""
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("SUMMARY", path, file=sys.stderr)
    if summary["overall"] != "COLLECTED":
        return 3
    if stopped and results.get("discover", {}).get("rc") in (4, 5):
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
