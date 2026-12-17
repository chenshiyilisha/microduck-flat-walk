# A6 硬门方法学复核：`robot.subscribe` 流 vs `robot.state` 方法（2026-12-17）

> 触发：用户「攻 A6 硬门」。全程**离线只读**：读历史板证 JSON + 静态源码锚，零连板、零 intent、零写板、零刷机。
> 结论：`ship_verdict=NOT_SHIPPABLE` **不变**，但 A6 硬门的**性质被修正**——从
> "`robot.state` 方法缺失 = 硬阻塞"改为"autod 输入流字段齐全度未验证 = 待抓帧"。**不翻案成 PASS**。

## 0. 一句话

既有总判定把 A6 标 `HARD_BLOCKER_CONFIRMED`，依据是片上 fanhao control.48 未 dispatch
`robot.state`（`-32601 unknown method`）。一手复核发现：**autod 根本不调用 `robot.state` 方法**，
它订阅 `robot.subscribe` 长连接流、在通知帧里解析 state；而 `robot.subscribe` **板上实证存在**。
A6 原判据把两个不同通道混为一谈。真正待验的是——那条订阅流**实际推送的字段齐不齐**，从未抓帧证实。

## 1. autod 的 state 输入到底走哪条通道（一手源码）

| 环节 | 一手锚 | 结论 |
|---|---|---|
| 订阅入口 | `autod/src/main.rs:322` `Call::RobotSubscribe(SubscribeParams{hz:None})` | 建流订阅，不是方法调用 |
| robotd 侧 dispatch | `control48 .../robotd/src/main.rs:5146-5154` `RobotSubscribe → state.state_tx.subscribe()` | 订阅后广播 state 帧 |
| 收帧解析 | `main.rs:370` `request.as_state()` | 从**通知帧**解析 |
| `as_state` 定义 | `duck-ipc-proto/src/lib.rs:2857-2862` `if method != ROBOT_STATE return None` | 通知的 method 名恰是 `robot.state`，但这是**推送帧**，不是客户端发起的方法 |
| 消费字段 | `main.rs:181-199` Latest + `:373-395` subscribe + `obstacle.rs:95-120` Sample::of | 13 类字段 |
| 方法调用全集 | `grep proto::Call:: autod/src/main.rs` | Hello/RobotMode/RobotSubscribe/RobotEnable/RobotMove/RobotHead/RobotMouth/RobotPose/RobotSound/RobotDo/RobotRelax/RobotLaserTrack/RobotSoccer/TofStream/MapStream/MapGrid —— **无 RobotState** |

**关键区分**：proto 里有两个不同常量——`ROBOT_SUBSCRIBE = "robot.subscribe"`（`lib.rs:1394`，订阅流方法）
与 `ROBOT_STATE = "robot.state"`（`lib.rs:1403`，一次性读快照方法）。autod 发起的是前者；
推送帧的 method 字段虽名为 `robot.state`，但那只是帧标签，由 `as_state()` 识别，没有任何客户端调用发生。

## 2. 板证：两个方法一个有一个没有

| 方法 | 板证 | 判读 |
|---|---|---|
| `robot.subscribe` | `blackbox-feasibility-20261206-1950.json` → `-32602 unknown field __probe_illegal__, expected hz` | **PRESENT**（方法在，只是参数校验拒了非法字段） |
| 假方法对照 `robot.thisSubscribeDoesNotExist_9f3a` | 同文件 → `-32601 unknown method` | ABSENT（证明探测有效，非一律回 -32602） |
| `robot.state` | `rpc-capability-20261204/rpc-capability-v3.json` → `-32601 unknown method "robot.state"` | ABSENT（一次性快照方法确实没有） |

`RPC_ERROR` 判定口径（沿用 `md_rpc_capability` 铁律）：`-32602`/参数错 = 方法存在；
`-32601 unknown method` = 方法不存在；`is not served by` = 问错 socket（本例不涉及）。必须读 message 文本而非只看 code。

## 3. 为什么原判据是错配

原链路：`robot.state` ABSENT ⇒ autod 依赖 policy/fallen/move.source/hearing/... ⇒ 输入契约不满足 ⇒ HARD_BLOCKER。
错误在第一步的等价假设——**把"state 快照方法"等同于"state 流"**。实际上：

- autod 拿这些字段靠订阅流的**推送帧**，不是 active 拉取；
- 推送帧是否发出，取决于 `robot.subscribe` 是否 dispatch 且流是否推送，与 `robot.state` 方法无关；
- 板上 `robot.subscribe` PRESENT ⇒ 流的通道在；`robot.state` ABSENT 只是少了一个没人用的主动查询入口。

⇒ 原 A6 硬门的**依据不成立**。但这**不等于** A6 已解除——见 §4。

## 4. 诚实边界：真正待验的是字段齐全度（从未抓帧）

方法存在 ≠ 流会推帧 ≠ 帧含全部字段。fanhao control.48 是第三方固件，其 state 帧是否包含
autod 需要的全部 13 类字段——尤其 v60+ 的 `autonomous`/`hearing`/`laser`/`soccer`——**从未抓一帧证实**。
autod `Latest` 对这些字段的处理：

- `autonomous`（会话总开关）、`laser`/`soccer`（避让）、`hearing`（声音反应）若缺 ⇒ 对应行为静默降级或失效；
- `fallen`/`policy`/`source`/`gravity`/`odom`/`joints`/`t_ns` 若缺 ⇒ 起身状态机、避障、手柄避让、ToF 配对直接失效。

因此本判据输出 `A6_PREMISE_MISMATCH_UNVERIFIED`：门的性质修正了，但**门仍未过**。
唯一真门 = **现场抓一帧 `robot.subscribe` 推送**，逐字段核 13 类，再喂 `--frame <帧.json>` 判 COMPLETE/INCOMPLETE。

## 5. 判据工具

`md_a6_subscribe_contract_judge.py`（`.workbuddy/scripts/microduck-stable-motion/`，台账 id `a6-subscribe-contract`）：

- 自检 **17/17**（含 6 负对照：autod 若调用 state 方法判假 / 流 absent 判真硬门 / autod 若真依赖 state 方法判硬门 /
  稀疏帧 INCOMPLETE / 无帧 UNVERIFIED 不假翻 PASS / 齐全帧 COMPLETE 正对照）。
- 真判（离线读历史板证）=`A6_PREMISE_MISMATCH_UNVERIFIED`，证据
  `.workbuddy/evidence/deploy-prep-20261217/a6-subscribe-contract-verdict.json`。
- verdict 四档：`A6_STREAM_ABSENT_HARD_BLOCK` / `A6_PREMISE_MISMATCH_UNVERIFIED` /
  `A6_FIELDS_INCOMPLETE` / `A6_FIELDS_COMPLETE`。
- 接入门禁 `selftest_all.sh` §4.175（17 自检 + 真判 1 = 18 判据）。
- 台账 138→139 工具、4398→4416 判据；CLI 动态读台账自动同步；MCP 固定 4 工具不受影响。

## 6. 与其余门的关系

- A6 修正**不改变** `ship_verdict=NOT_SHIPPABLE`：字段未抓帧、A1 头向物理探针、`robot.autonomous` 端到端、
  走路/强推实测、A7 手柄配对、物理门均未过。
- A1 独立：autod 部署仍须 `--head-pitch-sign direct`（本鸭 head direction=+1）。
- 现场优先级建议：① 抓一帧 `robot.subscribe` 补 A6 字段齐全度（本判据唯一真门，只读）；
  ② A7 配对手柄解走路阶段 C；③ A1 头向物理探针；④ 走路/强推真跑；⑤ 最后才开 `robot.autonomous`。

## 7. 六层固化落点

| 层 | 落点 |
|---|---|
| 判据/脚本 | `md_a6_subscribe_contract_judge.py`（17/17，含负对照） |
| 门禁 | `selftest_all.sh` §4.175 |
| 台账 | `tool-registry.json` 139 工具 / 4416 判据 |
| CLI/MCP | CLI 动态读台账自动 139；MCP 固定 4 工具不动 |
| Skill | `microduck-toolbox` 新增 A6 速查段 + 触发词 |
| 知识库 | 本文 + 证据 JSON |
| 记忆 | `.workbuddy/memory/2026-12-17.md` 追加 |

## 8. 诚实声明

全程离线：读历史板证 JSON + 静态源码锚，零连板、零抓真帧、零 intent、零刷机、零写板。
本判据只把 A6 的门**从错误位置修正到正确位置**，不宣称 A6 已过、不宣称自主可用。
`ship_verdict=NOT_SHIPPABLE` 不变。
