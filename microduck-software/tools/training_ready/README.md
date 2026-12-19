# training_ready — 训练就绪脚本（2026-12-19）

目的：把 `docs/active/microduck-训练计划-不计时间成本-2026-12-19.md` 里的训练线做成
**拿来就能起训**的脚本，但**默认不启动训练、不写板、不发 intent/torque、不切 plant**。
所有脚本只做只读预检（唯一写入是 `out/training_ready/` 下的 runmeta/日志/备份）。

## 0. 先跑只读总检

```bash
# 从项目根或 microduck-software 目录均可，脚本会自动 cd 到 microduck-software
bash microduck-software/tools/training_ready/preflight_all.sh
```

它会报告：plant 是否 `hd1910_kp8 / kp_fw=8`、CUDA 是否可用、哪些任务已注册可训、
P6 移植是否就绪、评测工具是否齐全。它不会训练。

> cwd 说明：`_lib.sh` 在 source 时统一 `cd "$TR_ROOT"`（= `microduck-software/`），
> 因此台账 `--describe` 打印的**项目根相对命令**可直接粘贴执行。2026-12-19 修：
> 此前只在函数内 cd，工具箱检索到的根目录命令会因找不到 `tools/...` 而失败（RC=2）。

**plant 不对时**（这是唯一需要你显式决定的开关）：

```bash
.venv-mjlab/Scripts/python.exe tools/hd1910/apply_to_live.py --plant hd1910_kp8
.venv-mjlab/Scripts/python.exe tools/hd1910/apply_to_live.py --check   # 确认为 detected=hd1910_kp8 kp_fw=8.0
```

## 1. 可直接起训的线（LIVE 包已注册任务）

统一入口：`train_live_task.sh <TASK> [RUN_BASE]`。
支持 `ENVS / ITERS / SEEDS / SMOKE=1 / DRY_RUN=1 / WARM_CKPT / EXTRA_ARGS`。

| 线 | 一条命令（先 SMOKE=1 冒烟，再正式） | 默认 envs×iters |
|---|---|---|
| P4a VelStand | `SMOKE=1 bash tools/training_ready/train_live_task.sh Mjlab-VelStand-Flat-MicroDuck velstand` | 4096×12000 |
| P4b JoySmoothPD | `SMOKE=1 bash tools/training_ready/train_live_task.sh Mjlab-JoySmoothPD-Flat-MicroDuck joy` | 4096×600（env 自带） |
| P5a Roulade | `SMOKE=1 bash tools/training_ready/train_live_task.sh Mjlab-Roulade-Flat-MicroDuck roulade` | 4096×12000 |
| P5b BallKick | `SMOKE=1 bash tools/training_ready/train_live_task.sh Mjlab-BallKick-Flat-MicroDuck ballkick` | 4096×12000 |
| P5c Spin | `SMOKE=1 bash tools/training_ready/train_live_task.sh Mjlab-Spin-Flat-MicroDuck spin` | 4096×12000 |
| P5d Swizzle | `SMOKE=1 bash tools/training_ready/train_live_task.sh Mjlab-Velocity-Swizzle-MicroDuck swizzle` | 4096×12000 |

正式判决三条 seed（同仪器）：

```bash
SEEDS="42 11 22" ENVS=4096 ITERS=12000 \
  bash tools/training_ready/train_live_task.sh Mjlab-Spin-Flat-MicroDuck spin
```

warm start（P4a 用 p8head kp8  ckpt；先冒烟验证计数器确实归零）：

```bash
WARM_CKPT=logs/rsl_rl/microduck_velocity_hd1910/2026-11-07_22-12-33_p8head_030_4096x3000_resume2999/model_7999.pt \
  SMOKE=1 bash tools/training_ready/train_live_task.sh Mjlab-VelStand-Flat-MicroDuck velstand_warm
```

脚本会设置 `MICRODUCK_WARM_START=1` 并追加 `--agent.resume True --agent.load-checkpoint <ckpt>`；
Patch 5 保留权重/归一化/优化器但把步数与课程重置到 0。

## 2. P6 四条线：安装器 + 训练器（全部已安装到本机）

三个安装器都是"只读检查 → `--apply` 装后验 task_id → 失败回滚"，且都不碰板：

```bash
.venv-mjlab/Scripts/python.exe tools/training_ready/install_p6_tasks.py     # P6b/P6c playground
.venv-mjlab/Scripts/python.exe tools/training_ready/install_p6a_dance.py     # P6a Ley-WL dance10
.venv-mjlab/Scripts/python.exe tools/training_ready/install_p6d_hop.py       # P6d chenp9527 hop
```

训练脚本会自动检查并在必要时安装（`AUTO_INSTALL=0` 可禁用）：

```bash
SMOKE=1 bash tools/training_ready/train_p6b_running.sh
SMOKE=1 bash tools/training_ready/train_p6c_long_jump.sh
SMOKE=1 bash tools/training_ready/train_p6a_dance10.sh
SMOKE=1 bash tools/training_ready/train_p6d_happy_hop.sh
```

本机安装记录（备份均在 `out/training_ready/backup/`）：

| 时间 | 安装器 | 内容 | 备份 |
|---|---|---|---|
| 12:38 | `install_p6_tasks.py` | 追加 52 个 playground mdp 符号，注册 Running/RunningFlight/LongJump | `20261219_123825` |
| 12:47 | `install_p6d_hop.py` | 复制 hop_mdp + 上游 hop cfg + 本机 35mm cfg，注册 2 个任务 | `20261219_124747` |
| 12:48 | `install_p6a_dance.py` | 追加 5 个 `duck_dance_*` 符号，注册 v1–v5 五个舞蹈任务 | `20261219_124831` |

装后 **17 个 task_id 全部 `load_env_cfg` 通过**。`site-packages` 通常不进 git，
换机器需重新跑三个 `--apply`。

- 所有安装都是**追加**，不覆盖 LIVE 里的 JoySmoothPD patch 或 P6 Running 补丁；
- P6a 用本机 velstand base + `hd1910_kp8/kp_fw=8` plant 门，**不照搬** Ley 的
  `hardware_profile.py` 执行器路线；v1/v2/v3/v4/v5 默认训 v5（resilient，
  1000 iter、24s episode、无幅度渐增），可用 `DANCE_TASK=...` 切换；
- P6d 默认训 `Mjlab-HD1910HappyHop-Flat-MicroDuck`：课程钉在 **35mm**、
  落地冲击权重 `-1.0`（上游 `-0.15` 实测未生效）、双脚净力 + 躯干抬升门；
  上游 `Mjlab-Hop-Flat-MicroDuck` 只作对照注册。
- **任何 XL330 权重/ONNX 都不得用作 HD1910 warm-start**；P6d 脚本显式拒绝
  `WARM_CKPT`。上游 v1→v5 的"冻结 normalizer/重置 Adam"序列迁移需另写专用
  配方，通用 trainer 的 warm-start 不等价，别拿它冒充复现。

## 3. 上游源码锚（已本地固定）

- P6a：`.upstream/Ley-WL-microduck-rl-4a4a34a`（commit `4a4a34a5`，
  `docs/dance10-training.md` + `microduck_hd1910_dance_env_cfg.py`）；舞步由
  `duck_dance_targets` 生成（100 BPM、10 拍、1s 入场 + 6s + 1s 退出）。
  上游 v5 有试用部署但 `simulationAcceptance=false`，**不是实机动作验收**。
- P6d：`.upstream/chenp9527-microduck-jump-ace589e`（commit `ace589e`，
  `env_cfg` / `hop_mdp` / `eval_hop_checkpoints.py`）；其 `.pt` 是 XL330 权重，
  只借用任务定义与评测方法。35mm 目标来自 HF `joanfox/microduck-happy-hop`，
  且该仓 manifest 仍写 `sim-only-hardware-candidate`。

## 4. 评测（训练后判定，先于任何真机结论）

```bash
bash tools/training_ready/eval_ready.sh sym
bash tools/training_ready/eval_ready.sh ground_pick <groundpick_ckpt>
bash tools/training_ready/eval_ready.sh tracking  <walk_ckpt>
bash tools/training_ready/eval_ready.sh joy       <joy_ckpt>
bash tools/training_ready/eval_ready.sh skills Mjlab-Spin-Flat-MicroDuck --checkpoint <ckpt>
bash tools/training_ready/eval_ready.sh skills Mjlab-Roulade-Flat-MicroDuck --onnx <official.onnx>
bash tools/training_ready/eval_ready.sh running <running_ckpt>
bash tools/training_ready/eval_ready.sh hop <run_dir>          # HD1910 35mm band, 25–35mm
```

`DRY_RUN=1` 可只打印命令。Joy 验收用 `feet_peak_m > 8mm`（512 env），不是旧对表值；
P5 判决要 `--seeds 3` + 负对照；P0 判决用 `gate_sym_pilot.py --audit`。

## 5. 非训练项（不要从本目录找脚本）

- **P1** 地面拾取 / 行走 candidate：只欠评测，用 `eval_ready.sh`。
- **P2** 起身 `a481d9f2`：现场扶机重测（物理门），不是 GPU 训练。
- **P3** 执行器层增益：需写板/寄存器/台架独立拍板。
- **P5e** `testbench`：XL330 单自由度台架工具方法论，非整机技能。
- **明确不做**：yaw 比例、起身 reward 重训、旧 65D 对称表、轮滑自训重训（§3）。

## 6. 纪律

1. 开训前 `preflight_all.sh` 全绿（plant=hd1910_kp8/kp_fw=8、CUDA 可用、任务已注册）。
2. 先 64env×5iter 冒烟，再 ≥3 seed 正式；仿真达标≠真机可用。
3. 每 run 的 `out/training_ready/runmeta_<run>.json` 冻结 cfg sha / git head / plant / 参数，缺它就不可追溯。
4. 全程 `ship_verdict=NOT_SHIPPABLE` 不变；本目录任何脚本都不会翻绿部署门。
