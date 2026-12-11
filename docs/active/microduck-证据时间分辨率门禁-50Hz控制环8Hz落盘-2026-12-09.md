# MicroDuck 证据时间分辨率门禁：50Hz 控制环 ≠ 8.4Hz 落盘

日期：2026-12-09
范围：纯离线证据审计；零写板、零 intent、零上力。
结论：`RESOLUTION_INSUFFICIENT_FOR_TICK_CLAIMS`，`ship_verdict=NOT_SHIPPABLE` 不变。

## 1 本轮发现

三段历史 monitor 帧的 `loop.hz≈50`（控制环自报 49.99–50.0 Hz），但相邻落盘帧的 `t` 间隔：

| 片段 | 帧数 | 落盘 p50 | 落盘 p95 | 落盘 Hz | loop.hz |
|---|---:|---:|---:|---:|---:|
| frames-standpolicy-30s | 269 | 119.1 ms | 120.5 ms | 8.397 | 50.0 |
| md-monitor-post-enable | 108 | 119.1 ms | 120.6 ms | 8.398 | 49.996 |
| md-monitor-pre-enable | 28 | 101.9 ms | 120.1 ms | 9.818 | 49.991 |

两者是**不同层**：控制环按 50Hz 跑，落盘被节流到 ~8.4Hz（一帧≈6 个 tick）。
此前若干工具用这些帧计算"提前量/逐帧抖动/基线窗口"时，隐含按"一帧≈一个 tick"解释，
实际时间粒度粗 6 倍。用 120ms 分辨率的帧去断言 10/20/50/80/100ms 级现象是**采样混叠**：
数值可以 PASS/FAIL，但时间粒度上不可信。

## 2 一手锚

- `robotd/src/main.rs`：帧内 `t = state.started.elapsed().as_secs_f64()`（帧组装时刻）；
  `t_ns = sensors_read_ns = read_at`（传感器读取时刻）。二者之差是**数据陈旧度**，不是时钟错误。
- `robotd/src/feetech_commissioning.rs:1440,1844`：`next_publish = tick + Duration::from_millis(100)`
  ——100ms 发布节流，与实测 ~120ms 落盘节奏同量级（含传输/序列化开销）。
- `duck-control/src/feetech.rs:135/142/1913`：`TELEMETRY_DEADLINE_MS=20`、
  `CONTROL_READBACK_DEADLINE_MS=10`、完整样本新鲜度硬门 100ms。
- `trunk_imu.rs` / `feetech.rs`：IMU 50ms < 关节 holding 80ms < 样本硬门 100ms。

## 3 真判结果

`md_evidence_resolution_judge.py` 三段真判：

```
VERDICT RESOLUTION_INSUFFICIENT_FOR_TICK_CLAIMS PASS 17 FAIL 3 UNVERIFIED 19 tick_claim=False
  fall30      capture=8.397Hz p95=120.483ms loop=50.0Hz
  post_enable capture=8.398Hz p95=120.588ms loop=49.996Hz
  pre_enable  capture=9.818Hz p95=120.072ms loop=49.991Hz
```

- `tick_level_claim` 三段全 FAIL：禁止用这批帧声称 tick 级稳定。
- `readback_10ms / telemetry_20ms / imu_50ms / holding_80ms / sample_hard_gate_100ms`
  三段全 `UNOBSERVABLE`（证据看不见该现象，**不等于现象不存在**）。
  `fall_onset_600ms` 可见——这批帧只能支撑 ≥600ms 尺度的结论。
- `fall30` 的 `sensor_to_frame_lag` 抖动 **81.942 ms**，超过 IMU 50ms 预算 ⇒
  该段帧内 joints/targets/IMU 不是同一时刻快照，基于它算的"提前量"精度不够。
- `lead_time_precision ≥ p95≈120ms` ⇒ 禁止声称亚采样精度。

## 4 修正既有误导

`md_fall_onset_baseline_judge.py` 的 `BASELINE_FRAMES=5` 原注释写"（50Hz 约 100ms）"。
按实测 8.4Hz，**5 帧≈600ms**。注释已改为实测值；这也解释了为什么此前"基线不洁"判定
在 5 帧窗口内就抓到 gz/track 漂移——窗口比想象的长 6 倍。

## 5 解释边界（不推翻既有结论，而是限定粒度）

- `md_loop_deadline_budget_judge` 用的是启动 error 的 `elapsed_us`（微秒级事件日志），
  不是 NDJSON 落盘帧，其 tick 级结论仍有效。
- `md_deadman_physical_judge` 的 odom 累计位移、`md_fall_onset_baseline_judge` 的
  基线判定仍然成立，但时间精度受限：提前量分辨率 ≥120ms，不能当"预警提前了多少毫秒"的精确值。
- `md_stability_series_judge` 的 `loop.hz` 是控制环自报字段，判控制率有效；
  但其"逐帧抖动"是关节速度抖动，不是采样时刻抖动，不能据此说"每 20ms 都稳"。

## 6 固化与用法

- 新工具 `.workbuddy/scripts/microduck-stable-motion/md_evidence_resolution_judge.py`
  自检 11/11（5 组负对照：真实节奏红 / 10ms 采样绿 / 非单调红 / 陈旧度红 / 缺字段与缺文件 UNVERIFIED）。
- 接入统一门禁 §4.67（+12）、工具台账 `evidence-resolution`（20→21）、Skill 文档；
  全量门禁 `ALL_SELFTESTS_PASS rc=0`，判据 1937→1949。
- 证据 `.workbuddy/evidence/evidence-resolution-20261209.json`。

以后一句话：

```
md_toolbox.py --describe evidence-resolution
md_evidence_resolution_judge.py --segment NAME=FRAMES.ndjson [--out OUT.json]
```

**实操要求**：以后要谈 tick 级稳定性或毫秒级预警，必须录 50Hz 原始帧
（或直接用微秒级事件日志）；8.4Hz 的落盘 NDJSON 只能做秒级趋势与状态判定。

## 7 物理门

零写板、零 intent、未提交。真机仍 torque off / held / guard false（max_err≈133.6°）。
要让真机稳稳动起来仍只剩：①人摆 fold 姿做 0x0B 零位重校；②明确授权后的上力低风险验证。
`ship_verdict=NOT_SHIPPABLE` 不变。
