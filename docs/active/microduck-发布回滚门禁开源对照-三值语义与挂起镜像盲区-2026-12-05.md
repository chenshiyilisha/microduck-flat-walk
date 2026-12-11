# MicroDuck 发布/回滚门禁开源对照：三值语义与挂起镜像盲区

日期：2026-12-05
范围：离线一手源码 + 一手官方文档 + 已落板证，**零板写、零意图、零物理动作**
门禁：§4.37，判据 1056 → **1084**，`ALL_SELFTESTS_PASS`，`GATE_RC=0`
证据：`.workbuddy/evidence/update-gate-rollback-audit.json`（`UPDATE_GATE_ROLLBACK_AUDIT_OK`，21 PASS / 0 FAIL）
源码锚：
- `.workbuddy/evidence/control48-updater-design.md`（blob `909cc66220e9a49035ed6b82fea0e9b0205fb934`）
- `.workbuddy/evidence/control48-updater.toml`（blob `62328f9d8d7993356fe795898b6630ee72fbef24`）
- `control48 robotd/src/main.rs health()` + `deploy/robotd.toml [update_gate]`

## 0 核心结论（一句话）

**我们的「板级总线掉线不触发回滚」设计是正确的，而且与 RAUC/Mender 等开源栈同构——但它靠的不是 `healthy` 字段，而是 updater 读三值语义。** `degraded = describe(false, true, ...)` 的 `healthy` 字段**同样是 false**；若只看 `healthy`，会误判为「掉线已在回滚」。一手 `updater-design.md` 明确写 `healthy commits, degraded commits, anything else reverts`，理由与 RAUC 完全同构。

## 1 查了什么（2026-12-05 一手）

| 源 | 关键事实 |
|---|---|
| [RAUC advanced](https://rauc.readthedocs.io/en/latest/advanced.html) | 「On boot, before starting the application, check that the current slot is **‘sane’**」——应用健康由系统判定；「The service only starts polling after the currently running slot is marked as good」；bootloader fallback 状态需要持久存储 |
| [RAUC reference](https://rauc.readthedocs.io/en/latest/reference.html) | `Mark()` 三态：`good`=bootable / `bad`=unbootable / `active`=下次启动目标；`boot-attempts` 默认 3；「**marking good means resetting these counters**」；`boot-status` = `good`/`bad`/`unknown` |
| [Gandeevan（2026-09-29）](https://gandeevan.com/blog/ab-update-rollback-u-boot-bootcount-watchdog) | 「An A/B update scheme doesn't roll back a bad image. It rolls back a bad image that **reboots**」——bootcount 只回滚会重启的坏镜像；挂起的坏镜像 `bootcount` 停在 1，`altbootcmd` 永不触发。修法：硬件 watchdog 已在 bootloader 阶段武装、`CONFIG_WATCHDOG_OPEN_TIMEOUT` 有限、per-service `WatchdogSec` + `sd_notify WATCHDOG=1`、bootcount 存储须跨 watchdog reset 存活 |

## 2 一手源码：我们的实际语义

### 2.1 关键诚实点：`healthy` 字段在 degraded 时也是 false

```rust
let unhealthy = |reason: String| describe(false, false, Some(reason));
// Not healthy, but not the release's fault either — see `HealthResult::degraded`.
let degraded  = |reason: String| describe(false, true,  Some(reason));
```

`robot.health` 注释明写：`healthy`/`degraded` are the update system's inputs and may only reflect what a *release* can be blamed for。所以板证 `healthy=false, degraded=true, reason=motor bus startup: …` 是**正确三值组合**，不是矛盾读数。

### 2.2 updater 三值判据（一手 updater-design.md）

> `*healthy* commits, *degraded* commits, anything else reverts.`

> `Degraded commits for the reason §4's boot net gives for not being able to fix hardware: a robotd with no servo power fails identically on golden. Reverting there hides a hardware fault behind a software change, reverts the next release too, and — worst — replaces the code under whoever is holding the robot without saying so.`

文档还给出一个真实事故：一块板上装了分支 build 并配对手柄，两次启动后变回 stable release，之后每条命令都跑在没人要求的代码上——这正是「硬件故障走软件回滚」的代价。

> `What still reverts is what this net is for: robotd unhealthy, unreachable, or answering in a shape this updaterd cannot read.`

### 2.3 回滚网（与 RAUC boot-attempts 同构）

- `boot-counter` 文件：更新后 2 次 boot 未达 healthy 则询问再决定（RAUC `boot-attempts` 默认 3，同量级）
- `known_bad` 由 journal 的最新 outcome 派生，release 成功后自清
- health probe：`probe = "socket"` / `path = "/run/robotd.sock"` / `timeout = "30s"`
- 「Optional hardware is never fatal」——没有摄像头/蓝牙/NPU 仍是机器人，hook 只在「release 确实不可安装」时失败

### 2.4 我们的强项（源码一手测试）

- `a_flat_battery_is_reported_and_changes_no_verdict`：低电量只上报不改变 verdict——否则坏板上的新 release 永远无法验证
- `a_broken_control_loop_is_not_degraded`：控制循环真坏走 unhealthy 不走 degraded——否则回滚网在最该生效时失效
- `policy_change_error` → unhealthy：策略加载失败（bundle 错）触发回滚，正是回滚网的目的
- `update_gate` 只配三阈值；`battery/motor temperature/loop/bus counters` 一律不进 verdict

## 3 分层结论

| 分层 | 内容 |
|---|---|
| **SAME（8）** | 三值提交/回滚规则；degraded 提交理由；`robotctl health` 即应用 sanity check；「真正回滚的是 unhealthy/unreachable/读不懂」；可选硬件不致命；socket probe + 30s；boot-counter；known_bad 自清 |
| **KEY（2）** | degraded 本质是 `describe(false,true,...)`、`healthy` 字段同为 false；updater 读三值语义而非单字段 |
| **ENHANCEMENT（3）** | 挂起镜像盲区（bootcount 只回滚会重启的坏镜像）；硬件 watchdog 三要点（bootloader 阶段武装 / `CONFIG_WATCHDOG_OPEN_TIMEOUT` / per-service WatchdogSec）；RAUC boot-attempts 默认 3 |
| **OUR_STRENGTH（4）** | 板况不进 gate；低电量不改 verdict；broken loop 不 degraded；policy change error 触发回滚 |
| **BOARD / AUDIT（4）** | 板证 healthy=false+degraded=true+reason=motor bus startup 与源码一致；总线启动失败走 degraded 应提交；anchor 齐全；updater.toml 锚非空 |

## 4 ENHANCEMENT 的边界（不判缺失）

板级 watchdog 与「挂起镜像」路径：本仓 `main.rs` 有 tick stamp 判死循环并报 unhealthy（第十一轮已固化：同进程同故障域），本次在 updater-design.md 里也看到 `systemd WatchdogSec on robotd` 与 `boot-counter file` 的设计意图。但**板上是否真的武装了硬件 watchdog、bootcount 是否跨 reset 存活、是否有故意挂起内核的回滚测试——均未验证**，按铁律标 **UNVERIFIED**，不判缺失、不写进结论。

## 5 踩坑（已修，全部是本轮真实发生的）

1. **selftest 构造简化措辞导致自匹配假绿**：我用 `healthy commits, degraded commits` 构造，真文是 `*healthy* commits, *degraded* commits`（带 Markdown 星号）；`hides a hardware fault` 真文是跨行的 `hides a hardware\nfault`。结果 selftest 全绿、真证据 6 FAIL。**修法：selftest 构造逐字照抄真文锚**，并同步修负对照替换串 + 加 `assert` 确认构造生效。
2. WebFetch 摘要不是逐字引用：我照摘要写了 `EXCLUSIVE predicate: health at gate is healthy or degraded`，真文没有；改用真文 `health gate draws between unhealthy and degraded` + `the health gate's verdict…`。
3. 变量名/计数：`layers` 总和 20 与 `n_pass` 21 不一致（漏数一组），加 `sum(layers)==n_pass` 自检后暴露并修正。
4. `probe = "socket"` 空格数真文是 3 空格，改用不带空格数的锚。

**方法论教训**：selftest 构造必须逐字来自真源，不能为了好写而简化——否则 selftest 只证明「自己的简化模型自洽」，对真源零覆盖。

## 6 边界与未闭环

- 本审计是**源码/官方文档语义对照**，不是 OTA 安全认证；未做真实升级、未触发回滚、未测 bootcount/watchdog。
- 板现状仍是总线完全掉线（15 ID 全 missing、`healthy=false`、`degraded=true`、`ticks=0`）；按三值规则这是「提交」而非「回滚」的分支——但本次没有真的执行 updater，仅判定语义。
- 硬件 watchdog 武装 / bootcount 跨 reset / 故意挂起内核测试：UNVERIFIED，需用户拍板 + 物理验证。
- 物理门仍全关（零位样机指纹 / `homed` / `torque` / `policy` 全 false），**`ship_verdict=NOT_SHIPPABLE` 不变**。
