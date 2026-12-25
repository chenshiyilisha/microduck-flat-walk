# 训练间隙研究：官方 v8 配方两处缺口与 `--handoff-s` gate 补齐（2026-12-25）

> 趁 S3v9（`ANrixL`，ETA 2h01m）训练的纯离线一手查证；零 GPU 占用、零板写入、零 intent。
> 证据分档：**源码事实** / **配置事实** / **推断**。边界：`autonomous=false`、`ship_verdict=NOT_SHIPPABLE`。

## 0. 一句话结论

**值得研究的不是再找新权重或调奖励，而是官方 v8「起身恢复」配方在本板被截成了一半、且判决 gate 少了一半。**
1. 官方 v8 是 `ENABLE_JOINT_MASKED_TEACHER` + `ENABLE_WIDE_SPAWNS` **成对启用**；本板只开了遮蔽 + 宽随机中的「随机关节」，**随机朝向 `so3_prob` 与坐姿切片 `sit_prob` 仍 OFF**。
2. 官方明确规定这类改动的 gate = rise battery **+ `--handoff-s`**（遮蔽教师接管学生卡住环境）；本板 `velstand_bench.py` **没有该参数**，过去几轮只用了半套 gate。

## 1. 一手证据链

| 项 | 官方一手 | 本板现状 | 差异 |
|---|---|---|---|
| 遮蔽列 | `velstand_policy.md:234-248`：`expert_mask_cols = range(6,48)`（61D 关节 pos/vel/last action），`expert_mask_tilt_deg=75` | `microduck_velstand_env_cfg.py:470-475`：`ENABLE_JOINT_MASKED_TEACHER=True`、`TEACHER_MASK_TILT_DEG=75.0`、`TEACHER_MASK_COLS=tuple(range(*layout.JOINT_BLOCKS))`=`(6,51)`（65D 含嘴） | **语义对齐**；`distill.py:188-198 expert_input` 只对 `tilted & fallen` 行清列，实现一致 |
| 宽随机起点 | 同文 `:246-247`：prone 切片 50% 随机关节、**25% 均匀 SO(3) 朝向+随机关节**、**5% 坐姿切片** | `:476-480` `ENABLE_WIDE_SPAWNS=False`；`:493-495` 另开 `ENABLE_RANDOM_JOINT_SPAWNS=True`（0.5 / 0.9），注释自述「Only this piece of ENABLE_WIDE_SPAWNS (no random orientation, no sitting slice)」；`:482` `SIT_JOINT_OVERRIDES` 已备好未用 | **缺 SO(3) 与坐姿两个切片**；这正是官方 v7 卡死率最高（random orientation 89%、sitting 88%）的分布 |
| 判决 gate | 同文 `:248`：Gate = rise battery **plus `--handoff-s`**（masked teacher takes over stuck envs），"not a short local run" | `scripts/velstand_bench.py` 仅 `--only probe,rise,push`，全仓无 `handoff` 实现 | **官方 gate 缺一半** |

补充一手（官方注释 `velstand_policy.md:234-244` 与本板 cfg `:440-470` 一致）：
- v7 卡死吸引子：`tilt ~96°`、`head_yaw` 被命令到 −1.56 rad、`left_hip_roll` 顶限；只遮蔽头部列**更差**（`rj_fu` 73→55%），根因在教师对**腿部构型**的响应；全关节遮蔽 75° 在 `alpha_stand` 上救回 93–100% 且 `|ω|` 10.7→6.7 rad/s。
- 禁止「倒地超过 3 s 就丢教师标签让 PPO 自己学」：全域变差（`rj_fu` 74→62%），PPO 在难态最便宜的解是躺平不动。

## 2. 与本板 S2 遮蔽负对照的关系

新 S2 `5999` 在 `md_standup_rise_probe.py --mask-joints` 下从原生 90.6–100% 降到 **15.6–96.9%**（face-up 仅 15.6%）。官方对照用的是 `alpha_stand`（XL330 教师），本板是本板 S2 教师，**不可直接等同**；但两处共同指向：遮蔽增益依赖「教师对零关节输入的响应」与「学生是否暴露过对应卡住构型」。本板 `ENABLE_WIDE_SPAWNS` 的 SO(3)/坐姿切片缺失，使后者未被覆盖（**推断，待单变量验证**）。

## 3. 已固化工具

`md_handoff_gate.py`（纯新增，不动上游 `velstand_bench.py`；`--selftest` **8/8 ALL_PASS**，不建 env、不占 GPU）：
- 复用 `velstand_bench.py` 的 `OnnxMLP` / `Bench` / `RISE_FAMILIES`，同一 6 家族 rise 起点；
- 每步 `down_s = advance_down(tilt, down_s, dt, 75°)`，对 `tilt>75°` 且 `down_s>=--handoff-s` 的 env 用教师接管，教师输入 `obs[:, 6:51]=0`（与 `--mask-joints` 同口径，保留 gravity/ang_vel/命令）；
- 输出每家族 `rec` / `never_rose` / `handoff_env_frac`，与纯 rise 同仪器纵比；
- 用法：`"$PY" md_handoff_gate.py --student <S3v9.onnx> --teacher <standup_..._5999.onnx> --handoff-s 2 --json <out.json>`。

## 4. 下一刀路线（S3v9 判决后）

1. 先跑官方完整 gate：既有 `velstand_bench --only rise` + 新 `md_handoff_gate.py`，看教师接管能否救回学生卡住态；
2. 若仍有大比例 `never_rose`：单变量开 `ENABLE_WIDE_SPAWNS=True`（它会同时关掉 `ENABLE_RANDOM_JOINT_SPAWNS` 分支，SO(3)+坐姿切片一次补齐，属**两切片一起**的捆绑变量，须如实标注非单变量）；
3. 不要把「改遮蔽角 75°」与「开宽随机」混在同一轮，否则无法归因。

## 5. 已排除的方向（省时间）

- **坐后倒资料缺口**：`microduck-坐后倒ID30与neck_pitch-OVERLOAD真因查证-2026-12-25.md` §5 已明确「不需再查资料」，剩余全等定版 sitstand 上板采 ID30 逐帧配对 + 头部实物称重。
- **充电识别**：`/sys/class/power_supply` 空、IIO 无 label、health 无 charging 字段，无一手引脚依据，不猜。
- **第三方权重**：`microduck-查资料最优方案-第三方权重穷尽与65D反向起点课程-2026-12-25.md` 已穷尽；错误128 已翻案在役 `f8612a5f`。
- **侧倒自扶正的固件分支**：control.69 `main.rs` 中技能请求门槛为 `snapshot.enabled && bringup == Ready`（`:2553`），属起身线而非安全守护，等定版 sitstand。

## 6. 边界

纯离线源码/配置查证 + 纯逻辑自检；零 GPU、零板写入、零物理动作、零 intent；`autonomous=false`、`ship_verdict=NOT_SHIPPABLE`。
