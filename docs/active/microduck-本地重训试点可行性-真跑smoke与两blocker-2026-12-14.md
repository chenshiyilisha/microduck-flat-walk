# 本地重训试点可行性：真跑 smoke 与两个 blocker（2026-12-14）

## 0. 结论先行

用户问："继续往下走，唯一值得试的重训试点本地能做吗？"

**直接答：baseline 训练本地能跑（已真跑 smoke rc=0），但"对称性试点"当前本地不能开——有两个一手坐实的 blocker。** 不需要上云 GPU，但要先解决两道门；这两道门都不是硬件不够，而是①依赖漂移（有官方绕过）、②对称表与环境维度不匹配（需独立拍板改共享环境/迁表）。

- `LOCAL_BASELINE_RUNNABLE_BUT_SYMMETRY_PILOT_BLOCKED`
- `ship_verdict=NOT_SHIPPABLE`（不变：板离线、零 intent/torque/HOME/0x0B/寄存器/板写/重训）

## 1. 本机硬件与环境（一手实测，非记忆）

| 项 | 实测值 | 来源/查证方式 |
|---|---|---|
| CPU | i7-13650HX，14 核 20 线程 | `Get-CimInstance Win32_Processor` |
| RAM | 31.7 GB | `Win32_OperatingSystem.TotalVisibleMemorySize` |
| GPU | NVIDIA GeForce RTX 4070 Laptop，8188 MiB，驱动 621.47，CUDA UMD 13.5 | `nvidia-smi` |
| WSL2 | 可见同一块 4070 Laptop；Python 3.12.3 | `wsl -- bash -lc 'nvidia-smi -L; python3 --version'` |
| Python 约束 | 上游 `requires-python = ">=3.12,<3.13"` | 上游 develop `pyproject.toml`（curl 经代理） |
| 训练栈 | mjlab 1.3.0（MuJoCo Warp）+ rsl_rl PPO | 上游 AGENTS.md / pyproject.toml |
| 本地 venv | `microduck-software/.venv-mjlab`：warp 1.12.0、torch 2.9.1+cu128、CUDA available=True | 真跑 `import warp,torch` |
| train 入口 | `train.exe` / `list-envs.exe` 真跑可用（rc=0） | `--help` 与 `list-envs` 实跑 |
| 任务 ID | `Mjlab-Velocity-Flat-MicroDuck`（行走速度策略） | `list-envs` 输出第 39 项 |

**关键事实：不需要从零搭环境、不需要 submodule 初始化、不需要上云。** 本地已有一整套可运行的训练仓副本与 venv（历史遗留但完整可用）。`third_party/microduck_rl` 是空 submodule，但 `microduck-software/.upstream/microduck_rl-develop` 与 venv 内 `site-packages/mjlab_microduck` 才是实际运行源。

## 2. baseline smoke 真跑（决定性实验）

按上游 AGENTS.md 规定："A 5-iteration smoke test at 64 envs catches ~95% of config errors. Never launch a long run without one."

```bash
cd microduck-software
MSYS_NO_PATHCONV=1 .venv-mjlab/Scripts/train.exe \
  Mjlab-Velocity-Flat-MicroDuck \
  --env.scene.num-envs 64 --agent.max_iterations 5 \
  --agent.logger tensorboard
```

**结果：`SMOKE_TB_RC=0`，5/5 迭代全跑完，无 OOM、无异常。**

- 迭代耗时约 2.86 s/iter，总 16 s（64 envs，8GB 卡）；
- Mean reward 0.22→0.19→0.16（5 iter 无统计意义，仅证明训练循环真的在跑，不解读为收敛）；
- 网络构建正常：actor `in_features=61`→14 输出，critic `in_features=76`→1；
- GPU 训练前后均 205 MiB（WDDM 计数，不反映瞬时峰值；**4096 envs 的显存占用未测，不能照搬 README 的"1-2h"**）。

**结论：baseline（不启用对称性）本地完全能训练。** 这回答了用户问题的字面意思。

## 3. 两个 blocker（baseline 能跑 ≠ 对称试点能跑）

### B1：wandb 版本漂移（有官方绕过，已用）

- 上游 `uv.lock` pin **wandb 0.23.1**；本地 venv 是 **0.31.0**。
- 新版 wandb 移除 `Settings.start_method` 字段；rsl_rl `WandbSummaryWriter.__init__` 传 `start_method="thread"`，触发 `pydantic_core.ValidationError: Settings start_method extra_forbidden`。
- 第一次 smoke（默认 logger=wandb）**rc=1**，栈：on_policy_runner.learn → logger.init_logging_writer → wandb_utils.py:46。
- **绕过**：官方 flag `--agent.logger tensorboard`（`train --help` 一手确认 `{wandb,tensorboard}`），完全不走 wandb 构造路径。第二次 smoke 用此 flag rc=0。**未改共享 venv、未降级、未登录 wandb。**
- 边界：这只让训练能起；正式试点若要 wandb 记录多 seed 曲线，需另决（降级 pin 到 0.23.1 或改用 tensorboard 读日志），属需拍板项。

### B2：对称性维度不匹配（当前本地 venv 启用即崩，需拍板）

- 本地 venv 的 `symmetry.py`（sha_norm `587b8ff3`）注释自称"61-D env"，但 `_OBS_PERM` / `_OBS_SIGN` 实测 **63** 项；joint perm/sign（14）自洽、obs perm/sign 对合也 PASS，但表长度与环境不一致。
- 环境实际 actor obs = **61**（smoke 网络 `in_features=61` 坐实）。
- `microduck_vel_symmetry()` 内置 guard（一手源码）：`if actor_orig.shape[-1] != len(_OBS_PERM): raise ValueError(...)`。真跑验证：**`ValueError: actor obs is 61-D but _OBS_PERM has 63 entries`**。
- 上一轮审计的上游 develop 新表 sha_norm `4e9633dc` 是 **65D**，与本地 61D 环境也不是同一代（新版对应含 mouth 的 15 关节布局）。
- **结论：在现有本地 venv 直接置 `ENABLE_SYMMETRY=True` 会立刻崩，不是调个开关就能试点。** 必须先让对称表与环境的 obs 布局对齐——三条路（均需独立拍板，因涉及共享 venv/源码）：
  1. 修本地 61D 表的 `_OBS_PERM`/`_OBS_SIGN` 到 61 项（需按当前 env 布局重推并验证对合，工程活）；
  2. 把环境/venv 整体迁到 develop 新表（65D，含 mouth）对应的新源码——需先确认该源码与本地 venv 其它包兼容、且 GitHub 拉取走 SSH/镜像通道（HTTPS 被代理 502 挡，见 §4）；
  3. 放弃对称性试点，改做其它不需改表的软件侧实验（但按 12-12 证据，软件侧调参已到物理天花板，价值低）。

## 4. 网络通道（决定"能否拉新源码"）

| 通道 | 实测 |  implication |
|---|---|---|
| PyPI | HTTP 200 | uv/依赖可装 |
| GitHub HTTPS（经本地代理 55210） | CONNECT 502 / 超时 | `uv sync` 走 git 依赖（BAM 来自 `github.com/Rhoban/bam.git`）会卡 |
| SSH git | `git ls-remote git@github.com:...` 返回 HEAD `5cb94ac` | **可 clone 训练仓** |
| gh-proxy 镜像 | HTTP 200 | 可拉单文件/源码 |
| api.github.com contents | HTTP 200 | 可拉源码（base64） |

即：真要迁 develop 新源码，通道有，但要走 SSH/镜像，不能直接 HTTPS。

## 5. 落地物

- 事实证据：`.workbuddy/evidence/local-retrain-feasibility-facts-20261214.json`（本机一手采集，非硬编码假值）
- 判据工具：`md_local_retrain_feasibility_judge.py`（25/25 + 6 负对照全红）
- 真判证据：`.workbuddy/evidence/local-retrain-feasibility-judge-20261214.json`
- smoke 日志：`microduck-software/.workbuddy-smoke-20261214-tb.log`（rc=0，5 iters）
- 台账 95→96 工具、3198→3248 判据；门禁 §4.137；Skill 同步

## 6. 诚实边界与下一步

- **已证**：baseline 训练本地能跑（真跑 smoke）；两个 blocker 一手坐实。
- **未证 / 不声称**：尚未开任何完整重训、未启用对称性、未提增益、未做 ≥3 seed 判决、未上板。
- **不可照搬**：README 的"4096 envs ~1-2h 得到可用步态"未标硬件型号；本机 8GB 卡跑 4096 envs 的显存/耗时 UNVERIFIED，须先 smoke 级实测再估。
- **需用户拍板**（我不擅自动共享环境/不触发重训）：
  1. 是否修 B2（选 §3 哪条路）以解锁对称性试点；
  2. 是否接受用 tensorboard 代替 wandb 做多 seed 记录（B1 已绕过，但正式实验记录方式需定）；
  3. 若解锁后是否真开 ≥3 seed 试点重训（GPU 长时间占用 + 判决纪律 nRMSE≤0.40 / gainΔ≥0.15）。
- 板离线；零 intent / 零 torque / 零 HOME / 0x0B / 零寄存器 / 零板写 / 零重训；`ship_verdict=NOT_SHIPPABLE` 不变。
