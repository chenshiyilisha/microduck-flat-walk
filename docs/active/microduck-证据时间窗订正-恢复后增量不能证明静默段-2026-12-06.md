# 证据时间窗订正：恢复后的 UART 增量不能证明静默段物理信号（2026-12-06 20:40）

## 结论先行

- **订正**：19:47:42–19:48:17 的 `ttyS2 rx +588336` 采样发生在 robotd journal 记录的 **19:45:16 总线恢复之后**，只能证明健康窗口字节进内核，**不能**证明静默段仍进内核。此前 `INTERMITTENT_BUS_RX_REACHES_KERNEL` 结论降级为 `DOWNGRADED_UNVERIFIED`。
- **保留**：总线确为**间歇性断连**（19:43:57 静默快照与 19:50:47 健康快照均真实存在），不是永久断线；不强制用户断电测电压，但也不再以错误证据禁止该检查。
- **新增基线**：20:34:01–20:36:58 三分钟只读采样 36 点，全程 healthy/control、sync_rx_bytes 恒 336、ttyS2 唯一持有者 robotd(PID 970, fd 11)、`rx` 增量 2,962,836（≈16.8 KB/s，336 B/周期）、`tx` 增量 211,632（24 B/周期）、`oe` 增量 1、无 `fe/pe/brk` 字段（Absent≠evidence）。健康段无第二读者。
- **本轮零板写**：只做只读探针与离线判定；未改服务/配置/寄存器，未发 intent，未上扭矩，未做 0x0B/HOME。

## 一手证据链

### 1. 时间戳对齐（订正关键）
| 证据 | 时间（本地 GMT+8） | 内容 |
|---|---|---|
| `online-probe-20261206-1943.json` | 19:43:57 | `phase=waiting_for_bus`、`healthy=false`、`startup_failures=6487`、`native.sync.rx_bytes=0` |
| robotd journal（`uart-reader-probe-20261206.json`） | **19:45:16.478** | `native Feetech selected; startup torque OFF confirmed; init/enable remains explicit` |
| `uart-counter-delta-20261206.json` | **19:47:42–19:48:17** | ttyS2 rx +588336、tx +42024，采样区间完全在恢复之后 |
| `health-now-20261206.json` | 19:50:47 | `healthy=true`、`phase=control`、`sync.rx_bytes=336` |

实录 journal 在 19:44:56 仍报 `torque readback at register 40 ... Sync Read timeout ... request_sent=true, rx_bytes=0`，随后 19:45:16 恢复。

### 2. 源码语义（板上 build 锚 `control48-source-20261202`）
- `firmware/duck-control/src/feetech.rs:272-286` `SyncTrace`：`rx_bytes` 是 `self.port.read()` 在 20 ms 窗口内读到的字节数；`request_sent=false` 表示请求没发出，不能归咎每个舵机。
- 同文件 `:629-748` `sync_read_window()`：`rx_bytes += count`（:667），`partial_received` 仅在严格条件下为真，`bad_checksums`/`discarded` 独立统计。
- `firmware/robotd/src/main.rs:1675` `STARTUP_RETRY_INTERVAL=1s`；`:1814-1823` 启动等待每秒重试并发布 `waiting_for_bus`。因此启动等待期每秒仅约 24 B TX，产生不了 1200 B/s 的健康段流量。
- `firmware/robotd/src/feetech_read_only.rs:61-77` `uart_counts()` 从 `/proc/tty/driver/serial` 读 `tx/rx/fe/pe/brk/oe/bo`，确认“内核计数”与“应用 rx_bytes”是两层。

### 3. 内核计数器语义（一手官方源码）
Linux kernel `drivers/tty/serial/serial_core.c` / `8250` 中断路径：`port->icount.rx++` 逐字符递增；`UART_LSR_OE` → `icount.overrun++`、`PE` → `icount.parity++`、`FE` → `icount.frame++`、`BI` → `icount.brk++`（kernel.org commit `b6830f6df8914faae9561bb245860c21af9b9e9b` 的 8250 Rx 片段；`Documentation/driver-api/serial/driver.html` 说明 `IGNPAR`/`IGNBRK`/`INPCK` 如何决定错误字符是否进 TTY 层）。板上 proc 行本轮只出现 `oe`，`fe/pe/brk/bo` 字段缺失 ⇒ 只能记 `None`，不能当 0。

### 4. 本轮板证（只读）
- `uart-reader-probe-20261206.json`：唯一 fd 持有者 `robotd` PID 970（fd 11）；20 s 窗口 `rx +336336`、`tx +24024`、`oe +0`、`ttyS1` 全 0；`busStatus.native.sync.rx_bytes=336`；`health.healthy=true`。
- `uart-timeline-20261206.json`：36 点/176.4 s 全 healthy；holder 恒 `[970]`；sync_rx 恒 336；`oe` 总增量 1；无相变样本（不能据此推断静默期行为）。

## 固化产出

- 新判定器 `.workbuddy/scripts/microduck-stand-walk/md_evidence_window_judge.py`：`verdict=EVIDENCE_WINDOW_JUDGE_OK` 稳定契约，`rootcause=EVIDENCE_WINDOW_MISMATCH`，`claim_status=DOWNGRADED_UNVERIFIED`；selftest 11/11（10 负对照：窗口内正例、rx=0、健康快照、缺恢复时间、缺 t0、错 MMIO、空基线、verdict 稳定、缺字段必红、只读）；真证据 `PASS 13 FAIL 0`，落 `.workbuddy/evidence/evidence-window-judge.json`。
- 旧判定器 `md_bus_intermittent_judge.py` 保留层语义与历史结论，但新增 `evidence_window_verified=false`、`claim_status=DOWNGRADED_UNVERIFIED`、`superseded_by=md_evidence_window_judge.py`，避免单独引用误导。
- 新上板只读探针：`md_uart_reader_probe_board.py`、`md_uart_timeline_probe_board.py`，经 `md_board_runner.py` 真跑，runner rc=0。
- CLI 白名单 27→**28**（`--run evidence-window`），证据校验 `PASS 192 FAIL 0`→`PASS 198 FAIL 0`；统一门禁 §4.55 +24、§4.40 段 222→228，全量 `1664`→**1694**，`selftest_all.sh` rc=0 `ALL_SELFTESTS_PASS`。
- Skill `microduck-audit-cli`（计数/白名单同步）、`opensource-contrast-audit` pitfalls §32 已更新。

## 边界与下一步

- 物理动作门全关：`ship_verdict=NOT_SHIPPABLE`；未 intent / 未 torque / 未 0x0B/HOME/寄存器 / 未改服务。
- 若需真的证明“静默段内核 rx 是否仍递增”，必须在**静默发生时**取两次计数快照，且快照区间覆盖 `waiting_for_bus` 时段；健康段采样不构成证据。
- 当前 `oe` 偶发 +1（20:35:00 附近）但同周期应用仍拿到完整 336 B、bad_checksums=0、discarded=0 ⇒ 尚不能归因于间歇断连；继续观察而非改 DMA/设备树/FIFO 配置。
