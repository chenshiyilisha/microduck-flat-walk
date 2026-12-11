#!/usr/bin/env python3
"""官方 dev-push 前的只读就绪检查 —— 连板但零写操作。

读回：robotctl version / health、updater.toml 的 allow_dev_keys、
trusted_keys 文件名清单、DEV BOARD provision 标记、API 版本可得性。
口令走 stdin，不进 argv、不落盘；不 sudo 写、不重启服务、不刷入。

出处：
  dev-push.md:177-186,226-265,331-343
  install-dev.md:192-220（.dev.pub + allow_dev_keys 两半缺一不可）
  updater-design.md:303-333（dev key 故意不加密，只在 dev board 可信）

用法（paramiko 只在项目 .venv-mjlab 里）：
  printf '%s\\n' '<password>' | $PY md_push_readiness.py
  MD_HOST=192.168.50.216 ... （默认即该 IP）
  $PY md_push_readiness.py --selfcheck

退出码：0=READY_FOR_DRY_RUN；2=NOT_READY；3=UNVERIFIED；4=SSH/指纹失败。
"""
import json
import os
import re
import sys
import time

import paramiko

from md_preflight_rezero import ANCHOR, fp, run  # 单一权威：主机指纹与只读执行器

HOST = os.environ.get("MD_HOST", "192.168.50.216")
USER = os.environ.get("MD_BOARD_USER", "radxa")


def judge_allow_dev_keys(text):
    """从 updater.toml 文本判 allow_dev_keys；注释行不算真值。"""
    if not isinstance(text, str) or not text.strip():
        return "UNKNOWN"
    m = re.search(r"(?m)^\s*allow_dev_keys\s*=\s*(true|false|1|0)\b", text,
                  flags=re.IGNORECASE)
    if not m:
        return "UNKNOWN"
    v = m.group(1).lower()
    return "READY" if v in ("true", "1") else "NOT_READY"


def judge_trusted_keys(listing):
    """trusted_keys 目录清单里必须有 *.dev.pub；只有 release key 不算。"""
    if not isinstance(listing, str) or not listing.strip():
        return "UNKNOWN"
    names = [ln.strip() for ln in listing.splitlines() if ln.strip()]
    if not names:
        return "UNKNOWN"
    if any(n.endswith(".dev.pub") for n in names):
        return "READY"
    if any(n.endswith(".pub") for n in names):
        return "NOT_READY"
    return "UNKNOWN"


def parse_api_version(text):
    """只认显式 api_version / api version；认不出就 UNVERIFIED，不猜。"""
    if not isinstance(text, str):
        return None
    m = re.search(r"\bapi[_\s-]?version\b\D{0,8}(\d+)", text, flags=re.IGNORECASE)
    return int(m.group(1)) if m else None


def judge_dev_board_marker(text):
    """provision.log 的 DEV BOARD 标记只作旁证，不作为唯一判据。"""
    if not isinstance(text, str):
        return "UNKNOWN"
    s = text.strip()
    if re.fullmatch(r"[1-9]\d*", s):
        return "PRESENT"
    if re.fullmatch(r"0", s):
        return "ABSENT"
    return "UNKNOWN"


def selfcheck():
    checks = [
        ("allow_true", judge_allow_dev_keys("allow_dev_keys = true") == "READY"),
        ("allow_one", judge_allow_dev_keys("allow_dev_keys = 1") == "READY"),
        ("neg_allow_false", judge_allow_dev_keys(
            "allow_dev_keys = false") == "NOT_READY"),
        ("neg_allow_commented", judge_allow_dev_keys(
            "# allow_dev_keys = true") == "UNKNOWN"),
        ("neg_allow_missing", judge_allow_dev_keys(
            "[updater]\nauto_apply = 'off'") == "UNKNOWN"),
        ("neg_allow_false_comment", judge_allow_dev_keys(
            "allow_dev_keys = false # keep off") == "NOT_READY"),
        ("trusted_dev_pub", judge_trusted_keys(
            "release-1.pub\nteam.dev.pub\n") == "READY"),
        ("neg_trusted_release_only", judge_trusted_keys(
            "release-1.pub\nrelease-2.pub") == "NOT_READY"),
        ("neg_trusted_empty", judge_trusted_keys("   \n") == "UNKNOWN"),
        ("neg_trusted_noise", judge_trusted_keys(
            "some-random-file") == "UNKNOWN"),
        ("api_parse_7", parse_api_version("api_version = 7") == 7),
        ("neg_api_missing", parse_api_version("no version here") is None),
        ("neg_api_bogus", parse_api_version("api_version = seven") is None),
        ("marker_one", judge_dev_board_marker("1\n") == "PRESENT"),
        ("neg_marker_zero", judge_dev_board_marker("0\n") == "ABSENT"),
        ("neg_marker_noise", judge_dev_board_marker(
            "grep: no such file") == "UNKNOWN"),
    ]
    good = all(p for _, p in checks)
    for name, p in checks:
        print("%-28s %s" % (name, "PASS" if p else "FAIL"))
    print("SELFCHECK %d/%d %s" % (sum(1 for _, p in checks if p), len(checks),
                                  "ALL_PASS" if good else "FAIL"))
    return 0 if good else 2


def collect(c, pw):
    """全部只读；任何读不到就留 UNVERIFIED，不填默认值。"""
    raw = {}
    run(c, "hostname; date '+%F %T'; uname -m", tag="IDENTITY")
    _, raw["version"] = run(c, "robotctl version 2>&1 | head -40", tag="VERSION")
    _, raw["health"] = run(c, "robotctl health --json 2>&1 | head -80", tag="HEALTH")
    _, raw["allow"] = run(
        c, "grep -E '^[[:space:]]*allow_dev_keys' /etc/robot/updater.toml 2>&1 || true",
        tag="ALLOW_DEV_KEYS")
    _, raw["trusted"] = run(
        c, "ls -1 /etc/robot/trusted_keys/ 2>&1 || true",
        sudo=True, pw=pw, tag="TRUSTED_KEYS")
    _, raw["marker"] = run(
        c, "grep -c 'DEV BOARD' /var/lib/robot/provision.log 2>&1 || true",
        sudo=True, pw=pw, tag="DEV_BOARD_MARKER")
    return raw


def build_report(raw, hostkey):
    allow = judge_allow_dev_keys(raw["allow"])
    trusted = judge_trusted_keys(raw["trusted"])
    marker = judge_dev_board_marker(raw["marker"])
    api = parse_api_version(raw["version"] + "\n" + raw["health"])

    blockers = []
    if allow != "READY":
        blockers.append("allow_dev_keys=%s" % allow)
    if trusted != "READY":
        blockers.append("trusted_keys=%s" % trusted)
    if api is None or api < 7:
        blockers.append("api_version=%s (needs >=7 for apply --from; "
                        "else --bootstrap once)" % (api if api is not None else "UNVERIFIED"))

    if not blockers:
        verdict = "READY_FOR_DRY_RUN"
    elif any(v == "UNKNOWN" for v in (allow, trusted)) or api is None:
        verdict = "UNVERIFIED"
    else:
        verdict = "NOT_READY"

    return {
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "host": HOST,
        "hostkey": hostkey,
        "hostkey_match": hostkey == ANCHOR,
        "read_only": True,
        "allow_dev_keys": allow,
        "trusted_keys": trusted,
        "dev_board_marker": marker,
        "dev_board_marker_note": "provision 标记仅作旁证；manual 装 key 时 0 不等于失败",
        "api_version": api,
        "blockers": blockers,
        "verdict": verdict,
        "next_step": ("scripts/dev-push.sh --dry-run <board>" if verdict == "READY_FOR_DRY_RUN"
                      else "先补齐 blockers；不要执行 dev-push"),
    }


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if "--selfcheck" in argv:
        return selfcheck()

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
        report = build_report(collect(c, pw), actual)
        print("\n===== PUSH_READINESS_REPORT =====", flush=True)
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
        print("READ_ONLY_CHECK_DONE; no service restarted, no file written", flush=True)
        return {"READY_FOR_DRY_RUN": 0, "NOT_READY": 2, "UNVERIFIED": 3}[report["verdict"]]
    finally:
        c.close()


if __name__ == "__main__":
    sys.exit(main())
