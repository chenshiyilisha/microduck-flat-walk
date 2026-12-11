# Pixel-01 / OpenServoSim 借鉴 + domain-randomization 生效判据（2026-12-11）

## 结论先行

用户要求"继续查类似开源机器人项目完善项目"。搜到两个未挖过的候选，都完整拉到本地深挖：

| 仓库 | 舵机线 | 判定 | 固化 |
|---|---|---|---|
| `Justin-Riekehof/Robot-Project-Pixel-DIY-Humanoid`（Pixel-01/Zeroth-01） | **飞特 STS3250/STS3215 同族**（非 XL330） | 真借鉴：sysID、IMU raw chip axes 部署契约、DR"跑了没生效"踩坑、5s vs 30s checkpoint 误判 | ✅ DR 生效判据 |
| `00make/OpenServoSim` | LX/飞特 STS/SCS 总线舵机 | 方法论参考：舵机 vs BLDC 特性对照；UVC 是几何控制器非 RL、Phase4 Sim2Real 未做、189mm/s 是仿真值 → **不借参数** | ❌ 不硬造工具 |

**核心增量**：两个项目各自独立踩到"domain randomization 声称随机化、实际没作用到目标量"的同一个 bug 家族。把它和我方 mjlab+BAM 链的自知结合起来，固化成通用静态判据 `md_dr_effective_judge.py`。

## 一手证据（本地完整源码逐字核）

### A. 我方 mjlab + BAM（`microduck-software/.upstream/hd1910m/microduck_rl`）
- `tasks/mdp.py:6281-6286` `randomize_dof_field_scaled` docstring："under the BAM actuator, dof_frictionloss and dof_damping are zeroed in edit_spec (BAM models friction itself), so scaling them is a no-op"。
- `tasks/mdp.py:3601-3629` `randomize_bam_friction`：明确 stock `dr.dof_frictionloss` 是 no-op，改 `set_friction_scale(env_ids, samples)` 乘 BAM velocity-independent friction budget（生效路径），"No-op on actuators without a friction_scale hook"。
- `tasks/microduck_velocity_env_cfg.py:466-497`：
  - `ENABLE_JOINT_FRICTION_RANDOMIZATION` → `randomize_bam_friction`（活，BAM-native）
  - `ENABLE_JOINT_DAMPING_RANDOMIZATION` → `randomize_dof_field_scaled(field=dof_damping)`（BAM 下 no-op，cfg:487 注释明写 "NOTE: no-op under BAM"——**已披露的知情死配置**）
- `tasks/microduck_velocity_env_cfg.py:455-464`：`pseudo_inertia` 取代在 mjlab 1.3.0 下静默 no-op 的旧 `randomize_mass_and_inertia`（per-env body_mass/inertia 直接写不展开、collapse 成共享值）。

### B. Pixel-01（`.upstream/Robot-Project-Pixel-DIY-Humanoid-main`）
- `sim/train/walking.py:100-123` `FootFrictionRandomizer` 注释："ksim.FloorFrictionRandomizer (geom_friction) never reached the feet"，实现 `pair_friction[:, :2].set(mu)`；显式 `<contact>` pair 覆盖 geom 摩擦。
- `docs/policy-friction.md`：随机化"跑了但没生效"直到实机 parquet 走 2 步打滑、laminate 0.9–4.8s 才发现；`condim 3` 下 Bohr 摩擦根本不参与计算，Gierspitze 76–94°/s 在 sim 只到 24°/s。
- `sim/policies/*/policy_meta.json`：`input.size=64`、`layout_in_order` 逐字段写清；IMU 是 raw chip axes（QMI8658 左眼，`x_imu=[0,-1,0]`、`y_imu=[0,0,1]`、`z_imu=[-1,0,0]` in body axes，站立 chip-Y≈+9.81，原样喂不旋转）；action=MuJoCo joint order 目标角、0=real servo zero。
- `sim/README.md`：5s sweep 会选中过早 checkpoint（`cad2_v9_calm` step45，只看 tempo/安静不看 robustness），要 30s+扰动复核；只看速度会误判（v4 走得直但脚只抬 2cm/70ms = contact-chattering）。

## 固化：`md_dr_effective_judge.py`（离线、零板写）

输入一组随机化事件声明（declared_field / actuator / field_state / alt_path / disclosed），单条判：
- `active` → `EFFECTIVE`
- `zeroed/overridden` + alt_path → `ALTERNATIVE_PATH`（死配置，但同目标量经替代路径生效，不计功）
- `zeroed/overridden` 无 alt_path 且 `disclosed=True` → `DISCLOSED_NOOP`（源码已披露的知情死配置，不计功但不算假绿——如我方 damping）
- `zeroed/overridden` 无 alt_path 且未披露 → `NO_OP_MASKED`（真假绿——如 Pixel-01 geom_friction）

全局：任一 NO_OP_MASKED → `DR_FAKE_GREEN`；否则有死配置 → `DR_DEAD_CONFIG_DISCLOSED`；全 EFFECTIVE → `DR_EFFECTIVE_OK`。

**内置真案例**：我方 BAM 三条（damping=已披露死配置 / friction=有活替代 / armature=生效）+ Pixel ksim 两条（geom=未披露假绿 / pair=生效）→ 真判 `DR_FAKE_GREEN`，counts = DISCLOSED_NOOP 1 / ALTERNATIVE_PATH 1 / EFFECTIVE 2 / NO_OP_MASKED 1。自检 11/11（含去披露变假绿、zeroed 改 active 锚点红、未知字段/空列表/非法 state 负对照）。

**边界**：纯静态规则判定，字段处置由输入声明提供（内置案例的处置有一手源码锚）；不跑训练/仿真、不证明随机值分布、不碰真机；只回答"声明的随机化是否作用到目标量"。自定义事件须由调用方按一手源码如实声明 field_state/disclosed。

## 接入

- 门禁 §4.76（selftest 11 + 真判 1 = 12），判据总数 2060 → **2072**。
- 台账 31 → **32 工具**，`--list` 硬编码同步 32。
- 证据 `.workbuddy/evidence/dr-effective-20261211.json`。
- Skill references 加行。

## 边界与未做

- OpenServoSim 的 UVC/CPG 是位置舵机几何控制，非 RL；其延迟/死区/低通建模思路与我方 BAM plant 已覆盖内容重叠，不照搬参数。
- Pixel-01 的 IMU raw chip axes 判据、5s→30s checkpoint 复核，与我方已有 `md_imu_gyro_consistency_judge.py` / `verify_policy_rollout.py` 同源思想，本轮不重复造工具，仅记入结论。
- 未改板、未写板、`ship_verdict=NOT_SHIPPABLE` 不变。
