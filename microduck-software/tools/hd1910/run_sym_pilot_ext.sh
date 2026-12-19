#!/bin/bash
# Symmetry pilot EXTENSION: add 2 TRAIN seeds per arm (3 -> 5 total).
# Pre-registered contract (written BEFORE running, see verdict doc):
#   * New seeds are FIXED at 7 and 101, chosen before looking at any result.
#   * Recipe is byte-identical to run_sym_pilot.sh: 1024 envs x 2000 iters,
#     eval seed fixed at 11, 32 envs x 8s, plant hd1910_kp8, cmd vx=0.4.
#   * THRESHOLDS ARE NOT CHANGED. We do NOT drop err_yaw from the gate because
#     it went red. We add samples so a single checkpoint cannot decide verdict.
#   * "Conclusive" is operationally defined as leave-one-out stability: the
#     verdict must not flip when any single seed is removed from an arm.
# Local 4070 only. No cloud. No physical robot.
set -u
cd /e/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software || exit 1

EVID="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/sym-pilot-20261219"
PY=".venv-mjlab/Scripts/python.exe"
mkdir -p "$EVID"

for ARM in augmented control; do
  for SEED in 7 101; do
    if [ "$ARM" = "augmented" ]; then PREFIX=aug; else PREFIX=ctl; fi
    TAG="${PREFIX}_s${SEED}"
    RUN="sym_${TAG}_1219"
    mkdir -p "$EVID/$TAG"
    if [ -s "$EVID/$TAG/eval.json" ]; then
      echo "===== SKIP $TAG (eval.json exists) $(date +%H:%M:%S) =====" | tee -a "$EVID/batch_ext.log"
      continue
    fi
    echo "===== TRAIN $TAG arm=$ARM seed=$SEED $(date +%H:%M:%S) =====" | tee -a "$EVID/batch_ext.log"

    MSYS_NO_PATHCONV=1 "$PY" tools/train_symmetry_variant.py \
      --sym-arm "$ARM" --task Mjlab-Velocity-Flat-MicroDuck \
      --env.scene.num-envs 1024 --agent.max-iterations 2000 \
      --agent.save-interval 500 --agent.seed "$SEED" --gpu-ids '[0]' \
      --agent.logger tensorboard --agent.run-name "$RUN" \
      --meta-out "$EVID/$TAG/meta.json" \
      > "$EVID/$TAG/train.log" 2>&1
    TRAIN_RC=$?
    echo "  train rc=$TRAIN_RC $(date +%H:%M:%S)" | tee -a "$EVID/batch_ext.log"
    if [ "$TRAIN_RC" -ne 0 ]; then
      echo "  TRAIN FAILED for $TAG; aborting batch" | tee -a "$EVID/batch_ext.log"
      tail -20 "$EVID/$TAG/train.log" | tee -a "$EVID/batch_ext.log"
      exit 1
    fi

    CKPT=$(find logs/rsl_rl -path "*${RUN}*" -name 'model_*.pt' 2>/dev/null | sort -V | tail -1)
    echo "  ckpt=$CKPT" | tee -a "$EVID/batch_ext.log"
    if [ -z "$CKPT" ]; then
      echo "  NO FINAL CKPT for $TAG; aborting batch" | tee -a "$EVID/batch_ext.log"
      exit 1
    fi

    MSYS_NO_PATHCONV=1 "$PY" tools/eval_velocity_in_sim.py \
      --checkpoint "$CKPT" --num-envs 32 --seconds 8.0 --device cuda:0 \
      --cmd-vx 0.4 --cmd-vy 0.0 --cmd-wz 0.0 --plant hd1910_kp8 --seed 11 \
      --out "$EVID/$TAG/eval.json" > "$EVID/$TAG/eval.log" 2>&1
    echo "  eval rc=$? json=$([ -s "$EVID/$TAG/eval.json" ] && echo yes || echo no)" | tee -a "$EVID/batch_ext.log"
  done
done
echo "===== ALL 4 EXTENSION RUNS DONE $(date +%H:%M:%S) =====" | tee -a "$EVID/batch_ext.log"
