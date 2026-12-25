# 坐后倒 ID30 / `neck_pitch` OVERLOAD 真因查证（2026-12-25）

> 承接 `docs/active/microduck-训练效果差资料查证与根因对照-2026-12-25.md` §7 列出的**唯一剩余资料缺口**。
> 证据分档：**源码事实** / **配置事实** / **实机事实** / **几何计算** / **推断（明确标注）**。
> 本轮纯离线一手查证，零板写入、零刷板、零物理动作；`autonomous=false`、`ship_verdict=NOT_SHIPPABLE` 不变。

## 0. 一句话结论

**「坐后倒」与「ID30 OVERLOAD」不是同一条因果链的始末，而是「动态头部动作触发躯干后掀 → 后仰坐姿下 ID30 悬臂扭矩超限」的串联。**
- 已证伪：①「ID30 没受力 / UNDERLOAD」②「纯静态头部重力足以造成 0.15 N·m 过载」③「加固版缺加固导致后倒」④「单靠头颈后仰把重心拖出支撑面」。
- 已证方向：ID30 = `neck_pitch`（`busStatus.native.joints[5]`），是 **OVERLOAD（扛不住）**，且后倒的**触发源是坐姿下头部快速动作 / 姿态扰动**，不是头部静重。
- 仍未闭合：真机逐帧 `goal_raw / position_raw / load_raw + 真实 gz` 配对、头部实物称重与力臂实测；探针已就绪但被定版模型门正确拦住。

## 1. 一手证据链（4 条独立交叉）

### 1.1 官方 sitstand 配置注释：现象、量级、触发源、训练缺口（源码事实）

`.workbuddy/evidence/b-65d-hd1910-rough-20261223/mr65d-src-hd1910/src/mjlab_microduck/tasks/microduck_sitstand_env_cfg.py`（sha16 `624f41023cb7718a`）`:148-160`：

> Real robot: an abrupt head move while seated tips it BACKWARD; it stays leaned ~30° in the sit pose and the neck servo overloads. Sim battery (`claude_experiments/sitstand_head_bench.py`, `r78hyhck@1250`): fast head wiggles / pitch-down+yaw jumps tip 30–45% of seated robots, none recover, **neck |τ| 0.13–0.19 Nm vs 0.02 calm**. A backward kick of `|ω| ≈ 3 rad/s` leaves 69% stuck leaned (`sitstand_tip_probe.py`), `≥ 4 rad/s` flops to ~65° on the back. **Training had neither fast head commands (the head command only resamples every few s) nor any leaned-back seated state.**

对应三项加固（`ENABLE_SEATED_FALLBACK_HARDENING = True`，:161）：`seated_head_jerk`、`seated_tip`、`neck_strain_leaned`，且由课程在坐姿成型后才 ramp（「push-ramp lesson：扰动未成型过渡会学废」）。

### 1.2 本板与 Kpower 的 `neck_torque_when_tilted` 逐字同源（源码事实）

- 本板 `tasks/mdp.py`（sha16 `6827e63a6406b071`）`:7305-7335` 与 Kpower 原版 `.upstream/Kpower-RD05T-api/training__src__mjlab_microduck__tasks__mdp.py`（sha16 `5bdfb05b511e0b8a`，与 `microduck-Kpower-RD05T借鉴调研-2026-12-22.md` 登记一致）`:7081-7111` 函数体一致：`cost = mean((|τ_neck| / 0.1)²)`，门控 = `_posture_blend(SIT)` × `g.x < 0`（后仰）× `tilt 12°→25°` ramp；`weight=-0.5` 于 `microduck_sitstand_env_cfg.py:502`。
- docstring 明确定义平静 ≈0.02 N·m、后仰过载 ≈0.15 N·m；`NECK_JOINT_PATTERNS` 覆盖 ID30–33。
- 与上游 Ley-WL 独立仿真 0.13–0.19 N·m 交叉一致（`docs/active/microduck-Kpower-RD05T借鉴调研-2026-12-22.md` §1）。
- 结论：**OVERLOAD（扛不住）而非 UNDERLOAD（没给力）**；用户「30 号舵机」落点 = `neck_pitch` 正确，方向要翻。

### 1.3 静力学定量证伪：纯静态重力不足（几何计算，预登记判据）

`.workbuddy/evidence/id30_head_torque_static_estimate_20261224.json`（工具 `md_id30_head_torque.py`）：
- 设计基线 `m=0.243 kg`、`r=38.6 mm`（`docs/active/microduck-舵机31抬头归因订正-数据没错推理错了-2026-12-01.md:70,101`，**实物称重 UNVERIFIED**），`τ = m·g·r·sinθ`，90° 水平悬臂峰值 **0.09198 N·m = 0.938 kgf·cm**，占 HD-1910 额定 3.7 kgf·cm 的 **25.35%**、堵转 15 kgf·cm 的 **6.25%**。
- 过载 0.15 N·m 是静态峰值的 **1.631×**（Ley-WL 0.13–0.19 为 1.413–2.066×）；按设计质量需 **63.0 mm** 力臂（>38.6），按设计力臂需 **396.3 g** 头重（>实物不到 300 g）。
- `static_gravity_alone_explains_overload: false` ⇒ 差额只能来自**动态冲击（头部 jerk / 躯干后掀角加速度）、线缆张力、轴承预紧、齿轮箱摩擦或姿态耦合**，或实物质量/力臂大于设计基线。
- 负对照：12-01 已证伪「工作电流经堵转 Kt 线性反推力矩」（得 3.1 kg × 143 mm = 4.347 N·m > 堵转 1.471 N·m，物理不可能）；**禁再用该法**。

### 1.4 fanhao 坐姿重心一手：头颈不是把 COM 推出支撑面的主因（一手几何交叉）

`.upstream/fanhao-master-20261202/调试记录.md`（sha16 `47faccc6549cf820`）`:229`（用官方 `robot_walk.xml` 质量）：
- 整机 **744 g**，脚底在脚 site **前 34 mm / 后 20 mm**；站姿重心投影离脚尖 34 mm、离脚跟 20 mm；
- **头颈每 10° 重心只挪 2.4 mm**；髋每多前倾 5°（踝反向 5° 保持脚平）脚尖余量 +5 mm；
- 同文 `:235`「头占整机三分之一重量」，与本板设计基线 `243/744 = 32.7%` 自洽。

交叉计算（设计基线 243 g / 38.6 mm）：
- 预测整机 COM 每 10° 位移 = `(0.243/0.744) × 0.0386 × sin10° = 2.189 mm`，与 fanhao 实测 2.4 mm 差 9.6%（模型/页面取整内）；反推力臂 42.3 mm，与设计 38.6 mm 同量级。
- 即使头颈完全水平悬臂 **90°**，整机 COM 后移仅 **12.61 mm**（设计力臂）或 **13.82 mm**（反推力臂），**仍小于 20 mm 脚跟余量**（余量 ≥6.2 mm）。
- ⇒ **头颈单独后仰不足以把重心推出脚跟支撑面**；要发生 70.91° 后倒，必须叠加躯干/髋后倾与动态角动量。ID30 是后仰状态的**受力放大器与受害者**，不是「把鸭子拖倒的元凶」。

## 2. 已证伪的「缺加固」路线（配置事实 + 实机事实）

`docs/active/microduck-加固版配方一手取证与翻案-2026-12-22.md`：从 HF bundle `vfhxgrum_2250/wandb_config.yaml`（sha16 `92c7441d`）确认在役加固版 `a6f102d9` **带全套加固**（`neck_strain_leaned` w=-0.5、tilt 12→25°、`torque_scale=0.1`；`seated_tip` ω 0→(2,4) rad/s；`seated_head_jerk` prob 0→0.4；`head_pose_range` 终 ±1.1/±1.1/±1.4/±0.31），与 Kpower 官方逐项一致。
**实机事实**：同一 sha `a6f102d9` 第 88 轮 `probe_sit_backfall.py` 仍 `tilt 2.31° → 70.91°`（`docs/active/microduck-一手查证防错规范-犯错复盘-2026-12-20.md:337`）。
⇒ 「缺加固致后倒」证伪（错误 53），同配方重训不会自动修复；错误 126 同族的「只看配置存在就当问题已解」再次命中。

## 3. control.69 三层防护的覆盖边界（源码事实）

坐后倒防护三层之一 `robotd-side head clamp`（`build_robotd_headclamp.sh` sha16 `ea81308c1e7d375b` `:195-225` → `main.rs` sha16 `7ebc4b8672996549` `:7075-7090`，钳 `1.10 / 1.10 / 1.40 / 0.31`）**只加在 `proto::Call::RobotHead` RPC 入口**：
- 覆盖：App / gamepad / VLA 经 `robot.head` 发来的大幅头部命令。
- **不覆盖**：`main.rs:3724/3791/3845` 的 laser / soccer / follow 内部直接写 `snapshot.command.head`；`main.rs:5086` 的 `chorale_head` + `idle_offset` 直接叠加进 `PolicyCommand.head`；以及在役策略自身 15D 动作里的 4 个头部分量（`PolicyCommand.head` → `head_ema` → 策略目标）。
- ⇒ 该防护能挡外部大幅 jerk，但**挡不住策略内部与自主行为产生的头部动作**；它只是三层之一，不是 ID30 过载的根治。

## 4. 因果链定稿（事实 vs 推断分档）

**已证事实链**
1. 本板 ID30 = `neck_pitch` = `busStatus.native.joints[5]`；站立态真机读数 `goal_raw=2276 / position_raw=2266 / load_raw=-23 / gap_raw=10`（`.workbuddy/evidence/duck_body_2103_continue_summary_20261224.json`），平静态确为低负载。
2. 真机坐后倒实测 `tilt 2.31° → 70.91°`，与加固存在与否无关；官方记录同型现象为「坐姿头部突变 → 后掀 → 保持 ~30° 后仰 + 颈部过载」。
3. 0.15 N·m 过载 > 0.092 N·m 静态峰值 1.631×；头颈单独 90° 后仰不足以越过 20 mm 脚跟余量。

**推断（标注：机制链，待真机 ID30 逐帧配对证实或推翻）**
- 坐姿下头部快速动作 / 姿态扰动（或外部 head jerk）产生后向角动量 → 躯干进入后仰区 → 头颈悬臂在**动态冲击 + 线缆/预紧/摩擦**下扭矩超过静态上限、接近 0.15 N·m → 后仰 25–60° 区间 `posture_stillness` 衰减到 0（`wandb_config.yaml:1954-1964`，`neck_strain_leaned` 门控只罚力矩不提供恢复梯度）→ 继续翻到 70.91°。
- 这解释了「加固版带全套加固仍倒」：加固是**训练期扰动与力矩惩罚**，它降低了概率，但没有在真机后仰区提供确定性的恢复梯度，也没有消除 head clamp 覆盖不到的策略内头部动作。

**与 S4d/S4e 仿真坐姿的同型性对照**
- S4c 仿真 `rise` 8 s 有 98.8% 达到站立高度 `z=0.1125 m`（`STAND_Z=0.115` 附近），但稳停 `tilt 31.29°` **前倾**（`md_sitstand_z_diag.py` / `s4c_z_diag.json`）；官方坐后倒注释里真机同样「stays leaned ~30°」，只是方向为**后仰**。
- 两者量级同为 ~30° 的「加性奖励妥协稳态」，说明本板 SitStand 配方仍有同类盆地问题，只是 S4d/S4e 当前求解方向是前倾而非后仰。**方向相反，不可直接等同，仅作同型性参考。**

## 5. 仍未闭合 & 下一步（不需再查资料，等实验/等板）

| 缺口 | 闭合手段 | 当前状态 |
|---|---|---|
| 真机 ID30 逐帧 `goal_raw / position_raw / load_raw / gap_raw` + 真实 `gz` 配对 | `probe_sit_backfall_id30.py`（11/11，错误 122 已修 `head_imu.frame.params.accel`） | 板端 `--check-gate` 实测 `BLOCKED`：`NO_APPROVED_SITSTAND_SHA`——正确拦住 XL330 在役 `65d-8303fc`；须定版 HD-1910 65D sitstand 后跑 |
| 头部实物质量 / COM 力臂 | 物理称重 + 悬吊测力臂 | 未做；未称重前 243 g / 38.6 mm 始终标 `DESIGN_BASELINE_UNVERIFIED_PHYSICAL_WEIGHING` |
| 真机在役 reg50（P 增益）与训练 `kp_fw=8` 对齐最终闭合 | 板在线读 reg50 | 上次在线 `id30_stand` 已采；21:00 整板重启后待复核 |
| 后仰区恢复梯度 | S4e（`upright_std=0.25` 乘积型）及后续单变量 | 后台排队中，结果待出 |

**预登记采数判据**（沿用 `id30_head_torque_static_estimate_20261224.json`）：若配对 `goal_raw - position_raw` 持续超过 0.092 N·m 静态上限，先物理称重头部再归因，不直接判「头太重」；禁用工作电流反推力矩。

## 6. 边界

本轮纯离线源码/几何查证，零板写入、零刷板、零物理动作、零 intent；`autonomous=false`、`ship_verdict=NOT_SHIPPABLE`。资料缺口已从「1 个」清零；后续均为等 S4d/S4e 实验结果或等板在线物理门。
