# AI 调试通道写类操作：运行时治理层（按一手资料修订·已实施）

> 状态：**IMPLEMENTED（离线可验证部分）/ 真机写类仍全拒**。
> 日期：2026-12-03 17:04 修订（原 DESIGN_ONLY「每次人工点确认」方案已被本版取代）。
> 触发：用户「我感觉不需要，最好能通过 ai 直接控制机器」+「多查查资料，按照最优的来」。
> 结论先行：**最优 ≠ 每次人工点确认，也 ≠ 全放开**。最优是把授权从"AI 的 prompt/自报"
> 移到"下游运行时状态门禁"（complete mediation），用**客观证据 + 会话级 human override**
> 替代逐条人工点确认。当前板子离线 / 零位未重校 / 五项 FAIL ⇒ 所有写类自动拒绝，
> 且这是**客观状态判定**，不是我在替用户做主。

---

## 0. 一手资料（2026-12-03 实抓，逐条对应设计）

| # | 一手出处 | 原文关键句 | 落到本实现 |
| --- | --- | --- | --- |
| 1 | [OWASP LLM06:2025 Excessive Agency](https://owasp.org/www-project-top-10-for-large-language-model-applications/2_0_vulns/LLM06_ExcessiveAgency.html) | "Require user approval — Utilise human-in-the-loop control to require a human to approve high-impact actions before they are taken."；"Complete mediation — Implement authorization in downstream systems rather than relying on an LLM to decide if an action is allowed or not." | 授权在 `AiWriteGovernance.decide()` 强制执行；`arm_estop` 是会话级人工在场开关，**不是**每条写点一次 |
| 2 | [OWASP MCP02:2025 Scope Creep](https://owasp.org/www-project-mcp-top-10/2025/MCP02-2025%E2%80%93Privilege-Escalation-via-Scope-Creep) | "Least Privilege by Design"；"Expiry-Based & Just-in-Time (JIT) Access — Issue time-limited scopes/tokens for sessions"；"Runtime Controls & Guardrails ... action whitelists"；"Strong Change Management & Audit Trails" | 写目录显式在册（15 项）、租约 120 s、每租约 12 次上限、全量审计摘要 |
| 3 | [MCP Tools spec](https://modelcontextprotocol.io/docs/concepts/tools) | Servers **MUST** "Validate all tool inputs / Implement proper access controls / Rate limit tool invocations"；Clients **SHOULD** "Prompt for user confirmation on sensitive operations / Implement timeouts / Log tool usage for audit"；工具错误要含 "actionable feedback that language models can use to self-correct" | 证据结构校验 + fail-closed、6 s 超时、DENY 附带 `next` 指引（告诉缺哪项、用哪个工具补） |
| 4 | [MCP Blog: Tool Annotations as Risk Vocabulary (2026-03-16)](https://blog.modelcontextprotocol.io/posts/2026-03-16-tool-annotations) | "They aren't enforcement ... keep your actual safety guarantees in deterministic controls."；"A server can claim `readOnlyHint: true` and delete your files anyway." | 不靠"声明式白名单 hint"，判定是纯函数确定性逻辑；Receiver 覆盖 AI 可自报字段 |
| 5 | [arXiv:2604.07833 Harnessing Embodied Agents: Runtime Governance for Policy-Constrained Execution](https://arxiv.org/abs/2604.07833) (2026-04, v4 2026-06) | "Governance is externalized into a dedicated runtime layer performing policy checking, capability admission, execution monitoring, rollback, and human override."；1000+ 随机试验拦截未授权动作 96.2%±2.7% | 治理层外置为纯 JVM `AiWriteGovernance`，不塞进 agent loop；human override = `estopArmed` |
| 6 | [具身智能安全：急停、限力与机器人安全状态机（二手综述，引 ISO 10218-1/2:2025、OSHA Robotics）](https://alishangtian.com/t/ai-safety/user-1d76758701) | "AI 负责的任务层不能覆盖或修改其限制"、"复位逻辑独立于启动逻辑"、"事件记录保存当时的传感器状态、控制指令、配置和状态转换原因" | `sessionReady`/`estopArmed` 由 Receiver 用真实状态覆盖；审计记录证据布尔摘要与判定原因 |
| 7 | [ROS 文档：elite_cs_series_sdk RTSI](https://docs.ros.org/en/ros2_packages/humble/api/elite_cs_series_sdk/doc/API/cn/RTSI.cn.html) | 控制器提供 `getSafetyStatusBits()`（保护停止 / 系统急停 / 机器人急停 / 违规 / 故障等独立位） | 状态门禁用**多个独立位**而非单一 `ok`；五项判据 PASS 是其中一位，不是总开关 |

> 资料边界：#6 是二手综述，只借判据不当事实认证；#7 是不同厂商机器人 SDK，只说明"安全状态位是独立的"这一工程惯例，
> 不照搬其参数。所有结论均未在 MicroDuck 真机验证，标 `UNVERIFIED_ON_BOARD`。

---

## 1. 为什么取代"每次人工点确认"

原方案要求每条写都由人 `confirm_write`。这在 OWASP LLM06 #6 意义上最稳，但有两个实际问题：

1. **效率**：调试时 AI 一条MOV/enable 就要人点一次，退化成截图-点确认循环，违背用户「AI 直接控制提效」的目标。
2. **可靠**：人工逐条点确认会训练出"无脑点同意"，实际安全性下降（与 #6 的 intent 相反）。

一手资料给出的更优结构（#1/#5）：**human-in-the-loop 在会话级出现一次**（人在场 + 急停可达 = arm_estop），
之后每条写由**独立客观证据**自动判定。人不需要逐条点，机器状态不满足时自动拒绝——
安全边界在下游，不在 AI 的"自觉"里。

---

## 2. 实施结构

### 2.1 写能力分级（`AiWriteGovernance.CATALOG`）

| 分级 | 方法（全部引用 `Method` 常量，无裸字符串） | 策略 |
| --- | --- | --- |
| `CONFIG` 配置写 | `net.connect`、`net.forget` | 六项客观证据齐备才放行；回读 `net.status` |
| `MOTION` 运动写 | `robot.do/move/init/enable/head/look/loadPolicy/rest` | 同上 + 五项判据 PASS 双保险；回读 `robot.health` / `robot.policies` |
| `SYSTEM` 凭据/OTA | `system.authenticate`、`update.apply/rollback/select/subscribe` | **恒拒**（OWASP minimize extensions）；不因任何证据放行 |

### 2.2 客观证据（`AiWriteGovernance.Evidence`）

| 字段 | 真实来源 | 谁填 |
| --- | --- | --- |
| `five_pass` | `md_verify_five.py --strict-frames` 的 `strict_verdict == PASS` | PC 侧独立判据 |
| `zero_recalibrated` | `md_rezero_fold.py` 本机重校报告（非样机 2281/2176/1372/1599 指纹） | PC 侧独立判据 |
| `feedback_fresh` | monitor 最近样本时间戳在窗口内 | PC 侧 |
| `board_reachable` | 指纹锚 + ARP 观测 | PC 侧 |
| `session_ready` | `SessionHolder.session.state == READY` | **Receiver 强制覆盖**，不采信 evidence |
| `estop_armed` | `arm_estop` 会话级开关 | **Receiver 内存覆盖**，AI 无法自授权 |
| `lease_id` / `lease_issued_ms` | 每会话生成，120 s 过期 | PC 侧 |

### 2.3 准入判定（`decide()` 纯函数）

顺序固定、可测：`NOT_IN_WRITE_CATALOG` → `TIER_SYSTEM_ALWAYS_DENIED`（恒拒）→
`EVIDENCE_MISSING` → `LEASE_MISSING` → `LEASE_EXPIRED_OR_INVALID` → `RATE_LIMITED` →
`PRECONDITION_UNMET:<缺项列表>` → `ALLOW` + 回读方法。

DENY 一律附 `next` 指引（MCP "actionable feedback"），如
「补齐客观证据 five_pass,zero_recalibrated：五项用 md_verify_five，零位用 md_rezero_fold，急停用 arm_estop（须人在场）」。

### 2.4 命令面

| 命令 | 作用 |
| --- | --- |
| `arm_estop` / `disarm_estop` | 唯一能切换 human override 的入口；无参、不驱动机器人；`disarm` 清空租约计数 |
| `write` | 带 `--method` / `--params-json` / `--evidence-json`；过治理层后发 RPC，**发完不等于生效** |

### 2.5 铁律落实

- `ALLOW` 只是**准入**，结果标 `WRITE_ALLOWED_UNVERIFIED_UNTIL_READBACK` + 回读方法；
  只有回读判据通过才算 verified。绝不把 `accepted:true` / `ok:true` 写成成功。
- 审计只记方法/分级/判定/证据布尔摘要（如 `111011`），**不记 params、不记凭据**。
- 审计日志固定 TAG `MicroDuckAiDebug`，单行 JSON，沿用现有 schema。

---

## 3. 当前实际状态（不粉饰）

| 项 | 状态 |
| --- | --- |
| 板子 `192.168.1.102` | 离线（ping / ARP / 22 / 8080 / 8443 全不通） |
| 五项判据 | FAIL / UNVERIFIED，F5 0.1500 rad |
| 本机重校零位 | 未做（板上仍是 kissqy 样机指纹） |
| `arm_estop` | 未 arm（默认 false） |
| ⇒ 所有写类命令 | **客观判定全拒**（不是策略没实现，是物理条件不满足） |
| `ship_verdict` | **NOT_SHIPPABLE** 不变 |

要让 AI 真正能写板子，顺序必须是：板子上线 → fold 0x0B 重校零位 → 五项判据 PASS →
人在场 arm_estop → PC 侧产出带租约的 evidence_json → `write`。其中任何一步缺失，治理层自动拒绝。

---

## 4. 验证证据（离线）

- `AiWriteGovernance.selftest()` **18/18**（正对照 2 + 负对照 14 + 元负对照 2）。
- core JVM `RESULT: 811 passed, 0 failed`（新增 21 条，含写目录/只读白名单不相交）。
- `check_ai_write_governance.py --selftest` **9/9**（含"缺 import 必红"负对照——门禁绿但 Gradle 编译红的真 bug），实跑 `WRITE_GOVERNANCE_LINK_OK`。
- `ai_debug_bridge.py --selftest` **29/29**，含证据字段跨链透传与负对照。
- 安卓统一门禁 `VERDICT = ALL_PASS`（离线门禁，非整机签收）。
- 静态守卫断言：Receiver 必须真调 `AiWriteGovernance.decide()` 且必须覆盖
  `sessionReady` / `estopArmed`；改坏任一闸门必红（负对照实测）。

---

## 5. 待用户拍板 / 未做

- **真机写类全链路未验证**：需板子在线 + 上述顺序走完，标 `UNVERIFIED_ON_BOARD`。
- **是否把 `SYSTEM` 恒拒改为"可申请"**：当前按 OWASP minimize extensions 恒拒；
  若将来要 AI 做 OTA，应另建通道 + 物理 deadman，不复用 debug 广播。
- **是否允许 `arm_estop` 由 AI 触发**：当前设计明确不允许（AI 不能给自己 human override）。
