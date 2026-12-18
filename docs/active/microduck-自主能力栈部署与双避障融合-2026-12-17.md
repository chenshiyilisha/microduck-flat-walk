# 自主能力栈部署 + 双避障融合（2026-12-17 21:0x）

> 用户"现场的也做了 / 都做 / 把没部署的全都部署上 / 双避=视觉结合传感器避障 / 有问题查资料"。本轮把"能安全部署的软件"全部落地，把"看起来像部署实则是新工程"的两项一手查清并给出诚实判定。物理动作（开开关/站立/走路/零位）仍留现场拍板。`ship_verdict=NOT_SHIPPABLE` 不变。

## 0. 结论速览

| 项 | 初判 | 一手查证后 | 本轮动作 |
|---|---|---|---|
| ① 自主决策 autod | 已 staged 未 enable | 可安全 enable（board 模式 idle） | **已 enable**（active/enabled，日志 idle，零物理动作） |
| ② updaterd | 被故意禁用 | 11-30 已做过解锁，可逆 | **按需解锁可用，但非持久化**：21:02 解锁→21:17 回归 inactive（`/run` tmpfs 清 flag，Condition 门拒绝）→21:18 重解锁 T+12 仍 active；stand 槽官方本就 none |
| ③ 起身 policy | "未部署，需部署 ONNX" | **翻案**：起身是 walk policy 内建能力，已在板 | 不需部署；缺的只是 autonomous 开关（物理拍板） |
| ④ 双避障（视觉+ToF） | "新工程，要从头写" | 传感器在（ToF 75帧有效）、视觉帧在，但融合链未接；判据 12-13 已有 | **新建运行时融合原型** + 真实帧实操 + 接门禁；不改 autod 固件 |

## 1. 物理门一手体检（先于一切部署）

- ping 3/3、healthy=true、50Hz、errors=0、7.355V（≥7.2V ✅）。
- 物理态：`limp=True / fallen=True / policy=held`，guard `homed=False / tilt=83.08° / max_joint_error=92.25°` ⇒ **鸭子躺倒侧翻态**，不是站立姿态。
- 手柄：`pad none paired`；`/dev/input/event0-3` 全是 key/pointingstick 系统节点，无手柄节点；蓝牙控制器在但无配对设备。
- 判定：站立/走路/开 autonomous 开关会触发物理动作，当前无人扶机（远程）、零位未本机确认、手柄未配 ⇒ 全部留现场独立拍板。证据 `stand-pregate-20261217.json`。

## 2. 部署① autod enable（自主决策）

- `/opt/robot/autod/autod.service.template` → `install` 到 `/etc/systemd/system/autod.service` → daemon-reload → enable --now。
- 模式 `--autonomous-source board`（**无 local-force**），跟随 `robot.mode.autonomous`（当前 false → idle）。
- 验证：service active+enabled、进程数 1、日志停在 "the duck on its own is off — idle"、板 limp/held/49.97Hz/errors0 未变。
- 降级认知（non-fatal）：API_VERSION 78 vs 板 40，hello 带 client 字段被 -32602 拒 → api=0，仅影响 pad takeover 可见性 + head_alpha；mapd 缺 → 纯里程计。
- 回滚：`systemctl disable --now autod && rm /etc/systemd/system/autod.service && systemctl daemon-reload`。
- 证据 `autod-enable-verdict-20261217.json`。

## 3. 部署② updaterd 解锁 + stand 槽

- `touch /run/microduck-explicit-official-recovery` → `systemctl start updaterd` → `/run/updaterd.sock` 起。
- `robotctl policy reset stand` → rc=0 "stand is back to this robot's own policy"。
- **但** `policy list` 显示 stand 槽 = `(none)`——这台 fanhao 机器的官方 stand 槽本就为空，reset 没有也无需造出 policy。起身执行器实际是 `sitstand`（local policy）+ `roller_stand`（one-shot 5s standup）+ `walk`（velstand 含倒地恢复），都已配置。
- updaterd 原是镜像故意手动（drop-in `/etc/systemd/system/updaterd.service.d/zzzz-r17-manual.conf` 的 `ConditionPathExists=/run/microduck-explicit-official-recovery` 硬锁，11-14/11-18/11-30 记忆均证实），11-30 做过同样解锁——是可逆的已知操作，非禁区。
- **21:17 回归与一手订正**：最终快照发现 `updaterd=inactive`、flag 与 sock 均 absent、`ConditionResult=no`、当前/上一 boot 的 journal 均无 entries。根因：`/run` 是 tmpfs，21:02 的 flag 在系统状态变化后被清 → 条件门 `ConditionResult=no`（表示**条件不满足**，非“无条件”）拒绝启动；`UnitFileState=disabled` 使其不自恢复。这是 R17 手动安全门的**预期设计**，不是 updaterd 故障（二进制/配置完好）。
- **21:18 重解锁并双复查**：`touch flag` + `start` → T+2 active、sock `srw-rw---- root:robot`；T+12 仍 active、`ConditionResult=yes`、journal 有完整启动日志（`nothing to recover`、`auto_apply=Off`）。全程零 intent/torque/HOME/零位写。
- 回滚：`rm /run/microduck-explicit-official-recovery && systemctl stop updaterd`；**每次重启后需按需重做**（flag 不持久）。
- 证据 `updaterd-unlock-verdict-20261217.json`（21:02 瞬时快照，已被部分 supersede）+ `updaterd-unlock-regression-20261217.json`（21:19 订正，以此为准）。

## 4. 部署③ 起身 policy —— 翻案：已在板，不需部署

一手依据（推翻我"需部署起身 ONNX"的初判）：
- 板上 walk policy manifest：`name=velstand`、`kind=perpetual`、`obs=61/action=14`、`description="当前官方 walk 槽：行走、零速度保持和**倒地恢复**"`、`entry_pose=standing`。
- Pollen 官方 `pollen-robotics.com/microduck`："Get back up — **Flat on its back to standing, all by itself**"；`microduck.homes/microduck-moves`：knock the duck over and it **rolls, plants its feet and gets up**。
- TurinTech PR#54（microduck_rl）：falls onto its back recover 78%→92%，side recovery 也改善——起身是 **walking/VelStand policy 的内建 recovery**，不是独立 getup policy。
- autod `getup.rs` 看门狗（已编译进板 autod）：`tick(fallen)→Verdict`，5s 超时 cut policy → 2s settle → re-enable 重试，upright 1s hold 算起来。触发靠 `robot.enable{on:true}`（= 手柄 Start，autod `stand_up()`）。
- **真正缺的只是 autonomous 开关打开**——那是物理动作拍板（会触发站立/起身），不是缺 policy。侧躺 83° 是否在官方起身覆盖范围内需现场验证。
- 证据 `getup-capability-flip-20261217.json`。

## 5. 部署④ 双避障融合（视觉+ToF）

### 5.1 一手实测（推翻 12-13 判据的过时结论）
- `tof.frame` 5s 抓 75 帧、每帧 8×8=64 格全 nonzero、最远 1481mm ⇒ **深度流 LIVE_VALID**。12-13 判据写"socket 在但传感器静默、真机 0 帧"已过时（12-16 换线/重插排线后恢复，与历史 ToF 排线修复一致）。
- `media.frame` 返回 1280×720 UYVY（1.84MB）、`MediaFrameHeader.valid_uyvy()` 契约在 ⇒ 视觉帧可用。
- 融合链未接：`duck-detector` inactive、`detector.detect/subscribe` 在 mediad 上 -32601；autod 官方源码（obstacle.rs）只吃 tof 深度，零视觉消费。
- 证据 `dualsense-fusion-live-probe-20261217.json`、`tof-frames-live-sample-20261217.json`。

### 5.2 落地：运行时融合原型（软件判决层，零物理）
- 新工具 `.workbuddy/scripts/microduck-stable-motion/md_dual_sensor_fusion_runtime.py`：吃真实 tof 帧 → 前方扇区近障碍置信度（<0.6m）+ 有效格统计 → 双路融合（两路近障碍=高置信 0.9；视觉不可用=中置信 0.75；tof 无障碍=CLEAR；tof stale+视觉仅存在性=UNVERIFIED 不假绿；两路 stale=STOP）→ 避障优先于跟随仲裁。
- 视觉一路**只做存在性/新鲜度门控**：duck-detector inactive + bbox 无本地 IPC，不假装能识别障碍（诚实边界）。
- 自检 11/11 ALL_PASS（含负对照：全近/全远/混合、两路融合各分支、stale 窗口边界）；实吃 30 帧真实 tof → mean_conf=0.000 → CLEAR（鸭子躺倒头朝下看不到前方障碍，符合实际）。
- 接门禁 §4.176（+11 判据）、台账 `dual-fusion-runtime`（tools 139→140、criteria 4419→4430）、CLI 79/79、MCP 53/53、一致性判据 8/8（tools=140/criteria=4430/gate_anchor=140）。
- 证据 `dual-sensor-fusion-runtime-verdict-20261217.json`。
- **边界**：这是软件判决层原型，不改 autod 固件、不发 intent、零物理；接入 obstacle.rs 重编刷机需单独拍板；融合输出本身不构成"可走路"结论。
- **★时效订正（2026-12-18，据此前 walk 成功里程碑）**：上面括号里"零位未本机校/侧躺 ⇒ 行走 BLOCKED"已过时——12-17 晚头颈 id30/31 做 0x0B 重校后走路已首次成功（`walk-success-after-head-rezero-20261217.json`，vx=0.15 迈步无 fall；头颈重校+走路成功链见 `docs/active/microduck-头颈重校与首次走路成功-证据链归纳-2026-12-18.md`，判据 `headneck-walk-milestone`）。因此"双避障接 autod → 真机避障验证"的**物理行走前置门已从 BLOCKED 变为可现场验证**。但三条仍未变：①融合仍是独立运行时原型、未接进 autod `obstacle.rs`（只吃 ToF、零视觉消费）；②视觉一路只做存在性/新鲜度门控、不识别障碍（duck-detector inactive、bbox 无本地 IPC）；③刷板重编仍需独立拍板。走路可用 ≠ 双避障可跑，两者是不同的门。

## 6. "不能自动爬起来"的一手回答

用户问"不能自动爬起来吗" → 查证：**当前这台板不能**，因为 fanhao `robotctl robot` 只有 `init`/`enable`，无 get-up 子命令；官方 `enable stands it up **from sitting**`（从坐姿起，不是侧躺）；板上无独立起身 ONNX。但起身能力内建在 walk policy（见 §4）——从"被扶到近正立/坐姿"可起身，从侧躺 83° 不保证。要摆位只能现场人做，远程发 init 会从歪姿硬拉摔机。

## 7. 仍留现场独立拍板（未做）

- 下发 `robot.autonomous` 开开关（触发站立/起身/自主，摔机风险）
- 手柄配对（`pad none paired`，需按物理配对键）
- 站立（人扶机 → 摆近正立 → init 上力）
- 走路实测（手柄左摇杆给速度）
- 零位本机重校

全程零 intent / 零 torque / 零 HOME / 零 0x0B / 零寄存器写。物理动作只由现场人执行。`ship_verdict=NOT_SHIPPABLE`。
