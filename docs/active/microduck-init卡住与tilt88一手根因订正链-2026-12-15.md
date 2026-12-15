# 一手根因订正链：init mje=16.574° 卡住 / tilt=88° / 关节没跟到 HOME

日期：2026-12-15
性质：纯离线一手源码 + fanhao 一手文档查证，零板操作
适用：排查「`robot init` 后 mje 超 5° 停住」「tilt 接近 90° 是不是坏了」「站立不稳是不是板坏了」「精确卡在哪颗关节」
配套执行：本链只讲**根因与证据**；照做流程走 `docs/active/microduck-平地放手站稳SOP-fanhao一手-2026-12-15.md` + `md_flat_stand_sop.py`
`ship_verdict = NOT_SHIPPABLE`（全程不变）

## 一句话结论

`mje=16.574°`（12-14 `robot init` 后停住不再收敛）**不是板坏、不是 bug、也不是闭环跟随不上**：
CLI `robotctl robot init` 是**开环位置插值**（按时间推 goal、不读反馈、到点不校验），
某关节因软 P 增益 + 承重 + 站法（手掰歪姿/侧躺/地面顶住）物理没跟到，留下残留误差。
这是 fanhao 一手文档记录的**这类鸭子已知普遍现象**。
处置只有一条：relax → 放平地手拿开让它自己站稳 → init → 再 enable；**不加增益、不改零位、不从歪姿硬拉**。

## 一、tilt=88° 是什么（订正此前"不可信"的错误说法）

一手源码：`control48-full/.../firmware/robotd/src/home_start.rs`（robotd sha dc4594bf 对应源码树）

| 项 | 一手事实 |
|---|---|
| 公式 | `tilt_deg(gravity) = acos(-z / ||g||)` 转度；直立 `g=[0,0,-1]`→0°，侧躺 `g=[1,0,0]`→90°（源码单测 line 221 确认） |
| 字段填充 | `Report.tilt_deg` **无条件填**（不管 reason 在哪一支短路） |
| 结论 | `tilt=88°` 是**真实 gravity 姿态读数**（那一刻机身真侧躺），不是 bug，也不是"limp 态测坏了" |
| reason 短路链 | `home_phase → joints-fresh → imu_ready → torque_confirmed → mje≤5 → tilt≤10`（home_start.rs:127-141） |

**关键归因**：这次 init 的 reason 是「关节实际位置尚未到 HOME（允许 5°）」，在 tilt 分支**之前**就短路了。
所以 `mje=16.57°` 才是拦截主因；`tilt=89.30°` 只是同帧附带的真实侧躺姿态读数，**不是失败原因**。

**订正**：此前多处日志把 limp 态 `tilt=88°` 标成"侧躺读数可能不可信"——错。tilt 是真实重力姿态角，
limp 态只是姿态由现场扶姿决定，不代表传感器坏了。

证据：`evidence/tilt88-semantics-source-resolution-20261215.json`

## 二、CLI `robot init` 是开环，不是闭环跟随（订正此前两版推断）

一手源码：`control48-full/.../firmware/robotd/src/main.rs` 的 `run_init()`

| 路径 | 一手事实 |
|---|---|
| CLI init（本场景） | 先 `io.set_gain(params.policy.gain)`（保证正常刚度，非 `gain_limp=50`），再 `io.interpolate_to(deployment::home(), duration, 20ms)`——**每 20ms 把插值位置写舵机 goal，开环，不读位置反馈**；到点停手，不校验物理到位。`homed=true` 仅表示 ramp 计时完成 |
| daemon 控制环（非本场景） | `Bringup::homing_target()` 每 tick 算 `from→home` 线性插值作 target 下发，随策略 gain 闭环（状态 homing/moving=true）；这是 enable/模式切换内部 ramp，不是 CLI init 主路径 |
| 卡住机理 | 关节被机械卡 / 自重 / 手扶 / 地面顶住 → 跟不上开环 goal → ramp 结束时停在落后位置 → 残留 mje |

**订正**：此前把 init ramp 说成"闭环力矩跟随目标角度"——错，这是 daemon 内部路径的行为。
CLI `robotctl init` 实为 `io.interpolate_to` 开环位置插值，到点不校验。
`mje=16.57°` 既不是"ramp 目标与下发脱节"，也不是"闭环跟随不上"（此前两版推断都不准）。

证据：`evidence/robot-init-ramp-openloop-source-20261215.json`

## 三、为什么离线定不出精确关节，定量收窄到髋 pitch

一手源码：`home_start.rs Guard::observe`（100-176）

- **mje 算法**：`max over 15 关节（除 MOUTH_INDEX=9 → dynamixel id34 mouth）of |actual_rad − contract_home_rad|` 转度；
  tilt/mje 字段无条件填；**mje 排除的是 mouth(id34)，不是 head**（订正此前说法）。
- **契约 HOME 可信**：`deployment::home()` 由 ONNX `model.joints[].home` 注入，与 `model.rs DEFAULT_POSITION` 及训练 baseline 逐关节一致（raw 差全 0）。
  关键值：id12 右髋 +26.24° / id22 左髋 −26.24° / id14 右踝 −25.95° / id24 左踝 +25.95° / id30 颈 +20° / id31 头 +20°。
- **mje 值**：`16.574222253017037°`（S1_after_ramp 与 S2_settled 完全相同，稳定不再收敛）。

**为什么离线定不出精确关节**：
1. init 采集脚本 `_tmp_robot_init_controlled.py` 的 `snapshot()` 只读 `robot.busStatus.guard(max_joint_error_deg)`，
   没读同帧逐关节位置 → 16.574° 是哪一颗没有当场采样；
2. post-init dry-run 的 pos 是 relax 瘫软后读的（verdict=ABORT、torque=None），姿态与 guard 判定时刻不同，
   其逐关节 max=23.16°（颈）对不上 16.574°，不能反推；
3. `BusDynamic` 结构（raw_stream.rs）只含 guard 的 max，不含逐关节 pos。

**定量收窄**（init 前手掰姿换算每关节离 HOME 行程 = ramp 需走角度）：

| id | name | need(°) |
|---|---|---|
| 31 | head_pitch | 30.55 |
| 24 | left_ankle | 21.21 |
| 14 | right_ankle | 20.51 |
| **12** | **right_hip_pitch** | **16.66** |
| **22** | **left_hip_pitch** | **15.95** |
| 21 | left_hip_roll | 7.48 |
| 30 | neck_pitch | 7.35 |

右髋 pitch（16.66°）与左髋 pitch（15.95°）最接近 mje=16.574° → **强提示某髋关节 pitch 在开环 ramp 中没跟到**。
但 caveat：S1/S2 tilt=89.3°（机身近侧躺），开环把 goal 推到 HOME 时若侧躺 / 地面顶住 / 手扶，多关节都可能跟不上；
16.574 只是当时最大者，**无法从 max 唯一反推具体哪颗 → 精确关节 UNVERIFIED，不猜**。

**下次在线只读复现法**：`robot init` 后同一次 RPC 同时读 `robot.busStatus`(guard) + `result.native.joints[]`(15 颗 pos)，
逐关节算 `|degrees(position_rad) − home_deg|` 最大者即卡住关节；并读每颗 goal 判开环是否推到 HOME raw
（goal 到而 pos 落后=物理跟随不足；goal 也没到=命令未下发）。
**goal 不在 RPC 关节字段，只能串口 reg42 读**——本链标注受限。

**订正三处**：mje 排除 mouth(id34) 非 head；busStatus 不含逐关节 pos（在 `result.native.joints[]`，非独立 robot.joints RPC）；post-init pos 是 relax 后状态不可反推。

证据：`evidence/init-stall-localization-20261215.json`

## 四、fanhao 一手交叉验证：这是已知现象，不是板坏

一手来源（`.upstream/fanhao-master-20261202/`）：
`docs/HD1910-20261012-夜-IMU校准与首次迈步.md` §6、`docs/HD1910-20261013-夜-掉电-舵机D与蹭地.md` §5-7、
`踩坑记录.md`、`docs/HD1910-20261012-kissqy整套上机.md`。

| fanhao 一手记录 | 数据 | 对应我们 |
|---|---|---|
| §6「站 HOME 时膝盖会塌」 | 膝盖被压弯 5~9°（左 +8.3 / 右 −6.2，符号相反是镜像），机身前倾最多 17°；P5 增益偏软 + 膝盖承重最大；站法不同停位不同；接管判据 mje≤5°且 tilt≤10°连续 3 帧，过不了就只回 HOME | 我们 S1/S2 mje=16.57°/tilt=89.3° 卡住同类；且我们从手掰歪姿 mje59° init，比 fanhao 站法更差 |
| HOME 被拒 | 别的程序上过力再切过来 → `temporary P/D readback mismatch`，torque-on refused；必须先 `robot.relax` 再 `robot.init` | 对应反复看到的"上力前 torque 已被外部置 1 → 工具 ABORT_TORQUE_NOT_OFF 零写入"；触发置 1 的外部进程仍 UNVERIFIED，但现象同源 |
| 髋横滚往外劈、每次不一样 | 两髋横滚没跟到 HOME，方向左+/右−，0.2~6.9°；地面托脚力落在髋横滚轴外侧约 23mm | 与右髋 pitch 需走 16.66°/左髋 15.95° 卡住一致（承重关节软增益下没跟到） |
| 增益别一下加太多 | 电流拉垮电源；软起步；站 HOME 用训练 P5 偏软，别为站姿加增益 | 解释开环 init 从歪姿拉 HOME 关节跟不上，也提示不要靠加 P 解决 |

**核心认知**：站 HOME 关节没跟到 HOME（mje 超 5°）是 fanhao 一手记录的**已知普遍现象**，
根因 = 训练 P5 软增益 + 关节承重 + 站法不同，**不是我们板坏了**。
正确做法 = 放平地手拿开让它自己站稳再 enable，不加增益、不从歪姿硬 ramp。

**板状态佐证**：evidence 显示 `registers_before_arm=[]` / `servo_parameters=null` / `temporary_gains_applied=false`
⇒ 板上是官方 robotd(v40)，无 kissqy P/D 可调机制；init 按部署合同软 P 开环推 HOME，机理与 fanhao 一致。

证据：`evidence/init-stall-fanhao-literature-20261215.json`

## 五、四份证据索引与一手边界

| 结论 | 证据 JSON | 一手来源 | 板操作 |
|---|---|---|---|
| tilt88 语义 | `tilt88-semantics-source-resolution-20261215.json` | home_start.rs + 单测 | 零 |
| init 开环机制 | `robot-init-ramp-openloop-source-20261215.json` | main.rs run_init | 零 |
| 卡关节定位 | `init-stall-localization-20261215.json` | home_start.rs Guard::observe + 定量 | 零 |
| fanhao 交叉验证 | `init-stall-fanhao-literature-20261215.json` | fanhao-master 4 篇一手文档 | 零 |

**口径一致性自检（2026-12-15 收口）**：上表四份证据与本节索引已由
`md_four_evidence_consistency_judge.py` 做离线一致性判据——真判
`FOUR_EVIDENCE_CONSISTENCY_OK` 10/10，自检 8/8 含 6 组改坏必红（tilt 公式/openloop 语义/native.joints 路径/fanhao 结论/SSOT 索引/ship_verdict）。
证据：`four-evidence-consistency-20261215.json`。判据只查口径漂移，不重做一手采集、
不把 UNVERIFIED 升格为 PASS；精确卡关节、torque 触发进程、自主站立仍按下列边界处理。

**仍未闭环（UNVERIFIED，不猜）**：
- 精确卡住的是哪一颗关节 —— 需在线 `robot init` 后同帧读 `native.joints[]` 逐关节 pos + 串口 reg42 goal；
- 12-14 上力前 torque 被外部置 1 的触发进程 —— 现象与 fanhao 同源，但具体触发源未查；
- 自主站立能力 —— enable 交策略仍未取得合法 `STAND_PASS`；手扶 30s 只记 `HAND_ASSISTED_HELD_30S_NOT_AUTONOMOUS`。

全程零板操作、零 intent、零寄存器写、`ship_verdict = NOT_SHIPPABLE` 不变。
