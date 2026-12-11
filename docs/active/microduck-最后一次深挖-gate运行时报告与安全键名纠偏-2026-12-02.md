# MicroDuck 最后一次深挖：gate 运行时报告、IMU 假绿与 `[safety]` 键名纠偏（2026-12-02）

> 定位：**收官轮**。本轮不再扩新路线，只把「已经能从源码确定、但前几轮没用上」的观测面收干净，并把会造成现场误判的旧键名改掉。
> 证据层级：全部为**源码语义证据**（control.48 本体 + 官方 v0.15.1），**板载行为证据 0 条新增**（板离线）。源码层借鉴恒 0，未复制任何上游源码进交付件。
> 总判据不变：`ship_verdict=NOT_SHIPPABLE`；五项判据仍 **FAIL/UNVERIFIED**；上板第一动作仍是 **fold 基准 0x0B 重校零位**，不是刷固件、不是改阈值。

## 0. 一手依据（相对 `.upstream/`）

| 路径 | 关键行 | 用途 |
| --- | --- | --- |
| `control48-source-20261202/microduck-hd1910/firmware/robotd/src/home_start.rs` | 9-12, 23-38 | R17 gate 常量与 `Report` 序列化字段 |
| `control48-source-20261202/microduck-hd1910/firmware/robotd/src/raw_stream.rs` | 68-98, 107-154 | `home_start_guard` / `last_enable_refusal` 挂在 busStatus 顶层 |
| `control48-source-20261202/microduck-hd1910/firmware/robotd/src/main.rs` | 5342-5374, 5830-5857, 2965-3001, 3561 | 启动拒绝、enable 前置、低电压断电链、`home_phase` |
| `control48-source-20261202/microduck-hd1910/firmware/duck-ipc-proto/src/lib.rs` | 3441-3521, 3575-3613 | `HealthResult.imu`、`ImuHealth::frozen()` |
| `control48-source-20261202/microduck-hd1910/firmware/duck-control/src/feetech_snapshot.rs` | 108-136 | `Dynamic` 的 12 个未用观测字段 |
| `control48-source-20261202/microduck-hd1910/firmware/duck-control/src/feetech.rs` | 1863-1874 | `gain_mode` 两条路径的精确字符串 |
| `control48-source-20261202/microduck-hd1910/firmware/deploy/robotd.toml` | 252-327 | `[safety]` 实际键名 |
| `firmware-deep-dive-20261202/pollen-v0.15.1-full/docs/design/robotd-design.md` | 536-544, 553, 581 | `fall_limp`/`fall_recover` 已删除；`limp_fall` 现行 |

## 1. 本轮八条发现（按现场价值排序）

### F1（最高）gate 报告本来就在 busStatus 顶层，不必再 grep 二进制猜阈值
`robotd/src/raw_stream.rs:79-82` 把 `home_start::Report` 以 `serialize_option_arc` 暴露，`raw_stream.rs:116-154` 用 `#[serde(flatten)]` 合进 `robot.busStatus`；`home_start.rs:23-38` 的 `ready / reason / stable_samples / max_joint_error_deg / tilt_deg / joint_tolerance_deg / tilt_tolerance_deg` **全部 Serialize**。
→ 现场可直接读**板上实际容差**和**拒绝原因原文**，比 `grep -aF` 文本命中强一档；也把 `accepted:true` 自动转 init 的断点变成可观测。
边界：只证明运行时容差字段；`MAX_AGE=80ms`、`MOUTH_INDEX=9`、短路顺序仍是编译常量，**不因本项翻绿**；字段缺失必须标 UNVERIFIED（`#[serde(flatten)]` 旧版可能没有），不得当 0。

### F2 `[safety]` 键名写错：`fall_limp`/`fall_recover` 已删除
官方 design doc:542-544 原文 “both were removed”，现行键是 `limp_fall`（默认 false，control48 `robotd.toml:284`）；同段还有 `battery_empty_shutdown`（默认 true，:327）、`fall_gravity_z`(:252)、`fall_debounce_ms`(:253) 和一组 `limp_fall_*`(:303-322)。
→ 前几轮文档让现场「读 `[safety] fall_limp/fall_recover`」是错的，永远读不到会误判「未配置」。已在 5 份 12-02 文档就地更正（见 §3）。
边界：`docs/robot/cheatsheet.md:472-475` 仍写旧键，是过期来源；板上 R17 是否另有私有键仍 UNVERIFIED，以只读回读为准。

### F3 IMU `ready=true` 会假绿：必须同时看 `consecutive_stale_blocks`
`duck-ipc-proto/src/lib.rs:3588-3593` 明写「板子停融合后仍回 `sync_read`，总线无错且 `ready` 保持 true」；`FROZEN_RUN=25`（约 0.5 s @50 Hz），`frozen() = consecutive_stale_blocks >= 25`；`HealthResult.imu: Option<ImuHealth>`（:3520）可序列化。
→ 五项判据 F2/F3 的 IMU 前置不能只看 `ready`，应加 `consecutive_stale_blocks < 25`。
边界：`ImuHealth` 带 `#[serde(default)]`，缺字段时静默为 0 —— **旧版 robotd 缺字段 ≠ 健康**，必须结合版本/字段存在性判 UNVERIFIED，不能只看数值。

### F4 enable 被拒的第一道不是 R17 gate
`main.rs:5342-5374` `bus_startup_refusal`：`deployment_error` / `phase ∈ {configuring_bus, waiting_for_bus, configuration_error}` 先返回；`main.rs:5830-5857` 另有两条：`Feetech enable needs live sensors and a verified IMU`、`walking policy is unavailable; use init for position-only standing`。
→ 上板排障顺序应为 **startup → home_start → IMU → policy**，每条 reason 原文不同，别一见 "enable 被拒" 就只查零位。
边界：`deployment_error` 只在内部 state，只能靠 reason 文本间接读。

### F5 低电压断链的因果补上了：`6.6V → powered_off → home_phase=false`
`duck-control/src/model.rs:118,122`：`BATTERY_FULL_V=8.2`、`BATTERY_EMPTY_V=6.6`；`main.rs:2969-3001`：`battery_v<=6.6 && battery_empty_shutdown` 先坐再断电，`powered_off=true`；`main.rs:3561` `home_phase = bringup==Ready && !in_limp_fall && !powered_off`；`main.rs:133,4347` 约 10 s EMA（1 Hz 刷新，瞬时跌落不触发）。
→ 7.2 V 保守预检保留（比 6.6 V 留余量），但真正解释是「低电压→断电标志→gate 拒」，不是含糊的「电流不足」。`percent=0` 与 `volts<=6.6` 可交叉核对。
边界：6.6/8.2 是 2S NP-F550 假设，换供电须重定；编译常量运行时读不到。

### F6 `native` 里 12 个字段此前完全没用
`feetech_snapshot.rs:114-136`：`sample_age_ms / imu_sequence / imu_age_ms / imu_age_upper_bound_ms / imu_status / stale_joint_ids / command_clamps_total / partial_samples_total / gain_mode / hd1910.{temporary_gains_applied,restore_pending}`，metadata 还有 `calibration_complete / motion_enabled / imu_source`。
→ `stale_joint_ids` 直接指出**哪几颗**反馈不新鲜；`imu_age_ms`/`imu_status` 独立验 IMU 活跃度；`sample_age_ms` 补足 80 ms 新鲜度的**观测面**。
边界：能证明「当前样本年龄」，不能证明常量就是 80 ms；板上字段存在性 UNVERIFIED。

### F7 `gain_mode` 是 P/D gate 的前提开关
`feetech.rs:1868-1874`：有 `servo-test-parameters.json` 时返回 `hd1910_servo_parameters_file_relax_p_restored_d0_limit1000`，否则 `hd1910_model_contract_p_restore_on_relax_native_d_torque_limit_preserved`；该字符串在 wire 的 `native.gain_mode`（`feetech_snapshot.rs:118`）。
→ 之前只知现象「P/D 32/40 vs 期望 5/20」，现在可先只读确认走的是文件增益还是原生路径，再判断是否具备触发条件。
边界：字符串为 control.48 新增，板上旧路径时以实测为准。

### F8 过期文档键名解释了反复挂着的 UNVERIFIED
`cheatsheet.md:473` 仍写 `fall_limp`/`fall_recover` 会 arm gate，而 design doc:542-544 已删除两者。前几轮「结论对、引用错」，导致一直挂 `UNVERIFIED`。现已把引用换成 design doc。

## 2. 本轮落地（工具）

`md_confirm_gate_thresholds.py` 新增 `--check-gate-report <busstatus.ndjson>`：
- 直接消费 `md_capture_busstatus.py` 抓的回包（也接受单份裸 busStatus JSON/JSON 数组）；
- 只读 `home_start_guard.joint_tolerance_deg / tilt_tolerance_deg`，与 5.0/10.0 比对，输出 `RUNTIME_CONFIRMED / CONFLICT / UNVERIFIED`；
- 同时记录 `ready/reason/stable_samples/max_joint_error_deg/tilt_deg` 与 `last_enable_refusal` 原文，作为现场断点证据；
- **不把 `ready=true` 当五项判据 PASS**，不把字段缺失当 0；RPC_ERROR 帧不作为证据；
- 自检 24/24 ALL_PASS（含 4deg/11deg/缺字段/坏回包负对照）；合成 NDJSON 的 CLI 入口实跑 rc=0；`selftest_all.sh` 判据数 192→201。

命令（板在线时，口令走 stdin）：
```bash
PY="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
printf '%s\n' '<口令>' | "$PY" md_capture_busstatus.py --samples 5 --out E:/tmp/md-busstatus.json
"$PY" md_confirm_gate_thresholds.py --check-gate-report E:/tmp/md-busstatus.json
```

## 3. 已更正的既有文档（仅就近修订，未重写历史）

1. `microduck-R17私有gate源码级深挖-2026-12-02.md:117`
2. `microduck-借鉴经验落地-电压硬前置与掉电黑匣子-2026-12-02.md:35`
3. `microduck-官方源码定制路线评估-2026-12-02.md:84`
4. `microduck-深挖-官方固件源码与启动语义纠偏-2026-12-02.md:12`
5. `microduck-重校零位上板执行单-2026-12-02.md:199`

## 4. 上板执行顺序（最后一版，覆盖此前版本）

1. **只读取证**：抓 busStatus → 跑 `--check-gate-report` 读运行时容差与 refusal 原文；抓 `robot.health` 看 `battery.volts` 与 `imu.consecutive_stale_blocks`；读 `[safety].limp_fall / battery_empty_shutdown` 实际值。
2. **硬前置**：`battery.volts ≥ 7.2 V`（保守）；IMU 字段存在且 `consecutive_stale_blocks < 25`；`deployment_error` 为空、bus phase=control。
3. **主路径不变**：停 robotd → 摆官方 fold 站姿 → `0x0B` 逐颗重校到 2048（判据看 offset 变没变、回读 reg40、符号-幅值写负 offset）→ 写本机 `zero_raw/dir/HOME` → 断电 10 s 回读 → 复核。
4. **再使能**：`init`/`enable` 每步间隔 ≥1 tick；记录 `IntentResult.reason` 原文；若 `accepted:true` 未站立，按 toggle 自动 init 语义**再次 Start**。
5. **验收**：`fallen=false`、`gz≈-1`、`policy` 脱离 `held`、`gain` 非空、`max|joints−targets|≤0.07 rad`；五项缺一仍 NOT_SHIPPABLE。

## 5. 仍 UNVERIFIED（不许写成 PASS）

- 板上 control.48 二进制是否就是这份源码编译（sha/deployment-info 待只读确认）；
- 80 ms、排除嘴、短路顺序、stable 累加的运行时行为；
- `home_start_guard` / `native` 新字段在板上是否真的存在；
- `[safety].limp_fall` 等实际键的板载取值；
- 交叉编译 13 个产物能否在板上跑（无 Docker/qemu，未跑 board-test）；
- IMU 环虽闭合，但站立五项判据仍全 FAIL；
- dev board 签名/API 版本、任何写寄存器与重烧动作 —— 本轮均未执行。

**结论：最后一次深挖到此收口。** 新增价值是把三条此前只能猜的东西（gate 容差、IMU 假绿、电压因果）变成可只读确认的判据，并修掉一个会让现场白查的过期键名；它没有改变主路径，也没有把任何板载结论从 UNVERIFIED 翻成 PASS。
