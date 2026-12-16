#!/usr/bin/env bash
# Queued heading command-loop A/B, 2026-12-16.
# Waits for the currently running symmetry pilot (all legs) to exit, then runs
# two 1024-env x 1500-iteration arms from the SAME checkpoint on hd1910_kp8.
# Single variable: commands.twist.rel_heading_envs = 0.0 vs 0.30.
# Both arms share ang_vel_z=+-0.5 and carry NO heading reward terms.
# Offline GPU only: zero board write / intent / torque / HOME / 0x0B.
set -euo pipefail

ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
SW="$ROOT/microduck-software"
PY="$SW/.venv-mjlab/Scripts/python.exe"
EVID="$ROOT/.workbuddy/evidence/heading-ab-20261216"
RUNROOT="$SW/logs/rsl_rl/microduck_velocity_hd1910"
TASK="Mjlab-Velocity-Flat-MicroDuck"
mkdir -p "$EVID"

cd "$SW" || exit 2
export MSYS_NO_PATHCONV=1

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$EVID/queue.log"; }

# --- wait for the whole existing pilot, not just the current leg ------------
# Only Bash-rooted pilot processes count. The first version matched the
# PowerShell *query* itself, saw it exit immediately, and launched the A/B early
# while the real pilot was still training. Name filter + command substring fixes it.
win_pid="$(powershell.exe -NoProfile -Command "\$p = Get-CimInstance Win32_Process | Where-Object { \$_.Name -eq 'bash.exe' -and \$_.CommandLine -like '*.workbuddy/scripts/microduck-training/run_symmetry_pilot_20261214.sh*' } | Sort-Object ProcessId | Select-Object -First 1; if (\$p) { \$p.ProcessId }" 2>/dev/null | tr -d '\r')"
if [ -n "$win_pid" ]; then
  log "waiting for symmetry pilot root PID $win_pid to exit"
  powershell.exe -NoProfile -Command "Wait-Process -Id $win_pid -ErrorAction SilentlyContinue" || true
  log "pilot root PID $win_pid exited"
else
  # Fail closed: if no root was found but any pilot Python process is alive,
  # never start the A/B. (PowerShell query self-match is excluded by Name.)
  pilot_py="$(powershell.exe -NoProfile -Command "\$p = Get-CimInstance Win32_Process | Where-Object { \$_.Name -like '*python*' -and \$_.CommandLine -like '*sympilot_base_s11_ab3s1215*' } | Select-Object -First 1; if (\$p) { \$p.ProcessId }" 2>/dev/null | tr -d '\r')"
  if [ -n "$pilot_py" ]; then
    log "FAIL: no pilot root PID found but pilot python PID $pilot_py is alive; refusing to launch"
    exit 9
  fi
  log "no symmetry pilot process found; GPU window is clear"
fi

# Respect the project's training window: workdays stop at 17:30, resume 08:00.
hour="$(date +%H)"
if [ "$hour" -ge 17 ] || [ "$hour" -lt 8 ]; then
  if [ "$hour" -lt 8 ]; then
    target="$(date -d "today 08:00:00" +%s)"
  else
    target="$(date -d "tomorrow 08:00:00" +%s)"
  fi
  delay=$((target - $(date +%s)))
  if [ "$delay" -gt 0 ]; then
    log "outside training window; holding $delay s until $(date -d "@$target" '+%F %T')"
    sleep "$delay"
  fi
fi

# --- arm runner -------------------------------------------------------------
run_arm() {
  local arm="$1" rel="$2"
  local run="head_ab_${arm}_1216"
  local logfile="$EVID/train_${run}.log"
  if ls -d "$RUNROOT"/*_"$run" >/dev/null 2>&1; then
    log "FAIL: run dir for $run already exists; refusing to overwrite"
    return 2
  fi
  if ps -ef | grep -F "$run" | grep -v grep | grep -q train; then
    log "FAIL: training process for $run already alive"
    return 3
  fi

  log "DRY $run rel_heading_envs=$rel"
  "$PY" tools/train_heading_variant.py \
    --rel-heading-envs "$rel" \
    --ang-vel-z-clip 0.5 \
    --task "$TASK" \
    --env.scene.num-envs 1024 \
    --env.seed 42 \
    --env.sim.mujoco.iterations 100 \
    --env.sim.mujoco.ls-iterations 50 \
    --agent.max-iterations 1500 \
    --agent.save-interval 500 \
    --agent.seed 42 \
    --agent.resume True \
    --agent.load-run 2026-11-04_08-38-17_p8ctl_030_1104 \
    --agent.load-checkpoint model_2999.pt \
    --resume-offset 2999 \
    --gpu-ids '[0]' \
    --agent.logger tensorboard \
    --agent.experiment-name microduck_velocity_hd1910 \
    --agent.run-name "$run" \
    --dry-run > "$EVID/dryrun_${run}.log" 2>&1 || { tail -30 "$EVID/dryrun_${run}.log"; return 4; }

  log "START $run envs=1024 iters=1500 from model_2999.pt"
  set +e
  "$PY" tools/train_heading_variant.py \
    --rel-heading-envs "$rel" \
    --ang-vel-z-clip 0.5 \
    --task "$TASK" \
    --env.scene.num-envs 1024 \
    --env.seed 42 \
    --env.sim.mujoco.iterations 100 \
    --env.sim.mujoco.ls-iterations 50 \
    --agent.max-iterations 1500 \
    --agent.save-interval 500 \
    --agent.seed 42 \
    --agent.resume True \
    --agent.load-run 2026-11-04_08-38-17_p8ctl_030_1104 \
    --agent.load-checkpoint model_2999.pt \
    --resume-offset 2999 \
    --gpu-ids '[0]' \
    --agent.logger tensorboard \
    --agent.experiment-name microduck_velocity_hd1910 \
    --agent.run-name "$run" \
    > "$logfile" 2>&1
  local rc=$?
  set -e
  log "DONE $run rc=$rc"
  if [ "$rc" -ne 0 ]; then tail -50 "$logfile"; return "$rc"; fi

  local rd
  rd="$(ls -d "$RUNROOT"/*_"$run" | sort | tail -1)"
  "$PY" tools/hd1910/check_control_arm.py --run-dir "$rd" \
    --expect-abs-envs 1024 --expect-iters 1500 --expect-seed 42 \
    --expect-rel-heading "$rel" --expect-ang-vel-z 0.5 || return 5

  # Negative control: the gate must reject the OTHER arm's rel_heading value.
  local wrong
  if [ "$arm" = "ctl" ]; then wrong=0.30; else wrong=0.0; fi
  if "$PY" tools/hd1910/check_control_arm.py --run-dir "$rd" \
       --expect-abs-envs 1024 --expect-iters 1500 --expect-seed 42 \
       --expect-rel-heading "$wrong" --expect-ang-vel-z 0.5 >/dev/null 2>&1; then
    log "FAIL: gate accepts the wrong rel_heading ($wrong) for $run"
    return 6
  fi
  log "GATE_OK $run ($rd)"
  echo "$rd" > "$EVID/run_dir_${run}.txt"
}

"$PY" tools/hd1910/check_control_arm.py --selftest > "$EVID/gate_selftest.log" 2>&1 || {
  tail -30 "$EVID/gate_selftest.log"; log "FAIL: gate selftest"; exit 7;
}
log "gate selftest ok"

run_arm ctl 0.0
run_arm var 0.30

"$PY" - "$EVID" <<'PY'
import json, pathlib, sys
e = pathlib.Path(sys.argv[1])
out = {
    "created": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
    "experiment": "heading command-loop A/B (single variable rel_heading_envs)",
    "plant": "hd1910_kp8 (live venv default)",
    "checkpoint": "p8ctl_030_1104/model_2999.pt",
    "envs": 1024,
    "iters_each": 1500,
    "seed": 42,
    "ang_vel_z": [-0.5, 0.5],
    "arms": {
        "ctl": {"rel_heading_envs": 0.0, "run": "head_ab_ctl_1216"},
        "var": {"rel_heading_envs": 0.30, "run": "head_ab_var_1216"},
    },
    "boundary": "offline training only; zero board write/intent/torque/HOME/0x0B",
}
(e / "summary.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print("summary ->", e / "summary.json")
PY
log "HEADING_AB_QUEUE_DONE"
