# MicroDuck PATH_3 第二步：把 LOSS_AFTER_POLICY_OUTPUT 拆开（2026-12-12）

> 承接 `microduck-PATH3命令通道诊断-2026-12-12.md` §5.2「先做（只读）」。
> 全程离线仿真 + 离线判定，**零板写、零 intent、零 torque、零刷机**。
> `ship_verdict=NOT_SHIPPABLE` 不变。

## 1. 问题与一手依据

PATH_3 第一步已证：raw action 与 1Hz vx 命令锁相 2.6°、深度 0.410，但 body 只跟到 0.109 且滞后 65° ⇒ 损失在策略输出之后。当时**刻意没有断言执行器**，因为两个候选都在下游：

1. 执行器层：有限 P 增益、电流/占空比限幅、负载电压跌落、静摩擦（`bam/mjlab.py::BamActuator.compute` 一手，见上一份报告 §1）；
2. 推进耦合层：关节确实动了，但足端接触时序没把动作转成前进。

一手依据沿用上一份报告已核来源（Mujoco 确定性、mjlab TF32/deterministic=False 导致 gain 漂移 Δ≈0.05、BAM 执行器 pipeline、delay 3–6 步只改相位不改幅度），本轮不重复检索、不新增外部结论。

## 2. 采集扩展（eval_tracking.py）

`--trace-dir` 原有 env0 逐帧 `cmd_vx/meas_vx/meas_wz/action[14]` 不足以区分上述两者。本轮在 `trace=True` 分支额外导出：

- `joint_pos[14]`：实测关节角（执行器之后的真实机械结果）；
- `joint_pos_target[14]`：目标关节角；
- `joint_vel[14]`：关节速度；
- `contact_found[2]`：来自官方 `feet_ground_contact` 接触传感器 `contact.data.found > 0`。

默认 `trace=False` 时零副作用；新增纯函数 `validate_trace_payload()` 在写盘前校验所有序列等长、14 维关节行、2 维接触行，避免半截证据落盘。回归 `pytest tests/test_eval_tracking_instrument.py tests/test_lowlevel_retrain_preflight.py` **56 passed**（原 50 + 新增 6 个 schema 正负对照）。

## 3. 判定器（propulsion-locus，离线只读）

新工具 `md_propulsion_locus_judge.py`，selftest **7/7**（执行器运动丢失 / 接触卡死 / 带外抖动 / 耦合丢失 / 无调制关节 / period=0 / 旧 trace 缺字段）。结构链：

```
策略输出 action[14] → 实测关节 joint_pos[14] → 足端接触 → 身体 meas_vx
```

关键修正（本轮真实数据抓出来的判据 bug）：**步态频率不等于命令频率**。最初版本要求 contact 在 1Hz 有调制（阈值 0.15），真实 BASE 只有 0.054，一度误判 `PROPULSION_CONTACT_LOSS`；但接触在 **2.2Hz** 深度 0.48、双足 duty 0.546/0.468 —— 是健康的 2.2Hz 步态。现改为在 0.5–5Hz 频带找主导调制频率，1Hz 深度只作为证据字段保留，不当门槛。

第二个修正：调制深度是归一化量，微小绝对幅值也能拿高分。合成负对照里 0.001 幅值的 1Hz 身体正弦被判成完美跟随；现加 `body_amp_ratio = |body@1Hz| / |cmd@1Hz| ≥ 0.10` 的绝对门控。

## 4. BASE 真判结果

同仪器复跑 `model_7999.pt` / `hd1910_kp8` / sine 1Hz / 24env / 12s / warmup 2s / solver 100×50 / seed 11。命令返回 rc=1 是 `path 3: no period tracks` 的业务判定，trace 文件已正常写出并通过 schema 校验。

证据：`.workbuddy/evidence/propulsion-locus-20261212.json`、扩展 trace `.workbuddy/evidence/trace-diag-20261212/base_trace_ext/trace_1p0.json`、完整 eval `.workbuddy/evidence/trace-diag-20261212/base_eval_extended.json`。

| 环节 | 实测 | 判读 |
|---|---|---|
| 被调制关节 | 只有 joint 9 过 `act_depth≥0.20`（0.432） | 其余 13 维在 1Hz 基本不动；结论只针对 joint 9 |
| action → joint_pos | 0.432 → 0.551，**比值 1.28**；相位滞后 48.2° | 关节**确实动到了**，排除「执行器没动」主导 |
| 足端接触 | 1Hz 深度 0.054；主导频率 **2.2Hz**、深度 0.482；duty 0.546/0.468 | 接触健康，但步频 ≠ 1Hz 命令频率 |
| 身体响应 | 1Hz 幅值 0.040 = 命令 0.100 的 40%；但深度只有 0.134 | 1Hz 成分存在，却淹没在 2.2Hz 步态噪声里 |

**verdict = `PROPULSION_COUPLING_LOSS`**。含义：在 BASE 策略下，命令被策略编码成 joint 9 的 1Hz 动作且关节跟随，瓶颈出现在「关节动作 → 足端接触 → 前进速度」的推进耦合/步频映射，而不是关节执行器带宽。

## 5. 不能说什么 / 未闭环

- 单 seed（11）、单 ckpt、单周期（1Hz）、单 env0 trace；**结构定位，不证因果**。
- 不能据此断言「提高执行器 P 或换件无用」——只说明这条 trace 里关节位置跟上了 1Hz 调制；执行器负载/电流仍可能限制推进，需要腿上带载幅频或足端力数据才能排除。
- 不能据此直接开训：训练杠杆深研已判定 kp8 plant 软件调参到物理天花板；本结果是**命令→步幅/步频显式映射**方向的支持证据，仍是 `UNVERIFIED`，需独立拍板。
- 真机侧仍 `INCONCLUSIVE_LIVE_TRACKING`；本轮全部仿真。

## 6. 固化

- 台账新增 `propulsion-locus`，共 **46 tools**；门禁 §4.89（selftest 7 + 真判 1 + 旧 trace 负对照 1 = 9），总计 **2221 判据**。
- 用户级 Skill `microduck-toolbox/SKILL.md` 与 `references/tools.md` 已同步。
- 未改板、未刷机、未发 intent、未上力。
