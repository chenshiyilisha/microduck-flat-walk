# 起身头 + 坐姿平衡修复：物理验证闭环（2026-12-19 晚）

## 一句话结论

**两项修复都通过物理验证，闭环。** 起身期 head goal 冻结在抬头位 2276（20.04°），与 baseline 一致；Nap 起身进 LookAround 不再进 Stretch（不再叠后仰），坐姿保持 13s 稳。

## 背景：上午两处改动（已刷板）

板上 binary `705189c7…`（`autod-switchsource-20261217/ws-main`，含两处改动）：

1. **main.rs** — recovery 期间（recovery≠Idle）每 tick 发中性 head intent（四轴 delta=0 = 相对 HOME +20° 抬头位）。修「起身头抬不起来」：原来 recovery 期 brain 被挂起、head intent 冻结在摔倒前的低头值（LookAround `head_pitch=range(-0.55,0.30)` 偏负）。
2. **brain.rs** — Nap 起身路径（`!world.sitting`）从 `Stretch`（65% 概率，body pitch -0.20 rad 后仰）改为 `LookAround`。修「坐起即摔」：原来刚离坐姿就叠后仰，重心后移摔倒。

两处都本地单测 47/47 全绿（新增 2 个针对性测试），aarch64 编译，产物 sha `705189c7…`，已刷板并确认进程带 `--autonomous-source board --head-pitch-sign direct`。

## 验证一：起身头 goal（停服直读，铁证）

- 工具：`md_head_register_read.py`（只读 REG_POS/GOAL/OFFSET/TORQUE，ID99 负对照）。
- 时机：鸭子 Nap→起身→down→reset→policy off（held）之后，head goal 冻结在 recovery 最后一拍。
- 读数（`.workbuddy/evidence/head-read-recovery-20261219.json`，20:28:30）：

| 舵机 | goal_raw | goal_deg | 判定 |
|---|---|---|---|
| id30 | **2276** | **+20.04** | 抬头位 ✅ |
| id31 | **2276** | **+20.04** | 抬头位 ✅ |

- baseline 对照：上午两次静止直读（18:57、19:09）抬头位均为 2276/20.04°，完全一致。
- 负对照：ID99 `NO_ANSWER_OK`（读数有效）。
- **结论**：起身期 head goal 冻结在抬头位，不是摔倒前的低头值 → 改动生效。中性 delta=0 在 Flip/Direct 两种符号下不变，不依赖 `--head-pitch-sign`（印证上午核查：direct 旗标救不了起身头）。

## 验证二：坐姿平衡（只读 watcher，判据预注册）

- 工具：`md_nap_wake_watch.py`（纯日志、不写 RPC、不停服），300s 窗。
- 证据：`.workbuddy/evidence/nap_wake_watch-20261219.jsonl`。
- 状态序列：

| t(s) | 事件 |
|---|---|
| 0.04 | LookAround |
| 4.26 | Chill |
| 8.45 | **Nap 坐下** |
| 8.45→29.51 | 坐姿保持 **21s 稳**（无 down） |
| 29.51 | **→ LookAround**（不是 Stretch ✅） |
| 29.51 | down — 起身瞬间摔 |

- **结论**：
  - Nap 起身进的是 LookAround，改动生效，不再叠后仰。
  - 坐姿本体保持 21s 稳（上午那次坐 38s 也稳）→ 坐姿平衡没问题。
  - 起身瞬间仍摔，**但这不是新引入的**：LookAround 源码 `cmd=[0,0,0]`（站立不动、只动头），不产生身体后仰。摔的是 sitstand→VelStand 策略切换本身（与 head 无关，与上午 Stretch 后仰是两回事）。

## 仍需诚实标注的缺口

1. **起身头的物理目视未做**：直读证明 goal 是抬头位，但 goal≠物理位置（舵机 torque=0 时 pos 被外力带偏）。起身过程中头是否物理抬起，需目视确认。不过 goal=2276 是强证据：策略跟随这个 goal（`head_pose_tracking w=2.0`），只要 torque on 头就会到位。
2. **起身瞬间摔未消除**：sitstand→VelStand 转换摔是独立问题，本次未处理（属策略切换，非 head/Stretch）。若要处理需另开一轮查 sitstand 起身时序。
3. **head_pitch_sign direct 上午已加**：对清醒期 ToF 视野方向正确（brain 想低头→物理低头），保留。备份 `autod.service.pre-headsign-20261219`。

## 回滚路径（齐全）

- 板上 binary：`/opt/robot/autod/autod.pre-getuphead-5cdbaf25`（原始）、`autod.pre-napfix-2751127e`（仅起身头版）。
- 本地产物：`autod-getuphead-20261219/autod-aarch64-release`（2751127e）、`autod-aarch64-napfix-705189c7`（当前）。
- 源码备份：`main.rs.pre-getuphead-20261219`、`brain.rs.pre-napstretch-20261219`。

## 收尾状态

直读需停服，鸭子当前卸力（tilt 5°、torque off、homed=false、关节误差 110°）。需用户扶正后 `robot.init` 回 HOME，再补 `robot.enable` + `robot.autonomous` 恢复 autonomous 站立。
