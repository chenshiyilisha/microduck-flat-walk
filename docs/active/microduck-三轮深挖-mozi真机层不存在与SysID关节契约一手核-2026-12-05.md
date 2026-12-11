# 三轮深挖：mozi_rl 真机层不存在 + SysID / 关节契约一手核（2026-12-05）

_性质：纯离线一手源码研究。所有结论以 GitHub raw 一手文件与完整 git tree 为据，README 转述与一手不符处已订正。未改板子/门禁/真证据/配置。源码层借鉴恒 0，只借方法与判据。_

## 1. 为什么挖这一层

前几轮挖了 mozi_rl 的**契约/发布层**与**训练配方层**，还有一个离 MicroDuck 当前最痛的"零位/ID/增益落硬件"最近、却一直没碰的层：**真机部署/标定层**。本轮三轮：① 全树定位真机层是否真实存在 + 抓系统辨识/舵机建模源码；② 抓关节映射 SSOT、限位/动作边界、验证判据；③ 与 MicroDuck 交叉验证、产出可借清单。

## 2. 一手订正（本轮最重要）：mozi_rl 没有真机部署层

拉全量 git tree（246 个 blob，`sha=493ccd1`）逐路径筛 `real/deploy/calib/servo/motor/dxl/estop/firmware/...`：
- **不存在** `deploy/`、硬件接口、舵机 ID 写入、零位标定、daemon、estop 任何文件。它和 MicroDuck 的 robotd/configd 固件栈不是一类东西。
- 名字沾 "real/robot" 的全是 **sim 侧**：`rl/tasks/{walk,supermimic}/robot.py`（MJCF 关节契约）、`standup/realism.py`（仿真里注入真机不完美）、`supermimic/eval_sim2real.py`（ stress 门禁，纯仿真）。
- **订正前几轮转述**：README 里的"真机部署/真机验证"在这套源码里**没有落地实现**；`tools/sysid_capture.py` 的自述也是 "Offline real-capture Sim2Real SysID"——拿真机**录制数据**在仿真里做残差辨识，不是真机部署。
- 结论：mozi_rl 的可借价值在**辨识方法 + 关节契约 + 发布门禁**，不在"真机控制栈"。这与 MicroDuck "上游有≠板上有、以字节级通道为唯一依据"完全同构——这次连 README 都夸大了。

## 3. 可借发现（按与 MicroDuck 痛点相关度排序）

### 3.1 SysID 残差辨识 —— 对准 plant_id 缺的另一半（最相关）
`tools/sysid_capture.py`：
- 从板上 `capture_*.jsonl` 重建**无损 50Hz** 轨迹，用 SuperMimic 堆叠 proprio 历史反推：`obs_dim = H*63 + 440`，`H=rem//63`，按 `playback_step` 回填 `G/W/Q/V/LA` 并对连续性硬校验（`<10` 帧直接拒）。
- **双算法互算**（正合项目铁律第 2 条）：速度通道真值取中心差分 `(Q[2:]-Q[:-2])/(2·dt)`，同时算"记录的 obs 速度通道"和"20ms 编码器有限差分"两条的 `corrcoef` + `rmse`——不靠单一读数自证。
- 开环重放录制的电机命令过 MuJoCo+BAM，扫 8 组候选（delay 16/24/36ms、vin 7.4/8.0、Kp 10/12.4、solref、CoM ±10mm、friction 1.25×），`score = leg_e+arm_e+0.5·grav_e` 选最优；再出**逐关节系统偏差** `bias/rmse`，点名 hip_roll/ankle 装配间隙与 IMU 倾斜。
- **对照**：MicroDuck `microduck-software/tools/plant_id.py` 做的是 plant **身份指纹**（kp_fw/model/json_path sha、`kp_fw_matches_spec`，防 kp_fw=32 与 5 读数被静默合并），是"防误标"；SysID 是"用真机数据反校 plant 参数"，是"定参数"。**两者互补，MicroDuck 缺的是后者**。阈值（24ms/7.7V/Kp12.4/±10mm）是 mozi 19-DoF 真机值，不可搬；借的是"中心差分互算 + 开环残差扫 + 逐关节偏差"结构。

### 3.2 同系列舵机：hd1910 + STS3215 控制律，且明确与 zero-HOME 解耦
`rl/core/sts3215.py`（一手注释）：
- `KP_FW = 5.0`、`VIN_NOMINAL=7.7`、`VIN_RANGE=(7.4,8.0)`、`VIN_MIN=7.0`、`SAG=(0.12,(0.05,0.2))` V/Nm、`MAX_PWM=0.97`。
- 参数来源 `1910_hd1910A`（2026-11-12 training_log §72）：用户提供的 "hd1910" 拟合**原样加载 STS3215 控制律**（`error_gain_ratio=1.0`、`max_velocity=100` 等于关闭 goal slew）；开环重放每关节 ~5ms / 0.03 gain 匹配真机（对比 1910_m6 是 12-15ms / 0.11）；Kp5/7.7V 静态刚度 1.22 Nm/rad。
- **"This profile is independent of the historical zero-HOME walk HD1910 control law."** —— 与 MicroDuck 记忆"HD-1910 样机零位不可继承、0x0B 重校零位、站姿≠零点"是同类隔离：把**执行器标定配方**和**旧零位/控制律**切开。
- 对照 MicroDuck `plant_id.py`：HD1910 m5 `kp_fw=32`、另有 kp_fw=5/8 的 official_m6_stslaw 共用 json 靠 kp_fw 区分。mozi 的 `KP_FW=5` 落点是它自己的 19-DoF 参数，**不是** MicroDuck 该改成的目标；借的是"kp_fw/VIN/sag/max_velocity 必须与 json 同源声明、且与旧零位解耦"这一纪律。

### 3.3 关节契约表 SSOT —— 就是上一轮说的"配置表"真实载体
`rl/tasks/walk/robot.py` 一张 `_JOINTS` 表同时声明：每关节 right/left **HOME 角**、**软限位**（机械止挡内收 `HARD_MARGIN_DEG=5`）、**标称 Kp**，`for side in (right,left)` 派生左右（roll 取反）。再由它派生 `HOME/BOUNDS/target_bounds()/onnx_metadata()`（joint_names、default_joint_pos、action_scale、observation_names、command_names 全写进 ONNX metadata）。
- `rl/tasks/walk/training/joint_limits.py`：`SOFT_DEG` 直接取 robot 表，`HARD_DEG=软±margin`，导入即跑 `check()`：软限位严格在硬件止挡内 + 左侧 roll 镜像 = 右侧取反，违者 `ValueError`。
- **对照**：MicroDuck 当前痛点是"板上 zero_raw 是 kissqy 样机值、14/15 关节偏差>5°、reg55=1 掉电不保存、重烧/重装不修零位"。mozi 这张表是**声明式 SSOT + 导入自检**的现成范本；借的是"一张表声明 HOME/软限位/符号/Kp + 加载时自检 + 派生到 ONNX metadata"，正好补 MicroDuck "零位只写舵机、无上位机权威表"的缺口。阈值（软限位内收 5°、margin 30/14°）不可搬。

### 3.4 真机跑飞事故：action-history 观测未钳制 → 正反馈爆炸
`rl/tasks/walk/training/action_bound.py` 一手注释（2026-11-11 K11 capture 066f1c10）：真机一次肩关节目标越限，策略**观测自己的 RAW 上一步动作**，输出每步涨 ~10% 直到 `1e10`，把所有关节（含腿）拖到限位。修法：在 `ActionManager.process_action` **入口**钳制，让 `actions` 观测、action-rate 奖励、被执行的目标三者都看到**同一个 bounded action**（mjlab 自带 clip 只钳执行目标、不钳观测的 raw action，故不够）；`bound_excess` 从 raw 算，配负 reward 把越界均值拉回。
- **对照**：MicroDuck obs 布局含 `actions`（previous action），同样有 action-history 自观测。这是"如果观测未钳制会成为正反馈通道"的硬教训——值得在部署侧检查 raw vs bounded 是否同源。阈值（margin 30°、servo ±175°）是 mozi 值，不可搬。
- **【2026-12-05 17:23 订正】**：上句曾误写 `obs[48:51]=[0.4,0,0]`——一手 `duck-control/src/obs.rs:14-20` 证明 previous action 实际在 **obs[34:48]**（14 维），`obs[48:51]` 是 command 的 vx/vy/vyaw。且经 `md_action_obs_safety_audit.py` 一手核：MicroDuck 观测的 previous action 与 infer 原始输出同源（contract `raw_policy_output`），scale/lowpass 不回写观测，非 mozi 式「观测 raw/执行 clamp 分叉」结构；兜底靠 safety 每 tick 行程 clamp+NaN 拒写。详见 `microduck-动作观测闭环与安全门一手核-raw反馈同源与deadman订正-2026-12-05.md`。

### 3.5 接触抖动不算迈步 + 真机不完美显式建模
- `rl/core/validation.py`：`valid = landed & (air_time≥0.06) & (air_peak≥0.005)` 才算一个 step；`slips` 只在 `contact & previous_contact` 的稳态支撑相算，排除落地冲击。与 MicroDuck "判静止看 aacc+landings+滞空分布、不用 |vx|<0.01"同构，且更严格。
- `rl/tasks/standup/realism.py`：踝关节柔顺 `GAP.max_deg=6.0, stop_rad=0.2`、背隙 `BACKLASH.deg=(0,1.0)`（按 load 缩放 0.6°）、实测延迟 buffer（`applied=max(applied,newest)` 保证命令不回退、不重放旧命令）。与 MicroDuck 记忆"训练 lag 3/4/6 与彩排不是同一件事、newest-command 语义"一致——再次印证"训练/部署共用同一实测时序"是解法方向。

## 4. 可借候选清单（本轮仍未落工具）

1. **SysID 开环残差辨识**：中心差分互算 + 8 组参数扫 + 逐关节 bias/rmse——补 `plant_id.py` 从"防误标"到"定参数"的缺口（需本板录制数据，阈值不可搬）。
2. **关节契约表 SSOT + 导入自检**：一张表声明 HOME/软限位/符号/Kp，派生 ONNX metadata——对准零位"只写舵机无权威表"。
3. **bounded action 同源观测**：部署侧核 raw vs bounded 自观测，防正反馈爆炸（MicroDuck obs 含 actions 通道）。
4. **接触有效性双门**（air_time≥0.06 且 air_peak≥0.005）+ 稳态 slip——对准步态判据口径。
5. 与前三轮合起来，"策略契约审计器"设计输入已齐（四重发布绑定 + 课程 try/finally + 实测延迟 + 回放 metadata 比对 + 本轮关节契约/符号自检 + SysID 残差）。

## 5. 诚实边界

- 纯离线；未改板、未改门禁/真证据/配置，未写寄存器。
- 全部是方法/判据层借鉴，源码层借鉴为 0；所有 mozi 数值（19-DoF 双足、24ms/7.7V/Kp12.4、±10mm、margin 30°、air_time 0.06/air_peak 0.005）均**不可直接搬**到 MicroDuck 15 舵机鸭，**尤其当前整机舵机未接**。
- mozi_rl 无真机控制栈（本轮一手证实），其"真机验证"自述均指离线录制数据的仿真残差辨识，不是板上闭环。
- `ship_verdict=NOT_SHIPPABLE` 不变——舵机接线/重校零位、ToF 摆靶、摆码解码、sound 听感、mouth 物理动作都不是软件研究能关的。
- 本轮一手源码已下载到 `.workbuddy/evidence/rpc-capability-20261204/_mozi_src/`（临时核查副本），完整 git tree 在 `_mozi_tree.json`。
