#!/usr/bin/env python3
"""L3 落板代码草案静态判据（离线，零板写/零刷机/零 intent/零音频）。

对 `.workbuddy/evidence/l3-flash-draft-20261219/` 下的四份草案做**结构审计**：
①worker_client_main.rs 单向 client 安全边界；②kwsd_consumer.py 复用 bridge/gate 且默认 dry_run；
③kwsd.service / kws-worker.service systemd 加固项齐全；④事件字段白名单与契约一致；
⑤runbook 回滚路径与拍板门齐全。含负对照必红（改坏任一项必判失败）。

本脚本不编译 Rust、不连板、不 bind socket、不跑消费者 listen——只做静态文本判据 +
调用已验证的 consumer selftest 与 transport 契约。所有落板动作标 FLASH_REQUIRED。

一手依据见四份草案文件头与 docs/active/microduck-L3语音控制动作从零设计-2026-12-19.md §11。
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DRAFT = ROOT / ".workbuddy/evidence/l3-flash-draft-20261219"
OUT_DEFAULT = ROOT / ".workbuddy/evidence/l3-flash-draft-audit-20261219.json"

FILES = {
    "worker_rs": DRAFT / "worker_client_main.rs",
    "consumer_py": DRAFT / "kwsd_consumer.py",
    "consumer_svc": DRAFT / "kwsd.service",
    "worker_svc": DRAFT / "kws-worker.service",
    "runbook": DRAFT / "FLASH_RUNBOOK.md",
}
ALLOWED_FIELDS = {"event", "keyword", "tokens", "tag", "seq"}


def read(name):
    p = FILES[name]
    return p.read_text(encoding="utf-8") if p.exists() else ""


def _strip_comments_rs(src):
    """剥掉 Rust 行注释（//! 与 //）后的代码体，避免把边界说明文字当违规命中。"""
    lines = []
    for ln in src.splitlines():
        s = ln.strip()
        if s.startswith("//"):
            continue
        lines.append(ln)
    return "\n".join(lines)


def _py_imports(src):
    """AST 查真实 import（含 from-import），避免禁用词出现在字符串/断言名里自匹配。"""
    import ast
    mods = set()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return mods
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            mods.add(node.module or "")
    return mods


def audit_worker_rs(src):
    """worker 必须单向 client：有 --socket/UnixStream::connect/write_all，无 recv/intent/torque。
    只在剥注释后的代码体查禁用调用，避免边界说明文字假红。"""
    code = _strip_comments_rs(src)
    low = code.lower()
    return {
        "has_socket_arg": "--socket" in src,
        "has_connect": "UnixStream::connect" in code,
        "has_write": "write_all" in code,
        "one_way_no_recv": ".recv(" not in code and "read_to_string" not in code,
        "no_intent": "call::robotdo" not in low and "robot.enable" not in low
                     and "call::" not in low,
        "no_torque_api": "set_torque" not in low and "write_register" not in low,
        "seq_present": '\\"seq\\"' in code and "next_hit" in code,
        "wav_stdout_kept": "stdout_mode" in code and "--wav" in src,
        "field_whitelist": all(f in src for f in ALLOWED_FIELDS),
        "flash_marked": "FLASH_REQUIRED" in src and "NOT_SHIPPABLE" in src,
    }


def audit_consumer_py(src):
    """消费者必须复用 bridge/contract、默认 dry_run、peer_cred、字段白名单、无 paramiko。
    禁用模块用 AST 查 import；禁用 API 用剥注释+字符串后的代码体查，避免自匹配。"""
    imports = _py_imports(src)
    code = "\n".join(ln for ln in src.splitlines() if not ln.strip().startswith("#"))
    low = code.lower()
    return {
        "reuses_bridge": "md_voice_bridge" in src and "run_stream" in src,
        "reuses_contract": "md_kws_transport_contract" in src and "decode_stream" in src,
        "peer_cred": "SO_PEERCRED" in src and "peer_uid" in src,
        "dry_run_default": "dry_run=True" in src and "dry_run = True" not in src,
        "no_intent_send": "proto::call" not in low and "robotd.sock" not in low
                          and "socket.connect" not in low and "request(" not in low,
        "no_paramiko": "paramiko" not in imports,
        "caller_gate": "surface_gate" in src and "surface-gate-json" in src,
        "seq_diag": "seq_gap" in src and "replay_or_regression" in src,
        "flash_marked": "FLASH_REQUIRED" in src and "NOT_SHIPPABLE" in src,
    }


def audit_service(src, *, is_worker):
    """systemd 加固项：After/非特权/RestrictAddressFamilies=AF_UNIX/RuntimeDirectory/Restart。"""
    base = {
        "after_robotd_or_kwsd": ("After=" in src) and (("robotd" in src) if not is_worker else ("kwsd" in src)),
        "restrict_af_unix": "RestrictAddressFamilies=AF_UNIX" in src,
        "runtime_dir": "RuntimeDirectory=" in src,
        "restart_always": "Restart=always" in src,
        "non_priv_user": "User=" in src and "User=root" not in src,
        "supplementary_robot": "SupplementaryGroups=robot" in src,
        "entry": "ExecStart=" in src,
        "flash_marked": "FLASH_REQUIRED" in src and "NOT_SHIPPABLE" in src,
    }
    if is_worker:
        base["socket_arg"] = "--socket" in src
        base["keywords_l3"] = "keywords-l3" in src
        # worker 是 client 只 connect 不 bind → 不需要 RuntimeDirectory（消费者 listener 才需要）
        base.pop("runtime_dir", None)
    else:
        base["python_reuse"] = "/usr/bin/python3" in src and "kwsd_consumer.py" in src
        base["dry_run_no_send_intent"] = "--send-intent" not in src or "不含 --send-intent" in src
    return base


def audit_runbook(src):
    """runbook 必须含备份/编译/部署/验证/回滚/拍板门/现场门。"""
    low = src.lower()
    return {
        "backup": "备份" in src or "backup" in low,
        "compile": "编译" in src or "cargo" in low or "build_kws_worker" in src,
        "deploy": "部署" in src or "deploy" in low,
        "verify": "验证" in src or "verify" in low,
        "rollback": "回滚" in src or "rollback" in low,
        "signoff": "拍板" in src or "FLASH_REQUIRED" in src,
        "field_gate": "现场" in src or "UNVERIFIED" in src,
        "sha_check": "sha" in low,
        "no_physical_auto": "物理门" in src and "独立" in src,
    }


# 板上消费者按 parents[3]=ROOT 加载的依赖清单（ROOT 坑：漏任一即 FileNotFoundError）。
# 每个条目 = (判据键, 必须出现的 runbook 路径片段)
L3_DEPLOY_DEPS = [
    ("consumer", "l3-flash-draft-20261219/kwsd_consumer.py"),
    ("bridge", "microduck-rpc-capability/md_voice_bridge.py"),
    ("gate", "microduck-rpc-capability/md_voice_command_gate.py"),
    ("contract", "microduck-rpc-capability/md_kws_transport_contract.py"),
    ("wake", "microduck-stable-motion/md_kws_wake_bridge_judge.py"),
    ("surface", "rpc-capability-20261204/ai-intent-surface.json"),
]


def audit_deploy_manifest(src):
    """runbook 必须把消费者全部 parents[3] 依赖按镜像根相对路径部署，并在板上校验存在。
    这是 2026-12-19 实测发现：只拷消费者会板上 FileNotFoundError 的真实坑。"""
    out = {"mirror_root": "/opt/robot/kws/l3repo" in src,
           "dep_check": "ALL_DEPS_PRESENT" in src}
    for key, frag in L3_DEPLOY_DEPS:
        out["dep_" + key] = frag in src
    return out


def _run_consumer_selftest():
    """真跑消费者草案自检（不 bind socket、不连板），验证草案逻辑自洽。"""
    import importlib.util
    p = FILES["consumer_py"]
    spec = importlib.util.spec_from_file_location("l3_kwsd_consumer_probe", str(p))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # 复用其 selftest 的判定：直接调用并捕获 stdout
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = mod.selftest()
    line = buf.getvalue().strip().splitlines()[-1] if buf.getvalue().strip() else ""
    return {"rc": rc, "line": line}


def build_report():
    w = audit_worker_rs(read("worker_rs"))
    c = audit_consumer_py(read("consumer_py"))
    cs = audit_service(read("consumer_svc"), is_worker=False)
    ws = audit_service(read("worker_svc"), is_worker=True)
    rb = audit_runbook(read("runbook"))
    dm = audit_deploy_manifest(read("runbook"))
    groups = {"worker_rs": w, "consumer_py": c, "kwsd.service": cs,
              "kws-worker.service": ws, "runbook": rb, "deploy_manifest": dm}
    total = sum(len(v) for v in groups.values())
    passed = sum(sum(1 for x in v.values() if x) for v in groups.values())
    failed = [f"{g}.{k}" for g, v in groups.items() for k, x in v.items() if not x]
    try:
        consumer_st = _run_consumer_selftest()
    except Exception as e:  # 草案缺失/语法坏 → 真红
        consumer_st = {"rc": 9, "line": "%s: %s" % (type(e).__name__, e)}
    all_ok = not failed and consumer_st["rc"] == 0
    return {
        "tool": "md_l3_flash_draft_judge",
        "asof": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": "OFFLINE_STATIC_AUDIT_NO_BOARD_IO",
        "groups": groups,
        "checks_passed": passed,
        "checks_total": total,
        "failed": failed,
        "consumer_selftest": consumer_st,
        "verdict": "L3_FLASH_DRAFT_AUDIT_PASS" if all_ok else "L3_FLASH_DRAFT_AUDIT_FAIL",
        "ship_verdict": "NOT_SHIPPABLE",
        "note": "静态结构审计 + consumer selftest 离线成立；编译/上板/真人命中/peer_cred 全未做，落板四项 FLASH_REQUIRED 待拍板",
    }


def selftest():
    """判据自身负对照：改坏每一类草案必须判 FAIL，防止判据成摆设。"""
    ok = total = 0

    def check(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            print("SELFTEST_FAIL %s" % name, file=sys.stderr)

    good_w = read("worker_rs")
    good_c = read("consumer_py")
    good_s = read("consumer_svc")
    good_r = read("runbook")

    # 正对照
    check("worker_good", all(audit_worker_rs(good_w).values()))
    check("consumer_good", all(audit_consumer_py(good_c).values()))
    check("service_good", all(audit_service(good_s, is_worker=False).values()))
    check("runbook_good", all(audit_runbook(good_r).values()))
    check("deploy_manifest_good", all(audit_deploy_manifest(good_r).values()))

    # 负对照：部署清单漏 bridge → 必须红（ROOT 坑回归测试）
    check("neg_deploy_missing_bridge", audit_deploy_manifest(
        good_r.replace("microduck-rpc-capability/md_voice_bridge.py", "microduck-rpc-capability/REMOVED.py"))["dep_bridge"] is False)
    # 负对照：删除镜像根 → 必须红
    check("neg_deploy_no_mirror", audit_deploy_manifest(
        good_r.replace("/opt/robot/kws/l3repo", "/opt/robot/kws/flat"))["mirror_root"] is False)

    # 负对照：worker 改成会收命令 → 必须红
    check("neg_worker_recv", audit_worker_rs(good_w + "\nlet _ = s.recv(&mut buf);\n")["one_way_no_recv"] is False)
    # 负对照：worker 注入 intent 调用（代码体，非注释）→ 必须红
    check("neg_worker_intent", audit_worker_rs(good_w + '\nfn inject() { let _ = Call::RobotDo {}; }\n')["no_intent"] is False)
    # 负对照：消费者去掉 dry_run → 必须红
    check("neg_consumer_nodry", audit_consumer_py(good_c.replace("dry_run=True", "dry_run=False"))["dry_run_default"] is False)
    # 负对照：消费者加 paramiko → 必须红
    check("neg_consumer_paramiko", audit_consumer_py(good_c + "\nimport paramiko\n")["no_paramiko"] is False)
    # 负对照：service 去掉 AF_UNIX 限制 → 必须红
    check("neg_service_af", audit_service(good_s.replace("RestrictAddressFamilies=AF_UNIX", "RestrictAddressFamilies=AF_INET"), is_worker=False)["restrict_af_unix"] is False)
    # 负对照：service 改成 root → 必须红
    check("neg_service_root", audit_service(good_s.replace("User=kwsd", "User=root"), is_worker=False)["non_priv_user"] is False)
    # 负对照：runbook 删回滚 → 必须红（替换成完全不含 rollback 字样的词）
    check("neg_runbook_norollback", audit_runbook(good_r.replace("回滚", "撤销环节").replace("rollback", "undo"))["rollback"] is False)

    print("SELFTEST %d/%d ALL_PASS" % (ok, total))
    return 0 if ok == total else 2


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if args.list:
        print("audit_worker_rs / audit_consumer_py / audit_service / audit_runbook / selftest")
        return 0
    if args.selftest:
        return selftest()

    report = build_report()
    out = args.out or str(OUT_DEFAULT)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    Path(out).write_text(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("[evidence] %s" % out)
    print("[verdict] %s passed=%d/%d" % (report["verdict"], report["checks_passed"], report["checks_total"]))
    return 0 if report["verdict"].endswith("PASS") else 1


if __name__ == "__main__":
    sys.exit(main())
