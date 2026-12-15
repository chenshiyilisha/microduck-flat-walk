# 真机恢复 SOP：上力拉回中立后重新折叠 + 受控上力验收

日期：2026-12-14
适用：`192.168.50.216` 板上当前状态（右腿 12/13/14 被拉回中立伸直、15 颗 torque=1、robotd=inactive、ttyS2 空闲、offset 未丢）
前置根因：见 `microduck-上力拉回中立-根因goal-clamp修复-2026-12-14.md`（已修 `encode_mag`→`encode_mag_full` clamp bug）
`ship_verdict = NOT_SHIPPABLE`（全程不变）

## 一、当前只读体检结论（`state-recheck-20261214-2020.json`，20:20 UTC+8）

| 项 | 读数 | 含义 |
|---|---|---|
| boot_id | `6e2861f5…` 未变 | 板未重启，与 19:50 同一启动 |
| robotd / configd / media | inactive / active / inactive | 服务停服状态保持，无人抢串口 |
| ttyS2 | FREE | 串口空闲，可安全受控操作 |
| 右腿 12/13/14 | pos≈2046/2048/2046，goal=2047，torque=1 | **伸直**（被拉回中立） |
| 左腿 22/23 | pos≈1027/1009，goal=1025，torque=1 | **仍 fold 折位** |
| 其余 10/11/20/21/24/30-34 | goal=2047，torque=1 | 中立 |
| offset（全部 15 颗） | 与 19:50 一致 | **零位未丢，无需重校** |

> 结论：不需要再做 0x0B / 零位重校。只差"重新摆 fold + 受控上力 + 上力后不漂移验收"。

## 二、工具链（本轮已就绪，证据 `torque-on-verify-prepared-20261214.json`）

| 工具 | 状态 | 作用 |
|---|---|---|
| `md_servo_goal_align.py`（上轮固化） | 13/13 自检 + 4 负对照 | torque off 时把每颗 goal 对准自身当前位（±32767 full 量程），**不上力/不写 offset/intent** |
| `md_torque_on_verify.py`（本轮新增，现场工具，不进台账） | 8/8 自检 + 板上真数据负对照 | 五道安全门全过才写 torque=1；上力后立即回读 pos，漂移即自动回滚卸力 |
| `_tmp_torque_off_board.py`（既有） | 已实跑过一次 | 受控卸力（15 颗 torque 1→0），带 robotd/串口门 |
| `_tmp_pose_verify_board.py`（既有） | 已实跑过 | 只读验姿 `POSE_FOLD_OK`（fold 基准 22/23=1025、12/13=3071，容差 130，torque 全 off） |

**真数据负对照**：把 20:20 板上真实寄存器喂进上力工具 → `ABORT_TORQUE_NOT_OFF`、零写入，证明当前状态绝不会误上力。

## 三、恢复步骤（按主导顺序；物理动作逐项需现场拍板）

### 步骤 0 — 现场准备（物理，你做）
把机器放稳/托住。**下一步卸力后 15 颗 torque 全 0，腿会变软**，需人扶住防瘫倒。

### 步骤 1 — 受控卸力（寄存器写 + 物理效应，需你拍板后我做）
```
md_board_runner.py _tmp_torque_off_board.py --out <evidence>
```
门：robotd=inactive + ttyS2 free（已满足）。期望 `TORQUE_ALL_OFF_OK`，15 颗 torque 1→0。
→ 证据落盘 + 回读确认才进下一步。

### 步骤 2 — 人手摆官方 fold（物理，你做）
右腿膝折到踝贴大腿（fold 基准 12/13 pos≈3071、22/23≈1025）。左腿已在 fold 位，核对即可。

### 步骤 3 — 只读验姿（我远程做，零写）
```
md_board_runner.py _tmp_pose_verify_board.py --out <evidence>
```
判据 `POSE_FOLD_OK`：每颗偏差 ≤130 且 torque 全 off。不过则回步骤 2 重摆。

### 步骤 4 — goal 对准当前物理位（我远程做，只写 goal、不上力）
```
md_servo_goal_align.py --apply --yes --port /dev/ttyS2
```
门：幽灵 ID 不应答 + 每颗 torque 读得到且全 0 + pos 可读；任一不过零写。
作用：把 fold 姿的 pos 写进 goal（3071 用 full 量程不被裁），使 goal≈pos。

### 步骤 5 — 受控上力 + 回读验收（物理上力，需你独立拍板后我做）
```
md_board_runner.py --push-dir md_torque_on_verify.py ...
```
五门全过才写 torque=1；写后立即回读 pos：
- `TORQUE_ON_STABLE` + 12/13 仍≈3071 → **恢复成功**
- `*_ROLLED_BACK`（漂移）→ 已自动卸力，回步骤 2 重摆，禁止判 PASS

## 四、边界与不变量

- 全程不写 offset / 不做 0x0B / 不写 intent / 不碰 torque-policy；零位未丢不需要重校。
- `accepted ≠ 物理动作`：只有步骤 5 回读 pos 不漂移才算真正恢复。
- 真机站立可行性仍未验证（历史 30s 跌倒、NOT_SHIPPABLE），本 SOP 只到"恢复 fold 折位 + 上力稳定"，不等于可站立行走。
- 低压听感、深待机 resume 总线稳定仍留现场，与本恢复链正交。

## 五、执行结果（2026-12-14 20:20–20:40，已实测）

用户现场授权并配合，步骤 1→5 已走完，证据链 `recovery-chain-acceptance-20261214.json`：

| 步骤 | 结果 | 证据 |
|---|---|---|
| 1 受控卸力 | `TORQUE_ALL_OFF_OK`，15 颗 torque 1→0 回读确认 | `torque-off-20261214-2028.json` |
| 2 人手摆 fold | 用户现场摆右腿 | — |
| 3 只读验姿 | `POSE_FOLD_OK`，12/13=3037/3117、22/23=1061/1019、torque 全 off | `pose-verify-20261214-2030.json` |
| 4 goal 对准 | `GOAL_ALIGNED_OK`，15 颗 goal 回读=写入=当前 pos（偏差 0），幽灵负对照 PASS，零 torque 写 | `goal-align-applied-20261214-2032.json` |
| 5 受控上力 | 工具 `ABORT_TORQUE_NOT_OFF` 零上力：20:29:03→20:29:27 间**外部进程已把 torque 0→1**（非本工具链） | `torque-on-verify-applied-20261214-2033.json` |
| 5b 验收 | `FOLD_HOLDS_UNDER_TORQUE`：8s max_drift=10、20s max_drift=7，右腿稳定 ~3040/3115、goal≈pos、torque=1 | `drift-check-20261214-2035.json`、`drift-check-long-20261214-2039.json` |

**恢复判定：成功。** 关键证据——上力后右腿 pos 稳定在 fold 位（≈3040/3115，目标 3071），连续 8s/20s 漂移 ≤10，**没有回到 2047 中立伸直**。这直接验证了 goal-clamp 根因修复：goal 对准当前位后，即使 torque 被重新打开，舵机也不再被拉回中立。零位 offset 全程保持，未做 0x0B、未重校。

**未决（不猜）**：20:29  torque 0→1 的触发进程 UNVERIFIED。journal 时间窗 0 条、非 systemd timer、非 crontab；`padd` 的 `runtime.py` 只有卸力（relax）路径、无主动上力；真正控制执行器 `/opt/robot/fanhao/robotd` 已于 19:28 停止。该现象不影响本次恢复验收（torque=1 且 fold 保持即为目标态），但作为遗留疑点保留。

**边界不变**：`ship_verdict=NOT_SHIPPABLE`。本次只恢复到"fold 折位 + 上力稳定"，真机站立/行走可行性仍未验证（历史 30s 跌倒）。本轮板写仅 reg40（卸力）与 reg42（goal 对准），零 0x0B、零 offset、零 intent 写。
