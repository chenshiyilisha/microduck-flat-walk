# MicroDuck 2026-12-17 今日固化总索引（六层落点 + 省 token 入口）

> 生成：2026-12-17 17:xx（栈工）。用途：把今天散在 21 份文档、8 个新工具、20+ 判据产出按**规范六层**归位，给 AI 一张表直达，不用再翻 docs/active 全文或 69KB SKILL.md。
> 铁律沿用：`UNVERIFIED≠PASS` / `accepted≠物理动作` / `ship_verdict=NOT_SHIPPABLE` / 写板 intent 一律独立拍板。本日全程**零连板、零 intent、零 torque、零 HOME/0x0B、零刷机；未抢训练 GPU**（补训 #313 后台在跑）。

## 0. 一句话结论

今天把 MicroDuck 从「站立/轻推已过 + 离线备料」推进到 **离线侧 100% 就绪、部署候选仿真全过、4 项开源借鉴固化**；但直接上真机最后一段全是物理门（板离线 + A6 抓帧/A7 手柄配对/A1 头向探针/A2 obs 基准/A3 ToF 重标/走路强推实测），**ship_verdict 维持 NOT_SHIPPABLE**。AI 省 token 核心：`md_toolbox.py --find "<词>" --json` → `--describe <id> --brief`，见 §4。

## 1. 今日工作项 → 六层落点总表（AI 总入口）

| # | 工作项（用户触发） | 脚本/产物 | 台账 id | CLI 检索词 | 知识库 SSOT（docs/active 或证据） | 状态/verdict |
|---|---|---|---|---|---|---|
| 1 | 定向前后/左右推、强推、行走离线准备 | `md_push_judge.py` / `md_directional_push.py` | `directional-push-judge` | 定向推 / 轻推 / 强推 | `microduck-定向推强推行走-离线准备作业单-2026-12-17.md` | 判据16/16 + `--audit` 真判 RECOVERY_PASS/AGREE；执行器不进台账仅 Skill 入口 |
| 2 | 训练续训（对称性试点 ab3s1215 断点续跑） | `run_symmetry_pilot_20261214.sh` | `pilot-progress` / `pilot-schedule` | 试点进度 / 试点排期 | `microduck-技能补训排期方案-同源栈决策与排队-2026-12-17.md` | #313 后台约16h跨会话；进度 4/7 `PILOT_IN_PROGRESS_NOT_READY` |
| 3 | 没整理的固化（首轮，08:5x） | `md_push_judge --audit` | 台账136→137→138→139 | 见台账 | `.workbuddy/evidence/consolidation-20261217/` | 门禁 §4.173(+24判据)；全量 rc=0 |
| 4 | 部署真机前调整清单（自主决策/视觉+ToF 避障） | `md_landing_prep_readiness` 复用 | 无新增（知识固化） | — | `microduck-研究成果部署真机前调整清单-结合昨晚调试数据-2026-12-17.md` | 6项调整 A1–A6；门0→3顺序 |
| 5 | 离线能做的都做 + 仿真测试（42/42） | autod cargo test / HOME ramp selfcollision sim | `autod-port-build`/`arena-eval-protocol` | 自检 / arena | `microduck-仿真测试报告-真机部署前置-2026-12-17.md` | autod 43/43；HOME ramp 真判 OK；arena 协议10/10 |
| 6 | A1 头向符号补偿 + autod aarch64 编译 | `autod/src/main.rs --head-pitch-sign` | `autod-port-build-20261216` | autod移植 | `.workbuddy/evidence/deploy-prep-20261217/a1-sign-compensation-verdict.json` | flip/direct 枚举；aarch64 产物 sha56214615；部署须 `--head-pitch-sign direct` |
| 7 | 上线一页执行单 + 万无一失总检 + A7 手柄硬门 | `md_gamepad_link_judge.py` | `gamepad-link-judge` | 手柄没配对 / 走路没速度 | `microduck-真机上线验收执行单-一页照做版-2026-12-17.md` | 判据9/9，真判 `GAMEPAD_NONE_PAIRED`；走路阶段C BLOCKED |
| 8 | 官方/社区教程借鉴（OpenMD/JoyandAI/kissqy/xgoduck） | 抓页固化 | 无新增（知识固化） | 官方源 / 借鉴 | `microduck-官方与社区教程借鉴固化-分层落地-2026-12-17.md` | 三层：已承接6/真缺口3(G1–G3)/不可搬5；G4 r16_skills 同源配方 |
| 9 | 手柄键位/训练环境/训练栈契约（散落结论补档） | — | 无新增（知识固化） | 键位 / 坡度 / 训练环境 | `microduck-散落结论固化-手柄键位-训练环境-训练栈契约-2026-12-17.md` | 双摇杆四模式；当前训练纯平地；pollen栈 clean |
| 10 | 技能补训排期 + 路线A注入命令卡（隔离克隆预演） | `run_skill_retrain_queue` / `preview_routeA_inject` | 无新增（脚本 gitignored） | — | `microduck-技能补训排期方案…` + `microduck-路线A注入命令卡-隔离克隆预演-2026-12-17.md` | copy 已做、inject 被 GPU 门挡；throwaway 副本可回滚 |
| 11 | 守望 s22 腾卡自动 inject | `watch_s22_then_inject_20261217.sh` | 无新增（运维脚本） | — | 命令卡 §4.6 | 后台运行，零注入零训练（本轮未触发） |
| 12 | A6 robot.state 硬门方法学复核 + 抓帧操作卡 | `md_a6_subscribe_contract_judge.py` | `a6-subscribe-contract` | A6 / subscribe / 自主输入契约 | `microduck-A6硬门方法学复核…` + `microduck-A6现场抓帧操作卡…` | 翻案=错配；真判 `A6_PREMISE_MISMATCH_UNVERIFIED`；门禁 §4.175 21判据 |
| 13 | 一次连板照做合并执行单 | — | 无新增 | 连板照做 | `microduck-一次连板照做合并执行单-2026-12-17.md` | 4份文档合1；强制顺序 0x0B回读→走路→低压 |
| 14 | 热保护降级接入设计 + 第二层上游核验清单 | — | 无新增（知识固化） | 热保护 / 第二层 | `microduck-热保护降级接入设计…` + `microduck-第二层上游能力上板只读核验清单…` | 上层轮询 health 软件门控；三档分级只读探 |
| 15 | 部署就绪状态卡（离线100% vs 物理门） | `md_sim2real_deploy_readiness` 复用 | 无新增 | — | `microduck-真机部署就绪状态卡-离线100与剩余物理门-2026-12-17.md` | `SIM2REAL_DEPLOY_READY_WITH_WARN`；ship 维持 NOT_SHIPPABLE |
| 16 | mjlab 策略 eval + arena 真 rollout | `eval_tracking.py` / `eval_velocity_in_sim.py` / arena CLI | 无新增（证据） | — | `microduck-mjlab-eval与arena真rollout报告-2026-12-17.md` | velocity 12/12；tracking m4000 gain0.5367；arena 14.162s indicative；对称性判决样本不足被拒 |
| 17 | 收尾门禁 + 遗留固化提交 + #313 补 seed 启动 | `selftest_all.sh` | 门禁 139/4419 | 门禁 / 自检 | commit `37b922d` | 全量 rc=0 ALL_SELFTESTS_PASS |
| 18 | 执行单 A6 口径订正 + 补训自动判决守望 | `watch_seedfill_then_verdict_20261217.sh` | 无新增（运维脚本） | 判决链 / seedfill | `microduck-真机上线验收执行单-一页照做版-2026-12-17.md` | 门2a 改 subscribe 抓帧；守望 tick=4/7 不假绿 |
| 19 | Rhoban 仓库借鉴（3项适配落地） | `mdp.py:7936` / `md_observation_layers_judge.py` / `velocity_threshold_push_curriculum_example.py` | reference×3（本日新增索引） | reward 阶段课程 / 三层观测 / 阈值推扰课程 | `microduck-Rhoban仓库借鉴固化-适配落地与已借鉴项核对-2026-12-17.md` | 10/10 + 8/8 + 18/18；未接默认cfg；Apache保留声明/GPL只借思路 |
| 20 | 判决链目录级端到端演练 | `md_verdict_chain_e2e_rehearsal.py` | reference（本日新增索引） | 判决链演练 / 六腿齐了能判吗 | `microduck-判决链目录级端到端演练-六腿齐全可接收性证明-2026-12-17.md` | 16/16；六腿齐能出verdict；5类失败正确拒绝 |
| 21 | MOZI(ZhibanpandaRobot)借鉴（4工具） | `microduck-mozi-borrow/*.py` | reference×4（本日新增索引） | 命令租约 / 成熟度标签 / golden自检 / 方向表防呆 | `microduck-MOZI借鉴固化-命令租约成熟度标签golden自检-2026-12-17.md` | 13+12+12+12=49/49；GPL只借思路 |

## 2. 今日六层固化动作（本次 17:xx 补完）

今天 21 项里绝大多数当时已按规范落六层。**本次收尾补的是唯一漏网的一层**：第 19/20/21 项的 8 个借鉴/参考判据，此前只在 Skill prose + docs 里写着，`md_toolbox.py --find` 与 MCP `toolbox_find` 一律 **0 命中**——AI 按 SKILL 教的「find→describe 省 token」路径查这些工具会扑空。现已补齐：

| 层 | 本次改动 | 结果 |
|---|---|---|
| 脚本 | 8 个判据本体早已存在（selftest 13/12/12/12/8/10/18/16 场景全过） | 真跑复核绿；3 个缺证据的补真判证据 JSON |
| 台账 | `tool-registry.json` 新增顶层 `reference_tools`（8条，带 `tier=reference`/`gated=false`） | `tools` 仍 139、门禁 criteria 4419 不动、四守卫绿 |
| CLI | `md_toolbox.py` find/describe 合并检索 `tools`+`reference_tools`，reference 命中打 `[reference/非门禁]` 标 | selftest 66→**79/79**；原 0 命中 7 个查询全部命中 |
| MCP | `mcp_server.py` toolbox_find/describe 同步；只读语义不变 | selftest 45→**53/53**；JSON-RPC 真跑命中+打标 |
| Skill | 本文件 + SKILL.md 入口/计数更新（见 §3） | 触发词覆盖 8 工具 |
| 知识库 | 本文（总索引）+ 当日 memory 追加 | 一页直达六层落点 |

**设计取舍**：借鉴/参考判据**不进 139 门禁 tools 数组**（沿用项目先例：gitignored 工具不污染判据口径），但通过 `reference_tools` 分层让 AI 一键可查——既省 token 又不虚增门禁计数。

## 3. 省 token 查询速查（AI 直接用）

```bash
PY="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
T="$ROOT/.workbuddy/scripts/microduck-toolbox/md_toolbox.py"
"$PY" -u "$T" --find "命令租约" --json            # → mozi-command-lease
"$PY" -u "$T" --find "三层观测" --json            # → rhoban-observation-layers
"$PY" -u "$T" --find "判决链 演练" --json          # → verdict-chain-e2e-rehearsal
"$PY" -u "$T" --describe mozi-command-lease --brief # cmd/selftest/evidence，省 note
"$PY" -u "$T" --selftest                           # 79/79（含13条 reference 检索负对照）
```
- `reference_tools` 命中带 `[reference/非门禁]` 标记；门禁 tools 命中无标记。
- 详细触发词/命令/证据路径：`--describe <id>`；机器全量：`tool-registry.json` 的 `tools`(139) + `reference_tools`(8)。

## 4. 边界与未闭环

- **门0已真跑(19:11)**：板 192.168.50.216 在线、health rc=0、50Hz/7.885V/bus0/imu ready；但 torque off/homed=false/卸力态。**A7 走路 BLOCKED**（`pad none paired`，无 Xbox、PS5 未配）；走路/强推未真跑。
- **A6 抓帧已做(19:11)**：71 帧 subscribe 流，修判据形态B嵌套变体误报后，真缺 5 字段 `source/hearing/autonomous/laser/soccer` → `A6_FIELDS_INCOMPLETE`。补证证据 `deploy-prep-20261217/a6-frame-verdict.json`。
- **A1 头向探针(19:24)**：前置审核发现 torque off 下 raw 不随 intent 动、且 intent 目标无读回 ⇒ 当前无法有效验证；写 intent 本身安全（handler 不碰 power），但要坐实物理方向必须上力（物理动作另拍板）。证据 `a1-headprobe-precondition-audit.json`（`A1_PRECONDITION_TORQUE_OFF_DEFER`）。
- **A6 五字段评估(19:24)**：5 字段在 autod proto 全有 serde default ⇒ 输入降级不崩溃；但 autonomous 开关三处来源（state 帧/robot.autonomous 方法/配置键）全 ABSENT ⇒ autod 不动作，新增硬门。要上线需拍板刷板补字段或改 autod 开关源。证据 `a6-fivefields-degradation-assessment.json`（`A6_FIVEFIELDS_AUTONOMOUS_SWITCH_HARD_BLOCK`）。
- **补训 #313**：约16h跨会话长任务，seed22/33 补腿在后台；判决仍 `CHAIN_CONTRACT_BAD_SKIP_VERDICT`（两臂各 n<3），方向判决待补训完跑 `md_pilot_verdict_chain_judge --audit --suffix ab3s1215`。守望进程会话切换后 sleep 挂起，兜底=下次会话手动跑。
- **sim2real 12/12 是版本三元组层非物理门**；arena 14.162s 是 indicative（venv mujoco3.7≠arena pin3.10），不与官方榜横比。
- 全部 21 项共同的诚实底线：仿真通过 ≠ 真机可用 ≠ 已移植 ≠ 已 autonomous；`ship_verdict=NOT_SHIPPABLE`。
