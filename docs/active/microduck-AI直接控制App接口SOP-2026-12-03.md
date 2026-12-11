# MicroDuck「AI 直接控制 App」接口 SOP（免截图调试）

_2026-12-03 09:29 实跑固化。目的：让 AI 用一条命令读 App/板子状态与控制 BLE 连接，不再靠 uiautomator 猜屏幕、每次截图。_

_铁律沿用：`COLLECTED_ONLY_NOT_PASS`、`UNVERIFIED != PASS`、`ship_verdict=NOT_SHIPPABLE`。本接口只回观测值，不产出验收结论。_

---

## 1. 一句话用法

```bash
cd /e/WorkBuddy/2026-10-23-08-26-15/microduck-android-app

# 前置检查（debug Receiver 是否可用、设备在线）
python tools/ai_debug_bridge.py --precheck --serial 192.168.1.199:5555

# 常用（--serial 电话无线 adb 地址；--timeout 等回包秒数）
python tools/ai_debug_bridge.py --cmd status     --serial 192.168.1.199:5555
python tools/ai_debug_bridge.py --cmd rootcause  --serial 192.168.1.199:5555
python tools/ai_debug_bridge.py --cmd gatttrace  --serial 192.168.1.199:5555
python tools/ai_debug_bridge.py --cmd scan       --serial 192.168.1.199:5555
python tools/ai_debug_bridge.py --cmd connect    --serial 192.168.1.199:5555 --arg CC:C8:37:E3:7C:90
python tools/ai_debug_bridge.py --cmd rpc        --serial 192.168.1.199:5555 --method net.status
python tools/ai_debug_bridge.py --cmd wifidiag   --serial 192.168.1.199:5555
python tools/ai_debug_bridge.py --cmd snapshot   --serial 192.168.1.199:5555

# 工具自检（含负对照，不碰 adb）
python tools/ai_debug_bridge.py --selftest       # 25/25
```

返回是单行 JSON（stdout），用 `| python -c "import json,sys;..."` 直接取字段，无需读图。

---

## 2. 链路结构（为什么能免截图）

```
AI / shell
  └─ python tools/ai_debug_bridge.py
       ├─ adb shell am broadcast -n io.microduck.app/.AiDebugReceiver
       │    --es rid <uuid> --es cmd <cmd> [--es arg/method/params_json]
       └─ adb logcat -s MicroDuckAiDebug   →  按 rid 捞唯一一条 JSON 回包
```

- App 侧：`app/src/debug/kotlin/io/microduck/app/AiDebugReceiver.kt`，**只在 debug 变体存在**（release 刻意不含）。
- 单一权威：`core/src/main/kotlin/io/microduck/app/core/AiDebugPolicy.kt` 定义 TAG / COMPONENT / ACTION / EXTRA_* / COMMANDS / 只读 RPC 白名单；Python 侧**正则读取源码**，不另写一份常量，避免两条链漂移。
- 固定 `-f 32`（FLAG_INCLUDE_STOPPED_PACKAGES），App 被 stopped 也能唤。
- 结果只写 Logcat，**不开端口、不加权限、不建 socket**。

## 3. 命令与参数

| cmd | 作用 | 附加参数 |
|---|---|---|
| `help` | 列命令/只读方法/禁止方法 | — |
| `status` | 会话态、kind、note、link、API 版本 skew、帧率、电量 | — |
| `rootcause` | 连接失败聚合诊断（会话/lastError/GATT轨迹/板端logs提示） | — |
| `gatttrace` | GATT 环形轨迹 + 最近建链失败原因 | — |
| `scan` | BLE 扫描候选（含 name/address/rssi/matched_by） | `--es arg <ms>` ≤20000，默认 3000 |
| `connect` | 建立 BLE + Noise 握手 + HELLO/AUTH | `--arg <MAC>` **公共地址** |
| `rpc` | 只读 JSON-RPC 方法 | `--method <name>` `--params-json <JSON>` |
| `wifidiag` | 手机 SSID/定位开关/权限诊断 | — |
| `monitor` | 只读硬件监控（温度/电量/通信/异常部位） | — |
| `snapshot` | 会话+监控+网络+更新聚合快照 | — |
| `mock` / `disconnect` | 切 MOCK 源 / 断开 | — |

只读 RPC 白名单（越界直接拒）：`system.info`、`robot.health`、`robot.policies`、`robot.model`、`robot.modelApi`、`robot.remoteSessionActive`、`net.status`、`update.status`、`system.logs`。
明确禁止：`robot.move`/`robot.do`/`robot.enable`/`net.connect`/`system.authenticate` 等写操作——**本接口不能驱动机器人动作**，那是另一条证据链。

---

## 4. 2026-12-03 实跑固化（四个坑，全是真的）

### 坑 1：`adb -s <serial> devices` 恒回空

`-s` 只能配 device 级子命令（shell/logcat），配 `devices` 无效 ⇒ 旧 precheck 在纯 WiFi 下永远报 `NO_ONLINE_ADB_DEVICE`。
修复：新增 `device_online()`，列表恒用 `adb(None,"devices")`，再做文本判定。负对照：offline/不存在/只有表头 3 条必须红。

### 坑 2：daemon 每次命令重启 ⇒ WiFi 连接丢失

本环境每条 adb 命令后 `tcp:5037` daemon 被重置，`adb connect` 的连接随之失效。
修复：`ensure_adb_device()` 对 `host:port` serial 自动 `adb connect`，再做在线判定。

### 坑 3：`dumpsys package` 查不到 Receiver ⇒ 误报 ABSENT

真机 debug APK 里 Receiver 存在且广播可用，但 dumpsys 的 Receiver Resolver Table 只列 `androidx.profileinstaller`。
修复：`precheck()` 改**行为判据**——真发一条 `help` 广播，看有没有带本 rid 的结构化回包（`probe_help()`）。

### 坑 4：🔴 `connect` 必须传公共地址，不能传扫描返回的随机广播地址

- `scan` 返回 `duck-6a07 @ 06:71:9B:44:F7:BB`（随机广播地址，每次变）
- 用它 `--cmd connect --arg 06:71:9B:44:F7:BB` ⇒ **`BLE_GATT_CONNECT_TIMEOUT`**（session_state=FAILED）
- 用公共地址 `--cmd connect --arg CC:C8:37:E3:7C:90` ⇒ **`ok=true, phase=result, session_state=READY`**

判据：系统级 `dumpsys bluetooth_manager` 里连上的对端是 `xx:xx:xx:xx:7c:90[public]`，与 scan 的随机地址不是一回事。
**结论：scan 用来确认板子在广播（看 name / matched_by=服务 UUID），connect 的 `--arg` 用公共地址 `CC:C8:37:E3:7C:90`。** 换机器/重刷后公共地址要重新从系统日志或配对记录确认，不要照抄。

### 观测差异（待查，不等于失败）

- AI 接口 `status`/`rootcause` 的 `transport_kind` 显示 `MOCK`，但界面已切 BLE、RPC `net.status` 读到真实板子数据（`192.168.1.102`）。
- `gatttrace` 有时 `trace_len=0`（链路已 close），但 RPC 仍通。
- 结论：**以 RPC 实测数据为准**；字段不同步记为观测差异，不判连接失败，也不判 PASS。

---

## 5. 前置：手机无线 adb 怎么来的（Android 11+ 无固定 5555）

固定 5555 被拒（目标计算机积极拒绝），mDNS 无广播。走 USB 过渡：

```bash
ADB=/d/adb/platform-tools/adb
$ADB devices -l                                   # USB: 10CE3T12D40011F model:V2338A (iQOO Neo9)
$ADB -s 10CE3T12D40011F shell ip -f inet addr show wlan0   # inet 192.168.1.199/24
$ADB -s 10CE3T12D40011F tcpip 5555                # restarting in TCP mode port: 5555
$ADB connect 192.168.1.199:5555                   # connected
# 拔 USB 后纯 WiFi 仍在线；daemon 重启时桥接工具自动重连
```

详见 `microduck-手机BLE配对码连板与App配网操作流程-2026-12-03.md` §4。

---

## 6. 边界与禁止

1. 本通道**只回观测值**，所有返回带 `evidence=COLLECTED_ONLY_NOT_PASS`；不得据此写 PASS。
2. 不开放写操作白名单；`robot.move`/`net.connect` 等禁止，避免 AI 误驱动真机。
3. `scan` 结果过大会被工具拒收 `RESULT_TOO_LARGE`（Logcat 单条上限 3200 字符）——这是**保护性拒绝**，不是扫描失败；缩短窗口或改读 `candidates`/单个 duck 项。
4. debug 变体专属；release APK 无此 Receiver，需装 debug 包。
5. 工具自检 25/25 是**静态+负对照**，不等于真机通过；真机以 `--precheck ok=true` + 实际 RPC 回包为准。

## 7. 一手依据

- App 通道实现：`microduck-android-app/app/src/debug/kotlin/io/microduck/app/AiDebugReceiver.kt`（dispatch/help/status/scan/connect/rpc/gatttrace/rootcause/wifidiag/snapshot）
- 单一权威常量与白名单：`microduck-android-app/core/src/main/kotlin/io/microduck/app/core/AiDebugPolicy.kt`
- PC 桥接工具：`microduck-android-app/tools/ai_debug_bridge.py`（今日修 3 处 + 自检加 6 条负对照）
- 扩展门禁：`microduck-android-app/tools/check_ai_debug_extended.py`
- BLE UUID/Noise 流程：`core/.../Wire.kt`、`BleTransport.kt`、`AndroidBleGattLink.kt`（由 Explore 只读核证）
- 实跑证据：`microduck-手机BLE配对码连板与App配网操作流程-2026-12-03.md` §4、`.workbuddy/evidence/phone-{screen,scan,connect,wifi}-20261203.png`
