# OpenMicroDuck / EasyDuck 两仓一手深挖（2026-12-16）

> 研究范式沿用 2026-12-15 XGO-Duck 深挖：本地 clone / GitHub contents API 原文落证 → 逐字锚 → 分层判定 → 证据 JSON → 六形态/门禁固化 → 诚实边界。
> 全程离线只读；零板写、零 intent、零 torque、零 HOME/0x0B、零刷机、零训练启动。`ship_verdict=NOT_SHIPPABLE`。

## 1. 血缘与取源

| 仓 | commit | 取源方式 | 定位 |
|---|---|---|---|
| `JoyandAI/OpenMicroDuck` | `b88bdd57cca4826153606ff5c8fd36d08d3ab9fc`（2026-12-07） | SSH 浅克隆进行中 + GitHub contents API 一手文档落证到 `.workbuddy/evidence/new-repos-20261216/joyandai/` | 整机复刻：CAD/结构/BOM/线束 + 策略 + motion-lab；runtime 在 `JoyandAI/microduck`、训练在 `JoyandAI/microduck_rl` |
| `jlckfb/easyduck` | `abe5a59bbfda8b7e6ebd19ecdb3f5a9a07fd83f7`（2026-12-01） | 本地浅克隆 `.upstream/jlckfb-easyduck-20261216` | 泰山派 1M（RK3566）+ 15 HD1910 的板端应用仓：Rust runtime、网页、标定、部署、模型 |

两仓都不是本项目本体，而是**同一 MicroDuck 血缘下的国产执行器/国产主控分支**；与用户明确血缘事实一致：本鸭参照 fanhao replica，只认 HD-1910-C001。

## 2. 七层判定

真判：`TWO_REPOS_RESEARCH_OK_WITH_LICENSE_CONFLICT`；27 个一手逐字锚，12/12 自检（含 7 层抹锚负对照 + 许可证矛盾抹锚负对照）。

| 层 | 一手事实 | 判定 |
|---|---|---|
| L1 EasyDuck 血缘/契约 | RK3566 + 15 HD1910；训练在 GPU、ONNX 交给板端；XGO 控制路径 50Hz/20ms；61 输入/14 输出；5 个 ONNX 中 4 个沿用上游未明授权、1 个自训 posture 为 Apache-2.0 | `LINEAGE_CONFIRMED_LICENSE_SPLIT` |
| L2 EasyDuck 低电状态机 | 有效非零平滑电压 ≤6.2V 一次性触发；坐下模型≥2s + 关节速度<0.15rad/s + 目标误差<0.15rad 持续 0.5s 才完成；6s 超时断力；断力后 >6.6V 满 3s 才解锁；不自动上力 | `STATE_MACHINE_DIRECTION_NOT_THRESHOLD` |
| L3 EasyDuck 安全/obs | `OBS_LEN=61`；body x/y/yaw 未绑定写 0；deadman 500ms 只清 twist；非有限目标拒绝而非 clamp；越界 clamp 并上报；fall 需 IMU ready+fresh | `ALREADY_COVERED_PLUS_SIGN_MATRIX_ENHANCEMENT` |
| L4 OpenMD 硬件边界 | 25cm/15DoF/HD1910/Radxa ZERO 3W/9 公开模型；换执行器必须重训，官方 ONNX 非即插即用；HD1910 针序 1=Signal/3=GND，与 XL330 相反 | `HD1910_RETRAIN_BOUNDARY_CONFIRMED` |
| L5 OpenMD 架构纪律 | 摄像头与 8×8 ToF 不进标准行走策略；只有 `robotd` 能写电机；控制环跨进程读 last-value-wins；无磁力计航向会漂，调用方按相对运动用 | `ARCHITECTURE_DISCIPLINE_CONFIRMED_NOT_NEW_CAPABILITY` |
| L6 OpenMD 部署槽位 | walk 槽放 walk、stand 槽放 velstand，`stand_on_zero_command=true`：零 twist 站立、非零行走；sitstand 的 vx 是姿态标志；歪头没坐下的 pitfall 与重心靠前相关 | `DEPLOY_SLOT_REFERENCE_NOT_PORTABLE` |
| L7 许可证矛盾 | README 写硬件 CERN-OHL-S；`LICENSE`/`NOTICE` 写 CC BY-NC-SA 4.0 且非商用、CAD 为上游 NC 模型衍生 | `LICENSE_CONTRADICTION_UNRESOLVED` |

## 3. 对本鸭真正可借 / 不可借

### 可借（方向/纪律，不是数值）
1. **模型工件一等公民**：EasyDuck `models/manifest.json` 同时记录部署文件 SHA、上游固定版本与 SHA、输入/输出形状、adapter 矩阵 SHA、许可证状态；对位本鸭的血缘/hex/ONNX 台账，可作为"证据字段补全"方向。
2. **低电状态机语义**：一次性触发 → 反馈完成 → 超时兜底断力 → 断力后稳定恢复才解锁 → 不自动上力；本项目已刷 7.00/7.16V 提示音版，但仍缺"坐下/断力"物理动作，语义可借鉴、阈值不可搬。
3. **证据分级标签**：OpenMD 的 `官方/源码还原/规划/未定` 与本项目 `一手/二手/UNVERIFIED` 同构；继续用于 SSOT，防止把文档规划写成已落地。
4. **四分离**：仿真质量、权重完整性、真机结果、来源版本各自判定；正对应当前排队中的航向 A/B 与彩排证据口径。

### 不可借（禁照搬/待拍板）
- 6.2/6.6V、RK3566/Radxa ZERO 3W、action_scale 0.7、gain 6、head/leg lowpass 0.5/0.7 等均为另一硬件线部署参数。
- EasyDuck 四个 XGO 模型未明授权；OpenMD CAD 许可证自相矛盾 ⇒ 硬件图/结构件禁借，须上游澄清。
- `stand_on_zero_command` 与 posture 的 vx 标志是另一部署槽位，不直接改写我方 cmd=0 语义；本鸭站立/上力/HOME 仍须现场拍板。
- HD1910 与 XL330 针序相反、换舵机必须重训；这与用户血缘事实和既有 HD1910 彩排纠错闭环一致。

## 4. 固化与边界

- 判据：`.workbuddy/scripts/microduck-stable-motion/md_two_repos_deepdive_20261216.py`
- 证据：`.workbuddy/evidence/new-repos-20261216/two-repos-deepdive-20261216.json` + 同目录 15 份 OpenMD 一手原文
- 六形态：台账 120→121（`two-repos-deepdive-20261216`）、CLI 62→63、MCP 41→42、门禁 §4.157（+39）、Skill 两文件、本 SSOT；台账 criteria 3947→3986。
- ★踩坑：首版 L5 锚写成 `只有\`robotd\`**能写电机。**`，真源是 `**只有** \`robotd\` **能写电机。**`；selfcheck 直接读真文件立刻翻红，订正后 12/12。再次印证逐字锚必须用真源原文。
- 诚实：两仓真机表现是它们硬件的证据，不等于本鸭可走/可站/可听懂；权限/许可证未澄清项一律 UNVERIFIED；训练 A/B 仍在排队，未产出 gainΔ 或 yaw 改善结论。
