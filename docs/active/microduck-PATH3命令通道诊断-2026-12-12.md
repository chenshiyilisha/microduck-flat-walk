# MicroDuck PATH_3 第一步：命令通道诊断（2026-12-12）

> 范围：离线仿真 + 纯离线判定，**零板写、零 intent、零 torque、零刷机**。
> 承接 `microduck-训练深度优化-生效值门控与短微调试点-2026-12-11.md` §6：
> "不继续盲目加 std，回到执行器/命令通道诊断"。本文完成这一步。
> 结论先行：命令**注入正确**、策略**确实收到了并响应了命令**（raw action 与命令 1Hz 锁相 2.6°），
> 但身体速度只跟到约 1/3 且滞后 65° ⇒ **损失发生在策略输出之后**，不是"策略没收到命令"、
> 不是"频率 OOD"、也不是纯执行器延迟。微调 A/B 反而让策略连调制都放弃（解释 gain 崩塌）。
> `ship_verdict=NOT_SHIPPABLE`，任何上板仍须独立拍板。

---

## 1. 先查资料：纠正一个会带偏方向的先验（用户"有问题记得查资料"）

诊断前有一个分歧必须先厘清：项目长期记忆写着"undershoot ~45% 是 Gaussian 奖励的最优平衡点，
非训练不足"。若把"幅度欠增益"误判成"执行器物理限制"，会把 PATH_3 下一步引向错误方向。
一手核查结论：

| 来源 | 事实 | 对诊断的意义 |
|---|---|---|
| `mujoco.readthedocs.io/programming/simulation.html`（2026-12-12 查） | "MuJoCo simulations are deterministic, one exception: sensor noise" | 物理本身确定；波动来自 GPU 侧配置，不是 MuJoCo |
| `mjlab/utils/torch.py::configure_torch_backends` | 默认 `allow_tf32=True, deterministic=False` | **跨次 gain 漂移 Δ≈0.05**（实测），故判据绝不能靠单次绝对 gain 下结论 |
| `mjlab/tasks/velocity/mdp/rewards.py::track_linear_velocity`（一手源码） | `exp(-err²/std²)`，err 是基座系速度差 | 解释**静态幅度欠增益**（Gaussian 在大误差处梯度趋零），是幅度现象 |
| `microduck_constants.py:171-172` + 上游 AGENTS.md:69-78 | BAM 电压控 XL330；`delay_min_lag=3, delay_max_lag=6` | 延迟是**纯滞后**（3–6 步 @50Hz=60–120ms），只改相位、不改幅度 |
| `bam/mjlab.py::BamActuator.compute`（一手源码，`.upstream/bam-62bd8ce…`，2026-12-12 查） | 执行器 torque pipeline = 固件 PD（`compute_control`，`kp_fw` 有限）+ 电流/占空比限幅 + 电压降 `vin - vin_drop_gain×load` + DC 反电动势 + m6 摩擦（Coulomb/Stribeck/load-dependent） | **执行器层有多个幅度衰减机制**（不止纯延迟）：有限 P 增益的一阶幅频衰减、电流限幅、负载电压跌落、静摩擦吃小幅摆动。这些都能解释"action 有 1Hz 调制但 meas 弱"，是真候选机制而非空泛猜测 |
| 本轮受控实验 | 同 ckpt/seed/plant 连跑两次：gain 0.453 vs 0.504，phase 72° vs 72° | 坐实跨次噪声底；不能拿单次 gain 的绝对值做 A/B 判决 |

**关键区分**："幅度欠增益"（奖励平衡点）与"时变调制丢失"（本文测的 1Hz 调制深度）是两种不同现象。
延迟不改幅度 ⇒ 即使有 3–6 步延迟，也不能解释 1Hz 幅度被抹平。判据因此选**归一化的调制深度 + phasor 相位**，
而非单次 gain/nRMSE。

---

## 2. 方法与工具

1. **逐帧 trace 导出**：给 `eval_tracking.py` 加可选 `--trace-dir`（默认关、零副作用），
   导出 env 0 的 600 帧 `cmd_vx / meas_vx / meas_wz / action[14]`。改动后回归
   `pytest tests/test_eval_tracking_instrument.py tests/test_lowlevel_retrain_preflight.py` **50 passed**。
2. **离线诊断器** `md_cmd_channel_diag.py`（台账 `cmd-channel-diag`，41 工具）：
   - 命令注入检验（cmd 幅度）
   - 分段：cmd→meas 增益/滞后；cmd→每个 action 关节增益
   - **调制深度** `1Hz 幅度 / std(信号)`：纯正弦理论值 0.707，无 1Hz 能量≈0
   - **phasor**：cmd/action/meas 在 1Hz 的复相位，判断 action 是否锁相于命令
   - verdict：`LOSS_AT_POLICY_OUTPUT`（策略不调制）/ `LOSS_AFTER_POLICY_OUTPUT`（策略调制了、
     身体没跟上）/ `UNVERIFIED_*`；**刻意不断言"执行器"**，因单凭 trace 无法区分执行器带宽与
     步态→推进耦合，两者都在策略输出之后。
   - selftest 4/4（合成对照：策略层丢失 / 执行器层丢失 / 静态基准 / 命令未注入）。

---

## 3. 实测结果（三臂同仪器，sine 1Hz，seed 11，hd1910_kp8）

| 臂 | cmd 幅度/深度 | action 1Hz 深度 | action 相位 vs cmd | meas 1Hz 深度 | meas 相位 vs cmd | verdict |
|---|---|---|---|---|---|---|
| BASE `model_7999` | 0.100 / 0.707 | 0.410 | **+2.6°（锁相）** | 0.109 | +65.0° | `LOSS_AFTER_POLICY_OUTPUT` |
| A `resamp` | 0.100 / 0.707 | 0.167 | +197.5°（乱） | 0.077 | +143.4° | `LOSS_AT_POLICY_OUTPUT` |
| B `tight` | 0.100 / 0.707 | 0.131 | +35.0° | 0.069 | +106.2° | `LOSS_AT_POLICY_OUTPUT` |

证据：`.workbuddy/evidence/cmd-channel-diag-20261212.json`；逐帧原始 trace 在
`.workbuddy/evidence/trace-diag-20261212/{base_trace,armA_trace,armB_trace}/trace_1p0.json`。

---

## 4. 判决（区分已证 / 推断 / 证据不足）

**已证（有数据+一手依据）**：
1. 命令注入正确：cmd 1Hz 调制深度 0.707（=纯正弦理论上限），uniq_vx=25，波形完整写入。
2. 现行 `model_7999` 的策略**在响应命令**：raw action 的 1Hz 分量与 cmd 相位差仅 2.6°、
   调制深度 0.410。⇒ 排除"策略没收到命令"和"策略没编码命令"。
3. 身体速度响应远弱于动作：meas 深度 0.109（约 cmd 的 1/6）、相位滞后 65°。
   ⇒ 跟随失败发生在**策略输出之后**（action→关节→推进→base velocity 链）。
4. 3–6 步纯延迟只贡献 22–43° 相位、不改幅度 ⇒ 延迟不足以解释幅度丢失（与 E3 `lag_explains<0.08` 一致）。
5. 微调 A/B 后策略的 1Hz 动作调制从 0.410 掉到 0.167/0.131、相位错乱 ⇒ 上一轮 nRMSE 假绿的机制是
   **策略学会了少动（放弃调制）**，不是跟随变好；与判定器抓到的 gain 崩塌（0.49→0.25）互为印证。

**推断（有一手源码支撑的机制候选，本 trace 未单独量化主导项）**：
- 策略输出之后的幅度衰减，源码层面至少有三个可查机制（见 §1 `bam/mjlab.py`）：
  ① 固件 P 控制律有限 `kp_fw` 的一阶幅频衰减；② 电流/占空比限幅 + 负载电压跌落；
  ③ m6 摩擦（Coulomb/Stribeck/load-dependent）吃掉小幅高频摆动。
  另有步态层"关节角调制没转化成有效推进"的可能。本 trace 只证明衰减发生在策略输出之后，
  **不能区分上述哪一个占主导**；拆开需要动作频谱分关节功率 + 足端接触时序联合分析（下一步）。

**证据不足 / 未闭环**：
- 单 seed（11）、单 ckpt、单周期（1Hz）；未做 5Hz 与 step 的 trace。
- 真机侧仍 `INCONCLUSIVE_LIVE_TRACKING`，本诊断全是仿真侧。

---

## 5. PATH_3 下一步建议（供拍板，不擅自执行）

1. **不做**：继续收紧 reward std / 盲目重训低层——本轮已证那会让策略"少动"，nRMSE 假绿、gain 崩塌。
2. **先做（只读）**：把 action 14 维逐关节 1Hz 功率与足端接触/滞空时序对齐，判断"关节在动但没推进"
   还是"关节根本没动对"——这是把 `LOSS_AFTER_POLICY_OUTPUT` 拆成执行器 vs 推进耦合的关键。
3. **再评估**：若是推进耦合（步态层面），可能需要的是"命令→步幅/步频"的显式映射（新任务/上层闭环），
   而非低层 PPO 继续调参——对应 E3 §5 的"不靠 vx 命令通道做跟随"替代思路（`UNVERIFIED`，仅方向）。
4. 任何重训/上板/物理动作仍需用户独立拍板；`ship_verdict=NOT_SHIPPABLE` 不变。

---

## 6. 复跑命令

```bash
cd microduck-software
PY=.venv-mjlab/Scripts/python.exe
# 采集某 ckpt 的 1Hz 逐帧 trace
"$PY" tools/eval_tracking.py --checkpoint <ckpt> --plant hd1910_kp8 \
  --waveform sine --periods 1.0 --num-envs 24 --seconds 12 --warmup 2 \
  --solver-iters 100 --solver-ls 50 --seed 11 \
  --trace-dir <dir> --out <eval.json>
# 诊断（离线）
"$PY" -u ../.workbuddy/scripts/microduck-training/md_cmd_channel_diag.py \
  --trace <dir>/trace_1p0.json --out ../.workbuddy/evidence/cmd-channel-diag-20261212.json
```
