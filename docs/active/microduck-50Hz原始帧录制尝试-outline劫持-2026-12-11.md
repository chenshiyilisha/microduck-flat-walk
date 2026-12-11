# 50Hz 原始帧录制尝试与 IMU 一致性判定（2026-12-11）

## 目标
用户要求："先录一份 50Hz 原始帧，把 IMU 一致性判据跑一遍"。这是 12-11 早些时候固化的
`md_imu_gyro_consistency_judge.py` 的真机闭环步骤——历史 monitor 帧不含
`imu.gravity/gyro`，只有 `duck_rec.py` 的 50Hz 原始帧才能真判 `dg/dt = −ω × g`。

## 结论：真机录制 BLOCKED（板离线），未假造帧

### 网络诊断（只读，未改任何系统配置）
- SSH 连接 `192.168.50.216:22`：paramiko 报 `Error reading SSH protocol banner[WinError 10054]`
  （远程强制关闭）。原生 socket 5 次重试 TCP 能连但 banner 全空（`NOBANNER`, `b''`），
  不可达对照 IP `192.168.50.99` 为 `TimeoutError`。
- 根因（一手路由表）：本机 `outline-tap0`（接口 18，地址 2.0.0.1）持有指向 `2.0.0.4`
  的路由，覆盖 `192.0.0.0/9`——**包含板的 `192.168.50.216`**。`Find-NetRoute` 证实到板的
  出口是接口 18（VPN 隧道），不是 WLAN。默认路由本身正常（WLAN `192.168.1.1`），
  本机 WLAN IP=`192.168.1.74`，与板 `192.168.50.x` 也不同网段。
- 这正是长期记忆记过的坑："outline 退出后网络才真恢复""TCP22 OPEN 是代理假 OPEN"。
  TCP 假 OPEN 是 VPN 隧道响应，SSH banner 拿不到 ⇒ 板不可达。

### 用户处置
询问后用户明确："板子现在不在线"。故本次不录帧、不连板、不发任何 intent。

### 未假绿的诚实证据
- 扫全部历史 `*.ndjson`：**无一帧**含 `imu.gravity/gyro`（全是 monitor 快照）。
- 用现有 `frames-standpolicy-30s.ndjson`（269 帧）跑判据：
  `UNVERIFIED_FIELD_MISSING PASS 0 FAIL 0 UNVERIFIED 3`——`fields_present` /
  `unphysical_rate` / `capture_resolution` 全 UNVERIFIED，不判正常也不判故障。
  证据 `.workbuddy/evidence/imu-gyro-attempt-20261211.json`。

## 已固化（板一上线即可用）
- 新工具 `md_duck_rec_capture.py`（`microduck-rpc-capability/`，access=board-read）：
  - 复用 `md_board_runner` 的凭据加载（口令仅进内存，不进 argv/日志/证据）+ hostkey 指纹锚。
  - 采集器本体 = `evidence/wuxianguanghe-contrast-20261211/onboard/duck_rec.py`（上游逐字锚，
    已核对只用 `robot.subscribe`、只 keep 状态字段、零 intent/torque/寄存器写）。
  - sftp 上传采集器 → 板上录制 N 秒 → sftp 回传 NDJSON → 本地统计帧数/字段覆盖/间隔 p95。
  - selftest 11/11，含采集器只读性核对（uses_subscribe / no_intent / no_register_write）与
    shell 注入负对照。
  - 使用：`PY -u md_duck_rec_capture.py --secs 15 --out FRAMES.ndjson`，录完：
    `PY -u md_imu_gyro_consistency_judge.py --frames FRAMES.ndjson --out OUT.json`。
- 门禁 §4.71（selftest 11，离线可跑）、台账 `duck-rec-capture`（24→25）、Skill 同步；
  全量门禁 `ALL_SELFTESTS_PASS rc=0`，判据 1982→1993。

## 板上线后怎么做
1. 先让本机到板的 SSH 走真实网卡：退出 Outline VPN（历史已验证恢复），或确认板已换到
   本机可达网段并给新 IP。**不要**让 `outline-tap0` 继续劫持 `192.0.0.0/9`。
2. SSH banner 验证通过（不再假 OPEN）后，跑 `md_duck_rec_capture.py --secs 15`。
3. 确认回传帧 `with_frames>0` 且 `t_p95_ms≤20`，再跑 `md_imu_gyro_consistency_judge.py`。
4. 真判若 `IMU_POSE_UNPHYSICAL`（>1% 帧 ω×g 不一致 >5°），才说明这台板存在
   kissqy 记录的那类"姿态撒谎"根因；`IMU_POSE_CONSISTENT` 则排除该根因。

## 边界
零写板、零 intent、未提交。`ship_verdict=NOT_SHIPPABLE` 不变；物理门（摆姿+0x0B 零位重校、
授权上力）仍关。上游 gyro 模式的成功是它那块板的证据，非我方结论。
