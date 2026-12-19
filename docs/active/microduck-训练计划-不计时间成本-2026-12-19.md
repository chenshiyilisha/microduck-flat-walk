# MicroDuck 训练计划（不计时间成本版，2026-12-19）

> 用户诉求：「借鉴了很多新资料，调试了很多新数据，不考虑时间成本，列一个训练计划，接下来要做哪些训练」。
> 方法：先读一手状态（backlog 12-04→12-18、训练侧 SSOT、当日 git 提交、GPU 实况、试点日志），再据此排计划。
> 铁律不变：**已证伪方向不重训、仿真通过≠真机可用、gain 判决须同仪器≥3seed、物理门/写板/上力须独立拍板、`ship_verdict=NOT_SHIPPABLE`**。

---

## 0. 一句话结论

**现在有 4 类 GPU 训练线：① 对称性 A/B 试点（在跑，今天刚修正 blocker）；② VelStand kp8 自训；③ HD1910 遥操作 kp8 自训（②③ 是 12-19 补查确认的"能训但没训"）；④ 扩展能力线：翻滚 roulade / 踢球 ball_kick / 旋转 spin / 轮滑 swizzle / 台架 testbench——用户 12-19 拍板纳入训练计划，一手确认通用 `train` CLI 入口 + 注册任务名 + 可复用评测脚本 + 官方/社区对标齐全（详见 P5）。** 其余"能训的动作"要么已被一手数据证伪（yaw 比例 / 起身 reward / 旧 65D 对称表 / 轮滑自训重训），要么必须等物理门开了才有意义（真机跟踪 PATH_3、执行器层增益），要么已训满只欠评测（地面拾取 / 行走候选）。** 不计时间成本的正确用法是：把对称试点跑满到可判决、补两个"只欠评测"的动作、把"能训没训"的 VelStand/遥操作与用户拍板的扩展能力线独立排期、把真杠杆（执行器层）的物理验证排上日程——而不是把已证伪的训练重跑一遍。扩展能力线是用户主动纳入、非"为凑数"，但每条仍须过 plant 口径核对 + 同仪器 ≥3 seed 判决，仿真过≠真机可用。另有 P6 用户拍板纳入的三条动作线：舞蹈 Dance10（Ley-WL HD1910 同线四版 + 本地 duckemw 节拍工具链）、冲刺 Running（playground/duckemw 61D+BAM 本线、iter-12,195 配方、simulation-only）、跳跃 LongJump（playground 平地立定跳；PlatformJump 需跳台硬件门）。2026-12-19 深挖 `joanfox/microduck-happy-hop` 后新增 P6d 原地垂直小跳（Happy Hop 类：61D/14D 契约一致、有真机声称+社区源码，但其 ONNX 是 XL330/BAM 且 manifest 与 README 硬件状态矛盾，只能作参考/移植训练而非本板权重）。四条本鸭 run=0、能训没训，仿真先行 + ≥3seed 判决；高跷/烟囱/爬梯仍卡硬件未纳入。（订正：上一版把 sprint/running 误归"需硬件/旧线判决"，本地一手证明 running 是 HD1910 本线、与 archive 旧 XL330 sprint 是两条世界线，详见 P6 与 §5。）**全仓穷举（§4.5，本地约 25 仓）确认：HD1910 kp8 本线能训的已全部在 P0–P6；其他仓的舞蹈/空翻/倒立/带球/凝视等集中在 XL330 CPU 库与硬件附件线，跨 plant 或卡硬件门，不新增训练线。**

---

## 1. 起点现状（一手，2026-12-19）

| 项 | 实况 |
|---|---|
| GPU / 在跑 | RTX 4070 Laptop 8GB；在跑 `sym_ctl_s42_1219`（control 臂 seed42，1024×2000），属今天新起的对称试点 |
| 今天的对称试点 | `sym-pilot-20261219`：A/B（augmented/control）× seed 42/11/22，1024 env×2000 iter；aug_s42/s11/s22 已跑完（eval 有 `error_vel_xy_le_0.25` FAIL、无起身失败/无摔，属 gait 门未全过），ctl_s42 收尾中 |
| 为什么重起 | 12-18 提交 `26215ab`：旧 sym 表是 63D joy env（含 gait_clock），velocity 真 61D 无 clock → 旧试点 ab3s1215 是假绿；新 `sym_table_61.py`（61D 表+对合+左右腿交换+物理 FK 200 姿态 0mm）解除 blocker |
| 已证伪（近两天） | ① yaw：`rel_heading 0.30→0.12` 三臂对比 vx≈0.146/yaw≈0.585 都红（G2+G4），降比例挽不回 vx；② 起身：`model_3999` 分解 started64.1%×rose100%×stayed96.9%=60.9%，是 reset 混合口径现象非策略不足，坐姿起点 100% 站起；③ 旧 65D 对称表假绿 |
| 更早证伪（12-12） | kp8 plant 上收紧 std（gain 0.49→0.25 崩塌）、命令窗口 3–8→0.1–0.5s（0.49→0.18 崩塌）、换 L1/命令分布无效；瓶颈在执行器 BAM slew limit（gait 1.89Hz 幅度增益 0.439 硬上限） |
| 物理门 | **0x0B 零位重校：已订正——12-02 applied + 12-16 `calib-pose-verify-20261216/recheck-2` 一手确认本机零位早已按 fold 校好、无需再跑、不要写 EEPROM；12-17 晚又做过一次**（据 `microduck-三项物理现场执行状态卡-板不可达-2026-12-15.md` 顶部订正）。仍需现场人做：HOME、上力、走路非 limp 录帧、BA-X-4 真机跟踪、低压听感、ToF 带盖标定；板今日可达性受深信服/VPN 劫持影响。⚠️ 本表下 §2 P3 前置"0x0B 重校"与 §P2 个别旧句同属历史快照，以本条为准 |
| 判决门槛（既有口径） | nRMSE≤0.40、gain Δ≥0.15 且 > 噪声底 0.05（同仪器）、≥3 seed、gain 不得超关节执行器上界 0.439+0.05 |

---

## 2. 训练计划（按优先级，含前置与诚实边界）

### P0 — 对称性 A/B 试点跑到可判决（唯一现在就该继续的 GPU 线）
- **做什么**：把 `sym-pilot-20261219` 六腿（aug/control × seed 42/11/22）跑满；补齐 aug_s42 无最终 ckpt 的问题（batch.log 首腿 trap）；ctl 臂剩余腿跑完后逐腿评测。
- **判据**：每条腿评 gains/nRMSE（同仪器 eval_tracking）；六腿齐后跑 `md_pilot_verdict_chain_judge --audit`：gain Δ(B−A)≥0.15 且 >0.05、seed 间 gain 标准差 B<A、nRMSE≤0.40。
- **产出**：拿到"对称增强在本 plant 是否有效/是否降 seed 方差"的第一个合法判决（此前从未成立）。
- **边界**：当前 aug 三臂 `error_vel_xy_le_0.25` FAIL → 若最终仍 FAIL，判决链会按契约拒绝，不得读成"对称有效"；sym 臂若走 resume 则 non-bit-exact，须披露。

### P1 — 两个"只欠评测"的动作补同 plant 评测（不是重训）
- **地面拾取 kp8**：`model_3999` 已训满但从未同 plant 评测（11-07 计划 P1 遗留）。评测工具已存在（**`tools/hd1910/eval_ground_pick.py`**，非 tools 根目录），跑 `.venv-mjlab/Scripts/python.exe tools/hd1910/eval_ground_pick.py --checkpoint <groundpick run>/model_3999.pt --envs 64 --seeds 3 --json out/groundpick_eval.json`；另可用 `--phase-cap 0.7` 测真机取物相位截断点。达标即关闭，欠训才续训。
- **行走 kp8 部署 candidate**：现行 `p8head_030_4096x3000` / 65D 迁移后的 best ckpt 用同仪器 `eval_tracking.py` 固定口径复评，锁定部署候选；不宣布替代现行策略，除非多 seed 胜出。
- **边界**：评测是判定动作，不是训练；评测数字只在同 plant/同仪器内可比。

### P2 — 起身：不是「走官方 ONNX」新训练，是 a481d9f2 现场重测（2026-12-19 订正）
> 用户质疑「起身走官方 ONNX 可行吗，它不是用的 XL330 吗」触发订正。原表述把「92% XL330 仿真数」「a481d9f2 独立 teacher 的执行器口径」「本板起身能力」混在了一起，此处拆清。

- **先拆三件事（别混）**：
  1. **92% = XL330**：官方 `velstand` 策略内建倒地恢复在 **XL330 + rough+backlash 仿真** 的数字（TurinTech PR#54 back recover 78%→92%）。这是**来源 plant 仿真数**，本板 hd1910 无自采，**不得冒充本板起身率**（12-18 三份文档 A1 口径已锁）。用户这点质疑成立。
  2. **a481d9f2 不是 XL330**：这个独立 stand teacher 的一手 `training-request.json` 明写 motor=`HD1910 / BAM M6 · 官方骨架 820g`、`task_adapter=hd1910-official0151`、执行器模型 `hd1910_m6.json`、`kp_fw=5.0`、`training_firmware_p=5.0`——是 **HD1910 sim plant** 训的，非 XL330。所以「起身 ONNX 用 XL330」若指它，不成立。
  3. **本板起身 = hd1910、无自采成功率**：见下条。
- **真实状态（不是待办训练，是已失败待重测）**：a481d9f2 已在 **12-17 装到本板 stand 槽**（`firmware/policies/stand/policy.onnx` + `stand_test` skill），12-18 三次实测（侧躺5s/侧躺9s/仰躺）全部收敛到 `gz≈−0.55`（约 56°）卡住、撑不到直立 −1；时长/起点都不是瓶颈。根因追到头颈零位错乱，12-17 晚 0x0B 重校已把头颈基准弄干净，但**起身至今未重测**。所以 P2 的正确动作是**现场扶机重测**（物理门），不是 GPU 训练、也不是「刚找到待验证」。
- **两个不能忽视的边界**：① a481d9f2 训练 plant 是 **P=5 档**（`training_firmware_p=5`/`kp_fw=5`），本鸭走 kp8 档，档位不匹配需重测确认而非假设可迁移；② `teacher_only=true`，只能倒地起身用，**不能当 stand 槽零速保持**。
- **为什么不重训**：起身 60.9% 是 reset 混合口径现象，坐姿起点 100% 站起——无改 reward 重训依据（12-18 一手证伪）。
- **边界**：92% 是 XL330 仿真来源数；a481d9f2 是 HD1910 适配的硬件线证据，二者都不是本鸭已站起的结论。`ship_verdict=NOT_SHIPPABLE` 不变。

### P3 — 真杠杆：执行器层增益验证（需写板/换件拍板，不是纯 GPU）
- **做什么**：既然 reward 侧到天花板，能实质抬 gain 的只有执行器。复现一手结论：固件 P 5→8 台架 gain 0.435→0.623（+43%，但电流+27%/jerk+15%）；P12/P16 整机数不跟随。低层重训 `resampling=[0.1,0.5]` 计划已冻结，重开条件=上板 BA-X-4 真机跟踪仍判 PATH_3 且复现 undershoot。
- **前置**：物理门开（摆姿 + 回 HOME + 五项；**0x0B 零位已校好、无需再跑**，见 §1 订正）+ 写固件/寄存器独立拍板 + 可控电源与台架扫频。
- **边界**：低电压听感、走路非 limp 录帧、ToF 带盖标定同为现场项；当前一律 UNVERIFIED，不因计划排期翻绿。

### P4 — 能训但没训：VelStand / HD1910 遥操作 kp8 自训（2026-12-19 补查后从「可选」升级）
> 用户「把能训但没训的都加到训练计划里」触发补查。先澄清两个曾写错的口径：① 航向 A/B **不是没训**——`training-pilot-20261211/train_tight.log` 有完整 `train_heading_variant.py` 训练，`yaw-balance-20261218` 已给决定性负结论（rel_heading 0.12≈0.30 都红 G2+G4），属已证伪不是待训；② 地面拾取 **评测工具已存在**（`tools/hd1910/eval_ground_pick.py`，非根目录），P1 的缺口是「训满未评」不是「缺工具」。

- **P4a VelStand（走+站合一）kp8 自训**：
  - **为什么算"能训没训"**：任务 `Mjlab-VelStand-Flat-MicroDuck` 在 LIVE 包有 `microduck_velstand_env_cfg.py`（含 `MICRODUCK_WARM_START=1 uv run train Mjlab-VelStand-Flat-MicroDuck` 的 LAUNCH 模板），官方有 `velstand` ONNX 对标（`hf-policies-current-velstand.onnx` 在 verification/official-reference）；但全仓 `logs/rsl_rl` 下 **velstand run 目录数=0**——从没训过。
  - **做什么**：以 p8head kp8 部署 ckpt 作 warm start，起一条 kp8 口径的 velstand 自训线（走+站统一策略），与官方 velstand ONNX 同 plant 对表。
  - **判据**：同仪器 ≥3 seed、与原 walk/stand 分开评测；不宣布替代现行部署策略，除非 gait 双判据 + 跟踪口径胜出。
  - **前置/边界**：确认 warm-start 的 plant=hd1910_kp8/kp_fw=8（官方 velstand ONNX 是其硬件线，非本板能力证据）；官方 ONNX 仅作对表基线。此前 P4 写「等 P0–P2 有结论再决定」——按"不计时间成本"取消该等待，独立排期。

- **P4b HD1910 遥操作 kp8 自训**：
  - **为什么算"能训没训"**：JoySmoothPD 现有 `model_599` 是 **XL330/kp200 线**，HD1910 kp8 档从未训；`microduck_joy_env_cfg.py` 在 LIVE 包、`train_joy.sh` 在 tools 根，入口齐。
  - **先修验收口径**（DuckEMW 二次扫描 §8 已定）：`probe_joy_policy.py` 降级为"与 Duckverse 同口径对表"，不作 PASS/FAIL；验收改跑 `eval_joy_in_sim.py --num-envs 512 --device cuda:0`，门槛 `feet_peak_m > 8mm`（旧口径 16.36/17.34mm 是对表值非本板达标）。
  - **做什么**：kp8 档重训 JoySmoothPD，按新口径验收；先确认 joy 奖励不教"站着不动"（`joy_drift`/`joy_balance` 权重过大会把 `feet_peak` 压到 6.16mm FAIL）。
  - **边界**：属开发期调试便利、非自主能力，排末位；`ship_verdict=NOT_SHIPPABLE` 不因它变化。

### P5 — 扩展能力线：翻滚 / 踢球 / 旋转 / 轮滑 swizzle / 台架（用户 2026-12-19 拍板纳入）
> 用户「类似翻滚/踢球/台架，我觉得可以纳入训练计划」触发。此前 P4c 判"不进计划"基于两条理由——"无 hd1910 训练入口"与"非本项目目标能力"——本轮一手核对**两条都不成立**：① LIVE 包装有 `train = mjlab_microduck.train_cli:main` 通用 CLI 入口，注册任务名齐全（`Mjlab-Roulade-Flat-MicroDuck` / `Mjlab-Spin-Flat-MicroDuck` / `Mjlab-BallKick-Flat-MicroDuck` / `Mjlab-Velocity-Swizzle-MicroDuck` / `Mjlab-VelStand-Flat-MicroDuck`），`logs/rsl_rl` 无 run 是"没训"不是"训不了"；② 板上 `robot.skills` 实装 `roulade`/`kick_left`/`kick_right`（`board-online-reinspect-20261218/policy.txt`），是用户可触发的能力。⇒ 从"不进计划"改为正式排期。

- **共同前置（每条都必做）**：`apply_to_live --check` 断言 plant=hd1910_kp8/kp_fw=8（这些 env_cfg 是 HM 本 fork 口径、非官方 XL330 line；官方 ONNX 只作跨 plant 对表基线）；先 `64env×5iter` 冒烟再正式；同仪器 ≥3 seed + 负对照判决；仿真过≠真机可用。
- **评测工具可复用**：`tools/hd1910/eval_roller_onnx.py` 是通用 headless rollout + fall-rate 工具（`--task <注册名> --onnx|--checkpoint --envs --seeds`），可直接对 roulade/spin/ball_kick/swizzle 跑，无需另造。
- **P5a 翻滚 Roulade**：任务 `Mjlab-Roulade-Flat-MicroDuck`；env_cfg 是**唯一 `ENABLE_SYMMETRY=True`** 的任务（`symmetry.py:7` 注释 "roulade is the first env to use it"）——正好复用 P0 的 61D 对称表。对标基线：官方 `roulade.onnx`（XL330）+ 社区 DuckBuddy 自训 `hd1910_m6_roulade_11497.onnx` / `hl2915_roulade_v3bl_6999.onnx`（HD1910/HL2915 线）。判据：翻滚成功率 + 落地恢复，≥3 seed，与两个基线同仪器对表。
- **P5b 踢球 BallKick**：任务 `Mjlab-BallKick-Flat-MicroDuck`（`ENABLE_SYMMETRY=False`，支撑脚传感器 `support-foot sensor` 逼非踢腿站稳）。板上已装 `kick_left`/`kick_right` 官方 ONNX skill，官方有 `ball_kick_left.onnx`/`ball_kick_right.onnx` 基线。判据：踢中率 + 支撑脚不离开 + 不摔倒，≥3 seed。
- **P5c 旋转 Spin**：任务 `Mjlab-Spin-Flat-MicroDuck`（`ENABLE_SYMMETRY=False`，`leg_antisymmetry` reward）。无板上 skill、官方 11 ONNX 清单里无对应条目 ⇒ 纯自训线，判据以"旋转角达成 + 不摔倒"自建，对齐 spin env 的 reward 项。
- **P5d 轮滑 Swizzle**：任务 `Mjlab-Velocity-Swizzle-MicroDuck`；属**轮滑线延伸**，与 `INCONCLUSIVE_ROLLER_POLICY` 硬件门强耦合——可先做仿真训练与策略储备，但**不得据仿真宣布轮滑版可用**；DuckBuddy 有 `roller`/官方 swizzle 系 ONNX 可对表。
- **P5e 台架 Testbench**：`testbench_env_cfg.py` 是 **XL330 单自由度固定基座关节跟踪** sim2real 任务（非整机能力，且 XL330 口径）。纳入定位为**执行器层工具方法论**（复用其 sim/real 对齐思路服务 P3 的物理验证），不作为鸭子整机技能训练；若要训须先解决 plant 从 XL330 迁到 HD-1910 台架的口径问题。
- **边界（不可翻绿）**：以上全部是仿真训练 + 对表；板上的 `roulade`/`kick` skill 是官方 XL330 策略、跨 plant，不能当本板能力证据；真机可用性须另走物理门 + 现场验证。`ship_verdict=NOT_SHIPPABLE` 不因排期变化。

### P6 — 舞蹈 / 冲刺 / 跳跃（用户 2026-12-19 拍板纳入；本地十几个开源仓一手核对）
> 用户从 P6 候选中拍板三条：舞蹈、冲刺、跳跃。逐条翻本地已拉的十几仓（非只联网）后，订正了上一版 P6 的两处误判：① 冲刺 `running` 被误归"需硬件 B 档"——实为 61D+BAM 的 HD1910 本线、纯平地无条件；② `sprint`/`jump_step` 被误归"旧线已判决 C 档"——archive 旧 XL330 付费云线与下面 HD1910 新配方是两条世界线，不能混判。12-19 Happy Hop 深挖后另加 P6d 原地小跳。四条本鸭 `logs/rsl_rl` 均无 run、LIVE 包无对应 cfg ⇒ 真正"能训没训"，排期如下。

- **P6a 舞蹈 Dance10**：`Ley-WL/microduck-rl` 的 `Mjlab-Dance10-Flat-MicroDuck-HD1910`——**HD1910 / P5 / 61 维 / 823g 同线**，非 XL330。作者练了 v1→v4 四版（stable/resilient/expressive）、10 拍 100BPM 摇摆舞，v5 已部署 230 试用（仿真正常 64/64、训练扰动 58/64、周期压力 61/64，但 `simulationAcceptance=false`、旧成功有退化、未真机动作验收）。**本地一手补强**：`.upstream/duckemw/new/` 有完整节拍工具链——`dance_beats.py`（librosa 提 BPM/beat_times）、`dance_timeline.py`、`dance_songs_click120.beats.json`（`bpm=119.96`、`beat_times` 62 点、曲长 32s），可作本地动作时间线参照（注意：是节拍数据，非训练任务/env_cfg）。Ley-WL dance10 仓已于 2026-12-19 12:45 拉取固定 commit `4a4a34a5` 至 `.upstream/Ley-WL-microduck-rl-4a4a34a`，一手核到 `microduck_hd1910_dance_env_cfg.py` 的 v1–v5 配方与 `mdp.py:5430–5511` 的五个 dance 符号（不再是"仅联网 docs 一手"）。
  - **做什么**：把 dance10 env_cfg + `duck_dance_targets` 从 Ley-WL 移植进本 fork（本鸭 kp8 口径、P5/D20、EMA 与 raw action history 契约对齐），复用本地 duckemw 节拍工具链生成 targets；冒烟 → ≥3seed 正式训。
  - **判据**：作者多档回放（nominal/robust/stress）+ 头摆幅/身体 roll/高度峰峰 + 旧技能回归，同仪器 ≥3seed。
  - **边界**：作者部署版标注"试用未真机验收"，本鸭只能先仿真对表；移植逐项核 plant 口径、不照抄 823g；不得把 UI 接舞按钮当能力已签收。
- **P6b 冲刺 Running**：playground `microduck_running_env_cfg.py` + duckemw `.upstream/duckemw/pg_running_env_cfg.py`——**从 velocity 环境派生、61D 观测 + 14D 动作 + BAM 执行器**，plant 与走路同族、纯平地 forward-only，**不需任何额外硬件**。本地有完整一手配方 `.upstream/duckemw/pg_running_policy_summary.md`：任务 `Mjlab-Running-Flat-MicroDuck`，速度课程 + 三段 robustification（iter 11,748→12,195），2.2 m/s 目标下 iter 11,748 实测 **1.6873 m/s 平均前进 / 98.83% survival**（1024 env×10s），明确标注 **simulation-only、未在真机验证**；评测器 `playground/scripts/evaluate_running_checkpoint.py`（定速 command 下测 speed/survival/腾空相/侧移/航向）在。本鸭 LIVE 包无 running cfg、`logs/rsl_rl` 无 run ⇒ 能训没训。
  - **做什么**：移植 running env_cfg 到本 fork（断言 plant=hd1910_kp8、61D/14D 契约对齐），以 duckemw iter-12,195 配方为起点，冒烟 → ≥3seed 正式训。
  - **判据**：定速 command 下平均 body-forward speed + survival% + 受控腾空相 + 不侧移/不摔倒，同仪器对表 duckemw 的 1.6873 m/s / 98.83%；`RunningFlight`（受控起飞才给分、不给滞空分）可作对照臂。
  - **边界**：archive 的 sprint plateau≤1.43 是**旧 XL330 付费云线**，非本条、不作本表中止依据；duckemw 策略 simulation-only，仿真达标≠真机可用。
- **P6c 跳跃 LongJump / PlatformJump**：playground `microduck_long_jump_env_cfg.py` + `long_jump_mdp.py`——**平地立定跳**，BAM 执行器 + 61D + 全碰撞包络 + bounded joint action + v11 graded 双脚规则（两脚起跳/落地，step 不算跳），**平地不需额外硬件**；`platform_jump_env_cfg.py` 在其上把地面换成两块 mocap 台 + gap，需**实体跳台硬件**。本地有 diagnostic 评测 `.upstream/playground/experiments/parkour/eval/long-jump.json`（task=`Mjlab-PlatformJump-MicroDuck`、seed 28、32 env、12s，自注"small fixed-profile diagnostic, not a hardware or robustness validation"）。本鸭 LIVE 包无 jump cfg、`logs/rsl_rl` 无 run ⇒ 能训没训。
  - **做什么**：先移植 `long_jump`（平地、无硬件门）→ 冒烟 → ≥3seed 正式训；`platform_jump` 列**硬件门候选**，须先拍板做跳台/gap 实体再排 GPU。
  - **判据**：两脚起跳 + 落地距离(m) + 落地站立合成（高度×直立×姿态，落地塌陷为负）+ 不摔倒；同仪器 ≥3seed，可对表本地 parkour diagnostic。
  - **边界**：archive 的 jump_step 五轮全 0 是**旧 XL330 付费云线**（v9 飞行态出生落台 58% 教训可借："最终档≠最佳档"），非本条；platform_jump 的 diagnostic 明确不是硬件/鲁棒性验证，不得读绿。
- **P6d 原地垂直小跳 Happy Hop 类（2026-12-19 `joanfox/microduck-happy-hop` 深挖新增）**：不是把作者 ONNX 当本板权重，而是把"站稳→下蹲→双脚离地→缓冲落地→回 HOME"作为本线可移植训练目标。
  - **一手依据**：HF 模型仓固定 `c0447da668255436eea070e862ad8eb89bad2ba1`；`policy.onnx` SHA-256 `abd6db1b...`；README/manifest 给出 61D obs→14D act、50Hz、1 控制步延迟、action scale=1、low-pass pass-through、normalizer baked、3s one-shot、外部触发、站立入口、13D 命令全零；训练出处 `pollen-robotics/microduck_rl@d424a0c`、task `Mjlab-HappyHop-WalkTransition-Clearance-Flat-Backlash-MicroDuck`、run `2026-08-31_20-39-21_happy_hop_clearance_35mm_stage1`、ckpt `model_1255.pt`、BAM XL330+backlash、1.75A 电流上限、35mm 离地目标/30mm 成功阈值。README 后续提交补了真机视频与延迟说明，但 manifest 未同步更新（详见 §4.9）。
  - **做什么**：先离线移植/复刻训练配方：优先参考 `chenp9527/microduck-jump`（有 `.pt` + env_cfg + mdp + eval + tests，128ep mean apex 2.63cm/p50 3.90/p90 5.49、fall 0%、但落地峰值 128.3N>40N）与 `chelleboyer/microduck` 的 `bilateral_foot_clearance=0.035` + `FLIGHT_MIN_S=0.03` + trunk-rise 门；迁到本 fork 时断言 plant=hd1910_kp8/kp_fw=8、61D/14D 与 joint order 不变、P0 的 61D 对称表可用（原地双脚跳左右对称）。先 `64env×5iter` 冒烟，再 ≥3seed 正式训。
  - **判据**：双脚同时离地 + 躯干实际上升（不能只算脚轻/收腿）+ flight 时长 + 落地峰值 + 落回直立/不摔倒 + 峰值高度；同仪器 ≥3seed 判决，和作者 ONNX 只在同契约彩排中作行为参考，不混 plant 对表。
  - **边界**：作者 ONNX 是 XL330/BAM、ONNX-only（无 `.pt`）、要求 1 步 delay 与无低通，不能直接当 HD1910 kp8 权重或 warm-start；真机状态是 README/视频声称、manifest 仍 sim-only、第三方 registry 只验包结构，gnoejh CPU sim 只复现 7mm。落地冲击与髋膝峰值须先离线仿真量到本板可承受范围，真机另走物理门。
- **硬件候选（用户本轮未纳入，保留先评估不排 GPU）**：playground 的 stilts（高跷）、chimney-climb（爬烟囱）、desk-climb（爬桌+桌面恢复）、ladder 仍需高跷腿/烟囱/梯/桌实体场景，本鸭裸机无这些附件；先离线读 reward，真做须先拍板硬件。
- **边界总括**：P6 四条全部仿真先行 + 同仪器 ≥3seed 判决；P6a–P6c 是 HD1910/BAM 本线移植、逐项核 kp8 plant 口径不照抄；P6d 的参考来源是 XL330/BAM 契约，源码已于 12:47 完整移植但 35mm 目标与落地冲击只是本机训练配置，仍须仿真评测与物理门后才可判真机。duckemw/playground 策略均 simulation-only 未真机验证，Happy Hop 真机状态是分层证据（详见 §4.9），真机可用性与 UI 按钮须另走物理门 + 现场验证。platform_jump 与 stilts/chimney/desk-climb 卡硬件门未开启。`ship_verdict=NOT_SHIPPABLE` 不变。

---

## 3. 明确不做（一手已证伪，重训=浪费算力）

| 方向 | 证伪依据 |
|---|---|
| kp8 上调 std / 缩命令窗口 / 换 L1 / 改命令分布 | gain 崩塌或被执行器带宽卡死（12-12 `md_training_leverage_judge`） |
| yaw 比例再调 | 0.30→0.12 三臂都红、不存在同时过 G2+G3 的比例（12-18） |
| 起身 reward 重训 | 60.9% 是口径现象非策略不足（12-18） |
| 旧 65D 对称表试点 ab3s1215 | 63D/61D 维度假绿，已由 sym_table_61 取代 |
| 低层重训（resampling） | D1 冻结，reopen_when 未触发 |
| 起身「重训」或「换官方 ONNX」当作训练任务 | 92% 是 XL330 仿真数不可冒用；a481d9f2 是 HD1910 适配且已装板跑过失败，缺的是现场重测（物理门）不是训练 |
| 轮滑 kp8 自训重训 | 11-07 已训满 `model_3999` 并同 plant 评测：摔 89.1% vs 官方 roller.onnx 17.2%（~5× 差）、glide≈0 没在滑——"专用重训超官方"假设被证伪；真缺口是 `INCONCLUSIVE_ROLLER_POLICY` 硬件/部署门（轮滑件未打未装、action_scale 0.8/1.0 冲突、上板加载未验），不是欠训 |

---

## 4. 执行纪律

- 每开一条训练：先 `apply_to_live --check` 断言 plant=hd1910_kp8/kp_fw=8，先 64env×5iter 冒烟，再正式。
- 开训前必做"训没训过"一手核对：查 `logs/rsl_rl` 对应任务 run 目录 + ckpt 版本序（不能用 `ls|tail` 字典序，会误判 model_900 停在 900）、查 `decision_contract.json` 有无 WITHDRAWN/DEFERRED 决议、查任务在不在 LIVE 包且有训练入口——三者齐全才算"能训没训"，否则是"已训/已证伪/已撤销/未评估"。
- 每判决：同仪器 ≥3 seed + 负对照 + nRMSE/gain 同看；仿真通过≠真机可用。
- 停训时刻沿用两条 automation（工作日 17:30 / 周末 22:00）；"不计时间成本"只放宽排队时长，不放宽判决门槛与物理拍板。
- 全程零 intent / 零 torque / 零 HOME / 零 0x0B / 零寄存器写，除非用户就具体物理动作单独拍板。

---

## 4.5 全仓训练任务穷举（2026-12-19，「本地拉了十几个开源项目，没其他能训练的吗」）
> 用户要求一次性穷举，不再"问一个查一个"。按"训练任务 × 仓"矩阵扫本地全部约 25 个仓（git 仓 + 非 git 快照），列全 `env_cfg`/`mdp`/train 脚本/策略，再按 plant 口径与 run 目录过滤。结论：**没有新的"HD1910 本线、能训没训"主线遗漏**——现有 P0–P6 已覆盖全部本线可训项；新扫出的任务全落在三类排除区。

| 仓 | 训练任务（env_cfg / 行为） | plant 口径 | 判定 |
|---|---|---|---|
| `xgoduck_rl_src` | ball_kick/ground_pick/roller_*/roulade/sitstand/spin/standup/velocity*/velstand + `xgoduck_tricks` | 官方任务表同源 | 前 13 项已在 P1/P4/P5 覆盖；`xgoduck_tricks` 是 **XgoDuck kick+前滚**（`XGODUCK_STANDUP/ROULADE_ROBOT_CFG`，另一构型），非 MicroDuck 本鸭线，不进 |
| `official-microduck_rl-20261216` / `mr65d-src` / `duckbuddy-inject-throwaway` | 官方 18 任务 / 65D 变体 / 官方 18 任务 | 官方 / 65D / 官方 | 官方同源已覆盖；65D 是已证伪假绿线（见 §3） |
| `kissqy-firmware`（+control48-full） | 6 train 脚本 + 56 ONNX；task-configs 有 BallKick/Roller/Spin 等 | HD1910 固件随附 | 是**官方策略/任务配置**，非新训练任务；ONNX 作 P5 对标基线已用 |
| `hd1910m/microduck_rl` | ball_kick/ground_pick/hd1910(ref)/roller_*/roulade/sitstand/spin/standup/**step**/**sway**/testbench/velocity*/velstand + head_balance campaign | 有 HD1910 reference 模式，但 `sway` 源码明标 "stock XL330 physics"、head_balance 是 M6 ablation | `step`/`sway`/head_balance 是 **XL330/M6 消融任务**，非 kp8 本线；其余已覆盖 |
| `mdlab/microduck_local` | behaviors：airflip/backflip/headstand/getup/kick/dribble/gazewalk/imitate/poses/locomotion + moss/asimov/g1/mars_tasks | **全 XL330/BAM 口径**（`XL330_MAX_TORQUE`、"XL330s can't launch 800 g"、"phantom-strong→honest BAM XL330s"），Apple Silicon CPU 训练库 | 空翻/倒立/带球/凝视/模仿是**翔实但跨 plant**的 XL330 行为库；本鸭 HD1910 不能照搬，不进计划（思想可借，如 backflip 的"轨迹需 memory/state_fn"） |
| `playground`（57 train 文件） | running/long_jump/platform_jump/stilts/chimney/desk-climb/ladder/**basketball**/**butt_walk**/**long_stair** | running/long_jump 是 61D+BAM 本线 | running/long_jump 已入 P6b/P6c；basketball（61D 有 cfg+finetune 链，本鸭 run=0）与 butt_walk/long_stair/stilts 属**microdock/轮滑/硬件附件线**，卡硬件门，先评估不排 GPU |
| `DuckBuddy` | standup_and_roll_v2（HL2915+HD1910-M6）、ball_kick/roller ONNX | HL2915 / HD1910-M6（P5 档） | 起身已训已评（§3），其 HD1910-M6 起身是 M6 非 kp8；ONNX 已作对标 |
| `OpenOstr` / `Robot-Project-Pixel-DIY-Humanoid-main` / `OpenServoSim-main` / `loco-diag` / `toddlerbot` | train_biped_walk/train_chain/op3_running/`velocity_vision`/get_up_roll 等 | 各自不同机器人或诊断仓（OP3、Pixel humanoid、视觉探针、ToddlerBot） | 非 MicroDuck 本线，方法论参考，不进训练计划 |
| `the-bimo-project` / `Open_Duck_Mini` / `Echo-RoboWorld` / Ardupilot-Neural-Mixer / studio-baseline | 0–4 train 文件，多为仿真/控制/数据仓 | 各异 | 无 HD1910 整机训练任务；Ardupilot Neural Mixer 已另做热保护借鉴（历史），非训练项 |

- **本鸭 `logs/rsl_rl` 交叉核对**：basketball / head_balance / step / sway / tricks / velocity_vision / dribble / backflip / headstand / gazewalk / imitate 的 run 目录**全部 = 0**——但"run=0"要叠加 plant 口径才是"能训没训"：上述除 basketball 外都是跨 plant（XL330/M6/异构型），basketball 卡 microdock 硬件门，故无一条升级为正式训练。
- **一句话**：本地十几仓里"有意思的动作"确实不少（空翻/倒立/带球/凝视/模仿/ Balancing），但它们集中在 XL330 CPU 训练库 `mdlab` 与硬件附件线 `playground`，**跨 plant 或无硬件就训不了**；HD1910 kp8 本线能训的（对称/Running/LongJump/VelStand/遥操作/roulade/kick/spin/swizzle/testbench/舞蹈）已在 P0–P6 全覆盖。要在硬件或 plant 上开新门，才谈得上新增训练线。全程离线只读，`ship_verdict=NOT_SHIPPABLE` 不变。

### 4.6 跨 plant 迁移可行性（2026-12-19，用户「其他口径不能改成用 1910 训练吗」）
> "跨 plant"≠"永远不能训"。用户问的是把 XL330/M6/异构任务改成 HD1910 口径重训。一手核对结论：**技术路通、社区有全套路，但有三道真实门槛，且多数动作已有迁移产物不必从零迁。**

- **能迁，且是现成方法（不是纯权重搬运）**：`.upstream/DuckBuddy/training/README.md` §71–77 一手显示社区已把 walk/stand/sitstand/ground_pick/roulade **整套**迁到 HD1910 M6 并重训出 ONNX（`hd1910_walk_m6_lateral_9497.onnx`、`hd1910_standup_clearance_13995.onnx`、`hd1910_m6_sitstand_8997.onnx`、`hd1910_m6_ground-pick_8497.onnx`、`hd1910_m6_roulade_11497.onnx`）。`standup_and_roll_v2.py` 的 `Mjlab-HD1910-M6-P5810-StandUp-Limited-MicroDuck (from 13995)` 是具体范式：保留旧 ckpt 的大胆腿部摆幅，**换 HD1910 M6 actuator 参数 + robotd `LimitedAction` 14 轴限幅 + P5/8/10 分层 kp + load-sag DR 下到 0.35x + 死平躺 spawn**，再重训。a481d9f2 也是 `task_adapter=hd1910-official0151` 适配产物。⇒ 迁移 = 改植物契约 + 限幅 + warm-start 重训，路径已验证。
- **门槛 1｜结构/契约差异要重做**：mdlab 是 XL330/BAM CPU 库——`bam_actuator.py:272` `XL330_MAX_TORQUE=0.6405 Nm`、XML servo `±0.96 Nm`；HD1910 是 M6 官方 STS3215 控制律（内部限速 5.2155 rad/s）、更高扭矩、P 档分层。关节 layout、obs/act 维度、限幅都要按 `plant_spec.py` 的 `HD1910_OFFICIAL_M6_KP5/KP8` 重定义，不能拿 XL330 的 obs 直接喂（否则又是 plant mismatch）。
- **门槛 2｜P 档位必须训练=部署**：`plant_spec.py` 明确 kp_fw 5 是 P3 参考线；**P8 的 sim 比台架乐观（BAM +5.4% 增益），P8 训练自己的 sim 数是最弱证据**。迁移时先定 P5 线，P8 只作 A/B，不可拿 P8 sim 当部署依据。
  - **口径订正（2026-12-19，据 `docs/archive/05-flat-walk.md` §19.3/19.4 与 `out/sine/phase_gap.json`）**：本条旧文"相位一阶滞后 vs 台架 ~170ms 纯延迟"是 **4.5V 台架域外数**，已作废。`~170ms` 是 USB 欠压(4.5V)下量到的相位滞后量级、量级来源未查明；§19.4 沿 u 插值到步态工作点后，**部署电压域 6.5–8.2V 的相位缺口仅 11–18ms，全部落在训练延迟带 15–30ms 内**（工具 `tools/hd1910/phase_gap_vs_load.py` 可重跑）。⇒ 部署域"延迟不是缺口"，只是沿 u 的外推界定、不能替代一次 7.4V 扫频，优先级从"阻塞项"降为"确认项"。⚠️ 该外推是沿 u 内插非实测，仍待部署域扫频确认（见部署域采集矩阵方案）。
- **门槛 3｜物理可行性（炫技动作的真门槛）**：mdlab `backflip.py:8-9` 明写 "XL330s can't launch 800 g airborne"，所以其"后空翻"是**贴地翻滚**而非腾空；`airflip.py` 要求双脚离地+离地高度，是更硬的运动能力门槛。HD1910 扭矩更大，但**没有本板台架/实测证明它能腾空翻**，迁移过来要么仍降级为贴地翻滚、要么仿真假绿。倒立/带球/凝视同理——仿真能收敛≠本板执行得了。
- **优先级建议**（若用户要为迁移开新训练线）：① **先收现成迁移产物**——DuckBuddy 已有 HD1910 M6 的 walk/stand/sitstand/ground_pick/roulade ONNX，拿来做同 plant 评估/部署验证，比从零迁任一 XL330 任务便宜得多；② **其次迁plant相近的地面技巧**（dribble/gazewalk/imitate 这类贴地动作），按 P5 契约 + LimitedAction warm-start；③ **空翻/腾空类最后且须先做物理可行性台架**，否则不排 GPU。
- **不因本条改动 P0–P6**：以上是"若要迁怎么迁"的方法学，不是已判决可训项；现成 ONNX 评估归 P1/P5 的对标/部署，迁移本身不新增训练排期。全程离线只读，零写板零 intent 零 torque 零训练启停，`ship_verdict=NOT_SHIPPABLE` 不变。

---

### 4.7 三类排除区按新条件重判（2026-12-19，用户「把刚才三类排除区再重新根据新条件过一遍」）
> 新条件 = §4.6 迁移可行性结论（技术路通、有现成方法、三道门槛、三级优先级）。把 §4.5 三类排除区逐条重判。**结论先行**：①类内部要拆——贴地行为从"不进"升级为"可迁候选"；腾空行为原判"物理门排除"已由 §4.8 深挖撤回（改为"仿真可迁 + 真机待台架"）；②类 §4.5 判定理由有瑕疵，"卡硬件"只挡真机不挡仿真训练；③类 XgoDuck"换本体不可迁"判据也由 §4.8 撤回（近亲构型可适配），真异构（OP3/Pixel/ToddlerBot）与 65D 假绿仍排除。**本节只重判分类，不改 P0–P6 排期**；升级项若要进正式排期需用户单独拍板。

**①类｜XL330/M6 跨 plant —— 按"贴地 vs 腾空 + 是否已有迁移产物"拆开重判**

| 条目 | §4.5 原判 | 新判（按 §4.6） | 一手依据 |
|---|---|---|---|
| mdlab 贴地行为 `dribble`/`gazewalk`/`imitate`/`poses` | "翔实但跨 plant，不进" | **升级为可迁训练候选**（优先级②）：按 P5 契约 + LimitedAction + warm-start 迁，仍须契约重做 + ≥3seed 判决 | `dribble.py`/`gazewalk.py`/`imitate.py`/`poses.py` 均为贴地（站/走/带球/姿态），无腾空要求；§4.6 优先级②点名这类 |
| mdlab `getup`/`kick` | 同上 | **不新增**：起身本鸭已训已评（§3）、踢球已在 P5b 排期；DuckBuddy 已有 HD1910-M6 起身/踢球产物，先收现成（优先级①） | §4.6 优先级①；DuckBuddy `hd1910_standup_clearance_13995.onnx` 等 9 个 HD1910 迁移 ONNX 清单 |
| mdlab 腾空行为 `airflip`/`backflip`/`headstand` | "跨 plant，不进" | **暂不升级为真机能力，但"HD1910 不能腾空"的判据已撤回——改为"可仿真迁移 + 真机可行性待台架实测"**（见 §4.8） | 原判据 `backflip.py:8` "XL330s can't launch 800 g airborne" 误把 XL330 天花板外推到 HD1910；HD1910 堵转 10kg·cm@6V ≈ XL330 两倍，且社区 Happy Hop 在同尺度真机已证实离地 35mm（Pollen 2026-09-01 复验）。但完整站立起跳空翻全行业 SIM ONLY、本板无台架 ⇒ 仿真可训、真机须先实测 |
| hd1910m `step`/`sway`/`head_balance` | "XL330/M6 消融，非 kp8 本线" | **条件可迁但最低优先**：属校准/消融实验而非能力动作，迁到 kp8 收益低；官方已有 HD1910 reference 模式可参照 | `sway` 源码 "stock XL330 physics"、head_balance 是 M6 ablation；§4.6 门槛1/2 适用 |

**②类｜硬件门 —— 订正 §4.5 判定理由："真机门"被误当成"训练门"**

| 条目 | §4.5 原判 | 新判 | 一手依据 |
|---|---|---|---|
| playground `basketball` | "卡 microdock 硬件门，不排 GPU" | **理由订正：训练层面可训**（61D+BAM 本线、球是仓内 asset `basketball.obj`、有 finetune/评估全链、本鸭 run=0），硬件只挡真机站立滚球。是否升为仿真排期候选需拍板 | `microduck_basketball_env_cfg.py` 继承 `microduck_velocity_env_cfg`、obs 61D deployable contract、`_ball_spec()` 用仓内 mesh；`finetune_basketball.py`/`eval_basketball_checkpoint.py` 在 |
| `butt_walk`/`long_stair`/`ladder`/`chimney`/`stilt` | "硬件附件线，卡硬件门" | **同上：仿真训练可做**（都是 velocity recipe + BAM、场景为程序化几何/stl 打印件），真机才需 microdock/梯子/烟囱实体；保持"硬件候选未纳入"是**真机口径**，不是训不了 | `butt_walk` 在 microdock-v2 training 但是 61D；`long_stair`/`ladder` 用 `StairLadderGeometry` 程序化几何；`chimney`/`stilt` 有完整 env_cfg + `hardware/stilts/generate_stilts.py` |
| `platform_jump`（P6c 已列） | 需跳台 | 与上面同类：仿真先训、跳台只挡真机——已按此口径写在 P6c | P6c 原文"先平地后跳台" |

**③类｜异构型 / 已证伪 —— 仍排除，理由更精确**

| 条目 | §4.5 原判 | 新判 | 理由 |
|---|---|---|---|
| `xgoduck_tricks` | 另一构型，不进 | **"换本体绝对不可迁"判据撤回——XgoDuck 是同 14 关节/61D/14D 契约的近亲构型，只差几何与惯量，理论上可适配（见 §4.8）；但受 `DECISION_XGODUCK_TASKS_WITHDRAWN` 决策契约约束，搬运任务需用户重新拍板** | `xgoduck_tricks_env_cfg.py` 有 `XGODUCK_STAND_Z`/`MICRODUCK_STAND_Z` 身高换算、obs 61D/act 14D 与本鸭同；README "geometry and inertia differ from MicroDuck"——是尺度差异非换本体 |
| OpenOstr/Pixel humanoid/OpenServoSim/loco-diag/toddlerbot | 非本线，方法论参考 | **仍排除（这类才是真异构）** | OP3 / Pixel 人形 / ToddlerBot 自由度数、关节布局与本鸭 14 关节不同（非尺度差异）；`velocity_vision` 是视觉探针诊断仓。适配代价远高于 XgoDuck 近亲，且无决策契约要求迁 |
| 65D 假绿线 | 已证伪 | **仍排除** | 65D 是**观测契约假绿**（joy env 带 gait_clock 的假表，真 velocity 61D 无 clock），属证据问题非执行器问题；§4.6 迁移帮不了假绿 |

- **一句话**：新条件真正改变的是①类的**贴地行为**（跨 plant 从"绝对不进"变成"按优先级②可迁候选"）和②类的**判定理由**（硬件门只挡真机、不挡仿真训练）；腾空行为与 XgoDuck 的排除判据经 §4.8 深挖后**也已撤回**（前者 HD1910 扭矩与同尺度真机小跳均不支持"不能腾空"，后者是同构近亲非换本体），真异构与 65D 假绿仍排除。本节是重判分类，未改任何排期、未升任何项为 P7，`ship_verdict=NOT_SHIPPABLE` 不变。

---

### 4.8 腾空能力与异构适配深挖（2026-12-19，用户「异构和HD1910没有本板台架证明能腾空，不能研究查资料吗，异构就不能改成适配本机的吗」）
> 用户质疑 §4.7 两条排除判据依据不够硬。查本地台架/规格 + 联网一手后，**两条判据都撤回并改写**。本节是方法学与可行性澄清，**不新增排期、不改 P0–P6、不上真机**。

**A｜"HD1910 不能腾空"判据撤回 —— 真缺口是"本板没测过"，不是"物理不可能"**

- **原判据错在哪**：§4.7 引用 mdlab `backflip.py:8` "XL330s can't launch 800 g airborne" 并把"本板无台架"当成排除理由。一手核对发现这是**把 XL330 的天花板外推到 HD1910**——两者是不同执行器，且 XL330 在 MicroDuck 里被超压到 6.6–8.2V 运行，本身贴着力矩上限。
- **规格一手（不支持"HD1910 更弱"）**：HD-1910-C001 官方堵转 **10 kg·cm@6V**（≈0.98 N·m），空载 0.137s/60°@4.8V、21±2g、1/320 金属齿；XL330-M288-T 官方堵转 0.42@3.7V / 0.52@5V / 0.60@6V、18g。HD1910 单舵机堵转量级约为 XL330 的两倍（本地 `plant_spec.py` 的 `HD1910_OFFICIAL_M6_KP5` 用 STS3215 控制律 5.2155rad/s 限速、kp_fw=5）。来源：FTServo wiki HD-1910-C001 页、ROBOTIS e-Manual XL330-M288-T、fanhao375 复刻执行器选型。
- **同尺度腾空先例（XL330 线，状态要按证据分级）**：社区 `joanfox/microduck-happy-hop` 垂直双脚小跳，训练目标是 **35mm 双脚离地**、成功阈值 30mm、电流上限 ~1.75A；README 与视频声称 **Pollen Robotics 2026-09-01 真机复验成功**，且漏 1 控制步（20ms）动作延迟会显著减小幅度。但同一固定版本的 `manifest.json` 仍写 `sim-only-hardware-candidate` 且 known_limits 含 `never tested on hardware`，第三方 uDuck registry 也只认 "hardware claimed"（包结构检查通过、不验行为），gnoejh 独立 CPU sim 只复现 7mm 质心上升。⇒ 这是"同尺度小跳可达 + 部署契约极敏感"的强先例，**不是独立验证过的 35mm 真机离地**；正确结论是"不能先判物理不可能，须按 §4.9 的契约移植验证"，不是"可以直接上板"。
- **但完整空翻仍是 SIM ONLY（这条成立）**：`nocrab/microduck-backflip` 模型卡明写 "A pure standing backflip is out of reach for this robot (best measured jump: 0.40 m/s takeoff, ~0.08 s in the air)"、"⚠️ Simulation only — Never run on a real robot"，其后空翻靠**头当弹簧推地 0.1–0.3s**、落地峰值 ~2.6g；`Lulzx`/`HannesVonEssen` 的空翻同样 SIM ONLY、依赖软垫或平台落差。本地 playground `long_jump_mdp.py` 有完整 FLIGHT 相（双脚离地 ≥3 步、60ms 步态判定），`platform_jump` 评测配置 gap=0.30m/drop=0.25m，但标注 "Small fixed-profile diagnostic, not a hardware or robustness validation"。DuckBuddy 本地无任何 HD1910 jump/flip ONNX。
- **改写判定**：腾空行为从"物理门排除"改为 **"仿真层可迁可做（playground 已有 Mjlab-Backflip/LongJump 本线任务、mdlab 有 airflip 行为），真机能力属未验证而非证伪"**。若要真机化，前置是：① 本板台架实测单关节堵转/速度/温升与 15 关节同时动作的供电跌落；② 明确目标不是"站立纯空翻"而是"头辅助 + 小跳"；③ deploy contract 对齐 20ms 延迟/无低通/电流上限；④ 先垂直小跳（Happy Hop 口径）再谈空翻。未做这些之前不得真机尝试、不得翻绿。

**B｜"异构=换本体绝对不可迁"判据撤回 —— XgoDuck 是同构近亲，真异构才另算**

- **原判据错在哪**：§4.7 说"XgoDuck 是不同机器人本体、换本体不可迁"。一手核对发现 XgoDuck 与本鸭是**同 14 关节 / 61D obs / 14D act 契约的近亲构型**——`xgoduck_rl_src/README.md:3` 原文 "a small biped whose geometry and inertia differ from MicroDuck"（差几何与惯量，不是差自由度）；`xgoduck_tricks_env_cfg.py` 里直接有 `XGODUCK_STAND_Z`/`MICRODUCK_STAND_Z` 身高换算与 `dz` 偏移，证明两者任务参数本就可互相适配。
- **但受决策契约约束**：`DECISION_XGODUCK_TASKS_WITHDRAWN`（`tools/hd1910/decision_contract.json`，WITHDRAWN）撤销的是"从 xgoduck 搬 roller_standup/sitstand 两任务"，理由是带轮版本板不适用——这是**决策层**撤销，不是"构型上不可能"。技术可迁 ≠ 允许迁；重开须用户拍板。
- **真异构仍排除**：OpenOstr(OP3)/Pixel humanoid/OpenServoSim(darwin_op)/ToddlerBot 自由度数与关节布局跟本鸭 14 关节不同（是尺度+构型双差异），`velocity_vision` 是视觉探针诊断仓——适配代价远高于 XgoDuck 近亲，且无决策契约要求迁，维持不进。
- **改写判定**：XgoDuck 从"换本体不可迁"改为 **"同构近亲、技术上可适配（有 dz 换算先例 + 同 obs/act 契约），但搬运受 WITHDRAWN 契约约束需重新拍板"**；真异构维持排除。

- **边界**：本节是"研究结论 + 判据订正"，**未做任何真机动作、未上台架、未写板、未启训练**，HD1910 真实腾空能力仍 UNVERIFIED；`ship_verdict=NOT_SHIPPABLE` 不变。

---

### 4.9 joanfox/microduck-happy-hop 深挖（2026-12-19，用户「这个仓库可以深入研究一下」）
> GitHub 连接先给出 404（**它不是 GitHub 仓库，是 Hugging Face 模型仓**），GitHub code search 与 WebSearch 都指向 `huggingface.co/joanfox/microduck-happy-hop`。本节只按固定 revision `c0447da668255436eea070e862ad8eb89bad2ba1` 取证，不再用二手"35mm 真机已证"口径。

- **artifact 事实（一手）**：HF API 显示 Apache-2.0、ONNX/RL、2026-09-01 创建/更新、文件仅 `.gitattributes`/README/manifest/`policy.onnx`/两段视频；README 给出 `obs float32[1,61] -> actions float32[1,14]`、50Hz、required action delay **1 control step (20ms)**、action scale 1、normalizer baked、训练无低通、stable standing entry、13D 命令全零、3s one-shot、外部触发；provenance 为 `microduck_rl@d424a0c` + `Mjlab-HappyHop-WalkTransition-Clearance-Flat-Backlash-MicroDuck` + run `2026-08-31_20-39-21_happy_hop_clearance_35mm_stage1` + `model_1255.pt`，机器人 **BAM XL330 + output-side backlash**，电流上限 ~1.75A，学习到的离地目标 35mm/机械成功阈值 30mm。`policy.onnx` SHA-256 `abd6db1bca2f2a583508cfd9a6fd144a7cce65b302827b9b9a0c5227fc2acae9`。
- **部署契约（一手，容易被忽视）**：动作低通必须 pass-through（`head_lowpass=1.0`、`legs_lowpass=1.0`）；漏掉 1 步 20ms delay 会让真机跳跃幅度显著变小；入口是 Backlash walking policy 后接 1.0s 精确零速度命令的稳定站立，不是从行走中直接起跳；`J` key 只是本地 `infer_policy.py` 的实验触发，不写在 ONNX/obs 里。
- **硬件验证状态必须分层（本节最重要订正）**：README 初始版本 `ae0af...` 明写 `never tested on physical hardware`；同日 `d5abbd...` 提交标题 "Document required one-step action delay and hardware validation" 才补入 Pollen 2026-09-01 真机视频说明，随后两次提交补/嵌视频。但**同一固定 revision 的 manifest 仍是 `status=sim-only-hardware-candidate`、`eval.known_limits=... never tested on hardware`**，与 README 直接矛盾。第三方 uDuck registry 对固定包只给 "Package inspection passed: [1,61]→[1,14] + finite zero-input outputs"，并明确 "Hardware claimed / Simulation not covered / not behavioral or hardware evidence"；gnoejh 的 vendored CPU-sim 复验直立但 trunk 只从 0.117→0.124m（7mm）。⇒ 可说"作者/Pollen 声称真机成功且有视频"，不能说"独立验证过 35mm 真机离地"，也不能再说"从没上过真机"。
- **可复现训练线索（一手 GitHub）**：官方 base `d424a0c` 的任务注册表没有 HappyHop，code search 在该 base 也搜不到 `bilateral_foot_clearance`，说明作者 run 的具体 task 代码未在公开 base 里，不能从官方 base 原样复现。社区 `chenp9527/microduck-jump` 提供可训练全链（`best_jump_policy.pt`、`policy.onnx`、`src/.../microduck_hop_env_cfg.py`、`hop_mdp.py`、`eval_hop_checkpoints.py`、tests），但它是 **XL330/BAM**、原地 1→6cm 课程、128ep mean apex 2.63cm、p50 3.90cm、p90 5.49cm、3–6cm in-band 50.8%、fall 0%、落地峰值 128.3N > 40N 目标；作者用 `hop_torque_ceiling.py` 论证 XL330 速度墙 2.6–3.3cm。其 `.pt` 是 XL330 权重，仍不能当 HD1910 warm-start，只能借 env/mdp/评测/避坑。另一条 `chelleboyer/microduck` 的 `microduck_hop_env_cfg.py` 已把 happy-hop 的 0.035m clearance 借作 dense ramp，并记录了"只收腿不升躯干也能拿 flight"的 S7 假绿与修正（trunk-rise 门、`FLIGHT_MIN_S=0.03`、action rate 延迟到 skill discovery 之后）。
- **对本计划结论**：① Happy Hop 证明的是"同尺度、XL330/BAM+backlash+电流饱和下小跳可达且对 delay/filter 极敏感"，不是"HD1910 kp8 本板已可用"；② 训练线新增 P6d，但只做移植复训，不做 XL330 ONNX 直接上手；③ §4.8 原先"35mm 真机已复验"已降级为"训练目标 35mm + 作者真机声称/视频 + 独立证据不足"；④ 真机前必须补 delay=1 + low-pass pass-through 的本板彩排一致性、落地冲击与关节速度门、站立入口契约。`ship_verdict=NOT_SHIPPABLE` 不变。

---

## 5. 订正记录
- **2026-12-19（用户「这些训练都做好训练准备，比如写好脚本啥，就是那种可以直接开始训练的准备」+「有问题多查资料」）**：新增 `microduck-software/tools/training_ready/` 脚本集（9 文件），把 P4/P5/P6 训练线做成"拿来能起训"但默认不启动的准备态。一手核对：LIVE 包 `tasks/__init__.py` 注册名与 `entry_points.txt` 的 `train = mjlab_microduck.train_cli:main`；`plant_spec.py`/`apply_to_live.py` 确认 plant 门是 `detected=hd1910_kp8 && kp_fw=8.0`（旧 `smoke_train.sh` 的 kp_fw=32 是 m5 归档线，不可混用）；`train.exe Mjlab-Roulade-Flat-MicroDuck --help` 因 tyro help 格式化断言失败，但 `load_env_cfg` 六条 LIVE 任务全 OK，脚本改用配置加载检查而非 `--help` 作 preflight；playground `mdp.py` 与 LIVE `mdp.py` 非超集关系（playground 多 45 个顶层符号、LIVE 多 31 个 JoySmoothPD 补丁符号），因此 `install_p6_tasks.py` 只追加缺失顶层符号、不整体覆盖，并带时间戳备份/失败回滚/装后 3 个 task_id 的 `load_env_cfg` 验证。P6a/P6d 源码未就位，脚本 fail-closed 列出具体缺口，不伪装可训。全程零训练启停、零写板、零 intent/torque，`ship_verdict=NOT_SHIPPABLE` 不变。
- **2026-12-19（用户质疑「起身走官方 ONNX 可行吗，它不是用 XL330 吗」）**：原 P2 把三个口径混写。一手核对后订正——① 92% 是官方 velstand 在 **XL330** rough+backlash 仿真的倒地恢复数，本板 hd1910 不可冒用（质疑成立）；② 独立 stand teacher `a481d9f2` 的 `training-request.json` 一手证明是 **HD1910 / BAM M6** sim plant（P=5 档、`hd1910_m6.json`、`task_adapter=hd1910-official0151`），**不是 XL330**；③ 该 ONNX 12-17 已装板、12-18 三次真机实测卡 `gz≈−0.55` 失败，头颈重校后未重测——P2 本质从「验证官方 ONNX」订正为「现场扶机重测 + 先确认 P=5→kp8 档位迁移」。证据：`.workbuddy/evidence/b-v60-patch-20261217/firmware/packaging/models/a481d9f2.../training-request.json`、12-18 头颈重校归纳文档 §3、12-18 三项能力深研 §6。
- **2026-12-19（用户「再查查，把能训但没训的都加到训练计划里」+「有问题查资料」）**：全量一手核对 backlog、archive 训练日志、LIVE 包任务表、决策契约、`logs/rsl_rl` run 目录后，订正三处并新增 P4：① 航向 A/B 不是没训——`training-pilot-20261211/train_tight.log` 完整训练 + `yaw-balance-20261218` 决定性负结论，属已证伪，从"排队"口径移除；② 起身 `model_3999`/地面拾取 `model_3999` 都训满，地面拾取评测工具 `tools/hd1910/eval_ground_pick.py` 已存在（P1 原没写全路径）；③ **真正"能训没训"只有 VelStand kp8 与 HD1910 遥操作 kp8**（LIVE 包有 cfg/入口、官方有对标、run 目录=0），从 P4「可选」升级为正式排期并带判据。扩展任务 roulade/spin/ball_kick/velocity_swizzle 虽有 cfg 但无入口/非目标，列"未评估"不进计划。低层重训经 `DECISION_LOWLEVEL_RETRAIN_DEFERRED` 冻结，不重挖成待办；📌 本条"roll 经 WITHDRAWN 撤销"表述有误，已在下文订正（用户 11-11 已拍板做轮滑版；`DECISION_XGODUCK_TASKS_WITHDRAWN` 只撤销「从 xgoduck 搬 roller_standup/sitstand 两任务」，非整条轮滑线）。执行纪律新增"开训前三查"防再次误判。证据：`docs/archive/03-training-log.md`、`.workbuddy/evidence/yaw-balance-20261218/summary.json`、`microduck-software/logs/rsl_rl`、`microduck-software/tools/hd1910/decision_contract.json`、`docs/sideline/microduck-DuckEMW二次扫描.md` §8。全程离线只读，零写板零 intent 零 torque 零训练启停，`ship_verdict=NOT_SHIPPABLE` 不变。
- **2026-12-19（用户追问「轮滑呢」）**：订正上条"roll 经 WITHDRAWN 撤销"的误导表述。一手证据：① `decision_contract.json:70-87` 的 `DECISION_XGODUCK_TASKS_WITHDRAWN` 只撤销「从 xgoduck 搬 `roller_standup`/`sitstand` 两任务」（带轮版专用、HD-1910 不适用；sitstand 是坐↔站非跌倒起身），**非撤销整条轮滑线**；且 11-11 部署链契约 §132 记录用户拍板「本项目也做轮滑版」。② 轮滑**训过且训满**：`logs/rsl_rl/microduck_roller_hd1910/2026-11-07_13-47-27_..._formal/` 有 `model_3999.pt`+onnx，13:47→17:40 exit 0 跑满 4000 iter（`long15000` run 只 model_0 是用户临时叫停，非欠训）。③ 已评测且被证伪：`out/measurements/eval_roller_formal.json` 一手显示我方重训 `fall_rate=0.8906`（官方 roller.onnx 基线 17.2%，差 ~5×）、`mean_glide_reward=0.0004`（没在滑）——推翻"HD-1910 专用重训超官方"假设（11-07 已记）。④ 真缺口是 `INCONCLUSIVE_ROLLER_POLICY`（`closure_contract.json` 第 7 条 UNVERIFIED / `--ship-gate` 必红）：轮滑件未打未装、`action_scale` 0.8 与 SSOT 1.0 冲突、`ROLLER_STAND_Z=0.138` 台架漂移、R17→V167 镜像加载/切换未上板验。⇒ 轮滑归「明确不做重训」+「硬件/部署门」，**不进训练计划**；`check_roller_policy.py --selftest` 27/27 通过仅离线结构、不翻绿。证据：`microduck-software/tools/hd1910/{decision_contract,roller_policy_contract}.json`、`docs/active/microduck-官方策略ONNX对照与缺口复核.md` §105-117、`docs/active/microduck-Studio借鉴与路①部署链线别契约-2026-11-11.md` §132/§148。零写板零 intent 零 torque，`ship_verdict=NOT_SHIPPABLE` 不变。
- **2026-12-19（用户「再查查其他训练」）**：全量铺开四个维度——`logs/rsl_rl` 28 个任务族 + 7 个 train 脚本 + LIVE 包 15 个 env_cfg + 板 `robot.skills`/官方 ONNX 清单——未发现新的"能训没训"主线，但订正 P4c 措辞：板实装 `roulade`/`kick_left`/`kick_right` skill（官方 XL330 ONNX），"非本项目目标能力"说法不准，改为"官方 XL330 跨 plant、无本板证据"；`testbench_env_cfg` 是 XL330 单自由度台架非整机能力。其余 run 族（velocity/velocity_hd1910/kp5/sympilot/smoke/vram_probe）均为已覆盖主线的分叉，无遗漏训练线。证据：`microduck-software/.venv-mjlab/.../tasks/*env_cfg.py`、`.workbuddy/evidence/board-online-reinspect-20261218/policy.txt`、`docs/active/microduck-官方策略ONNX对照与缺口复核.md` §清单。零写板零 intent 零 torque，`ship_verdict=NOT_SHIPPABLE` 不变。
- **2026-12-19（用户拍板「类似翻滚/踢球/台架，我觉得可以纳入训练计划」）**：把 P4c"不进计划"的扩展任务升级为正式排期 P5（roulade/ball_kick/spin/swizzle/testbench）。推翻原判据两条：① "无训练入口"不成立——`mjlab_microduck-0.1.0.dist-info/entry_points.txt:4` 有 `train = mjlab_microduck.train_cli:main` 通用 CLI，`tasks/__init__.py` 注册名齐（`Mjlab-Roulade/Spin/BallKick-Flat-MicroDuck`、`Mjlab-Velocity-Swizzle-MicroDuck`），run 目录=0 是"没训"非"训不了"；② "非本项目目标能力"不成立——板 `robot.skills` 实装 roulade/kick_left/kick_right。评测可复用 `tools/hd1910/eval_roller_onnx.py`（通用 `--task --onnx|--checkpoint`）；对标基线有官方 roulade/ball_kick ONNX 与社区 `hd1910_m6_roulade_11497.onnx`。新增共同前置（plant=hd1910_kp8 断言 + 冒烟 + ≥3seed）、五条分项判据、以及"官方 XL330 skill 跨 plant 不作本板证据 / 仿真不翻真机 / swizzle 不消轮滑硬件门"边界。第 0 段结论从"3 条 GPU 线"改为"4 类"。用户主动纳入、非凑数，但判决纪律不变。零写板零 intent 零 torque 零训练启停，`ship_verdict=NOT_SHIPPABLE` 不变。
- **2026-12-19（用户「再查查资料，有没有有意思的动作可以纳入训练计划」）**：联网一手查官方 `pollen-robotics/microduck_rl` 任务表（18 文件、与本地 LIVE 包一致无隐藏任务）、`Ley-WL/microduck-rl`、`Vottivott/microduck-playground` 全树，新增 P6 三档：A 档舞蹈 `Dance10`（Ley-WL `Mjlab-Dance10-Flat-MicroDuck-HD1910`，HD1910/P5/61维/823g 同线、v1–v4 四版 + v5 部署 230 试用但 `simulationAcceptance=false`；本鸭 LIVE 无此任务、run=0 ⇒ 移植后自训）；B 档 running/stilts/chimney/desk-climb/ladder（playground 有训练包但需高跷/烟囱/梯/桌硬件，先评估不排 GPU）；C 档 sprint/jump_step/simple_stairs（archive 旧 XL330 付费云线已判决：sprint plateau≤1.43、jump 五轮全 0、stairs 三臂败，只借教训不重挖）。本地已有 playground 三份副本（non-git 快照），dance10 无本地证据。证据：GitHub API 三仓 tree、`docs/dance10-training.md`（Ley-WL）、`docs/archive/03-training-log.md`。零写板零 intent 零 torque 零训练启停，`ship_verdict=NOT_SHIPPABLE` 不变。
- **2026-12-19（用户「舞蹈、冲刺、跳跃可以纳入计划」+「本地拉了十几个开源项目，多查查」）**：把 P6 三条候选升级为正式排期，并逐条翻本地已拉的十几仓（不再只靠联网）——订正上条 P6 两处误判：① `running` 原归"需硬件 B 档"错误——`.upstream/duckemw/pg_running_env_cfg.py` 与 `microduck-software/.upstream/playground/src/.../microduck_running_env_cfg.py` 一手证明是"从 velocity 派生、61D+14D+BAM、纯平地 forward-only、无额外硬件"的 HD1910 本线；`.upstream/duckemw/pg_running_policy_summary.md` 给出完整配方（iter 11,748→12,195、2.2m/s 目标实测 1.6873 m/s / 98.83% survival@1024env×10s、simulation-only 未真机验证）+ 评测器 `evaluate_running_checkpoint.py`。② `sprint`/`jump_step` 原归"旧线已判决 C 档"混淆了世界线——archive 是旧 XL330 付费云线；playground `long_jump_env_cfg.py`（平地立定跳、BAM/61D/全碰撞包络/v11 双脚规则）与 `platform_jump_env_cfg.py`（需跳台+gap 硬件）是 HD1910 新配方，本鸭 run=0。舞蹈补本地一手 `.upstream/duckemw/new/{dance_beats,dance_timeline}.py` + `dance_songs_click120.beats.json`（bpm=119.96、62 拍点、32s；是节拍数据非训练任务），Ley-WL dance10 仓本地未拉（仅联网 docs）。改写 P6 为 P6a/P6b/P6c 三条正式排期（各带做什么/判据/边界）、保留 stilts/chimney/desk-climb/ladder 为硬件候选、第 0 段结论同步。证据：`.upstream/duckemw/{pg_running_env_cfg.py,pg_running_policy_summary.md,new/dance_beats.py,new/dance_songs_click120.beats.json}`、`microduck-software/.upstream/playground/src/mjlab_microduck/tasks/{microduck_running,long_jump,platform_jump}_env_cfg.py`、`experiments/parkour/eval/long-jump.json`。全程离线只读，零写板零 intent 零 torque 零训练启停，`ship_verdict=NOT_SHIPPABLE` 不变。
- **2026-12-19（用户「本地拉了十几个开源项目，没其他能训练的了吗」）**：按"训练任务 × 仓"矩阵穷举本地全部约 25 仓（git 仓 + 非 git 快照），新增 §4.5 全仓训练任务穷举表。结论：**无新的 HD1910 kp8 本线"能训没训"遗漏**，P0–P6 已覆盖本线全部可训项。新扫出但排除的任务：① `mdlab/microduck_local` 有 airflip/backflip/headstand/dribble/gazewalk/imitate/poses 等翔实行为库，但全 XL330/BAM CPU 口径（`XL330_MAX_TORQUE`、"can't launch 800g"），跨 plant 不照搬；② `hd1910m` 的 step/sway/head_balance 是 M6/stock-XL330 消融，非 kp8；③ `xgoduck_tricks` 是 XgoDuck 另一构型；④ `playground` 的 basketball/butt_walk/long_stair/stilts 卡 microdock/硬件门；⑤ OpenOstr/Pixel/OpenServoSim/loco-diag/toddlerbot 是异构型或诊断仓。本鸭 run=0 交叉核对（11 个新任务全 0）成立但须叠加 plant 口径，除 basketball 外均跨 plant、basketball 卡硬件，故无一条升级。证据：各仓 `src/mjlab_microduck/tasks/*env_cfg.py`、`mdlab/.../behaviors/*.py`、`hd1910m/.../microduck_sway_env_cfg.py`、`xgoduck_rl_src/.../xgoduck_tricks_env_cfg.py`、`playground/.../microduck_basketball_env_cfg.py`、`microduck-software/logs/rsl_rl`。全程离线只读，零写板零 intent 零 torque 零训练启停，`ship_verdict=NOT_SHIPPABLE` 不变。
- **2026-12-19（用户「其他的口径的不能改成用 1910 训练吗」）**：新增 §4.6 跨 plant 迁移可行性。一手结论：① 能迁且有全套路——DuckBuddy 已把 walk/stand/sitstand/ground_pick/roulade 整套迁到 HD1910 M6 出 ONNX（`training/README.md` §71–77），范式见 `standup_and_roll_v2.py` 的 `HD1910-M6-P5810-StandUp-Limited (from 13995)`：换 M6 actuator + `LimitedAction` 14 轴限幅 + P5/8/10 分层 kp + load-sag DR + warm-start 重训；a481d9f2 亦 `task_adapter=hd1910-official0151`。② 三道门槛：结构/obs-act 契约须按 `plant_spec.py` KP5/KP8 重做（XL330 0.6405Nm vs HD1910 M6 STS3215 5.2155rad/s 限速）；P 档训练=部署（P8 sim 偏乐观 +5.4%）；物理可行性（mdlab `backflip.py` 明写 XL330 带不动 800g 腾空、只贴地翻滚，HD1910 无本板腾空实测）。③ 优先级：先收现成 HD1910 ONNX 做同 plant 评估 → 再迁贴地技巧 → 空翻/腾空类须先台架。不因本条改 P0–P6。证据：`.upstream/DuckBuddy/training/{README.md,r16_skills/standup_and_roll_v2.py,r16_skills/hl2915_d0_skills.py}`、`microduck-software/tools/hd1910/plant_spec.py`、`mdlab/.../bam_actuator.py:272` 与 `behaviors/{backflip,airflip}.py`。全程离线只读，零写板零 intent 零 torque 零训练启停，`ship_verdict=NOT_SHIPPABLE` 不变。
- **2026-12-19（用户「把刚才三类排除区再重新根据新条件过一遍」）**：新增 §4.7，用 §4.6 迁移新条件把 §4.5 三类排除区逐条重判，**只重判分类、不改 P0–P6 排期、未升任何项为 P7**。① 跨 plant 类拆开：`dribble/gazewalk/imitate/poses` 从"不进"升级为**可迁候选**（§4.6 优先级②，贴地、无腾空要求）；`getup/kick` 不新增（已训/已排期 + 有现成 HD1910 产物）；`airflip/backflip/headstand` **仍排除但理由改为物理门**（`backflip.py:8` "can't launch 800g"、其"后空翻"实为贴地翻滚，`airflip.py:12` 要求离地）；hd1910m step/sway/head_balance 条件可迁但最低优先（消融非能力）。② 硬件门类**订正 §4.5 判定理由**："卡硬件"只挡真机不挡仿真训练——`basketball` 是 61D+BAM 本线、球是仓内 asset `basketball.obj`、有 `finetune_basketball.py`/`eval_basketball_checkpoint.py` 全链、本鸭 run=0；`butt_walk/long_stair/ladder/chimney/stilt` 同理是 velocity recipe + 程序化几何，保持"硬件候选未纳入"是真机口径非训不了。③ 异构/假绿类仍排除但理由精确化：`xgoduck_tricks`/OpenOstr/Pixel/ToddlerBot 是**换本体**（§4.6 迁移只解决同构换执行器）、65D 是**观测契约假绿**（证据问题，迁移帮不了）。证据：`.upstream/duckemw/new/`、`playground/.../tasks/{microduck_basketball,long_stair,ladder,chimney,stilt}_env_cfg.py`、`mdlab/.../behaviors/*.py`、`DuckBuddy` 9 个 HD1910 迁移 ONNX。全程离线只读，零写板零 intent 零 torque 零训练启停，`ship_verdict=NOT_SHIPPABLE` 不变。
- **2026-12-19（用户「异构和HD1910没有本板台架证明能腾空，不能研究查资料吗，异构就不能改成适配本机的吗」）**：新增 §4.8，查本地台架/规格 + 联网一手，**撤回 §4.7 两条判据**：① "HD1910 不能腾空"错在把 XL330 天花板外推——HD-1910-C001 官方堵转 10kg·cm@6V≈0.98Nm（约 XL330 两倍）、同尺度 XL330 线 Happy Hop 有真机声称/视频（但非独立量化验证，见 §4.9 订正）；但完整站立空翻全行业 SIM ONLY（nocrab 模型卡 "pure standing backflip out of reach"、"Never run on a real robot"、头当弹簧落地 2.6g），playground long_jump 有完整 FLIGHT 相但只是 diagnostic、DuckBuddy 无 HD1910 跳跃产物 ⇒ 腾空改为"仿真可迁 + 真机 UNVERIFIED，须先台架实测 + 小跳先行"，不是物理证伪。② "XgoDuck 换本体不可迁"错在忽略同构——README "geometry and inertia differ from MicroDuck"、同 14 关节/61D/14D、`xgoduck_tricks_env_cfg.py` 有 XGODUCK_STAND_Z↔MICRODUCK_STAND_Z 换算 ⇒ 是近亲可适配，但受 `DECISION_XGODUCK_TASKS_WITHDRAWN` 约束需重新拍板；真异构 OP3/Pixel/ToddlerBot 仍排除。同步改写 §4.7 结论行、腾空行、异构行。证据：FTServo wiki HD-1910-C001、ROBOTIS e-Manual XL330、fanhao375 复刻执行器选型、HF `joanfox/microduck-happy-hop`/`nocrab/microduck-backflip`/`Lulzx`/`HannesVonEssen` 模型卡、playground `long_jump_mdp.py`/`experiments/parkour/eval`、`xgoduck_rl_src/README.md:3`、`xgoduck_tricks_env_cfg.py`。零写板零 intent 零 torque 零训练启停，`ship_verdict=NOT_SHIPPABLE` 不变。
- **2026-12-19（用户「joanfox/microduck-happy-hop 这个仓库可以深入研究一下」+「行不通要拿实质证据」）**：新增 §4.9，按固定 revision `c0447da...` 取证。订正 §4.8 的"35mm 真机已复验"过强表述：训练目标是 35mm/阈值 30mm，README 后续提交补了 Pollen 真机视频与 20ms delay 教训，但 manifest 仍 `sim-only-hardware-candidate`/`never tested on hardware`，uDuck registry 只认硬件声称不验行为，gnoejh CPU sim 只复现 7mm；结论改为"强真机先例 + 独立证据不足，不能先判不可能，也不能直接上板"。GitHub 侧确认它不是 GitHub 仓而是 HF 模型仓；官方 base `d424a0c` 未注册 HappyHop、搜不到 `bilateral_foot_clearance`，原 run 代码不可原样复现。把"原地垂直小跳 Happy Hop 类"加入 P6d，复用 `chenp9527/microduck-jump` 的 .pt/env_cfg/mdp/eval 与 `chelleboyer/microduck` 的 clearance/trunk-rise/FLIGHT_MIN_S 经验，但 XL330 权重不作 HD1910 warm-start。证据：HF API/README/manifest + 提交历史 + `policy.onnx` SHA-256、uDuck registry 报告、gnoejh vendored README、`chenp9527/microduck-jump` README/env_cfg/hop_mdp、`chelleboyer/microduck` prior-art-hop/env_cfg。零写板零 intent 零 torque 零训练启停，`ship_verdict=NOT_SHIPPABLE` 不变。

- **2026-12-19（用户「P6a 到 P6d 也按这个标准补脚本」）**：把 P6a/P6d 从 fail-closed 源码门升级到与 P6b/P6c 同级的"安装器 + 训练器 + 评测入口"。按"行不通要拿实质证据"先拉固定 commit 一手源码：`.upstream/Ley-WL-microduck-rl-4a4a34a`（`4a4a34a5ab0bbef5b9229e7759abdac8030a149d`，含 `docs/dance10-training.md`、`microduck_hd1910_dance_env_cfg.py`、`mdp.py:5430–5511` 五个 dance 符号、五个注册 task_id）与 `.upstream/chenp9527-microduck-jump-ace589e`（`ace589eadd1be6aed4e39a27d8bd8e275b2b9cfe`，含 `microduck_hop_env_cfg.py`/`hop_mdp.py`/`eval_hop_checkpoints.py`）。一手发现：LIVE 包缺 `hardware_profile.py`/`xgoduck_runtime_actions.py`/`FeetechBamActuatorCfg`，故**不照搬** Ley 的 stand base，改为在本机 velstand base 上接 dance 命令/奖励，plant 门仍 `hd1910_kp8/kp_fw=8`；LIVE 已有 `UniformPoseCommandCfg`/`head_pose_tracking`/`wrap_to_pi`/hop 所需全部 mdp 符号，故 hop 只需复制两个上游模块。新增 `install_p6a_dance.py`（追加 5 符号、注册 v1–v5，备份 `20261219_124831`）与 `install_p6d_hop.py`（复制 3 文件、注册 2 任务，备份 `20261219_124747`），均带装后 `load_env_cfg` 验证与失败回滚；两个上游 `.pt/.onnx` 一个都没装。P6d 本机变体把课程/评测钉在 **35mm**（不是上游自称物理不可达的 60mm），并把上游自己承认"税负 9% 未生效"的落地冲击权重从 `-0.15` 改 `-1.0`；保留双脚净力 + 躯干抬升防作弊门。`train_p6a_dance10.sh`/`train_p6d_happy_hop.sh` 升级为 `AUTO_INSTALL`+`SMOKE`+`DRY_RUN`+`SEEDS` 同标准，P6d 显式拒绝 `WARM_CKPT`；新增 `eval_hop_ready.py` 并把评测带改 25–35mm；修掉总检脚本"直接执行启动器"的隐患（强制 `DRY_RUN=1 AUTO_INSTALL=0`），并修掉 P6b/P6c 调用不存在的 `--check` 参数（此前被默认 `AUTO_INSTALL=1` 掩盖，总检用 `AUTO_INSTALL=0` 才暴露）。验证：语法全过、17 个 task_id `load_env_cfg` 全 OK、P6a/P6d dry-run 全绿、plant 仍 kp8。全程零训练启停、零写板、零 intent/torque，`ship_verdict=NOT_SHIPPABLE` 不变。

- **2026-12-19（用户「拿一条检索命令完整走一遍，看有没有漏」）**：按台账 `--describe training-ready-p6d` 打印的根目录命令实跑，暴露一个真漏项——`_lib.sh` 只在函数内部 `cd "$TR_ROOT"`，四个 P6 启动器与 `eval_ready.sh` 的安装器检查用相对路径 `tools/...`，从项目根执行时找不到 `install_p6d_hop.py`（RC=2）；此前测试都先 `cd microduck-software` 故未暴露。修法：`_lib.sh` source 时即 `cd "$TR_ROOT"`（从任意 cwd 启动都不破坏仓库相对路径，不污染 stdout），备份 `_lib.sh.bak-20261219_cwd`。复验：从项目根跑 P6a/P6b/P6c/P6d 四条 `DRY_RUN=1 SMOKE=1` 全 RC=0（plant=hd1910_kp8/kp_fw=8、零启训），`eval_ready.sh hop` 与 `preflight_all.sh` 从根执行同样通过。检索是 AND 匹配，"小跳 happy-hop 训练计划 plant门 kp8"多词交并集为空属设计行为，单词/双词均命中，非漏项。零训练启停零写板，`ship_verdict=NOT_SHIPPABLE` 不变。

---

## 6. 训练就绪脚本（2026-12-19，用户「把训练都做好直接能开的准备」）

目录：`microduck-software/tools/training_ready/`（13 个文件，详见该目录 README）。**默认不启动训练**，所有脚本只做只读预检，唯一写入是 `out/training_ready/` 下的 runmeta/日志/备份。2026-12-19 12:50 二次扩展后 P6a–P6d 四条全部达到"安装器 + 训练器 + 评测入口"同标准。

- **总检**：`bash tools/training_ready/preflight_all.sh` —— 报 plant（`detected=hd1910_kp8`/`kp_fw=8.0`）、CUDA、7 条 LIVE 任务、三个 P6 安装器、10 条 P6 task_id、启动器 dry-run（强制 `DRY_RUN=1 AUTO_INSTALL=0`，不会起 GPU 作业）、评测工具。
- **可直接起训（LIVE 已注册）**：`train_live_task.sh <TASK> [RUN_BASE]`，支持 `SMOKE=1`（64env×5iter）、`DRY_RUN=1`、`SEEDS="42 11 22"`、`ENVS/ITERS`、`WARM_CKPT`、`EXTRA_ARGS`。覆盖 P4a VelStand、P4b JoySmoothPD、P5a Roulade、P5b BallKick、P5c Spin、P5d Swizzle。Roulade 的 `--help` 是 tyro 格式化 bug，preflight 改用 `load_env_cfg`，不误判为坏入口。
- **P6b/P6c 移植即训**：`install_p6_tasks.py --check`（只读，默认 RC=1 表示未就绪）→ `--apply`（备份 LIVE mdp/`__init__.py`，只追加 playground 独有顶层符号，不覆盖 Joy 补丁，装后验 3 个 task_id，失败自动回滚）→ `train_p6b_running.sh` / `train_p6c_long_jump.sh`（默认 `AUTO_INSTALL=1`，`SEEDS=42 11 22`）。**本机已于 2026-12-19 12:38 实际 `--apply` 成功**：追加 52 个顶层符号（含修正漏掉的 `from types import SimpleNamespace as _WSimpleNamespace`，否则 `_bb_state` 定义期 NameError），注册 3 个 task_id，备份 `out/training_ready/backup/20261219_123825`；装后 10 个任务 id `load_env_cfg` 全 OK，`DRY_RUN=1` 的 P6b/P6c 预检全绿，未启训。P6b 固化 duckemw iter-12,195 配方（target 2.2/cap 2.4/stage 750/progress 5.0/sym 0/heading 0）；P6c 仅平地 LongJump，`platform_jump` 仍卡跳台硬件门不启动。
- **P6a/P6d 源码门已拆除（2026-12-19 12:47–12:50）**：拉取固定 commit 上游源码到 `.upstream/Ley-WL-microduck-rl-4a4a34a`（`4a4a34a5`）与 `.upstream/chenp9527-microduck-jump-ace589e`（`ace589e`）。`install_p6a_dance.py --apply` 追加 5 个 `duck_dance_*` 符号 + 注册 v1–v5 五个舞蹈任务（备份 `20261219_124831`）；`install_p6d_hop.py --apply` 复制 `hop_mdp.py`/上游 hop cfg + 本机 35mm 变体 + 注册两个 hop 任务（备份 `20261219_124747`）。本机 17 个 task_id `load_env_cfg` 全 OK，P6a/P6d `DRY_RUN=1 SMOKE=1` 预检全绿。P6a 默认训 v5 resilient（`DANCE_TASK` 可切 v1–v5）；P6d 默认训 `Mjlab-HD1910HappyHop-Flat-MicroDuck`（35mm、落地冲击权重 `-1.0`、双脚净力 + 躯干抬升门），上游 60mm 任务只作对照；P6d 显式拒绝任何 `WARM_CKPT`，XL330 `.pt/.onnx` 不做 HD1910 warm-start。
- **评测**：`eval_ready.sh {sym|ground_pick|tracking|joy|skills|running|hop} [args]` 封装已核过的真实 CLI 参数（Joy 512env/`feet_peak_m>8mm`、P5 `--seeds 3` + 负对照、P0 `gate_sym_pilot.py --audit`）；新增 `hop <run_dir>` 用上游 checkpoint 排序器，但把验收带改为 25–35mm，避免 2cm 抖动冒充成功。
- **边界**：P1/P2/P3/P5e 非 GPU 训练，不从本目录起；`ship_verdict=NOT_SHIPPABLE` 不变；仿真达标≠真机可用，真机仍须物理门 + 现场验证。
