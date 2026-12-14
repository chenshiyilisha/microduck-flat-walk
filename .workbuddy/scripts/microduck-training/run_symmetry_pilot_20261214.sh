#!/usr/bin/env bash
# 65D symmetry augmentation pilot: A(no-sym) vs B(sym) x 3 seeds, same instrument.
# Offline, zero board write / intent / torque / HOME / 0x0B / register.
# Resume-safe: unfinished training resumes from the highest-iteration checkpoint
# (remaining iters only), completed runs are skipped, finished evals are skipped.
# Caveat: adaptive-KL LR `self.learning_rate` is not stored in the ckpt; after a
# resume the first KL step re-derives it from the config value (1e-3), so a
# resumed A/B leg must be flagged as non-bit-exact vs an uninterrupted run.
# 2026-12-14. All config toggles are on a THROWAWAY clone (.upstream/mr65d-src),
# baseline venv and 61D backup untouched. Rollback: git -C clone checkout -- .
set -uo pipefail

ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
SW="$ROOT/microduck-software"
PY="$SW/.venv-mjlab/Scripts/python.exe"
SRC="$SW/.upstream/mr65d-src/src"
# MG bam (develop uv.lock pins Rhoban/bam@xl330m288t-mg-rl#7aa9bb8) must precede
# the venv's old editable bam-62bd8ce (plastic-only), else 65D metal-gear joints crash.
BAMMG="$SW/.upstream/bam-mg-rl"
CFG="$SRC/mjlab_microduck/tasks/microduck_velocity_env_cfg.py"
SYM="$SRC/mjlab_microduck/tasks/symmetry.py"
EVID="$ROOT/.workbuddy/evidence/symmetry-pilot-20261214"
RUNROOT="$SW/logs/rsl_rl"
EVALOUT="$SW/artifacts/flat_walk/evals"
mkdir -p "$EVID" "$EVALOUT"

cd "$SW" || exit 2
export PYTHONPATH="$BAMMG:$SRC"
export MSYS_NO_PATHCONV=1
export EXP_SUFFIX

# Formal defaults follow upstream AGENTS.md (gaits 4000-6000 iters @ 4096 envs).
# Env vars allow a short end-to-end pipeline rehearsal before committing to long runs.
ENVS=${PILOT_ENVS:-4096}
MAXIT=${PILOT_MAXIT:-5000}
SAVEINT=${PILOT_SAVEINT:-500}
MILESTONES=${PILOT_MILESTONES:-"3000 3500 4000 4500 5000"}
EXP_SUFFIX=${PILOT_SUFFIX:-1214}
EVAL_COMMON="--plant hd1910_kp8 --waveform sine --periods 0 1 5 --num-envs 24 --seconds 12 --warmup 2 --solver-iters 100 --solver-ls 50 --seed 11"

log() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$EVID/pilot.log"; }

# switch config for an arm, starting from pristine develop originals each time
set_arm() {
  local arm="$1"
  cp "$CFG.orig65d" "$CFG"
  cp "$SYM.orig65d" "$SYM"
  if [ "$arm" = "sym" ]; then
    "$PY" - "$CFG" "$SYM" <<'PY'
import sys
from pathlib import Path
cfg=Path(sys.argv[1]); sym=Path(sys.argv[2])
t=cfg.read_text(encoding="utf-8"); assert "ENABLE_SYMMETRY = False" in t
cfg.write_text(t.replace("ENABLE_SYMMETRY = False","ENABLE_SYMMETRY = True",1),encoding="utf-8")
s=sym.read_text(encoding="utf-8")
old='''SYMMETRY_CFG = {
    "use_data_augmentation": False,
    "use_mirror_loss": True,'''
new='''SYMMETRY_CFG = {
    "use_data_augmentation": True,
    "use_mirror_loss": False,'''
assert old in s
sym.write_text(s.replace(old,new,1),encoding="utf-8")
PY
  fi
  grep -q "ENABLE_SYMMETRY = True" "$CFG" && echo "arm=$arm cfg=sym" || echo "arm=$arm cfg=baseline"
}

# Best checkpoint across ALL run dirs of an experiment, not just the newest dir:
# a crashed resume can leave a fresh empty timestamp dir beside the real ckpt.
# stdout: "<run_dir_basename>\t<ckpt_path>\t<iter>"
best_ckpt() {
  local exp="$1" rd ck n best_n="" best_ck="" best_rd=""
  for rd in "$RUNROOT"/"$exp"/*/; do
    [ -d "$rd" ] || continue
    for ck in "$rd"/model_[0-9]*.pt; do
      [ -f "$ck" ] || continue
      n="${ck##*/model_}"; n="${n%.pt}"
      case "$n" in ''|*[!0-9]*) continue;; esac
      if [ -z "$best_n" ] || [ "$n" -gt "$best_n" ]; then
        best_n="$n"; best_ck="$ck"; best_rd="${rd%/}"; best_rd="${best_rd##*/}"
      fi
    done
  done
  [ -n "$best_ck" ] || return 1
  printf '%s\t%s\t%s\n' "$best_rd" "$best_ck" "$best_n"
}

train_arm() {
  local arm="$1" seed="$2" exp
  exp="sympilot_${arm}_s${seed}_${EXP_SUFFIX}"
  local best="" lastrd="" lastck="" lastiter="" remain="$MAXIT" mode="START"
  local -a resume_args=()
  best=$(best_ckpt "$exp" || true)
  if [ -n "$best" ]; then
    IFS=$'\t' read -r lastrd lastck lastiter <<< "$best"
    if [ "$lastiter" -ge "$MAXIT" ]; then
      log "TRAIN $arm s$seed: SKIP complete (iter=$lastiter >= $MAXIT)"
      return
    fi
    remain=$((MAXIT - lastiter))
    mode="RESUME"
    # rsl_rl learn(): total_it = start_it + num_learning_iterations, so pass
    # REMAINING iterations, not the original total (else overshoot 5000 -> 5500).
    resume_args=(--agent.resume True --agent.load-run "$lastrd" \
                 --agent.load-checkpoint "$(basename "$lastck")")
  fi
  # Re-apply the arm config before (re)starting: the throwaway clone is rewritten
  # per arm, and a resumed sym leg must still see the sym config.
  set_arm "$arm"
  log "TRAIN $arm s$seed: $mode $exp envs=$ENVS iters=$remain${lastiter:+ (from iter=$lastiter ckpt=$(basename "$lastck"))}"
  # diagnostic: capture the exact actuator/PLASTIC state that train will see
  { echo "PYTHONPATH=$PYTHONPATH"; env | grep -i MICRODUCK || echo "no MICRODUCK env";
    echo "mode=$mode resume_from=$lastck remaining_iters=$remain";
    grep -nE "PLASTIC_GEARS =|METAL_GEAR_PER_JOINT_MOTORS|ENABLE_SYMMETRY =" "$SRC/mjlab_microduck/robot/microduck_constants.py" "$CFG" | head -8;
  } > "$EVID/diag_${arm}_s${seed}.log" 2>&1
  .venv-mjlab/Scripts/train.exe Mjlab-Velocity-Flat-MicroDuck \
    --env.scene.num-envs "$ENVS" --env.seed "$seed" \
    --agent.max_iterations "$remain" --agent.save-interval "$SAVEINT" \
    --agent.logger tensorboard --agent.experiment-name "$exp" \
    "${resume_args[@]}" \
    > "$EVID/train_${arm}_s${seed}.log" 2>&1
  log "TRAIN $arm s$seed: rc=$? ckpt=$(best_ckpt "$exp" | cut -f2)"
}

eval_arm() {
  local arm="$1" seed="$2" exp
  exp="sympilot_${arm}_s${seed}_${EXP_SUFFIX}"
  # Point eval at the dir holding the highest-iteration ckpt, not merely the
  # newest dir (a crashed resume may have left a fresh empty timestamp dir).
  local best; best=$(best_ckpt "$exp" || true)
  [ -n "$best" ] || { log "EVAL $arm s$seed: NO CKPT, skip"; return; }
  local rd; rd=$(cut -f2 <<< "$best"); rd="${rd%/*}"
  local result="$EVID/result_${EXP_SUFFIX}_${arm}_s${seed}.json"
  if [ -s "$result" ]; then log "EVAL $arm s$seed: SKIP (exists)"; return; fi
  log "EVAL $arm s$seed: scanning milestones $MILESTONES"
  local best_ckpt="" best_gain=-1 best_nrmse="" best_period=""
  for m in $MILESTONES; do
    local ck="$rd/model_${m}.pt"
    [ -f "$ck" ] || continue
    local jo="$EVALOUT/tracking_${EXP_SUFFIX}_${arm}_s${seed}_m${m}.json"
    if [ ! -s "$jo" ]; then
      "$PY" tools/eval_tracking.py --checkpoint "$ck" $EVAL_COMMON --out "$jo" \
        > "$EVID/eval_${arm}_s${seed}_m${m}.log" 2>&1 || true
    fi
    [ -s "$jo" ] || { log "  m$m: no JSON, skip"; continue; }
    # pick best usable period-1s gain (time-varying tracking is the PATH3 target)
    local pick; pick=$("$PY" - "$jo" <<'PY'
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
def usable(r):
    h=r.get("headline") or {}
    g=h.get("gain"); n=h.get("nrmse_vx_best")
    return r.get("verdict")=="usable" and isinstance(g,(int,float)) and isinstance(n,(int,float))
# PATH3 target = time-varying period 1s; fall back to static period 0 baseline
p1=[r for r in d if r.get("period_s")==1.0 and usable(r)]
p0=[r for r in d if r.get("period_s")==0.0 and usable(r)]
row=(p1 or p0)
if not row:
    print("-1|-1|-1"); sys.exit()   # checkpoint not formed (all fell), skip honestly
r=row[0]
h=r["headline"]
print(f"{h['gain']:.6f}|{h['nrmse_vx_best']:.6f}|{r['period_s']}")
PY
)
    local g n p; g="${pick%%|*}"; rest="${pick#*|}"; n="${rest%%|*}"; p="${rest#*|}"
    log "  m$m: period=$p gain=$g nrmse=$n"
    if "$PY" -c "import sys;sys.exit(0 if float('$g')>$best_gain else 1)" 2>/dev/null; then
      best_gain="$g"; best_nrmse="$n"; best_period="$p"; best_ckpt="$ck"
    fi
  done
  "$PY" - "$arm" "$seed" "$best_ckpt" "$best_gain" "$best_nrmse" "$best_period" "$result" <<'PY'
import json,sys
arm,seed,ck,g,n,p,out=sys.argv[1:]
formed = float(g) > 0 and bool(ck)
json.dump({"arm":arm,"seed":int(seed),"best_checkpoint":ck,"gain":float(g),
           "nrmse":float(n) if formed else None,"best_period":float(p) if formed else None,
           "formed":formed,"asof":"2026-12-14"},
          open(out,"w",encoding="utf-8"),ensure_ascii=False,indent=2)
PY
  log "EVAL $arm s$seed: BEST $best_ckpt gain=$best_gain nrmse=$best_nrmse period=$best_period"
}

# ---- main: A/B x 3 seeds ----
SEEDS=${PILOT_SEEDS:-"11 22 33"}
for seed in $SEEDS; do
  for arm in base sym; do
    train_arm "$arm" "$seed"
    eval_arm "$arm" "$seed"
  done
done

# ---- summary ----
"$PY" - "$EVID" <<'PY'
import json,glob,os,sys,statistics
E=sys.argv[1]
res={}
for arm in ("base","sym"):
    rows=[]
    for f in sorted(glob.glob(os.path.join(E,f"result_{os.environ.get('EXP_SUFFIX','1214')}_{arm}_s*.json"))):
        rows.append(json.load(open(f,encoding="utf-8")))
    formed=[r for r in rows if r.get("formed")]
    if formed:
        gs=[r["gain"] for r in formed]; ns=[r["nrmse"] for r in formed]
        res[arm]={"seeds_formed":len(formed),"seeds_total":len(rows),
                  "gains":gs,"nrmse":ns,
                  "gain_mean":statistics.mean(gs),"gain_std":statistics.pstdev(gs) if len(gs)>1 else None,
                  "nrmse_mean":statistics.mean(ns)}
    elif rows:
        res[arm]={"seeds_formed":0,"seeds_total":len(rows),"note":"all checkpoints not formed (early/fell)"}
out=os.path.join(E,"summary.json")
json.dump(res,open(out,"w",encoding="utf-8"),ensure_ascii=False,indent=2)
print(json.dumps(res,ensure_ascii=False,indent=2))
PY
log "PILOT_DONE"
