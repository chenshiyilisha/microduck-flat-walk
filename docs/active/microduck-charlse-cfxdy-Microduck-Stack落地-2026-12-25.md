# charlse-cfxdy/Microduck-Stack 可借鉴项落地（2026-12-25 19:4x–20:0x）

> 前置审计：`docs/active/microduck-charlse-cfxdy-Microduck-Stack借鉴审计-2026-12-25.md`
> 原则：**只搬机制与结构，不套参数/权重/角表**；全部离线 CPU 或只读，零物理写，不动在役栈与阈值。

## 1. 落地清单

| 借鉴项 | 落地形态 | 自检 | 状态 |
|---|---|---|---|
| ① 四方向恢复课程 `GroundStarts` + 四方向独立晋升 | `md_recovery_course.py` + `recovery_course_65d_hd1910.json` | 19/19 | 已生成 14×32=448 姿态 |
| ② HD-1910-C001 电源保护两档 + 压降模型 | `md_power_sag.py` + `power_sag_plan.json` | 14/14 | 只读核验通过，gain `UNIDENTIFIED` |
| ③ 网页控制台 `ws://IP:8766/ws` | 板端只读端口探测 | — | **不落地**：8766 无监听（仅 8080/8443），且 `NOT_SHIPPABLE` 下不启遥控 |
| ④ 审计同步 | `md_unclosed_audit.py` H 项动态判定 + E/F/I 指向新工具 | 8/8 | H=`CLOSED`，无回归 |

两工具已登记 toolbox：`recovery-course-65d`（offline-cpu）、`power-sag-plan`（read-only）。

## 2. ① 四方向恢复姿态库（未闭合项 E）

**一手来源**：`Microduck_mjlab/src/mjlab/tasks/amp/mdp/recovery/events.py:20-115`（GroundStarts 预计算无自碰撞着地姿态库、half-nominal/half-varied）、`curriculum.py:10-53`（front/back/right/left 四方向独立胜率与晋升）、`rewards.py:48-100`（恢复期专用 shaping + walking_only 门控）。

**本板化**：
- 编译本板在役 65D 训练链 MJCF `mr65d-src-hd1910/.../scene_walk.xml`（sha16 `1cea097e`，`nq=22 / nu=15`），关节顺序与 `HOME14 + mouth` 15 关节逐项核对一致；使用本板限位 `jnt_range`、HOME15 与 SEAT15，**不复制对方 `FRONT_POSES`/`BACK_BRACE`/`LEAN` 绝对角表**（自检 `no_borrowed_angle_table`）。
- 姿态筛选按一手 `mj_fwdPosition` + 地面接触必须存在 + 非地面接触零穿透（容差 0.2 mm），抬升留 0.1 mm 余量后复验接触仍存在。
- 14 个 bank = crouch（0°）+ front 10 级（36°→90°）+ back / right / left（各 90°），每 bank 32 姿态，共 448 个，全部通过接触与自碰撞筛选；`all_poses_reach_target_tilt` 通过。
- 负对照：`no_ground_contact`（抬空 0.5 m）、`self_collision`（极端交叉关节角，实测穿透 -0.00218 m）均被拒；`limits_clip` 钳回本板限位。

**关键发现（错误 151）**：本板 MJCF 活跃碰撞几何只有 6 个——`floor`、`left/right_foot_collision`（contype=1）与 `trunk_base`、`leg_left`、`leg_right`（contype=2 自碰撞专用）。**头部无地面碰撞几何**，照搬对方 `head_floor` netforce 接触判据会静默恒假。故输出显式标 `contact_sensor_available=false`，仅提供 `bottom_head_shell` 世界 Z ≤ 0.025 m 的几何代理；真接触判据须先补头部碰撞几何并标定。

**姿态库统计（头部贴地风险定量证据）**：

| bank | 目标 tilt | 姿态数 | head 几何代理触发 | lift 范围 (m) |
|---|---|---|---|---|
| crouch | 0° | 32 | 0 | 0.0606–0.1078 |
| front 36°→84° | 36–84° | 320 | 0 | 0.0378–0.1151 |
| front 90° | 90° | 32 | 2 | 0.0267–0.0433 |
| back 90° | 90° | 32 | **20** | 0.0041–0.0438 |
| right 90° | 90° | 32 | 3 | 0.0316–0.0910 |
| left 90° | 90° | 32 | 6 | 0.0286–0.0858 |

仰躺时 20/32 头部贴地——与「仰躺头顶地起身」未闭合项直接吻合。课程晋升参数与奖励权重均标 `UNVERIFIED_FOR_BOARD`，须本板 65D 实测重标定；E 项状态仍 `BLOCKED`（训练线未排期）。

## 3. ② 供电抗塌两档与压降模型（未闭合项 F）

**两档硬件对照**（`power_sag_plan.json`）：
- charlse `IMU&PWR_v1_1_SCH.pdf` p1：HD-1910-C001 2S 7.4/8.4 V、上游 5 A 保险丝、`C9 470 µF/25 V`、Q1 AOD4185 防反接、D3 B5819W、D4 SBR15U30SP5-13、D1 SMF12A TVS、F2 MF-NSMF020X-2、U4 HT7533-1、A2007 4 A/支路、Zero 本地稳 5 V；明确「满电、急停时测舵机端回馈尖峰」。
- 血缘 fanhao §2：10 A 电源 + 16–18 AWG 短粗线 + XT30/60 + 输入端 1000–2200 µF + 主板 USB-C 独立供电 A/B。

**压降模型**：`max(7.0, vin - gain × sum|torque_prev|)` 借自 `servo_bam/Feetech/README.md:9-17` 的形式；**本板 gain=`UNIDENTIFIED`**，明确禁止套外部 0–0.2 V/(N·m)。黑匣子只有 `ema_volts` + `joints`，无力矩/电流与原始总线电压，`identify_gain()` 返回 `UNIDENTIFIED` 而非编造数值。

**EMA 可分辨性定量**（`alpha=0.1, 1 Hz`）：一次 50 ms / 2 V 真实塌压，命中采样概率 5%，最大 EMA 下探仅 **0.2 V**，恢复时间常数 **10 s**（衰减到 10% 残余需 21.9 s）；若 EMA 下探 0.1 V，命中前提下反推真实塌压需约 **1.0 V**。因此黑匣子不能作几十 ms 塌压判据，须示波器看 BATT_IN / 5V_PRE_IDEAL / 主板 5 V 下降沿。

**板端只读核验**（19:47）：`last_boot.json` boot `41bcb8659008`，3509 帧，`min_ema_volts=7.4795`、`last_ema_volts=7.4795`，`EMA_VOLTS_SOFT` 累计 138 次，`max_motor_c=28.0`。在役 `7.20/7.50 V` 与 CPU 阈值**不动**；A/B/C/D 标定前不做新物理试探。

## 4. ③ 网页控制台实测否定

板端 `ss -ltnp` 只读探测：`0.0.0.0:8080`、`0.0.0.0:8443`、`:22`、`:5355`，**无 8766 监听**；`systemctl` 亦无对应服务。charlse `Microduck_software` 的 `ws://IP:8766/ws` 在现有 fanhao 栈上不存在，不移植、不安装其 APK；I 项 blocker 已补记。

## 5. 错误与自检汇总

- 新增错误 **151**（照搬外部 `head_floor` 接触判据会在本板静默恒假）、**152**（MuJoCo 3.7 `contact.geom` 为 `(nc,2)` 漏 `.any(axis=1)`，且抬升量须留 0.1 mm 数值余量），已入复盘清单。
- 自检：`md_recovery_course.py` 19/19、`md_power_sag.py` 14/14、`md_unclosed_audit.py` 8/8、`md_boot_recovery_net.py` 20/20（无回归）。
- 边界不变：`autonomous=false`、`ship_verdict=NOT_SHIPPABLE`；E/F 仍 `BLOCKED`，H 已 `CLOSED`。
