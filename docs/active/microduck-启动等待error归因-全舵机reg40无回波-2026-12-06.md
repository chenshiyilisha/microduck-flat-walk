# MicroDuck 启动等待 error 归因：全舵机 reg40 扭矩回读无回波（2026-12-06）

## 一句话结论
本次 boot 的 2 小时启动等待，error 原文稳定为 **reg40 扭矩回读 Sync Read 超时**，且**全部 15 个舵机同时无回波**（不是单舵机、不是坏帧、不是标定/串口分支）。这是 robotd **应用层** 10ms 窗口 `rx_bytes=0`，不是内核 UART 零字节的真实证明。物理根因（供电时序/DE/链路/固件握手）仍 `UNVERIFIED`，零板写、物理门全关。

## 1. 为什么本轮能推进
源码锚 `control48-source-20261202` `main.rs::open_bus()`：`hardware initialization waiting error=<e>` 的 `<e>` 来自 Feetech open 闭包，多个失败分支共用一个日志点：
- 标定文件缺失/校验失败（calibration/servo-test）
- 串口打不开（`duck_control::feetech::Bus::open`）
- **`confirm_startup_limp()` 的扭矩回读确认（register 40）**

前几轮探针把日志行截断在 220 字符，恰好丢了 `error=` 后的 missing IDs。本轮新只读探针 `md_startup_error_probe_board.py` 抓完整原文，才把这个分支区分开。

## 2. 一手证据（只读上板）
`startup-error-20261206.json`（`journalctl -u robotd -b --since -8h`，274 行）：
- `wait_count=218`、`takeoff_count=1`、`post_takeoff_wait_count=0`；
- `unique_error_count=218`、`all_reg40_timeout=true`；
- 218 条 error **全部**：
  `bus transaction failed: torque readback at register 40: bus transaction failed: Feetech Sync Read timeout; missing IDs [10,11,12,13,14,20,21,22,23,24,30,31,32,33,34]; request_sent=true, rx_bytes=0, elapsed_us=10229, bad_checksums=0 port="/dev/ttyS2" attempt=30`
- `id_signatures` 只有 1 种签名，218 次全相同 ⇒ 全 15 舵机（5 组×3：10-14/20-24/30-34）稳定无回波。

`recovery-window-20261206.json`（19:44:30–19:45:50 全服务 journal，墙钟 17:47:47 已校准可信，163 行）：
- `kernel_hardware_lines` 只有 3 行，全是本轮诊断动作自身（sudo 执行探针脚本、SSH 会话），**无 regulator/power/rk808/pwm/reset 等硬件事件**；
- robotd 19:45:16 `native Feetech selected; startup torque OFF confirmed`，19:45:17 step2 success，19:45:18 加载模型、50Hz 控制环起来；
- 恢复是 robotd 自发完成，不伴随任何 journal 里可见的软件/硬件写事件。

## 3. 分层定性
| 层 | 结论 | 证据 |
|---|---|---|
| 应用层（robotd SyncTrace） | **全 15 舵机 reg40 回读无应答** | 218 条 error 全同、`rx_bytes=0/bad_checksums=0` |
| 标定/串口层 | **已排除** | error 不是 calibration/串口打开失败分支 |
| 单舵机/坏帧层 | **已排除** | missing IDs 全集且稳定、bad_checksums 恒 0 |
| 内核 UART 层 | **UNVERIFIED** | `rx_bytes=0` 是应用 10ms read 语义，非内核计数器；静默段无重叠窗口采样 |
| 物理根因 | **UNVERIFIED** | 恢复窗口 journal 无硬件事件，但板无硬件事件记录能力，无事件≠无物理变化 |

## 4. 铁律边界
- `rx_bytes=0` 不能当「物理零信号」——这是 SyncTrace 在 20ms/10ms 窗口 read 到的字节数，内核 UART 层要另证。
- journal 恢复窗口无硬件事件 ≠ 硬件没事件；不据此得出供电正常/异常结论。
- 根因不明⇒不强制、也不再错误禁止必要的断电检查；不做任何上电/断电动作。
- 零 intent、零扭矩、未碰 0x0B/HOME/寄存器/服务/配置。`ship_verdict=NOT_SHIPPABLE`。

## 5. 固化与验收
- 新只读探针 `md_startup_error_probe_board.py`、`md_recovery_window_probe_board.py`；
- 新判定器 `md_startup_error_judge.py`：自检 **9/9**（8 负对照：标定分支、subset IDs、bad_checksums≠0、硬件事件注入、恢复后 waiting、多次 takeoff、verdict 稳定、零板写），真证据 `STARTUP_ERROR_JUDGE_OK PASS 8 FAIL 0 rootcause=STARTUP_REG40_SYNC_READ_ALL_SERVOS_NO_REPLY`；
- CLI 白名单 30→**31**（`--run startup-error`），证据校验 210→**216**；
- 门禁新增 §4.58，工具判据 1753→**1776**，最终 `GATE_RC=0`、`ALL_SELFTESTS_PASS`。

## 6. 下一步（需拍板，属物理门范围）
要定物理根因，需要下次受控重启时抓**重叠窗口证据**：静默段同时采 robotd error 原文 + 内核 `/proc/tty/driver/serial` 计数器 + ttyS2 持有者，确认内核层是否也零字节。这属于重启/物理动作范围，不在本轮自动执行。
