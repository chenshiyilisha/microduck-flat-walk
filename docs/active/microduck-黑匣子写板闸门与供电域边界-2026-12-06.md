# 黑匣子写板闸门 + SBC 供电域边界（2026-12-06）

## 一句话结论

用户反复要求「该写板的写板」，本轮把唯一候选的落板项——黑匣子服务——做了完整一手核查：
**能力具备但前置不满足，按契约拒装，本轮不写板**。同时查 SBC 侧软件可读电压，确认它
**只覆盖 SBC 5V/核电压域，不覆盖 HAT 舵机 8V 域**，不能替代现场万用表。

## 1) 黑匣子：能力具备，前置不满足

一手证据 `.workbuddy/evidence/rpc-capability-20261204/blackbox-feasibility.json`：

| 判据 | 实测 | 判读 |
|---|---|---|
| `robot.subscribe` | `classification=PRESENT`，`-32602 expected hz` | **方法存在**，采集能力具备 |
| 假方法负对照 | `ABSENT`，`-32601 unknown method` | 探针判据可信 |
| `id duck` | `no such user` / `NO_DUCK_USER` | 无 duck 用户 |
| `home_radxa` | `/home/radxa` 存在、uid=1000 | 有 radxa 用户可替代 duck（unit 需改 User/路径） |
| `robotd.sock` | `660 root:robot` | duck/radxa 需 robot 组才能读 |
| journald | 已持久化（12-06 写板） | `duck-journal` 的「掉电不丢」价值下降 |

写板闸门（一手 `md_blackbox_enable_board.py:66`）：`--enable` 硬前置 `robotd healthy=true`，
否则 `REFUSE_ROBOTD_UNHEALTHY`。当前 `healthy=false`、`bus rx_bytes=0`——50Hz 订阅拿不到数据，
装 `duck-rec` 只会记 `rec_error`。**即使绕过闸门硬装也无证据价值，故不装**；这是安全设计，不绕过。

## 2) SBC 供电读数：域边界必须分清

一手证据 `.workbuddy/evidence/power-readback-probe-20261206.json`（板上只读 sysfs 枚举）：

- `power_supply`：空（无电池管理节点）；
- `hwmon`：`soc_thermal` / `gpu_thermal`，无电压通道；
- `iio:device0 = fe720000.saradc`：8 路 `in_voltage*_raw` + `scale=1.7578125`，**无 `_label`**；
- `regulator` debugfs：`boost=5000000`(5V)、`vcc_3v3=3300000`、`vdd_cpu=1050000` 等 SBC 核电压。

Radxa 官方文档（2026-12-06 查证 `https://docs.radxa.com/en/zero/zero3/hardware-design/hardware-interface`）
逐字：`The ZERO 3W / 3E is powered via the USB-C 1 port and only supports 5V input`；
40-pin 只有 `SARADC_IN5`，GPIO 电压 3.3V（max 3.6V）。

⇒ SARADC 是 3.3V 域、无 label 指向 +BATT；regulator 是 SBC 内部域。**没有任何软件节点读
HAT 舵机的 8V 供电**（7.9–8.1V 历史值）。把 `boost=5V` 或 saradc raw 当舵机电压是假绿。
现场万用表仍不可替代——这一步只能「先判 SBC 域是否正常」，不能闭环舵机域。

## 3) 固化产出

- 板上只读探针：`md_power_readback_probe_board.py`（sysfs 枚举，零写）
- 离线判定器：`md_blackbox_write_gate_judge.py`
  - selftest **13/13**（12 负对照）
  - 真证据 `BLACKBOX_WRITE_GATE_OK rootcause=BLACKBOX_WRITE_REFUSED_UNHEALTHY
    blockers=ROBOTD_UNHEALTHY,BUS_NO_DATA_FOR_50HZ preconditions_met=false can_write=false`
  - **审计契约与业务 blocker 分离**：若把 blocker 塞进 checks，`n_fail>0` 会让 CLI 的
    `n_fail==0` 契约被板态绑架、板恢复即假红；但也不得把 blocker 伪装成 PASS。
    故 checks 只放判定器自身完整性（字段齐全/类型正确/verdict 稳定），业务结论放
    `blockers/rootcause/preconditions_met`。
  - `can_write_low_risk_software` 恒 false：装系统服务属需人拍板的副作用，工具永不自动写。
- CLI 白名单 24→**25**（`--run blackbox-write-gate`），证据校验 `PASS 180 FAIL 0`（30 + 25×6）
- 门禁新增 §4.52（selftest 13 + 真证据 6 = 19）

## 边界与下一步

全程只读、零板写、零 intent、零扭矩、未建用户/未装服务/未改 unit；`ship_verdict=NOT_SHIPPABLE`。
黑匣子可装的前置：总线恢复 healthy + 人拍板适配 radxa 用户/路径/robot 组后 disable--now 可回滚。
舵机域根因仍 `UNVERIFIED_ELECTRICAL_OR_WIRING`，需断电量 HAT +BATT 电压 + DATA/GND 通断。
