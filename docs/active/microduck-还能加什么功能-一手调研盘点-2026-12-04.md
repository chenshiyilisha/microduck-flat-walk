# MicroDuck 还能加什么功能 — 一手调研盘点

_2026-12-04，触发：用户「还能加什么功能，查查资料」。_
_方法：一手固件源码 + 官方/社区生态资料 + 本仓已有功能文档逐条对账。_
_**本文件只做盘点与建议，未改任何代码/固件/配置**；`ship_verdict=NOT_SHIPPABLE` 不变。_

---

## 0. 结论速览

按「落地代价」把可加功能分四层：

| 层 | 含义 | 代表项 | 当前状态 |
|---|---|---|---|
| ① | **上游源码现成 IPC / crate**，硬件前置多已满足 | 多鸭合唱、摸头检测、找同类鸭、发声表情 | 需上板确认 fanhao 基线是否搭载 |
| ② | **软件侧，板子离线可做** | WebRTC 只读视频、扫码配网、只读诊断、写治理 | 大部分已做，剩真机对拍 |
| ③ | **需整机在场**，软件已备好只待上板 | #113 HOME、五项判据、ToF 重标定 | BLOCKED（板子离线） |
| ④ | **需额外硬件或真开发** | 语音唤醒、人脸追踪、自主行为、自充电 |  Relational：官方有参照但不等于现成 |

关键诚实点：**第①层全部来自 `pollen-v0.15.1` 上游源码，不等于你这台板子就有**。板子基线是 fanhao control.48 fork（API_VERSION 40 或 16），这些 method 是否真路由，必须上板用 `system.info` + `robot.skills` + `robot.health` 只读实测——一律标 `UNTIL_BOARD_CHECK`。

> **2026-12-04 晚订正**：板子上线后已做只读 RPC 能力面普查，三件套全部板上实证 `OK`（`system.info`=duck-6a07/serial c72927d8ba6070f9；`robot.skills`=4 覆盖技能+2 内建；`robot.health`=healthy=false 舵机未接）。另实证 `system.pairingPin` 仍在出厂 PIN 000000、`net.status`/`pad.status` 板上真有。完整结论与「问错 socket」判据陷阱见 `microduck-RPC能力面板上实证-上游有变板上有-2026-12-04.md`。注意 `system.*`/`net.*`/`pad.*` 归 **configd.sock**、`robot.*` 归 **robotd.sock**，`detector.check` 走 btd BLE 路由——robotd 的 `is not served by robotd` 是转发拒绝，不是方法不存在。

---

## 1. 第①层：上游现成能力（最值得先看，因为可能"接个调用就有"）

一手锚点：`.upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full/`
（`duck-ipc-proto/src/lib.rs` 方法表 + 各 crate 源码；systemd units 7 个 daemon）。

| 能力 | 一手位置 | 硬件前置 | 你这台板子是否满足 |
|---|---|---|---|
| **多鸭合唱** `robot.chorale` / `chorale.beacon|heard|subscribe` | `robotd/src/chorale.rs`：BLE beacon 自组，低 ID 当指挥，`seat_all` 分声部，3s peer 超时，1.5s settle | ≥2 只鸭 + 音频 | `UNTIL_BOARD_CHECK`（需第二只鸭） |
| **摸头检测** `pet-detect` | `pet-detect/src/lib.rs`：40 波段 log-mel + 20KB CNN ONNX，1s 窗 @16kHz；`robotd/src/main.rs:1925` 挂载，需 `audio.enabled` | 板载 mic | ✅ HAT 有 TLV320AIC3104 + LMA2718 MEMS 麦（本仓 §选型一手已实测录到 4s/16kHz）；**固件是否启用 UNTIL_BOARD_CHECK** |
| **找同类鸭** `detector.check/install` | `duck-detect/src/lib.rs`：INT8 `.rknn`，320×320，2100 候选框，NPU 推理 | NPU | ✅ RK3566 带 0.8 TOPS NPU；⚠️ 训练仓 `duck_detector` 不公开（404），模型文件随镜像才有 |
| **发声 / 表情** `robot.sound` / `robot.mouth` / `robot.theremin` | proto 方法表；`robotd` 有 `has_voice = audio.enabled && bank 有 wav` | 喇叭 + sound bank | ✅ 喇叭 12-03 真机测过 PASS；`robot.sound` 是否路由 fanhao 线待核 |
| **姿态 / 凝视** `robot.pose` / `robot.mode` / `robot.head` / `robot.look` | proto 方法表；App 已调 head/look | 无额外硬件 | App 已部分调用；pose/mode 未用 |
| **头 IMU 流** `head_imu.frame/stream` | proto 方法表 | 装了 head IMU（BMI088）才有 | `UNTIL_BOARD_CHECK`（BOM 里 head IMU 是选配） |
| **账户** `account.login/status/logout` | proto 方法表 | 后端 | 本仓 C 类明确不做（无对应后端） |
| **手柄配对** `pad.pair/bind/...` | proto 方法表 | 手柄 | 官方 §8 Open 列为已路由未触达；手机作 central 时手柄无法重连（官方 fault 3），维持不做 |

**这一层最该做的第一动作**（只读、零风险）：板子上线后跑一次
`system.info` → 看 api_version / 服务清单；`robot.skills` → 看已装技能；`robot.health` → 看 has_voice / 各传感器。
一条 RPC 就能把"上游有"和"板上有"分开，不用猜。

---

## 2. 第②层：软件侧，板子离线也能推进

| 项 | 状态 | 证据 / 边界 |
|---|---|---|
| WebRTC 只读视频 consumer | 已实现（12-03） | 只收视频、控制通道不发 RPC；真机 SDP/ICE 对拍 `UNVERIFIED`（板子离线 + mediad 信令零鉴权 / 主线已 loopback-only） |
| `system.services` / `robot.skills` 只读 | 已做（12-03） | 修了顶层数组假绿；core 811/811 |
| 摄像头扫码配网独立进程 | 已做（12-04） | 5 模块 103 判据全绿，端到端真跑（真 QR→UYVY→socket→解码→net.connect）；上板需 `configd.service` 放行 robot 组（upstream fork，须用户点头） |
| AI 写类治理白名单 | 已做（12-03） | CONFIG/MOTION/DANGEROUS 能力目录 + JIT 120s/12 次 + 审计 7 字段 |
| API 版本下限硬拒 | 维持不做 | 台架 B 代 API16 < 31，加了会把唯一可测固件拒之门外 |

→ **第②层基本做尽**，剩余都是真机前置，不是软件缺口。

---

## 3. 第③层：需整机在场（软件已备好）

- **#113 / #141 关节 HOME + 五项判据**：上板第一动作 fold 0x0B 重校零位；工具链门禁 392 判据全绿，等板子。
- **WebRTC 真机 SDP/ICE 对拍**：需先拍板信令鉴权路线（受控 LAN / `system.authenticate` 门 / OAuth bridge 三选一）。
- **ToF 测距重标定**：出厂黑 liner 已确认是焊接/运输保护罩，拆掉才是正确状态；裸传感器三点 PASS（scale 1.02184 / offset 4.87mm），装回任何盖片需重做。

---

## 4. 第④层：需额外硬件或真开发（不是接线就有）

对照行业桌面机器人（Nova roadmap、CyboPal、LOOI、呼我 HUWO）与 CSDN 具身陪伴路线图，共同的"能打动人"的能力是人脸追踪、语音唤醒、表情、长期记忆、手势。我们板子有摄像头 / 麦 / 喇叭 / ToF / IMU，硬件底子够，缺的是软件栈：

| 功能 | 参照（非推的，有出处） | 前置 | 判定 |
|---|---|---|---|
| **语音唤醒 + 本地 ASR** | 官方 `duck-echo`（Vosk 本地模型、手柄 R3 开监听、中文「坐下/站起来」）；行业标配 Porcupine/Snowboy | 音频 HAT 已有；需 Vosk 中文模型 + 词表 | 价值最高，但属真开发 |
| **人脸检测 / 追踪** | Nova/CyboPal 已落地；OpenCV Haar 或 MediaPipe，RK3566 可跑 | 官方 `duck_detector` 只找鸭不找人 ⇒ 需新训练/新模型 | 真开发，非现成 |
| **自主行为 / 待机小动作** | CSDN 路线图：5–15 分钟随机转头/眨眼/发声，状态机即可 | 需整机看效果 | 纯软件但依赖整机 |
| **长期记忆 / 人格包** | 呼我 HUWO、Nova；属上层 AI，不是固件功能 | 后端 + 账号 | 超出当前固件范围 |
| **自充电 MicroDock** | 官方 playground，AprilTag 倒车入坞 + 磁性 USB-C | 打印件 + 坞；官方明标 sim-only 未真机验证 | 硬件项目，非软件 |

---

## 5. 建议顺序（按「一手价值 × 可验证性 × 代价」）

1. **上板读一次 `system.info` / `robot.skills` / `robot.health`** —— 把第①层从"上游有"变成"板上有"，零风险一条 RPC。
2. **发声 / 表情**（`robot.sound` / `robot.mouth`）—— 硬件已齐、喇叭已验证，最低成本新增可见功能。
3. **摸头检测** —— crate 现成 + 麦已有，主要是 `audio.enabled` 配置开关 + 真机验证。
4. **语音唤醒** —— 价值最高，但要引入 Vosk 中文模型 + 词表，属真开发，建议单独排期。
5. **多鸭合唱 / 找同类鸭** —— 前者需第二只鸭，后者 rknn 模型不公开，排最后。

第②③④层任一项动手前仍需按用户规矩确认（非本人提交代码先问；upstream fork 改动先问）。

---

## 6. 一手来源

- 固件源码：`.upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full/`（`duck-ipc-proto/src/lib.rs` 方法表、`robotd/src/chorale.rs`、`pet-detect/src/lib.rs`、`duck-detect/src/lib.rs`、`configd/src/net.rs`）
- 官方/生态：Pollen 原厂 `docs/design/mobile-app.md` §1/§7、`app-path-design.md`、`docs/project/roadmap.md` M5–M7；`pollen-robotics/microduck` README；HuggingFace `microduck-policies`
- 行业对标：Nova roadmap（novarobot.co.uk）、CyboPal 众筹报道、LOOI 拆解、呼我 HUWO 产品页、CSDN 具身陪伴机器人路线图
- 硬件一手：Radxa ZERO 3W 官网（RK3566 + Mali-G52）；本仓 `microduck-选型与打印位决策-官方HAT一手-2026-11-10.md`（TLV320AIC3104 + LMA2718 MEMS 麦实测）；`microduck-整机从零组装与调试完整教程-2026-12-01.md`（J2/J9 麦克风座）
- 本仓盘点：`microduck-安卓App-功能缺口与可加功能清单-2026-11-13.md` §7（已做尽的部分不重复）
