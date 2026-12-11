# robotd 一手日志 TX/RX 分层：发了帧但收不到（2026-12-06）

## 一句话结论

上板只读抓到 robotd 原始日志：`Feetech Sync Read timeout ... request_sent=true, rx_bytes=0,
bad_checksums=0, port="/dev/ttyS2", attempt=3150→3240`。**TX 侧软件确实发了帧，RX 侧一个字节都没回来**；
根因锁在物理层/舵机侧，软件侧无低风险修复点，本轮不写板，物理门保持全关。

## 一手证据

来源：`.workbuddy/evidence/bus-rootcause-probe-20261206.json`（板上只读探针，HOSTKEY MATCH，零 intent/零扭矩/零配置改）。

日志原文签名（50+ 次 `hardware initialization waiting`）：

```
WARN robotd: hardware initialization waiting error=bus transaction failed:
  torque readback at register 40: bus transaction failed: Feetech Sync Read timeout;
  missing IDs [10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34];
  request_sent=true, rx_bytes=0, elapsed_us=10222, bad_checksums=0
  port="/dev/ttyS2" attempt=3150
```

配套只读事实：

| 项 | 实测 | 判读 |
|---|---|---|
| `robotd` ActiveState/SubState/Result | active/running/success，`NRestarts=0` | 进程稳定，是**持续重试**，不是崩溃重启风暴 |
| 失败点 | register 40 torque **readback** | 不是「打不开串口」，而是发帧后回读超时 |
| `request_sent` / `rx_bytes` | `true` / `0` | 软件 TX 正常，总线 RX 全静默 |
| `bad_checksums` | `0` | 没有收到任何字节，连坏帧都没有 ⇒ 不是干扰/校验问题 |
| `attempt` | 3150→3240 | 重试持续上升，量化静默持续性 |
| `stty -F /dev/ttyS2` | rc=0，设备 `root:dialout` | 设备可读，权限正常；`fuser` rc=1（无进程占用） |
| I²C3 原文 | `0x18 UU`、`0x29`、`0x6A`，其余 `--` | **没有** 12-03 ToF 全地址假 ACK 的拉死复现 |
| `0x18` 身份 | aic3104 codec（一手文档） | **不是电源监控 IC**，软件读电压此路不通 |

## 自己工具的真 bug（负对照抓到）

第一版板上探针 `md_bus_rootcause_probe_board.py` 用正则扫描**整个** i2cdetect 输出，把列头
`0 1 ... f` 与行号 `00:`/`10:` 当成 ACK 地址，得出 `unexpected=[00,10,20,30,40,50,60,70]`
的**假「I²C 总线拉死」**；而原始表里只有 `0x18 UU`/`0x29`/`0x6A`。修法：只解析
`^\s*([0-7]0):\s+(.*)$` 数据行、按列索引算地址，`UU` 算在位。

更关键：`md_bus_txrx_judge.py` 起初信任探针里**预计算的** `i2c3_acks` 字段，旧证据（修复前采集）
仍带假 ACK ⇒ 真证据被判 `I2C_BUS_STUCK`。修法：判定器**优先从 `i2c3_detect_raw` 原文重算**，
绝不盲信派字段。这正合项目铁律「读数与算术矛盾 ⇒ 错的是读数」。

另修字段语义：`verdict` 是稳定的「判定器正常」审计契约，根因分类放 `rootcause`；否则板一旦恢复，
CLI 门禁会因板状态变化而假红。新增两条负对照锁住 `verdict` 不随板态变化。

## 固化产出

- 板上只读探针：`.workbuddy/scripts/microduck-rpc-capability/md_bus_rootcause_probe_board.py`
- 离线判定器：`.workbuddy/scripts/microduck-stand-walk/md_bus_txrx_judge.py`
  - selftest **10/10**（9 负对照）
  - 真证据 `BUS_TXRX_JUDGE_OK rootcause=TX_SENT_RX_SILENT broken=B2_PHYSICAL_RX_NO_REPLY
    request_sent=True rx_bytes=0 attempt=3240 n_pass=6 n_fail=0`
- CLI 白名单 22→**23**（`--run bus-txrx`），证据校验 `PASS 168 FAIL 0`（30 + 23×6）
- 门禁新增 §4.50（selftest 10 + 真证据 6 = 16），全量 `1541 → 1563`

## 下一步（需人物理操作，工具只给指令）

1. **断电**量 HAT 舵机输入电压（期望 7.9–8.1V 历史值），确认供电域是否正常。
2. 断电状态量 DATA/GND 通断，检查半双工数据线与各舵机插头（含 IMU 总线 ID200 链路）。
3. 若电压正常、通断正常，再逐舵机隔离排查（任一舵机拉死整条总线的情况历史上出现过）。
4. 软件侧继续禁止：intent / torque / HOME / `0x0B` / 寄存器写，不得以写操作「绕过」物理故障。

## 边界

全程只读、零板写、零 intent、零扭矩、未改任何服务/配置/bootloader/I²C；
`ship_verdict=NOT_SHIPPABLE` 不变。
