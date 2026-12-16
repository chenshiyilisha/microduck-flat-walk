# MicroDuck 折叠姿态↔zero_raw 人工核对判据化（2026-12-16）

> 接着"站立行走准备"做。全程离线只读，零板写 / 零 intent / 零 torque / 零 HOME / 零 0x0B。
> `ship_verdict=NOT_SHIPPABLE` 不变；合成的 demo 证据不等于现场核对通过。

## 1. 缺口（一手）

状态卡 §0c（2026-12-15 18:50 只读体检）记录一个**未处理**发现：板上标定已非样机 2281/2176/1372/1599 指纹，`md_preflight_rezero` 端到端判 `NOT_MATCHED → NO_SAMPLE_FINGERPRINT -> CHECK_MANUAL_CALIB`（rc=2），打印「样机指纹未命中；不要盲目重校，先人工核对 zero_raw 与实物」。

但这一步此前**纯靠现场人肉眼**——没有任何判据把"实测折叠姿态 + 当前 zero_raw/direction"做成可复核的 go/no-go。这也是上一轮 `md_stand_walk_readiness_20261216.py` 的 R6 里 `sample_fingerprint: null`（UNVERIFIED）的来源。

现有工具的边界：
- `md_calib_forensics.py`：只判"是否样机指纹"（命中→要重校）；能算每关节角（`angle_report`），但不接收现场实测 raw 做核对。
- `md_rezero_offset_math_judge.py`：只判"0x0B 写后 offset 数学闭环" `(offset_after−(pre−target)) mod 4096 == 0`，是重校**之后**的判据。
- `md_preflight_rezero.py`：`CHECK_MANUAL_CALIB` 只是一行 no-go 提示。

## 2. 一手依据（逐字锚，selfcheck 真读源文件验证）

| 锚 | 真源 | 原文 |
|---|---|---|
| 角度公式 + 对上才上力 | fanhao375/microduck-replica `踩坑记录.md:181` | 「按 `角度 = (读数 − 零位) × 方向 × 2π/4096` … 算一遍各关节角度，跟实物姿势对上了才能上力。没对之前别点 HOME。」 |
| 容差 | 同文档 `:515` | 「…偏差超过 1°～2° 就重新校准。」 |
| 方向 | 同文档 `:138` | 「15 颗方向全取 −1」 |
| fold 基准语义 | `md_rezero_0x0b.py:711` | 「fold=摆官方折叠校成FOLD_TARGETS(TOML zero，fanhao推荐)」 |
| fold 目标 | 同文件 `:58-59` | `FOLD_TARGETS.update({22: 1025, 23: 1025, 12: 3071, 13: 3071})`，其余 2048 |
| 校准容差 | 同文件 `:52` | `CALIB_TOL = 2`（一手 server.py:497） |

**关键推论**：fold 基准下，0x0B 把当前折叠姿态校成 `FOLD_TARGETS` 并作为 TOML 的 `zero_raw`。因此正确的 zero 配置下，现场摆同一折叠姿态实测的 raw 应 ≈ zero_raw，用一手公式反算的每关节角 `θ=(raw−zero_raw)×dir×2π/4096 ≈ 0`。若 zero_raw 仍是样机值/坏值，θ 会显著偏离 0 甚至超机械包络。这与 `md_calib_forensics.stand_is_zero_conflict()`（折叠姿态 home 角应接近 0）的逻辑同源。

## 3. 判据

工具：`.workbuddy/scripts/microduck-stable-motion/md_calib_pose_verify_judge.py`

输入 `FOLD_POSE.json`：现场折叠实测 `observed_raw`（15 关节）+ 当前 `zero_raw` + `direction`（缺省按一手全 −1）。

| verdict | 条件 | 含义 |
|---|---|---|
| `FOLD_POSE_ZERO_CONSISTENT` | 15 关节齐、无幽灵 ID、basis=fold、未命中样机指纹、未超 ±100° 包络、全 \|θ\|≤2° | 折叠实测与当前 zero 配置**自洽**，可继续按执行单做（≠零位已校、≠可上力） |
| `FOLD_POSE_ZERO_MISMATCH` | 命中样机 2281/2176 指纹 ≥2 / 任一 \|θ\|>2° / 超 ±100° 机械包络 | 当前 zero 可疑，停，先按执行单重校；不要点 HOME/上力 |
| `UNVERIFIED` | 缺 raw / 缺 zero_raw / 关节数≠15 或有幽灵 ID / basis 非 fold / 坏输入 | Absent not evidence，不假判 PASS |

软提示：1°~2° 之间记 `theta_soft_warn=UNVERIFIED`（现场目视复核，不单独翻红，避免装配/打印件公差误伤）。

**诚实边界（恒 false，不随 verdict 变）**：`can_claim_zero_calibrated / stands / walks / pose_correct / can_power_on` 全 false。通过仅表示"折叠实测与当前 zero 配置自洽"，不等于零位已物理校正、不等于站得稳/走得动、不等于可上力/HOME。现场仍须目视 + 按执行单操作。

## 4. 自检与证据

- 自检 **13/13 ALL_PASS**：6 个一手锚 **真读源文件验证**（抹掉/改动一手文件即 FAIL，非 `bool(needle)` 假自检）+ 6 负对照（角度超阈、样机指纹、缺 raw、非 fold、全 2048 错 zero、claims 恒 false）。
- 证据 `.workbuddy/evidence/calib-pose-verify-20261216/` 三份：`demo-clean.json`（CONSISTENT）、`demo-sample-fingerprint.json`（MISMATCH）、`demo-broken-angle.json`（MISMATCH）。全部标 `input_source=SYNTHETIC_DEMO_NO_BOARD`——板不可达、无人摆折叠姿态，无现场实测 raw，**仅验证判据逻辑，不冒充现场核对通过**。
- 门禁 §4.164、台账 `calib-pose-verify-20261216`、CLI 66/66、MCP 45/45 不变、Skill 两文件同步。

## 5. 现场使用（板在线 + 人到板旁时）

1. 先做状态卡 §1 恢复门禁（SSH 指纹锚 + `robotctl health` + 电压 ≥7.2V）。
2. 摆官方折叠姿态（趴平、膝贴大腿舵机、头颈摆正），读 15 关节当前 raw。
3. 从板上 `/etc/robot/feetech-ft5/hd1910-calibration.toml` 取当前 `zero_raw` / `direction`。
4. 组 `FOLD_POSE.json`，跑本判据：
   - `FOLD_POSE_ZERO_MISMATCH` → 不要上力/HOME，按重校执行单先 0x0B；
   - `FOLD_POSE_ZERO_CONSISTENT` → 作为"人工核对"的辅助证据，仍须目视确认后按执行单继续；
   - `UNVERIFIED` → 补齐数据再判。
5. 全程 AI 零写板；0x0B 断电回读断 SSH、走路人扶推摇杆都由现场人执行。

## 6. 边界

本判据是"人工核对"的辅助证据，不产生任何物理结论；三项物理效果（零位/站立/走路）仍 UNVERIFIED。板当前 ping 3/3 全丢、不可达，本轮未连板、未加载策略、未上力。`ship_verdict=NOT_SHIPPABLE`。
