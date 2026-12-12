# 跨相位基线 diff：静默期读数非退化、同相位健康零漂移（2026-12-11）

## 1. 背景与问题

用户要求"继续深入研究、完善和优化"。本轮做一次**跨 5 天板状态基线 diff**——距 12-06 基线已 5 天，期间时钟/RTC、oe 计数都有变化，值得查清有无需要行动的状态漂移。

## 2. 发现的核心陷阱：相位差被误读成退化

第一版直接 diff `online-probe-20261206-1943.json` vs `online-probe-20261211.json`，看到：
- `all_joints_fresh`: false → true
- `imu_ready`: false → true

若据此下结论"5 天状态大幅改善/之前是坏的"，就错了。查相位字段发现：
- 12-06 19:43 快照 `phase=waiting_for_bus`（启动等待静默期，此时 fresh=false 是相位使然）；
- 12-11 快照 `phase=control`（健康期）。

这是踩坑 §32（证据时间窗错配）的同类陷阱，但维度不同：§32 是采样时间窗不重叠，本例是**被比较的两份快照处于不同运行状态/相位**。跨相位 diff 无意义，必须判 `PHASE_MISMATCH_BLOCKED`。

## 3. 同相位对齐后的正确结论

按 `phase` 分组后，找到三份同结构健康快照：`online-probe-20261209.json` / `20261209b` / `20261211.json`（都是 `phase=control, fresh=true`）。用 12-09 vs 12-11 做同相位比较：

- **健康标志完全一致（零漂移）**：`all_joints_fresh=true`、`imu_ready=true`、全 15 舵机 `missing=0/consecutive_missing=0`、`phase=control`；
- **27 处动态量 diff 属正常**：电池 60.7%→84.9%（充过电）、tick 18145→28266、姿态角、CPU 温度 43.75→41.25、电压读数——这些是"活的状态",2 天后会变，不是退化指标。

**结论**：板在健康期的核心健康状态 5 天无漂移；启动期 2h 等待是一次性启动事件，不随运行时间恶化。

## 4. 开发过程中修正的三个设计错误

判定器自检/真判过程中连续暴露三个错误并全部修正（负对照机制正常工作）：
1. **元数据误当状态**：`captured_at_epoch` 是采集时间，两份不同时间采的快照必然 diff，须排除；
2. **结构不可比**：`health-now-20261206.json` 是老格式，与新版共有状态字段只有时间戳，不能下"零漂移"结论——改用同结构的 `online-probe-20261209.json`；
3. **动态量误当退化**：第一版要求所有状态字段零 diff，27 处动态量假红——改为只比健康标志类离散量，动态量允许变化。

## 5. 固化与验收
- 新判定器 `md_cross_phase_diff_judge.py`：自检 **5/5**（2 负对照），真判 `CROSS_PHASE_DIFF_JUDGE_OK PASS 9 FAIL 0 rootcause=SAME_PHASE_ZERO_DRIFT`；
- 台账 38→**39**，门禁新增 §4.83，工具判据 2138→**2144**，`GATE_RC=0`、`ALL_SELFTESTS_PASS`；
- 证据：`cross-phase-diff-judge.json`；本轮零板写、零 intent、零扭矩，`ship_verdict=NOT_SHIPPABLE` 不变。

## 6. 通用教训
**做任何"前后对比/跨版本/跨升级/跨天趋势"前，先确认被比对象处于同一状态相位。** 不同相位的快照（静默 vs 健康、启动中 vs 稳态、disarmed vs armed）之间做 diff，比出来的"差异"是相位差，不是状态变化。其次，比"健康"要只比健康标志（离散、应恒定），别把动态量（计数、电量、姿态、温度）当退化指标。
