# MicroDuck 固件加「摄像头扫码连 WiFi」可行性方案（2026-12-04）

_状态：可行性结论 + 方案设计，未改任何固件源码、未刷机。板子离线。_
_铁律：`UNVERIFIED != PASS`。固件源码为 upstream fork（`pollen-v0.15.1@1fa8438` 归档于 `.upstream/`），按项目规则「非用户提交的代码先问再动」「源码层借鉴恒 0」，本文只借接口判据，不复制/不改其源码。_

## 1. 结论

**能加，且不需要动 GStreamer 管线。** 固件里已经有三个现成件，缺的只是中间一段「扫码 → 解析 → 调 `net.connect`」：

| 现成件 | 一手锚点 | 能力 |
|---|---|---|
| 摄像头取帧 | `mediad/src/frame.rs`、`mediad/src/pipeline.rs` | 本地 `media.frame` unix socket，按需取一帧 UYVY（1280×720，附旋转角）；tee 已存在，多一个消费者不卡编码器 |
| 图像几何/旋转 | `uyvy/src/lib.rs` | 旋转 + 缩放采样函数已统一，扫码可直接复用，不用自己做旋转 |
| WiFi 连接 | `configd/src/net.rs`、`configd/src/main.rs` | `net.connect(ssid, psk)` → NetworkManager，凭据由 NM root-only 保存，`Debug` 脱敏 |

QR 解码库需新增：纯 Rust 的 `rqrr`（社区实测纯 Rust 无依赖、毫秒级；**属第三方选型，须真机/离线对拍验证，未验证前标「推的」**），或嵌入式常用的纯 C `quirc`（体积小）。推荐前者，因为固件本身就是 Rust workspace 且已有 `uyvy` 做灰度/缩放。

## 2. QR 载荷格式（一手/权威，不是推的）

事实标准源于 ZXing `BarcodeContents`，后由 Wi-Fi Alliance WPA3 规范 §7 收录为 WIFI URI：

```
WIFI:T:WPA;S:<ssid>;P:<password>;H:true;;
```

- `T`：安全类型，`WPA`（含 WPA2/WPA3-Personal）、`WEP`、`nopass`（开放网，省略 `P`）；
- `S`：SSID，唯一必填；`H:true`：隐藏网络；
- 转义：SSID/密码中的 `\ ; , " :` 五个字符前加反斜杠（先转 `\`），否则分号会截断字段导致「扫码成功但静默连不上」；
- 字段顺序不重要，结尾两个分号。

解析器必须有负对照：未转义分号、仅 3 字节种子、中文 SSID、空密码 + WPA（应拒绝）、`nopass`（应接受无 `P`）。

## 3. 三条接入路径（按推荐排序）

### 路径 A（推荐）：独立扫码 daemon，复用两个现成 socket

新建一个独立进程 `wifi-qr`（Rust，作为 workspace 新成员）：

1. 以 `robot` 组成员运行 → 可读 `media.frame`（socket mode `0660`，group `robot`）；
2. 取一帧 → `uyvy` 灰度/缩放 → `rqrr` 解码 → 解析 WIFI 串；
3. 调 `configd` 的 `net.connect(ssid, psk)`。

**需解决的一个权限点**：`configd` 只 `--allow-user btd` 放行可变调用。新进程要么以 `btd` 用户运行（但那样读不到 `media.frame` 的 `robot` 组权限），要么给 `configd` 增加 `robot` 组放行（**这是改 upstream 的 `configd.service`，实施前须用户确认**）。也可用一个极小的中继：扫码进程把凭证交给被放行的 `btd` 通道——但那等于重新走一遍 BLE 配对，扫码的意义就打折了。

### 路径 B：作为 mediad 内的一个 consumer

`mediad` 已经在 `robot` 组，且 `mediad/src/producer.rs:139` 已有 `ask_configd` 证明它能连 configd。在 mediad 内加一个扫码 consumer，能同时复用帧和 configd 连接，**改动最少、权限最干净**。代价：改的是 upstream daemon 核心，回归面更大；需要给一条明确的新 IPC（`media.qr_scan`）而不是把 WiFi 逻辑硬塞进视频路由。

### 路径 C（不推荐）：App 扫码后经 BLE 下发

手机扫二维码 → App 解析 → 走现有 `net.connect` BLE 通道。零固件改动，但**不是「固件摄像头扫码」**，只是把现有配网换个入口；且 BLE 目前明文传口令（一手 `btd/src/route.rs` 已记录这是出货前要关的口子）。

## 4. 安全边界（一手设计，不可绕过）

- `net.connect` 在 `mediad/src/route.rs:259` 对 WebRTC **明确拒绝**，一手理由是「从没见网络的机器人不能通过那个网络自救」——这条不能为了扫码而打开。
- 固件把扫码视为「物理在场」是合理的（有人举着码在摄像头前），但必须做成**单次、显式触发 + 一次性授权窗口**，绝不能做成常开自动扫描或远程 HTTP 接口，否则等同于把 WiFi 口令写接口暴露在 LAN。
- 凭证不进日志：`NetConnectParams` 手写 `Debug` 已脱敏，新进程必须沿用，不得 `println` 原始串。
- 扫到非 WIFI 载荷（URL/文本）应直接忽略，不传给任何执行路径。

## 5. 实施前需要用户决策（本轮未做任何改动）

1. 是否真的要动固件（upstream fork）——还是只做路径 C 的 App 侧入口？
2. 走路径 A（独立 daemon，需确认是否允许改 `configd.service` 放行 robot 组）还是路径 B（改 mediad 核心）？
3. 板子当前离线，真机验证须等上线；离线可先做 WIFI QR 解析器 + 解码单测。

## 6. 本轮已做 / 未做

- 已做：一手源码核证（摄像头取帧、旋转库、WiFi IPC、socket 权限、WebRTC 拒绝边界）、QR 格式权威交叉验证、方案与架构图。
- 已做（同日追加）：用户追问「连接逻辑」后，查一手 + M3A/iDryer 资料，确认「先试已存 WiFi」由 NM 自动完成、不自己重放；落地为状态机 + 5 模块离线实现，103 项判据全绿。详见 `microduck-扫码配网-离线实现与连接状态机-2026-12-04.md`。
- 未做：任何固件源码修改、任何烧录、任何寄存器/配置写入、任何真机验证（板子离线）。
- `ship_verdict = NOT_SHIPPABLE` 不变。
