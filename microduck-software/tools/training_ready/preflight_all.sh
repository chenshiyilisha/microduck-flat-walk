#!/usr/bin/env bash
# Read-only readiness report for every planned training line. Never trains,
# never changes plant, never touches the robot. Launcher lines are invoked with
# DRY_RUN=1 + AUTO_INSTALL=0 so this report can never start a GPU job.
set -uo pipefail
TR_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$TR_DIR/_lib.sh"

cd "$TR_ROOT" || exit 1
echo "=== training readiness report $(date '+%Y-%m-%d %H:%M:%S') ==="

echo
echo "--- plant gate ---"
"$TR_PY" tools/hd1910/apply_to_live.py --check 2>&1 | head -6 || true

echo
echo "--- CUDA ---"
"$TR_PY" -c "import torch; print('cuda_available', torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'n/a')" 2>&1 | tail -2 || true

echo
echo "--- LIVE registered tasks (directly launchable) ---"
for T in \
  Mjlab-Velocity-Flat-MicroDuck \
  Mjlab-VelStand-Flat-MicroDuck \
  Mjlab-JoySmoothPD-Flat-MicroDuck \
  Mjlab-Roulade-Flat-MicroDuck \
  Mjlab-BallKick-Flat-MicroDuck \
  Mjlab-Spin-Flat-MicroDuck \
  Mjlab-Velocity-Swizzle-MicroDuck; do
  if tr_task_check "$T" >/dev/null 2>&1; then printf "  READY     %s\n" "$T"; else printf "  MISSING   %s\n" "$T"; fi
done

echo
echo "--- P6 installers (read-only verify) ---"
for I in install_p6_tasks.py install_p6a_dance.py install_p6d_hop.py; do
  if "$TR_PY" "tools/training_ready/$I" --verify-only >/dev/null 2>&1; then
    printf "  READY     %s\n" "$I"
  else
    printf "  NOT_READY %s\n" "$I"
  fi
done

echo
echo "--- P6 task ids ---"
for T in \
  Mjlab-Running-Flat-MicroDuck \
  Mjlab-RunningFlight-Flat-MicroDuck \
  Mjlab-LongJump-MicroDuck \
  Mjlab-Dance10-Flat-MicroDuck-HD1910 \
  Mjlab-Dance10Stable-Flat-MicroDuck-HD1910 \
  Mjlab-Dance10Recovery-Flat-MicroDuck-HD1910 \
  Mjlab-Dance10Expressive-Flat-MicroDuck-HD1910 \
  Mjlab-Dance10Resilient-Flat-MicroDuck-HD1910 \
  Mjlab-Hop-Flat-MicroDuck \
  Mjlab-HD1910HappyHop-Flat-MicroDuck; do
  if tr_task_check "$T" >/dev/null 2>&1; then printf "  READY     %s\n" "$T"; else printf "  MISSING   %s\n" "$T"; fi
done

echo
echo "--- launcher dry-runs (never start training) ---"
if DRY_RUN=1 SMOKE=1 bash "$TR_DIR/train_live_task.sh" Mjlab-Spin-Flat-MicroDuck drycheck >/dev/null 2>&1; then
  printf "  READY     train_live_task.sh\n"
else
  printf "  CHECK     train_live_task.sh\n"
fi
for S in train_p6b_running.sh train_p6c_long_jump.sh train_p6a_dance10.sh train_p6d_happy_hop.sh; do
  if DRY_RUN=1 SMOKE=1 AUTO_INSTALL=0 bash "$TR_DIR/$S" >/dev/null 2>&1; then
    printf "  READY     %s\n" "$S"
  else
    printf "  CHECK     %s (see per-line dry-run)\n" "$S"
  fi
done

echo
echo "--- evaluation tools ---"
for F in \
  tools/gate_sym_pilot.py \
  tools/hd1910/eval_ground_pick.py \
  tools/eval_tracking.py \
  tools/eval_joy_in_sim.py \
  tools/hd1910/eval_roller_onnx.py \
  tools/training_ready/eval_hop_ready.py; do
  [ -f "$F" ] && printf "  PRESENT   %s\n" "$F" || printf "  MISSING   %s\n" "$F"
done

echo
echo "Report only. No training, no board write, no intent/torque."
