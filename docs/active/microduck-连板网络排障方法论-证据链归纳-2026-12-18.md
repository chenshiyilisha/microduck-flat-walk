# MicroDuck 连板/网络排障方法论 — 证据链归纳 2026-12-18

> 一手判据：`.workbuddy/evidence/board-link-diagnose-20261218.json`（`BOARD_LINK_DIAGNOSE_OK`，6 维）。
> 省 token 入口：`md_toolbox.py --find "连板失败"` / MCP `toolbox_find`。
> 本轮**纯离线固化**，不连板、不证当前在线、不改任何网络配置；`ship_verdict=NOT_SHIPPABLE` 不变。

## 0. 为什么要有这份文档

2026-12-18 一整天在"连不上板"上反复翻案。结论散在当日日志 20 余节 + 多份证据 JSON：
AI 只读其中任一条都会答错。典型错判（每条都有实测反证）：

| 想当然 | 一手反证 | 正确做法 |
|---|---|---|
| ping 通 = 板在线 | `.254` ping 通但 TCP banner 空、SSH reset | ping/端口 open **皆不可信**，指纹才是唯一身份 |
| `.102` 是板 | ARP 命中 `192.168.1.254 ↔ cc:c8:37:e3:f2:1a`（板 WiFi MAC），`.102` MAC 是别的 | 用 MAC + hostkey 指纹锚定位，不靠猜 IP |
| 绿灯常亮 = 板挂了 | BLE 广播 `duck-6a07` 命中 ⇒ Linux 已 boot、btd 在广播 | 绿灯只证 5V，不证 boot；BLE 广播才是活体证据 |
| 有线须改 overlay + 重启 | 板上实测 `dr_mode=otg` 本就是 OTG | 只需 configfs 建 NCM gadget 绑 UDC，不重启 |
| TCP 假 open = configd 转发卡住 / 板端 rekey | 停深信服后 `.254:22` 立刻返回真 banner；第2帧根因是 nonce 字节布局 | 查 WFP 拦截层 + 逐字节核协议实现 |

## 1. 板身份锚点（一手，查证 2026-12-18）

- **hostkey 指纹**：`SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s`
  —— SSH 两条链路（WiFi `192.168.1.254` / USB `10.42.0.100`）逐字一致，与板锚一致 ⇒ 同一块板、无中间人。
- **WiFi MAC**：`CC:C8:37:E3:F2:1A`（ARP 主动扫命中 `.254`，与验收记录逐字一致）。
- **BLE MAC / 广播名**：`CC:C8:37:E3:7C:90` / `duck-6a07`，service `6f5d2a10`、RPC `6f5d2a11`。
- **非板反例**：`192.168.1.102`（MAC `38:d5:47:24:f9:27`）、`.88`/`.86`（指纹 `bpPpQtLX...`、OpenSSH_7.4、口令被拒）。
- **铁律**：指纹是唯一可靠身份。`ping`/端口 open/banner 都可被中间设备伪造，禁止据此认板。

## 2. 排查决策树（未来连板失败照做，顺序不能乱）

```
连不上板
├─ Step 1 身份层：BLE 被动扫（bleak/WinRT，20s）
│    ├─ 命中 duck-6a07 + MAC 7C:90 ⇒ 板活着、Linux boot 成功 ⇒ 往下走
│    └─ 未命中 ⇒ 先查供电/绿灯/是否无身体窗口，别在 TCP 上耗
├─ Step 2 三层可达性：ping -S <物理网卡IP> <板IP>
│    ├─ 不通 + ARP 无板 MAC ⇒ 板不在当前网段，需现场给真 IP 或换网络
│    └─ 通 ⇒ 继续 Step 3（此时绝不能说"板在线"）
├─ Step 3 传输层：TCP banner（socket.connect + recv(80)）
│    ├─ banner 空 / 瞬时 open / SSH reset ⇒ ★假 OPEN，板 sshd 未必可达
│    │    ├─ 查深信服：Get-Service aTrustNetflt_0/SfUemNetIsolate + WFP filters
│    │    │    （netsh wfp show filters 看 CALLOUT_TERMINATING）
│    │    │    ⇒ 停深信服组件对照（需用户拍板，涉安全策略）后真 banner 则坐实
│    │    └─ pktmon 本机抓不到原始包 ⇒ 不据此下结论（工具无效≠板无响应）
│    └─ 真 banner SSH-2.0-OpenSSH ⇒ 继续 Step 4
├─ Step 4 身份复核：ssh-keyscan 指纹 == lIO0pfUc... ? 不符就不是板，停手
├─ Step 5 路由层：VPN（outline-tap0）会注入比物理网卡更具体的 RFC1918 路由
│    ├─ route print / Find-NetRoute 查更具体路由 + 出接口是否为 tap0
│    └─ 处置=保留 VPN，加 /32 主机路由指向物理网关（最长前缀匹配胜出）
│        复用脚本 vpn_bypass_route.ps1（--VerifyOnly/-Rollback，需管理员，非持久）
└─ Step 6 选通道（都不依赖"板在线"这一模糊判断）：
     ├─ BLE：唯一不依赖 IP；Noise 握手→system.authenticate(PIN)→net.status/net.connect
     ├─ USB-C1 NCM：USB2.0 OTG 做网卡，VID_1D6B:0104，板 usb0=10.42.0.100 / 主机=10.42.0.1
     └─ WiFi SSH：192.168.1.254（板已连 chinags_5G 时）
```

## 3. 关键翻案链（每条都是"先猜错→一手推翻"）

### 3.1 "ping 100% 丢 / TCP 全端口 open"≠ 板离线
- outline-tap0 注入 `192.168.1.0/25`、`192.168.1.128/25` 等更具体路由指向 `2.0.0.4`，
  到板流量源地址变成 `2.0.0.1`（VPN 口）被吞 ⇒ 假 open + ping 丢（日志 09:0x-09:1x）。
- 强制 `socket.bind` 物理源 `192.168.1.209` 后扫全网段，ARP 命中 `.254` = 板 MAC ⇒ 三层真在线。

### 3.2 TCP 假 open 根因 = 深信服 WFP（不是 outline、不是板）
- 禁 tap0 前后 TCP 都假 open ⇒ NOT_OUTLINE（日志 11:33，含"禁网卡≠禁 WFP filter"局限订正）。
- 深信服 `aTrustNetflt_0`（依赖 bfe=WFP）、`SfUemNetIsolate` Running；WFP 导出 75 条 filter，
  34 条 CALLOUT（14 TERMINATING）、权重 30400 ⇒ 每个 TCP 连接交深信服 callout 裁决（日志 12:02）。
- **用户手动停深信服后** `.254:22` 立刻返回真 `SSH-2.0-OpenSSH_10.0p2 Debian-7` ⇒ 根因坐实（日志 12:08）。
- ★当前复现（13:39）：VPN 重连后深信服全套又 Running ⇒ ping 通但 SSH 又超时，同一根因复现。

### 3.3 BLE 通道翻案"板未 boot"
- 本机 Python 移植 Noise_NNpsk0（PSK 从二维码解出不落盘）+ BLE GATT 客户端，真机首连握手成功 ⇒ 板一直活着（日志 10:2x）。
- 握手后 `net.status` 超时：先猜"卡在 btd→configd 转发"、再猜"板端 rekey"，均被一手推翻。
  **真根因**：客户端 nonce 写成 `8×0‖uint32_le`，板端 snow 0.10.0 是 `4×0‖uint64_le`
  （`resolvers/default.rs:380-381`，counter 在第 4-11 字节）；n=0 时全 0 故握手+首帧过，n≥1 起落位不同 ⇒ `decrypt error`。
  改成 `b'\x00'*4 + struct.pack('<Q', n)` 后端到端打通（日志 13:1x-13:2x）。
- Kotlin 参考实现 `NoiseNnPsk0Session.kt`（southernstorm noise-java）同为规范 `4+8`，逐字节对齐。

### 3.4 有线不是"改 overlay + 重启"
- ZERO 3W **无板载 RJ45**；`end1` 是设备树存在但物理未引出的幽灵 GMAC（DMA init failed）。
- USB-C1 = USB2.0 OTG（供电+外设），USB-C2 = USB3.0 HOST（纯主机）。
- 板上 `dr_mode=otg` 本就是 OTG；根因是**从未建 NCM gadget function 并绑 UDC**。
  按 radxa-otgutils 官方 configfs 序列建 `ncm.usb0`、VID/PID `0x1d6b/0x0104`、
  `echo fcc00000.usb > UDC` 后立即 `configured`（日志 13:26，详见 USB NCM SSOT）。

## 4. 三通道对照

| 通道 | 标识 | 依赖 | 状态 | 用途 |
|---|---|---|---|---|
| BLE | `6f5d2a10/11`, `duck-6a07` | 不依赖 IP | 握手+第2帧已打通 | 唯一稳定对外通道，配网/读状态 |
| USB-C1 NCM | `USB\VID_1D6B&PID_0104` | 数据线+configfs | 已打通并持久化 | 板有线 SSH `10.42.0.100` |
| WiFi SSH | `192.168.1.254` | 板连上 chinags_5G | 已上板读状态 | 常规 SSH，受深信服/VPN 拦截影响 |

## 5. 诚实边界

- 本判据只证"排障方法论与一手锚点自洽"，**不证当前板在线、不证深信服此刻是否拦截**。
- `UNVERIFIED≠PASS`、`COLLECTED≠PASS`、`accepted≠物理动作`；ping/端口 open 不可信。
- 停深信服（公司终端策略）、写板/刷机、HOME/0x0B/上力均需独立拍板。
- 凭据（SSH 口令/BLE PIN/WiFi 密码）全程未落盘、未进日志/文档。
- `ship_verdict=NOT_SHIPPABLE` 不变。

## 6. AI 入口（省 token）

```
md_toolbox.py --find "连板失败"            # 定位本判据
md_toolbox.py --describe board-link-diagnose --brief   # 拿调用命令
md_toolbox.py --describe board-link-diagnose          # 完整 note（本方法论摘要）
md_board_link_diagnose_judge.py --selftest            # 11/11 自检
md_board_link_diagnose_judge.py --out <evidence>      # 真判（离线）
```
相关一手文档：`microduck-USB-C1有线NCM打通-2026-12-18.md`、
`microduck-本机BLE配网客户端-Noise握手成功-2026-12-18.md`、
`microduck-换网络环境重配网机制与操作-2026-12-18.md`。
