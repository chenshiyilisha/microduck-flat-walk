# 血缘与官方剩余研究方向审计（2026-12-25 18:1x）

> 离线一手盘点，范围＝血缘线 `replica/`（fanhao375/microduck-replica）、`kissqy-firmware/`（kissqy/Microduck-kissqy）与官方线 `official-microduck-20261216`（pollen-robotics/microduck）、`official-microduck_rl-20261216`（pollen-robotics/microduck_rl）。
> 目的：找出**尚未研究、且对当前主线有实际价值**的方向，避免重复翻已闭合项。不占 GPU、不改在役脚本、板 `192.168.50.216` 仍离线。

## 1. 结论：值得研究的只剩 4 个，按价值排序

| # | 方向 | 一手依据 | 为什么值得 / 判据 | 状态 |
|---|---|---|---|---|
| 1 | **供电抗塌 + 掉电黑匣子** | 血缘 `replica/docs/HD1910-20261013-夜-掉电-舵机D与蹭地.md §2`：走路/起身瞬间 15 舵机电流冲击致整机掉电，舵机端最后读到约 3.9 V；robotd 电压 **0.5–1 s 一个点且做平滑，几十毫秒跌落看不到**；对策＝高倍率电池或 10 A 电源 + 输入端并 1000–2200 µF 电容 + 主板 USB-C 独立供电对照。同文 §1.4 记录 `duck-rec` 50 Hz 状态 + 0.5 s 电压温度写盘黑匣子、15 s 看门狗 | 直接解释本板 17:24 7.43 V → 17:54 掉电离线；我们 `md_safety_guard.py` 以 1 Hz 读 `robot.health.battery.volts`，存在同源盲区；7.20 V 阈值真机验证前**先要有稳定供电**，否则降压试验本身会诱发塌压 | 待插电/稳定供电后做；**不改**守护阈值 |
| 2 | **CPU 热降级阈值对齐血缘散热实测** | 血缘 `replica/docs/摄像头与散热核对-20261025.md`：无散热片 SoC 76.25→73.33 °C、系统被动热控 75 / 85 °C、工程目标 <70 °C；密闭机身 + 高负载曾降到 408 MHz | 本板 `md_safety_guard.py:73` `CPU_DEGRADE_C=85.0` 恰落在被动热控第二档，比第一档晚 10 °C；**推断**应把抽帧降级提前到 75 °C（软预警），硬触发 95 °C 可不动 | 推断，待板在线采真实温升曲线后定；未改在役脚本 |
| 3 | **官方 boot-recovery-net 防变砖** | 官方 `docs/design/boot-recovery-net.md`：`robot-boot-check.timer` + `scripts/robot-boot-check` 谓词 + `golden` symlink + `robot-rescue` + `rescued` 循环保护；与 `docs/design/restart-order.md`、`updater-design.md` 分工 | 我们近期频繁刷板（control.69 / head clamp / MOUNT / 安全守护），回滚全靠人工脚本备份；若某次刷板后 robotd 起不来，没有 boot 级自动回到已知良好版本 | 工程可靠性，板稳定后做；不属训练线 |
| 4 | **能力扩展（排期之后）** | 官方 `docs/recurrent-policies.md`（65/15 LSTM，`model_api:2/3`，含状态清零语义）、`scripts/pickup_*.py` / `kick_bench.py`、`docs/ideas/autonomous_behavior.md`（16 状态机）；血缘 `kissqy-firmware/.../config/robotd-selftrained.toml` 的 `walk/sitstand/ground_pick/kick_left/kick_right/roulade` 技能矩阵 | 当前瓶颈不是 MLP 记忆容量，且起身线未定版；开新技能会分散收敛 | 等 HD-1910 sitstand 定版后再评估，先不动 |

## 2. 明确**不用再查**的方向（已一手覆盖）

| 方向 | 本板已有覆盖 | 一手出处 |
|---|---|---|
| 官方 sitstand 坐后倒加固三件套 | `seated_head_jerk` / `seated_tip` / `neck_strain_leaned` 已在本板 `microduck_sitstand_env_cfg.py:502,723,729,971,982`；固件 `robot.head` clamp `1.10/1.10/1.40/0.31` + `auto_recover` 已 PASS | 官方 `docs/sitstand_policy.md:28-104`；本项目 `docs/active/microduck-control69升级与65D新版适配-2026-12-23.md §9`、复盘错误 44/45 |
| 血缘 IMU 陀螺-姿态一致性判据 | `md_head_imu_consistency.py` 离线门已固化（`dg/dt = −ω × g` + Rodrigues 6° 门），并标注本板 LSM6DSV16X SFLP 与血缘 BNO085 不同、真机未验 | 血缘 `HD1910-20261015-IMU乱跳根因与陀螺融合上机.md §2.2`；本板 `head_imu.rs` |
| 血缘站姿 IMU 重标 / ID200 方向核验 / MOUNT | 五姿态双参考 Kabsch + 证据绑定闸门 + 同 sha 重签工具已闭合 | 血缘 `docs/更新说明-20261104.md`；本项目 `md_mount_calibration_gate.py` / `md_mount_resign.py` |
| ONNX 训练溯源 | 官方 `scripts/export.py` 已写入 `run_path/task_id/checkpoint/checkpoint_sha256/export_commit/export_dirty`；实测 `standup_65d_hd1910_optimal_2048x6000_5999.onnx` 与 `official_s2_stand_teacher_65d_hd1910_9749.onnx` 元数据齐全 | 官方 `docs/training_checkpoints.md`；本次 `onnx.load().metadata_props` 回读 |
| 官方 v8 遮蔽 / 宽随机缺口 / handoff gate | 遮蔽列对齐、`ENABLE_WIDE_SPAWNS=False` 缺口与 `md_handoff_gate.py` 已登记 | 官方 `docs/velstand_policy.md:217-323`；本项目 `docs/active/microduck-训练间隙v8配方缺口与handoff-gate-2026-12-25.md` |
| 第三方权重 / 充电检测 / 充放电守护 | 权重已穷尽并翻案（错误 128）；充电识别无一手引脚依据；四源 OR 守护已上板 | 复盘错误 128/133/134/135；`docs/active/microduck-统一安全守护-四源OR与真机降频闭环-2026-12-25.md` |

## 3. 判断

血缘与官方在**策略配方、安全护栏、标定与 IMU 质量**上的可借鉴项基本已吸收完；剩余两项真正影响真机可用性的不是策略，而是**供电稳定性（#1）与刷板可恢复性（#3）**。当前板离线、S3v9 `ANrixL` 仍在训练（18:14 ETA `01:56:54`），先插电让板回来，比继续翻资料更有价值。

边界不变：`autonomous=false`、零物理行走 intent、`ship_verdict=NOT_SHIPPABLE`。
