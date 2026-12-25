# 第三方开源 HD-1910 策略可用性核对（回答「官方的不行，其他人的行吗」）

_2026-12-25 12:1x，纯离线一手核对，零板写入。口径：①源码/文件 sha 事实 ②作者报告（未独立复验）③真机事实（有实拍/日志）。_

## 结论（一句话）

**有「别人的」在同硬件上真机跑通过，但本板 61/14 槽已经在跑他们那套（sha 逐字节一致），正是当前抱怨来源；真正未试过、且专门针对 HD-1910 起身/坐站/翻滚训练的是 Ley-WL 的 823g 61/14 权重，作者报告仿真 20×128 全起身，但明确「尚未部署实机」。** 所以不是「官方不行、别人行」，而是「内置 61/14 老配方（无论谁发布）在本板都不够，且本板 65D/15D 自训样本量仍比别人少 20×」。

## 1. 最硬的一手：本板 61/14 槽 = kissqy/官方内置模型，sha 逐字节一致

本地 `kissqy/Microduck-kissqy` 源码树 `.upstream/control48-full/Microduck-kissqy-0791fcd4…/microduck-hd1910/firmware/policies/*/policy.onnx` 与板端 `/opt/robot/feetech-ft5-r5/` 对照：

| 策略 | kissqy ONNX sha16 | 板端目录 sha16 | 维度 |
|---|---|---|---|
| `walk` / velstand | `1cbf8730eadd75a5` | `1cbf8730eadd75a5` | 61/14 |
| `roulade`（前滚翻） | `59e15d7b04d0c40e` | `59e15d7b04d0c40e` | 61/14 |
| `sitstand`（加固前） | `1c94934c6421ec72` | `1c94934c6421ec72` | 61/14 |
| `stand`（= `stand_test` a481） | `a481d9f211f31d94` | `a481d9f211f31d94`（板端别名 a481） | 61/14 |
| `ground_pick` | `b14e3a8b56ddbb8d` | `b14e3a8b56ddbb8d` | 61/14 |
| `kick_left` | `ee0376c927044cde` | `ee0376c927044cde` | 61/14 |

⇒ 用户抱怨的「头顶地起身用力过大又往后翻」（`stand_test` a481）和「坐后倒」（`1c94934c`→`a6f102d9` 加固）**就是 kissqy/官方这套内置 61/14 策略**；「换 kissqy」= 换回原样。

## 2. kissqy 的行不行？——真机行过，但就是本板现状

- 真机事实（fanhao `docs/HD1910-20261012-kissqy整套上机.md:3,89-105`，sha16 `5376c3ed`）：把 kissqy R17 + 官方 0.15.1 装到 HD-1910 鸭子，补 I²C IMU 后 `robot.init` 站到官方 HOME，模型接管零速度原地保持 10 s，倾斜 6.6°→3.3°、关节离 HOME ≤6.2°；但网页摇杆因主板过热降频 408 MHz 未走起来。
- 真机事实（fanhao `docs/历史更新.md:47`，sha16 `219f2032`）：**2026-10-24 飞特 HD-1910 整机完成「前滚翻后起身」与「桌面行走」实拍**（`assets/demos/2026-10-24-roll-and-rise.mp4`、`2026-10-24-walking.mp4`），同段明确「自训策略上机」另列未验证 ⇒ 用的是内置 61/14 模型，与 §1 的 sha 链一致。
- 结论：硬件本身能被内置 61/14 模型驱动起身/行走；差别在标定、增益、供电散热与运行栈。本板已具备同一批模型，换它不解决用户提的两问题。

## 3. fanhao 的行不行？——没有自训 HD-1910 起身 RL

- 源码事实（`software/training/README.md`，sha16 `64c2adb0`）：只有 `Mjlab-Velocity-Flat/Rough-MicroDuck-HD1910` 两任务，`kp_fw=5`，明写「参数不是本项目自行辨识」「质量惯量仍沿用原版 Microduck 仿真值」「尚无本机实测通过的走路策略」。
- 动作广场（`docs/motion-plaza/data/motions.js`，sha16 `381f388c`）：`roulade`/`sitstand`/`walk` 为「出厂自带」（即 §1 内置）；`crouch` 来自 Ley-WL、`handstand`/`hop_stable` 是社区 61/14 且标注「易摔/还没全面验过」；`plan` 中「倒地起身 standup = 开源仓库有一版，作者仿真里每次都能自己站起来，真机还没试」。
- 结论：fanhao 的价值是**同硬件调试记录与适配血缘**，不是起身 RL 权重。

## 4. 真正值得试的第三方：Ley-WL/microduck-rl（HD-1910 823g 61/14）

本地 `.upstream/Ley-WL-microduck-rl-4a4a34a/` 有 13 个 ONNX，全部 `obs[1,61] → actions[1,14]`（ONNX 图一手读），按 `docs/hardware-profile.md` 统一用 HD1910 BAM + **P5** + 7.4–8.0V + 本地 replica STL，禁止 XL330/P200：

| 模型 | 训练量/配重 | 作者报告（未独立复验） | 实机 |
|---|---|---|---|
| `standup_hd1910_823g_20000/policy.onnx` | 4096 env × 20000 更新，823g，官方 Stand v1.5+Observer 限位，raw 无 EMA | 20 组 ×128 例（四初态×2 seed×16）均起身且结束站稳，末段颈部偏差 3.91°（`docs/standup-823g-20000-20261110.md`，sha16 `ee1bd954`；模型 README `e37f8be3`） | **尚未部署实机** |
| `sitstand_hd1910_823g_10000/policy.onnx` | 4096 env × 10000，823g | 有 README/results/baseline | 未标实机 |
| `roll_hd1910_823g_10000/policy.onnx` | 4096 env × 10000，823g | 有 README/results | 未标实机 |
| `roulade_hd1910_1000/policy.onnx` | 1000 更新 | 有 comparison/results | 未标实机 |
| `walk_observer_hd1910_823g_ft11000/policy.onnx` | 11000 更新 | 带 `walk.metadata.json`（`hardwareValidated: false`） | 未标实机 |

**适配边界（不能盲刷）**：① 61D/14D，与本板 65D/15D 主槽不同，只能走 61/14 槽（板端 roulade/velstand 均 `model_api=1 / obs_len=61 / action_len=14 / required_policy_settings={head_lowpass:1.0, legs_lowpass:1.0, action_scale:1.0}`，与 Ley-WL 的 HOME+raw action/scale=1/无 EMA 合同相容）；② 823g 配重 vs 本板 fanhao 清单 744g / 训练 820g，需实测质量差；③ P5 vs 本板训练 `kp_fw=8` / 现行 `policy.gain=5`，需按板端真实 reg50 核对；④ 作者明确「尚未部署实机」，其 128/128 是仿真现象不是实机事实。

## 5. 其余白名单仓（不作为起身权重来源）

`Kpower-servo/Microduck-RD05T`（RD05T 舵机，其 `mdp.py` 仅作为 `neck_torque_when_tilted` 奖励思路来源）、`jlckfb/easyduck`（泰山派）、`Animan-AI/DuckBuddy`（香橙派）、`AI-FanGe/Microduck-build-tutorial`（树莓派）、`Doomking/microduck-wuxianguanghe`、`LuwuDynamics/xgoduck_hardware`（Arduino，提供飞特 BAM M6 参数源）——均无 HD-1910 65D/15D 起身/坐站权重。

## 6. 下一步可执行路径（不抢当前 S4e GPU）

1. **短期（不重训）**：把 Ley-WL `standup_hd1910_823g_20000` 作为 61/14 候选做契约审查（输入维度、jointOrder/HOME、required_policy_settings、manifest 与 sha），备份+回滚点齐备后再按物理门在板上做受控单技能试跑；目标先解用户抱怨的「翻身/头顶地起身过冲」，不碰 `autonomous`。
2. **中期（本板 65D/15D 主线）**：按已查清的 S2b 配方（`4096 envs × ≥4000 iters`，`STAND_Z=0.115`，face_up 600→2500 引入，attempt-tax 3000 才开）把本板起身教师拉到与 Ley-WL/官方同量级，而不是继续 1024×2000 探索档堆 S4 变体。
