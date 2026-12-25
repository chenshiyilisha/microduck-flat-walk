# S3v9 训练判决：起身恢复 0%→68.23%，handoff 门未过（2026-12-25 20:15）

**结论**：S3v9 实际训练**成功**（`model_1999.pt` 4.7 MB，20:09），但后台脚本因布尔/整数判定 bug 误报 `S3V9_FAILED`（错误 155）。修复后不重训，直接从 final ckpt 续跑 G4 导出 + G5 rise bench + 官方 handoff 门，判决 **`NEEDS_RECIPE_ITERATION`**——不可上板。

## 1. 错误 155 与断点续跑

- `md_s3v9_optimal_teacher.py:100-106` `run_cmd` 返回 `bool`（`rc == 0`），`main()` 却写 `rc = run_cmd(...)` 后 `if rc != 0:`；Python 中 `True != 0` 为真，把 `TRAIN 1024x2000 rc=0` 的成功误标 `S3V9_FAILED`、`"rc": true` 并退出码 2。
- 修复：`ok = run_cmd(...)` + `if not ok` + `write_state(rc=0)`；新增 `--resume-g4` 从已存在 `model_1999.pt` 直接续跑，避免 2.5 h 重训。自检 8/8。
- 续跑 `zBYHf9`（1m32s）：`G4 EXPORT rc=0` → `official_s3v9_optimal_teacher_65d_hd1910_1999.onnx`；`G5 RISE rc=0`。状态 `PHASE_DONE`、`g4_ok=true`、`rc=0`。

## 2. 同仪器 G5 rise 对照（`velstand_bench.py --only rise`）

| 家族 | S3v8 基线 rec | S3v9 rec | S3v9 never_rose |
|---|---:|---:|---:|
| home face-down | 0.0 | 84.0 | 0.0 |
| home face-up | 0.0 | **9.38** | 91.0 |
| home side | 0.0 | 94.0 | 6.25 |
| rj face-down | 0.0 | 88.0 | 3.12 |
| rj face-up | 0.0 | 50.0 | 50.0 |
| rj side | 0.0 | 84.0 | 9.38 |
| **均值 / 最低** | **0.0 / 0.0** | **68.23 / 9.38** | — |

相比 S3v8 全 6 家族 0%，S3v9 是实质突破；但 `home face-up` 仅 9.38%（91% never_rose），仍未解决仰躺 OOD。

## 3. 官方 `--handoff-s 2.0` 门（`s3v9_handoff_gate.json`）

`n_families=6`、`rec_mean=63.02`、`rec_min=0.0`、`never_rose_mean=35.94`、`handoff_env_frac_mean=36.98`。

`judge.verdict = NEEDS_RECIPE_ITERATION`。官方 v8 判据要求遮蔽教师接管后仍能恢复，当前最低家族 0%，故不能上板。下一单变量（按脚本给出顺序）：
1. `ENABLE_WIDE_SPAWNS=True`（官方 v8 pair：so3_prob/sit_prob slices）；
2. VelStand 学生去/松 v8 遮蔽（`ENABLE_JOINT_MASKED_TEACHER`）；
3. 必要时 `--handoff-s 4.0` 做 stuck-env 敏感性复验。

## 4. 边界与板态

- 全部为**仿真侧**证据，零板端写入、零 autonomy；`ship_verdict=NOT_SHIPPABLE` 不变。
- 审计 `md_unclosed_audit.py`（8/8）C 项同步为 `NEEDS_ITERATION`，D 项暂不启动（C 项配方迭代优先）。
- 20:15 板电压已降至 **7.2534 V**（约 38%），距 7.20 V 硬门仅 0.053 V；守护 `IDLE`、未上力，不做起身等大电流物理试探。

证据：`g5_compare_s3v8_vs_s3v9_rise.log`、`s3v9_handoff_gate.json`、`s3v9_verdict.json`、`official_s3v9_optimal_teacher_state.json`。
