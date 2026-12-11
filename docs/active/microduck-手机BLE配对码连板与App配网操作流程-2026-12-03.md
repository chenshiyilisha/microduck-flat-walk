# MicroDuck 手机 BLE 配对码连板 → App 配网 → 读 IP 操作流程

_2026-12-03 整理。目的：板子换网络环境后不在已知网段，用手机经 BLE 直连板子，再用 App 给板子配新 WiFi，拿到新 IP 后继续 ToF 触点测试。_

---

## 0. 先分清三样东西（最容易混）

| 名称 | 干什么 | 载体 | 本流程用不用 |
|---|---|---|---|
| **BLE 配对码**（本文主角） | 让手机 App 通过蓝牙**连上板子**，握手 Noise NNpsk0 加密 | 一张二维码 PNG，内含 `microduck://pair/v1?serial=&name=&psk=<64hex>` | ✅ 用 |
| **配网热点 `Microduck-kissqy`** | 板子**首次开机**自己开的 WiFi AP，手机连上后访问 `http://10.42.0.1:8088` 配家里 WiFi | 板子发的热点（SSID/密码/网页见一手源 §9.1 与镜像分析 §2；**明文不在此复写**） | ❌ 本流程不用（板子已配过网，AP 按设计不再发） |
| **ToF 测试脚本** | 拿到 IP 后验证传感器 | `.workbuddy/scripts/microduck-tof-wire/md_tof_touch.py` | 拿到 IP 后再跑 |

> 之前的"配对码"没丢：`PairScanActivity` + `BlePairingStore.parsePairingUri` 功能代码一直在（2026-11-21 M3 重构落地）。它从一开始就是 **BLE 配对**用，不是给板子连 WiFi 用。

---

## 1. 配对码二维码（已验证可用）

- 固化文件：`.workbuddy/evidence/ble-pairing/microduck_pairing_qr_duck-6a07.png`
  - sha256 `5377ac84d58376bbb1346a8b26d04a8536f75eafd479cd4e8ee23ed749608c56`
  - 来源：2026-11-28 从板上 `/etc/credstore.encrypted/ble-psk`（root 0600）解密后本地生成，原图 `E:/tmp/microduck_pairing_qr.png`
- 2026-12-03 反向解码复核（zxingcpp）：scheme/host/path 全对、`fields={serial,name,psk}`、`serial=name=duck-6a07`、psk 为合法 64 位 hex。**PSK 值未打印、未写文档、未落盘，只在 PNG 像素里。**
- 生成脚本：`E:/tmp/md_provision_psk.py`（依赖板子在线解密 PSK）；解码复核用 `.venv-mjlab` 里的 `segno` + `zxingcpp`。

🔴 **`name` 必须等于实机广播名**：本项目实机是 `duck-6a07`。11-21 曾因写成 `name=microduck` 导致 App 按广播名查不到 PSK，已订正。换机器/重刷广播名后必须重新生成码。

---

## 2. 操作步骤（手机侧，需手动）

前提：手机已装 MicroDuck App（含 11-21 M3 扫码功能）、开了蓝牙，且**手机连着准备给板子用的那个 WiFi**（App 的"取手机网络"会自动读当前 SSID）。

### 第 1 步：扫码导入配对码
1. 打开 App → 设置页 → 蓝牙面板
2. 点 **"扫码导入配对码"**，扫第 1 节那张二维码
   - 扫码不可用时用 **"手动输入"** 粘贴同一串 URI
3. 三条入口（扫码 / 手动 / 调试注入）统一走 `BlePairingStore.parsePairingUri` 解析并存入 `EncryptedSharedPreferences`（`microduck_ble_pairings`）
4. 校验：格式错（scheme/host/path 不符、字段不全、psk 非 64hex）会提示"配对码无效"

### 第 2 步：BLE 连板子
1. 蓝牙面板扫描，找到 **`duck-6a07`** 点连接
2. App 按 `findByAdvertisementName` 用广播名取对应 PSK → Noise NNpsk0 握手 → `system.authenticate`（PIN 门）
3. 连上标志：会话 READY。**BLE 直连不依赖 IP，板子在不在这个 WiFi 都行**，但板子必须通电且 btd 在广播
4. 🔴 若握手失败：`serial` 只是 PSK 归属标签，不参与 wire 身份校验（11-21 已修掉错误的 `HelloResult.serial` 硬校验）；失败通常是 PSK 与板上不一致或 btd 没在广播 → 需板子在线重新生成配对码

### 第 3 步：App 里给板子配 WiFi
1. 设置页 → **"Wi-Fi 配网"** 卡片（常驻，不是一次性向导）
2. 点 **"刷新"** 看板端 `net.status`（当前连接 / SSID / 信号 / IPv4）和 `net.scan`（附近网络列表，点一项只自动填 SSID、**不碰密码框**）
3. SSID 来源三选一：
   - 点附近网络列表项（推荐）
   - 点 **"取手机网络"**（读手机当前 WiFi 名，需定位/WiFi 权限；读不到会提示手填）
   - 手填（兜底）
4. 密码栏填目标 WiFi 密码（可空，开放网）
5. 点 **"连接网络"** → 二次确认弹窗（含明文/安全传输提示 + 目标 SSID）→ 确认
6. 链路：`net.connect` 走 **BLE → configd**（授权与配网都不经过 updaterd；11-18 一手核证），密码只在 Noise 会话里发送，不落日志/文档

### 第 4 步：读新 IP
1. 配网成功后点 **"刷新"**，`net.status` 里 `当前连接 · connected · <SSID> · IPv4 <地址>` 就是板子新 IP
2. 板子自报 + 外部观测交叉验证更稳：PC 侧 `ping <IP>` / ARP 应能对上板子 MAC（历史 MAC `CC:C8:37:E3:F2:1A`）
3. 把 IP 回报给助手，继续后续 ToF 测试

---

## 3. 失败排查速查

| 现象 | 原因 | 处理 |
|---|---|---|
| 扫码提示"配对码无效" | URI 格式/字段/psk 长度错 | 重新扫第 1 节那张图；或手动粘贴完整 URI |
| 扫不到 `duck-6a07` | 板子没通电 / btd 没广播 / 手机蓝牙没开 | 物理确认板子供电、重启板子；历史出现过广播名缓存失效 |
| 握手失败 | PSK 与板上不符（换机/重刷/重新配网） | 板子在线时从 `/etc/credstore.encrypted/ble-psk` 重新解 PSK、生成新码 |
| 连上但配网卡片"尚未查询" | 没点刷新 / configd 未应答 | 点"刷新"；仍不行则 SSH 登板查 configd 状态 |
| SSID 读不到 | 权限不足 / 手机未连 WiFi / Android 13 限制 | 开定位权限或手填 SSID |
| 配网后 IP 没变 | 连到旧网络 / 未真正写成功 | 看 `net.status` 的 state+ssid，用 ping/ARP 独立复核 |

---

## 4. 实跑结果（2026-12-03 09:24，已打通）

### 4.1 手机无线 adb 连接

固定 5555 端口在 Android 11+ 被拒（动态端口）。改用 USB 先连、再切 TCP：

```bash
ADB=/d/adb/platform-tools/adb
$ADB devices -l                                  # USB: 10CE3T12D40011F model:V2338A (iQOO Neo9)
$ADB -s 10CE3T12D40011F shell ip -f inet addr show wlan0   # inet 192.168.1.199/24
$ADB -s 10CE3T12D40011F tcpip 5555               # restarting in TCP mode port: 5555
$ADB connect 192.168.1.199:5555                  # connected
# 拔 USB 后仍在线；daemon 重启时需重新 adb connect（工具已自动处理）
```

### 4.2 BLE 连板子（实跑成功）

- App 扫描**找到 `duck-6a07`**（-47 dBm，服务 UUID 命中）⇒ 广播/扫描正常，之前"连不上"不在扫描环节
- 点击连接后 GATT 写入全部 `status=0`，界面从 MOCK 切到 **BLE**「已连接 · duck-6a07 · 后台保活」
- 通过 BLE RPC `net.status` 读到板子当前 IP：**`192.168.1.102`**（MAC `CC:C8:37:E3:F2:1A`，SSID `chinags_5G`）
  - 独立复核：PC 的 ARP 缓存里 `192.168.1.102 → cc-c8-37-e3-f2-1a`，两条独立链一致
- 结论：配对码二维码有效、PSK 与板子当前一致、Noise 握手 + `system.authenticate` 全过

### 4.3 AI 直接控制 App（免截图）

App debug 版内置 `AiDebugReceiver`，PC 侧桥接工具 `microduck-android-app/tools/ai_debug_bridge.py` 已修好无线适配：

```bash
cd /e/WorkBuddy/2026-10-23-08-26-15/microduck-android-app
python tools/ai_debug_bridge.py --precheck --serial 192.168.1.199:5555
python tools/ai_debug_bridge.py --cmd status   --serial 192.168.1.199:5555
python tools/ai_debug_bridge.py --cmd scan     --serial 192.168.1.199:5555
python tools/ai_debug_bridge.py --cmd connect  --serial 192.168.1.199:5555 --arg CC:C8:37:E3:7C:90
python tools/ai_debug_bridge.py --cmd rpc      --serial 192.168.1.199:5555 --method net.status
python tools/ai_debug_bridge.py --cmd rootcause --serial 192.168.1.199:5555
python tools/ai_debug_bridge.py --selftest     # 25/25（含负对照），不碰 adb
```

今日修复三处（都加了负对照、自检 25/25）：
1. `device_online()`：`adb -s <serial> devices` 是无效用法（回空）⇒ 列表恒用 `adb(None,"devices")` 再做文本判定
2. `ensure_adb_device()`：daemon 每命令重启导致 WiFi 连接丢失 ⇒ `host:port` serial 自动 `adb connect`
3. `precheck()`：`dumpsys package` 查不到动态Receiver（误报 ABSENT）⇒ 改行为判据（真发 help 广播看 rid 回包）

命令白名单与 RPC 只读白名单以 `core/.../AiDebugPolicy.kt` 为单一权威，Python 侧正则读取不硬编码；所有返回 `COLLECTED_ONLY_NOT_PASS`，**不产出 PASS**。

### 4.4 状态与边界

- 会话内部 `SessionHolder.kind` 仍显示 `MOCK`（界面已 BLE）——`status/rootcause` 的 `transport_kind` 字段与 UI 不同步，但 RPC `net.status` 读到了真实板子数据，证明链路是真的。**这是待查的观测差异，不当作连接失败。**
- ToF 焊线/触点测试仍 `UNVERIFIED`：板子 IP 已拿到（`192.168.1.102`），下一步跑 `md_tof_touch.py`。
- `ship_verdict=NOT_SHIPPABLE` 不变。

## 5. 一手依据

- 配对 URI 格式与校验：`microduck-android-app/app/src/main/kotlin/io/microduck/app/ble/BlePairingStore.kt:29-46`
- 扫码入口：`PairScanActivity.kt`、`BleConnectPanel.kt:182-185`（"扫码导入配对码"/"手动输入"）
- 配网卡片文案与链路：`MainActivity.kt:1564-1692`（"Wi-Fi 配网"/"刷新"/"取手机网络"/"连接网络"）、`:2248-2273`（net.status 渲染）
- A2 配网授权链（`net.connect → configd`）、BLE 白名单：`.workbuddy/memory/2026-11-18.md` 一手核证
- 配对码生成/PSK 落板位置：`.workbuddy/memory/2026-11-28.md`、`E:/tmp/md_provision_psk.py`
- 首启热点（本文未用，仅备查）：`.upstream/fanhao-master-20261202/docs/HD1910-20261012-kissqy镜像R1分析.md` §2/§7

---

## 6. ToF 触点测试准备（2026-12-03 09:32，只读）

板子新 IP `192.168.1.102`，准备做 `md_tof_touch.py` 前的只读体检：

| 项 | 结果 | 判据 |
|---|---|---|
| ping / SSH 22 | 通（0% 丢包，SSH_22_OPEN） | PASS |
| SSH host key 指纹 | `SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s` = 锚 | PASS（未连错机器） |
| `tofd` / `robotd` | 都 `active`；tofd SubState=running，09:06:17 起 | PASS |
| `/run/tofd/tof.sock` + `identity.json` | 存在；identity v0.15.1 @ `1fa8438` | PASS |
| 工具自检 `selftest_touch.sh` | 11/11 判据 + runner CLI + 静态守卫，`ALL_TOUCH_SELFTESTS PASS` | PASS |
| **I²C3 枚举（sudo i2cdetect -y 3）** | **只有 `0x18`(UU, codec) 与 `0x6a`(IMU)，无 `0x52`(ToF)** | **待查：ToF 未在总线上** |
| 凭据解析 | 口令在 md 里用反引号包裹，正则须取反引号内 12 字符（含反引号会 14 字符→认证失败） | 已记坑 |

结论：软件链、服务、工具、凭据全部就绪；**ToF 硬件尚未在 I²C3 上枚举到 0x52**，先查 J5 接线/供电/焊点，再跑触点测试。触点测试判据不能因「服务在跑」而判 PASS——必须真出现 `0x52` 且 tofd stream 有有效帧。

`ship_verdict=NOT_SHIPPABLE` 不变；ToF 仍 `UNVERIFIED`。
