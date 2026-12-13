# MicroDuck KWS 声学判决门判据（A1 落地，2026-12-12）

_用户诉求：「继续做，顺便再查查有没有空白，查查资料」。_
_性质：**纯离线**判据落地（零板写、零刷机、零 intent）。落地 360° 审计 P0 首选 A1。_
_铁律不变：`UNVERIFIED≠PASS`、上游有≠板上有、`ship_verdict=NOT_SHIPPABLE`。_

---

## 1. 本轮最重要的：一个关键订正

360° 审计 A1 原设想是补一层「KWS 分数 → 判决门」（迟滞双阈值 + 多帧投票 + 静音门控 + 二次确认 + 冷却）。本轮一手检索 + 源码核对带来一个**推翻原设想的订正**：

- sherpa-onnx 的 `KeywordSpotter` 是**短语级解码**，它自己就带完整判决链：
  - `keywords_threshold = 0.25`（作用在**每个关键词 token 的平均后验概率** `ys_prob`，不是 logit，不是最终分数）；
  - `num_trailing_blanks = 1`（关键词后必须出现的尾随 blank 帧）；
  - 连续约 1.5s 静音后自动 `Reset()`（`trailing_silence > 1.5`）；
  - 命中即写 `result.keyword` 并回到词图根节点。
- 更关键：`KeywordResult` **不返回置信度**——只有 `keyword / tokens / timestamps / start_time`，拿不到 `ys_prob` 或任何 score。

**结论**：若按 A1 原始设想「在 sherpa 输出上再叠一个概率阈值门」，是①重复判据（sherpa 已经判过了）、②拿不到分数（公开 API 无置信度）。所以本判据把「判决门」重新定位成**两层**，只判 sherpa 不提供的那一层。

> 这条订正本身就是本轮「查空白」的产出：不是多做一个门，而是先搞清楚门该装在哪一层。一手依据见 §5。

---

## 2. 两层判决架构

| 层 | 谁负责 | 内容 | 本判据如何处理 |
|---|---|---|---|
| **L0 短语级判决** | sherpa-onnx 内置 | 词图 trie/Aho-Corasick 匹配 + 每 token 平均后验阈值 + 尾随 blank + 1.5s 静音 Reset | **只核实源码锚 + sha 存在，不重造**；断言 `KeywordResult` 无置信度字段 |
| **L1 应用层后处理** | 我方要实现 | 能量/静音门 → 多帧投票 + 迟滞 → 二次确认 → 冷却 → 播放期门控 | **纯函数复刻 + 真值表 + 负对照** |

L1 为什么必要：microWakeWord-rs 官方文档明确「冷却属于 Listener 层，Detector 层不带冷却，因为不知道墙钟策略」；openWakeWord 用 `confirmation_frames`；Orion 用滑窗 5 + 能量门 `2×噪声底 & RMS≥30`。这些都是**与置信度无关的防抖**，正是 sherpa KWS 不提供、需要在应用层补的。

---

## 3. L1 判决门状态机（复刻，注入阈值）

```
音频帧 → [能量/静音门 RMS<max(2×噪声底,30)? 丢弃]
       → [滑窗5帧投票: ≥4帧过 hi=0.85 且全部 ≥ lo=0.55]
       → [二次确认: 200ms 窗口复判, 通过率≈1%]
       → [冷却 1500ms: 一次发音只触发一次]
       → [播放期门控: wake-greet 播 Greet 时拒判, 防自唤醒(A6)]
       → FIRE
```

- **迟滞**：未 armed 时 ≥hi 进入，armed 时 <lo 退出；带太窄=单阈值，太宽弱发音打不进来。
- **投票**：5 帧中 4 帧过 hi，允许 1 帧短暂掉到 ≥lo（抗抖动）；窗口越长越稳但加时延。
- **二次确认**：第一级 0.90 触发后缓存 200ms（≈6 帧），第二级重算后验，通过率约 1%。误唤醒 `N=N1×P2`（24×1%=0.24），漏唤醒 `F=1-(1-F1)(1-F2)`（1.0%→1.3%）。
- **冷却**：默认 1500ms（microWakeWord-rs Listener 默认 1.0s、Vosk 2s、百度/21ic 1.5s）；只防一次发音拆成多次，**不降误判**。
- **能量门**：相对噪声底 2× 且绝对 RMS≥30（Orion 一手）；50Hz 嗡声能把概率打到 1.000，这类误唤醒**调阈值无效，只能靠能量门/陷波**。
- **播放期门控**：板上已刷 wake-greet（静默 60s 返回播 Greet），若未来 KWS 常听，播报期存在自唤醒风险（360° 审计 A6），L1 直接拒判。

### 阈值兑换率（证明「换判据优于挪阈值」）

| 阈值 | 误唤醒(次/天) | 漏唤醒(%) | 判定 |
|---|---|---|---|
| 0.90 | 24.0 | 1.0 | 误唤醒超标 |
| 0.975 | 2.6 | 2.2 | 超标 |
| 0.99 | 1.8 | 3.2 | 两端越线 |
| 0.995 | 1.5 | 4.5 | 漏唤醒超标 |

- 每 +0.01：误唤醒 ÷1.33、漏唤醒 +0.24 个百分点；0.99 后曲线变平，剩下的是同音素序列误判，**升阈值只会连真唤醒一起切掉**。
- 加二次确认：误唤醒 24→**0.24**（×100），漏唤醒仅 +0.3 点，代价 +200ms 延迟 +0.3mW +6.4KB 缓冲。

> 这些数字是别人硬件/唤醒词/噪声场景下的**量级参考**，不可照搬；须用我方麦克风、唤醒词、场景重标。

---

## 4. 判据实现与验证

- 工具：`.workbuddy/scripts/microduck-stable-motion/md_kws_decision_gate_judge.py`（台账 `kws-decision-gate` 条目的 `entry`）。
- 一手源码锚落 `.workbuddy/evidence/kws-decision-gate-20261212/`（4 文件，经 GitHub contents API 拉取 + sha 锚）：
  - `keyword-spotter.h`（sha `81de6cdf…`）：4 个默认值 + `KeywordResult` 无 score 字段；
  - `transducer-keyword-decoder.cc`（sha `61c2d6aa…`）：`ys_prob >= matched_state->ac_threshold` + 尾随 blank 双门；
  - `keyword-spotter-transducer-impl.h`（sha `19b42567…`）：`trailing_silence > 1.5 → Reset`；
  - `context-graph.cc`（sha `6ef72918…`）：trie/fail/output 指针 + 每词 ac_threshold。
- 自检 **14/14 ALL_PASS**；真判 **KWS_DECISION_GATE_OK 42/42**（控制台 rc=0）。
- **负对照（真红，非空绿）**：
  - 篡改源码锚（把 `keywords_threshold = 0.25` 换成 9.99）→ `KWS_DECISION_GATE_FAIL`；
  - 二次确认通过率退化到 50% → 误唤醒回到 12 次/天（不达标）；
  - 迟滞 hi/lo 参数对调 → 行为改变；冷却设为 0 → 满窗高分每 5 帧重复触发。
- 真值表覆盖：真唤醒触发 / 单帧瞬态尖峰拒绝 / 抖动掉帧仍触发 / 迟滞带拒绝 / 冷却阻挡+释放 / 嗡声能量门拦截 / 真声能量门放行 / 播放期防自唤醒 / 二次确认首帧不触发 / 开机短窗不判分。
- 门禁：新增 §4.112（selftest 14 + 真判 42 = 56 判据），§4.61 硬编码 `68 tools → 69 tools`；台账 `tool_criteria_current 2522 → 2578`，新增 `kws-decision-gate` 工具条目。

---

## 5. 一手来源（均 2026-12-12 查证）

| # | 来源 | URL | 支撑点 |
|---|---|---|---|
| 1 | 百度开发者中心《关键词与唤醒词识别：指标、架构与工程落地》 | https://developer.baidu.com/article/detail.html?id=10101492 | 判决门 Python 代码（迟滞+投票+冷却）、四指标口径、两级架构、归因分布、自反馈 |
| 2 | 21ic《每天误唤醒 24 次，离线语音芯片该设几道门限》 | https://www.21ic.com/a/1017861.html | 阈值兑换率 0.90→0.99 表、二次确认 24→0.24、静音门控 14→0.9、能量门 |
| 3 | 21ic《嵌入式编程优化智能音箱唤醒率》 | https://www.21ic.com/a/1014844.html | 连续帧+冷却 C 代码、动态阈值、AEC 参考、pre-roll、DMA 优先级 |
| 4 | microWakeWord-rs 官方库文档 | https://akash-kamat.github.io/microwakeword-rs/models/tuning · /listener/cooldowns/ | 阈值与滑窗须一起调、冷却默认 1.0s、Detector 无冷却 |
| 5 | Orion 唤醒词工程记录（GitHub 一手） | https://github.com/MultiX0/orion/blob/main/docs/WAKEWORD.md | 滑窗 5、cutoff 0.96、能量门 2×噪声底+RMS30、多维度验收 |
| 6 | sherpa-onnx KWS 源码（GitHub 一手） | https://github.com/k2-fsa/sherpa-onnx/tree/master/sherpa-onnx/csrc | L0 内置判决链默认值、无置信度输出、1.5s 静音 Reset |
| 7 | IEEE Access《Deep Spoken Keyword Spotting: An Overview》 | https://doi.org/10.1109/ACCESS.2021.3139508 | KWS 方法综述（一手论文） |

二手/量级参考已明确标注，兑换率数字只作方向证明，非我方保证值。

---

## 6. 边界与状态

- 本判据是 **Python 状态机复刻 + 源码锚核对**，不是真跑 sherpa KWS、不是真麦克风/真声学。
- 阈值数字（hi0.85/lo0.55/5帧4票/1500ms/2×RMS30/200ms 二次确认）来自别人硬件与唤醒词，**不可照搬，须我方现场标定**。
- KWS 未上板、未测唤醒词/误唤醒/功耗；「可编译 ≠ 听懂唤醒词」仍然成立。
- wake-greet 播报期自唤醒是已刷固件 × 未来 KWS 的特有冲突，L1 已留门控位，但真 AEC/音频路由属 B 级需拍板。
- 本轮零板写、零刷机、零 intent、零上力、零物理门、零站立。`ship_verdict = NOT_SHIPPABLE` 不变。
