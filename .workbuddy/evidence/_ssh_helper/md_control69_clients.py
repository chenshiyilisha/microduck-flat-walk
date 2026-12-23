#!/usr/bin/env python3
"""Deploy control.69 client binaries (robotctl + autod) and fix autod.service.

Strictly ordered, read-state-before-write:
  --selftest   offline checks (local ELF sha/size, ExecStart contract)
  --preflight  board read-only probe (sha, unit ExecStart, autonomous gate)
  --apply      backup + atomic install + unit fix + autod restart + /proc/<pid>/exe sha verify/rollback

Iron rules: autonomous must be off (fail-closed), no `robotctl autonomous on`,
no proxy physical action, compile/sha mismatch aborts, rollback owned here.
"""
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
WS = Path("E:/WorkBuddy/2026-10-23-08-26-15")
REL = WS / ".workbuddy/evidence/b-control69-65d-20261223/target/aarch64-unknown-linux-gnu/release"
BACKUP_DIR = WS / ".workbuddy/evidence/control69-flash-backups"
BOARD = "192.168.50.216"
USER = "radxa"
CRED = WS / ".workbuddy/credentials.local.md"
MDSSH = str(HERE / "mdssh.sh")

CLIENTS = {
    "robotctl": {
        "local": REL / "robotctl",
        "sha": "303c343797e3401f38f7fcbbdcfa2c6ce8f8cd62246e8e3d7e460172e5b37661",
        "size": 6459648,
        "remote": "/opt/robot/daemon/current/bin/robotctl",
    },
    "autod": {
        "local": REL / "autod",
        "sha": "f745702632326e5a909959a08834b5863a35f305b5d8997502c48a3e70ffa70f",
        "size": 3870144,
        "remote": "/opt/robot/autod/autod",
    },
}
UNIT = "/etc/systemd/system/autod.service"
NEW_EXECSTART = "/opt/robot/autod/autod --socket /run/robotd.sock --config /etc/robot/feetech-ft5/robotd.toml"
FORBIDDEN_FLAGS = ("--autonomous-source", "--head-pitch-sign", "--local-force")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def parse_sha_line(s: str) -> str | None:
    m = re.match(r"^\s*([0-9a-fA-F]{64})\s+", (s or "").strip())
    return m.group(1).lower() if m else None


def password() -> str:
    m = re.search(r"^- 口令：`(.+)`$", CRED.read_text(encoding="utf-8"), re.M)
    if not m:
        raise RuntimeError("CRED_PASSWORD_NOT_FOUND")
    return m.group(1)


def ssh(cmd: str, timeout: int = 60) -> tuple[int, str, str]:
    import paramiko
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(BOARD, username=USER, password=password(), timeout=12,
              allow_agent=False, look_for_keys=False)
    try:
        _, out, err = c.exec_command(cmd, timeout=timeout)
        rc = out.channel.recv_exit_status()
        return rc, out.read().decode("utf-8", "replace"), err.read().decode("utf-8", "replace")
    finally:
        c.close()


def sudo_sh(script: str, timeout: int = 90) -> tuple[int, str, str]:
    import base64
    b64 = base64.b64encode(password().encode()).decode()
    full = ("PW=$(echo '%s' | base64 -d); printf '%%s\\n' \"$PW\" | sudo -S -p '' sh -c '%s'"
            % (b64, script.replace("'", "'" + chr(92) + "'" + "'")))
    return ssh(full, timeout=timeout)


def autonomous_off() -> bool:
    rc, out, _ = ssh("robotctl autonomous 2>/dev/null | grep -q 'is off' && echo OFF || echo ON")
    return rc == 0 and "OFF" in out


def preflight() -> dict:
    state = {"online": False, "autonomous": True, "clients": {}, "unit": {},
             "errors": [], "ok": False}
    p = subprocess.run(["ping", "-n", "1", "-w", "1200", BOARD], capture_output=True)
    if p.returncode != 0:
        state["errors"].append("BOARD_OFFLINE")
        return state
    state["online"] = True
    state["autonomous"] = not autonomous_off()
    if state["autonomous"]:
        state["errors"].append("AUTONOMOUS_ON_REFUSE")
    for name, spec in CLIENTS.items():
        rc, out, _ = ssh(f"sha256sum {spec['remote']}")
        state["clients"][name] = {"remote": spec["remote"], "sha": parse_sha_line(out),
                                  "expected": spec["sha"], "up_to_date": parse_sha_line(out) == spec["sha"]}
    rc, out, _ = ssh(f"grep -E '^ExecStart=' {UNIT}")
    line = out.strip()
    state["unit"] = {"exec_start": line, "up_to_date": line == f"ExecStart={NEW_EXECSTART}",
                     "forbidden_flags": [f for f in FORBIDDEN_FLAGS if f in line]}
    state["ok"] = not state["errors"]
    return state


def apply_clients(pre: dict) -> dict:
    if not pre["ok"]:
        raise RuntimeError("PREFLIGHT_GUARD_FAILED:%s" % pre["errors"])
    for name, spec in CLIENTS.items():
        local = spec["local"]
        if not local.is_file() or sha256_file(local) != spec["sha"] or local.stat().st_size != spec["size"]:
            raise RuntimeError("LOCAL_ELF_GUARD_FAILED:%s" % name)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    import paramiko
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(BOARD, username=USER, password=password(), timeout=12,
              allow_agent=False, look_for_keys=False)
    try:
        sftp = c.open_sftp()
        for name, spec in CLIENTS.items():
            sftp.get(spec["remote"], str(BACKUP_DIR / f"{name}.before-control69-{stamp}"))
            sftp.put(str(spec["local"]), f"/tmp/{name}-control69-{stamp}")
            _, o, _ = c.exec_command(f"sha256sum /tmp/{name}-control69-{stamp}")
            up_sha = parse_sha_line(o.read().decode("utf-8", "replace"))
            if up_sha != spec["sha"]:
                raise RuntimeError(f"UPLOAD_SHA_MISMATCH:{name}:{up_sha}")
        sftp.get(UNIT, str(BACKUP_DIR / f"autod.service.before-control69-{stamp}"))
    finally:
        c.close()

    script = "set -e\n"
    for name, spec in CLIENTS.items():
        remote = spec["remote"]
        script += (
            f"cp -p '{remote}' '{remote}.bak-control69-{stamp}'\n"
            f"printf '%s  %s\\n' '{spec['sha']}' '/tmp/{name}-control69-{stamp}' | sha256sum -c -\n"
            f"install -o root -g root -m 755 '/tmp/{name}-control69-{stamp}' '{remote}.new'\n"
            f"mv -f '{remote}.new' '{remote}'\n"
        )
    script += (
        f"cp -p '{UNIT}' '{UNIT}.bak-control69-{stamp}'\n"
        "python3 - <<'PY'\n"
        f"p = '{UNIT}'\n"
        "s = open(p, encoding='utf-8').read()\n"
        "lines = s.splitlines()\n"
        "out = []\n"
        "for l in lines:\n"
        "    if l.startswith('ExecStart='):\n"
        f"        out.append('ExecStart={NEW_EXECSTART}')\n"
        "    else:\n"
        "        out.append(l)\n"
        "open(p, 'w', encoding='utf-8').write('\\n'.join(out) + '\\n')\n"
        "PY\n"
        "systemctl daemon-reload\n"
        "systemctl restart autod\n"
        "sleep 2\n"
        "systemctl is-active autod\n"
        "pid=$(systemctl show autod -p MainPID --value)\n"
        f"if ! sha256sum '{CLIENTS['autod']['remote']}' | grep -q '^{CLIENTS['autod']['sha']}'; then\n"
        f"  cp -p '{CLIENTS['autod']['remote']}.bak-control69-{stamp}' '{CLIENTS['autod']['remote']}'\n"
        f"  cp -p '{UNIT}.bak-control69-{stamp}' '{UNIT}'\n"
        "  systemctl daemon-reload\n"
        "  systemctl restart autod\n"
        "  echo ROLLBACK_TRIGGERED\n"
        "  exit 3\n"
        "fi\n"
        "sha256sum \"/proc/$pid/exe\"\n"
    )
    rc, out, err = sudo_sh(script)
    if rc != 0:
        raise RuntimeError(f"INSTALL_FAILED rc={rc} stdout={out[-400:]} stderr={err[-400:]}")
    exe_sha = parse_sha_line(out.splitlines()[-1])
    if exe_sha != CLIENTS["autod"]["sha"]:
        raise RuntimeError(f"EXE_SHA_MISMATCH:{exe_sha}")
    result = {"stamp": stamp, "ok": True, "autod_exe_sha": exe_sha,
              "autonomous_off": autonomous_off(), "stdout": out.strip()}
    (BACKUP_DIR / f"clients_applied_{stamp}.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def selftest() -> int:
    checks = []
    def ck(name, cond):
        checks.append((name, bool(cond)))
    for name, spec in CLIENTS.items():
        local = spec["local"]
        ck(f"{name}_local_sha", local.is_file() and sha256_file(local) == spec["sha"])
        ck(f"{name}_local_size", local.is_file() and local.stat().st_size == spec["size"])
    ck("execstart_no_forbidden", not any(f in NEW_EXECSTART for f in FORBIDDEN_FLAGS))
    ck("execstart_has_socket_config", "--socket" in NEW_EXECSTART and "--config" in NEW_EXECSTART)
    ck("sha_parse", parse_sha_line(CLIENTS["autod"]["sha"] + "  /proc/1/exe") == CLIENTS["autod"]["sha"])
    ck("sha_parse_garbage", parse_sha_line("garbage") is None)
    for n, ok in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {n}")
    print(f"SELFTEST {sum(ok for _, ok in checks)}/{len(checks)} {'ALL_PASS' if all(ok for _, ok in checks) else 'FAILED'}")
    return 0 if all(ok for _, ok in checks) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--preflight", action="store_true")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not any((a.preflight, a.apply)):
        ap.print_help()
        return 2
    if a.selftest or a.apply:
        st = selftest()
        if st != 0:
            print("OFFLINE_CHAIN_NOT_GREEN: abort", file=sys.stderr)
            return 3
    pre = preflight()
    print(json.dumps(pre, indent=2, ensure_ascii=False))
    if a.preflight:
        return 0 if pre["ok"] else 2
    print(json.dumps(apply_clients(pre), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
