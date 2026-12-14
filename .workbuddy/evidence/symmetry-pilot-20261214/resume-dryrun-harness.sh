#!/usr/bin/env bash
# Dry-run harness for run_symmetry_pilot_20261214.sh resume logic.
# Generates an isolated copy with train.exe replaced by a stub, exercises four
# scenarios, and writes a JSON evidence file. No real GPU / venv / board access.
set -uo pipefail
BASE="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
SRC="$BASE/.workbuddy/scripts/microduck-training/run_symmetry_pilot_20261214.sh"
T="$BASE/.workbuddy/evidence/symmetry-pilot-20261214/resume-dryrun-tmp"
CALLS="$T/calls.txt"
JSON="$BASE/.workbuddy/evidence/symmetry-pilot-20261214/resume-dryrun-20261214.json"
rm -rf "$T"
mkdir -p "$T/src/mjlab_microduck/tasks" "$T/src/mjlab_microduck/robot" "$T/logs" "$T/evidence" "$T/evals"
printf 'ENABLE_SYMMETRY = False\n' > "$T/src/mjlab_microduck/tasks/microduck_velocity_env_cfg.py.orig65d"
printf 'SYMMETRY_CFG = {\n    "use_data_augmentation": False,\n    "use_mirror_loss": True,\n}\n' > "$T/src/mjlab_microduck/tasks/symmetry.py.orig65d"
: > "$T/src/mjlab_microduck/robot/microduck_constants.py"

# Isolated copy: ROOT/SW point to sandbox; train.exe -> stub; cut off original main.
sed -e "s|^ROOT=.*|ROOT=\"$T\"|" \
    -e "s|^SW=.*|SW=\"$T\"|" \
    -e 's|\.venv-mjlab/Scripts/train\.exe Mjlab-Velocity-Flat-MicroDuck|md_train_stub Mjlab-Velocity-Flat-MicroDuck|' \
    "$SRC" | sed '/^# ---- main:/,$d' > "$T/lib.sh"

cat > "$T/stub.frag" <<'EOF'
md_train_stub() {
  local task="$1"; shift
  local exp="" res="False" ck="" maxit=0 si=500 a
  while [ $# -gt 0 ]; do
    case "$1" in
      --agent.experiment-name|--agent.experiment_name) exp="$2"; shift 2;;
      --agent.resume) res="$2"; shift 2;;
      --agent.load-checkpoint|--agent.load_checkpoint) ck="$2"; shift 2;;
      --agent.max-iterations|--agent.max_iterations) maxit="$2"; shift 2;;
      --agent.save-interval|--agent.save_interval) si="$2"; shift 2;;
      *) shift;;
    esac
  done
  printf 'exp=%s resume=%s ck=%s maxit=%s si=%s\n' "$exp" "$res" "$ck" "$maxit" "$si" >> "$CALLS"
  local start=0
  if [ "$res" = "True" ]; then
    start="${ck#model_}"; start="${start%.pt}"
  fi
  local d="$RUNROOT/$exp/stub_$(date +%s%N)"
  mkdir -p "$d"
  local i=$((start + si))
  while [ "$i" -le $((start + maxit)) ]; do
    : > "$d/model_$i.pt"; i=$((i + si))
  done
  : > "$d/model_$((start + maxit)).pt"
}
EOF

cat > "$T/main.frag" <<'EOF'
ENVS=4; MAXIT=1000; SAVEINT=500
: > "$CALLS"
# A: fresh start, no ckpt anywhere
EXP_SUFFIX=A; train_arm base 11
# B: resume from iter 500 -> remaining 500
mkdir -p "$RUNROOT/sympilot_base_s11_B/old_run"; : > "$RUNROOT/sympilot_base_s11_B/old_run/model_500.pt"
EXP_SUFFIX=B; train_arm base 11
# C: already complete at iter 1000 -> SKIP
mkdir -p "$RUNROOT/sympilot_base_s11_C/old_run"; : > "$RUNROOT/sympilot_base_s11_C/old_run/model_1000.pt"
EXP_SUFFIX=C; train_arm base 11
# D: newest run dir is empty (crashed resume), real ckpt is in older dir
mkdir -p "$RUNROOT/sympilot_base_s11_D/old_run" "$RUNROOT/sympilot_base_s11_D/new_empty"
: > "$RUNROOT/sympilot_base_s11_D/old_run/model_500.pt"
touch "$RUNROOT/sympilot_base_s11_D/new_empty/marker"
EXP_SUFFIX=D; train_arm base 11
EOF

cat "$T/lib.sh" "$T/stub.frag" "$T/main.frag" > "$T/test.sh"
CALLS="$CALLS" bash "$T/test.sh" > "$T/stdout.txt" 2>&1
rc=$?

# Assertions
fails=""
chk() { if ! eval "$2"; then fails="$fails\nFAIL: $1"; else echo "PASS: $1"; fi; }
A="$(grep 'exp=sympilot_base_s11_A ' "$CALLS" | head -1)"
B="$(grep 'exp=sympilot_base_s11_B ' "$CALLS" | head -1)"
C="$(grep 'exp=sympilot_base_s11_C ' "$CALLS" | head -1)"
D="$(grep 'exp=sympilot_base_s11_D ' "$CALLS" | head -1)"
chk "A fresh: no resume flag"   "[[ '$A' == *'resume=False'* && '$A' == *'maxit=1000'* ]]"
chk "B resume: from 500, remaining 500" "[[ '$B' == *'resume=True'* && '$B' == *'ck=model_500.pt'* && '$B' == *'maxit=500'* ]]"
chk "C complete: no new train call" "[[ -z '$C' ]]"
chk "C complete: SKIP logged" "grep -q 'SKIP complete (iter=1000' '$T/.workbuddy/evidence/symmetry-pilot-20261214/pilot.log'"
chk "D empty-newest: resumes from older ckpt" "[[ '$D' == *'resume=True'* && '$D' == *'ck=model_500.pt'* && '$D' == *'maxit=500'* ]]"
chk "all four scenarios produced no script crash" "[[ $rc -eq 0 ]]"

{
  echo '{'
  echo '  "asof": "2026-12-14",'
  echo '  "target_script": ".workbuddy/scripts/microduck-training/run_symmetry_pilot_20261214.sh",'
  echo '  "method": "isolated copy with train.exe stub; four resume scenarios; no GPU/board access",'
  echo "  \"harness_rc\": $rc,"
  echo "  \"calls\": [\"$(paste -sd'|' "$CALLS" | sed 's/"/\\"/g')\"],"
  echo "  \"failures\": \"$(printf '%b' "$fails" | sed 's/"/\\"/g' | tr '\n' ' ')\","
  echo "  \"verdict\": \"$([ -z "$fails" ] && echo PASS || echo FAIL)\""
  echo '}'
} > "$JSON"
echo "--- CALLS ---"; cat "$CALLS"
echo "--- VERDICT ---"; [ -z "$fails" ] && echo PASS || printf '%b\n' "$fails"
echo "--- JSON ---"; cat "$JSON"
[ -z "$fails" ]
