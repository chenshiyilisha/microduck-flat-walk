# MicroDuck 散落结论固化：手柄键位 / 训练环境 / 训练栈契约（2026-12-17）

> 用途：把本日会话里**只口头讲过、未落盘**的三组结论固化为 AI 可直接查的一手索引，
> 省去后续重复抓页/重复推理。均为**离线只读核实**，零连板、零训练、零板写。
> 速查入口在 Skill `microduck-toolbox` 的 `## 手柄 / 训练环境 / 训练栈契约速查` 段；
> 本文是详版与一手路径。

## 0. 为什么单独固化

本日 10:xx–11:xx 几轮问答（手柄键位映射、双摇杆四模式、"升降"真相、训练是否含坡度/障碍、
pollen 官方栈核实）结论散落在对话里，记忆日志在 10:0x 与 11:1x 之间断了档，
且 `docs/active` 下**无专门文档**承接（PS5 那份是 plan-only 网关，不是键位表）。
按六层规范归入**知识库层**（`docs/active` + Skill 速查），不进台账/CLI/MCP——
这些是知识结论、非判据，塞进台账会污染 138 工具 / 4398 判据的门禁口径。

## 1. 手柄键位与双摇杆映射（一手：`pad_axes.rs` + padd journal）

### 1.1 按键映射（板上 padd 服务，12-12 启动日志实证）

配置源：`--config /etc/robot/feetech-ft5/robotd.toml`（按键绑定）+
`--input-settings .../pad-settings.json`（嘴/头限位）。

| 键 | 动作 | 键 | 动作 |
|---|---|---|---|
| Start×1 / ×2 | 站立 / 切策略 | A | ground_pick |
| Y / B | 头部模式 / 身体姿态 | X | roulade 翻滚 |
| LB / RB | 左踢 / 右踢 | DPad-Down | 坐 |
| 扳机 | 嘴 | DPad-Right | 重启舵机 |
| DPad-Up(3s) | 走路 / 滚轮 | DPad-Left(2s) | 蹲 / 转 |
| Select(release) | 卸力 | Select(2s) | 坐 + 关机 |

一手路径：`.workbuddy/evidence/padd-torque-src-20261214-2037.json`（journal）、
`docs/active/microduck-PS5遥控可行性-…2026-12-05.md`。

### 1.2 摇杆轴映射（`pad_axes.rs` 出厂默认，四模式，共 21 绑定）

**同一个摇杆在不同模式下功能不同**——这是理解手柄的关键。死区 0.1，gain/expo/max_speed 塑形齐全。

| 模式 | 左摇杆 上下 / 左右 | 右摇杆 上下 / 左右 |
|---|---|---|
| `drive`（走路默认） | 前后 vx / 横移 vy（反向） | 未绑定 / 转向 vyaw（反向） |
| `head`（头控） | 头俯仰（反向）/ 头偏航（反向） | 颈俯仰 / 头滚转 |
| `head_drive`（边走边看） | 前后 / 转向（此模式无横移） | 头俯仰 / 头偏航 |
| `body_pose`（姿态） | 身体高度 z / 侧倾 roll | 头俯仰 / 头偏航 |

- **走路速度**来自 `drive` 模式左摇杆上下（vx）；CLI 无 velocity 命令，脚本阶段 C 只能靠手柄给速度。
- **"反向"不是手感反**：手柄约定上/右为正，机器坐标系 vy 向左为正、vyaw 逆时针为正，两者对不上故取反；推右就右转、推左就左移。
- **模式切换键有两个来源说法**：`pad_axes.rs` 注释写 D-pad 四向切模式，padd 启动日志写 Y 进头控 / B 进姿态 / A 捡拾。现场按一次确认在哪个模式再推摇杆，别把任一版当真值。
- **autod 自主决策层不需要手柄键位**：它 `stand up with no pad`、自己不出速度，只通过 `robot.state.move.source == "padd"` 感知手柄接管并避让（该层正被 A6 `robot.state` 板上缺失卡着）。

一手路径：`.workbuddy/evidence/autod-build-20261216/ws-main/robotd-params/src/pad_axes.rs`
（153 行 `drive` / 176 行 `head_drive` / 192 行 `body_pose`）。

### 1.3 "升降"真相（纠正术语）

`body_pose` 模式左摇杆上下的 z 是**身体高度**，不是升降机构：

1. **厘米级**：`z_max=0.010`（+1cm）、`z_min=-0.025`（-2.5cm）；站着时向上余量小。
2. **不是机械动作**：z 是喂给 RL 策略的命令量，网络自己决定四腿屈伸实现，无"升降柱"。
3. **只属 `body_pose` 模式**：走路验收用 `drive`，那一档只有前后/横移/转向三个通道，**没有 z**。

## 2. 当前训练环境：纯平地策略，无坡度/障碍

### 2.1 正在跑的 sympilot s22

任务 ID `Mjlab-Velocity-Flat-MicroDuck`——名字里 **Flat** 即平地。一手 `params/env.yaml`：
`terrain_type: plane`（第 84 行）、`terrain_generator: null`（第 85 行）——无高度场/台阶/坡。

- 练的是**平地上的域随机化**，非地形：推挤扰动 ±0.3m/s（每 3–6 秒一次）、足底摩擦 0.7–1.3、
  编码器 bias、质心/惯量随机、IMU 失准 6°、观测噪声与延迟，加站立比例/头身姿态/质心范围分阶段课程。
- 速度指令 vx±0.4、vy±0.3、yaw±1.0；4096 环境、20 秒回合。
- **与轻推抗扰对得上**：仿真练过抗推，真机轻推能恢复；但遇坡/坎没有任何对应经验。

一手路径：`microduck-software/logs/rsl_rl/sympilot_base_s22_ab3s1215/2026-12-17_09-34-57_velocity/params/env.yaml`。

### 2.2 仓库里注册但本轮没跑的地形任务

`Mjlab-Velocity-Rough-MicroDuck` 等 Rough 变体已注册，地形配置 `MICRODUCK_ROUGH_TERRAINS_CFG` 很温和：
平台 25% / 金字塔台阶 25%（≤1.5cm）/ 随机方格 30%（≤1cm）/ 缓坡 20%（约 1.7°–5.7°）——
因为小鸭子脚只能抬 1–2cm，台阶刻意压到 1.5cm。另有 `RollerSlope` 专用坡道任务。
历史上 2026-08-21 跑 Rough+backlash 崩过一次，根因已在 `mdp.py` 修复。**本轮 sym pilot 用 Flat，这些都没启用。**

一手路径：`microduck-software/.venv-mjlab/Lib/site-packages/mjlab_microduck/tasks/microduck_velocity_env_cfg.py`。

### 2.3 其他项目教训（引以为戒）

Ardupilot-Neural-Mixer 的 Freenove 机器狗 `walk_v23` 明确平地训练，实机斜坡 **7° 能上下、10° 卡半坡**，
原文直白："it never saw a slope in training"。其 `train_velocity.py` 有推挤/摩擦/IMU 噪声域随机化，
但同样无地形生成器。mjlab 框架本身（Go1/Go2 等）支持完整高度场，MicroDuck 项目也移植了，只是本次没用。

### 2.4 对上线判断的意义

当前模型是**平地策略，验收环境就该限平地**。真机若在有坡度/台阶地面测走路，摔倒不算模型 bug，是训练范围外——
要么限定平地验收，要么另跑 Rough 任务（且只覆盖 ~5.7°、1.5cm 坎）。

## 3. pollen 官方训练栈契约（本轮核实增量）

### 3.1 本地克隆身份 = 官方上游（坐实路线 A 注入源）

| 项 | 值 |
|---|---|
| `official-microduck_rl-20261216` remote | `git@github.com:pollen-robotics/microduck_rl.git` |
| HEAD | `5cb94ac`（2026-12-08，merge PR #103 export-mouth-owner） |
| 上游最新提交日期 | 2026-12-08（同批） |
| dirty | 0（clean） |

⇒ 路线 A 用的注入源就是 pollen 官方仓库、版本跟上游一致、未改脏。

### 3.2 任务清单（一手：README `## Tasks`，16 项）

`uv run list-envs` 查**实时注册**（比静态 grep 准，印证"动态注册、grep 搜不到字面量"）。

- 主任务：`Velocity` / `VelStand`（走+跌倒恢复）/ `StandUp` / `SitStand` / `GroundPick` / `BallKick` / `Roulade`——多数带 Flat/Rough 两变体
- Roller 系列：`Velocity-Rollers` / `Swizzle` / `RollerCrouch` / `RollerSlope`（坡）/ `RollerStandUp` / `Spin`
- **每个主任务有 Backlash 孪生**：任务名插 `-Backlash`，±1° 齿轮间隙串联到 14 轴（如 `Mjlab-Velocity-Flat-Backlash-MicroDuck`）

### 3.3 真增量（之前未记）

1. **mouth 舵机 ownership 契约（12-08 #103）**：ONNX 新增 metadata `mouth`，默认 `"robot"`（daemon 自己驱动嘴 65→15），
   `"policy"` 需策略显式声明且通过校验；61→14 网络不许声明 policy 拥有嘴。本地 HEAD 已含此契约。
2. **`list-envs` 查注册**：替代静态 grep 验证任务是否注册（路线 A 验 10 任务时应优先用它）。
3. **训练入口用 `uv`**：`uv run train <TASK> --env.scene.num-envs 4096`（4096 env 约 1–2h 出可用步态），无卡走 `--hf-jobs`。

### 3.4 已消化、不重复记录

61 维 obs 契约（48 本体感觉 + twist3/head_pose4/body_pose6）、14 轴布局、BAM M6 执行器、±1° backlash、
`[1,61]→[1,14]` 导出契约、`publish` 的 NaN/常量输出拒绝与 manifest schema 2——已在 G4 和排期方案记录，本轮是再次佐证。

## 4. 六层固化落点（本次）

| 层 | 落点 | 说明 |
|---|---|---|
| 知识库 | 本文 + Skill 速查段 | 详版 + AI 读到的紧凑结论 |
| Skill | `microduck-toolbox` SKILL.md `## 手柄/训练环境/训练栈契约速查` + description 触发词 | 省 token，读 Skill 即答 |
| 台账/CLI/MCP | **不动** | 知识结论非判据，不动 138/4398 门禁口径 |
| 脚本 | 无新增 | 无需新判据脚本 |
| 记忆 | `.workbuddy/memory/2026-12-17.md` 追加一条 | 补 10:0x–11:1x 断档 |

## 5. 诚实边界

- 全部是**离线只读核实**：抓页 + 本地文件核对，零连板、零训练、零注入、零刷机、零 venv 改动。
- 键位映射是出厂默认；**板上没有任何手柄配对**（`pad none paired`），映射当前一条都触发不了，走路阶段 C 仍 BLOCKED。
- 键位语义两版固件不一致（教程 OpenMD vs 本地 padd），以实机为准。
- `ship_verdict=NOT_SHIPPABLE` 不变。
