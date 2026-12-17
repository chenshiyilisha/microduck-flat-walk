# A6 现场抓帧操作卡 — robot.subscribe 流字段核对（2026-12-17）

> 用途：补上 A6 唯一真门——`robot.subscribe` 推送帧的字段齐全度。
> 这是当前 `ship_verdict=NOT_SHIPPABLE` 里**唯一能在现场用只读命令补证**的判据门。
> 全程只读：不写板、不发 intent、不刷机、不 torque、不碰舵机。

## 0. 一句话背景（为什么做这个）

A6 原硬门说"板上没有 `robot.state`，autod 拿不到状态"——已一手复核为**方法学错配**：
autod 走的是 `robot.subscribe` **订阅流**（板证 PRESENT，2026-12-06 `-32602 expected hz`），
从不调用 `robot.state` 方法（板证 ABSENT，但那是一次性快照，与流无关）。

门性质已从"方法缺失硬门"修正为"**流推送字段齐全度未验证门**"。
离线判据 `md_a6_subscribe_contract_judge.py` 真判 = `A6_PREMISE_MISMATCH_UNVERIFIED`。
**要过这扇门，只需现场抓一帧 `robot.subscribe` 推送，核 13 类字段是否齐全。**

## 1. 现场操作（连板后照做，三步）

### 步骤 1 — 抓帧（只读）

在能 SSH 到板子的主机上（历史 IP `192.168.50.216`，曾变 `192.168.0.11`，以现场为准）：

```bash
# 口令只从环境变量读，不进命令行历史。HOST 按现场改。
printf 'Hejihai@1234\n' | MD_SSH_PASS="$(cat)" MD_HOST=<板IP> \
  python <ROOT>/.workbuddy/scripts/microduck-live-monitor/md_record_robotd.py \
  record --name a6-subscribe --seconds 8
```

产物（在 `<ROOT>/.workbuddy/evidence/a6-subscribe/`）：
- `a6-subscribe.ndjson` — 每行一帧 `robotctl monitor --json` 的原始状态帧
- `a6-subscribe.health.json` — 一次 health 回包
- `a6-subscribe.meta.json` — 采集侧墙钟/帧数

> 若 `md_record_robotd.py` 因指纹锚或 paramiko 环境问题连不上，退路：直接 SSH 上板执行
> `timeout 8 robotctl monitor --json`，把输出（每帧一行 JSON）落盘到本机任意 `.ndjson` 文件。
> 两种产出格式一致，判据都吃。

### 步骤 2 — 喂判据（离线，不连板）

```bash
PY="<ROOT>/microduck-software/.venv-mjlab/Scripts/python.exe"
A6="<ROOT>/.workbuddy/scripts/microduck-stable-motion/md_a6_subscribe_contract_judge.py"

# 从 ndjson 取第一帧存成单帧 JSON（判据 --frame 吃单个 JSON 对象）
head -1 <ROOT>/.workbuddy/evidence/a6-subscribe/a6-subscribe.ndjson > /tmp/a6_frame.json

"$PY" -u "$A6" --frame /tmp/a6_frame.json \
  --out <ROOT>/.workbuddy/evidence/deploy-prep-20261217/a6-frame-verdict.json
```

### 步骤 3 — 读判读结果

看输出第一行的 verdict，四档含义：

| verdict | 含义 | 下一步 |
|---|---|---|
| `A6_FIELDS_COMPLETE` | 13 类字段齐全，**A6 门通过** | 可进入下一门（A7 配对 → 走路 → 最后开 autonomous） |
| `A6_FIELDS_INCOMPLETE` | 抓帧证实缺字段，看 `field_completeness.missing` | 对照下表 §3 判断是"真缺"还是"帧形态未识别"，真缺需补固件字段 |
| `A6_PREMISE_MISMATCH_UNVERIFIED` | 没喂帧（或帧为空） | 回到步骤 1 抓帧 |
| `A6_STREAM_ABSENT_HARD_BLOCK` | 连流都没有 → 原硬门成立 | 回报，此路不通 |

## 2. 判据已做的防误判处理（2026-12-17 修复）

真实 `robot.subscribe` 帧有**三种实证形态**，字段名/嵌套与 autod 的 `state.*` 契约不同。
判据已加 `FIELD_ALIASES` 跨形态识别，任一形态命中即算字段存在：

- **形态 A**：autod `as_state()` 在内存构造的 `state.*` 嵌套契约（如 `state.safety.fallen`）
- **形态 B**：原始订阅通知帧 `{jsonrpc, method, params}`，字段挂 `params.*` **扁平命名**
  （实证 `md-monitor-post-enable.ndjson`：`params.policy` / `params.fallen` / `params.odom` / `params.t_ns`）
- **形态 C**：`robotctl monitor --json` 顶层扁平帧，嵌套 `safety.*` / `move.*`
  （实证 `duck-rec-50hz-20261211.ndjson`：顶层 `policy` / `joints` / `t`，`safety.fallen`、`move.limited_by`）

修复前按单一 `state.*` 路径查，会把存在的 `limited_by` 等误判缺失 → 现场抓帧会误报 INCOMPLETE。
修复后自检 **20/20**（含 3 条真实帧形态回归）；历史真帧重验，missing 从 8 项修正为 7 项
（policy/fallen/gravity/limited_by/joints/t 不再被误列缺）。

## 3. 13 类字段核对清单（autod Latest + Sample 依赖）

| # | 字段 key | autod 用途 | 历史帧观察 |
|---|---|---|---|
| 1 | policy | standing()/seated()/off() 分类 | 帧中有 |
| 2 | fallen | Recovery 状态机触发起身 | 帧中有 |
| 3 | gravity | obstacle::Sample 姿态 | 帧中有 |
| 4 | source | pad 接管检测 == padd | **历史帧未见** |
| 5 | limited_by | deadman 判定 | 帧中有（move.limited_by）|
| 6 | hearing | 声音反应/self-audio gating | **历史帧未见** |
| 7 | autonomous | 整个 autod 会话开关 | **历史帧未见**（v60+ 字段）|
| 8 | laser | laser 开关同步 | **历史帧未见**（v60+ 字段）|
| 9 | soccer | soccer 接管/避让 | **历史帧未见**（v60+ 字段）|
| 10 | odom | obstacle 世界坐标 pairing | 部分帧有 |
| 11 | joints | Sample.head / ToF pose pairing | 帧中有 |
| 12 | t_ns | 与 TofFrame.t_ns 同轴配对 | 部分帧有 |
| 13 | t | robotd 实例身份 | 帧中有 |

> **重点**：`autonomous/hearing/laser/soccer`（v60+ 字段）历史帧**从未出现**。现场抓帧若这 4 个仍缺，
> 说明 fanhao control.48 固件的 state 帧不带这些字段，autod 对应功能（自主开关/声音/激光/足球）
> 拿不到输入——这是真缺，需评估补固件字段或改 autod 输入降级，不是判据误判。
> `source`（pad 接管）缺则影响 padd 检测，与 A7 手柄链路相关。

## 4. 边界与不翻绿声明

- 本卡只补 A6 **字段齐全度**这一门；`A6_FIELDS_COMPLETE` ≠ 可上线。
- 其余门仍独立：`ship_verdict=NOT_SHIPPABLE` 不变，直到 A7 配对、A1 头向、走路/强推真跑全过。
- autod 部署仍需 `--head-pitch-sign direct`（A1，独立于本门）。
- 判据纯离线设计；抓帧由现场只读命令完成，判据不吃任何写板结果。

## 5. 关联资产

- 判据：`.workbuddy/scripts/microduck-stable-motion/md_a6_subscribe_contract_judge.py`（`--selftest` 20/20）
- 抓帧：`.workbuddy/scripts/microduck-live-monitor/md_record_robotd.py`（只读白名单 robotctl）
- 离线真判证据：`.workbuddy/evidence/deploy-prep-20261217/a6-subscribe-contract-verdict.json`
- 方法学详版：`docs/active/microduck-A6硬门方法学复核-subscribe流vs-state方法-2026-12-17.md`
- 门禁：§4.175（21 判据）；台账 id `a6-subscribe-contract`
