#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
md_config_freeze.py — robotd.toml「取消注释即永久冻结」只读取证（2026-12-02）

一手依据：control48 `deploy/robotd.toml:11-13,36-40`
  - 该文件装在 /etc/robot/robotd.toml，install.sh **只 copy 一次、永不覆盖**，
    必须跨 update 与 rollback 存活（per-robot 配置而非 shipped default）。
  - 「Every value below that is commented out shows the built-in default. LEAVE IT
    COMMENTED ... an uncommented value is frozen on the board forever while releases
    move on. That is exactly how a fleet ended up standing at kP 120 while the release
    default said 160.」
⇒ 板上任何**未注释**的键都是现场冻结值；release 升级不会改它。推送定制固件后
  F4 gain / lowpass 等「看起来没变」，先查这个文件，而不是先怀疑推送失败。

用法：
  # 离线：判本地模板的未注释键（基线）
  $PY md_config_freeze.py --template <deploy/robotd.toml>
  # 上板后：SSH cat 回包（只读），与 release 默认注释逐键比对
  printf '%s\\n' '<口令>' | $PY md_config_freeze.py --capture --template <deploy/robotd.toml> --out E:/tmp/board-robotd.toml
  $PY md_config_freeze.py --diff <板回包.toml> --template <deploy/robotd.toml>
  $PY md_config_freeze.py --selfcheck

只读：不连板（--diff/--template 模式）、不改任何配置文件；--capture 只 cat。
"""
import argparse
import json
import os
import re
import sys

DEFAULT_TEMPLATE = ("E:/WorkBuddy/2026-10-23-08-26-15/.upstream/control48-source-20261202/"
                    "microduck-hd1910/firmware/deploy/robotd.toml")
# 工具台统一 SSH 用户名（板载实测 radxa；写 microduck 会认证失败，参见 md_preflight_rezero）
SSH_USER = "radxa"

# 键必须带 section —— 同名键在多个 section 出现，全局抓取会判错默认值。
# 一手核对 control48 deploy/robotd.toml:
#   hz 在 [control]=50 与 [duck_detector]=2.0；
#   gain 在 [policy]=200 与 [media]=1.0。
# 只看站立判据相关键，全部限定 section。
WATCH = {
    ("policy", "gain"): "200",
    ("policy", "standing_gain_ratio"): "0.8",
    ("policy", "head_lowpass"): "0.5",
    ("policy", "legs_lowpass"): "0.7",
    ("control", "hz"): "50",
    ("safety", "gain_limp"): "50",
    ("safety", "limp_fall_pose_gain"): "160",
}


def parse_sections(text):
    """返回 {(section, key): value}；只收未注释的 key=value。"""
    out = {}
    if not isinstance(text, str):
        return out
    section = ""
    for line in text.splitlines():
        s = line.strip()
        m = re.match(r"^\[([A-Za-z0-9_]+)\]\s*$", s)
        if m:
            section = m.group(1)
            continue
        if not s or s.startswith("#") or "=" not in s or not section:
            continue
        key, val = s.split("=", 1)
        key = key.strip()
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            out[(section, key)] = val.split("#", 1)[0].strip()
    return out


def comment_defaults_sections(text):
    """从模板注释行 `# key = value` 提取 built-in 默认，带 section。"""
    out = {}
    if not isinstance(text, str):
        return out
    section = ""
    for line in text.splitlines():
        m = re.match(r"^\s*\[([A-Za-z0-9_]+)\]\s*$", line)
        if m:
            section = m.group(1)
            continue
        m = re.match(r"^\s*#\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$", line)
        if m and section:
            out[(section, m.group(1))] = m.group(2).strip()
    return out


def analyze(template_text, board_text=None):
    defaults = comment_defaults_sections(template_text)
    tmpl_active = parse_sections(template_text)
    # hz 在模板里是未注释的 active 键（[control] hz=50），注释无默认值行；
    # 用 WATCH 声明值兜底，避免报告显示 null 被误读成「无默认值」。
    for k, dflt in WATCH.items():
        if k not in defaults and k in tmpl_active:
            defaults[k] = dflt
    report = {
        "template_active_keys": ["%s.%s" % k for k in tmpl_active],
        "watch_defaults": {"%s.%s" % k: defaults.get(k) for k in WATCH},
        "board_frozen": [],
        "board_matches_default": [],
        "verdict": "TEMPLATE_ONLY",
        "note": "板回包未提供时只报模板；冻结值=板上未注释键（带 section），release 升级不会改。",
    }
    if board_text is None:
        return report
    board_active = parse_sections(board_text)
    # 冻结候选：任意未注释键（尤其 WATCH 里的），逐键带 section 比对 release 默认
    for (sec, k), v in sorted(board_active.items()):
        item = {"section": sec, "key": k, "board_value": v}
        if (sec, k) in defaults:
            item["release_default"] = defaults[(sec, k)]
            item["differs_from_default"] = (v.strip().strip('"') !=
                                            defaults[(sec, k)].strip().strip('"'))
        else:
            item["release_default"] = None
            item["differs_from_default"] = None
        watched = (sec, k) in WATCH
        (report["board_frozen"] if (watched or item["differs_from_default"])
         else report["board_matches_default"]).append(item)
    report["verdict"] = ("FROZEN_OVERRIDES" if report["board_frozen"] else "ALL_DEFAULT")
    report["all_board_active_keys"] = ["%s.%s" % k for k in board_active]
    return report


def selfcheck():
    checks = []

    tmpl = "\n".join([
        "[control]", "hz = 50",
        "[policy]", "# standing_gain_ratio = 0.8", "# head_lowpass = 0.5",
        "# gain = 200",
        "[safety]", "# gain_limp = 50",
        "[duck_detector]", "# hz = 2.0",       # 同名键负对照：不能串到 [control]
        "[media]", "# gain = 1.0",             # 同名键负对照：不能串到 [policy]
    ])
    ps = parse_sections(tmpl)
    checks.append(("parse_sections", ps.get(("control", "hz")) == "50"))
    cd = comment_defaults_sections(tmpl)
    checks.append(("section_defaults", cd.get(("policy", "gain")) == "200"))
    checks.append(("neg_same_name_no_cross_section",
                   cd.get(("policy", "gain")) == "200" and
                   cd.get(("media", "gain")) == "1.0" and
                   ps.get(("control", "hz")) == "50" and
                   cd.get(("duck_detector", "hz")) == "2.0"))
    board = "\n".join([
        "[policy]", "gain = 120", "head_lowpass = 0.5",
        "[control]", "hz = 50",
    ])
    r = analyze(tmpl, board)
    checks.append(("frozen_detected", r["verdict"] == "FROZEN_OVERRIDES"))
    g = [x for x in r["board_frozen"] if x.get("key") == "gain"]
    checks.append(("gain_differs", bool(g) and g[0]["board_value"] == "120" and
                   g[0]["release_default"] == "200"))
    checks.append(("neg_default_not_frozen",
                   all(not x["differs_from_default"] for x in r["board_matches_default"])))
    r2 = analyze(tmpl, "\n".join(["[policy]", "gain = 200", "[control]", "hz = 50"]))
    checks.append(("neg_same_value_all_default",
                   r2["verdict"] == "FROZEN_OVERRIDES" and  # gain 在 WATCH 里，即使同值也列出
                   not any(x["differs_from_default"] for x in r2["board_frozen"])))
    checks.append(("neg_empty_board", analyze(tmpl, "")["verdict"] == "ALL_DEFAULT"))
    checks.append(("template_only", analyze(tmpl)["verdict"] == "TEMPLATE_ONLY"))
    # 静态守卫：SSH 用户名必须与工具台一致（曾误写 microduck，--capture 会认证失败）
    try:
        src = open(__file__, encoding="utf-8").read()
    except Exception:
        src = ""
    m = re.search(r'^SSH_USER\s*=\s*["\']([^"\']+)["\']', src, re.M)
    checks.append(("ssh_user_radxa", bool(m) and m.group(1) == "radxa" and
                   "username=SSH_USER" in src))
    passed = sum(1 for _, p in checks if p)
    print("SELFCHECK %d/%d" % (passed, len(checks)))
    for n, p in checks:
        if not p:
            print("  FAIL:", n)
    return 0 if passed == len(checks) else 3


def main(argv):
    ap = argparse.ArgumentParser(description="robotd.toml 配置冻结只读取证")
    ap.add_argument("--template", default=DEFAULT_TEMPLATE)
    ap.add_argument("--capture", action="store_true", help="SSH cat 板上 robotd.toml（只读）")
    ap.add_argument("--out", help="--capture 的落盘路径")
    ap.add_argument("--diff", metavar="BOARD_TOML", help="离线判板回包")
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args(argv)
    if a.selfcheck:
        return selfcheck()
    try:
        template = open(a.template, encoding="utf-8").read()
    except Exception as e:
        print(json.dumps({"verdict": "UNVERIFIED", "error": "template read: %s" % e},
                         ensure_ascii=False))
        return 3
    if a.capture:
        pw = sys.stdin.readline().rstrip("\r\n")
        if not pw:
            print("NO_PASSWORD", file=sys.stderr)
            return 2
        host = os.environ.get("MD_HOST", "192.168.50.216")
        import paramiko
        import base64
        import hashlib
        anchor = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"

        class Pinned(paramiko.MissingHostKeyPolicy):
            def missing_host_key(self, client, hostname, key):
                raw = base64.b64decode(key.get_base64())
                got = "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
                if got != anchor:
                    raise paramiko.SSHException("HOSTKEY_MISMATCH")

        c = paramiko.SSHClient()
        c.set_missing_host_key_policy(Pinned())
        try:
            c.connect(host, username=SSH_USER, password=pw,
                      allow_agent=False, look_for_keys=False, timeout=12)
            _, so, se = c.exec_command("cat /etc/robot/robotd.toml", timeout=10)
            body = so.read().decode("utf-8", "replace")
        finally:
            c.close()
        out = a.out or "E:/tmp/board-robotd.toml"
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(body)
        print(json.dumps({"verdict": "CAPTURED", "host": host, "out": os.path.abspath(out),
                          "bytes": len(body)}, ensure_ascii=False))
        return 0
    board = None
    if a.diff:
        try:
            board = open(a.diff, encoding="utf-8").read()
        except Exception as e:
            print(json.dumps({"verdict": "UNVERIFIED", "error": "board read: %s" % e},
                             ensure_ascii=False))
            return 3
    rep = analyze(template, board)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
