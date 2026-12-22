# Mini Pupper 数字孪生与起身借鉴调研（2026-12-22）

## 0. 结论先行

**有值得借鉴的，而且压在我们当前两个未闭合缺口上：失败姿态起点课程、堵转/可达域判据。**
但这是四足 + MangDang **MD-300-150**（3-in-1 舵机、SPI、电位器 310°）的整套工程，**不是我们的 HD-1910，也不是官方 XL330**。按硬件差异铁律：**机制借鉴，数值/权重/策略一律不套**。

用户给的两个仓库实际是三仓一体（sim 仓 README:67-72 明指第三个仓）：

| 仓库 | sha（main） | 实际内容 | 对我们的价值 |
|---|---|---|---|
| `mangdangroboticsclub/mini_pupper` | `9a3611d9c7cf…51b` | **文档站**：261MB 全是 GIF（后空翻/爬楼梯/MuJoCo）+ MD-300-150 规格书 + Servo SDK 文档 | 舵机控制表/Live Values 字段设计（**target/actual 原生可读**） |
| `mangdangroboticsclub/mini_pupper_4_sim` | `d59861208724…1db` | **数字孪生底座**：mjlab 1.3.0 + MuJoCo Warp；实测质量/限位/噪声/质心；BAM 执行器模型（vendored Rhoban/bam + MD-300 m6 fits） | 实测→仿真的可测量管道；**proven reach 判据** |
| `mangdangroboticsclub/mini_pupper_4_rl` | `4bdf7cd3b131…168` | **walker + get-up 策略**：失败姿态起点课程、CAPS 平滑损失、target filter、热切换状态机、评测协议 | 起身线缺口对照（本次重点） |

本地副本：`E:/WorkBuddy/2026-10-23-08-26-15/.upstream/mini_pupper{,_4_sim}`。分析基于 API 一手 tree/blob + 本地 clone。

---

## 1. 硬件差异红线（先立，防止照搬）

| 项 | Mini Pupper v4 | 我们的板 | 官方 Pollen |
|---|---|---|---|
| 舵机 | **MD-300-150**（3 个 coreless 合一，1 MCU，SPI 12MHz） | **飞特 HD-1910**（C001，2S） | Dynamixel XL330 |
| 位置传感 | 电位器 12bit/310° | — | 磁编码器 |
| 固件默认增益 | kp 80 / kd 400 / kff 0.001 / max_pwm 0.99 / 12V | kp8 口径 | kp_fw=200 + BAM |
| 电压 | 3S 10.5–12.6V（推荐 11.1V） | 2S | — |
| 堵转转矩 | 0.5–0.7 N·m | — | — |
| 观测 | 45D（walker 450D=10帧） | **65D 正统布局** | 61D legacy |

→ `md300_id_{1,2,3}_m6.json`、`bam_t5ub06_id_2_m6.json` 是 MD-300 的拟合，**不可用于 HD-1910**；`--actuator md300` 这套 CLI 不能直接搬。我们继续走 `.upstream/bam-mg-rl` + 65D 口径。

---

## 2. 可借鉴机制（按与我们缺口的贴合度排序）

### 2.1 proven reach：真机日志反推可达域 + 堵转判据 ★最贴合

**一手**（`mini_pupper_4_rl/mp4_rl/skills/getup/data/sku2_proven_reach.json`，sha `4bdf7cd3…` 下该文件）：

```json
"about": "The robot's proven reach, from 28 run logs on the robot (809.5 s): per leg and abduction bin,
          how far the hip has gone towards the body's middle, and where a joint has stalled",
"percentile": 99.5, "min_samples": 20,
"abd_bins_deg": [-25,-15,-10,-6,-4,-3,-2,-1,0,1,2,3,4,5,6,8,10,12,15,20,30],
"stall_rule": { "above_ma": 1000.0, "under_deg_s": 15.0,
                "short_of_target_deg": 12.0, "at_least_s": 0.15 },
"stalls": { "FR_thigh": {"runs":18,"seconds":7.55,"position_deg":[-52.9,-51.2]}, ... }
```

`eval/reach.py` 的 `ReachMeter` 把仿真策略的 **commanded / measured** 两种位姿按同分箱取 99.5 分位，与 proven 对比，输出 `beyond` 列表（哪个腿、哪个 abduction bin、超多少度）。

**对我们的意义**：项目长期记忆里登记「sim2real 真缺口 = 堵塞/过驱动惩罚 0 命中，须板上线采 target/actual 配对」。这里就是现成的判据骨架：
- 结构可迁：**电流超阈值 + 速度低于阈值 + 离目标超阈值 + 持续时长** 四条件合取判堵转；
- 数值（1000mA / 15°/s / 12° / 0.15s）是 MD-300 的，**必须在本板 HD-1910 上重新标定**；
- 用真机日志的 99.5 分位作为「已证明可达」边界，比拍脑袋设 action bound 稳。

**落地判据**：先确认本板固件能否读 setpoint/actual（见 2.2），能读再谈；不能读则本条维持 UNVERIFIED。

### 2.2 舵机 Live Values：target/actual/error 原生暴露

**一手**（`mini_pupper/docs/software/servo_sdk/README.md`，`docs/actuator/MD-300-150/README.md`）：

Servo SDK 的 `driver_board_get_live(servo, live_id, ...)` 每舵机可读：

| live_id | 字段 | 单位 |
|---|---|---|
| 21 | `DB_LIVE_SETPOINT_POS_DEG` 目标位置 | deg |
| 22 | `DB_LIVE_PRESENT_POS_DEG` 实测位置 | deg |
| 23 | `DB_LIVE_ERROR_POS_DEG` 位置误差 | deg |
| 25 | `DB_LIVE_SETPOINT_CUR_MA` 控制器输出/电流目标 | mA |
| 26 | `DB_LIVE_PRESENT_CUR_MA` 实测电流 | mA |
| 27 | `DB_LIVE_ERROR_CUR_MA` 电流误差 | mA |

另 `driver_board_sync_write(pos[12], cur_mA[12])` 单帧写 12 舵机并缓存同帧反馈，`sync_idle()` 落 lip 时顺带读反馈。

**对我们的意义**：这正是「采 target/actual 配对」所需的字段集。我们要去查本板 HD-1910 daemon/runtime 是否暴露等价的 setpoint/actual/current（**查消费点，不望文生义**）；若有，2.1 的判据就能落地；若没有，这是明确的固件侧缺口，不是训练侧能补的。

### 2.3 失败姿态起点课程（我们 XgoDuck 调研登记的缺口）

**一手**（`getup/README.md`:111-125、`recipes/sku2/finetune.sh`）：

```
起点分布：crouched / partly fallen / on a side / nose down / on the back / random joints
          = 5 / 5 / 25 / 15 / 40 / 10 %；另 1/5 episode 从 mid-fall 起步
reverse curriculum（sku4q/start.sh）：先 crouched & partly rolled，iteration 1000 才到 back / random
从已训练 checkpoint resume：--init-std 0.03 不覆盖自带 std，采样时 clamp 到 0.06–0.3
```

项目记忆 12-22 登记「姿态决定论 FALSIFIED；缺口 = 失败姿态**反向起点课程**未做」。这两条正好对上：他们不只是随机撒起点，而是**按难度排序的起点课程 + 中段跌落插入**。机制可迁，比例/阶段数要按我们的 stand/roulade 重标。

### 2.4 CAPS 平滑损失 + target filter（治空中目标反转/抖动）

**一手**（`mp4_rl/common/algorithms.py`:8-10, 37-52, 168-182；`getup/README.md`:167-178）：

```
temporal = mean ||mu(o_t+1) - mu(o_t)||^2   （同一 env 连续步，不跨 reset），权重 2
spatial  = mean ||mu(o) - mu(o+ε)||^2       （ε~N(0,0.05^2)，归一化输入域），权重 40
target filter α=0.75（≈2.3Hz @50Hz），以「上一拍已应用目标」为状态
"a filter added to a finished policy breaks it" —— 必须从训练起就带着
```

**对我们的意义**：起身线多次返工，空中快速目标反转/抖动是候选机制之一。这条是可验证的单变量：`--caps-temporal/--caps-spatial` 是否降低 target 反转率。**注意**：按「先走通再取长补短」，不得在官方基线复现 PASS 前叠加。

### 2.5 部署侧参考实现 + fixture parity（与我们 ONNX parity 闸门同构）

**一手**（`docs/POLICY_CONTRACT.md`）：

- Pi 上跑 `policy.py`（numpy only），训练侧 `common/mdp.py` 用 torch 实现**同一套算术**，`tests/` 检查一致；
- `policy.npz` 内打包 `fixture_obs` / `fixture_act`：256 条 `N(0,0.5²)` 固定观测 + 网络输出，作为跨语言 parity 锚点；
- 量化、目标滤波、step limit、joint bounds **在仿真和真机是同一段逻辑**（decoder 顺序明确列出）。

→ 与我们的 `check_onnx_parity.py`（独立参考实现 + 负对照）同构。可借鉴的是**把 fixture 打包进策略文件**这一手：部署时无需外部测试集即可自检。

### 2.6 实测数字孪生管道（measured/ 目录）

**一手**（`mini_pupper_4_sim/docs/ROBOTS.md`:184-216、`robot/assets/README.md`）：

| 量 | 测法 |
|---|---|
| 质量/质心 | 厨房秤称整机 + 前后/左右脚 + 一端垫高 43mm；每个舵机模块/腿单独称；`apply_masses` 缩放惯量并反解 base 质心 |
| 关节限位 | 舵机掉电，手撸全行程，固件 200Hz 流电位器；取「两个相邻 2° 切片各 ≥50 样本」的鲁棒极值，**不留 margin** |
| hip envelope | 按 abduction 每 2° 一箱，记录机身挡住大腿的角度（track end 处标 open，否则 traced stop −3°） |
| IMU 安装 | 机头朝下测 sensor→body 旋转（`swap_xy`） |
| 噪声 | 实机日志的每通道带内半宽（`noise_measured.json`） |
| 防拼接 | 每个 limits 文件带 `contract_sha256_prefix`（标定文件 sha 前 12 位），`limits_contract_check` 校验；sha 不符直接拒绝加载 |

→ 与我们「行号绑文件 sha 前 16 禁跨树混引」铁律同构，而且落到了**运行时拒绝加载**。

### 2.7 其他可登记工程细节

- **版本 pin + 编译模型指纹**：`requirements/constraints.txt` 全 pin；`tests/test_models.py` 指纹化编译模型；策略记录模型文件 sha256；明示「mujoco-core 会覆盖 mujoco 3.7.0 破坏 import，换 pin 必须重评」（我们踩过 venv hidden / 依赖漂移的坑，同构）。
- **`patch_warp`**：mujoco-warp 3.7.0.1 在 heightfield 单 geom 触 >50 cell 时，每 geom pair 每 substep 打警告，拖慢数倍 + 塞满磁盘；打包 patch 只去警告不动接触。若我们上 GPU 场景会撞到。
- **无状态 API**：`robots.get("sku1")` 显式传机器人，包内不保存当前机器人；状态由调用方持有。
- **上层热切换状态机**（`getup/README.md`:50-72）：`still 1s → ramp stand → Walking`；`fall → GetUp`；`相位钟走完仍没起来 → retry`；`站起 → hand back`；`timeout/次数上限 → Limp`。与我们登记的 ArduPilot 交接（tail blend stand→q0 + 500ms cross-fade）同构，多一层 retry + limp 上限。

---

## 3. 不可照搬（红线）

1. **任何舵机数值**：kp 80/kd 400/310° 电位器/3S/0.5–0.7N·m 全是 MD-300-150 的，与 HD-1910、XL330 都不同。
2. **BAM m6 fit 文件**：`md300_id_*_m6.json` / `bam_t5ub06_*` 是 MD-300 台架拟合，禁止当 HD-1910 基线；官方 XL330 的 `roulade.onnx` 同样只作参考（已立规）。
3. **45D/12 舵机 obs 布局**：我们是 **65D / 15D action** 正统布局；legacy 61D 只作历史对照。
4. **整套版本 pin**：mjlab 1.3.0 / mujoco 3.7.0 / torch 2.14 是它的环境，不得引入污染 `.venv-mjlab`。
5. **它「换 SKU 用 finetune 1000iter」的策略**：那是四足跨 SKU 的同 plant 迁移，不是我们「改代码必从零重训」的适用场景，别混为一谈。

---

## 4. 落地建议（按「先走通再取长补短」排序）

1. **先查字段，不先改训练**：确认 HD-1910 daemon/runtime 是否暴露 setpoint / present / current / error 反馈（对应 2.2）。这是 2.1 判据能否落地的前置；查不到就登记为固件侧缺口，保持 UNVERIFIED。
2. **若字段可读**：按 2.1 的**结构**（不抄数值）在本板采 target/actual 配对，重新标定堵转四阈值，落一个 `proven_reach` 工具 + 负对照（人为构造超出可达域的 target 必须报 `beyond`）。
3. **起身线**：等官方/上游基线在 65D + HD-1910 上原样复现 PASS 后，才允许把 2.3 失败姿态课程作为**单变量 A/B**，判据用我们已有的 `roll_completion_rate / landing_stable_rate / combo_success_rate`（≥3 seed 同仪器）。
4. **2.4 CAPS / 2.5 fixture parity / 2.7 patch_warp**：登记为 backlog，不进当前训练改动。

---

## 5. 证据链

- 一手文档：`mini_pupper/docs/actuator/MD-300-150/README.md`、`docs/software/servo_sdk/README.md`
- 一手规格：`mini_pupper_4_sim/README.md`、`docs/ROBOTS.md`、`docs/INSTALL.md`、`src/mp4_sim/actuators/bam/README.md`、`src/mp4_sim/robot/assets/README.md`、`src/mp4_sim/actuators/params/md01/README.md`、`params/md300/README.md`
- 一手源码：`src/mp4_sim/envs/com_height.py`、`envs/contact.py`、`envs/noise.py`
- 一手策略仓：`mini_pupper_4_rl/mp4_rl/skills/getup/README.md`、`data/sku2_proven_reach.json`、`eval/reach.py`、`eval/score.py`、`recipes/sku2/finetune.sh`、`docs/POLICY_CONTRACT.md`、`mp4_rl/common/algorithms.py`
- 所有行号绑定上述 sha；跨树不混引。
