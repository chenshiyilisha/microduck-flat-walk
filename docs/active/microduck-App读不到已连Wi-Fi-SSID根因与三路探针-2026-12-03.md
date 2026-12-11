# App 读不到已连接 Wi-Fi SSID：根因与三路探针（2026-12-03 真机闭环）

## 结论（一句话）

**不是权限缺失、不是系统脱敏、不是 NEARBY_WIFI_DEVICES 问题**：API31+ 的
`NetworkCapabilities.transportInfo as WifiInfo` 在 Android 16 + targetSdk 35 上返回
**非空占位符** `"<unknown ssid>"`，旧代码 `?.let { return it }` 直接 return，
`WifiManager.connectionInfo` 回退路径**永远不执行**。改用「逐路归一化、占位符继续回退」
后，App 读到真实 `chinags_5G`。

`ship_verdict=NOT_SHIPPABLE` 不变；本轮只动 Android 调试/配网读取链路，未碰机器人、未写寄存器。

## 一、真机证据链（iQOO Neo9 / Android 16 API 36 / targetSdk 35 / App debug v0.3.1）

| 观测 | 值 | 来源 |
|---|---|---|
| 系统层 Wi-Fi | `mWifiInfo SSID: "chinags_5G"`、`BSSID 44:76:09:9d:99:88`、`Supplicant state: COMPLETED` | `adb shell dumpsys wifi` |
| 手机权限 | `ACCESS_FINE_LOCATION=granted`、`ACCESS_COARSE_LOCATION=granted`、`ACCESS_WIFI_STATE=granted`、定位开关 on | `dumpsys package` / `LocationManager.isLocationEnabled` |
| 路 1 API31+ | `path_transport_info_raw="<unknown ssid>"` | `--cmd wifidiag` |
| 路 2 WifiManager | `path_wifi_manager_raw="\"chinags_5G\""` | `--cmd wifidiag` |
| 路 3 BSSID→扫描缓存 | `path_scan_bssid_raw="chinags_5G"`、`connected_bssid=44:76:09:9d:99:88` | `--cmd wifidiag` |
| 修复后归一结果 | `connected_ssid="chinags_5G"`、`verdict=SSID_OBSERVED` | `--cmd wifidiag` 复跑 |

**矛盾点即根因**：同一个 App、同一次调用，路 1 说 unknown、路 2/3 有真值且 BSSID 互证；
读数与算术矛盾时错的是读数——这里错的是「把非空占位符当真值」。

## 二、边界：什么是一手、什么是推断

- 一手（本机真跑）：上面表格全部字段；三路 API 的返回原样落 JSON。
- 官方资料抓取状态：`developer.android.com/reference/.../WifiInfo`、`about/versions/16/...`
  在本机网络环境 curl/WebFetch 均失败（http=000）；AOSP 镜像 tag 路径 404。
  搜索结果里 B4X 2025-08 真机帖（Android 14 + FINE_LOCATION + 定位开启才可读）与
  AOSP 9.0 变更说明（SSID/BSSID 需 FINE/COARSE + ACCESS_WIFI_STATE + 定位开）为二手佐证，
  **不作一手引用**。本结论不依赖这些资料——仅依据本机三路独立观测与 BSSID 互证。
- 未验证：Android 官方是否在 API36 有意让 transportInfo 返回占位符。按项目铁律标「推的」，
  不影响修复正确性（无论原因如何，占位符都不能当真值）。

## 三、改动（3 个文件）

1. `app/src/main/kotlin/io/microduck/app/MainActivity.kt`
   - `readConnectedSsid()` 改为**三路逐路归一化**：transportInfo → WifiManager.connectionInfo
     → 连接 BSSID 匹配 `scanResults`；`norm()` 把 `<unknown ssid>` 与 `WifiManager.UNKNOWN_SSID`
     统一当未读到，占位符继续走下一路。
   - 注释写明 2026-12-03 真机根因，防回潮。
2. `app/src/debug/kotlin/io/microduck/app/AiDebugReceiver.kt`
   - `doWifiDiag()` 从「两路 `?:` 短路」改为三路独立观测，新增
     `path_transport_info_raw` / `path_wifi_manager_raw` / `path_scan_bssid_raw` /
     `connected_bssid` 四个原始字段；`connected_ssid` 用归一化后的值。
   - 新 verdict：`SSID_OBSERVED` / `PERMISSION_MISSING` / `LOCATION_OFF` /
     `SSID_MASKED_BY_SYSTEM`（权限定位齐全但 API 全回占位符）/ `SSID_UNAVAILABLE`。
   - 旧版把 `"<unknown ssid>"` 判成 `SSID_OBSERVED` 是**假绿**，已修。
3. 门禁：
   - `tools/check_net_provisioning.py` 新增 3 条守卫（第一路归一、回退归一、第三路交叉验证）
     + 2 条真负对照；selftest **20/20**（原 18）。
   - `tools/check_ai_debug_extended.py` 新增 7 条守卫 + 4 条真负对照；selftest **17/17**（原 13）。
   - 守卫自身先出现一次假绿：note 文案含 `SSID_MASKED_BY_SYSTEM`，改坏 verdict 分支仍过；
     改为单独提取 verdict when 块后负对照生效——又一次「守卫自己也要负对照」实证。

## 四、复现与回归

```bash
# 真机三路诊断（只需 adb）
python tools/ai_debug_bridge.py --serial 10CE3T12D40011F --cmd wifidiag
# 静态门禁
python tools/check_net_provisioning.py --selftest   # 20/20
python tools/check_ai_debug_extended.py --selftest  # 17/17
# 编译安装（重装后必须 force-stop + start，否则旧进程持旧 dex 广播无回包）
export JAVA_HOME="E:/软件工具/OpenJdk17"
./gradlew :app:assembleDebug --rerun-tasks
adb -s <serial> install -r app/build/outputs/apk/debug/app-debug.apk
adb -s <serial> shell "am force-stop io.microduck.app; am start -n io.microduck.app/.MainActivity"
```

**构建坑**：增量 `assembleDebug` 两次报 BUILD SUCCESSFUL 但 APK 时间戳未变（14:24 旧包），
`--rerun-tasks` 才真重打包（14:50/14:52）。以后「改了源码没生效」先看 APK mtime。

## 五、对 AI 控制 App 能力边界的影响（回答用户问题）

**当前 AI 能直接控制 App 的调试面，但还不能"完全控制"App**：

- 已有（debug 变体专属 Receiver + adb 显式广播，免截图）：
  `help/status/scan/connect/mock/disconnect/monitor/gatttrace/rootcause/wifidiag/snapshot` +
  `rpc`（**只读白名单** 9 个方法），今天新增三路 SSID 诊断。
- 明确不能：写类/运动类 RPC（`robot.move/enable/loadPolicy/net.connect/...` 在
  `AiDebugPolicy.FORBIDDEN_METHODS`）；任意点击/输入/UI 导航；release 包无此组件。
- 返回值永远是 `COLLECTED_ONLY_NOT_PASS`，不产出验收结论。
- 结论：**调试效率已接近完全可控（状态/诊断免截图），但"完全控制 App 任意操作"没有实现**。
  如需下一步扩展，应显式设计「受限写命令白名单」并逐条真跑负对照，不直接放开 RPC。
