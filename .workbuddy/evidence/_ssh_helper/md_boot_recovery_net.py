#!/usr/bin/env python3
"""本板 fanhao 刷板链专用 boot-recovery-net（防变砖网）。

一手依据链：
  1. .upstream/control69-replica-20261223/docs/design/boot-recovery-net.md
     - watch 而非 OnFailure=（Restart=always 的 crash-looper 永不进入 failed）
     - 谓词：ActiveState=failed 或 NRestarts>=3（正证据，非对称）
     - 成员准入：只在硬件缺失时等待而不退出的 unit 才能入集
     - Conflicts=shutdown.target + uptime guard + oneshot 无 [Install]
     - golden 而非 previous、原子 rename 覆盖、key=value breadcrumb 循环保护
     - --dry-run 退出 3 表示会接管；auto_rollback 默认 off
  2. .upstream/control69-replica-20261223/scripts/robot-boot-check / robot-rescue
  3. 板端只读实测（2026-12-25 19:3x）：
     robotd.service ExecStart=/opt/robot/fanhao/robotd（Restart=always）
     updaterd.service inactive dead
     /usr/local/sbin/robot-rescue 只切 /opt/robot/daemon/current
     => 官方恢复网对本板 fanhao 刷板路径 100% 不生效，这是本工具要闭合的缺口。

本工具不解析 robotd.toml、不改任何在役 unit、不启用 auto_rollback（默认 false）、
不在无 golden 时动作；--check 与 --dry-run 全程只读，零物理动作。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))

SERVICE = "md-boot-check.service"
TIMER = "md-boot-check.timer"
CHECK_BIN = "/usr/local/sbin/md-boot-check"
RESCUE_BIN = "/usr/local/sbin/md-boot-rescue"
CONF = "/etc/robot/md-boot-recovery.conf"
INSTALL_DIR = "/opt/robot/fanhao"
STATE_DIR = "/var/lib/robot/md-boot-recovery"
USR_LIB = "/usr/local/lib/md-perception-ring"

MEMBERS = "robotd.service configd.service btd.service"
# 准入核验（一手实测 19:3x）：三者均 Restart=always 且硬件缺失时等待；
# padd 缺 robotd socket 时干净退出、updaterd 本板 inactive dead 且不在恢复路径 → 排除。
EXCLUDED = ("padd.service", "updaterd.service", "tofd.service", "mediad.service")

BOOT_CHECK_SH = r'''#!/bin/sh
# Did the board's daemons come up after boot? If not, hand over to md-boot-rescue.
# Adapted from official docs/design/boot-recovery-net.md for the fanhao flash path
# (/opt/robot/fanhao/robotd, which does NOT exec through /opt/robot/daemon/current).
# Usage: md-boot-check [--dry-run]
# Exit: 0 nothing to do or handed over; 2 declined; 3 --dry-run would hand over; 1 error.
set -eu

MEMBERS="${MD_BOOT_MEMBERS:-robotd.service configd.service btd.service}"
MAX_RESTARTS=3
SETTLE=10
POLL=2
DEADLINE_DEFAULT=60
DEADLINE_MIN=20
DEADLINE_MAX=300
MAX_UPTIME=600

RESCUE="${MD_BOOT_RESCUE:-/usr/local/sbin/md-boot-rescue}"
UPTIME_FILE="${MD_BOOT_UPTIME_FILE:-/proc/uptime}"
CONF="${MD_BOOT_CONF:-/etc/robot/md-boot-recovery.conf}"
CTL="${MD_BOOT_SYSTEMCTL:-systemctl}"

DRY_RUN=
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY_RUN=1 ;;
        -h|--help)
            cat <<'USAGE'
usage: md-boot-check [--dry-run]
  --dry-run   report verdict without invoking md-boot-rescue
Exit: 0 ok/handed over, 2 declined, 3 would hand over (--dry-run), 1 error.
USAGE
            exit 0
            ;;
        *) echo "md-boot-check: unknown argument: $1" >&2; exit 1 ;;
    esac
    shift
done

say() {
    echo "md-boot-check: $*" >&2
    command -v logger >/dev/null 2>&1 && logger -t md-boot-check "$*" || true
    return 0
}

uptime_secs() {
    [ -r "$UPTIME_FILE" ] || return 0
    cut -d' ' -f1 < "$UPTIME_FILE" | cut -d. -f1
}

up="$(uptime_secs)"
if [ -n "$up" ] && [ "$up" -gt "$MAX_UPTIME" ]; then
    say "up for ${up}s, past boot deadline; not a boot check. Nothing done."
    exit 2
fi

# Read only auto_rollback=true; anything else leaves the release alone.
deadline="$DEADLINE_DEFAULT"
if [ -r "$CONF" ]; then
    value="$(awk -F= '/^[ \t]*boot_deadline_s[ \t]*=/ {
        v=$2; sub(/[ \t]*(#.*)?$/, "", v); print v; exit }' "$CONF")"
    case "$value" in
        ''|*[!0-9]*) ;;
        *) deadline="$value" ;;
    esac
fi
if [ "$deadline" -lt "$DEADLINE_MIN" ]; then deadline="$DEADLINE_MIN"; fi
if [ "$deadline" -gt "$DEADLINE_MAX" ]; then deadline="$DEADLINE_MAX"; fi

property() {
    "$CTL" show -p "$1" --value "$2" 2>/dev/null || true
}

while :; do
    now="$(uptime_secs)"
    [ -n "$now" ] || now="$deadline"

    failed=""
    unsettled=""
    for unit in $MEMBERS; do
        state="$(property ActiveState "$unit")"
        restarts="$(property NRestarts "$unit")"
        case "$restarts" in ''|*[!0-9]*) restarts=0 ;; esac
        if [ "$state" = failed ] || [ "$restarts" -ge "$MAX_RESTARTS" ]; then
            failed="${failed}${failed:+, }${unit} (${state:-unknown}, ${restarts} restarts)"
            continue
        fi
        [ -n "$state" ] && [ "$(property LoadState "$unit")" != not-found ] || continue
        since="$(property ActiveEnterTimestampMonotonic "$unit")"
        case "$since" in ''|*[!0-9]*) since=0 ;; esac
        if [ "$state" != active ] || [ $((now - since / 1000000)) -lt "$SETTLE" ]; then
            unsettled="${unsettled}${unsettled:+, }${unit} (${state}, ${restarts} restarts)"
        fi
    done

    [ -z "$failed" ] && [ -n "$unsettled" ] && [ "$now" -lt "$deadline" ] || break
    sleep "$POLL"
done

if [ -z "$failed" ]; then
    if [ -z "$unsettled" ]; then
        say "every member came up, settled ${now}s after boot; nothing to do"
    else
        say "deadline ${deadline}s passed with ${unsettled} not settled; none failed; nothing to do"
    fi
    exit 0
fi
say "did not come up: ${failed}"

if [ -n "$DRY_RUN" ]; then
    say "would hand over to md-boot-rescue because: ${failed}"
    exit 3
fi

auto_rollback=false
if [ -r "$CONF" ]; then
    value="$(awk -F= '/^[ \t]*auto_rollback[ \t]*=/ {
        v=$2; sub(/[ \t]*(#.*)?$/, "", v); print v; exit }' "$CONF")"
    [ -n "$value" ] && auto_rollback="$value"
fi
if [ "$auto_rollback" != true ]; then
    say "auto_rollback is off (${CONF}), so the release stays: ${failed}.
  To fall back to golden by hand: md-boot-rescue --reboot"
    exit 2
fi

[ -x "$RESCUE" ] || {
    say "no rescue at ${RESCUE}; board is running daemons that did not start: ${failed}"
    exit 1
}
say "handing over to md-boot-rescue: ${failed}"
"$RESCUE" --reboot --because "boot check: ${failed}" || {
    status=$?
    [ "$status" = 2 ] && exit 0
    exit "$status"
}
'''

BOOT_RESCUE_SH = r'''#!/bin/sh
# Put /opt/robot/fanhao/robotd back on the golden binary, without updaterd.
# Reads two paths only, parses no config: golden symlink + breadcrumb loop guard.
# Usage: md-boot-rescue [--dry-run] [--reboot] [--force] [--because TEXT]
# Exit: 0 swapped (or would have); 2 declined; 1 error.
set -eu

INSTALL_DIR="${MD_BOOT_INSTALL_DIR:-/opt/robot/fanhao}"
STATE_DIR="${MD_BOOT_STATE_DIR:-/var/lib/robot/md-boot-recovery}"
CTL="${MD_BOOT_SYSTEMCTL:-systemctl}"

DRY_RUN=
REBOOT=
FORCE=
BECAUSE="invoked by hand"
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY_RUN=1 ;;
        --reboot)  REBOOT=1 ;;
        --force)   FORCE=1 ;;
        --because)
            [ $# -ge 2 ] || { echo "md-boot-rescue: --because needs a value" >&2; exit 1; }
            BECAUSE="$2"; shift ;;
        -h|--help)
            cat <<'USAGE'
usage: md-boot-rescue [--dry-run] [--reboot] [--force] [--because TEXT]
  --dry-run       report decision, change nothing
  --reboot        reboot after swap instead of printing the command
  --force         act even though a previous rescue breadcrumb exists
  --because TEXT  reason recorded in the breadcrumb
Exit: 0 swapped (or would have), 2 declined, 1 error.
USAGE
            exit 0 ;;
        *) echo "md-boot-rescue: unknown argument: $1" >&2; exit 1 ;;
    esac
    shift
done

say() {
    echo "md-boot-rescue: $*" >&2
    command -v logger >/dev/null 2>&1 && logger -t md-boot-rescue "$*" || true
    return 0
}
decline() { say "$*"; exit 2; }

golden_link="${INSTALL_DIR}/golden"
live="${INSTALL_DIR}/robotd"
breadcrumb="${STATE_DIR}/rescued"

if [ -f "$breadcrumb" ] && [ -z "$FORCE" ]; then
    decline "a previous rescue is still on record and no verified flash has cleared it:
$(cat "$breadcrumb")
  Read the journal: journalctl -b -u robotd -u configd -u btd
  To try anyway: md-boot-rescue --force --reboot"
fi

[ -L "$golden_link" ] || decline "no golden release published at ${golden_link}.
  Publish from a verified backup: md_boot_recovery_net.py --publish-golden --sha <sha>"
golden_target="$(readlink "$golden_link")"
[ -f "${INSTALL_DIR}/${golden_target}" ] || decline \
    "golden names ${golden_target}, which is not installed at ${INSTALL_DIR}/${golden_target}."
[ -f "$live" ] || decline "live binary ${live} is missing; restore manually."

if command -v sha256sum >/dev/null 2>&1; then
    live_sha="$(sha256sum "$live" | cut -d' ' -f1)"
    golden_sha="$(sha256sum "${INSTALL_DIR}/${golden_target}" | cut -d' ' -f1)"
    [ "$live_sha" != "$golden_sha" ] || decline \
        "live is already golden (${golden_sha}); a rollback cannot fix this."
else
    live_sha="(no-sha256sum)"
    golden_sha="(no-sha256sum)"
fi

if [ -n "$DRY_RUN" ]; then
    say "would swap ${live} from ${live_sha} to golden ${golden_target} (${golden_sha})"
    exit 0
fi

[ -w "$INSTALL_DIR" ] || { echo "md-boot-rescue: ${INSTALL_DIR} not writable; run as root" >&2; exit 1; }

mkdir -p "$STATE_DIR"
cat > "$breadcrumb" <<EOF
at=$(date -u '+%s')
install_dir=${INSTALL_DIR}
from=${live_sha}
to=${golden_sha}
because=${BECAUSE}
EOF

# Atomic rename over a regular ELF (no `ln -sfn` window, no `mv` following symlink).
tmp="${INSTALL_DIR}/.robotd.rescue.tmp"
rm -f "$tmp"
cp -p "${INSTALL_DIR}/${golden_target}" "$tmp"
chmod 755 "$tmp"
mv -fT "$tmp" "$live"
sync

say "live robotd is now golden (${golden_sha}, was ${live_sha})"
if [ -z "$REBOOT" ]; then
    say "nothing restarted yet. Reboot when the robot is safe to drop: systemctl reboot"
    exit 0
fi
say "rebooting onto golden"
"$CTL" reboot
'''

UNIT_SERVICE = """[Unit]
Description=MicroDuck fanhao boot recovery check (watch, not OnFailure)
Conflicts=shutdown.target
After=network.target

[Service]
Type=oneshot
ExecStart={check_bin}
TimeoutStartSec=120
# Deliberately NO [Install] section: enable --now must not run a rollback check
# in the middle of a flash while daemons are legitimately restarting.
"""

UNIT_TIMER = """[Unit]
Description=Run MicroDuck fanhao boot recovery check 1s after boot

[Timer]
OnBootSec=1s
AccuracySec=1s
Persistent=false

[Install]
WantedBy=timers.target
"""

CONF_DEFAULT = """# MicroDuck fanhao boot recovery net.
# Off by default: a boot that did not come up is named in the journal, nothing moves.
# Only set true after golden has been published from a verified robotd binary.
auto_rollback=false
# boot_deadline_s=60
"""


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def render_files() -> dict[str, str]:
    return {
        "check": BOOT_CHECK_SH,
        "rescue": BOOT_RESCUE_SH,
        "service": UNIT_SERVICE.format(check_bin=CHECK_BIN),
        "timer": UNIT_TIMER,
        "conf": CONF_DEFAULT,
    }


def _write_sandbox(root: Path, uptime: int, units: dict[str, dict],
                   golden: str | None, live: str | None, conf: str | None = None):
    """Build an isolated filesystem tree + stub systemctl/uptime for shell-level tests."""
    root.mkdir(parents=True, exist_ok=True)
    bin_dir = root / "bin"
    inst = root / "opt/robot/fanhao"
    state = root / "var/lib/robot/md-boot-recovery"
    etc = root / "etc/robot"
    for d in (bin_dir, inst, state, etc):
        d.mkdir(parents=True, exist_ok=True)

    (root / "proc").mkdir(exist_ok=True)
    (root / "proc/uptime").write_text(f"{uptime}.00 1000.00\n")
    if conf is not None:
        (etc / "md-boot-recovery.conf").write_text(conf)

    if live is not None:
        (inst / "robotd").write_text("LIVE:" + live)
    if golden is not None:
        (inst / golden).write_text("GOLDEN:" + golden)
        (inst / "golden").symlink_to(golden)

    def prop(unit, key):
        u = units.get(unit, {})
        if key == "ActiveState":
            return u.get("active", "")
        if key == "NRestarts":
            return str(u.get("restarts", 0))
        if key == "LoadState":
            return u.get("load", "loaded" if unit in units else "not-found")
        if key == "ActiveEnterTimestampMonotonic":
            return str(u.get("since_s", uptime) * 1000000)
        return ""

    py = sys.executable.replace("\\", "/")
    stub = (
        "#!/bin/sh\n"
        "export PROPS='" + json.dumps({u: {
            "ActiveState": prop(u, "ActiveState"),
            "NRestarts": prop(u, "NRestarts"),
            "LoadState": prop(u, "LoadState"),
            "ActiveEnterTimestampMonotonic": prop(u, "ActiveEnterTimestampMonotonic"),
        } for u in units}) + "'\n"
        "prop=\"\"; unit=\"\"\n"
        "while [ $# -gt 0 ]; do\n"
        "  case \"$1\" in\n"
        "    -p) prop=\"$2\"; shift 2 ;;\n"
        "    --value) shift ;;\n"
        "    *) unit=\"$1\"; shift ;;\n"
        "  esac\n"
        "done\n"
        "if [ \"$unit\" = reboot ] && [ -z \"$prop\" ]; then "
        "echo REBOOT > \"${MD_BOOT_REBOOT_LOG:-/dev/null}\"; exit 0; fi\n"
        "exec '" + py + "' -c 'import json,os,sys; "
        "p=json.loads(os.environ[\"PROPS\"]).get(sys.argv[2],{}); "
        "print(p.get(sys.argv[1],\"\"))' \"$prop\" \"$unit\"\n"
    )
    (bin_dir / "systemctl").write_text(stub)
    (bin_dir / "systemctl").chmod(0o755)
    for name, body in (("md-boot-check", BOOT_CHECK_SH), ("md-boot-rescue", BOOT_RESCUE_SH)):
        p = bin_dir / name
        p.write_text(body)
        p.chmod(0o755)
    return {"root": root, "bin": bin_dir, "inst": inst, "state": state, "etc": etc}


def _find_sh() -> str:
    for cand in ("/bin/sh", shutil.which("sh"),
                 "C:/Program Files/Git/bin/sh.exe",
                 "C:/Program Files/Git/usr/bin/sh.exe"):
        if cand and Path(cand).exists():
            return str(cand)
    raise RuntimeError("NO_POSIX_SH")


def _posix(p) -> str:
    return str(p).replace("\\", "/")


def _run_shell(sb: dict, script: str, args: list[str], extra_env: dict | None = None):
    env = os.environ.copy()
    env.update({
        "PATH": _posix(sb["bin"]) + ":" + env.get("PATH", ""),
        "MD_BOOT_UPTIME_FILE": _posix(sb["root"] / "proc/uptime"),
        "MD_BOOT_CONF": _posix(sb["etc"] / "md-boot-recovery.conf"),
        "MD_BOOT_RESCUE": _posix(sb["bin"] / "md-boot-rescue"),
        "MD_BOOT_SYSTEMCTL": _posix(sb["bin"] / "systemctl"),
        "MD_BOOT_INSTALL_DIR": _posix(sb["inst"]),
        "MD_BOOT_STATE_DIR": _posix(sb["state"]),
    })
    if extra_env:
        env.update({k: _posix(v) if isinstance(v, Path) else v for k, v in extra_env.items()})
    return subprocess.run([_find_sh(), _posix(sb["bin"] / script), *args],
                          env=env, capture_output=True, text=True, timeout=30)


def selftest() -> dict:
    checks: list[tuple[str, bool]] = []

    def ck(name: str, cond: bool):
        checks.append((name, bool(cond)))

    healthy_units = {
        "robotd.service": {"active": "active", "restarts": 0, "since_s": 0},
        "configd.service": {"active": "active", "restarts": 0, "since_s": 0},
        "btd.service": {"active": "active", "restarts": 0, "since_s": 0},
    }
    with tempfile.TemporaryDirectory(prefix="md_boot_net_") as td:
        base = Path(td)

        # 1. normal boot: all active >10s -> exit 0, no handover
        sb = _write_sandbox(base / "t1", 30, healthy_units, "robotd.golden", "ver:live")
        r = _run_shell(sb, "md-boot-check", ["--dry-run"])
        ck("healthy_boot_ok", r.returncode == 0 and "nothing to do" in r.stderr)

        # 2. crash-looper robotd NRestarts>=3 -> --dry-run exit 3
        loop_units = dict(healthy_units)
        loop_units["robotd.service"] = {"active": "active", "restarts": 3, "since_s": 28}
        sb = _write_sandbox(base / "t2", 30, loop_units, "robotd.golden", "ver:live")
        r = _run_shell(sb, "md-boot-check", ["--dry-run"])
        ck("crashloop_dry_run_3", r.returncode == 3 and "would hand over" in r.stderr)

        # 3. failed unit -> --dry-run exit 3
        fail_units = dict(healthy_units)
        fail_units["configd.service"] = {"active": "failed", "restarts": 1, "since_s": 0}
        sb = _write_sandbox(base / "t3", 30, fail_units, "robotd.golden", "ver:live")
        r = _run_shell(sb, "md-boot-check", ["--dry-run"])
        ck("failed_unit_dry_run_3", r.returncode == 3 and "configd.service" in r.stderr)

        # 4. negative control: operator-stopped unit (inactive, 0 restarts) -> never fires
        stop_units = dict(healthy_units)
        stop_units["btd.service"] = {"active": "inactive", "restarts": 0, "since_s": 0}
        sb = _write_sandbox(base / "t4", 30, stop_units, "robotd.golden", "ver:live",
                            conf="auto_rollback=false\nboot_deadline_s=20\n")
        r = _run_shell(sb, "md-boot-check", ["--dry-run"])
        ck("operator_stopped_no_fire", r.returncode == 0 and "none failed" in r.stderr)

        # 5. uptime guard >600 -> exit 2
        sb = _write_sandbox(base / "t5", 900, loop_units, "robotd.golden", "ver:live")
        r = _run_shell(sb, "md-boot-check", ["--dry-run"])
        ck("uptime_guard_refuses", r.returncode == 2 and "not a boot check" in r.stderr)

        # 6. auto_rollback=false -> declined exit 2, live untouched
        sb = _write_sandbox(base / "t6", 30, loop_units, "robotd.golden", "ver:live",
                            conf="auto_rollback=false\n")
        live_before = (sb["inst"] / "robotd").read_text()
        r = _run_shell(sb, "md-boot-check", [])
        ck("auto_rollback_off_declines", r.returncode == 2
           and (sb["inst"] / "robotd").read_text() == live_before)

        # 7. auto_rollback=true -> rescue swaps live to golden, breadcrumb written
        sb = _write_sandbox(base / "t7", 30, loop_units, "robotd.golden", "ver:live",
                            conf="auto_rollback=true\n")
        r = _run_shell(sb, "md-boot-check", [])
        live_after = (sb["inst"] / "robotd").read_text()
        bc = sb["state"] / "rescued"
        bc_text = bc.read_text() if bc.is_file() else ""
        ck("auto_rollback_swaps_golden", r.returncode == 0
           and live_after == "GOLDEN:robotd.golden" and bc.is_file()
           and "from=" in bc_text and "to=" in bc_text
           and "because=boot check:" in bc_text)

        # 8. negative control: second rescue refused by breadcrumb (loop guard)
        r = _run_shell(sb, "md-boot-rescue", ["--dry-run"])
        ck("breadcrumb_loop_guard", r.returncode == 2 and "previous rescue" in r.stderr)

        # 9. --force bypasses breadcrumb but already-golden declines
        r = _run_shell(sb, "md-boot-rescue", ["--force", "--dry-run"])
        ck("already_golden_declines", r.returncode == 2 and "already golden" in r.stderr)

        # 10. clear breadcrumb + new live -> rescue can act again
        bc.unlink()
        (sb["inst"] / "robotd").write_text("ver:another-bad")
        r = _run_shell(sb, "md-boot-rescue", ["--force", "--dry-run"])
        ck("cleared_breadcrumb_reopens", r.returncode == 0 and "would swap" in r.stderr)

        # 11. missing golden declines
        sb = _write_sandbox(base / "t11", 30, healthy_units, None, "ver:live")
        r = _run_shell(sb, "md-boot-rescue", ["--dry-run"])
        ck("no_golden_declines", r.returncode == 2 and "no golden release" in r.stderr)

        # 12. explicit --reboot invokes stub systemctl reboot
        sb = _write_sandbox(base / "t12", 30, healthy_units, "robotd.golden", "ver:live")
        reboot_log = base / "reboot.log"
        r = _run_shell(sb, "md-boot-rescue", ["--reboot"],
                       extra_env={"MD_BOOT_REBOOT_LOG": str(reboot_log)})
        ck("rescue_reboot_opt_in", r.returncode == 0 and "rebooting onto golden" in r.stderr
           and reboot_log.read_text().strip() == "REBOOT")
        # 13. negative control: without --reboot, no reboot is requested
        sb = _write_sandbox(base / "t13", 30, healthy_units, "robotd.golden", "ver:live")
        reboot_log2 = base / "reboot2.log"
        r = _run_shell(sb, "md-boot-rescue", [],
                       extra_env={"MD_BOOT_REBOOT_LOG": str(reboot_log2)})
        ck("rescue_no_reboot_by_default", r.returncode == 0 and not reboot_log2.exists())

    f = render_files()
    ck("members_exclude_padd_updaterd",
       all(x not in MEMBERS for x in EXCLUDED) and "robotd.service" in MEMBERS)
    ck("unit_conflicts_shutdown", "Conflicts=shutdown.target" in f["service"])
    ck("oneshot_no_install_section", not any(
        line.strip() == "[Install]" for line in f["service"].splitlines()
        if not line.lstrip().startswith("#")))
    ck("timer_1s_after_boot", "OnBootSec=1s" in f["timer"])
    ck("conf_default_off", "auto_rollback=false" in f["conf"])
    ck("rescue_atomic_rename", "mv -fT" in f["rescue"])
    ck("rescue_key_value_breadcrumb", "because=" in f["rescue"] and "from=" in f["rescue"])

    ok = sum(1 for _, c in checks if c)
    return {"ok": ok, "total": len(checks), "all_pass": ok == len(checks),
            "checks": [{"name": n, "pass": c} for n, c in checks]}


def import_clients():
    import md_control69_clients as c
    return c


def board_check() -> dict:
    """Read-only board assessment of the actual fanhao flash-path gap."""
    c = import_clients()
    cmd = (
        "echo ACTIVE=$(systemctl is-active robotd 2>&1); "
        "echo EXEC=$(systemctl show robotd -p ExecStart --value); "
        "echo UPDATERD=$(systemctl show updaterd -p ActiveState --value); "
        "echo GOLDEN=$(readlink /opt/robot/fanhao/golden 2>/dev/null || echo NONE); "
        "echo BOOTCHECK=$(sha256sum /usr/local/sbin/robot-boot-check 2>/dev/null | cut -d' ' -f1); "
        "echo RESCUE=$(sha256sum /usr/local/sbin/robot-rescue 2>/dev/null | cut -d' ' -f1); "
        "echo LIVE_SHA=$(sha256sum /opt/robot/fanhao/robotd 2>/dev/null | cut -d' ' -f1); "
        "echo MD_BOOT_CHECK=$(test -x /usr/local/sbin/md-boot-check && echo YES || echo NO); "
        "echo MD_GOLDEN=$(test -L /opt/robot/fanhao/golden && echo YES || echo NO); "
        "echo MD_CONF=$(cat /etc/robot/md-boot-recovery.conf 2>/dev/null | tr '\\n' ';'); "
        'for u in robotd.service configd.service btd.service; do '
        'echo "UNIT:$u:active=$(systemctl show -p ActiveState --value $u)"; '
        'echo "UNIT:$u:restarts=$(systemctl show -p NRestarts --value $u)"; '
        'echo "UNIT:$u:restart_policy=$(systemctl show -p Restart --value $u)"; done'
    )
    rc, out, err = c.ssh(cmd)
    if rc != 0:
        return {"ok": False, "error": err.strip()}
    kv = {}
    units = {}
    for line in out.splitlines():
        if line.startswith("UNIT:"):
            _, name, rest = line.split(":", 2)
            k, _, v = rest.partition("=")
            units.setdefault(name, {})[k] = v.strip()
        elif "=" in line:
            k, v = line.split("=", 1)
            kv[k] = v.strip()
    fanhao_exec = "/opt/robot/fanhao/robotd" in kv.get("EXEC", "")
    return {
        "ok": True,
        "robotd_active": kv.get("ACTIVE"),
        "robotd_exec": kv.get("EXEC"),
        "robotd_live_sha": kv.get("LIVE_SHA"),
        "updaterd_active": kv.get("UPDATERD"),
        "official_boot_check_sha": kv.get("BOOTCHECK"),
        "official_rescue_sha": kv.get("RESCUE"),
        "fanhao_golden": kv.get("GOLDEN"),
        "fanhao_golden_published": kv.get("GOLDEN", "NONE") != "NONE",
        "md_boot_check_installed": kv.get("MD_BOOT_CHECK") == "YES",
        "md_conf": kv.get("MD_CONF", ""),
        "units": units,
        # 恒 false：官方 robot-rescue 只切 /opt/robot/daemon/current，本板 robotd 不经过它；
        # 本工具的安装状态由 md_boot_check_installed / fanhao_golden_published 单独表达。
        "official_net_covers_fanhao_flash": False,
        "gap": ("official robot-rescue swaps /opt/robot/daemon/current only, "
                "while robotd.service execs /opt/robot/fanhao/robotd; "
                "closed by md_boot_recovery_net.py when md_boot_check_installed "
                "and fanhao_golden_published are true")
               if fanhao_exec else "robotd exec path changed; re-verify membership",
    }


def board_apply(do_install: bool) -> dict:
    """Install or remove the net. Never flips auto_rollback to true, never touches robotd."""
    c = import_clients()
    f = render_files()
    if not do_install:
        script = (
            "systemctl disable --now " + TIMER + " >/dev/null 2>&1 || true; "
            "rm -f " + CHECK_BIN + " " + RESCUE_BIN + " "
            "/etc/systemd/system/" + SERVICE + " /etc/systemd/system/" + TIMER + " "
            "/etc/robot/md-boot-recovery.conf; "
            "systemctl daemon-reload; echo REMOVED"
        )
    else:
        b64 = {k: __import__("base64").b64encode(v.encode()).decode() for k, v in f.items()}
        script = (
            "set -e\n"
            "install -d -m 755 /usr/local/sbin /etc/systemd/system /etc/robot\n"
            f"printf '%s' '{b64['check']}' | base64 -d > {CHECK_BIN}\n"
            f"printf '%s' '{b64['rescue']}' | base64 -d > {RESCUE_BIN}\n"
            f"chmod 755 {CHECK_BIN} {RESCUE_BIN}\n"
            f"printf '%s' '{b64['service']}' | base64 -d > /etc/systemd/system/{SERVICE}\n"
            f"printf '%s' '{b64['timer']}' | base64 -d > /etc/systemd/system/{TIMER}\n"
            "if [ ! -f " + CONF + " ]; then\n"
            f"  printf '%s' '{b64['conf']}' | base64 -d > {CONF}\n"
            "fi\n"
            "systemctl daemon-reload\n"
            "systemctl disable --now " + TIMER + " >/dev/null 2>&1 || true\n"
            "systemctl enable " + TIMER + "\n"
            "echo INSTALLED\n"
            "systemctl is-enabled " + TIMER + "\n"
            "grep -c auto_rollback=false " + CONF + "\n"
        )
    rc, out, err = c.sudo_sh(script, timeout=90)
    return {"ok": rc == 0, "rc": rc, "out": out.strip(), "err": err.strip()}


def board_publish_golden(sha: str | None, dry_run: bool) -> dict:
    """Publish /opt/robot/fanhao/golden -> verified backup or live binary by sha prefix."""
    c = import_clients()
    if sha and any(ch not in "0123456789abcdefABCDEF" for ch in sha):
        return {"ok": False, "error": "INVALID_SHA"}
    rc, out, err = c.ssh(
        "echo LIVE=$(sha256sum /opt/robot/fanhao/robotd | cut -d' ' -f1); "
        "for f in /opt/robot/fanhao/robotd.bak-* /opt/robot/fanhao/robotd.original; do "
        "[ -f \"$f\" ] && echo \"BAK:$(sha256sum \"$f\" | cut -d' ' -f1):$(basename \"$f\")\"; done"
    )
    if rc != 0:
        return {"ok": False, "error": err.strip()}
    rows = []
    for line in out.splitlines():
        if line.startswith("BAK:"):
            _, h, name = line.split(":", 2)
            rows.append((h, name))
    target = sha or None
    if target is None:
        return {"ok": False, "error": "SHA_REQUIRED", "candidates": rows[:30]}
    matches = [name for h, name in rows if h.startswith(target.lower())]
    if not matches:
        return {"ok": False, "error": "NO_MATCHING_BACKUP", "prefix": target,
                "candidates": rows[:30]}
    chosen = matches[-1]  # latest timestamped backup with this sha
    if dry_run:
        return {"ok": True, "dry_run": True, "chosen": chosen, "sha_prefix": target}
    script = (
        "set -e\n"
        "cd /opt/robot/fanhao\n"
        f"ln -sfn '{chosen}' /opt/robot/fanhao/.golden.tmp\n"
        "mv -fT /opt/robot/fanhao/.golden.tmp /opt/robot/fanhao/golden\n"
        "readlink /opt/robot/fanhao/golden\n"
    )
    prc, pout, perr = c.sudo_sh(script, timeout=60)
    return {"ok": prc == 0, "chosen": chosen, "link": pout.strip(), "err": perr.strip()}


def board_clear_breadcrumb() -> dict:
    """Only call after a verified stable flash (exe==disk==expected sha, daemon settled)."""
    c = import_clients()
    rc, out, err = c.sudo_sh(
        f"rm -f {STATE_DIR}/rescued && echo CLEARED", timeout=30)
    return {"ok": rc == 0, "out": out.strip(), "err": err.strip()}


def main() -> int:
    ap = argparse.ArgumentParser(description="fanhao flash-path boot recovery net")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--check", action="store_true", help="read-only board gap assessment")
    ap.add_argument("--apply", action="store_true", help="install units/scripts (auto_rollback stays off)")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--publish-golden", action="store_true", help="publish golden symlink from verified backup")
    ap.add_argument("--clear-breadcrumb", action="store_true")
    ap.add_argument("--sha", help="sha256 prefix of the golden robotd binary")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        res = selftest()
        if a.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            for c in res["checks"]:
                print(f"  [{'PASS' if c['pass'] else 'FAIL'}] {c['name']}")
            print(f"SELFTEST {res['ok']}/{res['total']} "
                  f"{'ALL_PASS' if res['all_pass'] else 'FAILED'}")
        return 0 if res["all_pass"] else 1
    if a.check:
        res = board_check()
    elif a.apply:
        res = board_apply(True)
    elif a.remove:
        res = board_apply(False)
    elif a.publish_golden:
        res = board_publish_golden(a.sha, a.dry_run)
    elif a.clear_breadcrumb:
        res = board_clear_breadcrumb()
    else:
        ap.print_help()
        return 2
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
