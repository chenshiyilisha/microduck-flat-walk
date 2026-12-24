# 官方训练栈线 S2→S3→S4 全通 + G5 判决 + 第二阶段修复（2026-12-25）

## 1. 训练链完成状态
`.workbuddy/evidence/official_stack_chain_state.json` = `CHAIN_DONE`（00:03:07）：

| 阶段 | 任务 | 预算 | 最终 ckpt | G4 65D/15 ONNX |
|---|---|---|---|---|
| S1 | Velocity-Flat | 1024×2000 | `model_1999.pt` | PASS |
| S1b | Velocity-Rough | 1024×3500 | `model_3498.pt` | PASS |
| S2 | StandUp-Rough | 1024×9750（断点 5000→9750） | `model_9749.pt` | PASS |
| S3 | VelStand-Rough | 1024×2000（S1b warm start + S2 teacher / S1b anchor） | `model_1999.pt` | PASS（错误 123 补跑） |
| S4 | SitStand-Flat | 1024×2000（从零） | `model_1999.pt` | PASS |

**错误 123**：`md_official_stack_chain.py:base_env()` 为防串味清除教师/anchor 环境变量，但 S3 导出同样重建 `PpoWithExpertBc`，触发 `tasks/distill.py:324` `BOARD_ADAPT_MISSING_STAND_TEACHER` fail-closed。修 `g4_export()` 增 `env` 参数，S3 走 `s3_env(s2_teacher, s1b_anchor)`；自检 26→28/28，补跑后 `FOR_THIS_BOARD_HD1910_65D reasons=[]`、`PASS_65D_15`、自包含 ONNX PASS。

## 2. G5 仿真基准判决（全部为本板 HD-1910 kp8 / 65D-15D backlash plant）

### S3 VelStand（`official_s3_velstand_65d_hd1910_1999.onnx`，84 s）
- 站立：`roll=-0.25° pitch=-0.23° fell=0%`。
- 直行：cmd vx 0.2/0.3/0.4 → 实测 **0.11/0.12/0.13 m/s**，fell=0%；偏航指令 ±0.3…±1.0 时 wz 仅 -0.03…-0.13 rad/s。
- **起身（6 类趴姿）rec=0.00%**（never_rose 0–12%，peak |w| 5.37–9.05 rad/s）。
- **推撞（vx 0.15 下 0.8/1.0/1.2 m/s）fell=100%、rec_of_fell=0%、up_at_end=0%**。
- 训练末 reward **-14.53**（`upright=0.017`、`recovery_success=0.0027`、`self_collisions=-0.7754`、`fallen_tax=-0.4592`）——不是欠训，是策略收敛到「躺平」。

### S4 SitStand（`official_s4_sitstand_65d_hd1910_1999.onnx`，70 s）
- 坐下：96% seated at end，fell 7%，time to seated 0.82 s p50，peak descent 0.206 m/s，max tilt 34.1° p50。
- CoM 偏移（-15…+15 mm）拒绝率 **0%**（无官方 SS-1 拒绝缺陷），fell 1%。
- **坐→站 rise：standing at end 0%、fell 0%**（time to standing 0.60 s p50 但 max tilt 33.3°，未达 z>0.10 且 tilt<15° 判据）。
- 坐姿头部扰动：27% leaned>20°、neck peak |τ| 1.370 Nm p50；后倾扰动 tip：79% recovered、22% flopped>60°。

## 3. 根因一手定位：S2 教师 attractor（非蒸馏实现错误）
- S2 StandUp 教师训练末 reward +36.98（非崩溃），但用 `md_standup_rise_probe.py`（5/5 自检）在**它自己的原生 `Mjlab-StandUp-Rough-MicroDuck` 环境**跑 6 类趴姿起身：**rec=0.00%**（peak |w| 5.96–9.24 rad/s），与 `velstand_bench` 中的 0% 一致。
- 这与官方 `microduck-software/.upstream/mr65d-src/docs/velstand_policy.md:234-248` 记录的 stand teacher attractor 完全同型（face-up 高角速度、躺平冻结）。
- 官方单变量修复：`ENABLE_JOINT_MASKED_TEACHER=True`（`expert_mask_cols = TEACHER_MASK_COLS = tuple(range(*_layout.JOINT_BLOCKS))` 即 65D 的 6:51、`expert_mask_tilt_deg=75`）：倾角 >75° 时教师输入关节位置/速度/上一步动作置 HOME，只从朝向给起身标签；中起身阶段（≤75°）恢复全观测。本板适配树该常量已按 65D 适配，仅需翻转开关。
- S4 rise=0% 的对照：官方 SitStand 基础配方为 4096×10000 iters，本轮仅 1024×2000（约 1/6 步数），坐已学会、站未学会 → 同配方续训。

## 4. 第二阶段（2026-12-25 03:42 后台启动）
`_ssh_helper/md_official_stack_phase2.py`（自检 **18/18 PASS**，状态 `official_stack_phase2_state.json`，日志 `official_train_logs/official_stack_phase2.log`，后台 task `1ULHPU`）：
1. **A：S3v8 masked-teacher 单变量重训**——从 S1b `model_3498.pt` warm start 重训 `official_s3v8_velstand_65d_hd1910` 1024×2000（仅 `ENABLE_JOINT_MASKED_TEACHER=False→True`，`ENABLE_WIDE_SPAWNS` 仍 OFF；64×5 冒烟 RC=0）；完成后 G4 导出 + `velstand_bench --only rise` 与 S3v7 0% 对照。
2. **B：S4b 同配方续训**——从 S4 `model_1999.pt` 原生 resume +4000 iters（→`model_5999.pt`，不设 WARM_START、保留 iteration/curriculum）；完成后 G4 导出 + `sitstand_bench` 与 S4 0% rise 对照。
- 任一父 ckpt 缺失或训练 rc≠0 即 fail-closed；板端零写入、`autonomous=false`、零物理动作、`ship_verdict=NOT_SHIPPABLE` 不变。

## 5. 证据文件
- G5 日志：`official_train_logs/g5_bench_s3_velstand.log`、`g5_bench_s4_sitstand.log`、`g5_bench_s2_rise.log`、`g5_probe_s2_standup_env.log`
- 探针：`_ssh_helper/md_standup_rise_probe.py`（5/5）
- 复盘：错误 123（G4 S3 教师 env）；错误 124（把 S3 起身 0% 先归为欠训，未先测教师原生环境）
