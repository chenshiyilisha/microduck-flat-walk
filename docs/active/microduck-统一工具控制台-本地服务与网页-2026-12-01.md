# MicroDuck 工具台：本地服务 + 侧栏分区网页

日期：2026-12-01
触发：用户「写了这么多脚本，是不是可以整合成一个工具」→ 范围「项目里所有经过验证的脚本」→ 形态「本地服务 + 网页」→ 「从 0 开始的所有都整合，全堆一个界面不合适，界面重新设计」→ 最终收窄「**只需要工具**」。
状态：**实现完成、离线全量回归 PASS**。真机项全部 `UNVERIFIED`，`ship_verdict=NOT_SHIPPABLE` 不变。

---

## 0. 一句话

把项目里 28 个已验证工具收进一个本地网页：**左侧栏按工具组分区**（全部工具/真机状态监测/待办状态机/真回包录制/舵机 ID 设置/舵机诊断/ToF/站立迈步/软件仓门禁/App 门禁/判据可视化），不再堆在一页。服务只做转发，判据复用现有脚本不重写；口令不进页面/argv/日志/磁盘。**工具执行时经 WebSocket（纯标准库实现）逐行实时推送输出**，不支持时自动回退 HTTP。

---

## 1. 文件与启动

归档目录：`.workbuddy/scripts/md-console/`

| 文件 | 作用 |
|---|---|
| `tool_registry.json` | **单一权威**工具注册表：28 个工具的 id/层级/命令模板/是否可执行 |
| `md_console_server.py` | 本地服务（标准库 `http.server`，仅 127.0.0.1）：工具转发 + 只读内容 API + `/ws/run` 实时流 |
| `index.html` | 侧栏分区工具台（分组导航 + 实时日志 + 迟滞回线 SVG） |
| `unverified_state.json` | U01–U12 三态机状态（源仍是 md；done 绑证据 sha256 指纹） |

启动：

```bash
PY="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
S="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/md-console"

"$PY" "$S/md_console_server.py" --selftest    # 自检（注入 + 路径穿越 + 元负对照）
"$PY" "$S/md_console_server.py"               # 起服务，默认 8765
# 浏览器打开 http://127.0.0.1:8765/
```

---

## 2. 侧栏分区（11 项）

| 分区 | 内容 |
|---|---|
| 全部工具 | 9 个工具组的概览卡，点「进入分区」跳转 |
| 真机状态监测 | `monitor_selftest`、`monitor_judge`（可运行，判据含**读数新鲜度**：meta/mtime 墙钟，默认 10 s）；`monitor_health`、`monitor_machine`、`monitor_capture`（需口令/板在线，**仅展示命令**） |
| 待办状态机 | `checklist_selftest`、`checklist_list`、`checklist_check`（三态 + 证据指纹，证据变自动回退 todo；不翻 ship_verdict） |
| 真回包录制 | `record_selftest`、`record_replay`（离线回放真回包）；`record_live`（需口令/板在线，仅展示命令） |
| 舵机 ID 设置 | `servo_ident_selftest`、`servo_joint_selftest`（可运行，不碰硬件）；`servo_setid`、`servo_setid_verify`（EEPROM 写/回读，**仅展示命令**） |
| 舵机方向性阻力诊断 | `diag_selftest`、`diag_judge`（可运行）；`diag_sweep`（仅展示） |
| ToF 焊后验证 | `tof_selftest`（可运行）；`tof_verify`（仅展示） |
| 站立与迈步 | `stand_selftest`（可运行）；`stand_preflight`（仅展示） |
| 软件仓门禁 | `gate_list`、`gate_selftest`（转发现成 `run_all_gates.py`，动态发现 53 个） |
| App 门禁 | `app_selftest`、`app_ble`、`app_ota`、`app_ui` |
| 判据可视化 | 粘贴判据 JSON，显示 H/S/R + 迟滞回线 SVG |

**D 层（需 SSH 口令的真机操作）一律 `exec=false`**：网页只显示命令供复制，服务端拒绝执行，页面不提供口令输入框。硬边界，不是 UI 提示。

---

## 3. 安全设计（五条，都有测试）

1. **白名单执行**：命令模板只来自注册表 `exec=true`，未知 id 返回 404，D 层返回 403。
2. **无 shell 注入**：`subprocess.run(cmd, shell=False)` 用 argv 数组；`{args}` 走字符白名单 + `BANNED` 元字符双防线。
3. **路径安全**：`safe_path()` 拒绝绝对路径、`..`、空字节、越界；文档只读 `docs/*.md`，资料只读白名单扩展名。（内容 API 本版未接入界面，仅作为只读能力保留。）
4. **元负对照**：服务端自检把两道防线**同时**放宽后注入必须被接受——证明注入拒绝断言不是假绿。
5. **口令隔离**：口令只在本地终端 stdin；服务端日志只记方法+路径，不记请求体。
6. **WebSocket 边界**：`/ws/run` 与 `/api/run` 共用 `resolve_tool()` 白名单校验，D 层同样拒绝；Origin 只接受 `127.0.0.1`/`localhost`（跨域 403）；客户端帧必须掩码（RFC6455，未掩码拒绝——负对照抓出过真 bug）；帧上限 1 MiB。

---

## 3.5 实时输出（WebSocket，纯标准库）

- 端点：`ws://127.0.0.1:8765/ws/run?id=<tool>&args=<...>`
- 帧序列：`start`（含 command）→ 若干 `line`（stream=stdout/stderr）→ `done`（verdict/rc/完整输出）→ 关闭帧。
- 前端 `runTool()` 优先走 WS 逐行显示；WS 不可用自动回退原 HTTP `/api/run`（零依赖，浏览器原生 WebSocket）。
- 未引入任何第三方框架；原 HTTP 接口完全兼容（已回归 5 工具全 PASS）。
- 实测：101 握手、13 行实时流、done PASS；跨域 Origin→403、D 层→400。

---

## 4. 回归证据（本次实跑）

| 检查 | 结果 |
|---|---|
| 服务端自检 `SERVER_SELFTEST` | PASS：28 工具、id 唯一、注入拒绝、路径穿越拒绝、元负对照、WS 已知向量/Origin/掩码负对照成立 |
| HTTP `/api/tools` | 9 组 28 工具，D 层命令可展示 |
| `checklist_selftest` / `checklist_list` / `checklist_check` | PASS rc=0（11/11；todo=12；STABLE） |
| `record_selftest` | PASS rc=0（5/5；篡改 meta→UNVERIFIED、口令 canary 不落产物） |
| `md_monitor_judge.py --selftest` | 11/11（新增陈旧快照/未来时钟/无时间源→UNVERIFIED、mtime 兜底→PASS） |
| WS 端到端 | 101 握手 + 13 行实时流 + done PASS；跨域 403、D 层 400 |
| 空参数负对照 | `{args}` 传空不再产生空串参数（argparse rc=2 已修，含服务端自检断言） |
| HTTP `monitor_selftest` | PASS rc=0（判据 7/7 + mock 闭环 + 负对照 + 守卫） |
| HTTP 三条真机探针 | 均 403 EXEC_FORBIDDEN（需口令/板在线，仅展示命令） |
| `monitor_judge` CLI | mock PASS / 缺 health→UNVERIFIED（rc=1 不假绿） |
| HTTP `servo_ident_selftest` / `servo_joint_selftest` | PASS rc=0（两条 `selftest: ALL PASSED`） |
| HTTP `servo_setid` 执行 | 403 EXEC_FORBIDDEN（写 EEPROM，仅展示命令） |
| D 层 `/api/run diag_sweep` | HTTP 403 ✓ |
| 注入 `/api/run diag_judge args="a; echo PWNED"` | `BAD_ARGS` ✓ |
| 未知 id | `UNKNOWN_TOOL` ✓ |
| `diag_selftest` / `tof_selftest` / `stand_selftest` | PASS rc=0 |
| `app_ble` / `app_ota` / `app_ui` / `gate_list` | PASS rc=0 |
| 内容 API 冒烟（`/api/overview` `/api/docs` `/api/search` `/api/assets`） | 只读链 PASS，4 条路径穿越全 400（本版界面未接入） |

🔴 **历史抓到并修掉的真 bug**：①`ROOT` 原算成 `.workbuddy` 而非项目根，导致 `{APP}`/`{SW}` 路径多一层、`app_ble` rc=2；②首版元负对照只放宽一道防线导致假红。均已修。

---

## 5. 迟滞回线可视化

粘贴 `md_dir_drag_judge.py` 输出 JSON：`H/S/R` + 干预 ratio 显示；SVG 用 `peak_cur` 对累计位移画点（红=抬头、蓝=低头）。无 `peak_cur/moved` 的纯判据 JSON 只显示指标，不假造图形。

---

## 6. 一手依据 / 约定 / 边界

- 范围界定：日志 `.workbuddy/memory/*.md` 中带 PASS 记录的工具；软件仓门禁以 `run_all_gates.py` 动态发现为准（53 个，不自造子集）。
- 判据来源：`microduck-舵机31方向性阻力测量方案-2026-12-01.md`（XQ-POWER 线束诊断、双向稳态扫描、一次一变量 + 负对照）。
- 铁律：`UNVERIFIED != PASS`、`COLLECTED != PASS`、`ship_verdict=NOT_SHIPPABLE`；离线自测全绿 ≠ 真机通过。
- 服务只监听 127.0.0.1，不对外；不要改成 `0.0.0.0`。
- 不接入训练/部署/改配置/刷固件脚本——它们会改状态。
- 未改任何硬件、线上状态、EEPROM；未 git add。板子离线、电池 6.85 V/15%。
