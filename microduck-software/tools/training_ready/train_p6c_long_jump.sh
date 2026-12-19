#!/usr/bin/env bash
# P6c LongJump (flat, no hardware gate): install playground task if needed, train.
# PlatformJump needs a physical jump rig and is deliberately NOT launched here.
set -euo pipefail
TR_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$TR_DIR/_lib.sh"

echo "=== P6c LongJump (flat) ==="
if ! "$TR_PY" tools/training_ready/install_p6_tasks.py > "$TR_OUT/install_p6_check.log" 2>&1; then
  if [ "${AUTO_INSTALL:-1}" = "1" ]; then
    echo "[install] installing running/long_jump tasks with backup"
    "$TR_PY" tools/training_ready/install_p6_tasks.py --apply
  else
    echo "[install] NOT ready; run install_p6_tasks.py --apply" >&2
    tail -20 "$TR_OUT/install_p6_check.log" >&2
    exit 1
  fi
else
  echo "[install] tasks already present"
fi

SEEDS="${SEEDS:-42 11 22}"
ENVS="${ENVS:-4096}"
ITERS="${ITERS:-12000}"
export SEEDS ENVS ITERS

exec bash "$TR_DIR/train_live_task.sh" Mjlab-LongJump-MicroDuck "${RUN_BASE:-longjump}"
