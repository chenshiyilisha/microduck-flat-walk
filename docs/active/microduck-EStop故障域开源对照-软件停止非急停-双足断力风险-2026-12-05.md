# MicroDuck E-Stop 故障域开源对照：软件停止非急停，双足断力风险

日期：2026-12-05
范围：离线一手源码 + 一手文献 + 已落板证，**零板写、零意图、零物理动作**
门禁：§4.36，判据 1030 → **1056**，`ALL_SELFTESTS_PASS`，`GATE_RC=0`
证据：`.workbuddy/evidence/estop-fault-domain-audit.json`（`ESTOP_FAULT_DOMAIN_AUDIT_OK`，20 PASS / 0 FAIL）
源码锚：`.workbuddy/evidence/control48-safety.rs`（GitHub blob `85d585a3e5dc081ce74f11ec371e9cd3c5c6e5c7`，按 control48 tree sha `0791fcd…` 锚定板上 build `replica-imu-verify-control.48`）

## 0 核心结论（一句话）

**我们的 `deadman` / `robot.stop` / `robot.relax` 是 functional stop，不是 emergency stop；这是正确设计，不是缺陷。** 一手开源规则明确：E-Stop 必须在没有 MCU/固件/OS/网络参与的路径上切断危险能量；而双足机器人直接断力会让机器人倒下，可能比触发停止的原因更危险。真正值得借鉴的不是「加个软件急停按钮」，而是**独立故障域的安全层 / watchdog**——这需要硬件与架构改动，未落地、需用户拍板。

## 1 查了什么（全部 2026-12-05 一手查证）

| 源 | 关键事实 |
|---|---|
| [estop-architecture](https://www.skills.sh/rahulbachina/robotics-skills/estop-architecture) | “remove hazardous energy **WITHOUT any microcontroller, firmware, OS, or network in the path**”；链路 button→safety relay→contactor→motor power；GPIO+ISR 触发 `motor.stop()` 只是 functional stop，固件 PWM disable 不是安全停止；IEC 60204-1 Cat 0/1/2，Cat 2（带power保持位置）不准用于急停；机械自锁 + 不允许自动重启 |
| [Fictionlab 现场机器人安全](https://fictionlab.pl/blog/emergency-stops-watchdogs-and-failsafes-designing-safety-into-a-field-robot)（2026-10-07） | 软件零 Twist “only as reliable as the CPU, the scheduler, the network”；三类超时：command 100–500ms / link heartbeat 1–3s / control-loop（硬件级独立）；**“A watchdog must run on a different fault domain than the thing it watches”**；安全状态发布理由、禁止无显式操作自动重启 |
| [Unitree H1-2 部署经验](https://alphaxiv.org/abs/2611.15928v1) | 所有关节指令先过**独立进程**安全层（位置/速度/力矩限制 + 状态估计过期或有线急停断开即停）；实测“Pressing it removes balance control and the robot falls”；**“near an operator … falling may be more dangerous than the reason for the stop”**；提出分级施力权限与明确责任人 |
| [CMU/Siemens PRISM](https://www.alphaxiv.org/abs/2603.22703v1)（IROS 2026） | “suddenly cutting power itself can cause catastrophic failure for humanoids”；人形 E-Stop 必须执行后备控制器维持平衡到最小风险状态；安全可停止性是**策略依赖**的；回到中立姿态在近人/障碍/湿滑/手持物时也不一定安全 |

## 2 一手源码：我们实际有什么（control48 blob `85d585a…`）

### 2.1 deadman 只零 twist（源码 + 测试双证）

```rust
pub fn gate(&mut self, command: Command, intent_age: Duration) -> (Command, Option<Limit>) {
    if intent_age <= self.config.deadman { ... return (command, None); }
    ...
    let mut stopped = command;
    stopped.twist = [0.0; 3];
    (stopped, Some(Limit::Deadman))
}
```
注释与测试明确：`stale head pose is harmless, while a stale velocity walks the robot into a wall`；`the_deadman_zeroes_the_twist_only` 断言 `stale.head == command.head`。默认 `deadman: Duration::from_millis(500)`。

这与 Fictionlab 的“软件零 Twist”是**同一类功能停止**——可靠地覆盖“通信丢失后别继续走”，**不覆盖** CPU 挂死/内核 panic/失控进程。

### 2.2 set_torque 是总线寄存器写，不是电源切断

```rust
pub fn set_torque(&mut self, on: bool) -> Result<(), IoError> {
    tracing::warn!(on, "torque");
    self.io.set_torque(on)
}
```
源码锚内无 `safety_relay` / `contactor` / `cut_power` / `kill_switch`。按 estop-architecture 判据，这属于“固件 disable”类 functional stop，**不能计入安全功能**。

### 2.3 写路径护栏比多数开源更强

- `Safety<T>` **独占** `RobotIo` 写句柄，注释明写 “owned by the borrow checker rather than a rule someone has to remember”；策略/仲裁/客户端都拿不到写句柄。
- `Limit` 三变体 `Deadman / Range / NotFinite` 独立计数（`LimitRuns`），避免一种 limit 饿死另一种日志；`LIMIT_LOG_EVERY=50` 节流。
- NaN/inf **整批拒绝**并 hold 现姿，不静默 clamp 到边界（静默 clamp 会产生看似合理的关节角，更危险）。

### 2.4 软件 watchdog 与被监视对象同故障域

```rust
// A wedged loop stops stamping. This is what turns a hung control thread into an
// honest answer instead of a socket that keeps saying "healthy" forever.
if stale_us > stall_limit_us {
    return unhealthy(format!("control loop stalled for {} ms", stale_us / 1000));
}
```
这是诚实的健康报告（死循环不再 stamp → unhealthy），但 stamp 与被测控制循环在**同一 robotd 进程、同一 CPU、同一 OS**；系统级 freeze 会一起带走。对照 Fictionlab 的故障域规则与 H1-2 的独立进程安全层，这是**架构差距，不是功能缺失**。

## 3 分层结论（避免把已有当缺失，也避免把功能停止当急停）

| 分层 | 内容 |
|---|---|
| **SAME（8）** | deadman 仅零 twist（源码+测试）；500ms 与 Fictionlab cmd timeout 上沿同量级；Limit 三变体；日志节流；唯一写句柄（borrow checker 强制）；限位 clamp；NaN 整批拒绝 |
| **DIFFERENT（3，不判缺失）** | `set_torque` 是总线写非硬件断电；源码无 relay/contactor；**双足断力风险有 PRISM + H1-2 一手文献支撑**——直接断电会倒下，可能比原故障更危险。故“没有硬件 E-Stop”在此不判缺失，而是待评估的物理设计权衡 |
| **ENHANCEMENT（3，需架构/硬件改动）** | stamp watchdog 同故障域；`Safety<T>` 在 robotd 进程内（对照 H1-2 独立进程）；Fictionlab 故障域规则已明确记录 |
| **OUR_STRENGTH（3）** | `deadman_armed` 防“从未被驱动就报 deadman”误警；三计数独立；板级故障走 `degraded("motor bus startup: …")` 不污染 release 回滚判据 |
| **BOARD / 判据守卫（3）** | `healthy=false + degraded=true + ticks=0 + 15 ID 全缺` 是启动门失败正当组合；网关不得把 `robot.stop/relax` 标为急停；四个一手源 URL+日期+fact 齐全 |

## 4 本轮真实订正：我自己写错的网关注释

审计判据跑真网关时 **FAIL**：`.workbuddy/scripts/microduck-stand-walk/md_ps5_remote_gateway.py` 里我曾把 `robot.relax` 注释成「急停」（两处：docstring 按键表 + `BUTTON_MAP["Select"]` 说明）。按本轮一手结论那是 functional stop，不是 E-Stop，尤其双足断力有风险。已订正为「功能停止（非急停）」。

- 判据 `board_no_estop_claim` 区分肯定宣称与否定语境（「不是急停 / 非急停 / not an emergency stop」不算宣称），避免把自我澄清判红。
- 订正后 PS5 网关自检仍 18/18（含 4 负对照）。
- 这是本轮“取长补短”落到自己代码上的实例：**开源对照不只是抄新功能，也包括订正自己的错误标注**。

## 5 踩坑（已修）

1. selftest 构造文本用简化措辞 `three independent events`，真文件是 `the three limits are independent events` —— **自匹配假绿**，真证据跑才暴露；已统一为真文锚。
2. PRISM 锚只写了 3 个 fact，`anchors_complete()` 门槛 4 导致 base 假红；补第 4 个一手 fact（中立姿态非总是安全）。
3. 负对照 4 用 `'"healthy":false'` 替换 `json.dumps` 默认带空格文本 → 替换未生效（假负对照）；改 `'"healthy": false'` 并加 `assert` 强制确认构造生效。
4. selftest 的 gateway 文本含 `not an emergency stop` 被关键词扫描误判；加否定语境白名单。

## 6 边界与未闭环

- 本审计是**源码/文献语义对照**，不是安全认证；没有做物理 E-Stop 测试、没有量停止距离、没有验证任何继电器/电源路径。
- 板现状仍是总线完全掉线（15 ID 全 missing、`healthy=false`、`ticks=0`、padd FAILED）；软件审计不能替代硬件恢复。
- 独立故障域安全层 / 硬件 E-Stop / 有线急停断开检测：**需用户拍板 + 硬件设计**，本次未改板、未加任何写路径、未配对手柄。
- 双足 E-Stop 的正确形态（Cat 0 直接断力 vs Cat 1 受控下停 + 最小风险姿态）是开放问题，PRISM 明确指出“策略依赖”，不能拍脑袋决定。
- 物理门仍全关（零位样机指纹 / `homed` / `torque` / `policy` 全 false），**`ship_verdict=NOT_SHIPPABLE` 不变**。
