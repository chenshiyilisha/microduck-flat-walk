# MicroDuck 整机：未验证项清单与下一步（2026-12-01）

> 配套文档：`docs/active/microduck-整机从零组装与调试完整教程-2026-12-01.md` §11。
> **本清单不是 PASS 清单，是待办队列。** 表中所有项当前状态均为 `UNVERIFIED` 或阻塞中；「下一步」是动作，不是结论。
> 铁律：`UNVERIFIED != PASS`、`COLLECTED != PASS`；**先落证据再改判**，先改判等于伪造。口令/PSK 只在进程内存用一次，不进 argv、文件、日志、文档、git。
> 当前判据：`live_hardware_accessed=false`、`ship_verdict=NOT_SHIPPABLE`，本清单不因写完而翻转任何一项。

---

## 0. 总览（按依赖顺序，不要跳关）

| # | 未验证项 | 当前阻塞原因 | 优先级 | 下一步一句话 | 依赖 |
|---|---|---|---|---|---|
| U01 | 主板在线且电量安全 | 板子离线（`.50.216`/`.0.11`/mDNS 全不通）；上次 6.85 V / 15%，逼近 6.6 V 关断 | **P0** | 充电到 ≥7.2 V，重插 OTG 线，用 SSH 指纹锚 + 端口负对照确认上板 | 无 |
| U02 | 真实关节名→ID 映射 | §2.1 只是参考表；`identify_joints.py` 未逐关节扳过 | P1 | 装机后逐关节扳动，把真实映射回填 ID 台账 | U01 |
| U03 | ID10 运行 mode 来源 | 其余 14 颗 mode 0 已上板裁决不返工；ID10 来源未明 | P1 | `check_registers` 统一复核 15 颗，确认 mode/ID/波特率 | U01 |
| U04 | 正式全总线验收 | 11-30 已达 15/15 **在线节点数**，但正式验收单未闭合 | P1 | 跑只读全总线扫描：15 个 ID 全应答 + ID253 无应答 + 无超时/重复 | U01、U02 |
| U05 | 抬头方向阻力来源（原「头部太重」已撤回） | 31 抬头某姿态区间有持续阻力、随起点漂移；重力归因因电流反推方法失效作废 | P1 | 先逐根断开头部线缆 + 松舵盘螺钉对照定位阻力源；再称头部质量、量力臂对照 243 g / 38.6 mm | U01 |
| U06 | `robot init` / `enable` 在 fanhao control.48 下可执行 | 切换后只验 healthy，未执行动作命令；部分源码副本没有 `enable` | P1 | 先 `robotctl robot --help` / `policy --help` 复核，再执行 `init`→`enable` | U01、U04 |
| U07 | IMU 零点真机值 / 校准三件套 | 工具链本机已验证（含负对照），真实 `home-capture.json` 未取 | P1 | 板上站 HOME 静止 ≥3 s 录 capture，本机算偏差，必要时写 `imu_mounts` 重启 | U06 |
| U08 | 站 HOME ≥30 s | 阶段 B 脚本就绪、离线自测全绿，真机未跑 | P2 | 摆正着地、手扶不托，执行 `md_stand_walk.py B`，strict 倾角 ≤3° 无 fallen/picked_up | U06、U07 |
| U09 | 低速迈步与位移跨度 | 阶段 C 未跑；odom 可能恒 0，不能作位移证据 | P2 | 推摇杆 0.14 m/s 2.5–5 s，地上标记 + 视频量前进距离 | U08 |
| U10 | BLE Noise 握手 / PIN 门 / 配网 IP 回填 | 加密 btd 已刷板、URI 已注册；手机 adb 未授权，真握手未跑 | P3 | 手机插回 adb 并授权，装包，用 **name=实机广播名** 的配对码走一遍并抓 logcat | U01、U06 |
| U11 | App 真机门禁复跑 / 真流 | 59/59 是拔线前旧结果；新版滑块视觉、全息、API skew 端到端未复验 | P3 | 按 §7 SOP 重跑 59/59 + 新增 GATT/视觉断言 + 负对照 | U10 |
| U12 | 整机活体 / 出货判据 | 舵机/IMU/结构未同时活体；无整机证据 | P4 | U01–U11 全部落证据后，一次性核 `live_hardware_accessed` / `ship_verdict` | U08、U09、U11 |

**最短通路**：U01 → U04 → U06 → U07 → U08 → U09 → U10 → U11 → U12；U02/U03/U05 与 U04 并行收口。

---

## 1. 逐项下一步

### U01 主板在线且电量安全 — P0，阻塞全部真机项

- **现状**：板子自 12-01 起离线；`192.168.50.216`、`192.168.0.11`、`microduck.local` 全不通。上次记录 6.85 V / 15%。
- **下一步**：
  1. 充电到 **≥7.2 V**（站立瞬时大电流，6.6 V 关断）。
  2. 重插线：只插 **USB 2.0 / OTG** 那个 Type-C，不插 3.0 HOST；绿灯常亮只代表 5 V，不代表启动。
  3. 先判卡路线（A 底包卡不发热点 / B kissqy `Microduck-kissqy`:8088 / C `Microduck-xxxx`:8000），再用 `WlanScan` 主动扫描（**`netsh wlan show networks` 只读缓存，不能判热点消失**）。
  4. 上板：`ping` + SSH 指纹锚 `SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s` + 端口 `22 OPEN / 9999 CLOSED` 负对照；口令**从 stdin** 读入。
- **PASS 判据**：指纹锚匹配、`22 OPEN` 且负对照 `9999 CLOSED`、串口 `fuser` 显示 robotd 独占、电压 ≥7.2 V。
- 🔴 **12-02 补强**：`robotctl health healthy=true` **不等于电压够**——一手 `HealthResult.battery` 注释 "Reported, never judged"（`duck-ipc-proto/src/lib.rs:3023-3035`）。重校预检 `md_preflight_rezero.py` 已单独判 `battery.volts ≥ 7.2`（`LOW`/`UNKNOWN` rc=2 拒绝写 EEPROM）；`Option=None` 是"未读到"不是 0 V；判据用 volts 不用 percent。开写前先 `systemctl enable --now duck-rec duck-journal` 落黑匣子，文件名按 boot_id 前 6 位索引（主板无 RTC）。出处与边界见 `microduck-借鉴经验落地-电压硬前置与掉电黑匣子-2026-12-02.md`。
- **失败回滚**：只换观测面（串口 `U-Boot→login`、DHCP/MAC、手机第二观测者），不改配置、不盲重启、不重刷卡。

### U02 真实关节名→ID 映射 — P1

- **现状**：参考表 `10–14=右腿 / 20–24=左腿 / 30–34=颈头` 来自原厂约定，未在本机逐关节扳过；三份佐证一致仍须实测。
- **下一步**：装机后跑 `identify_joints.py`，**每扳一个关节看哪个 ID 的 `pos` 跟着变**，把结果回填 `microduck-舵机ID分配台账-2026-11-22.md`。注意 `robotctl joints[]` 数组顺序是左腿优先，与 ID 顺序不同，别混用。
- **PASS 判据**：15 个关节各扳一次，ID 与关节名一一对应、无重复、无漏；台账有实测记录（不是参考表复制）。
- **负对照**：扳 A 关节时非目标 ID 的 `pos` 不应跟着变。
- **注意**：位置 `pos` 是 signed_mag，不是 u16；此时只认「随动关系」，不认绝对值。

### U03 ID10 运行 mode 复核 — P1

- **现状**：14 颗 mode 0 已按板载 `strings robotd` 裁决不返工；ID10 那颗的 mode 来源未明。
- **下一步**：`check_registers` 统一复核 15 颗的 ID / mode / 波特率；通电前先摆姿势、确认 goal=当前位置（旧 goal 会全速猛冲，已发生过欠压重启 4 次）。
- **PASS 判据**：15 颗均为目标 ID、mode 0、波特率索引 0（Feetech `0=1M`）。
- **负对照**：断电重上电后回读不变；不存在的 ID（如 99/253）无应答。

### U04 正式全总线验收 — P1

- **现状**：11-28 上半部分 9/15（正是不应答的腿 pitch/膝/踝未装），11-30 双腿接通后 15/15 在线；**在线节点数 ≠ 正式验收通过**。
- **下一步**：
  ```bash
  sudo systemctl stop robotd
  python3 tools/hd1910/servo_probe/hd1910_readonly.py --port /dev/ttyS2 --baud 1000000 --ids 10-14,20-24,30-34,200
  sudo systemctl start robotd
  ```
- **PASS 判据**：`{10–14,20–24,30–34}` 15 个全应答、无超时、无重复；ID200 返回 `01 01 00 44 4d c8 00 00` + `@56` 15 字节活姿态；电压 ≥4.8 V、温度近室温、无堵转电流。
- **负对照**：ID253 无应答。恢复后 `fuser -v /dev/ttyS2` 必须显示 robotd 重新独占（否则按 §7.4 按 `/proc/<pid>/cmdline` 取 PID `kill -9`，`pkill -x` 因 15 字符 comm 截断杀不干净）。

### U05 抬头方向阻力来源 — P1（原「头部太重」已撤回）

- 🔴 **归因订正（2026-12-01）**：原「重力坐实、装配摩擦排除」作废。① `τ=I×Kt` 把位置环工作电流当力矩电流，反推等效质量 3.1 kg / 力臂 143 mm（头部实物 <300 g，物理不可能），一手资料明确低速大扭矩区电流与输出力矩不再线性对应（含齿轮摩擦/齿隙/空载 210 mA）；② 设计重力矩峰值 0.94 kgf·cm 仅占额定 3.7 kgf·cm 的 25%，**设计余量充足**；③ 手托顺滑同时改变侧向受力/预紧/起始角度，不是重力唯一解。
- **现状（仍成立）**：31 不是机械卡死（中心行程抬头 356 步/31.3° 全 SETTLED）；抬头方向某区间有持续阻力、卡点随起点漂移（865–923）；加扭矩 500→650 位移几乎不变，继续加无意义。
- **下一步**：① 断电逐根拔头部线缆（摄像头/ToF/喇叭/舵线）复测抬头，定位哪根在抬头方向被拉紧；② 舵盘固定螺钉松 1/4 圈复测（改善=预紧问题）；③ 物理称头部总质量、量质心到 head_pitch 轴距离，对照设计基线 **243 g / 力臂 38.6 mm**（唯一能独立确认静态重力矩的方法）。
- **PASS 判据**：拔掉某根线/松某螺钉后卡点消失或显著后移、同姿态可复现 ≥3 次；或称得质量+力臂证明静态力矩接近额定。**负对照**：线缆接回、螺钉复紧后卡点回到原位，否则实验无效。
- **注意**：复位口径已纠正——`902(raw,79°)` 是**中间**位，`1922` 是后仰端；别再用 1922 当复位。详见 `microduck-舵机31抬头归因订正-数据没错推理错了-2026-12-01.md`。

### U06 `robot init` / `enable` 在 fanhao control.48 下可执行 — P1

- **现状**：主程序 healthy 已验（50 Hz、0 missed、IMU ready、4068 ticks），但从未执行动作命令；部分源码副本无 `robot enable`。
- **下一步**：
  1. `robotctl robot --help` / `robotctl policy --help` 复核命令存在——**没有就停，不自造 CLI**。
  2. `sudo robotctl policy list` 确认 stand/walk 槽位已加载。
  3. 摆好着地姿势后 `sudo robotctl robot init`（约 2 s 斜坡到 HOME，**无平衡**），再 `sudo robotctl robot enable`（这才叫站稳）。
- **PASS 判据**：`init` 关节到位（误差 ≤5°、倾斜 ≤10°）、`enable` 后策略接管且日志无 FT6/frozen/startup_failures 累加。
- **回滚**：`robot enable --off` 受控收回；Start 长按 1.5 s = HOME 刚性、策略关闭；**`relax --yes` 会倒，不是急停**。Select 不是卸力。

### U07 IMU 零点真机值 / 校准三件套 — P1

- **现状**：`capture_home.py` → `sim_home_tilt.py` → `imu_mount_fix.py` 工具链本机已验证，含负对照（gravity 改前倾 9.79° ⇒ 偏差同步 +9.79°）；真实 capture 未取，合成输入只验工具链。
- **下一步**：板上 `duck_rec.py` 正在录、站 HOME、平地、手拿开、静止 ≥3 s 录 `home-capture.json`，本机算「实测 − 应有」偏差；偏差 >1–2° 才写 `hd1910-calibration.toml` 的 `imu_mounts` 后卸力重启。
- **PASS 判据**：拿到真实 `home-capture.json`（落 evidence 目录并记 sha），算出的前后/左右偏差有明确数值；若不校，也要写明「偏差 ≤1–2°，不校」。
- **负对照**：已有合成输入的 9.79° 偏差同步测试；真机 capture 若数值恒定不随姿态变化，先怀疑录错而非校准值。
- **注意**：校零对 MJCF include 不敏感（改前/改后输出逐字节一致），别把 include 对齐当成校零通过的证据。

### U08 站 HOME ≥30 s — P2

- **现状**：阶段 B 脚本、strict 判据、离线自测（解析 8 + 判据 27 + 接线 14 + 静态守卫）全绿；真机未跑。
- **下一步**：
  ```bash
  printf '<口令>\n' | MD_HOST=<ip> "$PY" -u md_stand_walk.py B
  ```
  摆正、脚底平贴、手扶但不托，观察 ≥30 s 倾角/ fallen / picked_up / odom。
- **PASS 判据**：倾角在 ±3° 内小幅晃（一手校准后 −0.9°～+2.6°），无 fallen、无 picked_up、无 60°–90° 后仰/前扑；超阈自动 `enable --off`。
- **负对照**：`judge_tilt` 的 45° **只触发急停，不是通过线**；旧代码 `max(3°,45°)` 会让 44° PASS，已修且元负对照验证过（改坏必须让 44° 被误放行）。
- **前置**：电压 ≥7.2 V、IMU 固定牢（装歪 8.5° 曾导致 0.4 s 摔到 87°）、脚底 TPU 防滑。

### U09 低速迈步与位移跨度 — P2

- **现状**：阶段 C 未跑；项目已知 odom 可能恒 0。
- **下一步**：确认策略加载后，**0.14 m/s 推 2.5–5 s**，稳了再 0.21；脚本只采 odom 跨度/fallen，**不发明 `--velocity`**（`robotctl` 没有下发速度的命令，速度来自摇杆）。
- **PASS 判据**：无 fallen/picked_up，倾角在阈值内；**位移用地上标记 + 视频量测**或用关节角/倾角间接判断换腿。
- **12-02 借鉴补强**（fanhao 一手，非本项目实测）：优先**实体手柄或 UDP 手柄**，网页/SSH 中转按键有排队延迟（松手才动）；UDP 手柄局域网**无鉴权**，只在信任网络临时开。按键语义以本地 cheat sheet 为准（Start 长按 1.5 s=HOME；Select 松开 2–4 s=`robot.rest`，非普通卸力）。若站姿晃动/迈步发颤，再做滤波 1/1/1 vs 0.9/0.5/0.7 对照，**不预先改配置**（本地未找到我方 `action_filter` 权威字段）。出处与边界见 `microduck-借鉴经验落地-电压硬前置与掉电黑匣子-2026-12-02.md`。
- **12-02 下午多项目交叉补充**：kissqy FAQ 记「2.4 G 手柄与 Wi-Fi 干扰 → ZERO 用 5 G Wi-Fi 并确认实际频段（不只看 SSID）」；SSH 超时不能单凭这一点归因。walk 时若断联先按此排查再谈手柄链路，出处与边界见借鉴落地表 #10/#12。
- **负对照**：odom 恒 0 时脚本必须标 `UNVERIFIED`，不得 PASS/FAIL 二选一。

### U10 BLE Noise 握手 / PIN 门 / 配网 IP 回填 — P3（App 线）

- **现状**：加密 btd 已真刷上板（Noise 加密+认证所有 RPC、pairing=false）；App deep link `microduck://pair/v1` 已注册，三入口汇入 `BlePairingStore.parsePairingUri`；PC 侧只读扫到 `duck-6a07` / API_VERSION=37（App Wire=40，只记录不硬拒）。**手机 adb 未授权，真握手未跑**。
- **下一步**：
  1. 手机插回 adb，处理 `CM_PROB_PHANTOM`（Code45）⇒ **重插线**，确认 `adb devices` 已授权。
  2. `adb install -r -g` 装最新包（上次被 `User rejected permissions` 拒过，-g 自动授权也可能被拦）。
  3. 配对 URI 的 `name` **必须等于实机广播名 `duck-6a07`**（App 用 `scanRecord.deviceName` 查 PSK，写 `microduck` 取不到密钥）；PSK 只一次性 stdout 给用户，**不落盘**。
  4. 真 App 点 `duck-6a07` 走 hello→auth→READY + PIN 门 + 配网后 IP 回填，抓 logcat。
- **PASS 判据**：握手到 READY、错误 PIN 被拒、配网后 IP 在 UI 正确回填、断链→重连→自动重订阅恢复；日志无 `BLE_REQUEST_DROPPED id=1` 回归（旧「hello 必须回 serial」自造校验已翻案删除）。
- **负对照**：错误 PIN、CCCD 未开、bonding 失败必须走确定错误分支，不卡死不假绿。
- **证据**：`tools/evidence/2026-11-19-ble-api-readback/ble_api_version_single_read.json`（只闭合 API_VERSION 只读，不闭合握手）。

### U11 App 真机门禁复跑 / 真流 — P3（App 线）

- **现状**：59/59 是拔线前旧结果；此后新增阈值滑块危险区可视化、M3 弹窗/扫码、全息渲染、固件 OTA；release/lint leg 曾因 Gradle daemon JVM 崩溃标 `UNVERIFIED`。
- **下一步**：按 `microduck-安卓App-整机落地验收清单-2026-11-13.md` §7 SOP 跑：`bash tools/selftest.sh` → `JAVA_HOME=E:/软件工具/OpenJdk17 ./gradlew :app:assembleDebug --offline` → `adb install -r` → `python tools/device_ui_check.py` → **59/59**；再补 GATT 真板断言、4 滑块视觉、全息真机截图与拖动流畅度（HOLO_LOG）、release/lint 分步单跑。
- **PASS 判据**：59/59 且负对照逐条复跑（通知栏污染、不订阅零帧、断链重连）；UI 视觉项需真机截图确认，不靠文本门禁。
- **注意**：`| tail` 会吞 rc，必须 `set -o pipefail`；`clean + 三构建` 遇 JVM 崩溃时按工具链问题处理，不擅自重试。

### U12 整机活体 / 出货判据 — P4，最后一步

- **现状**：`live_hardware_accessed=false`、`ship_verdict=NOT_SHIPPABLE`。SSH 登 SBC **不等于**整机落地（舵机/IMU/结构都要活体）。
- **下一步**：U01–U11 全部落证据后，一次性核对：整机站住 ≥30 s、低速迈步位移有独立量测、真机门禁与 BLE 链路通过、IMU 零点有真值；然后才由用户签收改判。
- **PASS 判据**：每项都有落盘证据（截图/日志/断言输出 + sha）且负对照过；**本 AI 不自行翻状态**。

---

## 2. 改判规则（谁可以翻状态）

1. **先证据后状态**：每项 PASS 前必须有落盘证据路径；只有 stdout 观察而没落盘的，标 `COLLECTED`，不标 PASS。
2. **判据独立于被测值**：阈值不取自被测值；每条门禁带负对照（故意改坏必须变红）。
3. **离线产物不算真机**：离线自测全绿只证明脚本层，不证明站立/走路/校零；合成 capture 只证明工具链。
4. **真机失败就回滚到已知 healthy**：主程序回滚见教程 §7.3；站立急停见 §8.4。别在失败态上继续叠加改动。
5. **签收权在用户**：`live_hardware_accessed` / `ship_verdict` 由用户确认后改，AI 不代改。

---

## 3. 一手来源与脚本路径

- 总教程：`docs/active/microduck-整机从零组装与调试完整教程-2026-12-01.md`（§5–§11）
- 站立作业单：`docs/active/microduck-站立与迈步实测作业单-2026-12-01.md`（§0.5 假绿清单）
- 主程序切换：`docs/active/microduck-主程序切换fanhao-control48-2026-12-01.md`
- MJCF 对齐：`docs/active/microduck-MJCF两派碰撞模型验证与include对齐-2026-12-01.md`
- BLE 联调：`docs/active/microduck-App主板BLE协议联调-control43后-2026-11-19.md`
- App 验收：`docs/active/microduck-安卓App-整机落地验收清单-2026-11-13.md`
- 离线执行器：`\.workbuddy\scripts\microduck-stand-walk\`（`selftest_all.sh` / `md_stand_walk.py` / `md_stand_judge.py`，不 git add）
