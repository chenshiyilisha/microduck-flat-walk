# MicroDuck L3 语音控制动作——从零设计（2026-12-19）

_用户诉求：研究 L3 语音控制动作——喊"坐下/起来/走"直接控制。这是从零设计（命令词识别 + 动作映射 + 安全门）。_
_性质：**纯离线**判据落地（零板写、零刷机、零 intent、零音频喂养、零写板）。_
_铁律：`UNVERIFIED≠PASS`、`accepted≠物理动作`、`ship_verdict=NOT_SHIPPABLE`。_

---

## 0. 一句话结论

L3 的**新意不在识别层**（KWS 已有且明确"绝不碰 robotd"），而在中间缺失的一层：
`KWS_HIT{keyword} → 动作映射 → 安全门 → intent`。本轮把这一层从零设计并固化成判据。
从一手源码挖出**三个必须纠正的设计坑**，其中一个是旧 AI 网关的真实语义错位：
- 坑①：**坐/起共用一个 `robot.do{sit_toggle}`**，不是分开的两个动作；旧网关把"起来"映射成
  `robot.enable{on:true}`（上力/HOME 语义）是**语义错位**，必须纠正。
- 坑②：**`robot.state` 板上 ABSENT**，读不回 sit 当前状态 → toggle 动作有状态歧义，不能盲发。
- 坑③：**`robot.enable{toggle:true}` 是隐蔽升级路径**（guard 拒绝时固件 request_init 上力+Homing），
  语音白名单必须硬禁任何 enable/toggle 变体。

三个物理动作当前全部被安全门 BLOCKED（torque off / not homed / policy off）——这不是 bug，是设计。

---

## 1. 三层架构（L1 已有不重造，L2+L3 本轮新建）

```
[真人喊话] → 麦克风 live
   │
   ▼  L1 识别层（上游已有，本轮不重造）
sherpa-onnx KeywordSpotter + 声学判决门（能量/投票/二次确认/冷却/播放期门控）
   │  输出 stdout: {"event":"KWS_HIT","keyword":"坐下",...}
   │  ★ worker 源码明写 NEVER talks to robotd / sends intent / touches torque
   ▼  L2 映射层（本轮新建）
keyword → intent：走→robot.move / 停下→robot.stop / 坐下|起来→robot.do{sit_toggle}
   │  纯唤醒词（小鸭小鸭/小智同学）不映射动作
   ▼  L3 安全门（本轮新建）
方法面(PRESENT) + safe_to_actuate + 风险分级 + 语音特有门
   ├─ 状态歧义门：toggle 动作 sit_state=UNKNOWN → MUST_CONFIRM（不盲发）
   ├─ 误唤醒确认门：motion/actuation 未二次确认 → MUST_CONFIRM
   ├─ toggle-enable 禁用门：白名单硬禁 enable/toggle/上力/回home
   └─ 播放期门控：wake-greet 播报期 → BLOCKED（防自唤醒）
   ▼
  PLAN_ONLY / BLOCKED / MUST_CONFIRM / ALLOWED_PLAN（都只是计划，无一下发）
```

### 1.1 为什么 L1 不重造
- `kws-worker-src/src/main.rs:7-8` 一手："this binary NEVER talks to robotd / sends intent /
  writes config / touches torque. It only reads audio and prints keyword events to stdout."
- KWS 已有两层判决（见 `microduck-KWS声学判决门判据-2026-12-12.md`）：L0 sherpa 短语级
  （阈值 0.25 作用在每 token 平均后验、尾随 blank、1.5s 静音 Reset）+ L1 应用层后处理
  （能量门/5帧投票/二次确认/冷却/播放期门控）。本轮直接复用，不叠第三个概率门。

### 1.2 命令词表可行性（拼音 token，须现场标定）
- 中文模型 `tokens.txt` 用拼音带声调 token（如 `ā 221 / ǐ 250 / ò 209`），
  `keywords.txt` 已有 `x iǎo y ā @小鸭小鸭`、`x iǎo zh ì t óng x ué @小智同学`。
- "坐下 zuò xià / 起来 qǐ lái / 走 zǒu" 可照此格式编码——**编码可行≠真人能命中**。
- 真人喊话是否命中仍 `UNVERIFIED`：合成音频边界（小鸭小鸭 threshold 0.60/0.70、
  小智同学 0.80/0.85）是**工程初值非真人定值**，须按 `microduck-KWS真人现场标定SOP-2026-12-14.md`
  连板重扫（能量探针→真人正对照→阈值标定）。

---

## 2. 三个一手设计坑（本轮核心产出）

### 坑① 坐/起共用 toggle，旧网关语义错位
- 一手 `control.rs:454-470` `sit_toggle()`：`Sit::Up → Sitting`（坐）、`Sit::Sitting → Rising{remaining}`
  （起）、`Sit::Rising → Err`。是**同一函数按当前状态反向**，不是两个 intent。
- 一手 `main.rs:5718-5725` `queue_skill()`：`"sit_toggle" if policies.sitstand.is_some()` 才入队。
  板上 `health-detail-20261214-2045.json:212` 证实 `loaded_models.sitstand` 有真实 ONNX 路径
  （`1c94934c…/policy.onnx`），策略面 OK。
- 旧 `md_ai_control_gateway.py:47` 把 `stand_up` 映射为 `robot.enable{on:true}`（actuation，
  上力/HOME），这是**上电启动语义，不是从坐姿起身**。L3 纠正为 `robot.do{sit_toggle}`。

### 坑② `robot.state` ABSENT，toggle 状态歧义
- `ai-intent-surface.json:2-3` 实证 `robot.state` 板上 ABSENT（unknown method）。
- 因此喊"坐下"时：若当前 Up → 真坐下；若当前 Sitting → 反而起身。无法从 intent 层读回状态消歧。
- 处理：判据要求调用方显式提供 `sit_state`（UP/SITTING）；UNKNOWN 时即使二次确认也
  `MUST_CONFIRM(reason=toggle_state_unknown_no_state_api)`，不盲发。
- 将来若开 `robot.state` 或读 health 的 driving 字段，可补状态回读——但这是**另一条线**，需拍板。

### 坑③ `robot.enable{toggle:true}` 隐蔽升级路径
- `md_ai_control_gateway.py:23-30` 安全警告（一手 control48）：`{"on":true}` 非 toggle 在 HOME guard
  拒绝时 `IntentResult::refused` 无动作；但 `{"toggle":true}` 在 guard 拒绝时固件会
  `intents.request_init()` 并回 `accepted:true`（"正在回 HOME，策略保持关闭"），下一 tick
  `safety.set_torque(true)` + ramp to home。**此反例下 accepted:true 确实对应物理动作**。
- 处理：语音白名单硬禁 `enable/toggle/上力/回home/reboot` 等词，命中即 `BLOCKED`。

---

## 3. 判据实现与验证

- 工具：`.workbuddy/scripts/microduck-rpc-capability/md_voice_command_gate.py`
  （`--selftest` / `--surface` / `--keyword` / `--confirmed` / `--sit-state` / `--playing` / `--out`）。
- 自检 **26/26 ALL_PASS**：门关拦截、门开需确认、坐/起共用 sit_toggle、toggle 状态歧义、
  禁用 enable 升级、纯唤醒词不映射、拼音别名归一、播放期拒判、方法面缺仍 BLOCKED、白名单外。
- 真判（用板上 `ai-intent-surface.json` 门控快照，asof 2026-12-05）：`L3_PLAN_SAFE`，
  证据 `.workbuddy/evidence/l3-voice-command-plan-20261219.json`。裁决：
  | 命令词 | 裁决 | 原因 |
  |---|---|---|
  | 小鸭小鸭 | UNRECOGNIZED | wakeword_not_an_action（纯唤醒词不映射动作） |
  | 走 | BLOCKED | safety_gate_closed（torque_off/not_homed/policy_off） |
  | 坐下 | BLOCKED | safety_gate_closed |
  | 叫一声 | PLAN_ONLY | harmless_intent_dryrun |
- 负对照真红：门开+已确认才 `ALLOWED_PLAN`；toggle UNKNOWN 必 `MUST_CONFIRM`；
  `enable toggle` 必 `BLOCKED`；播报期必 `BLOCKED`。

---

## 4. 从"能规划"到"能执行"还差什么（诚实边界）

1. **真人喊话命中**：合成≠真人，须连板现场标定（能量探针→正对照→阈值），全部 `UNVERIFIED`。
2. **物理门**：torque off / homed=false / policy off → 物理动作全 BLOCKED。需现场人做
   HOME/0x0B/上力/五项（独立拍板），与刷机授权是两回事。
3. **toggle 状态回读**：`robot.state` ABSENT，坐/起歧义只能靠外部状态输入或另开状态 API。
4. **确认通道**：物理动作要求二次确认，确认从哪来（按键/NFC/App）未定，属产品决策。
5. **播放期门控**：wake-greet 已刷板，播 Greet 时须拒判防自唤醒（判据已留 `--playing` 位）。
6. **"走"的命令语义**：`robot.move{vx:0.2}` 是**持续速度意图**，官方一手 `robotd-design.md §2.4`
   明写 deadman——"命令停则速度归零"。而 KWS 是**一次性事件**（喊一次出一个 KWS_HIT），
   喊一次"走"不等于持续走。要让语音"走"持续生效，需要持续心跳/命令流或"走/停"双词状态机，
   这是一条**独立的产品设计线**，本判据只映射到单次 `robot.move` 计划，不伪装成持续控制。
7. **功耗/误唤醒率**：24h 三场景统计未做，`UNVERIFIED`。

⇒ 现在能交付的是**从零设计的完整链路判据 + 一手纠错 + 门控计划**，不是"喊一声鸭子就动"。
`ship_verdict=NOT_SHIPPABLE` 不变。

---

## 5. 一手来源（均 2026-12-19 查证）

| 来源 | 支撑点 |
|---|---|
| `.workbuddy/evidence/kws-worker-src/src/main.rs:7-8,97-98,176-179` | KWS worker 绝不碰 robotd、只 stdout KWS_HIT |
| `.workbuddy/evidence/kws-worker-src/keywords.txt` + `model/tokens.txt` | 拼音 token 词表格式、中文词先例 |
| 固件 `control.rs:454-470` `sit_toggle()` | 坐/起共用 toggle 的实现 |
| 固件 `main.rs:5718-5725` `queue_skill()` | sit_toggle 的 sitstand policy guard |
| `.workbuddy/evidence/health-detail-20261214-2045.json:212` | 板上 sitstand policy 已加载 |
| `.workbuddy/evidence/rpc-capability-20261204/ai-intent-surface.json:2-3` | robot.state ABSENT、方法面 PRESENT |
| `md_ai_control_gateway.py:23-30,41-56` | 旧映射 stand_up=enable 的语义错位、toggle enable 升级路径 |
| `microduck-KWS声学判决门判据-2026-12-12.md`、`microduck-KWS真人现场标定SOP-2026-12-14.md` | L1 判决门与现场标定流程 |
| `microduck-wake-greet固件落地-2026-12-12.md` | 播报期自唤醒冲突 |
