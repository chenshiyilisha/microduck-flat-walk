# 板子在线 · 板级现场体检（2026-12-04）

_状态：只读实测，口令走 stdin 一次即删，未写任何寄存器/配置/固件。证据：`.workbuddy/evidence/board-live-20261204/board-facts.json`。_

## 0. 结论先行

1. **WiFi/IP 问题已答**：板子 `192.168.50.216/24`、本机 `192.168.50.106/24`，同 SSID「我家的WiFi」、同网关 `192.168.50.1`、同二层（ARP `REACHABLE`），**没有跨网段**。210 ms 是 WiFi 链路延迟，不是路由转发。板子已经 DHCP 自动获取 IP，无需改动。本机 `outline-tap0`(10.0.85.2) 是 VPN 虚拟网卡，未劫持到板路由。
2. **整机未接**：舵机 15 个 ID 全部 reg40 读超时、rx_bytes=0。站立/走路/五项判据/零位重校/verify-imu 全部 `BLOCKED`，本轮不碰。
3. **板载外设健康**：ToF 触点测试 **FULL_PASS 8/8**（VL53L5CX、8×8、15 Hz、valid_zones 40–44）；I²C 链路上 codec 0x18、ToF 0x29、IMU 0x6A 全在；IMX219 摄像头在位；音频已启用。
4. **一处实测订正**：`i2c-3` 上**只有 0x6A，没有 0x6B**，且 0x6A 的 WHO_AM_I=`0x70` 实锤是 LSM6DSV16X。上一轮"躯干 IMU 必须 0x6B"是从 fanhao 文档推断的，与这块板的实测不符，已在证据中标注，审计工具结论仍需保留歧义（见 §3）。

## 1. 服务与版本

| 项 | 实测 |
|---|---|
| 活跃服务 | robotd / configd / btd / tofd / mediad |
| 异常 | padd **failed**、updaterd inactive |
| padd 失败原因 | `robotd 启动等待超时` → 根因就是舵机总线无应答（非整机），不是 padd 自身 bug |
| robotd | `0.15.1 rev unknown`，exe `/opt/robot/fanhao/robotd`，构建串 `replica-imu-verify-control.48`，API v43 |
| robotctl | `0.15.1 rev 1fa8438`，API v37 |
| 警告 | `robotctl speaks v37, robotd speaks v43` — 非同套构建，已知态，本轮沿用不强行修 |

**关键发现**：`robotd.service` 被 systemd drop-in 覆盖：
```
ExecStart=/opt/robot/fanhao/robotd --socket /run/robotd.sock \
          --params /etc/robot/feetech-ft5/robotd.toml --port /dev/ttyS2
```
⇒ 真正生效的配置是 `/etc/robot/feetech-ft5/robotd.toml`，**不是** `/etc/robot/robotd.toml`。此前离线深挖假设的是后者，上板核对时必须看前者。

## 2. 生效配置（只读）

`/etc/robot/feetech-ft5/robotd.toml`：
- `[bus]` port=`/dev/ttyS2`, protocol=`feetech`
- `[policy]` custom_only=true, enabled=true, mode=`walk`，walk/stand 都指向 `seed-v5/alpha_stand.onnx`
- `[safety]` limp_fall=false, battery_empty_shutdown=false
- `[audio]` enabled=true, device=`plughw:aic3104`
- **无 `[trunk_imu]` 段** ⇒ I²C 轮询 IMU 当前未启用（默认 bus 源）

`/etc/robot/feetech-ft5/hd1910-calibration.toml`：
- `imu_mount_verified=true`，`imu_mount_quat=[0.6171,-0.5952,0.3317,-0.3935]`（bus 源那份）
- `zero_raw=2048`、`calibrated=true`（15 关节全是 2048）
- ⚠️ toml 里的值不等于舵机内部当前值；舵机离线，无法回读 reg40 做字节级实证。这是"配置层看起来对"，不是"板上已生效"。

## 3. I²C 与 IMU 实测（订正上一轮）

sudo + `ioctl(I2C_RDWR=0x0707)` 全总线扫描：

| 总线 | ACK 设备 |
|---|---|
| i2c-0 | 0x20, 0x40 |
| i2c-2 | 0x10（IMX219） |
| **i2c-3** | **0x18(codec), 0x29(VL53L5CX), 0x6A(LSM6DSV16X)** |
| i2c-4 | 空 |
| i2c-6 | 0x30 |

WHO_AM_I 读取（一手 `duck-control/src/lsm6dsv16x.rs:30-32`：reg `0x0F` 应读 `0x70`）：
- `0x6A reg0x0F = 0x70` ⇒ **LSM6DSV16X 实锤**
- `0x18 reg0x0F = 0x80`（codec）

**订正（经第二轮一手核对后定稿）**：三颗 IMU 不能混——
- 躯干 bus 源那颗 LSM6DSV16X 在总线小板 STM32G031 上走 **SPI**（`firmware/imu-source/src/main.c`），不是 0x6A；
- `[head_imu]` 是 **BMI088**（`duck-ipc-proto/src/lib.rs:908`），也不在 0x6A；
- 0x6A 是 HAT 板载 U12 LSM6DSV16XTR（原理图 `sensors.kicad_sch:1540` 明标 `I2C Addr: 0x6A`）。

本板 i2c-3 只有 `0x18/0x29/0x6A`，**无 BMI088(0x19/0x68) ⇒ 按 fanhao 规则判为 D1 HAT**，
其板载 0x6A 永远不算躯干模块候选，模块必须装 0x6B。⇒ 审计工具 `BLOCKED_HEAD_IMU_AMBIGUITY`
判据保留，理由订正为「D1 板载 0x6A 不满足安装规则」（不是"0x6A 是头部 IMU"那个易混说法）。
板上并没有 0x6B 器件，切 I²C 轮询需先加装 SA0 接高的模块；定角色仍需低头两段式
`verify-imu`（需整机站姿，当前 BLOCKED）。详见 IMU 深挖文档 §9。

## 4. ToF 触点测试（FULL_PASS）

`md_tof_touch.py --rounds 8` 真机跑通：
- 8/8 轮 `acked=0x18,0x6A,0x29`，`sensor=VL53L5CX`，`hz=15`，8×8
- 每帧 valid_zones 40–44 / 64
- 中心区 17–25 mm（status=5），四周 1500–1900 mm（status=13）
- verdict `FULL_PASS`，detail `sensor_found_and_frames_flowing`

判读：传感器稳定出帧、链路健康；但中心近距 + 四周远值说明**前方有近距离遮挡或盖**，不是自由空间。没摆靶、没真值注入，**不做测距精度标定 PASS 判定**。

> 注：首轮之后 `stream` 字段为 null 是复用连接的帧流设计，`no_stream_answer` 那条 UNVERIFIED 是同一个 JSON 里按轮次分列的副产品，硬件判据（bus/addr/sensor/frames/ranging）全 PASS，不影响 FULL_PASS 结论。

## 5. 本轮边界与下一步

已做：板级只读体检、I²C/WHO_AM_I 实测、ToF 触点 FULL_PASS、生效配置核对、WiFi 同网段判定、
**WebRTC 真机对拍 PASS（见 `microduck-WebRTC真机对拍通过-明文ws与媒体面闭环-2026-12-04.md`）**。
未做且 BLOCKED：站立五项、零位重校、verify-imu、IMU I²C 轮询切换、测距标定 PASS、扫码配网端到端——**都需要整机站姿或摆靶**。

## 6. 本轮追加完成的板级实测（无需舵机）

- **摄像头抓帧 `FRAME_OK`**：`robotctl frame --output` 返回 `1280×720 UYVY, bytes=1843200, rotate=90`。字节数 1280×720×2=1,843,200 自洽，文件已落板 `/tmp/md_frame_live.uyvy`。
  - 坑：`robotctl frame` 的参数是 `--output`，不是 `--out`（v37 CLI）。
  - 版本警告：`mediad speaks API v40, robotctl v37` — 与 robotd 同类警告，非同套构建。
- **喇叭 `DEVICE_OK / 听感 UNVERIFIED`**：`robotctl quack` 返回 🦆、rc=0；声卡 aic3104 有 PCM/Line/Line DAC/Mono 控件。**需要你确认是否真的听到**——软件返回成功不等于声音出来。
- **tofd 流持续观测**：见 §4。
- **版本三方互证（已完成）**：
  - `release_identity.py` 是**纯常量文件**（`BUILD='1fa8438-feetech-ft6-control.43'`、`CONSOLE_VERSION=1.0.167`、`OFFICIAL_VERSION=0.15.1`），没有 `main`、不打印——之前"无 stdout"是设计如此，不是异常。
  - `/opt/robot/feetech-ft5-r5/BUILD.json`：official_revision=`1fa84386…`，hardware_base=`R17 v1.0.95`。政策/模型包是 **control.43 官方线**。
  - 实际 robotd 二进制 `/opt/robot/fanhao/robotd` 内嵌 `replica-imu-verify-control.48`，sha256 `e5ff7fb4…022ed0`，API v43。
  - `daemon/current` 符号链接指向 `0.15.1-dev.local.1791003732.g1fa8438`，但被 robotd drop-in 覆盖。
  - ⇒ **三方不是一套构建**：政策包 control.43 + robotd 执行体 control.48。这既是 `robotctl v37` 警告的根因，也解释了 `imu-module-install.sh` 的 `WANT_BUILD=control.43` 硬门槛为何拒绝当前 robotd。

## 7. 再研究一轮追加（服务链路 / BLE 安全）

- **两个 failed 服务不是独立 bug**：`padd.service` 与 `gamesir-xboxd.service` 都被
  `/opt/robot/feetech-ft5-r5/startup_gate.py --timeout 60 …` 包起来，journal 明写
  「robotd 启动等待超时；第 2/4 步 reg40 Sync Read timeout，missing IDs [15 个]」，
  然后 `exit status=78/CONFIG` + `RestartPreventExitStatus=78`。⇒ 根因就是整机未接舵机，
  不需要分别修两个服务。
- **`microduck-setup.service` 是一次性首启配网门户**：`ExecStart=…microduck-setup-portal.py
  --serve wlan0`，12-03 开机跑完即 `Deactivated successfully`。与我们做的**扫码配网是两条独立路径**，
  不要把它的存在当成扫码配网已启用。
- **BLE `Discoverable: no / Pairable: no` 是正常空闲态**：一手 `btd/src/bluez.rs:263-267`
  明写板子默认 `Pairable: no`，只在 advertise 时 `set_pairable(true)`；`:830` 仅在 connectable
  广播上设 `discoverable`。不是 bug。
- **🔴 已知安全约束（不是我发现的 bug，但必须记）**：`btd/src/pairing.rs:33` 明写出厂 PIN
  `000000` 公开在仓库里；`bluez.rs:265-269` 用 just-works / NoInputNoOutput，加密但**非认证**。
  一手设计的安全性完全依赖「每台机器人独特的 PIN 已印刷」这个**配置义务**
  （`configd/src/store.rs:36` `DEFAULT_PIN="000000"`，`set_pairing_pin` 可改）。
  与 WebRTC 零鉴权同类：bench 可接受、home 上线前必须处理。本轮**未改 PIN**。
- 板上 `/run/robotd/identity.json` 只读实读：`{"service":"robotd","version":"0.15.1",
  "exe":"/opt/robot/fanhao/robotd","pid":1032}` —— 再次印证执行体是 fanhao fork。

### 需要你做的两点确认（我无法替你判断）
1. 刚才 quack 播放，**有没有听到鸭叫**？
2. ToF 前方中心 17–25 mm —— 镜头前是不是还盖着东西/贴着近物？这决定能否做测距标定。

`ship_verdict=NOT_SHIPPABLE` 不变。
