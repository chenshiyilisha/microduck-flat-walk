# ToF 触点测试正式通过（FULL_PASS）— 2026-12-03 10:5x

## 结论

**ToF（VL53L5CX）焊线正确、传感器确认在线、功能正常。** 触点测试 verdict=`FULL_PASS`（8/8 轮），SSH 指纹锚一致。`ship_verdict=NOT_SHIPPABLE` 不变（整机仍需站立/走路判据），但 **ToF 项从 `FAIL` 升为 `PASS`**。

## 关键因果链（今天三轮诊断的完整闭环）

| 时间 | 状态 | 证据 |
|---|---|---|
| 09:32 准备 | 未接 ToF，总线正常 | `i2cdetect` 仅 `0x18`(UU)+`0x6a` |
| 10:00 首测 | 接错线 → 总线拉死 | 全地址 ACK、`i2cdump 0x6a` 全 0、tofd 报假芯片 `device 0x00` |
| 10:09 拔线 | 板子没烧 | 拔线即恢复 `0x18`+`0x6a`、IMU 读真值 |
| 10:36 定映射 | 用户确认 VIN黄/GND绿/SCL红/SDA黑 | 与 J5 一手 pin 定义（绿→pin1 GND 等）逐项吻合；J5 插头端物理顺序绿黄黑红=pin1/2/3/4 与 J5 定义一致，**插头不动，逐根焊模块端** |
| 10:47–10:50 逐根重接 | 每根后测总线，一路干净 | ①绿→GND ②黄→VIN ③红→SCL ④黑→SDA，每步 `i2cdetect` 仅 `0x18`+`0x6a`、IMU 真值 |
| 10:52 最终验证 | 芯片上线 | `i2cdetect` 出现 `0x29`（VL53L5CX 7-bit 地址）；ST 官方 is_alive 流程读 `device_id=0xf0 / revision_id=0x02` ⇒ tofd `Generation::from_ids()` 按 revision `0x02` 认 L5CX |
| 10:55 触点测试 | **FULL_PASS** | 修掉工具的 7-bit/8-bit 地址 bug 后重跑，8/8 轮全绿 |

## 两个独立的坑（都已修 + 固化负对照）

### 坑 1：I²C 地址 7-bit vs 8-bit（判据假 FAIL）
- **数据手册** VL53L5CX 地址 `0x52`（8-bit，含 R/W 位，写 0x52/读 0x53）
- **Linux i2c-dev ioctl / i2cdetect** 用 **7-bit**：`0x52 >> 1 = 0x29`
- 板上 `md_tof_touch_board.py:17` 旧 `PROBE_ADDRS=(0x18,0x6A,0x52)`、判据 `md_tof_touch_judge.py:15` 旧 `TOF_ADDR="0x52"` —— 两边都错用 8-bit，且**错成一致**，结果芯片真在线仍判 `tof_absent`。
- 真相靠 tofd 自己戳穿：`stream.sensor=VL53L5CX` + 真实 8×8 帧 + `valid_zones:10` 不可能是假的。
- 修法：两处都改 `0x29`；加静态守卫（禁止 `PROBE_ADDRS`/`TOF_ADDR` 用 `0x52`）；加真数据负对照（改回 `0x52` 必须 FAIL）。
- 一手依据：ST VL53L5CX datasheet（8-bit address 0x52）；`i2cdetect` 输出 7-bit `0x29`；tofd `vendor/probe.c:55-64` 用 `addr_7bit` 参数按 7-bit 探测。

### 坑 2：selftest 里 `import ... as self` 的双导入陷阱
- 函数内 `import md_tof_touch_judge as self` 在 `__main__` 运行时是**第二次导入的独立模块对象**，改 `self.TOF_ADDR` 不影响 `__main__` 的全局名 ⇒ 负对照改坏却不变红。
- 修法：用 `globals()["TOF_ADDR"]` 直接改当前命名空间。
- 教训：**负对照本身也要验证真的改坏了被测对象**（这次靠 `python -c` 单独验证 + selftest 红字抓出来）。

## 最终证据（真跑）

- 命令：`MD_HOST=192.168.1.102 <venv-python> md_tof_touch.py --rounds 8`（口令 stdin、指纹锚校验）
- 原始日志：`.workbuddy/evidence/tof-touch-20261203/touch-run-after-fix-20261203.log`
- 逐根证据：`wire-step1-gnd-*.log` / `wire-step2-vin-*.log` / `wire-step3-scl-*.log` / `wire-step4-sda-*.log` / `wire-step4-id-st-official-*.log`
- 判据门禁：`selftest_touch.sh` rc=0（judge 14/14 含负对照+元负对照+真数据负对照；runner CLI 真跑；静态守卫全过）
- verdict：`FULL_PASS` / `sensor_found_and_frames_flowing`

## 边界

- 这是**触点测试**（临时搭线验证传感器），不是焊接可靠性/长期通电验证；ToF 模块本身已焊在半孔上，但机械强度、抗振、温漂未测。
- 深度帧数值近处 4–12 mm、远处 300–400 mm 与现场摆位一致，但**测距精度/标定未验**（无已知距离的标准靶）。
- 本项 PASS 不等于整机可交付：`ship_verdict=NOT_SHIPPABLE` 不变，站立/走路五项判据仍未通过。
