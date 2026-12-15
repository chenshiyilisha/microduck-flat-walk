# 真机 SOP：平地放手站稳（init 卡住/站立不稳时的正确处置）

日期：2026-12-15
适用：板在线后，从歪姿/瘫软/上力态恢复站立、或 `robot init` 后关节没跟到 HOME（mje>5°）时
一手依据：`fanhao-master-20261202/docs/HD1910-20261012-夜-IMU校准与首次迈步.md` §6 + `踩坑记录.md`
执行脚本：`.workbuddy/evidence/_state_recheck_2014/md_flat_stand_sop.py`（自检 20/20 ALL_PASS）
`ship_verdict = NOT_SHIPPABLE`（全程不变）；**手扶站立 ≠ 自主站立**

## 一、为什么要这套 SOP（先纠正一个认知）

12-15 两次离线源码定性 + fanhao 一手交叉验证，结论已经确定：

1. **这不是板坏了，是这类鸭子的已知正常行为。** fanhao §6 标题就叫"站 HOME 时膝盖会塌"：
   HOME 用训练时的 **P5 软增益**，膝盖承重最大，站法不同（扶不扶、脚平不平）停位就不同，
   关节被压弯 5°～9°、机身前倾最多 17°；robotd 接管前要求每关节离 HOME ≤5°、倾斜 ≤10°、
   连续 3 帧，过不了就只回 HOME。我们 `mje=16.57°`/`tilt=89.3°` 卡住就是这一类。
2. **正确处置只有一条**：放平地、手拿开、等它自己站稳，再交策略。
   fanhao 原文明确"**别为站姿加增益**"（偏离训练条件、电流还会拉垮电源）、
   "每次都变的那部分不是零位，别为它改零位"。
3. **禁止两件事**：从歪姿硬开环 ramp（我们就是从离 HOME 59° 的手掰姿硬拉，所以卡得更狠）；
   加增益/改零位硬凑。

## 二、一手字段口径（已查证，2026-12-15）

| 需要的量 | 正确 RPC 路径 | 备注 |
|---|---|---|
| 逐关节位置 | `robot.busStatus` → `result.native.joints[]` → `id`/`name`/`position_raw`/`position_rad`/`feedback_fresh` | **不是**独立 `robot.joints` RPC（纠正此前措辞） |
| 站立门 | `result.home_start_guard` → `ready`/`max_joint_error_deg`/`tilt_deg`/`reason`/`stable_samples` | mje 排除 mouth(id34)，`MOUTH_INDEX=9` |
| 状态位 | `result.homed`/`phase`/`policy_enabled` | 顶层 |
| 电压/健康/IMU | `robot.health` → `result.battery.volts`/`healthy`/`imu.ready` | — |
| goal | **不在 RPC 关节字段**，只能串口 reg42 读 | 本 SOP 不把 goal 当硬门，标注受限 |

- `position_rad` 单位是**弧度**（`feetech.rs:1220` = `(raw−zero_raw)·TAU/4096·direction`）；
  判据阈值是度，比较时先 `degrees()`。
- HOME 契约角来自 `official-home-pose-target-raw-20261214.json`（与 model.rs / 训练 baseline 一致，闭环误差 0.0436°）。
- 单关节误差 = `|degrees(position_rad) − home_deg|`，全 14 关节（除 mouth）取最大 = mje。

## 三、SOP 步骤（按顺序；每步独立拍板，任一门不过即停）

### 步骤 0 — pre 只读前置门（我远程做，零动作）
```
python md_flat_stand_sop.py --stage pre
```
门：`robotd=active` + `sock` 存在 + 电压≥7.2V + healthy + imu.ready + policy 未开。
不过 → `ABORT_PRE_GATE`，不做任何后续。

### 步骤 1 — relax 彻底卸力（物理动作，需你拍板）
```
python md_flat_stand_sop.py --stage relax --apply --yes
```
一手（踩坑记录:502）：用别的程序上过力 → HOME 被拒（`temporary P/D readback mismatch`），
必须先 `relax` 再 `init`。执行 `robotctl robot relax --yes`，回读 15 颗 torque 全 off 才过。
**卸力后会瘫倒，人先扶住。**

### 步骤 2 — 平地放手站稳（物理，你做；脚本只记录确认）
```
python md_flat_stand_sop.py --stage ground --confirm FLAT-HANDS-OFF
```
1. 放平地（非桌沿/非软垫），脚底平贴地面；
2. 手扶到接近正立，**不持续施力支撑体重**；
3. **手拿开**，等几秒让它靠自身软 P 站稳。
fanhao §6 关键：别为站姿加增益，别从歪姿硬拉。脚本只在收到 `FLAT-HANDS-OFF` token 时才认为已放手。

### 步骤 3 — robot init 上力回 HOME（物理动作，需你拍板）
```
python md_flat_stand_sop.py --stage init --apply --yes --ground-confirmed
```
执行 `robotctl robot init`（开环把关节按 2s ramp 推到 HOME），等 3s settle。
注意：CLI init 是**开环位置插值，到点不校验物理到位**（源码 `main.rs run_init`）；
所以必须靠步骤 4 的实际位置判定，不能只看"init 成功"。

### 步骤 4 — 同帧 joints 定位 + 判定（我远程做，只读；不过则受控 relax 收回）
```
python md_flat_stand_sop.py --stage locate
```
同一次/相近 RPC 读 guard + native.joints，逐关节算离 HOME 角度，判定：

| verdict | 含义 | 处置 |
|---|---|---|
| `HOME_READY_NOT_ENABLED` | mje≤5、tilt≤10、homed、ready 且连续≥3 帧 | 保持上力站姿；交策略另走工具独立拍板 |
| `MJE_BLOCK_NOT_HOME` | mje>5，报最差关节（膝塌/髋没跟到） | 受控 relax 收回 → 回步骤 2 重放平地；**不加增益** |
| `TILT_BLOCK` | tilt>10（身歪/IMU 偏/近侧躺） | relax 收回 → 扶正/查 IMU 零点 |
| `ABORT_NOT_HOMED` / `ABORT_POLICY_ON` / `UNVERIFIED_*` | 状态异常或证据不足 | 停手人工核查，不假判 PASS |

`joints` 输出按偏差降序，`worst_id` 即最可能卡住的关节（上次离线定量收窄到右/左髋 pitch）。
goal 是否推到 HOME raw 需 init 后同帧串口 reg42 读，**本 SOP 未做，标注受限**。

### 步骤 5 —（不在本脚本）交策略站立
判定 `HOME_READY_NOT_ENABLED` 后，用已有 `_tmp_enable_stand_monitored.py` 独立拍板：
enable 交策略 + 30s 受控观测。口径不变：手扶 30s 只记
`HAND_ASSISTED_HELD_30S_NOT_AUTONOMOUS`，`autonomous_stand_pass=false`，不升级为自主站立。

## 四、安全不变量

- 默认 `--plan` 只打印、零板动作；物理动作（relax/init）必须 `--stage X --apply --yes` 逐项拍板。
- 全程**不写 goal/offset/0x0B/intent、不改增益、不步行**；脚本只调官方 `robotctl` 的 `relax`/`init`。
- 判据函数纯函数化，本地假件自检 20/20（含 mouth 排除、unreadable、各门负对照），改坏必红。
- 全程零板操作（本轮板离线，只写工具+文档+自检）；`ship_verdict=NOT_SHIPPABLE` 不变。
