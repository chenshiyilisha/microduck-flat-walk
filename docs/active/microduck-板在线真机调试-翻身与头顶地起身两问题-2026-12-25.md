# 板在线真机调试：翻身 / 头顶地起身两问题分开查证与处置（2026-12-25 11:38–11:53）

> 用户明确「是两个问题，1 翻身，2 头顶地起身」，并全权授权操作与必要刷机。
> 全程守护栏：写前读状态、留备份/回滚点、编译失败硬中止、一手证据、诚实报边界；`autonomous=false` 始终未开，`ship_verdict=NOT_SHIPPABLE`。
> 证据分档：**源码事实 / 配置事实 / 实机事实 / 推断**。

## 0. 板态与已恢复项

- 上线只读体检（`md_board_probe.py`）：`robotd` PID 962，exe/disk sha **`4d318e58f69c1b9a9f039289fee3084bab5f97fc7142c446b0984889602518db`**（goal_raw 固件在役，非旧 `aec7eb71`），`autonomous=false`，7 服务全 active，电池 `7.4–7.89 V`。
- 初始 `tilt 24.99° / homed=false / torque=false / policy_enabled=false`，ID30 `goal_raw=1121 / position_raw=1121 / load_raw=0`（未受力，与静态低载估计一致）。
- **零人手自动扶正**（`md_auto_bringup.py`，7/7 自检，sha 与本地一致 `888194ff`）：`AUTO_BRINGUP_OK` 31.71 s → `tilt 5.26° / homed=true / ready=true / torque=true / policy_enabled=false`。
- **MOUNT 闸门重签**（两次，因 `robotd` 重启导致 `ROBOTD_RESTARTED`）：每次均校验 `exe_sha=disk_sha=4d318e58`、MOUNT `[0.786266,-0.009888,-0.616887,0.033745]`、4 批 20 姿态 cond 306.08 证据未变，只更新当前 `pid_start`；首次重签前采 3 窗同步 `head_imu`/躯干重力（jstd=0、gstd≤0.00053、astd≤0.00181）。显式 `systemctl restart md-perception-intent`（错误 100）后 `MOUNT_CALIBRATED=True reasons=`，15Hz intent `GATE_BLOCKED` 唯一原因 `autonomous=false`、`age_s≈0.0002 s`。
- 最终板态：`robotd` PID 9606，`tilt 3.37° / ready=true / homed=true / autonomous=false / policy_enabled=false`，MOUNT 闸门与 intent 已恢复。

## 1. 问题 1：翻身（仰躺/侧躺 → 离开平背）

### 1.1 一手真因（与 `microduck-仰躺翻身头顶地起身查资料与优化方案-2026-12-23.md` 一致）
1. `stand_test`（`/opt/robot/feetech-ft5-r5/stand/policy.onnx`，a481）训练分布 `face_up_prob=0%`，仰躺/平背属 OOD；官方 `mdp.py` 明写平背到俯卧奖励地形平坦（无梯度），须靠 `face_up_roll_max=±90°` 侧滚起点逆向课程。
2. `auto_recover`（`robotd/src/main.rs:5445-5488` sha16 `7ebc4b86`）要求 `safety.fallen() && bringup==Bringup::Ready`，**无仰躺/俯卧分支**，一律直发 `stand_test`。
3. 板端全部 manifest 核查：8 个 `models/*` + 4 个 `roller/*`，`roulade` 为 61D/14D XL330 `entry_pose=standing / deployment_verified=false`，`roller_*` 全 61D 轮滑 ⇒ **无现成可发的侧滚翻身命令**。

### 1.2 今日实机复现（两条独立死锁）
- **Ready 死锁**：`robotd` 重启后躺倒 `tilt 100.2°`；`md_auto_bringup.py`（1.0）连续两次 `TIMEOUT_STILL_DOWN`，最后一次稳定卡在 `tilt 85.56°`，`homed=true / ready=false / reason=关节实际位置尚未到 HOME`，`auto-recover` 日志仅 2 行（`robot.init`）——`ready=false` ⇒ `bringup != Ready` ⇒ `auto_recover` 永不触发。
- **LB 起身 OOD**：`robot.do {"skill":"stand_test"}` 走 `main.rs:7964-7995` 的 `home_recovery` 路径（明确「Not refused for being down」，仅检 `recovery_refusal` 新鲜反馈+fallen），首次 `tilt 128.5° → 124.36°` 卡住、9s 结束回落 `87.12°`；再试两次，第 1 次最佳仅 `76.68°`，第 2 次 10.5s 才成功到 `tilt 3.37°` ⇒ 侧躺起身**高度随机、无翻身阶段**。

### 1.3 落地动作
- 运行期分层（Rust 改 `auto_recover` 加 FACE_UP 侧滚分支）**暂不刷空壳**：没有可发的侧滚命令，刷了只会重复发 `stand_test`。
- **训练侧已排队**：`md_supine_getup_train.py --selftest` 8/8（kp8 + 65D/15D + `face_up_prob` 0→0.35@2500 + `face_up_roll_max=90°` + PR#54 动帧 BC 门 + 无 XL330 教师 + GPU 空闲）。后台排队器 `HoZBaU` 监视 S4e 完成后自动跑冒烟 64×5 → 正式 `1024 envs × 3000 iters` 65D/HD-1910 StandUp 从零训（3000 而非 2000 的依据：`face_up_prob` 在 2500 iter 才拉满 0.35）。产出过门后再改 `auto_recover` 分层刷板。

## 2. 问题 2：头顶地起身用力过大又往后翻

### 2.1 一手运行期参数（源码事实 / 配置事实）
- `robotd/src/control.rs:110-126 skill_tuning`：`scale = overrides.action_scale ?? (standing_tuned ? standing_action_scale : action_scale)`，`gain = round(policy.gain × (overrides.gain_ratio ?? …))`。
- 板端 `robotd.toml` 原值：`policy.gain=5`（`bus.rs:735 set_gain` 直接写 Feetech P 寄存器 + I=0/D=0）、`action_scale=0.7`、`standing_action_scale=1.0`；`stand_test` skill `params={action_scale=1.0}`、`duration=9.0`、`unwind_s=0.5`，manifest 无 `action_filter`（head_alpha=1.0，**无低通**）。a481 contract 要求 `action_scale=1.0 / head_lowpass=1.0 / legs_lowpass=1.0`。
- 官方 `LimpFall` 注释（外部一手解读 `blog.gitcode.com/606ba76d…` 与 `duck-control/src/policy.rs` 同源）：「standing policy is a good stand-up-er and a bad faller… at walking gain, against the floor — and the motors pay for every attempt」；起身期硬顶地板会造成反复尝试与机械冲击。

### 2.2 实机签名（11:40 自动扶正日志）
`auto-recover` 连发两次 `stand_test`（11:40:14、11:40:23），中间 `fallen=false(11:40:23.68) → fallen=true(11:40:25.14) → fallen=true gz=0.784(11:40:26.32) → stand_test(11:40:32) → fallen=false(11:40:35.42)` —— 顶起后过冲再翻、二次触发，与用户描述一致。

### 2.3 单变量 A/B 尝试与回滚
- 备份 `/etc/robot/feetech-ft5/robotd.toml.bak-20261225-1145`，仅把 `stand_test` 的 `action_scale` `1.0 → 0.8`（diff 仅 1 行），重启 robotd（新 PID 8352）。
- **B 组（0.8）**：躺倒起点 `tilt 100.2°`，`md_auto_bringup.py` 45s `TIMEOUT_STILL_DOWN`，最终 `tilt 99.61°`，4 次 `stand_test` 请求。
- **回滚 A 组（1.0）**：`cp -a` 备份还原 + 重启（PID 9606），同样从躺倒起点 `TIMEOUT_STILL_DOWN` 卡 `85.66°`，两次重试均不动。
- **诚实边界**：A 组 11:40 成功起点是 `tilt 25°`，B 组与回滚起点是 `100°/87°`，**不是干净 A/B，不能据此判 0.8 优劣或 1.0 更优**；0.8 既未改善又偏离 a481 contract 1.0 ⇒ 保守回滚 1.0，不保留未验证改动。**结论：降低 `action_scale` 不是「用力过大后翻」的解法。**

### 2.4 真因判定（与今日 ID30 查证报告同构）
- 在役 `stand_test` 是 **XL330 61D/14D a481** 策略跑在本板 HD-1910 kp8（P=5）上，头顶地阶段不是它的分布内稳定支点；同时按 `microduck-坐后倒ID30与neck_pitch-OVERLOAD真因查证-2026-12-25.md`，坐姿/头顶地受力下的动态头部与躯干后掀是同一个「后翻 + 头颈悬臂过载」机制（静态重力单独不足 0.15 N·m，头颈单独不足以把 COM 推出脚跟，必须叠加躯干动态角动量）。
- 训练侧 S4d 结果亦不支持加性加力：`upright_while_tall=6.0` 使 `sit seated` 从 100% 掉到 13%、`fell 34%`、`head_sit` 颈部峰值 |τ| 1.343–1.502 Nm（近 1.56 Nm 上限）；S4e（`upright_std=0.25`）正在跑。
- ⇒ 根治须**本板 65D/HD-1910 的头顶地起身策略**（含 `allcollisions` + `head_ground_contact` + 收下巴 `TUCK_OVERRIDES` + 后仰区恢复梯度），不是运行期调 `action_scale`。

## 3. 边界与下一步

- 当前板：`tilt 3.37° / ready=true / homed=true / autonomous=false / MOUNT_CALIBRATED=True`，intent 15Hz plan-only，零 intent、零行走。
- 问题 1 已排训练队列（S4e 后 65D/HD-1910 StandUp 1024×3000）；问题 2 运行期已回滚 1.0，待 S4e 及其之后的新配方提供本板策略，**不再用 XL330 61D 策略做运行期幅度试错**。
- 坐后倒 ID30 逐帧探针仍被 `NO_APPROVED_SITSTAND_SHA` 正确拦住（在役 sitstand 仍是 XL330 `65d-8303fc`）；PS5 配对需人按 Create+PS；头部实物称重需物理操作——均不伪造。
