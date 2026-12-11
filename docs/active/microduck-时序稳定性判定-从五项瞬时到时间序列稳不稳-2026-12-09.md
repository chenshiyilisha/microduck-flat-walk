# MicroDuck 时序稳定性判定：从「站立五项瞬时」到「一段时间稳不稳」

日期：2026-12-09
边界：全程离线+只读历史帧，零 intent / 零扭矩 / 零写板 / 未提交 git。`ship_verdict=NOT_SHIPPABLE` 不变。

## 1. 本轮回答的问题

前三轮分别做了：①当前 gate 链与 L2_GUARD_BLOCKED 判定；②6 类防摔安全网一手源码深挖；③真机静稳判定器。
本轮补上最后一个缺口：**「稳稳」不是「站起来的瞬间五项过」，而是「一段时间内姿态不漂、不抖、跟得上」**。
`md_verify_five` 判的是 3 帧最小门槛的站立五项（F1..F5），没有任何工具吃一段 N 帧序列判时间序列稳定性。

## 2. 一手字段锚（duck-ipc-proto/src/lib.rs，control48 对齐板上 build）

判定器只用真实存在的字段，Absent 一律 UNVERIFIED，不臆造：

| 字段 | 一手语义 | 逐字锚 |
|---|---|---|
| `safety.fallen` / `limp` / `gravity[3]` | gravity 是 fallen 的判定输入，upright≈`[0,0,-1]` | lib.rs:3993-4004 |
| `safety.gain: Option<u16>` | 首次写入前为 None；safety 摔倒时覆盖 requested gain | lib.rs:4006-4010 |
| `loop.hz` / `loop.missed` | hz=Achieved rate（首个窗口前为 0）；missed=overrun 累计，单调不减 | lib.rs:4014-4018 |
| `odom.position/yaw` | **Empty means not reported, not same as rest — 客户端不得渲染成零** | lib.rs:3752-3756 |
| `t_ns` | CLOCK_MONOTONIC 同钟；Zero from predating daemon | lib.rs:3799-3803 |
| `move.applied` / `limited_by` | 判「是否真在动」的一手依据 | lib.rs:3982-3987 |

## 3. 判定器设计（`microduck-stable-motion/md_stability_series_judge.py`）

吃 N 帧 `robotctl monitor --json` NDJSON（每行 `{jsonrpc,method,params}`，取 `params`），量 8 条判据：

1. `fallen_all_false` — 全程无 fallen
2. `gz_upright` — `|gz+1|` 最差值 ≤0.05
3. `gz_steady` — gz 时序 pstdev ≤0.05（**这是"稳"相对五项新增的核心指标**）
4. `tracking_error` — `max|joints−targets|` ≤0.07rad（仅运动态判；held 态 INFO）
5. `velocity_jitter` — 逐帧 15 关节 max|v| 的 pstdev ≤3.0rad/s
6. `control_rate` — mean hz ≥45（一手 50Hz 留 10% 容差）
7. `loop_missed_monotonic` — 累计量单调不减
8. `position_drift` / `yaw_drift` — 静态 |Δpos|≤0.15m、|Δyaw|≤0.10rad（held 态判；运动态 INFO）

**关键诚实边界**：
- 运动态判定要三条件同时满足（policy 非 held + `move.applied` 非零 + odom 有位移），否则 `HELD_STATIC`。
- `HELD_STATIC` 态只输出 `HELD_STATIC_STABLE` / `UNSTABLE`，**绝不输出"运动中稳"**（`can_claim_motion_stable=false`）。这与 `md_verify_five` 的 F5 只在 F3 脱 held 后才有意义同构。
- odom 缺失 → UNVERIFIED（Absent≠静止）；帧数<10 → UNVERIFIED。
- 自检 14/14（6 组负对照：fallen/gz/tracking/jitter/低 hz/missed 回退，改坏必红）。

## 4. 真历史帧交叉验证（证明不是假绿）

| 帧文件 | 判定 | 说明 |
|---|---|---|
| `md-monitor-pre-enable.ndjson` | `HELD_STATIC_STABLE` | 上力前 held 静态稳定 |
| `md-monitor-post-enable.ndjson` | `UNSTABLE`，`fallen_true=34/108` | **抓到真机跌倒**，印证记忆「alpha_stand 12s PASS / 30s 跌倒」 |
| `frames-handsfree.ndjson` | `UNSTABLE`，`yaw_drift=0.18rad>0.10` | 抓到姿态漂移 |
| `frames-release.ndjson` | `HELD_STATIC_STABLE` | 卸力后回稳 |

判定器能真实区分稳/不稳，也能识别 held 态不冒充运动稳。

**语义坑（本轮踩并修）**：第一版对 held 态帧用运动态 0.07rad 阈值判 `joints−targets`，把 pre-enable 的静止帧误判成 UNSTABLE——但 deadman 限制下 policy 输出未执行、target 与 joint 本就 diverge。修正为 held 态 tracking 标 INFO，只有运动态才判；连带负对照构造也加 drift 保证运动态前提。

## 5. 一键复用

```
PY="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
J="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-stable-motion/md_stability_series_judge.py"
"$PY" -u "$J" --selftest              # 14/14 脱板负对照
"$PY" -u "$J" FRAMES.ndjson --out X.json   # 判一段真机帧
# 帧来源：microduck-live-monitor/md_record_robotd.py record --name N --seconds 8（只读）
```

## 6. 边界与未闭环

- 本轮判的都是**历史真机帧**（12-02 stand-trial），held 态为主；唯一一段运动样帧（post-enable）抓到跌倒。
- 「运动中的稳」要等物理门开（摆姿 + 0x0B 零位重校 + 授权上力）后用 `md_record_robotd` 实采新帧才能判，当前 UNVERIFIED。
- 判据阈值（0.15m/0.10rad/3.0rad/s/MIN_HZ=45）是工程判据，非一手源码常量，已在源码注释标明。
- 工具已入台账（`stability-series`，工具数 16→17）、接门禁 §4.63（+15）。
