# 板回归就绪与 MOUNT 重签闭环（2026-12-25 18:39–18:51）

> 承接 `docs/active/microduck-板离线期间离线准备-2026-12-25.md`。板 `192.168.50.216` 掉电后恢复在线，本轮完成血缘复核、黑匣子落板、扶正、MOUNT 证据重绑、意图环重启、坐姿卸力闭环与就绪体检。**`autonomous=false` / `ship_verdict=NOT_SHIPPABLE` 不变。**

## 1. 结论

| 项 | 结果 | 一手证据 |
|---|---|---|
| 在役血缘 | control.69 fanhao 适配构建 `35dea892f8a2…`（9003088 B），`ExecStart=/opt/robot/fanhao/robotd`，`exe_sha == disk_sha == 本地 ELF == flash EXPECTED_SHA` | `systemctl show robotd -p ExecStart`、`/proc/1037/exe` 提权 sha、`flash_applied_20261225-171509.json` |
| 就绪体检 | **13/13 READY**（`board_rejoin_20261225-185113.json`） | `md_board_rejoin.py` 17/17 自检 |
| 掉电黑匣子 | `md-power-blackbox.service` active，PID 14950，10 Hz 状态 + 1 Hz EMA 电压，265 帧已落盘 | `md_power_blackbox_deploy.py --apply` ok=true |
| MOUNT | 重绑到 `35dea892` + `pid_start=1623`，`MOUNT_CALIBRATED=True reasons=`；四元数未改 `[0.786266,-0.009888,-0.616887,0.033745]`；直立 HOME 独立残差 **2.3321° ≤ 5°** | `md_mount_resign.py --selftest` 9/9、`/tmp/md_mount_reverify_20261225.json`、`md_mount_multipose_eval` 3/3 静止窗 |
| 15 Hz 意图环 | 提权重启新 PID 24754，`GATE_BLOCKED` 仅剩 `autonomous=false`，`head_imu_MOUNT_uncalibrated` 已消除 | journalctl new pid |
| 坐姿卸力 | `SAFE_RELAX_OK` 3.53 s：tilt 3.62° → 坐姿 27.50°（膝 1.2134/1.0554）→ relax 后 11.23°、`torque=false`、`fallen=false` | `md_safe_relax.py` sha `2739a5a6…` |

## 2. 血缘误判与修正（错误 139/140）

首轮 `md_board_rejoin.py` 报 `robotd_sha_match FAIL`（`8c62b0e2… != 4d318e58…`）并 STOP。根因是体检脚本硬编码旧官方 daemon 路径 `/opt/robot/daemon/current/bin/robotd`，未遵守铁律③「刷板看 `systemctl show robotd -p ExecStart`」。实际在役为 `/opt/robot/fanhao/robotd`；`35dea892` 是 17:15 从同一 control.69 源码树编译刷入的构建（`main.rs` 17:09 改动，`head_imu.rs` 自 12-24 20:45 未变）。

同时 `guard_idle` 假阴性由两处解析缺陷叠加造成：逐行 `startswith("{")` 无法解析多行 JSON，`head -c 1500` 又截断在 `"snap"` 中间；已改 `JSONDecoder.raw_decode()` + 板端只输出精简字段。

体检脚本升级为 **17/17 自检、13/13 检查**：`ExecStart` 路径、提权 `exe_sha == disk_sha`、已知 control.69 血缘集合、多行 JSON、意图环无残留 `head_imu_MOUNT_uncalibrated`、黑匣子 active 感知，均带负对照。

## 3. MOUNT 证据重绑（错误 141/142）

17:15 刷板后 `mount_calibration.json` 仍绑旧 sha `4d318e58` 与 `pid_start=1578`，闸门正确报 `DISK_SHA_MISMATCH + ROBOTD_RESTARTED`；`md_mount_resign.py` 按设计拒绝 `FIRMWARE_SHA_CHANGED_REFUSE_RESIGN`。

升级为两条 fail-closed 路径：
- **PID_ONLY**：仅 pid_start 变化且 exe/disk sha 与证据一致。
- **VERIFIED_REBUILD**（需显式 `--firmware-sha-verified`）：同时过 `exe==disk==本地 ELF==EXPECTED_SHA`、`head_imu.rs MOUNT 常量 == 证据 mount`、独立直立 HOME 残差 ≤ 5° 三道硬门；四元数始终不改。

残差计算纠正（错误 142）：`head_imu.rs:155-162` 的 `to_head()` 使 `head_imu.stream` 的 `accel` 字段已是 head 系向量，不得再套 `qconj(OFFICIAL_MOUNT)` 二次变换。正确残差 `angle(vnorm(accel), world_up_in_head(joints, gravity_trunk)) = 2.3321°`，优于证据历史值 3.481°/4.2885°。3 窗静止复验 `jstd=0.0`、`gstd≈0.0007`。

重签后按错误 100 必须**提权** `systemctl restart md-perception-intent.service`（radxa 直接 restart 报 `Access denied`），回读 PID 24754 与日志确认。

## 4. 当前板态与边界

- 坐姿卸力待机：`tilt≈11.23°`、`torque=false`、`fallen=false`、`policy_enabled=false`、`autonomous=false`；电压约 7.79 V（75%），CPU 70 °C，控制环 50 Hz；黑匣子 `min_ema_volts=7.7931`。
- **供电须插电**：掉电前 17:41 为 7.32 V，本轮扶正瞬间跌至 7.40 V 后回弹 7.80 V。7.20 V 硬触发与 CPU 75/85 °C 降级阈值仍属推断，待可控电源/温升实测，未改在役参数。
- 黑匣子 EMA（1 Hz 采样 + alpha=0.1 ≈ 10 s）**不能分辨几十毫秒塌压**；要抓需 robotd raw 电压导出或外部 ADC/示波器。
- 仍为坐姿 S4c `43e1d3ea` 在役；起身 N≥10 与坐后倒 v3 探针待 HD-1910 sitstand 定版上板。

## 5. S3v9 训练与下一步

`official_s3v9_optimal_teacher_state.json` = `S3V9_RUNNING`，18:51 日志 `elapsed 01:08:39 / ETA 01:17:44`（约 20:09 完成），GPU 79% / 2863 MiB 正常。完成后执行 `md_s3v9_verdict.py`（同仪器 G5 + `--handoff-s 2.0` handoff gate）。

后续顺序：①插稳定电源 → ②可控电源降压验证 7.20 V 触发与坐姿卸力 → ③S3v9 判决，若不足则单变量去/改 v8 遮蔽 → ④HD-1910 sitstand 定版上板 + 起身 N≥10 / 坐后倒 v3 → ⑤S4f `posture_stillness` 倾角门 25/60→15/35 干净单变量 → ⑥侧倒自扶正分支、ToF 物理执行、ID30 过载分支。
