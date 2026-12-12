# MicroDuck PATH_3 区间判定升级：body 耦合从单点二分到置信区间

日期：2026-12-12
性质：离线、零板写、零 intent、零 torque、零重训。`ship_verdict=NOT_SHIPPABLE` 不变。
触发：用户「还有可提升的吗」→ 承接上一轮跨 seed 复核自承的下一提升点（把 body 耦合二分判据改成带置信区间）。

---

## 1. 问题：单点二分阈值在 seed 噪声带内翻转

上一轮 `propulsion-multiseed` 已证实：同仪器仅换 seed 11/22/33，执行器跟随、足端接触、相位滞后三 seed 全稳，但 `body_depth` = 0.134 / 0.235 / 0.270 骑在硬阈值 `BODY_DEPTH_MIN=0.20` 上——seed 11 判 `PROPULSION_COUPLING_LOSS`、22/33 判 `NO_LOSS_DETECTED`。单 seed 的二分 verdict 是阈值边界假象，不是物理翻案。

本轮要解决的不是「再定位一次」，而是**让判据本身不再假装这个边界是可以二分判定的**。

## 2. 一手数据：两个 body 指标的行为完全不同

从三 seed 扩展 trace（同 ckpt `model_7999` / plant `hd1910_kp8` / sine 1Hz / 24 env / 12 s / solver 100×50，仅 seed 不同）取真值：

| 指标 | seed 11 | seed 22 | seed 33 | 阈值 | 观测区间 | 95% t-CI |
|---|---|---|---|---|---|---|
| `body_amp_ratio`（绝对幅值比） | 0.403 | 0.579 | 0.374 | ≥0.10 | [0.374, 0.579] | 下界 0.177 > 0.10 |
| `body_depth`（归一化调制深度） | 0.134 | 0.235 | 0.270 | ≥0.20 | [0.134, 0.270] | [0.038, 0.389] |

关键洞察：
- **绝对幅值比三 seed 稳定充分**：CI 下界 0.177 仍高于 0.10 门控，说明身体确实以命令频率在动、且幅度是命令的 37–58%，不是「淹没在噪声里」。
- **归一化深度统计上无法判定**：观测区间跨过 0.20，95% t-CI 更宽（n=3、df=2、t=4.303）几乎覆盖整个 [0,0.4]，无法支持任何一侧的结论。

因此诚实的结论不是「耦合丢失」也不是「耦合充分」，而是 `BODY_COUPLING_BORDERLINE / verified=false` —— 归一化深度这个指标本身在当前 seed 噪声下失去判别力。

## 3. 方法：区间判定器 `md_propulsion_interval_judge.py`

设计纪律（复用不复制、防假绿）：

1. **复用 `diagnose()`**：直接调用 `md_propulsion_locus_judge.diagnose()`，不在新工具里重算 body 指标；单 trace 算法变更会自动传导过来。
2. **主判据用观测区间 [min,max]**：n=3 时 t-based 95% CI 故意保守过宽，只作上下文展示（`ci95_t` 字段 + `ci95_source: student_t_table`），不拿它撑精度。
3. **三档 verdict + verified 标记**：
   - `BODY_COUPLING_DEFICIT_CONFIRMED`：观测区间整体上界 < 阈值；
   - `BODY_COUPLING_SUFFICIENT_CONFIRMED`：观测区间整体下界 > 阈值；
   - `BODY_COUPLING_BORDERLINE`：区间跨阈值 → `verified=false`，永不读作 PASS；
   - `BODY_AMP_DEFICIT_CONFIRMED`：绝对幅值比三 seed 全未过门控（防归一化深度的尺度假绿）；
   - `UNVERIFIED_*`：seed 不足 / 异仪器 / 字段缺失或 NaN。
4. **门槛顺序**：先过绝对幅值门控，再判归一化深度区间；只有 `*_CONFIRMED` 才 `verified=true`。
5. **来源比对**：checkpoint / plant / period_s / step_dt 跨 seed 必须一致，混入异 plant 判 `UNVERIFIED_MIXED_INSTRUMENTS`。

## 4. 证据

- 真判：`.workbuddy/evidence/propulsion-interval-20261212.json` → `BODY_COUPLING_BORDERLINE`, `verified=false`, `decision_basis=observed_range`；body_depth 区间 [0.134, 0.270]、ratio 区间 [0.374, 0.579]。
- 异 plant 负对照：`.workbuddy/evidence/propulsion-interval-neg-20261212.json` → `UNVERIFIED_MIXED_INSTRUMENTS`。
- 自检 8/8：全低于/全高于/跨阈值/幅值不足/异 plant/seed 不足/NaN 七类负对照 + 真实 `diagnose()` 集成用例全过。

## 5. 结论与边界

- 方法论升级落地：把「一个 seed 的二分 verdict」升级为「跨 seed 区间 + 显式 verified 边界」，从判据层面消除了阈值边界假象被误读为物理结论的可能。
- **核心定性仍成立**：绝对幅值比稳定充分 + 上一轮执行器跟随/接触/相位三 seed 全稳，说明瓶颈不在执行器带宽、也不在「身体没动」，而在推进耦合/步频映射这一侧。这一点不因区间升级而动摇。
- 本工具只回答「body 耦合能否被当前指标判定」，不证因果、不改训练、不写板。
- 数据缺口：要解释 `body_amp` 抖动（0.037–0.058）的物理来源，需要足端反力 / 带载幅频数据，当前 trace 没有，属物理采集前提，非离线可补。

## 6. 固化

- 工具台账新增 `propulsion-interval`（第 48 个工具，access=offline）。
- 统一门禁新增 §4.91（selftest 8 + 真判 1 + 异 plant 负对照 1 = 10 判据），判据总数 2230 → 2240。
- 用户级 Skill `microduck-toolbox/SKILL.md` 与 `references/tools.md` 已同步（48 工具 + 区间升级条目）。
- 全程离线：`ship_verdict=NOT_SHIPPABLE` 不变，未发 intent、未上力、未碰 HOME/0x0B/寄存器，未做 git 提交。
