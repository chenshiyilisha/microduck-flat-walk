# 未闭合项查资料闭合路径与历史回退审计（2026-12-23 21:xx）

> 触发：用户「有问题记得多查资料，未闭合的也多查资料研究一下如何闭合，顺便看一下之前有没有因为缺东西而回退的」「有问题记得多查资料，不要让我每次提醒」。
> 口径：本文所有数值均绑定一手证据文件；**离线候选 ≠ 已刷板**；`UNVERIFIED ≠ PASS`；翻案即登记。

## 1. 重大翻案：MOUNT yaw 不是「五姿态物理不可观」，而是「单姿态不可观、五姿态弱可观」

### 1.1 一手依据（先查资料再改公式）
- **Kabsch**：`algorithm.tamnd.com/kabsch-algorithm`（含 stdlib-only Jacobi 实现）、`control.education/facts/closed-form-rigid-alignment`：`H = Σ s u^T = U Σ V^T`，`R = V diag(1,1,sign(det(V U^T))) U^T`，使 `R s ≈ u`。
- **Davenport q-method / Horn**：NASA NTRS `20180000027`（`K = [[S-I trB, z],[z^T, trB]]`）、`MOLAorg/mp2p_icp@develop` `optimal_tf_horn.cpp` step 4–6。
- **传感器侧**：ST `LSM6DSV16X` datasheet `DM00741844` §2.8：SFLP game rotation vector 是 6 轴（accel+gyro，无磁力计），静态 heading/yaw 0.5°/5 min、pitch/roll 1.5°；ST 社区文档明确「yaw drifts without magnetometer calibration」。**这是运行期绝对航向漂移，与固定安装四元数 MOUNT 是两回事**。
- **多位置标定可观性**：Measurement (2025) `SVD calibration of inertial sensors`、RINS 十位置自标定（`s092442471400377x`）：多位置激励 + 奇异值分析是安装角标定标准路线。
- **本板一手**：`fanhao375/microduck-replica` `docs/HD1910-20261012-夜-IMU校准与首次迈步.md` §4.4–§4.6（HOME FK 参考；站立判据 ≤5°；摔过/碰动后同站姿读数可差 3.4°，须复查）。

### 1.2 错误 101 / 102（登记）
- **错误 101**：`md_calib_head_solve.py` 与 `mount_calibration.json` 把「**单姿态** yaw 不可观」泛化为「本板五姿态 yaw 不可观」并写 `yaw_observable:false`，主动把 yaw 自由度锁死在 IMU_BASED 初值，导致在役 MOUNT `[0.761953,-0.119995,-0.590199,-0.238105]` 残留约 **34.8° yaw 偏差**、五姿态最大残差逼近 fanhao ≤5° 判据边缘（4.77°/4.83°）。
- **错误 102**：新写 `md_calib_head_solve_kabsch.py` 时 Horn 4×4 非对角元排列与四元数约定混用，合成恢复自检报 **134.68°** 误差；按上述一手公式改为 stdlib Jacobi Kabsch 后合成恢复 **0.0°**，9/9 自检全绿（含单姿态 rank-deficient 负对照、official MOUNT 87.85° 负对照、200 次噪声 MC p95 0.318°）。

### 1.3 严格复算结果（证据 `mount_yaw_observability_20261223.json`）
| 项 | 在役 `qf=[0.761953,-0.119995,-0.590199,-0.238105]` | 五姿态 Kabsch 候选 `qk=[0.785635,0.001063,-0.617827,0.032671]` |
|---|---|---|
| calib 批 geom / imu 最大残差 | 4.2037° / 4.4426° | **2.9509° / 2.6735°** |
| verify 批 geom / imu 最大残差 | 4.7738° / 4.8341° | **3.8874° / 2.9453°** |
| 两批独立解夹角 | — | **2.0044°** |
| 奇异值 / 条件数 | — | `9.923, 0.0415, 0.0311` / **319.3**（verify 325.8） |
| up 向量张角 | — | 11.55°（双参考）/ 10.72°（imu-only） |
| 噪声 MC（200 次） | — | mean 0.132° / p95 0.318° / max 0.448° |

**结论**：五姿态全 3D 下 yaw **弱可观但数值稳定**（条件数 ~320，两批独立采数差 2.0°，噪声 p95 0.32°）。单姿态 yaw 不可观仍成立；此前「五姿态也不可观」已翻案。

### 1.4 为什么不立刻刷板（护栏）
1. 板端 `robotd` 于 **21:00:04 重启**（PID 974，NRestarts=0，意为整板重启），`mount_calibration.json` 的证据绑定闸门正确返回 `ROBOTD_RESTARTED` fail-closed，决策桥重新出现 `head_imu_MOUNT_uncalibrated`；`/opt/robot/fanhao/robotd` sha 仍为 `aec7eb71…`。
2. 当前物理态 `homed=false / fallen_unknown_or_true / pad_driving`，按 fanhao §4.6 摔过/碰动后同站姿读数可差 3.4°，**禁止在未扶正态重绑或刷 MOUNT**。
3. 电池已由 6.69 V 充至 **7.85 V**（≥7.0 V 充电护栏已过），但需先扶正至 `homed=true` 再采**第三批独立五姿态**确认 `qk` 后，才编译刷板、回读 `/proc/<pid>/exe` sha 并重绑证据闸门。

工具：`_ssh_helper/md_calib_head_solve_kabsch.py`（stdlib-only，主机 9/9、`.venv-mjlab` 双参考 9/9）。

## 2. 历史「因缺东西而回退 / 回滚 / 拒刷 / BLOCKED」审计清单

| # | 缺什么 → 回退/阻断表现 | 一手证据 | 当前状态 / 闭合条件 |
|---|---|---|---|
| 1 | control.69 原生缺 `audio.capture_device` / `safety.auto_recover` / `robotd-side head clamp` → 直接刷会回退麦克风共享、自恢复、头限位（错误 83/84） | `microduck-control69升级与65D新版适配-2026-12-23.md` §8–§9 | **已闭合**：反向移植 + `board_feetech_ft5_compat.rs` 断言，终版 `aec7eb71` 在役 |
| 2 | 在役 65D sitstand 实际跑 XL330/BAM `kp_fw=200` → 训练产物作废停训（错误 87） | `microduck-65D多地形坑清单与修复判决-2026-12-23.md` 表行 2；`params/env.yaml:141-157` | **已闭合护栏 + 重训中**：`md_rough_train_prep.py --check-run` 判 `NOT_FOR_THIS_BOARD_XL330`；14:47 起 HD-1910 kp8 从零重训（6000/17600） |
| 3 | VelStand-Rough runner 缺官方 XL330 专家 BC 权重（wandb/HF） → `BLOCKED_EXPERT_DEPENDENCY` | `tasks/distill.py:69-95,250-295`；`microduck_velstand_env_cfg.py:996-1040` | **未闭合，拒绝伪绿**：闭合条件=本板自建 HD-1910 专家后再训；env cfg 已验加固 |
| 4 | 单姿态几何 MOUNT 解算器用错刷前 official 基准 → 反向偏 87.47°（错误 97）；6 窗实测几何单点也劣于 IMU_BASED → 回退 | `microduck-昨晚至今全量落板与15Hz实时决策闭环-2026-12-23.md` §6.3 | **已闭合**：`active_mount_from_source()` + 传感器系回代负对照；五姿态双参考收敛，yaw 见 §1 |
| 5 | 激进头姿诱发 `fallen/stand_test`、TTL 过期 → 五姿态仅 3/5 静态窗有效 → 回退温和姿态 | `calib_head_multipose_board_20261223.json` | **已闭合**：温和姿态 + TTL 刷新线程贯穿 settle+采样，5/5 全部 accepted |
| 6 | L2/L3 主动感知与上层导航 ONNX 缺真权重 → 仅合成 ONNX 验管线，物理收益 `UNVERIFIED`，不上板 | `microduck-主动感知研究与本板适配方案-2026-12-23.md` §9-10 | **管线闭合、真权重未闭合**：需本板 65D walker 冻结 + ToF 安装位几何实测后训练导出 |
| 7 | auto_bringup 误把 `policy_enabled=true` 写进判据 → 45 s 超时后 `robot.relax` 回滚 | `microduck-control69板在线部署与实测-2026-12-23.md` §5 | **已闭合**：判据改直立≤10°+ready+homed+torque+!home_recovery，13.44 s PASS |
| 8 | `md_perception_board_deploy.py` 首次 apply 缺 `md_active_perception_l1` 依赖 → 板端单测门禁拦下并清理 stage | `2026-12-23.md` 日志 19:xx | **已闭合**：补齐 5 个依赖模块，10 文件全量部署成功 |
| 9 | S3 头 IMU 一致性判据静止低角速度被噪声底噪主导 → `UNVERIFIED_FOR_STATIC`，不放宽判据 | `microduck-control69板在线部署与实测-2026-12-23.md` §S3 | **未闭合**：待扶正后带姿态动态复测；同期 Rodrigues 角差 ≤0.0281°、无乱跳 |
| 10 | Studio 官方 native_update 驱动槽会覆写本板适配固件并触发 `MODEL_API` 校验 → 否决伪装 sha / 改回 `MODEL_API=2` | `microduck-control69升级与65D新版适配-2026-12-23.md` §10 | **规避**：走 `md_control69_flash.py` 手工替换，已有双备份 + 回滚 |
| 11 | WSL `rsproxy.cn` DNS 瞬断缺 `aws-lc-rs` / `qrcode 0.14.1` → `cargo test` 曾 BLOCKED | 报告 §4/§12；`2026-12-23.md` | **已闭合**：补 cache 并按 `Cargo.lock` checksum 校验，非降级；456/0/52 全绿 |
| 12 | 板端 python3 无 `onnx`/`onnxruntime` → 板端 `md_tof_nav_onnx` / `md_active_perception_stack` 4 项 FAIL | `2026-12-23.md` 日志 19:xx | **环境边界**：host `.venv-mjlab` 6 套全绿；实时决策链 plan-only 不依赖板端 ONNX |
| 13 | 坐后倒「缺加固」假说 → 加固后仍 tilt 2.31°→70.91°，假说证伪 | 项目 `MEMORY.md` 当前状态 | **真因未闭合**：ID30=neck_pitch 判 OVERLOAD；待 HD-1910 定版 sitstand ONNX + v3 探针 |
| 14 | 板 21:00 重启致 `ROBOTD_RESTARTED` → 证据闸门拒认 MOUNT（**本轮新事实**） | 板端 `mount_calibration.json --check --json`、robotd journal | **fail-closed 正确**：待扶正 + 第三批五姿态复验后重绑，禁止盲重签 |

## 3. 未闭合项闭合路径（查资料后的可执行顺序）

1. **MOUNT yaw 闭合（离线候选已就绪）**：`md_calib_head_solve_kabsch.py --calib <第三批> --verify <第四批>` → 两批夹角 <5° 且 max 残差 ≤5° → 改 `head_imu.rs` MOUNT → WSL `cargo zigbuild ... -p robotd` + `cargo test -p robotd -p updater -p duck-ipc-proto` → `md_control69_flash.py` 刷板回读 `/proc/<pid>/exe` sha → `md_mount_calibration_gate.py` 重签证据（含 `yaw_observable=true` + 条件数 + 两批夹角）。
2. **posture.rs 阈值重标**：control.69 `posture.rs:31` `SEATED_BELOW=0.5`、`STANDING_ABOVE`、`LYING_TILT_DEG` 来自官方 XL330 骨架；fanhao 一手站立判据 ≤5°、接管 ≤10°、关节误差 ≤5°，且本板 ID200 相对脚平几何竖直约 4.05° 偏差。闭合方法：扶正直立与坐姿各采 `posture` 日志（`height_ratio`/`tilt_deg`），按本板实测分布重标，禁照抄官方阈值。
3. **起身保持率 N≥10 / 坐后倒 v3**：官方 sitstand（`posture_flag` in `twist.vx`，1=坐 / 0=站，61D/14D，Alpha XL330）不可套本板；等后台 HD-1910 65D sitstand 重训冻结 → 导出 65→15 ONNX → 三轴 gate + v3 探针（逐帧完整性 fail-closed）→ 真机 A/B 与 N≥10 受控统计。
4. **L2/L3 与上层导航真权重**：65D walker 冻结 → 实测本板 ToF 安装位几何 → 以 1343 维上层观测基底训练 LoGo/DISaM 与 `nav` ONNX（导出显式 `ir_version=13`，`onnxruntime 1.31` 上限）→ `--nav-onnx` 接入，保留 CAP `[0.15,0.05,0.75]`、刹车与无有效观测 fail-closed。
5. **物理自主门**：电池现已 7.85 V；仍需扶正 `homed=true` + `fallen=false` + 三轴 gate → plan-only 30 s 观察（官方 README 同款 `--dry-run`）→ 才考虑放开 `autonomous`。注意 ST SFLP 无磁力计 yaw 漂移（0.5°/5 min 静态），绝对航向不可作长期导航基准，须以 ToF/视觉闭环。

**边界不变**：`ship_verdict=NOT_SHIPPABLE`；本轮未刷板、未开物理门、未改 `autonomous`。
