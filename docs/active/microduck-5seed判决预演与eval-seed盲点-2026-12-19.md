# MicroDuck 5-seed 判决预演 + eval seed 盲点审计（2026-12-19）

> 补训（s7/s101）空档的离线研究。四条线全选，本文先落前两条（判决预演、eval seed 盲点）。
> 全程只读真实 3-seed 证据 + 注入假设值，**不占 GPU、不写板、不改任何判据阈值**。
> `ship_verdict=NOT_SHIPPABLE` 不变。**PRESCREEN ≠ 真实判决**。

## 0. 一句话

用真实 3-seed 为底注入假设的 s7/s101，跑冻结的 v2 判决做敏感性地形图：
**只要新增 aug seed 的 err_yaw 落在 aug 正常簇（0.55–0.60），s22 离群就可能决定 verdict → UNDETERMINED；
落在 0.50 或 ≥0.65 则结论稳定 FAIL。** 同时发现一个方法学坑：把 ctl 新增 seed 钉在均值会
人为压低 ctl CV（4.29%→3.12%），把 UNDETERMINED 区域从 3 格缩到 1 格——**预演的假设本身能左右结论**。

## 1. 方向① 5-seed 判决预演

### 1.1 脚本与产物
- `tools/prescreen_5seed.py`（selftest 3 对照全过）。直接 import `gate_sym_pilot.judge_conclusive`，
  阈值一个没改；底数据是真实 `sym-pilot-20261219/{aug,ctl}_s{11,22,42}/eval.json` 逐字节读。
- 注入的 s7/s101：aug 三指标 = 假设（扫 err_yaw 0.50–0.70 网格，vx/err_xy 取 aug 3-seed 均值）；
  ctl 默认从真实 ctl 3-seed 经验值抽样（`--ctl-mode sample`，保留自然方差）。
- 证据：`.workbuddy/evidence/sym-5seed-prescreen-20261219/terrain_sample.json` / `terrain_mean.json`。

### 1.2 地形图（sample 模式，25 格）
行=假设 aug_s7 yaw，列=假设 aug_s101 yaw。格内 `C`=conclusive、`U`=UNDETERMINED，冒号后是 LOO 翻转的 seed。

```
 s7\s101 |  0.50 |  0.55 |  0.60 |  0.65 |  0.70
    0.50 | FC: - | FC: - | FC: - | FC: - | FC: -
    0.55 | FC: - | FU: 22| FU: 22| FC: - | FC: -
    0.60 | FC: - | FU: 22| FC: - | FC: - | FC: -
    0.65 | FC: - | FC: - | FC: - | FC: - | FC: -
    0.70 | FC: - | FC: - | FC: - | FC: - | FC: -
```

- **全部 25 格 full verdict = FAIL**：err_yaw 门本身在真实数据下就是红的（aug CV 9–13% vs ctl 4.29%，
  gate=0.95×ctl≈4.08%），新增 seed 改不了这个基本面。
- **3 格 UNDETERMINED**（0.55/0.55、0.55/0.60、0.60/0.55）：这几个点 aug CV 降到接近 ctl，
  剔掉 s22 后 err_yaw 门转绿 → LOO 翻转 → 单点决定结论。这正是 s22 离群机制的再现。
- **22 格 conclusive FAIL**：新增 seed 落在 0.50（更低）或 ≥0.65（更高）时，s22 不再是唯一决定点，
  结论稳定 FAIL。

### 1.3 关键发现：ctl 假设偏置（方法学坑）
同一个脚本，`--ctl-mode mean`（把 ctl 新增 seed 钉在均值）时：
- ctl err_yaw CV 被压到 **3.117%**（sample 模式是 4.294%）
- UNDETERMINED 区域从 **3 格缩到 1 格**（只剩 0.55/0.55）

根因：CV 是 `pstdev/mean`，把两个新点钉在均值直接削掉 ctl 的离散度，`0.95×ctl CV` 门槛跟着降，
aug 更难达标。⇒ **预演里任何"钉住某臂"的简化都会系统性地把结论推向 FAIL**。
这也是为什么 selftest 特意用 mean 模式（fixture 可控），而真实数据用 sample（保留自然方差）。

### 1.4 对真实判决的预测（明确标注为 PRESCREEN）
- 补训 s7/s101 的 aug err_yaw 若落在 **0.55–0.60**：真实判决很可能是 **UNDETERMINED**（s22 单点决定），
  届时不该硬判 FAIL。
- 若落在 **0.50 或 ≥0.65**：真实判决大概率是 **conclusive FAIL**，可定论不达标。
- 无论哪种，**full verdict 都倾向 FAIL**（err_yaw 门基本面红）。若真实判决出 PASS，要回头查
  ctl s7/s101 是否带了异常大的方差把 gate 抬高了——那本身也是需披露的现象。

## 2. 方向② eval seed 单一性盲点审计

### 2.1 事实
所有 6 组原始 eval 的 `seed` 字段都是 **11**（诊断阶段发现）；补训脚本 `run_sym_pilot_ext.sh`
和评估脚本也都写死 `--seed 11`。即：**每枚 checkpoint 只在一个 eval seed 上采一次样**。

### 2.2 已有诊断数据（2026-12-19 早先跑的）
对 `aug_s22`（离群点）和 `aug_s11`（正常点）各换 3 个 eval seed（3/29/77）重测：

| checkpoint | es=3 | es=29 | es=77 | spread |
|---|---|---|---|---|
| aug_s22（离群） | 0.7166 | 0.6677 | 0.6551 | **0.0615** |
| aug_s11（正常） | 0.5555 | 0.5550 | 0.5491 | **0.0064** |

- 离群点跨 eval seed 的摆动（0.0615）是正常点的 **9.6 倍**。
- s22 的 err_yaw 始终 0.65–0.72，s11 始终 0.55 附近——**这是 checkpoint 真差异，不是评估噪声**
  （早先已定论）。但离群点的评估采样噪声本身也显著更大。

### 2.3 与方向①的耦合（重要）
方向① 的 ctl 假设偏置和这里同源：CV 判决对"同一枚 checkpoint 用哪个 eval seed 采样"敏感。
当前 gate 把每次 eval 的单个 seed 读数当作该 checkpoint 的固定值，不做 eval-seed 维度的方差估计。
- **风险**：若某枚 checkpoint 恰好在 seed=11 上采到偏高值（如 s22 的 0.69），会被当成真实偏移；
  换 seed 可能回到 0.66。在 5-seed 判决里，这种采样噪声会被当成 seed 间方差。
- **边界**：本轮只诊断、**不改判据**（预注册红线：阈值与判决流程已冻结）。
  真实 5-seed 判决仍用现有流程；eval seed 多样性只能作为后续 v3 的候选改进，需独立预注册。

### 2.4 结论
- eval seed 单一性**不推翻**已有诊断（s22 是 checkpoint 真差异，换 seed 仍离群）。
- 但它给 CV 注入了**非对称噪声**：离群 checkpoint 的采样标准差是可信 checkpoint 的 ~10 倍，
  而 gate 对此一无所知。这是已知、已披露的仪器局限，不是本次能修的 bug。

## 3. 边界与不变项
- 全部注入值显式标注 ASSUMED，不冒充真实补训输出；真实判决以补训完成后的 `verdict_5seed.json` 为准。
- 未改 `gate_sym_pilot.py` 任何阈值、未改判决流程、未改任何工具的 eval seed 设置。
- `prescreen_5seed.py` 只读真实 eval.json、只写临时目录与证据 JSON，零硬件 I/O。
- `ship_verdict=NOT_SHIPPABLE` 不变。
