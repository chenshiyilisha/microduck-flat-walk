# MicroDuck 昨天研究成果 → 部署真机前调整清单（结合昨晚调试数据）— 2026-12-17

## 0. 这份文档回答什么

用户诉求链：「昨天的一些研究成果也可以做准备部署到真机了，比如自主决策、视觉加传感结合避障」+「再结合昨晚的调试数据，看有什么需要调整的」。

**结论先行**：昨天的成果全停在「编译级/仿真级/决策层」，昨晚调试又**改变了三处底层真机状态**（0x0B 零位重校、头颈 direction −1→+1、站立+轻推抗扰通过）。两者叠加，暴露出 **6 项必须在部署前处理或验证的调整**，其中 1 项高危（head intent 符号可能与昨晚 direction 修复相反）、2 项待真机核对、3 项流程/缺口。

**这份文档只是部署准备与调整清单，零板写、零 intent、零 torque、零刷机、不抢训练 GPU。** 真机当前离线（192.168.50.216:22 Connection reset），一切真机动作须人在场 + 明确授权。

复用既有判据基线（不重复造工具）：`md_landing_prep_readiness_20261216.py --json` 真判 = `LANDING_PREP_READY_WITH_BLOCKERS`，`can_claim_*` 全 false，`ship_verdict=NOT_SHIPPABLE`。

---

## 1. 昨晚调试改变了什么（底层真机状态，一手）

| 变更 | 事实 | 证据 |
|---|---|---|
| B1 零位重校 | 21:44 fold 0x0B 把 15 关节 offset **全部改写**，掉电重启后回读仍一致（EEPROM 保持）；软件 zero_raw 统一 2048 | `_state_recheck_2014/rezero-fold-2144-verdict-20261216.json`（`offset_changed_all_15=true`、`REZERO_FOLD_OK_PERSISTED`）|
| B2 头颈方向 | 22:25 板上 `hd1910-calibration.toml` 仅 neck(id30)/head(id31) 的 `direction: −1→+1`；init goal 1820(前倾)→**2276(抬头)**；其余 13 关节不动 | `microduck-头颈方向符号翻案…2026-12-16.md` 22:28 订正段、`adjust-headneck-direction-fix-20261216.json`；备份 `hd1910-calibration.toml.pre-headneck-dir-20261216-222508` |
| B3 站立通过 | dirfix 后 hands-off 30s：283 帧 policy=walk、fallen=0、max_tilt 2.07°；轻推抗扰策略接管下回基线（峰值 10.53°、2.5–5.6s 回 1.5–2°）| `hands-off-stand-verdict-20261216.json`、`light-push-20261216-223518.json` |

> 注：昨晚**没有**碰 ToF，也没有走路实测。B1/B2 是「改变基准」，B3 是「验证站立」，三者的副作用是下面调整项的来源。

---

## 2. 昨天研究成果处于什么级别（别把编译/仿真当已部署）

| 成果 | 实际级别 | 一手证据 |
|---|---|---|
| autod 完整 daemon 编译 | **x86_64 dev 产物**，WSL2 GNU，42/42 单测；产物 `autod-70bdd7283dfab8ec`（54,140,776 B）在 `/tmp/…/debug/deps/` | `autod-build-20261216/full-daemon-build.json`、`artifact-info.txt` |
| 起身 policy 推理 | 61D obs → 14D actions **离线 CPU 推理**通过；未接真观测管线 | `autod-build-20261216/getup-policy-infer-verdict.json` |
| ToF 决策层 proximity | 12-13 **已刷板**，`robot.state` 20/20 帧带 proximity；但 `head_follow/drive` 能力位固件写死 false | `microduck-ToF决策层板上落地-2026-12-13.md` |
| 避障/融合/brain | 官方 autod **synthetic 单测** 40/40 / 42/42；未接真 `tof.stream` | `microduck-ToF帧真值刷新与下游仿真-2026-12-16.md` |

全部 `can_claim_*=false`、`ship_verdict=NOT_SHIPPABLE`（六个判据逐条复验一致）。

---

## 3. 逐条调整项（核心）

### A1【高危·待真机验证】头颈 direction=+1 与 autod head intent 符号可能相反

- **耦合**：autod 源码约定 —— `brain.rs:14-15`「Head pitch is positive = look up」，但 `main.rs:1102` 下发时 `head_pitch: -head[1]`，注释「the alpha's +head_pitch looks down」。即 autod 下发的 intent 语义是 **负=抬头**。
- 昨晚 B2 把本鸭 fanhao 的 head/neck `direction` 改成 **+1**：在该固件写 goal 公式 `raw = zero + direction × rad × 4096/2π` 下，若 `robot.head` intent 走同一换算，则 **正 intent → raw 增大 → 抬头**。
- **风险（推理，未证实）**：autod「负 intent=抬头」与本鸭「正 intent=抬头」可能相反 → 自主抬头时头反而低下，直接影响 ToF 前向视野与避障。
- **为何不定性为 Bug**：本鸭实际运行固件是 `/opt/robot/fanhao/robotd`，其 `robot.head` intent 换算路径源码不在本地（本地 DuckBuddy 源码昨晚已证伪非运行固件）；autod 尚未移植、`robot.autonomous` 契约未对齐。因此**只能标为待验证耦合风险**。
- **下一步**：真机在线后在 held/站立态下发一个明确 `robot.head` intent（如 head_pitch=+0.2rad），只读回看 id31 raw 相对 zero 是增是减，再对照 autod 期望方向。**此探针属 intent 层只读验证，须现场授权，不下走路速度、不写 EEPROM。**
- **拍板点**：确认方向后才决定 autod 移植时是否需要对 head intent 再加一层符号补偿。

### A2【中·待真机只读核对】0x0B 零位重校 vs 起身 policy 的 obs 基准

- **耦合**：昨晚 B1 改写 15 关节 offset；起身 policy velstand.onnx 的 61D obs 含 joint_pos(14)/joint_vel(14)，相对官方 `default_joint_pos` 归一化（一手：`official-velstand-onnx-audit.json`，obs `[1,61]`→actions `[1,14]`）。
- 理论上 0x0B 是「把折叠实测 raw 校到 FOLD_TARGETS、写进 offset」，应让 raw↔角度映射**更接近**训练真值，不是更偏；但 effective zero 毕竟变了，obs 基准是否仍对齐须实测。
- **下一步**：真机在线后只读抓当前 joint_pos，与官方 `default_joint_pos` / 重校前基线做一次差值核对；偏差超阈值才考虑 obs 重标定。真机离线无法做，不臆断结论。

### A3【中·待验证+阈值重标定】头抬高改变 ToF 视野，避障阈值须重标

- **耦合**：官方 obstacle 语义「a wall ahead is measured from the beak」（从喙部测前方墙），阈值 `avoid_m=0.20/follow_m=0.60/fresh_ms=500` 是**工程初值非一手定值**。昨晚 B2 把头从 −20°(前倾) 抬到 +20°(后仰)，ToF 指向从近地面转到前方/略上，读数分布会变。
- **下一步**：抬头定版后重采一组 tof.stream 距离分布，现场重标 avoid/follow 阈值；否则 A1 的 head intent 一动，避障阈值又要跟着漂。
- **拍板点**：阈值属工程初值，须现场标定，不由本清单代定。

### A4【流程】站立已过但走路未测 → 部署顺序需前移「走路收尾」

- 昨晚 B3 把 L1 的「站立」前置实质打通（hands-off 30s + 轻推抗扰 PASS），但 hands-off verdict 明写「无行走」；autod 的 wander（`ten_minutes_of_duck_stay_in_bounds…`）依赖 walk policy **真走过**。
- **调整**：部署顺序把「走路 + 定向推/强推（已备工具 `md_directional_push.py`，Offline 自检 16/16）」提到 ToF/autod 之前，作为 L1 收尾门；不能因为站立过了就跳过走路直接上自主。

### A5【缺口·硬】autod 产物是 x86 dev，不是可刷板的 aarch64 release

- 现有产物是 WSL2 GNU **x86_64 dev**（54MB，含 debuginfo），板上要跑须 `cargo board`（= `cargo zigbuild --release --target aarch64-unknown-linux-gnu.2.31`，见 ws `.cargo/config.toml:24`）。
- 本机 WSL 当前未检测到 `zig` / `cargo-zigbuild`（`bash -lc` 下 `which` 无输出；rustc/cargo 1.99.1 在 `/root/.cargo/bin` 可用）→ 交叉编译工具链需先补齐。
- **下一步**：补 zig 工具链后 `cargo board -p autod`，对新 aarch64 产物做 sha 锁定与 ELF 架构核验（class2/machine183），才能进入刷板议题。

### A6【缺口】intents 契约 / robot.autonomous 未对齐 + 真机离线

- autod 是**普通 intent client**（无特权），`robot.autonomous` 默认 off，依赖 `robot.state`/`tof.stream`/`robot.*` intents 与 `duck-ipc-proto` 对齐（`microduck-落地准备就绪度总清单…2026-12-16.md` §2）。本鸭 daemon 侧契约未逐项对齐审计。
- 真机离线，无法做契约在线探针、无法复验 ToF 帧此刻新鲜度。

---

## 4. 部署就绪度基线（复用，不重复造工具）

`md_landing_prep_readiness_20261216.py --json` 真判：

- verdict = `LANDING_PREP_READY_WITH_BLOCKERS`
- `can_claim_landed / autod_ported / autonomous / self_righting / avoidance / physical_done` = 全 **false**
- `ship_verdict = NOT_SHIPPABLE`

本清单不新增工具/门禁数字，A1–A6 是可复核结论，待真机验证后再决定哪些值得固化为判据。

---

## 5. 建议部署顺序（门槛图）

```
[当前] 真机离线 + 昨晚改了零位/头颈基准 + 站立已过
  │
  ├─ 门0 真机上线 + 人在场 + 授权（前置，未满足）
  │
  ├─ 门1 走路收尾(A4)：定向推/强推 + 走几步，确认 walk policy 真能走
  │
  ├─ 门2 基准核对(A2)+头向探针(A1)+ToF 视野/阈值(A3)：四项真机只读/(intent)验证
  │
  ├─ 门3 ToF 真 depth 流接 L3/L4 + 起身 policy 接 61D 观测管线（L2）
  │
  └─ 门4 autod：aarch64 release 产物(A5) + intents 契约对齐(A6) + soak + 物理门
```
每道门未过不进下一道；`robot.autonomous` 默认 off，最后才开。

---

## 6. 恒定安全边界

- 调整项里凡涉及 head intent / 起身 policy / ToF 阈值的，**阈值均为工程初值，非一手定值**，须现场标定。
- 昨晚 hands-off 站立成功**不等于**自主、不等于可走路、不等于可避障；轻推抗扰收回瞬间曾约 50° 暂态（已记录），说明 held 静态稳 ≠ 持续动态抗扰。
- 本轮零板写 / 零 intent / 零 torque / 零 HOME / 零 0x0B / 零刷机；未抢训练 GPU（sym s11 后台训练健康）。
- `can_claim_*` 全 false，`ship_verdict = NOT_SHIPPABLE` 不变。

---

## 7. 证据与引用

- 昨晚数据：`_state_recheck_2014/{rezero-fold-2144-verdict,hands-off-stand-verdict,light-push-20261216-223518,adjust-headneck-direction-fix}-20261216.json`
- 昨天成果：`autod-build-20261216/{full-daemon-build,getup-policy-infer-verdict,artifact-info}.json`、`microduck-ToF决策层板上落地-2026-12-13.md`
- autod head 语义一手：`ws-main/autod/src/brain.rs:14-15`、`ws-main/autod/src/main.rs:1102`
- 调整清单机器证据：`evidence/deploy-prep-20261217/adjustments-verdict.json`（同目录）

---

## 8.【09:2x 离线进展更新】用户「先把离线状态能做的都做了」+「做完后进行仿真测试」

本节 append-only 记录本轮离线实做结果，§3 的 A1/A5/A6 状态以下方为准；§8 中 A5 旧 sha（`3d4c…`）/42 passed 为当时快照，已被 §9 的 A1 补偿版 `56214615…`/43 passed 覆盖。证据：`.workbuddy/evidence/deploy-prep-20261217/offline-work-results.json`。

### A1 升级：从「待验」到【源码确认的符号冲突】
一手链路闭合（非推理）：
- autod `brain.rs:14-15` 内部约定 head_pitch 正=抬头；`main.rs:1102` 下发 `head_pitch = -head[1]`（注释：alpha 的 +head_pitch 是低头）⇒ **autod intent 负=抬头**。
- 本鸭 robotd `main.rs:5193` 把 `robot.head` 的 `p.head_pitch` **原样透传** `set_head` → `head_ema` → `PolicyCommand.head`（无二次翻转，见 `main.rs:3402`）。
- 本鸭 `feetech_commissioning.rs:526` 写 goal 公式 `raw = zero_raw + direction × angle × 4096/2π`；昨晚 head direction 改 **+1** ⇒ **本鸭 intent 正=raw 增=抬头**。
- **结论**：本鸭「正=抬头」与 autod「负=抬头」**相反**。autod 移植时须对 head_pitch 加一层符号补偿（去掉 `main.rs:1102` 的负号或等价）。真机仍宜用一次 head intent 探针复核物理方向，但源码链已闭合。

### A5 升级：从【硬缺口】到【aarch64 产物已编译】
- 上轮判「zig 工具链缺失」是 **PATH 误判**：`/root/.local/bin/zig` 是丢参数的坏包装脚本；真实 zig **0.17.1** 在 `/root/.local/opt/zig-0.17.1/zig`，`cargo-zigbuild` 在 `/root/.cargo/bin`。
- 实测 `cargo zigbuild -p autod --release --target aarch64-unknown-linux-gnu.2.31 --offline` → **Finished release in 47.47s**。
- 产物：`.workbuddy/evidence/deploy-prep-20261217/autod-aarch64-release`，**3,712,944 B**，sha256 `3d4ca97abcd42f01004186709c93d3fe8d9a2604a7f1527a37e425ae81e95e64`，ELF64 / Machine=AArch64 / pie / stripped / interpreter `/lib/ld-linux-aarch64.so.1`。
- 可进入刷板议题，但仍需真机在场 + 授权 + 契约对齐（A6）；未刷机。

### A6 升级：从【缺口】到【实锤硬阻塞】
- autod 依赖 15 个 JSON-RPC method（`hello`/`robot.move`/`robot.head`/`robot.enable`/`robot.relax`/`robot.do`/`robot.pose`/`robot.mouth`/`robot.sound`/`robot.laserTrack`/`robot.soccer`/`robot.subscribe`/`tof.stream`/`map.grid`/`map.stream`）。
- 面板实证（`microduck-RPC能力面板上实证…2026-12-04.md`）：板上确认有 `hello`/`robot.modelApi`/`robot.move`/`robot.mouth`/`robot.sound`；**`robot.state` 板上确无**（proto 定义但 fanhao control.48 未 dispatch，`unknown method`）；其余 10 个未探。
- **硬阻塞**：autod `main.rs:4-9,152,346-354` 的 tick loop 依赖 `robot.state`（autonomous 开关 / policy / fallen / move.source / deadman / hearing / laser）。当前板上不满足 autod 的输入契约 ⇒ 移植前必须补 `robot.state`（或改 autod 输入源），否则自主决策跑不起来。这是比"未探"更严重的已证实缺失。

### A2/A3 保持 + A4 复验
- A2（起身 policy obs 基准核对）、A3（ToF 视野阈值重标）真机离线不可做，保持待真机。
- A4 工具复验：`md_directional_push.py --selftest` RC=0；`md_stand_walk.py SELFTEST` rc=0 ALL_PASS。

### 仿真测试（用户追加要求，已完成）
- `cargo test -p autod --offline`（WSL2 x86 dev，synthetic frames）→ **ok. 42 passed; 0 failed; finished in 0.13s**。
- 关键行为用例全过：`without_a_tof_the_duck_never_advances`、`an_obstacle_at_the_beak_turns_the_duck_away`、`no_target_is_a_clear_path`、`ten_minutes_of_duck_stay_in_bounds_and_do_things`、`standing_up_is_remembered_per_robotd`、`goals_keep_off_known_walls…`、`backing_into_a_known_wall_is_stopped`。
- 口径：synthetic 输入、不接真 `tof.stream`，**不构成真机验证**；只证明避障/自主/起身记忆的纯逻辑自洽。

### 边界
零板写 / 零 intent / 零 torque / 零 HOME / 零 0x0B / 零刷机 / 不抢训练 GPU；`can_claim_*` 全 false，`ship_verdict=NOT_SHIPPABLE` 不变。A1 符号补偿与 A6 robot.state 契约是 autod 移植的两道硬门，须在真机在场时解决。

---

## 9.【09:3x 续：未完成任务的离线闭环】A1 符号补偿已实现 + 训练 #313 断点闭环

用户「走到了下一步就能上真机的地步了没有」+「请继续完成未完成的任务」。本节 append-only，§8 的 A1「待加补偿」现已完成。证据：`.workbuddy/evidence/deploy-prep-20261217/a1-sign-compensation-verdict.json`。

### A1 符号补偿：从「已知冲突」到【已实现并编译验证】
- 方案：加 CLI 开关 `--head-pitch-sign`（枚举 `flip` / `direct`，**默认 flip 保持历史行为**），而非硬改翻转——硬改会让 autod 在原版 alpha 固件上语义反转。本鸭部署显式传 `direct`。
- 改动（均在 `autod-build-20261216/ws-main/autod/src/main.rs`）：① `Args` 加字段 + `HeadPitchSign::{Flip,Direct}` 枚举与 `apply()`；② 下发点 `head_pitch: -head[1]` → `args.head_pitch_sign.apply(head[1])`；③ tests 加 `head_pitch_sign_convention`（含负对照：两约定对非零 pitch 必相异、零不变）。
- 验证：x86 `cargo test -p autod --offline` **43 passed / 0 failed**（原 42 + 新增 1）；aarch64 `cargo zigbuild --release` **Finished in 41.33s**，新产物 3,724,240 B、sha256 `56214615fdd5a215de7a348f85fae7743063209c2fa70aad7ea35bd08ac4f250`（ELF64/AArch64），已覆盖固化到证据目录。
- **部署约束**：本鸭刷板时 systemd `ExecStart` 必须加 `--head-pitch-sign direct`；默认 flip 会复现符号冲突。A1 与 A6（`robot.state` 契约）同属 autod 移植硬门，须同时解决。

### 训练 #313（in_progress）断点闭环
- sym s11 续跑 **rc=0 完成**（`model_4999.pt`，09:32:47），正进入 EVAL 扫 5 个 milestone；seed 22/33 由 resume-safe 主脚本自动接棒（逻辑已验证）。本轮零抢卡、零重复启动。

### 仍 BLOCKED（真机离线，不能假闭环）
- **#273 头部跟随与双腿驱动安全门**：ToF 决策层消费者 + 写类安全门，依赖真机在场 + A6 `robot.state` 契约 + 零位/站立基准核对。离线不动。
- **#332 走路非 limp 录帧**：依赖真机在线 + 写 twist intent 独立拍板 + 走路实测门（A4）。现成 SOP 齐备（`microduck-站立行走现场速查卡-2026-12-16.md`、`microduck-三类失效预防预案-…2026-12-16.md`、`microduck-三项物理闭环现场执行单-…2026-12-12.md`），上线后按单执行，不新建。

### 「能上真机了吗」结论
**还没有。** 离线侧已把可做的做到底（aarch64 产物、A1 补偿、仿真 43/43、契约审计）。剩下全是真机在场才能闭环的硬门：① A6 `robot.state` 板上 dispatch（自主决策输入契约，已证实缺失）；② 走路实测（A4，站立过了但没走路）；③ A2 起身 obs 基准只读核对、A3 ToF 阈值现场重标；④ A1 上线后头向物理探针复核一次。真机仍离线（SSH `Connection reset`）。零板写/intent/torque/HOME/0x0B/刷机，`ship_verdict=NOT_SHIPPABLE` 不变。

---

## 10.【09:4x 万无一失总检】新增 A7：走路速度手柄链路未配对（现场硬门）

- **发现**：用户要求「把需要用到的都过一遍」时复核走路执行链——`md_stand_walk.py` 阶段 C 的位移**只能由手柄左摇杆给速度**，脚本不发车；而 12-13 板级证据 `ps5-stack-sweep-20261213.json` 明写 `pad.status = "pad none paired — run: sudo robotctl pad pair"`、`padd active`、`/dev/input` 只有 hdmi/power 系统节点。即 padd 服务已恢复 active，但**没有任何手柄配对**。
- **影响**：门 1 阶段 C（走几步 / odom ≥5cm）当前 **BLOCKED**。站立 hands-off PASS 与轻推抗扰 PASS 都不提供速度来源，不能据此宣称走路可测或进入 autod 门。
- **处置**：上线门 0 增加 `robotctl pad status` 硬判据：必须出现 `pad <name> paired` 且 padd active；按 `microduck-PS5遥控可行性-…2026-12-05.md` §4 配对 PS5 DualSense 或任意兼容手柄（Create+PS / `sudo robotctl pad pair`，`bluetoothctl list` 与 `/dev/input` 双验）。配对后重跑门 1 阶段 A→C。**绝不改用脚本/intent 补速度**。
- **固化**：新增 `md_gamepad_link_judge.py`（离线只读判据，9/9 自检含 8 负对照），真判 12-13 板证 = `GAMEPAD_NONE_PAIRED` / `can_give_walk_velocity=false`；证据 `.workbuddy/evidence/deploy-prep-20261217/gamepad-link-verdict.json`。已同步台账 137→138、CLI/MCP 动态同步、Skill/知识库、门禁 §4.174（+13 判据）。
- **边界**：本项纯离线判定，零连板/零 intent/零速度；真机此刻是否仍无手柄须现场复验。`ship_verdict=NOT_SHIPPABLE` 不变，A7 与 A6（`robot.state`）、走路实测同属 autod 移植前必过门。
