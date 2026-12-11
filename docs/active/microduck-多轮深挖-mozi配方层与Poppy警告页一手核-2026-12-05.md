# 多轮深挖：mozi_rl walk 配方层与 Poppy 警告页一手核（2026-12-05）

_性质：纯离线一手源码研究，未改板子/门禁/真证据/配置。所有结论以 GitHub raw 一手文件为据；README 转述与一手不符处已订正。_

## 1. 为什么深挖这一层

前一轮挖的是 mozi_rl 的**契约/发布层**（四重 fail-closed 绑定）。这一轮往下挖**训练配方层**，因为那里恰好踩过 MicroDuck 的已知坑：课程多写者稀释（`rel_standing_envs` 末级 0.25）、低速死区、`air_time` 阶跃窗口、训练/彩排延迟口径不一致。三轮分别：① walk 训练契约与课程/延迟/命令；② 配方组装/回放/诊断；③ Poppy 装配警告页一手核。

## 2. 一手订正（README 转述 ≠ 源码）

| 项 | 前几轮转述 | 一手源码实证 |
|---|---|---|
| 部署工具名 | `deploy_policy.py` | 仓库树里**不存在**；真实载体 `rl/core/policy_loader.py` + `policy_manifest.py` + `rl/tasks/supermimic/release.py` |
| BAM 参数 | JSON 含 kp_fw/vin_range/delay_min_lag | `1910_hd1910A_sts3215.json` 只有 15 个拟合参数；那四个是 `doctor.py` 查 `bam.mjlab.BamActuatorCfg` 的**库 API 签名** |
| Poppy `to_config()` | 在 motor.py | 在 `pypot/robot/robot.py` |
| Poppy warnings #5 | 含"重复 ID / 供电" | 一手只有 5 条，#5 只有线缆老化 + 剪 USB2AX 中线，无重复 ID/供电条目 |

## 3. 三个可直接映射到 MicroDuck 已知坑的发现

### 3.1 课程改配置用 try/finally 恢复——正是 MicroDuck 坑的反面
- `rl/tasks/walk/training/curriculum.py::install()` 包装 `manager.compute`：
  ```python
  previous.append((term, term.weight))
  term.weight *= strength
  try:
      return compute(dt)
  finally:
      for term, weight in previous:
          term.weight = weight
  ```
- `training/commands.py::SlowCommand._resample_command()`：
  ```python
  rotation = self.cfg.rel_rotation_envs
  if from_scratch:
      self.cfg.rel_rotation_envs = 0.1 + (rotation - 0.1) * gain
  try:
      super()._resample_command(env_ids)
  finally:
      self.cfg.rel_rotation_envs = rotation
  ```
- **对照**：MicroDuck 项目铁律记的是"standing_envs 课程项每步重写 `rel_standing_envs`（末级 0.25）⇒ 25% env 被命令站立、误差被稀释、差值符号反"。mozi_rl 的模式是"临时改 → 调用 → 恢复"，从不留下永久写入。
- 注意字段语义别混：mozi_rl `rel_standing_envs` 初值 0.1；`TrackingConfig.stand_frac=0.25` 是**奖励里的站姿比例**，不是环境比例。

### 3.2 低速死区不是"必须新任务"，而是主配方里的一个课程阶段
- A–E 阶段起点：`START = {A:0, B:11000, C:14000, D:17000, E:20000}`；E 阶段才加 `lateral_lift / lateral_close / lateral_drag / lateral_early` 四项。
- 专用配置：`SlowGaitConfig(sensor="feet_ground_contact", settle_s=0.6, debounce_s=0.05, metric_band=(0.02,0.12))`；`SlowCommandsConfig(fraction=0.3, speed=(0.02,0.25), low_p=0.6, low_mid=0.12)`。
- `air_time` 窗口是**速度相关**的：`StanceConfig.air=(0.125, 0.45, 0.7, 0.125, 0.3)`，即走路 `[0.125,0.45]`、跑(`>0.7`) `[0.125,0.3]`；MicroDuck 是固定 `0.125<t<0.3` 阶跃。
- **诚实边界**：mozi_rl 是 19-DoF 双足，MicroDuck 是 15 舵机仿生鸭，形态不同，**阈值不可直接搬**。借的是"低速用课程阶段 + 专用 reward 组 + 速度相关窗口"这个**结构**。

### 3.3 延迟用实测 trace + 指纹校验——对准 MicroDuck 的 delay 缺口
- `training/latency.py::MeasuredLatencyBuffer` 重放板上时序 trace：随机起点、随机舍入到 5ms 物理时钟（12.5ms 保留均值）、FIFO arrival、newest-command 语义（命令不能超车或替换更新的命令）。
- `training/recipe.py` 硬校验：`len(board_us)==2914` 且 `(min,max)==(9208,21734)`us，否则 `ValueError("Walk measured-latency trace differs from the calibrated data")`。
- **对照**：MicroDuck 记得"训练有 delay lag 3-6，彩排延迟路径实测与训练不是同一件事（lag 3/4/6 → 摔 1.86/1.32/0.82s）⇒ 延迟维只记缺口不作结论"。mozi_rl 的做法是训练与部署**共用同一份实测时序基础**——这是解法方向，但需要在 MicroDuck 自己板上采 trace，不能引用它的 9208/21734。

## 4. 回放与诊断契约（一手）

- `rl/tasks/walk/replay.py`：`DT=0.005`、`SUBSTEPS=4` → 20ms policy（50Hz）、`DELAY_TICKS=2`；`validate_metadata()` 逐字段比 `joint_names/action_scale/observation_names/command_names/default_joint_pos(atol=5e-4)` + shape `[1,63]/[1,18]`；`compare_rollouts` 两 case（stand vx=0 / forward vx=0.1），max action error `<1e-4`。
- `training/diagnostics.py::validate_contacts`：assert sole `condim==4`、terrain priority 不覆盖 sole；`slow_metrics` 记 `slow_ratio / slow_over / slow_frac / slow_cadence`。
- `gait.py swing_clearance_base` 注释：mjlab 自带 `foot_swing_height/foot_clearance` 按 index 配对是**错的**（配错脚），作者 2026-11-19 抬一只脚实测发现，改按名字重排 `_heights_in(env, sides)`。又一例"上游有≠对、实测才验出"。

## 5. Poppy warnings.md 一手（订正 + 对应）

一手仅 5 条：#1 舵盘按 marking 对齐，MX-28/MX-28AT 强装错了 "you will not be able to come back"；#2 螺纹胶过量 "disassembling can be very hard or impossible"；#3 三点对齐 3D 件；#4 每个零件唯一朝向、孔对齐≠装对；#5 `DxlError`/`timeout` 先换线缆（老化变硬）+ 剪 USB2AX 中线（+12V 未用）。
- #1/#2 对应 MicroDuck `fold 0x0B` 不可逆前的三安全网（判 offset 变化 / 回读 reg40 / 符号-幅值）。
- #5 对应"15 ID reg40 全超时先判接线/供电而非判舵机坏"。
- **订正**：一手文档没有"重复 ID / 供电"两条。

## 6. 可借候选清单（本轮未落工具）

1. **课程临时改 + try/finally 恢复**：最值得借，直接对准 `rel_standing_envs` 多写者坑。
2. **实测延迟 trace + 指纹校验**：训练/彩排共用同一时序基础，对准 delay lag 缺口（需在本板采自己的 trace）。
3. **回放 metadata 逐字段比契约 + 双 case 动作误差门**：对准 parity 闸门。
4. **低速课程阶段 + 专用 reward 组 + 速度相关窗口**：结构可借，阈值不可搬。
5. 与上一轮的**四重发布绑定**合起来，构成"策略契约审计器"的完整设计输入。

## 7. 诚实边界

纯离线研究；未改板、未改门禁、未写寄存器/配置/证据。所有跨项目映射都是**方法/判据层借鉴**，源码层借鉴为 0。`ship_verdict=NOT_SHIPPABLE` 不变——舵机接线/重校零位、ToF 摆靶、摆码解码、sound 听感、mouth 物理动作都不是软件研究能关的。
