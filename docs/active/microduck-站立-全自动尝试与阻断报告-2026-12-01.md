# MicroDuck 站立「全自动操作」尝试与阻断报告（2026-12-01 20:07–20:24）

## 目标
用户选择「1 全自动操作」：在板子在线、用户已把机器躺着摆好且周围无障碍的前提下，由我通过 SSH 完整执行「卸力 → HOME → 使能 → 抓帧判据」，软件侧能做的全部做完，不盲目拨舵机。

## 结论（先看）
**未能站起；软件全自动到此为止，必须有人把机器扶到直立 HOME 位姿。** 当前这一版 R17/control.48 主程序有硬门槛 `home_start_guard`：要求机身接近直立且 15 关节与 HOME 误差 ≤5° 才允许进入保持；实测机身倾角 90.8°、最大关节误差 229.6°，所以 `robot.enable` 被明确拒绝。`robot.init` 的 `accepted:true` 只是「请求收到」，不是「关节已到位」。

判据：`fallen=false` && `gravity_z≈-1` && `policy` 脱离 `held` && `gain` 非空 && 关节跟随 target —— 本轮**全部未满足**，最终状态 `fallen=true / policy=held / gain=null / limp=true`。

## 一手依据
- fanhao 一手上机文档（`fanhao375/microduck-replica` `a15fa4a`，`docs/HD1910-20261012-kissqy整套上机.md` §3.6）写明正确顺序：`robot.relax` → 1.5 s → `robot.init` → 保持 10 s → `robot.enable on=true`；且「HOME 被拒」时先卸力再 HOME。
- 板载 `robotd bus-status` 的 `home_start_guard` 一手字段：`joint_tolerance_deg=5.0`、`max_joint_error_deg=229.553…`、`tilt_deg=90.83…`、`tilt_tolerance_deg=10.0`、`ready=false`、`reason=尚未完成回 HOME，或正在卸力 / 关机`。
- `robotd bus calibration-status` 一手字段：15 关节 `calibrated=true`、`motion_enabled=true`、`uncalibrated_joints=[]`，标定文件 `/etc/robot/feetech-ft5/hd1910-calibration.toml`（零位与方向已存在，非「从未标定」）。旧日志里「configure 全默认」只说明 `robotd.toml` 没改，不等于标定文件缺失。

## 执行时间线
1. **19:51–19:58 在线核验**：`192.168.50.216:22` OPEN，banner `SSH-2.0-OpenSSH_10.0p2 Debian-7`；`192.168.0.11:22` 超时。`robotctl health`：`healthy=true`、50 Hz、missed=1、bus ok、IMU ready、电池 7.95 V/84.6%。`robotctl version` 有 API 警告：robotd v43 / CLI v37；板上另有 CLI v40，三者都不完全匹配，但本轮调用均得到明确回复。
2. **20:07 基线抓帧**：27 帧，`fallen=true`、`gravity_z=0.015`、`policy=held`、`gain=null`，IMU 近似侧躺；关节读数超物理值（如 idx3 = −4.011 rad）。
3. **20:07:11–20:07:16 标准序列（全自动）**：`robot.relax --yes` accepted → 1.5 s → `robot.init` accepted → 3.5 s → `robot.enable` 返回
   `{"accepted":false,"reason":"不能进入保持：关节实际位置尚未到 HOME（允许误差 5°）；请回 HOME、扶正后重新按键"}`。
   199 帧 monitor 显示：init 期间 `policy=homing` 只持续很短，随后回 `held`；15 关节读数几乎不变，`velocities` 全 0，与 target 偏差最大 229.6°。
4. **20:16 commissioning / hold-home**：临时给 `robotd.service.d/zzzz-r17-0151.conf` 的 ExecStart 加 `--commissioning` 并重启（已先备份、脚本 trap 自动还原并重启回运动模式）；执行 `robotd bus hold-home --duration-ms 3500` 返回
   `{"code":-32600,"message":"hold-home stopped: a joint is still 230° from HOME; check its direction or what blocks it"}`。
5. **20:20–20:23 逐关节归位尝试**：从 `bus-status` 读 15 关节 raw，按 `zero_raw + HOME/(direction·2π/4096)` 计算目标 raw（ID20 仅差 329 counts，ID23 差 2612 counts）。`bus move` 对 ID20 到 2281（10 s）、到 2000（4 s）、对 ID10 到 2024（先 `bus relax` 再 4 s）均返回 `ID … did not reach …; stopped`；ID10 只从 1990 动到 1992 counts。结论：装配负载/机械阻挡下，`bus move`（面向散件标定）不能把整机关节强行归位。
6. **20:23 收尾**：drop-in 已还原、robotd 已重启回运动模式；最终 monitor 18 帧 `limp=true / fallen=true / targets==joints`，未留 commissioning 状态。

## 15 关节实测（commissioning raw，节选）
| ID | 名称 | zero_raw | dir | 当前 raw | 读数 rad | HOME 目标 rad |
|---:|---|---:|---:|---:|---:|---:|
| 20 | left_hip_yaw | 2281 | −1 | 1952 | +0.505 | 0.000 |
| 21 | left_hip_roll | 2176 | −1 | 3998 | −2.795 | −0.087 |
| 22 | left_hip_pitch | 1977 | −1 | −134 | +3.238 | −0.458 |
| 23 | left_knee | 1392 | −1 | 4007 | −4.011 | −0.005 |
| 24 | left_ankle | 1893 | −1 | 135 | +2.697 | +0.453 |
| 30 | neck_pitch | 2644 | −1 | 2776 | −0.202 | +0.349 |
| 31 | head_pitch | 2421 | −1 | 878 | +2.367 | +0.349 |
| 32 | head_yaw | 1952 | −1 | 167 | +2.738 | 0.000 |
| 33 | head_roll | 1588 | −1 | 3812 | −3.412 | 0.000 |
| 34 | mouth | 1372 | −1 | 3786 | −3.703 | 0.000 |
| 10 | right_hip_yaw | 2024 | −1 | 1990 | +0.052 | 0.000 |
| 11 | right_hip_roll | 1760 | −1 | 447 | +2.014 | +0.087 |
| 12 | right_hip_pitch | 1799 | −1 | 319 | +2.270 | +0.458 |
| 13 | right_knee | 1908 | −1 | 1020 | +1.362 | +0.005 |
| 14 | right_ankle | 1611 | −1 | 2640 | −1.578 | −0.453 |

换算：`rad = direction × (position_raw − zero_raw) × 2π/4096`。零位文件存在且一致，问题不是「没标定」，而是**当前物理姿态离保存的 HOME 太远**。

## 为什么不能继续自动
- `enable` 门禁明确要求「回 HOME、扶正后重新按键」；这是软件硬门槛，不是 CLI 版本警告导致的误拒（每次调用都得到 daemon 的结构化回复）。
- 已尝试官方允许的 `init`、`hold-home`、`bus move` 三条软件路径，均无法在躺着/受载状态下把关节拉回 HOME；继续加大力度盲推有机械损伤风险，不做。
- `robotctl` API 版本不匹配（v37/v40 vs robotd v43）是需要单独修的隐患，但本轮拒绝是 daemon 主动给出的中文原因，不是未知方法错误。

## 下一步（需要人做一次物理动作）
1. 双手扶稳机器，把它摆成**直立 HOME 站姿**（脚掌着地、躯干竖直、双腿/头颈按上表目标角度；不是侧躺，也不是蜷缩）。
2. 保持扶稳，告诉我「扶好了」，我立即重跑 `relax → init → enable → 10 s monitor` 并按五项判据抓帧。
3. 若扶正后 `home_start_guard.max_joint_error_deg` 仍 >5°，说明舵机盘/连杆相对 `zero_raw` 发生位移，需按一手 `robotd bus capture --id … --angle-deg … --direction … --min-deg … --max-deg …` 逐关节重采零位（会改标定文件，另行确认）。

## 纪律与边界
- 未改 fanhao 基线源码、未改标定文件、未 git add/commit；临时 drop-in 改动已还原并验证 robotd active。
- 口令只经进程内存/stdin 一次性使用，未写入本文件、脚本、日志或 git。
- `ship_verdict=NOT_SHIPPABLE`、`live_hardware_accessed=false` 不变；本次不构成整机落地证明。

## 20:34–20:40 复跑（用户反馈「扶好了」之后）
- 20:34 先读门槛：`home_start_guard` **tilt=92.02°、max_joint_error=240.72°、ready=false**；`gravity=[-0.247,-0.968,+0.036]`（gz=+0.036），`fallen=true / limp=true / policy=held / gain=null`。传感器仍判**侧躺**，与「扶好了」不一致。
- `robotctl frame` 抓实时帧，Y 通道均值仅 1.95/255（近全黑），无法目视交叉复核；不把「看起来」当证据。
- 20:38:10–20:38:32 按原序列完整重跑 `relax --yes → init → enable`，抓 196 帧 monitor：
  - `relax` accepted、`init` accepted；日志 12:38:14 出现 `at the home pose; the policy has the robot`；
  - `enable` 仍被 daemon 拒：`不能进入保持：关节实际位置尚未到 HOME（允许误差 5°）；请回 HOME、扶正后重新按键`。
- **五项判据（196 帧实录）**

| # | 判据 | 实测 | 结论 |
|---|------|------|------|
| 1 | `fallen=false` | 196/196 帧 `fallen=true` | FAIL |
| 2 | `gz≈-1` | gz 范围 −0.073…+0.280，末帧 +0.023 | FAIL |
| 3 | `policy` 脱离 `held` | 末帧 `held`；仅过渡期短暂 `homing` | FAIL |
| 4 | `gain` 非空 | 196/196 帧 `gain=null` | FAIL |
| 5 | 关节跟随 target | 末帧平均偏差 123.2°、最大 239.7°，`velocities` 全 0 | FAIL |

- 总判据：**PRECONDITION_FAIL + STAND_NOT_ACHIEVED，五项全 FAIL**。
- 注意两个易误读点：① `init` 的 `accepted:true` 和日志里的 `at the home pose` 都**不是**站立成功，铁律是「accepted≠成功」，只认帧；② `init` 后 `targets` 跳到 HOME 而 `joints` 不动（平均偏差 4.3°→123.2°），说明 homing 目标已下发但物理关节没跟上；`move.limited_by=deadman` 针对运动指令，不是 `enable` 拒绝的原因。
- **下一步**：需要人**持续扶住**直立 HOME 站姿（脚掌着地、躯干竖直、双腿/头颈到位，关节误差≤5°、倾角≤10°）并明确回「扶住不放」，我立即重跑同一链；若扶住时门槛仍 >5°，才考虑 `bus capture` 逐关节重采零位（改标定文件，另行确认）。

## 20:43–20:56 按用户指令重配零位（当前姿态 = 0 / HOME）
- 用户明确要求「重新配零，当前状态就是 0」。按此意图：15 关节以当前编码器值配成 HOME 角，IMU 以当前朝向配成直立（gz=−1），写完重启 robotd 再验收。
- 换算已一手核准：`position_rad = direction × (raw − zero_raw) × 2π/4096`；`zero_raw` 是 **u16**，固件按 16 位回绕解释差值；IMU 为 `trunk_quat = raw_quat × mount⁻¹`，`gravity = rotate_inverse(trunk_quat, [0,0,−1])`。用当前 quat 复算 predicted gravity 与实测一致，轴向约定无误。
- 三次直接写 TOML 的尝试均被固件拒绝并**逐次回滚**：①诊断 `print` 误入 TOML（已改 stderr）；②`zero_raw=-270` 非 u16（改 65536 回绕为 65266）；③`left_hip_roll` 行程跨单圈编码器边界。每次都从备份恢复并确认 `healthy=true / 50 Hz / imu ready`。
- 改用官方 `robotd bus capture`（需临时 commissioning，脚本 trap 自动还原 drop-in）：**7/15 成功**（ID20/31/33/34/10/11/14），**8/15 被拒**：
  - `joint limits cross the single-turn encoder boundary`：ID21/24/30/32/12/13；
  - `calculated zero is outside 0..4095; check angle and direction`：ID22（raw=−85）、ID23（raw=4125>4095）。
- 关键事实：左髋俯仰 raw=−85、左膝 raw=4125，均落在单圈 0–4095 之外/边界，说明**当前机械姿态对应的编码器状态无法在现有方向/行程下配成 fanhao HOME**。这不是脚本算术问题，而是固件硬约束。
- 部分 capture 会把 `motion_enabled` 置 false；已回滚到原始标定并确认 `healthy=true / 49.99 Hz / imu ready`。当前板上**没有留任何未确认的零位改动**；备份留在 `/etc/robot/feetech-ft5/hd1910-calibration.toml.pre-zero-*` 与 `/tmp/hd1910-calibration.md-capture-bak`。
- 待用户拍板三条路：A) 接受缩小 8 个关节的行程并给 ID22 换方向，继续软件重配；B) 用户手动微调 ID22/ID23 等关节使 raw 回到 0–4095 内，再走官方 capture；C) 停止重配、维持原标定。IMU 安装四元数尚未写入，避免把可能是侧躺的姿态强行定义成直立。

## 21:02–21:22 用户坚持「现在就是零位，设置成 0 位」——执行与最终硬约束
- 用户连续三次确认「扶好了 / 现在就是站立状态 / 重新配零当前状态就是 0」。实时复核始终：IMU `gravity=[-0.31,-0.93,0.198]`（gz≈+0.2，倾角≈90°），`fallen=true`、`limp=true`、`policy=held`、`gain=null`，`home_start_guard.max_joint_error≈242°`、`ready=false`。**传感器侧始终判定侧躺，与「站立」肉眼判断冲突**；板载 `robotctl frame` 抓帧 Y 均值 1.95/255 近全黑，无法目视交叉验证。
- 用户手拨两关节两次，`bus-status` 实时读数：ID22 `left_hip_pitch` 从 0→15（合法零位需 ≥300）、ID23 `left_knee` 从 4171→4152（需 ≤4098）——幅度严重不足，用户无法把编码器拨到指定值。
- 软件自动化两条新路径均被固件挡住：①commissioning `bus move --id 22 --position 400` 返回 `requested raw position exceeds this joint's saved physical limits`；②按用户指令直接把当前姿态写成 0 位（15 关节 `zero_raw=当前 raw`、IMU `mount=new` 使当前姿态读成直立），两次写入均被固件拒绝并回滚：
  - 第一次：commissioning 下 `position_raw` 为有符号（ID22=-69、ID24=-16），直接写负数 → `TOML parse error`（u16 字段不接受负）。
  - 第二次：负数按 +4096 回绕（ID22=4027、ID24=4080）后写入 → `healthy=false, reason=motor bus startup: bus transaction failed: left_hip_roll: calibrated limits cross the single-turn encoder boundary`。
- **固件硬约束（一手 strings 已核）**：`limits exclude official home angle`、`HOME falls outside the single-turn encoder`、`calibrated limits cross the single-turn encoder boundary`——行程必须覆盖官方 HOME、且 HOME 与 zero 的差不能让行程跨出单圈 0–4095。因此当关节 raw 贴边（ID21≈4027、ID23≈4152、ID24≈4080）时，无论「记 0 位」还是「官方 capture」，固件都拒。这不是脚本算术问题。
- 最终状态：已从 `md_restore_cal.sh` 恢复原始标定，`healthy=true / 50.0 Hz / imu_ready=true`，commissioning drop-in 已还原；板上无未确认的零位改动。备份：`/tmp/hd1910-calibration.md-setzero-bak`、`/tmp/zzzz-r17-0151.conf.md-setzero-bak`、`/tmp/hd1910-calibration.pre-zero-20261201-*`。
- **软件侧结论：配零与站立的可行路径已穷尽**。剩余唯一杠杆是物理姿态——必须用外部证据确认机器是否真的直立：①用户用手机拍一张当前整机照片（板载摄像头不可用）；或②用户在**不断电、不卸力**前提下把机器扶成直立站姿并保持，我立即重跑 `relax→init→enable` + 五项判据。在此之前 `ship_verdict=NOT_SHIPPABLE`、`live_hardware_accessed` 不变。

## 21:27–21:50 照片交叉验证 + IMU 配准修复（重大结论分叉）

- **用户提供手机照片**（`923c267addf78a956e7ded00fb793ac4.jpg`）：目视确认机器**真实直立、双脚着地、腿伸直、机身竖直**——不是侧躺。板载摄像头之前全黑（Y 均值 1.95）无法自证，照片是决定性外部证据。
- **根因锁定为 IMU 安装配准错误，不是物理姿态错**：照片直立但传感器此前报 tilt≈90°/`gz≈+0.2`/`fallen=true`。四元数稳态抖动 <0.0003（读数稳定非晃动），确属安装四元数错误。
- **IMU 修复（只改 `imu_mount_quat` 一个字段，不动任何关节零位/行程/机械）**：
  - 新 mount = 稳态 `trunk_quat ⊗ old_mount` 归一化取 w>0 = `[0.617113308, -0.595202723, 0.331710076, -0.393539463]`；纯 Python 实现（板上无 numpy）；TOML 数组须逗号分隔（空格分隔曾致 parse error 并自动回滚）。
  - 写入脚本 `/tmp/md_set_imu.sh`，备份 `/tmp/hd1910-calibration.md-imu-bak-20261201-213835`，写后 health 校验失败会自动回滚。
  - **效果（已复核）**：`healthy=true / imu_ready=true / 50 Hz`；`gravity=[0.0003,-0.0003,-1.0]`（`gz` 从 +0.2 → −1.0）；`tilt=0.008°`（从 86.7°）；`fallen=false`（从 true）。**传感器终于与照片一致，直立确认。** 此改动已持久写入板上标定，是本次真实有效的进展。
- **但站立五项判据仍全 FAIL**：IMU 修好后重跑 `relax→init→enable`，日志 `21:47:28 at the home pose; the policy has the robot` 与 `R17 policy start refused: 关节实际位置尚未到 HOME（允许误差 5°）` 并存——robotd 核心与 R17 policy 两套判据打架，最终以后者拒绝为准。
  - 根因：`home_start_guard.max_joint_error_deg=215.2°`、`homed=true` 但 14/15 关节偏差 >5°（ID23 左膝 −215°、ID34 嘴 −212°、ID22 髋俯仰 +206°）。
  - 关节 `position_rad` 超出自身标定行程（ID21 −2.841 rad 但 max=0.384；ID23 −3.761 rad 但 max=1.571），说明**关节零位基准与机械装配整体错位**，与 IMU 无关。
  - `enable` 后 198 帧：first/mid/last 均 `fallen=false / gz=−1.0 / policy=held / gain=None`，关节平均偏差 123°、最大 215°、velocities=0 → 五项判据（ fallen/gz/policy/gain/关节跟随）仍全 FAIL。
- **关节零位为何仍配不上（一手判据）**：固件 `bus capture --angle-deg` 要求传「该关节被手动摆到的已知机械角」，非目标 HOME 角；即使按当前姿态=HOME 传入正确角度，贴边关节（ID22 raw=−69→回绕 4027、ID24 raw=−16→4080、ID21=4027、ID23=3844）算出的 `zero_raw` 仍越出 0..4095 → `calculated zero is outside 0..4095`；`bus move` 也被 `requested raw position exceeds saved physical limits` 拒。raw 贴边/越界说明编码器零位相对机械装配偏移半圈以上，纯软件标定在固件硬约束下无解（源码 `robotd/src/feetech_commissioning.rs`，GitHub 限流未取全文，结论由固件 strings + 实测报错交叉得出）。
- **当前板上状态**：IMU 新配准已保留（健康、直立）；关节零位维持原始标定；`policy_enabled=false`、`limp` 视 `relax/init` 而定；`ship_verdict=NOT_SHIPPABLE`、`live_hardware_accessed=false` 不变。
- **下一步（二选一，需用户拍板）**：①按官方 `bus capture` 流程，用户**用量角器/水平仪**逐关节给出当前真实机械角（而非盲拨），我用正确 `--angle-deg` 重采 15 关节零位；②接受这是装配零位问题，按 fanhao 一手整机标定流程重新逐关节对零（可能需拆检贴边的 4 个关节）。IMU 这一环已闭合，不再是障碍。

## 2026-12-02 补充：根因复盘（板子离线，纯资料分析）

本节只做指针，完整证据链与一手出处见 **`docs/active/microduck-站立失败根因复盘-fanhao固件与样机标定-2026-12-02.md`**。三处需要修正上面正文的判断：

1. **第一因是样机标定未换**：板上 `zero_raw` 的 ID20=**2281**、ID21=**2176**、ID34=**1372**、ID33=**1588**（≈一手 1599）与 fanhao `踩坑记录.md:178-186` 记录的 kissqy 样机零位逐项命中。一整晚都在错误的零位基准上操作。
2. **「贴边 ⇒ 纯软件无解」说法过强**：离线反解表明 15 个关节的 HOME 目标 raw **全部在 0..4095 内**；越界的是当时观测 raw（ID22=−134、ID24=135 等回绕值），不是 HOME 目标。正确顺序是先摆官方站姿再走 0x0B 重校零，而不是在当前姿态把观测值写成 0。
3. **源码表述错误**：fanhao 仓库 2410 个 blob 中没有任何 robotd 源码，`robotd/src/feetech_commissioning.rs` 不存在；固件约束的证据等级应为「二进制 strings + 板载实测报错 + 舵机协议源码旁证」。

本补充未连板、未改板载标定、未改 fanhao 基线；`ship_verdict=NOT_SHIPPABLE` 不变。
