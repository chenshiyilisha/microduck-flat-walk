# MOUNT yaw 四批合并闭合、扶正重试与证据闸门重签（2026-12-24 20:4x–21:0x）

> 用户「继续」。板上能落地的落地，物理门按实测开合；`autonomous=false` 全程未开，零 intent，零行走。

## 1. 扶正失败一手诊断与闭环

20:21 `md_auto_bringup.py 30` 曾失败（`TIMEOUT_STILL_DOWN`，`tilt 98.55°`）。当场证据 `/tmp/md_auto_bringup.json`（已备份为 `md_auto_bringup_fail_20261224_2021.json`）：

- `before.tilt_deg=24.74°`（非 12-23 两次成功时的侧躺 `86.05°`/`97.06°`），`robot.init` 上 `HOME_RAMP=2s` 后 tilt 冲到 `104.73°` 再翻至 `161.43°`，说明**上力前姿态不稳定/非侧躺**，不是电压问题（7.4V 与 12-23 成功时相同）。
- `auto-recover` 触发 `stand_test attempt=1`（20:21:37.52Z）与 `attempt=2`（20:21:46.76Z），无任何 ONNX/关节报错，仅是 `stand/policy.onnx`（sha `f8612a5f`）两次未能从该姿态翻正。
- 一手 `robotd/src/main.rs:3329` `const AUTO_RECOVER_MAX: u32 = 2;`、`:5452-5483`：`auto_recover_attempts` 仅在 `!safety.fallen()`（已直立）时清零，故同一跌倒最多 2 次，重启 `robotd` 才会清零。
- 排除 goal_raw 固件回归：`goal_raw_control69_offline_build-20261224.json` 明记 `drive_writes_unchanged: true`，只增加 `ServoSample.goal_raw`/`goal_rad` 只读字段。

**闭环**：先 `robot.relax` 卸力确认 `limp=true`/`policy=held`，再 `md_control69_flash.py --restart-limp-safe` 重启 `robotd`（PID 40422，sha 仍 `26325157…`）清零计数；`md_auto_bringup.py 45` 在 **33.11 s `AUTO_BRINGUP_OK`**，末态 `tilt 3.44° / ready=true / homed=true / torque=true / policy_enabled=false / 7.4V`（证据 `md_auto_bringup_ok_20261224_2043.json`）。

## 2. 错误 121：多批五姿态用单一 old 撤销导致帧混用

12-23 曾报两批 Kabsch 夹角 `2.0044°`；12-24 拿新两批复算时却出现 `4.098°`（第 1 批内 `calib_in_service_scores` 高达 `7.26°/5.94°`）。根因：

- `md_calib_head_solve_kabsch.py:_pairs()` 用 `s_sensor = qrot(conj(old), s_raw)` 撤销板载 MOUNT。`s_raw` 已是**采数当刻在役 MOUNT** 转出的 head 系向量。
- 12-23 第一批 `calib_head_multipose_board_20261223.json` 采于 `20:34`，当时板载是 `PRE_CALIB_MOUNT=[0.749199,-0.148117,-0.604175,-0.227453]`；`20:38` 才刷入 `IN_SERVICE_MOUNT=[0.761953,-0.119995,-0.590199,-0.238105]`，后续 `verify` 与 12-24 两批均在 `IN_SERVICE_MOUNT` 下采。
- 用统一 `old` 解四批，会把第一批的传感器系错转，制造假 `5.53°/5.57°` 批间差。

**正确做法**：按每批**采数当刻真实在役 MOUNT** 撤销，恢复原始传感器系向量，再合并做一次全局 Horn/Kabsch。固化工具 `_ssh_helper/md_mount_yaw_pooled_solve.py`（自检 **8/8 ALL_PASS**，含 9/9 Kabsch 合成恢复 0.0°、official MOUNT 负对照 87.85°、单姿态 rank-deficient 负对照）。

## 3. 四批合并解（20 姿态 × 双参考 = 40 对）

| 独立批 | 采数时板载 MOUNT | 该批绝对解 Q_abs |
|---|---|---|
| `1223_calib` | `PRE_CALIB_MOUNT` | `[0.785635, 0.001063, -0.617827, 0.032671]` |
| `1223_verify` | `IN_SERVICE_MOUNT` | `[0.787764, -0.012901, -0.615425, 0.022637]` |
| `1224_b3` | `IN_SERVICE_MOUNT` | `[0.785819, -0.016432, -0.617327, 0.033550]` |
| `1224_b4` | `IN_SERVICE_MOUNT` | `[0.786389, -0.017771, -0.616640, 0.032109]` |

**合并解**：`[0.786266, -0.009888, -0.616887, 0.033745]`，奇异值 `[39.66658, 0.17925, 0.12959]`，条件数 **306.08**（rank3 可观），四批两两夹角 **0.2475°–2.1639°**（全部 <5°）。

各批残差（合并解）：

| 批 | geom max | imu max |
|---|---|---|
| 1223_calib | 4.1394° | 3.4810° |
| 1223_verify | 2.7237° | 3.4590° |
| 1224_b3 | 4.2175° | 2.8704° |
| 1224_b4 | 4.2885° | 2.9084° |

全部 ≤5°（fanhao 判据）。对比旧在役 MOUNT 在 1224_b3 上的 `9.2001°/8.5441°`，显著改善。证据 `mount_yaw_pooled_20261224.json`。

## 4. 落板全链

1. **源码**：`robotd/src/head_imu.rs:128` `MOUNT` 改为合并解；按 Python 复现 `rotate`/`mul` f32 公式（旧 MOUNT 复现误差 <1e-4）重算 6 处单元测试期望，备份 `control69-flash-backups/head_imu.rs.bak-pre-kabsch-yaw-20261224`。
2. **编译/测试**：`md_wsl_build.py --build control69` → `BUILD_OK_VERIFIED`，`4d318e58f69c1b9a9f039289fee3084bab5f97fc7142c446b0984889602518db`（9001696 B，GLIBC_2.30，ARM64）；`cargo test --offline -p robotd -p updater -p duck-ipc-proto` **RC=0** 全绿。
3. **刷板**：`md_control69_flash.py` 常量更新（自检 24/24；备份 `md_control69_flash.py.bak-pre-kabsch-yaw-20261224`）；`robot.relax` 卸力 → `--apply`（板端备份 `robotd.bak-control69-20261224-205244`）→ `--restart-limp-safe` 零扭矩门重启，`/proc/48213/exe` sha 回读 `4d318e58…` = `FLASH_APPLIED_OK`。
4. **证据闸门**：`md_mount_calibration_gate.py` 原判据 `yaw_observable is not False → YAW_UNCERTAINTY_NOT_DECLARED` 是错误 101 的旧保守形态；按四批 rank3 一手更新为「`yaw_observable=false` 仍放行；`yaw_observable=true` 须同时具备 `condition_number<1000`、3 个正奇异值、`max_pairwise_angle_deg<5`、`batch_count>=2`、`method` 含 `kabsch`」，否则仍 fail-closed。自检 7→**10/10**（新增 `yaw_rank3_proof_pass` / `bad_cond_red` / `single_batch_red`）。经 `md_perception_board_deploy.py --pack` + `--apply`（62/62）落板，板端 `--selftest ALL_PASS 9/9`、`--check ok=true reasons=[]`。
5. **重签证据** `mount_calibration.json`：`exe_sha=disk_sha=4d318e58…`、`pid_start=340114`、`residual_vs_imu_deg=3.481`、`residual_vs_geom_deg=4.2885`、`yaw_observable=true`、`condition_number=306.08`。

## 5. 活体复验

- 新固件下 `md_auto_bringup.py 45` → **13.45 s `AUTO_BRINGUP_OK`**，`tilt 4.70° / ready / homed / torque=true / policy=held / 7.4V`（`md_auto_bringup_ok_20261224_2058.json`）。
- 15Hz `md-perception-intent.service` 日志 `reasons=["autonomous=false"]` 单条——`head_imu_MOUNT_uncalibrated`、假 `fallen_unknown_or_true`、假 `pad_driving` 全消失，仅剩有意的物理安全门。
- `verify_head_imu_stream.py --frames 60`：**PASS**，60 帧、`58.78 Hz`、`accel=[-1.21, 0.45, 9.859]`（头部近直立、z 向上）、`quat≈[0.9937,0.0281,0.0587,-0.0916]`。

**边界**：`autonomous=false`，零 intent、零行走；`probe_sit_backfall.py`（需 `enable`+`sit_toggle` 物理动作）与坐后倒 v3 探针仍关闭；起身 N≥10 仍待定版 HD-1910 65D sitstand；`ship_verdict=NOT_SHIPPABLE`。S2 续训后台未打断（21:0x 约 8791/9750，ETA ~32 min，随后自动 S3→S4）。
