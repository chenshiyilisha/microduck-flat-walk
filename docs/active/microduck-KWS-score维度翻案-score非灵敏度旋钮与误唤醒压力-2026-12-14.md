# MicroDuck KWS score 维度翻案：score 非灵敏度旋钮 + 误唤醒压力测试（2026-12-14，纯离线零板写）

## 1. 背景与问题

板仍离线（SSH banner 被强制关闭，TCP 假 OPEN），真人/连板项待命。承接"用修复后真跑检验修复前旧结论"的方法论，本轮定位到第三个同类空白：

- 历史 `kws-synthetic-threshold-sweep-20261213.json` 扫过 `score ∈ {1.0, 3.0}`，全是修复前 worker、全 0 命中。前两轮翻了自定义词表、threshold，**`score` 维度从没在修复后验证**。
- 一个待检验的常识假设：**"score 是 boosting，调高会更灵敏、也更易误报"**。按铁律不能凭推演，先查一手源码。

## 2. 一手源码机理（推翻常识推演）

核对 sherpa-onnx v2.0.4 一手源码（sha 锚落证据，`kws-decision-gate-20261212/`）：

| 源码位置 | 逐字关键代码 | 含义 |
|---|---|---|
| `transducer-keyword-decoder.cc:126-127` | `ys_probs.push_back(exp(logprobs[token]))` | ys_prob 分量 = **纯声学后验**，无 score |
| `transducer-keyword-decoder.cc:143` | `new_hyp.log_prob = p_logprob[k] + context_score` | boosting score **只加在 log_prob**（beam 排序用） |
| `transducer-keyword-decoder.cc:157-164` | `ys_prob = mean(last level ys_probs); if (ys_prob >= ac_threshold)` | **判定门只看声学后验 + threshold**，不含 score |
| `keyword-spotter-transducer-impl.h:156/171` | `config_.keywords_score / keywords_threshold` 分别传入 ContextGraph | 两个参数走不同路径 |
| `keyword-spotter.h:61/63` | `keywords_score = 1.0; keywords_threshold = 0.25` | 默认值 |

**结论：`score` 不是灵敏度旋钮，判定门由 `threshold` 控制。score 只影响 beam 内部路径排序。所谓"调高 score 会误报"是常识推演错误——它不进入判定门。** 这是查一手资料的直接产物。

## 3. 一手真跑（本地 x64，与板上 live 同解码路径）

修复后 worker（sha `64ae2a36…`，同前两轮）走 `--stream-file`，`score` 与 `threshold` 分维度扫描，原始输出落 `kws-score-sweep-raw-20261214.txt`（120 行，sha `b4004f73…`）：

- **A 段**（score 边界）：`score∈{0,1,2,3,3.5,4,4.5,5} × 3 音频 × 3 轮 @th=0.25`
- **B 段**（误唤醒压力）：`neg × score∈{0,1,3,5,10} × th∈{0.01,0.25} × 3 轮`
- **C 段**（救回测试）：`xiaoya/xiaozhi × score∈{1,3,5} × 3 轮 @th=0.85`

共 **40 组 × 3 轮 = 120 次，全部确定性、零不一致**。

### 3.1 A 段：score 边界（@th=0.25）

| 词 | 命中 score 集合 | 最后命中 | 首个漏检 |
|---|---|---|---|
| 小鸭小鸭 | 0 ~ 4.5 | 4.5 | 5.0 |
| 小智同学 | 0 ~ 4.0 | 4.0 | 4.5 |
| neg | 无 | 无 | 0.0（从不命中） |

**反直觉：`score ≥ 5` 两正例全漏——score 有上界，不是越大越灵。** 合理的解释（源码层面）：过高 boosting 扰乱 beam 路径选择，使最优路径不再是正确匹配路径。小智同学比小鸭小鸭先漏（4.5 vs 5.0），与 threshold 扫描里小鸭小鸭先漏的顺序相反——两个参数的交互很微妙，进一步说明不能凭直觉调参。

### 3.2 B 段：误唤醒压力测试（neg）

`score∈{0,1,3,5,10} × th∈{0.01,0.25}` 共 10 个组合 × 3 轮，**neg 全部零误报**（0 组命中）。即便在最宽松 th=0.01 + 最高 score=10 的压力组合下也不误报——这与源码机理一致（score 不进判定门，且 neg 声学后验达不到门限）。

### 3.3 C 段：score 救不回高 threshold

`th=0.85`（threshold 扫描里两正例全漏的档位）下，`score∈{1,3,5}` 全部救不回（0 组命中）。**score 与 threshold 不可互换**：threshold 抬过判定门后，boosting score 无力回天。

## 4. 结论：严格单变量对照翻案 + 工程指导

三批 wav sha 与修复前逐字一致（`dd250489`/`c56a7d43`/`294e0b4f`），worker/src/keywords sha 同前两轮 ⇒ 音频/词表/模型/threshold 全不变，只换解码链：

1. **修复前 `score=3.0` 全 0 是解码链 bug 的连带表现**。修复后同参数双正例全中。
2. **score 维度真生效但反直觉**：有上界（≥5 全漏），且它不是灵敏度旋钮——判定门由 threshold 控制（源码逐行证实）。
3. **误唤醒压力测试全清零**：score 从 0 到 10、threshold 放宽到 0.01，neg 零误报。
4. **score 救不回 threshold**：两者不可互换。

工程指导（**待现场标定的工程初值，非一手定值**）：真人标定时优先调 `threshold`（直接动判定门）；`score` 保持在 [0,4] 的中低区间，不要指望靠调大 score 提升灵敏度或救回漏检；任何参数组合下都需真人重扫验证误唤醒。

## 5. 固化与回归

- 新判据 `md_kws_score_sweep_judge.py`（5 层：落盘 sha 真算 + raw 独立重解析 + 40×3 确定性 + score 边界真值表 + 误唤醒/救回零组 + 源码机理逐行锚 + 历史 score=3.0 全 0 对照 + 诚实边界）：
  - **自检 6/6**：真证据 PASS + 5 类负对照（boundary / 误唤醒 / 判定门锚 / wav sha / 历史 score3 篡改）全部翻红。
  - **真判 52/52 `KWS_SCORE_SWEEP_OK`**。
- 证据：`kws-score-sweep-20261214.json` + `kws-score-sweep-judge-20261214.json` + raw 日志。
- 踩坑：判定器首版只从 raw 重算边界、没核对证据 JSON 的 boundary 字段，导致"篡改 JSON boundary"负对照没翻红——补 3 条 `evidence_boundary_matches_raw` 后闭环（49→52 判据）。这是负对照自检抓出的真实判据缺口。

## 6. 诚实边界（未变）

- **合成 TTS ≠ 真人**：score 边界（4.0/4.5/5.0）是合成音频观测，真人声学不同须现场重扫；标为**待现场标定的工程初值，非一手定值**。
- **源码机理是逐行核对 sherpa v2.0.4 一手源码**（sha 锚），非我方二进制反汇编；worker 行为由真跑证据背书。
- 本地 x64 ≠ 板上 aarch64/live 麦克风；**不证麦克风收到声压**。真人喊命中、误唤醒率 24h、功耗仍 `UNVERIFIED`。
- **零 intent / 零 torque / 零 HOME / 0x0B / 零寄存器写 / 零板写**；不接线到动作；`ship_verdict=NOT_SHIPPABLE` 不变。

## 7. 板恢复后的下一步（与前两轮一致）

1. 连板跑能量探针确认 live 真收到声压；
2. 真人正对照；若仍 0 命中，优先调 `threshold`（非 score），以 threshold 边界 0.60/0.85 与 score 区间 [0,4] 为工程初值起点，用真人音频重扫标定；
3. 物理三项仍需现场独立拍板。
