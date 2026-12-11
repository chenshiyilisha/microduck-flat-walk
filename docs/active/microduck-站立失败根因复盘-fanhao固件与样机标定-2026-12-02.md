# 站立失败根因复盘：fanhao 固件约束与样机标定误用（2026-12-02）

_板子离线（192.168.50.216 ping 100% 丢包），本文全部为离线资料核对 + 昨晚已记录快照的重算；`live_hardware_accessed=false`、`ship_verdict=NOT_SHIPPABLE` 不变。_

## 结论（先看）

**一整晚没调好的第一因不是机械姿态，而是标定文件本身就不是这台机器的。** 板上 `hd1910-calibration.toml` 的关节零位与 kissqy 样机逐项命中；所有「扶正 → 配零 → enable」都建立在错误的零位基准上，等于用一把错尺子量了一晚上。IMU 配准错误是叠加的第二因（21:27 已修），但它不是关节偏差的根因。

同时要纠正昨晚报告里的一处表述错误：**fanhao 仓库并没有 robotd 的 Rust 源码**，固件约束不能写成「源码 `robotd/src/feetech_commissioning.rs`」；证据等级应降为「二进制 strings + 板载实测报错 + 舵机协议源码旁证」。

---

## 1. 决定性证据：板上标定 = kissqy 样机标定

fanhao 一手文档两处独立记录同一指纹：

| 出处 | 原文要点 |
|---|---|
| `fanhao375/microduck-replica@master` `踩坑记录.md:183-186` | 「拆他的镜像，`hd1910-calibration.toml` 里零位是他那只鸭的（**2281、2176……**），方向全 −1，`imu_mount_verified = true`；只有 `motion_enabled = false` 挡着。」 |
| 同上 `docs/HD1910-20261012-kissqy镜像R1分析.md:43` | 「预装他样机的标定，IMU 标成『已确认』」同一指纹复述 |
| 同上 `踩坑记录.md:178-181` | 「零位从 **1372** 到 2176 不等，方向有正有负（头部 ID 33 零位 **1599**）」 |

与昨晚板上实测 `bus-status` 逐项比对：

| ID | 关节 | 一手样机值 | 板上实测 zero_raw | 命中 |
|---:|---|---:|---:|---|
| 20 | left_hip_yaw | 2281 | **2281** | ✅ 精确 |
| 21 | left_hip_roll | 2176 | **2176** | ✅ 精确 |
| 34 | mouth | 1372（样机最小值） | **1372** | ✅ 精确 |
| 33 | head_roll | 1599 | **1588** | ✅ ±11 counts |

四个锚点全中，其中三个是文档逐字写出的具体数值。结论：**板上是样机标定，从未做过本机逐台校准**，而 `calibrated=true / motion_enabled=true / imu_mount_verified=true` 只是文件里的标记，不是物理事实。

本地更早就有这条教训：`docs/reference/microduck-replica借鉴参考.md:123` —— 「kissqy 镜像预装样机标定（零位 1372–2176），上来要先换自己的」。昨晚没有执行这一条。

**为什么不能靠重烧解决**：安装链路 `rebuild-config.py:58-88` 对 `calibrated=true` 的本机关节直接跳过，只补缺项；
`service.sh:170-173 → calibration-config.py:91-93` 覆盖写并留 `.saved`。已固化为一手证据文档
`docs/active/microduck-证据固化-重烧重装不会修掉错误零位-2026-12-02.md`（源码语义，板上脚本版本待在线核对）。

### 用错尺子的直接后果

按 `rad = direction × (raw − zero) × 2π/4096` 重算 20:07 快照：

- **14/15 关节偏离官方 HOME 超过 5°**（门槛见 `踩坑记录.md:400`）；最大 ID23 左膝 −229.6°、ID22 左髋俯仰 +211.8°、ID34 嘴 −212.2°。
- 偏差不是某一两颗装反，而是**整体错位**——这正是「样机零位套到另一只鸭」的典型形态。
- 所以 `enable` 被拒是正确行为，不是 CLI 版本警告造成的误拒。

---

## 2. 一个新发现：HOME 目标其实没越界，越界的是当前姿态读数

昨晚报告写「HOME 与 zero 的差跨出单圈 0–4095，纯软件无解」。离线反解后要修正这个说法：

`home_raw = zero_raw + home_rad / direction × 4096 / 2π`

对 15 关节逐一计算，**HOME 目标 raw 全部落在 0..4095 内**（ID20=2281、ID22=2275.6、ID23=1395.3、ID24=1597.7……）。也就是说固件在角度空间并不禁止官方站姿。

真正贴边/越界的是**当时观测到的 raw**：ID22 = −134、ID24 = 135、ID21 = 3998、ID23 = 4007。这些是编码器在 0/4095 附近回绕后有符号上报的结果。用它去反解 `zero_raw`，才会触发 `calculated zero is outside 0..4095`；用它去 `bus move`，才会触发 `requested raw position exceeds this joint's saved physical limits`（因为样机 limits 与本机实际位置对不上）。

**意义**：修复顺序应该是「先把关节物理摆到官方站姿（HOME raw 全部可达）→ 再做 0x0B 重校零」，而不是「在当前蜷缩/侧躺姿态下把当前位置写成 0」。后者既违反一手约定，又必然撞固件硬约束。

---

## 3. 为什么「当前站立状态就是 0 位」不能成立

fanhao `调试记录.md:266` 原文：

> **站姿不是零点。** 官方站立姿态（`DEFAULT_POSITION`）是从零点加的偏移：髋 pitch ±26°、踝 ∓26°、颈和头 pitch +20°。这是软件的事，**别在 TOML 里把站姿的 `zero_raw` 写成 2048**。注意区分两层：0x0B 把「当前物理位置」校成编码器 raw 2048 是舵机层 EEPROM 动作；TOML 的 `zero_raw` 是软件层零点，两者不是同一个数——在校零时摆的是站姿的情况下，后者必须按官方 HOME 反算（见 §6 第 5 步）。

离线工具复算：本批 HOME 中 ID22 −26.24°、ID24 +25.95°、ID30/31 +20°、ID12 +26.24°、ID14 −25.95° 都非零。若把站姿整体写成 `zero_raw`，等于把这些 DEFAULT_POSITION 偏移一起吞掉；固件 `limits exclude official home angle` 检查随即拒绝。昨晚三次直接写 TOML 被拒并回滚，方向上是必然的。

正确定义：`zero_raw` 是机械基准；站姿是 `zero_raw` 之上叠加官方偏移后的目标。两者不能混为一谈。

---

## 4. 五条根因（按对时间的消耗排序）

| # | 根因 | 一手依据 | 昨晚对应现象 |
|---:|---|---|---|
| 1 | **样机标定未换**（第一因） | 踩坑记录.md:178-186；借鉴参考.md:123 | 15 关节整体错位 14/15 >5°；所有配零/enable 建立在错基准上 |
| 2 | **IMU 安装配准错**（第二因，已修） | 调试记录.md §4（站 HOME 读 8.5° 偏前，属安装偏差）；我们 21:27 照片交叉验证 | 照片直立但 tilt≈90°、gz≈+0.2、fallen=true；反复「扶正」无效。改 `imu_mount_quat` 后 gz=−1.0、tilt=0.008° |
| 3 | **校准手段用错层** | 踩坑记录.md:140-148：HD-1910 固件 3.46 不支持「扭矩写 128」中位校准，必须走 **0x0B 位置校准**；关扭矩到校准完成不要 sleep（颈部实测掉 80 步 ≈ 7°） | 用 robotd 高层 `bus capture` / 直接写 TOML，遇到贴边 raw 全被拒；没走底层 0x0B + 回读 offset |
| 4 | **反馈信号互相打架**（12-02 深挖已更正解读） | 踩坑记录.md:400：R17 接管需每关节 ≤5°、倾斜 ≤10°、**连续 3 帧**；官方 `robotd/src/main.rs:2770` | 日志 `at the home pose` 与 `R17 policy start refused` 并存。**更正**：前者是官方 bring-up 进入 `Ready` 的日志（ Torque on + 关节到 home，policy 可驱动），不是拒绝；后者来自 R17 定制层 gate。两者属不同层，不是「一套判据打架」。详见 `microduck-深挖-官方固件源码与启动语义纠偏-2026-12-02.md` §F3 |
| 5 | **纠错路径选错** | 调试记录.md:266（站姿≠零点） | 用户三次要求「当前姿态=0」，脚本按此写 TOML；每次被固件拒绝回滚，浪费 20:43–21:22 近 40 分钟 |

另外，板载摄像头抓帧 Y 均值 1.95/255 近全黑，无法自证姿态；直到用户手机照片才拿到外部证据。这是观测面缺口，不是根因，但放大了前两条的排查时间。

---

## 5. 纠正证据等级：fanhao 仓库里没有 robotd 源码

对 `fanhao375/microduck-replica@master` 完整树（2410 个 blob，`truncated=false`）逐项核对：

- 全仓 `.rs` 文件只有 10 个：`tools/FeeTech_HD1910M_Servo/src/{error,lib,main,protocol,registers,servo}.rs`、`tools/sts3215Servo_testtool/src/{main,sts}.rs`、两个 `a7z-read-probe.rs`。**没有 `robotd/src/feetech_commissioning.rs`，没有任何 robotd 守护进程源码。**
- 仓库里 robotd 是预编译二进制 / 镜像包；`software/image/calib/hd1910-calibration.option-a.toml` 是出厂通用标定模板（15 关节全 `zero_raw=2048, direction=-1, calibrated=false`）。
- 因此昨晚报告「源码 `robotd/src/feetech_commissioning.rs`」应改为：**固件约束来自板载二进制 strings（`limits exclude official home angle`、`HOME falls outside the single-turn encoder`、`calibrated limits cross the single-turn encoder boundary`、`calculated zero is outside 0..4095`）+ 板载逐次实测报错交叉印证**。舵机侧的单圈 12 位约束另有源码旁证：`tools/FeeTech_HD1910M_Servo/src/registers.rs:120-121,138,150`（`min-angle` 0..4094、`max-angle` 1..4095、`pos-offset` ±4095 BIT15 方向位、`goal-pos` 单圈）。

这不是文字游戏：证据等级决定能不能改固件行为。既然 robotd 源码不可得，**软件侧就不该再试图绕过它的约束**，只能按其规则重采零位。

---

## 6. 正确的重采路径（下次上板执行单）

**这条路径取代昨晚拍板的「量角器逐关节报角度 + `bus capture --angle-deg`」方案。** 理由：0x0B 位置校准不带参数就直接把当前位置校成 2048（`feetech.py:223`），不需要先知道机械角的数值；而摆官方站姿可以走 servo-web 的 raw 目标（`poses/站-2026-09-20.json`，servo-web 直接发编码器读数，不依赖当前那份错误标定）。量角器方案的前提「先知道真实角度再反解 zero_raw」在贴边 raw 下必然撞 `calculated zero is outside 0..4095`；0x0B 让舵机自己算 offset，绕开了这一步。

1. **停机备份**：`/etc/robot/feetech-ft5/hd1910-calibration.toml` → 带时间戳副本；确认可回滚。
2. **摆官方站姿**：用 servo-web 的 `poses/站-2026-09-20.json` 的 **raw 目标**（编码器读数，不依赖错误标定）。注意：该 JSON 的 `deg` 是按**样机零点**算的参考值，与官方 `HOME_RAD`（髋 ±26°、踝 ∓26°）**不是同一组角度**，早先"两者相同"的说法已撤回。顺序上必须先停 robotd 再摆（脚本直接占 /dev/ttyS2）。人托住、摆准。
3. **逐颗 0x0B 校准**：`tools/servo-web/feetech.py:222 calibrate_to(sid, value=None)`，不带参数=校成 2048；**不要写扭矩开关 128**（固件 3.46 不支持，应答成功但 offset 寄存器不变）。
4. **时序要紧**：关扭矩到校准完成之间不 sleep；校完立刻回读位置 + 偏移寄存器 31（`pos-offset`）确认，别信应答里的「成功」。随后**断电 ≥10 s 再回读 offset** 验证掉电持久（`registers.rs:159`：reg55 默认 1=掉电不保存）。
5. **写 TOML（关键修正）**：在**站姿**校零时 `zero_raw` **不能全填 2048**，否则 robotd 认为当前角=0，`init` 会把站好的腿再转 ±26°。必须反算 `zero_raw = round(2048 − HOME_rad × direction × 4096/2π)`（ID22=1749、ID24=2343、ID30=2276、ID12=2347 等）；`min_rad/max_rad` 取 `commit.py:44 LIMITS_DEG` 而非"按 HOME 角填"，校验规则见 `commit.py:290-318`（限位须包住 HOME、换算 raw 不跨单圈）。IMU 安装方向必须现场复核，**不能继承样机的 `imu_mount_verified=true`**；本机已配准的 `imu_mount_quat=[0.617113308,-0.595202723,0.331710076,-0.393539463]` 可保留但需复核。只有在**机械零位姿态**校零时 `zero_raw` 才是全 2048。
6. **换算复核 + 上力**：按公式重算 15 关节角，与实物逐项对照；对得上才 `motion_enabled=true` → `relax → init → enable`。
7. **验收门槛**：每关节离 HOME ≤5°、机身倾斜 ≤10°、**连续 3 帧**，再判五项判据。

## 7. 本轮离线产物

- 新增 `.workbuddy/scripts/microduck-stand-walk/md_calib_forensics.py`：样机指纹判定 + 角度重算 + 「站姿=0」冲突判定 + 重采作业单；只吃已记录快照，不连板。
  - `python md_calib_forensics.py --selfcheck`：**9/9 ALL_PASS**（含负对照：把样机锚点改成 2048 必须变 `NOT_MATCHED`；方向取反必须翻转符号；1.5π 必须判越界；TOML 现场入口样机值必须变红、2048 必须变绿）。
  - `python md_calib_forensics.py`：输出 `CALIBRATION_BASELINE_INVALID / SAMPLE_CALIB_SUSPECTED / CONFLICT`，退出码 3 供门禁串联。
  - `python md_calib_forensics.py --toml <本地标定副本>`：下次上板抓回真实 `hd1910-calibration.toml` 后直接判指纹（只读、不连板；只判标定常量，不做角度重算）。
  - 自检过程中发现并修正一处自身错误：`π` 反解恰好落在 `raw=0`（边界内），不能当越界负对照；改用 `1.5π`。
- 本轮**未改** fanhao 基线源码、未改任何标定文件、未 git add/commit、未连板。

## 8. 状态不变项

- 板子离线；本轮无真机操作。
- 五项判据仍全 FAIL；真机站立/走路/校零/Noise/整机门禁仍 `UNVERIFIED`。
- `ship_verdict=NOT_SHIPPABLE`；下次上板的第一动作是**换掉样机标定**，不是再试一次 `enable`。
