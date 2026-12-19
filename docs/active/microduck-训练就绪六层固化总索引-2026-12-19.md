# MicroDuck 2026-12-19 训练就绪六层固化总索引（省 token 入口）

> 生成：2026-12-19 13:xx（栈工）。用途：把本轮散在训练计划、happy-hop 深挖、`tools/training_ready/` 脚本集、P6a–P6d 安装器中的结论按**既有六层规范**归位，给 AI 一张表直达，不再翻 427 份 docs 或 96KB SKILL.md。
> 铁律沿用：`UNVERIFIED≠PASS` / `accepted≠物理动作` / `ship_verdict=NOT_SHIPPABLE`。本轮全程**零训练启停、零写板、零 intent/torque**；所有验证均为只读或 dry-run。

## 0. 一句话结论

既有六层体系（`microduck-toolbox` skill / `tool-registry.json` 台账 / `md_toolbox.py` CLI / `mcp_server.py` 只读 MCP / `docs/active` 知识库）**覆盖到 12-18，本轮 12-19 的训练计划与训练就绪脚本完全未入体系**。已按 12-17 先例（见 `.workbuddy/evidence/consolidation-20261217/reference-tools-index-verdict.json`）做增量固化：台账新增 `training_ready_tools`(14)，CLI/MCP 默认可查并打标，门禁 tools 仍 148、criteria 4456 不变。AI 省 token 核心：`md_toolbox.py --find "<词>" --json` → `--describe <id> --brief`，见 §4。

## 1. 本轮工作项 → 六层落点总表（AI 总入口）

| # | 工作项 | 脚本/产物 | 台账 id | CLI 检索词 | SSOT / 证据 | 状态/边界 |
|---|---|---|---|---|---|---|
| 1 | 不计时间成本的训练计划 P0–P6d | — | `training-plan-20261219` | 训练计划 / 不计时间成本 / 哪些能训没训 | `microduck-训练计划-不计时间成本-2026-12-19.md` | P0 在跑；P4/P5/P6 已列；`ship_verdict=NOT_SHIPPABLE` |
| 2 | Happy Hop HF 模型仓深挖 | `evidence/happy-hop-20261219/{policy.onnx,manifest.json,README.md}` | `happy-hop-evidence` | happy-hop证据 / 35mm矛盾 / 20ms延迟 | revision `c0447da6…`；ONNX sha `abd6db1b…` | 强先例≠独立量化真机 35mm；manifest 仍 `sim-only-hardware-candidate` |
| 3 | P6d 原地小跳训练线 | `train_p6d_happy_hop.sh` + `install_p6d_hop.py` + `eval_hop_ready.py` | `training-ready-p6d` / `install-p6d-hop` | 小跳 / happy-hop / 离地35mm | `vendor/microduck_hd1910_hop_env_cfg.py` | 装 2 task_id；拒 `WARM_CKPT`；落地权重 -1.0；默认不启训 |
| 4 | P6a 舞蹈 Dance10 训练线 | `train_p6a_dance10.sh` + `install_p6a_dance.py` | `training-ready-p6a` / `install-p6a-dance` | 舞蹈 / dance10 / Ley-WL | `vendor/microduck_hd1910_dance_env_cfg.py` | 装 v1–v5；接本机 velstand base；v5 `simulationAcceptance=false` |
| 5 | P6b 冲刺 Running 训练线 | `train_p6b_running.sh` + `install_p6_tasks.py` | `training-ready-p6b` / `install-p6-tasks` | 冲刺 / running / P6移植 | `.upstream/duckemw/pg_running_policy_summary.md` | iter-12,195 配方；已装 3 task_id；`--check` 参数不存在已修 |
| 6 | P6c 平地 LongJump 训练线 | `train_p6c_long_jump.sh` | `training-ready-p6c` | 跳跃 / longjump / 跳远 | `microduck_long_jump_env_cfg.py` | 平地可训；`platform_jump` 卡跳台硬件门，不启动 |
| 7 | LIVE 通用训练器（P4a/P4b/P5a–d） | `train_live_task.sh` | `training-ready-live` | 起身训练 / 翻滚 / 踢球 / 旋转 / swizzle | LIVE `mjlab_microduck.tasks` 注册 | 六任务 `load_env_cfg` 全 OK；Roulade `--help` bug 改用配置加载预检 |
| 8 | 只读总检 | `preflight_all.sh` | `training-ready-preflight` | 训练就绪 / 总检 / 能不能开训 | 本页 §4 | plant kp8 + CUDA + 17 task_id + 四条 P6 强制 dry-run；全绿 |
| 9 | 评测封装 | `eval_ready.sh` + `eval_hop_ready.py` | `training-ready-eval` | 评测 / 验收带 / hop | 本页 §4 | Joy 512env/feet_peak>8mm；P5 `--seeds 3`+负对照；hop 25–35mm |
| 10 | plant 门与 kp8 口径 | `tools/hd1910/plant_spec.py` | `plant-gate-kp8` | plant门 / kp8 / kp_fw=8 | 总检输出 | `detected=hd1910_kp8` 且 `kp_fw=8.0`；旧 `kp_fw=32` 已订正 |
| 11 | P6 源码门/硬件门边界 | `tools/training_ready/README.md` | `p6-source-gates` | 源码门 / 硬件门 / 跳台 | 本页 §5 | stilts/chimney/desk-climb/ladder 未纳入；已安装≠可上板 |
| 12 | 本轮六层固化本身 | 本页 + `consolidation-verdict.json` | 全 14 条 | 固化成工具 / 省 token | `.workbuddy/evidence/training-ready-20261219/consolidation-verdict.json` | 四守卫绿；CLI 111/111、MCP 66/66 |

## 2. 本轮六层固化动作

| 层 | 改动 | 验证 |
|---|---|---|
| 脚本 | 脚本本体不重写，按真实入口注册 14 条（含 dry-run/冒烟/正式/评测命令） | `bash -n` 全绿；四条 P6 `DRY_RUN=1` 全通 |
| 台账 | `tool-registry.json` 新增顶层 `training_ready_tools`(14) / `training_ready_note` / `layers.training_ready`；`asof` 12-19 | `tools=148`、`reference_tools=8`、门禁 `criteria=4456` 不变 |
| CLI | `md_toolbox.py` 默认检索训练池并打 `[training-ready/非门禁]`；`find_entry` 增查；`selftest` +14 条含隐藏负对照 | **119/119 PASS**（含 5 条文档路径可执行性回归） |
| MCP | `mcp_server.py` `toolbox_find/describe` 同步；`allowed_evidence` 纳入新池；**不新增 server、不改 mcp.json** | **66/66 PASS**；写类操作仍不暴露 |
| Skill | `~/.workbuddy/skills/microduck-toolbox/SKILL.md` 补触发词/六层表/训练就绪速查段 | frontmatter YAML 合法；旧数字已订正 |
| 知识库 | 本页 + `.workbuddy/memory/2026-12-19.md` | 与训练计划 §6 一致 |

四守卫实际判决（非 selftest）：`REGISTRY_GATE_CONSISTENCY_OK PASS 8/8 tools=148 criteria=4456`、`REGISTRY_ENTRY_CONTRACT_OK PASS 6/6`、`TOOL_GRAPH_OK_WITH_BLINDSPOTS zombies=0`、`EVIDENCE_INTEGRITY_OK files=2664 findings=0`。

## 3. 设计取舍

- **为什么不进门禁 `tools` 数组**：沿用 12-17 `reference_tools` 先例——训练脚本是"可开训入口"而非门禁判据，进数组会虚增 `criteria`/污染 `UNVERIFIED≠PASS` 口径。用 `tier=training-ready,gated=false` 分层，AI 一键可查但不改门禁计数。
- **为什么 MCP 不新建 server**：现有 `mcp_server.py` 已是只读查询网关且 selftest 全绿；新增 server 会引入未授权入口。本轮只扩展其查询覆盖，`mcp.json` 未改，仍默认不注册、须用户 Trust。
- **为什么默认不启训**：训练脚本带真实 GPU 成本与物理风险；`preflight_all.sh` 强制 `DRY_RUN=1 AUTO_INSTALL=0`，正式训练须用户拍板。

## 4. 省 token 速查（AI 照抄）

```bash
ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
PY="$ROOT/microduck-software/.venv-mjlab/Scripts/python.exe"
T="$ROOT/.workbuddy/scripts/microduck-toolbox/md_toolbox.py"   # 必须是 .py 文件，不是目录

"$PY" -u "$T" --find "训练计划 不计时间成本" --json   # 14 条训练就绪条目 id
"$PY" -u "$T" --find "小跳 happy-hop" --json          # P6d 单条命中
"$PY" -u "$T" --describe training-ready-p6d --brief   # 真实冒烟/正式/评测命令
"$PY" -u "$T" --selftest                              # 119/119 脱板负对照
```

可直接执行的只读命令（不启训）：

```bash
cd microduck-software
bash tools/training_ready/preflight_all.sh                    # 总检
DRY_RUN=1 SMOKE=1 AUTO_INSTALL=0 bash tools/training_ready/train_p6a_dance10.sh
DRY_RUN=1 SMOKE=1 AUTO_INSTALL=0 bash tools/training_ready/train_p6d_happy_hop.sh
DRY_RUN=1 bash tools/training_ready/eval_ready.sh hop dummy_run
```

正式开训（**须用户拍板**）：`SMOKE=1 bash tools/training_ready/train_live_task.sh <TASK_ID> <name>` 或 `SMOKE=1 bash tools/training_ready/train_p6{d,a,b,c}*.sh`。

## 5. 边界（不可省略）

- 已安装 17 个 task_id ≠ 可上板；Dance10 v5 `simulationAcceptance=false`，Happy Hop manifest 仍 `sim-only-hardware-candidate`。
- Happy Hop 是强先例：作者/Pollen 真机视频 + 20ms action delay 教训，但 manifest 与 README 状态矛盾，不是独立量化验证的真机 35mm；XL330 ONNX 不能当 HD1910 权重或 warm-start。
- `platform_jump`、stilts/chimney/desk-climb/ladder 卡硬件门；P1/P2/P3/P5e 不是 GPU 训练（评测/物理门/台架工具）。
- 本轮无 git 提交；`ship_verdict=NOT_SHIPPABLE` 不变。
