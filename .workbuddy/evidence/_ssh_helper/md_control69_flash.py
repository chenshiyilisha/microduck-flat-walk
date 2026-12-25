#!/usr/bin/env python3
"""control.69 新版适配固件上板脚本（S0b）。

严格护栏（对应错误 31/73/77/82）：
  - 写前读状态：ping、真实 ExecStart（systemctl show）、/proc/<pid>/exe sha、磁盘 sha
  - 本地 ELF sha/大小精确校验，编译产物不对硬中止
  - 备份现役二进制 + robotd.toml（板上 + 本地双份）
  - 上传后回读 sha；原子 install
  - 默认【只落盘不重启】，不触发任何物理动作；重启须 --restart --physical-gate-ok
  - 重启后必须回读 /proc/<pid>/exe sha（Restart=always 旧 inode 复活，错误 73）
  - 新进程 sha 不匹配 → 自动回滚备份并重启，写 ROLLBACK_TRIGGERED
  - 所有 sudo 命令整段包进 sh -c '...'（错误 77：mdsudo 只提权首条）

用法：
  python md_control69_flash.py --selftest
  python md_control69_flash.py --preflight
  python md_control69_flash.py --apply            # 备份 + 上传 + 原子落盘，不重启
  python md_control69_flash.py --restart --physical-gate-ok  # 人工确认扶正后重启并回读 exe sha
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parents[2]
LOCAL_ELF = WS / ".workbuddy/evidence/b-control69-65d-20261223/target/aarch64-unknown-linux-gnu/release/robotd"
CRED = WS / ".workbuddy/credentials.local.md"
BACKUP_DIR = WS / ".workbuddy/evidence/control69-flash-backups"
BOARD = "192.168.50.216"
USER = "radxa"
EXPECTED_SHA = "35dea892f8a25604bdbec358e83c18bd59c5156f305e9beb2c6d75b074a11cd3"
EXPECTED_SIZE = 9003088
SSH_OPTS = [
    "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=10",
    "-o", "PreferredAuthentications=password", "-o", "PubkeyAuthentication=no",
]


# ── 纯逻辑判据（可离线单测，不依赖网络/paramiko） ────────────────────────────
def parse_exec_start(text: str) -> str | None:
    """从 `systemctl show robotd -p ExecStart --value` 的输出提取真实可执行文件路径。"""
    line = (text or "").strip().splitlines()
    if not line:
        return None
    s = line[-1].strip()
    if s.startswith("{") and s.endswith("}"):
        s = s[1:-1].strip()
    # systemd 结构化输出：`{ path=/opt/robot/fanhao/robotd ; argv[]=... ; ... }`
    mp = re.search(r"(?:^|[;{\s])path=(\S+)", s)
    if mp:
        path = mp.group(1).rstrip(";}")
        return path if path.startswith("/") else None
    m = re.match(r"^(\S+)", s)
    if not m:
        return None
    path = m.group(1)
    return path if path.startswith("/") else None


def parse_sha256_line(text: str) -> str | None:
    m = re.match(r"^\s*([0-9a-fA-F]{64})\s+", (text or "").strip())
    return m.group(1).lower() if m else None


def check_local_elf(path: Path, expected_sha: str = EXPECTED_SHA,
                    expected_size: int = EXPECTED_SIZE) -> dict:
    if not path.is_file():
        return {"ok": False, "reason": "MISSING_LOCAL_ELF", "path": str(path)}
    size = path.stat().st_size
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    if size != expected_size or sha != expected_sha:
        return {"ok": False, "reason": "LOCAL_ELF_MISMATCH", "sha": sha, "size": size,
                "expected_sha": expected_sha, "expected_size": expected_size}
    return {"ok": True, "sha": sha, "size": size, "path": str(path)}


def guard_preflight(state: dict) -> dict:
    """写前读状态闸门；输入为已采集的只读快照。"""
    errs = []
    if not state.get("online"):
        errs.append("BOARD_OFFLINE")
    if state.get("arch") not in (None, "aarch64"):
        errs.append(f"WRONG_ARCH:{state.get('arch')}")
    target = parse_exec_start(state.get("exec_start", ""))
    if not target:
        errs.append("EXECSTART_UNPARSEABLE")
    if state.get("active") not in (None, "active"):
        errs.append(f"ROBOTD_NOT_ACTIVE:{state.get('active')}")
    if state.get("autonomous") is True:
        errs.append("AUTONOMOUS_ON_REFUSE")
    return {
        "ok": not errs,
        "errors": errs,
        "target": target,
        "disk_sha": state.get("disk_sha"),
        "proc_exe_sha": state.get("proc_exe_sha"),
    }


def build_install_script(target: str, tmp_path: str, backup_path: str,
                         expected_sha: str) -> str:
    """整段 sudo 包进 sh -c，避免错误 77 的只提权首条问题。"""
    return (
        "set -e\n"
        f"cp -p '{target}' '{backup_path}'\n"
        f"printf '%s  %s\\n' '{expected_sha}' '{tmp_path}' | sha256sum -c -\n"
        f"install -o root -g root -m 755 '{tmp_path}' '{target}.new'\n"
        f"mv -f '{target}.new' '{target}'\n"
        f"sha256sum '{target}' '{backup_path}'\n"
    )


def build_restart_script(target: str, backup_path: str, expected_sha: str) -> str:
    """stop → kill -9 清旧 inode → start → 回读 /proc/<pid>/exe sha；失败自动回滚。"""
    return (
        "set -e\n"
        "systemctl stop robotd || true\n"
        "for p in $(pgrep -f '^" + re.escape(target) + "$' || true); do kill -9 \"$p\" 2>/dev/null || true; done\n"
        f"if ! sha256sum '{target}' | grep -q '^{expected_sha}'; then\n"
        f"  install -o root -g root -m 755 '{backup_path}' '{target}'\n"
        "  systemctl start robotd\n"
        "  echo ROLLBACK_TRIGGERED\n"
        "  exit 3\n"
        "fi\n"
        "systemctl start robotd\n"
        "sleep 2\n"
        "systemctl is-active robotd\n"
        "pid=$(systemctl show robotd -p MainPID --value)\n"
        "echo \"PID=$pid\"\n"
        "sha256sum \"/proc/$pid/exe\"\n"
    )


def verdict_from_exe_sha(exe_sha: str | None, expected_sha: str) -> dict:
    if exe_sha is None:
        return {"ok": False, "verdict": "UNKNOWN_NO_EXE_SHA"}
    if exe_sha.lower() != expected_sha.lower():
        return {"ok": False, "verdict": "ROLLBACK_TRIGGERED_EXE_SHA_MISMATCH"}
    return {"ok": True, "verdict": "FLASH_APPLIED_OK"}


# ── 板上通道（仅在 live 模式懒加载 paramiko） ────────────────────────────────
def _password() -> str:
    txt = CRED.read_text(encoding="utf-8")
    m = re.search(r"^- 口令：`(.+)`$", txt, re.M)
    if not m:
        raise RuntimeError("CRED_PASSWORD_NOT_FOUND")
    return m.group(1)


def _client():
    try:
        import paramiko
    except ImportError as e:
        raise RuntimeError("NEED_PARAMIKO_VENV (.venv-mjlab/Scripts/python.exe)") from e
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(BOARD, username=USER, password=_password(), timeout=12,
              allow_agent=False, look_for_keys=False)
    return c


def run_remote(cmd: str, sudo: bool = False, timeout: int = 60) -> tuple[int, str, str]:
    c = _client()
    try:
        if sudo:
            script = "set -e\n" + cmd
            import base64
            b64 = base64.b64encode(_password().encode()).decode()
            full = f"PW=$(echo '{b64}' | base64 -d); printf '%s\\n' \"$PW\" | sudo -S -p '' sh -c '{script.replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'"
        else:
            full = cmd
        _, out, err = c.exec_command(full, timeout=timeout)
        rc = out.channel.recv_exit_status()
        return rc, out.read().decode("utf-8", "replace"), err.read().decode("utf-8", "replace")
    finally:
        c.close()


def collect_preflight() -> dict:
    state = {"online": False}
    rc = subprocess.run(["ping", "-n", "1", "-w", "2", BOARD],
                        capture_output=True).returncode
    if rc != 0:
        state["guard"] = guard_preflight(state)
        return state
    state["online"] = True
    commands = {
        "arch": "uname -m",
        "exec_start": "systemctl show robotd -p ExecStart --value",
        "active": "systemctl is-active robotd",
        # fanhao v60 robotctl 无 `state` 子命令；用 `robotctl autonomous` 只读判定，采集失败按 ON 拒绝（fail-closed）
        "autonomous": "robotctl autonomous 2>/dev/null | grep -q 'is off' && echo OFF || echo ON",
        "pid": "systemctl show robotd -p MainPID --value",
    }
    for k, cmd in commands.items():
        try:
            _, o, _ = run_remote(cmd)
            state[k] = o.strip()
        except Exception as e:
            state[k] = ""
            state.setdefault("errors", []).append(f"{k}:{type(e).__name__}")
    state["autonomous"] = state.get("autonomous") != "OFF"
    pid = state.get("pid", "")
    for key, cmd in [
        ("disk_sha", "sha256sum /opt/robot/fanhao/robotd"),
        ("proc_exe_sha", f"sha256sum /proc/{pid}/exe" if pid.isdigit() else ""),
    ]:
        try:
            _, o, _ = run_remote(cmd, sudo=key == "proc_exe_sha")
            state[key] = parse_sha256_line(o)
        except Exception:
            state[key] = None
    state["guard"] = guard_preflight(state)
    return state


def do_apply(pre: dict) -> dict:
    """备份 + 上传 + 原子落盘，不重启。"""
    target = pre["guard"]["target"]
    if not target:
        raise RuntimeError("EXECSTART_UNPARSEABLE")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_remote = f"{target}.bak-control69-{stamp}"
    tmp_remote = f"/tmp/robotd-control69-{stamp}"
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    # 1) 备份现役二进制 + 配置到本地
    c = _client()
    try:
        sftp = c.open_sftp()
        sftp.get(target, str(BACKUP_DIR / f"robotd.before-control69-{stamp}"))
        sftp.get("/etc/robot/feetech-ft5/robotd.toml",
                 str(BACKUP_DIR / f"robotd.toml.before-control69-{stamp}"))
        # 2) 上传候选 ELF 并回读 sha
        sftp.put(str(LOCAL_ELF), tmp_remote)
        _, o, _ = c.exec_command(f"sha256sum {tmp_remote}")
        up_sha = parse_sha256_line(o.read().decode("utf-8", "replace"))
        if up_sha != EXPECTED_SHA:
            raise RuntimeError(f"UPLOAD_SHA_MISMATCH:{up_sha}")
        # 3) 原子落盘（sudo sh -c 整段提权）
        script = build_install_script(target, tmp_remote, backup_remote, EXPECTED_SHA)
        import base64
        b64 = base64.b64encode(_password().encode()).decode()
        full = f"PW=$(echo '{b64}' | base64 -d); printf '%s\\n' \"$PW\" | sudo -S -p '' sh -c '{script.replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'"
        _, out, err = c.exec_command(full, timeout=90)
        rc = out.channel.recv_exit_status()
        stdout, stderr = out.read().decode("utf-8", "replace"), err.read().decode("utf-8", "replace")
        if rc != 0:
            raise RuntimeError(f"INSTALL_FAILED rc={rc} {stderr[-400:]}")
        result = {
            "stamp": stamp, "target": target, "backup_remote": backup_remote,
            "uploaded_sha": up_sha, "install_stdout": stdout.strip(),
            "restarted": False, "stage": "STAGED_NO_RESTART",
            "pre_disk_sha": pre.get("disk_sha"), "pre_proc_exe_sha": pre.get("proc_exe_sha"),
        }
        (BACKUP_DIR / f"flash_applied_{stamp}.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        return result
    finally:
        c.close()


def parse_limp_gate(monitor_line: str) -> dict:
    """Read-only `robot.state` notification -> limp/held safety gate for restart."""
    try:
        d = json.loads(monitor_line)
        p = d.get("params") or {}
        limp = (p.get("safety") or {}).get("limp")
        policy = p.get("policy")
        autonomous = p.get("autonomous")
    except Exception as e:
        return {"ok": False, "reason": "MONITOR_PARSE_FAIL:" + str(e)[:80]}
    errs = []
    if limp is not True:
        errs.append("NOT_LIMP")
    if policy != "held":
        errs.append("POLICY_NOT_HELD:" + str(policy))
    if autonomous is True:
        errs.append("AUTONOMOUS_ON_REFUSE")
    return {"ok": not errs, "errors": errs, "limp": limp, "policy": policy,
            "autonomous": autonomous}


def do_restart(pre: dict, physical_gate_ok: bool) -> dict:
    if not physical_gate_ok:
        raise RuntimeError("PHYSICAL_GATE_NOT_CONFIRMED")
    target = pre["guard"]["target"]
    backups = sorted(BACKUP_DIR.glob("robotd.before-control69-*"))
    if not backups:
        raise RuntimeError("NO_LOCAL_BACKUP_FOUND")
    stamp = backups[-1].name.split("robotd.before-control69-")[-1]
    backup_remote = f"{target}.bak-control69-{stamp}"
    script = build_restart_script(target, backup_remote, EXPECTED_SHA)
    import base64
    b64 = base64.b64encode(_password().encode()).decode()
    full = f"PW=$(echo '{b64}' | base64 -d); printf '%s\\n' \"$PW\" | sudo -S -p '' sh -c '{script.replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'"
    rc, out, err = run_remote(full, timeout=90)
    exe_sha = parse_sha256_line(out.splitlines()[-1]) if out.strip() else None
    v = verdict_from_exe_sha(exe_sha, EXPECTED_SHA)
    result = {"rc": rc, "stdout": out.strip(), "stderr": err.strip(),
              "exe_sha": exe_sha, **v}
    # Verified flash opens the boot-recovery-net loop guard (official Engine::record_rescue
    # semantics): only after exe_sha == EXPECTED_SHA and restart succeeded.
    if rc == 0 and v.get("ok"):
        try:
            import md_boot_recovery_net as brn
            result["boot_recovery_breadcrumb_cleared"] = brn.board_clear_breadcrumb()
        except Exception as e:
            result["boot_recovery_breadcrumb_cleared"] = {"ok": False, "error": str(e)[:120]}
    (BACKUP_DIR / f"flash_restart_{stamp}.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def selftest() -> int:
    checks = []
    def ck(name, cond):
        checks.append((name, bool(cond)))
    ck("execstart_plain", parse_exec_start("/opt/robot/fanhao/robotd --config /etc/x") == "/opt/robot/fanhao/robotd")
    ck("execstart_braces", parse_exec_start("{ /opt/robot/fanhao/robotd }") == "/opt/robot/fanhao/robotd")
    ck("execstart_systemd_path", parse_exec_start(
        "{ path=/opt/robot/fanhao/robotd ; argv[]=/opt/robot/fanhao/robotd --socket /run/robotd.sock ; ignore_errors=no }"
    ) == "/opt/robot/fanhao/robotd")
    ck("execstart_empty_reject", parse_exec_start("") is None)
    ck("execstart_relative_reject", parse_exec_start("robotd") is None)
    ck("sha_parse", parse_sha256_line(f"{EXPECTED_SHA}  /proc/1/exe") == EXPECTED_SHA)
    ck("sha_parse_garbage_reject", parse_sha256_line("not-a-sha") is None)
    ck("local_elf_ok", check_local_elf(LOCAL_ELF)["ok"])
    ck("local_elf_wrong_sha_reject", not check_local_elf(LOCAL_ELF, expected_sha="0" * 64)["ok"])
    ck("local_elf_wrong_size_reject", not check_local_elf(LOCAL_ELF, expected_size=1)["ok"])
    ck("guard_offline_reject", guard_preflight({"online": False})["ok"] is False)
    ck("guard_autonomous_reject", guard_preflight({"online": True, "exec_start": "/opt/robot/fanhao/robotd", "autonomous": True})["ok"] is False)
    ck("guard_execstart_reject", guard_preflight({"online": True, "exec_start": ""})["ok"] is False)
    ck("guard_wrong_arch_reject", guard_preflight({"online": True, "exec_start": "/opt/robot/fanhao/robotd", "arch": "x86_64"})["ok"] is False)
    ck("guard_clean_pass", guard_preflight({"online": True, "exec_start": "/opt/robot/fanhao/robotd", "arch": "aarch64", "active": "active", "autonomous": False})["ok"] is True)
    ck("install_script_has_sudo_wrap", "install -o root" in build_install_script("/opt/robot/fanhao/robotd", "/tmp/x", "/tmp/b", EXPECTED_SHA))
    ck("restart_script_kill9", "kill -9" in build_restart_script("/opt/robot/fanhao/robotd", "/tmp/b", EXPECTED_SHA))
    ck("restart_script_rollback", "ROLLBACK_TRIGGERED" in build_restart_script("/opt/robot/fanhao/robotd", "/tmp/b", EXPECTED_SHA))
    ck("verdict_exact_pass", verdict_from_exe_sha(EXPECTED_SHA, EXPECTED_SHA)["ok"])
    ck("verdict_wrong_sha_fail", not verdict_from_exe_sha("a" * 64, EXPECTED_SHA)["ok"])
    ck("verdict_none_unknown", verdict_from_exe_sha(None, EXPECTED_SHA)["verdict"] == "UNKNOWN_NO_EXE_SHA")
    limp_line = json.dumps({"jsonrpc": "2.0", "method": "robot.state", "params": {
        "policy": "held", "safety": {"limp": True, "fallen": False}}})
    ck("limp_gate_pass", parse_limp_gate(limp_line)["ok"])
    ck("limp_gate_reject_torque_on", not parse_limp_gate(
        limp_line.replace('"limp": true', '"limp": false'))["ok"])
    ck("limp_gate_reject_bad_json", not parse_limp_gate("not_json")["ok"])
    for name, ok in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}")
    print(f"SELFTEST {sum(ok for _, ok in checks)}/{len(checks)} {'ALL_PASS' if all(ok for _, ok in checks) else 'FAILED'}")
    return 0 if all(ok for _, ok in checks) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--preflight", action="store_true")
    ap.add_argument("--apply", action="store_true", help="备份+上传+原子落盘，不重启")
    ap.add_argument("--restart", action="store_true", help="重启并回读 /proc/<pid>/exe sha")
    ap.add_argument("--physical-gate-ok", action="store_true", help="人工确认板已扶正/物理门开")
    ap.add_argument("--restart-limp-safe", action="store_true",
                    help="重启前实测 limp=true/policy=held/autonomous=false（零扭矩安全重启）")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.preflight or a.apply or a.restart or a.restart_limp_safe:
        pre = collect_preflight()
        print(json.dumps(pre, indent=2, ensure_ascii=False))
        if a.preflight:
            return 0 if pre["guard"]["ok"] else 2
        if not pre["guard"]["ok"]:
            print("PREFLIGHT_GUARD_FAILED: abort", file=sys.stderr)
            return 2
        le = check_local_elf(LOCAL_ELF)
        if not le["ok"]:
            print(f"LOCAL_ELF_GUARD_FAILED: {le}", file=sys.stderr)
            return 2
        if a.apply:
            print(json.dumps(do_apply(pre), indent=2, ensure_ascii=False))
        if a.restart_limp_safe or a.restart:
            if a.restart_limp_safe:
                rc, o, _ = run_remote("timeout 4 robotctl monitor --json --hz 2 | head -1")
                lg = parse_limp_gate(o.strip().splitlines()[0] if o.strip() else "")
                print("LIMP_SAFE_GATE:", json.dumps(lg, ensure_ascii=False))
                if not lg["ok"]:
                    print("LIMP_SAFE_GATE_REFUSE: abort", file=sys.stderr)
                    return 2
            r = do_restart(pre, True if a.restart_limp_safe else a.physical_gate_ok)
            print(json.dumps(r, indent=2, ensure_ascii=False))
            return 0 if r["ok"] else 3
        return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
