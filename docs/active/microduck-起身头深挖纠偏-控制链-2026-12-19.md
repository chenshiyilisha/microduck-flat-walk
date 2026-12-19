# 起身头没抬：控制链深挖纠偏（2026-12-19 晚，目视翻案）

## 一句话

**上午判"改动生效"是错的。** 直读 goal=2276 读的是起身结束后的稳态；目视起身中头没抬才是真相。
根因不在 intent 符号/冻结值，而在于 head 物理位置由**策略输出的 action** 决定，intent 只是 obs 里的请求；
侧躺起身是策略 OOD 姿态，head 跟踪奖励被起身优先压过，加 head_lowpass=0.5 拖慢，1-2 秒起身窗口内头跟不上。

## 完整控制链（一手源码，逐环）

```
autod getup_head_intent (delta=0, head_pitch)
  → robotd set_head([f64;4])                    intents.rs:349
  → obs.head_command = effective.head           obs.rs:221-224  ← intent 确实进 obs
  → (clamp_command 用 head_pose limits ±0.05)   deployment.rs:139-141
  → policy.infer(observation) → action          control.rs:652
  → targets[j] = home[j] + scale*action[j]      control.rs:737  ← 头的物理目标=HOME+策略输出
  → head_lowpass=0.5 对 HEAD_JOINTS=5..9 平滑   control.rs:39,745-750
  → 舵机 goal
```

- VelStand 模型 `1cbf8730`：head_command obs = `generated_commands`（非 zero padding）→ intent 进 obs 确认。
- `head_pose_tracking` reward：`err = (measured - default_joint_pos) - cmd`，训练让 head 偏离 HOME 的量≈cmd。
- 训练命令范围：head_pose ranges = neck_pitch ±0.05、head_pitch ±005、yaw ±0.07、roll ±0.015 rad；`zero_command_prob=0`。

## 为什么直读"看着对"但目视"头没抬"

- 直读（20:28:30，policy held 后）：goal_raw 2276 / +20.04° = HOME 抬头位。
- 这是起身**结束后**、intent 冻结在 0、策略最终收敛到 HOME 的稳态值。
- 起身**过程中**（1-2 秒）策略处于侧躺 OOD 姿态，head action 优先让位给起身，head 没抬——直读时机完全错过问题窗口。
- 教训复现项目总纲：读数与现象矛盾 ⇒ 错的是读数（这次是"读的时机"错）。

## 三条修复路径（按代价排序）

### A. 改 head intent 从 0 改成明确的正抬头 delta（最小改动，可立即试）
- 现状发 delta=0（HOME 抬头位），训练范围 ±0.05 含 0，但如果 HOME 位本身在这个鸭子上物理不够抬，
  发 head_pitch=+0.05（范围内的"最抬头"命令）可能让策略更积极抬。
- 但受 OOD 限制，效果不确定；且 ±0.05 只有 ±2.9°，天花板低。
- 代价：改 autod 一个常数 + 重编译刷板（半天）。

### B. 抬头的物理杠杆在 HOME 位/舵机 offset，不在策略（需查 HOME 标定）
- `targets = home + action`，home 是 robotd 的 HOME 关节位。如果 HOME 的头位本来就不够抬，
  策略再怎么跟也抬不高。
- 上午已确认 head offset 692/1460、物理 +20°。需确认这个 +20° 相对身体是否真的"抬头"。
- 代价：只查不改，或改 robotd HOME 标定（需重标定，影响全策略）。

### C. 训练侧修：给 head_pose_tracking 加起身期权重 / 扩大命令范围（治本，代价大）
- 让策略在侧躺起身时也积极跟踪抬头命令：训练时把 head_pose 命令范围扩大 + 起身姿态纳入 head reward。
- 代价：改训练配置重训（项目铁律：改奖励/配置→从零重训），数天起步。

## 建议

先做 A 的只读验证（不改板）：确认"起身中"的 head goal 到底是几——用 watcher 在 DOWN 那一刻停服直读，
而不是读稳态。若起身中 goal 确实是低头值 → A 可试；若起身中 goal 已是抬头位但头没动 → 是 B（HOME/物理），A 无效。

## 证据文件

- 直读（稳态，误导）：`.workbuddy/evidence/head-read-recovery-20261219.json`
- 目视翻案 + 本分析：本文档
- 控制链源码：control.rs:737/745、obs.rs:221、deployment.rs:139/190、mdp.py:5451/5490
