#!/usr/bin/env bash
# 2026-12-16 — 等 heading 命令环 A/B 训练（ctl rel=0.0 / var rel=0.30）训完，
# 自动接三 seed eval + P3 门控判决。纯离线仿真，零板写/intent/torque/HOME/0x0B。
#
# 为什么排队而不是现在跑：eval_velocity_in_sim.py 用 cuda:0，训练也用 cuda:0；
# 同时跑会抢 GPU、污染训练节奏。A/B 队列在 summary.json 落盘时训练才真正结束。
#
# 双判决（缺一不可，回答"var 会不会过"）：
#   (1) P3 绝对门  gate_p3_yaw --baseline-set kp8，三 seed 同 checkpoint：
#       var 臂 err_yaw 是否 <= 0.90 x 0.728356 = 0.6555 且 vx 不退化、无摔。
#       注意 kp8 基线是"带 heading 奖励的部署候选"，非干净对照，过了也不能
#       单独宣称"heading 闭环有效"——见 gate_p3_yaw.py 头部警告。
#   (2) A/B 单变量对照  ctl(rel=0.0) vs var(rel=0.30)，同 ckpt/plant/cmd/ang_vel_clip，
#       唯一变量 rel_heading_envs。这才是"rel_heading 有没有作用"的干净证据。
#
# 完成标志：HEADING_AB_GATE_DONE 写入本脚本 queue.log。
set -euo pipefail
ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
SW="$ROOT/microduck-software"
PY="$SW/.venv-mjlab/Scripts/python.exe"
AB="$ROOT/.workbuddy/evidence/heading-ab-20261216"
GE="$ROOT/.workbuddy/evidence/heading-ab-gate-20261216"
RUNROOT="$SW/logs/rsl_rl/microduck_velocity_hd1910"
TASK="Mjlab-Velocity-Flat-MicroDuck"
mkdir -p "$GE"
cd "$SW" || exit 2
export MSYS_NO_PATHCONV=1
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$GE/queue.log"; }

# --- 0. 判据自检（纯 CPU，不占 GPU）---------------------------------------
log "gate selftest + audit kp8 ..."
"$PY" tools/gate_p3_yaw.py --selftest > "$GE/gate_selftest.log" 2>&1 \
  || { log "FAIL gate selftest"; tail -20 "$GE/gate_selftest.log"; exit 7; }
"$PY" tools/gate_p3_yaw.py --audit-baseline --baseline-set kp8 >> "$GE/gate_selftest.log" 2>&1 \
  || { log "FAIL kp8 baseline audit"; tail -20 "$GE/gate_selftest.log"; exit 8; }
log "gate selftest + audit OK"

# --- 1. 等 A/B 队列真正完成（summary.json 是最后一步）---------------------
while [ ! -f "$AB/summary.json" ]; do
  if grep -qE "FAIL:" "$AB/queue.log" 2>/dev/null; then
    log "FAIL: A/B queue reported FAIL; refuse to evaluate (no valid var arm)"
    exit 9
  fi
  sleep 60
done
log "A/B queue done (summary.json present)"

# --- 2. 两个臂的 run dir 与最终 checkpoint ---------------------------------
for f in run_dir_head_ab_ctl_1216.txt run_dir_head_ab_var_1216.txt; do
  if [ ! -f "$AB/$f" ]; then log "FAIL missing $AB/$f"; exit 10; fi
done
CTL_RUN="$(cat "$AB/run_dir_head_ab_ctl_1216.txt")"
VAR_RUN="$(cat "$AB/run_dir_head_ab_var_1216.txt")"
log "ctl run = $CTL_RUN"
log "var run = $VAR_RUN"

final_ckpt() { ls "$1"/model_*.pt 2>/dev/null | sort -V | tail -1; }
CKPT_ctl="$(final_ckpt "$CTL_RUN")"
CKPT_var="$(final_ckpt "$VAR_RUN")"
[ -n "$CKPT_ctl" ] || { log "FAIL no ctl checkpoint"; exit 11; }
[ -n "$CKPT_var" ] || { log "FAIL no var checkpoint"; exit 12; }
log "ckpt ctl = $CKPT_ctl"
log "ckpt var = $CKPT_var"

# --- 3. 三 seed eval（kp8 plant / cmd 0.4,0,0 / 32env x 8s / solver 100/50）
eval_three() {
  local arm="$1" ckpt="$2" s out rc
  for s in 11 22 33; do
    out="$GE/${arm}_s${s}.json"
    if [ -f "$out" ]; then log "skip $out (exists)"; continue; fi
    set +e
    "$PY" tools/eval_velocity_in_sim.py --task "$TASK" --checkpoint "$ckpt" \
      --plant hd1910_kp8 --num-envs 32 --seconds 8 --device cuda:0 \
      --cmd-vx 0.4 --cmd-vy 0.0 --cmd-wz 0.0 --seed "$s" \
      --solver-iters 100 --solver-ls 50 --out "$out" \
      > "$GE/${arm}_s${s}.log" 2>&1
    rc=$?
    set -e
    if [ ! -f "$out" ]; then
      log "FAIL eval $arm s=$s rc=$rc (no JSON)"; tail -15 "$GE/${arm}_s${s}.log"; return 1
    fi
    log "eval $arm s=$s rc=$rc -> $(basename "$out")"
  done
}
eval_three ctl "$CKPT_ctl"
eval_three var "$CKPT_var"

# --- 4. P3 绝对门（kp8 基线）对两个臂 --------------------------------------
# gate 的 FAIL/PROVISIONAL 是有效判决，不是脚本失败，故吞退出码、只记日志。
for arm in ctl var; do
  "$PY" tools/gate_p3_yaw.py --baseline-set kp8 \
    "$GE/${arm}_s11.json" "$GE/${arm}_s22.json" "$GE/${arm}_s33.json" \
    --json-out "$GE/gate_${arm}.json" > "$GE/gate_${arm}.log" 2>&1 || true
  log "gate[$arm] $(grep -E 'VERDICT|PROVISIONAL|INTEGRITY_FAIL' "$GE/gate_${arm}.log" | tail -1)"
done

# --- 5. A/B 单变量对照（ctl rel=0.0 vs var rel=0.30）-----------------------
"$PY" - "$GE" "$CKPT_ctl" "$CKPT_var" <<'PY'
import json, pathlib, statistics as st, sys
ge = pathlib.Path(sys.argv[1])
def read(arm, s):
    return json.loads((ge / f"{arm}_s{s}.json").read_text(encoding="utf-8"))
def summarize(arm):
    ds = [read(arm, s) for s in (11, 22, 33)]
    def mean(path):
        cur = ds
        for k in path:
            cur = [d[k] for d in cur]
        return st.mean(cur)
    return {
        "seeds": [11, 22, 33],
        "err_yaw_mean": mean(["official_metrics", "error_vel_yaw"]),
        "err_xy_mean": mean(["official_metrics", "error_vel_xy"]),
        "vx_mean": mean(["speed", "vx_mean"]),
        "terminated_max": max(d["stability"]["terminated_frac"] for d in ds),
        "plant_fp": ds[0].get("plant_fingerprint", {}).get("json_sha256_12"),
        "kp_fw": ds[0].get("plant_fingerprint", {}).get("kp_fw"),
    }
ctl, var = summarize("ctl"), summarize("var")
out = {
    "question": "var(rel_heading=0.30) 会不会过 P3 门 / 相对 ctl(rel=0.0) 有没有单变量效果",
    "single_variable": "commands.twist.rel_heading_envs: 0.0 (ctl) vs 0.30 (var)",
    "held_fixed": ["checkpoint base p8ctl_030_1104/model_2999.pt", "plant hd1910_kp8",
                   "cmd 0.4/0/0", "ang_vel_z_clip 0.5", "32env x 8s", "solver 100/50", "seed 11/22/33"],
    "ctl_checkpoint": sys.argv[2], "var_checkpoint": sys.argv[3],
    "ctl": ctl, "var": var,
    "delta_err_yaw": var["err_yaw_mean"] - ctl["err_yaw_mean"],
    "var_err_yaw_vs_ctl_pct": 100.0 * var["err_yaw_mean"] / ctl["err_yaw_mean"] if ctl["err_yaw_mean"] else None,
    "gate_kp8_var": json.loads((ge / "gate_var.json").read_text(encoding="utf-8")) if (ge / "gate_var.json").exists() else None,
    "gate_kp8_ctl": json.loads((ge / "gate_ctl.json").read_text(encoding="utf-8")) if (ge / "gate_ctl.json").exists() else None,
    "honest_boundary": "纯离线仿真；kp8 基线带 heading 奖励非干净对照，P3 过了也不单独宣称 heading 闭环有效；真正对照是 ctl vs var 单变量；ship_verdict 维持 NOT_SHIPPABLE",
}
(ge / "ab_compare.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print("ab_compare ->", ge / "ab_compare.json")
print(f"err_yaw: ctl={ctl['err_yaw_mean']:.4f} var={var['err_yaw_mean']:.4f} "
      f"delta={out['delta_err_yaw']:+.4f} ({out['var_err_yaw_vs_ctl_pct']:.1f}% of ctl)")
PY
log "HEADING_AB_GATE_DONE"
