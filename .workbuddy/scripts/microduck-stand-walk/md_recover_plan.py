#!/usr/bin/env python3
"""恢复命令生成器 —— 只打印按顺序可复制的命令，不连板、不执行、不碰口令。

为什么是生成器而不是「一键恢复」：回滚同时涉及本地端（传标定文件）和板端
（串口写 offset、restart robotd），两边的凭据/串口占用者不同；强行一键会在
失败时不知道停在哪一步。这里把每步命令和前置条件写死，现场照抄即可。

用法：
  python md_recover_plan.py \
      --calib-copy E:/tmp/hd1910-calibration.prezero-20261202-090000.toml \
      --offset-backup /tmp/md-rezero-backup-20261202-091500.json \
      --applied-report /tmp/md-rezero-applied-20261202-091500.json
  python md_recover_plan.py --selfcheck
"""
import argparse
import os
import re
import sys

SAFE_PATH = re.compile(r"^[A-Za-z0-9_./:\\-]+$")
HOST = "192.168.50.216"
CALIB = "/etc/robot/feetech-ft5/hd1910-calibration.toml"
HERE = os.path.dirname(os.path.abspath(__file__))


def _check_path(label, path):
    if path and not SAFE_PATH.match(path):
        raise ValueError("%s 路径含不允许的字符（防注入）: %r" % (label, path))


def build(calib_copy=None, offset_backup=None, applied_report=None, host=HOST):
    for label, p in (("calib-copy", calib_copy), ("offset-backup", offset_backup),
                     ("applied-report", applied_report)):
        _check_path(label, p)
    if not re.match(r"^[A-Za-z0-9._-]+$", host):
        raise ValueError("host 非法")
    steps = []
    steps.append(("0", "停策略并卸力（受控，不用 relax 当急停）",
                  "sudo robotctl robot enable --off", "板端"))
    steps.append(("1", "停 daemon 释放串口",
                  "sudo systemctl stop robotd && fuser -v /dev/ttyS2 2>&1 || true", "板端"))
    if applied_report:
        steps.append(("2", "断电重启舵机后，先复核 0x0B 是否持久（只读）",
                      "python3 %s --port /dev/ttyS2 --verify-persist %s" %
                      ("md_rezero_0x0b.py", applied_report), "板端"))
    if offset_backup:
        steps.append(("3", "回滚 15 颗 pos-offset 到校前值（会 unlock→写→restore lock）",
                      "python3 md_rezero_0x0b.py --port /dev/ttyS2 --rollback %s --yes" %
                      offset_backup, "板端"))
    if calib_copy:
        steps.append(("4", "板上留一份当前标定，再把预检副本拷回",
                      "sudo cp %s %s.pre-recovery-$(date +%%Y%%m%%d-%%H%%M%%S)\n"
                      "scp -p '%s' radxa@%s:%s && sudo cp %s %s" %
                      (CALIB, CALIB, calib_copy, host, "/tmp/md-calib-recovery.toml",
                       "/tmp/md-calib-recovery.toml", CALIB), "本地→板端"))
    steps.append(("5", "回读标定指纹，确认恢复成功（预期报样机标定）",
                  "printf '%s\\n' '<口令>' | python md_preflight_rezero.py", "本地"))
    steps.append(("6", "重启 daemon + 健康复核（degraded 非零码也算失败）",
                  "sudo systemctl start robotd && sleep 3 && robotctl health", "板端"))
    steps.append(("7", "恢复后不得直接 enable；先按五项判据与站立作业单重走",
                  "python md_verify_five.py <frames.ndjson> --out <report.json>", "本地"))
    return steps


def render(steps):
    out = ["# 恢复执行顺序（命令只供复制；口令只走 stdin，不进 argv/文件）", ""]
    for idx, purpose, cmd, where in steps:
        out += ["## [%s] %s（%s）" % (idx, purpose, where), "```bash", cmd, "```", ""]
    return "\n".join(out)


def selfcheck():
    checks = []
    base = build()
    txt = render(base)
    checks.append(("base_has_disable", "robot enable --off" in txt))
    checks.append(("base_has_restart", "systemctl start robotd" in txt))
    checks.append(("base_has_five", "md_verify_five.py" in txt))
    checks.append(("no_password_literal", "<口令>" in txt and "printf '%s\\n' 'realpassword'" not in txt))
    full = render(build("E:/tmp/a.toml", "/tmp/b.json", "/tmp/c.json"))
    checks.append(("has_calib_restore", "hd1910-calibration.toml" in full))
    checks.append(("has_rollback", "--rollback /tmp/b.json --yes" in full))
    checks.append(("has_persist", "--verify-persist /tmp/c.json" in full))
    # 负对照：注入字符必须拒绝
    for bad in ("a.toml; rm -rf /", "$(whoami)", "a\nb.toml"):
        try:
            build(bad)
            checks.append(("neg_inject_%d" % len(bad), False))
        except ValueError:
            checks.append(("neg_inject_%d" % len(bad), True))
    ok = True
    for name, passed in checks:
        print("  %-32s %s" % (name, "PASS" if passed else "FAIL"))
        ok = ok and passed
    print("SELFCHECK", "ALL_PASS" if ok else "FAILED", "(%d/%d)" %
          (sum(1 for _, p in checks if p), len(checks)))
    return 0 if ok else 2


def main(argv):
    if "--selfcheck" in argv:
        return selfcheck()
    ap = argparse.ArgumentParser()
    ap.add_argument("--calib-copy")
    ap.add_argument("--offset-backup")
    ap.add_argument("--applied-report")
    ap.add_argument("--host", default=HOST)
    a = ap.parse_args(argv)
    try:
        print(render(build(a.calib_copy, a.offset_backup, a.applied_report, a.host)))
    except ValueError as e:
        print("REFUSE", e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
