# MicroDuck 自定义唤醒词表本地翻案：修复前 0 命中是解码链 bug（2026-12-14）

> 铁律：`UNVERIFIED≠PASS`、`accepted≠物理动作`、负对照必红、hash 按 read_bytes、CLI rc 真跑。
> 本轮板子离线，纯本地 x64 真跑，零板 I/O；`ship_verdict=NOT_SHIPPABLE` 不变。

## 1. 触发与背景

用户："板子离线，先把能做的都做了"。盘点所有未闭环项：真机站立/HOME/0x0B 重校（物理门未开）、
真人喊话 KWS 正对照（卡在麦克风声压，须连板）、误唤醒率/功耗（须连板）——全部需板。
唯一可离线闭环的高价值空白被定位到：**修复后解码链从没和自定义唤醒词表一起真跑过**。

## 2. 一手证据盘点（不是推演）

| 证据 | 时间 | 内容 |
|---|---|---|
| `kws-synthetic-positive-20261213.json` | 12-13 06:13Z | **修复前** worker + 自定义词表 + 合成音频，3 例全 0 命中；阈值扫到 0.01 也 0 命中 |
| `kws-streamlogic-verify-20261213/result.json` | 12-13 21:29 | **修复后** worker 只测了**官方词表** stream-file，4/4 命中多字词 |
| `kws-framing-fix-judge` / 切帧对照 | 12-13 | 修复 = tail-padding + get_result 入循环 + 单 stream 100ms 滚动 |

结论：历史上"合成 TTS 0 命中"发生在**解码链修复前**，而修复后只验证了官方词表。
"修复后 + 自定义词表"这一组合是从未被证实的缺口——它不是新问题，是验证盲区。

## 3. 本轮真跑（严格对照）

用修复后 x64 worker（`64ae2a36…`）+ 自定义词表（sha `0e266f3a…`，小鸭小鸭/小智同学）
+ **与历史 0 命中完全相同的三批合成音频**（sha 逐字一致：`dd250489…`/`c56a7d43…`/`294e0b4f…`），
走 `--stream-file`（100ms 滚动喂单一持久 stream，与板上 live 解码路径一致）：

| 音频 | 修复前结果 | 修复后结果（本轮） |
|---|---|---|
| 小鸭小鸭 | KWS_NONE | **KWS_HIT 小鸭小鸭** |
| 小智同学 | KWS_NONE | **KWS_HIT 小智同学** |
| neg（无关语音） | KWS_NONE | **KWS_NONE（零误报）** |

控制变量：音频字节、词表、模型全部不变，**只有解码链从修复前变成修复后**。
这是一次严格的单变量对照。

## 4. 结论与定性

1. **历史"合成 TTS 0 命中"的根因是解码链 bug**（旧实现无 tail-padding、get_result 在循环外、
   每秒新建 stream 切碎多字词），**不是词表错、不是 OOV、不是音频声学**。
2. **自定义唤醒词表本身完全可用**：修复后解码链能识别两个自定义词，且对无关语音零误报。
3. 这把真人喊话 0 命中的嫌疑面收敛到：**真人发音/声学 + 麦克风是否真收到声压**——
   两都必须连板 + 现场人声，本轮无法判。

## 5. 固化

- 判定器 `md_kws_custom_kw_local_judge.py`：证据自洽（三例 verdict/rc/stdout、历史同批音频 sha
  逐字一致、worker/src 锚）+ 源码锚（tail-padding / get_result 入循环 / 单 stream / 100ms，
  修复前快照仍保留 documented limit）+ 37 项判据；自检 6/6（5 负对照：HIT→NONE、neg→HIT、
  wav sha 漂移、源码删 tail-padding、verdict 伪造，全部翻红）；真判 37/37 `CUSTOM_KW_LOCAL_POSITIVE_PASS`。
- 证据 `kws-custom-kw-local-20261214.json`（真跑 stdout + 全部 sha/字节数 + 历史对照）、
  `kws-custom-kw-local-judge-20261214.json`。
- 门禁与台账见当日日志。

## 6. 诚实边界

- 合成 TTS（机器声）≠ 真人；本轮**不证明**真人喊"小鸭小鸭"会命中——取决于真人发音/声学，`UNVERIFIED`。
- 本地 x64 ≠ 板上 aarch64，也 ≠ 带真实声压的 live 麦克风路径；板子离线，无法连板。
- **不证明麦克风收到声压**（能量探针 `md_mic_energy_probe_board.py` 仍待板恢复）。
- 误唤醒率、功耗、端到端唤醒→动作全 `UNVERIFIED`。
- 全程零 intent / 零 torque / 零 HOME/0x0B / 零寄存器写 / 零板写。

## 7. 板恢复后的下一步

1. 连板跑 `md_mic_energy_probe_board.py` 确认 live 真收到声压（3s 静音 + 12s 喊话 RMS/峰值）。
2. 声压确认后再做真人正对照；若声压有而仍 0 命中，则问题在真人发音阈值标定（调 `keywords_threshold`）。
3. 物理三项（低压听感、走路非 limp 录帧、HOME/0x0B 重校）仍需现场独立拍板。
