# WebRTC SDP/ICE 离线对拍 + Gradle junction 构建坑防复发（2026-12-03）

_用户指令：「真机对拍先做 ICE 和 SDP，板子在线了再跑」「junction 路径那个坑再查查，别下次又踩」。
本文只记录离线可证事实；板子不在场/不在线的部分一律 UNVERIFIED，不冒充真机。_

## 1. SDP/ICE 离线对拍（已完成，真跑）

### 1.1 做了什么

- 新建 `microduck-android-app/tools/md_webrtc_sdp_ice_probe.py`：
  - `--generate`：用临时 venv 的 `aiortc` 起**两个本地 PeerConnection**，真实走
    `createOffer → setLocalDescription → createAnswer → setLocalDescription →
    addIceCandidate 双向交换 → ICE connected`，把真实 SDP 文本与候选行固化到
    `tools/evidence/webrtc_sdp_ice_local_fixture.json`。
  - `--verify`：纯标准库校验 fixture 的 SDP 结构、ICE 候选语法、协议消息序列与
    `LOCAL_AIORTC_NOT_BOARD` provenance。
  - `--selftest`：5 个负对照（改 provenance / 删 m=video / 坏 ICE / ICE 未连 / 真实 fixture）+ 正常对照。
- 由真实 fixture 生成 `core/src/test/kotlin/io/microduck/app/core/WebRtcSdpIceFixture.kt`，
  `CoreSelfTest.testWebRtcSignalling()` 新增 6 条判据：真实 SDP offer/answer 逐字保留、
  真实 ICE 候选逐字保留、真实 SDP 标 answer 不当 offer、离线通过不等于真机对拍。

### 1.2 结果

| 项 | 结果 |
|---|---|
| 本地 ICE 状态 | offerer=`completed`、answerer=`completed`，`ice_connected=true` |
| fixture provenance | `LOCAL_AIORTC_NOT_BOARD`（明确不是 mediad、不是板子） |
| `md_webrtc_sdp_ice_probe.py --selftest` | **6/6 passed**（含真实落盘 fixture） |
| core JVM 自检 | **774 passed, 0 failed**（上轮 768，+6） |
| 统一门禁 | 新工具已自动纳入；修正输出行格式后 `ALL_PASS` |

### 1.3 一手依据与边界

- 原厂 v0.15.1 快照 `docs/design/remote-webrtc.md:418-432`：信令是带 `type` 标签的 camelCase JSON，
  `peer` 消息承载 SDP/ICE；:20-21 记录机器人侧 `a=group:BUNDLE video0 application1`、
  `a=sctp-port:5000` 与 `control` datachannel。
- 本 fixture 来自 **aiortc 本地栈**，SDP 形状与机器人侧不同；它证明的是"我们的解析/构造能逐字处理真实
  SDP/ICE 文本"，**不是**与 `mediad` 互通。
- 板子固件版本未知：v0.15.1 信令 LAN 可达且零鉴权（`remote-webrtc.md:232/241`，官方原话
  "Not fine in a home"）；`pollen-main/docs/design/remote-webrtc.md:3-8` 已改 loopback-only。
  因此 **真机 SDP/ICE 对拍 = INTEROP_UNVERIFIED**，等板子在线后再跑。
- 只读 consumer 边界不变：`DATA_CHANNEL_RPC_ALLOWED=false`，视频通道不发任何 RPC。

### 1.4 实机前置检查（2026-12-03 16:13–16:19，用户随后确认板子不在线）

- 手机 USB 在线：`10CE3T12D40011F`；新 debug APK 已 `adb install -r` **Success**（15:34 构建，79.6 MB）。
  安装后 `ai_debug_bridge --cmd status` 回报 `build=debug`，说明 debug Receiver 可用。
- 手机网络：`wlan0 192.168.1.199/24`，当前 SSID `chinags_5G`（BSSID `44:76:09:9d:99:88`）。
- 板子 `192.168.1.102` 从手机侧：`ping` 全部 `Destination Host Unreachable`；
  `ip neigh show 192.168.1.102` = `FAILED`；`nc -z` 到 22/8080/8443 全 `No route to host`。
- 局域网存活扫描只看到 `.104/.109/.115`，MAC 均非板子的 `cc:c8:37:e3:f2:1a`，
  且三者 22/8080/8443 全关 ⇒ 板子确实不在当前网络。
- 为排除 BLE 广播路径，已通过 adb 授予 App `BLUETOOTH_SCAN/CONNECT`（本机手机状态变更，仅调试用）；
  `--cmd scan` 因结果超过 `MAX_RESULT_CHARS` 返回 `RESULT_TOO_LARGE`，未据此推断板子存在与否。
- **结论**：没有信令连接 ⇒ 没有真机 offer/answer/ICE 帧，真机对拍保持 **INTEROP_UNVERIFIED**。
  本轮唯一实机成果是「新 debug APK 已装、链路前置检查有失败证据」，不能算 SDP/ICE 通过。

### 1.5 板子在线后的对拍步骤（尚未执行）

1. 手机/PC 与板子同 LAN，先确认 `ws://<板子>:8443` 可达（v0.15.1 才是 LAN 绑定）。
2. 安装新 debug APK（含 WebRTC 客户端），打开 DriveActivity，点「接视频（只读）」。
3. 抓 logcat 中 `offer/answer/ICE` 状态与 `onDataChannel` 忽略记录；只有真拿到视频轨才判 CONNECTED。
4. 若固件为 loopback-only，连接失败是**预期安全默认**，记 `INTEROP_UNVERIFIED`，不得改成 PASS。

## 2. Gradle junction 坑（根因查证 + 防复发）

### 2.1 本机实证

- Windows 官方 `Get-Item 'E:\WorkBuddy'` 输出：`LinkType=Junction`、`Target=E:\WorkBuddyData\WorkBuddy`；
  `fsutil reparsepoint query` 给出替换名 `\??\E:\WorkBuddyData\WorkBuddy`、标记 `Name Surrogate + 装入点`。
- Python `os.path.realpath('E:/WorkBuddy/...')` → `E:\WorkBuddyData\WorkBuddy\...`；
  而显式 `realpath('E:/WorkBuddyData/WorkBuddy/...')` 不变。
- Bash 里 `cd E:/WorkBuddy/...` 后 `pwd` 已是真实路径，所以"从当前目录判断"会漏检；守卫必须接受
  **用户输入的原始路径**做 `normpath vs realpath` 比较。

### 2.2 一手/社区资料

- Microsoft Learn `GetFinalPathNameByHandleW`：「**A final path is the path that is returned when a path is
  fully resolved.** For example, for a symbolic link named `C:\tmp\mydir` that points to `D:\yourdir`,
  the final path would be `D:\yourdir`」；`FILE_NAME_NORMALIZED` = "Return the normalized drive name.
  This is the default"，`FILE_NAME_OPENED` = "Return the opened file name (not normalized)"。
  → 同一对象存在"打开路径"与"最终路径"两种合法表示，工具链若混用就会不一致。
- GitHub 实跑文档 `faruheaisha/android-headless-devkit` `references/02-build-workflow.md`：用 junction
  做 ASCII 构建入口时明确警告「把联接只当作**构建入口**，不要把它当"第二份项目"来扫描或清理。
  **所有文件操作都走真实路径**」；并列出 `find` 穿不过 junction 的假空目录现象。
- Expo PR #15109「Fix building error from outside of project root」：Gradle 执行目录与 `-p` 项目根不一致
  会破坏 Android 构建，修法是显式指定项目根。
- **未核实**：报错文本 "outside root directory" 究竟由 D8/R8 哪个类抛出——本机 Gradle 缓存中
  `r8-9.4.34.jar` 与 AGP jar 的字面量搜索零命中，**不编造类名**，记为 `SOURCE_UNVERIFIED`。
  可确证的是修复条件：停 daemon + Gradle clean + 真实路径 + `--no-daemon` 组合能稳定消除该失败。

### 2.3 落地防复发

- 新增 `microduck-android-app/tools/check_gradle_path.py`：
  - `--guard --path <原始路径>`：输出 `PATH_OK / PATH_JUNCTION / PATH_UNKNOWN` 与解析后的真实路径；
    junction / 缺 javac 均 rc=1。
  - `--selftest` **5/5**：真实路径判 OK、junction 判红、不存在/相对路径不假绿、JDK 改坏必红。
  - 已由统一门禁自动发现（`--selftest` 正向声明）。
- 新增 `microduck-android-app/tools/gradle_build.sh`：自动 `realpath` 切真实路径 →
  `check_gradle_path.py --guard` → `./gradlew --stop` → `:core:clean :app:clean` →
  以 `--no-daemon` 执行用户给定任务。已用 `--no-clean :core:tasks` 轻量验证 BUILD SUCCESSFUL。
- **以后所有 Gradle 构建一律走** `bash tools/gradle_build.sh <tasks>`；不要直接
  `cd E:/WorkBuddy/... && ./gradlew ...`。`rm -rf` 构建产物会被安全阈值拦，必须用 Gradle `clean`。

## 3. #113（关节 HOME + 五项判据）当前状态

- 用户 15:48 明确「板子现在不在线，先做别的」。**本轮没有上板、没有写寄存器、没有摆姿、没有抓五项帧**。
- 站立工具链离线自检仍全绿：`ALL_SELFTESTS_PASS (10 解析 + 29 判据 + 15 接线 + 静态守卫 + 379 工具判据 + 回填清单 12 文件)`。
- 板子在线后的执行顺序（来自 `docs/active/microduck-重校零位上板执行单-2026-12-02.md` §8）：
  1. 只读体检 + 指纹锚核验（`md_preflight_stand.py`，`radxa` 用户，口令 stdin）。
  2. 关节 HOME 走 `md_pose_home_auto.py --dry-run` 先看计划，`--apply` 才写；FOLD 基准优先。
  3. `relax → init → enable` 每步间隔 ≥20 ms，不在一条命令串里连发。
  4. `md_capture_frames.py --seconds 12` → `md_verify_five.py --out ...`；
     `gain=None` 只在显式 `--feetech-gain` 时 `PASS_BY_DESIGN`，默认严格口径不变。
- 判据与 ship verdict 不因本轮离线工作改变：`ship_verdict=NOT_SHIPPABLE`；#113 保持阻塞。

## 4. 回归结论

- core JVM：774/774；App 统一门禁：`ALL_PASS`（新 SDP/ICE 探针 6/6、路径守卫 5/5 纳入）。
- 站立工具链：`ALL_SELFTESTS_PASS`（379 条工具判据 + 回填清单）。
- 真机 HOME/五项、WebRTC SDP/ICE 对拍、APK 装机：**UNVERIFIED**（板子不在线）。
