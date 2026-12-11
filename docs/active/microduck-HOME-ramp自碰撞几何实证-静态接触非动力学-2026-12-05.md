# HOME ramp 自碰撞几何实证（MuJoCo 静态接触，非动力学）

日期：2026-12-05（循环深挖第九轮，紧接 PS5 遥控需求后回到第八轮留下的开放问题）
范围：纯离线 MuJoCo 几何 + 已落板级证据；**零板写、零意图、零物理动作**；`ship_verdict=NOT_SHIPPABLE` 不变。

## 1 要回答的问题

第八轮静态审计证明「端点合法 ≠ 路径安全」：从样机零位 raw 到 HOME 的 2s ramp 首帧会把
neck_pitch（150.47°>上限70°）、head_pitch（153.54°>上限90°）硬钳，且 `homing_target()`
逐关节线性插值函数体无 collision/path_plan。但那只证明**源码没有路径规划**，没有回答：
这条 ramp 中间构型到底会不会自碰撞？自碰撞风险有多大？

本轮用 MuJoCo `robot_allcollisions.xml`（141 geom，含全部碰撞几何）逐帧做接触几何实证。

## 2 一手依据

1. control48 `feetech.rs:1220` `position_rad=(raw-zero_raw)*TAU/4096*direction`；
   `:1228 target_raw()` 先 clamp 到 `[min_rad,max_rad]`；`:1319 validate()` 强制 15 关节。
2. control48 `robotd/src/main.rs:127` `HOME_RAMP=2s`；`:1730 homing_target()` 逐关节线性插值。
3. control48 `model.rs:284 DEFAULT_POSITION`（= 训练 `HOME_FRAME`）。
4. MJCF `microduck-hf/src/mjlab_microduck/robot/microduck/robot_allcollisions.xml`（141 geom / 15 joint
   incl. freejoint / 14 actuator）；`allcollisions_contacts.xml` 明确声明 `neck_pitch`↔`jaw_soft`
   为永久幻影接触并在该变体中 `<exclude>`，本工具同样过滤该对。

## 3 关键方法论事实：自碰撞与 base 整体位姿无关

自碰撞是刚体相对几何——所有部件随 base 做同一刚体变换，接触对与穿透深度不变。实证：
base 高度 z ∈ {0.08, 0.12, 0.20}m × base 姿态 {直立, 绕X 30°, 绕Y 45°} 共 9 组，
FIRMWARE 轨迹逐帧 `self_ncon` 序列**完全一致**（8→1→0→…→0）。
⇒ 不知道起点 base 姿态也能可靠判定自碰撞，无需假设机器人当时站姿/朝向。

## 4 实证结果（真板 rezero-preflight.json + hd1910-calibration.local.toml）

| 轨迹 | t=0 自接触 | t=0.05 | t≥0.1 | HOME 端点 |
|---|---|---|---|---|
| NAIVE：原始超限位起点（不做硬钳） | **156** | 133 | 逐帧降到 0（t=0.65 起） | 0 |
| FIRMWARE：按 target_raw 硬钳后起点 | **8** | 1 | **全 0** | 0 |

- 两条轨迹在 t=1 都收敛到 0；HOME 端点独立确认 0。
- 起点 156 个接触集中在头部/颈部与腿/下颌的相互穿透（`jaw_soft`↔`leg`、
  `neck`↔`yaw_roll_motion`、`bearing_roll`↔`ankle_right` 等），与第八轮
  「起点 neck/head 超限位」完全同源。
- 硬钳把 t=0 自接触从 156 降到 8（1/19.5），但**硬钳本身不是无代价**：
  它造成 80.47° 首帧瞬跳（第八轮量化），且 t=0 仍有 8 个穿接触（t=0.05 降到 1，
  t=0.1 清零）——这是几何穿透不是物理碰撞，不能用它推断真实机械撞击。

**结论**：在当前板级零位指纹下，「端点合法≠路径安全」这条风险的**几何分量很小**：
按固件真实行为（硬钳先行），ramp 从第 2 帧起接触几何即洁净。风险主要在**非几何分量**
——动力学失衡、机械公差、舵机力矩、真实地面反力——这些本工具一概不覆盖，必须真机观测。

## 5 固化交付

- 工具 `.workbuddy/scripts/microduck-stand-walk/md_home_ramp_selfcollision_sim.py`：
  10 真判据（model_load/data_complete/joints_mapped/raw_start_selfcollision/clamp_reduces/
  ramp_mid_clean/endpoint_clean/naive_converges/base_invariant/phantom_excluded），
  selftest 5/5（4 负对照：合法起点、不钳、坏模型、缺关节名全红）。
- 证据 `.workbuddy/evidence/home-ramp-selfcollision-sim.json`：
  `HOME_RAMP_SELFCOLLISION_SIM_OK`，PASS 10 / FAIL 0。
- 门禁 §4.33（selftest 5 + 真证据 10 = 15 判据），判据 982→**997**，全量
  `ALL_SELFTESTS_PASS`，`GATE_RC=0`。

## 6 边界声明（不可越界声称）

- `mj_forward` 只算**静态接触几何**，无重力、无执行器、无时间推进——**不是动力学仿真**。
- self_ncon 只说明某构型下刚体互相穿透的接触对数量，**不等于真实碰撞力/机械撞击**。
- 不覆盖：动力学失衡/跌倒、机械公差、舵机力矩与速度、真实地面接触、线缆干涉。
- 结论只对当前 MJCF 与当前板级零位指纹（未重校）成立；重校后须重跑。
- **零板写、零意图、零物理动作**；物理门仍全关（零位样机指纹/homed/torque/policy 全 false）。
  `ship_verdict=NOT_SHIPPABLE` 不变。
