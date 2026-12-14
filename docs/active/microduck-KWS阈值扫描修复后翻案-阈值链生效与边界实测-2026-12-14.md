# MicroDuck KWS 阈值扫描修复后翻案：阈值链生效 + 边界实测（2026-12-14，纯离线零板写）

## 1. 背景与问题

板 192.168.50.216 仍网络层不可达（本轮 ping 100% 丢包），真人喊话正对照、麦克风声压、误唤醒率、功耗全部需连板/现场，无法推进。承接上一轮"自定义词表本地翻案"的方法论——**用修复后解码链真跑去检验修复前的旧结论**——本轮定位到第二个同类空白：

- 历史证据 `kws-synthetic-threshold-sweep-20261213.json`（采集于 `2026-12-13T06:18:35Z`）记录：修复前 worker 对同批合成音频扫 `threshold ∈ {0.25, 0.05, 0.01} × score ∈ {1.0, 3.0}` 共 12 例，**全部 0 命中**，证据自述 `threshold sweep is sensitivity evidence, NOT a pass`。
- 这个"阈值扫描无效"的结论从未在修复后复核；且全项目没有阈值判据工具。
- 一手查证 worker 源码 `kws-streamlogic-verify-20261213/src/main.rs`：`--threshold` 默认 `0.25f32`（line 42/53），`cfg.keywords_threshold = a.threshold`（line 76）直接传给 sherpa `KeywordSpotterConfig`。即阈值参数确实接线，修复前扫描全 0 是否只是解码链 bug 的连带表现，可以离线真跑检验。

## 2. 一手真跑（本地 x64，与板上 live 同解码路径）

用与上一轮自定义词表翻案**同一二进制**（sha `64ae2a36…`）走 `--stream-file`（持久化单 stream + 100ms 分块，与板上 live 解码路径一致），`score=1.0` 固定，扫描：

- `threshold ∈ {0.01, 0.25, 0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.90}`（9 档）
- 音频 `xiaoya / xiaozhi / neg`（3 类）
- 每组合重复 **3 轮**

共 **81 次真跑**，原始输出落 `.workbuddy/evidence/kws-threshold-sweep-raw-20261214.txt`（81 行，sha `4fb7123e…`）。

### 2.1 结果矩阵（3 轮一致，取共识）

| threshold | 小鸭小鸭 | 小智同学 | neg（无关语音） |
|---|---|---|---|
| 0.01 / 0.25 / 0.50 / 0.60 | HIT | HIT | NONE |
| 0.70 / 0.75 / 0.80 | **NONE** | HIT | NONE |
| 0.85 / 0.90 | NONE | NONE | NONE |

- **27 组（9 阈值 × 3 音频）× 3 轮，全部确定性、零不一致**（判定器独立重解析 raw 校验）。
- **默认 0.25 落在安全区中央**：两正例 HIT + neg 零误报。
- **负对照 neg 全 9 阈值 × 3 轮始终 NONE**：零误报。

### 2.2 阈值边界（合成音频观测，工程初值）

| 词 | 最后命中阈值 (last_hit) | 首个漏检阈值 (first_none) |
|---|---|---|
| 小鸭小鸭 | 0.60 | 0.70 |
| 小智同学 | 0.80 | 0.85 |
| neg | 无（从不命中） | 0.01 |

小鸭小鸭比小智同学更早漏检（0.70 vs 0.85）——不同词的声学后验不同，这是可观测的真实差异，非随机。

## 3. 结论：严格单变量对照翻案

音频、词表、模型、score **全部不变**（三批 wav sha 与修复前证据 `kws-synthetic-positive-20261213.json` 的 `cases[].local_sha256` 逐字一致；worker bin/src/keywords sha 与上一轮翻案同一 artifact），**只换了解码链（修复前→修复后）**：

1. **修复前"阈值扫描全 0"是解码链 bug 的连带表现**，不是词表错 / 不是 OOV / 不是声学 / 不是阈值设错——修复前无 tail-padding、`get_result` 在循环外、每秒新建 stream 切碎多字词，任何阈值都救不回被切碎的解码。
2. **修复后 `--threshold` 真生效**：存在清晰的单调可用窗口（th≤0.60 双正例全中；越界逐步漏检），默认 0.25 在安全区，neg 全程零误报。
3. **解码确定性得到验证**：81 次真跑零不一致，KWS 判决非随机命中。

结合上一轮结论，真人喊话 0 命中的嫌疑已进一步收敛到**真人发音 + 麦克风是否真收到声压**（这两项仍须连板）。阈值设错这一类嫌疑被排除。

## 4. 固化与回归

- 新判据 `md_kws_threshold_sweep_judge.py`（4 层：落盘 sha 真算 + raw 独立重解析 + 27×3 确定性 + 边界真值表 + 源码阈值接线锚 + 历史全 0 对照 + 诚实边界）：
  - **自检 6/6**：真证据 PASS + 5 类负对照（篡改 matrix / raw 中 neg 改 HIT / wav sha 漂移 / 源码阈值接线改掉 / 历史全 0 改假）全部翻红。
  - **真判 43/43 `KWS_THRESHOLD_SWEEP_OK`**。
- 证据：`.workbuddy/evidence/kws-threshold-sweep-20261214.json`（矩阵/全部 sha/确定性/边界/历史对照/诚实边界）+ `kws-threshold-sweep-judge-20261214.json` + raw 日志。
- 台账 / 门禁 / Skill：见当日日志（本轮提交时同步）。

## 5. 踩坑

1. 证据 JSON 首版未写 `verdict` 字段（上一轮有），判定器 `verdict_pass` 红；补 `KWS_THRESHOLD_SWEEP_OK` 后绿。
2. 判定器初版 `hist_thresholds` 写成无意义的年份检查，改为核历史阈值集合 `{0.01,0.05,0.25}`。
3. 历史同批音频 sha 字段路径错（写成 `historical_positive.same_audio_sha256`，实际在 `cases[].local_sha256`），修正后对照绿。
4. 自检打印逻辑写反导致真通过时显示 `6/6 FAIL`（RC 实际为 0），修正为 `ALL_NEGATIVE_CONTROLS_RED`——判据输出不能留误导字样。

## 6. 诚实边界（未变）

- **合成 TTS ≠ 真人**：边界阈值（0.60/0.85）是合成音频观测，真人声学不同，现场标定时须重新扫；标为**待现场标定的工程初值，非一手定值**。
- 本地 x64 ≠ 板上 aarch64 / live 麦克风；**不证麦克风收到声压**（能量探针 `md_mic_energy_probe_board.py` 待板恢复）。
- 真人喊话命中、误唤醒率（24h 口径）、功耗仍 `UNVERIFIED`。
- **零 intent / 零 torque / 零 HOME / 0x0B / 零寄存器写 / 零板写**；不接线到任何动作；`ship_verdict=NOT_SHIPPABLE` 不变。

## 7. 板恢复后的下一步

1. 连板跑能量探针 `md_mic_energy_probe_board.py` 确认 live 真收到声压；
2. 声压确认后做真人正对照，若仍 0 命中，以本轮边界初值为起点、用真人音频重扫标定 `keywords_threshold`；
3. 物理三项（低压听感、走路非 limp 录帧、HOME/0x0B 重校）仍需现场独立拍板。
