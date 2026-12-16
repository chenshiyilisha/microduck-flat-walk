# MicroDuck 落地准备就绪度总清单（六条线备料与缺口）— 2026-12-16

## 0. 这份文档回答什么

用户连续诉求链的收口："站立行走准备 → 起身 → 自动避障 → 摄像头+传感器融合 → 自主决策 → 自主大脑移植 → 三类失效预防 → **把我说的那些都做好落地准备** + 有问题查资料。"

**核心口径：备料齐 ≠ 已落地。** 六条线的源码/判据/素材/契约已逐项落库并机器可复核，但真机侧关键前置（ToF 帧、起身 policy、intents 契约、soak、编译部署）尚未打通。verdict=`LANDING_PREP_READY_WITH_BLOCKERS`，`can_claim_*` 全 false，`ship_verdict=NOT_SHIPPABLE`。零板写、零 intent、零 torque、零 HOME、不抢 GPU。

判据脚本：`.workbuddy/scripts/microduck-stable-motion/md_landing_prep_readiness_20261216.py`
机器判据：`--selftest` 12/12（含 3 负对照），真判 `--json` 25/25 锚全在场。
证据：`.workbuddy/evidence/failure-prevention-20261216/landing-prep-readiness-verdict.json`

## 1. 六条线备料矩阵（事事有出处、缺口不藏）

| 线 | 诉求 | 备料在手（可复核锚） | 未打通缺口（blocked_by） |
|----|------|---------------------|-------------------------|
| L1 | 站立/行走 + 三项物理顺序 | stand_walk/physseq 判据；HD-1910 plant CPU 仿真 all_gates_pass（ratio 0.881）| 真机无板验证未做；heading 变体 A/B 仍在训练 |
| L2 | 站不起来怎么办（起身）| 官方 getup.rs watcher（timeout5/reset2/hold1）；velstand.onnx(793705B)+hd1910_getup.onnx 在手；61D obs→14D actions 契约审计 | 本鸭 RL 栈无 getup 任务；官方 velstand 需 plant/接口对齐后才可部署 |
| L3 | 走路摔倒怎么办（避障）| 官方 obstacle.rs STOP_M=0.15/REACT_M=0.45 + Reprojector；韧性闭环判据（走/起/避三腿）| ToF 0 帧输入为空（P0）；Stale/双 zone 需真实 depth 流验证 |
| L4 | 摄像头+传感器融合 | mediad 视觉特征 + tofd 深度帧契约；fusion/degradation 判据（纯视觉无距离不放行）| tofd 深度帧未打通；融合判据仅离线，未跑真数据流 |
| L5 | 自主决策 + autod 大脑移植 | autod 源码 5 文件 + systemd unit；三依赖 crate（duck-ipc-proto/robotd-params/kinematics）本地同源齐备；brain.rs 16 状态机 + energy + novelty grid | robot.autonomous 契约/intents 未对齐；brain.rs 未做 10 分钟 soak；未编译未部署 |
| L6 | 三类失效预防预案 | prevention playbook 判据 + SSOT；站立接管硬前置（每关节离 HOME≤5°、倾斜≤10°、连续 3 帧）| 预案不等于不会摔；零板写未现场验证 |

## 2. 一手资料核对（外网 + 本地双向）

- **官方 autod 定位**（外网一手，2026-12-16 查）：pollen-robotics/microduck 软件栈 Apache-2.0；autod 是"the robot's own brain"，作为**普通 intent client**（无特权，像 padd），通过 `duck-ipc-proto` 的 JSON-RPC 2.0（NDJSON，一行一对象，Unix socket）通信；`robot.autonomous` 开关默认 off。`autod.service` 明写 `After=robotd.service tofd.service`、`[autonomous] enabled`。
- **依赖 crate 本地齐备**（本地一手）：三个 crate 在 `control48-full/.../firmware/` 与 `DuckBuddy/`、`firmware-deep-dive/pollen-v0.15.1-full/` 多份同源树均有 Cargo.toml；`duck-ipc-proto/src/lib.rs` 逐字 "JSON-RPC 2.0, one object per line (NDJSON)"。⇒ 移植不必从零写协议层。
- **起身 policy 契约**（本地一手）：`official-velstand-onnx-audit.json` 记录 obs shape `[1,61]`、actions `[1,14]`、joint_names/default_joint_pos；官方策略含"零指令站立 + 摔倒平滑起身"（velstand 默认 perpetual）。另有社区 `hd1910_getup.onnx` 作备用。
- **感官主流程**（外网一手，`main.rs` 逐字）："A duck with no depth never advances: the brain only walks a path it has seen." ⇒ ToF 帧是避障/自主的硬前置，当前 0 帧即输入为空。

## 3. 落地前置（用户可按此顺序打通，均为后续动作，本判据不执行）

1. **P0 感知**：打通 `tofd` 深度帧 + 视觉本地 IPC（mediad 特征）→ 让 `tof.frame`/`tof.stream` 有真实帧。否则 L3/L4/L5 输入为空。
2. **P2 起身**：部署官方 velstand.onnx 或社区 getup policy，按 61D obs/14D actions 对齐 HD-1910 plant；补本鸭 RL 栈缺失的 getup 任务。
3. **接口契约**：本机 daemon 暴露 `robot.state`/`tof.stream`/`robot.*` intents，对齐 `duck-ipc-proto`；`robot.autonomous` 开关默认 off。
4. **soak**：brain.rs/obstacle.rs/getup.rs 纯函数先做十分钟 soak（官方测试用 synthetic frames），不上机器人。
5. **物理门**：一切真机验证须人在场 + 三项物理顺序 + 站立前置全绿；手扶不计自主站立。

## 4. 六形态同步（已落地）

- 脚本：`md_landing_prep_readiness_20261216.py`（判据 + selftest + 负对照）
- 门禁：`selftest_all.sh` §4.170（12+25=37），工具计数 133→134
- CLI/MCP：`tool-registry.json` 新增 `landing-prep-20261216`（tools=134，criteria=4300）
- Skill：`SKILL.md`/`references/tools.md` 已登记触发词与命令
- SSOT：本文档
- 证据台账：`landing-prep-readiness-verdict.json`

## 5. 恒定安全边界

`can_claim_landed / autod_ported / autonomous / self_righting / avoidance / physical_done` 全 false；`ship_verdict=NOT_SHIPPABLE`。备料齐只说明"可以进入落地准备下一阶段"，不构成任何已落地、已自主、已通过物理验证的声明。
