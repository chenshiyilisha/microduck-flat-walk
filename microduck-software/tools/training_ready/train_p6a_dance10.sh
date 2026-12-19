#!/usr/bin/env bash
# P6a Dance10: install the five Ley-WL recipes into live package if needed,
# then launch via the generic trainer. Same standard as P6b/P6c.
# Recipe source: Ley-WL/microduck-rl@4a4a34a (docs/dance10-training.md).
# Simulation-only upstream: v5 deployment on real hardware was NOT accepted.
set -euo pipefail
TR_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$TR_DIR/_lib.sh"

echo "=== P6a Dance10 (dance10 task install + train) ==="
if ! "$TR_PY" tools/training_ready/install_p6a_dance.py > "$TR_OUT/install_p6a_check.log" 2>&1; then
  if [ "${AUTO_INSTALL:-1}" = "1" ]; then
    echo "[install] dance10 tasks not in live package; installing with backup"
    "$TR_PY" tools/training_ready/install_p6a_dance.py --apply
  else
    echo "[install] NOT ready; run install_p6a_dance.py --apply (or set AUTO_INSTALL=1)" >&2
    tail -20 "$TR_OUT/install_p6a_check.log" >&2
    exit 1
  fi
else
  echo "[install] dance10 tasks already present"
fi

# v1..v5 from upstream; v5 (resilient) is the full-amplitude final recipe.
DANCE_TASK="${DANCE_TASK:-Mjlab-Dance10Resilient-Flat-MicroDuck-HD1910}"
case "$DANCE_TASK" in
  Mjlab-Dance10-Flat-MicroDuck-HD1910)          DANCE_ITERS=1000 ;;
  Mjlab-Dance10Stable-Flat-MicroDuck-HD1910)    DANCE_ITERS=400 ;;
  Mjlab-Dance10Recovery-Flat-MicroDuck-HD1910)  DANCE_ITERS=400 ;;
  Mjlab-Dance10Expressive-Flat-MicroDuck-HD1910) DANCE_ITERS=800 ;;
  Mjlab-Dance10Resilient-Flat-MicroDuck-HD1910) DANCE_ITERS=1000 ;;
  *) echo "[recipe] unknown DANCE_TASK=$DANCE_TASK" >&2; exit 2 ;;
esac

SEEDS="${SEEDS:-42 11 22}"
ENVS="${ENVS:-4096}"
ITERS="${ITERS:-$DANCE_ITERS}"
export SEEDS ENVS ITERS
echo "[recipe] task=$DANCE_TASK iters=$ITERS (upstream v5: 24s episode, no amplitude ramp)"

exec bash "$TR_DIR/train_live_task.sh" "$DANCE_TASK" "${RUN_BASE:-dance10}"
