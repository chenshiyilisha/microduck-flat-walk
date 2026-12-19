# 对称增强 err_yaw 单点离群：诊断 + 可定论判决（2026-12-19）

_状态：预注册已落、诊断已完成、5-seed 补训完成，正式判决已回填 §4：**`FAIL`（conclusive，5 项 LOO 全 FAIL 无翻转）**。_

## 1. 问题

`sym-pilot-20261219` 6 跑（2 臂 × 3 train seed）预注册门 **FAIL**，唯一红在
`S1_variance` 的 `err_yaw`：aug CV 10.8% > ctl CV 4.0%（要求 aug ≤ 0.95×ctl）。
vx / err_xy 方差都降约 40%，S2 不退化全过。3 个 aug seed 的 err_yaw：

| seed | 11 | 22 | 42 |
|---|---|---|---|
| err_yaw | 0.5527 | **0.6948** | 0.5604 |

`s22` 一个点占 1/3 权重，把 mean 和 CV 都拉爆。问题是：这是噪声、真差异、还是坏点？
**不能因为看到红就把 err_yaw 从 METRICS 里删掉**——那是事后改判据造假绿。

## 2. 诊断（已完成，证据：`diag_evalseed/`）

对 `aug_s22`（离群）和 `aug_s11`（正常）两枚 checkpoint 各换 3 个 eval seed 重测
（3/29/77，其余仪器不变：32 env × 8s，plant hd1910_kp8，cmd vx=0.4）：

| checkpoint | es=3 | es=29 | es=77 | spread |
|---|---|---|---|---|
| aug_s22 | 0.7166 | 0.6677 | 0.6551 | 0.0615 |
| aug_s11 | 0.5555 | 0.5550 | 0.5491 | 0.0064 |

**结论：s22 的 err_yaw 高是 checkpoint 真差异，不是评估采样噪声。**
同一枚 ckpt 换 eval seed 稳定在 0.65–0.72；s11 稳定在 0.55 附近；两枚 ckpt 相差
0.13 >> 各自 spread。且 s22 的 32 env 内 yaw 误差 std 仅 0.077（一致性偏高，
不是单 env 炸裂）。

补充诊断（`S1_detail` 的 median/MAD）：aug err_yaw 中位数 0.5604 vs ctl 0.6882，
两臂 MAD 都只有 0.008。**2/3 的 aug seed yaw 明显优于 ctl，1/3 翻车到 baseline
水平**——这正是"跨 seed 方差"要抓的东西，不是可以删掉的野点。

## 3. 可定论判据（预注册，写于补训之前）

阈值一个都不改（`cv_ratio_max=0.95` / `vx_floor=0.95` / `err_xy_ceil=1.05` /
`cv_min_pct=0.3`）。只加样本 + 加可定论性：

1. **seed 3 → 5**：固定新增 `7`、`101`（补训前选定，不看结果）。配方、envs、
   eval seed、plant、cmd 全部与 6 跑一致。本地 4070，脚本
   `tools/hd1910/run_sym_pilot_ext.sh`，断点续跑。
2. **可定论 = leave-one-out 稳定**：完整 5-seed verdict 必须与"逐 seed 从两臂
   同时剔除后重判"的 verdict 一致。任一 LOO 翻转 ⇒ `UNDETERMINED`（退出 4），
   不硬判 PASS/FAIL。`seed<5` 直接 UNDETERMINED——这就是"单点离群必须加 seed
   到 ≥5 才能定论"的统计学理由。
3. **诊断量只输出不入判据**：median / MAD / per-seed values 写入 verdict 供人读，
   门只读 mean/CV。
4. gate 实现：`tools/gate_sym_pilot.py` v2（`--seeds` 可配，默认 7,11,22,42,101）；
   备份 `gate_sym_pilot.py.bak-3seed`。selftest 5 v1 + 3 v2 对照全过，其中关键
   负对照 = "5 seed 里一个 err_yaw 离群 → full FAIL 且 LOO 翻 PASS → 必须
   UNDETERMINED"，证明新门不会把单点离群误判成定论。

## 4. 回填（5-seed 补训完成，2026-12-19）

4 跑（seed 7/101 × 2 臂）训练 rc=0、eval JSON 齐全；10 份 eval 非空，S3 完整性全绿。
冻结 v2 判决（`--seeds 7,11,22,42,101`，阈值未动）：

| 项 | 结果 |
|---|---|
| 完整 verdict | **FAIL** |
| 各 LOO verdict（剔 7/11/22/42/101） | FAIL / FAIL / FAIL / FAIL / FAIL（零翻转） |
| conclusive | **true** |
| final（退出码） | **FAIL (1)** |
| err_yaw aug | CV 12.065%、median 0.5604、MAD 0.0659 |
| err_yaw ctl | CV 7.636%、median 0.6353、MAD 0.0528 |
| vx / err_xy 两轴 | aug CV 均更低（7.0% vs 14.5% / 4.4% vs 7.6%），S2 全过 |

**结论链闭环**：诊断证明 s22 是真差异（非噪声）→ 补 seed 到 5 → 5 项 LOO 全部
维持 FAIL（剔除任何一个 seed 都不翻）→ 结论稳，**可定论 = FAIL**。
这正是否掉了"单点离群导致假红"的疑虑：s22 不是唯一红源——新增的 s101=0.6263
同样偏高，aug 5 个 seed 的 err_yaw CV 12.1% 系统性高于 ctl。

**语义边界**：此 FAIL 是"S1 方差比未达 0.95×"的训练线判决，不等于整机失败。
err_yaw 混合了摆动与净转向两成分（见 `microduck-err_yaw机制分解-S1判据指标混淆发现-2026-12-19.md`），
且 aug 的 err_yaw 中位数反而更低。是否 walk 策略可用须走部署侧彩排/真机另判，不在本门范围。
未因 FAIL 删门、换指标或挑 seed。证据：`verdict_5seed.json`。

## 5. 边界

- 判决以部署侧数字为准；本门只是训练线 `TRAINING` 的横比，不作整机签收。
- 跨版本 eval 脚本数字不可混用；本轮 5 seed 全部用同一 `eval_velocity_in_sim.py`。
- 若最终仍 UNDETERMINED：如实记录"5 seed 不足以定论"，不得删门、不得挑 seed。
