# MicroDuck 跨 boot 启动对照：本次特有舵机总线无响应，非设计使然

日期：2026-12-06 21:23 CST
性质：只读上板取证 + 离线判定器固化，**零板写、零 intent、零扭矩、零物理动作**
Expert：栈工（区分「设计使然」与「坏了」要硬判据）

## 1. 问题

上一轮把时间基准订正后，静默段根因仍 `UNVERIFIED`：启动期 robotd 为何长期拿不到
`startup torque OFF confirmed`？本轮换对照视角：**每次开机都这样（设计使然/常态慢），
还是本次特有？** 这决定该继续当"正常启动耗时"接受，还是当异常追根因。

## 2. 一手证据（跨 boot 只读探针 `md_boot_history_probe_board.py`）

关键：`attempt=N` 是 robotd 内部单调递增重试计数，**不受 fake-hwclock/NTP 墙钟校准影响**，
比不可信的 journal 绝对时间戳可靠，用它量化每个 boot 的等待长度。

| boot | 时段（假墙钟） | takeoff | open_wait（attempt 范围） | 启动覆盖 |
|---|---|---|---|---|
| **-3** | 12-05 22:00→12-06 11:48 | 1 | **0 次** | 完整：22:00:04 一秒内 step1→step2→`native Feetech selected`→关节有效 |
| -2 | 12-06 12:00:16→12:00:17 | 0 | 0 | 2 秒空 boot（无数据） |
| -1 | 12-06 13:11:09→13:11:11 | 0 | 0 | 2 秒空 boot（无数据） |
| **0（本次）** | 12-06 13:11:09→21:24 | 1 | **219 次，attempt 0→6540** | 完整：step2 后进入 `hardware initialization waiting`，19:45:16 才 takeoff |

两个 takeoff boot 都是完整启动覆盖（不是被截断的尾部），对照成立：
- boot -3：开机**立即**握手成功，0 次 waiting；
- boot 0：step2 后 attempt 一路到 6540（×1s≈1h49m）才成功。

`6540s ≈ 1h49m` 与墙钟订正后的真实等待 `17:47:23→19:45:16 ≈ 1h58m` 同量级，
**互证 attempt 计数可靠**（`STARTUP_RETRY_INTERVAL=1s`，见源码 main.rs:1675）。

## 3. 结论

1. **非设计使然**：历史 boot -3 能开机即握手成功，证明"长时间 waiting"不是每次开机的常态，
   也不是固件的固有慢启动。
2. **本次特有异常**：本次 boot 启动期舵机总线无响应，robotd 在
   `waiting_for_bus`/`hardware initialization waiting` 重试 reg40 读超时 6540 次，
   约 1h58m 后才在 19:45:16 成功。
3. **根因仍 UNVERIFIED**：是供电时序（HAT/舵机上电晚于 robotd）、还是固件握手条件、
   还是总线物理层，现有证据不能区分。内核 UART rx 增量证据窗不重叠（见证据时间窗订正），
   不能证明静默期字节进内核。**不做任何上电/断电/寄存器/HOME/intent 动作。**

## 4. 固化产物

- 新只读上板探针 `md_boot_history_probe_board.py`（跨 boot attempt 对照 + 启动覆盖判定）。
- 新离线判定器 `md_boot_contrast_judge.py`：selftest **8/8**（含 7 条负对照：历史 boot 也等待
  不得判本次特有、本次 open_wait=0 不判异常、attempt 跨度与墙钟不一致必 FAIL、
  无历史 takeoff 必 FAIL、epoch 非单次长等待不判异常、verdict 恒稳定、只读）；
  真证据 `BOOT_CONTRAST_JUDGE_OK PASS 13 FAIL 0 rootcause=THIS_BOOT_STARTUP_BUS_NO_ANSWER`。
- CLI 白名单 29→**30**（新增 `--run boot-contrast`），证据校验 204→**210**（30+30×6）。
- 统一门禁新增 §4.57，工具判据 1726→**1753**，`selftest_all.sh` rc=0，`ALL_SELFTESTS_PASS`。

## 5. 下一步（仍受门控）

要把根因从 UNVERIFIED 推进，需要在**下一次启动**时抓到重叠窗口证据：开机后立刻并行采
内核 UART 计数 + robotd attempt + HAT/舵机供电指示，观察 waiting 期间字节是否进内核、
供电何时到位。这需要一次受控重启+上电观测，属于物理门/需人拍板范围，本轮不做。

`ship_verdict=NOT_SHIPPABLE` 不变。
