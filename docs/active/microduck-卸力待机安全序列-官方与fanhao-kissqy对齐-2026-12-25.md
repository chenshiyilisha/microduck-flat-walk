# 卸力待机安全序列：按官方与 fanhao/kissqy 对齐（2026-12-25 12:4x）

> 证据分档：**源码事实 / 实机事实 / 推断**。板 `192.168.50.216`，在役 `robotd` `replica-0232-feetech-control.69`（`/opt/robot/fanhao/robotd`，PID 9606，12-25 11:48:30 启动），`MODEL_API=3`。本轮不刷守护进程、不开 `autonomous`、无行走 intent。

## 1. 结论先行

1. **按官方与 fanhao/kissqy 的现成语义落地「坐下 → 保持坐姿 → 卸力」**，不采用「30 号往后倾到头、31 号往前倾到头」的自定义极限角：检索到的官方/社区实现都明确反对把舵机顶到机械极限（OpenMicroDuck servo-web 实测官方 FOLD 膝 90° 会让踝顶住大腿舵机壳，改 88° 才避让）。
2. **本板裸 `robot.rest` 不可用**，实测两条硬缺口（见 §3）；`sit_toggle` 虽把 `policy` 切到 `sit`，但膝角仍 ≈ HOME，没有真正下蹲。
3. 已固化统一入口 `md_safe_relax.py`（8/8 自检，板端 sha `a31f2a62…`），带**真蹲下膝角门**（`max(|knee_L|,|knee_R|) ≥ 0.60 rad`）与 fail-closed：未真蹲下时**拒绝卸力**，不再出现「站立突然卸力摔倒」。急停保留 `--emergency`（= fanhao/kissqy Select 短按）。

## 2. 资料查证（官方 + fanhao/kissqy + 行业）

| 来源 | 现成序列 |
|---|---|
| pollen-robotics/microduck daemon 0.15.2 / control.69 `duck-ipc-proto` v39 | `robot.rest`：坐姿 → rest 姿态 → 卸力 + 舵机重启（待机不关机）；`robot.shutdown`：坐姿 → 卸力 → 关机；手柄 `−` 长按 4 s 先坐下休息再关机 |
| fanhao375/microduck-replica（本板血缘基准） | Select **短按** = 急停卸力；Select **长按 2 s** = 坐下 → 卸力 → 关机；十字键下 = 起坐切换 |
| kissqy/Microduck-kissqy V167 / control.43 | 同上；Select 长按 2 s = 坐下、卸力、关机 |
| Synapticon 人形 STO 分析 / AgiBot X2 / Unitree Go2 | 双足是倒立摆，站立直接 STO 必失控跌倒；正确做法是受控下蹲至低位稳定姿态后再卸力（AgiBot 推荐先阻尼模式再零力矩） |
| OpenMicroDuck servo-web README | 官方 FOLD 关键帧膝 90° 会顶住大腿舵机壳，实际发 88°；支持「极限角卸力」的反证 |

## 3. 本板一手实测（错误 129）

- **源码事实** `robotd/src/main.rs:4455-4510`：
  `can_sit = snapshot.enabled && bringup == Ready && !safety.fallen() && controller.has_sitstand()`；不满足则打印 `rest: the robot cannot sit — torque off and servo reboot now` 直接卸力。
  `robotd/src/main.rs:2597-2618` `RestRamp.feetech = true` 时对飞特跳过官方 `REST_POSITION`（官方 XL330 实测值，本板从未验证），且收尾发 `request_reboot_motors(Vec::new())`。
- **实机事实 1（12:35:58 journal）**：直立 HOME 保持态（`policy_enabled=false`）发 `robot.rest` → `accepted:true`，但日志 `rest: the robot cannot sit — torque off and servo reboot now`，随后 `torque on=false`，`robot.rebootMotors: failed part-way error=HD1910 reboot is not supported by this native backend`；最终 `tilt 85.39°`（从站立摔倒）。
- **实机事实 2（12:38:30 journal + state 帧）**：`robot.enable` → `robot.do sit_toggle`，日志 `sit toggle direction="sit"`、`policy="sit"` 稳定，但 `joints[3]=0.0015 rad`、`joints[13]=0.0844 rad`（HOME 膝角 ≈ 0.005 rad），`tilt 4.53°`——**在役 `65d-8303fc` sitstand 策略没有把本板蹲下**。

⇒ 本板「坐下→卸力」当前不能靠在役 sitstand 策略真正落地；任何在这条路径上裸发 `robot.relax` 都会退化成站立卸力摔。

## 4. 已落地改动

- 新增 `md_safe_relax.py`（stdlib-only，板端 `/usr/local/lib/md-perception-ring/md_safe_relax.py`，sha `a31f2a62d2278f2128aa018fd5262ce0f7518f66b1cc8d9c81d7865a8746051a`）：
  - 只读预检 `robot.busStatus` + 1 帧 `robot.state`（`busStatus` 无 `sitting` 字段，见 `duck-ipc-proto/src/lib.rs:4081`）；
  - 已倒下（`fallen` 或 `tilt>15°`）→ 直接 `robot.relax`（无摔风险）；
  - 已真坐稳（`policy=="sit"` 且膝角 ≥ 0.60 rad）→ `robot.relax`；
  - 直立 → `robot.enable` → `robot.do sit_toggle` → 轮询 `sitting && crouched` 连续 2 帧（上限 8 s）→ 才发 `robot.relax` → `busStatus` 确认 `torque=false`；
  - 任何未真蹲下（`ABORT_NO_CROUCH` / `FAIL_CLOSED_NOT_CROUCHED`）、不稳（`ABORT_SIT_UNSTABLE`）、非 motion 模式均 **fail-closed 拒绝卸力**；
  - `--emergency` 才发裸 `robot.relax`（对应 Select 短按，需人工扶住）。
- 更新 `md_auto_bringup.py` 回滚分支：仍直立时优先调 `md_safe_relax.py`，已躺倒才裸 relax；`relax_probe.sh` 改为先调 `md_safe_relax.py`。
- 离线自检 8/8 + 板端自检 8/8 + 板端 dry-run 正确返回 `FAIL_CLOSED_NOT_CROUCHED`（`knees_rad=[0.0015,0.0844]` 时拒绝卸力）。

## 5. 边界与下一步

- **已闭合**：消除「站立突然卸力摔倒」的静默路径；统一入口与护栏落板。
- **未闭合**：本板尚无能真正把身体蹲下的确定性低位姿态。根治两条路（S4e 在跑，不并发抢 GPU）：① 等本板 65D/HD-1910 sitstand 策略产出并真机验证坐姿，再复用同一脚本；② 若仍需确定性低位姿态，按本机实测标定 `robot.busCommand` 写目标角的受控斜坡（不顶机械极限），并经负对照验证后接入。当前板端保持在 HOME 上力直立态（`tilt 7.52°`、`ready=true`、`policy="held"`），未卸力。
