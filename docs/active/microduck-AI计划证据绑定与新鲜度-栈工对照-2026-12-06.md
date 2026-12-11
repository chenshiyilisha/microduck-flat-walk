# MicroDuck AI 计划：证据绑定与新鲜度（栈工对照，2026-12-06）

## 1 请求与板况

用户：「继续深入研究，完善和优化，该写板的写板」。

12:36 用钉死 hostkey、口令只从本地凭据读的 runner 再探板：`192.168.50.216:22` TCP OPEN，但 paramiko 仍 `Error reading SSH protocol banner[WinError 10054]`。这是本日第三次同错（12:14、12:36 及上一轮），判 sshd 层未恢复，**本轮仍未写板**。未碰 `0x0B`/HOME/torque/寄存器/写 intent；`ship_verdict=NOT_SHIPPABLE`。

## 2 先查自己：真缺口是什么

Grep `md_ai_control_gateway.py` 与其落盘 `ai-control-plan.json`：输出只有 `gate/mode/plan/verdict/n_*`，**没有 `asof`，也没有证据指纹**。后果：

- AI 快照 `--ai-context` 已在 v3 带 `age_days/freshness`，STALE 会强制 re-probe；
- 但**网关生成的计划本身**没有时效与来源绑定，旧计划事后重放时无法判断是否仍对应当前门控快照；
- 这与"过期不隐藏"只对上下文生效、不对计划生效不对等，是全自动 AI 控制链的真缺口。

SAME 项（不重复造）：`consecutive_missing`/`stale_blocks` 判活阈值、AI 快照 v3 的 `age_days/freshness`、动态指令式 `next`。

## 3 一手依据与诚实边界

- 栈工一手落盘 `bridge-experience-sources/stale_no_hide.txt`：「静默返回旧数据比查不到更糟」（sha 锚 `a50dafc4c500`）。
- Anthropic 一手落盘 `agent-context-sources/anthropic.txt`：「timestamps all provide important signals」。
- 设计信号：ROS 2 QoS 的 volatile durability（防服务重连拿到陈旧请求）与 MCP 2025-06-18「validate tool results before passing to LLM」。本沙箱直连这两处规范原文失败（前一轮已记 curl/urllib 错误），**未生成逐字锚、未把 WebFetch 摘要当原文**；判据只验本地行为。

## 4 落地

`microduck-rpc-capability/md_ai_control_gateway.py` 新增：
- `surface_fingerprint(surface)`：规范化 JSON（`sort_keys`, 无空格）后 sha256，生成 64-hex `surface_sha256`；
- `surface_asof(path)`：证据文件 UTC 落盘日期，缺失返回 `unknown`，绝不把缺失当今天；
- `surface_freshness(asof, today=None)`：生成时 FRESH(<2天)/STALE(≥2天)/UNKNOWN；
- 计划输出新增 `plan_ground=offline_evidence` 及上述三字段。

新判定器 `microduck-stand-walk/md_plan_freshness_judge.py`：
- 验 `surface_sha256` 与当前 `ai-intent-surface.json` 规范指纹逐字一致；
- 验 `surface_asof` 与当前证据 mtime 日期一致；
- `plan_status()` 只在 `FRESH + 绑定一致 + dry-run` 时给 `safe_to_replay=true`，STALE 必红；
- **写 intent token 只检查 `verdict=PLAN_ONLY` 的行**：BLOCKED 行里出现 `robot.enable` 是门控解释，不是授权（避免假红）；
- `--today` 可注入；`--today-from-plan` 供统一门禁固定结构判据，避免门禁随日期漂移；CLI 真跑仍用真实今天，超过 2 天会要求重新探测并重生计划。

## 5 验证

| 项目 | 结果 |
|---|---|
| 判定器自检 | `{"checks":8,"passed":8,"failed":0}`（7 负对照：改栈工锚、改证据 sha、改计划 sha/asof、注入 STALE、板标记翻转、plan_ground 改 live） |
| 真证据 | `VERDICT PLAN_FRESHNESS_OK PASS 15 FAIL 0` |
| CLI 白名单 | 16→17；`--run plan-freshness` rc=0 |
| 证据校验 | `AUDIT_CLI_CONTRACT_OK PASS 132 FAIL 0` |
| 既有回归 | `md_ai_control_judge.py` 仍 17 判据全过 |
| 统一门禁 | `GATE_RC=0`，`ALL_SELFTESTS_PASS (10 解析 + 29 判据 + 15 接线 + 静态守卫 + 1381 工具判据 + 回填清单 12 文件)` |

分层：AUDIT2 / SAME3 / OUR_STRENGTH2 / ENHANCEMENT1 / BOARD2 / PLAN5 = 15。

## 6 同步与边界

- 已同步：`selftest_all.sh` §4.40（+162）与 §4.44（+23）、`md_audit_cli.py` 白名单、Skill `microduck-audit-cli` 文档、`MEMORY.md` §4、当日日志、backlog §2.27。
- 证据：`.workbuddy/evidence/plan-freshness-audit.json`、重生的 `rpc-capability-20261204/ai-control-plan.json`。
- 边界不变：仍是 `DRY_RUN_NO_BOARD_WRITE` / `PLAN_ONLY_NO_BOARD_WRITE`；未加 MCP server、未改 `mcp.json`；物理门全关，`ship_verdict=NOT_SHIPPABLE`。
- 待人工：sshd banner 抖动需现场检查；0x0B 重校+HOME+五项、黑匣子适配 radxa、ToF 带盖/摆码/0x6B IMU、家庭防火墙 A、硬件 E-Stop 均未闭环。
