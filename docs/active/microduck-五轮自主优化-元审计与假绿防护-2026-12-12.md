# MicroDuck 五轮自主优化：元审计与假绿防护（2026-12-12）

## 背景

用户「自己推进研究，查查还有什么可以优化完善的，先做5轮」。物理三项（低压听感/走路录帧/0x0B 重校）此前已确认暂现场做，本轮只做**纯离线可闭环、且堵住真实假绿/维护漏洞**的改进，坚持：一手源码/证据优先、负对照必红、UNVERIFIED≠PASS、零板写、ship_verdict=NOT_SHIPPABLE。

## 五轮总览

| 轮 | 工具 | 真判 | 判据 | 核心价值 |
|---|---|---|---|---|
| 1 | `md_registry_gate_consistency_judge.py` | REGISTRY_GATE_CONSISTENCY_OK | 8 | 把"改台账忘改门禁硬编码"的重复踩坑做成自动守卫 |
| 2 | `md_evidence_integrity_judge.py` | EVIDENCE_INTEGRITY_OK | 7 | 扫描 291 证据 JSON 抓假绿/计数矛盾 |
| 3 | `md_unbounded_nn_clamp_judge.py` | CLAMP_BOUNDARY_OK | 9 | 还原无界 NN 被固件兜住的真实链路，纠正旧表述 |
| 4 | `md_boot_wait_attribution_boundary_judge.py` | ATTRIBUTION_BOUNDARY_OK | 7 | 防把启动等待判据的 OK 误读成物理根因已定位 |
| 5 | `md_tool_graph_zombie_judge.py` | TOOL_GRAPH_OK_WITH_BLINDSPOTS | 7 | 找僵尸制品与回归盲区，落实用户长期偏好 |

全 5 轮 selftest 全绿（7/6/6/6/6），每个都带负对照（改坏必红）。台账 52→**57 工具**、判据 2306→**2342**（+36）。

## 轮1 台账-门禁一致性元审计

**问题**：MEMORY 已两次记录同一坑——`selftest_all.sh §4.61` 硬编码 `grep 'N tools'`，台账加工具忘改这里就 `TOOLBOX_GATE_FAIL`。12-12 本轮之前刚踩过一次（50→52 漏改，门禁首跑红）。

**判据**：解析台账真实工具数 vs 门禁硬编码锚点；id 唯一；字段完整（id+dir+entry）；entry 文件存在；access 在合法枚举（禁止历史坑 `network-read`）。
- **踩坑修正**：`dr-effective`/`sim-truth` 的 entry 是业务分类键或复合描述（`verify_*.py（6个…）`），不能按单文件校验，豁免。
- **诚实设计**：判据总数在门禁里**没有**硬编码（只有工具数双写），所以不设"判据数冲突"的假想检查——第一版加了 `inject_criteria` 负对照发现它根本不红（测了个不存在的防护面），果断删掉换成 `inject_gate_anchor_missing`。

真判：8 PASS/0 FAIL，tools=57、criteria=2342、gate_anchor=57。

## 轮2 证据链自洽审计

**问题**：evidence/ 下 291 个 JSON、116 个带 verdict，计数写法三种（checks[].status / counts{} / n_pass+n_fail）。任何"verdict=*_OK 但 checks 有 FAIL"的假绿都会让引用它的结论整体失真。

**判据三维**：C1 verdict 声称 OK 却有 FAIL（假绿）；C2 counts 标准状态键声明与 checks 实际不符；C3 n_pass/n_fail 声明不符。

**关键口径（避免误报）**：
- `dr-effective-20261211.json` 的 `counts` 用的是业务分类键（`EFFECTIVE`/`NO_OP_MASKED`/`ALTERNATIVE_PATH`），不是标准状态键；它的 `checks` 里那个 PASS 是 event_count 元检查。第一版把它误报成 C2 矛盾。修正：**counts 至少含一个标准状态键才参与交叉校验**。
- verdict 含 `FAILED/RED/UNVERIFIED/BLOCKED/NOT_/FAKE` 等否定词时，FAIL 是一致诚实红，不算假绿。

真判：291 文件/116 verdict/57 带 checks/**0 矛盾**。

## 轮3 无界 NN safety clamp 边界守卫（含认知纠正）

**一手查证纠正旧记忆**：记忆曾写"ONNX 无界(+100→315)靠 safety clamp"——**不精确**。查 `DuckBuddy/duck-control/src/{model.rs,safety.rs}` 一手还原真实链路：

```
ONNX raw action (无 Tanh、无界)
  → ×action_scale (deployment.rs 校验 0.1..=2.0)
  → joint_position_target_after_home_and_scale (home + action*scale)
  → held_joint_positions() 覆盖有限值 (main.rs:3916)
  → Safety::apply() (safety.rs:234):
       · 非有限(NaN/inf) => REFUSE 写 hold，绝不 clamp（假装 clamp 成边界会让机器人猛冲到看似合理的角度）
       · 有限值 => 按 JOINT_LIMITS 逐关节 clamp，记录 Limit::Range
  → deadman 只把 twist 置零，不碰关节目标（safety.rs:225）
```

**真正兜底无界 NN 的是"关节目标 clamp 到 JOINT_LIMITS（±π 量级）"，不是 twist clamp，NaN/inf 走 refuse 不是 clamp。**

**另一个一手纠正**：control48 精简树的 `model.rs` 只有 JOINT_IDS，**不含** JOINT_LIMITS；真正的 JOINT_LIMITS + Safety::apply 在 DuckBuddy 主树 `duck-control/src/`。第一版锚错路径导致 source_files_exist 红，已修正。

**判据**：Python 复刻链路，验证极端 action(+100/+315/-100 × scale 2.0)经 clamp 后落 JOINT_LIMITS 内（15 次 clamp 真触发）、NaN/inf 写 hold、正常小 action 不被篡改、deadman 只清 twist。负对照 no_clamp/clamp_nan/clamp_twist 全红。

边界：Python 行为复刻非 Rust 二进制实跑；不证机器人不摔、不证 ONNX 不产极端值。

## 轮4 启动等待归因边界守卫

**问题**：12-06 启动等待 ~1h58m 已有 `boot-contrast-judge`/`startup-error-judge` 两判据都诚实判物理根因 UNVERIFIED，但它们的 verdict 是 `*_JUDGE_OK`（判据本身成功），极易被误读成"根因已定位"。

**判据**：把归因边界显式化——
- 离线**可排除 5 项**：设计如此（跨 4 boot 仅 1 次异常）、单舵机坏（15 个全中）、校验错（rx=0/badchecksum=0）、永久故障（恢复后无等待）、多次抖动叠加（单一长等待）。
- 离线**不能判定 1 项**：电源时序 vs 固件握手窗口——需示波器重叠窗口（电源轨时间戳 vs 舵机复位日志）。
- 任一证据声称 `POWER_SEQ_CONFIRMED` 类越界词即判 `ATTRIBUTION_OVERCLAIMED` 红。

真判：6 PASS，physical_rootcause=UNVERIFIED。零 intent/扭矩/板动作。

## 轮5 工具调用图谱僵尸审计

**问题**：用户长期偏好明确要求"固化后必须验证并登记，避免无人调用的僵尸制品"。台账 52→57 工具，但门禁只真跑一部分。

**分层口径（避免误杀）**：
- entry 既不在门禁也不在 docs/Skill ⇒ **僵尸（FAIL）**。
- offline/offline-network 未进门禁 ⇒ **回归盲区（WARN，非 FAIL）**：有文档引用就不是死制品，但无自动回归会静默退化。
- board-write/board-read/mixed 不进门禁 ⇒ 正确（一次性/需现场，重复跑危险或无意义）。

真判：`TOOL_GRAPH_OK_WITH_BLINDSPOTS`，0 僵尸，5 个回归盲区：`hat-inventory`、`servo-diag`、`wifi-qr`、`sim-truth`、`stand-walk`（均有文档引用，非死制品）。补门禁属独立动作，本轮不自动改。

## 门禁与台账

- 门禁新增 §4.96–§4.100，判据 +36（2306→2342）。§4.61 工具数硬编码 52→57（同步刷新）。
- 台账 +5 工具（52→57）。一致性/僵尸判据的真证据在台账改完后重跑刷新，避免旧 52 版本残留。
- 新工具全部登记 id+dir+entry+access+selftest+evidence+note，符合台账规范。

## 诚实边界

- 五轮全是**元层/离线**改进：防假绿、防维护漂移、纠正认知，不动物理、不刷机、不写板。
- 轮2 只证 JSON 内部自洽，不证事实结论为真；轮3 是 Python 复刻非 Rust 实跑；轮4 物理根因仍 UNVERIFIED；轮5 盲区需人工决定是否补门禁。
- 物理三项（低压听感/走路非 limp 录帧/0x0B 重校）仍待现场，`ship_verdict=NOT_SHIPPABLE` 不变。
