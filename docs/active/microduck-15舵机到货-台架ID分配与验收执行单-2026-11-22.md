# 15 舵机到货 · 台架 ID 分配与验收执行单（2026-11-22）

> 边界铁律：`COLLECTED != PASS`、`UNVERIFIED != PASS`。15 颗舵机**到货**只是「整机落地」链条第一块真硬件补齐，
> `live_hardware_accessed` 与 `ship_verdict=NOT_SHIPPABLE` **本轮不翻转**。
> 本单只收敛现成一手 SOP，**不改任何门禁/状态字段、不自造权威、不替用户拍板**。

## 0. 现场已知（用户一手）

- 15 颗 HD-1910-C001 到货；**URT-2 + 转接线 + 限流电源台架套件齐**，可通电做台架。
- **已有一颗编号为 10**（用户 2026-11-22 一手）。来源（新烧 / 到货自带）未明确 ⇒ 按 §2 先验证再归位。
- 配套件（HAT/IMU、打印结构件、2S 电池）到货范围未确认 ⇒ 本单停在**台架阶段**，不进装配。

## 1. 体系裁决（已拍板，不重开）

| 项 | 结论 | 一手依据 |
|---|---|---|
| 整机 ID 体系 | ✅ **官方集合 `{10-14, 20-24, 30-34}` + IMU200** | SSOT 订正⑬（2026-11-10 用户拍板）：整机线 = 官方 1M/官方 ID；路②（B 代 1-15）保留资产不上整机 |
| 官方 JOINT_IDS 原值 | `[20,21,22,23,24,30,31,32,33,34,10,11,12,13,14]` | `community-kit/firmware/v1/host/tools/{fast_sync_read_check.py:49,rustypot_check/src/main.rs:39,scope_traffic.py:59}` 三处一致 |
| ID=10 归属 | 参考表 = **右髋 yaw**（十位=部位 1右腿/2左腿/3颈头；个位=从躯干往末端 0髋yaw→4踝） | `stage0_software_prep.md` §ID 表（上游 `duck-control/src/model.rs`） |
| 🔴 未决项① | **ID→关节真实映射须装机后 `identify` 实测**，参考表非实测，防作者改排位 | SSOT 订正⑬ 未决项① + 订正㉑「fanhao 镜像 15 关节实际 ID 表仍须 identify 实测」 |

**对已存在 ID=10 的处理**：10 在官方体系内、合法，不推翻。台架阶段**只贴「ID=10」标签，不贴「右髋 yaw」关节名**——
关节名等装机后跑 `identify_joints.py` 逐关节扳一遍再钉死。

## 2. 烧 ID 前：每颗必过的只读闸门（0.1 / 0.2）

> 铁律：**给坏舵机写 ID = 把故障固化进装机清单**。先过闸门再配身份。

每颗舵机接上台架后，按此顺序只读检查，全过才写 ID：

- [ ] **2.1** 接一颗舵机，扫它当前 ID（**不要假设是 1**——已有一颗是 10，这批可能存在预烧件）
- [ ] **2.2** `probe_ids.py` 认 ID + 供电，确认不是供电不足导致的假死
- [ ] **2.3** `hd1910_snapshot.py` 存**出厂快照**（改坏了有回退依据）
- [ ] **2.4** `probe_sync_read.py` 判 0x8A（总线同步读应答正常）
- [ ] **2.5** `hd1910_ident.py deadzone` 取齿隙上界
- [ ] **2.6** 对外观/丝印/线序/卡扣拍照留底

**三条最容易踩的**（写错=烧件或全总线失联）：
1. **一次只接一颗**——两颗都出厂 ID=1 时接一起会撞车；已烧成 10 的那颗可与一颗 ID=1 共存，但保险起见仍逐颗操作。
2. **先插 USB 再给舵机上电**——反了总线被压到 2.1 V，一颗都不应答。
3. **别在满电 8.4 V 做堵转**——那是电压上限、零余量；台架用 USB 5 V 档。

## 3. ID 分配表（烧录用，官方集合）

| 批次 | 烧录 ID 值 | 参考关节名（**未实测，仅参考**） |
|---|---|---|
| 已有 | **10** | 右髋 yaw |
| 第 2 颗 | 11 | 右髋 roll |
| 第 3 颗 | 12 | 右髋 pitch |
| 第 4 颗 | 13 | 右膝 |
| 第 5 颗 | 14 | 右踝 |
| 第 6 颗 | 20 | 左髋 yaw |
| 第 7 颗 | 21 | 左髋 roll |
| 第 8 颗 | 22 | 左髋 pitch |
| 第 9 颗 | 23 | 左膝 |
| 第 10 颗 | 24 | 左踝 |
| 第 11 颗 | 30 | 颈俯仰 |
| 第 12 颗 | 31 | 头俯仰 |
| 第 13 颗 | 32 | 头 yaw |
| 第 14 颗 | 33 | 头 roll |
| 第 15 颗 | 34 | 嘴 |

> 顺序按 `identify_joints.py` 的 `JOINT_NAMES`（= `duck-ipc-proto/src/lib.rs:239` 顺序）对齐官方 ID 序列。
> ID **200** 留给 `imu_to_dxl` 板（固件写死，不在此配）。
> 台架只要求 **15 个 ID 唯一且落在集合内**；关节名待装机实测后回填。

## 4. FD 烧录八步（每颗重复）

来源：`stage0_software_prep.md` §到货当天照做。

1. 关 robotd（它占着串口）；确认只接一颗。
2. 开飞特 FD，选正确 COM 口，搜到该舵机。
3. 核对型号丝印 HD-1910-C001 与固件版本。
4. 过 §2 只读闸门（已有出厂快照）。
5. 切「编程」页改 EPROM（下表），保存。
6. **断电 → 重新上电 → 再「搜索」，新 ID 出现才算写进去**（EEPROM 要断电重启才确定；回读 PASS ≠ 持久 PASS）。
7. 贴标签写「**ID 号**」（关节名待实测）。
8. 拔掉换下一颗，回第 1 步。

### EPROM 改什么（每颗都改这几项，别的别动）

| 参数 | 出厂 | 台架改成 | 为什么 |
|---|---|---|---|
| **ID** | 1（或现存值） | §3 分配表 | 运行时按 ID 找关节 |
| **过流保护** | 关 | **台架不动（关）**，装机前统一开 | 阈值 >0.5 A 持续 2 s，额定 690 mA @6 V，台架开了会小动作误切扭矩 |
| **过压保护** | 关 | **台架不动（关）**，装机前统一开 | 窗口 4–10 V，USB 压降后 4.3–4.5 V 离下限太近会「搜得到但不动」 |
| 过热保护 | 开（80 ℃） | 不动 | — |
| **波特率** | 索引 0 = 1 Mbps | **保持 0，改代码常量**（`BAUD_RATE=1_000_000`、`BAUD_REGISTER_VALUE=0`） | 2026-11-04 二次改判：Radxa Zero 3W 跑 1M，15 颗 EEPROM 一颗都不用写。⚠️ Feetech `0=1M`，别套 Dynamixel `3=1M`（套错=128 kbps 上电失联） |
| **运行模式** | 模式 4 | **模式 0**（`hd1910_ident.py mode`） | `robotd` 校验 `reg33==0`（`feetech.rs:386`）；补偿用 `[bus] position_kp=16` |
| Return delay | 0 | 不动 | STS 系列不起作用 |
| 中位 | — | **装机时再校** | FD 的中位校准只能腿伸直时做 |

⚠️ **别套用网上通用 SCS 内存表**：HD-1910 属 HLS/STS 布局，地址完全不同；写错名字的寄存器也回成功，只会静默改坏。以 `stage0_software_prep.md` §寄存器表为准。

## 5. 台架只读探针命令（已 dry-run 验证 RC=0）

工作目录 `microduck-software/`，解释器用项目现成 venv `.venv-mjlab/Scripts/python.exe`（pyserial 已装）：

```bash
PY=.venv-mjlab/Scripts/python.exe
$PY tools/hd1910/servo_probe/probe_ids.py --help                 # 认 ID / 供电
$PY tools/hd1910/servo_probe/probe_sync_read.py --dry-run --id 1  # 判 0x8A
$PY tools/hd1910/servo_probe/hd1910_ident.py deadzone            # 齿隙上界
$PY tools/hd1910/sts_bench.py --dry-run                          # 台架基准
# 装机后（非台架）：
$PY tools/hd1910/servo_probe/identify_joints.py --port COM3 --baud 1000000
```

> `identify_joints.py` 默认扫 `--ids 10-34`，正好覆盖官方集合；输出最后一行可直接粘进 `out/robotd_hd1910_mode0.toml` 的 `joint_ids = [...]`。
> ⚠️ 解 ID 时 `robotd` 必须先停（占串口）；台架出厂波特率 1M、robotd 部署档 500k，两边要对齐。

## 6. 本单不做的（边界）

- 不裁决 B 代 1-15 体系（路②，已由订正⑬排除在本整机外）。
- 不改 `live_hardware_accessed` / `ship_verdict` / 任何门禁字段。
- 不进装配（HAT/IMU/结构件/电池到货范围未确认）。
- ID→关节名映射不在此定（须装机 `identify` 实测，SSOT 未决项①）。

## 7. 一手依据

- SSOT `docs/hardware/microduck-最优方案-价格硬件软件-2026-11-06.md` 订正⑬（整机线拍板）/ 订正㉑（硬件 follow fanhao、镜像 ID 表须 identify 实测）。
- `microduck-software/tools/hd1910/stage0_software_prep.md` §到货当天照做 / §EPROM 改什么 / §ID 表 / §寄存器表。
- `microduck-software/tools/hd1910/servo_probe/identify_joints.py`（JOINT_NAMES 与扫描范围）。
- `microduck-software/.upstream/community-kit/firmware/v1/host/tools/`（JOINT_IDS 三处一致）。
- `docs/active/microduck-硬件端到端复核清单-2026-11-08.md` §动态复核 5 项。
- `docs/hardware/microduck-Radxa上电验收清单-2026-11-06.md` §4（15/15 @1 Mbps 全应答）。
