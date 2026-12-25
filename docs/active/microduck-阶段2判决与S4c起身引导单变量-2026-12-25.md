# 官方栈线阶段2判决与 S4c 起身引导单变量（2026-12-25）

> 口径：全部为本板 HD-1910-C001 / kp_fw=8.0 / 65D-15D 仿真训练与 G4/G5 评测；无板写入，`ship_verdict=NOT_SHIPPABLE`。

## 1. 阶段2 链末尾两个脚本口径错（错误125，非训练失败）

`md_official_stack_phase2.py` 以 exit 2 结束、`status=S4B_FAILED`，但 S3V8 2000 步与 S4B 续训 4000 步均 `rc=0`。两个独立脚本 bug：

1. `md_official_adapted_pipeline.py:220` `task_for_run_dir()` 只反查 `STAGES` 五个 exp 名，新单变量变体 `official_s3v8_velstand_65d_hd1910` 被判 `TASK_ID_UNKNOWN` → G4 导出失败。
2. 链脚本硬编码 S4B 末轮 `model_5999.pt`；一手 `rsl_rl/runners/on_policy_runner.py:128-133` 表明循环内按 0-based `it % save_interval == 0` 存盘、结束后另存 `model_{current_learning_iteration}.pt`，续训 `start_it=1999+4000` 的末轮号是 **5998**（日志末行 `Learning iteration 5998/5999`），真实终版是 `model_5998.pt`。

修复：`EXP_TASK_ALIASES` 显式白名单（禁模糊前缀）、`final_ckpt()` 按最大迭代号取终版、`--finish` 仅补跑已完成终版 G4/G5 不重训。自检 `29/29`、`20/20`。补跑 3m18s 全绿，`status=PHASE2_DONE`。

## 2. G4/G5 判决（阶段2 终版）

| 策略 | G4 导出 | G5 关键结论 |
|---|---|---|
| S3V8 `official_s3v8_velstand_65d_hd1910_1999.onnx`（掩蔽教师） | PASS | `rise` 6 类趴姿起身 **rec=0%**（`home face-up never_rose=100`、`peak_w_p50=1.96`；其余 6.18–7.79 rad/s） |
| S4B `official_s4_sitstand_65d_hd1910_5998.onnx`（同配方 +4000） | PASS | sit 96% seated / fell 4%；`sit_com` refused 0%；**rise standing 0%**（peak rise 0.133 m/s，max tilt 34.1°）；`head_stand` still standing 0%；`tip` recovered 82% |

对照 S4 `model_1999`：坐 96% / 坐→站 0%。**同配方续训 4000 步完全未改变坐→站能力**，按错误124不得再盲目堆步数。

## 3. 决定性一手诊断：S2 起身教师本身失效

官方 `docs/velstand_policy.md:234-248` 记录 v8 用 `ENABLE_JOINT_MASKED_TEACHER=True`（>75° 时把教师全部关节 obs 置 HOME）可把 `alpha_stand` 6 类趴姿起身救回 93–100%。本板已在 `md_standup_rise_probe.py` 加 `--mask-joints`，复用训练同款 `distill.py` 的 `fallen_mask_from_obs` + `expert_input`（`JOINT_BLOCKS=6:51`），闭环喂给本板 S2 教师 `official_s2_stand_teacher_65d_hd1910_9749.onnx`：

| 姿态 | 未掩蔽 rec / never_rose / peak\|w\| | 掩蔽关节 rec / never_rose / peak\|w\| |
|---|---|---|
| home face-down | 0.00 / 0.00 / 5.96 | 0.00 / 3.12 / 6.04 |
| home face-up | 0.00 / 3.12 / 8.23 | 0.00 / 96.88 / 1.98 |
| home side | 0.00 / 0.00 / 7.76 | 0.00 / 56.25 / 4.20 |
| rj face-down | 0.00 / 0.00 / 7.32 | 0.00 / 9.38 / 6.95 |
| rj face-up | 0.00 / 0.00 / 9.24 | 0.00 / 90.62 / 7.06 |
| rj side | 0.00 / 0.00 / 8.87 | 0.00 / 18.75 / 7.57 |

**结论（一手实测，不是推断）**：官方 v8 掩蔽开关在本板 S2 教师上不但没救回起身，反而让 face-up 从「剧烈尝试」退化为「躺平」。S3/VelStand 起身 0% 的根因在 S2 起身教师（本板 HD-1910 kp8 物理 + 1024 envs 训练量），不在学生步数或掩蔽实现。该线需另立 S2b 教师重训，不并入 S4c。

## 4. S4c 单变量重训（进行中）

S4/S4B 全程 `Episode_Reward/rise_bootstrap <= 0.008`（官方原权重 0.75、`max_vz=0.08` → 单步上限仅 0.06），策略从未在 STAND 指令下发现向上发力；坐下因 `descent_speed`/`posture_height` 充分奖励而 96% 达成。

- **单变量**：`MICRODUCK_SITSTAND_RISE_BOOTSTRAP_WEIGHT` 环境变量，默认 `"0.75"`（官方原配方不变），S4c 设 `"4.0"`（5×）。其余配置与 S4 逐字节一致。
- **纪律**：按「奖励改动→从零重训」，1024 envs × 2000 iters 从零起，不续 S4B 的「坐住」局部最优。
- **链**：`md_official_stack_phase3.py`（10/10 自检）→ 冒烟 64×5 → 全训 → G4 `official_s4c_rise_bootstrap_65d_hd1910_1999.onnx` → G5 `sitstand_bench`；与 S4B 同仪器对照。状态 `official_stack_phase3_state.json`。

产物与日志：
- `.workbuddy/evidence/official_s3v8_velstand_65d_hd1910_1999.onnx`、`official_s4_sitstand_65d_hd1910_5998.onnx`
- `.workbuddy/evidence/official_train_logs/g5_bench_s3v8_rise.log`、`g5_bench_s4b_sitstand.log`、`g5_probe_s2_masked_rise.log`、`official_stack_phase2.log`、`official_stack_phase3.log`
- 脚本：`md_official_stack_phase2.py`、`md_official_stack_phase3.py`、`md_official_adapted_pipeline.py`、`md_standup_rise_probe.py`

## 5. S4c 结果与诊断翻案（2026-12-25 10:0x）

`md_official_stack_phase3.py` `PHASE3_DONE`（G4 PASS，G5 rc=0）：

| 指标 | S4B `5998` | S4c `1999`（rise_bootstrap 4.0） |
|---|---|---|
| sit seated at end | 96% | **100%** |
| sit_com refused | 0% | 0% |
| rise standing at end | 0% | 0% |
| rise time to standing p50/p90 | nan/nan | **0.52 / 0.58 s** |
| rise peak rise m/s p50/p90 | 0.133 / 0.153 | **0.193 / 0.223** |
| head_sit still seated | 81% | **100%** |
| tip recovered | 82% | **100%** |

S4c 训练末 `rise_bootstrap=0.0205–0.0306`（S4/S4B ≤0.008），`rise_speed=-0.0093`（非速度上限导致）。

**错误126 翻案**：`standing at end 0%` 是 `(z>0.10) & (tilt<15)` 合取判据。`md_sitstand_z_diag.py`（5/5）拆开 S4c rise 轨迹：8 s 时 `z_p10/p50/p90 = 0.1117/0.1125/0.1129`、**98.8% 已达站立高度**；但 `tilt_p50/p90 = 31.29°/31.67°`、`pitch_back_pct=1.2%`（前倾）、`tilt_lt_15_pct=0.8%`；`force_abs_max p50/p90 = 1.317/1.437 Nm < 1.56 Nm` 上限（`force_limit_pct=0.0`）——**不是起不来、也不是力矩饱和，是稳停 31.3° 前倾**。`head_stand` 从直立 HOME 起也主动前倾到 31.6°。证据 `official_train_logs/s4c_z_diag.json`。

## 6. S4d 单变量重训（进行中）

- 相对 S4c 仅改 `MICRODUCK_SITSTAND_UPRIGHT_WHILE_TALL_WEIGHT` 1.5→**6.0**（默认 1.5 官方不变），`rise_bootstrap` 保持 4.0；按「奖励改动→从零重训」1024×2000 从零。
- `md_official_stack_phase3.py` 已通用化（`--exp/--tag/--rise-bootstrap/--upright-weight/--state`，自检 12/12），状态 `official_stack_s4d_state.json`；完成后自动 G4 + G5，与 S4c 同仪器对照。

## 7. S4d 结果与错误127基线修正（2026-12-25 11:4x–11:5x）

`official_s4d_upright_65d_hd1910_1999.onnx` G4 PASS / G5 rc=0（相对 S4c 仅 `upright_while_tall` 1.5→6.0）：

| 指标 | S4c `1999`（1.5, 0.40） | S4d `1999`（6.0, 0.40） |
|---|---|---|
| sit seated at end | **100%** | 13% |
| sit_com refused | **0%** | 58% |
| sit fell | 低 | 34% |
| rise standing at end | 0% | 0% |
| rise 8s z>0.10 / tilt p50 | 98.8% / 31.29° | 94.1% / **28.63°** |
| head_stand still standing | 0%（主动前倾 31.6°） | 0%（max tilt 33.0°） |
| tip recovered | 100% | 98% |

**判决**：加性 `upright_while_tall` 6.0 只把 tilt 降 2.66°（仍 0% 达标），却把坐下链路打崩，净回归；印证官方 `AGENTS.md:317-319` 加性妥协盆地结论，加性权重不是解法。

**错误127**：S4e 队列在 S4d 出结果前写死了继承 6.0，构成双变量混杂。已中止旧 S4e 并归档 `official_stack_s4e_state.aborted-20261225-1156.json`；以 S4c 已验证基线（`rise_bootstrap=4.0`、`upright_while_tall=1.5`）重启 S4e，**仅改** `posture_composite.upright_std 0.40→0.25`。`md_sitstand_z_diag.py --composite`（7/7）给出 8s 因子分解：height 0.956、upright(0.40) 0.466、upright(0.25) 0.141、pose 0.755 ⇒ 0.25 会把 28.6° 前倾的乘积因子再压 3.3×，梯度仍可见。

## 8. S4e 干净单变量结果与关闭（2026-12-25 12:54）

`official_s4e_composite_upright_65d_hd1910_1999.onnx` G4 PASS / G5 rc=0（`H0Wgea` rc=0，`PHASE3_DONE`）。相对 S4c 仅 `posture_composite.upright_std 0.40→0.25`（`rise_bootstrap=4.0`、`upright_while_tall=1.5` 与 S4c 一致，无错误127 混杂）：

| 指标（256 envs 同仪器） | S4c `1999`（0.40） | S4e `1999`（0.25） |
|---|---|---|
| sit seated at end | **100%** | 93% |
| sit fell | 低 | 9% |
| sit_com refused | 0% | 0% |
| rise standing at end | 0% | 0% |
| rise time to standing p50/p90 | **0.52 / 0.58 s** | 1.19 / 1.25 s |
| rise max tilt p50/p90 | 31.29° / 31.67° | 32.2° / 33.9° |
| head_sit still seated | **100%** | 99% |
| tip recovered | **100%** | 87% |

**判决**：收紧 `upright_std` 只把乘积 upright 因子从 0.466 压到 0.141，但 8 s 仍稳停 ~32° 前倾（rise 0%），且 sit / tip 均小幅退化——**该单变量线关闭**。S4d（加性权重 6.0）与 S4e（收紧标准差 0.25）两次干净单变量都未治 31° 前倾，支持「样本量 31–96× 差 + 物理参数未闭合 + S2 教师起身 0%」为主因，已按 `microduck-查资料最优方案-第三方权重穷尽与65D反向起点课程-2026-12-25.md` 接 2048×6000（12.3M env-steps）大样本 StandUp 训练。
