# MicroDuck 板载行为再深挖 · health 快照实证（2026-12-02）

_本轮目标：用户要求「板载行为再深挖一轮，看还有没有新的」+「按你说的，把 fold 基准 0x0B 重校零位」。_
_结论前置：**板载行为有新增一手证据**（来自一份从未分析过的真板 health 回包）；**0x0B 重校零位未执行**——板子不在线，真实硬件写操作一律不做。_

## 0. 板在线状态（先说清楚，避免误判）

| 检查 | 结果 |
|---|---|
| `ping -n 2 192.168.50.216` | 100% 丢包 |
| `md_board_discover.py`（只读、无需口令） | `FOUND_UNVERIFIED` rc=6，候选 `192.168.50.216,192.168.0.11` 两个都 ping=false、SSH 握手 `Error reading SSH protocol banner` |
| 本机网段 | WLAN=`192.168.1.205/24`，WSL=`172.26.32.1`，**都不在** `192.168.50.x`；ARP 无 192.168.50 条目 |
| 代理 | `HTTP_PROXY=http://127.0.0.1:52998`，socket 直连测试两候选 22/9999/80 全 OPEN（含负对照 9999）→ **代理劫持的假 OPEN，不是真板应答** |

⇒ `FOUND_UNVERIFIED` + ping 不通 + 端口假开 ⇒ 按执行单 §2.1 纪律**停手**：不认证、不盲连、**不写任何寄存器**。
用户随后确认「板子现在不在线」。**本轮 0x0B 重校零位未执行**，板上状态与基线一字未改。

## 1. 新增板载行为证据：一份从未分析过的真板 health 快照

来源：`.workbuddy/evidence/posture_pre/posture_pre.health.json` + `.meta.json`
抓取时间：`2026-12-01T10:29:08Z`（epoch 1796120948.99），host `192.168.50.216`，`robotctl` 0.15.1 @ `1fa8438`。
**关键时点：这是 12-01 整晚站立调试之前抓的**——它记录的是「调试前基线」，不是失败后的状态。

> `meta.json` 明写 `commands` 含 `robotctl monitor --json`，但 `frames: 0`；`posture_pre.ndjson` 是**空文件（0 字节）**。
> 这份快照只有 health，**没有 monitor 帧，因此不能判五项判据**。这正是 `COLLECTED != PASS` 的活例：文件名像证据、内容是空的。

### 1.1 core 四项（新工具 `md_health_forensics.py` 实跑 verdict=OK）

| 判据 | 板载实测 | 结论 |
|---|---|---|
| H1 IMU | `ready=true`、`stale_blocks=0`、`consecutive_stale_blocks=0` | 字段齐全且为 0 → **调试前 IMU 真健康**（不是 `ready=true` 假绿）。支持根因结论：那晚是零位/标定问题，不是 IMU 硬件失联 |
| H2 电压 | `volts=7.9675`、`percent=85.47` | 远高于 7.2 V 硬门槛 → **电源不是那晚瓶颈** |
| H3 控制环 | `achieved_hz=49.954`、`missed=0`、`ticks=28300`、`last_tick_age_ms=7` | 50 Hz 达标、无丢拍 —— 与 11-14 那次 `achieved_hz=null`/0 ticks 的 degraded 态完全不同，证明 control.48 切换后控制环正常 |
| H4 总线 | `consecutive_errors=0`、`startup_failures=0` | 无连续错误、无启动失败 → 与 R17 gate 卡在 `all_joints_fresh` 的失败态不矛盾（gate 看的是 fresh/joint error，不是 bus error） |

### 1.2 观测四项（不进 verdict，但纠正既有认知）

- **H5 `updaterd.service=inactive`**：`/run/updaterd.sock` 不存在。推送执行单里 `sudo systemctl restart updaterd` 是**真实必要前置**，不是走过场——不拉起它，`update apply` 的签名校验与健康门禁无从谈起。
- **H6 `robot.healthy=true` 但 PARTIAL**：healthy 盖不住 updaterd inactive + socket error。又一次印证「healthy=true ≠ 万事就绪」。
- **H7 服务混合来源**：`robotd` = `/opt/robot/fanhao/robotd`（version `0.15.1`、`revision=null`）；`configd/btd/tofd` = 官方 `0.15.1-dev.local.1791003732.g1fa8438` release；`padd/mediad` = `/opt/robot/feetech-ft5-r5/`。**板载实证**：控制面是 fanhao 二进制，其余是官方 dev 构建——与「控制基线 fanhao control.48；官方 daemon fork 为实验线」一致。
  - `robotd revision=null` 不是错误：固件更新预案 §4.3 已订正它是 control.43/48 的正常态（`rev unknown, not a CI build`）。版本确认靠 `deployment-info` 的 `replica-imu-verify-control.48` 文本与 sha256，不靠 revision。
- **H8 `frames=0`**：见上，这份快照**不能替代五项判据抓帧**。

## 2. 本轮新落地

- 新只读取证工具 `.workbuddy/scripts/microduck-stand-walk/md_health_forensics.py`：`--health <json> [--meta <json>]` 输出 H1–H8 判据；`--selfcheck` **18/18** 含负对照（改坏 stale/电压/missed/startup_failures/ready 必须变红）。
  - 用真实快照实跑 rc=0，core verdict=`OK`、H5=`INACTIVE`、H6=`PARTIAL`、H8=`NO_FRAMES`。
- `selftest_all.sh` 纳入新工具，工具判据 **229 → 247**；全量 `ALL_SELFTESTS_PASS` rc=0。

## 3. 仍未闭合（板离线，无法用本轮工具验证）

| 项 | 状态 |
|---|---|
| 五项判据 `fallen/gz/policy/gain/跟踪误差` | **UNVERIFIED**——只有空 ndjson，无 monitor 帧 |
| 板载真实 `zero_raw` 是否仍是样机指纹 | **UNVERIFIED**——本轮没有 calibration-status 快照 |
| R17 gate 运行时阈值、80 ms、排除嘴 | **UNVERIFIED**——需上板读 busStatus |
| 推送后的 daemon 身份切换 | **UNVERIFIED**——`update apply` 未执行 |
| `ship_verdict` | **NOT_SHIPPABLE**（未变） |

## 4. 上板后执行顺序（不变，但补两条本轮实证）

1. 连板先跑 `md_board_discover.py`，必须 `FOUND_AUTHENTIC`（指纹锚命中）——本轮 `FOUND_UNVERIFIED` 的假 OPEN 不能当连上。
2. 抓 calibration-status（`md_capture_calibration.py`）→ 确认是否仍是样机零位。
3. **fold 基准 0x0B 重校零位**（`md_rezero_0x0b.py --basis fold`）——这才是第一动作，本轮未做。
4. **新增**：开推固件前先 `systemctl enable --now updaterd` 并确认 `/run/updaterd.sock` 存在（本轮 H5 实测它默认 inactive）。
5. 生成 + 安装本机 TOML → 重新抓帧（这次必须有真实 monitor 帧，`md_verify_five` 才判五项）→ 站立 ≥30 s → 低速迈步。

_纪律：任一写操作失败先按 §11 恢复；不把「看起来站起来」当 PASS；`live_hardware_accessed` / `ship_verdict` 由用户签收才改。_
