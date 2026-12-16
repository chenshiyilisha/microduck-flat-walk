# MicroDuck ToF 帧真值刷新 + L3/L4/L5 下游离线仿真 — 2026-12-16

## 0. 这份文档回答什么

用户："先把 ToF 帧打通，L3/L4/L5 一起动" → 查证发现 ToF 帧其实早就通了；"真机离线，可以先做仿真测试" → 用官方 autod 源码做离线仿真。

**核心口径：证据级 LIVE ≠ 此刻在线 ≠ 下游已接真 depth 流 ≠ 已落地。** 判据 verdict=`TOF_LIVE_DOWNSTREAM_SIM_VERIFIED`，`can_claim_*` 全 false，`ship_verdict=NOT_SHIPPABLE`。零板写、零 intent/torque/HOME、不抢 GPU。

判据：`.workbuddy/scripts/microduck-stable-motion/md_tof_downstream_judge_20261216.py`（selftest 11/11，真判 23/23 锚）
证据：`.workbuddy/evidence/tof-downstream-sim-20261216/{tof-downstream-verdict.json, official-autod-sim-tests.json, adaptation-log.md, test-list.txt}`
门禁：`selftest_all.sh` §4.171

## 1. 真值刷新链（时序，不抹历史）

| 时点 | 证据 | ToF 口径 | 状态 |
|------|------|----------|------|
| 2026-12-13 | `tof-avoidance-probe` 订阅 online 但 0 帧 | `autonomous-state-feasibility: board_inputs.tof=False` | 旧真值，已过时 |
| 2026-12-14 19:20 | `recon-tof-sudo` / `recon-tof-bus-recheck` | `0x29` ACK、`BUS_HEALTHY`（旧 `BUS_STUCK` 是读错寄存器假红） | 总线排除 |
| 2026-12-14 19:23 | `recon-tof-stream` | **`TOF_STREAM_LIVE`**：connected=True、VL53L5CX@15Hz、`n_frames=8`、`distance_sample=[19,25,35,51,393,398,28,25]` | 帧流 LIVE，有真实测距 |
| 2026-12-16（现在） | 真机离线，本机无 `robotctl`/8790/daemon | **证据级 LIVE / 当前未实时复验** | 不声称此刻在线可用 |

`n_status_valid=0` 是探针只统计 distance 未统计 status 的口径问题，不是"无数据"——distance 样本非零即物理数据。

权威口径写在 `md_tof_downstream_judge` 的 `tof_truth.level = EVIDENCE_LIVE_CURRENT_UNREVERIFIED`。

## 2. 离线仿真：官方 autod synthetic 单测 40/40 通过

真机离线，用官方 autod 源码 + v0.15.1 完整 workspace + synthetic frames 跑真单元测试（WSL2 cargo 1.99.1，GNU linker）：

```
cargo test -p autod --lib --offline
test result: ok. 40 passed; 0 failed
```

对应六条线的关键用例（逐字，均在 test-list.txt）：

- **L3 避障消费**：`without_a_tof_the_duck_never_advances`、`an_obstacle_at_the_beak_turns_the_duck_away`、`a_goal_avoids_where_the_way_was_shut`、`goals_keep_off_known_walls_and_go_where_the_map_is_blank`、`backing_into_a_known_wall_is_stopped`
- **L4 帧语义**：`no_target_is_a_clear_path`（255=no_target=清空路径）、`failed_statuses_are_unknown_not_clear`、`a_wall_ahead_is_measured_from_the_beak`、`a_lone_zone_is_not_believed`、`a_remembered_wall_gets_closer_and_survives_a_miss`
- **L5 brain / 十分钟 soak**：`ten_minutes_of_duck_stay_in_bounds_and_do_things`、`a_wander_bout_walks_to_its_goal`、`a_robot_left_seated_is_eventually_stood_up`
- **L2 起身 watcher**：`up_within_the_timeout_is_up_after_its_hold`、`still_down_at_five_seconds_asks_for_a_reset_then_gives_up`

## 3. harness 适配（诚实记录，官方源码未改）

官方 autod main 源码比 v0.15.1 依赖新 3 处 API。为跑测试，**只在临时 workspace** 做最小 shim（`.workbuddy/evidence/tof-downstream-sim-20261216/adaptation-log.md` 有完整记录 + `.orig` 备份）：

1. autod 加 `src/lib.rs` 只导出 brain/getup/map/obstacle 纯模块 ⇒ 绕开 main.rs 的 daemon 接线（28 处错误与纯逻辑无关）。
2. kinematics `Zone::Hit` 加 `height: f64`（新版 obstacle.rs 读它做 MAX_HEIGHT 过滤）。
3. duck-ipc-proto 加 `MapGridResult{res_m, origin, width, height, cells}`（新版 map.rs 期望）。

逻辑未变：STOP/REACT 阈值、zone 分类、stale、confirm、brain 状态机全部原样执行。`.upstream/official-autod-main/` 官方源码未改一行。

## 4. 仍未打通（blocked，不藏）

- 真机离线，未实时复验 ToF 帧是否此刻新鲜。
- L3/L4/L5 下游是在 synthetic frames 上验证，未接真 `tof.stream` 数据流。
- autod 未移植到本鸭 daemon；`robot.autonomous` 契约/intents 未对齐；未编译进真机、未部署。
- L2 本鸭 RL 栈无 getup 任务，velstand policy 未部署。
- 物理门未开，任何真机验证须人在场 + 授权 + 三项物理顺序前置全绿。

## 5. 六形态同步

脚本（`md_tof_downstream_judge`）· 门禁（§4.171，工具 134→135，判据 4300→4334）· CLI/MCP（registry `tof-downstream-20261216`）· Skill（tools.md/SKILL.md）· SSOT（本文档）· 证据（tof-downstream-verdict.json + official-autod-sim-tests.json + adaptation-log.md）。

## 6. 恒定安全边界

`can_claim_tof_live_now / avoidance / fusion / autod_ported / autonomous / physical_done` 全 false；`ship_verdict=NOT_SHIPPABLE`。仿真通过只证明纯逻辑在 synthetic 输入下自洽，不构成真机、落地或自主的任何声明。
