# 起身头抬不起来 —— 资料核查纠偏（2026-12-19）

_用户问"需不需要再研究一下"。结论：**需要**。上一轮我下发的 `--head-pitch-sign direct` 修复很可能**不对症**，且我已推翻自己更早的"头颈线关闭"和"符号翻转是根因"两次判断。本文固化一手证据，禁止再凭直觉改板。_

## 0. 三次判断的翻案链（数据诚信）

| # | 我曾说的 | 现在的一手证据 | 结论 |
|---|---------|--------------|------|
| 1 | 19:13 静止直立目视 tilt 2.9° → "头颈线关闭，起身抬不起来=视觉误判" | 用户连续观察起身过程头不抬；静止目视**不覆盖起身动态** | ❌ 错误，已重开 |
| 2 | "autod 漏传 `--head-pitch-sign direct` → Flip 把抬头翻成低头 = 起身头根因" | 见 §2-§4：起身期间 brain **不发 head intent**，冻结值符号不被 direct 修复；且冻结值是 Chill/LookAround 的随机/负值，本就不是抬头命令 | ❌ 很可能不对症 |
| 3 | 本轮（核查后） | 起身头由 VelStand 策略自身 + 冻结的 head_command obs 决定，与 brain 发命令时的符号翻转**不是同一条链** | ✅ 待物理验证 |

## 1. 板上已做的写操作（如实记录）

- `autod.service` 已加 `--head-pitch-sign direct`（备份 `autod.service.pre-headsign-20261219`），daemon-reload + restart 成功，`ps` 确认新 flag 生效。
- 注意：这是**已落地的改动**，但本文判定它**大概率救不了起身头**。它只在"brain 正在发头命令"时影响符号（正常清醒期 ToF 视野方向），起身期 brain 不发命令，旗标不参与。

## 2. 决定性证据：起身期间 brain 不发 head intent

- `main.rs:1021-1023`：`if !matches!(recovery, Recovery::Idle) { sleep_rest(); continue; }`
- recovery（Watching/Cut）期间**整段 brain step 被跳过**，包括 `RobotHead` 的写入（写入在 1128 行、continue 之后）。
- ⇒ 起身全程 `head_command` 冻结在**摔倒前最后一拍**的 brain 命令；`direct` 符号旗标只在 brain 发命令时 apply（`main.rs:1135` `args.head_pitch_sign.apply(head[1])`），冻结值不再经过它。

## 3. 冻结值本身就不是"抬头命令"

`brain.rs` 各状态 head[1]（head pitch，正=抬头）：
- `Chill`（静息）：`sym(0.20)` —— ±0.2 随机，均值 0
- `LookAround`：`range(-0.55, 0.30)` —— **偏负、偏低头**（dip 概率高于 crane）
- 摔倒前最可能处于这类状态 ⇒ 冻结值是 ~0 或负值，**不是稳定抬头**。即便 direct 修复把"发命令时"的符号改正，也改变不了这个冻结值。

## 4. 冻结值确实进 obs、且策略对头有强 reward

板上 VelStand = `1cbf8730eadd75a5704332c9f3c10f60`，一手 `deployment-contract.json`：
- `observations/terms/head_command` = `generated_commands(command_name=head_pose)` —— **不是零填充**，brain 的冻结意图**确实进策略 obs**。
- `head_pose` 训练范围 ±0.05 rad（很小），但 curriculum 首阶段就放开到 ±1.1 rad。
- reward：`head_pose_tracking weight=2.0`（std 0.5）+ `head_pose_bias weight=3.0`（`tau_s=1.0`、带 gate）。⇒ 策略被**强激励去跟随 head_command**；冻结的低头值会被策略当目标追。

## 5. 综合判定（一手证据支持的机制）

起身头抬不起来，最可能的机制是：
1. 摔倒前 brain 在 Chill/LookAround，head intent ~0 或负（低头）；
2. recovery 期间 `continue`，该值冻结进 VelStand 的 `head_command` obs；
3. 策略有 `head_pose_tracking w=2.0` + `head_pose_bias w=3.0`，**跟着冻结值走 = 头维持偏低**；
4. 与"brain 发命令时的符号翻转"是**两条不同的链**——direct 旗标只影响第 1 步发命令那一刻，改不了第 2-3 步的冻结跟随。

**之前 10 次 stand_test 头正常**：stand_test 是 LB recovery 一次性技能，不涉及 autod brain 的 head intent 写入/冻结链，故无此问题——这正好解释用户"之前没问题、现在抬不起来"。

## 6. 下一步（不凭直觉，按可证伪排序）

1. **先停服直读**（`md_head_register_read.py`）补一个"起身中/刚摔"时点的 id30/31 goal，看冻结值到底是正是负 —— 这是把 §3 推断变成实测的唯一方法。
2. 若确认冻结值偏低头：**最小改动**是 recovery 期间让 brain 仍发一个中性/抬头 head intent（改 autod `main.rs` 的 continue 门控，让 head 单独过），而非动符号旗标。但这要重编译 autod + 重刷板，属**改代码**，需用户批准。
3. 恢复前不要再加任何"符号/重校"类改动——已排除硬件（offset 692/1460、物理 +20°、torque=1，两次停服直读坐实）。
4. 独立的 10 次自起 watcher（`md_autod_trial10.py`）证据已存 `.pre-headfix.jsonl`，因 autod 重启中断；头线定论后再重启抓。

## 7. 一手依据索引

- `autod-build-20261216/ws-main/autod/src/main.rs:1021-1023`（recovery continue）、`:1135`（符号 apply）、`:70-71`（HeadPitchSign 默认 Flip）
- `autod-build-20261216/ws-main/autod/src/brain.rs:14-15`（正=抬头）、`:961-967`（Chill sym0.20）、`:979-985`（LookAround range -0.55~0.30）
- `b-v60-patch-20261217/firmware/robotd/src/intents.rs:349-351, 710-716`（head intent 快照进 obs）、`control.rs:545-600`（skill 时 head 清零；walk 时 command.head 透传）
- `b-v60-patch-20261217/firmware/packaging/models/1cbf8730.../deployment-contract.json`（head_command=generated_commands，非 padding）
- `.../training-config.json`（head_pose_tracking w=2.0、head_pose_bias w=3.0、head_pose ranges ±0.05）
- `microduck-头抬不起来对照研究-之前10次为何可以-2026-12-19.md`（我上一轮误判"视觉误判/线关闭"的原始文档）
