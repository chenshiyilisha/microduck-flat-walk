# MicroDuck 稳定性安全网深挖（一手源码防摔机制与量化判据）

日期：2026-12-09
边界：纯离线源码深挖 + 只读板态证据核对；零 intent / 零扭矩 / 零写板 / 零提交。
`ship_verdict=NOT_SHIPPABLE` 不变（物理门未过）。

---

## 0. 本轮回答的问题

上一轮判定「真机当前不能动、卡在 L2_GUARD_BLOCKED（人手摆 HOME 姿）」。
本轮不碰那个物理门，改答一个更本质的问题：

> **即使摆好姿、上了力、启动了 policy，机器人凭什么"稳"？稳的机制是否真的焊在源码里？**

结论：**稳不是靠 policy 本身，而是靠一组一手可锚的运行时安全网**。它们决定
丢帧不摔、IMU 冻结不摔、电压跌落不摔、动作不抖。本轮把 24 条安全网常量
逐字锚进 `control48-source-20261202`（板上 build 锚，非 pollen v0.15.1），
做成可执行防回归判定器。

---

## 1. 六类防摔安全网（全部一手锚）

### 1.1 丢帧保持姿态（joint recovery）— 最关键的防摔网

`duck-control/src/feetech.rs`：
- `1634` `JOINT_COAST_TICKS = 3`
- `1635` `JOINT_COAST_MAX_AGE = 80ms`
- `2173-2176` 原文：「The official control loop owns sample age: briefly coast on the last
  observation, then **command the last measured pose until reads recover**. Rejecting that
  hold because of its age would turn a read loss into a write failure and **release torque**」
  —— 拒绝 hold 会把读丢失变成写失败进而**释放扭矩 = 摔倒**，这是设计使然。
- `2178` 写目标必须有 completed sample；`2180` 目标必须 finite（防 NaN 写入）。
- `2200` `command_clamps_total` 累计限幅次数，可观测。

**板态实测印证**：`online-probe-20261209.json` 的
`joint_recovery = per_joint_three_tick_coast_then_hold`、`read_recovery = fresh`、
`fresh_sample = true`、`all_joints_fresh = true`。
⇒ 运行时安全网确实在生效（但当前是 held 态，不证明运动中稳）。

### 1.2 IMU 新鲜度与冻结检测 — 防"拿旧姿态做错误修正"

`feetech.rs:1081` 板侧：`transaction_us + age*1000 <= 50_000`（50ms 窗口）。
`duck-control/src/trunk_imu.rs` 主机侧：
- `180` `HOST_IMU_MAX_AGE = 50ms`
- `183` `HOST_IMU_SETTLE = 1s` —— 原文「A restarted fusion reports an orientation before
  it has settled on one, and **gravity is what fall detection trusts**」⇒ 重启后 1s 内拒绝样本。
- `185` `HOST_IMU_REPEATS = 3` —— 连续 3 次重复序号=流冻结。
- `237-244` `epoch_started_at` 稳定期检查。
- `199-200` 拒绝统一前缀 `Feetech IMU not ready or stale`，主机/板侧故障同处理。

**这意味着**：刚上电/IMU 重启后**不该立刻动**——融合未稳定时 gravity 是假的，
跌倒检测会误判；这正是 gate 链里 IMU ready 的深层原因。

### 1.3 目标滤波契约 — 防"动作抖动"

`deployment.rs:415-420` 逐字契约（缺一即拒加载）：
| 字段 | 期望值 | 含义 |
|---|---|---|
| `control_hz` | `50.0` | 50Hz 控制周期 |
| `stage` | `joint_position_target_after_home_and_scale` | 滤波在 home+scale 之后 |
| `reset` | `first_target_passthrough_per_environment` | 每环境首帧直通，避免滤波残差 |
| `update` | `once_per_policy_step` | 每 step 更新一次 |
| `previous_action_observation` | `raw_policy_output` | 前一动作观测=原始输出（不喂滤波后目标，否则语义漂移）|
| `onnx` | `external_filter_not_baked_into_graph` | 滤波在图外，不烘进 ONNX |

`deployment.rs:390` EMA 校验 `0<=ema<1`；`head_lowpass`/`legs_lowpass` alpha 必须匹配训练值。
已有 `md_deploy_contract_audit.py` 覆盖 prev-action 语义与 joint table；本轮判定器补的是
上面这些**运行时时序常量**（不重复造）。

### 1.4 scale 不重复乘 — 防"动作幅度错乱"

`deployment.rs:122-131` `uses_global_action_scale()`：走路用保存的 walking scale，
恢复（recovery）用官方 standing scale，二者都不二次乘训练 scale。
`deployment.rs:843` recovery 教师 `base scale 1.0 and direct`。
⇒ 走动与跌倒恢复的幅度语义分离，避免恢复时动作过冲。

### 1.5 关节限幅 — 防"超程损坏"

`deployment.rs:133-145` `clamp_command()`：twist(3)/head(4)/body.z/roll/pitch 分别 clamp 到
权威 limits 表。
`feetech.rs:1228-1249` `target_raw()` 每关节按 min/max clamp 并回报 `clamped` 标志。
记忆铁律：ONNX 数学无界（+100→315），200 步反馈经验收敛（`ONNX_BOUND_UNBOUNDED_FEEDBACK_STABLE`），
**靠 safety clamp 兜底**——这就是兜底的实体。

### 1.6 电压 sag — 稳的隐藏变量

`duck-control/src/model.rs`：
- `106-109` 无 fuel gauge / ADC，唯一测量是舵机上报的供电电压，**负载下 sag、站定恢复**。
- `118` `BATTERY_FULL_V = 8.2`；`122` `BATTERY_EMPTY_V = 6.6`（usable-under-load sag floor，
  非电芯保护点）。
- `133-138` `battery_percent()` 线性映射，非有限/非正=0。

**板态实测**：`nominal_voltage=7.4`、`voltage_adapt=true`、`voltage_scale_mult=0.977...`
⇒ 电压适配在生效；低电压时动作幅度自动收敛，防止"sag 时还满幅动作导致摔"。

---

## 2. "稳"的可量化判据（区分已证实 / 待实采）

| 指标 | 来源 | 状态 |
|---|---|---|
| 控制频率 50Hz | 源码 `control_hz=50.0` | 源码已证实 |
| 关节 holding 阈值 3 tick / 80ms | 源码 + 板态 `joint_recovery` 字段 | 源码+板态已证实 |
| IMU 新鲜度 50ms / settle 1s / repeats 3 | 源码 + 板态 `fresh_sample` | 源码+板态已证实(held 态) |
| 动作滤波 alpha (head/legs) | 源码契约（须=训练值） | 源码已证实，板载实际值 UNVERIFIED（未读 deployment contract）|
| 电压 sag 下限 6.6V | 源码 + 板态 `voltage_scale_mult` | 源码+板态已证实 |
| 站立五项（fallen/gz/policy/gain/跟随≤0.07rad） | `md_verify_five.py`（项目既定判据）| 工具已备，未实采运动帧 |
| 多帧无摔倒 + 倾角<3° + 位移随指令单调 | 上一轮路径判据 | 待运动实采（当前不能动）|

🔴 **诚实边界**：当前 torque off、held 态，没有任何运动帧。上面标"板态已证实"的是
**held 态观测**，只能证明安全网机制在线，不能证明"运动中稳"。真正的"稳"判据
（五项 + 多帧无摔倒 + 倾角 + 位移单调）必须等物理门开、上力后实采才能判定。

---

## 3. 固化产出：稳定性安全网防回归判定器

一条命令（已入台账 `stability-safety`，进统一门禁）：
```
PY="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
J="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-stable-motion/md_stability_safety_judge.py"
"$PY" -u "$J"              # 24 条一手锚判定 + 落证据
"$PY" -u "$J" --selftest   # 8/8（4 组改坏必红负对照）
```
- 真判定：`VERDICT STABILITY_SAFETY_NET_OK PASS 24 FAIL 0 TOTAL 24` rc=0
- 负对照：抹空源码全红 / 改坏 IMU 50ms→500ms 红 / 滤波阶段改红 / 电压 6.6→5.0 红
- 证据：`.workbuddy/evidence/stability-safety-20261209.json`
- 门禁 §4.62（selftest 8 + 真锚 24 = +32）

**价值**：这是防回归门禁——如果以后谁改了源码把 holding/IMU settle/滤波契约/电压下限
拿掉，判定器立刻变红，而不是等机器人摔了才发现。

---

## 4. 从"机制在线"到"真稳"的路径（未变，仍待拍板）

机制层已就绪（本轮证实 24 条安全网在线），但物理门仍关：
1. 人手把机身摆回 fold/HOME 姿（133° → ≤5°）——软件不能代劳
2. 0x0B 零位重校（写寄存器，需拍板）
3. 姿态 ready → 授权上力 → guard 连续 3 帧 ready
4. 站立五项全过 + 多帧无摔倒 + 倾角<3° → 再低速走（≥0.15m/s 避开死区）

上一轮三件事仍待拍板：①摆姿+零位重校 ②授权上力验证 ③硬件 E-Stop/独立故障域。
**在那之前保持 held 不动是正确且安全的。**

---

## 5. 边界与铁律

- 全程只读源码 + 只读板态证据；零 intent / 零扭矩 / 零写板 / 零提交
- 一手源按板上 build 锚 `control48-source-20261202`；pollen v0.15.1 曾误判，勿混
- `UNVERIFIED≠PASS`、`COLLECTED≠PASS`、`accepted≠物理动作`
- 铭板"安全网在线"≠"运动中稳"——后者需运动实采，当前 UNVERIFIED
