# AI 控制机器的可行性与边界：官方意图层一手核 + plan-only 安全网关原型

_2026-12-05 16:36，触发：用户「继续推进研究，顺便看一下能不能加一个 ai 控制机器的功能，查查资料」。_
_方法：官方一手架构文档定「AI 能接在哪层」→ 板上只读实证「意图方法真 dispatch 了吗」→ 离线 plan-only 原型 + 负对照 + 门禁。_
_**全程未发任何写意图到板子、未产生物理动作、未改寄存器/配置**，ship_verdict=NOT_SHIPPABLE 不变。_

---

## 0. 结论速览

**能加，但只能加在「意图层」，不能加在「电机层」；而且当前板子物理门未开，AI 只能规划、不能执行。**

1. 官方架构明确：AI/autod/远程客户端都是 `robotd` 的 **intent client**，只发 `robot.move`/`robot.head`/`robot.do` 等意图，由 `robotd` 内部 50 Hz 控制循环 + 安全层（fall detection / joint / thermal / safe pose / deadman）裁决。**「Intents, not motor writes」** 是结构性不变量——`safety` 独占唯一的 `RobotIo` 写句柄，任何客户端在结构上都不可能直接命令电机。
2. 板上 fanhao control48 固件（`192.168.50.216`）**没有** `autod`/`netpadd`/`tofd` 三个 daemon，只有 `configd.sock` + `robotd.sock`。但 robotd 的意图方法 **13 个真 dispatch**（见 §2）。所以 AI 网关要自建，接 `robotd.sock`，用板上真有的方法。
3. 板子当前 `policy_enabled=false`、`torque_enabled=false`、`homed=false`、`safe_to_actuate=false`。**AI 就算发出合法意图，也会被固件安全门挡住**——这不是 bug，是设计。原型网关据此把会动的意图全部判 `BLOCKED`，只让发声/张嘴这类无害意图产出 dry-run 计划。

---

## 1. 官方一手：AI 控制接在哪一层

来源（均为官方 `pollen-robotics/microduck` main 分支原始文档，本轮 WebFetch 一手抓取）：

| 文档 | 关键原文 | 结论 |
|---|---|---|
| `README.md` | `autod` is the duck's own brain, when it is switched on | autod 是官方自主大脑层 |
| `docs/design/architecture.md` | `robotd` is the only thing that touches the robot... Clients send *intents* — "go this fast", "look there", "stand up" — and the safety layer inside `robotd` decides what is actually executable | 意图在、电机写不在 |
| 同上 §6 | **Intents, not motor writes.** Remote clients send velocity, gaze target, "sit" — never raw joint commands | AI 不能绕过安全层 |
| 同上 | Deadman / heartbeat. networks partition, **LLMs stall mid-inference**, laptops sleep → robotd stops on its own | 官方明确考虑到 LLM 卡住 |
| `docs/design/autonomous.md` | `autod` is an unprivileged socket client, like `padd`. It reads `robot.state` + `tof.frame`, sends `robot.move · robot.head · robot.mouth · robot.sound · robot.do · robot.enable · robot.laserTrack · robot.soccer` | autod 的意图清单 |
| 同上 | off by default; switch is `robotd`'s: `robot.autonomous {active}`; `robotctl autonomous on\|off`; NFC tag | 开关语义 |
| `docs/design/robotd-design.md` §3.1 | `{"method":"robot.move","params":{"vx":0.2,"vy":0.0,"vyaw":0.4}}`；`robot.head`{neck/head pitch/yaw/roll}；`robot.stop`；`robot.enable`{on:true} | 意图 API 精确签名 |
| 同上 §2.4 | Non-finite refusal (NaN 直接拒)；Range clamp 每 tick；deadman 命令停则速度归零；**stop 不是 limp** | 安全规则 |
| 同上 §8 | Deferred: `look`/`pose`/`do` intents, gaze IK | 部分意图在官方是 deferred，但 control48 proto 已定义 |

**VLA / 大模型那一层（对照资料，非板载）**：`pengyanai.github.io` 与古月居 2026 实测对照——OpenVLA 7B ~5 Hz、π0 3B flow matching 50 Hz、GR00T N1 Eagle VLM 双系统 20 Hz；趋势是 **System 2 慢 VLM 规划（1–5 Hz）+ System 1 小 policy 快控制（50–200 Hz）**。这与官方 Microduck 的分层完全一致：LLM/VLM 做「高层意图」，本地 ONNX policy（板载 50 Hz）做「快控制」。**RK3566（1 GB 内存）跑不动 3B VLA**，因此「大模型直接端侧控制 15 舵机」在本板上不可行；正确架构是云端/外部 GPU 做慢规划、板载 policy 做快执行。

---

## 2. 板上实证：意图方法真 dispatch 了吗

一手源码 `control48-source/.../duck-ipc-proto/src/lib.rs` 的 `Call` 枚举定义了 move/head/look/stop/enable/init/relax/do/pose/mouth/sound/setMode/skills 等。但项目有先例：`robot.state` 在 proto 定义了却没 dispatch。所以必须板上实证。

工具 `md_ai_intent_surface_probe_board.py`（selftest 11/11）：发**故意非法参数**（类型错/未知字段），方法存在会在参数解析阶段回 `-32602`（或忽略未知字段回真实结果），不存在回 `-32601 unknown method`。**全程不产生物理动作**；探测后自带门控快照证明 accept 没变成 actuation。

证据 `.workbuddy/evidence/rpc-capability-20261204/ai-intent-surface.json`：

- **PRESENT（13）**：`move / head / look / stop / enable / init / relax / do / pose / mouth / sound / setMode / skills`
- **ABSENT（3）**：`state`（control48 先例）、`autonomous`（v60 才有）、`nonexistent__9f3a`（负对照）
- **门控快照**：`healthy=true`、`all_joints_fresh=true`，但 `policy_enabled=false`、`torque_enabled=false`、`homed=false`、**`safe_to_actuate=false`**

### 2.1 探测踩坑：accepted ≠ 物理动作（真证据）

首版探针给 `robot.stop/init/relax` 塞 `{"__probe_illegal__":1}`，这三个**无参方法忽略未知字段并返回 `accepted:true`**——等于真的入队了写请求。按铁律不能假设无害，立即用 `md_online_probe_board.py` 复查（`online-probe-after-ai-probe.json`）：`policy_enabled=false`、`torque_enabled=false`、`homed=false` 三态未变，healthy 仍 true。

**结论**：三个写请求被固件安全门挡住（enable 需要 policy + fresh sample；init/relax 在无 torque 时不动）。这反过来是**安全门有效的正证据**：AI 就算调用写意图，也动不了这台未重校零位的鸭子。探针随后修正分类逻辑（OK + 非空 result 视为 PRESENT），并把门控快照内置进证据。

---

## 3. plan-only 安全网关原型

`md_ai_control_gateway.py` + `md_ai_control_judge.py`（纯离线，不连板、不写）。

**数据流**：自然语言/LLM 结构化输出 → 意图白名单匹配 → 方法面校验（板上 PRESENT 才算数）→ 安全门裁决 → 计划 JSON。默认 `DRY_RUN_NO_BOARD_WRITE`，**只产出计划，不发任何调用**。

**风险分级**（保守）：
- `harmless`（sound/mouth）：无电机动作 → `PLAN_ONLY`（accepted ≠ 物理动作）
- `motion`（move/do/pose/head/look）：驱动舵机 → 必须 `safe_to_actuate=true`
- `actuation`（enable/init/relax）：使能/扭矩 → 必须门开且 `homed`

**真证据计划**（`ai-control-plan.json`，`verdict=AI_PLAN_SAFE`）：

| 指令 | 解析意图 | 裁决 | 原因 |
|---|---|---|---|
| 向前走 | walk_forward | BLOCKED | safety_gate_closed |
| 左转 | turn_left | BLOCKED | safety_gate_closed |
| 站起 | stand_up | BLOCKED | safety_gate_closed |
| 叫一声 | quack | PLAN_ONLY | harmless_intent_dryrun |
| 张嘴 | open_mouth | PLAN_ONLY | harmless_intent_dryrun |

`blockers` 明细：`torque_off` + `not_homed` + `policy_off`。

**防假绿**：网关 selftest 21/21（门开/门关双向、白名单、方法面、风险分级、解析器）；judge 真证据 17 判据；judge 负对照 3/3 `ALL_RED`——改门控为全开必须放行 `walk_forward`（防恒 BLOCKED 假绿）、清方法面必须 `method_absent_on_board`、白名单外必须 `UNRECOGNIZED`。

---

## 4. 架构图：AI 控制该怎么接（可落地形态）

```
[System 2 慢规划]  外部 GPU / 云 LLM（或本地强机）
  用户自然语言 / 摄像头帧 / 任务目标
        │  ~1-5 Hz
        ▼  结构化意图（仅 INTENTS 白名单键）
[安全网关 md_ai_control_gateway.py]  ← 本轮原型（plan-only）
  白名单 + 方法面校验 + 安全门(torque/homed/policy/fresh)
        │  PLAN_ONLY / BLOCKED
        ▼
[robotd.sock]  robot.move/head/do/enable...  ← 板上 13 方法实证存在
        │  50 Hz 控制循环 + safety（deadman/clamp/fall report）
        ▼
  15 舵机 + IMU
```

**三条不可越的线**：
1. LLM 不直接写电机；只发结构化意图（官方结构性不变量）。
2. 意图必须过用户/策略授权 + 安全门；未 homed/未重校零位时 `BLOCKED`。
3. deadman 兜底：LLM stall 或网络分区 → robotd 自动停（官方明确为此设计）。

---

## 5. 边界与下一步

- **现在不能做**：让鸭子走/站/转身——物理门未开（零位仍样机指纹、未回 HOME、torque off、黑匣子未装）。AI 网关只到 plan-only。
- **能做且已做**：把 AI 控制的合法入口、板上方法面、安全门判据查清并固化；给出可运行的 plan-only 原型 + 负对照 + 门禁判据。
- **物理闭环后**（需人摆 fold 姿 + 0x0B 重校 + HOME + 五项）：把网关从 `--plan` 切到可选 `--execute`，每条意图仍强制走安全门 + deadman + 授权确认，先无害意图（sound/mouth）再 motion，全程黑匣子记录。
- **LLM 真实接入**：外部大模型输出必须严格符合 `INTENTS` 白名单键（不可自由生成方法名）；prompt 注入/幻觉都停在白名单层。本轮解析用规则版（可复现、可离线测），不假装是 LLM。

## 6. 固化产物

- 板侧只读探针 `md_ai_intent_surface_probe_board.py`（selftest 11/11，非法参数法，零物理动作，门控快照内置）
- 网关 `md_ai_control_gateway.py`（selftest 21/21）、判定器 `md_ai_control_judge.py`（17 真判据 + 3 负对照）
- 证据 `ai-intent-surface.json`、`ai-control-plan.json`、`online-probe-after-ai-probe.json`
- 门禁 §4.25 +52 判据：工具判据 **677 → 729**，全量 `ALL_SELFTESTS_PASS`，真 `GATE_RC=0`。
