# MicroDuck 仿真测试报告 · 真机部署前置（2026-12-17 14:39）

> 用户要求「推进到能直接真机部署，先做仿真测试」。本报告记录本轮实际跑通的仿真测试、结果与诚实边界。
> 全程纯离线/纯 CPU，**不抢训练 GPU**（训练 s22 占用 3883MiB/46%）、零连板、零 intent、零 torque、零刷机。
> `ship_verdict=NOT_SHIPPABLE` 维持——仿真通过≠真机可用。

## 0. 结论先行

| 仿真项 | 结果 | 性质 |
|---|---|---|
| **部署候选 autod 源码单测** | **43/43 PASS**（0.21s） | x86 单元测试：避障消费 / 脑 10min soak / 起身 watcher / 无 ToF 不前进 |
| **HOME ramp 自碰撞仿真** | **10/10 PASS**（selftest 5/5） | MuJoCo 静态接触几何：硬钳把 t0 自接触 156→8，base 位姿不变性成立 |
| **arena 评测协议判据** | **10/10 PASS** | 方法学层自检（两阶段协议/数值禁搬），非策略真跑 |
| 未跑：mjlab 策略 eval | GPU 被训练占用 + 今日无新 ckpt | 按纪律不抢训练 GPU |

## 1. 部署候选 autod 源码单测（核心）

- **命令**：WSL2 `cargo test -p autod --offline`，工作树 `.workbuddy/evidence/autod-build-20261216/ws-main`（部署候选，aarch64 产物 sha `56214615…4f250` 的源码）。
- **结果**：`test result: ok. 43 passed; 0 failed; finished in 0.21s`。
- **覆盖**：`brain.rs` 23 + `obstacle.rs` 10 + `getup.rs` 4 + `map.rs` 3 + `main.rs` 3；含
  `ten_minutes_of_duck_stay_in_bounds_and_do_things`（10min soak）、
  `a_goal_avoids_where_the_way_was_shut`（避障消费）、
  `without_a_tof_the_duck_never_advances`（无 ToF 不前进）、起身 watcher 等。
- **踩坑与订正**：Windows 侧 `cargo --offline` 报 `block-buffer v0.12.1` 下载失败（rc=101）——是 **WSL 缓存有、Windows 缓存缺** 的环境问题，非测试失败；改用 WSL（挂载点 `/mnt/e/`，不是 Git Bash 的 `/e/`）后成功。
- **口径**：这 43 个是**自移植部署候选**源码的测试，与 12-16 官方 upstream 的 40 个 synthetic 单测（`official-autod-sim-tests.json`）是**不同代码树**，不混为一谈。

## 2. HOME ramp 自碰撞仿真（MuJoCo 静态几何）

- **命令**：复用门禁 §4.33 同输入（rezero-preflight.json + hd1910-calibration.local.toml + HD1910 MJCF）。
- **结果**：`HOME_RAMP_SELFCOLLISION_SIM_OK PASS 10 FAIL 0`；selftest 5/5（含 4 负对照）。
- **关键数字**：未钳原始起点 t0 自接触 156 对 → 硬钳后 8 对；9 组 base 位姿 ncon 序列完全一致（自碰撞是刚体相对几何，与整体位姿无关）。
- **边界**：`mj_forward` 只算静态接触几何，**无重力/执行器/时间推进——不是动力学仿真，不是物理动作**。回答的是"端点合法≠路径安全"的几何问题，不证明站得稳/走得动。
- 证据：`.workbuddy/evidence/deploy-prep-20261217/selfcollision-sim-rerun.json`

## 3. 未跑的仿真与原因（诚实）

- **mjlab 策略 eval**：需 GPU，s22 训练占 3883MiB/46%；按项目纪律"不抢训练 GPU"，且今日无新 ckpt、无可评新模型。等训练出 ckpt 后再评。
- **官方 autod 40 synthetic 单测**：12-16 已跑过（40/40，证据 `official-autod-sim-tests.json`），本轮不重复；且那是官方代码树非部署候选。
- **arena 真机 eval**：协议判据已核（10/10），策略 rollout 待 GPU 空闲。

## 4. 诚实边界

- 本轮三项仿真全过，但**仿真通过 ≠ 真机可用 ≠ 已移植 ≠ 已落地 ≠ 已 autonomous**。
- 43/43 是 x86 单测；aarch64 产物 sha 核验是另一条证据；二者都不等于"板上跑通"。
- 自碰撞是静态几何，不证明动力学/站立/走路。
- sim2real 部署判据 12/12 blocker PASS 是版本三元组层，非物理门。
- 板不在线、训练无新 ckpt；A7 配对 / A6 抓帧 / A1 头向 / A2 obs / A3 ToF / 走路强推**仍是物理门**。
- `ship_verdict=NOT_SHIPPABLE` 维持，本轮零连板、零 intent、零 torque、零刷机。

## 5. 汇总证据

`.workbuddy/evidence/deploy-prep-20261217/sim-test-sweep-20261217.json`（含三项结果、未跑原因、8 条诚实声明）
