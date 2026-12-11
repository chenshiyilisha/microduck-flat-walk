# 板级 RPC 能力面只读实证：把「上游源码有」变成「板上真有/没有」

_2026-12-04 晚，触发：用户「先研究板子，多查资料」。_
_方法：一手源码定方法归属 → 按归属 socket 上板只读探测 → 负对照 + 分层判据。_
_**全程只读**：只发 JSON-RPC 只读方法，未写寄存器/配置/固件，未动音量为写类方法，`ship_verdict=NOT_SHIPPABLE` 不变。_

---

## 0. 结论速览

此前 `microduck-还能加什么功能-一手调研盘点-2026-12-04.md` 把第①层能力全标 `UNTIL_BOARD_CHECK`（当时板子离线）。本次板子在线（`192.168.50.216`），做了一次只读 RPC 能力面普查，结论：

- **13 个只读方法板上真有**：`system.info` / `system.services` / `system.pairingPin` / `net.status` / `pad.status`（configd）、`robot.skills` / `robot.health` / `robot.model` / `robot.policies` / `robot.busStatus` / `robot.safeToRestart` / `robot.modelApi` / `hello`（robotd）。
- **1 个真没有**：`robot.state`（`unknown method "robot.state"`，一手 proto 定义了但 fanhao control.48 未 dispatch）。
- **1 个问错 socket**：`detector.check` 回 `is not served by robotd`，一手 `btd/src/route.rs:795` 显示它走 BLE 路由，不是本地 socket 直连 ⇒ 判 `WRONG_SOCKET`，不下"板上无"结论。
- 负对照（假方法 `system.thisMethodDoesNotExist_9f3a`）三个版本都被拒 `METHOD_NOT_FOUND`，探测有效。

⇒ 盘点文档里的 `system.info` / `robot.skills` / `robot.health` 三件套已在板上闭环；"发声/表情"是否可路由仍需单独看 `robot.sound` / `robot.mouth`（本轮未探，属写类，不冒险）。

## 1. 一手锚点：方法归属哪个 daemon（关键，别问错窗口）

| 方法 | 归属 socket | 一手依据 |
|---|---|---|
| `robot.*` / `hello` | `/run/robotd.sock` | `control48-source/.../robotd/src/main.rs:5926-5956` match 表；兜底 `other => METHOD_NOT_FOUND("X is not served by robotd")` |
| `system.info` / `system.services` / `system.pairingPin` / `net.status` / `pad.status` | `/run/configd.sock` | `pollen-v0.15.1-full/configd/src/main.rs:453`(NetStatus) / `:472`(SystemServices) / `:495`(SystemInfo) / `:517`(PairingPin) / `:542`(PadStatus) |
| `detector.check` | btd BLE 路由，非本地 socket | `pollen-v0.15.1-full/btd/src/route.rs:795` |

**踩坑（本轮最大教训）**：第一版工具把所有方法都往 `robotd.sock` 发，把 `system.info` 等的 `"X is not served by robotd"` 误判成 `BOARD_ABSENT`。但一手 `main.rs:5950-5955` 证明这是 robotd 的**转发拒绝话术**（"你问错窗口了"），不是方法不存在。对照假方法的 `unknown method "..."` 才是真缺失。两种错误码都是 -32601，**必须读 message 文本而非只看 code**。按项目铁律「读数与算术矛盾⇒错的是读数」，证据已与判据打架，立即修判据重跑，保留 v1/v2/v3 三份证据作为订正链。

## 2. 板上真实数据（v3 证据，字节级）

证据：`.workbuddy/evidence/rpc-capability-20261204/rpc-capability-v3.json`（v1/v2 为订正前记录）。

- **system.info**：`name=duck-6a07`、`serial=c72927d8ba6070f9`、`uptime_seconds=6587`。serial 与 12-04 WebRTC 真机对拍拿到的 serial 一致，两条独立通道互证。
- **system.services**：`robotd` exe=`/opt/robot/fanhao/robotd`、version=`0.15.1`（identity 这次给出 version，注意 exe 是 fanhao 路径）；`configd`/`btd` exe=`.../0.15.1-dev.local.1791003732.g1fa8438/bin/...`、revision=`1fa84386f07884e27866411bc1ba166977bced95`（官方 1fa8438 线）；`mediad` revision=`1fa8438-feetech-media-demand.1`；`tofd` revision=官方 1fa8438；`padd.service=failed`、`updaterd=inactive`。
- **system.pairingPin**：`is_default=true`、`pin=000000` ⇒ 出厂 PIN 板上实锤（此前是源码推断 `pairing.rs:33`），家庭部署必须改。
- **net.status**：`wlan0`、`state=connected`、`ssid=我家的WiFi`、`ip4=192.168.50.216`、`mac=CC:C8:37:E3:F2:1A`、signal=82，与本机 ARP 及板级体检互证。
- **pad.status**：`driver=failed`、`pads=[]` —— 与 padd.service failed 一致，根因仍是舵机总线 reg40 15 ID 超时（`robot.health.reason`：`missing IDs [10,11,12,13,14,20,21,22,23,24,30,31,32,33,34]，rx_bytes=0`）。
- **robot.skills**：内建 `ground_pick`/`sit_toggle`；4 个覆盖技能 `roulade`(chain,duration 1.0)/`kick_left`(0.5)/`kick_right`(0.5)/`roller_stand`(5.0)，policy 路径在 `/opt/robot/feetech-ft5-r5/models/<sha>/policy.onnx` / `.../roller/standup/policy.onnx`。
- **robot.policies**：`enabled=true`、`homed=false`、`mode=walk`；7 个 slot（walk/stand=`seed-v5/alpha_stand.onnx`、sitstand/ground_pick/kick_left/kick_right/roulade=各自 sha policy）—— 与板级体检配置层读到的 walk/stand 指向一致。
- **robot.health**：`healthy=false`、`degraded=true`、`control_loop.ticks=0`、`imu.ready=false`、`bus.startup_failures=5919`（整机舵机未接的又一处量化证据）。
- **robot.modelApi**：`model_api=2`。**robot.safeToRestart**：`safe=true`。
- **hello**：回 `missing field 'api_version'`（-32602）⇒ 方法在，只是要带 params；判 `BOARD_PRESENT`（前置/参数错误也算方法存在）。

## 3. 工具与门禁

- 新工具 `.workbuddy/scripts/microduck-rpc-capability/`：`md_rpc_capability_board.py`（板侧只读探测，方法名/归属 socket 硬编码）+ `md_rpc_capability.py`（主控：指纹锚 + 口令 stdin + sftp 上传 + 分层判定 + 证据落盘 + selftest）。
- 判据口径：`OK` / `RPC_ERROR_PRECONDITION` = `BOARD_PRESENT`；`unknown method` = `BOARD_ABSENT`；`is not served by` = `WRONG_SOCKET`（需换 daemon 重探，不判缺失）；负对照非 `METHOD_NOT_FOUND` ⇒ 整份证据 `EVIDENCE_INVALID`。
- selftest **15/15**（含假方法负对照、WRONG_DAEMON 不算 ABSENT、CLI 真跑）；已接入统一门禁 `selftest_all.sh` §4.9，rc=0，工具判据 **454→469**，`ALL_SELFTESTS_PASS`。

## 4. 边界与下一步

- 本轮只读，**没有**探任何写类方法（`robot.sound` / `robot.mouth` / `robot.move` / `net.connect` 等），所以"发声/表情"能否用仍未知，按规矩写类改动/调用须用户确认。
- `detector.check` 走 btd BLE 路由，若要探需从 BLE central（手机/App）侧，不是本地 socket；`duck_detector` 训练仓不公开，模型随镜像才有。
- `robot.state` 板上确无（proto 定义但 fanhao 未 dispatch）——App 侧若依赖它需改读 `robot.health` / `robot.policies`。
- `ship_verdict=NOT_SHIPPABLE` 不变：整机舵机未接、`robot.health.healthy=false`、五项判据未过。
