# MicroDuck 低电提示状态机回归守卫：源码锚定判据

日期：2026-12-12
性质：离线、零板写、零 intent、零 torque、零重训。`ship_verdict=NOT_SHIPPABLE` 不变。
触发：用户「继续」→ 盘点出低电提示虽已刷机，但统一门禁此前**没有任何状态机守卫**，未来改 `main.rs` 删一个分支门禁抓不到。补齐这块。

---

## 1. 问题：已刷机的低电逻辑缺少回归守卫

2026-12-12 早些时候已给 robotd 加入低电量**早期提示**（早于 6.6V 保护的 `alarm` 声音），交叉编译并刷入 `/opt/robot/fanhao/robotd`（sha `aeeb9abd…`），Rust 侧有三个单元测试、刷后有只读核验（`POSTFLASH_OK`）。但统一门禁 `selftest_all.sh` 里没有判据守护这段状态机——只要有人未来改 `main.rs`（改系数、删冷却分支、换 Alarm 标签、删单测），门禁仍然全绿，低电提示就静默退化。

本轮做的是一个**源码锚定 + 行为规格复验**的门禁判据，把这段逻辑钉死。

## 2. 三层判据（`md_low_battery_warn_judge.py`）

### 层 1 — 源码锚定（防字节级漂移）
- `main.rs` sha256 必须 = `92f923566967b55f…`（打了低电补丁的源文件）；
- `model.rs` sha256 必须 = `98108bb15b9930c70…`（电量常量源）；
- 18 个关键源码片段必须在场，覆盖每一条规则：阈值常量定义、0.25/0.35 系数、60s 冷却、`!volts.is_finite() || volts <= 0.0` 未知电压 no-op、`never_warned == u64::MAX`、`saturating_sub >= cooldown`、`Emit`/`Clear`/迟滞 `None` 三分支、`SoundTag::Alarm`、三个单测名。
- 任一缺失 → `LOW_BATTERY_WARN_ANCHOR_FAIL`。

### 层 2 — 阈值派生（防硬编码漂移）
从 `model.rs` 实时解析 `BATTERY_EMPTY_V=6.6` / `BATTERY_FULL_V=8.2`，用源码里的 0.25/0.35 系数**复算**出 7.00V / 7.16V，并校验 `empty < warn < clear < full` 的顺序。不信任手写死的 "7.00"——系数或电量常量被改、但 sha 又恰好被合法更新时，这层兜底。

### 层 3 — 行为规格真值表（防逻辑自相矛盾）
用 Python **复刻** `low_battery_warn_step()`，跑 14 个 case 覆盖全部分支：

| 场景 | 输入 (V, active, last, now) | 期望 action |
|---|---|---|
| 恰好阈值首次触发 / 低于阈值触发 | 7.00 / 6.80, false, MAX, 100 | Emit |
| 持续低电不重复 | 6.80, true, 100, 101 | None |
| 迟滞带保持 | 7.08, true, 100, 102 | None |
| 恰好/高于清除阈值 | 7.16 / 7.50, true | Clear |
| 未激活时清除无动作 | 7.50, false | None |
| 冷却期内(59s)阻断重触发 | 6.90, false, 100, 159 | None |
| 冷却到期(60s)允许重触发 | 6.90, false, 100, 160 | Emit |
| 0 / 负 / NaN / inf 电压 | 各类, true, 42, 500 | None（状态不变） |
| 从未报警落在迟滞带 | 7.05, false, MAX, 10 | None |

任一行不符 → `LOW_BATTERY_WARN_SPEC_FAIL`。

**诚实边界**：层 3 执行的是 Python 复刻的**规格**，不是 Rust 二进制。它证明的是"规格自洽 + 源码仍与规格一致（靠层 1+2）"，**不证明运行中的固件真的走过这条路径**。当前板压 7.86V 未触发，真实低电压听感仍 `UNVERIFIED`（需可控电源/独立拍板）。

## 3. 负对照（9/9 自检）

自检用内存里的源码文本做单点变异，每次必须变红：系数 0.25→0.45、删未知电压分支、删冷却门、`SoundTag::Alarm`→`Coo`、删单测、model 常量漂移（sha 未同步→ANCHOR_FAIL / sha 已同步→SPEC_FAIL）、sha 漂移。三个 verdict 分支（OK / ANCHOR_FAIL / SPEC_FAIL）都被独立测到，不是只测"能过"。

## 4. 证据与固化

- 真判：`.workbuddy/evidence/low-battery-warn-judge-20261212.json` → `LOW_BATTERY_WARN_OK`，18/18 锚点、14/14 行为 case、阈值 7.00/7.16/60s。
- 工具台账新增 `low-battery-warn-judge`（第 49 个工具，access=offline）。
- 统一门禁新增 §4.92（selftest 9 + 真判 1 = 10 判据），判据总数 2240 → 2250。
- 用户级 Skill `microduck-toolbox/SKILL.md` 与 `references/tools.md` 已同步。

## 5. 结论与边界

- 低电提示的状态机从此有了门禁级回归守卫：改坏任一规则，全量门禁变红。
- `LOW_BATTERY_WARN_OK` **不等于**真实低压会响——它只是源码逻辑与规格的一致性证明。物理触发/听感仍需可控电源验证。
- 全程离线：零板写、零 intent、零 torque、零重训、零 git 提交；`ship_verdict=NOT_SHIPPABLE` 不变。
