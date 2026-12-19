# VelStand 完整恢复链路机制与最优复测方案（2026-12-19）

_一手资料：官方 autod `getup.rs` + `main.rs`（`.upstream/official-autod-main/src/`）、
`velstand_policy.md`。本文纠正此前「v60 缺口阻碍恢复」「VelStand 真机不行」两个误判。_

## 0. 结论先行

- **头颈线可关闭**：直读寄存器（offset 692/1460、goal +20°、torque=1、头物理 +25.75°/+17.58°）
  证明零位正确、头没下垂；用户报「头抬不起来」是侧躺姿态下的视觉误判。**不用重校**，翻正目视确认即可。
- **VelStand 方向正确，上次测试设计错**：漏开 autod + 人工固定静态侧躺（tilt 87°）不在训练分布内。
  正确做法 = 开 autonomous 让 autod 的 watcher 跑完整链路，让鸭子**自然倒地**。
- **v60 缺口不阻碍恢复**（纠正）：`api=0` 只影响 head_alpha / ground_pick / sit_stand 能力探测；
  `fallen` 读自普通 state stream、`robot.enable` 是基础命令，均不受门控。
- **ship_verdict 仍 NOT_SHIPPABLE**：完整链路还没现场验证。

## 1. 跌倒恢复的真实机制（三段式）

来源：`getup.rs:1-14`、`main.rs:921-991`。

```
① robotd 抓 fall：limp → land → pose back（把机器人摆回 init pose）→ 交给 standing policy
② standing policy（walk / stand 槽）自己往直立走
③ autod watcher（仅当 5s 还没起来）：
     cut policy（enable off）2s 让机器人沉回 init pose
     → 再 enable 给回策略，第二次尝试
     → 还不行：torque off + 发声求救（GaveUp）
```

关键代码事实：
- `standing(policy)` 只认 `"walk" | "stand"`（`main.rs:601-603`）。我们的 walk 槽是 VelStand
  （manifest 实读 `task=VelStand`），policy 标签 `walk` ⇒ watcher 认这个策略。
- watcher 启动条件：`Recovery::Idle if state.fallen && standing(&state.policy)`（`main.rs:927`）。
- Timing 默认：timeout 5s / reset 2s / hold 1s（`getup.rs:27-37`）。
 「up」= fallen=false 连续保持 1s（`getup.rs:13-14`），防上升途中假直立。

## 2. 上次 VelStand 复测为什么 6 次全 NO_RECOVERY

| 要素 | 上游设计 | 上次实测 | 结论 |
|---|---|---|---|
| autod watcher | 必须开（autonomous on） | 未开（idle） | 无 pose back、无 reset 重试 |
| 倒地方式 | 自然摔倒（带惯性，push fall） | 人工固定侧躺 tilt 87°（零角速度） | 不在 get-up 训练分布 |
| 策略输出 | 借惯性起身 | 保护性摔倒姿态，tilt 恒定 87.123° | 不是「试了没起来」，是没触发起身 |

sim 对照：VelStand v7 `get-up after push fall 93/95%`（1.0/1.2 m/s，flat+backlash，
`velstand_policy.md:75`）。真机差距来自测试协议，不是策略退化。

## 3. v60 缺口的实际影响（纠正）

`api=0` 时 `autod` 报 `robotd predates v60`，`subscribe(..., api >= 60)` 把 head_alpha 置 false，
subscribe ack 缺 ground_pick/sitstand ⇒ 这三个能力不可用（`main.rs:174-199, 287-322`）。

但跌倒恢复不依赖它们：
- `fallen` 来自 `state.safety.fallen`（`main.rs:347`），走普通 state stream，非 abilities 门控。
- watcher 的 cut/re-enable 用 `proto::Call::RobotEnable`（`main.rs:953, 984`），基础命令。

⇒ **v60 缺口不阻碍跌倒恢复**。它只影响手柄抢占对大脑可见性、地面拾取/坐站能力——属决策大脑/拾取线，另案。

## 4. 最优复测协议（下次现场执行）

_前置：用户扶机在场；电量 ≥7.2V（上次测试后 7.76V，起身大电流，低电压会压低 SR）；鸭子先翻正直立。_

1. **翻正鸭子**到直立（tilt<10°），目视确认头正常抬起 → 头颈线关闭。
2. 只读确认：`guard_ready=true`、`torque` 正常、电量 ≥7.2V。
3. 下发 `robot.autonomous{active:true}` → autod `wired_on` → `stand_up`（enable walk VelStand）。
4. 观察 autod 进入 watching（日志「down — the policy is getting the duck up」前置是 standing）。
5. 用户**松手让鸭子自然倒地**（不人工固定侧躺；模拟 push fall 的惯性倒地）。
6. 只读观察完整链路，只靠 `journalctl -u autod` 判据，不写脚本、不人工固定姿态：
   - 「up again」（0-5s 自起）
   - 「still down — back to the init pose, then trying again」（5s reset）
   - 「still down after the reset — torque off」（GaveUp）
7. N≥10 次采 SR（起立成功数/设定次数），只算完整体（含 reset 重试）。
8. 判据冻结：成功 = fallen=false 连续 ≥1s（hold），与 `getup.rs` 一致；不事后改。

## 5. 数据诚信边界

- 本轮为「找到正确测试协议」，非「验证通过」。复测前不改 ship_verdict。
- 跨口径不可比：本次自然倒地完整链路 ≠ 上次静态侧躺 ≠ 12-18 四姿态混合 60.9% ≠ sim 93-95%。
- 不重训 stand_test、不塞 stand 槽（teacher_only 会误导 watcher 的 standing 判定）、不改判据。

## 6. 当前板上状态（2026-12-19 18:59）

- autod active 但 idle（autonomous off，日志「the duck on its own is off — idle」）。
- policy_enabled=false、torque=false、tilt 87.4°、limp 侧躺。
- 测试脚本已停、VelStand 已卸力、robotd healthy（50Hz 零错误）。
