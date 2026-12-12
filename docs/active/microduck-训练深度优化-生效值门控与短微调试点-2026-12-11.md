# MicroDuck 训练深度优化：生效值门控 + 时变命令短微调试点（2026-12-11）

> 范围：离线训练配方与评测链，**零板写、零 intent、零 torque、零刷机**。
> 目标：回答“训练怎么才能更好”，并把容易假绿的环节机器化。
> 结论先行：现行 `p8head_7999` 对时变速度命令仍不跟（E3 同型：gain≈0.51/0.48、nRMSE 1.24/1.02），
> 根因不是频率 OOD，而是**低层 vx 命令通道响应弱**。本轮修掉三个会让重训白跑的工程缺口，
> 并把“声明≠生效 / 冻命令≠会跟随 / 单 seed≠配方结论”固化成判据。
> `ship_verdict=NOT_SHIPPABLE`；任何上板仍须独立拍板。

---

## 1. 一手依据（已实读，不靠记忆）

| 来源 | 关键事实 | 本轮用途 |
|---|---|---|
| `microduck-software/.upstream/microduck_rl-develop/AGENTS.md:52-88,123-241` | obs 61D/action 14D 热切换契约；归一化器必须烤进 ONNX（只能 `scripts/export.py`）；BAM 下 `dof_frictionloss` 是死配置，要随机化 `friction_scale`；自写 DR 必须先还原再施加；惩罚函数两种符号约定；零指令必须显式采样；课程要经 manager 改 cfg；`Episode_Reward/<penalty>` 必须 ≤0；分辨率不够先测再改 reward | 配方审计的硬边界 |
| `mjlab/tasks/velocity/mdp/rewards.py:27-44`（安装版一手源码） | `track_linear_velocity = exp(-err²/std²)`，err 是**基座系**速度差；Gaussian 在大误差处梯度趋零，静态增益 <1 是它的自然平衡点 | 解释 45% undershoot， motivates 收紧 std 的短微调臂 |
| `microduck-velocity_env_cfg.py:314,342-349,776-795` | `foot_slip=-0.1`（mjlab cost 负权）、`track_linear_velocity weight=2.0/std=√0.1`、action_rate 分阶段 -0.1→-1.0；DR 范围（摩擦 0.7–1.3、质量惯量 0.95–1.05、编码器偏置 ±0.015 rad） | 确认现有配方不是“没调”，不能盲改 |
| `docs/active/microduck-时变命令跟踪评测-E3-判决2026-11-11.md` | `p8head_2999` sine/step 全 fail；20 s 慢周期仍 fail；`lag_explains<0.08`、动作加速度代价≈×1；结论 `PATH_3` | 训练优化的靶子 |
| `tools/hd1910/explore_heading.sh` / `tools/train_heading_variant.py` / `tools/hd1910/resampling_gate.py` | E4-5 已具备 `EXTRA_ARGS` 透传、生效窗口读回和负对照门控；但**续训入口缺同款能力**、reward std 仍只记声明 | 本轮补缺 |
| 外部检索（2026-12-11） | Hwangbo 等 Science Robotics 2019 的 ActuatorNet：理想执行器模型“一步都迈不出去”；RMA(RSS2021) 历史隐估计；ASAP(arXiv:2502.01143) 真机残差再回灌仿真；CTS(RA-L2024) 并发师生；Robotics_Notebooks 失效模式表 | 只借方法论，**参数/阈值不照搬**；多为二手索引到的项目页/摘要，PDF 未逐字核，标 `SECONDARY_INDEXED` |

外部检索的落点很克制：本项目当前瓶颈不是“少一个 PPO trick”，而是**契约、生效值、评测仪器**。
文献一致支持“能辨识的先标定、辨不出的才随机化”“执行器/延迟比算法更致命”，
这与项目已有的 kp8 plant、BAM 延迟带、DR 不累积纪律同向，因此本轮不改这些已验证项。

---

## 2. 本轮修掉的三个真缺口（均有负对照）

1. **`explore_heading.sh` 注释里的反引号被 bash 执行**。
   `runmeta` 的 Python `-c` 代码放在双引号里，注释 `# \`resampling_time_range_effective\``
   触发命令替换，干跑打印 `resampling_time_range_effective: command not found`。
   已去掉反引号；修复后同一命令 rc=0。附带把 stage 闸门报错补成
   “use ITERS>=3000 with the default stages”，避免默认 `ITERS=2000` 与 2500 标记冲突时只报抽象错误。

2. **续训入口无法做单变量微调**。
   `resume_heading_run.py` 原 `RECIPE` 硬编码、无 `EXTRA_ARGS`， fine-tune 改命令分布/奖励只能手传命令。
   已加 `--extra-args`（`shlex.split`，不经 shell）+ 跑后 `--check/--check-all` 生效值门控；
   干跑从 `model_2999.pt` 恢复、`resampling=[0.1,0.5]` 生效，故意声明 `[3.0,8.0]` 负对照 rc=6。

3. **reward std 只记声明，不记生效**。
   `train_heading_variant.py` 现从 `args.env.rewards["track_linear_velocity"].params["std"]`
   写 `track_linear_velocity_std_effective`；`resampling_gate.py --check-all` 同时核对两处。
   实测声明 `0.22360679775` 生效同值 rc=0；声明 `0.316227766` 而生效 `0.22360679775` 时 rc=6。
   新增 3 条纯函数单测 + 1 条 CLI 负对照 + E2E 断言：`tests/test_lowlevel_retrain_preflight.py` 18 passed。

> 这三条都属于“看起来在训练、实际配方不同”的静默假绿，与项目既有踩坑（CRLF 假红、声明≠生效、跨相位 diff）同类。

---

## 3. 新判据：训练优化判定器（离线，零写）

工具：`.workbuddy/scripts/microduck-training/md_training_optimization_judge.py`（台账 id `training-opt`，40 工具）。
自检 8/8（6 条负对照）：声明≠生效、std 缺字段、仪器不同、仍超阈值、单 seed、无动态周期。

判定契约：

- 只统计 `period_s > 0` 的时变周期；冻结基准只做仪器健康检查。
- 候选必须：同仪器（plant/envs/seconds/dt/solver；**seed 不算仪器**）、
  nRMSE 中位 ≤0.40、gain 增益 ≥0.15、无新增摔倒、且合并后 ≥3 个 seed。
- 单 seed 即便全好也只给 `PILOT_SIGNAL_ONLY`；全好才 `TRAINING_OPTIMIZATION_PASS`。
- 真判（E3 基线 + 原 run meta）：
  `VERDICT TRAINING_OPTIMIZATION_NEEDED PASS 1 FAIL 3 rootcause=COMMAND_CHANNEL_UNDERRESPONSIVE`，
  baseline nRMSE 中位 1.015、gain 中位 0.464。证据 `.workbuddy/evidence/training-optimization-20261211.json`。

---

## 4. 短微调试点（离线 GPU，零板写）

设计（脚本 `run_tracking_pilot_20261211.sh`）：

- 共同起点：`p8head_030_4096x3000_resume2999/model_7999.pt`（当前最佳静态候选，vx≈0.19/0.4）。
- A 臂 `--env.commands.twist.resampling-time-range 0.1,0.5`（只改命令分布）。
- B 臂 = A + `--env.rewards.track_linear_velocity.params.std 0.22360679775`（sqrt(0.05)，
  从 √0.1 收紧；让 Gaussian 在 0.2 m/s 量级误差处仍有梯度）。
- 两臂各 `1024 envs × 500 iters`（约正式 4096×3000 的 1/24），seed 11 的同一 `eval_tracking.py`
  仪器对 `model_7999.pt` / A / B 各跑 sine `0/1/5 s`。
- **诚实边界**：500 iters 是 pilot，不是收敛训练；即便变好也只是信号，不能替代 ≥3 seed 正式重训。

### 试点结果（2026-12-12 续跑闭环，离线 GPU 本地 4070，零板写）

续跑时先修掉试点脚本两个真 bug（否则会静默假绿，见踩坑 §46）：
1. eval checkpoint 路径重复拼接：`latest_ckpt` 已返回全路径，调用处又前缀 `$RD/`，
   拼成 `.../run/logs/.../run/model_8498.pt` → 两臂 eval 全 `FileNotFoundError`，
   但脚本只打印 rc=1 不退出，产物目录空却显示“arm eval rc=1”。已改为不重复前缀 +
   eval 后强制校验 JSON 存在，缺失即 `PILOT_FAILED` 退出 rc=3。
2. 首版脚本写死 `model_8499.pt`；实际 rsl_rl resume 重训边界迭代，最后保存点是
   `model_8498.pt`，且真实目录带时间戳前缀。已改 glob 解析「最新目录 + 数字最大 checkpoint」。

三臂同仪器（`hd1910_kp8` / 24 envs / 12 s / dt 0.02 / solver 100×50 / seed 11）实测：

| 臂 | 生效值（已读回） | sine 1s nRMSE / gain | sine 5s nRMSE / gain | terminated | 单周期 verdict |
|---|---|---|---|---|---|
| baseline `model_7999.pt` | window 3–8s（原 run） | 1.240 / 0.507 | 1.017 / 0.478 | 4.2% | fail / fail |
| A `resamp` `model_8498.pt` | window `[0.1,0.5]` 生效、std 默认 0.3162 | 0.716 / 0.181 | 0.725 / 0.168 | 0% | fail / fail |
| B `tight` `model_8498.pt` | window `[0.1,0.5]` + std 0.2236 生效 | 0.663 / 0.250 | 0.682 / 0.257 | 0% | marginal / marginal |

判定器正式判定（证据 `.workbuddy/evidence/training-pilot-verdict-{resamp,tight}-20261212.json`）：

- A：`TRAINING_OPTIMIZATION_REJECTED` PASS 7 FAIL 3 —— gain Δ=**−0.318**、nRMSE 中位 0.721 > 0.40、单 seed。
- B：`TRAINING_OPTIMIZATION_REJECTED` PASS 7 FAIL 3 —— gain Δ=**−0.239**、nRMSE 中位 0.673 > 0.40、单 seed。
- 两臂 `EFFECTIVE_WINDOW`/`EFFECTIVE_REWARD_STD`/`FOLLOW_WINDOW_FIT`/`SAME_INSTRUMENT`/`NO_NEW_FALL` 全 PASS：
  证明配方确实生效、比较确实同仪器、且没有以摔倒换指标；FAIL 的全部是「增益没提升 + 仍不可用 + 单 seed」。

**结论（诚实）**：nRMSE 从 1.13 降到 0.67“看着像优化成功”，实则是**跟随幅度 gain 从 0.49 崩到 0.25** ——
策略把大幅正弦“压平”成小幅抖动，误差范数变小但更不跟指令。收紧 std（B 优于 A）方向对但远不够，
500-iter pilot 不能升级为配方结论。**不继续盲目加 std**，按报告 §6 回到执行器/命令通道诊断
（看 `meas/cmd`、动作频谱、BAM 延迟带），这正是 E3 的 `PATH_3`。单 seed 且 gain 下降，`PILOT_SIGNAL_ONLY` 都不成立。
任何上板仍须独立拍板，`ship_verdict=NOT_SHIPPABLE`。

---

## 5. 复跑命令

```bash
cd microduck-software
# 生效值（干跑，零训练）
.venv-mjlab/Scripts/python.exe tools/hd1910/resume_heading_run.py --plant p8 \
  --run-dir logs/rsl_rl/microduck_velocity_hd1910/2026-11-07_22-12-33_p8head_030_4096x3000_resume2999 \
  --target 8499 --envs 1024 --run-name <name> \
  --extra-args "--env.commands.twist.resampling-time-range 0.1,0.5 --env.rewards.track_linear_velocity.params.std 0.22360679775"
# 判定器
PY=.venv-mjlab/Scripts/python.exe
"$PY" -u ../.workbuddy/scripts/microduck-training/md_training_optimization_judge.py --selftest
"$PY" -u ../.workbuddy/scripts/microduck-training/md_training_optimization_judge.py \
  --meta out/heading_meta_p8head_030_4096x3000.json \
  --baseline ../artifacts/flat_walk/evals/tracking_p8head2999_sine.json \
  --out ../.workbuddy/evidence/training-optimization-20261211.json
```

---

## 6. 边界与下一步

- `TRAINING_OPTIMIZATION_PASS` 仍不等于可上板：要走到物理门还需 ONNX 导出/推理/真机命令注入全链。
- 本轮没有改 `mdp.py` 奖励函数本体、没有改 plant、没有改 DR 范围；收紧 std 只作为可回退的 CLI 覆盖。
- A/B 若都仍是 `fail`，下一步不是继续加 std，而是回到上游 AGENTS 的“先测再改”：
  用 `eval_tracking` 分项看 `meas/cmd` 与动作频谱，再决定是 reward mass、课程还是执行器模型问题。
- 真机时变跟随仍 `INCONCLUSIVE_LIVE_TRACKING`；`ship_verdict=NOT_SHIPPABLE`。
