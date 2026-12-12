# 训练杠杆深研：软件侧优化已到物理天花板（2026-12-12）

> 用户诉求："多查查资料，深入研究训练相关，深度优化，让训练达到最好效果"。
> 结论先行：**当前 kp8 plant 下，软件侧训练调参（std / 命令窗口 / 换 L1 奖励 / 改命令分布）已到物理天花板；
> 再训只会得到假绿。真正能提升速度跟随增益的杠杆在执行器层（固件 P / 带宽 / 硬件），属于写板或换件门，须独立拍板。**
> 全程离线、零板写、零 intent、零 torque、零重训，`ship_verdict=NOT_SHIPPABLE`。

---

## 1. 一手资料（多源检索 + 原文核对）

| 来源 | 关键结论 | 对本项目的意义 |
|---|---|---|
| Hwangbo et al. 2019, Science Robotics (arXiv:1901.08652) | 执行器网络是 sim2real **必要条件**：理想执行器训练的策略"一步都迈不出去"；学习模型力矩误差 0.740 Nm vs 理想模型 3.55 Nm | 执行器建模不是锦上添花；瓶颈在"策略输出后"时有源码/论文依据 |
| PACE 2025 (arXiv:2509.06342, Bjelonic/Hutter) | 先辨识执行器再随机化；4n+1 参数 + CMA-ES；不在错误默认模型上扩 DR | 我们已有 plant 辨识（`plantFreq`/`probe_kp5_bandwidth`），方向一致 |
| UAN 2025 (arXiv:2502.10894, 原文核对) | 命令每 7 s 采样 + 2–5 s 线性插值；观测历史 H=10 (200ms)；policy-lag 随机化 0–6 步；用方波/正弦/高斯噪声采集执行器数据 | 我们命令是 3–8 s **恒定保持**（缺插值）；延迟 delay 3–6 步已覆盖 lag 随机化 |
| mjlab `track_linear_velocity` 一手源码 | `reward = exp(-err²/std²)`，大误差处梯度趋零 | 静态欠增益的自然平衡点；换 L1 理论梯度恒定但需验证 |
| Isaac Lab Actuators 官方文档 | `BamActuatorCfg` = 辨识的电压域伺服（固件 P + PWM + DC 电机 + 负载相关齿轮摩擦） | 我们 plant 就是这类模型，幅度衰减机制有多个（P 律/电流限/电压降/摩擦） |

---

## 2. 本轮三次翻案（关键，避免走弯路）

### 翻案一："训练命令从没见过时变 → 重训时变命令能救跟随" —— 部分证伪
- 假设：训练 twist 是 `(3.0, 8.0)s` 恒定保持（已由 `make_microduck_velocity_env_cfg()` 实读确认 `class_type=VelocityCommandCommandOnly`），
  mjlab 全仓零 sine/chirp 命令 term ⇒ 部署时变命令是 OOD。UAN 论文也支持命令应插值。
- **证伪证据**：既有基线 eval 的 `period=5.0s` 相位滞后 **0.0°**——比训练分布更慢的周期完全跟得住相位。
  失败纯粹是幅度 `gain≈0.478`（而 `period=0` 静态也只有 `gain=0.506`）。
- 结论：不是"频率 OOD"，是**静态幅度欠增益**。改命令分布训练救不了 gain。这与 E3 判决"20 s 慢周期仍不跟 ⇒ 限制是命令通道响应弱而非频率"一致。

### 翻案二："收紧 reward std 能提 gain" —— 在 kp8 plant 上符号相反
- 历史 XL330 线：`std 0.3162→0.2` 使 ratio `0.623→0.773`（+24%，有效）。
- 当前 HD1910 kp8 线（12-12 两臂短微调）：`std 0.3162→0.2236` 使 gain **`0.49→0.25`（崩塌）**；
  命令窗口 `3–8→0.1–0.5s` 使 gain `0.49→0.18`（崩塌）。判定器两臂均 REJECTED。
- 结论：同一操作在不同 plant 上符号相反 ⇒ HD1910 的瓶颈是 **BAM 执行器物理**，不是奖励形状。
  据此推断换 L1 奖励形状在 kp8 plant 上大概率同样无效或崩塌（未实测，标"推断"）。

### 翻案三："BAM 相位滞后 ~170ms 没建模" —— 已订正为旧数
- `plant_spec.py` 的 kp8 caveat 写"bench ~170 ms pure delay"，但项目自己的
  `tools/hd1910/phase_gap_vs_load.py` 已把它订正：43 ms 是 4.5 V 台架数被误读成部署数；
  沿 u 外推到训练电压域（6.5–8.2 V）是 **11–17.5 ms**，落在训练 delay 15–30 ms 带内。
- 结论：延迟已覆盖，不是缺口。不能用订正前的旧 caveat 当新发现。

---

## 3. 执行器带宽：reward 改不动的硬上限（一手实测）

`out/plantFreq_kp5_v45.json`（kp=5、vin=4.5 V、free shaft，与训练同一个 plant 对象；空载=腿的上界）：

| 频率 | 幅度增益 | 相位滞后 | duty 饱和 |
|---|---|---|---|
| 1.00 Hz | 0.690 | 58.5° | 0 |
| 1.50 Hz | 0.532 | 75.7° | 0 |
| 1.89 Hz（步态频率） | 0.439 | 86.4° | 0 |
| 2.50 Hz | 0.333 | 100.4° | 0 |

`probe_kp5_bandwidth.py` 源码注释明确：slew limit（5.2155 rad/s）与 duty clamp 在电机看到命令前就作用，
"the shortfall ... gives a ceiling on stride, hence on speed, **that no reward change can cross**"。
相位滞后在外推到训练电压域后基本被 delay 带覆盖（翻案三），但**幅度增益的衰减是物理的、reward 无法突破**。

> 边界：free-shaft 是伺服环的上界，真实腿加惯量/接触只会更低。0.439 是**关节幅度增益**，不等于整机 `vx` 增益；
> 判定器只把它当作"候选 gain 不应超过关节执行器上界很多"的粗闸门（+0.05 容差），不是精确预测。

---

## 4. 固化：训练杠杆判定器 `md_training_leverage_judge.py`

- 台账 id `training-leverage`（42 工具），门禁 §4.86（+12 判据，总 2172），`--selftest` **9/9**。
- 判据（防止再次假绿）：
  1. `gain_delta > NOISE_FLOOR(0.05)` 且 `≥ GAIN_MIN_DELTA(0.15)`——扣掉 TF32 跨次漂移，且必须实质提升；
  2. `nRMSE ≤ 0.40`——回归误差达标，**但与 gain 同看**，单独下降不算；
  3. `seeds ≥ 3`——单 seed 只能 PILOT，不得升级配方；
  4. `candidate_gain ≤ 关节执行器上界 + 0.05`——防止测到超物理的数；**按 plant 复用是禁止的**（`no_ceiling` 标记），
     这是本轮真判时実际抓到并修复的 bug：XL330 历史臂 gain 0.773 曾被误套 HD1910 上界 0.439。
- 真判证据：`training-leverage-verdict-20261212.json`
  - `HD1910_kp8_std_tight` → REJECTED（gain Δ−0.249）
  - `HD1910_kp8_window` → REJECTED（gain Δ−0.324）
  - `XL330_std_tight_history` → REJECTED（单 seed + 无 nRMSE，历史佐证性质）
  - CLI 三态对照：nRMSE 假绿 → REJECTED；单 seed → REJECTED；gain 足 + 3seed → ACCEPTED。

---

## 5. 什么才是"最好效果"——诚实的优化路径

按证据强度排序：

1. **已证无效（不要再试）**：在 kp8 plant 上调 std、改命令窗口、换命令分布训练、盲目换 L1 奖励——
   要么 gain 崩塌，要么被执行器带宽卡死，且无整机无法验证。
2. **真正杠杆（需独立拍板，属写板/硬件门）**：
   - 固件 P：5→8 已使台架 gain 0.435→0.623（+43%），但 kp8 sim 偏乐观、电流 +27%/jerk +15%；P12/P16 整机数不跟随。
   - 执行器带宽/齿隙/硬件：BAM slew limit 是硬上限；换更低齿隙/更高带宽执行器才可能实质抬高 gain 天花板。
   - 若上板后 BA-X-4 真机跟踪仍判 PATH_3 且复现 undershoot，才触发 E4 重训计划的重开条件（见 `microduck-低层重训执行计划-...E4` 的 `reopen_when`）；**当前无整机，触发前保持冻结**。
3. **可继续的离线工作**：用判定器守住每次训练改动；把本轮"gain 必须与 nRMSE 同看、跨 plant 天花板不可复用"的教训固化。

---

## 6. 验收与边界
- 判定器 selftest 9/9、CLI 真判 + 负对照通过；全量门禁 rc=0，**2172 判据**；台账 42 工具；toolbox Skill 同步。
- 全程离线，**零板写 / 零 intent / 零 torque / 零刷机 / 零重训**。
- 任何执行器改动、刷机、重训、上板验证都需用户独立拍板；`ship_verdict=NOT_SHIPPABLE`。
