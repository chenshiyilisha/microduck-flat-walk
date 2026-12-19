#!/bin/bash
# Symmetric data-augmentation pilot: 2 arms x 3 TRAIN seeds, from-scratch.
# Discipline: recipe change (symmetry on) => from-zero retrain; 1024 envs x 2000
# iters (exploration tier); eval seed fixed at 11 so cross-seed spread reflects
# TRAIN seed variance only. Nothing physical, local 4070 only.
set -u
cd /e/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software || exit 1

EVID="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/sym-pilot-20261219"
PY=".venv-mjlab/Scripts/python.exe"
mkdir -p "$EVID"

for ARM in augmented control; do
  for SEED in 42 11 22; do
    if [ "$ARM" = "augmented" ]; then PREFIX=aug; else PREFIX=ctl; fi
    TAG="${PREFIX}_s${SEED}"
    RUN="sym_${TAG}_1219"
    mkdir -p "$EVID/$TAG"
    # Resume-friendly: skip a run whose eval.json already exists (checkpoint
    # from a prior successful train is kept; avoids re-spending ~57min).
    if [ -s "$EVID/$TAG/eval.json" ]; then
      echo "===== SKIP $TAG (eval.json exists) $(date +%H:%M:%S) =====" | tee -a "$EVID/batch.log"
      continue
    fi
    echo "===== TRAIN $TAG arm=$ARM seed=$SEED $(date +%H:%M:%S) =====" | tee -a "$EVID/batch.log"

    MSYS_NO_PATHCONV=1 "$PY" tools/train_symmetry_variant.py \
      --sym-arm "$ARM" --task Mjlab-Velocity-Flat-MicroDuck \
      --env.scene.num-envs 1024 --agent.max-iterations 2000 \
      --agent.save-interval 500 --agent.seed "$SEED" --gpu-ids '[0]' \
      --agent.logger tensorboard --agent.run-name "$RUN" \
      --meta-out "$EVID/$TAG/meta.json" \
      > "$EVID/$TAG/train.log" 2>&1
    TRAIN_RC=$?
    echo "  train rc=$TRAIN_RC $(date +%H:%M:%S)" | tee -a "$EVID/batch.log"
    if [ "$TRAIN_RC" -ne 0 ]; then
      echo "  TRAIN FAILED for $TAG; aborting batch" | tee -a "$EVID/batch.log"
      tail -20 "$EVID/$TAG/train.log" | tee -a "$EVID/batch.log"
      exit 1
    fi

    CKPT=$(find logs/rsl_rl -path "*${RUN}*" -name 'model_*.pt' 2>/dev/null | sort -V | tail -1)
    echo "  ckpt=$CKPT" | tee -a "$EVID/batch.log"
    if [ -z "$CKPT" ]; then
      echo "  NO FINAL CKPT for $TAG; aborting batch" | tee -a "$EVID/batch.log"
      exit 1
    fi

    MSYS_NO_PATHCONV=1 "$PY" tools/eval_velocity_in_sim.py \
      --checkpoint "$CKPT" --num-envs 32 --seconds 8.0 --device cuda:0 \
      --cmd-vx 0.4 --cmd-vy 0.0 --cmd-wz 0.0 --plant hd1910_kp8 --seed 11 \
      --out "$EVID/$TAG/eval.json" > "$EVID/$TAG/eval.log" 2>&1
    echo "  eval rc=$? json=$([ -s "$EVID/$TAG/eval.json" ] && echo yes || echo no)" | tee -a "$EVID/batch.log"
  done
done
echo "===== ALL 6 RUNS DONE $(date +%H:%M:%S) =====" | tee -a "$EVID/batch.log"
