# autod 移植前置：完整 daemon 编译 + 起身 policy 推理验证（2026-12-16）

## 背景

用户「继续推进」→ 选 **autod 移植前置**：纯离线、零板写，攻克两个真实卡点。本文是这一轮的可复核 SSOT。

## 卡点 ①：完整 autod daemon 编译

**此前失败原因**：autod 源码是官方 main 最新版，但编译树拼的是本地 v0.15.1 旧依赖，`main.rs` 出现 28 处 API 不匹配（`Call::MapGrid`、`pad_drive`、`HeadParams.alpha` 等）。上一轮只能用 `lib.rs` 导出纯模块 + 3 处 API shim 绕开 daemon 接线层跑 40 个纯函数测试——那不是完整构建。

**本轮做法**（零 shim、官方源码未改）：
1. 确认 autod 源码来自 `pollen-robotics/microduck` main（本地 `brain.rs`/`getup.rs` 与 raw 下载**逐字一致**）。
2. GitHub `trees API` 精确拉取 main 的 4 个 crate 源码（autod + duck-ipc-proto + kinematics + robotd-params），避开 sounds 等大文件。
3. 裁剪 workspace members 只留这 4 个 crate；配套版本 `0.24.2 / edition 2024 / rust-version 1.89`（WSL rustc 1.99.1 满足）。
4. WSL2 GNU linker 下 `cargo build -p autod --offline` → **Finished dev profile**（含 `main.rs`）。

**结果**：

| 项 | 值 |
|---|---|
| 编译 | `cargo build -p autod`，含 main.rs 接线层，成功 |
| 依赖 | kinematics / duck-ipc-proto / robotd-params / autod 全 v0.24.2（同源 main） |
| shim | **0**（官方源码一行未改） |
| 单元测试 | `cargo test -p autod`：**42 passed / 0 failed**（比 lib harness 的 40 多 2 个 main.rs 内用例） |
| 产物 | `autod-70bdd7283dfab8ec`，54,140,776 B，sha256 `ed95adf9…dbc0199` |

关键用例：`without_a_tof_the_duck_never_advances`、`an_obstacle_at_the_beak_turns_the_duck_away`、`ten_minutes_of_duck_stay_in_bounds_and_do_things`、`standing_up_is_remembered_per_robotd`、`policy_labels_sort_into_drive_wait_and_off`。

## 卡点 ②：起身 policy 61D → 14D 离线推理

起身 policy（`velstand.onnx`）是 autod `getup.rs` 的引擎。用 onnxruntime 1.31.0（mjlab venv）在 CPU 上真实加载并推理，不连真机：

- 官方 audit 逐字契约：`obs` = float32 `[1,61]` → `actions` = float32 `[1,14]`，`action_scale=1.0`。
- obs 61D 分段（据 `observation_names`）：base_ang_vel(3)+projected_gravity(3)+joint_pos(14)+joint_vel(14)+actions(14)+command(3)+head_command(3)+body_command(7)=61。
- 三份 obs（nominal / perturbed / zeros）× 两份 onnx（官方 current + 社区 getup）全部输出 `[1,14]`、全有限、无 NaN/Inf、值域合理。
- 判据 selftest **15/15**，真判 `GETUP_POLICY_INFER_VERIFIED`。

## 统一判据与六形态同步

`md_autod_port_build_judge_20261216.py`：selftest **12/12**（含 4 负对照），真判 **15/15** 锚，`AUTOD_PORT_BUILD_READY`。

| 形态 | 变更 |
|---|---|
| 脚本 | 新增 `md_getup_policy_infer_verify_20261216.py`、`md_autod_port_build_judge_20261216.py` |
| 门禁 | `selftest_all.sh` 新增 §4.172 |
| CLI/MCP | `tool-registry.json` 135→136 工具、4334→4361 判据，新增 `autod-port-build-20261216` |
| Skill | `SKILL.md`、`tools.md` 已登记 |
| 证据 | `autod-build-20261216/{full-daemon-build.json,getup-policy-infer-verdict.json,autod-port-build-verdict.json,artifact-info.txt}` |

## 诚实边界（未变）

**完整编译通过 ≠ autod 已移植到本鸭 daemon ≠ 自主已落地。** 本轮验证的是源码在同版依赖下的可构建性与 policy 契约，未上板、未接真 `tof.stream`、未写 intent、未 soak 真机。`can_claim_*` 全 false，`ship_verdict=NOT_SHIPPABLE`，零板写 / intent / torque / HOME。

## 下一步（需真机在场 + 明确授权）

1. 把 autod daemon 与本鸭 `robotd` 的 intents 契约对齐（JSON-RPC / NDJSON 通道、robot.autonomous 开关）。
2. 真机在线后复验 `tof.stream` 帧新鲜度，把 L3/L4/L5 接到真 depth 流。
3. 起身 policy 部署到本鸭 daemon 的 61D 观测管线，真机验证起身成功率（手扶不算自主站立）。
4. 完整 autod soak + 三项物理顺序门全绿，才谈「已移植 / 自主落地」。
