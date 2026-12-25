# MicroDuck 继续研究：31° 起身前倾梯度分解 + 已卸力坐姿守卫（2026-12-25）

> 证据分档：**源码事实 / 仿真现象 / 实机事实 / 推断**。本轮板端零策略写入；后台 `hYenOD`（2048×6000 大样本 StandUp）未打断。

## 1. 结论先行

1. **31° 前倾不是「upright 权重不够」，而是 `posture_stillness` 的倾角门给 31° 静态前倾发了 ~96% 的静止奖励峰值**（源码+数值事实）。S4d 加性放大 `upright_while_tall` 破坏 SIT/STAND 平衡，S4e 收窄 `posture_composite.upright_std` 把 31° 推进高斯梯度沙漠，两条都已实证失败。**下一个干净单变量应是收紧 `posture_stillness` 的 `tilt_full_deg 25→15`、`tilt_zero_deg 60→35`**（推断，待 GPU 空闲后跑 S4f 验证）。
2. **「坐姿卸力侧倒后无法自扶正」在现有 control.69 + 现有权重下是真边界，不是卸力线的失败**：官方 `LimpFall` 只接「正在下落且未 fallen」，`auto_recover` 与 `LB recovery` 最终都落到同一个 `stand_test` 823g 权重；板端 `robot.busCommand` 需 `--commissioning` 启动模式，motion 模式下不可用。已落地 `md_auto_bringup.py` 的**已卸力坐姿守卫**，避免再人为把安全坐姿掀成侧倒。
3. 长期路线参照 HoST（RSS 2025）与 balance-informed RL：多 critic 分组 + 竖直拉力探索课程 + 动作边界 β 课程；等大样本 StandUp 结果出来再决定是否升级训练框架。

## 2. 31° 前倾的梯度分解（一手源码事实）

文件：`mr65d-src-hd1910/src/mjlab_microduck/tasks/microduck_sitstand_env_cfg.py`、`.../tasks/mdp.py`。

- `mdp.py:906` `body_upright_linear = 1 - 2(qx²+qy²) = cos(tilt)`，权重 2.5；`mdp.py:2772` `upright_while_tall` 同轴乘高度 smoothstep 与 `(1-alpha)`（STAND 门），权重 1.5；两者在任意倾角都有非零梯度。
- `mdp.py:7123` `posture_stillness` = `exp(-(v/0.05)²) * z_gate * tilt_gate * ramp_done`，权重 **2.0**；其中 `tilt_gate = smoothstep((cos_tilt - cos(60°)) / (cos(25°) - cos(60°)))`。
- `cfg:443-444` 当前 `tilt_full_deg=25.0, tilt_zero_deg=60.0`；`cfg:471` `posture_composite.upright_std=0.40`（0.25 为 S4e）。

数值分解（Python 实算，非手推）：

| 倾角 | `cos_tilt` | stillness 门（25/60，在役） | stillness 门（15/35，候选） | composite upright 因子 σ=0.40 | σ=0.25（S4e） |
|---:|---:|---:|---:|---:|---:|
| 5°（坐姿） | 0.9962 | 1.0000 | 1.0000 | 0.9535 | 0.8853 |
| 15° | 0.9659 | 1.0000 | 1.0000 | 0.6516 | 0.3340 |
| 25° | 0.9063 | 1.0000 | 0.6391 | 0.3042 | 0.0475 |
| **31.29°（S4c/S4e 停点）** | 0.8545 | **0.9555** | **0.1464** | 0.1551 | **0.0085** |
| 35° | 0.8192 | 0.8817 | 0.0000 | 0.0971 | 0.0026 |

机制解释（推断，与两次阴性实验一致）：
- S4d 把加性 `upright_while_tall` 1.5→6.0：全局加性压力同时改变 SIT/STAND 评分，结果 sit 100%→13%、refused 58%，只降 tilt 2.66°（净回归）。
- S4e 把 `upright_std` 0.40→0.25：31.29° 的因子从 0.1551 掉到 0.0085，高斯已进平坦区、局部梯度趋零，策略拿不到「往直立走」的引导，tilt 反而 32.2°，sit 93%/tip 87%。
- 候选 S4f：`posture_stillness.tilt_full_deg 25→15, tilt_zero_deg 60→35`。坐姿 5° 门仍 1.0000（不伤坐下），31.29° 仍保留 0.1464 的梯度而非归零，35° 归零；直接撤掉「31° 静止」的 ~1.91 分峰值，同时不动坐在上面的 upright 压力与复合高斯。属干净单变量，须 1024×2000 从零重训 + 同仪器 G5 对照。

## 3. 已躺倒/已卸力侧倒自扶正：一手边界

| 机制 | 源码事实 | 对本板适用性 |
|---|---|---|
| 官方 `LimpFall::Idle/Limp/Posing` | `robotd/src/main.rs:218-233, 4728-4830`：`Posing` 从实测落地姿态斜坡回 `DEFAULT_POSITION`（~1 s，gain_limp=50）；但 `Idle` 要求 `was_driving && !safety.fallen()` | 只接「正在下落」，**已躺倒不触发**（`main.rs:4766` 注释明写，防止起身摇晃陷入死循环） |
| `auto_recover` | `main.rs:5445-5483`：已倒且静止时 `request_home_skill(stand_test)`，上限 `AUTO_RECOVER_MAX` | 最终仍落到 823g `stand_test`，对坐姿卸力侧倒姿态 OOD |
| `LB recovery` | `main.rs:4650-4725`：`start_skill` 从当前姿态起，同样 `stand_test`/`return_home` | 同上；12-25 换回旧权重后仍 `TIMEOUT_STILL_DOWN` 证伪「S4c 破坏起身」（错误130） |
| `robot.busCommand` (`move` / `hold-home`) | `robotd/src/feetech_commissioning.rs:181-200, 1071-1093`：逐舵机位置斜坡 + 标定限位校验 | **要求 `state.commissioning == true`**（`robotd --commissioning` 启动）；板端当前 `mode="motion"`、`phase="control"`，不可用；切 commissioning 会失去策略运行，不能作为常规恢复路径 |
| `robot.rest` / `robot.shutdown` | `main.rs:4455-4510` `can_sit` 门 + 飞特不支持 `rebootMotors` | 已在错误129 实证缺口 |

**结论**：不刷 robotd、不换权重，就没有「已躺倒 → 确定性摆回 HOME」的常规运行期路径。正确闭合仍是训练侧——本板 65D/HD-1910 覆盖侧倒/仰躺起身的策略（后台大样本是第一步），或后续在 control.69 上增量 backport 官方 `LimpFall::Posing` 到「已躺倒且按物理门授权」的分支（属刷板改动，须单列）。

## 4. 外部资料对照（查资料结果）

- **官方 daemon 0.15.2 / control.69 `robotd/src/main.rs:4728`**：明确「standing policy is a good stand-up-er and a bad faller」，恢复由 `LimpFall` 状态机把机体搬回奖励生效域（静止、姿态已知），再交还 standing 策略；`safety.rs:76` `gain_limp=50`（正常 200）。
- **HoST（Huang et al., RSS 2025, arXiv:2502.08378）**：从零 PPO 学多姿态起身；多 critic 分四组（task/style/regu/post）独立估计 return、竖直拉力探索课程、动作 rescaler β 1→0.25、L2C2 平滑；无多 critic 消融四地形成功率 0%。→ 解释了「把 upright 权重简单加大只会打崩坐下的平衡」，并为后续框架升级给出顺序。
- **Poddar et al. (arXiv:2603.08619)**：捕获点/CoM/质心动量作为特权 critic 输入 + 奖励塑形，H1-2 10/10 真机恢复；去掉平衡结构后 stuck-low 从 0.067→1.0。→ 与本项目「先给足够样本量，再考虑结构化平衡奖励」一致。

## 5. 本轮已落地

- `md_auto_bringup.py`（11/11 自检，板端 sha `cf938f63…`，`/usr/local/lib/md-perception-ring/md_auto_bringup.py`）：
  - 新增 `seated_safe()` 守卫：未倒 + `tilt ≤ 35°` + 膝角 ≥ 0.60 rad + `torque=false` → 判 `ALREADY_SEATED_SAFE_NO_INIT`，**不发 `robot.init`**（避免把已卸力坐姿掀成侧倒，错误130 根因）。
  - 新增 `if __name__ == "__main__":` 守卫（错误131）：修复纯导入模块会误触发真机 `robot.init` 的隐患。
  - 板端 `IMPORT_NO_SIDE_EFFECT_OK` 实测；当前躺倒卸力态 `SEATED_SAFE=False`。
- 训练队列未改：2048×6000 大样本 StandUp 在跑（ETA ~3 h）；S4f 单变量开关待其结束后以环境变量形式加到 `microduck_sitstand_env_cfg.py`，避免污染在跑实验的可复现性。

## 6. 边界

- 本轮没有任何新策略刷入板端，`autonomous=false`、`ship_verdict=NOT_SHIPPABLE` 不变。
- S4f 为基于源码梯度分解的**推断**，未经训练验证，不得写成已闭合；侧倒/仰躺自扶正同样未闭合。
