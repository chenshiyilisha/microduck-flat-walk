# 控制环 deadline 预算：启动期 10ms 快速失败的源码闭环（2026-12-09）

## 结论先行

12-06 启动期 218 条 reg40 扭矩回读超时的 `elapsed_us≈10220`，此前只作为观测量记录。本轮把它与源码预算对上：

- `feetech.rs:135` `TELEMETRY_DEADLINE_MS = 20`（每 tick 完整 telemetry）
- `feetech.rs:142` `CONTROL_READBACK_DEADLINE_MS = 10`（15 舵机状态切换确认）
- `feetech.rs:637` `(address,length)==(40,1)|(42,2)` 且 `ids.len()==NUM_JOINTS` ⇒ 走 10ms 分支

启动错误正是 reg40/1 + 15 IDs，所以 **10220µs ≈ 10ms 预算 + 220µs 调度开销**。这是**按设计的 10ms 快速失败**，不是 20ms 慢响应，也不是总线拥塞。结合既有 `TX_SENT_RX_SILENT`（request_sent=true / rx_bytes=0），启动期物理根因仍 UNVERIFIED（供电时序/DE/链路/固件握手均未判）。

## 预算层级（50Hz ⇒ 20ms 周期）

| 量 | 值 | 含义 |
|---|---:|---|
| telemetry deadline | 20 ms | 占满一个控制周期，紧预算 |
| readback deadline | 10 ms | 半周期，状态切换确认专用 |
| IMU 最大年龄 | 50 ms | 新鲜度窗口 |
| 关节 holding 年龄 | 80 ms | 丢帧保持最后姿态 |
| 完整样本硬门 | 100 ms | `require_fresh_sample` 拒绝运动 |
| HOME ramp | 2 s | 远大于 holding，避免回零误触发 |

层级 `IMU 50 < holding 80 < sample 100` 是 fail-safe 设计；任何一条被改坏（如 IMU 200ms）都会让系统进不了安全运动态。

## 固化形态

- 脚本 `.workbuddy/scripts/microduck-stable-motion/md_loop_deadline_budget_judge.py`：13 判据，selftest 9/9，5 组负对照（抹空源码 / readback 10→20 / 层级倒置 / 22ms 慢响应 / 缺证据 UNVERIFIED）。
- 真判 `DEADLINE_BUDGET_OK PASS 13 FAIL 0 UNVERIFIED 0 startup=READBACK_10MS_FAST_FAIL`，证据 `.workbuddy/evidence/loop-deadline-budget-20261209.json`。
- 台账 `loop-deadline-budget`（工具 19→20，offline 13）；门禁 §4.66（selftest 9 + 真判定 1）；§4.61 工具数断言同步；Skill 同步。
- backlog B42，日志与 MEMORY.md 已更新；全量门禁 `ALL_SELFTESTS_PASS`，工具判据 1927→1937。

## 以后怎么用

```bash
PY="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
J="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-stable-motion/md_loop_deadline_budget_judge.py"
"$PY" -u "$J" --selftest
"$PY" -u "$J" --out OUT.json
```

以后再看到 reg40 timeout，先跑本工具：若 `startup=READBACK_10MS_FAST_FAIL`，说明时间行为符合设计，别再往“慢响应/拥塞”方向查；若变成 `UNVERIFIED` 或慢响应红，才是真正的时间预算回归。

## 下一步（不变）

真机物理门仍未开：①人摆 fold 姿做 0x0B 零位重校；②用户明确授权后上力验证。零写板/零 intent/未提交，`ship_verdict=NOT_SHIPPABLE`。
