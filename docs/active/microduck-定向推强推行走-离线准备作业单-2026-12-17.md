# MicroDuck 定向前后/左右推、强推、行走 —— 离线准备作业单（2026-12-17）

> 状态：**真机离线准备**（SSH 22 端口 `Connection reset by peer`，未连板）。
> 本单只做软件/判据/流程准备与离线自检；一切物理动作待板在线、现场人拍板后执行。
> 一手依据：`duck-ipc-proto/src/lib.rs:3925/3927/3928-3935`（SafetyState: fallen/limp 布尔、gravity trunk frame≈[0,0,-1]）、
> `robotctl/src/monitor.rs:1276`（pitch/roll 由 euler 得）、`md_state_parse.py`（asin(g[0])/asin(g[1]) 口径）、
> 现场速查卡 §4/§6（速度只能手柄、无 stop 键、急停分级）、`md_stand_walk.py`（阶段A/B/C）、
> 12-16 真机轻推实测 `light-push-20261216-223518.json`。
> 诚实边界：`ship_verdict=NOT_SHIPPABLE`；角度/秒数阈值为**工程初值非一手**，标 `待现场标定`。

## 0. 结论先行

- 三类测试的**判据与执行器已就绪并离线自检全绿**，板在线即可按 §3 顺序跑；**但 12-13 板证 `pad none paired`，走路阶段 C 缺速度来源属现场硬门，未配对手柄前不得宣称走路通过**（见 §3 前置第 2 项）。
- 上次无方向轻推实测已证「策略接管下松手被推会自己稳回基线」（峰值 10.5°、恢复约 2–4s、
  fallen/limp 全程 false）；本轮把它升级为**定向分轴**（前/后→pitch，左/右→roll）与**强推**（峰值门槛可判）。
- 行走**不重造脚本**：复用 `md_stand_walk.py` 阶段 A/B/C + 现场速查卡 §4，速度由手柄摇杆下发，脚本只采 odom。

## 1. 已就绪资产（离线自检结果）

| 资产 | 路径 | 自检 |
|---|---|---|
| 定向推判据（纯函数） | `.workbuddy/scripts/microduck-stand-walk/md_push_judge.py` | 16/16 ALL_PASS（含 8 项负对照） |
| 定向推执行器 | `.workbuddy/scripts/microduck-stand-walk/md_directional_push.py` | py_compile OK；`--selftest` 16/16；4 方向 `--plan` 零动作 |
| 行走执行器（复用） | `.workbuddy/scripts/microduck-stand-walk/md_stand_walk.py` | SELFTEST 30/30 ALL_PASS |
| 就绪度判据（复用） | `.workbuddy/scripts/microduck-stable-motion/md_stand_walk_readiness_20261216.py` | 8/8 ALL_PASS |
| 就绪度判定结果 | 本次实测 `OFFLINE_READY_BOARD_UNREACHABLE`，`can_claim_*` 全 false | 诚实离线态 |
| 走路手柄链路判据（新增） | `.workbuddy/scripts/microduck-stand-walk/md_gamepad_link_judge.py` | 9/9 ALL_PASS；12-13 板证真判 `GAMEPAD_NONE_PAIRED` ⇒ 阶段 C BLOCKED |

轴映射（一手 gravity 口径）：`front/back → pitch=asin(g[0])`（前后倾）；`left/right → roll=asin(g[1])`（左右倾）。
**符号（前=正还是负）只记录、不断言**，待现场标定后固化方向约定。

## 2. 阈值来源与口径（关键：区分一手/工程初值）

| 阈值 | 值 | 来源 | 性质 |
|---|---|---|---|
| fallen / limp | 布尔真即急停/失败 | `lib.rs:3925/3927` SafetyState | **一手** |
| gravity 轴语义 | [0,0,-1] 直立、g[0]=前后、g[1]=左右 | `lib.rs:3928-3935` + `md_state_parse.py` | **一手** |
| spike_deg（推动检出） | 3.0° | 12-16 轻推实测脚本 | 工程初值·待现场标定 |
| recover_tol_deg / recover_hold_s | 1.5° / 2.0s | 同上 | 工程初值·待现场标定 |
| baseline_s | 4.0s | 同上 | 工程初值·待现场标定 |
| emergency_tilt_deg | 25.0° | 同上（比站立作业单 45° 更保守） | 工程初值·待现场标定 |
| strong_peak_deg（强推下限） | 12.0° | 本轮新设 | 工程初值·待现场标定 |
| 站立倾角 ±3° / 迈步位移 ≥5cm | 3° / 0.05m | 站立作业单 12-01 + `md_stand_judge.py` | 一手作业单口径 |

判据 verdict：`RECOVERY_PASS / RECOVERY_FAIL / NO_DISTURBANCE / STRENGTH_INSUFFICIENT / EMERGENCY / UNVERIFIED`。
缺 gravity/fallen/limp 帧一律 `UNVERIFIED`，不拿有效帧假判 PASS（负对照已锁）。

## 3. 板在线后的执行顺序（每步物理动作需现场人拍板）

### 前置（零风险，先做）
1. `ping -n 4 192.168.50.216` 4/4；`robotctl health` 确认 healthy/50Hz/bus ok/imu ready/电压 ≥7.2V。
2. **手柄链路硬门（12-17 万无一失总检新增）**：`robotctl pad status` 必须出现 `pad <name> paired` 且 `padd active`。12-13 板证是 `pad none paired`（padd active 但无手柄、`/dev/input` 仅系统节点）⇒ §3.3 走路阶段 C 无速度来源、直接 BLOCKED；按 PS5 可行性文档 §4 先配对一个手柄再进走路。离线判据 `md_gamepad_link_judge.py`（9/9 自检，真判 `GAMEPAD_NONE_PAIRED`）。
3. 电压 <7.2V 先充电（12-16 已从 8.06V 一小时降到 7.66V，务必现场复测）。
4. 平地放手站稳 SOP（速查卡 §3）：`md_flat_stand_sop.py` pre→relax→ground→init→locate，
   到 `HOME_READY_NOT_ENABLED` 才交策略。**不要重跑 0x0B、不要写 EEPROM**（零位已 fold 校好）。

### 3.1 定向推（front / back / left / right，light）
把两个文件上传板侧（判据被执行器 import）：
```
scp .workbuddy/scripts/microduck-stand-walk/md_push_judge.py \
    .workbuddy/scripts/microduck-stand-walk/md_directional_push.py \
    radxa@192.168.50.216:/tmp/
```
每个方向一条（30s，enable 后约 4s 基线窗口再推，推完立即松手）：
```
python3 -u /tmp/md_directional_push.py --direction front --strength light --seconds 30 --run-id F1
python3 -u /tmp/md_directional_push.py --direction back  --strength light --seconds 30 --run-id B1
python3 -u /tmp/md_directional_push.py --direction left  --strength light --seconds 30 --run-id L1
python3 -u /tmp/md_directional_push.py --direction right --strength light --seconds 30 --run-id R1
```
判读：看输出 `judge.verdict`。`RECOVERY_PASS`=该方向被推动且自己回基线；
`NO_DISTURBANCE`+`dominant_axis` 提示推错方向/推太小；`EMERGENCY` 自动收回，停止后续。
记录 `peak_sign` 现场核对「前=正/后=负」方向约定。

### 3.2 强推（strong）
```
python3 -u /tmp/md_directional_push.py --direction front --strength strong --seconds 35 --run-id FS
python3 -u /tmp/md_directional_push.py --direction right --strength strong --seconds 35 --run-id RS
```
峰值 <12° 判 `STRENGTH_INSUFFICIENT`（推力不足、测试无效，不算 PASS）。
强推前现场人扶在旁、随时准备松手/Start 1.5s；脚本 fallen/limp/超 25° 自动 `enable --off`。

### 3.3 行走（复用 md_stand_walk.py）
```
PY=.workbuddy/.venv-paramiko/Scripts/python.exe
printf 'PASSWORD\n' | "$PY" -u md_stand_walk.py A     # 只读预检，全绿才进
printf 'PASSWORD\n' | "$PY" -u md_stand_walk.py ALL   # B站立30s -> C迈步8s
```
- 阶段 C **速度由手柄左摇杆**低速给，脚本不发速度；人扶在旁、随时松手（deadman）。
- 无 stop 键：第一手段是**松摇杆/停 intent**；受控退出 **Start 按住 1.5s** 回 HOME。
- 判据：odom 位移 ≥5cm 且 fallen/picked_up 全 false；odom 恒 0 → `UNVERIFIED` 不假判。
- 录帧旁证：`duck_rec_walk.py` + `md_upright_walk_judge.py`（见速查卡 §4）。

## 4. 急停 / 回滚（一手 cheatsheet 分级，速查卡 §6）

| 级别 | 场景 | 动作 |
|---|---|---|
| ①首选 | 姿态失控/接管即猛冲 | **松摇杆/停 intent**，人扶住（deadman） |
| ②受控退出 | 归位保持刚性 | **Start 按住 1.5s**；脚本等价 `robotctl robot enable --off` |
| ③rest | 过载恢复 | Select 松开停 2–4s |
| ④卸力（慎用） | 必须切电源 | `robotctl robot relax --yes`（会倒，人扶住） |
| ⑤关机 | 结束 | Select 按住 4s |

手柄 X 绑前滚翻，勿乱按字母键。脚本急停门限 fallen/limp/超 25°，finally 兜底收回。

## 5. 验证清单（板在线逐条勾）

- [ ] ping 4/4 + health healthy/50Hz/imu ready/电压 ≥7.2V
- [ ] `robotctl pad status` 出现 `pad <name> paired` + padd active（否则阶段 C BLOCKED，先配对手柄）
- [ ] 平地站稳 SOP 到 HOME_READY_NOT_ENABLED，未碰 0x0B/EEPROM
- [ ] 四个方向 light 推各一条，`judge.verdict` 与 `dominant_axis` 记录齐全
- [ ] 前后/左右至少各一方向 strong，`STRENGTH_INSUFFICIENT` 算无效需重推
- [ ] 行走阶段 A 全绿 → ALL，位移 ≥5cm 且无 fallen/picked_up（或诚实 UNVERIFIED）
- [ ] 每次均为 `RECOVERY_PASS` 之外的情况按 §4 收回并记录，不宣称 PASS
- [ ] 全部证据 JSON 落盘、方向约定现场标定后回填本文档

## 6. 诚实边界

- 本轮为离线准备：**零连板、零 intent、零寄存器写、零 torque/HOME/0x0B、零速度下发**。
- 上次轻推 PASS 采信用户现场「已完全松手」声明，传感器无接触直测。
- 抗扰 PASS 仅证明「策略接管窗口内松手被推能自稳」，不等于强推/持续推/断电被动站立。
- `ship_verdict=NOT_SHIPPABLE` 直到行走、强推、重复抗扰全部现场通过并录证。
