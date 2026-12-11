# 舵机 ID 分配台账（2026-11-22 · 台架现场照抄）

> ✅ **2026-11-22 20:04 已上板裁决：板载 robotd 是 v167/fanhao control.43 lineage（API v40），`open()` 不校验 servo mode ⇒ 14 颗 `mode 4→0` 不会触发启动失败，不返工、保持 mode 0。** 证据与剩余待验项见文末「mode 口径冲突」专章的「上板裁决」小节。**但关卡 B（配套件只有主板）仍不过，暂不装板、状态不翻转。**

> **分配的是 ID，不是关节名。** 台架只要 15 个 ID 唯一、落在官方集合 `{10-14,20-24,30-34}` 内。
> 「参考关节名」列来自上游 `model.rs`，**不是实测**，须装机后 `identify_joints.py` 逐关节扳一遍才定死（SSOT 订正⑬未决项①）。
> 体系 = 官方 ID 集合 + IMU200（订正⑬已拍，B 代 1-15 不上本整机）。ID=200 留给 IMU 板，不在本表。

## 分配表（15 颗）

| 舵机序号 | 分配 ID | 标签主写 | 参考关节名（仅备注/待实测） | 只读闸门 ✓ | 烧录 ✓ | 断电重启验证 ✓ | 实测关节名（装机后回填） |
|---|---|---|---|---|---|---|---|
| 1 | **10** | ID:10 | 右髋 yaw | ☑ 已有 | ☑ 已有 | ☐ | |
| 2 | **11** | ID:11 | 右髋 roll | ☐ | ☐ | ☐ | |
| 3 | **12** | ID:12 | 右髋 pitch | ☐ | ☐ | ☐ | |
| 4 | **13** | ID:13 | 右膝 | ☐ | ☐ | ☐ | |
| 5 | **14** | ID:14 | 右踝 | ☐ | ☐ | ☐ | |
| 6 | **20** | ID:20 | 左髋 yaw | ☐ | ☐ | ☐ | |
| 7 | **21** | ID:21 | 左髋 roll | ☐ | ☐ | ☐ | |
| 8 | **22** | ID:22 | 左髋 pitch | ☐ | ☐ | ☐ | |
| 9 | **23** | ID:23 | 左膝 | ☐ | ☐ | ☐ | |
| 10 | **24** | ID:24 | 左踝 | ☐ | ☐ | ☐ | |
| 11 | **30** | ID:30 | 颈俯仰 | ☐ | ☐ | ☐ | |
| 12 | **31** | ID:31 | 头俯仰 | ☐ | ☐ | ☐ | |
| 13 | **32** | ID:32 | 头 yaw | ☐ | ☐ | ☐ | |
| 14 | **33** | ID:33 | 头 roll | ☐ | ☐ | ☐ | |
| 15 | **34** | ID:34 | 嘴 | ☐ | ☐ | ☐ | |

- 序号 1（ID=10）已存在，**不用再烧**——但请补做只读闸门（扫当前 ID、供电、出厂快照、0x8A、齿隙），来源未明确前不默认它是好的。
- 序号 2–15 是待烧的 14 颗。烧录顺序无物理含义（识别靠 ID 不靠顺序），按上表依次烧即可。

## 节奏决议（2026-11-22 18:26，用户拍板）

✅ **务实模式**：每颗只断电一次 = 写 ID → 断电验 ID 持久（带旧 ID 负对照）→ 改 mode → 直接换下一颗。
mode **不单独断电回读**，标 `UNVERIFIED`；装板后用 robotd `check_registers` 统一复核所有 mode=0（门禁兜底）。
理由：mode 与 ID 用同一已验证 EEPROM 时序写入、ID 已逐颗证持久，mode 单独验证收益低、插拔成本高。
（严格模式 = 每颗两次断电逐颗验 mode，用户未选。）

## 🔴 现场执行进度（2026-11-22 17:59 起，真机 COM3）

| 舵机序号 | 目标 ID | 状态 | 证据 |
|---|---|---|---|
| 2 | **11** | 🟢 ID 持久已验证，mode 写命令已执行、待断电回读 | 扫描总线只有 ID=1（V4.6/T13°，model7946 健康）；出厂快照 `eeprom_backup_id1_2026-11-22.json`；`set-id --id 1 --new-id 11` 成功；**断电重上后 ID=11 仍在、旧 ID=1 负对照 `found IDs: []`** ⇒ 真持久；`mode --id 11 --mode 0` 已执行（reg33 4→0），待第二次断电回读确认 |
| 3 | **12** | 🟢 ID 持久已证 + mode 已写（mode 标 UNVERIFIED） | 换上的第二颗新舵机（ID=1/mode4/model7946）；快照 `eeprom_backup_id1_2nd_2026-11-22.json`；`set-id 1→12` 成功；断电重上后 ID=12 仍在、旧 ID=1 负对照 `found IDs: []`；`mode --id 12 --mode 0` 已执行，按务实模式不再单独断电验 |
| 4 | **13** | 🟢 ID 持久已证 + mode 已写（UNVERIFIED） | 第三颗（ID=1，pos38/V4.6/T12°）；快照 `eeprom_backup_id1_3rd_2026-11-22.json`；`set-id 1→13` 成功；断电重上 ID=13 仍在、旧 ID=1 负对照 `found IDs: []`；`mode 13→0` 已执行 |
| 5 | **14** | 🟢 ID 持久已证 + mode 已写（UNVERIFIED） | 第四颗（ID=1，pos40/V4.6/T12°）；快照 `eeprom_backup_id1_4th_2026-11-22.json`；`set-id 1→14` 成功；断电重上 ID=14 仍在、负对照 `[]`；`mode 14→0` 已执行 |
| 1 | 10 | ☐ 待补只读闸门 + 验证（已有，来源未明） | — |
| 6 | **20** | 🟢 ID 持久已证 + mode 已写（UNVERIFIED） | 第五颗（ID=1，pos10/V4.6/T12°）；快照 `eeprom_backup_id1_5th_2026-11-22.json`；`set-id 1→20` 成功；断电重上 ID=20 仍在、负对照 `[]`；`mode 20→0` 已执行 |
| 7 | **21** | 🟢 ID 持久已证 + mode 已写（UNVERIFIED） | 第六颗（ID=1，pos13/V4.6/T11°）；快照 `eeprom_backup_id1_6th_2026-11-22.json`；`set-id 1→21` 成功；断电重上 ID=21 仍在、负对照 `[]`；`mode 21→0` 已执行 |
| 8 | **22** | 🟢 ID 持久已证 + mode 已写（UNVERIFIED） | 第七颗先验新件身份后 `set-id 1→22` 成功；断电后曾全总线失联（接触不良），用户重插后恢复：**ID=22 仍在 ⇒ 持久化通过**、旧 ID=1 负对照 `[]`；`mode 22→0` 补写成功。教训：扫不到先查物理层，不盲写 |
| 9 | **23** | 🟢 ID 持久已证 + mode 已写（UNVERIFIED） | 第八颗先验新件后写；快照 `eeprom_backup_id1_8th_2026-11-22.json`；`set-id 1→23` 成功；断电重上 ID=23 仍在、负对照 `[]`；`mode 23→0` 已执行 |
| 10 | **24** | 🟢 ID 持久已证 + mode 已写（UNVERIFIED） | 第九颗先验新件后写；快照 `eeprom_backup_id1_9th_2026-11-22.json`；`set-id 1→24` 成功；断电重上 ID=24 仍在、负对照 `[]`；`mode 24→0` 已执行 |
| 11 | **30** | 🟢 ID 持久已证 + mode 已写（UNVERIFIED） | 第十颗先验新件后写；快照 `eeprom_backup_id1_10th_2026-11-22.json`；`set-id 1→30` 成功；断电重上 ID=30 仍在、负对照 `[]`；`mode 30→0` 已执行 |
| 12 | **31** | 🟢 ID 持久已证 + mode 已写（UNVERIFIED） | 第十一颗先验新件后写；快照 `eeprom_backup_id1_11th_2026-11-22.json`；`set-id 1→31` 成功；断电重上 ID=31 仍在、负对照 `[]`；`mode 31→0` 已执行 |
| 13 | **32** | 🟢 ID 持久已证 + mode 已写（UNVERIFIED） | 第十二颗先验新件后写；快照 `eeprom_backup_id1_12th_2026-11-22.json`；`set-id 1→32` 成功；断电重上 ID=32 仍在、负对照 `[]`；`mode 32→0` 已执行 |
| 14 | **33** | 🟢 ID 持久已证 + mode 已写（UNVERIFIED） | 第十三颗先验新件后写；快照 `eeprom_backup_id1_13th_2026-11-22.json`；`set-id 1→33` 成功；断电重上 ID=33 仍在、负对照 `[]`；`mode 33→0` 已执行 |
| 15 | **34** | 🟢 ID 持久已证 + mode 已写（UNVERIFIED） | 第十四颗先验新件后写；快照 `eeprom_backup_id1_14th_2026-11-22.json`；`set-id 1→34` 成功；断电重上 ID=34 仍在、负对照 `[]`；`mode 34→0` 已执行 |

✅ **14 颗新烧全部完成**（11,12,13,14,20,21,22,23,24,30,31,32,33,34），每颗都有：出厂快照 + `set-id` 成功 + 断电后 ID 仍在 + 旧 ID=1 负对照 `[]` + mode 写命令执行。加已有的 10 ⇒ 官方集合 `{10-14,20-24,30-34}` 15 个 ID 齐全。

### 证据链终检（19:37）
- ✅ **14 份出厂快照全齐**：第一颗 `eeprom_backup_id1_2026-11-22.json`（无序号，别用 `*_Nth_*` glob 漏掉）+ `2nd`~`14th` 共 14 份；另有早期 `eeprom_backup_id10.json`。
- ✅ 每颗 `set-id` 输出均有「✔ 新 ID 有应答」；断电重上后均复扫到该 ID；负对照旧 ID=1 均 `found IDs: []`。
- ✅ mode 写命令 14 颗均执行（reg33 4→0）；按务实模式未逐颗断电回读，标 `UNVERIFIED`，装板后 robotd `check_registers` 统一复核。
- ⚠️ 已有那颗 ID=10 **来源未明、未做只读闸门 + mode 未确认**——装机前必须补扫 model7946/mode/供电，别默认它是好的。
- ⚠️ **ID→关节名映射仍未实测**（SSOT 订正⑬未决项①）：本表「参考关节名」来自上游 model.rs，装机后须跑 `identify_joints.py` 逐关节扳一遍定死。
- 🔴 **状态不翻转**：烧 ID 完成 ≠ 整机落地。`live_hardware_accessed` / `ship_verdict=NOT_SHIPPABLE` 不变；15 颗尚未同时上总线、未装板、未跑 15/15 @1 Mbps 全应答。

✅ **双腿组 10–24 十颗烧完**（右腿 10-14 + 左腿 20-24，全部 ID 持久负对照通过）。剩颈头组 30–34 五颗。

> 🔴 **误接事件（18:59）**：用户以为换上第七颗新舵机，但总线上扫到 **ID=20**——只读快照判别（ID=20 + **reg33 mode=0**，全新件应 mode=4）确认是**第五颗已烧好的舵机被重复接上**。
> 未执行任何写入，无破坏。已请用户换真正新件（特征：ID=1 + mode=4）。
> 副产物：这顺带证明第五颗 mode=0 **已持久化**（此前标 UNVERIFIED 的项拿到正证据）。

✅ **右腿组 10–14 五颗烧完**（10 已有 + 11/12/13/14 真机写入，全部 ID 持久负对照通过）。剩左腿 20–24、颈头 30–34 共 10 颗。

> 🔴 **第一颗 mode 持久性未回读**：写 mode 命令已执行，但用户换舵机时该颗已拔下，未能在二次断电后回读 reg33。
> 与 ID 同一已验证 EEPROM 时序、ID 已证持久 ⇒ 风险低，但严格标 UNVERIFIED。
> 收尾方案：15 颗全烧完装板后，用 robotd `check_registers` 统一复核所有 mode=0。

**下一步（需人工物理动作）**：拔掉当前这颗舵机 USB 断电 → 等 2 s → 重插 → 回「好了」。
软件无法断电；且 `set-id` docstring 警告「绝不切 mode（会从 EEPROM 重载冲掉刚写的 ID）」
⇒ **必须先断电重上使 ID=11 固化，再改 mode 0**，顺序不能反。

## 逐颗执行命令（照抄，已核实参数 + dry-run 通过）

工作目录 `microduck-software/`，解释器 `.venv-mjlab/Scripts/python.exe`（pyserial 已装）。
**一次只接一颗舵机。** 每颗三步：扫当前 ID → 写新 ID → 改模式 0 → 断电重上电回读。

```bash
PY=.venv-mjlab/Scripts/python.exe
PROBE=tools/hd1910/servo_probe

# ① 扫当前 ID（别假设是 1；已有一颗是 10，可能有预烧件）
$PY $PROBE/probe_ids.py --port COM3 --baud 1000000 --ids 1-40

# ② 写新 ID：把 <当前> 换成①扫到的值，<目标> 换成本表该颗的分配 ID
$PY $PROBE/hd1910_ident.py set-id --port COM3 --baud 1000000 --id <当前> --new-id <目标>

# ③ 改模式 0（出厂是 4，robotd 只认 0；reg33 走 EEPROM，写完必断电）
$PY $PROBE/hd1910_ident.py mode --port COM3 --baud 1000000 --id <目标> --mode 0

# ④ 断电重启后回读验证（新 ID 上读 reg33 应为 0、位置可读）
$PY $PROBE/hd1910_ident.py telem --port COM3 --baud 1000000 --id <目标> --seconds 2
```

**已存在的 ID=10 那颗**：不用做②③，但要做①和④确认它是好的（来源未明）。
**其余 14 颗 `<当前>` 通常是 1**（出厂值）——但必须①扫过再写，不默认。

`--new-id` 已 dry-run 验证：`set-id ... --new-id 11 --dry-run` 正常解析、不碰硬件。
⚠️ `set-id` 内部用唯一已验证的 EEPROM 时序（unlock reg55=0 → 写 reg5 → 上锁），
**值没变会被跳过 commit**（回读 PASS、掉电回旧值）⇒ 确认 `<当前> != <目标>` 才有意义。

## 每颗打勾口径

- **只读闸门**：扫当前 ID（**别假设是 1**）→ `probe_ids.py` 认 ID/供电 → `hd1910_snapshot.py` 存出厂快照 → `probe_sync_read.py` 判 0x8A → `hd1910_ident.py deadzone` 取齿隙。全过才写 ID。
- **烧录**：FD 编程页改 EPROM 的 ID + 运行模式 0，别的别动（过流/过压台架保持关、波特率保持索引 0=1M）。⚠️ 别套网上通用 SCS 表，HD-1910 是 HLS/STS 布局。
- **断电重启验证**：断电 → 重新上电 → 再搜索，新 ID 出现才算数。**回读 PASS ≠ 持久 PASS**。

## 三条硬约束

1. **一次只接一颗**：两颗都出厂 ID=1 接一起会撞车。
2. **先插 USB 再给舵机上电**：反了总线被压到 2.1 V，一颗都不应答。
3. **别在满电 8.4 V 做堵转**：台架用 USB 5 V 档。

## 备注区（现场随手记）

- 预烧件/异常件：
- 出厂快照存放位置：
- 未过闸门被隔离的舵机：

## 🔴 mode 口径冲突（2026-11-22 19:40 准备验收时发现，未裁决）

**问题**：本轮 14 颗按 `stage0_software_prep.md` §285 把 `reg33` 运行模式从出厂 **4 → 0**，理由是"robotd 校验 `reg33==0`（`feetech.rs:386`）"。准备 15/15 验收、核对一手源码时发现**该依据指向的源码文件不是本机的线**：

| 一手源码（6 份 feetech.rs 全查） | mode 校验真值 | 属哪条线 |
|---|---|---|
| `.upstream/DuckBuddy-main/.../feetech.rs:383-388` | `mode != 0` → FAIL（`reg33==0` 校验） | **B 代 Orange Pi A733 / HL-2915 / 500k —— 订正⑬已排除，不上本整机** |
| `.upstream/hd1910m/microduck/.../feetech.rs:689-700` | `row[33] != 4` → FAIL（`unverified HD1910M mode-4`） | HD-1910M 原生线（**要求 mode 4**） |
| `.upstream/kissqy-firmware/versions/v167/.../feetech.rs`（板子实际 control.43 来源） | `open()` **无任何 mode 校验**，仅 emulator 夹具 `reg[33]=4` | **本板实际固件 lineage**（不校验，夹具按 mode 4） |
| `community-kit / kissqy-firmware/root / out/bobo-src` | 无 `reg33==0` 校验 | 参考 |

**同一份 SOP 自身也矛盾**：`stage0_software_prep.md:325` 写「reg33 = **4**，运行模式纯位置 PD（**出厂默认，别改**）」、`:395` 写「mode=**4** 出厂即部署口径 ✅」——与 §285「改成 mode 0」直接打架。SSOT 行 531/542 写「mode 0 / position_kp=16 上板必改」，但 SSOT 行 366-368 又说 mode 0 分支"**待验、不写进默认配置**"。**口径在文档间不闭合。**

**已造成的现场状态**：14 颗（11/12/13/14/20-24/30-34）EEPROM `reg33` 现为 **0**（写命令均已执行、同一已验证时序、ID 已证持久）。已有的 ID=10 那颗 mode 未确认。**ID 分配本身正确、不受影响**——冲突只在 mode。

**为什么必须停下来**：
- 若 robotd 是 hd1910m 线 ⇒ mode 0 会触发 `unverified HD1910M mode-4 firmware/registers` **直接启动失败**；
- 若 robotd 是 v167/fanhao 线（板子实际 control.43 lineage）⇒ `open()` 不校验 mode，但与 kp8 平台/mode4 台架读数存在 plant 口径不一致（SSOT §3.6），补偿分支（position_kp=16）又标"待验"；
- 两条线结论不同，**我不能替用户拍板返工**（14 颗返工 = 14 次插拔 + 重新过闸门）。

**裁决所需输入（待用户/上板确认）**：
1. 板子实际跑的 robotd 二进制 shape：是 `hd1910m/microduck` 线（要求 mode 4）还是 `kissqy v167 / fanhao fork` 线（不校验 mode）？——SSH `robotd --version` / 进程 / 固件 BUILD 一手确认。
2. 部署 toml 的 `[bus] position_kp` 取值（8 还是 16）——决定 plant 对齐口径。
3. 裁决后：若须 mode 4，则 14 颗 `mode --mode 4` 返工 + 断电回读；若保持 mode 0，则保留并在验收单写明按 v167 线。

**状态不变**：本专章只是记录冲突、不自造裁决；`ship_verdict=NOT_SHIPPABLE` / `live_hardware_accessed=false` 不动。

### ✅ 上板裁决（2026-11-22 20:04，SSH 只读，口令仅进程内存一次即删）

用户选「先 SSH 上板确认线别」并给出口令；板子重新上线（ICMP + 22 OPEN，负对照 9999 CLOSED）。指纹独立锚定 **匹配** 11-14 记录 `SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s`（排除中间人）。口令经 `MD_SSH_PASS` 环境变量单条命令读入即 `pop`，未写文件/日志/文档/git、未回显。

**一手证据（板载 `robotd` 二进制 `/opt/robot/daemon/releases/0.15.1-dev.local.1791003732.g1fa8438/bin/robotd`，`strings` 全量提取）**：

| 检索串 | 结果 | 判据意义 |
|---|---|---|
| `unverified HD1910M mode-4` / `HD1910M` / `mode-4` / `MODE_POSITION` / `reg33` | **全部无命中**（含 `grep -aoE` printable fallback 也无） | hd1910m 线的启动失败串 **不在板载二进制里** ⇒ 板子**不是**要求 mode 4 的那条线 |
| `policy.gain` "Servo position P gain while running"、`policy.action_scale/standing_gain_ratio/ground_pick_period`（"unset resolves per mode"）、`policy.voltage_adapt/nominal_voltage` | 大量命中 | 与 SSOT §3.6 的 fanhao/control.43 策略体系一致 |
| `api_version` / `daemon_version` / `HelloResult` / `robot.setMode` / `SetModeParams` / `robot.health` 整套方法名 | 命中 | v167 API 体系 |
| `0.15.1` + 全 hash `1fa84386f07884e27866411bc1ba166977bced95` | 命中 | release 与 11-20 探针 `robotctl speaks API v40` 的历史一手记录吻合 |

`strings` 对 `api_version`/`policy.*` 有大量输出，证明提取通道有效——故「mode-4 校验串缺失」是**强负证据**，不是提取失败。

**裁决**：板载 robotd = **v167/fanhao control.43 lineage**，其 `open()` **不校验 servo mode**（与本地 `kissqy-firmware/versions/v167` 源码一致）。因此 14 颗 `reg33=0` **不会**触发 `unverified HD1910M mode-4` 启动失败 ⇒ **不返工，保持 mode 0**。14 次插拔的返工风险解除。

**仍挂的待验项（不因本裁决翻转）**：
1. `position_kp` 取 8 还是 16（SSOT §3.6 plant 口径 / mode0 补偿分支标"待验"）——部署 toml 层裁决，装板时读实际配置；
2. mode=0 在真机跑起来的实际位置 PD 表现——须装板 + 活体舵机跑 `robotctl health` / `check_registers` 验证；
3. 已有 ID=10 那颗 mode 仍未确认（未做只读闸门）。
4. **关卡 B 仍不过**（配套件只有瑞莎主板，HAT/电池/结构件未到）⇒ 全总线 15/15 @1M 验收物理上做不了，本轮不装板。

`ship_verdict=NOT_SHIPPABLE` / `live_hardware_accessed=false` **不变**。

## 一手依据

- SSOT `docs/hardware/microduck-最优方案-价格硬件软件-2026-11-06.md` 订正⑬（整机 ID 体系 + 未决项①）/ 行 366-368、428、531-542、608（mode 口径，内部不自洽）。
- `microduck-software/tools/hd1910/stage0_software_prep.md` §285（改 mode 0）/ §325、§395（mode 4 别改）——**自身矛盾**。
- `docs/hardware/microduck-Radxa上电验收清单-2026-11-06.md` §6.1（2026-11-06 更正版：hd191m 线期望 row[33]=**4**，reg33=0 是照抄 DuckBuddy 线）。
- 6 份 `feetech.rs` 逐份核对（见上表）。
- `microduck-software/tools/hd1910/servo_probe/identify_joints.py`（JOINT_NAMES 与官方 ID 序列 `[20..24,30..34,10..14]` 自洽）。
- 配套 SOP：`docs/active/microduck-15舵机到货-台架ID分配与验收执行单-2026-11-22.md`。
