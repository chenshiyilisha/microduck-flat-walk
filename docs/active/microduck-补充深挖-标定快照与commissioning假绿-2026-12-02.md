# MicroDuck 补充深挖：标定快照命令、commissioning 假绿与策略/推送判据（2026-12-02）

> 用户追加「再深挖」后的第二轮。上一轮 8 条已收口（见 `microduck-最后一次深挖-gate运行时报告与安全键名纠偏-2026-12-02.md`），本篇**不重复**那 8 条。
> 证据层级：全部为 control.48 本体 / 官方 v0.15.1-full 的**源码语义证据**；**板载行为证据 0 条新增**（板仍离线）。
> 结论不变：`ship_verdict=NOT_SHIPPABLE`，五项判据仍 FAIL/UNVERIFIED；上板第一动作仍是 fold 基准 0x0B 重校零位。

## 0. 一手依据（相对 `.upstream/`）

| 路径 | 关键行 | 用途 |
| --- | --- | --- |
| `control48-source-20261202/microduck-hd1910/firmware/robotd/src/feetech_commissioning.rs` | 31-70, 180-192, 360-379, 420, 462-471, 602-616, 873, 1073-1076, 1159-1236 | calibration-status、capture/verify-imu 副作用、hold-home、寄存器 42/40 |
| `control48-source-20261202/microduck-hd1910/firmware/duck-control/src/feetech.rs` | 1139-1218, 1253-1261, 1320-1324, 1427-1430 | 标定 TOML schema、`deny_unknown_fields`、协议绑定与 motion 拒绝 |
| `control48-source-20261202/microduck-hd1910/firmware/robotd/src/main.rs` | 302-315, 1070-1076, 4662-4672, 5482-5485, 5631 | CLI/IPC 入口、技能拒绝原文 |
| `control48-source-20261202/microduck-hd1910/firmware/duck-ipc-proto/src/lib.rs` | 2403-2441, 2467-2486, 3699-3711 | `PoliciesResult`、`IntentResult::already` |
| `firmware-deep-dive-20261202/pollen-v0.15.1-full/scripts/dev-push.sh` | 461-549 | 推送后按 daemon identity 验收 |
| `firmware-deep-dive-20261202/pollen-v0.15.1-full/updater/src/{ipc.rs,engine.rs}` | 361-380, 1531-1539 | healthy 门与 known_bad 语义 |

## 1. 十新增发现

### N1（最高）一条只读命令同时拿到零位、方向、限位、IMU 绑定
`feetech_commissioning.rs:31-70` 定义 `BusCommand::CalibrationStatus`；`:180-192` 把它放在 commissioning 模式检查**之前**，因此不需要 commissioning 模式、不打开 UART。CLI 等价命令 `robotd bus calibration-status`（`main.rs:302-315,1070-1076`），IPC 等价 `{"method":"robot.busCommand","params":{"action":"calibration-status"}}`（`main.rs:4662-4672`）。`:360-379` 回包含 `calibration_path / calibration / uncalibrated_joints / imu_source / motion_validation / note`。

**重要更正**：`imu_mount` 子对象**只在 module IMU 时出现**；bus IMU（我们板）的 mount 在 `calibration.imu_mount_verified / imu_mount_quat / imu_bus_protocol`（`feetech.rs:1141-1165`）。上一轮子代理的宽泛表述已按源码收窄。

→ 这是「重校零位→写 TOML」是否真生效的唯一直接只读判据。边界：读的是启动/最近一次 capture/verify-imu 后的**内存缓存**，改盘上 TOML 不重启仍读旧值。

### N2 标定文件的三个「改了但没生效」陷阱
`feetech.rs:1140,1172,1186,1206` 四处 `#[serde(deny_unknown_fields)]`；`feetech_commissioning.rs:301-314` 文件不存在时 commissioning **不报错**，用 `zero_raw=2048/direction=1/calibrated=false/min_rad=None/max_rad=None` 占位继续（`:1269-1291`）；`:316-352` `save_calibration` 同时写 `path` 与 `path.with_extension("saved.toml")`，并把旧内容备份为 `.previous.toml`。

→ 现场要拿 N1 的 `calibration_path` 对目标文件做 sha256 比对，而不是去改 `*.saved.toml` / `.previous.toml`。键名写错会进 `phase:"configuration_error"`（`:1375-1377`），不会静默生效。边界：`zero_raw/direction/limits` 属于 `hd1910-calibration.toml`，**不在 robotd.toml 的 `[home]`/`[model]`**。

### N3 `capture` / `verify-imu --confirmed` 会把 `motion_enabled` 静默清零
`feetech_commissioning.rs:420`（Capture）和 `:873`（save_verified/VerifyImu）都是 `updated.motion_enabled = false;`；motion 启动校验见 `feetech.rs:1427-1430`（`"Feetech motion_enabled is false; complete commissioning first"`）和 `main.rs:1517-1520`。

→ 即使 15 关节都 calibrated、IMU 已 verified，后来再跑一次 capture/verify-imu 就会让 enable 被拒，看起来像「零位白校了」。执行单原本就要求先保持 false，本条新增的是**命令自身会回滚该标志**。边界：这是文件标志，不是物理事实。

### N4 IMU 的「已验证」绑定当时的线协议
`feetech_commissioning.rs:1073-1076`：`verify-imu` 在 bus 分支写入 `calibration.imu_bus_protocol = Some(bus.imu_board().protocol())`；`feetech.rs:1146-1149,1253-1261` 拒绝原文 `"IMU mounting was verified for {}, detected {}; redo IMU mounting calibration before motion"`；`None` 按 legacy Feetech 处理，`:1320-1324` 明确拒绝 `Auto`。

→ 换 IMU 板/协议后旧 `verified=true` 不再授权运动，必须在新协议下重跑 `verify-imu --confirmed`。边界：板上实际协议以只读回读为准。

### N5 寄存器 42 预写 + 寄存器 40 回读，未确认关扭矩会锁死后续写命令
`feetech_commissioning.rs:1159-1176`：`Preload` 把当前位置写 reg42，`ConfirmGoal` 读 reg42 与目标比对，不符报 `"hold goal preload was not confirmed"`；`:1178-1195` 扭矩开后 reg40 必须为 `[1]`，`:1222-1236` 关后必须为 `[0]`；`:140-146,925-931` 未确认关扭矩时队列只放行 Relax/CalibrationStatus，原文 `"torque-off has not been confirmed; wait for busStatus torque_off_pending to clear"`。

→ 与 0x0B「offset 变没变」同类陷阱，但发生在 reg42/reg40 层。出现这些错误先 `relax`，不要连发下一条写命令。边界：motion 模式的 `raw_stream.rs:141-145` 把 `torque_off_pending` **硬编码 false**，该观测面只在 commissioning 快照可信。

### N6 `hold-home` 的 `holding:true` 不代表到位
`feetech_commissioning.rs:462-471`：`HOLD_SETTLE=2s`、`HOLD_TOLERANCE=30 counts ≈ 2.63°`、`HOLD_GIVE_UP=230 counts ≈ 20.2°`；`:602-616` 过了 settle 后即使误差 2.63°~20.2° 也会回 `Ok({"holding":true,...,"max_error_deg":...})`。hold 期间其它写命令一律 `"the robot is holding HOME; relax first"`（`:947`）。

→ 必须解析 `max_error_deg` 并要求 ≤2.63°，不能只看 `holding:true`。边界：这是 commissioning 辅助动作，不替代 R17 gate 的 5°/10°。

### N7 「策略 loaded」有四态，`stand` 槽空是设计如此
`duck-ipc-proto/src/lib.rs:2403-2441,2467-2486`：`PoliciesResult{enabled, slots[], homed, change_error}` 与 `PolicySlot{path,origin,overridden,error}`；`main.rs:901-923` override 加载失败回退默认并标 `degraded`，**不 unhealthy、不回滚**；`:5482-5485` `"the robot is still going to its home pose; try again in a moment"`；`deploy/robotd.toml:184-186` `# stand = "none"`。

→ 上板前用 `robotctl policy list --json` + `robotctl health --json` 区分：刻意 `enabled=false`、override 回退默认（degraded）、slot 空（能力缺失）、`policy_error`（unhealthy）。缺 stand 槽在 walk 模式**不是故障**。边界：`PoliciesResult` 的 `homed` 在旧版为 None，不能当 false。

### N8 推送成功的判据是每个 daemon 的 identity，不是 `apply` rc
`dev-push.sh:461-495,500-549` 明写 apply 成功不代表七个 daemon 跑新 release，要 `readlink /opt/robot/daemon/current` 并逐个 `grep "releases/${want}/bin/${svc}" /run/${svc}/identity.json`；`updaterd`/`btd` 延迟 5 秒重启。

→ 交叉编译产物 + apply rc=0 仍不足以证明板上跑的是新代码；旧 `configd` 会让验证完全失真。边界：`revision=None` 表示非 CI/无元数据，只能 UNVERIFIED。

### N9 `update status` 的 `healthy:false` 有四种含义
`duck-ipc-proto/src/lib.rs:3114-3164`：`Some(false)` 包含 **degraded**（健康门会故意提交）；`updater/src/ipc.rs:361-380` 的 `known_bad` 只拦无人值守重试，显式 `robotctl update apply` 仍可重试；`engine.rs:1531-1539` `AlreadyCurrent` 也可能留下 stale units。

→ 不要把 `healthy:false` 当「已回滚」；要一起读 `healthy/degraded/reason/last_checked/last_check_attempt` 和 `update log`。`robotctl health` rc=5 是 degraded，不是不可达。边界：`last_checked`/`last_check_attempt` 分别要求 API ≥35/≥37，旧版缺字段是「无法判断」。

### N10 gate 拒绝对该次请求是终局；`accepted:true` 也可能是没排队
`home_start.rs:181-195` 的 `report.refusal()` 会先把 `enabled` 清掉；`main.rs:3574-3589` 注释 `"Refusal is final for this request: becoming HOME later cannot start it."`；`duck-ipc-proto/src/lib.rs:3699-3711` `IntentResult::already` = `accepted:true` **且带 reason，但没有排任何动作**。

→ 等姿态变好不会自动启动，必须重发 Start/enable；`accepted:true` 还要看 `reason` 是否非空。边界：与上一轮 F4 的「拒绝顺序」互补，本条是「终局性」。

## 2. 本轮落地（工具）

- **新增** `md_capture_calibration.py`：SSH 指纹锚定、口令走 stdin、方法与 action 写死；只读 `robot.busCommand{"action":"calibration-status"}`，输出 NDJSON。自检 **19/19**（含 action/method/socket 改坏负对照）。
- **扩展** `md_calib_forensics.py --from-calibration-status <capture.ndjson> [--toml <local-copy>]`：判 `calibration_path`、15 关节 ID/zero_raw/direction/calibrated、样机零位指纹、`uncalibrated_joints` 为空、`motion_validation` 为 null、bus IMU 的 mount verified 且协议非 auto；可选与本地 TOML 副本逐关节比对（堵「改错文件」）。自检 **9→18/18**；合成快照 CLI 实跑 `CALIB_OK` rc=0。
- `selftest_all.sh` 纳入新工具，判据 **201→229**；全量工具链自测 `ALL_SELFTESTS_PASS` rc=0（重定向取真 rc，未用 `| tail`）。

```bash
PY="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
printf '%s\n' '<口令>' | "$PY" md_capture_calibration.py --samples 3 --out E:/tmp/md-calibration-status.ndjson
"$PY" md_calib_forensics.py --from-calibration-status E:/tmp/md-calibration-status.ndjson \
    --toml <本地 hd1910-calibration.toml 副本>
```

## 3. 更新后的上板顺序（叠加在上一轮之上）

1. 抓 busStatus + calibration-status（两个都只读）。
2. 先跑 `md_calib_forensics.py --from-calibration-status`：**若报 `SAMPLE_CALIB_SUSPECTED`，直接走 fold 0x0B 重校**，不要先折腾 enable。
3. 用 `calibration_path` 对本地副本做 sha256/逐关节比对；核对 `imu_bus_protocol` 与当前 IMU 协议。
4. 每次 capture/verify-imu 后复查 `motion_enabled`（N3）；hold-home 只认 `max_error_deg≤2.63`（N6）。
5. 使能前用 `robotctl policy list --json` 分四态（N7）；被拒时记录 `IntentResult.reason` 并重新发起（N10）。
6. 五项判据验收；任何推送都按 identity 逐个核对（N8/N9）。

## 4. 本轮确认「无新增」的区域

- `[bus].imu_protocol`/`imu_source` 键不存在；实际是 `[trunk_imu].source` 与 `[bus].protocol`，且 `[bus]` `deny_unknown_fields`。
- control.48 固件源码中**没有** `0x0B` 字面量，也没有寄存器 31 引用；0x0B 流程仍来自项目执行单/舵机寄存器文档。本轮寄存器级新增仅限 reg42/reg40。
- `LoadedModel` 内部结构不在源码切片内，不推断其字段。

## 5. 仍 UNVERIFIED

板上二进制身份与运行时行为；calibration-status / `native` 新字段在板上是否存在；80ms/排除嘴；`[safety]` 实际取值；交叉编译产物可运行性；任何写寄存器、重烧、git add；五项判据。

**结论：本轮把「改了零位但没生效」「holding:true 但没到位」「accepted:true 但没排队」「apply 成功但 daemon 没换」四类假绿变成可只读确认的判据；没有改变主路径，也没有把任何板载状态翻成 PASS。**
