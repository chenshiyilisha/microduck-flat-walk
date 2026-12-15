# torque 触发源收口 + 站立 SOP 真证据回放（2026-12-15）

> 纯离线审计，零板操作。两份证据 JSON：`torque-source-audit-20261215.json`、
> `sop-replay-real-20261215.json`。两个工具：`torque-source-audit`、`sop-replay-real`。
> 共同铁律：能力面可判定就判定，归因面证据不足就标 UNVERIFIED，不猜、不假判 PASS。
> `ship_verdict = NOT_SHIPPABLE` 不变。

## 一、torque 被外部置 1——能力面收口、归因面 UNVERIFIED

### 问题来源
12-14 多次出现「上力前 torque 已被外部置 1」：`torque-on-verify-applied` /
`lock-pose-torque-on` 均 `ABORT_TORQUE_NOT_OFF`，15 颗 reg40 全=1。具体谁触发一直挂着 UNVERIFIED。

### 一手查证（不是推演）
- **设计不变量**（`main.rs` Bringup 注释，逐字）：「nothing here runs because a process
  started ... A robotd restarted by an update finds Limp, writes nothing new ... **Only an
  explicit `robot.enable` moves it on, which is a human pressing Start.**」
  ⇒ 进程启动/update 重启**绝不上力**，只有显式 `robot.enable` 是常规上力动作。
- **能力路径穷举（3 条）**：
  1. `robot.enable` intent（人按 Start / padd 手柄 Start / 网页 Start）→ `PowerRequest::Init`
     （`intents.rs:245`，"Torque on, ramp to home"）→ `safety.set_torque` 独占写句柄。
  2. `robotctl robot init` 子命令——单独开串口、需 daemon 停止，
     `run_init()` 里 `io.set_torque(true)`（`main.rs:1312`）。这是 12-15 init 卡住那次用的路径。
  3. 手动串口写 reg40——任何持有 `/dev/ttyS2` 且懂协议者。
- **排除项**：robotd 守护进程 self-start（不变量明确排除）、systemd timer/cron 自动上力
  （timers/crontab 无此项）、padd 直接写 reg40（padd `runtime.py` 只有 `robot.relax` /
  `relax-confirmed` / `relax-request`，是**卸力**不是上力）。

### 归因面为什么仍 UNVERIFIED（关键诚实点）
- `who-torque-now-20261214-2034.json`：`journal_torque` 窗口（20:28:50~20:30:00）grep
  torque/enable/intent **为空**；`crontab` 只有 `---ROOT---`（无自启项）。
- `regs_now` / `torque_before` 是**状态快照**（15 颗全 torque=1），只证明「已上力」，
  **不含触发者身份**——不能拿它们反推「是谁写的」。
- 结论：`SOURCE_CAPABILITY_NARROWED_ATTRIBUTION_UNVERIFIED`（7/7 checks，工具自检 8/8）。
- **下一步（须在线）**：板在线时在上力前后订阅 `robot.busStatus` 与 safety 日志，抓 intent
  来源（btd/padd/web/CLI）与 `set_torque` 调用栈。离线到此为止，不硬猜。

### 版本边界
板上固件 `main.rs` sha=`6b6b2aa8`（`wake-greet-judge` got=want），本地 `.upstream`
checkout=`8bf5662d`，**design invariant 注释逐字一致**。本审计只取通用不变量，
不外推版本特定行为；具体版本差异以板上 sha 为准。

## 二、站立 SOP 判据真证据回放（假件自检 → 真数据必判对）

### 动机
`md_flat_stand_sop.py` 的判据是纯函数，但此前自检用假件。本回放把真实 guard/joints
快照喂进去，验证「真数据必判对」。

### 两条独立回放轨道（严禁拼成同帧）
- **guard 轨**（`robot-init-home-repose-20261214.json` snaps[0]）：真实
  `mje=16.574°` / `tilt=89.3°` / `homed=true` / `policy=false` →
  `decide_after_init` 判 **`MJE_BLOCK_NOT_HOME`**（拦截类，绝不会判 READY/HOLD）。
  负对照：伪造达标 guard → 走 `HOME_READY_NOT_ENABLED`（证明判据不是恒定拦截）；
  mje 置 None → `UNVERIFIED_NO_MJE`。
- **joints 轨**（`battery-swap-probe-20261214-2041.json` 的
  `.busStatus.result.native.joints`，15 颗）：`joint_errors_deg` 算得
  `max_err=123.5°`、`worst=id12 右髋 pitch`、mouth(id34) 被排除。
  方向与 init-stall 证据「髋没跟到」一致，证明逐关节计算逻辑在真数据上正确。
  **注意**：顶层 `.joints` 是旧格式（10 颗 `rad`/`raw`），勿用；正确路径是 `native.joints`。

### 诚实边界
- 两轨**不同帧**：15 颗 joints 是换电池后瘫软态快照，guard 是 init 后瞬间。
- mje=16.574° 那次**没存同帧 joints**（init 探针 snapshot() 只读 guard），
  所以回放**不能**断言 16.574 是哪颗造成——worst_id 仍 **UNVERIFIED**，不猜。
  回放只验证「guard 真值必拦截 + joints 计算逻辑正确」，不是同帧联合判定。
- 结论：`SOP_REPLAY_REAL_PASS`（10/10 checks，工具自检 5/5）。

## 三、可复现命令
```bash
PY="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
"$PY" -u .workbuddy/scripts/microduck-toolbox/md_torque_source_audit.py --selfcheck
"$PY" -u .workbuddy/scripts/microduck-toolbox/md_torque_source_audit.py --out .workbuddy/evidence/torque-source-audit-20261215.json
"$PY" -u .workbuddy/scripts/microduck-toolbox/md_sop_replay_real.py --selfcheck
"$PY" -u .workbuddy/scripts/microduck-toolbox/md_sop_replay_real.py --out .workbuddy/evidence/sop-replay-real-20261215.json
```
省 token 入口：`md_toolbox.py --find "上力触发源" --json` / `--find "真数据必拦截" --json`。
