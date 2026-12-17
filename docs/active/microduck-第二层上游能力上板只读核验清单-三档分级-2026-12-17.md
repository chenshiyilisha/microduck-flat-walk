# MicroDuck 第二层「上游有、板上有」上板只读核验清单 · 三档分级（2026-12-17）

> 承接《还能加什么功能·一手调研盘点》第二层（pollen-p0.15.1 上游现成 IPC）与上一轮 user 问题「把能做的都做了」。
> 本清单**不重复造轮子**：12-04 RPC 面板实证 + intent-surface 探针已覆盖大半，这里把它们与上游 40+ method 全集对账，
> 分成三档（已实证 / 未探待验 / 需硬件或第二只鸭），给一份到场逐条只读核验的操作卡。
> 全程离线写成；板当前不在线；零写板、零 intent、零 torque；`ship_verdict=NOT_SHIPPABLE` 不变。

## 0. 结论先行：三档一览表

| 档 | 方法 | 板上状态（一手证据） | 下一步 |
|---|---|---|---|
| **① 已实证 PRESENT**（14） | `robot.move` / `head` / `look` / `stop` / `enable` / `init` / `relax` / `do` / `pose` / `mouth` / `sound` / `setMode` / `skills`；+13 只读（`system.info`/`services`/`pairingPin`/`net.status`/`pad.status`/`robot.health`/`model`/`policies`/`busStatus`/`safeToRestart`/`modelApi`/`hello`） | 板上真有（12-04 intent-surface `ai-intent-surface.json` + RPC 面板 `rpc-capability-v3.json`），`-32602` 参数错=方法在 | 无需重探，直接用 |
| **① 已实证 ABSENT**（2+） | `robot.state`、`robot.autonomous` | 板上确无（`-32601 unknown method`；state 是 proto 定义但 fanhao 未 dispatch；autonomous 是 v60 才有） | A6 抓帧只验**流字段**，不要再探这两个方法 |
| **② 未探 · 纯只读可验** | `robot.mode` / `robot.loadPolicy` / `robot.reloadPolicies` / `robot.model` / `robot.setVolume` / `robot.volume` / `robot.laserTrack` / `robot.soccer` / `robot.rest` / `robot.theremin` / `robot.vetbook*` | 上游 pollen 有、我方 intent-surface **没探这几项**；判别只能上板 | 到场用 §3 非法参数法逐条探（只读），PRESENT/ABSENT 以 message 文本为准 |
| **③ 需硬件/第二只鸭/未编译** | 摸头检测 `pet-detect`、找同类鸭 `duck_detector`、合唱 `chorale`、姿态凝视 `pose`（已探 method 但 gaze 行为未验） | method 层部分在（pose PRESENT），但**行为层**依赖：pet-detect 麦（有）但 KWS 二级 worker 需固件改；duck_detector 模型不公开+NPU；chorale 需第二只鸭（用户已明确不做多机）；laserTrack/soccer 需对应硬件态 | 不探 method 存在性，按 §4 分硬件前置逐项判 |

**最重要的一条口径**：`robot.sound`/`robot.mouth` 已实证 `accepted=true` 入 intent 槽，但 **accepted ≠ 物理动作**（整机舵机未接，嘴很可能没动，12-04《发声表情写类探测》一手）。核验"方法在"和核验"功能真的动"是两件事，后者必须到场物理验证。

## 1. 一手依据（可复核）

| 事实 | 来源 |
|---|---|
| 14 intent method PRESENT / 3 ABSENT | `.workbuddy/evidence/rpc-capability-20261204/ai-intent-surface.json`（`-32602`=PRESENT，`-32601`=ABSENT，负对照 `nonexistent__9f3a` 验证探测有效） |
| 13 只读方法 PRESENT + state ABSENT + detector.check WRONG_SOCKET | `docs/active/microduck-RPC能力面板上实证-上游有变板上有-2026-12-04.md` §0-2 |
| 上游 40+ method 全集 | `.upstream/firmware-deep-dive-20261202/pollen-main/docs` + `duck-ipc-proto` grep `robot\.[a-z_]+` |
| 发声表情 accepted 入队非物理 | `docs/active/microduck-发声表情写类探测-accepted入队非物理动作-2026-12-04.md` |
| pet-detect/duck_detector/chorale 状态 | `docs/active/microduck-HAT源码深挖-未启用功能盘点-2026-12-04.md` §51-53；`docs/active/microduck-具身智能训练与部署最佳实践-2026-12-13.md` §77（单鸭，用户不做多机） |
| 方法归属 socket（别问错窗口） | RPC 面板文档 §1：robot.*→`robotd.sock`；system.*/net.*/pad.status→`configd.sock`；detector.check→btd BLE 路由 |

## 2. 判读铁律（沿用 RPC 面板订正链的教训）

1. **读 message 文本，不只看 code**：`-32601` 里 `"unknown method"` = 真缺失；`"is not served by ..."` = 问错 socket（`WRONG_SOCKET`，不能判板上无）。
2. **`-32602` 参数错 = 方法存在**（`expected f64` 等），前置/参数错误都算 PRESENT。
3. **必带负对照**：每次探测附一个假方法（如 `robot.thisMethodDoesNotExist_9f3a`），它必须 `METHOD_NOT_FOUND`，否则整份证据无效。
4. **非法参数法只读**：给字段塞 `NOT_A_NUMBER`/`__PROBE__` 让 serde 报错，不触发真实动作；绝不传合法 intent 参数。
5. **写类方法不探**：`robot.move/enable/do/setSkill/loadPolicy` 等若探，只用非法参数；合法调用须用户单独确认。

## 3. 第②档逐条只读核验命令（到场照做）

现有工具 `md_ai_intent_surface_probe_board.py` 的 `PROBES` 表已覆盖 16 项。扩第②档时，在表里**追加**下列条目后重跑（每项都给非法参数，零副作用）：

```python
# 追加到 PROBES（label, method, illegal_params）：
("mode",         "robot.mode",          {"__probe_illegal__": 1}),
("loadPolicy",   "robot.loadPolicy",    {"name": "__PROBE_NOT_A_POLICY__"}),
("reloadPolicies","robot.reloadPolicies",{"__probe_illegal__": 1}),
("setVolume",    "robot.setVolume",     {"volume": "NOT_A_NUMBER"}),
("volume",       "robot.volume",        {"__probe_illegal__": 1}),
("laserTrack",   "robot.laserTrack",    {"__probe_illegal__": 1}),
("soccer",       "robot.soccer",        {"__probe_illegal__": 1}),
("rest",         "robot.rest",          {"__probe_illegal__": 1}),
("theremin",     "robot.theremin",      {"__probe_illegal__": 1}),
```

判读：输出 `classification=PRESENT` 记入"板上有"，`ABSENT` 记入"板上无"，`WRONG_SOCKET` 换 `configd.sock`/BLE 重探。
注意 `robot.model` 已在 13 只读方法里 PRESENT，无需重探。

## 4. 第③档硬件前置核对（不探 method，看条件）

| 功能 | method/入口 | 前置条件核对（到场只读） | 判定 |
|---|---|---|---|
| 摸头检测 | `pet-detect`（后台服务，非 RPC） | 麦有；KWS 二级 worker 需固件改动授权（当前未做） | **软件未接**，不指望行为 |
| 找同类鸭 | `duck_detector` | NPU 需 `setup-npu.sh`+重启；`duck_detect.rknn` 模型不在本地仓；2Hz 散热上限 | **模型缺+NPU 关**，UNVERIFIED |
| 多鸭合唱 | `robot.chorale` / `chorale` 段 | `[chorale] accept=false` 默认关；需第二只鸭 | **用户已明确不做多机**，不实现 |
| 姿态/凝视 | `robot.pose`（PRESENT） | method 在，但 gaze 跟随行为需 head 物理响应验证 | method 层有，行为层待验 |
| 激光跟踪 | `robot.laserTrack`（②档待探） | 需激光模块硬件态；A6 流字段 `laser` 从未抓到 | 先探 method，再判硬件 |
| 足球模式 | `robot.soccer`（②档待探） | A6 流字段 `soccer` 从未抓到 | 先探 method，再判硬件 |

## 5. 边界与诚实声明

- 本文是**离线核验清单**，零连板、零 intent、零 torque、零写板；板当前不在线，所有②档方法**尚未实探**，不得写成"板上有"。
- ①档 PRESENT/ABSENT 是 12-04 板证结论，可直接使用，但那次整机舵机未接（`bus.startup_failures=5919`），"方法在"≠"物理动作生效"。
- ③档多为体验层/需硬件，且用户已明确不做多机合唱——不因为"上游有"就制造僵尸功能。
- 第②档探测结果出来后，应回填本清单①档或新增 ABSENT 行，并考虑新增/更新判据（本次不新建工具，避免为文档动门禁计数）。
- `ship_verdict=NOT_SHIPPABLE` 不变。
