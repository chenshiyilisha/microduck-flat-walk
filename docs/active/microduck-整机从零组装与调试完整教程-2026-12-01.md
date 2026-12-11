# MicroDuck 飞特版整机：从零件到站立/迈步的完整操作教程（2026-12-01）

> **适用范围**：本项目这台复刻机——15 颗 HD-1910-C001（官方 ID 集合 `{10–14,20–24,30–34}` + IMU200）、Radxa Zero 3W + RPI Robot HAT **D1 版**、fanhao `imu_to_dxl` 总线 IMU、2S NP-F550、IMX219 摄像头、VL53L5CX 雷达。
> **这不是「已可交付产品」的说明书**：站立/走路本体、真机校零、BLE/配网等仍未验证；下文所有 `UNVERIFIED` 项必须原样保留，不得因为教程写完就当通过。
> **当前状态**：`live_hardware_accessed=false`、`ship_verdict=NOT_SHIPPABLE`。主程序已切到 fanhao control.48，系统 healthy（50 Hz、0 missed、IMU ready）；但板子自 2026-12-01 起离线，站立/迈步没有执行过。上次记录电池 6.85 V / 15%，接近 6.6 V 关断阈值。

---

## 0. 先读：路线图、铁律、术语

### 0.1 路线图（按顺序做，不跳关）

| 阶段 | 你要拿到的产物 | 通过线 | 本文 |
|---|---|---|---|
| 1 物料与打印 | 零件齐全、打印件颜色/材料正确 | 33 个唯一网格 / 43 个打印实例，单位 mm | §1 |
| 2 舵机台架 | 15 个唯一 ID， EEPROM 持久 | 官方 ID 集合齐、旧 ID 负对照无应答 | §2 |
| 3 主板 | 能 SSH 上板、确认是目标板 | SSH 指纹锚匹配、端口负对照 | §3 |
| 4 装配 | 机械装好、接线正确 | 每装一个活动关节手转测试一次 | §4 |
| 5 总线只读 | 应答 ID 集合 = 实际上线集合 | 负对照 ID99 无应答 | §5 |
| 6 关节调试 | 头颈/双腿能慢速动、记录复位 raw | 手转顺滑 + 通电到位 + 无堵转电流 | §6 |
| 7 主程序 | 认 IMU、系统 healthy | `robotctl health` healthy、50 Hz 0 missed | §7 |
| 8 站立/迈步 | 站住 ≥30 s、低速迈步 | strict 倾角 ≤3°、无 fallen/picked_up | §8 |
| 9 校零/工具 | IMU 安装偏差可复算、工具自检全绿 | 负对照偏差同步变化 | §9/§10 |

### 0.2 铁律（违反过，必须守）

1. `UNVERIFIED != PASS`、`COLLECTED != PASS`；扫描到/下载到/编译过 ≠ 整机落地。
2. 遇到问题**先找现成方案/一手资料**；自己推的部分必须明写「这是推的」。
3. 「没反应/搜不到」先机械确认最前置前提（卡里有没有镜像、线接哪里、目标是不是这块板），再谈端口/重启/参数。
4. 判据必须**独立于被测值**且有负对照（改坏必红）；别用恒真兜底（`or "xxx" not in text`）。
5. 读数与算术矛盾 ⇒ 错的是读数；位移/坐标/单位量用两条独立算法互算。
6. 口令、PSK 只在进程内存里用一次即删：**不进 argv、不写文件/日志/文档/git**。
7. 唯一「官方」= **Pollen Robotics 原厂**（`pollen-robotics/microduck`）。fanhao fork、kissqy 仓、社区板一律带机构名/版本号，不叫官方。
8. 上扭矩前必须先摆姿势、确认 goal=当前位置；否则旧 goal 会让关节全速猛冲（已发生过欠压重启 4 次）。

### 0.3 本文命令约定

- `PY` = `microduck-software/.venv-mjlab/Scripts/python.exe`（pyserial/paramiko/mujoco 都在里面；系统 Python 没有）。
- 板上默认用户 `radxa`；sudo 口令 stdin 输入，**任何示例都不含真实口令**。
- 板 IP 会变（历史 `192.168.50.216`、`192.168.0.11`），所有脚本用 `MD_HOST=<ip>` 覆盖默认值。
- 命令里 `<...>` 是占位符，执行前现场 `--help` 核实；不凭记忆写死 CLI 参数。

---

## 1. 物料与打印

### 1.1 硬件清单（本项目实际配置）

| 类别 | 型号/数量 | 关键点 |
|---|---|---|
| 舵机 | HD-1910-C001 ×15 | 官方 ID 集合；ID200 预留给 IMU 板；线序 **1=Signal / 2=Vcc / 3=GND**（与 XL330 相反） |
| 主控 | Radxa Zero 3W（1 GB，无 eMMC） | microSD 是唯一启动介质；空卡板子什么都不跑 |
| HAT | RPI Robot HAT **D1 版** | J13/J14 接舵机总线（pin1=GND / pin2=+BATT / pin3=DATA）；J5=I2C3；J1=喇叭；J2/J9=麦克风 |
| IMU | fanhao `imu_to_dxl`（总线 ID200，型号 `0x4D44` / "DM"） | `@56` 返回 15 字节活姿态；**不要刷成 kissqy FT6**（与主程序错配，见 §7） |
| 电池 | NP-F550，2S 7.4 V 标称、满 8.4 V、关断 6.6 V | 站立是瞬时大电流；推荐 8.0 V、限流最大、线短粗（≥0.75 mm²） |
| 摄像头 | IMX219（CSI） | 识别方法见 §10.2；黑屏先查光学（保护膜/遮挡），不是排线 |
| 雷达 | VL53L5CX V2（6 半孔焊盘，I²C 0x52） | 插 HAT **最左 J5**；不是 Qwiic 4P 座，需 JST-SH 4P 转散线缆飞线 |
| 其他 | URT-2 调试板、螺丝 M2/M2.5、乐泰 243、香蕉插头 | 见装配说明书 BOM |

采购坑：没有整机时**别只买板**；复刻件与 B 代（1–15 号 ID）不是同一整机体系，不要混买。

### 1.2 3D 打印

完整表格见 `docs/active/microduck-3D打印-零件颜色材料清单-2026-11-23.md`，要点：

- 配色定稿：**暖白（结构/壳）+ 橙（嘴/眼圈/脚/轮）**；工程按用户要求不再保留可选列。
- 材料：软下巴、软嘴顶部、合体轮胎用 **TPU**；其余 PLA Basic。切片前手动确认材料槽，3mf 工程里原本两槽都是 PLA。
- 尺寸单位为 **mm**：33 个唯一网格、43 个打印实例；最大单件约 91.8 × 122.7 × 46.3 mm。整机长宽高**没有一手值**（旧「91.8×122.7×83.5」是把不同零件各轴最大值拼的并集，已作废）。
- 参数参考：Bambu P2S / 0.4 喷嘴 / 层高 0.2 mm / 喷嘴 220 ℃ / 热床 55 ℃ / 纹理 PEI。耗材克重字段工程里没有，别报估算数字。

---

## 2. 舵机台架：验收、ID 分配、模式裁决

### 2.1 ID 体系与参考关节名

整机只用 Pollen 原厂生态的 ID 集合（官方 `JOINT_IDS` 顺序为 `[20..24,30..34,10..14]`）：

| ID | 10 | 11 | 12 | 13 | 14 | 20 | 21 | 22 | 23 | 24 | 30 | 31 | 32 | 33 | 34 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 参考关节 | 右髋 yaw | 右髋 roll | 右髋 pitch | 右膝 | 右踝 | 左髋 yaw | 左髋 roll | 左髋 pitch | 左膝 | 左踝 | 颈俯仰 | 头俯仰 | 头 yaw | 头 roll | 嘴 |

**这是参考表，不是实测映射**。台架只贴「ID:xx」标签；真实关节名必须装机后 `identify_joints.py` 逐关节扳一遍定死（本项目未决项，三份佐证一致仍须实测）。

`robotctl joints[]` 的数组顺序另有一套：左腿优先，索引 `0–4` = 左髋 yaw/roll/pitch/膝/踝，`5–9` = 颈俯仰/头俯仰/头 yaw/头 roll/嘴，`10–14` = 右腿；不要和 ID 顺序混用。

### 2.2 烧 ID 前，每颗必过的只读闸门

1. **一次只接一颗**（两颗出厂 ID=1 接一起会撞车）。
2. **先插 USB，再给舵机上电**；反了总线被压到 ≈2.1 V，一颗都不应答。
3. 别在满电 8.4 V 做堵转；台架用 USB 5 V 档。
4. 扫当前 ID（**别假设是 1**，可能已有预烧件）→ `probe_ids.py` 认 ID/供电 → `hd1910_snapshot.py` 存出厂快照 → `probe_sync_read.py` 判 0x8A → `hd1910_ident.py deadzone` 取齿隙 → 外观/线序拍照。

### 2.3 逐颗写入（工作目录 `microduck-software/`）

```bash
PY=.venv-mjlab/Scripts/python.exe
PROBE=tools/hd1910/servo_probe

$PY $PROBE/probe_ids.py --port COM3 --baud 1000000 --ids 1-40
$PY $PROBE/hd1910_ident.py set-id --port COM3 --baud 1000000 --id <当前> --new-id <目标>
$PY $PROBE/hd1910_ident.py mode   --port COM3 --baud 1000000 --id <目标> --mode 0
# 断电重上电后回读
$PY $PROBE/hd1910_ident.py telem --port COM3 --baud 1000000 --id <目标> --seconds 2
```

- **顺序不能反**：`set-id` 的 docstring 明写切 mode 会从 EEPROM 重载冲掉刚写的 ID ⇒ 先写 ID、断电固化、再改 mode。
- 持久化判据：**断电重上后新 ID 仍在 + 旧 ID=1 负对照 `found IDs: []`**。回读 PASS ≠ 持久 PASS。
- EPROM 只改 **ID** 和 **运行模式 0**；过流/过压保护台架保持关、装机前统一开；波特率保持索引 0 = 1 Mbps（Feetech `0=1M`，别套 Dynamixel `3=1M`）；中位装机时再校。别套网上通用 SCS 内存表，HD-1910 是 HLS/STS 布局。
- 模式 4→0 曾因抄错线差点引发 14 颗返工。上板 `strings robotd` 一手裁决：板载是 v167/fanhao lineage，`open()` **不校验 servo mode** ⇒ 14 颗 mode 0 不返工，保持现状。ID=10 那颗的 mode 来源未明，装机时用 `check_registers` 统一复核。

---

## 3. 主板、烧卡、SSH

### 3.1 上电前的机械确认

1. 卡里有没有镜像？空白卡（只有 `System Volume Information`）= 无启动介质，所有「启动后」判据暂不适用。
2. 认卡路线，热点名/端口/密码三套口径不能混：A Armbian 底包卡**不发热点**；B kissqy R1 `Microduck-kissqy` / `12345678` / `8088`；C 20261027 `Microduck-xxxx` / `microduck` / `8000`。
3. 供电只插 **USB 2.0 / OTG** 那个 Type-C，不插 3.0 HOST；认 OTG 字样不认数字编号。
4. 绿灯常亮只代表 5 V 供电，**不是启动成功**；正式判活要串口看到 `U-Boot → 内核 → login`，或 SSH/mDNS/DHCP 等用户态证据。
5. 写盘是破坏性操作：先核对目标盘 `Removable / USB / IsBoot=False`，写后立即独立校验（9 采样点 + 可选全量 SHA），校验过就立刻拔卡，别点 Windows 的「格式化/修复」。本项目实际踩过 Windows 改写 GPT 头 12 字节的坑。

### 3.2 SSH 与「这是不是目标板」

```bash
# 指纹锚（ssh-keygen 标准口径）
SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s
```

- 每次上板先核指纹。paramiko 的 `get_fingerprint()` 是 22 字符短格式，与 ssh-keygen 口径不同，别据此判「不匹配」；用 `base64(sha256(rk.asbytes()))` 才是同口径。
- 口令只从 stdin 读入（例如 `MD_SSH_PASS` 环境变量单条命令读入即 `pop`），**不写文件、不进 argv/日志**。板子只认口令，两把现成私钥都 AUTH_FAIL。
- 端口探测带负对照：`22 OPEN` 同时 `9999 CLOSED` 才算有效；`ping microduck.local` 通也是用户态证据。
- 普通 `netsh wlan show networks` **只读缓存**，不能用来判热点有没有消失；要用 `WlanScan` 主动扫描或手机作第二观测者。镜像在已配网成功后按设计不开 AP ⇒ AP 消失 ≠ 板子坏。

### 3.3 板载工具链实况

板 `/usr/bin/python3` 3.13.5 **没有 pyserial**，termios 有 `B1000000` 但没有 `cfsetispeed/cfsetospeed` ⇒ 板上扫总线用现成 `stty` 设波特率，Python 只做 `os.read/write` + `select`：

```bash
stty -F /dev/ttyS2 1000000 raw -echo min 0 time 1
```

协议帧/寄存器/解码逐字照搬 `hd1910_readonly.py`，本项目做过差分测试（frame 200/200、signed_mag 206/206、query+ID 错负对照全过）。`robotctl health` 的 `rc=5` 是 degraded 的非零退出码，**JSON 完整 ≠ CLI 失败**。

---

## 4. 机械装配与接线

### 4.1 装配顺序（按装配说明书 + 飞特版 CAD README）

1. **躯干基准**（电源支架 / PCB 锁扣 / 电机支架 / 左右壳）→
2. **左腿**：髋 → 髋 Roll → 大腿 → 小腿 → 踝脚 →
3. **颈头**：颈根 → 颈俯仰 → 头 Yaw/Roll → 头部总成 →
4. **右腿镜像**。
5. **电气**：HAT、电池、IMU、摄像头、ToF、喇叭。

通用铁律：舵机先通电归中再锁螺丝；螺丝对角分步预紧；左右镜像件勿反；每装一个活动关节手转测一次；严禁压线夹线；首次上电前查极性与绝缘。

### 4.2 接线口径（D1 版 HAT）

| 接口 | 接什么 | 脚序/注意 |
|---|---|---|
| J13/J14 | 15 颗舵机总线 + 电源 | pin1=GND、pin2=+BATT、pin3=DATA；红=BATT/黑=GND/黄绿=DATA |
| J5（最左 4P 米白座，丝印 `102/3`） | VL53L5CX 雷达 | pin1=GND / pin2=3V3 / pin3=SDA / pin4=SCL；I²C3。6 半孔模块要飞线，INT/LPn 悬空；线色各家不统一，**用万用表认 pin1**，GND 接错烧板 |
| J6 | 不是 I²C4 | 默认接 HAT EEPROM 识别脚；要改成 I²C4 需拆 R18/R19、短接 R16/R17 |
| J1（`Speak.` 旁最左绿色端子） | 喇叭 | BTL 输出不分极性，红黑任接 |
| J2/J9（`Mics.`） | 麦克风 | 别和 J1 混 |
| 舵机线 | 1=Signal / 2=Vcc / 3=GND | 与 XL330 相反；J13/J14 的 1/2/3 定义又不同，别套用 |

IMU 是总线 ID200，**不占 I²C 座**；HAT 板载还有 0x6A（LSM6DSV16X）和 0x18（aic3104）在 I²C3 上，扫到它们属正常。

### 4.3 装机后必须补的一件事

跑 `identify_joints.py` 逐关节扳一遍，把真实 `joint_ids` 回填台账；参考站姿目标角（OpenMD `home_deg`，**不是机械零位**）：

| ID | 20 | 21 | 22 | 23 | 24 | 30 | 31 | 32 | 33 | 34 | 10 | 11 | 12 | 13 | 14 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 目标 ° | 0 | −5 | −26.2 | 0 | 26 | 20 | 20 | 0 | 0 | 0 | 0 | 5 | 26.2 | 0 | −26 |

---

## 5. 首次上电与总线只读验收

1. **先停 robotd**（它独占 `/dev/ttyS2`）：
   ```bash
   sudo systemctl stop robotd
   python3 tools/hd1910/servo_probe/hd1910_readonly.py --port /dev/ttyS2 --baud 1000000
   ```
   含 IMU 时 `--ids 10-14,20-24,30-34,200`；脚本结束前恢复 `sudo systemctl start robotd`。
2. **判据**：应答 ID 集合 = 实际接上去的集合；电压 ≥4.8 V（USB 台架档 4.3–4.5 V 仅作量级参考）；温度接近室温；电流无堵转。**负对照**：探一个不存在的 ID（如 99）应无应答。
3. 位置 `pos` 有符号口径（`signed_mag`），不是 `u16`；未校零时**只认「扳哪个关节、哪个 ID 的 pos 跟着变」**，不认绝对值。两个读数口径混用曾导致批量测试全假 STALL。
4. 本项目实测演进：
   - 11-28 上半部分装好：**9/15 应答** = 双腿 yaw/roll（10/11/20/21）+ 颈头嘴（30–34），正是不应答的 12/13/14/22/23/24（腿 pitch/膝/踝未装）；负对照 ID99 0/1。
   - 11-30 后续：**15/15 全在线**，ID14/24 右/左踝微动测试正常。
5. **15/15 全应答仍未做**（那是在线节点数，不等于整机落地）；全总线验收目标：`{10–14,20–24,30–34}` 15 个全应答、无超时、无重复；负对照 ID253 无应答。

---

## 6. 关节调试（慢速、白名单、先只读）

### 6.1 记录复位点

```bash
python3 tools/hd1910/servo_probe/hd1910_readonly.py --port /dev/ttyS2 --baud 1000000 --watch 20
```

手扳关节，只有对应 ID 的 `pos` 跟着变才算映射正确。复位 raw 只作动作往返基准，**不是 home_deg**。

### 6.2 慢速动作参数与判据

复用 `hd1910_ident.py` 的 `Bus/_arm/_disarm/move_and_settle/telemetry`，不要自己拼驱动：

- `reg46` 速度 **80 步/s**（≈7°/s，默认 300 的 1/4）、`reg41` 加速度 **3**（默认 10）、`reg48` 扭矩 **500**（原厂默认 50%）。
- 试探 ±25 步（≈2.2°）、往返 ±40 步（≈3.5°），每次回复位点；收尾 `_disarm`（goal=当前位置）+ 恢复寄存器原值。
- **到位判据不能只看终点**：中途 STALL 却因回位接近起点报 OK 是假绿。每一段都要看 `moved` 量级、电流、load、MOVING；`POS_TOL` 太松（8）会把运动中途当到位，收紧到 3。遇阻立刻 ABORT 后续段并卸力，别让电流累积顶死（曾冲到 −1170 mA）。
- `reg66`(MOVING) 会提前归零：`halt=SETTLED` 但位置没到位是常见假信号 ⇒ 位置 + 电流双判据。
- `reg9/reg11` 读回 0/4095 是默认全量程，不是真实机械限位。

### 6.3 头颈实测结论（重点坑）

| ID | 关节 | 结论 |
|---|---|---|
| 32 | 头 yaw | 正常，双向到位、电流正常 |
| 33 | 头 roll | 正常，双向到位、电流正常 |
| 30 | 颈俯仰 | 收缩姿势下单向受阻；换到正常姿势后好转 |
| 31 | 头俯仰 | **不是机械卡死**：手转全程顺滑；中心行程抬头 356 步/31.3° 全 SETTLED。抬头方向在某姿态区间有持续阻力、随起点漂移，加大扭矩 500→650 位移几乎不变。🔴 **阻力来源未定**（曾归因「头部太重」，已因电流反推方法失效撤回，详见归因订正文档） |
| 34 | 嘴 | 从最大张开位分段推进可完整合拢（3402→3779，约 33°）；此前「卡住」是起点已在端点 + 判据误判 |

🔴 **复位口径纠正**：`902(raw, 79°)` 是头立在**中间**的位置；`1922` 是**后仰端**。早先把 1922 当复位点，导致多轮失败。中间位抬头能走，但卡点随姿势漂移（865–923 之间），手托住头后抬头改善。

🔴 **归因订正（2026-12-01，原「头部太重/重力坐实」撤回）**：设计基线头部重力矩峰值仅 0.94 kgf·cm，占舵机额定 3.7 kgf·cm 的 25%、堵转 15 kgf·cm 的 6%，**设计余量充足**。此前用 `τ=I×Kt` 把位置环工作电流当力矩电流，反推出等效质量 3.1 kg / 力臂 143 mm（物理不可能，头部实物 <300 g）——该换算方法失效，结论作废。且「手托顺滑」同时改变了侧向受力/预紧/起始角度，不是重力说的唯一解。真实结论：**抬头方向存在来源未定的持续阻力**（线缆张力/轴承预紧/jaw 闭链自接触候选）。下一步先做线缆逐根断开对照与螺钉松动对照，再物理称重（设计基线 243 g / 力臂 38.6 mm）。详见 `microduck-舵机31抬头归因订正-数据没错推理错了-2026-12-01.md`。别再单纯加扭矩或通电顶。

### 6.4 双腿扫描

ID14 右踝、ID24 左踝微动全 SETTLED、电流 188–390 mA、回位误差 2 步，正常。架空/侧躺姿势下双腿全行程扫描时，14 号踝达到 ±72–80°；多关节「0 步 FALSE_EQ」多半是起点就在机械限位/姿势端点（电流未顶护栏、回位正常），**不是故障**。要拿对称全行程，先把每条腿摆到行程中点再扫。

---

## 7. IMU 与主程序切换（fanhao control.48）

### 7.1 根因

- 板上 IMU：fanhao `imu_to_dxl`，ID200，`@0 = 01 01 00 44 4d c8 00 00`（"DM"，非 FT6 的 `06`），`@56` 15 字节活姿态 —— IMU 是活的。
- 原主程序：kissqy 官方 **control.43**（`1fa8438`），startup_gate 硬要求 ID200 是 FT6 身份，否则 `ID 200 requires FT6 firmware`，attempt 一直累加。
- 正解：换回 fanhao **control.48**（`replica-imu-verify-control.48`），`[bus] imu_protocol="auto"` 自动识别 FT6 和兼容 `imu_to_dxl` 的 Feetech 56/15 数据块。**不是给 IMU 刷 FT6**（方向错配，且无 ST-LINK 刷不了）。

### 7.2 切换步骤（只改一处）

1. **最小试探（只读）**：临时目录 + 最小配置 `[bus] port=/dev/ttyS2, protocol=feetech, imu_protocol=auto` + `--read-only` + 独立 socket；实测 750 cycles / 750 success / `imu_faults=0` / 50 Hz，无 FT6 报错。试探完 `try/finally` 恢复原 robotd。
2. **兼容验证**：fanhao robotd `--fake` 用现有 `/etc/robot/feetech-ft5/robotd.toml` 四步全 PASS，能加载现有 self-trained `Mjlab-VelStand-Rough-Backlash-MicroDuck` + 6 个 ONNX ⇒ **不用换配置/模型/标定，只换二进制**。
3. **备份**：`/var/lib/robot/feetech-ft5/r5/backup-before-fanhao-switch-20261130-2240/`（drop-in、标定、release_identity、`systemctl-cat-before.txt`）。
4. **部署**：`/opt/robot/fanhao/robotd`（755 root），SHA256 `e5ff7fb429fd0dfb762eb4da1bcc5a26b48b6d2dfdae4bb4904213e37e022ed0`，7,275,792 B。SFTP 用 radxa 写不进 root 目录 ⇒ 板上 `/tmp` 已有同 hash 文件，`sudo cp` 部署。
5. **唯一改动**：drop-in `/etc/systemd/system/robotd.service.d/zzzz-r17-0151.conf` 的 ExecStart 二进制路径 `/opt/robot/feetech-ft5-r5/robotd` → `/opt/robot/fanhao/robotd`；改后校验 ExecStart 有效行数 = 1（避免 sed 静默写坏）。
6. `systemctl daemon-reload && systemctl restart robotd`，看新 PID 的 step1–4 全 success + `robotctl health`。
7. **验证必须按新 PID 过滤日志**（`grep 'robotd[<新PID>]'`）+ 以 `robotctl health` 为准。首轮用时间窗裸 grep 抓到旧 PID 残留 FT6 日志，误判后自动回滚——这是本项目最大的一次假红。
8. 20 s 复核：active、4068 ticks 0 missed、bus ok、imu ready、FT6 错误 0 次、`fuser -v /dev/ttyS2` 显示 robotd 独占、标定 md5 未变。

### 7.3 回滚

把备份的 `zzzz-r17-0151.conf` 复制回 drop-in + `daemon-reload` + `restart`，回到 kissqy control.43（**会重现 FT6 报错，属预期基线**）；`fuser -v /dev/ttyS2` 确认无残留进程。另一个降级是 `cd /opt/robot/feetech-ft5-r5 && sudo bash service.sh disable` 回 commissioning（只请求停扭矩 + 写 drop-in + restart，不动标定）。

### 7.4 恢复进程时的坑

`pkill -x fanhao_robotd_native` 杀不掉：Linux `comm` 限 15 字符被截成 `fanhao_robotd_n`。按 `/proc/<pid>/cmdline` 匹配整条命令行取 PID 再 `kill -9`。恢复判据必须加 `fuser -v /dev/ttyS2` + step2 日志，**不能只看 `systemctl is-active`**（active 也可能抢不到串口）。

---

## 8. 站立与迈步

> 当前板子离线、电池 15%，本节是**待执行作业流程**，不是已通过的记录。真机执行前先复习 §8.4。

### 8.1 三个硬前置（缺一不做）

1. **充电到安全电压**：站立瞬时大电流；上次记录 6.85 V / 15%，逼近 6.6 V 关断。预检要求 ≥7.2 V。
2. **摆成着地姿态**：直立、腿踩实平地、脚底平贴、手拿开；关节误差 ≤5°、机身倾斜 ≤10° 才允许策略接管；膝盖被压弯 5–9° 会被拒；脚底必须 TPU 防滑。
3. **IMU 固定牢、零点没被碰动**：装歪 8.5° 曾导致接管后 0.4 s 摔到 87°；摔过/碰过线/换过线后复查零点（偏差 >1–2° 重校，见 §9）。

### 8.2 命令语义（一手 `robotctl/src/main.rs` + cheatsheet）

| 命令 | 作用 | 区别 |
|---|---|---|
| `sudo robotctl robot init` | 上电、约 2 秒斜坡到 HOME 站姿 | **没有任何平衡**，只是摆姿势 |
| `sudo robotctl robot enable` | 把机器人交给策略接管 | **这才是「让它站稳」**；`--off` 收回、`--toggle` 翻转 |
| `sudo robotctl robot relax --yes` | 切断关节电源、卸力 | **会倒下**；不是急停 |
| `sudo robotctl policy load <slot> <source>` | 加载策略 | 槽位：walk/stand/sitstand/ground_pick/kick_left/kick_right/roulade；需 root |
| `robotctl policy list` | 列各槽位在跑什么 | commissioning/只读模式下会报 read-only |

板上版本可能与源码副本不同（部分副本没有 `robot enable`）：阶段 A 必须 `robotctl robot --help` / `robotctl policy --help` 复核命令存在，没有就停，不自造。

手柄：

| 操作 | 效果 |
|---|---|
| Start 按一下 | = `robot enable` |
| Start 按住 1.5 s | HOME 姿势、保持刚性、策略关闭（**受控退出首选**） |
| Select 松开时停在 2–4 s | = `robot.rest`：扭矩关闭 + 舵机重启 |
| Select 按住 4 s | = `robot.shutdown` 关机 |
| 松开摇杆 | 速度归零、机器人站住；**没有 stop 键**，靠 robotd deadman 停 |
| `robot.stop` | 是 IPC 方法，不是 robotctl 命令，BLE 路由也拒绝 ⇒ 不依赖 |

### 8.3 阶段 A/B/C 与一键执行器

脚本归档在 `.workbuddy/scripts/microduck-stand-walk/`（不 git add，硬件调试脚本不入库）：

```bash
PY="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
S="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-stand-walk"
cd "$S"
bash selftest_all.sh                 # 先跑离线自测：解析8 + 判据27 + 接线14 + 静态守卫，全含负对照
printf 'PASSWORD\n' | MD_HOST=<ip> "$PY" -u md_stand_walk.py A   # 只读预检
printf 'PASSWORD\n' | MD_HOST=<ip> "$PY" -u md_stand_walk.py B   # 站立：init→enable→30s 倾角/fallen 监测
printf 'PASSWORD\n' | MD_HOST=<ip> "$PY" -u md_stand_walk.py C   # 迈步：有人推摇杆，脚本只采 odom 跨度/fallen
```

- **阶段 A**（全绿才进 B）：ping + 指纹锚；`is-active` 且 ExecStart 指向 `/opt/robot/fanhao/robotd`、无 `--commissioning`/`--read-only`；`health` healthy + `imu ready` + 50 Hz 0 missed + 电压 ≥7.2 V；`fuser` 串口独占；`policy list` 正常；help 命令复核；近 2 min 日志无 FT6/frozen/startup_failures 累加。
- **阶段 B**：摆正、手扶但不托；`init` → 关节到位（误差 ≤5°、倾斜 ≤10°）→ `enable` → 观察 ≥30 s，倾角应在 ±3° 内小幅晃（一手校准后实测 −0.9°～+2.6°），不出现 60°–90° 后仰/前扑；`picked_up` 也算失败（人提着不算站稳）。超阈自动 `enable --off`。
- **阶段 C**：确认策略加载；**0.14 m/s 推 2.5–5 s**（一手首次迈步就是 0.14/0.21 m/s），稳了再 0.21。`robotctl` **没有下发速度的命令**，速度来自手柄摇杆，脚本不发明 `--velocity`。
- **位移判据**：里程计可能恒 0（项目已知），脚本标 `UNVERIFIED` 而不是 PASS/FAIL；用地上标记 + 拍视频量前进距离，或关节角/倾角间接判断换腿。

`judge_tilt` 是 strict 判据：`tilt_limit=3°`，`fall_limit=45°` **只触发急停，不是通过线**。旧代码 `max(3°,45°)` 会让 44° 也 PASS 并放行迈步，已修并加负对照。

### 8.4 急停与遇阻

- **没有 stop 键**：先松摇杆/让 intents 停止，deadman 自己停。
- 控制不住：Start 长按 1.5 s 受控退出；再不行 Select（人扶住防摔）。
- `relax --yes` 只在家扶着时用，机器人会倒。
- 任一关节堵转/异常电流/IMU 冻结：先 Start 受控退出，别继续写 goal 顶电流。

---

## 9. IMU 零点校准与 MJCF

工具在 `microduck-software/.upstream/replica/tools/radxa/onboard-analysis/`，本机解释器 `.venv-mjlab/Scripts/python.exe`（mujoco 3.7.0 + numpy 2.5.4）：

```bash
python3 capture_home.py [输出文件]      # 板上采 HOME：duck_rec.py 正在录、站 HOME、平地、手拿开、静止 ≥3s
python sim_home_tilt.py <MJCF> home-capture.json   # 电脑算「实测 − 应有」偏差
python imu_mount_fix.py <前倾°> <右倾°> [当前 w x y z]  # 算新四元数，写 hd1910-calibration.toml 的 imu_mounts 后卸力重启
```

- 本机校零用 MJCF：`microduck-software/.venv-mjlab/Lib/site-packages/mjlab_microduck/robot/microduck/scene_backlash.xml`。2026-12-01 已把第 2 行 include 从 `robot_groundcontact_backlash.xml` 改为 `robot_allcollisions_backlash.xml`，对齐 VelStand 训练模型；md5 `97117a3d…` → `8cc32bff…`，备份 `scene_backlash.xml.bak-before-allcollisions-20261201`（回滚：`cp -a 备份 scene_backlash.xml`）。
- **校零对 include 不敏感**：改前/改后输出逐字节一致（gravity 来自输入 JSON，不是碰撞模型）；负对照 gravity 改前倾 9.79° ⇒ 偏差同步 +9.79°。
- **碰撞仿真对 include 高度敏感**：碰撞 geom 11→70、接触对 2→4、接触力 0.0048→1.93 N（400×）。venv 的 allcollisions 是 45 KB 全碰撞版，与 playground 的 35 KB 同名旧版**不是一回事**（同名文件必须核 md5/大小/结构，按名字挑子集是自造权威）。
- `third_party/microduck_rl/` 是空 submodule，但校零工具不依赖它，不需要 init。
- 真实 `home-capture.json` 仍要等板子录；合成输入只验证工具链，不等于真机校零通过。

---

## 10. 可选：监控、摄像头、网页与离线自检

### 10.1 3D 姿态查看器

`microduck-software/tools/hd1910/live_viewer.py`：

```bash
python live_viewer.py --source robotctl --host <板IP>     # 真机流（WebRTC relay + 独立 health RPC）
ssh <板IP> 'robotctl monitor --json' | python live_viewer.py --source stdin
python live_viewer.py --demo --renderer headless         # 本机无板演示
python live_viewer.py --source mock-relay --renderer matplotlib  # 合成流验证全链路
```

显示关节 `j/tgt/err`、体坐标重力箭头、倾角、odom、IMU 健康；`monitor` 流**不带 health**，IMU 健康来自后台 `robotctl health --json`。关节数组顺序见 §2.1。首跑真机前建议先 `capture_live.py` + `verify_capture.py` 对真实字节做覆盖率对照。

### 10.2 摄像头与电量口径

- IMX219 识别：`media-ctl` 见 `m00_b_imx219 2-0010` 且 ENABLED，`/dev/video0–9` 在 ⇒ 排线接对。
- 黑屏做过决定性负对照：切 `test_pattern` 到白/红能正确出 YUV（Ymean 59.2/17.7，U/V 随色变），关 pattern 后无论曝光都是暗场 ⇒ 传感器→CSI→抓帧正常，**光没进镜头**（先查保护膜/遮挡/朝向）。`test_pattern=1` 是纯黑不是彩条，别误用；测试完恢复 `exposure159 / pattern0`。
- 官方 console 页面编译进 `mediad` 二进制，磁盘没有 html；中文页做法：拉页面源码本地汉化 + 加电池条 → 放板 `/home/radxa/duck_console_zh.html` → `setsid python3 -m http.server 8090 --directory /home/radxa ... </dev/null`（nohup+& 会被 paramiko session 杀掉）。页面 `SIGNALLING_URL=ws://${location.hostname}:8443`，所以**页面必须放板子上**，host 跟页面来源走；8080/二进制零改动。
- `robot.health` 当时**没有 battery 字段**，系统无 `/sys/class/power_supply`；电量用舵机总线电压估算（2S：满 8.4 V、关断 6.6 V），标「电压估算非固件真值」。

### 10.3 离线自测（不连板，每次真机前必跑）

```bash
bash .workbuddy/scripts/microduck-stand-walk/selftest_all.sh
```

三层：解析 8/8 + 判据 27/27（44°、degraded、6.85 V、frozen、串口被别的进程占、read-only、`picked_up`、odom 恒 0 全部要被拦）+ 接线级集成 14/14（直接加载真实 stage 函数、注入 mock SSH，含元负对照：改坏 `judge_tilt` 必须让 44° 被误放行）。静态守卫阻止旧假绿模式重现。已修的假绿清单见 `docs/active/microduck-站立与迈步实测作业单-2026-12-01.md` §0.5。

---

## 11. 当前状态与未闭合项（别提前翻状态）

| 项 | 状态 |
|---|---|
| 15 颗 ID 分配、断电持久验证 | ✅ DONE（14 颗新烧 + 已有 10；mode 口径已上板裁决，不返工） |
| 主程序切 fanhao control.48、IMU ready、healthy | ✅ DONE（20 s 稳定复核 4068 ticks 0 missed） |
| MJCF include 对齐 VelStand 训练模型 | ✅ DONE（本机 venv 包内，备份留存；校零/碰撞用途已独立验证） |
| 站立/迈步执行器 + 判据 + 自测 | ✅ DONE（离线层：解析 8 + 判据 27 + 接线 14 + 静态守卫） |
| 主板在线 | 🔴 当前离线（192.168.50.216 / 192.168.0.11 / mDNS 全不通）；需充电后上电 |
| `robotctl robot init / enable` 在 fanhao control.48 下通过 | `UNVERIFIED` |
| 站 HOME 的 IMU 零点偏差 / 校零三件套真机值 | `UNVERIFIED`（工具链本机已验证，真实 capture 未取） |
| 站立 / 迈步本体、59/59 真机门禁、位移跨度 | `UNVERIFIED` |
| BLE Noise 握手 / PIN 门 / 配网后 IP 回填 | `UNVERIFIED` |
| 整机活体 `live_hardware_accessed` / `ship_verdict` | `false` / `NOT_SHIPPABLE`（不因教程完成而翻转） |

---

## 12. 一手来源索引（本文数字/判据出处）

- `docs/active/microduck-15舵机到货-台架ID分配与验收执行单-2026-11-22.md`、`microduck-舵机ID分配台账-2026-11-22.md`、`microduck-15舵机全总线验收准备-2026-11-22.md`
- `docs/active/microduck-3D打印-零件颜色材料清单-2026-11-23.md`
- `docs/active/microduck-主板到货-踩坑与正确流程SOP-2026-11-14.md`、`microduck-主板到货-手机侧实机观测与密码口径终裁-2026-11-14.md`
- `docs/active/microduck-上半部分只读调试作业单-2026-11-28.md`
- `.workbuddy/memory/2026-11-23.md`（HAT D1 脚序/ToF/喇叭）、`2026-11-28.md`（装配顺序/摄像头部）、`2026-11-30.md`（头颈/ID31/双腿扫描/主程序切换）、`2026-12-01.md`（离线工具链）
- `docs/active/microduck-主程序切换fanhao-control48-2026-12-01.md`、`microduck-站立与迈步实测作业单-2026-12-01.md`、`microduck-MJCF两派碰撞模型验证与include对齐-2026-12-01.md`
- 一手源码：`.upstream/ft1910/robotctl/src/main.rs`、`docs/robot/cheatsheet.md`、`.upstream/replica/tools/radxa/onboard-analysis/`、`.upstream/microduck_rl-develop/src/mjlab_microduck/tasks/__init__.py`
- 工具与脚本：`microduck-software/tools/hd1910/`、`microduck-software/tools/hd1910/live_viewer.py`、`.workbuddy/scripts/microduck-stand-walk/`
