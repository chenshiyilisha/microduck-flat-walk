# App 真机调试后核查 + 板 IP 默认值纠错 — 2026-12-18

> 一手判据：`.workbuddy/evidence/app-board-ip-fix-20261218.json`（`APP_BOARD_IP_OK`，6 维，10/10 自检含 8 负对照）。
> 省 token 入口：`md_toolbox.py --find "app要更新吗 板IP默认值"`。
> 本轮**纯离线只读源码核对 + 3 处 App 源码纠错**，编译/真机 App 端到端仍 `UNVERIFIED`；`ship_verdict=NOT_SHIPPABLE` 不变。

## 0. 用户问题与诚实结论

用户 14:23 问"这些天调试真机后，App 有什么需要调整更新的吗"，14:26 拍板"全改"。

**核查结论分两层：**
1. **协议层真机验证全部正确、无需改**：nonce 布局、握手顺序、`net.status` 字段、API 版本、SSID 占位符坑、链路类型同步、低电告警——这些此前都已按真机结论修好或本就正确（见 §1）。
2. **唯一真问题 = 3 处写死的板 IP 默认值**，与真机纠错结论冲突，已全改（见 §2）。

## 1. 真机验证过、确认 App 无需改的项（逐条一手）

| 项 | 真机结论 | App 实现 | 判定 |
|---|---|---|---|
| Noise nonce | Python 曾写错（第2帧解密失败），真因 nonce 布局 | Kotlin 用 southernstorm 标准库 `ChaChaCore.initIV` word14/15 = `4×0+uint64_le` | ✅ 无此 bug（判据 `kotlin-ble-parity` 9/9） |
| 握手顺序 | 日志 12:45 一手实验"**顺序非因**"：先 hello 或先 auth 都是第2帧必失败，真因 nonce | Kotlin `hello→auth`；板端 `session.rs:265-269` PIN 门同时放行两者 | ✅ 合法，无需改 |
| `net.status` 字段 | 真机回执 `{state,ssid,ip4,iface}`（`192.168.1.254`/`chinags_5G`） | `NetSnapshot`/`NetProvisioning` 字段逐字一致 | ✅ |
| API 版本 | 真机 `api_version=40` | `Wire.API_VERSION=40` | ✅ |
| SSID 读取 | Android 16 占位符 `<unknown ssid>` 坑 | `MainActivity.readConnectedSsid()` 12-03 已修（多路 norm 回退） | ✅ |
| 链路类型 | 曾 `kind=MOCK` 与 UI 不符 | `SessionHolder.kind` 12-03 已修为委托 getter | ✅ |
| 低电告警 | — | `DriveActivity` 告警行已就绪 | ✅ |

> 诚实边界："握手后首帧必须 authenticate"是早期推断，被日志 12:45 实验（顺序非因）推翻；不拿推翻前的旧结论要求 App 改顺序。

## 2. 已落地的 3 处纠错（用户"全改"）

真机纠错：`192.168.1.102` 经 ARP 主动扫 + MAC（`38:d5:47:24:f9:27` 非板）证伪；真 IP 随 Wi-Fi DHCP 变（如 `192.168.1.254`），还可能是 USB NCM `10.42.0.100`；`192.168.50.216` 是过期网段。写死任何单一 IP 都会让首次连接必然失败且误导用户。

| 文件 | 改前 | 改后 |
|---|---|---|
| `ssh/SshCredentialStore.kt` | `DEFAULT_HOST = "192.168.50.216"` | `DEFAULT_HOST = ""`（空，不预设假 IP）|
| `ssh/SshPanel.kt` | fallback `Creds("192.168.50.216", 22, ...)` | `Creds("", 22, "radxa", "")` |
| `DriveActivity.kt` | `lastVideoHost = "192.168.1.102"` | `lastVideoHost = ""` |
| `DriveActivity.kt` 视频对话框 | hint"板子 IP（如 192.168.1.102）" | hint 改为"先在配网卡片读 net.status 真值"，消息加"板 IP 不固定"提示 |

**架构真源**：不写死任何板 IP，真值走 BLE `net.status` 回执（App 已有 `SshPanel.applyProvisionedIp`，含"空框/用户编辑优先"保护）或用户手填。空 host 有 `SshPanel.connect` + `SshRepository.connect` **双层校验**（"主机/用户名/密码不能为空"），不会误连。

## 3. 判据维度（C1-C6，改坏任一维必红）

- C1 SSH 默认 host 空串；C2 prefs 失败 fallback 空 host；C3 视频默认 host 空串；
- C4 视频对话框不举例假 IP + 引导 net.status；C5 空 host 双层连接校验仍在；
- C6 net.status 回填机制 + 空值保护 + 诚实边界（不伪造真机已验证）。

8 个内存注入负对照：`inject_cred_host_written` / `panel_host_written` / `video_host_written` / `video_hint_fake_ip` / `connect_guard_removed` / `backfill_removed` / `verified_claim` / `src_missing`。

## 4. AI 入口（省 token）

```
md_toolbox.py --find "app要更新吗 板IP默认值"
md_toolbox.py --describe app-board-ip-fix --brief
md_app_board_ip_judge.py --selftest          # 10/10
md_app_board_ip_judge.py --out <evidence>    # 真判（离线）
```

## 5. 六层固化落地

- **脚本**：`md_app_board_ip_judge.py`
- **证据**：`app-board-ip-fix-20261218.json`
- **台账**：`app-board-ip-fix`（145→146）；CLI 90→92、MCP 57→58；门禁 §4.181
- **Skill**：`microduck-toolbox/SKILL.md` 触发词 + 计数（146）
- **SSOT**：本文档

## 6. 边界 / 未闭环

- **真机 App 端到端 UNVERIFIED**：本轮只改源码文本 + 离线判据，不编译 Kotlin、不在 Android 设备跑。要真机验证需 Android 设备 + PIN + 板现场，走 `system.authenticate → net.status → 回填 IP → SSH/视频连接`。
- **视频功能是否有效取决于固件**：`WebRtcSignalling` 注释称"若板已刷新版固件（信令改 loopback-only），LAN 直连失败是预期行为"——该固件是否已刷 UNVERIFIED。视频 IP 纠错只是去掉假默认值，不代表视频链路已验证可用。
- 三处改动 `git status` 可见，未提交（提交惯例由用户定）。
- 全程零连板零写板零刷机零 intent 零 torque；凭据未落盘。`ship_verdict=NOT_SHIPPABLE` 不变。
