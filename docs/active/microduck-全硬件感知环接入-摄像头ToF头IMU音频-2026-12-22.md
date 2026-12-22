# MicroDuck 全硬件感知环接入（摄像头 + ToF + i2c 头 IMU + 音频反馈）

日期：2026-12-22 20:2x（GMT+8）
用户令："把能用的硬件全部给我用上"（在"摄像头和 ToF 一起接入感知环"基础上扩展）。
全程零 intent、零 robotd 写、零关节物理、零碰训练（PID1396 在跑）。传感器只读订阅 + 可选声音反馈。

## 结果：三路传感器 + 音频出口全部真机跑通

| 硬件 | 接入方式（一手契约） | 真机验证 | 判定 |
|---|---|---|---|
| 摄像头 IMX219 | `/run/mediad/media.sock` `media.frame` → JSON 头 + N 字节 UYVY（按需取帧） | 帧 1280×720/1.8MB，sha 每次不同=真新帧 | ✅ 在用 |
| ToF VL53L5CX | `/run/tofd/tof.sock` `tof.stream` → 持续 tof.frame 8×8 | 5 帧全 fresh，status{5:64}，近身 AVOID | ✅ 在用 |
| i2c 头 IMU LSM6DSV16X (0x6a) | 用户态 `I2C_RDWR` 直读寄存器（无内核驱动），按官方固件 configure() 使能 | WHO=0x70，\|g\|=0.99，tilt≈6°，gyro≈0，稳定 | ✅ 使能并在读 |
| 音频（codec aic3104） | `robotctl quack` → robotd sound → aplay | rc=0、stdout 🦆，感知 AVOID 时触发 | ✅ 反馈出口可用 |

## 1. 摄像头 + ToF 感知环（v1 `md_perception_ring.py`）
- 契约钉死：`media.frame` 返回一行 JSON 头（`bytes/format/width/height/rotate/captured_at_unix_us`）+ 紧随的 `bytes` 字节 UYVY 像素（实测 1843200 字节，读满校验）。
- ToF 复用 v2 避障探针一手：valid status={5,9}、status=0 无效（旧版假绿回归负对照）、本地时钟判新鲜度（非帧内 at_us）。
- selftest 6/6（含假绿回归），真机：摄像头 2 帧各 1.8MB（sha `da05a6…`/`98283f…` 不同）+ ToF 5 帧全 fresh，`ok:true`、零错误。
- **按需语义实证**：环退出后 `fuser` 两 socket 无残留消费者、detector 无周期报告（无订阅自停，detect.rs:198 一手）。没留常驻负担。

## 2. i2c 头 IMU 使能（此前空着）
- 上电默认全关：WHO=0x70 但 `CTRL1_XL=CTRL2_G=0`、STATUS=0、输出全 0（出厂关断，从未配置）。
- 按官方 `firmware/imu-feetech/src/main.rs::configure()` 一手序列使能：SW_RESET → BDU|IF_INC(0x44) → FS_XL=±4g(0x17=1) → FS_G=±500dps(0x15=2) → ODR_XL=ODR_G=120Hz(0x10/0x11=0x06)。**只写这颗独立芯片寄存器**，不碰 robotd/策略/其他 i2c 器件。原值已记录（回滚点）。
- 使能后出真实数据：accel `[-0.038, 0.096, -0.985]g`、\|g\|=0.99、gyro≈0、tilt_from_vertical≈6°（8 次采样稳定到 0.1°）。
- **权限**：radxa 加入 i2c 组（gid 105），非 sudo 可读（新 SSH 会话验证 `i2cget 0x70`）。可逆（从组移除即回滚）。

### 姿态矛盾（已查清，不是 bug）
i2c 头 IMU tilt≈6°（近竖直）vs 飞特策略 IMU tilt≈89.8°（侧躺），差 84°。原因：**两颗不是一颗也不是同一位置**——
- SSOT `microduck-最优方案-价格硬件软件-2026-11-06.md:59` 钉死：HAT 板载 IMU（i2c，本颗）= 辅助/头部姿态；运动 IMU（总线 ID200）= 另一块独立板、策略 tilt 来源。
- 官方 `imu-feetech` 的 LSM6DSV16X 是焊在 PDB 上、由 STM32 走 **SPI** 读 SFLP 融合、伪装飞特 ID200；本颗是 HAT 上独立 i2c 芯片、无 STM32 管理。
- 坐标安装方向不同（官方 `DEFAULT_MOUNT`: trunk z = −sensor x）。**所以差角是预期的，不能拿本颗替换策略 IMU，也不作 tilt 交叉验证**。用途定位=独立头部姿态/冲击振动信号源。

## 3. 全硬件感知环 v2（`md_perception_ring_v2.py`）
- 三路传感器统一快照：摄像头（按需取帧）+ ToF（订阅流）+ i2c 头 IMU（I2C_RDWR raw→物理量，含 \|g\| sanity 判据）。
- 音频出口：`--quack-on-avoid` 在感知到近身障碍时调 `robotctl quack`（走官方 sound→aplay，不写关节 intent）。
- selftest 6/6（含 status=0 假绿回归 + IMU gravity sanity 负对照）。
- 真机全绿：三路 `ok:true`、零错误；带声音跑一次 audio `{"ok":true,"rc":0,"stdout":"🦆"}`。

## 4. 用途与边界（诚实）
- 这些硬件**当前都不进 65D 策略 obs**（OBS_LEN=65 mouth-v1）。本环是感知底座，输出给上层行为/诊断消费；接进策略需改 obs 布局=重训，不在当前主线。
- 官方现成消费范式：`theremin.rs`（ToF 距离→音高+张嘴，进 50Hz 控制环）、`monitor`（ToF 网格）、`duck-detect`（摄像头 NPU 检测）。本环把它们汇到一处，便于后续单变量 A/B。
- 起身保持率 / 坐后倒真因 / 二次跌倒 / vx 真机 / autonomous 放行仍卡**物理门**（鸭子 FALLEN/held/deadman、侧躺未上力），多接传感器不解决这些。
- `ship_verdict=NOT_SHIPPABLE` 维持；`UNVERIFIED≠PASS`。

## 5. 防错登记
- **错误68**：i2c 器件"在板但寄存器全 0"可能是出厂关断（CTRL1_XL/CTRL2_G=0），不是器件坏；使能必须照官方 configure() 一手序列，且只写该独立芯片、留原值回滚点。
- **错误69**：两路 IMU 读数差 84° 不要急着判"哪路坏了"——先查是不是两颗不同芯片/不同位置（SSOT 钉死 HAT 辅助 vs 总线 ID200 策略），坐标安装方向不同则差角预期。遵守"读数矛盾先查读数对象"。

## 6. v3 麦克风输入接入（20:3x，用户追问"麦克风为什么不加进协同"）

### 6.1 一手真相：不是不能接，是事件没暴露
- **麦克风其实一直在用**：板上 robotd（PID966）spawn 了 pet-detect worker，日志 `petting detection listening model=.../pet_detect.onnx`（20:00:08）；`arecord -D md_mic_shared -f S16_LE -r 16000 -c 1 -t raw`（PID1190）常驻。消费=摸头→coo 叫（`main.rs:2145-2158`）+ 环境声哨兵（Noise/Voice）。
- **`md_mic_shared` 是多客户端共享**（`/etc/asound.conf` 一手）：
  ```
  pcm.md_mic_shared { type plug; slave.pcm "dsnoop:CARD=aic3104,DEV=0"; }
  ```
  `dsnoop` = ALSA 多客户端插件。**实测第二路 arecord 与 robotd 那路共存**：3 秒录到 93434 字节、零冲突、robotd arecord 全程存活。⇒ 之前"麦克风被独占，重复开流会冲突，所以没加"的假设**证伪**（错误70）。
- **没进协同的真因**（官方 `main.rs:2161-2164` 原话）："Ambient sound events have no consumer until the autonomous brain arrives; surfaced at debug so mic tuning on a bench has data to look at." ⇒ 环境声事件只打 debug 日志，**无 RPC/socket 消费者**。不是硬件/驱动问题，是事件出口没接。

### 6.2 落地：感知环 v3 新增第 4 路麦克风输入
- 工具 `.workbuddy/evidence/_ssh_helper/md_perception_ring_v3.py`（v2 的纯增量，`--mic` 显式开启，默认关不额外 spawn 进程）。
- 第二路 `dsnoop` arecord 采 16kHz raw → 分 32ms 帧（512 样本）→ RMS 包络 → 对齐官方 `pet-detect/worker.rs::SoundSentry` 判据（逐条照抄阈值，不掺私货）：`on=max(floor*6,0.002)` / `off=max(floor*3,0.0012)` / `floor=0.995*f+0.005*rms` 慢自适应 / `>94帧`吸收为连续噪声 / `quiet>=3`出事件 / `dur<=12帧=Noise` 否则 `Voice` / cooldown 31 帧。
- **零 intent、零 robotd 写、零关节物理、不碰 robotd pet-detect 那路**；只读共享采集。

### 6.3 验证
- selftest 11/11（本地 + 板上各一次）：STM 5 项回归 + 麦克风 6 项（静默无事件/短瞬态=Noise/持续=Voice/连续噪声吸收/rms 解码）。
- 真机四路（`--mic --mic-ms 2000`）：摄像头 1/1（1.8MB）、ToF 5/5 全 fresh、头 IMU 2/2（|g|=0.99/tilt 6°）、**麦克风 ok=true 60 帧/61440 字节/peak_rms 0.027/floor 0.0031/零事件（静默环境正确）**，`ok:true`、`errors:[]`。
- 带音频出口闭环（`--quack-on-avoid`）：四路 + quack `rc=0/🦆` 全绿；**采前采后 robotd arecord PID1190 均存活**，共存零冲突。

### 6.4 边界与后续
- 麦克风事件当前只在本环内输出（诊断/上层行为消费），**不进 65D 策略 obs**（OBS_LEN=65）；接策略需改 obs 重训，不在主线。
- 若要让 robotd 把 Noise/Voice 事件暴露给 autod（如"拍手→起身""喊声→注意"），需改固件加 RPC/socket 出口——官方注释明说这是"autonomous brain arrives"之后的活，属后续独立排期，本轮未改固件。
- **错误70**：判"麦克风能否再接一路"不要凭 `ps` 看到一个 arecord 就断定独占——必须查 ALSA pcm 定义（`type plug→dsnoop` 即共享）并实测第二路。与错误60（只读≠不抢串口）同族：进程占用要看底层共享机制，不能只看表象。
- 起身保持率/坐后倒/vx 仍卡物理门；`ship_verdict=NOT_SHIPPABLE` 维持。全程零刷板/零固件/零物理/零碰训练（PID1396 在跑）。
