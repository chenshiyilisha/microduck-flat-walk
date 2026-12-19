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

> **⚠️ 2026-12-20 一手深研翻案（见 §6）**：坑②前提错误——坐起状态**可读**，在 `robot.policies.sitting`
> （v31，板上 `gate-rpc-probe-20261211.json` 实证 `sitting:false`），不在 `robot.state`。更严重的是发现**真 BUG**：
> `sit_toggle` 是反向开关，站着的鸭子发它**会坐下**——旧脚本"起来"+UP 放行会反向误动作，已修为必拒。
> 另三坑（中间层落板/词表编码/确认通道）也逐一查清，见 §6。以 §6 为准。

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

---

## 6. 2026-12-20 五坑深研翻案（用户「有坑就查资料研究」）

上一轮列出五个坑就停了，不符合"说行不通必须深入研究"的规矩。本轮逐个用一手资料查到底，
结论：**三个坑有解、一个坑是伪坑、一个坑翻出真 BUG**。全部基于本地一手仓库/板上证据，零推演。

### 6.1 坑②翻案：坐起状态可读 + 发现 sit_toggle 反向真 BUG（最重要）

**先翻案**：坑②"robot.state ABSENT 读不回状态"是**找错了方法**。坐起状态在 `robot.policies`：
- 一手 `duck-ipc-proto/src/lib.rs:352-358`：v31 `sitting`——"because 'stand up' is two calls"，
  `Option<bool>` 加在 `PoliciesResult`（lib.rs:4157），专为客户端"不用猜"而设计。
- 一手 `lib.rs:354-357`：**"A duck on its feet stands with `robot.init`; a duck in its seat is held
  there by the `sit_toggle` latch, and `init` argues with that rather than winning."** 即起身有两条路径。
- 板上实证 `gate-rpc-probe-20261211.json`、`f02-flash-20261212.json`：`robot.policies` 返回
  `sitting:false`——这是只读查询方法（非 intent），普通 client 可调，autod 也走这条（`autod/src/main.rs:1040`）。
- 结论：`sit_state` 应从 `robot.policies.sitting` 读回，不是"无状态 API 只能外部输入"。

**再翻出真 BUG**：`sit_toggle` 是**反向开关**（`control.rs:454-470`：`Sit::Up→Sitting` 坐下 /
`Sit::Sitting→Rising` 起身）。官方 lib.rs:352-358 明写 **"guessing would sit a standing duck down
every other press"**。旧脚本"起来"+`sit_state=UP` 放行并映射 `sit_toggle` → **把站着的鸭子坐下去**，
方向完全反了。已修：
- `起来` + `UP` → `BLOCKED(reason=already_up_toggle_would_sit_need_robot_init)`（站着起身须 `robot.init`
  上力/HOME，属物理动作，语音白名单不覆盖，独立拍板）。
- `坐下` + `SITTING` → `BLOCKED(reason=already_sitting_toggle_would_stand)`（已坐，避免反向起身）。
- `UNKNOWN` → `MUST_CONFIRM(reason=sit_state_not_read_from_robot_policies)`，提示先读 `robot.policies.sitting`。
- 判据自检 26→**32/32**（新增 6 条负对照，含两条反向误动作必红）。

### 6.2 坑①翻案：中间层落板有现成模板，不是从零造

`autod-build-20261216/ws-main/autod/` 是官方 **intent client 常驻服务**完整源码 + `systemd/autod.service`：
- `autod.service`：`After=robotd.service`、非特权 `User=autod`、`RestrictAddressFamilies=AF_UNIX`、
  `Restart=always`，只连 `robotd.sock` 发 intent——**这正是 L3 中间层（KWS_HIT→intent）的落板形态**。
- `autod/src/main.rs:211` `UnixStream::connect(robotd.sock)`；`duck-ipc-proto` 提供 `Call`/`Request` 封装。
- 结论：L2+L3 可做成同型常驻服务（读 KWS worker stdout 的 `KWS_HIT` → 查方法面/门控 → 发 intent），
  有官方模板，非从零造。但本轮仍**零落板**（需现场），交付的是落板路径判据。

### 6.3 坑③（词表编码）实为伪坑：三词拼音官方 g2p.dict 逐字可查

- 一手 `kws-model-20261212/modelscope-zh-en-3M/data/lang_phone/g2p.dict`：
  `坐下 → "zuò xia"`（89031 行）、`起来 → "qǐ lai"`（338352 行）、`走 → "zǒu"`（433967 行）。
- 全部音素单元在 `tokens.txt` 合法（z/u/ò/q/ǐ/ǒ/x/à/l/á 均命中）。
- 关键词格式参考官方 `x iǎo ài tóng xué @小爱同学`（KWS切帧漏检根因文档:11）。
- 结论：编码不是坑，可直接落 `keywords.txt`。**唯一真未知仍是真人喊话命中率**（合成≠真人，须现场 SOP 标定），
  这一条诚实保留 `UNVERIFIED`。

### 6.4 坑④（确认通道）：板载有声音/LED 反馈，无 pad/NFC intent 确认

- 板上 13 个 intent 方法面（`ai-intent-surface.json`）含 `sound`/`mouth`——可入声音队列做**听觉确认反馈**，
  不受 torque/policy 门（`wake-greet` 已刷机实证 torque off 下声音队列可用）。
- 板上 daemon `padd`/`tofd`/`btd`/`mediad` 全 active（`health-detail-20261214-2045.json:710`），
  但 pad 走独立 session/daemon（`autod/src/main.rs:906` `state.source=="padd" && !deadman`），
  **不是 robotd intent**，语音中间层拿不到 pad 确认句柄。
- 结论：无需新硬件的确认通道 = **"语音二次触发 + `robot.sound` 听觉回执"**（复用 F02 声音队列）。
  纯软件可落地；pad/NFC 确认是另一条线，需拍板。

### 6.5 坑⑤（物理门）：物理门≠语音全不能落地，应答层可先走

- `robot.sound`/`mouth` 入声音队列（`intents.rs:469-493`），不受 torque/policy 门——`wake-greet`
  已刷机证明"纯软件增量不碰 torque/policy/运动"可在当前板上跑。
- `robot.do{sit_toggle}` 是物理动作，guard=`policies.sitstand.is_some()`（`main.rs:5722`），受物理门。
- 结论：物理门只挡**物理动作**，"语音→应答（叫一声/张嘴/状态播报）"这条层现在就能规划落地，
  不该被"物理门全关"一刀切掩盖。真正 BLOCKED 的只有 motion/actuation 类。

### 6.6 五坑处置总表

| 坑 | 原判 | 深研结论 | 处置 |
|---|---|---|---|
| ① 中间层落板 | 缺层从零造 | 有 autod 官方 intent-client 模板 | 落板路径判据，零落板 |
| ② 状态读回 | robot.state ABSENT 读不回 | **翻案**：robot.policies.sitting 可读；且 sit_toggle 反向 BUG | 脚本已修（32/32） |
| ③ 词表编码 | 拼音 token 可编码待标定 | g2p.dict 逐字可查，编码伪坑 | 直接落 keywords.txt |
| ④ 确认通道 | 从哪来未定 | 板载 sound/mouth 听觉回执可先走 | 二次触发+声音回执 |
| ⑤ 物理门 | 全关不能落地 | 只挡物理动作，应答层可先走 | 分层处置 |

**边界不变**：本轮仍零板写、零 intent、零音频喂养、零刷机；真人命中 `UNVERIFIED`、`ship_verdict=NOT_SHIPPABLE`。
交付的是"翻案后的正确判据 + 落板路径"，不是"喊一声就动"。

---

## 7. 2026-12-20 中间层准备态（用户「继续」）

§6 查清"落板路径有 autod 模板"后，本轮把中间层从**判据**推进到**可运行的离线准备态**：

### 7.1 做了什么
新增 `.workbuddy/scripts/microduck-rpc-capability/md_voice_bridge.py`（自检 **13/13**）——
把两个已验证组件串成完整 L3 链路，**不重造**（避免两个实现互相抵消）：
- `md_kws_wake_bridge_judge.py::forward_step`：KWS_HIT 冷却/latch/门控编排（12-13 已验证）。
- `md_voice_command_gate.py::evaluate/normalize_keyword`：动作映射 + 安全门（§6 已修 sit_toggle 反向 BUG）。

链路：`KWS_HIT JSON 流（worker stdout 格式）→ 编排放行 → 动作映射 → L3 安全门 → intent 计划 JSON`。
默认 `DRY_RUN_NO_BOARD_WRITE`，零板写/零 intent/零音频。依赖缺失 fail-closed（importlib 加载，
不用内嵌重造）；字段游标跨事件持有，缺 `surface_gate` 传导的 bug 已修（自检覆盖）。

### 7.2 落板形态（一手，非推演）
中间层真落板 = `autod` 官方 intent-client 常驻服务（`autod-build-20261216/ws-main/autod/systemd/autod.service`：
`After=robotd`、非特权用户、`RestrictAddressFamilies=AF_UNIX` 只连 `robotd.sock`、`Restart=always`）。
`md_voice_bridge.py` 是其**离线逻辑核**，不是真常驻服务；真落板需现场另行拍板。

### 7.3 已知设计边界（不掩盖）
- **latch 语义**：复用唤醒词场景（命中置 latch、见 KWS_NONE 释放）。若唤醒词与命令词共用同一 KWS 事件流，
  唤醒词命中会 latch 住并吞掉后续命令——**真实编排行为，非 bug**。真落板要么分 worker/分窗口，
  要么改"冷却后自动释放"的命令词专用策略。默认事件流插 KWS_NONE 释放 latch，让每条命令走到安全门。
- **冷却 8s**：工程保守初值（非一手定值），须现场标定。负对照真判证明它确实吞命令（`--cooldown 0` 才全放行）。
- **confirmed / sit_state**：均由调用方传入（真机分别来自二次确认通道与 `robot.policies.sitting` 回读），
  本工具不伪称自己产生了这些证据。

### 7.4 真判（`--cooldown 0 --sit-state UP --confirmed`，证据 `l3-voice-bridge-20261219.json`）
`L3_BRIDGE_PLAN_SAFE`：唤醒词 `UNRECOGNIZED`（不映射动作）、走/坐下 `BLOCKED`（物理门关）、叫一声 `PLAN_ONLY`。

### 7.5 固化
并入 `kws-decision-gate` 条目（+5 触发词 +2 common 路径，不新增工具保 148 计数）：
CLI 121→122、MCP 67→68、find「L3中间层 语音bridge」命中。

**边界不变**：本轮仍零板写、零 intent、零音频、零刷机；真人命中 `UNVERIFIED`、`ship_verdict=NOT_SHIPPABLE`。

---

## 8 查资料按最优定形态（2026-12-19）——推翻"分 worker"，修 latch 吞命令

用户「查资料，按最优的来」。上一轮 §7 我把"命令词分 worker / 冷却释放"作为待定方向，
并如实标注了"latch 吞命令"边界。本轮用一手资料把方向定死，并修掉那个边界。

### 8.1 一手查证（推翻两个候选）

| 候选 | 一手证据 | 裁定 |
|---|---|---|
| 命令词分 worker | sherpa 官方 KWS 文档（k2-fsa.github.io/sherpa/onnx/kws/index.html，查证 12-19）明确一行一词、可每词带 `:score`/`#threshold`，example 三词同文件；本地 `sherpa-onnx-2.0.4/src/kws.rs:141-174` 有 `create_stream_with_keywords`/`decode_multiple_streams`；worker `main.rs:60-67` 把 keywords_file 直交 KeywordSpotter；dsnoop 多客户端复用 | **伪需求**——单 worker 一张表即可承载唤醒词+命令词不同灵敏度，多进程只是重复 arecord+模型 |
| 套进 autod 常驻骨架 | autod 是自主大脑 intent client（`autod/src/main.rs:17-18` 订阅 state/tof/map 流，`systemd/autod.service` 非特权限 AF_UNIX），**不消费 KWS** | 只借它的 systemd intent-client 骨架形态，不复用逻辑；本工具是离线逻辑核非真常驻 |

### 8.2 最优形态（定稿）

**单 worker 一张多关键词表 + 命令词专用编排（per-keyword 冷却）**：

1. **词表层**：`md_kws_command_words.py`（11/11）从 g2p.dict 全拼 + tokens.txt 生成 ppinyin 表，
   以现有两唤醒词为正对照锚（拆分算法须逐字还原 `x iǎo y ā...`），生成
   `l3-command-keywords-20261219.txt`：唤醒词 2 + 命令词 4（坐下/起来/走/叫一声），
   每词带独立 `:score #threshold`（工程初值，须现场标定）。原有两唤醒词在表内保证零回归。
   负对照：g2p.dict 覆盖极广（龘/靐/麤/囧/焱全在表），OOV 用 emoji 🦆 才稳定失败→fail-closed。
2. **编排层**：`md_voice_bridge.py` 新增 `--policy command`（默认）用 `command_forward_step`
   ——按 keyword 维度记 `last_forward_s`，同词 cooldown 内才节流、**不同词各自走到安全门互不吞**；
   旧 `--policy latch`（全局 latch）保留做对照。自检 13→19/19，含两条核心负对照：
   - `cmd_diff_words_no_swallow`：唤醒词+"走"+"坐下"三条全放行（latch 坑已修）；
   - `latch_still_swallows`：同流在 latch 模式下命令全被 `latched_no_repeat` 吞——负对照证明修复必要。
   真判对照实证：latch 模式唤醒词后 4 条命令全吞，command 模式 5 词全部到达安全门。

### 8.3 交付与验证

- 新工具：`microduck-software/tools/md_kws_command_words.py`（11/11，词表+证据已落盘）
- 词表：`.workbuddy/evidence/l3-command-keywords-20261219.txt`（CRLF 对齐现有格式）+ `.json` 证据
- bridge 升级：默认 command 策略，证据 `l3-voice-bridge-20261219.json` 新增 `config.policy`/`orchestration_note`
- 固化：并入 `kws-decision-gate`（同主题保 148 计数），CLI 122→123、MCP 68→69

**边界不变**：词表阈值/唤醒命中仍须真人现场标定（`UNVERIFIED`），落板常驻服务与物理门仍需现场拍板；
本轮零板写、零 intent、零音频、零刷机；`ship_verdict=NOT_SHIPPABLE`。

---

## 9 落板形态一手修正（2026-12-19）——两处口径订正

用户「继续」后，针对落板前两个卡点做了一手查证，**未推翻方案主体，但订正了两处我之前描述不准的口径**。

### 9.1 卡点①：坐起状态来源 = 实时 state 流，不是查询快照

之前（§6.2/§7）我标注 `sit_state` 从 `robot.policies.sitting` 读回。查 autod 一手实现发现更准确的路径：

- `autod/src/main.rs:17` — autod 从 `robot.subscribe` 的 **50 Hz 实时 state stream** 读状态（独立线程），不是查询快照。
- `autod/src/main.rs:1040` — `let sitting = seated(&state.policy)`；`seated(policy) = matches!(policy, "sit"|"seated")`（main.rs:637-639），`standing(policy) = "walk"|"stand"`（main.rs:630-631）。
- `autod/src/main.rs:1302-1308` — `state.policy` 取值含 `walk/stand/sit` / `held/homing/limp_fall/limp_pose` / `ground_pick/rise/roulade/sit`。**`rise`（起身过渡）既非 standing 也非 seated**，是第三态。
- `duck-ipc-proto/src/lib.rs:229` — `robot.subscribe` ack 本身即 50 Hz 流；`lib.rs:352-357` v31 `sitting` 专为"起身是两次调用"设计。

结论：`sit_state` 真机最优来源 = 实时流的 `state.policy`（能区分 `rise` 过渡态、延迟低）；`robot.policies.sitting`（v31 只读查询）是备用路径，二者不矛盾。**判定语义不变**（`起来`+UP 仍必拒），只订正来源标注。已同步到 gate 脚本的 `read_hint`（双路径）与 bridge docstring。

### 9.2 卡点②：stdout 消费链在板上一手无范式——落板形态的未决点

之前（§6.2/§7.2/§8）我写"读 KWS worker stdout 的 `KWS_HIT` → 发 intent"，暗示有现成范式。查证结果：

- `kws-onboard-final-20261213.json` — KWS worker **已真上板** `/opt/robot/kws`，sha 与本机编译逐字节一致，wav/live 模式全链路可用、静音零误唤醒；但 `no autostart / no robotd / no torque / no intent / no config change`，是**手动跑的独立进程**，无 systemd service。
- 板上 daemon（configd/autod/robotd）**全部走 AF_UNIX socket + JSON**（`configd.service`: `RestrictAddressFamilies=AF_UNIX`；`configd/src/main.rs:335` UnixListener）；**没有"进程 A 读进程 B stdout"的现成范式**。
- `configd/src/logs.rs` 的日志读取是 shell-out `journalctl`（只读 tail，且明确"不 in-process 链接 libsystemd"），是给人看的诊断，不是机器消费 `KWS_HIT` 的通道。
- KWS worker `main.rs:97` 的 `KWS_HIT` 由 `println!` 进 journal，**当前无任何 daemon 消费它**。

结论："套 autod 骨架"要更精确：autod 消费的是 **robotd 的 Unix socket**（订阅 state/tof/map 流），不是别的进程 stdout。L3 中间层若要真落板，传输层是个**未决设计点**——候选是让 worker 把 `KWS_HIT` 发到专属 AF_UNIX socket（与板上 daemon 同构），而非读 stdout。本离线逻辑核（`md_voice_bridge.py`）**不含该传输层**，不伪称已解决；真落板需现场另定并拍板。

### 9.3 本轮改动与验证

- `md_voice_command_gate.py`：`read_hint` 双路径标注（实时 `state.policy` 为主 / `robot.policies.sitting` 备用），判定语义不变，自检 32/32。
- `md_voice_bridge.py`：docstring 同步状态来源 + 新增 stdout 消费链缺口边界，自检 19/19。
- **无新工具、无计数变化、无新提交内容之外的架构改动**；本轮仍零板写、零 intent、零音频、零刷机；真人命中 `UNVERIFIED`，`ship_verdict=NOT_SHIPPABLE`。

---

## 10 传输层从"未决"推进到离线契约（2026-12-19）——stdout 消费链缺口有解

用户「继续」后按「有问题查资料」把 §9.2 的未决点查到底。**结论：不需要发明新协议，worker 那一行 JSON 就是板上现成 framing**，只是当前没有消费者。方案主体不变，缺口从"无范例"变为"有契约 + 有判据 + 有落板清单（待拍板）"。

### 10.1 一手证据链（本地源码/板上证据，非推演）

| 环节 | 一手来源 | 事实 |
|---|---|---|
| worker 输出 | `kws-worker-src/src/main.rs:97/104/178` | `println!` 输出 `{"event":"KWS_HIT","keyword","tokens","tag"}` 与 `KWS_NONE`，**一行一条**；`main.rs:7-9` 明写 NEVER talks to robotd / no intent / no torque |
| 板上现状 | `kws-onboard-final-20261213.json:17,53` | 已部署 `/opt/robot/kws`、sha 逐字节一致、wav/live 全链路可用、静音零误唤醒；但 `no autostart/no robotd/no intent`，手动独立进程 |
| framing | `duck-ipc-proto/src/lib.rs:11` | 原文 "Framing is a single newline"——与 worker 的 `println!` 天然同构 |
| 消费范式 | `configd/src/main.rs:335-403` | `UnixListener` → `BufReader::lines()` → `serde_json::from_str`；坏行记录后继续不中断流；`MAX_LINE=64KB`(:24)、`SOCKET_MODE=0660`(:21) |
| 单向语义 | `lib.rs:961/1846/1864` | 无 `id` 即 notification、不回包——正合事件流 |
| 生产者范式 | `tof/src/main.rs:47-58/206/607-782`、`tof.service:21-54` | 自己 bind `/run/tofd/tof.sock`(lib.rs:494)、0660/group=robot、RuntimeDirectory、Restart=always、`RestrictAddressFamilies=AF_UNIX`；慢消费者丢帧靠 `seq` 可见（`RecvError::Lagged`） |
| 消费者范式 | `autod.service:21-62` | After=robotd.service tofd.service / 非特权 + SupplementaryGroups=robot / AF_UNIX / RuntimeDirectory / Restart=always |

### 10.2 最优形态（定稿，设计值非板上现状）

- **worker 作单向 client**：只发事件、不接受任何输入、不解析命令——从根上杜绝"通过事件体注入动作"；`--wav` 保留 stdout 模式供离线验证。
- **消费者 service 作 listener**（systemd 管生命周期）：`bind /run/kwsd/kws.sock`（仿 tofd 命名）、0660/group=robot、`RuntimeDirectory=kwsd`、`peer_cred` UID 校验只接受 worker 用户，按 newline 逐行 decode。
- **不走 tofd 的 listener+broadcast**：worker 当前不是 service、`arecord` 是阻塞循环；加 client 写 + 断线重连的改动面远小于把它改成 tokio 广播生产者。
- **消息体**：保留 worker 原字段，另加可选 `seq`（仿 `TofFrame.seq`）让断线期间丢事件可见，不补发；**不加 JSON-RPC 外壳**——事件流无请求/响应需求，且让 `md_voice_bridge.run_stream()` 零适配消费。
- **安全边界**：worker→消费者只传事件；编排 + L3 安全门 + intent 全在消费者侧，intent 只由 `gate.evaluate` 产出，不从事件体取；字段白名单 fail-closed（任何额外字段尤其 `method/params/intent` 一律拒）。

### 10.3 交付与验证

- 新判据脚本 `.workbuddy/scripts/microduck-rpc-capability/md_kws_transport_contract.py`：**27/27 自检**，含 12 条负对照（注入字段 / 坏 event / 缺 keyword|tokens / 非法 seq / 超长行 / 坏 JSON 行不中断流 / seq 回退与重复 / 词表当事件流全拒）+ 真对接（`validate_event` 输出直接喂 bridge，门关得 `BLOCKED` 而非崩溃）。
- 证据 `.workbuddy/evidence/l3-kws-transport-contract-20261219.json`：`L3_TRANSPORT_CONTRACT_SAFE`，accepted=3/rejected=0，`ship_verdict=NOT_SHIPPABLE`。
- 落板清单 `flash_plan()` 四项（worker client 化 / 消费者 listener / bridge 适配 / seq 遥测）**全部标 `FLASH_REQUIRED`**，脚本一项都不执行。
- `md_voice_bridge.py` docstring 同步缺口已定契约；`kws-decision-gate` 条目 +4 触发词 +2 路径，**不新增工具、148 计数不变**。

**边界不变**：真人命中 / 词表阈值 / socket 落板 / peer_cred 实测仍 `UNVERIFIED`；零板写、零 intent、零音频、零刷机；`ship_verdict=NOT_SHIPPABLE`。

## 11 落板代码准备态：从契约推进到可执行草案 + 逐命令 runbook（2026-12-19）

用户「继续」选「落板代码准备态」，把 §10 的契约与 `flash_plan()` 四项**落成可审计的源码草案与 runbook**，仍全部离线、零板写、零刷机、零 intent、零音频。

### 11.1 关键一手发现：板上 Python 可用 → 消费者零改复用 bridge/gate

`ps5-pad-stack-probe.json` 实证 `padd.service` 的 `ExecStart=/usr/bin/python3 .../startup_gate.py`，日志有 `python3[1044]`。**推翻"消费者必须 Rust 重写"的假设**——消费者可用 Python 直接复用已验证的 `md_voice_bridge.py`（19/19）+ `md_voice_command_gate.py`（32/32）+ `md_kws_transport_contract.py`（27/27），不重写安全门（重写=两实现互相抵消，见项目铁律）。worker 侧仍是 Rust（基于已上板 sha `e425cae2…` 的 main.rs，编译链 `build_kws_worker.sh aarch64` 已验证）。

### 11.2 五份草案（`.workbuddy/evidence/l3-flash-draft-20261219/`）

| 文件 | 内容 | 一手依据 |
|---|---|---|
| `worker_client_main.rs` | 加 `--socket` 单向 AF_UNIX client；`println!` 事件改走 socket，`--wav` 保留 stdout；写失败快速重试后丢弃、不阻塞 arecord 管道；字段固定白名单 + `seq` | 原 main.rs:7-9/97/104/178、编译链、`duck-ipc-proto lib.rs:10-13` |
| `kwsd_consumer.py` | listener 单连接逐行 decode → bridge 编排 → L3 门；`peer_cred`、字段白名单、默认 dry_run、seq 缺口诊断 | configd main.rs:21/335-403、tofd/autod.service、板上 Python |
| `kwsd.service` | 消费者 unit：After=robotd、非特权 kwsd 用户 + SupplementaryGroups=robot、AF_UNIX、RuntimeDirectory=kwsd、Restart=always | autod.service:21-62、tofd.service:19-54 |
| `kws-worker.service` | worker 自启 unit：After/Wants=kwsd、`--socket`/`--keywords keywords-l3.txt`；worker 是 client 不 bind 故无 RuntimeDirectory | tofd.service、kws-onboard-final:17/53 |
| `FLASH_RUNBOOK.md` | 备份→编译（x64 冒烟 + aarch64）→部署→验证（dry_run）→回滚→现场门，逐命令；每步标一手依据与拍板门 | 全部上述 + 既有三次回滚点 |

### 11.3 验证

- 新判据 `.workbuddy/scripts/microduck-rpc-capability/md_l3_flash_draft_judge.py`：**11/11 自检**（含 7 条负对照真红：worker 收命令 / 注入 intent / 消费者去 dry_run / 加 paramiko / service 去 AF_UNIX 限制 / service 改 root / runbook 删回滚）+ 真判 **47/47** `L3_FLASH_DRAFT_AUDIT_PASS`。
- `kwsd_consumer.py` 自检 **13/13**（注入字段拒、坏事件拒、坏 JSON 拒、seq 缺口与回退、dry_run 默认）。
- 判据自身修 4 处"禁用词字符串自匹配"假红：worker/consumer 禁用词命中注释与断言名 → 剥注释 + AST 查 import；seq 字面 `\"seq\"`；worker unit 不要求 RuntimeDirectory；runbook 负对照替换串仍含 rollback。
- `kws-decision-gate` 条目 +3 触发词 +2 common 路径，CLI 124→125、MCP 70→71，**不新增工具、148 计数不变**。

**边界不变**：真人命中 / 词表阈值 / socket 落板 / peer_cred 实测仍 `UNVERIFIED`；落板四项（worker client 化 / 消费者 listener / bridge 适配 / seq 遥测）与"真发 intent 开关"全标 `FLASH_REQUIRED` 待拍板，物理动作（站立/HOME/0x0B/上力）独立拍板；零板写、零 intent、零音频、零刷机；`ship_verdict=NOT_SHIPPABLE`。

## 12. 编译验证 + ROOT 坑修复（2026-12-19 晚，离线）

### 12.1 worker 草案交叉编译验证（UNVERIFIED → 编译通过）

- WSL `MicroDuckUbuntu` 内独立目录（`~/l3-worker-build-20261219`）编译，**零板写/零刷机**。第一次因 `bash -lc` PATH 缺 `/root/.cargo/bin` 失败（rc=127），且复制来的旧产物（Dec 13，sha `e1f1d0bf…`）差点被误判为成功——已删旧产物强制真编译，这是坑。
- 草案源码最终 sha `274e8b87…`（注释补编译事实后重编）。**aarch64**：产物 sha `845c3bf7…`，ELF aarch64 executable，`COMPILE_RC=0`。**x64 wav 冒烟**：静音 → `{"event":"KWS_NONE",...,"seq":0}`（SMOKE_NONE_OK/NO_FALSE_WAKE），噪声不崩，`--wav` 走 stdout 零回归。证据 `.workbuddy/evidence/l3-worker-compile-verify-20261219.json`。
- 关键教训：注释改动也让 release 二进制 sha 从 `9f32b60d` 变 `845c3bf7`（嵌入元数据），**sha 必须按实际文件重算**，证据与源码同步。
- 编译通过 ≠ 可出货：真板运行 / 真人命中 / 词表阈值 / peer_cred / socket 落板 / 真发 intent 仍 `UNVERIFIED`。

### 12.2 ROOT 坑修复（板上运行必失败的真实缺陷）

- 一手发现：消费者与 bridge/contract/wake 全用 `ROOT = Path(__file__).resolve().parents[3]` 加载依赖（bridge→gate+wake+surface，contract→bridge），原 runbook §5.1 只拷 worker+词表+消费者 → 板上 `parents[3]=/opt` → 四个组件 + surface json 全找不到 → 必 `FileNotFoundError`。
- 修复（**改 runbook 不改已验证代码**）：板上建镜像仓库根 `/opt/robot/kws/l3repo`，按仓库相对路径原样部署五个依赖，使每个文件 `parents[3]` 自动 = 镜像根；`kwsd.service` ExecStart 同步指向镜像根下消费者；§5.1b 加 `ALL_DEPS_PRESENT` 逐文件校验；§7 回滚删 `l3repo` 整目录。
- 判据 `md_l3_flash_draft_judge.py` 加 `audit_deploy_manifest`（6 依赖 + 镜像根 + 校验），自检 11→14（新增 2 条负对照：漏 bridge / 无镜像根必红），真判 47→55/55。
- 仍零板写、零 intent、零刷机；`ship_verdict=NOT_SHIPPABLE`。

## 13. 落板 dry_run 版实跑（2026-12-19 22:04–22:07，用户拍板"都做"）

**L3 从"离线准备态"首次真正上板并跑通 dry_run 链路**（用户拍板落板 dry_run 版）。连板走现成 `l3_flash_host.py`（凭据文件读口令/host key pin/paramiko），板侧脚本 deploy/verify/rollback 三段，证据全落盘：

- **落板前预检**（`l3-preflash-probe-20261219.json`）：model 目录已存在（4 文件齐，不用重部署）、无 KWS worker 进程、dsnoop `aic3104` 可用；surface-gate/kwsd 用户/kws unit 均不存在（干净部署）。
- **deploy**（`l3-flash-deploy-20261219.json`）= `L3_DEPLOY_OK`：备份 `/home/radxa/l3-kws-preflash-20261219-220547.tar.gz`、worker sha `845c3bf7…`（新草案）、`kwsd uid=982 groups=989(robot)`、五依赖 deps_ok=True、`systemd-analyze verify` rc=0、服务未启动。
- **verify**（`l3-flash-verify-20261219.json`）= `L3_DRYRUN_LINK_OK`：kwsd active、socket `/run/kwsd/kws.sock` 0660 kwsd:kwsd、板上 consumer selftest 13/13、注入 `坐下/起来/走` 全 `OK BLOCKED`、ExecStart 无 `--send-intent`、**未启 live worker / 未采音频 / 未发 intent / 未碰物理动作**。
- **落板前后板侦察**（`l3-preflash-board-recon` / `l3-postflash-board-recon`）：robotd 等 6 服务均 active running、socket 不变 → 落板对现有服务零影响。

**实跑又抓 4 坑并修**（进 runbook §0.1）：①sysusers 7 字段写错 → 一手 sysusers.d(5) 的 `u name ID GECOS home shell` + `m user group`；②ROOT 坑已用镜像根修；③surface-gate 缺失 → 全 BLOCKED 占位文件（现场必须替换真实读数）；④verify 用 `grep -c send-intent` 命中注释假红 → 只查 `^ExecStart=` 行。**这 4 个都是"改坏必红"式教训：静态判据全绿 ≠ 板上能跑通，必须真跑。**

**当前板上状态（保留未回滚）**：kwsd.service active（dry_run listener）、kws-worker.service 未启动、surface-gate = 占位全 BLOCKED。现场要"喊一声就动"还需：①替换 surface-gate.json 为真实 `robot.subscribe` 50Hz state.policy 读数 ②启动 kws-worker.service（开麦克风）③真人标定阈值/误唤醒率。这些是现场门，脚本不能替代。

**边界更新**：dry_run 链路 `PASS`（板上实测），但真人命中 / 词表阈值 / 误唤醒率 / peer_cred 仍 `UNVERIFIED`；`ship_verdict=NOT_SHIPPABLE`（dry_run 跑通 ≠ 可出货）。回滚路径见 runbook §7 + `l3_rollback_board.py`（已备、未执行）。
