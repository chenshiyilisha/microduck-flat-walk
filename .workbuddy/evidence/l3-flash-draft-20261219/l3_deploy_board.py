#!/usr/bin/env python3
"""板侧 L3 dry_run 部署（FLASH_REQUIRED，本次真实执行）。
只做：备份→建 kwsd 用户→建镜像根五依赖→装 worker 二进制+词表+gate→装两个 unit→daemon-reload。
【不启动服务、不连 robotd、不发 intent、不碰 torque/物理动作。】
所有动作 print 一行 JSON 结论，host 侧落证据。"""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime

STAGE = "/tmp/l3-flash-stage-20261219"
MIRROR = "/opt/robot/kws/l3repo"
KWSDIR = "/opt/robot/kws"
STAMP = datetime.now().strftime("%Y%m%d-%H%M%S")
actions = []
errors = []


def run(cmd, timeout=60):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    ok = r.returncode == 0
    actions.append({"cmd": cmd[:200], "rc": r.returncode, "ok": ok,
                    "out": r.stdout.strip()[-300:], "err": r.stderr.strip()[-300:]})
    if not ok:
        errors.append(cmd[:200])
    return ok, r.stdout.strip(), r.stderr.strip()


def must(cond, label):
    if not cond:
        errors.append("GATE:" + label)


# 0) 确认暂存文件齐全（host 侧 sftp 上传）
needed = [
    STAGE + "/md-kws-worker",
    STAGE + "/keywords-l3.txt",
    STAGE + "/surface-gate-dryrun-placeholder.json",
    STAGE + "/kwsd_consumer.py",
    STAGE + "/md_voice_bridge.py",
    STAGE + "/md_voice_command_gate.py",
    STAGE + "/md_kws_transport_contract.py",
    STAGE + "/md_kws_wake_bridge_judge.py",
    STAGE + "/ai-intent-surface.json",
    STAGE + "/kwsd.service",
    STAGE + "/kws-worker.service",
]
for f in needed:
    must(os.path.isfile(f), "missing_stage_file:" + f)
if errors:
    print(json.dumps({"verdict": "DEPLOY_ABORT_STAGE_INCOMPLETE", "errors": errors,
                      "actions": actions}, ensure_ascii=False))
    sys.exit(2)

# 1) 备份现有 /opt/robot/kws（tar，保留原 worker/词表/model，回滚点）
bak = "/home/radxa/l3-kws-preflash-%s.tar.gz" % STAMP
run("tar czf %s -C /opt/robot kws && ls -la %s" % (bak, bak), timeout=600)

# 2) 建 kwsd 系统用户（非特权，加 robot 组）
# 一手 sysusers.d(5) 格式: u name ID GECOS home shell（shell 省略默认 nologin）
#   m user group = 加入已有组。原 7 字段写法 "u kwsd - - - - - /shell" 被判 Trailing garbage。
run("printf 'u kwsd - \"L3 KWS consumer\"\\nm kwsd robot\\n' > /tmp/kwsd.sysusers.conf")
run("systemd-sysusers /tmp/kwsd.sysusers.conf")
run("usermod -aG robot kwsd 2>&1 || true")  # 幂等：m 行已加组时 usermod 会成功或无害
ok, out, _ = run("id kwsd 2>&1")
must(ok and "robot" in out, "kwsd_user_robot_group")

# 3) 部署新 worker 二进制（保留原文件做回滚）
run("cp /opt/robot/kws/md-kws-worker /opt/robot/kws/md-kws-worker.pre-l3-%s" % STAMP)
run("install -m 755 -o radxa -g radxa %s/md-kws-worker %s/md-kws-worker" % (STAGE, KWSDIR))
run("install -m 644 -o radxa -g radxa %s/keywords-l3.txt %s/keywords-l3.txt" % (STAGE, KWSDIR))

# 4) 镜像仓库根：按仓库相对路径部署五个依赖（使 parents[3] 自动 = MIRROR）
for sub in [
    ".workbuddy/scripts/microduck-rpc-capability",
    ".workbuddy/scripts/microduck-stable-motion",
    ".workbuddy/evidence/rpc-capability-20261204",
    ".workbuddy/evidence/l3-flash-draft-20261219",
]:
    run("mkdir -p %s/%s" % (MIRROR, sub))
run("install -m 644 %s/kwsd_consumer.py %s/.workbuddy/evidence/l3-flash-draft-20261219/kwsd_consumer.py" % (STAGE, MIRROR))
run("install -m 644 %s/md_voice_bridge.py %s/.workbuddy/scripts/microduck-rpc-capability/" % (STAGE, MIRROR))
run("install -m 644 %s/md_voice_command_gate.py %s/.workbuddy/scripts/microduck-rpc-capability/" % (STAGE, MIRROR))
run("install -m 644 %s/md_kws_transport_contract.py %s/.workbuddy/scripts/microduck-rpc-capability/" % (STAGE, MIRROR))
run("install -m 644 %s/md_kws_wake_bridge_judge.py %s/.workbuddy/scripts/microduck-stable-motion/" % (STAGE, MIRROR))
run("install -m 644 %s/ai-intent-surface.json %s/.workbuddy/evidence/rpc-capability-20261204/" % (STAGE, MIRROR))

# 4b) 逐文件校验 ALL_DEPS_PRESENT
all_deps = [
    MIRROR + "/.workbuddy/evidence/l3-flash-draft-20261219/kwsd_consumer.py",
    MIRROR + "/.workbuddy/scripts/microduck-rpc-capability/md_voice_bridge.py",
    MIRROR + "/.workbuddy/scripts/microduck-rpc-capability/md_voice_command_gate.py",
    MIRROR + "/.workbuddy/scripts/microduck-rpc-capability/md_kws_transport_contract.py",
    MIRROR + "/.workbuddy/scripts/microduck-stable-motion/md_kws_wake_bridge_judge.py",
    MIRROR + "/.workbuddy/evidence/rpc-capability-20261204/ai-intent-surface.json",
]
deps_ok = all(os.path.isfile(f) and os.access(f, os.R_OK) for f in all_deps)
must(deps_ok, "ALL_DEPS_PRESENT")

# 5) surface gate 占位（明确标注 dry_run 占位，现场必须替换）
run("mkdir -p /etc/robot/kws")
run("install -m 640 -o root -g robot %s/surface-gate-dryrun-placeholder.json /etc/robot/kws/surface-gate.json" % STAGE)

# 6) 装两个 unit（不 enable，不启动）
run("install -m 644 %s/kwsd.service /etc/systemd/system/kwsd.service" % STAGE)
run("install -m 644 %s/kws-worker.service /etc/systemd/system/kws-worker.service" % STAGE)
run("systemctl daemon-reload")

# 7) 校验：worker sha + unit 语法 + 未启动
ok, shaout, _ = run("sha256sum %s/md-kws-worker" % KWSDIR)
run("systemd-analyze verify /etc/systemd/system/kwsd.service /etc/systemd/system/kws-worker.service")
ok2, units, _ = run("systemctl is-active kwsd.service kws-worker.service 2>&1 || true")
must("unknown" in units.lower() or "inactive" in units.lower(), "services_not_started")

verdict = "L3_DEPLOY_OK" if not errors else "L3_DEPLOY_PARTIAL_FAIL"
print(json.dumps({
    "verdict": verdict,
    "stamp": STAMP,
    "backup": bak,
    "worker_sha": shaout,
    "deps_ok": deps_ok,
    "errors": errors,
    "actions": actions,
    "asof": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
    "note": "部署完成但未启动服务；未连 robotd、未发 intent、未碰 torque/物理动作；dry_run 占位 gate 现场必须替换",
}, ensure_ascii=False))
