# 波特率排除 + 时间线相变：新鲜度不等于状态有效性（2026-12-06）

## 一句话结论

本轮把两个「看起来像软件问题」的候选逐一排除：ttyS2 实际为 **1M 8N1**（与源码硬编码一致），
**无 DE/RTS ioctl**（HAT 板内自动），robotd 源码明确 **15/15 missing ⇒ "no power yet"** 且不做
57600 探测 ⇒ 软件侧无低风险写板项。真正的工具缺口是：**同一天 11:16 healthy 快照与 17:49
静默快照 `freshness` 同为 FRESH，但结论相反**——AI 拿旧 healthy 快照会误判门况。已固化相变判定器。

## 一手核查

### 1) 波特率 / 成帧参数（排除）
- 板上只读 `stty -F /dev/ttyS2 -a`：`speed 1000000 baud; cs8 -parenb -cstopb; -crtscts`，即 1M 8N1、无硬件流控。
- 源码 `.upstream/control48-source-20261202/.../robotd/src/feetech_read_only.rs:344` 硬编码 `"baud": 1_000_000`，一致。
- 交叉验证 caveat：此前误跑过 `stty -F /dev/ttyS2 1000000`（设计值、未发帧），故 stty 读数可能反映那次设置；
  但源码硬编码为 1M，两边一致，不构成「配置错 ⇒ 可写板修复」。
- DE（半双工方向使能）：源码无 `TIOCSRS485`/`TIOCM_RTS` 配置；上一轮一手 PCB 解析已确认 HAT DE 由板内电路自动，不占 SBC GPIO。

### 2) robotd 源码诊断语义（坐实供电域）
`main.rs:1598-1657` `adopt_missing_servo()`：
- `missing.len() == NUM_JOINTS`（15 个全缺）时注释原文：`Not a swap, just no power yet`；
  直接 `return true`（keep waiting），**不进入** 57600 baud 的 factory-defaults probe。
- 该 probe 只在「恰好一个舵机缺失且工厂 Defaults 有新舵机应答」时触发，用于换舵机，不是波特率自检。
⇒ 当前 15/15 missing 在源码语义里就是「没上电」，与本轮 `TX_SENT_RX_SILENT / rx_bytes=0` 完全一致。

### 3) 时间线：healthy → 静默
| 快照 | 采集 UTC | healthy | phase | rx_bytes | request_sent(busStatus.sync) | elapsed_us |
|---|---|---|---|---|---|---|
| `online-probe-live-20261206.json` | 03:16 | true | control | 336 | true | 4754 |
| `online-probe-20261206-relive.json` | 09:49 | false | waiting_for_bus | 0 | false | 0 |
| `online-probe-20261206-1802/1819/1835.json` | 10:02–10:35 | false | waiting_for_bus | 0 | — | — |

**注意层的差异**：journal 日志行是 `request_sent=true, rx_bytes=0`（应用层发了帧、物理无回包）；
17:49 的 `busStatus.sync` 是 `request_sent=false, elapsed_us=0`（控制环尚未走到发帧）。
两者属不同 failure 阶段，不能互相覆盖，也不能据其一断言「软件 TX 物理正常」。

时间上 17:47 用户关闭 VPN、网络恢复，与总线进入静默几乎同时；但无一手证据表明二者因果，
判 `UNVERIFIED`，不猜测。

## 真缺口与固化

**缺口**：现有 `freshness`（FRESH <2 天 / STALE ≥2 天）只看年龄；11:16 与 17:49 同为当天快照都会被
FRESH 放行，但结论相反。AI 若读到 11:16 的 healthy，会误判「只差 torque/homed/policy」并要求 toggle。

**固化**：`md_bus_regression_judge.py`（离线、零板写）
- 按 `collected_at_epoch` 排序多份探针快照（不信任输入顺序），检测 healthy→silent 相变；
- 相变存在时置 `stale_healthy_blocked=true`：**旧 healthy 快照不得作为决策依据**，即使 freshness=FRESH；
- `verdict=BUS_REGRESSION_JUDGE_OK` 为稳定审计契约，根因放 `rootcause`，板恢复后门禁不假红；
- 负对照 11/11：顺序反转、全静默无 baseline、恢复（silent→healthy）、单快照、缺 ts、篡改 healthy 必红/变类、
  `request_sent=false` 分层保留、`verdict` 稳定。
- 真证据：`HEALTHY_TO_SILENT_REGRESSION regressions=1 stale_healthy_blocked=true n_pass=8 n_fail=0`。

## 验证与边界

- CLI 白名单 23→**24**（`--run bus-regression`），证据校验 `PASS 174 FAIL 0`（30 + 24×6）。
- 门禁新增 §4.51（selftest 11 + 真证据 8 = 19），工具判据 1563→**1588**。
- 全程只读、零板写、零 intent、零扭矩、未改服务/配置/bootloader；`ship_verdict=NOT_SHIPPABLE`。
- 根因仍锁 `UNVERIFIED_ELECTRICAL_OR_WIRING`；下一步仍需断电量 HAT 输入电压 + DATA/GND 通断 + 逐舵机隔离。
