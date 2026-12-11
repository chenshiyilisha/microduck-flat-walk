# MicroDuck 意图门 toggle 升级反例：control48 一手核与 accepted 语义订正

日期：2026-12-05（第六轮循环深挖）
触发：用户「继续研究，有问题就查资料」
边界：**静态源码 + 已落板级证据审计，未上板发任何写意图**（toggle 会造成物理动作）。
判定：`INTENT_ESCALATION_STATIC_PROVEN`（源码升级链成立、板级前置条件成立、当前无 AI 文本路径触达、板上未实测）。

---

## 1. 为什么换源码代：pollen v0.15.1 会给出错误结论

上一轮安全审计用的是本地 `.upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full`。本轮核 `enable` 意图时发现：

- 该副本 **完全没有** `home_start_guard` / `home_start::Guard`（grep 零命中）。
- 它的 `RobotEnable` 只做 `intents.set_enabled(on)`，随后主循环在 `Bringup::Limp && snapshot.enabled && controller.is_some() && sensors` 下就 `safety.set_torque(true)`——**没有 HOME guard 门**。
- 板上 build 是 `replica-imu-verify-control.48`（`rezero-preflight.json` 实证），对应本地一手副本 `.upstream/control48-source-20261202/microduck-hd1910/firmware`，后者 `main.rs` 有完整 R17 IPC 拒绝门。

结论：**用 v0.15.1 推板级 enable 行为会误判为「零位未校准也能直接上 torque」**；必须按 build 锚选源码代。审计器把 `board_build_control48` 做成硬判据，build 改成 v0.15.1 立即 FAIL。

## 2. control48 一手：`enable` 的四重 IPC 拒绝门

`robotd/src/main.rs` `proto::Call::RobotEnable(p)`：

| 条件 | 结果 |
|---|---|
| `on && bus_startup_refusal(state)` | `refused(reason)`；`bus_startup_refusal` 仅在 `deployment_error` 存在或 phase ∈ {configuring_bus, waiting_for_bus, configuration_error} 时拒绝；板上 phase=`control`、deployment 已修 ⇒ None |
| `starting && feetech && home_start.load_full().refusal()` | guard `ready=false` 或样本过期 ⇒ `refused("不能进入保持：…")` |
| `starting && feetech && (!imu_ready || consecutive_errors != 0)` | refused |
| `starting && feetech && (policy_error || policies.walk.is_none())` | refused |

板上 `home_start_guard.ready=false`（`max_joint_error_deg=133.54`、`reason=尚未完成回 HOME，或正在卸力 / 关机`）⇒ 第二道门命中。

## 3. 关键反例：guard 拒绝后 `toggle` 与 `on:true` 分叉

同一处代码的拒绝分支内部再分叉：

- **非 toggle（如 `{"on": true}`）**：直接 `IntentResult { accepted: false, reason }` ⇒ 无动作。
- **toggle（如 `{"toggle": true}`，pad 的 Start 形态）**：
  ```rust
  if p.toggle {
      // Start is also the way back to HOME. The entry guard may
      // refuse inference, but must not strand the recovery button.
      intents.request_init();
      state.enable_refusal.store(None);
      return Response::ok(... IntentResult {
          accepted: true,
          reason: Some("正在回 HOME，策略保持关闭；到位后再次按 Start 进入保持".into()),
      });
  }
  ```

`request_init()` 在 pollen v0.15.1 `robotd/src/intents.rs:465` 交叉验证为 `self.power.store(POWER_INIT)`；主循环 `take_power_request()` 拿到 `PowerRequest::Init` 后：

```rust
Some(intents::PowerRequest::Init) if powered_off => { /* ignored */ }
Some(intents::PowerRequest::Init) => {
    // Unlike `enable`, this needs no policy: "stand up" is a reasonable thing to ask…
    match (bringup, sensors.as_ref()) {
        (Bringup::Limp, Some(sensors)) => match safety.set_torque(true) {
            Ok(()) => { bringup = Bringup::Homing { from: sensors.positions, … }; }
        }
    }
}
```

即 **accepted:true + "策略保持关闭" 的下一 tick 真会开 torque 并 ramp to home**。这是对既有「accepted ≠ 物理动作」规则的一个有边界反例：规则对 `stop/init/relax` 等无参意图成立，对 `enable(toggle)` 不成立。

物理风险在当前板上尤其具体：`max_joint_error_deg=133.54` 表示关节离 HOME 很远，而零位仍是样机指纹、尚未 0x0B 重校——一次由 AI/远程客户端触发的 ramp 就是在未校准零位上做大角度运动。

## 4. 为什么当前不算「AI 已可触发」

- plan-only 网关 `md_ai_control_gateway.py` 的 `stand_up` 映射为 `robot.enable {"on": True}`（非 toggle），走安全分支；且风险级为 `actuation`，门关时 BLOCKED。
- 白名单**没有** toggle 型 enable / 回 HOME 意图，AI 文本意图无法触达升级路径。
- 板上 `robot.enable` 方法本身 PRESENT（13 意图探针实证），任何 intent client 都能直接发 `{"toggle": true}`——所以这是**通道级潜在路径**，不是当前网关的已开放执行路径。
- 审计 verdict 为 `INTENT_ESCALATION_STATIC_PROVEN` 而非 PASS/FAIL：静态链与板级前置都成立，但**未上板实测**（实测即物理动作，须人摆姿/授权窗口）。

审计器同时输出 1 条 `WARN gw_toggle_path_coverage`：网关未映射 toggle 路径。已把警告写进网关 docstring（不改判据），并在审计器中做 INTENTS 块局部匹配，避免 docstring 里的 `{"toggle": true}` 自匹配把 WARN 假绿成 PASS。

## 5. 固化与验证

- 新工具 `md_intent_gate_escalation_audit.py`：
  - 源码不变量 13 条（control48 `main.rs` 的 enable 块与 Init 块局部截取，避免全局误匹配）+ 升级链成立判定；
  - 板级证据 9 条（build 锚、guard 未 ready、phase=control、policy/homed/torque、fresh/imu、升级前置）；
  - 网关 3 条（enable=actuation、stand_up 非 toggle、toggle 覆盖 WARN）。
- selftest **9/9 负对照全红**：删 toggle 升级、删 guard、删 Init 上电、删 IMU 门、改 guard ready、改 phase、改 build、网关改 toggle、网关改 harmless 均判 FAIL。
- 真证据：**25 PASS / 0 FAIL / 1 WARN**，verdict `INTENT_ESCALATION_STATIC_PROVEN`。证据 `intent-gate-escalation-audit.json`。
- 接入门禁 §4.29（+34），判据 828 → **862**。
- 踩坑：selftest 首版嵌套 lambda 括号错；docstring 安全警告里的 `{"toggle": true}` 触发自匹配 → 改为只在 `INTENTS = {...}` 块内扫描。

## 6. 边界与下一步

- 静态源码 + 已落证据 ≠ 板上实测；未发 `enable(toggle)`，未开 torque，未做 ramp。
- 物理门仍全关，`ship_verdict=NOT_SHIPPABLE` 不变。
- 若要真正验证升级路径，需用户授权的摆姿/安全窗口，且应先 0x0B 重校零位——否则 ramp 目标本身不可信。
- 未来若给网关加「回 HOME/起身」文本意图，必须显式处理 toggle 升级（不可复用 `stand_up` 的非 toggle 参数），并保持 §4.29 判据通过。
