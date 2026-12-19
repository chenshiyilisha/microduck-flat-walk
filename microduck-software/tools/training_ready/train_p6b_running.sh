#!/usr/bin/env bash
# P6b Running: install playground task if needed, then launch via generic trainer.
# Recipe comes from .upstream/duckemw/pg_running_policy_summary.md (iter 12,195).
# simulation-only upstream: reaching the speed target here is NOT hardware proof.
set -euo pipefail
TR_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$TR_DIR/_lib.sh"

echo "=== P6b Running (playground -> live task install + train) ==="
if ! "$TR_PY" tools/training_ready/install_p6_tasks.py > "$TR_OUT/install_p6_check.log" 2>&1; then
  if [ "${AUTO_INSTALL:-1}" = "1" ]; then
    echo "[install] running/long_jump tasks not in live package; installing with backup"
    "$TR_PY" tools/training_ready/install_p6_tasks.py --apply
  else
    echo "[install] NOT ready; run install_p6_tasks.py --apply (or set AUTO_INSTALL=1)" >&2
    tail -20 "$TR_OUT/install_p6_check.log" >&2
    exit 1
  fi
else
  echo "[install] running/long_jump tasks already present"
fi

# Winning stage-1 recipe from pg_running_policy_summary.md lines 26-34.
export MICRODUCK_RUNNING_TARGET_MAX_SPEED="${MICRODUCK_RUNNING_TARGET_MAX_SPEED:-2.2}"
export MICRODUCK_RUNNING_SPEED_CAP="${MICRODUCK_RUNNING_SPEED_CAP:-2.4}"
export MICRODUCK_RUNNING_ACTION_RATE_WEIGHT="${MICRODUCK_RUNNING_ACTION_RATE_WEIGHT:--0.10}"
export MICRODUCK_RUNNING_HIGH_SPEED_STAGE_INTERVAL="${MICRODUCK_RUNNING_HIGH_SPEED_STAGE_INTERVAL:-750}"
export MICRODUCK_RUNNING_FORWARD_PROGRESS_WEIGHT="${MICRODUCK_RUNNING_FORWARD_PROGRESS_WEIGHT:-5.0}"
export MICRODUCK_RUNNING_ENABLE_SYMMETRY="${MICRODUCK_RUNNING_ENABLE_SYMMETRY:-0}"
export MICRODUCK_RUNNING_ENABLE_HEADING_FEEDBACK="${MICRODUCK_RUNNING_ENABLE_HEADING_FEEDBACK:-0}"

echo "[recipe] target_max=$MICRODUCK_RUNNING_TARGET_MAX_SPEED speed_cap=$MICRODUCK_RUNNING_SPEED_CAP stage_interval=$MICRODUCK_RUNNING_HIGH_SPEED_STAGE_INTERVAL"

SEEDS="${SEEDS:-42 11 22}"
ENVS="${ENVS:-4096}"
ITERS="${ITERS:-12195}"
export SEEDS ENVS ITERS

exec bash "$TR_DIR/train_live_task.sh" Mjlab-Running-Flat-MicroDuck "${RUN_BASE:-running}"
