#!/usr/bin/env bash
# 评估一个 yaw 变体 checkpoint + 跑 P3 判决门（3 seed, kp8 基线）。
# 用法:
#   bash tools/hd1910/eval_yaw_variant.sh <run_dir> <tag> [ckpt]
#   run_dir: logs/rsl_rl/microduck_velocity_hd1910/<run_name>
#   tag:     证据子目录名, 例 yaw012
#   ckpt:    可选, 默认 model_4498.pt
# 评估口径与 12-16 heading A/B 完全一致:
#   32 env x 8s, cmd 0.4/0/0, plant hd1910_kp8, cuda:0, seed 11/22/33
set -euo pipefail
cd "$(dirname "$0")/../.."
PY=.venv-mjlab/Scripts/python.exe
RUN_DIR="${1:?need run_dir}"
TAG="${2:?need tag}"
CKPT="${3:-model_4498.pt}"
# Python Path() needs a Windows drive path here; Git Bash /e/... resolves to a relative path.
EVID="/e/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/yaw-balance-20261218/${TAG}"
EVID_WIN="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/yaw-balance-20261218/${TAG}"
mkdir -p "$EVID"

CKPT_PATH="logs/rsl_rl/microduck_velocity_hd1910/${RUN_DIR}/${CKPT}"
if [ ! -f "$CKPT_PATH" ]; then
  echo "FAIL: missing $CKPT_PATH" >&2
  exit 1
fi
echo "== eval $TAG: $CKPT_PATH =="
for S in 11 22 33; do
  "$PY" tools/eval_velocity_in_sim.py \
    --checkpoint "$CKPT_PATH" \
    --num-envs 32 --seconds 8.0 --device cuda:0 \
    --cmd-vx 0.4 --cmd-vy 0.0 --cmd-wz 0.0 \
    --plant hd1910_kp8 --seed "$S" \
    --out "$EVID_WIN/s${S}.json" > "$EVID/s${S}.log" 2>&1
  echo "  seed $S done"
done

echo "== gate P3 (kp8 baseline) =="
set +e
"$PY" tools/gate_p3_yaw.py --baseline-set kp8 --json-out "$EVID/gate.json" "$EVID"/s11.json "$EVID"/s22.json "$EVID"/s33.json \
  > "$EVID/gate.log" 2>&1
RC=$?
set -e
cat "$EVID/gate.log"
echo "GATE_RC=$RC  (0=all pass, 1=gate red, 2=provisional, 3=integrity red)"
echo "evidence -> $EVID"
exit "$RC"
