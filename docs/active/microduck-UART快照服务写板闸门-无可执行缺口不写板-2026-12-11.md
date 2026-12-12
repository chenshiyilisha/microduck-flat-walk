# UART 快照服务写板闸门：无可执行缺口 → 不写板（2026-12-11）

## 1. 背景

用户反复要求"该写板的写板"。上一轮取消刷机后，本轮评估一个真正的低风险落板候选：给已落板黑匣子加"启动期 UART 计数器快照服务"，补 12-06 被订正的证据窗缺口（静默段字节是否进内核）。

## 2. 只读可行性探针的三条硬约束

`md_uart_snapshot_feasibility_board.py` 上板只读实测（证据 `uart-snapshot-feasibility-20261211.json`）：

| 约束 | 实测 | 结论 |
|---|---|---|
| **G1 权限** | `/proc/tty/driver/serial` 普通用户 radxa 读不了（Permission denied），root 才行 | 快照服务要么 root 跑、要么 setcap/sudoers——比既有"纯只读日志服务"重一档 |
| **G2 收益依赖** | 证据窗只在"下次受控重启期间采样"才兑现，重启是物理门、未授权 | 现在写 = 为时间未定的未来实验提前加 root 服务，收益现在不可兑现 |
| **G3 oe 量级** | oe 12-06 的 9~10 → 12-11 的 14（5 天 +4），相对 rx≈2.07 亿字节 | 偶发 overrun，不支撑"物理断连"，加快照不改变任何当前结论 |

板上现状：`ttyS2` 行 `tx:14800917 rx:207211918 oe:14`，systemd 257 支持 timer；时钟已同步（RTC time 也对，与 12-06 的 2017 假 RTC 不同）；`serial-getty@ttyS2.service` 存在但与快照服务无关（判定器踩坑：不能误判为名字碰撞）。

## 3. 判定：不写板

`md_uart_snapshot_write_gate.py`：自检 **6/6**（4 负对照），真判 `UART_SNAPSHOT_WRITE_GATE_OK PASS 6 FAIL 0 rootcause=NOT_WRITTEN_NO_ACTIONABLE_GAP write_now=false`，同时诚实记录 `snapshot_needed_if_reboot_authorized=true`（等重启拍板后再评估）。

自检过程中抓出并修正一个 bug：名字碰撞检测把系统自带的 `serial-getty@ttyS2.service` 误当成快照服务碰撞，改为只匹配 snapshot/bootcapture/md-uart 类服务名。负对照机制正常工作。

**本轮零板写**：未加服务、未改配置、未提权、未发 intent、未上扭矩。`ship_verdict=NOT_SHIPPABLE`、物理门全关不变。

## 4. 固化与验收
- 新只读探针 `md_uart_snapshot_feasibility_board.py` + 写板闸门 `md_uart_snapshot_write_gate.py`；
- 台账 37→**38**，门禁新增 §4.82，工具判据 2131→**2138**，`GATE_RC=0`、`ALL_SELFTESTS_PASS`；
- 证据：`uart-snapshot-feasibility-20261211.json`、`uart-snapshot-write-gate.json`。

## 5. 通用教训
**"能写"≠"该写"**。一个技术方案可行（timer 采串口计数），不等于现在该落板——还要过三关：权限代价（root/setcap 扩大攻击面）、收益兑现条件（依赖未授权重启）、是否改变当前结论（oe 量级否）。三关都不过，就不写。这与"授权刷机前验前提"是同一条纪律的另一面：**泛化的"该写板的写板"不能替代具体缺口的证据**。
