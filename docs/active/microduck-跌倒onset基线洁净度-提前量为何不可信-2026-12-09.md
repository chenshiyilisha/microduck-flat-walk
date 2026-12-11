# 跌倒 onset 样本基线洁净度：为什么之前的“提前量”不可信（2026-12-09）

## 结论先行

上一轮发现 `joint_range` 相对 `fallen` 的提前量在两段真实跌倒帧里符号相反（+0.661 s / −6.559 s）。继续追根因，发现**更前置的问题**：那两段录制起点本身就不在干净基线，所谓“提前量”只是“已经跌了之后另一个信号才出现”的时间差，**不是跌倒前预警**。样本无效，不能据此设安全触发。

## 真证据（只读复算）

| 片段 | 首帧 gz | gz 偏离 | 首帧 track_err | 首帧 vmax | 基线 |
|---|---:|---:|---:|---:|---|
| `frames-standpolicy-30s.ndjson` | −0.6417 | 0.3583 | 0.2041 rad | 1.38 rad/s | **DIRTY** |
| `md-monitor-post-enable.ndjson` | −0.9411 | 0.0589 | 2.8836 rad | 5.68 rad/s | **DIRTY** |
| `md-monitor-pre-enable.ndjson` | −0.9914 | 0.0086 | 0.6839 rad（held 豁免） | 0 rad/s | CLEAN，无 fallen |

判定输出：`VERDICT ONSET_BASELINE_NOT_CLEAN PASS 2 FAIL 3 UNVERIFIED 0 can_claim_motion_stable=False`，证据 `.workbuddy/evidence/fall-onset-baseline-20261209.json`。

## 判据与分工

基线窗口 = 起始 5 帧（50 Hz 约 100 ms），三阈值：

- `|gz + 1| ≤ 0.05`（与 `md_verify_five` / `md_stability_series_judge` 一致）
- `max|joints − targets| ≤ 0.07 rad`（非 held 态；held 态 policy 未执行，target 本就 diverge，标 INFO 豁免）
- `max|velocities| ≤ 3.0 rad/s`

缺字段 → `UNVERIFIED`，绝不补零造绿。基线不洁 → 该片段的 `precursor_claim=NOT_ASSESSABLE_BASELINE_NOT_CLEAN`。

工具分工（不重复造）：

- `md_verify_five.diagnose()`：单片段提前量算法，本工具**复用**，不复制
- `md_deadman_physical_judge`：跨片段提前量可复现性 + 意图归零≠静止
- `md_fall_onset_baseline_judge`（本工具）：前置门禁——样本基线是否干净到能进入上述分析；多信号 onset 排序只报不判因果

## 固化形态

- 脚本 `.workbuddy/scripts/microduck-stable-motion/md_fall_onset_baseline_judge.py`（selftest 10/10，6 组负对照）
- 台账 `fall-onset-baseline`（工具 18→19，offline 12）
- 门禁 `selftest_all.sh` §4.65（selftest 10 + 真三段证据 1），§4.61 工具数断言同步；全量 `ALL_SELFTESTS_PASS`，工具判据 1916→1927
- Skill `microduck-toolbox` 的 SKILL.md / references/tools.md 同步
- backlog B41，日志与 MEMORY.md 已更新

## 以后怎么用

```bash
PY="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
J="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-stable-motion/md_fall_onset_baseline_judge.py"
"$PY" -u "$J" --selftest
"$PY" -u "$J" --segment fall30=FRAMES1.ndjson --segment post=FRAMES2.ndjson --out OUT.json
```

新录一组“从静止→上力→走路”的连续帧后先跑本工具：只有 `ONSET_BASELINE_OK` 的片段，才允许拿去算跌倒预警提前量。否则任何提前量都是假象。

## 下一步（不变）

真机物理门仍未开：①人摆 fold 姿做 0x0B 零位重校；②用户明确授权后上力验证。零写板/零 intent/未提交，`ship_verdict=NOT_SHIPPABLE`。
