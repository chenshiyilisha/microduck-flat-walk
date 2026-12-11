# MicroDuck 审计 CLI：子进程真超时 + 调用审计（栈工对照，2026-12-06）

## 1 本轮请求与边界

用户：「多查查资料，继续深入研究，完善和优化，该写板的写板」。

- 板侧只做只读复探，**未写板**：TCP `192.168.50.216:22` OPEN，但 socket banner 空；用既有钉死 hostkey、口令只从本地凭据文件读的 runner 复探，paramiko 仍 `Error reading SSH protocol banner[WinError 10054]`。与 12-06 晚观察一致，判为 sshd 层握手抖动，不死磕、不半途写坏。
- 物理门不变：`policy/torque/homed=false`、`home_start_guard.ready=false`；未碰 `0x0B`、HOME、寄存器、写 intent；`ship_verdict=NOT_SHIPPABLE`。

## 2 一手资料与"先查自己"结论

按 `opensource-contrast-audit` Skill 顺序执行：

1. 先 Grep 自己源码：`consecutive_missing`/`stale_blocks`/`age_days`/`freshness`/`next` 均已覆盖"判活阈值≥2×间隔""过期不隐藏""指令式 next"，归 SAME，不重复造。
2. 查一手规范：
   - **MCP 2025-06-18 Tools, Security Considerations**：客户端 SHOULD `implement timeouts for tool calls` 与 `log tool usage for audit purposes`；同时把工具定义为 model-controlled、annotations 不可信、敏感操作须人在环。URL：<https://modelcontextprotocol.io/specification/2025-06-18/server/tools>（查证 2026-12-06）。
   - ROS 2 QoS 官方页（jazzy/rolling）：sensor data 用 best effort + 小队列、`deadline/liveliness` 事件显式报"连接存在但消息迟到/不发"、服务用 volatile durability 防陈旧请求。与我们既有 `consecutive_missing`/AI 快照 v3 同构，属 SAME/ENHANCEMENT，不新增重复机制。
   - systemd journald 官方页再次核对 `Storage=auto/persistent`、`journalctl --flush` 幂等、`mkdir -p /var/log/journal && systemd-tmpfiles --create --prefix /var/log/journal`，确认上一轮 journald 写板做法正确，无需再动板。
3. **原文落盘诚实标注**：本沙箱直连 `raw.githubusercontent.com/modelcontextprotocol/.../tools.mdx` 与 `modelcontextprotocol.io` 均失败（curl schannel 56 / urllib RemoteDisconnected / 502）。因此未生成"逐字原文锚"文件；规范句子仅作为设计信号来自可信页面读取，**判定器只验本地行为，不把摘要冒充逐字引用**。这是刻意的 UNVERIFIED 边界，不是证据缺口掩盖。

## 3 落地改动

文件：`.workbuddy/scripts/microduck-audit-cli/md_audit_cli.py`

- 新增 `timeout_seconds(raw)`：None→默认 180s；`0`/负数/非数字/±inf/NaN 全部 `ValueError`（CLI rc=2）。
- 新增 `run_subprocess(argv, timeout)`：所有审计子进程统一经此入口，参数列表调用、不拼 shell 字符串；真传 `timeout=`，超时 rc 固定 **4**，不与被判定脚本 rc 混用；输出 `out/err/timed_out/seconds`。
- 新增 `make_audit_record` / `write_audit_record` / `audit_log_path`：调用审计只写 `.workbuddy/evidence/audit-cli-invocations.jsonl`，每行仅 `ts/name/phase/rc/timed_out/seconds/verdict`；**不记 argv、口令、板地址、paramiko**。
- `run_audit(name, timeout=None, log_path=None)` 与 `run_all(...)` 全量改走超时+审计助手；CLI 新增 `--timeout` / `--audit-log` 选项。

## 4 验证（真跑，不是只看 selftest）

| 项目 | 结果 |
|---|---|
| CLI 自检 | `SELFTEST 30/30 ALL_PASS`（原 23，新增 7 项超时/审计守卫） |
| 证据校验 | `VERDICT AUDIT_CLI_CONTRACT_OK PASS 126 FAIL 0`（原 119） |
| 正常真跑 | `--run stale-context --timeout 30`：rc=0，日志两条 `timed_out=false` |
| 超时负对照 | `--timeout 0.001`：rc=4，输出 `AUDIT_TIMEOUT name=stale-context phase=selftest`，日志 `timed_out=true` |
| 非法配置负对照 | `--timeout 0`：rc=2，`AUDIT_NOT_ALLOWED timeout_must_be_positive_finite: '0'` |
| 统一门禁 | `GATE_RC=0`，`ALL_SELFTESTS_PASS (10 解析 + 29 判据 + 15 接线 + 静态守卫 + 1352 工具判据 + 回填清单 12 文件)` |

新增 7 项自检守卫：`timeout_default_positive`、`timeout_rejects_invalid`（5 种非法值）、`subprocess_timeout_enforced`（快命令通过 + 慢命令真超时 rc=4）、`audit_log_path_scoped`、`audit_log_rejects_outside`、`audit_record_minimal`（无凭据字段）、`run_audit_wires_timeout`（源码级确认不再直接 `subprocess.run`）。§4.40 计数 142→156，全量 1338→**1352**。

## 5 同步

- Skill `microduck-audit-cli`：`SKILL.md` 增超时/审计说明与 rc=4，`references/commands.md` 增命令示例、计数与 1352 总判据。
- 记忆：`.workbuddy/memory/2026-12-06.md` 追加本轮；`MEMORY.md` §4 更新为 1352 判据并记 MCP 对齐。
- 证据：`.workbuddy/evidence/audit-cli-invocations.jsonl`（含 1 条超时负对照记录）、`audit-cli-contract.json`（126 PASS）。

## 6 边界与后续

- 本轮**没有**新增 MCP server，也没改 `mcp.json`；写类 intent 仍不暴露。
- 超时/审计属于自动化"不会挂死、留痕可查"的护栏，不等于物理执行授权。
- 仍需人拍板：0x0B 重校+HOME+五项（需人摆 fold 姿）、黑匣子服务适配 radxa、ToF 带盖/摆码解码/0x6B IMU、家庭防火墙 A、硬件 E-Stop/独立故障域。sshd banner 抖动待板侧自行恢复或人工现场检查。
