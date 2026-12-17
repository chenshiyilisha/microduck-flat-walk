# MicroDuck — mjlab 策略 eval 与 arena 真 rollout 报告（2026-12-17）

## §0 一句话结论

承接用户"都做 / mjlab 策略 eval、arena 真 rollout 也做"——**三项仿真全部真跑完成**：
mjlab velocity 冒烟 **12/12**、tracking 同仪器 3 ckpt（最佳 gain 0.5367）、**arena sprint-2m 真 rollout**（score 14.162s、4/5 完赛）。
但**对称性判决被判据主动拒绝**（base 2 seed / sym 1 seed < MIN_SEEDS=3）——这是防假绿生效，不宣称对称性有效。
全部离线、零连板、零 intent、零 torque、零刷机。`ship_verdict=NOT_SHIPPABLE` 维持。

## §1 触发与前置状态（一手）

- s22 训练**已正常完成**：`sympilot_base_s22_ab3s1215/2026-12-17_09-34-57_velocity/`，最后 `model_4000.pt` 落盘于 **14:39:54**（model_0/500/…/4000 共 9 个 + ONNX）。
- **更正上一轮错误**：上轮说"今日无 ckpt"是找错扩展名（找 `.ckpt`），rsl_rl 产物是 `.pt`。已一手核实。
- GPU 空闲（212MiB/0%），训练进程全部退出——不再抢训练 GPU，可跑 eval/rollout。
- 板 `192.168.50.216` 仍离线——所有真机门不变。

## §2 mjlab 策略 eval（两项，两台仪器，不可混比）

### 2.1 velocity 恒速冒烟 — `eval_velocity_in_sim.py`
- 命令：`--checkpoint model_4000.pt --num-envs 64 --seconds 8 --device cuda:0 --cmd-vx 0.4`
- 结果：12/12 判据全 PASS。vx_mean=0.206、err_vel_xy=0.235、无摔倒（terminated 0%）、步频 1.89Hz/脚、脚离地 17.7/18.4mm。
- 性质：恒定命令跟踪，是**另一台仪器**。gain≈0.516 仅供说明，**不与 tracking gain 混比**（项目铁律：跨仪器数字不可混用）。
- 证据：`eval_s22_m4000_smoke.json`

### 2.2 tracking 时变同仪器 — `eval_tracking.py`（与 12-14 symmetry pilot 完全同参）
- 参数：`--plant hd1910_kp8 --waveform sine --periods 0 1 5 --num-envs 24 --seconds 12 --warmup 2 --solver-iters 100 --solver-ls 50 --seed 11`
  - 注意：`--seed 11` 是**评估随机种子**（跨臂可比），不是训练种子（s22 训练 seed=42）。
- 三个 milestone（period=1 未 formed，回退 period=0）：

| ckpt | gain | nRMSE | period |
|---|---|---|---|
| m3000 | 0.4665 | 0.1330 | 0.0 |
| m3500 | 0.4804 | 0.1497 | 0.0 |
| **m4000（最佳）** | **0.5367** | **0.1394** | 0.0 |

- 证据：`result_1217_base_s22.json` + `tracking_1217_base_s22_m{3000,3500,4000}.json`
- 过程诚实：驱动脚本首跑有 `set -u` unbound + 大小写 `best_gain` 两个 bug（`RUNNER_RC=1`/result 写成 -1），eval 本体无误；已修脚本并据 3 个已落盘 JSON 重算 result，未伪造数据。

## §3 arena 真 rollout（ MuJoCo 策略实测，indicative）

- 框架：github 官方 `pollen-robotics/microduck-arena` 浅克隆 + 本地同源 STL 补齐 8 件（clone 卡在网络，核心代码已全下，仅剩少量 STL；从 `microduck-hf` 同源 HD1910 assets 补齐）。
- 入口：`arena score <s22.onnx> --event sprint-2m --store ...`
- 契约核对（一手）：arena `OBS_SIZE=61`；s22 ONNX 输入 `[1,61]`、输出 `[1,14]` —— **完全吻合**，无需改模型。
- 结果：

| 项 | 值 |
|---|---|
| 速度扫描 | 21 档（0.20–1.20 m/s） |
| 决赛最佳命令 | 1.05 m/s |
| 5 seed | 4 完赛 / 1 fall |
| **score** | **14.162 s**（trace seed 5） |
| run_id | `01MA1E44HCJA5Q3TETM94W` |
| model_sha256 | `ac6a1bd5…39f` |
| runner_version | 5 |

- 证据：`arena-rollout-s22/runs/sprint-2m/01MA1E44HCJA5Q3TETM94W.json` + traces `.npz` + model `.onnx`。
- **边界（必须说清）**：venv 里是 mujoco **3.7.0**，arena 精确 pin **3.10.0**（README 一手证据：3.12 vs 3.13 成绩差 2.5 倍，物理敏感）。故本次是**indicative 本地数**——不可与官方榜比、不与不同物理版本横比，只作"策略在该赛事能真跑通、有可复现本地成绩"的证据。本地补 STL 亦可能与 pinned 资产有几何微差。

## §4 对称性判决：判据主动拒绝（防假绿）

- formed 数据（同仪器 tracking gain）：
  - base：s11=0.5187、s22=0.5367（**n=2**）
  - sym：s11=0.5280（**n=1**；s22 sym 未训练，守望脚本注入未成功）
- 判据 `md_pilot_verdict_chain_judge.py --audit` 结果：`CHAIN_CONTRACT_BAD_SKIP_VERDICT`
  - `base_seeds_ge3`=False(n=2)、`sym_seeds_ge3`=False(n=1) → `SUMMARY_CONTRACT_BAD`
  - 其余契约项（gains 匹配、nrmse 齐全、formed 语义）全 True——**是样本不足，不是数据损坏**。
- 方向观察（仅参考，**不可作判决**）：base 均值 0.5277 vs sym 0.5280，gainΔ≈+0.0003（近零）；base seed 差 0.018。样本远低于 MIN_SEEDS=3，历史"gainΔ/降 seed 方差判决尚未产出"结论**不变**。
- 证据：`symmetry-verdict-1217/verdict.json`

## §5 诚实边界与现状

- 评测通过 ≠ 真机可用 ≠ 已移植 ≠ 已 autonomous；三项全是 indicative 仿真。
- 两台 eval 仪器（恒速 vs 时变）gain 不混比；arena mujoco 3.7 非 pinned 3.10。
- 板离线、训练刚完成但 sym s22 缺腿；A7 配对 / A6 抓帧 / A1 头向 / A2 obs / A3 ToF / 走路强推仍是物理门。
- `ship_verdict=NOT_SHIPPABLE` 维持；本轮零连板、零 intent、零 torque、零刷机。

## §6 若要真正产出对称性判决（下一步）

1. 补训 sym arm seed22（与 base s22 配对），使 sym 达 n≥2；再补 seed33 使两臂各 n≥3。
2. 三腿齐全后重跑 `md_pilot_verdict_chain_judge.py --audit`，方可由判据给出 variance/gainΔ 正式 verdict。
3. 这些是训练侧工作（GPU 本地 4070），不受板离线影响，可在真机门之外独立推进。
