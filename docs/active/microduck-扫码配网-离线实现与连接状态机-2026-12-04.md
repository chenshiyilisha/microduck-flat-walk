# MicroDuck 扫码配网：离线实现 + 连接状态机（2026-12-04）

_状态：独立扫码进程的全部核心逻辑已离线实现并全绿自检；未改任何固件源码、未刷机、板子离线。_
_配套：`microduck-固件摄像头扫码配网可行性方案-2026-12-04.md`（可行性/选路）。_

## 1. 用户追问（本轮新增）

> 「这个连接 wifi 是不是要一些逻辑处理，比如什么时候该连，已经连上 wifi 了就不需要重新连，先把记下来的 wifi 连一遍，连不上再连二维码的等等」

**是的，而且这是这个功能真正的主体。** 查资料后有一个关键纠正：

- **一手固件 `architecture.md` §3 / `app-path-design.md` §2.2**：WiFi 凭据归 NetworkManager 持有，profile 的 `autoconnect` 默认开启，原文 **"rejoining is NM's business and `configd` stays out of the reconnect loop entirely"**。
  ⇒ 「先把记下来的 WiFi 连一遍」**不需要我们写代码去重放**——NM 开机/掉线已经自动做了。我们只读 `net.status` 判断结果；自己去遍历已存网络重连反而会和 NM 打架，并会重复 `AddAndActivateConnection` 制造 profile 冲突（一手实测踩过的坑）。
- **一手 `app-path-design.md` §2.2**：`net.connect` 会先删除同 SSID 的旧 profile 再加新的，失败时删除 NM 加的 profile，避免 autoconnect 重试坏密码。⇒ 「验证成功才替换旧配置」固件已有，我们复用，不在应用层另存密码。
- **外部资料 M3A 状态机 / iDryer**：有已存配置先等待连接（带超时/重试），连续 N 次失败才转配网；设备能自愈时保持安静，只有确实无能为力才叫人。

## 2. 状态机（实现于 `md_wifi_qr_state.py`）

```
IDLE ──start──> WAIT_SAVED ──NM连上──> CONNECTED(终态)
                    │
                    └──超时未连──> BLOCKED ──arm(物理在场显式授权)──> SCAN_ARMED
                                                                      │
                                     ┌──────────────────────────────────┤
                                     │ submit_qr(一次性窗口,20s TTL)    │
                                     ▼                                  │
                                CONNECTING ──成功──> CONNECTED           │
                                     │                                  │
                                     └──失败──> FAILED ──退避5s──> arm 重试
                                                     │
                                                     └──连续3次──> BLOCKED(停自动重试)
```

关键规则（每条都有自检负对照）：

| 规则 | 自检项 |
|---|---|
| 已连上（`state=connected` 且 `ip4` 非空）→ 不扫不连 | `already_connected` / `already_connected_no_scan` |
| NM 正在自愈（`WAIT_SAVED`）→ arm 拒绝，保持安静 | `wait_saved_arm_refused` |
| 等 NM 自动重连窗口 60s，轮询 1s | `wait_saved_start` / `wait_saved_to_connected` / `wait_timeout_blocked` |
| 授权一次性、20s TTL、不可重复 | `arm_once_only` / `authorization_expired` / `submit_without_arm_rejected` |
| 失败退避 5s，连续 3 次转 BLOCKED，不无限重试 | `fail_backoff_blocks_arm` / `fail_max_attempts_blocked` / `no_infinite_retry` |
| `nopass` → psk=None；报告不回显口令 | `nopass_psk_none` / `runner_no_psk_in_report` |
| 非 WIFI 载荷（URL）忽略，不进执行路径 | `runner_url_ignored` / `runner_url_no_connect` |

## 3. 离线实现清单（5 个模块 + 1 个门禁）

位置：`.workbuddy/scripts/microduck-wifi-qr/`

| 模块 | 职责 | 自检 |
|---|---|---|
| `md_wifi_qr_parse.py` | WIFI QR 串解析/编码，五字符转义反转义，`;;` 结尾，字段校验 | 31/31 |
| `md_wifi_qr_decode.py` | UYVY→灰度取 Y、zxingcpp 解码、旋转角处理、真编解码对拍 | 20/20 |
| `md_wifi_qr_ipc.py` | `media.frame` 取帧 + `net.status`/`net.connect` 客户端，口令脱敏 | 11/11 |
| `md_wifi_qr_state.py` | 上述状态机（纯决策，注入 I/O） | 28/28 |
| `md_wifi_qr_run.py` | 主流程编排 + 端到端对拍（真 QR 图→UYVY→TCP 字节流→解码→解析→门控→连接） | 13/13 |
| `selftest_all.sh` | 统一门禁，5 模块全绿才 rc=0 | `ALL_WIFI_QR_SELFTESTS_PASS` rc=0 |

共 **103 项判据**，全部带负对照（改坏必红）。

## 4. 一手协议锚点（实现依据，非编造）

- `duck-ipc-proto/src/lib.rs:426` `API_VERSION = 37`（曾误写 1，已按一手改正）。
- `duck-ipc-proto/src/lib.rs` `MediaFrameHeader{width,height,format,bytes,captured_at_unix_us,rotate}`，`valid_uyvy()`：format=="UYVY"、bytes==w\*h\*2、w 偶数、≤16MiB、rotate∈{0,90,180,270}。
- `socket::MEDIA = "/run/mediad/media.sock"`（mode 0660 group robot）；`socket::CONFIG = "/run/configd.sock"`（mode 0660，`--allow-user btd`）。
- `NetState` / `ConnectFailure` / `ConnectResult` 均 snake_case 序列化；`net.connect` 返回 `outcome=connected|failed`。
- WIFI QR 格式：ZXing 事实标准 + Wi-Fi 联盟 WPA3 §7 WIFI URI，`WIFI:T:WPA;S:..;P:..;H:true;;`，转义 `\ ; , " :` 五字符。

## 5. 未验证 / 边界（诚实标注）

- **本机无 Rust 工具链**：独立进程用 Python 实现（venv 有 zxingcpp+numpy+PIL，已验证）。**未编译任何 Rust daemon**，也未改 upstream 源码。
- **Windows 无 AF_UNIX**：selftest 用 TCP loopback 承载同样的 JSON-RPC + 二进制帧协议，验证帧解析/脱敏/超时；**不验证 unix socket 权限**（group robot / allow-user btd），这部分标 `UNVERIFIED`，须上板确认。
- **板子离线**：`net.status`/`net.connect` 与真实摄像头取帧均未真机跑；端到端对拍 Evidence 是本地假 server + 真 QR 图，provenance = `LOCAL_FAKE_IPC_NOT_BOARD`。
- 上板前须解决 `configd` 放行：扫码进程要读 `media.sock`（robot 组）又要调 `net.connect`（当前只放行 btd 用户）。选路 A 需改 `configd.service` 增放行——**这是 upstream fork 文件，实施前须用户确认**。
- `ship_verdict = NOT_SHIPPABLE` 不变。

## 6. 上板部署待办（用户确认后执行）

1. 确认 `configd` 放行方案（改 service 放行 robot 组 / 或走 btd 中继）。
2. 板子装 `zxingcpp`（`pip install zxing-cpp`，须联网）、numpy、PIL。
3. 部署 5 个 py 到板子 `/opt/robot/wifi-qr/`，systemd unit 以 robot 组用户运行。
4. 真机跑 `--status` → `--once` → 摆二维码跑 `--scan-once`，逐项看报告。
5. 真机验证后重跑本地门禁确认无回归。
