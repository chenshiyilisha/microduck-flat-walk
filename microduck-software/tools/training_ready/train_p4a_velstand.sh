#!/usr/bin/env bash
# P4a VelStand (走+站合一, kp8) 专属就绪入口。
# 任务 Mjlab-VelStand-Flat-MicroDuck 已在 LIVE 包注册（load_env_cfg 只读核验 OK），
# 无需 install。默认只读/Dry-run；去掉 DRY_RUN=1 才真正开训。
# 与 P6a-d 同标准：DRY_RUN / SMOKE(64env×5iter) / SEEDS / ENVS / ITERS / WARM_CKPT。
set -euo pipefail
TR_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$TR_DIR/_lib.sh"

echo "=== P4a VelStand (Mjlab-VelStand-Flat-MicroDuck, kp8) ==="

# 任务已在 LIVE 包，无需安装器；tr_task_check 会只读核验注册态。
# plant 门由 train_live_task.sh 内的 tr_preflight 强制（detected=hd1910_kp8, kp_fw=8.0）。

SEEDS="${SEEDS:-42 11 22}"
ENVS="${ENVS:-4096}"
ITERS="${ITERS:-12000}"
export SEEDS ENVS ITERS

echo "[p4a] 说明：官方 velstand 模板用 MICRODUCK_WARM_START=1 从 ckpt 续训；"
echo "[p4a]      本入口默认不 warm-start（WARM_CKPT 留空）。如需 warm，显式传 WARM_CKPT=< ckpt 路径 >。"
echo "[p4a]      任何 warm ckpt 必须是 HD1910 kp8 同 plant；XL330/异构权重禁止 warm（防 plant mismatch）。"

exec bash "$TR_DIR/train_live_task.sh" Mjlab-VelStand-Flat-MicroDuck "${RUN_BASE:-velstand}"
