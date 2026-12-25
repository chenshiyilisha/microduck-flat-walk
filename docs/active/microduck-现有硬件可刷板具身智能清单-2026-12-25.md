# 以现有硬件，具身智能还有什么能刷到板子上（2026-12-25 一手盘点）

## 1. 板端真实账本（SSH 实测，非官方规格照抄）

| 项 | 实测 |
|---|---|
| SoC / 内存 | RK3566，4×Cortex-A55 @1.6GHz，**963Mi RAM（可用 666Mi，swap 481Mi）** |
| 存储 | 57G SD，已用 18G，**空闲 40G** |
| 内核 / NPU | `6.1.115-vendor-rk35xx`；`/dev/dri/by-path/platform-fde40000.npu-render -> renderD129`；`fde40000.npu` devfreq；`/usr/lib/librknnrt.so` |
| 推理运行时 | **ONNX Runtime 1.31.1**（≥1.23.x 门禁）；Python 有 `onnxruntime`/`numpy`，**无** `torch`/`cv2`/`scipy`/`rknn` Python 绑定 |
| 视觉 | `/dev/video0..9`，`v4l2-ctl` 实测 1920×1080 NV12/UYVY；`rkaiq_3A.service`、`mediad.service`（WebRTC）在跑 |
| 音频 | `card 1: aic3104` capture + playback 均在线（Mic3R 单声道 + 喇叭） |
| 本体接口 | `/dev/ttyS2` 舵机总线（15×HD-1910）、`/dev/i2c-4` ToF 8×8、`/dev/i2c-pihat` |
| 在役策略 | 9 个模型目录，单文件 0.87–6.6MB（65D/15D MLP ONNX）；`robotd` 50Hz 闭环 |
| 感知栈 | `/usr/local/lib/md-perception-ring/` 33 个模块；5 感官环、15Hz ToF 决策、L1/L2/L3 分层契约、安全守护、黑匣子、防变砖网、**GameSir 手柄桥**均常驻 |

## 2. 已经刷上板、正在跑的具身能力（不需要再「刷」）

- **NPU 目标检测**：`/opt/robot/detector/current/duck_detect.rknn`（3,851,471 B，magic `524b4e4e` = RKNN）+ `.onnx` 10.5MB CPU 兜底；`/etc/robot/robotd.toml:360` `[duck_detector] enabled = true`，`hz = 2.0`（上游注释：满速会到 95°C、CPU 降 408MHz，故 2Hz 是热限不是偏好）。`mediad` 在摄像头帧上找「别的 Microduck」，约 60ms/次。
- **50Hz 运动控制 + 多槽策略**：`robotd` + 7 策略槽 + skills，ONNX 权重 1MB 级。
- **5 感官感知环 + 15Hz ToF 决策闭环（plan-only）**：camera/ToF/head-IMU/mic + 音频输出；`md_tof_nav_onnx.py` 已把官方 IsaacLab 1343 维 / 10 帧 ToF 上层导航观测契约适配到本板 65D walker，**但无 L2 权重**。
- **L1/L2/L3 分层契约**：`md_active_perception_stack.py` 明确 1GB 板不能跑 7B VLM，L3 只是外部推理器意图契约（仅授权有界 gaze hint），L2 是 1343 维 ToF ONNX 槽。
- **本地 gateway / WorkBuddy 适配**：`md_workbuddy_gateway.py` 已做配对密码、hmac、DNS-rebinding 防护与 `gate_ok` 零意图门控。

## 3. 以 1GB / 0.8 TOPS 真正「还能刷」的清单

### A 档：现在就能刷、可闭环（推荐）

| 能力 | 型态 / 大小 | 依据与落点 |
|---|---|---|
| **自训练/社区检测权重替换** | `.rknn`（INT8，3.85MB 级） | `[duck_detector] model=` 直接指向自有 `.rknn`；RKNN Model Zoo 对 RK3566 支持 YOLOv5/8/10-nano（上游实测 yolov8n 18.2FPS、本板检测器 2Hz 热限）。fanhao 社区 2026-12-03 已做「追激光」验证视觉→头腿策略通路 |
| **离线语音意图（Whisper-tiny INT8 或 Vosk）** | ~10MB 权重 / 小模型 | RK3566 首选 Whisper-tiny（39M），**不要用 base**（解码延迟/内存溢出）；fanhao Studio 已内置板载 Vosk 离线语音用法。输出意图 → `robotctl robot do <skill>`，不接 1.5B LLM |
| **65D/15D 运动策略 ONNX** | 0.9–6.6MB | 唯一能替代 50Hz 本体控制的形态；当前 S3v10 / S4f / S4g 是排队中的定版候选，过门才刷。注意 HD-1910 `kp_fw=8.0` / 15 关节与官方 XL330 / kp5 不兼容，**官方与社区权重不可直接刷** |
| **1343D ToF 上层导航 / LoGo / DISaM ONNX** | 训练后 ONNX | `md_tof_nav_onnx.py` + `md_active_perception_stack.py` 管线已就位，缺的是按本板 65D walker 训练出的 L2 权重；配合 `gate_ok` + CAP + 避障，属「上层残差速度」而非直驱电机 |
| **轻量规则/传统 CV 技能** | 纯 Python / numpy | 激光点跟随、色块/地标、ToF 避障几何、NFC 模式切换等，1GB 余量充足 |

### B 档：能刷但不能实时在环（只适合低频语义层）

- **ACT（LeRobot 单图 ONNX 量化 INT8）**：模仿学习里最容易上 ARM 的一档，2GB 起更稳，1GB 仅可低频试跑。
- **SmolVLA（450M，拆 vision_encoder / llm_backbone / action_head 三子图 ONNX）/ Octo（93M）/ EdgeVLA-Tiny（164M）**：FP16 权重+激活分别约 858MB / 313MB，**在 963Mi 板上直接吃光内存**；即使量化压缩到 MB 级，RK3566 0.8 TOPS + 32bit LPDDR4 带宽也达不到 10–50Hz 控制频率。只能作为 1–2Hz 语义规划并异步解耦，且公开仓库尚无 VLA→Microduck 13 维 command 的桥接实现。
- **0.5B 级小语言模型（SmolLM2-135M 等）**：可跑但延迟为秒~分钟级，不能进运动环。

### C 档：明确刷不了（数量级差距）

- **OpenVLA 7B / π0 3B / RT-2 55B**：需约 50–200 TOPS，本板 0.8 TOPS INT8。
- **YOLOv8n-seg 等分割模型**：RK3566 实测 <1FPS。
- **Qwen2.5-1.5B 级对话**：2GB 实测解码 3.4 tok/s、峰值 RSS 1.0–1.4GB，1GB 板不可用。
- **实时 VLA 闭环**：需要 RK3588（6 TOPS）/ Jetson Orin Nano 级平台。

## 4. 落点结论

以现有硬件，具身智能的**正确形态是「1GB 板上的分层具身」**：50Hz MLP 运动策略管本体、2Hz NPU 检测管视觉、Whisper-tiny/Vosk 管语音意图、1343D ToF ONNX 管上层导航、低频语义层走外部推理器契约。真正值得继续刷的是 **A 档中缺权重的 L2 导航 ONNX 与离线语音意图**，以及排队中的 65D 定版策略；VLA 在本板不是「怎么优化」的问题，而是硬件数量级不匹配。

**硬边界不变**：`autonomous=false`、`ship_verdict=NOT_SHIPPABLE`；任何新权重上板前均须过 `md_sitstand_approval.py` / `md_policy_swap_guard.py` / `md_boot_recovery_net.py`。

### 主要资料来源
- 一手：板端 SSH 实测（`lscpu`/`free`/`df`/`/dev/dri/by-path`/`v4l2-ctl`/`arecord`/`robotd.toml`/`librknnrt.so`/`duck_detect.rknn`）
- 上游/社区：`pollen-robotics/microduck`（`docs/project/npu-bringup.md`、`duck_detect/`）、`airockchip/rknn_model_zoo`、`fanhao375/microduck-replica`（2026-12-03 追激光、Vosk 离线语音）、`kissqy/Microduck-kissqy`、RKNN 端侧实测与端侧 agent 分级资料
