# ToF 触点测试正式证据：I²C3 总线拉死（2026-12-03）

_状态：`FAIL`（判据实测）；`ship_verdict=NOT_SHIPPABLE` 不变；ToF 由 `UNVERIFIED` 升级为 **`FAIL`**（有明确失败判据，不再是"没测"）。_
_现场前提（用户 10:06 修正）：**ToF 已接上，身体其余部分（舵机等）没接**。上一版记为"ToF 没接"是我的误记，已更正。本证据在此前提下实测。_

## 1. 结论先行

跑了一次真实触点测试（`md_tof_touch.py --rounds 8`），结果**不是**准备阶段预判的"0x52 未出现"，而是一个更明确的失败模式：

1. **触点测试判据 = `FAIL` / `sensor_not_confirmed`**（8/8 轮）。
2. `0x52` 表面"应答"（8/8 轮都报 acked），但 tofd 明确识别为**假芯片**：
   `something at 0x52 answered with device 0x00 revision 0x00, which is neither a VL53L5CX nor a VL53L8CX`。
3. **整条 I²C3 总线被拉死**：`i2cdetect -y 3` 从 `0x08` 到 `0x6f` 几乎所有地址都 ACK（正常只应有 `0x18`(UU) 与 `0x6a`）；`i2cdump` 读 `0x52`、`0x6a`(IMU) 全部返回 `0x00`。

→ **不能把这次的 `0x52` 当成"传感器找到了"**。它是总线被拉低后的假 ACK，读数全 0。`UNVERIFIED != PASS` 之外，这次要加一条：**`假 ACK != PASS`**。

## 2. 一手证据

### 2.1 触点测试判据输出（`.workbuddy/evidence/tof-touch-20261203/touch-run-20261203.log`）

```
CONNECT 192.168.1.102
FINGERPRINT SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s   ← 与锚一致，未连错机器
=== BOARD (rc=0) ===
round 1/8 ... round 8/8 acked=0x18,0x6A,0x52 (no tofd socket)
=== VERDICT ===
{
  "verdict": "FAIL",
  "detail": "sensor_not_confirmed",
  "rounds": [ 8 轮，每轮 checks:
    bus=PASS(positive_ok), tof_addr=PASS(tof_present),
    sensor=FAIL(sensor_none: device 0x00 revision 0x00 neither VL53L5CX nor VL53L8CX),
    frames=UNVERIFIED(no_frame_collected), ranging=UNVERIFIED(no_valid_zone) ]
}
```

- 判据脚本 `md_tof_touch_judge.py`：正对照 `0x18`/`0x6A` 缺一 ⇒ `PRECONDITION_FAIL`；`0x52` 只在 acked 列表里不够，`sensor` 必须 `accepted=true` 且 `sensor` 非空。这次 `sensor=None`（`stream.unavailable` 写明假芯片），所以判 `FAIL`——**判据正确地没有被假 ACK 骗过**。
- 自检 `selftest_touch.sh` 11/11 全绿（含 `tof_absent` 负对照），判据本身可信。

### 2.2 tofd 服务日志（板上 `journalctl -u tofd`）

```
09:06:17 INFO  tofd: starting socket=/run/tofd/tof.sock hz=15
09:06:17 INFO  tofd: serving tof.stream path=/run/tofd/tof.sock mode="660"
09:06:17 WARN  tofd: no ToF sensor; retrying in the background
               error=something at 0x52 answered with device 0x00 revision 0x00,
               which is neither a VL53L5CX nor a VL53L8CX
```
`NRestarts=0`（服务没崩，是一直在后台重试失败）。

### 2.3 电气诊断（`.workbuddy/evidence/tof-touch-20261203/electrical-diag-20261203.log`）

```
sudo i2cdetect -y 3:
00: 08 09 0a 0b 0c 0d 0e 0f     ← 0x08 起全 ACK
10: 10 11 ... 17 UU 19 1a ...     ← 只有 0x18 是 UU(codec 内核占用),其余全 ACK
20~6f: 全部地址 ACK

sudo i2cdump -y 3 0x52 b:  00 00 00 ... (全 0)
sudo i2cdump -y 3 0x6a b:  00 00 00 ... (全 0)   ← IMU 也全 0
```
**决定性负对照**：`0x6a` 是已知在线的 IMU（准备阶段 09:32 还正常应答），现在连它的寄存器都读出全 `0x00`。单个 ToF 坏了不会让 IMU 也读 0——这是**总线级故障**（SDA 被持续拉低 → 所有地址假 ACK、所有读返回 0），不是 ToF 单点问题。

## 3. 与准备阶段快照的差异（时间线）

| 时间 | i2cdetect -y 3 | i2cdump 0x6a(IMU) | 说明 |
|---|---|---|---|
| 09:32（准备，ToF 未接） | 仅 `0x18`(UU) + `0x6a` | （当时正常） | 总线正常 |
| 10:00（ToF 已接，触点测试） | `0x08`~`0x6f` 全 ACK，`0x52` 假应答 | 全 `00` | **总线被拉死** |
| 10:09（拔掉 ToF 后对照） | **恢复仅 `0x18`(UU) + `0x6a`** | **恢复真实值 `00 00 23 ... 70`** | **总线活过来了** |

### 3.1 拔线对照 = 闭环证据（`.workbuddy/evidence/tof-touch-20261203/after-unplug-20261203.log`）

用户 10:08 拔掉 J5 上的 ToF 四根线后重跑：
- `i2cdetect -y 3`：**恢复成只有 `0x18`(UU) + `0x6a`，其余全 `--`**（对比接 ToF 时全 ACK）；
- `i2cdump -y 3 0x6a b`：**恢复真实寄存器值** `00 00 23 00 ... 0f:70`（对比接 ToF 时全 0）——IMU 从"读 0"变回"读真值"；
- tofd 日志从假芯片 `device 0x00 revision 0x00` 变为 **`nothing answered at 0x52 on /dev/i2c-3`**（这才是传感器真缺失时的正确报法）。

**结论闭环（板子没烧）**：拔线即恢复 ⇒ 故障 100% 在 ToF 接线/模块，HAT 板 SoC 与 I²C 控制器完好。若板载 I²C 硬件烧坏，拔线不可能让 IMU 恢复真实读数。同时坐实：接 ToF 时的"0x52 存在"是接线把 SDA 拉低后的假 ACK，不是传感器。

中间变量：用户按新接线图（VIN/GND/SCL/SDA）把 ToF 接到 J5（10:06 确认 ToF 已接、身体其余没接），接上即全 ACK/全 0，拔掉即恢复——**因果已由拔线对照证实**（此前"推断未实证"已升级为"实测闭环"）。具体是哪根线短路仍需万用表/逐根重接定位。

## 4. 判据与边界

- 本次 verdict=`FAIL` 是**实测判据结果**，不是 `COLLECTED_ONLY_NOT_PASS`，也不是 `UNVERIFIED`。
- **没有判 PASS**：`0x52` 的"存在"是假 ACK，判据明确拒绝（sensor=None）。
- 一手依据：ST VL53L5CX Datasheet DS13754 明确 8-bit I²C 地址 `0x52`（0x29<<1）；tofd 识别逻辑读 device/revision 寄存器，`0x00/0x00` 不是 VL53L5CX/L8CX。资料归档见 `.upstream/` 或本文档引用链接。
- IMU 也全 0 ⇒ 故障在总线物理层，不在 tofd 软件或单个传感器。软件链（tofd active、socket 在、identity 匹配）全部正常。

## 5. 板子状态与下一步

**板子没烧（10:08 实测闭环）**：SSH 正常、开机 09:06 起连续 8 分钟没重启、tofd/robotd active、dmesg 无过流/欠压/掉电；拔线后 I²C 总线与 IMU 读数全部恢复。HAT 板 SoC / 电源 / I²C 控制器完好。

下一步（定位是哪根线/模块拉死总线）：

1. 用万用表量 ToF 侧与 J5 侧：pin2(3V3) 与 pin3(SDA)/pin4(SCL) 是否短路；SDA/SCL 对 GND 是否近 0Ω；逐根核对 VIN→pin2 / GND→pin1 / SCL→pin4 / SDA→pin3（**按 pin 号，不按线色**）。
2. 逐根重接 ToF（每接一根跑一次 i2cdetect，找出是哪根线一接就全 ACK），全部接好再跑触点测试，目标 verdict=`FULL_PASS` 或 `SENSOR_OK_NO_TARGET`。
3. 若四根线逐根都对、一接 VIN 就拉死 ⇒ 模块本身供电短路，换模块或查 VL53L5CX 载板（其 VIN 是否真的 3V3 容忍）。
4. 在 ToF 真正确认前，`ship_verdict=NOT_SHIPPABLE` 不变；不要因"tofd 服务在跑"或"0x52 有 ACK"判 PASS。

## 6. 复现命令

```bash
# 触点测试（口令只走 stdin，MD_HOST 覆盖板子 IP）
PY=microduck-software/.venv-mjlab/Scripts/python.exe
printf '<口令>\n' | MD_HOST=192.168.1.102 $PY \
  .workbuddy/scripts/microduck-tof-wire/md_tof_touch.py --rounds 8
# 电气诊断：sudo i2cdetect -y 3 / i2cdump -y 3 0x52 b / i2cdump -y 3 0x6a b
# 原始输出已存 .workbuddy/evidence/tof-touch-20261203/
```
