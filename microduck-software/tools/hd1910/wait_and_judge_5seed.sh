#!/bin/bash
# Watchdog: wait until all 4 extension evals exist, then run the OFFICIAL
# 5-seed conclusive verdict with the frozen v2 gate (thresholds untouched).
# Triggered once; safe to re-run (idempotent: overwrites verdict_5seed.json).
set -u
cd /e/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software || exit 1

EVID="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/sym-pilot-20261219"
PY=".venv-mjlab/Scripts/python.exe"
LOG="$EVID/final_judge.log"
SEEDS="7,11,22,42,101"

echo "===== WAIT for 4 extension evals $(date +%Y-%m-%d_%H:%M:%S) =====" | tee -a "$LOG"

MAX_MIN=300          # hard timeout 5h; training is ~3.7h for 4 runs
i=0
missing=""
while [ "$i" -lt "$MAX_MIN" ]; do
  missing=""
  for TAG in aug_s7 aug_s101 ctl_s7 ctl_s101; do
    [ -s "$EVID/$TAG/eval.json" ] || missing="$missing $TAG"
  done
  if [ -z "$missing" ]; then
    echo "===== ALL 4 EVALS READY $(date +%H:%M:%S) =====" | tee -a "$LOG"
    break
  fi
  sleep 60
  i=$((i + 1))
done
if [ -n "$missing" ]; then
  echo "TIMEOUT after ${MAX_MIN}min; still missing:$missing" | tee -a "$LOG"
  exit 2
fi

# Sanity: all 10 eval files (2 arms x 5 seeds) must be present and non-empty.
for ARM in aug ctl; do
  for S in 7 11 22 42 101; do
    if [ ! -s "$EVID/${ARM}_s${S}/eval.json" ]; then
      echo "MISSING ${ARM}_s${S}/eval.json -> INTEGRITY would be red; abort judge" | tee -a "$LOG"
      exit 3
    fi
  done
done

echo "===== RUN v2 JUDGE seeds=$SEEDS $(date +%H:%M:%S) =====" | tee -a "$LOG"
MSYS_NO_PATHCONV=1 "$PY" tools/gate_sym_pilot.py "$EVID" --seeds "$SEEDS" \
  --json-out "$EVID/verdict_5seed.json" > "$EVID/final_judge_stdout.json" 2>&1
RC=$?
echo "JUDGE rc=$RC (0=PASS 1=FAIL 3=INTEGRITY_RED 4=UNDETERMINED) $(date +%H:%M:%S)" | tee -a "$LOG"

"$PY" -c "
import json
p='$EVID/verdict_5seed.json'
j=json.load(open(p,encoding='utf-8'))
print('final=',j['final'],'conclusive=',j['conclusive'],'reason=',j.get('reason'))
print('full=',j['full']['verdict'],'gates=',j['full']['gates'])
print('loo_verdicts=',{k:v['verdict'] for k,v in j['loo'].items()})
sd=j['full']['S1_detail']
for m in ('vx','err_xy','err_yaw'):
    d=sd[m]
    print(f'  S1[{m:7s}] applicable={d[\"applicable\"]} passed={d[\"passed\"]} aug_cv={d[\"aug_cv_pct\"]:.3f}% ctl_cv={d[\"ctl_cv_pct\"]:.3f}% aug_med={d[\"aug_median\"]:.4f} ctl_med={d[\"ctl_median\"]:.4f}')
" 2>&1 | tee -a "$LOG"

echo "===== DONE $(date +%Y-%m-%d_%H:%M:%S) =====" | tee -a "$LOG"
exit 0
