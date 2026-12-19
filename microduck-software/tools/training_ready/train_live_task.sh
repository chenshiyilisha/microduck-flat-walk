#!/usr/bin/env bash
# Generic launcher for tasks ALREADY registered in the live mjlab package.
# Covers P4a VelStand, P4b JoySmoothPD, P5a Roulade, P5b BallKick,
# P5c Spin, P5d Swizzle. It does NOT switch plant, write to the board,
# send intent/torque, or start anything unless you run it without DRY_RUN=1.
#
# Usage:
#   SMOKE=1 bash tools/training_ready/train_live_task.sh Mjlab-Spin-Flat-MicroDuck
#   SEEDS="42 11 22" ENVS=4096 ITERS=12000 \
#     bash tools/training_ready/train_live_task.sh Mjlab-Spin-Flat-MicroDuck spin
#   DRY_RUN=1 bash tools/training_ready/train_live_task.sh <TASK>   # full preflight, no GPU
#
# Env knobs:
#   ENVS, ITERS, SEEDS, RUN_BASE, EXTRA_ARGS, WARM_CKPT, DRY_RUN, SMOKE
set -euo pipefail
TR_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$TR_DIR/_lib.sh"

TASK="${1:-}"
[ -n "$TASK" ] || { echo "usage: $0 <TASK> [RUN_BASE]" >&2; exit 2; }
RUN_BASE="${2:-${TASK#Mjlab-}}"

ENVS="${ENVS:-4096}"
ITERS="${ITERS:-12000}"
SEEDS="${SEEDS:-42}"
EXTRA_ARGS="${EXTRA_ARGS:-}"
WARM_CKPT="${WARM_CKPT:-}"
SMOKE="${SMOKE:-0}"
DRY_RUN="${DRY_RUN:-0}"

if [ "$SMOKE" = "1" ]; then
  ENVS=64
  ITERS=5
  RUN_BASE="${RUN_BASE}_smoke"
fi

echo "=== training_ready: $TASK ==="
echo "envs=$ENVS iters=$ITERS seeds=[$SEEDS] smoke=$SMOKE dry_run=$DRY_RUN"
echo "warm_ckpt=${WARM_CKPT:-<none>} extra_args=[$EXTRA_ARGS]"

tr_preflight
tr_task_check "$TASK"

if [ "$DRY_RUN" = "1" ]; then
  echo "[dry-run] preflight passed; not launching train.exe"
  exit 0
fi

cd "$TR_ROOT"
SAVE_INTERVAL=250
if [ "$SMOKE" = "1" ]; then SAVE_INTERVAL=5; fi

for SEED in $SEEDS; do
  RUN="${RUN_BASE}_${ENVS}x${ITERS}_s${SEED}_$(date +%m%d_%H%M)"
  tr_write_meta "$RUN" "$TASK" "$ENVS" "$ITERS" "$SEED" "$EXTRA_ARGS" "$WARM_CKPT"

  ARGS=(
    --env.scene.num-envs "$ENVS"
    --env.seed "$SEED"
    --agent.max-iterations "$ITERS"
    --agent.save-interval "$SAVE_INTERVAL"
    --agent.seed "$SEED"
    --gpu-ids '[0]'
    --agent.logger tensorboard
    --agent.experiment-name "$RUN_BASE"
    --agent.run-name "$RUN"
  )

  if [ -n "$WARM_CKPT" ]; then
    # Patch 5 in mdp.py keeps weights/normalizer/optimizer but restarts the
    # step counter and curricula. Verify once on a smoke run before a long job.
    export MICRODUCK_WARM_START=1
    ARGS+=(--agent.resume True --agent.load-checkpoint "$WARM_CKPT")
    echo "[warm] MICRODUCK_WARM_START=1 checkpoint=$WARM_CKPT"
  fi

  LOG="$TR_OUT/train_${RUN}.log"
  echo "[train] RUN=$RUN log=$LOG start=$(date '+%Y-%m-%d %H:%M:%S')"
  set +e
  # EXTRA_ARGS is intentionally word-split, matching tools/train_velocity.sh.
  # shellcheck disable=SC2086
  "$TR_TRAIN" "$TASK" "${ARGS[@]}" $EXTRA_ARGS > "$LOG" 2>&1
  RC=$?
  set -e
  ITERS_LOGGED="$(grep -c 'Learning iteration' "$LOG" 2>/dev/null || echo 0)"
  echo "[train] rc=$RC iterations_logged=$ITERS_LOGGED"
  if [ "$RC" -ne 0 ]; then
    echo "[train] FAILED; last 30 lines of $LOG:" >&2
    tail -30 "$LOG" >&2
    exit "$RC"
  fi
done

echo "=== done; logs/meta under $TR_OUT ==="
echo "Next: pick the newest model_*.pt under logs/rsl_rl for this run and run tools/training_ready/eval_ready.sh"
