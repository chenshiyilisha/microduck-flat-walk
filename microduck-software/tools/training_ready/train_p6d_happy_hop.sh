#!/usr/bin/env bash
# P6d Happy Hop style vertical hop: install chenp9527/microduck-jump tasks if
# needed, then launch the HD1910 35 mm variant via the generic trainer.
# Same standard as P6b/P6c. The XL330 .pt/.onnx are NOT used as warm-start.
set -euo pipefail
TR_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$TR_DIR/_lib.sh"

echo "=== P6d Happy Hop (hop task install + train) ==="
if ! "$TR_PY" tools/training_ready/install_p6d_hop.py > "$TR_OUT/install_p6d_check.log" 2>&1; then
  if [ "${AUTO_INSTALL:-1}" = "1" ]; then
    echo "[install] hop tasks not in live package; installing with backup"
    "$TR_PY" tools/training_ready/install_p6d_hop.py --apply
  else
    echo "[install] NOT ready; run install_p6d_hop.py --apply (or set AUTO_INSTALL=1)" >&2
    tail -20 "$TR_OUT/install_p6d_check.log" >&2
    exit 1
  fi
else
  echo "[install] hop tasks already present"
fi

# Default is the HD1910/kp8 35 mm variant; upstream 60 mm task kept for parity.
HOP_TASK="${HOP_TASK:-Mjlab-HD1910HappyHop-Flat-MicroDuck}"
if [ -n "${WARM_CKPT:-}" ]; then
  echo "[warm] refusing XL330 warm-start for HD1910 hop; unset WARM_CKPT" >&2
  exit 2
fi

SEEDS="${SEEDS:-42 11 22}"
ENVS="${ENVS:-4096}"
ITERS="${ITERS:-2000}"
export SEEDS ENVS ITERS
echo "[recipe] task=$HOP_TASK target=0.035m impact_weight=-1.0 (upstream -0.15 was ignored)"

exec bash "$TR_DIR/train_live_task.sh" "$HOP_TASK" "${RUN_BASE:-happyhop}"
