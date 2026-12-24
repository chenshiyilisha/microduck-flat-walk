# 板上线落地：错误 113 闭合 + goal_raw 固件 + 五项只读卡（2026-12-24 20:0x–20:2x）

> 用户：「板子上线，把要做的都做了」。口径：当场 `net.status`=`192.168.50.216`/`wlan0`，`md_duck_ai.py --status=PROBE_OK`。
> 零 `autonomous`、零 intent、零 sit_toggle；刷板均先备份+回读；`ship_verdict=NOT_SHIPPABLE`。

## 结论（先看）

| 项 | 结果 | 一手证据 |
|---|---|---|
| 五项板上只读卡 | 全部 `COLLECTED_ONLY_NOT_PASS` | `duck_body_preflight_20261224.json`、`spatial_embodied_preflight_20261224.json`、`pickup_preflight_20261224.json`、`ps5_pad_preflight_20261224.json`、`duck-ai --status=PROBE_OK` |
| 错误 113 消费端上板 | **PASS**（3 层修复） | 15Hz journal `reasons=["autonomous=false","homed=false","head_imu_MOUNT_uncalibrated"]`，假 `fallen_unknown_or_true`/`pad_driving` 消失 |
| control.69 `goal_raw` 固件 | **PASS** | `/proc/31239/exe` sha `26325157…`；`busStatus.native.joints[5]` = `{id:30,name:neck_pitch,goal_raw:1198,goal_rad:-1.30388,position_raw:1198}` |
| MOUNT yaw 候选刷板 | **未做（正确阻断）** | 自动扶正失败 `tilt 97.81°`，已 `robot.relax` 卸力；闸门 `MOUNT_CALIBRATED=False reasons=DISK_SHA_MISMATCH,ROBOTD_RESTARTED` |

## 1. 错误 113 现场闭合（三个独立缺陷，逐层实测才定位）

板上旧消费端 `1fdc8087…` 把 `robot.state` 当 RPC 调用，15Hz 日志常年 `fallen_unknown_or_true` / `pad_driving` 假未知。装上 `RobotStateSubscriber` 后**仍报同样原因**，逐层查一手后修掉另外两处：

1. **错误 119（假 `pad_driving`）**：`duck-ipc-proto/src/lib.rs:5894-5903` `MoveState.source` 是 `Option<String>` + `skip_serializing_if`，"nothing has driven yet" 时缺席；`robotd/src/main.rs:12257` 明确 `move.source` 是 autonomy 看 pad 接管的唯一途径，单测断言 pad 驱动时为 `Some("padd")`。原 `gate_ok` 的 `(src or "pad") == "pad"` 把缺席误判为 pad。改为 `src in ("pad","padd") or (src is None and "deadman" not in limited_by)`；缺整帧仍 fail-closed。决策桥 68→**70/70**。
2. **错误 120（订阅帧被时钟顺序判 stale）**：15Hz 主循环 `now=time.time()` 在 `recv()` 之前采样，随后 `poll(now)` 里 `recv_ns=time.time_ns()` 比 `now` 晚，`snapshot(now)` 算得负 age 被 `0 <= age` 拒绝 ⇒ 每 0.5 s 刷新必丢帧。改 `poll()` 用新鲜时钟 `self.snapshot()`，并容忍 `-0.05s` 时钟序；消费端 21→**23/23**（含负对照 `snapshot_still_rejects_too_old`、`real_fallen_and_pad_still_block`）。
3. 另：本地消费端 17:29 已被更新到 `6245f47a…`，而 `err113-intent-consumer-flash-ready-20261224.json`/deploy `FILES` 仍锚 `49a10424…`（62→61/62）。已同步清单并重新打包。

`md_perception_board_deploy.py`（selftest **62/62**）三次 `--apply`：每次 `backup-*` → 全量 py_compile + 12 套板端单测 → 原子替换 → 重启 `md-perception-ring.service` → sha 回读 + 2 轮 `ok=True` + `state.json` 新字段。最终 `md_realtime_intent_consumer.py=bc423700…`、`md_perception_decision_bridge.py=0837af10…`，restart `md-perception-intent.service` 后 15Hz 日志三项假未知全消。后续 `--preflight` `stale=[]`。

## 2. goal_raw 固件上板（零扭矩安全门）

- 刷前 `md_control69_flash.py --preflight`：`disk_sha=proc_exe_sha=aec7eb71…`（旧 control.69 锚），`autonomous=false`。
- 脚本常量更新为 `26325157…` / `9001632 B`（备份 `control69-flash-backups/md_control69_flash.py.bak-pre-goalraw-20261224`），自检 21→**24/24**。
- `--apply`：板上备份 `/opt/robot/fanhao/robotd.bak-control69-20261224-201942` + 本地 `robotd.before-control69-20261224-201942`（9000960 B），`STAGED_NO_RESTART`。
- 因板当前 `limp=true`/`policy=held`/`homed=false`（重启无物理运动），新增 `--restart-limp-safe` 实测门（禁 torque-on、禁非 held、禁 autonomous），再 `do_restart` 含 `kill -9` 清旧 inode + 失败自动回滚；回读 `/proc/31239/exe` = `26325157…` ⇒ `FLASH_APPLIED_OK`。
- `busStatus.native.joints[5]` 实测 `goal_raw=1198`、`goal_rad=-1.303883669702795` 与 `position_raw=1198` 一致；ID30 受力探针现具备原生目标字段。

## 3. 自动扶正尝试与 MOUNT 边界

- `md_auto_bringup.py 30`：`robot.init` accepted，但 30 s 后 `tilt=98.55°`、`max_joint_error=168.6°`、`homed=true`、`torque=true`、`voltage=7.4V` ⇒ `TIMEOUT_STILL_DOWN`（与 12-23 21:50 同现象，非直立 HOME）。按 fanhao §4.6 立即 `robot.relax` 卸力，回读 `tilt=97.81°`/`homed=false`/`torque=false`/`policy=false`。
- 因此 **MOUNT yaw Kabsch 候选 `[0.785635,0.001063,-0.617827,0.032671]` 未刷板**，也未盲重签 calibrations：新固件导致 `MOUNT_CALIBRATED=False reasons=DISK_SHA_MISMATCH,ROBOTD_RESTARTED`，属证据绑定正确 fail-closed。需先扶正到直立 HOME 再采第三批五姿态复验。
- `probe_neck30_load.py` 坐后倒 v3 探针依赖坐姿/目标受力，当前躺倒不采；PS5 配对、App 活体、物理行走门均保持未开。

## 4. 训练链未打断

S2 断点续训 `5000→9750` 后台运行中（20:22 约 1:32 elapsed / ETA ~1:06，预计 ~21:30 完成），随后自动 G4→S3 VelStand→S4 SitStand。详见 `official_stack_chain_state.json`。

## 边界

`autonomous=false`、无 intent、无 `sit_toggle`、无 `policy load`；编译/刷板 PASS ≠ 真机运动 PASS；`ship_verdict=NOT_SHIPPABLE`。
