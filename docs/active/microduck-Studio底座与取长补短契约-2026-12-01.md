# Studio 整套底座（fanhao）与「取长补短」契约（2026-12-01）

_用户 2026-12-01 拍板：「整套 Studio 基于 fanhao，但是可以借鉴其他开源方案，取长补短」。_
_本文把这句话固化成可核验的边界：底座唯一、借鉴分层、每条带一手出处与落地位置、禁止混源码。_
_铁律沿用：`UNVERIFIED != PASS`、`COLLECTED != PASS`、源码一手核验、借鉴≠照抄、不改门禁/状态字段。_

## 0. 一句话结论

- **底座（整套搬）**：`fanhao375/microduck-replica@master` 的 `software/studio/`，commit `80caf90fc1f43389495f6872e7c9c1a9fa79bb15`。这是唯一源码来源，原样保留、**不改一个字节**，不是第二份真相。
- **取长补短（只借方法）**：其他开源方案只在「思路 / 判据 / 方法 / 数据」层借鉴，每条必须带一手出处 + 落地位置 + 边界；**绝不把它们的源码拷进底座**。
- **两层不能混**：底座源码唯一性 ≠ 借鉴来源唯一性。借的是「应该是什么」的判据，让「实际是什么」可比较，不是把别人的实现搬进来。

## 1. 底座范围（整套是什么）

| 项 | 值 |
|---|---|
| 来源仓库 | `https://github.com/fanhao375/microduck-replica.git`，分支 `master` |
| 锁定 commit | `80caf90fc1f43389495f6872e7c9c1a9fa79bb15`（2026-12-01 拉取） |
| 本地基线 | `.upstream/studio-baseline/software/studio/`（原样，未改字节） |
| 整套包含 | 桌面网页 `web/`（含 3D 鸭子、舵机/IMU/手柄/遥控/模型/日志/连 WiFi/SSH/登录密码）+ 手机 `/m`（`web/m/`）+ 后端 `studio/*.py` + 部署 `deploy/` + 离线开发 `dev/` + 钉死依赖 `deps/` + 真回包 `tests/fixtures/` + 一手文档 `docs/` |
| 来源性质 | **fanhao 复刻平台**的网页中控，非 pollen-robotics 官方；唯一授权「官方」=`pollen-robotics/microduck` |
| 基线升级 | 须重新记录 commit 并逐文件核对，**不得**混入 kissqy / B 代 / 其它 fork 的源码 |

底座能力地图（一手 `software/studio/README.md`「现状」）：总览实时状态+3D 鸭子+电池+主板温度+一键卸力、舵机扫描/中位校准/方向/姿势/P·D·限力、IMU 粗校/精校、SSH 远程登录+钥匙登记、上手清单写主程序、手柄配对/重映射、遥控站走坐/技能/动作、模型包管理、日志+诊断包、连 WiFi、登录密码；明说下一版才做「网页改调手感参数」。

## 2. 借鉴分层契约（三层，按层判决）

| 层 | 定义 | 判决 | 硬要求 |
|---|---|---|---|
| **L-源码** | 把别的仓 `.py`/`.js`/页面/固件整段拷进底座 | 🔴 **禁止** | `borrow_contract.json` 中 `layer=code` 条目数必须为 0；门禁硬断言 |
| **L-接口协议** | 参考命令字/字段/wire 格式 | 🟡 **逐个核线别后才准借** | 必须与路①同线；不同线（如官方/B代 `robotctl`）判为禁区，不进实现 |
| **L-方法判据数据** | 证据分级、新鲜度口径、保真度披露、回放验证、中位角表等 | 🟢 **可取长补短** | 每条须有 `source`（一手出处）+ `what` + `adopted_as`（落地位置，**或**明确 `status=pending`）+ `boundary` |

**判据不取自被测量**：借来的阈值只作"应该是什么"的对照，不写进由被测数据推导的门禁；未落地的借条目不得声称已落地。

## 3. 已落地的取长补短（逐条带出处、落地、边界）

| # | 借什么（what） | 一手出处（source） | 落地位置（adopted_as） | 边界 |
|---|---|---|---|---|
| B1 | 读数新鲜度：状态栏超时过期/清空 | fanhao Studio 桌面 README 状态栏 10 s 口径 + `web/m/app.js` `STALE_MS=1500`（1500 ms 为手机壳，本项目取桌面 10 s） | `microduck-live-monitor/md_monitor_judge.py` F 判据 `FRESHNESS_MAX_AGE_S=10`，取 meta/mtime 墙钟 | 帧内 `t` 是相对秒，**不算墙钟**；陈旧→`UNVERIFIED`，不填 0 |
| B2 | 上手清单三态 + 指纹 | fanhao Studio README「上手清单：去做/已完成/跳过」 | `md-console/md_unverified_state.py`，U01–U12 三态 + 证据 sha256，证据变自动回退 todo | 不翻 `ship_verdict`；无证据拒 done |
| B3 | 真回包录制/离线回放 | fanhao Studio `dev/record_robotd.py` | `microduck-live-monitor/md_record_robotd.py`，只读录 monitor+health+墙钟 meta | 口令只走 `MD_SSH_PASS` 一次即删、不落产物；指纹锚定 |
| B4 | 11 条边界/验证不变量（不复制第二份真相、`shell=False`、拒绝到 UI、deadman、启动契约探针、策略 pin、任务记录、显式缺口、绿色≠成功、示例值非权威） | `microai-lab/microduck-studio`（MIT，另一作者，`AGENTS.md`/`protocol.py`/`ROADMAP.md`）+ 官网开发者指南（B5 契约逐条带出处） | `microduck-software/tools/hd1910/deploy_chain_contract.json` `borrowed_ids` + `check_deploy_chain.py` | 借边界契约**不借代码**；microai-lab 是官方 XL330 线，与路①不同线 |
| B5 | replay 零状态误差 + 两独立算法互算坐标/单位 | `ros-claw/microduck` README（replays with zero state error） | `md_record_robotd.py` 离线回放 + 本项目"坐标/单位双算法互算"铁律 | 其仿真成功率不作本项目验收目标 |
| B6 | 证据分级显式化（官方/源码还原/规划/未定） | `ros-claw/microduck` `docs/servo.md` | 本项目 `UNVERIFIED != PASS` / `COLLECTED != PASS` / 「这是推的」标注体系 | 分级进表格，不改状态字段名 |
| B7 | 15 关节中位角 `home_deg`（参考姿态数据） | `JoyandAI/OpenMicroDuck` `policies/OpenMD_policy_settings_20261028.json`（三份一手交叉佐证 ID→关节） | 装机 `identify_joints.py` 参考目标姿态表（台账/验收准备单） | 三份同属 pollen/OpenMD 生态、非完全独立；**仍不替代装机实测** |
| **B8**（原 P1，12-01 补） | 卸力回执状态机：`relaxed()` 三态（motion 五条件 / commissioning 两条件）+ `on_bus()` **只认回执之后发出的查询** + 四态 `status()` | fanhao `studio/estop.py`（`relaxed`/`on_bus`/`status` + `JOIN_S`/`FRESH` 常量） | `microduck-live-monitor/md_estop_judge.py`，selftest 21/21（8 负对照） | `accepted:true`≠已卸力；离线判快照，不证明真机已卸力；回执前旧查询/连按重置/在途旧发送全不算 |
| **B9**（12-01 补） | 模型包校验：归档边界（禁链接/加密/路径穿越/体积）+ 部署合同（61/14 维、BAM sha、15 关节 home、关节序）+ ONNX sha 一致性 | fanhao `studio/model_package.py`（`REQUIRED`/`OPTIONAL`/`_layout`/`_contract_basics`/`_metadata`） | `microduck-live-monitor/md_model_pkg_judge.py`，selftest 16/16（13 负对照） | **解包结构通过≠图兼容**；`validate_policy=UNVERIFIED` 须 `robotd validate-policy` 真跑；只读归档、不解压、不执行二进制 |
| **B10**（原 P2，12-01 补） | 断连停步提示三态：断连 banner+重连按钮 / 陈旧「N 秒没收到状态…会自己停下」/ 读不到不填造 | fanhao `web/m/app.js`（`live=conn open&&st&&age<STALE_MS`、`STALE_MS=1500`） | `md-console/md_stale_banner_judge.py`，selftest 22/22 | 不证明真机 deadman 停步（属 robotd，UNVERIFIED）；不填 0/Infinity |
| **B11**（原 P3，12-01 补） | 保真度披露：PASS 须附量级+局限+失败项，代理不得冒充目标，修复须独立种子复验 | `ros-claw` `PHYSICAL_FIDELITY_AUDIT.md` + README（GitHub raw 逐字核：30.87mm vs 绳 1.5mm、无警告≠准确、入场仍判失败） | `md-console/md_fidelity_disclosure_judge.py`，selftest 15/15 | 判据独立于被测值（magnitude 数值不参与判定）；sim-only 不证明真机物理准确 |
| **B12**（原 P4，12-01 补） | 失败实验保留：清单须留失败项(reason+evidence)+历史原型+冻结引用+五类目 | `ros-claw` README（"contains code, weights, methods, failed experiments and replay evidence"、"preserve frozen references"） | `md-console/md_failed_experiment_judge.py`，selftest 13/13 | 结构保留≠结论正确；本项目误接/失联/计数假警三次异常处置继续保留 |
| **B13**（原 P5，12-01 补） | 手机视觉 token 结构：图标笔宽 1.7、指示条 20×3、键值行 1px+tabular、三级文字 token+安全区 | fanhao `web/m/mobile.css`（L93/L94-97/L344-347/L7-27） | `md-console/md_mobile_visual_judge.py`，selftest 9/9 + 基线判读 STRUCTURE_OK | 只断一手源未改坏；**不照抄 iOS 卡片风到工具台**（用户明确不要卡片块） |

## 4. 待补短板（原 P1–P5，2026-12-01 全部已补）

| # | 原缺口 | 来源 | 状态 | 去向 |
|---|---|---|---|---|
| ~~P1~~ | 卸力状态机 `ready→pending→confirmed` | fanhao `studio/estop.py` | ✅ 已补 → **B8** | 离线判据；真机回执联调待板在线（真机 UNVERIFIED） |
| ~~P2~~ | 断连停步提示 | fanhao `web/m/app.js` | ✅ 已补 → **B10** | 离线 banner 判据；真机 deadman 待板在线 |
| ~~P3~~ | 保真度披露 | `ros-claw` `PHYSICAL_FIDELITY_AUDIT.md` | ✅ 已补 → **B11** | 披露纪律判据；量级/局限由报告填写 |
| ~~P4~~ | 失败实验保留 | `ros-claw` README | ✅ 已补 → **B12** | 结构保留判据；本项目异常处置继续保留 |
| ~~P5~~ | 手机视觉 token | fanhao `web/m/mobile.css` | ✅ 已补 → **B13** | 一手源结构断言；不照抄样式到工具台 |

> 12-01 收口：**五条待补全部补为离线判据**（P1→B8、模型包→B9、P2→B10、P3→B11、P4→B12、P5→B13）。当前 borrowed 13 条 / **pending 0 条** / forbidden 6 条。pending 清空有交代：`borrow_contract.json#pending_cleared_reason` 逐条点名去向，门禁据此核验（删交代或缺去向必红）。**已补≠真机通过**：每条的 live 项仍 `UNVERIFIED`。

## 5. 禁区 / 不借清单（借了会错配）

| 项 | 判决 | 原因 |
|---|---|---|
| kissqy / B 代 / 其它 fork 源码进底座 | 🔴 禁 | 用户「之前拷镜像就弄错了」；底座唯一 fanhao commit |
| 官方/B代 `robotctl` 命令链（`policy add` / `policy load` / `monitor` / `health`）跨线照抄 | 🔴 禁 | 路① R17→V167 中控**根本没有 robotctl 命令**（B5 §4 三义消歧）；跨线即错配 |
| microai-lab Studio / 陆吾 UNO Q 9527 / Arduino App Lab 的源码与端口 | 🔴 禁 | 官方 XL330 线 / 另一硬件线，与路①不同线；只借边界契约不借实现 |
| `--no-camera` / `--no-tof` 裁剪 flag | 🔴 禁 | 订正㉑ 相机+ToF 必需不可砍 |
| `banana_pcb_locker` / `power_support` 照打 | 🔴 禁 | 订正㉕ 取电改人人 HUB；几何 `INCONCLUSIVE_DIMENSION` 待卡尺 |
| 把 fanhao `web/m` 浅色 iOS 卡片风强加给工具台 | 🟡 不照抄 | 项目定性硬件监控台、用户明确「不要那么多卡片块」；方向互证不等于照搬样式 |

## 6. 可核验：单一权威 + 门禁 + 负对照

- 单一权威：`.workbuddy/scripts/md-console/borrow_contract.json`（底座锚点 + borrowed/pending/forbidden 三清单）。
- 门禁：`.workbuddy/scripts/md-console/md_borrow_contract.py`，`check` / `--json` / `selftest`。
- 硬断言：① `layer=code` 条目数=0；② 底座 commit/remote 与锚点逐字段相等；③ 每条 borrowed 有 `source`+`what`+`adopted_as`+`boundary` 且 `adopted_as` 文件存在；④ pending 不得标 `adopted_as`；⑤ forbidden 每条有 `verdict`+`why`；⑥ 集合数与实体逐项相等（不写死计数）；⑦ 负对照：改坏任一防线必红。
- 接入工具台：`tool_registry.json` 增 `borrow` 组，`checklist` 邻位，可网页运行。

## 7. 验证边界（不冒充真机验收）

- 本轮只固化契约与门禁，**不改 fanhao 基线一个字节**、不部署到板（板离线，U01 未解）。
- `live_hardware_accessed=false`、`ship_verdict=NOT_SHIPPABLE` 不变；fanhao Studio 真机端到端、卸力回执、模型包、手柄配对全部 `UNVERIFIED`。
- 门禁全绿只证明「契约结构自洽 + 逐条有出处/落地」，不证明任何真机能力。

## 7·补、live 真机项联调链（2026-12-01）

- 新增 `md_live_verify.py`：P1–P5 的 live 项统一联调器（`check` / `run L1..L5` / `selftest`）。补的是**可执行联调链**，不是真机通过。
- 安全边界：默认只读 dry-run；唯一写操作 `robot.relax` 必须 `--apply` 且前提全绿；口令只走 `MD_SSH_PASS` 一次即删、不进 argv/文件/日志；主机指纹经 AST 从 `md_record_robotd.py` 单一权威读取。
- 前提门禁：board（TCP22 + hostkey）、adb、venv、repo。前提不满足恒 `PRECONDITION_FAIL` + `live_verdict=UNVERIFIED`，rc=1。
- 五条判据一律 import 已有离线判据的同一函数（不在联调器内重写判定）；一手 RPC 方法名/回包字段取 fanhao `estop.py`/`fake_robotd.py`/`record_robotd.py`，不自造 wire 字段。
- 真跑结果：board=false、adb=false ⇒ 四条 UNVERIFIED；L4 仓库实扫 PASS（非板在线）。`selftest` 14/14 含前提改坏/不写/披露不冒充/空仓库/口令/needs 元负对照。
- 契约 JSON 新增 `live_verification` 段记录上述状态；工具台 borrow 组加 live_check/live_l4_scan/live_selftest（写操作类不入网页可点）。

## 8. 一手来源

- `.upstream/studio-baseline/SOURCE_ANCHOR.md` + `software/studio/README.md` + `software/studio/deploy/INSTALL.md`
- `docs/active/microduck-Studio借鉴与路①部署链线别契约-2026-11-11.md`（B1–B11 不变量，带逐条出处）
- `docs/active/microduck-Studio手机中控借鉴核证-2026-11-19.md`（`/m` `app.js`/`mobile.css` 逐行）
- `docs/active/microduck-rosclaw与OpenMicroDuck借鉴调研-2026-11-23.md`（ros-claw + OpenMicroDuck 全树一手）
- `docs/active/microduck-验证层级标注-借鉴awesome清单-2026-11-18.md`
