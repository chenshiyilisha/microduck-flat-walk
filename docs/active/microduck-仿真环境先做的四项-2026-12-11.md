# 仿真环境先做的四项（2026-12-11）

## 背景与边界

板离线（`outline-tap0` 劫持路由、SSH banner 全空）、无手机真机目视。用户问"有什么可以先在仿真环境里做的"，
选定四项全做 + 查资料。全部**零写板、零 intent、零 torque**，`ship_verdict=NOT_SHIPPABLE` 不变。

仿真环境（现成，零安装）：`microduck-software/.venv-mjlab` = py3.12 / mujoco 3.7 / onnx 1.23 / torch 2.9+CUDA / bam。
全量门禁 runner 的 `PY` 已指向该 venv，新工具自动被 `check_all_app_gates.py` 发现（发现机制=真实 `add_argument("--selftest")`）。

## 一手查证的两个关键发现（都会改判，不能自己推）

### 发现 1：训练侧 scene.xml 与板端 alpha 的 `ankle_right` rest 不同（正交四元数）

- 仿真 `robot_groundcontact.xml:317`：`ankle_right ... quat="0 -0.707107 **-**0.707107 0"`
- 板端 `kinematics/assets/alpha/robot_walk.xml:99`：`ankle_right ... quat="0 -0.707107 **+**0.707107 0"`
- y 分量符号相反，两者点积=0（正交），**不是 ±q 同旋转**。其余 14 body 的 pos/quat 逐项完全一致，
  body 顺序也一致（trunk_base + 14 hinge）。
- 含义：App 的 `SkeletonBind.BIND_QUAT` 来自板端 alpha，服务真机板端 FK（已由 `verify_skeleton_fk.py` 真帧证明 dquat≤1e-6）；
  **训练侧仿真的 skeleton 不得整体喂 App 当真值**，body14 对不上。App 以板端为准，不改。

#### 发现 1 后续深化（同日追加）：这是 frame gauge 等价，**不是可修的错**（工具 `verify_ankle_frame_equivalence.py`）

用户问"ankle_right 四元数差异能修掉吗"。查一手 + 真跑判据后结论是**不该修**：

- 一手补证：上游官方 `pollen-robotics/microduck/main/kinematics/assets/alpha/robot_walk.xml` 的
  `ankle_right quat="0 +0.70710678 +0.70710678 -0.0"` —— 与训练侧 `-0.707 -0.707` 是 **±q 同旋转**。
  真正的正交差异只在**本地 ft1910 fork** 的板端模型，是 fork 的表示约定差异，不是模型错误。
- 真跑判据（MuJoCo 编译两侧模型）：`q_delta = q_train^-1 ⊗ q_board = (0,0,0,1)` = 绕 **local Z** 180°；
  而 right_ankle 的 hinge axis 恰是 local Z。frame 差绕 hinge 轴本身 ⇒ 纯 gauge，关节旋转不受影响。
- 多关节角 (0/+0.3/-0.5/+1.0) 下 `right_foot` site 世界位姿 **Δpos=0.0267mm、Δangle=0.0000°**（物理等价）。
- 负对照证明"改 quat 去修"反而有害：把板端 quat 强改成训练侧数值（site 不动）⇒ foot 位姿翻 41.71mm；
  hinge axis 改 local X ⇒ 脚底姿态差 79.3°。**直接改常量会破坏已由真帧验证的板端 FK 链**。
- VERDICT=`FRAME_GAUGE_EQUIVALENT`（rc=0）、自检 4/4；已接全量门禁（30 项 ALL_PASS）。
- 边界：只证**两 MJCF 物理等价**，不证真机硬件零位；0x0B / 五项零位重校仍需人摆 fold 姿，BLOCKED 不变。
  原文"训练侧 skeleton 不得整体喂 App"仍成立（body quat 对不上），只是原因从"模型错"细化为"frame 约定不同"。

### 发现 2：官方 ONNX 必须在 XL330 `kp_fw=200` 下 rollout，HD1910 的 reg P=5 是另一套 law

- 官方一手：`microduck_constants.py` / 社区文档一致——官方 ONNX 训练于 XL330 + BAM M6，
  `motor_name=xl330, model=m6, kp_fw=200`（"microduck keeps 200, microban uses 125"），vin 6.5–8.2V、delay 3–6。
- kissqy 伺服审计原文："原始 P 数值跨控制器不可直接比大小，电压与 P/D 转换必须配套"。
  HD1910/STS3215 的 reg P=5 配 `STS3215Actuator` law，与 XL330 BAM 的 200 不是同一单位。
- 实测：同一 velstand.onnx，`kp200` 站立 30s 稳（z 0.1225→0.1158）；
  `kp5`（错误 law）6s 内 0.86s 即跌倒。**我先前"plant 口径=kp5"的决定在 rollout 这条线是错的**，已纠正。
- 边界：这只对齐官方 ONNX/XL330 口径；HD1910 实机 gait 仍 UNVERIFIED（板离线）。不外推到本机联合训练权重。

## 四项工具（均已接全量门禁，GATES_RC=0，29 项 ALL_PASS）

| 工具 | 主判定 | 自检 | 作用 |
|---|---|---|---|
| `verify_twin_sim_truth.py` | `TRAINING_BOARD_DIVERGENCE` | 4/4 | MuJoCo 真值验 bind/slot 顺序/5 姿态 delta 自洽；固化发现 1 |
| `verify_sim_50hz_baseline.py` | `BASELINE_OK` | 5/5 | 运动学自洽 50Hz 帧补真机录制缺口；IMU 判据真跑 CONSISTENT |
| `verify_clamp_necessity.py` | `CLAMP_NECESSITY_PROVEN` | 4/4 | ONNX 无界真跑 max 278→14/14 关节超行程→clamp 结构必需 |
| `verify_policy_rollout.py` | `ROLLOUT_STABLE` | 3/3 | 官方 ONNX@kp200 站立 30s+行走 15s 稳；kp5/反号 action 必跌 |

### 1. 数字孪生仿真真值比对
加载训练侧 `scene.xml`，MuJoCo 编译后取 `data.xquat`（body 世界四元数 wxyz），剥 trunk 自由关节世界旋转
= trunk frame 绝对 quat（= 板端 skeleton 语义）。三态判定分离"算法自洽"与"两模型 rest 是否同一套"：
- 顺序：仿真 hinge 序列 == `SkeletonBind.BODY_TO_SLOT`（全对）。
- bind：15 body 符号无关逐项比（`|dot|≥1-1e-4`），仅 body14 `ankle_right` 分歧 → `TRAINING_BOARD_DIVERGENCE`（rc=0，诚实记录）。
- delta：5 姿态下各侧用自己 bind 算 `cur·conj(bind)`，一致 body 上 |dot|=1.0 → App 算法正确（与常量分歧解耦）。
- 负对照：多 body 篡改 / slot 顺序篡改 → `MISMATCH` rc=1。

### 2. 50Hz 仿真 tick 级基线（补真机录制 BLOCKED 的判据缺口）
真机 `md_duck_rec_capture.py` 因板离线 BLOCKED → IMU 一致性/分辨率判据停在 `UNVERIFIED_RESOLUTION`。
运动学自洽构造帧：积分 body-frame ω 得 quat，gravity=trunk frame 反推（`safety.gravity` 权威路径），gyro=ω
⇒ `dg/dt=-ω×g` 由构造成立（一手 judge_block.py 口径）。喂真判据 `md_imu_gyro_consistency_judge.judge()`：
`IMU_POSE_CONSISTENT` + `capture_resolution PASS`（59 对，p50=1.9e-5°）。
- 灵敏度边界（重要）：正常走路 ω=0.5 下 `dt·ω×g≈0.6°`，陀螺反号仅 1.2° < 判据 5° 容差，**翻不红是正确的**（非漏检）；
  急转 ω=8 rad/s（kissqy chip 姿态跳变量级）篡改 gyro 才判 `UNPHYSICAL`（18.6%）。负对照据此设计。
- 证据：`.workbuddy/evidence/sim-50hz-baseline-20261211/`（frames ndjson + judge json）。

### 3. 安全网 clamp 结构必需性
一手：`alpha_walking.onnx` 4×Gemm+3×Elu 无 Tanh → 数学无界，真跑 obs=+100 → |action|max=278（-100→-270、1e6→2.8e6）；
`infer_policy.py:875` target=default+action*scale；scene 14 joint 全 limited；`safety.rs:377-398` 非有限拒绝+Range clamp+计数。
实测无 clamp 时 14/14 关节超行程，clamp 后全落行程内 → clamp 是结构必需，不是可选。
负对照：关 clamp / range 设无穷 → 证明失效必红；NaN 走拒绝语义（不 clamp 成边界）。
边界：这是结构数学证明，**不是真机 robotd clamp 物理验收**；真 `robotd --sim` 在环 BLOCKED（本机仅 aarch64 二进制，无 x86 构建）。

### 4. 策略 rollout 稳定性
非交互导入 `infer_policy.py`（仅 stub Windows 缺失的 termios/tty，BAM/MuJoCo/ONNX 全真跑）。
`new_cmd_obs=True` 才凑齐 61D obs（否则 51D，ONNX 报维度错）；`bam_ctrl.update()` 每物理步前调用。
- 站立 30s @kp200：z 0.1225→0.1158，min 0.1144，无跌倒。
- 行走 15s @kp200，vel_cmd.x=0.4：Δx=2.15m，z_min 0.1117，无跌倒。
- 负对照：kp5（错误 law）必跌 + 反号 action 必跌。
- 证据：`.workbuddy/evidence/policy-rollout-20261211/rollout.json`。

## 仍未闭环（仿真不能冒充真机）

- 真机目视/手感：鸭子是否随 `joints[15]`/`skeleton[]` 摆姿、yaw 顺滑度、出力发光、ToF 厘米三态 —— 板离线+无手机，UNVERIFIED。
- HD1910 实机 gait：本轮 rollout 只证官方 ONNX@XL330 kp200，**不证用户板 HD1910/本机联合训练权重**。
- 零位 0x0B 重校（需人摆 fold 姿）、ToF 带盖标定（黑盖使三点标定失效）—— 物理门仍关。
- `robotd --sim` 全链路在环（安全网真实生效）—— BLOCKED，仅 aarch64 二进制；WSL2 `MicroDuckUbuntu` 存在但本轮未走（成本高，且真机判据已由上述离线工具覆盖方法学缺口）。
- `ship_verdict=NOT_SHIPPABLE` 不变。
