# MicroDuck KWS 真人现场标定 SOP（板恢复后执行，2026-12-14）

## 0. 这份文档解决什么

KWS 线上从 12-13 起积累了一串"修复前全 0 命中"的旧结论。12-14 三轮离线真跑已把它们逐个翻案并固化：

| 维度 | 翻案结论 | 证据 | 判据 |
|---|---|---|---|
| 自定义词表 | 小鸭小鸭/小智同学修复后 stream-file **HIT**，neg 零误报；旧"0 命中"是解码链 bug | `kws-custom-kw-local-20261214.json` | `md_kws_custom_kw_local_judge.py` |
| threshold | 阈值链真生效、解码确定（27 组×3 轮零不一致）；默认 0.25 落安全区 | `kws-threshold-sweep-20261214.json` | `md_kws_threshold_sweep_judge.py` |
| score | score 不是灵敏度旋钮、有上界；误唤醒压力全清零 | `kws-score-sweep-20261214.json` | `md_kws_score_sweep_judge.py` |

但这些都跑在**本地 x64 + 合成 TTS**上。真机上"真人喊话是否命中""麦克风 live 是否真收到声压""真人声学下的阈值边界"仍 `UNVERIFIED`。本 SOP 把板恢复后的现场动作按可判据化顺序固化，避免临场推演。

## 1. 执行前置（每次必查）

1. **板恢复判定标准**：不是 ping 通，也不是 TCP 22 connect 成功（历史 outline-tap0 劫持会 TCP 假 OPEN），而是 **paramiko SSH banner 真握手 + 能执行命令**。
2. **只读优先**：第 1、2 步全部只读，不碰 robotd / torque / intent / 零位 / 上力。
3. **口令纪律**：口令只从 `.workbuddy/credentials.local.md` 读入内存经 stdin 喂给 runner，不进 argv、不进日志、不进证据。
4. **停止条件**：任一步出现 `UNVERIFIED` 判红、或人耳听感与日志矛盾，停在该步，不向下推进、不自行改参数继续试。

## 2. 三步执行流程

### 第 1 步：麦克风能量探针（只读）——确认 live 真收到声压

目的：排除"麦克风根本没收到声音"这一整类嫌疑。历史上真人 0 命中无法区分"没喊/词不对/识别失败/没声压"，这一步先钉死声压。

命令（板级只读，经 runner sudo 执行）：

```bash
PY="microduck-software/.venv-mjlab/Scripts/python.exe"
"$PY" -u .workbuddy/scripts/microduck-rpc-capability/md_board_runner.py \
  .workbuddy/scripts/microduck-rpc-capability/md_mic_energy_probe_board.py \
  --out .workbuddy/evidence/mic-energy-field-20261214.json
```

探针行为：3s 静音基线 + 12s 喊话窗口，分段算 RMS/峰值。**需要现场对麦克风真人喊话**（正常音量、常规距离）。

判读（`md_mic_energy_probe_board.py:75-76` 的判据）：

| verdict | 含义 | 下一步 |
|---|---|---|
| `VOICE_DETECTED` | 声压真进 live 链路（`voice_rms_max > 基线×2`，或基线≈0 时 `>1e-4`） | 进第 2 步 |
| `NO_VOICE_ENERGY` | live 链路没收到声压 | **停**。查 capture 设备/增益/接线，不做 KWS 判定 |

边界：能量探针只证"有声音进来"，不证"识别对"。纯只读，不接线到动作。

### 第 2 步：真人正对照 + 阈值标定（只读）——声压确认后

2a. **先复现正对照**（不调任何参数）：在默认 `score=1.0 / threshold=0.25 / SAMPLE_RATE=16000 / chunk=100ms / tail-padding 0.5s` 下，真人喊"小鸭小鸭""小智同学"各若干次，看是否出 `KWS_HIT`。

- 出 HIT → 正对照 PASS，转 2c 验收。
- 仍 0 命中 → 进 2b 标定。

2b. **阈值/score 标定**（以离线边界为起点，真人音频重扫）：

离线合成音频实测边界（**工程初值，非真人一手定值**）：

| 参数 | 小鸭小鸭 | 小智同学 | neg（无关语音） | 默认 |
|---|---|---|---|---|
| threshold 最后命中 / 首个漏检 | 0.60 / 0.70 | 0.80 / 0.85 | 全阈值零误报 | **0.25**（安全区中央） |
| score 最后命中 / 首个漏检 | 4.5 / 5.0 | 4.0 / 4.5 | 全 score 零误报 | **1.0** |

标定原则（一手源码机理，见 score 判据）：
- **优先调 `threshold`**——它直接进判定门 `ys_prob >= ac_threshold`；真人声学不同，须用真人音频重扫边界，别直接搬 0.60/0.85。
- **`score` 保持 [0,4] 中低区间**——它只加在 `log_prob` 用于 beam 排序、不进判定门，调大不提灵敏、救不回漏检（th=0.85 下 score 1/3/5 全救不回）。
- 每个候选值都要带 neg 负对照，确认零误报后才接受。

2c. **判定口径**（不许假绿）：
- 正对照 PASS 只证"真人喊话能命中"，**不是误唤醒率结论、不是功耗结论**。
- 误唤醒率须按 24h 三场景（安静/中噪/自播报回声）独立统计，见 `md_kws_acceptance_judge.py`。
- `NO_HIT` 不区分没喊/词不对/识别失败——必须有能量探针 `VOICE_DETECTED` 打底才能解读。

### 第 3 步：物理三项（需现场独立拍板，不在本 SOP 自动执行）

1. 低电量听感触发（可控电源降到 7.00V 以下，验 `SoundTag::Alarm` 真人听感）；
2. 走路非 limp 录帧（补 `UPRIGHT_WALK`）；
3. HOME / 0x0B 零位重校（写板独立授权）。

站立 / HOME / 0x0B / 上力与刷机授权是两回事：零位未重校 + torque off 远程做有摔机风险，必须现场独立拍板。

## 3. 诚实边界

- 合成 TTS ≠ 真人；本文所有阈值/score 边界是**合成音频工程初值，待现场标定的非一手定值**，真人声学须重扫。
- 本地 x64 ≠ 板上 aarch64 / live 麦克风；离线真跑不证麦克风收到声压（第 1 步补）。
- 真人喊命中、误唤醒率 24h、功耗，在拿到真人/现场证据前全部 `UNVERIFIED`。
- 全程第 1、2 步零 intent / 零 torque / 零 HOME / 0x0B / 零寄存器写 / 零板写；第 3 步仅在独立拍板后执行。
- `ship_verdict=NOT_SHIPPABLE` 不因本 SOP 改变。

## 4. 一手来源

- 三轮翻案证据与判据：见上表。
- worker 常量：`kws-streamlogic-verify-20261213/src/main.rs`（SAMPLE_RATE=16000 / score=1.0 / threshold=0.25 / chunk_ms=100 / tail_padding 0.5s）。
- 能量探针判据：`md_mic_energy_probe_board.py:75-76`。
- 连板 runner：`md_board_runner.py:` 用法行与 argparse 定义。
- 验收协议：`md_kws_acceptance_judge.py`（四指标 + 次/24h 口径）。
