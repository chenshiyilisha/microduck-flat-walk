# 5-seed 可定论判决：完整逻辑规范（2026-12-19）

_权威实现：`microduck-software/tools/gate_sym_pilot.py` v2。本文逐行对照实现，是预注册的逻辑快照。_
_配套：诊断与预注册背景见 `microduck-对称增强err_yaw离群诊断与可定论判决-2026-12-19.md`。_

## 0. 一句话

对同一配方下 aug / ctl 两臂各 N 个 train seed 的 eval 数据，先按固定阈值判一个核心
verdict（PASS/FAIL），再用**留一法（leave-one-out）**检验这个 verdict 是否依赖某一个
checkpoint；依赖 ⇒ `UNDETERMINED`（不硬判），不依赖 ⇒ 采纳核心 verdict。
**阈值一个都没改，err_yaw 没有因为看到红就被移出门。**

## 1. 输入与产物

| 项 | 值 |
|---|---|
| 输入 | `EVID_DIR`，内含 `{aug,ctl}_s{seed}/eval.json` |
| seed 集合 | 默认 `(7, 11, 22, 42, 101)`，`--seeds 11,22,42` 可覆盖（复判旧数据） |
| eval 必读字段 | `speed.vx_mean`、`official_metrics.error_vel_xy`、`official_metrics.error_vel_yaw` |
| 完整性字段 | 文件 sha256[:16]、`plant` 指纹 |
| 产物 | verdict JSON（`--json-out`）+ 退出码 |

## 2. 数据流总览

```
eval.json × 2臂×N seed
   │
   ▼
[Stage 1] load_arm     逐臂逐 seed 读 3 指标 → mean / CV / median / MAD / per_seed
   │
   ▼
[Stage 2] judge        核心判决：S3 完整性 → S1 方差 → S2 不退化 → PASS/FAIL
   │
   ▼
[Stage 3] judge_conclusive   留一法：剔任一 seed 重判 → 看 verdict 是否翻转
   │
   ▼
[Stage 4] final verdict + 退出码
```

## 3. Stage 1 — `load_arm`：加载与指标计算

对每个 seed `s`，读 `{arm}_s{s}/eval.json`，提取三个指标：

- `vx = speed.vx_mean`
- `err_xy = official_metrics.error_vel_xy`
- `err_yaw = official_metrics.error_vel_yaw`

同时记录该文件 sha16（完整性用）与 `plant` 指纹（完整性用）。

对每臂每个指标 `m ∈ {vx, err_xy, err_yaw}` 计算：

| 量 | 公式 | 用途 |
|---|---|---|
| mean | `mean(vals)` | 判据（S2）+ 诊断 |
| CV | `pstdev(vals)/mean × 100%` | **判据（S1）**，population std |
| median | `median(vals)` | 仅诊断 |
| MAD | `median(|v − median|)` | 仅诊断 |
| per_seed | `{seed: value}` | 仅诊断 |

> **关键**：CV 用 `pstdev`（总体标准差），不是样本标准差。这是 v1 就定下的口径，v2 沿用。

## 4. Stage 2 — `judge`：核心判决

对给定 seed 集合 `seeds` 判一个核心 verdict。

### 4.1 阈值表（v1 → v2 逐字不变）

| 阈值 | 值 | 含义 |
|---|---|---|
| `cv_ratio_max` | 0.95 | aug CV ≤ 0.95×ctl CV 才算方差下降 |
| `vx_floor` | 0.95 | aug vx ≥ 0.95×ctl vx |
| `err_xy_ceil` | 1.05 | aug err_xy ≤ 1.05×ctl err_xy |
| `cv_min_pct` | 0.3 | ctl CV 低于此视为数值噪声，方差门不适用 |

指标集合固定 `METRICS = (vx, err_xy, err_yaw)`，**err_yaw 在内，不可移除**。

### 4.2 S3 完整性（前置门，红则直接返回）

| 门 | 条件 |
|---|---|
| `S3_complete` | 两臂 seed 集合都 == 给定 `seeds` |
| `S3_disjoint` | 两臂文件 sha 集合无交集（防"同一份 eval 当两臂"自证） |
| `S3_plant` | 所有 plant 指纹恰好 1 个 |

任一不满足 → `INTEGRITY_RED`，**不做 S1/S2**。

### 4.3 S1 方差下降（目标轴）

对每个 `m ∈ METRICS`：

```
applicable = ctl.CV[m] >= 0.3
passed[m]  = (aug.CV[m] <= 0.95 * ctl.CV[m])  if applicable else None
```

- `S1_variance = all(passed[m] is not False)` —— `None`（不适用）**不否决**，只有明确 `False` 才否决。
- `S1_at_least_one = any(passed[m] is True)` —— 至少一个指标真正降了方差。

### 4.4 S2 性能不退化

```
S2_vx     = aug.vx_mean     >= 0.95 * ctl.vx_mean
S2_err_xy = aug.err_xy_mean <= 1.05 * ctl.err_xy_mean
```

### 4.5 核心 verdict

```
core_verdict = PASS  if all(gates) else FAIL
```

`gates` = {S3_complete, S3_disjoint, S3_plant, S1_variance, S1_at_least_one, S2_vx, S2_err_xy} 全部。

## 5. Stage 3 — `judge_conclusive`：可定论判定（LOO）

### 5.1 "可定论"的操作化定义

> 完整 seed 集合的核心 verdict，必须与"逐一剔除任意一个 seed 后重判"的 verdict **全部一致**。
> 任一剔除导致 verdict 翻转 ⇒ 该 verdict 由单个 checkpoint 决定 ⇒ `UNDETERMINED`。

### 5.2 算法

```
full = judge(seeds)

if full.verdict == INTEGRITY_RED:      # 早退 1
    return UNDETERMINED, reason="integrity red before LOO", loo={}

if len(seeds) < 5:                      # 早退 2
    return UNDETERMINED, reason="need >=5 seeds for LOO", loo={}

for s in seeds:
    subset = seeds - {s}                # 两臂同时剔除同一个 seed（配对）
    loo[s] = judge(subset)              # 阈值不变，seed 数变 4

verdicts   = [full.verdict] + [loo[s].verdict for s in seeds]
conclusive = (len(set(verdicts)) == 1)  # 全部相同
final      = full.verdict if conclusive else UNDETERMINED
```

### 5.3 三个早退/分支的语义

| 分支 | 条件 | 结果 | 理由 |
|---|---|---|---|
| 完整性红 | `full == INTEGRITY_RED` | `INTEGRITY_RED`(3) | 数据本身坏了，修数据管线；与"结论不稳"是不同失败类 |
| 样本不足 | `len(seeds) < 5` | `UNDETERMINED`(4) | 单点占权重过大（3 seed 时 1/3），无法做 LOO |
| LOO 翻转 | 任一 `loo[s].verdict != full.verdict` | `UNDETERMINED` | 单个 checkpoint 决定结论 |
| LOO 全一致 | 全部相同 | 采纳 `full.verdict` | 结论对任何单点剔除稳健 |

## 6. Stage 4 — 最终 verdict 与退出码

| final | 退出码 |
|---|---|
| PASS | 0 |
| FAIL | 1 |
| INTEGRITY_RED | 3 |
| UNDETERMINED | 4 |

> **失败类分离（2026-12-19 查资料后定稿）**：退出码 3=数据坏了、4=数据完好但结论不稳，
> 是两种修复动作完全不同的失败类——不把 3 吞进 4。依据：BSD sysexits 用 `EX_DATAERR`
> 专表输入数据错误；vault CLI 规范明确"数据坏"与"命令用错"混为一谈会让排障浪费时间；
> agent-first CLI 约定把退出码当机器契约，调用方不解析输出即可按码分支；本项目自身
> `UNVERIFIED ≠ PASS`、`INCONCLUSIVE_*` 从不与"结论为假"合并。

## 7. 决策表（完整枚举）

| 场景 | full | LOO（N=5） | conclusive | final | 退出码 |
|---|---|---|---|---|---|
| 缺 seed / sha 重合 / plant 不一致 | INTEGRITY_RED | 不执行 | false | INTEGRITY_RED | 3 |
| 只给了 3 seed | 任意 | 不执行 | false | UNDETERMINED | 4 |
| 5 seed 全绿，剔任一仍全绿 | PASS | 5×PASS | true | **PASS** | 0 |
| 5 seed 全红，剔任一仍全红 | FAIL | 5×FAIL | true | **FAIL** | 1 |
| 5 seed 里一个 yaw 离群：full 红，剔掉它转绿 | FAIL | 含 ≥1 PASS | false | UNDETERMINED | 4 |
| 5 seed 里一个点撑起全绿，剔掉转红 | PASS | 含 ≥1 FAIL | false | UNDETERMINED | 4 |

## 8. 诊断量（读出但**不入**判据）

写入 verdict JSON 供人读，门绝不读它们：

- `aug/ctl.{m}_median`、`{m}_mad`、`{m}_per_seed`
- `S1_detail[m]` 内附 `aug_median / ctl_median / aug_mad / ctl_mad`

**用途**：诊断"方差是全体抬升还是单点离群"。实测 aug err_yaw 中位数 0.5604 < ctl 0.6882、
两臂 MAD 都仅 0.008 ⇒ 2/3 aug seed 更优、1/3 翻车，是真实跨 seed 方差而非野点。
**这条信息只解释现象，不改变门的输出。**

## 9. 诚信红线（明确不做的事）

1. 不因 err_yaw 红就把它从 `METRICS` 删掉 —— 那是事后改判据造假绿。
2. 不改任何阈值（§4.1 四值逐字锁定）。
3. 不挑 seed —— 新增的 7/101 是补训前固定的，不看结果。
4. 不让 median/MAD 参与判决 —— 只诊断。
5. 不做"删掉离群点再重算"的私下清洗 —— LOO 是**检验**稳健性，不是**改写**数据集。

## 10. 负对照矩阵（selftest，11 个全过：5 v1 + 6 v2）

| # | 对照 | 期望 | 验证性质 |
|---|---|---|---|
| 1 | aug CV 远低于 ctl | v1 PASS | 正例 |
| 2 | aug CV 高于 ctl | v1 FAIL + S1_variance 红 | 方差门有效 |
| 3 | aug vx 退化到 0.10 | v1 FAIL + S2_vx 红 | 不退化门有效 |
| 4 | 两臂用同一份 eval（sha 重合） | INTEGRITY_RED | 防自证 |
| 5 | aug 缺一个 seed | INTEGRITY_RED | 防不完整 |
| 6 | v2：3 seed 核心全绿 → **早退** | `loo={}` + reason 含 `need >= 5 seeds` + UNDETERMINED | 区分"样本不足"与"LOO 翻转"两条 UNDETERMINED |
| 7 | v2：3 seed 核心红（err_yaw 离群）→ 仍早退 | `loo={}` + reason 含 `need >= 5 seeds` + UNDETERMINED | 核心红也不许借早退硬判 FAIL |
| 8 | v2：5 seed 全绿且 LOO 全绿 | PASS + conclusive + `len(loo)=5` | 正例可定论 |
| 9 | v2：5 seed 全红且 LOO 全红 | FAIL + conclusive | **稳定 FAIL 也是定论**，不误判 UNDETERMINED |
| 10 | v2：5 seed 里一个 err_yaw 离群（13×） | full FAIL、loo[7] PASS、至少一个 loo≠full、reason 含 `LOO verdict flip`、UNDETERMINED | **核心：LOO 翻转路径**，与 #6/#7 早退 reason 不同 |
| 11 | v2：5 seed 缺一个 → 完整性红 | INTEGRITY_RED + `loo={}` | 退出码 3 不被吞进 4 |

**两条 UNDETERMINED 路径必须分开验证**（否则"3-seed 复判为何是 4"无从查证）：
- **早退型**（#6/#7）：`loo={}`，reason=`need >= 5 seeds`，因为样本不足根本不做 LOO。
- **翻转型**（#10）：`loo` 有 5 项，reason=`LOO verdict flip`，因为做了 LOO 且结论被单点翻盘。

**真实数据核查（2026-12-19，3-seed 复判）**：`verdict_3seed_reeval.json` 的 `loo={}`、
reason=`need >= 5 seeds...`、核心 `full=FAIL`（err_yaw CV aug 10.828% vs ctl 4.024%，
s22 单点 0.6948 拉高）——命中早退型 #6/#7，与本地改动无关。
额外用核心 `judge()` 对 3-seed 强做 2 点 LOO 子集：剔除 s11/s22/s42 后 verdict 全为 FAIL、
**不翻转**；但剔除 s22 后 err_yaw CV 从 10.828% 塌到 0.691%（逼近 0.3% 门槛），
证明 2 点 CV 口径失真，早退（不做 LOO）是正确设计，而非"会翻转才早退"。

## 11. 已决点与设计取舍

1. **退出码 3 vs 4 分离（已定稿，查资料后）**：完整性红保留 `INTEGRITY_RED`(3)，
   不被吞进 `UNDETERMINED`(4)。理由见 §6 引用；两者修复动作不同，必须机器可读地分开。
2. **LOO 用 4 点重判**：剔除后 CV 由 5 点变 4 点，数值口径略变；这里只比 verdict 是否翻转，
   不比数值相等，属预期。若要求"严格同口径"，可改为固定 5 点 + bootstrap，但会更复杂。

---

## 12. 正式 5-seed 判决（2026-12-19 完成，冻结 v2 逻辑，阈值未动）

补训 4 跑（seed 7/101 × 2 臂，1024 envs × 2000 iters，本地 4070，约 3h44m）全部完成。
10 份 eval 齐全且非空，S3 完整性全绿。用 `gate_sym_pilot.py --seeds 7,11,22,42,101` 出正式判决：

**`final = FAIL`，`conclusive = true`（退出码 1）** —— 可定论的 FAIL，非 UNDETERMINED。

| 项 | 结果 |
|---|---|
| full verdict | FAIL |
| S3_complete / disjoint / plant | true / true / true |
| S1_variance | **false**（唯一红） |
| S1_at_least_one / S2_vx / S2_err_xy | true / true / true |
| LOO（剔除 7/11/22/42/101） | 5 项**全 FAIL**，零翻转 |
| conclusive | true |

S1 三指标 CV（aug vs ctl）：

| 指标 | aug CV | ctl CV | 门(0.95×ctl) | passed |
|---|---|---|---|---|
| vx | 7.008% | 14.548% | 13.821% | ✅ |
| err_xy | 4.382% | 7.577% | 7.198% | ✅ |
| err_yaw | **12.065%** | 7.636% | 7.254% | ❌ |

新增 seed 实际 err_yaw：aug_s7=0.4878、aug_s101=0.6263；ctl_s7=0.6170、ctl_s101=0.5634。
此结果与此前 prescreen 用实际 aug 值做的预演（conclusive FAIL、无翻转）一致。

**语义澄清（不改判据，仅解释）**：唯一的红在 err_yaw 的 CV 比，不是绝对性能。
aug 的 err_yaw 中位数 0.5604 **低于** ctl 的 0.6353（绝对摆动更小），vx/err_xy 两轴 aug 的 CV 也都更低；
但 ctl 的 err_yaw 混有系统性转向（稳定走歪 → 跨 seed CV 被压到 7.6%），aug 是随机摆动 → CV 12.1%。
按 err_yaw 机制分解（见 `microduck-err_yaw机制分解-S1判据指标混淆发现-2026-12-19.md`），
S1 此红反映"aug 摆动幅度的跨 seed 方差未降"，不等价于"对称性增强整体失败"。
**严守红线**：未因 FAIL 换指标（osc_abs 口径会翻 PASS）或改阈值（0.95 未动）。

判决文件：`.workbuddy/evidence/sym-pilot-20261219/verdict_5seed.json`（11,498 B）。

---

_状态：门禁 selftest 11/11 过、全量门禁 59/59 ALL_PASS；5-seed 补训已完成，正式判决 **`FAIL`（conclusive，5 项 LOO 无翻转）** 已出并回填 §12。_
