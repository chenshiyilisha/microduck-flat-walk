# MicroDuck 站立行走 · 现场速查卡（2026-12-16）

> 用途：板已在线、人到板边时，**照此顺序做**。每步给「做什么 / 命令 / 预期 / 怎么判 / 不过怎么办」。
> 一手依据：fanhao `servo-web/README.md:15`、`fold_contact/README.md:24`、`踩坑记录.md:181/515/138`、
> `docs/robot/cheatsheet.md:543-546,571`（手柄急停分级）、`HD1910-20261012-夜` §3/§4/§6/§7、
> 平地放手站稳 SOP（2026-12-15）、`md_stand_walk.py`、`md_flat_stand_sop.py` 源码。
> 全程 `ship_verdict=NOT_SHIPPABLE`；**手扶站立 ≠ 自主站立，能走几步 ≠ 走得稳**。

## 0. 今日结论先行（务必先读，避免走错）

**零位已经按 fold 校好，不要再跑 0x0B、不要写 EEPROM。** 一手证据：
12-02 fold 重校 applied 报告 PASS + 今日实测 15 颗 offset 多数与之一致 + 折叠姿态下 reg56
读数（22=950/23=1022/12=3132/13=3129）≈ fold 目标（1025/1025/3071/3071）；
折叠姿态核对判据二次订正后零 FAIL、全部关节在各自硬门内（膝 23/13=4.22°/5.10° 在 6° 内）。
当前 `calibration.toml` 全 2048 是 fold `centered-at zero` 的**正确**状态，不是"样机未校"。

**所以现场第一步是"上力站稳"，不是"重校零位"。** 旧状态卡（12-15）写的
"先做 0x0B 零位重校"已过时，勿照它做。

> **官方校准防呆（12-17 借鉴固化）**：万一确需重校——①试摆站姿后**禁止**再设 0 位（会把站姿写成
> 新零位）；②进入标定只上力矩、不写 0 位，逐关节微调后再设。一手出处与本地等价铁律见
> `microduck-官方与社区教程借鉴固化-分层落地-2026-12-17.md` §3 G2。

## 1. 环境与调用约定（敲命令前先看）

| 项 | 值 |
|---|---|
| 板地址 | `192.168.50.216`，用户 `radxa` |
| SSH 口令 | `.workbuddy/credentials.local.md`（gitignore 保护），**仅内存读取，不进 argv/日志/git** |
| 板侧工具本轮新增 | `md_collect_current_raw.py`（只读采 15 关节 raw，已上传 `/tmp/`） |
| 主机 Python（带 paramiko） | `.workbuddy/.venv-paramiko/Scripts/python.exe` 或 `microduck-software/.venv-mjlab/Scripts/python.exe` |
| 站立 SOP 脚本 | `.workbuddy/evidence/_state_recheck_2014/md_flat_stand_sop.py`（自检 20/20） |
| 走路脚本 | `.workbuddy/scripts/microduck-stand-walk/md_stand_walk.py`（venv 下 SELFTEST 30/30） |
| 就绪度判据 | `.workbuddy/scripts/microduck-stable-motion/md_stand_walk_readiness_20261216.py`（自检 8/8） |

> 注意：`md_stand_walk.py` / runner 依赖 paramiko，**必须用上面的 venv python**；
> 系统 `python` 会报 `ModuleNotFoundError: paramiko`。

## 2. 到板第一件事：只读体检（零风险，不需要拍板）

先确认板仍是今天体检时的健康态：

```
ping -n 4 192.168.50.216
```
- 预期 4/4 通。
- 再跑一次 `robotctl health`（口令经 stdin，不落盘）：确认 `healthy=true`、50Hz、bus ok、imu ready、
  电压 ≥7.2V（今日 8.045V/91%）。
- 任一不过 → 停，记录 BLOCKED，不做物理动作。
- **最近实测（12-16 19:30，`health-20261216-1925-recheck/`）**：healthy、50.1Hz、bus ok、imu ready，
  robotd/configd/btd/padd/tofd 全 active；**电压 7.66V(66%)**，较 18:32 的 8.06V 一小时降 0.4V。
  到场务必先复测电压：**<7.2V 先充电再做**站立/走路（大电流动作，别用余量硬上）。

## 3. 站立：平地放手站稳 SOP（唯一现场第一步）

SSOT：`docs/active/microduck-平地放手站稳SOP-fanhao一手-2026-12-15.md`。
每条物理动作需你拍板；`--plan` 只打印零动作。

| 步 | 命令 | 谁做 / 前置 | 预期与判定 |
|---|---|---|---|
| 0 | `python md_flat_stand_sop.py --stage pre` | 我远程只读 | `robotd=active`+sock+电压≥7.2+healthy+imu.ready+policy 未开。不过→`ABORT_PRE_GATE` |
| 1 | `python md_flat_stand_sop.py --stage relax --apply --yes` | **你拍板**，物理卸力 | `robotctl robot relax`，回读 15 颗 torque 全 off。**卸力后会瘫倒，人先扶住** |
| 2 | `python md_flat_stand_sop.py --stage ground --confirm FLAT-HANDS-OFF` | **你做** | 放平地、扶到近正立但不持续支撑体重、**手拿开**等几秒。fanhao §6：别加增益、别从歪姿硬拉 |
| 3 | `python md_flat_stand_sop.py --stage init --apply --yes --ground-confirmed` | **你拍板**，物理上力 | `robotctl robot init` 开环 2s ramp 推到 HOME，等 3s settle。注意 CLI init 到点不校验物理到位 |
| 4 | `python md_flat_stand_sop.py --stage locate` | 我远程只读 | 逐关节算离 HOME 角：`HOME_READY_NOT_ENABLED`(mje≤5/tilt≤10/连续3帧)=可交策略；`MJE_BLOCK`/`TILT_BLOCK`=受控 relax 收回→回步骤2重放平地，**不加增益** |

- 步骤 4 的 `joints` 按偏差降序，`worst_id` 是最可能卡住的关节（历史定量指向左右髋 pitch）。
- 交策略站立（步骤 5）**另走工具独立拍板**，不在本 SOP 内；手扶 30s 只记
  `HAND_ASSISTED_HELD_30S_NOT_AUTONOMOUS`，`autonomous_stand_pass=false`。

## 4. 走路：人扶 + 手柄给速度（低速短距）

SSOT：`.workbuddy/scripts/microduck-stand-walk/md_stand_walk.py`（阶段 A 站立、B 倾角/无摔、C 迈步）。

- **速度只能来自手柄摇杆**：一手确认 `robotctl` 没有下发速度的命令，CLI 只有 `robot do <skill>`
  一次性技能。本脚本**不发速度指令**，只采 odom 跨度 + fallen 判定。
- 现场操作：人扶在旁，低速轻推左摇杆前进、采样约 8s；**随时准备松手**（deadman）。
- 🔴 **没有 stop 键**（一手 cheatsheet:571 原文："There is no stop button: release the sticks
  and the robot stands, and robotd's deadman stops it"）：**第一手段是松开摇杆 / 停 intent**，
  robotd 的 deadman 让鸭子自己停住。别去按字母键（X 绑的是前滚翻）。
- 受控退出：**Start 按住 1.5s** = HOME 姿势、电机保持刚性、策略关闭，从任何状态归位。
- 脚本急停：`sudo robotctl robot enable --off`（受控收回，不卸力不摔机；脚本在
  fallen/picked_up/>45° 自动触发，finally 兜底）。分级见 §6。
- 录帧旁证：`python3 duck_rec_walk.py 秒数 输出文件`（含 odom/gyro/head），
  再 `python md_upright_walk_judge.py` 判 `UPRIGHT_WALK`。
- 判据不过（fallen 缺失当 UNVERIFIED、位移不足、倾角超）→ 不宣称走路成功，收回重来。

## 5. 低压听感（可独立，静止无人扶机态）

- 降压 ≤7.00V，`md_lowbat_trigger_probe_board.py` 阈值 7.00/7.16/60s（从 model 常量派生）。
- 必须在**静止、无人扶机**态做；今日 8.06V 空闲真判 `NOT_TRIGGERED` 属预期。

## 6. 急停 / 回滚速查（一手 cheatsheet:543-546,571 分级）

**没有 stop 键。** 按从轻到重，优先用前两级；越往后越激进、越需要人扶住防摔。

| 级别 | 场景 | 动作 | 依据 / 后果 |
|---|---|---|---|
| ①首选 | 姿态失控、想停、接管即猛冲 | **松开摇杆 / 停 intent**，人扶住 | 松杆后鸭子站住，robotd deadman 让策略停（cheatsheet:571）。**不是按 stop** |
| ②受控退出 | 要把一切归位、保持刚性 | **Start 按住 1.5s** | HOME 姿势、电机刚性、策略关（:544）。脚本侧等价 `sudo robotctl robot enable --off` |
| ③rest | 过载跳闸后恢复、不想拔电池 | **Select 松开停在 2–4s** | `robot.rest`：坐→rest 姿→扭矩关 + 舵机重启（:545）；再按 Start 站起 |
| ④卸力（慎用） | 必须切电源、有人扶住 | `sudo robotctl robot relax --yes` | 切电源、**鸭子会倒下**，只在人扶住时用（:452）；不是急停 |
| ⑤关机 | 结束 | Select 按住 4s | `robot.shutdown`，随后的松开无动作（:546） |

> 手柄按键提醒：**X 绑的是前滚翻，别乱按字母键**；Start 按一下=上力回 HOME、再按一下=策略接管切换。

**其它回滚：**

| 场景 | 动作 |
|---|---|
| 上力被拒（P/D mismatch） | 先 `relax` 再 `init`（踩坑记录:502） |
| init 后 mje/tilt 不过 | 受控 relax 收回 → 平地放手重放；**不加增益、不改零位** |
| 接管即摔/猛冲 | 松杆+Start 1.5s 归位 → **优先查 IMU 零点**（摔过/碰线/换线后偏差 >1–2° 重校 `imu_mount_quat`），不是模型问题 |
| 零位怀疑被改坏 | 回滚副本 `E:/tmp/hd1910-calibration.prezero-20261216-183542.toml`（今日正式预检抓取）；注意髋横滚外劈每次不同是体重压的，别为它改零位 |
| 掉电丢证据 | 黑匣子 `duck-rec` + `duck-journal` 今日已 active，保持开启；供电避免移动电源 PD 诱骗（过流退回 5V） |

## 7. 诚实边界（不可越过）

- `can_claim_zero_calibrated / pose_correct / stands / walks / autonomous` **恒 false**；
  通过任一判据 ≠ 零位物理确认 ≠ 可上力 ≠ 站得稳 ≠ 走得动 ≠ 自主。
- 偏航缺口（yaw 开环漂移、速度比 0.881）尚未解决，走几步也可能歪。
- 物理动作全程由**现场人**执行；AI 只读体检/判读/导航，零写板、零 intent、零 torque、零 HOME、零 0x0B。
- 每步物理动作独立拍板；回读 PASS ≠ 站立 PASS ≠ 可步行。
