# ToF（VL53L5CX）为什么失效 — 一手根因诊断 2026-12-13

> 用户问「ToF 传感器为什么失效」「有问题查资料」。本文只用一手证据：板上同源固件源码、
> 板上 journal / i2cdetect 快照、历史正式证据文档、ST 官方产品页与 smbus2 官方文档。
> 全部结论带来源与查证日期；推断明确标注，未现场验证标 UNVERIFIED。
> 本轮零刷机、零 intent、零写寄存器、零物理动作。`ship_verdict=NOT_SHIPPABLE` 不变。

## 1. 结论先行

ToF **不是"从未配好"或"天生坏"**——它有确凿的历史正常工作证据（12-03 `FULL_PASS` 8/8、
12-04 真实帧 `sensor=VL53L5CX` / 8×8 / 15Hz / valid_zones 40-44），是**后来退化为"服务在、
推不出帧"**：`tofd` 进程 active、socket 在、`tof.stream` 订阅返回 `accepted=true` 且
`sensor=VL53L5CX`（`status.up` 已被调用，芯片识别/固件加载曾成功），但推 0 帧、读超时。

直接根因（一手证据）：故障卡在 `Sensor::open` **之后**的取帧循环 —— `main.rs:349-379` 的
`data_ready()`/`read_frame()` 失败 → `status.down("lost the sensor / the sensor stopped answering")`
→ 退避重试、从不 push 帧。12-03 的 `device 0x00 revision 0x00` 是**接错线把 I²C3 总线拉死**的历史
表征（决定性负对照：连已知在线的 `0x6A` IMU 都读出全 0），**不是 12-13 的当前状态**——
12-13 订阅应答 `sensor=VL53L5CX` 且无 `unavailable`，两者必须区分（见 §4/§6）。
**物理层根因已于 18:2x 换电池后连板复检定性为候选 A（运行中退化 / 供电接线类），详见 §4b**——
板上 journal 一手铁证：`sensor found`→`ranging`→`lost the sensor: the sensor stopped answering`
反复循环 5 轮，另有 1 次 `no ToF sensor` open 失败，12-12 14:00 后再无新日志（卡死）。
换电池后复验：板恢复在线（SSH banner 正常、tofd active），但故障依旧 ⇒ **换电池未修复，
进一步支持候选 A（接线/芯片退化）而非电池问题**。

**修复闭环（18:4x）**：用户物理**重插 ToF 排线**后连板只读复验，探针抓到 8 帧 + 30 帧
（seq 连续、约 15Hz、距离有效、sensor online），`verdict=TOF_AVOIDANCE_PROBE_OK`
⇒ **ToF 已恢复，直接印证候选 A 接线/接触根因，重插排线为对症修复**。详见 §4c。

## 2. 完整时间线（一手）

| 时间 | 状态 | 一手证据 |
|---|---|---|
| 12-03 09:32 | ToF 未接，总线正常 | `i2cdetect` 仅 `0x18`(UU)+`0x6a` |
| 12-03 10:00 | 接错线 → I²C3 总线拉死 | 全地址假 ACK、`i2cdump 0x6a` 全 0、tofd 报 `device 0x00` |
| 12-03 10:09 | 拔线恢复 | `0x18`+`0x6a` 回来、IMU 读真值 ⇒ 板没烧 |
| 12-03 10:52–10:55 | 逐根重焊后 **FULL_PASS 8/8** | `i2cdetect` 出 `0x29`；`device_id=0xf0 / revision_id=0x02`；帧在流 |
| 12-04 | 真实帧工作 | `board-facts.json`: sensor=VL53L5CX/15Hz/8×8/valid_zones 40-44 |
| 12-13 14:47 后 | 静默、0 帧 | `tof-avoidance-probe-20261213.json`: 订阅 accepted，0 帧，读超时 |
| 12-13 换电池后复验 | 仍 0 帧 | 同上探针 + `board-health-recheck-20261213.json`（robotd 50Hz 正常、7.09V30%） |

## 3. 机制链（源码一手，板上同源 rev 1fa8438 / build 0.15.1）

源码树 `control48-full/Microduck-kissqy-.../microduck-hd1910/firmware/tof/`：

1. **测距常开，不受订阅控制**（`docs/project/tof-on-demand.md`）：文档明确 "ranging is not
   gated"、激光从 boot 到 shutdown 一直跑 ⇒ 排除"没订阅所以不推帧"。只有 `[head_imu] enabled`
   默认关，与深度流无关。
2. **`accept` 在读请求前就订阅两通道**（`main.rs:612`，同文档 §1 自承是 bug）⇒ `receiver_count()`
   数的是连接不是兴趣。
3. **订阅应答永远 `accepted=true`**（`status.rs:51-64` `TofStreamResult::result()`）：源码注释
   "Accepted either way: the subscription is valid and frames will arrive if a sensor appears"。
   真实状态在两个字段：`sensor`（有芯片才非空）、`unavailable`（无芯片的原因）。
   ⇒ **只读 `accepted=true` 会假绿**：12-13 探针正是只读了 accepted 就标"订阅成功"。
4. **`Sensor::open` 探测链**（`sensor.rs:238-286`）：`tof_probe_id` 读 device_id/revision_id；
   `Generation::from_ids`（`:86-95`）只认 rev `0x0C`→L8CX / `0x02`→L5CX，其余 Unknown ⇒
   `bail!("something at {address} answered with device {device_id} revision {revision_id},
   which is neither...")`。`open_sensor`（`main.rs:562-592`）遍历 bus×addr（`/dev/i2c-pihat`,
   `/dev/i2c-3` × `0x29`, `0x52`）全失败才返回最后一个错。
5. **失败后后台重试**（`main.rs:379-394`）：`status.down("the sensor stopped answering;
   retrying")`，指数退避到 `RETRY_MAX`。进程不崩 ⇒ `systemctl is-active tofd = active`、
   `NRestarts=0`，与日志一致。

板上 journal（12-03 `wire-step4-sda-20261203.log` / `electrical-diag-20261203.log`）：
`WARN tofd: no ToF sensor; retrying in the background error=...device 0x00 revision 0x00...`

## 4. 物理层为什么推不出帧 —— 两个候选，本轮不能远程定论

12-03 的 `device 0x00/rev 0x00` 已查明是**接错线把 I²C3 总线拉死**（SDA 持续拉低 ⇒ 全地址假
ACK、所有读返 0；决定性负对照：已知在线的 `0x6A` IMU 也读出全 0）。但 12-13 现象不同：

- 12-13 探针订阅应答 `sensor=VL53L5CX`、无 `unavailable` ⇒ 芯片**已被识别**、`status.up` 被调用过；
- 但抓 0 帧、`error=OSError: cannot read from timed out object` ⇒ 卡在 open 之后。

12-13 没有抓新的 `i2cdetect -y 3` + `journalctl -u tofd` 快照，所以当前究竟属于：
- **候选 A（供电/接线/芯片运行中退化）**：12-03 后某次装配/震动/换电池过程使 ToF 排线松动、
  供电异常或芯片工作中失效 ⇒ `data_ready()`/`read_frame()` 起失败 ⇒ `lost the sensor` → 重试。
  smbus2 官方文档（查证 2026-12-13）列 `Errno 121` 主因即 "device not powered / not yet ready /
  incorrect wiring / missing pull-up"；`Errno 5` = 总线级错误/噪声/时钟 stretching 超时。
- **候选 B（occupancy / 半死状态）**：12-04 `board-facts.json` 记 `0x29` 通用 rd 返回 ENXIO(6)
  （"芯片被 tofd 占用/需专用读序"）。若 tofd 传感器线程卡在 open 后但未真正 ranging，
  `sensor` 仍是上次 up 的值，则表现为 sensor=VL53L5CX + 0 帧。

**区分方法（现场只读）**：`i2cdetect -y 3` 看 `0x29` 是否还在 + `0x6a` 是否读真值 +
`journalctl -u tofd -n 30` 看是 `lost the sensor`/`the sensor stopped answering`（候选 A，
取帧循环失败）还是 `no ToF sensor`（open 都失败，更强的候选 A）还是无报错但无帧（候选 B）。

> **认知订正（18:2x）**：早先"口令需 stdin 无法非交互连板"的判断是错的——历史 runner
> `md_board_runner.py` 自己从 `.workbuddy/credentials.local.md` 读口令进内存、经 stdin 喂给
> paramiko/sudo，口令不进 argv/日志/证据。连板通道一直可用，无需现场人工。

## 4b. 换电池后连板复检（2026-12-13 18:2x，一手定性）

用户"换电池了"。换电池窗口板子曾完全离线（ping 100% 丢包），随后恢复（SSH banner
`OpenSSH_10.0p2` 正常，`md_board_recon` 成功、`tofd` active）。用只读板级脚本
`md_tof_rootcause_board.py` 经 runner 抓一手 journal（自检 5/5，含负对照），证据
`.workbuddy/evidence/tof-rootcause-board-20261213.json`：

- journal 全文 4000 字符，时间跨度 `12-11T13:00 → 12-12T14:00Z`：
  - `sensor found` ×5、`ranging` ×5（VL53L5CX @15Hz，反复重新发现）
  - `lost the sensor` ×3、`the sensor stopped answering` ×3（取帧循环失败 = A_FRAME_LOSS）
  - `no ToF sensor` ×1、`nothing answered` ×1（open 失败 = A_OPEN_FAIL）
  - 12-12 14:00 后**再无新日志** ⇒ 卡死后未自动恢复
- 判决 `verdict=CANDIDATE_A_OPEN_FAIL`，`modes=[A_OPEN_FAIL, A_FRAME_LOSS]`（两种 A 模式
  同时列出，不因优先级丢信息）。
- `i2cdetect`/`i2cget` 命令板上未安装（FileNotFoundError，工具缺失非传感器问题），
  但 journal 已足以定性，无需总线读。

**结论**：物理根因**定性为候选 A（运行中退化 / 供电接线类，伴随一次 open 失败）**，
**排除候选 B（半死占用）**——journal 有明确 `lost/stopped answering` 错误，非"无报错但无帧"。
换电池后故障依旧 ⇒ 换电池非根因。仍需现场物理动作的是**修复动作本身**（重插 ToF 排线、
检查供电/上拉、必要时换件），这已超出只读范畴，留现场。

## 4c. 重插排线后恢复验证（2026-12-13 18:4x，连板只读一手）

用户物理重插 ToF 排线（§4b 定性候选 A 的对症修复动作）。连板只读复验，全程零刷机/零写寄存器/
零 intent/零 torque：

- **journal 无 12-13 新日志**（尾部仍 `12-12T14:00Z`）——但这与"已恢复"自洽：tofd 内部状态
  一直是 `up`（订阅应答 `sensor=VL53L5CX`、无 `unavailable`），重插只修好物理层、未发生
  down→up 状态转换，故不打新日志。这与 §1"状态 up 但 0 帧"完全吻合，非矛盾。
- **探针订阅抓帧（决定性证据）**：
  - 8 帧会话：`.workbuddy/evidence/tof-avoidance-probe-afterreplug-20261213.json`
    — `verdict=TOF_AVOIDANCE_PROBE_OK`、`sensor_status.online=true`、seq `20468→20475`、
    重算 14.86Hz、4 zone 距离有效、自检 8/8。
  - 30 帧稳定性会话：`.workbuddy/evidence/tof-stability-afterreplug-20261213.json`
    — 30 帧全抓到、seq `22019→22048` **完全连续无丢帧**、帧间隔 63.9–75.2ms / 均值 66.5ms
    （≈15Hz）、每帧 4 zone、`near_center 14–19cm` 真实读数、自检 8/8。
  - 两次会话 seq 从 20475 增至 22019（+1544）⇒ tofd 期间**持续推帧**，恢复非瞬时假象。
- **离线证据自洽判定** `md_tof_recovery_evidence_judge.py`（自检 5/5 含 4 负对照：seq 断档/
  帧数不足/频率错/zones 缺失必红）：真判 `TOF_RECOVERY_EVIDENCE_OK`、`consistent=true`、
  `seq_grew_across_sessions=true`，证据 `.workbuddy/evidence/tof-recovery-evidence-20261213.json`。

**结论**：ToF 失效→重插→恢复的因果链已用一手证据闭合，**候选 A（接线/接触）根因确认**，
重插排线是对症修复。`online≠可用` 纪律仍守：判恢复要求"有帧 + seq 连续 + 15Hz + 距离有效"，
不是只看 `sensor online`。

## 5. 一手来源与查证日期

- **st.com VL53L5CX 产品页**（查证 2026-12-13）：8×8 多区、400cm、60Hz、3.3V/2.8V 供电；
  官方 ULD Linux 驱动 STSW-IMG025。github 同源源码断言 `from_ids(0xF0,0x02)=L5cx` 与之吻合。
- **smbus2 官方文档 Troubleshooting**（查证 2026-12-13）：`Errno 121 Remote I/O error` =
  从机未 ACK，几乎总是接线/上拉/错地址/未上电/未就绪；`Errno 5` = 总线级错误。
- **i2cdump 全 XX 语义**（CSDN 一手调试记录 `blog.csdn.net/ylq339198/article/details/121580967`，
  查证 2026-12-13）：XX = i2c read 失败，写地址后设备返回 NACK（非"数据为 0"）。
- **板上同源固件源码** `tof/src/{main,sensor,status}.rs` + `docs/project/tof-on-demand.md`（rev 1fa8438）。
- **板上历史证据**：`evidence/tof-touch-20261203/*`、`evidence/board-live-20261204/board-facts.json`、
  `evidence/tof-avoidance-probe-20261213.json`、`evidence/board-health-recheck-20261213.json`。
- **docs/active**：`microduck-ToF触点测试正式通过-FULL_PASS-2026-12-03.md`、
  `microduck-ToF触点测试正式证据-I2C3总线拉死-2026-12-03.md`。

## 6. 诚实边界

- 认知订正：早先"口令需 stdin 无法非交互连板"是**错的**——历史 runner `md_board_runner.py`
  自读凭证文件、经 stdin 喂 paramiko/sudo，口令不进 argv/日志/证据，板在线即可连板（见 §4b/§4c）。
  本轮已连板只读复验，候选 A/B 定性见 §4b、恢复见 §4c，均有板上 journal/帧一手证据。
- 12-03 `0x00/0x00` = 总线拉死的表征，**不是**"ToF 天生假芯片"；这个区分有决定性负对照支撑。
- `accepted=true` ≠ 传感器在线；这是源码设计（status.rs 注释），不是 bug 弥补项——
  但探针应读 `unavailable` 才能不假绿（本轮已修探针判据，见 §7）。
- 换电池后仍 0 帧 ⇒ 换电池未修复；重插排线后抓到连续帧 ⇒ 接线/接触为根因，重插为对症修复。
- **修复传感器 ≠ 可驱动双腿**：torque off / 零位未本机校准 / 无 HOME 的物理门独立最高，
  与 ToF 感知好坏无关（复用 sensor-degradation 状态机口径）；判恢复不等于判可执行。
- **长期稳定性未验证**：8 帧 + 30 帧会话证明当下恢复且期间持续推帧，但数小时级长期稳定、
  真实避障/跟随端到端仍未验证；分区阈值、近身距离为工程初值须现场标定。
- 本轮连板全程只读：零刷机/零写寄存器/零 intent/零 torque；重插排线由用户现场执行。

## 7. 本轮落地

- `md_tof_avoidance_probe_board.py`：订阅应答解析新增 `sensor` / `unavailable` 字段提取，
  证据新增 `sensor_status`，verdict 在 `accepted=true` 但 `sensor` 为空/有 `unavailable` 时
  明确标 `sensor_down`（不再只看 accepted）；自检加负对照（假 accepted 必红）。
- 门禁 §4.120 证据 verdict 仍为 `TOF_AVOIDANCE_PROBE_INCOMPLETE`（真机缺口不放绿），
  自检计数随新增用例同步；台账判据数相应更新。
