# 五项待办可行性判定与 ID30 探针 v3（2026-12-24 21:1x）

当场板态：`192.168.50.216`，`PROBE_OK`，`robotd 4d318e58`（PID 48213），
`MOUNT_CALIBRATED=True reasons=`，`tilt 4.68°`，`homed=true`，`ready=true`，
`policy=held` / `policy_enabled=false`，`autonomous=false`，`ship_verdict=NOT_SHIPPABLE`。
S2 续训 ~9005/9750 后台运行中，链路自动接 G4→S3→S4。

## 1. 总判定

| 项 | 能否真做 | 一手依据 / 阻断 | 闭合路径 |
|---|---|---|---|
| 有监督 intent | ❌ 不能真发 | `policy=held`、`policy_enabled=false`、`autonomous=false`；无定版 HD-1910 65D 行走/起身策略（S1b 探索版、S2/S3/S4 未完）；`md_duck_body_prep.py:101` 定义需 human-supervised session with heartbeat and verified stop | 定版策略 + 人在场心跳/急停 + 显式开物理门 |
| 坐姿 posture 日志 | ❌ 不能采真坐姿（源码级死分支） | `robotd/src/main.rs:3902,5126` `if feetech { deployment::home() } else { ramp_target(...) }` ⇒ `posture at torque on`（`:7458`）在本板 feetech 路径**永不执行**；`main.rs:5356` `posture: {what} — the policy takes over` 需 `policy_enabled=true` 且坐态会 `settle_then_rise()` 自动起身；在役 `sitstand=65d-8303fc8635d0a025`（XL330 中途导出）禁套本板 | 定版 HD-1910 sitstand 后，在 policy 接管瞬间采 `posture: seated — ...`；直立基线已可由 `home_start_guard.tilt_deg=4.68°` + fanhao §4.6 ≤5° 对照 |
| 坐后倒 ID30 探针 | ❌ 不能真跑；✅ 探针已升级就绪 | `probe_sit_backfall.py` 必调 `robot.enable` + `robot.do {"skill":"sit_toggle"}`（XL330 策略，物理后倒风险）；站立 ID30 已有 `goal_raw=2276 / position_raw=2266 / load_raw=-23 / gap_raw=10` | 新探针 `probe_sit_backfall_id30.py` 加定版模型门，定版 sitstand 后一键跑 |
| PS5 Create+PS 配对 | ⚠️ 半自动：板端扫描已起，需人按键 | `robotctl pad pair --help` 一手：「On a DualSense: hold Create and PS together until the light bar flashes. Then run this.」；`padd.service` 注释一手：「Nothing moves on connection either — the policy is off until someone presses Start」，配对不改变物理门 | 人按 Create+PS 至灯条快闪 → 板端 `sudo robotctl pad pair --timeout 300` 自动完成 → `robotctl pad status` + HID/轴序验证 |
| App 活体 | ❌ 不能全自动 | 板端 BLE GATT Vendor UUID `6f5d2a10-3b47-4c8e-9a1f-2d7e8c4b6019` 在播、`:8080` 是 mediad 网页非 App TCP 后端；手机侧当前 release 包，debug 通道 UNVERIFIED；`AndroidBleGattLink.kt:26` 明确「历史 BLE 记录不能当成此刻 GATT PASS」 | 手机侧打开 App 走 BLE 面板连板，再从 App 侧回读 RPC/BLE/音频 |

## 2. 本轮落地：坐后倒 ID30 探针 v3

`.workbuddy/evidence/_ssh_helper/probe_sit_backfall_id30.py`（自检 **11/11 ALL_PASS**，板端同源 11/11）

两处一手修正：
1. 逐帧采 `busStatus.native.joints[5]`（ID30 `neck_pitch`）的 `goal_raw / position_raw / load_raw / goal_rad / position_rad / gap_raw`，并汇总 `id30_frames / id30_max_gap_raw / id30_max_load_raw / id30_trace`，补齐坐后倒 OVERLOAD 因果链所需的配对数据。
2. **错误 122**：旧 `probe_sit_backfall.py:41` 从 `busStatus.imu` 取 `gravity`，本板 `busStatus` 无 `imu` 键（恒 `null`）⇒ `gz` 恒 `-1`，后倒判据 `tilt>60 且 gz<-0.5` 退化为纯 tilt。v3 改从 `head_imu.stream` 的 `head_imu.frame` 通知取 `params.accel` 归一化得真实 `gz`（MOUNT 已校准）。

安全门：`--check-gate` 只读；`--run N` 必须显式 `--sitstand-model <approved_sha>` 且与板端 toml 匹配、`tilt<=25`、`autonomous=false`，否则 fail-closed；后倒/跌倒立即 `robot.relax`。板端 `--check-gate` 实测 `BLOCKED`，唯一原因 `NO_APPROVED_SITSTAND_SHA`（`gz=0.9915`、ID30 齐备、tilt 4.68°、ready=true）——正确拦住 XL330 在役模型。

## 3. 边界

`autonomous=false`、零 intent、零行走、零刷板。`PROBE_OK` ≠ 可执行 intent。
