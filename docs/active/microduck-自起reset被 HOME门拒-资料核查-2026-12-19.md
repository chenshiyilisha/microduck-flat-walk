# 自起 reset 被 HOME 门拒：一手资料核查（2026-12-19）

_现场 10-trial 抓自起链路，T01 判 `POLICY_OFF_NO_UP`。查资料纠正"2s 不够"的错误推断，锁定真实机制。_

## 0. 结论（一手源码 + design doc 铁证）

1. **"2s reset 太短让关节回不了 HOME"是错误推断**（我 19:41 的猜测，作废）。
2. 真实机制：R17 guard **只 gate "从停到启"的边沿**，从不拦已运行的策略（含官方跌倒恢复）。
   第一次 enable 后的自然起身不受影响——12-19 早些时候 10 次 stand_test 能起就是这条。
3. autod watcher 在 5s 超时后**主动** `RobotEnable(false)` → 2s → `RobotEnable(true)`
   （`main.rs:953/984`；design doc §2 确认"这是 autod 唯一一次 re-enable"）。
   这个**人为造出的 off→on 边沿踩中 R17 guard**：侧躺时关节误差 >5° → re-enable 被拒
   → policy 留 held → autod 下一拍读到 `policy="held"` → `policy went off during the get-up` → 退出恢复。
4. 上游 stress-test 设计"2s settle into init pose"的前提是**机器人能自由落到 init pose**。
   手扶 / 地面顶住 / 侧躺卡住时关节回不去，边沿检查必然失败。

## 1. 一手依据

### robotd `home_start.rs`（R17 entry guard）
来源：`b-v60-patch-20261217/firmware/robotd/src/home_start.rs`（与板上 v60 补丁同源）

- `:2-3` 注释：`starting a stopped policy requires measured HOME and upright IMU.
  This never gates a policy that is already running (including official fall recovery).`
- `:9-11`：`MAX_JOINT_ERROR_DEG=5.0`、`MAX_TILT_DEG=10.0`、`STABLE_SAMPLES=3`、`MAX_AGE=80ms`
- `:135-138`：`max_error > 5°` → reason `"关节实际位置尚未到 HOME（允许误差 5°）"`（正是板上 `last_enable_refusal` 文本）
- `:181-195` `check_edge`：`enabled` 从 false→true 且未 latched 时调 `report.refusal()`；
  `:186-187` 已 latched（策略在跑）直接 return None → 不 gate。
- `:318-340` 测试 `first_inference_rechecks_home_and_never_queues_a_rejected_press`：
  - `:329` `HOME becoming ready cannot replay a rejected press`（被拒的按键不会因 later ready 自动重放）
  - `:333-334` `already running fall recovery must continue`（已运行恢复不被拦）

### autod `main.rs` 恢复状态机
来源：`autod-build-20261216/ws-main/autod/src/main.rs:921-1020`

- `:951-958` `Verdict::Reset` → `RobotEnable(false)`，进入 `Recovery::Cut`
- `:1015-1022` `Recovery::Cut` 超时 → `RobotEnable(true)` → `g.resumed()` → 回 `Watching`
- `:960-964` `Watching` 态读到 `policy="held"|"homing"` → `policy went off during the get-up` → `Idle`
- `:944-949` `Idle if state.fallen && standing(&policy)` → `down — the policy is getting the duck up`

### autod `getup.rs`
来源：同 ws `autod/src/getup.rs`

- `Timing::default()`：`timeout=5.0`、`reset=2.0`、`hold=1.0`（注释：从 stress test 的 7s 缩短到 5s）
- `tick()`：`fallen` 连续 clear `hold`=1s → `GotUp`（`up again`，带 `after_reset`）；
  超时且未 reset → `Reset`；reset 后再次超时 → `GaveUp`

### 上游 design doc
来源：`community-scan-20261215/microduck-258add0bb8/docs/design/autonomous.md:85-96`

- `:85-89` 跌倒恢复三段式：robotd `limp→land→pose back` → standing policy 自己往直立 → 失败时 autod watcher
- `:89-91` `Still down 5 s → 转 policy off 2 s → 让机器人 settle into init pose → 给回第二次尝试`
- `:93` `This is the one time autod re-enables a policy: its own cut, given back.`
- 前提措辞 "so the robot settles into its init pose" = 必须能自由落到 init pose

## 2. 现场实测（19:31-19:41）

- 19:31:59 下发 `robot.autonomous{active:true}` → `autonomous:true`/mode=walk → autod wired_on → standing up
- 19:40:04 `down` → 19:40:09 `still down → init pose reset` → 19:40:11 `policy went off → held`
- watcher `md_autod_trial10.py`（只读：`robot.busStatus` + `journalctl -u autod`）：
  T01 = `DOWN → RESET(1) → POLICYOFF`，判据 `POLICY_OFF_NO_UP`，`up again` 计数 0
- 补 enable 后 `policy=true`；关节误差从 3.71°（ready）瞬时跳 36.26°（策略接管输出摆动，refuse=None）

## 3. 对操作的结论

- 要拿到 `up again`，必须让 re-enable 那一刻关节误差 <5° 且 tilt <10° 且连续 3 帧稳定（80ms 内）。
- 物理前提：**鸭子自由躺平、手完全拿开、地面无顶住**——这样 2s cut 期间才能 settle 到 init pose。
- 手扶 / 侧躺卡住 / 地面顶住 → 关节回不去 → re-enable 必被 R17 guard 拒 → 必得 `POLICY_OFF_NO_UP`。
- 这不是策略退化、不是时长不够、不是采样 bug；是 autod watcher 的 off→on 边沿与 R17 guard 的交互，
  上游"settle into init pose"前提在人工固定姿态下不成立。

## 4. 数据诚信边界

- 本核查只纠正机制推断，不改判据、不重训、不宣称放行。
- `ship_verdict=NOT_SHIPPABLE` 不变；`can_claim_autonomous` 恒 false（漂移/乱摔问题未关闭）。
- 10-trial 采样仍在进行，未拿到 `up again` 前不写"自起可用"。
