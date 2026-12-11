# MicroDuck 固化形态升级：只读审计 CLI 与操作 Skill（2026-12-05）

## 结论

把 13 份已固化的离线判定器收进一个**白名单只读 CLI**：`.workbuddy/scripts/microduck-audit-cli/md_audit_cli.py`。
配套落地用户级 Skill：`~/.workbuddy/skills/microduck-audit-cli/`（按 Agent Skills 规范，`quick_validate.py` 验证 `Skill is valid!`）。
MCP 继续 deferred：不新增 server，不暴露任何写类 intent；`mcp.json` 未改。
统一门禁新增 §4.40，`1121 → 1239` 判据，真跑 `ALL_SELFTESTS_PASS`，rc=0。同步落地极小 AI 控制快照（428 chars / ~107 tokens），把固化目标对齐到「全自动规划 + 省 token」，物理执行仍不自动放行。快照明确标注离线来源与落盘日期，`next` 随门控推导，避免 AI 拿旧证据当实时 ground truth。物理门未动，`ship_verdict=NOT_SHIPPABLE` 不变。

## 规范依据（查证日期 2026-12-05）

- Python `subprocess` 官方文档：参数优先用序列；`shell=True` 需应用自行转义，库默认不隐式调用 shell。CLI 全部用参数列表调用子进程，不拼接 shell 字符串。
  https://docs.python.org/3/library/subprocess.html#security-considerations
- Agent Skills 官方规范：Skill 目录至少含 `SKILL.md`；frontmatter 必需 `name`/`description`，可含 `references/`；正文建议渐进披露。
  https://agentskills.io/specification
- MCP spec 2025-06-18（本地逐字锚 `.workbuddy/evidence/mcp-spec-tools-raw.html`）：tools 是 model-controlled，annotations MUST 视为不可信，需 human in the loop。结合 B22 `robot.enable {toggle:true}` 反例，写类 intent 不暴露 MCP。

## CLI 能力

| 命令 | 作用 |
|---|---|
| `--list` | 列出 14 项白名单审计名、期望 verdict、证据路径 |
| `--selftest` | 12 项契约自检（含 3 类负对照与 PS5 路径守卫） |
| `--verify-evidence --out …` | 校验全部已落盘证据并写 `audit-cli-contract.json` |
| `--ai-context [--out …]` | 输出极小 plan-only AI 控制快照（allow/blocked/blockers/next），不连板 |
| `--run <name>` | 先跑该判定器 selftest，再真跑离线判定；检查 rc 与 verdict token |
| `--run-all` | 逐项真跑白名单判定 |
| `--gate` | 真跑 `selftest_all.sh` |

安全边界：不连板、不发 intent、不写寄存器、不启 torque；未知审计名白名单拒绝；输出路径必须在 `.workbuddy/evidence/` 下且为 `.json`；禁止 `--write/--apply/robot.enable/set_torque/toggle":true/md_board_runner/paramiko/sudo -s` 等 token 与 shell 元字符。

## 对齐「全自动 AI 控制 + 省 token」

用户明确固化的目的：做成全自动 AI 控制并节省 token。实现选择是**全自动规划面 / 手动物理执行面**：

- `--ai-context` 读取已落盘 `ai-intent-surface.json`，复用既有 `md_ai_control_gateway.py` 的 `gate_from_surface()` / `evaluate()`，不复制规则、不连板。
- 输出只保留 `mode / gate_ok / blockers / allow / blocked / next / asof / ground / ship`；当前板况快照 428 chars、约 107 tokens。
- `asof` 取自证据文件 mtime（当前 `2026-12-05`），`ground=offline_evidence` 明确不是执行时的环境 ground truth。依据 Anthropic《Building effective agents》（2024-12-19）原文：agent 每步必须获得 "ground truth" from the environment，并在 blocker 处暂停等人反馈。CLI 自身不连板，所以时效来自落盘时间而非实时探测；板当前 SSH 探测超时（`rc=10035`），旧快照更不能冒充实时。
- `next` 由 blockers 推导而非硬编码：总线不 fresh 时首步为 `wait bus fresh before any calibration`；门开时改为 `re-probe live board before any intent`。避免门控变化后仍引导 AI 去做无关动作。
- 门开负对照仍输出 `PLAN_ONLY_NO_BOARD_WRITE`，且不出现 `robot.enable` / `set_torque` / `toggle:true`；避免模型把「门开」误当执行授权。
- MCP 先只考虑暴露此类只读/规划工具；写类 intent 继续 deferred（tools model-controlled + annotations 不可信 + 需 human in the loop，叠加 B22 toggle 升级反例）。
- 「全自动」当前覆盖审计、裁决、上下文压缩；物理执行需独立安全层 + 硬件 E-Stop + 0x0B 重校 + HOME + 五项闭环后另行拍板。

## 真跑结果

- CLI selftest：`SELFTEST 20/20 ALL_PASS`
- 证据校验：`VERDICT AUDIT_CLI_CONTRACT_OK PASS 104 FAIL 0`（B34 当时 98）
  - 20 项 CLI 契约（含 8 项 AI 上下文守卫）+ 13 审计 × 6 项（存在 / JSON 可解析 / verdict / n_fail / n_pass / checks 无 FAIL）
- AI 控制快照：`--ai-context` → `VERDICT AI_CONTEXT_PLAN_ONLY chars=428 tokens_est=107`，证据 `ai-context-plan-only.json`
- 单审计真跑：`--run mcp-exposure` → selftest 5/5、`VERDICT MCP_EXPOSURE_DEFERRED_OK PASS 8 FAIL 0`
- 未知审计名：白名单拒绝，rc=2（CLI 层不再抛裸 traceback）
- 从仓库外 CWD 真跑 `--ai-context`：rc=0（延续路径稳健性验证）
- Skill 复验：`Skill is valid!`；CLI `py_compile` OK
- 全量门禁：`ALL_SELFTESTS_PASS (10 解析 + 29 判据 + 15 接线 + 静态守卫 + 1277 工具判据 + 回填清单 12 文件)`，`GATE_RC=0`（B34 当时 1239）

## 真门禁暴露并修掉的问题

首次从仓库外 CWD 真跑全量门禁，§4.32 的 `md_ps5_remote_judge.py` 因默认证据路径写成 `../../evidence/ps5-remote-plan.json` 而 `FileNotFoundError`。这不是 CLI 新引入的问题，而是既有相对 CWD 脆弱点，被本次「从任意目录调用统一入口」暴露。

修复：
- `HERE`/`EVID` 相对脚本自身定位；三个默认参数改为 `os.path.join(EVID, …)`。
- CLI 契约新增第 12 项 `ps5_judge_defaults_script_relative`，禁止 CWD 相对默认值回潮。
- 修复后全量门禁从仓库外 CWD 真跑 rc=0。

## 固化物清单

- 工具脚本：`.workbuddy/scripts/microduck-audit-cli/md_audit_cli.py`
- 证据：`.workbuddy/evidence/audit-cli-contract.json`（含 14 项证据 sha256、逐项 checks）、`.workbuddy/evidence/ai-context-plan-only.json`、`.workbuddy/evidence/agent-context-safety-audit.json`
- Skill：`C:/Users/hejih/.workbuddy/skills/microduck-audit-cli/SKILL.md` + `references/commands.md`；`opensource-contrast-audit/references/pitfalls.md` §11/§12
- 门禁：`.workbuddy/scripts/microduck-stand-walk/selftest_all.sh` §4.40（+124）+ §4.41（+32），合计 1277
- 既有工具订正：`md_ps5_remote_judge.py` 默认路径脚本相对化

## 边界

CLI 全绿只说明**离线证据与判定器一致**，不等于板况健康或可发写意图。板仍总线全掉线、padd FAILED、零位样机指纹、homed/torque/policy 全 false；0x0B 重校 + HOME + 五项需人摆姿。`ship_verdict=NOT_SHIPPABLE` 不因本轮改变。

## 12-06 追加：Agent 上下文/工具护栏多源开源对照（B35）

按 `opensource-contrast-audit` Skill 7 步流程做，四个一手源逐字落盘到 `.workbuddy/evidence/agent-context-sources/`（HTML 原文 + 提取纯文本 + URL/查证日期/sha256）：

| 源 | 查证日期 | 逐字锚（节选） | 分层 |
|---|---|---|---|
| Anthropic《Effective context engineering for AI agents》2025-09-29 | 2026-12-06 | `finding the smallest possible set of high-signal tokens`；`returning information that is token efficient`；`timestamps all provide important signals`；`just in time` | SAME / ENHANCEMENT |
| LangGraph Interrupts | 2026-12-06 | `pause before a critical action and ask for approval`；`waits indefinitely until you resume execution`；`Command(resume=...)` | SAME / DIFFERENT |
| MCP spec 2025-06-18 server tools | 2025-06-18 | `designed to be model-controlled`；`MUST consider tool annotations to be untrusted`；`SHOULD always be a human in the loop` | SAME |
| OpenAI Agents SDK Guardrails | 2026-12-06 | 落盘为 JS 骨架，无实质判据句 ⇒ **UNVERIFIED**，不判缺失 | ENHANCEMENT |

分层结论：SAME 8（最小高信号 token + token 预算、token-efficient 工具输出、时间戳信号 + `asof`、关键动作前人在环 + plan-only、model-controlled + 写意图禁令、annotations 不可信 + 强制契约检查、human in the loop + human pose、有限 attention budget）；DIFFERENT 2（LangGraph checkpointer + `Command(resume=...)` 持久恢复是框架设计，不是我们缺安全门；just-in-time 引用范式）；ENHANCEMENT 2（快照尚未暴露 evidence ref，可按需拉取；OpenAI 页 UNVERIFIED）；OUR_STRENGTH 3（写意图 token 禁令比信任 annotations 更强、动态 next 带负对照、门开仍 dry-run）；BOARD 3（门控离线证据、离线来源标注、Absent live 字段 ≠ 板可达性）。

判定器 `md_agent_context_safety_judge.py`：22 真判据 + selftest 10/10（9 个负对照真变红），真证据 `AGENT_CONTEXT_SAFETY_AUDIT_OK PASS 22 FAIL 0`。CLI 白名单 13→14，证据校验 `AUDIT_CLI_CONTRACT_OK PASS 104 FAIL 0`。门禁 §4.40 +124 / §4.41 +32，**1239 → 1277** rc=0。

**真证据暴露的两个假绿**（已回写 Skill pitfalls §11/§12）：① Windows `read_text` 把 CRLF 归一为 LF，4 个源 sha 全假红 ⇒ 改按 `read_bytes()` 算；② MCP 两锚真源跨行（`MUST consider\ntool annotations`），selftest 写单行自匹配 ⇒ 锚常量带 `\n`，构造逐字照抄。再次证明「selftest 全绿」不等于真证据通过。

---

## 栈工视角对照：AI 快照 v3「过期不隐藏」（12-06，用户「多查查资料，从不同角度…该写板的写板」）

以「栈工」专家的 Stack-chan/xiaozhi 桥接一手沉淀对照 MicroDuck 控制面。**先 Grep 自己源码定缺口，不把已有当缺失**：

| 栈工经验（逐字落盘） | 我们现状 | 分层 |
|---|---|---|
| 判活阈值 ≥2×真实间隔（坑四 4.1） | `md_system_health_judge.py`/`md_bus_stability_probe_board.py` 已用 `consecutive_missing` 区分偶发抖动与持续退化，10s 新鲜度绑一手 Studio README | SAME，不重复造 |
| 工具返回值不用反问句、要下指令（坑七 7.2） | `--ai-context` 的 `next` 本就是命令式短句 | SAME，不重复造 |
| 一手源码优先、二手转述会把根因判成"无法定论"（坑七） | 源码代铁律 `control48-source-20261202`、判据锚只认逐字落盘文件 | SAME |
| **过期不隐藏：静默返回旧数据比查不到更糟**（速查卡三条硬设计） | **真缺口**：快照只有 `asof` 日期，无年龄，AI 会把上周离线快照当实时事实 | **ENHANCEMENT → 本轮落地** |
| Anthropic `timestamps all provide important signals` / `bypassing the issues of stale indexing` | 上面同向佐证 | SAME |

**落地**：`build_ai_context` v2→v3，新增 `age_days`（今天−证据 mtime）与 `freshness`（FRESH=<2 天 / STALE=≥2 天 / UNKNOWN）。STALE 时 `next` 首步强制插 `re-probe live board: snapshot is N days old`，不让 AI 拿旧快照直接行动。用可注入 `today` 参数做 STALE/FRESH 双向负对照，不依赖真实系统日期。快照 428→461 chars / 107→116 tokens（+9 token 换掉"拿旧快照当实时 ground truth"风险）。

**判定器**：`md_stale_context_judge.py`，four 栈工一手锚逐字落盘于 `.workbuddy/evidence/bridge-experience-sources/`（stale_no_hide/liveness_threshold/no_question/evidence_first，含来源+日期+sha256）+ Anthropic 落盘 txt。selftest 8/8（7 个负对照真变红），真证据 `STALE_CONTEXT_JUDGE_OK PASS 15 FAIL 0`。CLI 白名单 15→16，证据校验 `PASS 119 FAIL 0`。门禁 §4.40 改 +142、新增 §4.43 +23，全量 **1303→1338** `ALL_SELFTESTS_PASS` rc=0。仓库外 CWD 真跑 CLI/判定器 rc=0；两个 Skill `Skill is valid!`。

**本轮未写板（如实标注）**：TCP22 OPEN 但 sshd accept 后不发 banner（`banner=b''` 两次）、paramiko 读 banner 时 `WinError 10054` 连接重置 ⇒ sshd 层瞬时抖动，无法可靠连板，不在循环里死磕。journald vacuum 经官方 journald.conf(5) 核实默认 `SystemMaxUse=10%`（封顶 4G）/`SystemKeepFree=15%`，55G 盘上限约 5.5G，已有安全边界，属"设计使然"非缺失，不写板。物理门全关不变，`ship_verdict=NOT_SHIPPABLE`。

**方法论回写** Skill pitfalls §13（对照先 Grep 自己源码，别把已有当缺失）/§14（时效告警必须可注入 today）。
