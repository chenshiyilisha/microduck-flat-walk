# MicroDuck A2/A5/A6 判据落地：KWS 验收协议 + 指令防火墙覆盖 + AEC 自唤醒（2026-12-12）

> 360° 审计剩余三项落地。纯离线、零板写、零刷机、零 intent。
> 用户插话"有问题记得查资料"纠正了一处标准号疑点（结论：标准真实，但限值来源需标"解读非正文"）。

---

## 0. 查资料纠偏：JB/T 14938-2025 标准号

审计报告引用的 **JB/T 14938-2025** 在前序检索中一次未出现（出现的是 GB/T 36464.2/.4、GB/T 37036、TAF 043-2019），本轮怀疑其有误。两轮 WebSearch 官方平台核实：

- **标准真实存在**：全国标准信息公共服务平台 `std.samr.gov.cn` / 国家数字标准馆 `ndls.org.cn` 显示《家用及类似用途智能家电控制器 语音模组技术规范》，标准号 JB/T 14938-2025，发布 2025-05-09、实施 2025-11-01、现行、备案号 100626-2025（2026-12-12 查证）。
- **但限值来源要分层**：审计报告写的"静音≤1 次/中噪≤3 次/响应≤500ms"来自 antpedia 标准解读；**标准正文需购买，非一手原文**。判据据此把"限值来源标注"做成硬检查项，标"解读非正文"，不假一手法。

---

## 1. A2 KWS 验收四指标协议判据

`md_kws_acceptance_judge.py` — 真判 **15/15 `KWS_ACCEPTANCE_OK`**、自检 **6/6**。

KWS 未上板，本判据**不测声学**，只验验收协议本身的字段/口径/分母是否成立：

| 硬条件 | 依据 | 失败后果 |
|---|---|---|
| 四指标联合：唤醒率 / 误唤醒 / 响应时延 / 待机功耗 | 百度开发者中心、Apple DET | 只报单点唤醒率无验收意义 |
| 误唤醒按"次/24h"而非百分比 | TTAF 043-2019 `W/(24×10)` | 连续音频 99.9% 静帧让 accuracy 虚高 |
| 三场景：安静 / 中噪 / 自播报回声 | TTAF 043-2019 表1 + A6 | 缺自播回声漏掉项目特有冲突 |
| cooldown ≥ TTS 尾音 + 统计充分性 ≥24h / 每格 ≥50 | Home Assistant cooldown、GB/T36464.2 | 回声重复计数 / 样本不足 |
| 标准号官方核实 + 限值标"解读非正文" | std.samr.gov.cn / antpedia | 假一手法 |
| 二次确认工作点 | 21ic `24→0.24 次/天` | 阈值兑换率单向，调阈值拆东补西 |

负对照：缺指标 / 百分比口径 / 篡改限值来源标注 → 翻红。踩坑：`99.9%` 里的 `%` 被 Python `%` 格式化当格式符，改为 `.format()` 修复。

---

## 2. A5 指令防火墙语义覆盖审计

`md_cmd_firewall_judge.py` — 真判 **22/22 `CMD_FIREWALL_AUDIT_OK`**、自检 **8/8**。

### 2.1 源码核实（先查再下结论）

| 分层 | 项 | 源码锚 |
|---|---|---|
| SAME（已覆盖） | 关节限位 clamp | `duck-control/src/deployment.rs:133 clamp_command()` |
| SAME | STALE 禁重放 | `control_socket.py` / `input_channel.py` / `service_channel.py` "no action replay" |
| SAME | NaN/inf 整批拒绝、deadman、plan-only 白名单 | 项目既有（历史判据） |
| SAME | trip 计数（日志限速） | `duck-control/src/safety.rs:157` |
| ENHANCEMENT（未覆盖） | 关节指令令牌桶限速 | 全树无 token bucket |
| ENHANCEMENT | 一步突变 Δu_max 检测 | 全树无 sudden jump/slew 关节层 |
| ENHANCEMENT | LOCKDOWN 保持最后安全位姿 + 显式解锁 | 全树无 lockdown/last safe pose |

**关键诚实点**：全树 grep 到的 rate-limit 都是网络层（`remote-access-design.md` 1200 req/60s peer）与日志 trip，不是关节指令层。`Absent` 是逐条核对后的事实，**不是"缺失告警"**。

### 2.2 判据复刻三语义

- 令牌桶：`min(capacity, tokens + refill·dt)`，允许突发但稳态限速；枯竭拒绝。
- 突变：`|u_k − u_{k−1}| > Δu_max` → 拒绝并**保持上一安全值**（多轴取最大偏差，避免各轴独立限幅扭方向）。
- LOCKDOWN：故障即锁存、开机默认锁定、仅显式解锁、保持最后安全位姿。

负对照：篡改 clamp 源码锚 / 令牌枯竭仍放行 / 突变超限仍放行 / 故障后自动解锁 → 全红。

架构边界：RoboShield v2 是 ROS2/DDS 内联网关（1.37µs/6 关节），我方是 Unix socket + intent 层；**只借语义不搬实现**，三处 ENHANCEMENT 上板须另行拍板。

---

## 3. A6 AEC 自反馈回声冲突判据

`md_aec_selfwake_judge.py` — 真判 **16/16 `AEC_SELFWAKE_OK`**、自检 **7/7**。

### 3.1 板上证据核实（`audio-config-probe-20261212.json`）

- `[audio] enabled` / `greet = true`：注释掉但默认 true → voice 真实存在；
- "The mic is read whenever [audio] is on" → **mic 常读**；
- ALSA `plughw:aic3104` 播放设备 + mic worker 从同设备 `,0` capture → **播放/拾音同 codec**；
- **无 AEC / 无播放期门控配置痕迹**。

结论：KWS 未上板，故**不是现网故障**；但 wake-greet 已刷（静默 60s 返回播 Greet），若 KWS 落地，播放 Greet 时自唤醒是项目功能组合产生的真实设计约束。

### 3.2 三层防护决策（判据复刻）

1. **AEC 参考通道（根治）**：把播放参考 r 喂给 AEC/唤醒模型。Amazon iAEC 论文：DDD 任务 FRR 降 56%、算力低两数量级；残差回声与参考相关度高（无近端）→ 抑制唤醒词表示（US12033631B1 专利语义）。
2. **播放期动态抬阈值 + 近端存在性（低成本折中）**：仅当"当前帧能量主要来自播放回声"时抬门限；播放间隙立即恢复，否则连续错过插话。**不能用调高门限修自停**（真 barge-in 一起死）。
3. **半双工 mic 门控（兜底）**：播放期静音/抬门限，牺牲 barge-in；VAD 播完延迟"回声尾巴"再恢复。

约束：`trigger_level` 多帧投票（社区经验 3 帧 / 0.75–0.78）；`cooldown ≥ TTS 尾音`。

负对照：篡改板上音频锚 / 无 AEC 无门控竟判 SAFE（应 RISK）/ cooldown 短于尾音仍放行 → 全红。

踩坑：证据 JSON 的 raw bytes 含转义反斜杠 `\"`，字面锚不命中；改为解析 JSON 取字符串值后核对。

---

## 4. 一手来源（均 2026-12-12 查证）

| 主题 | 来源 | URL |
|---|---|---|
| JB/T 14938-2025 标准真实存在 | 全国标准信息公共服务平台 | https://std.samr.gov.cn/hb/search/stdHBDetailed?id=39DF311C1BD5B00FE06397BE0A0A304D |
| 限值（二手解读，正文需购买） | antpedia | https://www.antpedia.com/standard/1222268179-10.html |
| 安静/中噪/自噪声场景 + 误唤醒 W/(24×10) | TTAF 043-2019 | http://www.taf.org.cn/upload/AssociationStandard/TAF-WG7-AS0043-V1.0.0%202019%20智能产品语音识别测评方法%20第二部分：智能音箱.pdf |
| 唤醒正确率≥95%/误唤醒≤1次24h/响应≤2s | GB/T 36464.2 解读 | https://m.antpedia.com/standard/1404905461-10.html |
| 修正 DET（FAR/hour vs FR）+ 两阶段检测 | Interspeech 2018 Hey Siri | https://ia803101.us.archive.org/view_archive.php?archive=/15/items/Interspeech2018Proceedings/Interspeech%202018%20Proceedings.zip&file=IS18PROC/2204.pdf |
| 二次确认 24→0.24 次/天 + 0.3mW/200ms 代价 | 21ic | https://www.21ic.com/a/1017861.html |
| 规则引擎+令牌桶+突变+LOCKDOWN+1.37µs | RoboShield v2 | https://discourse.openrobotics.org/t/roboshield-v2-an-inline-command-firewall-gateway-for-ros-2-rust-rclrs-two-domain-bridge-sros2/58826 |
| 先钳位再 a_max·dt 限速、多轴整矢量缩放 | RobotLens | https://robotlens.dev/learn/velocity-acceleration-limits-smoothing-robot-commands |
| MAVLink2 时间戳进哈希+严格递进 | replay & freshness | https://github.com/darkanalytica1/uas-cyber-threat-model/blob/main/docs/04-replay-and-freshness.md |
| SLS/SMS 限速语义 + STO/SS1/SS2/SOS | Synapticon | https://www.synapticon.com/zh/motion-control-academy/sicher-begrenzte-geschwindigkeit-sls-sms |
| iAEC 自唤醒机理与量化收益 | Amazon Alexa AI 论文 | https://cdn.amazon.science/e5/c8/47db462c4815b13397f0d7fcd186/implicit-acoustic-echo-cancellation-for-keyword-spotting-and-device-directed-speech-detection.pdf |
| 播放期双讲检测+相关性判近端 | US12033631B1 | https://unfoldip.com/patents/US12033631B1 |
| 全双工/按键/半双工三模式 | 京东 JoyInside | https://joyinside.jdcloud.com/handbook/part2-%E8%AF%AD%E9%9F%B3%E5%AF%B9%E8%AF%9D%E6%8E%A5%E5%85%A5/05-hardware-and-audio.html |
| 阈值 0.75–0.78 + trigger_level 3 + VAD | openWakeWord 调优社区 | https://rkavs.com/openwakeword-tuning-zero-false-alarms-voice-2026 |
| L4 爆发封锁对扬声器回声回路 | 腾讯云 | https://cloud.tencent.com/developer/article/2738776 |
| barge-in 受限于 AEC | HCI.TOP | https://hci.top/en/handbook/M3.09.1 |
| cooldown 不短于 TTS 尾音 | Home Assistant 源码 | https://errors.standardbeagle.com/home-assistant/core/duplicate-wake-up-detected/ |

---

## 5. 门禁与台账

- 三判据工具：A2 真判 15/15 + 自检 6/6；A5 真判 22/22 + 自检 8/8；A6 真判 16/16 + 自检 7/7。
- 门禁新增 §4.114（+21）、§4.115（+30）、§4.116（+23）；§4.61 工具数硬编码 70→73。
- 台账新增 `kws-acceptance`、`cmd-firewall`、`aec-selfwake` 三条目，判据数 2630→2704。
- 证据：`.workbuddy/evidence/{kws-acceptance,cmd-firewall,aec-selfwake}-20261212.json`。

---

## 6. 诚实边界（不假绿）

- 标准数值是家电/智能终端口径，桌面机器人是参考非强制认证，须我方场景重标（唤醒词/房间/音量/距离）；限值来自标准解读非正文原文。
- A2 是纯协议判据非真测声学；KWS 未上板。
- A5 三处 ENHANCEMENT 是我方实际未覆盖（不是判据失败），上板须拍板；只借语义不搬实现。
- A6 KWS 未上板，属前瞻设计约束非现网故障；无公开定量门限抬升曲线（各家经验调参）；真 AEC 涉及音频硬件路由（B-5）需拍板。
- 三判据均为 Python 复刻 + 源码锚/一手文档核对，非真机故障注入。
- 零板写、零刷机、零 intent、`ship_verdict = NOT_SHIPPABLE` 不变。

## 7. 360° 审计闭环状态

A 级 6 项：A1 KWS 声学判决门 ✅、A2 KWS 验收协议 ✅、A3 看门狗语义 ✅（NOT_APPLICABLE 诚实结论）、A4 ramoops 可行性 ✅（NOT_FLASHED）、A5 指令防火墙覆盖 ✅、A6 AEC 自唤醒 ✅。
剩余 B 级（需拍板/物理）：KWS worker 上板部署+声学、待机状态机刷机、ramoops 写板、热降频联动、AEC 音频路由；C 级现场物理：IMU 六面法、舵机标定、低压听感、误唤醒 24h 实测、人耳听感。物理门仍关。
