# PATH_3 跨 seed 复现：单 seed 结论是阈值边界假象，不是物理翻案（2026-12-12）

> 铁律：`UNVERIFIED≠PASS`、单 seed 不证因果、负对照必红、`ship_verdict=NOT_SHIPPABLE`。
> 本次为纯离线仿真复跑 + 判定器固化，零板写 / 零 intent / 零 torque / 零重训。

## 1. 缘起

用户问「还有可提升的吗」。盘点后列出四类机会（立即可离线做 / 需物理拍板 / 已到天花板 / 已固化），选了最有价值且零风险的一项：**补上今天早些时候 PATH_3 第二步报告自己承认的最大短板——"单 seed（11）、结构定位、不证因果"**。

项目自身纪律（`md_training_leverage_judge.py`）要求任何结论必须 ≥3 seed。用同一把尺子回头量今天的推进耦合结论。

## 2. 一手方法

- **复用判定器，不复制算法**：新工具 `md_propulsion_multiseed_judge.py` 直接 import 单 trace 的 `diagnose()`，逐 seed 重跑后只做跨 seed 聚合。单 trace 改算法，此处自动跟随。
- **同仪器约束**：checkpoint `model_7999.pt`、plant `hd1910_kp8`、sine 1Hz、24 env、12s、warmup 2、solver 100×50 全部固定，**仅 seed 变（11/22/33）**。三份 trace 均 600 帧、dt=0.02、字段齐、plant/ckpt 指纹逐字一致。
- **eval rc=1 的正確解读**：seed 22/33 的 eval_tracking 返回 rc=1，报 `path 3: no period tracks`——这是 path3 业务判定（与 seed 11 基线一致），**不是采集失败**；trace 已完整落盘。

## 3. 发现（核心）

三 seed 逐判（证据 `propulsion-locus-3seed-20261212.json`）：

| seed | verdict | motion_ratio | contact_depth | body_depth | act→pos 相位 |
|---|---|---|---|---|---|
| 11 | `PROPULSION_COUPLING_LOSS` | 1.276 | 0.487 | **0.134** | 48.2° |
| 22 | `NO_LOSS_DETECTED` | 1.314 | 0.592 | **0.235** | 41.2° |
| 33 | `NO_LOSS_DETECTED` | 1.197 | 0.554 | **0.270** | 41.3° |

聚合判定（证据 `propulsion-multiseed-20261212.json`）= **`STRUCTURE_STABLE_VERDICT_BOUNDARY`**。

分层结论——这一次复现同时给出"什么稳"和"什么不稳"：

**稳定的结构段（三 seed 全部成立，离散度远低于阈值）**
- 执行器跟随：`motion_ratio` 1.20–1.31，spread 8.9%（门 60%）→ 关节确实跟上了策略动作，**执行器没丢**。
- 足端接触：主导深度 0.49–0.59，spread 17.8% → 步态接触正常。
- 相位：`action→position` 滞后 41–48°，spread 仅 7°（门 90°）。
- 命令注入：`cmd_depth` 三 seed 精确相等 0.7071 → 实验条件一致。

**摇摆的判据段（导致 verdict 二分翻转）**
- `body_depth` = 0.134 / 0.235 / 0.270，骑在 `BODY_DEPTH_MIN=0.20` 边界上。seed 11 落在下侧→判 COUPLING_LOSS，22/33 落在上侧→判 NO_LOSS。
- 物理根因量级：`body_amp` = 0.040 / 0.058 / 0.037，抖动幅度（≈0.02）与二分阈值间距（`cmd_amp 0.1 × 0.2 = 0.02`）同量级 → 阈值本身就在 seed 噪声带里。

**正确解读**：今天早些时候基于单 seed 11 得出的"执行器没丢、瓶颈在推进/步态侧"这个**核心定性三 seed 全部成立**；翻转的只是"是否触发 body 耦合二分判据"。因此这是**判定器阈值边界假象，不是物理翻案**，也不构成推翻此前结论的证据。诚实说法：body 耦合强度处于"临界/UNVERIFIED"，需要带置信区间或足端力数据才能定论。

## 4. 判定器设计要点（含踩坑）

- **verdict 分歧不能直接叫"不可复现"**：新增 `STRUCTURE_STABLE_VERDICT_BOUNDARY` 态——仅当结构段（motion+contact）跨 seed 稳定**且**所有 seed base 诊断有效时，verdict 分歧才归为阈值边界；否则 `VERDICT_NOT_REPRODUCIBLE`。避免被人误读成"物理结论被推翻"。
- **NaN 不得冒充结构稳定**：NaN 会让 `diagnose()` 的 NaN 比较全 False 而落回名义 `NO_LOSS_DETECTED` 字符串；故 `all_base_valid` 额外检查每个 tracked metric 必须是有限数，否则不许贴"结构稳定"标签。此坑由自检 case 抓出并修。
- 自检 7/7（6 类负对照：结构稳的 verdict 翻转 / 执行器真丢的翻转 / 异 plant / seed 不足 / NaN / 缺字段）；异 plant 真负对照证据 `propulsion-multiseed-neg-20261212.json` 判 `UNVERIFIED_MIXED_INSTRUMENTS`（mismatch=['plant']）。

## 5. 下一步提升点（真正未闭环）

1. **把 body 耦合二分判据改成带置信区间**：用 ≥3 seed 的 `body_amp_ratio` 分布（0.37–0.58）做区间估计，替代单点阈值 0.10/0.20；这是判定器层面的确定改进。
2. **解决 body_amp 抖动的物理来源**：需足端反力 / 腿上带载幅频数据（当前 trace 无足端力），属数据缺口，非纯离线可补。
3. 训练侧结论不变：kp8 plant 软件调参已到物理天花板，本复现**不是**重训信号。

## 6. 固化

- 台账新增 `propulsion-multiseed`，共 **47 tools**；门禁 §4.90（selftest 7 + 真判 1 + 异 plant 负对照 1 = 9），判据 2221→**2230**。
- 用户级 Skill `microduck-toolbox/SKILL.md` 与 `references/tools.md` 已同步。
- 全程离线、零板写、零 intent、零 torque、零重训；`ship_verdict=NOT_SHIPPABLE` 不变。
