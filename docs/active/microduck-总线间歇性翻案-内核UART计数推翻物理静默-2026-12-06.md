# 总线间歇性翻案：内核 UART 计数推翻「物理层静默」结论（2026-12-06）

## 为什么必须翻案

前几轮（18:19~19:18）据 `waiting_for_bus / rx_bytes=0 / bad_checksums=0 / startup_failures=106→3007`
把根因锁在「物理层一字节收不到 / 供电域 / 需断电量 HAT 电压」。本轮一手证据推翻该结论：
那些 `rx_bytes=0` 快照只是**间歇静默段的时间切片**，不是永久物理故障。

## 一手证据链（全部上板只读，零 intent / 零扭矩 / 零写）

### 1. dmesg 串口 DMA 回退——不是相变因素
- `dmesg`：`fe660000.serial`（=ttyS2）、`fe650000.serial`（=ttyS1）在第 26.9/30 秒
  `failed to request DMA, use interrupt mode`。
- `dmesg` 明确 `ttyS2 at MMIO 0xfe660000`（舵机总线），`ttyS1 at 0xfe650000`。
- 该回退是内核启动期一次性事件，且 11:16 曾 healthy——属**背景条件**，不是 11:16→静默的相变因素。
  不写 DMA/设备树（无证据支持）。

### 2. failed 服务是结果不是原因
- `padd` / `gamesir-xboxd` 均 `status=78/CONFIG`，13:11 启动，17:48 退出。
- 日志原文：`robotd 启动等待超时；第 2/4 步：bus transaction failed...；未停止或重启 robotd`。
- 与总线静默同源，是下游 intent client 因 bus 不可达退出，不是独立配置 bug。改配置无意义。

### 3. 决定性：内核 UART rx 一直在涨
`/proc/tty/driver/serial` 35 秒增量采样（`uart-counter-delta-20261206.json`）：

| 串口 | MMIO | Δrx (35s) | Δtx |
|---|---|---|---|
| ttyS2（舵机总线） | fe660000 | **+588,336（≈16.8 KB/s）** | +42,024 |
| ttyS1（对照） | fe650000 | 0 | 0 |

字节**一直进内核 UART**。robotd 自己就有 `uart_counts()`（`feetech_read_only.rs:61-78`）
从该 proc 节点读 `tx/rx/fe/pe/brk/oe/bo`——说明应用层 `rx_bytes=0` 与内核计数是**两个层**，
此前把前者当「物理无信号」是层级混淆。

### 4. 总线自行恢复
随后 `busStatus`（`health-now-20261206.json`）：
- `phase=control`、`all_joints_fresh=true`、`cycle=14788`、
  `device_communication.by_id` 全 15 ID `consecutive_missing=0 / consecutive_timeout=0`
- `last_trace: request_sent=true, rx_bytes=336, missing_ids=[], bad_checksums=0`
- `robot.health`: `healthy=true`、电池 8.18V、50Hz 控制环、`bus.startup_failures=0`、`imu.ready=true`

## 订正后的结论

- 根因是**间歇性总线断连**（同一天既有 healthy 段也有静默段），不是永久物理故障。
- `rx_bytes=0` 的语义精确化为：**该静默段 Feetech Sync Read 应用层没拿到有效帧**，
  既不等于「物理 TX 无波形」，也不等于「舵机没电」，更不等于「永久断线」。
- 字节已进内核 ⇒ 问题在读取/握手/协议层或间歇接触，不在「物理层零信号」。
- 之前给用户「断电量 HAT 电压 + DATA/GND 通断」的建议**证据不足**，撤销其强制性；
  仅在持续静默且内核 rx 也停涨时才有意义。
- `boot time = 13:11`，11:16 的 healthy 快照属于上一次开机——相变时间线需按 boot_id 分段，
  不能跨开机直接比（与 §4.51 相变判定器的假设边界）。

## 固化产出

- 上板只读探针：`_tmp_uart_counter_sample.py`（增量采样）、`_tmp_uart_full_line.py`、
  `_tmp_service_dma_probe.py`、`_tmp_radxa_groups.py`（一次性调查，证据已落盘）
- 离线判定器 `md_bus_intermittent_judge.py`（selftest 10/10，9 条负对照），
  真证据 `INTERMITTENT_BUS_RX_REACHES_KERNEL / forbid_physical_gate=true / n_pass=8 n_fail=0`：
  内核 rx 增量 + 静默段快照 + 恢复快照三者齐备才翻案，缺字段一律 UNVERIFIED；
  `verdict` 恒为稳定契约，根因放 `rootcause`。
- CLI 白名单 25→26（`--run bus-intermittent`），证据校验 `PASS 186 FAIL 0`（30+26×6）。
- 门禁新增 §4.53（selftest 10 + 真证据 8 = 18），4.40 段 210→216。

## 黑匣子写板：前置首次全满足，但需人拍板

一手核查（`blackbox-feasibility-20261206-1950.json`、`blackbox-unit-check-20261206.json`、
`radxa-groups-20261206.json`）：
- `robot.subscribe` 存在（PRESENT，非法参数回 `-32602 expected hz`；假方法对照 ABSENT）
- 当前 `healthy=true`——`md_blackbox_enable_board.py` 的硬前置**首次满足**
- 板上无 duck 用户，有 `radxa`(uid=1000)；radxa **已在 robot 组(989)**，
  `runuser -u radxa -- test -r /run/robotd.sock` rc=0，能读 socket
- 两个 unit `duck-rec/duck-journal.service` 与脚本 `/home/radxa/tools/r17/rec/` **板上 not-found**
- 源文件仓库真实存在：`microduck-software/.upstream/replica/tools/radxa/onboard-analysis/`
  下的 `duck_rec.py` / `duck_journal.py` / `duck_health_log.py` / 两个 `.service`

即：可装性齐备，需 scp 3 个 py + 2 个 unit、把 `User=duck`→`radxa`、
`/home/duck/...`→`/home/radxa/...`、`daemon-reload` + `enable --now`、可回滚 `disable --now`。
这是**多文件常驻系统服务写板**，超出既有「低风险软件项」授权（journald 那次层级），
闸门 `can_write` 恒 false、`human_decision_required=true`。**本轮不自行安装，交用户拍板。**

## 边界

全程上板只读探针 + 离线判定，零 intent、零扭矩、零 0x0B/HOME/寄存器、零服务/unit 改动、
零 bootloader/设备树改动。`ship_verdict=NOT_SHIPPABLE` 不变。
