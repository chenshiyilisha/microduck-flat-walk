# MicroDuck err_yaw 机制分解：S1 判据指标混淆（一手发现，2026-12-19）

> 用户「再查查有什么可展开研究的」→ 补训空档第四条诊断线。全程只读 eval.json、
> 复用冻结的 v2 gate，**不改任何判据阈值、不占 GPU、不写板**。
> `ship_verdict=NOT_SHIPPABLE` 不变。

## 0. 一句话结论

`error_vel_yaw` 是**瞬时 |ω| 的时间均值（摆动幅度）**，被项目当"偏航表现"用；
但实测 aug 的 err_yaw 有 **95% 是原地摆动**（净转向≈0），ctl 有 **36% 是系统性转向**。
两者机制构成完全不同，导致 S1 的 err_yaw CV 门在**拿苹果比橘子**：
把判决输入从 err_yaw 换成纯摆动幅度 osc_abs，verdict 从 **FAIL 翻成 PASS**。
⇒ S1 红的物理意义不是"对称增强没降方差"，而是"ctl 稳定地走歪压低了它自己的 CV"。
**本发现只做诊断，冻结的 v2 判决与阈值一个不动。**

## 1. 一手公式与分解定义

`mjlab/tasks/velocity/mdp/velocity_command.py:70`（venv 与 .upstream 逐字一致）：

```python
self.metrics["error_vel_yaw"] += (
    torch.abs(self.vel_command_b[:, 2] - self.robot.data.root_link_ang_vel_b[:, 2])
    / max_command_step
)
```

cmd 冻结 wz=0 时 `err_yaw = E|w_z|`（瞬时角速度的**绝对值**累加均值 = 摆动幅度）。
同项目 `gate_p3_yaw.py:53-66` 早已写明：

> cmd 冻结 wz=0 时，`error_vel_yaw` 是瞬时 |ω| 误差（kp32 实测 ≈1.2 rad/s），
> 而 `yaw_drift` 是净转角/时长（中位 14 deg/s ≈0.25 rad/s）。两者差 4.8×
> 不是矛盾：同次里 signed mean ω = 0.043 rad/s ≈ signed drift 2.52 deg/s，
> 即净转角小、瞬时在**摆**（等效 ±17° @ 1 Hz 的步态偏航摇摆）。

分解（Jensen: E|w| ≥ |E[w]|）：

| 量 | 定义 | 物理意义 |
|---|---|---|
| `err_yaw` | `E|w_z|`（official metric 原值） | 摆动 + 转向的混合量 |
| `abs_wz_mean` | `|E[w_z]|`（speed.wz_mean 取绝对值） | 系统性净转向 |
| `osc_abs` | `err_yaw − abs_wz_mean` ≥ 0 | 纯摆动幅度 |
| `drift_share` | `abs_wz_mean / err_yaw` ∈ [0,1] | 净转向占 err_yaw 的比例 |
| `osc_share` | `1 − drift_share` | 摆动占 err_yaw 的比例 |
| `frac_same_sign` | eval 自带 | 1.0=所有 env 朝同向转；0.5=抛硬币（随机） |

工具 `tools/yaw_mechanism_decompose.py`，selftest 5 对照全过（Jensen 恒等式、
纯摆动、纯转向、恒真缺陷负对照、temp 隔离不写回原证据）。

## 2. 真实数据：两臂机制构成完全不同（3 seed 11/22/42）

| 指标 | aug（对称增强） | ctl（对照） | 解读 |
|---|---|---|---|
| err_yaw mean / CV | 0.584 / **10.83%** | 0.673 / **4.02%** | 原判据：aug CV 反而更高 → FAIL |
| drift_share | **0.049** | **0.361** | ctl 有 36% 是系统性转向，aug 只有 5% |
| osc_share | **0.951** | **0.639** | aug 95% 是原地摆动 |
| drift_deg_s (net) | 3.9°/s | **15.8°/s** | ctl 净漂移 4× 于 aug |
| frac_same_sign | 0.56（随机） | 0.60（随机） | 两者 signed 都接近抛硬币，但 ctl 转向幅度大 |
| osc_abs CV | 9.39% | **16.31%** | 换成纯摆动后 aug CV **反而更低** |

逐 seed 的关键数字（`aug_s22` 是 err_yaw 离群点）：

| seed | err_yaw | wz_mean | drift_share | osc_share |
|---|---|---|---|---|
| aug_s22 | 0.6948 | 0.0464 | 0.067 | 0.933 |
| aug_s11 | 0.5527 | 0.0216 | 0.039 | 0.961 |
| ctl_s11 | 0.6966 | 0.3618 | 0.519 | 0.481 |
| ctl_s22 | 0.6353 | −0.1864 | 0.293 | 0.707 |
| ctl_s42 | 0.6882 | 0.1857 | 0.270 | 0.730 |

## 3. 关键实验：S1 verdict 对指标选择敏感（会翻转）

复用冻结的 `gate_sym_pilot.judge()`，只把喂进去的 `error_vel_yaw` 换成分解量，
写入 temp 目录（**不写回真实证据**），同一套 S1/S2/S3 阈值：

| 喂给 S1 的 yaw 指标 | aug CV | ctl CV | 门 = 0.95×ctl | S1 err_yaw | verdict |
|---|---|---|---|---|---|
| 原 `err_yaw`（混合） | 10.83% | 4.02% | 3.82% | 红 | **FAIL** |
| `osc_abs`（纯摆动） | 9.39% | 16.31% | 15.49% | 绿 | **PASS** |
| `abs_wz_mean`（纯转向） | — | — | — | 红 | FAIL |

**符号完全反转**：原口径 aug 方差比 ctl 大（10.83 vs 4.02），纯摆动口径 aug 比 ctl 小
（9.39 vs 16.31）。`abs_wz_mean` 口径仍 FAIL——两种物理机制给出相反结论。

### 为什么会翻（物理解释，非数字游戏）

- **ctl 稳定地走歪**：ctl 的 err_yaw 里 36% 是系统性转向（wz_mean ±0.19~0.36），
  每个 seed 都朝各自方向稳稳转 → 跨 seed 的 err_yaw 方差被"稳定的转向"稀释到 4.02%。
- **aug 随机地摆动小**：aug 几乎不转向（wz_mean 0.01~0.05），err_yaw 95% 来自步态摆动，
  摆动是随机的 → 跨 seed 方差 10.83%（被 aug_s22 单点从 ~1% 拉高，见离群诊断文档）。
- ⇒ S1 判的是"谁的混合指标更稳"，**不是**"对称增强有没有降方差"。
  ctl 的"稳"来自稳定的系统性偏航，aug 的"不稳"来自随机摆动——两者不可类比。

## 4. 诚信边界（红线，必须记住）

1. **不改判据**：这个发现绝不构成"把 err_yaw 换成 osc_abs"的理由。那是看到 FAIL 后
   事后改判据造假绿，与把离群点移出门同性质。**冻结的 v2 判决与所有阈值原样保留**。
2. **只做诊断**：`osc_abs` / `drift_share` 作为诊断量附在判决旁边，让读判决的人知道
   err_yaw 门红的物理意义，但**不参与** PASS/FAIL/UNDETERMINED 判定。
3. **敏感性 ≠ 新判决**：#3 的翻转是"指标选择敏感性"的证据，不是"真实 verdict 应为 PASS"。
4. **n 小诚实**：ctl 仅 3 seed（s7/s101 补训未完），CV 估计不稳；但机制构成差异
   （drift_share 0.049 vs 0.361，7×）远大于采样波动，结论方向稳健。
5. **不宣称对称性有效/无效**：本诊断只说明 S1 的 err_yaw 门语义混淆，不下策略优劣结论。

## 5. 对即将到来的 5-seed 正式判决的影响

- 若 5-seed 判决仍 FAIL 且红在 `S1(err_yaw)`：**照实报 FAIL**，同时附本诊断说明——
  红的物理意义是"aug 摆动方差大 + ctl 稳定转向稀释了方差"，不是"对称性增强失败"。
- 若 LOO 翻转 → UNDETERMINED：本诊断提供机制层面的佐证（两臂机制构成不同，
  CV 比本就不可比）。
- 无论哪种，**阈值与判据链不动**；若要真正改判据，须另开预注册流程、重设对照、重跑。

## 6. 边界与不变项

- 全部只读 eval.json + 临时目录替换，零 GPU、零训练启停、零写板、零 intent/torque。
- 不读 robotd 部署档，不作整机签收，`ship_verdict=NOT_SHIPPABLE` 不变。
- 一手出处：velocity_command.py:70、gate_p3_yaw.py:53-66、eval_velocity_in_sim.py:624-639。
- 证据：`yaw-mechanism-20261219/decompose_3seed.json`、`decompose_3seedctl.json`。
