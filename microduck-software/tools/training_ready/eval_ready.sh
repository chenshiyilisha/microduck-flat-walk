#!/usr/bin/env bash
# Ready-to-run evaluation commands, one per training line. Does not train.
# Usage:
#   bash tools/training_ready/eval_ready.sh ground_pick <ckpt>
#   bash tools/training_ready/eval_ready.sh tracking <ckpt>
#   bash tools/training_ready/eval_ready.sh joy <ckpt>
#   bash tools/training_ready/eval_ready.sh skills Mjlab-Spin-Flat-MicroDuck <ckpt>
#   bash tools/training_ready/eval_ready.sh skills Mjlab-Spin-Flat-MicroDuck --onnx <file>
#   bash tools/training_ready/eval_ready.sh sym <evidence_dir>
#   DRY_RUN=1 ... prints the command instead of running it.
set -euo pipefail
TR_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$TR_DIR/_lib.sh"

LINE="${1:-}"
shift || true
DRY_RUN="${DRY_RUN:-0}"

run() {
  echo "[eval] $*"
  if [ "$DRY_RUN" = "1" ]; then echo "[dry-run] not executed"; return 0; fi
  "$@"
}

case "$LINE" in
  sym)
    EVID="${1:-E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/sym-pilot-20261219}"
    run "$TR_PY" tools/gate_sym_pilot.py "$EVID" --json-out "$TR_OUT/sym_verdict.json"
    ;;
  ground_pick)
    CKPT="${1:?checkpoint required}"
    run "$TR_PY" tools/hd1910/eval_ground_pick.py --checkpoint "$CKPT" \
      --envs 64 --seeds 3 --device cuda:0 \
      --json "$TR_OUT/groundpick_eval_$(date +%m%d_%H%M).json"
    ;;
  tracking)
    CKPT="${1:?checkpoint required}"
    run "$TR_PY" tools/eval_tracking.py --task Mjlab-Velocity-Flat-MicroDuck \
      --checkpoint "$CKPT" --num-envs 32 --seconds 8 --device cuda:0 \
      --plant hd1910_kp8 --solver-iters 100 --solver-ls 50 \
      --seed 11 --require-baseline \
      --out "$TR_OUT/tracking_eval_$(date +%m%d_%H%M).json"
    ;;
  joy)
    CKPT="${1:?checkpoint required}"
    run "$TR_PY" tools/eval_joy_in_sim.py --checkpoint "$CKPT" \
      --num-envs 512 --seconds 8 --device cuda:0 --plant hd1910_kp8 \
      --out "$TR_OUT/joy_eval_$(date +%m%d_%H%M).json"
    ;;
  skills)
    TASK="${1:?registered task required}"
    shift
    run "$TR_PY" tools/hd1910/eval_roller_onnx.py --task "$TASK" "$@" \
      --envs 64 --seeds 3 --device cuda:0 \
      --json "$TR_OUT/skills_${TASK}_$(date +%m%d_%H%M).json"
    ;;
  running)
    CKPT="${1:?checkpoint required}"
    echo "[eval] running uses playground evaluator; supply the installed playground path if import fails"
    run "$TR_PY" .upstream/playground/scripts/evaluate_running_checkpoint.py \
      --checkpoint "$CKPT" --device cuda:0
    ;;
  hop)
    RUN_DIR="${1:?run-dir required}"
    echo "[eval] hop: HD1910 35mm band (25-35mm), upstream ranking evaluator"
    run "$TR_PY" tools/training_ready/eval_hop_ready.py \
      --run-dir "$RUN_DIR" --num-envs 64 --device cuda:0 \
      --out "$TR_OUT/hop_eval_$(date +%m%d_%H%M).json"
    ;;
  *)
    echo "usage: $0 {sym|ground_pick|tracking|joy|skills|running|hop} [args...]" >&2
    exit 2
    ;;
esac
