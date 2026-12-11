# MicroDuck ToF 传感器（VL53L5CX V2）焊线说明（2026-12-01）

> **适用范围**：本项目这台复刻机——HAT 为 **RPI Robot HAT D1 版**，ToF 为 **VL53L5CX V2 紧凑载板**（6 个半孔焊盘，丝印 `VIN/GND/SCL/SDA/INT/LPn`，¥49.5，约 24.1×10 mm）。
> **一句话结论**：**不是买插头直插**，是买一根 **JST-SH 1.0mm 4P 转散线缆**，一头插 HAT 最左 **J5**，一头 4 根裸线**焊到模块的 4 个半孔**（VIN/GND/SCL/SDA）；INT 与 LPn 悬空。
> 🔴 **本说明尚未在实物上焊过**：截止 2026-12-01，用户还没有把 ToF 真正接上；11-29 扫不到 `0x52` 是因为**当时根本没接**。焊线步骤是依据一手资料与实物照片写的操作卡，焊后验证项标 `UNVERIFIED`。
> 铁律：`UNVERIFIED != PASS`、`COLLECTED != PASS`；**GND 接错会烧板**，任何一步不确定就停下来用万用表量，不猜。

---

## 0. 先确认三件事（焊之前）

1. **模块是不是这块**：板面丝印必须是 `VIN / GND / SCL / SDA / INT / LPn` 六个半孔，芯片 VL53L5CX。若是 **Qwiic/STEMMA QT 4P 座**版本或 Adafruit 版（默认地址 0x29），接线不同，**不要用本说明**。本项目要的是 `0x52` 那一派。
2. **HAT 是不是 D1**：D1 版实物丝印 `elec_RPI_Robot_HAT-ASE01187-D1`；C1/D1 的 J5=I²C3 一致，但 D1 由板上 `0x6A`（LSM6DSV16X）应答坐实。
3. **先撕掉传感器保护膜**：SparkFun/Adafruit 一手文档都强调光学保护膜/胶带在使用前必须揭掉，否则测距异常（与本项目摄像头黑屏先查保护膜同型问题）。

---

## 1. 材料与工具

| 类别 | 具体 | 备注 |
|---|---|---|
| 线缆 | **JST-SH 1.0mm 4P 母头 → 4 根散线**（single-sided female-unterminated） | 搜索词：`JST SH 1.0mm 4P 转杜邦线` / `Qwiic 转杜邦线` / `STEMMA QT cable`；参考 Pololu #5520/5521/5522、Adafruit 4397、Pimoroni JST-SH 4P；28 AWG、1 A/50 V 足够 |
| 烙铁 | 温控烙铁，50–80 W 级；**0.8–1.2 mm 凿形头** | 半孔很脆，头太宽会连锡；有铅 315–340 ℃ / 无铅 340–370 ℃（半孔焊通用起点 370 ℃） |
| 焊料/助焊剂 | 0.5–0.8 mm 松香芯焊锡丝 + 松香/免清洗助焊剂笔 | **禁用酸性焊膏/管道助焊剂**（腐蚀电子焊盘） |
| 辅助 | 吸锡带、90%+ 异丙醇、无尘布、镊子、耐高温胶带/橡皮泥（固定板）、热缩管或扎带 | 吸锡带用于修连锡，**不要靠加锡解决** |
| 验证 | 万用表（通断档）、板上 I²C 扫描工具 | 见 §6 |

---

## 2. 两端脚序（**必须按丝印/电表认，不按颜色、不按左右位置猜**）

### 2.1 ToF 模块端（6 个半孔，按丝印逐字认）

| 丝印 | 作用 | 本次接法 |
|---|---|---|
| `VIN` | 电源输入 3–5 V（商品页规格） | **焊线 → J5 pin2 (3V3)** |
| `GND` | 地 | **焊线 → J5 pin1 (GND)** |
| `SCL` | I²C 时钟 | **焊线 → J5 pin4 (SCL)** |
| `SDA` | I²C 数据 | **焊线 → J5 pin3 (SDA)** |
| `INT` | 中断输出（开漏，板内有上拉） | **悬空**（tofd 不用中断） |
| `LPn` | 低功耗/复位控制，**低有效**（XSHUT），板内 47 kΩ 上拉 | **悬空**＝上拉为高＝通信启用 |

🔴 **六个半孔的物理排列顺序未从这一批模块的一手图纸确认**：不要因为「丝印写 VIN/GND/SCL/SDA/INT/LPn」就假定从左到右是这个顺序。**逐字看丝印定位焊盘**。SparkFun/SmartElex 的同类板是 `GND/3V3/SDA/SCL/INT/RST` 排列，与本模块不同，别套用。

### 2.2 HAT 端 J5（最左米白 4P 座，丝印 `102/3`）

| J5 pin | 网络 | D1 版 KiCad 一手依据 | 接模块 |
|---|---|---|---|
| 1 | GND | 地 | `GND` |
| 2 | 3V3 | 3.3 V | `VIN` |
| 3 | SDA | `IO_02` → J4.3，I²C3 | `SDA` |
| 4 | SCL | `IO_03` → J4.5，I²C3 | `SCL` |

✅ **fanhao 源码 + 官方 KiCad 一手复核（2026-12-03）**：fanhao `docs/HD1910-20261012-kissqy镜像R1分析.md` §9.1 明写「J5～J8 都是 JST-SH 1.0 mm 4 针（BM04B-SRSS-TB），脚序 1 GND、2 3V3、3 SDA、4 SCL，跟 Qwiic/STEMMA QT 一样」，J5 接 40 针 3/5（IO_02/IO_03，I²C3），板上 10k 上拉 R12/R13，**官方原意接 ToF（0x29）**。进一步取官方 `pollen-robotics/elec_RPI_Robot_HAT@4478fdf` 的 `elec_RPI_Robot_HAT.kicad_pcb`，J5 焊盘网络逐 pad 实读：`pad1=GND`、`pad2=+3V3`、`pad3=/Schematic/Audio/IO_02`、`pad4=/Schematic/Audio/IO_03`，与 fanhao 文档完全一致（副本 `.upstream/hat-official-4478fdf-20261203/`）。**注意：这只确定 HAT 端脚序，不确定用户那根线缆的线色定义**。

🔴 **J5 的四个孔在实物照片上的左右顺序未从电路图确认**，之前给实物图标注时刻意没标 1–4 孔序（标反就焊错）。**用万用表认 pin1**：对 GND 通的那个孔是 pin1，再按 1→4 顺序排。
🔴 **线色不可信**：Qwiic/STEMMA QT 主流是 `黑=GND / 红=V+ / 蓝=SDA / 黄=SCL`，但各家不统一（有 `黄=SDA/绿=SCL`、`绿=SDA/白=SCL` 的版本；SparkFun 老文档甚至 pin1=3.3V 与 Adafruit pin1=GND 冲突）。**颜色只作参考，最终以万用表通断为准**。GND 接错＝烧 HAT 或烧模块。

🔴 **用户实物线缆（2026-12-03 补记）**：用户发来的插头照片显示，从插头金属触点面看、线序自上而下为 **绿 / 黄 / 黑 / 红**（证据图 `.workbuddy/evidence/tof_cable_zoom2.png`）。这**不是** Qwiic/STEMMA 标准配色（黑/红/蓝/黄），而是另一种常见 4P SH I²C 线序——一手资料 `furzy.com/mikesblog/notes/connector-jst-sh-pinouts` 记载 IIC 口为 `pin1=SDA(白) / pin2=SCL(黄) / pin3=0V(黑) / pin4=+V(红)`，本线以**绿代替白**。若按该定义，则 `绿=SDA / 黄=SCL / 黑=GND / 红=V+`，**与 HAT J5 的 pin1=GND / pin2=3V3 / pin3=SDA / pin4=SCL 顺序相反，直接插会把 SDA 接到 GND**。在万用表确认前**禁止插 J5**。
✅ **唯一安全做法（不靠颜色）**：插头插进 J5 后（板子断电），万用表通断档从 J5 pin1 逐根量到散线端——**哪根通 pin1，就焊到模块 `GND`**；通 pin2 的焊 `VIN`；通 pin3 的焊 `SDA`；通 pin4 的焊 `SCL`。若量出来通 pin1 的是绿线而非黑线，说明这根线序与 J5 不兼容，必须停用/换线或重排端子，不能硬插。
✅ J5 同总线（I²C3）上还有板载 `0x18`（aic3104 codec）和 `0x6A`（LSM6DSV16X IMU）——扫到它们属正常，可作**正对照**。

🔴 **"别人怎么连"查证（2026-12-03 10:30，多源一手，结论：没有统一答案，颜色绝不可信）**：
- **mikesblog JST-SH 针脚表**（`furzy.com/mikesblog/notes/connector-jst-sh-pinouts/`，本轮 WebFetch 原文核对）：IIC 口 `pin1=SDA(白) / pin2=SCL(黄) / pin3=0V(黑) / pin4=+V(红)`；UART 口 pin1=TXD/pin2=RXD/pin3=0V/pin4=+V。**注意**：这是"线的定义"，不是"任何板子的插法"。
- **iCShop 商品页**（`icshop.com.tw/products/368110300069`，本轮 WebFetch 原文核对）：双头母/转杜邦公 `黑=GND / 红=3.3-5V / 蓝=SDA / 黄=SCL`；但**转母座杜邦线 4P(200mm) 竟是 `黑=GND / 红=V+ / 黄=SDA / 绿=SCL`**——同一家不同款 SDA/SCL 就对调，直接证明**颜色无标准**。
- **SparkFun Qwiic / Adafruit STEMMA QT 主流**（多源一致）：`黑=GND / 红=3.3V / 蓝=SDA / 黄=SCL`，但老文档 pin1=3.3V 与 Adafruit pin1=GND 冲突。
- → 结论：**别人也是按各自板子的 pin 定义接，不是按线色**；"绿=SDA 还是绿=SCL"两派都有。因此唯一可靠仍是 §2.2 的万用表通断法（以 J5 pin 为准反查线色）。
- **本轮实物因果复盘**：用户先按"照片颜色=标准配色"直插 → 接上后 I²C3 全 ACK/全 0（总线被拉死，见 `microduck-ToF触点测试正式证据-I2C3总线拉死-2026-12-03.md`）；拔线后 IMU(0x6a) 恢复真实寄存器值，坐实是接线把 SDA 拉低、板子未烧。若这根线确为 mikesblog IIC 定义（绿=SDA/黄=SCL/黑=GND/红=V+），则按 J5 正确接法应是 **绿→pin1(GND) / 黄→pin2(3V3) / 黑→pin3(SDA) / 红→pin4(SCL)**（与颜色直觉正好相反，黑线在此是 SDA 不是 GND）。此为**推断，须万用表逐根验证**后才焊接。
✅ **用户 2026-12-03 10:36 现场确认（与独立推断互证）**：用户给出线色映射 **VIN=黄 / GND=绿 / SCL=红 / SDA=黑**，并记称 kissqy 亦为此序。此映射与上文基于 HAT J5 一手 pin 定义（绿→pin1 GND、黄→pin2 3V3、黑→pin3 SDA、红→pin4 SCL）的推断**逐项一致**，两条独立来源互证。注：kissqy 本地一手快照（`.upstream/kissqy-2026-10/`）未检索到该线色的文字记录，故 kissqy 一说按**用户记忆**处理、不作为一手引用；结论不依赖它。逐根重接顺序见 §9。

---

## 3. 接线对照（唯一权威表）

```
ToF 模块（6 半孔，按丝印认）            HAT J5（最左 4P，丝印 102/3）
┌────────────────────────────┐
│ VIN   GND   SCL   SDA  INT  LPn │
│  │     │     │     │    ×    ×  │
└──┼─────┼─────┼─────┼───────────┘
   │     │     │     │   悬空  悬空
   │     │     │     └──────────→ pin3  SDA
   │     │     └────────────────→ pin4  SCL
   │     └──────────────────────→ pin1  GND
   └──────────────────────────→ pin2  3V3

模块 INT / LPn 不接线，保持悬空。
```

| # | 模块半孔 | → | J5 pin | 线色参考（**不可信**） |
|---|---|---|---|---|
| 1 | `VIN` | → | 2 (3V3) | 红 |
| 2 | `GND` | → | 1 (GND) | 黑 |
| 3 | `SCL` | → | 4 (SCL) | 黄 |
| 4 | `SDA` | → | 3 (SDA) | 蓝 |
| 5 | `INT` | → | 悬空 | — |
| 6 | `LPn` | → | 悬空 | — |

---

## 4. 焊接步骤（逐步做，每步可停）

> 全程**断电操作**：HAT 断电、ToF 不接任何电源。先固定板子（橡皮泥/胶带/夹具），板子会动是冷焊的头号原因。

1. **认脚 + 量线（焊前）**
   - 用万用表通断档，一头点 J5 的 pin1（对 GND 通），确定 1→4 顺序；另一头按模块丝印确认 4 个焊盘。
   - 线缆 4 根散线剥皮 **3–5 mm**，铜丝捻紧不散股；每根两端贴标签（VIN/GND/SCL/SDA），**不要靠颜色记忆**。
   - 🔴 先不焊，把 4 根线临时搭到位，逐根用通断档核对「模块焊盘 ↔ J5 对应 pin」，全对再动烙铁。

2. **预处理焊盘与线头**
   - 半孔焊盘用 90%+ 异丙醇擦净；氧化发暗可 600–800 目轻擦一下，别磨穿镀层。
   - 焊盘和线头各上**薄薄一层锡**（线头的锡不要流进绝缘层），焊盘上锡后保持平坦，有锡球用吸锡带吸掉。
   - 每个焊点加一点助焊剂（松香/免清洗笔）。**助焊剂不是可选的**：它让焊点 2–5 秒内成形，干烙铁硬顶只会烫掉焊盘。

3. **逐个焊（4 个焊点）**
   - 温控烙铁设 **有铅 315–340 ℃ / 无铅 340–370 ℃**，0.8–1.2 mm 凿形头，头保持干净挂锡。
   - 线头贴在半孔上，从上方同时加热线和焊盘，**2–5 秒**看到锡流成光滑凹面即移开烙铁；**移开后保持不动 2 秒**到凝固，晃动＝冷焊（颗粒状、发灰、一碰就裂）。
   - 顺序建议：**GND → VIN → SCL → SDA**（先固定地，减少静电/误碰风险）。
   - 连锡（桥）处理：加助焊剂 + 吸锡带吸走多余锡，**不要再加锡硬盖**。
   - 焊好后 90% 异丙醇清掉残留助焊剂，尤其别让它流到光学窗口/保护盖上。

4. **应力释放（半孔板最容易被忽略的一步）**
   - **不要让焊点承力**。4 根线离焊盘一段距离后留一小段 service loop，用扎带/热缩管/胶带把线束**固定到结构件或 HAT 板上**，不是固定在焊点上。
   - 线要走短、避开活动关节和头壳边缘；装头壳时别夹到线。
   - 焊完不要反复弯线；半孔镀层很薄，弯几次就会从盘上撕下来。

5. **焊后检查（先目视再电测）**
   - ✅ 合格焊点：光滑凹面、锡「羽毛状」铺到焊盘边缘和线股上、焊盘边缘仍可见、无裂纹/空鼓/锡球/连锡/翘盘。
   - ❌ 不合格：锡球堆在未润湿的灰盘上、颗粒状发灰、线在锡里能晃动、焊盘翘起 ⇒ **拆掉重焊**，不要凑合。
   - 万用表通断档**逐根复测** 4 条通路；再测 **VIN 与 GND 之间不短路**、**SDA 与 SCL 之间不短路**（短路必须重焊，上电会烧板）。

6. **上架**
   - JST-SH 4P 母头插 **HAT 最左 J5**（标记 `102/3` 的那个），不是旁边 J6–J8，也不是下面 J13/J14 大端子。
   - 母头要插到底、卡扣到位；不要反插（反插等于把 3V3 接到 GND）。
   - 模块固定在头部 ToF 孔位，光学面朝外、无遮挡；进头壳前再拍一张接线照片留档。

---

## 5. 上电验证（这一步才是 PASS 判据）

> 🔴 板上**没有** `i2cdetect`/`i2cget`/smbus 库；用 Python `fcntl.ioctl` 扫。**ioctl 码必须是 `0x0707`**（`/usr/include/linux/i2c-dev.h` L35），网上常见的 x86 `0x4807` 在 aarch64 上会让所有地址返回 `errno=25 ENOTTY`，误判成「全总线无设备」。`sudo -S` 口令 stdin 输入，不进 argv/文件/日志。

工具已归档：`.workbuddy/scripts/microduck-tof-wire/`（**不 git add**）：
- `md_i2c_scan_board.py` + `md_i2c_scan_runner.py`：早期全总线扫描（原工作副本在 `E:/tmp/`）
- `J5_ToF_marked.png`：实物标注图，圈出 HAT 最左 J5 座与飞线走向，但刻意**没标 1–4 孔序**（孔位左右未从电路图确认），用万用表认 pin1
- **`md_tof_verify.py` + `md_tof_verify_board.py` + `md_tof_judge.py` + `selftest_all.sh`：焊后验证四件套**（本次新增）

焊后一键验证（口令 stdin、支持 `MD_HOST` 覆盖 IP，正对照缺 `0x18`/`0x6A` 判 PRECONDITION_FAIL）：

```bash
PY="microduck-software/.venv-mjlab/Scripts/python.exe"
S=".workbuddy/scripts/microduck-tof-wire"
PY="$PY" bash "$S/selftest_all.sh"                                  # 先离线自检：判据14 + CLI 真跑 + 静态守卫
printf '<口令>\n' | MD_HOST=<ip> "$PY" "$S/md_tof_verify.py"        # 真机：扫描+日志+服务，输出 verdict JSON
```

自检曾抓到真 bug：`upper()` 把 `0x18` 变 `0X18` 致正对照恒缺；已修（只大写数字部分）。判据不会因缺证据假 PASS：无日志/无服务状态/未量电压一律 `UNVERIFIED`，缺 `0x52` 为 `FAIL`，正对照缺失为 `PRECONDITION_FAIL`。

| 步骤 | 期望 | 失败含义 |
|---|---|---|
| 1. 扫 `/dev/i2c-3`（I²C3=J5） | `0x18`、`0x6A` 应答（**正对照：总线是通的**） | 连板载设备都扫不到 ⇒ 扫描方法/权限错，先修工具，别怪 ToF |
| 2. 扫 `0x52` | **出现 `0x52`** = ToF 被识别 | 仍无 `0x52` ⇒ 见 §6 排查 |
| 3. `journalctl -u tofd` | 不再有 `nothing answered at 0x52 on /dev/i2c-3` | 仍刷该日志 ⇒ tofd 没拿到传感器 |
| 4. `systemctl status tofd` | `active (running)` | 反复重启 ⇒ 裸板时是已知预期，但接了 ToF 后不该持续崩 |

**地址口径**：`0x52` 是 ST ULD / 本项目 `tofd` 使用的 8-bit unshifted 写地址；换算成 7-bit 是 `0x29`（`0x52 >> 1`）。**本项目 tofd 只问 `0x52`，不问 `0x29`**——所以「扫到 0x29 但扫不到 0x52」不等于通过。Adafruit 版默认 7-bit 0x29，是另一派模块，别混。

---

## 6. 扫不到 `0x52` 的排查顺序（按前置条件查，别乱改）

1. **确认模块真的接上了**：物理动作词先确认对象——11-29 的「板子插上了」指的是别的板，ToF 当时根本没接，白扫了一轮。
2. **确认插的是 J5**：最左、丝印 `102/3`、米白 4P 座；不是 J6–J8（J6 默认接 HAT EEPROM 识别脚，不是 I²C4）。
3. **万用表逐根核对** 4 条线通断 + VIN/GND 与 SDA/SCL 之间不短路（短路立刻断电）。
4. **量 VIN 对 GND 电压**：应在 3–5 V 区间。J5 只给 **3.3 V**。
5. **供电裁决（2026-12-01 一手查证，替代旧「必须 5 V」说法）**：
   - 同款 6 半孔 generic V2：RCDrone 与 Sigma Nord 两家一手原文均写 **VIN 3–5 VDC** ⇒ **3.3 V 在标称范围内，不是必须 5 V**。
   - 🔴 **撤销旧记录**：「Arduino 论坛说必须 5 V」是张冠李戴——原帖 `forum.arduino.cc/t/curious-about-circuit-operating-voltages/1378291/9` 讲的是 MAX485/通用电平，通篇没有 VL53L5CX，更没有「必须 5 V」，不采信。
   - **先 3.3 V**（J5 pin2）：既在标称内，I²C 也与 HAT 的 3.3 V 天然匹配。带 LDO 的板（如 Pololu 3417）I²C 高电平**跟随 VIN**，给 5 V 会把 I²C 抬到 5 V 伤 HAT。
   - 3.3 V 扫不到时：先量 VIN 实测电压（确认 LDO 没掉出 2.8 V），再考虑外部 **5 V 给 VIN**（**必须共地**，并先量 SDA/SCL 空闲高电平 ≤3.6 V；若跟随 VIN 到 5 V 则不能直接接 HAT）。
   - 🔴 **不要把 5 V 灌进 J5 pin2**（那是 3V3 网络）；ModuleMore 同款板原文也提醒 "Verify the board supply specification before connecting."
   - 完整裁决表见 `docs/active/microduck-ToF焊接操作清单-2026-12-01.md` §0。此条实测前仍标 `UNVERIFIED`。
6. **确认模块型号**：必须是 VL53L5CX V2（6 半孔、0x52），不是 VL53L7CX / VL53L8CX / L0X / Adafruit 0x29 版（固件只认 L5CX/L8CX 派）。
7. **换观测面**：`tofd` 日志 + I²C 扫描 + 万用表电压，三路独立证据；只看一个「没反应」不能下结论。

---

## 7. 边界与状态

> ✅ **2026-12-03 更新：已实物焊线并验证通过**。按 §9 逐根接法（绿GND/黄VIN/红SCL/黑SDA）焊接后，触点测试 `FULL_PASS`（8/8 轮，VIN=3V3、VL53L5CX 认出、真实 8×8 深度帧）——见 `microduck-ToF触点测试正式通过-FULL_PASS-2026-12-03.md`。下面 12-01 原始边界保留作历史记录，但"未实物执行"已被推翻。

- ~~**本说明焊线步骤未在实物执行**：截止 2026-12-01 为 `UNVERIFIED`；板子离线（`.50.216`/`.0.11`/mDNS 全不通），上电验证项也做不了。~~（已被 2026-12-03 实跑推翻）
- **3.3 V vs 5 V 供电**、`INT`/`LPn` 是否需要接、`0x52` 是否真能扫到，均 `UNVERIFIED`；不要因为写了文档就当通过。
- 真机出 ToF 深度帧还需 **mediad WebRTC datachannel** 订阅 `tof.stream`（`btd` 明确拒绝该流），属整机联调范畴，与焊线是否成功是两件事。
- 焊线完成 ≠ 整机落地：`live_hardware_accessed=false`、`ship_verdict=NOT_SHIPPABLE` 不变。
- 改判规则：焊后**先落证据**（接线照片 + 万用表读数 + I²C 扫描 stdout + tofd 日志）再标状态；`COLLECTED` 不是 `PASS`。

---

## 8. 一手来源

- 项目一手：`.workbuddy/memory/2026-11-29.md`（D1 版 KiCad 网络表逐 pad 追 net、J5=GND/3V3/SDA/SCL、用户模块照片 6 半孔 `VIN/GND/SCL/SDA/INT/LPn`、万用表认 pin1、线色陷阱、i2c ioctl 0x0707 坑、供电疑点）
- 项目一手：`docs/active/microduck-选型与打印位决策-官方HAT一手-2026-11-10.md`（J5–J8 = JST-SH 1x04）、`docs/active/microduck-整机从零组装与调试完整教程-2026-12-01.md` §4.2
- 模块一手：RCDrone 商品页（VIN/GND/SCL/SDA/INT/LPn、3–5 V、24.1×10 mm）、Sigma Nord 规格页（同引脚名、LPn 低有效、3–5 VDC）、ModuleMore SKU-03064（6-pin、板面丝印）、ST VL53L5CX 手册（默认地址 0x52）、SparkFun Qwiic ToF Imager 原理图/接线指南（INT 开漏 47k 上拉、LPn 47k 上拉可悬空、2.2k I²C 上拉）、Adafruit VL53L5CX Pinouts（保护膜、LPn 拉高启用）
- 焊接工艺一手：PCBAndAssembly 半孔焊接指南（370 ℃、小凿形头、每点助焊剂、五步法、连锡用吸锡带）、线对板焊接指南（剥皮 3–5 mm、预上锡、2–5 秒成形、凝固前不动、应力释放、禁酸性助焊剂）

---

## 9. 逐根重接顺序（2026-12-03 10:36，用户现场确认映射）

**颜色→模块焊盘→J5 pin 映射（唯一正确，用户确认 + J5 一手 pin 定义互证）**：

| 颜色 | 模块焊盘 | J5 pin（网络） |
|---|---|---|
| 黄 | VIN | pin2 (3V3) |
| 绿 | GND | pin1 (GND) |
| 红 | SCL | pin4 (SCL) |
| 黑 | SDA | pin3 (SDA) |

**关键**：这根线在 J5 插头端物理顺序是绿/黄/黑/红 = pin1/2/3/4，与 J5 的 GND/3V3/SDA/SCL **逐项吻合** ⇒ **插头直插 J5，端子顺序不要动**；逐根焊接/确认的是**模块端 4 个半孔**。上一轮「按颜色直觉直插会拉死」的根因就是误把黑线当 GND 插到 pin3(SDA)，把 SDA 拉到地。

**逐根顺序（先电源/地、再时钟、最后数据）**：

1. **绿 → 模块 GND**（J5 pin1）—— 先接地，最安全
2. **黄 → 模块 VIN**（J5 pin2, 3V3）—— 上电
3. **红 → 模块 SCL**（J5 pin4）—— 时钟
4. **黑 → 模块 SDA**（J5 pin3）—— 数据线最后接（拉死总线的元凶就是 SDA/GND 错位，放最后便于锁定）

**每接一根后跑一次 `sudo i2cdetect -y 3` 验证**：
- 正常：总线保持只有 `0x18`(UU) + `0x6a`，第 4 根接完后 `0x52` 出现
- 异常：任一步出现 `0x08`~`0x6f` 全 ACK 或 `i2cdump 0x6a` 全 0 ⇒ **立刻停、拔掉刚接那根**，说明该根错位或锡桥短路；软件层拉死拔掉即恢复，不烧板（已由 10:09 拔线闭环坐实）
- 全部接好后跑 `md_tof_touch.py`，目标 verdict=`FULL_PASS` 或 `SENSOR_OK_NO_TARGET`
