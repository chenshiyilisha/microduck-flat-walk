# 本机 BLE 配网客户端：Noise_NNpsk0 移植 + 真机握手成功（2026-12-18）

_用户「试试通过蓝牙给它重新配网」→ 本机（Windows/Python）直连板 BLE 的配网客户端从零实现，真机加密握手首次打通。配网写配置因 PIN 硬前置未落地。全程默认只读握手，零 intent / 零 torque / 零物理 / 零配置写，`ship_verdict=NOT_SHIPPABLE` 不变。_

## 一、结论（一句话）

**板一直活着**：ping / USB / SSH 全不通时，BLE 广播 `duck-6a07` 正常、Noise 握手成功——翻掉了「板可能没 boot」的悬案。本机已能把 App 侧 Noise 协议栈一比一移植到 Python 并完成真机加密握手；但**配网写 `net.connect` 卡在 `system.authenticate` 的 PIN 门**（12-04 改成每机唯一、明文不落盘），需用户提供 PIN 才能继续。

## 二、重大里程碑（一手）

| 项 | 值 | 证据 |
|---|---|---|
| 板广播 | `duck-6a07` @ `CC:C8:37:E3:7C:90`，service UUID `6f5d2a10…`，RSSI −70 | 本机 bleak 20s 全量扫描（7 设备作负对照） |
| GATT read | `RPC_UUID` 首字节 = `api_version 40` | 与 App `Wire.API_VERSION=40` 契约一致 |
| Noise 握手 | INIT 48B payload / 111B frame / 6×20B chunk 写出 → 收 REPLY 48B → 握手完成 | `ble-handshake-probe-20261218.json` verdict=`HANDSHAKE_OK_NOT_AUTH_NOT_CONFIGURED` |
| PSK | 从二维码运行时解出，sha256 前缀 `beff0dee2a9e3fab`，name=`duck-6a07` 匹配广播 | 二维码 `ble-pairing/microduck_pairing_qr_duck-6a07.png` sha256 `5377ac84…` |
| 协议栈自检 | Noise 7/7（错误PSK/篡改REPLY/PSK长度负对照）+ BLE客户端 9/9（坏帧/非法类型/超长重组负对照） | `md_noise_nnpsk0.py --selftest` / `md_ble_provision.py --selftest` |

## 三、协议链（逐字一手源码，2026-12-18 查证）

来源：`microduck-android-app/core/.../`、`app/.../ble/`、`firmware/btd/src/`、`firmware/duck-ble/src/`（本地社区快照 `community-scan-20261215/Microduck-kissqy-…`）。

1. **GATT 契约**（`Wire.kt:22-23`、`GattLink.kt:9-10`、`AndroidBleGattLink.kt`）
   - service `6f5d2a10-3b47-4c8e-9a1f-2d7e8c4b6019`，RPC 特征 `6f5d2a11-…`（同一特征双向：client 写、也订阅收通知）
   - CCCD `0x2902` 写 `ENABLE_NOTIFICATION`；write type = DEFAULT（with response）
   - 连接后先 `read RPC_UUID`（首字节 = API_VERSION，促成加密配对），**不请求 MTU 协商**
2. **分帧**（`BleChunkCodec.kt`，一比一移植 `duck-ble/framing.rs`）
   - 出站固定 `FLOOR_MTU=20` 字节分块；换行是帧界，无帧头
   - 入站 96KiB 重组器，按 `\n` 切多帧，容忍 CRLF
3. **Noise 帧**（`NoiseBleFrameCodec.kt`）
   - JSON 单行：`{"_microduck_noise":1,"type":"init|reply|data","data":<base64>}`（严格 3 字段）
   - INIT = 握手首帧，REPLY = 板回应，DATA = 加密后的 JSON-RPC
4. **Noise 会话**（`NoiseNnPsk0Session.kt`，`Noise_NNpsk0_25519_ChaChaPoly_SHA256`）
   - prologue `microduck-ble-v1`，PSK 32B；`h=SHA256(协议名)`，`mixHash(prologue)`，`mixKeyAndHash(psk)`
   - initiator `start()`：`e=X25519.generate()`，mixHash/mixKey(e.pub)，`encryptAndHash(empty)` → `e.pub + ct`（48B）
   - `finish(reply)`：读对方 e.pub、mixKey、mixDH、`decryptAndHash` 验空 payload → split(initiator: send=k1,recv=k2)
   - transport nonce = `8×0 || uint32_le(counter)`（对应 noise-java `initializeKey(key,0)`）
5. **握手后命令序列**（`RobotSession.kt:223-274`、`btd/link.rs:47`、`btd/session.rs:42`）
   - **握手后第一帧必须是 `system.authenticate{pin}`**——`link.rs:47` "the first write a client makes — which is always `system.authenticate`"；`session.rs:42` "Nothing but `hello` and `system.authenticate` is served until the client proves the PIN"
   - 然后 `hello{api_version:40}` → `net.status` / `net.scan`（只读）→ `net.connect{ssid,psk?}`（写，走 configd）
   - `NetConnectParams{ssid, psk?}` 是 `deny_unknown_fields`；psk 空则不写该键；回执 `outcome=connected{ssid,ip4}|failed{reason,detail}`

## 四、踩坑与订正（一手，勿重犯）

| 坑 | 根因 | 订正 |
|---|---|---|
| Noise 自检 KAT 失败 3 次 | 测试 fixture responder 漏 `mixKey(re)`、`readEphemeral` 里 mixHash、协议名 36B>32 应 `SHA256(name)` 而非 ljust | 逐字对齐 Kotlin `respond()`；7/7 通过 |
| 握手后 `hello` 超时（无板通知回包） | 先发 hello，但板端要求首帧是 `system.authenticate`（link.rs:47） | 改为 authenticate 先行；PIN 未知故暂停 |
| Noise DATA 明文带 `\n` | Kotlin `request()` 有 `removeSuffix("\n").removeSuffix("\r")`，Noise 明文是单行 JSON | 加密前去掉换行 |
| 偶发 `disconnected`（read_gatt_char 阶段） | 板端 btd 单连接 + bonding，前一次断开后需重新协商；非协议错 | 仅握手探针稳定复现成功 3 次；真配网需重试容错 |
| ping / 端口 open 判板在线全错 | outline-tap0 VPN 劫持 + ICMP 屏蔽；SSH reset | **BLE 广播才是这块板唯一可靠在线证据** |

## 五、诚实边界

- **配网未落地**：PIN 未给出 → 未过 `system.authenticate` → 未发 `hello` / `net.connect`；WiFi 凭据 `chinags_5G`（密码仅本会话，不落盘）已就绪但**未写板**。
- **PSK 时效 UNVERIFIED**：二维码 11-28 从板上导出；12-12 刷过 F02/低电、wake-greet，若这些刷机动过 `ble-psk` 则 PSK 会失效——但本次真机握手 REPLY 验证通过，**反证当前 PSK 仍有效**。
- **PIN 值**：12-04 改为每机唯一、明文不落盘；出厂 `000000` 已失效。不盲试（错误次数有限、锁定风险），等用户提供。
- 门禁 §4.178 只验两个脚本自检 + 真机握手证据结构（离线可读，**不重连板、不验 PIN**）。
- `ship_verdict=NOT_SHIPPABLE` 不变：配网、起身重测、0x0B 断电持久性、手柄、走路位移确认均未闭环。

## 六、工具与复用

- `md_noise_nnpsk0.py`（offline，7/7）：Noise_NNpsk0 Python 移植，KAT 自检。
- `md_ble_provision.py`（board-write，9/9）：默认 `--handshake-only` 只读握手；`--probe-rpc --pin <PIN>` 读状态；`--connect-wifi --pin --ssid --wifi-psk` 写配网（需独立拍板）。PSK 运行时从二维码解出，PIN/WiFi 密码只在 argv、不进证据/日志。
- 台账 `ble-noise-offline`(142) / `ble-noise-client`(143)；CLI 84/84、MCP 55/55；门禁 §4.178 +18 判据。
- 触发词：蓝牙配网 / BLE连板 / duck-6a07 / 板子连不上WiFi / 通过蓝牙配网。

## 七、待办

1. 用户提供 6 位 BLE PIN → `--probe-rpc --status --scan` 只读确认板网络状态（UNVERIFIED 当前是否拿到实验室 IP）。
2. 用户拍板写配网 → `--connect-wifi` 配 `chinags_5G` → 读回执 ip4 → PC 侧 ping/ARP 交叉验证 MAC `CC:C8:37:E3:F2:1A`。
3. 配网成功后 SSH 老路可能恢复（若板拿到可达 IP），再续起身重测等现场项。
