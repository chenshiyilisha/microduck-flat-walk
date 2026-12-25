# charlse-cfxdy/Microduck-Stack 借鉴审计（2026-12-25 19:4x）

> 触发：用户给 `https://github.com/charlse-cfxdy/Microduck-Stack.git` 问「有没有值得借鉴参考的」。
> 方法：按用户立规先完整克隆总仓 + 递归拉三个子模块到本地 `.upstream/Microduck-Stack-charlse-cfxdy/`，逐文件核对；不凭 README 下结论。

## 1. 结论

**值得借鉴，而且有两处正好打在本板未闭合项上**：①`Microduck_mjlab` 的**四方向倒地起身恢复课程**（直接对应未闭合项 E 侧倒/仰躺起身与 A 起身）；②`Microduck_hardware` 的 **IMU&PWR v1.1 原理图**（明确写 HD-1910-C001 + 2S 7.4/8.4 V，给出电源保护具体元件值，对应未闭合项 F 供电抗塌）。

**但不可整套迁移**：其 MJCF 质量/惯量仍是 XL330 仿真值（与 fanhao replica 逐项相同，非本板实测），舵机是 **HD1910 BAM / kp_fw=5.0 / 14 关节**，与本板 **HD-1910-C001 / kp_fw=8.0 / 无 BAM / 15 关节 65D·15D** 不同，权重、BAM 参数、关节角表一律不得套用。

## 2. 仓库身份与血缘核对

| 项 | 一手事实 |
|---|---|
| 总仓 `f464e39` | 2026-12-23 建，1★，无 license，聚合三个子模块 |
| `Microduck_hardware` `bcb80a9` | 29 STL + 嘉立创 EDA 工程 `ProPrj_Microduck_Feetech_2026-12-23.eprj2` + `IMU&PWR_v1_1_SCH.pdf`；Radxa ZERO 3W + RPI Robot HAT + LSM6DSV16X + STM32G031 + 飞特 TTL |
| `Microduck_mjlab` `c00d1fb` | Apache-2.0；mjlab fork，MuJoCo Warp + RSL-RL，AMP 步行/轮滑 + Recovery + Tracking；`src/mjlab/actuator/servo_bam/Feetech/README.md:5-17` 明示 HD1910 BAM、`m6`、`kp_fw=5.0`、14 关节 |
| `Microduck_software` `80bf602` | Vue + Three.js 网页控制台 + `microduck_app.zip`（1.0.11 安卓调试版，无源码）；`assets/index-DAA_IDAC.js` 连 `ws://<ip>:8766/ws`，消息 `session.hello` / `device.getCapabilities` / `control.velocity` |

## 3. 值得借鉴（按价值排序）

### ① 四方向倒地起身恢复课程 —— 直接对应未闭合项 E / A

`src/mjlab/tasks/amp/mdp/recovery/` 完整实现了一套与本板「侧倒翻身 / 仰躺起身 / 头顶地起身」同题的方案：

| 一手文件 | 可借鉴机制 |
|---|---|
| `microduck_cfg.py:22-23,96-107` | `START_PROBS=(0.10,0.20,0.12,0.09,0.09)` = 蹲 / 俯卧 / 仰卧 / 右侧倒 / 左侧倒；`FRONT_POSES` 10 级从 32–45° 前倾逐步到 90° 平躺，每级 256 样本、200 迭代、晋升率 0.45（`:166-174`） |
| `events.py:20-115`（`:70`） | `GroundStarts` 启动时在编译后的机器人上**一次性预计算无自碰撞着地姿态库**（`bank_size=128`，逐姿态查接触与自碰撞）；侧倒明确 `roll, pitch = (90,0), (-90,0)`；每方向独立噪声与难度缩放 |
| `curriculum.py:10-53` | `front/back/right/left` **四方向独立统计胜率与独立晋升**，且把全倒（last_level）探针单独计数，不被简单级别稀释 |
| `microduck_cfg.py:136-161` | 恢复判据：`fall_angle_deg=40`、`upright_angle_deg=25`、`min_fallen_s=0.5`、`settle_s=0.2`、`confirm_s=0.6`、`timeout_s=8.0`、`head_support_n=0.4`、`support_s=0.04`、`prone_s=0.06`、`stall_s=0.5` |
| `microduck_cfg.py:153-161` | `head_floor` 接触传感器（`jaw_soft` 对 `terrain`，netforce）—— 对应「头顶地起身」的显式物理判据 |
| `microduck_cfg.py:200-212` + `rewards.py:48-100` | 恢复期专用 shaping：`height_progress=300`、`upright_progress=75`、`recovery_success=50`、`rolled_prone=25`、`head_support=10`、`prone_stall=-0.75`、`walk_fall=-25`；常规步态奖励用 `walking_only` 门控，恢复期不干扰 |
| `microduck_cfg.py:58-87` | `BACK_BRACE`/`BACK_TURN`/`RIGHT_BRACE`/`RIGHT_TURN` + `LEAN`（注释明写 "A stalled, head-loaded pose observed in v2"）显式翻身示范轨迹 |

**照做方式**：只搬**课程结构、状态机判据、奖励门控、姿态库预计算算法**，用本板 alpha MJCF + 本板 15 关节名/限位重算姿态库和绝对关节角；禁止直接复制 `FRONT_POSES` / `BACK_BRACE` 的角度数字。

### ② 同款 HD-1910-C001 的电源保护原理图 —— 直接对应未闭合项 F

`PCB_Project/IMU&PWR_v1_1_SCH.pdf` 第 1 页（文本提取 `.workbuddy/evidence/charlse_imupwr_sch.txt`）明确标注：

- `POGP_PIN 接 2S 锂电，标称 7.4 V，满电 8.4 V。HD-1910-C001 上限 8.4 V。满电、急停时测舵机端回馈尖峰。`
- `上游 POGP：5 A 保险丝；C9：470 uF / 25 V`；`Q1 AOD4185` 防反接、`D3 B5819W`、`D4 SBR15U30SP5-13`、`D1 SMF12A`（12 V TVS）、`F2 MF-NSMF020X-2`、`U4 HT7533-1`（3.3 V LDO）
- `A2007 各支路按 4 A 额定核算，并验证过颈线压降与温升`；`Zero 本地稳至 5 V`；`1 Mbps 半双工收发`

这与血缘 fanhao §2 的「10 A 电源 + 1000–2200 µF」是**同源不同档**：470 µF + 5 A 保险丝 + 防反接/肖特基/TVS 可作为供电 A/B/C/D 对照的另一档硬件方案；「满电急停测舵机端回馈尖峰」直接解释本板 1 Hz EMA 黑匣子抓不到的几十 ms 塌压。

### ③ 供电压降仿真建模

`src/mjlab/actuator/servo_bam/Feetech/README.md:9-17`：每环境启动采样 7.4–8.0 V 与压降增益 0–0.2 V/(N·m)，有效电压 `max(7.0, vin - gain × sum(abs(torque_prev)))`；14 舵机共电源。这个「按总力矩绝对值线性压降、下限 7.0 V」的形式可作为本板电源仿真/阈值标定的参考模型（参数须本板重新辨识）。

### ④ 网页控制台（待实测兼容）

`Microduck_software` 的 `ws://<ip>:8766/ws` + `session.hello` / `device.getCapabilities` / `control.velocity` 与官方协议同源，Three.js GLB 3D 姿态显示完整。可作为未闭合项 I「App 活体」的只读连板候选，但**尚未实测本板 API73 字段兼容**，且 `NOT_SHIPPABLE` 下不启用遥控。

## 4. 明确不可套（铁律边界）

| 项 | 一手核对 | 结论 |
|---|---|---|
| MJCF 质量/惯量/拓扑 | `robot_walk.xml:59,61,116,119,145,148,206,209`：`trunk_base 0.199224`、`upper_leg_left 0.0482067`、`ankle_left 0.0300246`、`jaw_soft 0.188766`，与 fanhao replica XML 逐项相同；`trunk_base pos="0 0 0.14"` 与官方 alpha `0 0 0.12` 不同 | 仍是 XL330 仿真值，**非本板实测**；禁套质量/惯量/动力学/几何 |
| 舵机模型与权重 | `servo_bam/Feetech/README.md:5-17`：`kp_fw=5.0` + BAM + `m6`，14 关节；本板 `kp_fw=8.0`、无 BAM、15 关节 65D/15D | ONNX、BAM 参数、观测布局一律不可套 |
| 起身绝对关节角表 | `microduck_cfg.py:58-107` 所有弧度值基于其 14 关节 + 上述 MJCF | 须本板运动学正解与限位重算，禁直接复制 |
| 安卓 APK | `microduck_app.zip` 为二进制（无源码），绑定其自家镜像 | 只作 UI/交互参考，不安装不刷 |

## 5. 建议动作与边界

- **立即纳入方案**：E 项侧倒/仰躺起身训练设计时，以 `GroundStarts` 四方向独立课程 + 无自碰撞姿态库 + `head_floor` 判据为骨架，用本板 65D/15D + 本板 MJCF 重算（不占当前 GPU，S3v9 完成后排期）。
- **F 项硬件对照**：把 IMU&PWR v1.1 的 `470 µF/25 V + 5 A 保险丝 + AOD4185 + TVS` 与血缘 §2 的 `1000–2200 µF + 10 A` 并列为两档待验证方案；标定前不动在役 7.20/7.50 V 阈值。
- **不动作**：不套权重、不改在役栈、不新增非白名单仓为依赖；如需长期保留该审计副本，本地 `.upstream/Microduck-Stack-charlse-cfxdy/` 已留存。
- 不变：`autonomous=false`、`ship_verdict=NOT_SHIPPABLE`。
