# 真机稳稳动起来：gate 链与当前态判定（2026-12-09）

## 0 结论先行

**当前整机已接、总线 15/15 全 fresh、IMU ready——但机器人处于 L2_GUARD_BLOCKED，不能动，也不该动。** 挡路的是设计使然的安全门（未回 HOME 133.5°、torque off、policy off），不是故障。要让真机"稳稳动起来"，必须按 `home_start.rs` 一手 gate 顺序逐级过，**最关键的物理门是"人手把机身摆回 HOME 姿"——软件不能代劳**。

`ship_verdict=NOT_SHIPPABLE` 不变。本轮全程只读：零 intent、零扭矩、零写配置/寄存器/固件。

## 1 板级实时事实（2026-12-09，真 SSH banner + 指纹锚）

证据：`.workbuddy/evidence/online-probe-20261209.json`、`.workbuddy/evidence/rezero-preflight-20261209.json`

⚠️ 先排除假在线：不可达 IP `192.168.50.254` 的 ping 也是 0% 丢失、`8080=200` 也可能是代理假响应（项目 §16 记录的假 OPEN 同类）。**ping/HTTP 不作板在线证据**，以真 SSH 握手 + hostkey 指纹锚 `SHA256:lIO0pfUcW…` 为准——本轮握手成功、指纹匹配。

| 项 | 实测 | 判定 |
|---|---|---|
| `all_joints_fresh` | True（15/15） | ✅ 总线健康 |
| `device_communication` | rx_bytes=336、missing=0、bad_checksums=0 | ✅ 无丢帧 |
| `native.calibration_complete` | True | ✅ 标定在 |
| `native.imu_ready` / `imu_mount_verified` | True / True | ✅ IMU 就绪 |
| `native.torque_enabled` / `torque_state_confirmed` | False / False | ❌ 未上力 |
| `homed` | False | ❌ 未回零 |
| `home_start_guard.ready` | False（max_joint_error=133.54°，tilt=6.65°） | ❌ 姿态门拒绝 |
| `policy_enabled` | False（walk 模型已加载 sha `1cbf8730…`） | ❌ 策略未启动 |
| `mode` / `startup_pose_ready` / `phase` | motion / True / control | 处于启动保持姿态 |
| `rezero calibration.saved` | false（有待保存备份 `pre-rezero-20261202`） | 零位历史状态 |

**当前级别 L2_GUARD_BLOCKED**：总线层（L1）已过，上电门禁层（L2）卡住，离可站立（L3/L4）还差姿态+上力+policy 三步。

## 2 一手 gate 链（home_start.rs 权威）

来源：`.upstream/control48-source-20261202/microduck-hd1910/firmware/robotd/src/home_start.rs`

`Guard::observe` 定义进入保持/启动新 policy 必须**同时**满足（连续 3 帧、80ms 新鲜）：

1. `home_phase`（回 HOME 阶段，非卸力/关机）
2. `all_joints_fresh`（关节反馈新鲜完整）
3. `imu_ready`（IMU 安装方向确认 + 姿态就绪）
4. `torque_confirmed`（所有关节已上力并回读确认）
5. `max_joint_error ≤ MAX_JOINT_ERROR_DEG=5.0°`（实际位置到 HOME，排除 beak）
6. `tilt ≤ MAX_TILT_DEG=10.0°`（投影重力算出的机身倾角，IMU 无效则拦）

关键语义：
- `check_edge` **只拦"启动新 policy"**，不拦已运行 policy（含官方跌倒恢复 LB）——"稳"的护栏在启动侧，运行中另有 fall detection / joint / thermal / safe pose。
- `reason` 逐条对应实测拒因；当前 `尚未完成回 HOME，或正在卸力 / 关机` 是第 1 条未过（配合 133° 误差，实为姿态未回 HOME）。
- `reason` 里"回 HOME 后重新按键"明确是**人按键**语义——物理姿态门需人操作。

## 3 从 L2 到"稳稳走"的分级路径（每级安全护栏）

| 级 | 动作 | 谁做 | 安全护栏 | 当前状态 |
|---|---|---|---|---|
| L1→L2 | 确认总线/IMU 健康 | 软件只读 | 已由本判定器确认 | ✅ 完成 |
| L2→L3 | **人手把机身摆回 fold/HOME 姿**，使 max_error≤5°、tilt≤10° | **人（物理门）** | 软件不得代劳摆姿；零位 0x0B 重校需写寄存器，写前须拍板 | ❌ 当前 133.5° |
| L3→L3.5 | 确认姿态后上力（torque），guard 连续 3 帧 ready | 需授权 | `torque_state_confirmed` 回读；80ms 新鲜；失败即停 | ❌ torque off |
| L3.5→L4 | 加载/启动 policy，先站后走 | 需授权 | 站立五项（fallen=false / gz≈−1 / policy 脱 held / gain 非空 / max\|joints−targets\|≤0.07rad）；walk 下限 0.15m/s（低速死区） | ❌ policy off |

**"稳"的判据不是"动了"，而是**：站立五项全过 + 连续多帧无 fallen/picked_up + 倾角 <3°（站立判定阈值，`md_stand_judge.judge_tilt`）+ 位移随指令单调（`vx≈0.78·cmd`，本项目 walk_std004_1250 部署点）。

## 4 稳定性风险（为什么不能跳过 gate 直接上力）

- **零位未本机校准**：记忆指纹 2176/1372/1599 为样机值；若本机零位与样机不同，回读 reg40 的"到 HOME"是假的，133° 误差正说明当前姿态与 HOME 差很远。直接上力会让 policy 从一个未定义姿态起步 → 摔倒/自碰撞。
- `home_start.rs` 的 5°/10°/3 帧/80ms 是**运行前**护栏；运行中摔倒由 safety 独立裁决，但"从错误姿态启动"不在摔倒恢复覆盖内（`check_edge` 明确区分）。
- HOME ramp 2s 线性插值无路径规划（`md_home_ramp_*` 已审计），摆姿/回零过程需人扶稳。
- 硬件 E-Stop / 独立故障域未闭环：`robot.stop`/deadman 是功能停止非硬件急停（Cat0/1/2 需无 MCU/OS/网络参与）→ amble 前硬度门仍待拍板。

## 5 判定器（本轮固化，一键复用）

```bash
PY="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
J="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-stable-motion/md_stable_motion_judge.py"
"$PY" -u "$J" --selftest   # 13/13，含真实 L2 构造 + can_actuate 恒 false
"$PY" -u "$J"              # 吃实时探针 → LEVEL + 4 个 FAIL gate + 路径
```

- 分层：AUDIT2 + BUS3 + GATE6 + READY2 + PATH4 = 15 判据；selftest 13/13（10 负对照 + probe 缺失 + L2 姿态构造 + 零写护栏）。
- 实时判：`STABLE_MOTION_GATE_BLOCKED PASS 13 FAIL 4 LEVEL L2_GUARD_BLOCKED`，rc=3 表示"当前未就绪"（业务态，非判定器坏）。
- `can_actuate` 恒 false：判定器永不输出可执行授权。
- 证据：`.workbuddy/evidence/stable-motion-20261209.json`。

## 6 铁律与边界

- `UNVERIFIED≠PASS`、`accepted≠物理动作`、`torque/homed/policy` 的读数是 **gate 条件**，不是"已可动"授权。
- 本轮零 intent / 零扭矩 / 零写板；未做 0x0B 重校、未上力、未启动 policy、未 commit。
- 下一步需要用户拍板：① 是否人手摆 fold/HOME 姿并做 0x0B 零位重校（写寄存器）；② 姿态 ready 后是否授权上力 + 站立/走路验证；③ 硬件 E-Stop 与独立故障域方案。
