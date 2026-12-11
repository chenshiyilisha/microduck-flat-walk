# 安卓 App：只读诊断契约修复 + WebRTC 只读视频接入（2026-12-03）

_触发：用户「把能做的都做了，记得多查查资料」+「WebRTC 也做」。_
_边界：只做零运动风险的只读功能；WebRTC 只接画面、绝不通过视频通道驾驶；_
_`ship_verdict=NOT_SHIPPABLE` 不变。_

## 1. 一手依据（本地快照，逐条可核）

| 事实 | 一手出处 |
|---|---|
| `system.services` result 是**顶层数组** | `configd/src/main.rs:472` `Response::ok(Some(id), &units::all().await)`；`configd/src/units.rs:57` `pub async fn all() -> Vec<proto::ServiceUnit>` |
| `Identity` 是 object 不是字符串 | `duck-ipc-proto/src/lib.rs:5169` `pub struct Identity`；`ServiceUnit.identity: Option<Identity>` `:4216-4221` |
| `robot.policies` 技能名字段叫 `skills` | `lib.rs:2395` `PoliciesResult { mode, enabled, slots, skills: Vec<String>, … }` |
| `robot.skills` 无参、返回 `SkillsResult{skills,built_in}` | `lib.rs:845` `ROBOT_SKILLS`、`:4378` `SkillsResult`；`robotd/src/main.rs:4509` `Response::ok(Some(id), &skills_report(state))`、`:3869` `skills_report`；`btd/src/route.rs:344` 放行 BLE |
| `update.status` / `listInstalled` result 是 Vec | `FirmwareUpdate.kt:109-114/226-230` 已按一手实现 `callRaw` + `asArray` |
| WebRTC 信令协议族（type 标签、camelCase） | `pollen-v0.15.1-full/docs/design/remote-webrtc.md:425-438` 引 `gst-plugins-rs 0.15.3 net/webrtc/protocol` |
| 信令零鉴权、ws:// 明文 | 同上 `:232` "No gate in the first version…"；`:241` "Fine on a bench and in an office. **Not fine in a home**" |
| 新版固件改 loopback-only | `pollen-main/docs/design/remote-webrtc.md:3-8` "mediad now binds its signalling, control and HTTP console/snapshot listeners to `127.0.0.1` by default… Direct LAN WebRTC no longer work with the secure default" |
| WebRTC 依赖坐标 | `io.github.webrtc-sdk:android:150.7871.09` 仓库 README + 阿里云 central POM/metadata HTTP 200；`okhttp:4.12.0` POM HTTP 200 |

**未核实**：`sdp` / `ice` 子对象的精确嵌套字段形状（一手只有协议族表，在线一手页面 404），
客户端按候选键宽容解析，标记 `INTEROP_UNVERIFIED`，未经真机对拍不得声称视频可用。

## 2. 修掉的三个假绿（调用了但永远显示「未读到」）

1. **`system.services`**：RPC 已经发出（`RobotRepository.kt:461` 旧代码），但 result 是
   `Vec<ServiceUnit>` 顶层数组，`RobotSession.call()` 用 `getAsJsonObject("result")` 抛异常吞成 null
   ⇒ `parseServices(null)` 恒空 ⇒ UI 永远「未读到」。改为 `callRaw` + `parseServices(JsonElement?)`
   兼容顶层数组与旧包装；`identity` object 文本化为 `version · rev xxx`。
2. **`robot.policies`**：一手 `PoliciesResult.skills` 字段从未进入候选键（`policies/installed/names`），
   真机技能名恒空。候选键加 `skills` 并置首位。
3. **`update.status` / `update.listInstalled`**：`refreshDiagnostics` 里也误用 `call()`，
   同样吞数组。改为 `callRaw` + 复用 `FirmwareUpdate.parseStatus/parseInstalled`。

**上一轮文档勘误**：`microduck-安卓App-功能缺口与可加功能清单-2026-11-13.md` §7.1 写
「`system.services` 无生产调用点」是**字面量 Grep 假阴性**——代码用的是
`Method.SYSTEM_SERVICES` 常量。实际一直有调用，问题在解析路径。本文件为准。

## 3. 新增 `robot.skills` 只读技能表

- `Wire.Method.ROBOT_SKILLS`、`RobotSession.isReadOnly`、`AiDebugPolicy.READ_ONLY_METHODS`
  三处白名单齐（写类 `robot.setSkill/removeSkill` 均未接）。
- `DiagnosticsSnapshot.parseSkills` 解析 `skills[].name` + `built_in[]`，UI 分「可配置/内建不可编辑」展示。
- Mock 夹具按一手形状补齐；`refreshDiagnostics` Mock 不查的既有铁律不变。

## 4. WebRTC 只读视频 consumer

- `core/WebRtcSignalling.kt`（纯 JVM）：协议构造/解析、状态事件、安全常量。
  `DATA_CHANNEL_RPC_ALLOWED=false`，`startSession` 不带 offer（机器人发 offer、App 回 answer）。
- `app/webrtc/WebRtcVideoClient.kt`：OkHttp WebSocket `:8443` → `setPeerStatus(consumer)` →
  `list` → `startSession(producer)` → 收 offer → answer → ICE → 收到视频轨才挂 `SurfaceViewRenderer`。
  `onDataChannel` **只记录忽略**：官方该通道可发 `robot.move`，本 App 绝不使用。
- `DriveActivity`：右上角「接视频（只读）」按钮 + 输入板子 IP 对话框，
  对话框先显示零鉴权风险；未拿到真实视频轨前保留原占位，不画假画面；`onDestroy` 断开。
- 网络：`debug` 配置显式放行 `192.168.1.102` / `192.168.50.216` / `192.168.1.199` 的 ws 明文；
  **release 继承 main 的全禁明文**，不制造"默认可用=安全"的假象。

## 5. 验证矩阵

| 项 | 结果 |
|---|---|
| core JVM 自检 `tools/selftest.sh` | **768 passed / 0 failed**（含 17 条新增 WebRTC 协议与安全判据、一手数组/字段判据） |
| `check_diagnostics_readonly.py --selftest` | **12/12**（新增 7 条负对照；曾抓出变体键名写错导致的自身假绿并修正） |
| `check_webrtc_consumer.py --selftest` | **8/8**（数据通道开关、send、startSession 带 offer、删风险提示、生产放行明文等改坏必红；抓出 `ws://` 被 `code_only` 当注释吞掉的假红并修正） |
| 其余 App 门禁 | `check_all_app_gates.py` 自动发现新门禁，全绿 |
| APK 编译 | debug + release **均 BUILD SUCCESSFUL**；debug APK 79,588,410 B（15:34:38），含 `libjingle_peerconnection_so.so` 等原生库，`WebRtcVideoClient` 在 classes7/8.dex；release R8 有 Kotlin metadata 版本警告但不影响产物 |
| 统一门禁 `check_all_app_gates.py` | **ALL_PASS**（19 项含新增 WebRTC 门禁 + core 768/768 + debug/release 隔离确认） |
| 真机 WebRTC 对拍 | **UNVERIFIED**：板子当前离线，且板上固件版本未知（v0.15.1 LAN 可连；pollen-main 安全默认 loopback-only 连不上）；手机 `192.168.1.199:5555` 现 offline，新 APK 未装机 |
| 真机 `robot.skills` / services 展示 | **UNVERIFIED**：同上，需板子在线后按只读诊断刷新按钮核对 |

## 6. 下一步（不在本轮范围）

1. 板子在线后先 `duckctl`/`system.info` 确认固件版本与 `mediad` 绑定地址；
   v0.15.1 才能 LAN 连 `:8443`，新固件需先决定认证本地网关。
2. 真机对拍确认 `sdp`/`ice` 嵌套字段，若不符只改 `WebRtcSignalling.parsePeer` 候选键并补负对照。
3. `robot.setSkill/removeSkill` 写类、WebRTC 控制通道驾驶、account 屏：均维持不做。

## 构建状态

2026-12-03 15:34 debug BUILD SUCCESSFUL；15:40 release BUILD SUCCESSFUL。
统一门禁 `ALL_PASS`。构建环境 `JAVA_HOME="E:/软件工具/OpenJdk17"`；
因 `E:/WorkBuddy` 是 junction，必须 `./gradlew --stop` + `:core:clean :app:clean` +
用真实路径 `E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-android-app`
`--no-daemon` 编译，否则 `mergeLibDexDebug` 报 class 文件 outside root directory。
`sdp`/`ice` 嵌套字段仍 INTEROP_UNVERIFIED，真机在线后按 §6 对拍。
