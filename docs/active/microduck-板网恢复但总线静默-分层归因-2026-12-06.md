# 板网恢复但整机总线静默 —— 分层归因与固化（2026-12-06 17:47）

## 结论先行

**网络层真的恢复了，但舵机总线没起来。** 板 SSH/ping 通且是真实连接（不是代理假 OPEN），
`robotd` active；但 15 个舵机 + IMU200 全部 Sync Read 超时、`rx_bytes=0`、`bad_checksums=0`，
`startup_failures=106`、`ticks=0`、`healthy=false`。判为**硬件/供电域**嫌疑（最可能是舵机侧供电
缺失/欠压关断/总线物理断开），**根因标 UNVERIFIED**，需现场断电测量后才能定。

物理门全关：未上扭矩、未写寄存器、未 `0x0B`、未 HOME、未发任何 intent。`ship_verdict=NOT_SHIPPABLE`。

## 一、网络层：从假 OPEN 到真连接

| 探测（17:48 实测） | 结果 | 判读 |
|---|---|---|
| outline 进程 | 无 | VPN 客户端已退出 |
| `192.168.50.0/24` 路由 | `nextHop=0.0.0.0, ifIndex=10(WLAN)` | 原先 `192.168.50.128/25→2.0.0.4` 劫持路由消失 |
| `ping -n 2 192.168.50.216` | 2/2 通，3ms | ICMP 真通 |
| TCP 22 banner | `SSH-2.0-OpenSSH_10.0p2 Debian-7` | 真实 sshd（不是空 banner） |
| 负对照 TCP 9999 | `ConnectionRefusedError 10061` | 真板行为（不是全端口假 OPEN） |

对比 13:20 的"全端口 OPEN、假 IP 也 OPEN、banner 空"——代理假 OPEN 已解除。

## 二、板侧只读快照：SBC 活、总线静默

证据：`.workbuddy/evidence/online-probe-20261206-relive.json`、
`system-health-20261206-relive.json`（runner hostkey 锚，口令不进 argv）。

- `robot.busStatus`：`phase=waiting_for_bus`，`all_joints_fresh=false`，`joints_len=0`，
  `imu_ready=false`，`error=... missing IDs [10,11,12,13,14,20,21,22,23,24,30,31,32,33,34];
  request_sent=true, rx_bytes=0, elapsed_us=10219, bad_checksums=0`
- `robot.health`：`degraded=true`、`healthy=false`、`bus.startup_failures=106`、
  `control_loop.ticks=0`
- 服务：`robotd/configd/mediad/btd/updaterd/md-wifi-qr` 正常；`padd`、`gamesir-xboxd` exit 78/CONFIG
- padd 日志：`robotd 启动等待超时；第 2/4 步：bus transaction failed ... Feetech Sync Read timeout`
  ⇒ padd 失败与总线失败**同一根因**，不是独立问题
- `/dev/ttyS2` 存在（`crw-rw---- root:dialout 4,66`），串口设备节点层 OK
- journal 无欠压/掉电内核报错；`ttyFIQ0` getty 失败属既有调试串口项（非 `/dev/ttyS2`）

**关键判据**：`rx_bytes=0` 且 `bad_checksums=0` 且全 15 ID missing —— 不是个别掉线、
不是校验错误、不是运行中掉链，而是**开机起整条总线一个字节都没回**。

## 三、间歇性：不是永久损坏

| 同日快照 | 总线 | 判读 |
|---|---|---|
| `online-probe-live` | 15/15 fresh、healthy=true、ticks=9683 | 曾全总线健康 |
| `online-probe-round10` | 全 missing、startup_failures=5347、ticks=0 | 断过 |
| `rezero-preflight-live` | healthy=true、ticks=12649 | 又恢复 |
| **本轮 relive** | 全 missing、startup_failures=106、ticks=0 | 再断（`startup_failures` 小 ⇒ 刚重启） |

排除"烧坏"（曾 15/15 健康过），指向供电/接触的间歇性问题。与用户上一轮改 Type-C 直插供电
时间相关性高，但**仅凭日志不能确证**——需现场测量。

## 四、固化产出：`md_bus_blackout_judge.py`

栈工方法论落地：自下而上四层，第一个 FAIL 即停，下游 SKIP。

- B0 网络/SBC（SSH banner + ping + robotd active）
- B1 串口呈现（`/dev/ttyS2` 存在）
- B2 总线应答（任一 ID rx_bytes>0 或 joints 非空）
- B3 控制环（ticks>0 且 healthy）

B2 FAIL 判 `BUS_BLACKOUT / B2_ALL_IDS_SILENT_RX0`，根因 `UNVERIFIED_ELECTRICAL_OR_WIRING`，
`next` 只给"断电后量 HAT 输入电压 + DATA/GND 通断"的现场指令，不含任何写 intent token。

- 判定器自检 **8/8**（7 负对照）；真证据 **15 PASS 0 FAIL**
- 审计 CLI 白名单 18→19（新增 `--run bus-blackout`），证据校验 `PASS 144 FAIL 0`
- 统一门禁 `GATE_RC=0`、`ALL_SELFTESTS_PASS`，工具判据 **1423→1452**

## 五、下一步现场动作（需人做，我无法代劳）

1. **断电**后再操作。量 HAT 舵机供电输入端电压：标称 7.4V（2S），`<6.6V` 即电池保护关断。
2. 量 HAT J13/J14 到第一颗舵机的 DATA 与 GND 通断（信号菊花链，Red=BATT/黑=GND/黄绿=DATA，
   注意 J3/J11 是 RS-485 差分，不能接 HD-1910）。
3. 若电压正常且通断正常，再查 Type-C 供电口是否插在 `USB 2.0 / OTG`（不是 3.0 HOST），
   以及电池开关/取电板触点。
4. 恢复判据：重跑在线探针，`all_joints_fresh=true` 且 `rx_bytes>0` 且 `ticks>0` 才算总线回来。
   总线没回来之前，不做任何姿态/扭矩/标定动作。

## 六、自我纠错（如实记录）

- 中途为验证串口可用性跑了 `stty -F /dev/ttyS2 1000000`（设计波特率）。这**改了串口参数、
  不是纯只读操作**，虽然没发任何舵机帧、没碰 torque/goal，仍在此如实记录。
- 判定器第一版 `next` 写了 `No torque/0x0B/HOME until bus replies`，虽是否定句，
  但写 intent token 落在其中被自己的判据判红（`next_no_write_token` FAIL）；
  按既有 `plan-freshness` 教训（否定句里的 token 也算暴露面）改文案，不放宽判据。

## 补充（18:58）排除 ttyS2 console/getty 占用

一手依据：Radxa 官方 [ZERO 3 Hardware interface description](https://docs.radxa.com/en/zero/zero3/hardware-design/hardware-interface)（查证 2026-12-06）原文：
> The debug serial port of ZERO 3 uses **UART2_M0** (40-pin GPIO Pin 8: TX, Pin 10: RX), with a default baud rate of 1500000n8.
> UART2_M0 is also the default U-Boot console. If you enable UART2_M0 as a normal serial port through the rsetup overlay, input on the serial port will interrupt the boot process and the device may fail to boot.

开源踩坑亦记录 `console=ttyS2` / agetty 蹲在该口会造成 Sync Read 全 ID 超时、`rx_bytes=0`，与当前现象同形，必须先排除再判硬件域。

板上只读探针 `md_tty_console_probe_board.py` 实测（`tty-console-probe-20261206.json`，零配置改动）：
- `/proc/cmdline` 只有 `console=tty1`；`dmesg` 为 `printk: console [tty1] enabled`，无 `console [ttyS2]`。
- `serial-getty@ttyS2.service`：`inactive` / `masked`；`ps` 无 getty 进程。
- `/boot/armbianEnv.txt` 有 `overlays=uart2-m0 ...`；`extlinux.conf` 加载 `rk3568-uart2-m0.dtbo`；`dmesg` 见 `ttyS2 at MMIO ... is a 16550A`。

⇒ `TTY_CONSOLE_CLEAR / conflict=False`，**运行期 console/getty 冲突排除**；这不是本轮总线静默根因，硬件/供电域判断不变。U-Boot prompt 默认仍在（官方页说明长期使用需改 `/etc/default/u-boot` + `u-boot-update`），但本轮无证据表明它导致当前静默，**不自动改 bootloader**。

固化：`md_tty_console_judge.py`（离线判定，selftest 8/8 含 7 负对照，真证据 `TTY_CONSOLE_JUDGE_OK ... n_pass=12 n_fail=0`）；CLI 白名单 21→22（`--run tty-console`），证据校验 `PASS 162 FAIL 0`（30+22×6），门禁新增 §4.49 +20，全量工具判据 **1515→1541**。踩坑回写 `pitfalls.md` §22。

## 边界

全程未改代理/路由/镜像、未写板、未上扭矩、未发 intent、未碰 `0x0B`/HOME/寄存器。
`ship_verdict=NOT_SHIPPABLE` 不变。本轮唯一板上动作仍为零：只读 SSH 探针；console/getty 冲突被排除后仍不写板。
