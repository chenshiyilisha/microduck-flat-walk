# 训练效果不好：资料查证与根因对照（2026-12-25）

> 触发：S3V8 趴姿起身 6 类 0%、S4/S4B 坐→站 0%、S4c 站起后稳停 31.3° 前倾。
> 口径：①**源码事实**＝本地官方/本板源码；②**实机事实**＝fanhao 同硬件血缘实测记录；③**仿真现象**＝本板 1024×2000 评测；④**二手解读**＝社区文章，只作线索不作结论。
> 结论先行：**不是「调参不够」单一原因，而是 20× 样本量差 + 本板物理参数未闭合 + 官方已知的加性奖励妥协盆地三重叠加。** S4d 单变量正在验证第三项。

## 1. 样本量：本板探索档 vs 官方定稿档差 20×

| 项 | 官方 sitstand（`sitstand_policy.md:21,16,35`） | 本板 S4/S4c/S4d |
|---|---|---|
| envs × iters | **4096 × 10000** | **1024 × 2000** |
| 选点 | `model_2250.pt`（run 2761，`sitstand_policy.md:35`） | `model_1999.pt` |
| 有效样本量比 | 1 | **≈ 1/20** |

官方 `AGENTS.md:385` 一手原文：「curriculum-heavy recovery need 4000–6000」；`velstand_policy.md:52` v8a 起身修复 `qz5g3bwi @ 1750` 是从 v7 `j4i6yoq2 @ 1250` **plain resume** 续训而来，并非 2000 步从零；`velstand_policy.md:156` 还明确「Checkpoint choice: get-up reliability swings between checkpoints of this run」。
⇒ 当前 1024×2000 是配方探索档，绝不能把它当成「配方定稿失败」。

## 2. 物理参数未闭合（同硬件血缘一手）

fanhao `docs/HD-1910训练前数据清单.md:9-19`（实机事实/清单结论）：
> ⚠️ **几何、质量、惯量全部是 XL330 版的仿真值。** 换飞特之后至少四处不一样：单只质量 18 g→**21 g**（15 颗 +45 g）、外形 20×34×26→34×20×23、堵转力矩 @7.4V 0.6→**1.47 N·m**、减速比 320:1 / 回差 ≤0.5°。**装机后实称实量覆盖这里的数 —— 差多少就是重训的理由。**

本板训练侧 `microduck_constants.py:187-208`（源码事实）：`kp_fw=8.0`（官方 XL330 `kp_fw=200`，**25× 刚度差**），其余 `vin_range/delay 3–6` 沿用官方；`hd1910_bam_register` 用 `official_m6_stslaw.json`。质量/惯量/舵机外形/IMU 安装/MOUNT 仍为 XL330 仿真值（见项目铁律「几何套用边界」）。

fanhao `调试记录.md` 的三条同硬件实测（实机事实）与当前现象高度同构：
- **行 474**：BNO085 装歪前倾 8.5°、右倾 1.75°，模型「拼命往后救」；补 IMU 安装四元数后接管 70 s 没倒（倾斜 +0.2°）。⇒ **重力/姿态基准偏置会直接变成稳态倾角偏置**，与本板 S4c 31.3° 前倾、`head_stand` 从 HOME 也主动前倾 31.6° 同型。
- **行 499**：真机 D=20/40 而训练模型无 D → 颤 51%；改 D=0 后 4–8%，定 P3/D0/转矩 700。⇒ 固件 P/D/转矩限制与仿真 BAM 不一致是 HD-1910 已知 sim2real 缺口。
- **行 229**：整机 744 g、脚底前 34 mm / 后 20 mm，站姿重心投影余量仅 17 mm；「髋每多前倾 5°（踝反向 5° 保持脚平）脚尖余量 +5 mm」。⇒ 前倾在本板几何上还是**扩大支撑余量的省力稳态**，加性奖励稍弱就会停在那里。
- **行 442 / SOP 报告**：fanhao HOME 用 P5 软增益，膝盖塌 5–9°、机身前倾最多 17°；IMU 站 HOME 实测前倾 16.2°。⇒ 16–17° 前倾在同硬件上本就常见，31.3° 是进一步放大。

## 3. 官方已知的「加性奖励妥协盆地」（源码事实，直接命中 S4c）

`microduck_rl/AGENTS.md:317-319` 原文：
> **Multiplicative composites beat additive sums at goal states:** when an additive stack has a compromise basin (80% of every term via a lean), a product of Gaussians collapses on any single deficient factor — but pick stds wide enough that the CURRENT policy scores visibly, or the gradient is invisible and nothing changes.

本板 `microduck_sitstand_env_cfg.py:400-460`：
- 加性项 `upright_while_tall` 官方权重 1.5、`upright_linear` 2.5；`mdp.py:2772-2804` `upright = 1 − 2(qx²+qy²)` 是**线性 cos(tilt)**，31.3° 仍拿 `cos 31.3° ≈ 0.855`，几乎不痛；
- 乘积项 `posture_composite` 权重 3.0，但 `upright_std=0.40`（≈23° 有效），31.3°=0.546 rad 时因子 `exp(−0.5·(0.546/0.40)²) ≈ 0.395`，仍留 40% 分数；
- 官方 `sitstand_policy.md:25` 自己也记录过初版「stays leaned ~30° in the sit pose and the neck servo overloads」，后靠 `neck_strain_leaned`（−0.5，仅后倾域生效）与课程修复；本板 31.3° 是**前倾**，该惩罚不覆盖。

⇒ S4d 把 `upright_while_tall` 1.5→6.0 是在加性栈里加码，方向对（同官方 2026-07 pitch-vs-speed 把 `upright` 1.0→2.0、std² 0.1→0.05，见二手 `damodev.csdn.net/6aa3bab561de6467390e8d38.html`，需一手复核），但若仍压不住，下一单变量应是**收紧 `posture_composite` 的 `upright_std`**（0.40→0.25），而不是继续堆加性权重或堆步数。

## 4. S3 起身 0%：官方 v8a 机制在本板失效

`velstand_policy.md:234-248`（源码事实）：官方 v7 stand teacher 存在 attractor，「Masking only the head obs made it worse (`rj_fu` 73→55%)；**zeroing ALL joint obs above 75° tilt rescues 93–100% of every family**」，即 v8a `ENABLE_JOINT_MASKED_TEACHER` + `ENABLE_WIDE_SPAWNS`。

本板 `md_standup_rise_probe.py --mask-joints`（复用训练同款 `distill.py` 的 `fallen_mask_from_obs`+`expert_input`，65D `JOINT_BLOCKS=6:51`）闭环喂 S2 教师：6 类趴姿**仍 0%**，face-up `never_rose` 3.12%→96.88%。
⇒ 官方 v8a 的观测域开关解决不了本板问题；结合 §1（S2 仅 1024×9750 vs 官方 stand teacher `69u48n8l @ 9750` 4096 envs）、§2（物理参数未闭合），根因在**本板 S2 起身教师本身没学到起身**，需另立 S2b（分层课程 / FACE_UP 引入 / 补齐实测物理参数），不是 S3 学生步数问题。

## 5. 社区外部资料（线索，未改动结论）

- `microduck.homes/how-to-train-microduck`：官方训练指南强调「one change at a time」「watch replays, not just numbers」「first custom policy is days-to-weeks」——与本轮单变量纪律一致。
- GitCode 博客 `606ba76d7631ea3659c9bfeacc1bf8e1`（二手，解读 XL330 `gain_limp=50` / `gain_normal=200` 的运行时恢复域）：训练只给「静止、姿态已知」的起身发奖，动态跌落要先 limp→posing 搬回奖励域；本板 kp8 且物理参数未闭合，等效常态处于奖励域边界。不可直接当本板结论。

## 6. 当前验证与下一步判据

- S4d（`upright_while_tall=6.0`）后台运行中，状态 `.workbuddy/evidence/official_stack_s4d_state.json`；完成后用 `md_sitstand_z_diag.py` 拆 `z/tilt` 轨迹（**禁止只看合取 `standing at end %`**，错误126）。
- 若 tilt p50 降到 <15° 且 `standing at end >0%` → 第 3 项成立，按官方定稿档放大 envs/iters 复训。
- 若 tilt 仍 >25° → 下一单变量收紧 `posture_composite.upright_std` 0.40→0.25（乘积型），并同步核对 `dof_pos_limits=-0.28` 的顶限位关节（`AGENTS.md:322-324`：low-kp 需要超调，stock limit 只 fire 最后 7.5%）。
- 全程零板写入；`autonomous=false`、`ship_verdict=NOT_SHIPPABLE` 不变。

## 7. 补充查证（2026-12-25 11:2x）：哪些已闭合、哪些仍要查

### 已闭合，不必再查
- **fanhao 没有 HD-1910 起身 RL 配方**：`fanhao375/microduck-replica/software/training/README.md` 一手明写「采用 LuwuDynamics 公开的 1910 BAM M6 参数……**参数不是本项目自行辨识的结果**」「当前是仿真接入基线，**尚无本机实测通过的走路策略**，质量惯量仍沿用原版 Microduck 仿真值」；任务入口仅 `Mjlab-Velocity-Flat/Rough-MicroDuck-HD1910` 两个（无 StandUp/SitStand/VelStand），`kp_fw=5`、电压域 7.4–8.0 V。首页展示的「前滚翻起身」属动作库关键帧动作包，不是自训起身策略。⇒ 别再在 fanhao 仓找现成起身配方。
- **本板 BAM 参数源已确认是飞特官方，不是陆吾**：`microduck-software/tools/bam_params/hd1910/official_m6_stslaw.json` 的 `R=2.9665 Ω`、`kt=0.5645` 与飞特 `ftservo/ftservo-bam` 7.4V 辨识一致（陆吾 R=4.91 Ω）；SSOT `microduck-最优方案…:429` 亦写「训练 json 本来就是 `ftservo_official_m6`（vin 7.4）口径」。不需换参数源。
- **训练 kp_fw=8 与真机现行增益对齐**：SSOT `:366-368` 一手 `[policy] gain=200`（不是寄存器 P）+ `reg50=clamp(round(gain×position_kp/200),1,254)` 由 robotd 每次启动重写；现行部署 `position_kp=16` → `reg50=16`（P8），与训练 `kp_fw=8.0` 对齐；`board_acceptance_contract.json:334` 的「弃 kp_fw=8、定 P5/D0/转矩1000」是旧订正⑬口径，**不能据它判失配**。板在线读 reg50 作最终闭合。

### 仍值得查：S2b 起身教师配方（本次已查清一手，可直接执行）
- 本板 `microduck_standup_env_cfg.py` 与官方 `microduck_rl` **仅差 2 行**（`hd1910_rough_hardening`），故 S2 环境不是 0% 的根因。
- 关键一手参数：`:94 STAND_Z=0.115`（官方实测自然站立平衡，曾设 0.120 高 5 mm 逼出后仰妥协——本板 S4c 的 `z=0.1125` 已在此平衡附近）；`:866-875 ground_state_mix` 课程 `face_up_prob` 0→0.10(iter600)→0.25(1500)→0.35(2500)；`:383-390` `arrival_damping`/attempt-tax 从 **iter 3000** 才引入（发现阶段开任何尝试税都让「不动」获胜）；`:492-494` 若 recovery 冻结，先 `body_ang_vel` 减半到 −0.025，再放松 `action_rate` 末端到 −0.6。
- 官方 `roller_standup_policy_summary.md:66`：**只有 iter 4000 之后的 checkpoint 才是 sim2real 候选**；`:86` 官方起身任务 4096×15000。
- ⇒ S2b 若要重训起身教师，应上 **4096 envs × ≥4000 iters**（不是 1024×2000 探索档），且先查 face_down/face_up 分项恢复率再动奖励；此线独立于 S4d/S4e。

### 唯一剩余资料缺口 → 已于 2026-12-25 11:4x 查证闭合
- **坐后倒 ID30 / `neck_pitch` OVERLOAD 真因**（真机 tilt 2.31°→70.91°，加固已证伪）：四路一手交叉与证伪清单、control.69 head clamp 覆盖边界、与 S4c/S4e 仿真坐姿同型性比对，见 `docs/active/microduck-坐后倒ID30与neck_pitch-OVERLOAD真因查证-2026-12-25.md`。结论＝动态头部动作触发躯干后掀 → 后仰区 ID30 悬臂扭矩超限（静态重力单独不足、头颈单独拖不倒机身）；真机逐帧 ID30 配对与头部称重仍待板/定版策略，属实验缺口非资料缺口。
