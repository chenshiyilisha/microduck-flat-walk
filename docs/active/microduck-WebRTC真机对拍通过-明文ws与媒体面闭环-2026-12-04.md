# WebRTC 真机对拍通过：明文 `ws://` 与媒体面闭环（2026-12-04）

_触发：用户「还有什么可以研究的，再研究研究」。板子在线 `192.168.50.216`（整机未接，舵机全离线）。_
_结论先行：**WebRTC 真机 consumer 对拍 PASS**——ICE `completed`、`connectionState=connected`、收到 289 帧 1280×720 视频。_
_这是纯只读视频消费：不建 datachannel、不发任何 RPC、不驱动机器人。_

## 1. 本轮推翻/订正的三条旧结论

| 旧结论 | 订正 | 依据 |
|---|---|---|
| `8443` 用 `wss://`（TLS）探测失败 ⇒ 可能信令不可用 | **是明文 `ws://`，不是 wss**；TLS 握手被 RST 是预期行为 | 一手 `remote-webrtc.md:233` 明写 `ws://127.0.0.1:8443`；改 `ws://` 后握手成功 |
| 真机对拍 `INTEROP_UNVERIFIED`（板离线 + 固件版本未知） | **真机 LAN 信令 + 媒体面已闭环**；板上固件确认为 v0.15.1 demand.1 分支，LAN 明文体可用 | 本轮真机握手 + 完整 SDP/ICE/视频帧证据 |
| 板上固件版本未知所以不敢连 | 三方互证已定：producer meta `release = 0.15.1 (rev 1fa8438-feetech-media-demand.1)`、`api_version=40`、`serial=c72927d8ba6070f9` | 真机 `list` 帧 + configd 日志 |

⚠️ 边界：**媒体面 PASS ≠ 整机可发货**。舵机全离线，`ship_verdict=NOT_SHIPPABLE` 不变；
本轮只证明「看画面」这条只读链路通，驾驶/五项判据仍 BLOCKED。

## 2. 一手依据（先查资料后动手）

- `pollen-v0.15.1-full/docs/design/remote-webrtc.md:233`：`webrtcsink's own signaller defaults to
  ws://127.0.0.1:8443`；`:240` LAN client 直连同一 server；`:247-253` 第一段固件**无鉴权**
  「anyone on the same network has the robot and its camera」，`:255` 明说 home 场景上线前要重审。
- `:425-438`：协议族帧 `setPeerStatus / welcome / list / startSession / sessionStarted /
  peer{sdp|ice}`（type 标签、camelCase）。
- `pollen-main/docs/design/remote-webrtc.md:3-8`：新固件改 loopback-only——所以**必须按板上实际版本
  判断**，不能拿新固件默认值套这块板。
- 协议族此前只在本地假信令服务验证过（`md_webrtc_fake_signaller.py`，provenance `LOCAL_FAKE_NOT_BOARD`）；
  本轮第一次真机实跑。

## 3. 真机实测过程与数据

### 3.1 分层排障（为什么 wss 失败）

| 层 | 结果 |
|---|---|
| TCP `192.168.50.216:8443` | OK |
| TLS `wss://…:8443`（Python `ssl` / curl -k / openssl s_client） | 全部 `ConnectionResetError` / `unexpected eof` |
| 明文 `ws://…:8443` | **OK**：`welcome` + `list`（producer 在线） |

板上 `ss -lntp` 显示 `0.0.0.0:8443` 监听；`mediad` 日志显示其自带 producer
（`roles=producer`）已连到同一 server。一手文档解释了「为什么 TLS 不通」——根本不是 TLS 服务。

### 3.2 只读握手（不建会话）

`md_webrtc_live_hello.py --host 192.168.50.216` 输出：

```
FRAME {"type":"welcome","peerId":"58f96ce1-…"}
FRAME {"type":"list","producers":[{"id":"ce206734-…",
       "meta":{"api_version":"40","name":"duck-6a07",
       "release":"0.15.1 (rev 1fa8438-feetech-media-demand.1)",
       "serial":"c72927d8ba6070f9"}}]}
VERDICT LAN_SIGNALLING_REACHABLE (NOT INTEROP_PASS)
```

**判据刻意封顶**：握手成功只给 `LAN_SIGNALLING_REACHABLE`，不自动升级成 `INTEROP_PASS`——
媒体面必须另跑（见 3.3）。工具自检 7/7（含「空 producer 必须红」「错端口必须红」负对照）。

### 3.3 完整 consumer 媒体面对拍

`md_webrtc_live_consumer.py`：按一手协议族推进 `setPeerStatus(consumer) → welcome → list →
startSession → sessionStarted → SDP offer → answer → 双向 ICE`，用 aiortc 真建 `RTCPeerConnection`，
**只 `recvonly` 视频 track，不创建 datachannel**。

```
[out] setPeerStatus → [in] welcome → [out] list → [in] list producers=[ce206734-…]
[out] startSession → [in] sessionStarted 9f47672c-…
[in] SDP offer len 1445 → [track] video → [out] answer len 2670
[ice] checking → [ice] completed
[video frame] 1/2/3 1280 x 720
[VERDICT] MEDIA_CONNECTED frames= 289 ice= completed conn= connected
```

证据 `.workbuddy/evidence/webrtc-live-20261204/consumer-media-result.json`：

| 字段 | 值 |
|---|---|
| `provenance` | `BOARD_LIVE_CONSUMER` |
| `verdict` | `MEDIA_CONNECTED` |
| `video_frames` | **289**（8 s 接收窗口） |
| `pc_ice_state` / `pc_connection_state` | `completed` / `connected` |
| `remote_ice_added` | 9 |
| `answer_sdp_len` | 2670 |
| `errors` | 1 条 `ice_add:ValueError: Invalid candidate attribute:`（空 `a=` = end-of-candidates 标记，aiortc 拒收空候选；**媒体仍通**，属无害） |

真机 SDP/ICE 是 `mediad/webrtcsink` 产的真实 offer（长度 1445）与本地 aiortc 的真实 answer（2670），
**不是本地 fixture**；这是与之前 `webrtc_sdp_ice_local_fixture.json`
（provenance `LOCAL_AIORTC_NOT_BOARD`）的本质区别。

## 4. 顺带挖出的其他板级线索（本轮只读发现，未改）

- `microduck-setup.service` 存在但 inactive：`ExecStart=/usr/local/libexec/microduck-setup-portal.py
  --serve wlan0`，首次开机配网门户，12-03 开机跑完即 `Deactivated successfully`（不是常驻）——
  与我们做的**扫码配网是两条独立路径**，不要混。
- `gamesir-xboxd.service` 也 failed（`status=78/CONFIG`），根因与 `padd` 完全相同：
  journal 明写「robotd 启动等待超时；第 2/4 步 reg40 Sync Read timeout，missing 15 IDs」。
  ⇒ 两个 failed 服务**不是独立 bug**，都是整机未接舵机的下游症状。
- 摄像头 RGA 报错 `rga: 1040 1198 : Unsuport format [0xffffff]`（12-03 开机时），
  但本轮 WebRTC 真机视频 1280×720 连续 289 帧正常 ⇒ 该报错未阻断媒体链路，暂不处理。
- `updaterd.service` inactive dead（与之前镜像深挖一致：无 A/B 自动回滚，30 s health gate 只覆盖发布目录）。

## 5. 新增工具与门禁

- `.workbuddy/scripts/microduck-webrtc-live/md_webrtc_live_hello.py`
  — 只读握手探针，7/7 自检（含 2 组负对照），verdict 封顶 `LAN_SIGNALLING_REACHABLE`。
- `.workbuddy/scripts/microduck-webrtc-live/md_webrtc_live_consumer.py`
  — 真机 consumer 完整 SDP/ICE + 视频帧对拍；证据输出路径可用 `MD_WEBRTC_LIVE_OUT` 覆盖。
- `.workbuddy/scripts/microduck-webrtc-live/selftest_all.sh` ⇒ `ALL_WEBRTC_LIVE_SELFTESTS_PASS` rc=0。
- aiortc 运行环境：临时目录 `/tmp/md-webrtc-live`（uv Python 3.12 + aiortc 1.17.2 + websockets 17.4，
  aliyun 镜像）；项目主 venv 无 aiortc，**不要拿主 venv 跑对拍**。

## 6. 边界与下一步

- 本轮 **未写任何寄存器/配置/固件/镜像**；未建 datachannel、未发任何机器人 RPC。
- WebRTC 只读视频：`INTEROP_UNVERIFIED` → **`MEDIA_CONNECTED`（真机实测）**。
  `ship_verdict=NOT_SHIPPABLE` 不变（舵机离线、五项未过）。
- 要在 App 侧闭环：把真机 SDP/ICE 用本项目 `WebRtcSignalling.kt` 协议族回放，核对
  `sdpMid`/ICE 候选解析；此前 `parsePeer` 已修过把 `sdpMid` 误当 ICE 的问题（`check_webrtc_consumer.py` 门禁）。
- 安全提醒：第一段固件同网段**零鉴权**，任何 LAN peer 能看摄像头并启动会话（一手 `:247-253`）；
  这是 bench 可接受、home 不可接受的既定风险，不要把它当 bug 静默忽略。
