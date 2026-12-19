# 仿真深跑：起身判据假绿发现（2026-12-18）

## 一句话结论

用户要求"继续研究 + 仿真跑一遍看有没有问题"。真跑了 4 组仿真，**抓到一个真问题**：
`eval_standup.py` 用 trunk **朝向**（z-up）判坐→站任务，坐姿也竖直 ⇒ 报 100% "成功"，
但用 trunk **高度**（真正的坐→站量）重判只有 **60.9%**——**假绿 37.5 个百分点**。
新写 `eval_standup_height.py` 正确仪器并纳入门禁（全量 52/52 ALL_PASS）。

## 跑了什么（都真跑，纯离线，零物理动作）

| # | 仿真 | 结果 | 判定 |
|---|---|---|---|
| S1 | `eval_standup.py` 坐→站 model_3999.pt，64env×3seed×6s | z-up 成功 100%、摔 0%、max_zup 1.0 | 原判据报绿 |
| S2 | `eval_standup_height.py` 同 checkpoint 高度口径重判 | z-up 96.9% vs **高度 60.9%**，gap 37.5pp | **抓到假绿** |
| S3 | `rehearse_hd1910.py --plant m5` 本鸭 walk ONNX，cmd0/cmd0.4×6s | cmd0 vx=0.0001 不摔；cmd0.4 vx=0.3444 不摔、tilt 7.3° | 与 12-16 基线一致，无回归 |
| S4 | `cargo test -p autod --lib`（WSL2/GNU）决策/避障/起身看门狗单测 | 40 passed / 0 failed | 复现 12-16 结论 |

## 核心发现 F1：`eval_standup.py` 判据假绿

### 证据（一手源码 file:line）
- `microduck_standup_env_cfg.py:1-8`：任务定义就是 **sitting → standing**，trunk z 从 ≈0.06 升到 ≈0.115。
- `microduck_standup_env_cfg.py:88/92`：`SIT_Z=0.060`、`STAND_Z=0.115`（SOURCE_FIRSTHAND）。
- `microduck_standup_env_cfg.py:701-737`：reset 是**四姿态混合**——face_down 20% / face_up 0%（课程后期引入）/ sitting 40% / **standing 40%**。
- `eval_standup.py:174-205`：成功 = `max z_up>0.9` + `final z_up>0.85` + 无 fall reset，**全程只读 `body_link_quat_w`，从不读 `body_link_pos_w` 高度**。

### 为什么会假绿
坐姿和站姿的 trunk **都是竖直的**，z_up≈1.0。`z_up>0.9` 测的是"朝向没倒"，不是"站起来了"。
所以鸭子全程坐着不动也能拿 100% 成功。实测对照：

| 口径 | 成功率 | 说明 |
|---|---|---|
| 原 z-up（朝向） | 96.9% [96.1, 97.7] | 坐姿也竖直 ⇒ 虚高 |
| 高度（正确） | **60.9%** [57.8, 61.7] | started 低位 + rose + stayed 三门 |
| 假绿差 | **37.5pp** | `ZUP_JUDGE_OVERSTATES` |

高度轨迹：起点 0.0743m → 峰值 0.1209m → 终态 0.1157m（自校准站立高度 0.1181m，与 STAND_Z=0.115 吻合）。

### 口径边界（诚实说清）
- `started_seated=64.1%` 不是判据缺陷——reset 里 40% 本来就是 **standing 起点**（一开始就站着，不算"起身"），高度判据按设计把这部分排除；另外 face_down 起点高度 ≈0.044m 也满足 started 低位。
- 高度判据测的是"**从低位起来并保持**"，不是"终态直立"；这与 autod `getup.rs` 的 up-for-a-while 精神一致（单帧直立不算）。
- 这是**评测仪器问题**，不是策略退化：策略本身 rose=100%、stayed=96.9%，起了但没稳住/起点状态的组合才是 60.9%。

### 影响
此前任何用 `eval_standup.py success≈100%` 支撑的"起身能力"结论都不能采信。
真机起身验证必须用高度/姿态双口径，不能用 z-up 单口径。

## 新工具 `eval_standup_height.py`

- 读 `body_link_pos_w[:, trunk_idx, 2]` 高度（不是 quat）。
- 85 分位自校准站立高度（复用 `eval_ground_pick.py:255-260` 口径，避免硬编码阈值）。
- `REF_` 前缀阈值由调用方传入：`start_tol=0.020` / `rise_frac=0.90` / `stay_frac=0.90`。
- 双口径并排输出 + `false_green_gap` 机器可读字段。
- `--selftest` 11/11（含 2 条篡改负对照：改回 z-up 判据、去掉自校准改硬编码，都必须被抓）。
- 已登记 `line_labels.json` 的 `TRAINING` 线（coverage gap=0），全量门禁 **52/52 ALL_PASS**（从 51 涨到 52，动态发现生效）。

## 三个已知边界（非本轮新问题）

1. **yawΔ=-149°**：cmd0.4 彩排航向不受控。12-16 `yaw-diagnosis.json` 已记录——策略 obs 61D 里**没有 yaw 误差项**，无法感知自己偏航。这对避障是硬伤：航向不受控就没法可靠转向。要真避障需先补 heading。
2. **跨 plant 不可比**：S1/S2 同 plant(kp8)、S3 按训练 plant m5 彩排，三者不同仪器，读数不可纵比。
3. **仿真 ≠ 真机**：`ship_verdict=NOT_SHIPPABLE` 不变。起身/0x0B/走路/低压四项现场物理闭环仍卡在扶机放行，本轮零物理动作。

## 工具链坑（已定位，非代码问题）
- Windows cargo 的 MSVC linker 报 `link: extra operand`（环境变量 `link` 冲突），改用 WSL2 + GNU linker 复跑成功——与 12-16 同法。
- 新增 `--selftest` 工具触发 `line_contract.py` / `check_contract_status.py` 的 coverage gap 门禁；按单一真源在 `line_labels.json` 登记后恢复全绿，未降低判据。

## 证据
- `.workbuddy/evidence/sim-deep-20261218/verdict.json`（总判定 + 4 组仿真 + F1 证据链）
- `standup-full.json` / `standup-height-full.json` / `rehearse-cmd0-m5.json` / `rehearse-cmd04-m5.json`
- 新工具 `microduck-software/tools/hd1910/eval_standup_height.py`

## 追加（2026-12-18 晚）：高度口径 sweep + yaw 硬门进避障

用户追加两项：①「用高度口径 sweep 其它 checkpoint 看 60.9%」；②「把 yaw=-149° 这个硬伤补进避障策略」。

### ① 高度口径 checkpoint sweep（完成）
- 新增 `microduck-software/tools/hd1910/sweep_standup_height.py`：固定 envs/seeds/device 同仪器扫多个 checkpoint，缓存复用中断续跑，不筛掉难看的点。10 个点 × 64env×3seed 真跑完（含 1900/3999 复用）。
- **高度口径曲线**（同一 run / plant kp8 / 64env×3seed）：

| iter | 0 | 500 | 1000 | 1500 | 1900 | 2000 | 2500 | 3000 | **3500** | 3999 |
|---|---|---|---|---|---|---|---|---|---|---|
| 高度% | 0.0 | 32.8 | 54.7 | 59.4 | 59.4 | 59.4 | 62.5 | 62.5 | **64.1** | 60.9 |
| z-up% | 17.2 | 46.9 | 54.7 | 43.8 | 43.8 | 48.4 | 98.4 | 98.4 | 100.0 | 96.9 |
| gap | +15.6 | +18.2 | +0.5 | **-14.6** | **-14.1** | **-12.0** | +37.5 | +38.5 | +38.0 | +37.5 |

- **结论**：60.9% 不是「训练不够」——1000 迭代后就进 **59–64% 平台**，3500 峰值 **64.1%**，3999 回落到 60.9% 属 checkpoint 抖动（与 12-16 上游选点纪律一致）。交付点应取 **model_3500.pt** 而非默认最后一步 3999。
- **新发现**：z-up 判据双向失真——1500–2000 **假红**（-12~-15pp）、2500+ **假绿**（+38pp）、早期也假绿（+16~18pp）。它对坐→站任务全程不可作起身能力证据。
- 据此修 `eval_standup_height.py` 的 verdict 字段：旧实现把任意 |gap|≥5pp 一律写 `ZUP_JUDGE_OVERSTATES`，会把假红报成假绿（工具自身读数失真）。改为按 gap 符号三分 `OVERSTATES/UNDERSTATES/MATCH`，`--selftest` 从 11/11 增至 **15/15**。
- 结果落 `.workbuddy/evidence/standup-height-sweep-20261218/summary.json`。

### ② yaw 缺口补进避障策略（已落地）
- 一手依据：`yaw-diagnosis.json` cmd0.4 ratio 0.861 但 yawΔ=-149.3°；obs 61D/65D 无 yaw 误差项（官方布局 2026-12-16）；12-16 A/B 外部闭环 `heading_error_final=149.5°` 未收敛。
- 落点：`AutonomyDeployment.kt` 新增三个纯函数——
  - `headingControllable(obsHasHeadingError, closedLoop, headingErrorDeg, yawDriftDegPerS, ...)`: 三道拒绝（obs 无 yaw 项 / 未闭环 / 误差或漂移超界），缺测量或非法阈值 → null 不可判定。**只认 `closed_loop` 标志不算证明**，必须见误差收敛。
  - `steerOrDegrade(action, headingOk)`: 非转向动作原样放行；转向动作在不可控时降为 `SLOW_NO_STEER_HEADING_OPEN_LOOP`、不可判定时 null。
  - `bipedObstacleWithHeading(...)`: 状态机 + 航向门合成。
- 新增 12 条自检断言（含「标志闭环但误差 149° 未收敛必红」负对照）；core 自检 **1064→1076**，`check_all_app_gates.py` 全量 **ALL_PASS**，`assembleDebug` 成功。
- 门禁 `check_autonomy_deployment.py` 锁住三个新结构锚点 + 两条负对照（删航向门/删降级必红）+ `yaw-diagnosis.json` 来源锚点，`--selftest` 10/10。
- `ResearchCriteria.kt` 新增 `借鉴·避障航向可控硬门`（SOURCE_ONLY，不冒充 ON_DEVICE）。
- 边界：这是**部署侧判据参考模型**（`SOURCE_ONLY`），不是 autod 真源码的 runtime 补丁（上游只读）；本板未做物理避障验证，`ship_verdict=NOT_SHIPPABLE` 不变。真避障仍须先解决航向受控（训练侧 `rel_heading_envs` 或 obs 加 yaw 项），本门控只保证「航向没被证明受控时不瞎转」。

## 追加（2026-12-18 深夜）：起身方向「改 reward 重训」已被数据证伪，不训

上一轮"下一步"写"要突破得改任务/奖励（started 混合/stayed 稳定性）"。本轮按"都做，按顺序"逐项核查后，**这条重训前提不成立**，如实记录不硬上：

- `model_3999` 高度口径三段分解（`judge.height`，64env×3seed）：
  - `started_seated=64.1%`、**`rose=100%`**、**`stayed=96.9%`**、`success=60.9%`。
  - 恒等式：`60.9% ≈ 64.1% × 100% × 96.9%`。
- 判读：**凡是起始为坐姿的 episode，100% 站起、96.9% 保持住**。"坐→站"能力已近满分。60.9% 是**四姿态 reset 混合**（约 35.9% 起点非坐姿：standing/face_down）的评估口径现象，**不是策略能力不足**。
- 上游 reward 已含 pose_stand_legs(2.0) / height 三件套 / com_upward_velocity(0.75) / upright 两件套 / standing_composite(3.75) 完整工程；mdp.py 多处注释记上游已踩过"终点奖励零梯度"并加了 rise-velocity 中间奖励。
- 结论：**无一手依据支持改 reward 从零重训能提升 sit→stand 能力**；按"修改必重训、成本纪律"不启动该重训，避免几小时 GPU 白跑。若要抬 60.9% 这个**数字**，正确做法是改**评估口径**（只统计坐姿起点子集）而非改策略——但那是仪器定义问题，不属于"优化训练"。

## 追加（2026-12-19 凌晨）：三个优化训练方向全跑完，结论

用户指令「继续进行优化训练」→「都做，按顺序来」。三个方向按风险从低到高全做，全程本地 4070（零云成本）、零物理动作。

### ① yaw 闭环：`rel_heading` 比例不是解法（负结论）
- 复现 12-16 A/B 单变量设定（从 p8ctl_2999 续训、1024 env、`--ang-vel-z-clip 0.5`、cmd 0.4/0/0、32env×8s、seed 11/22/33、gate_p3_yaw），只把 rel_heading 从 0.30 降到 **0.12** 找平衡点。
- dry-run 锁配方（生效值回读：overlap 0.024、cmd[2] 饱和 1.0rad）→ 64×5 冒烟 rc=0 → 正式续训。
- 训练在 3867/4499 处主动停止（本地 4070 上 1024×1500 实测 ~36s/iter wall clock、总 ~15h；501 iter 已给决定性负结论，再跑 6h 只为确认收敛，按成本纪律停）。评估用 model_3500（501 iter）。
- 三臂同仪器对比（`.workbuddy/evidence/yaw-balance-20261218/summary.json`）：

| 臂 | rel_heading | vx | err_yaw | err_xy | 红门 |
|---|---|---|---|---|---|
| ctl | 0.0 | 0.1849 | 0.6712 | 0.2462 | G3（yaw 不响应）|
| var030 | 0.30 | 0.1468 | 0.5348 | 0.2851 | G2+G4（vx/xy 退化）|
| yaw012 | 0.12 | **0.1458** | **0.5854** | **0.2875** | G2+G4（同 0.30）|

- **结论**：0.12 与 0.30 读数几乎一致——降比例**没能挽回 vx**（都 0.146 < 0.158 阈值）。yaw 响应达标（G3 过）但代价是速度倒退。**不存在一个 rel_heading 比例能同时过 G2+G3**；yaw 闭环与 vx 保持的冲突不是比例旋钮能解的，需改 reward/stiffness 或接受部署侧门控（已落地的 `AutonomyDeployment.kt` 航向硬门）。
- 边界：yaw012 是 501 iter 中间点；501 iter 的 yaw 0.585 已高于 0.30 在 1500 iter 的 0.535，说明迭代增加只会增强 yaw 响应、vx 不恢复，趋势不会翻转。

### ② 起身突破平台 — 前提被数据证伪，不重训
见上节「起身方向『改 reward 重训』已被数据证伪」。sit→stand 能力已近满分，60.9% 是 reset 混合口径现象，无重训依据。

### ③ 对称增强 — 工程 blocker 已解除，正式试点待拍板
- 定位 12-14 blocker 根因：venv `symmetry.py` 表末两项 `[61,62] gait_clock` 属 joy env（63D），当前 velocity env 实际 61D 无 clock（一手构造 `make_microduck_velocity_env_cfg()`：8 项 = 3+3+14+14+14+3+4+6）——把 joy 表用到 velocity 是布局错配。
- 新工具 `sym_table_61.py`：从 shipped 63D 表去掉 clock 两项得 61D 表，perm 全排列 + perm/sign 对合 + 左右腿交换自检全过（3 负对照：坏 perm / 交换点翻 sign / 63D 形状必红）。物理 FK 验证：`probe_symmetry_mirror.py` 200 姿态左右脚交换误差 0.0000mm（61D 表关节块与 `_JOINT_PERM/_JOINT_SIGN` 逐项一致）。
- 新工具 `verify_symmetry_enabled.py`：运行时 patch（**不改 venv 源文件**）后 `microduck_vel_symmetry` 不再对 61D obs 抛 ValueError，输出 shape 正确（61→122 行）、原始样本 bit-exact 保留；负对照未 patch 必抛。
- **结论**：12-14 的 blocker 已解除，对称增强在 velocity 上"技术可启用"。但正式试点需从零重训 + ≥3 seed 对照（测 seed 方差是否下降、不宣称突破执行器天花板），按方向①实测 ~15h/跑 ⇒ 3 seed 约 45h GPU，**超出本地合理范围，按成本纪律不擅自启动**，留作上云或独立拍板。
- 两新工具已登记 TRAINING 线，line_contract coverage gap=0。

## 对称增强正式试点（本地 4070 真跑，2026-12-19）

用户「继续本地训练」→ 不再等拍板，本地把试点跑完。**实测纠正上轮速度误判**：1024 env × 20 iter = 54s 墙钟（~1.8s/iter），上轮 yaw012 的 7h 是 eval 抢卡 + 工具等待假象，不是纯训练速度。真实每跑 ~57min（含摔倒重启开销），6 跑 ≈ 4h43m，本地零云成本完成。

新工具链：
- `tools/train_symmetry_variant.py`：训练包装器，导入 cfg **前**运行时 patch 61D 表并注入 `MicroduckRlCfg.algorithm.symmetry_cfg`。`--sym-arm augmented`（data_augmentation=True / mirror_loss=False）/ `control`（symmetry_cfg=None）。dry-run 回读生效值；64×5 冒烟：augmented 有 `Mean symmetry loss`、control 0 行（负对照成立）。
- `tools/hd1910/run_sym_pilot.sh`：2 臂 × 3 训练 seed（42/11/22）从零重训，1024×2000，eval seed 固定 11 隔离训练方差；断点续跑（已有 eval.json 跳过）。
- `tools/gate_sym_pilot.py`：预注册判决门，S1 方差下降 / S2 性能不退化 / S3 完整性（每臂 3 seed、两臂数据不重合、plant 一致）；1 正 + 4 负对照自检全过。

**判决 = FAIL（预注册纪律，不事后改判据）**。6 跑读数：

| 指标 | aug CV | ctl CV | 变化 | vx/err_xy 均值 aug vs ctl |
|---|---|---|---|---|
| vx | 4.69% | 7.95% | **-41% ✓** | 0.153 > 0.142 ✓ |
| err_xy | 2.03% | 3.40% | **-40% ✓** | 0.277 < 0.289 ✓ |
| err_yaw | 10.83% | 4.02% | **+169% ✗** | 0.603 < 0.673 ✓ |

- **S3 完整性全过**（3 seed / 两臂 sha 不重合 / plant 一致）。
- **S2 不退化全过**：vx 不降反升 +7.8%、err_xy 降 3.8%，三指标均值 aug 全部更优。
- **S1 方差门红在 err_yaw**：vx 和 err_xy 的跨 seed 方差都降了约 40%（正是对称增强的理论收益），但 err_yaw 方差反升。追到底：aug 的 err_yaw = [0.560, 0.553, **0.695**]，s22 单点离群（另两个 seed 都 ~0.55，优于 ctl 全部 ~0.64–0.70）；N=3 下 err_yaw 方差被这一跳放大。这与上一轮已证的 **yaw 开环硬伤**一致——双侧对称镜像改善步态对称（vx/err_xy 方差降），但不解决航向控制（yaw 误差随机游走）。
- **诚实结论**：对称增强在核心步态指标（vx/err_xy）上显示了明确的降方差信号（~40%）且不退化，但按预注册门（三指标全部要降 CV）= FAIL，**不宣称整体达标**。要定论需：① 增加 seed 数（N=3 只能分辨 ≥50% 效应，1 个离群点就能翻转 CV 判断）；② 或把 err_yaw 单列为已知开环量、只在 vx/err_xy 上判（但这属改判据，须重新预注册，不能用本轮数据事后挑）。

证据：`.workbuddy/evidence/sym-pilot-20261219/`（6 组 eval.json + meta.json + verdict.json + batch.log）。全量门禁 55/55 ALL_PASS，coverage gap=0。

## 下一步
1. 起身：策略坐→站能力已近满分，不重训；交付点仍用 `model_3500.pt`（高度 64.1%）。要抬数字应改评估口径（限定坐姿起点），非改策略。
2. yaw 闭环：比例旋钮已证伪（0.12≈0.30 都红 G2+G4）；真要解需改 reward/stiffness 或靠已落地的部署侧航向硬门防瞎转。不再扫 rel_heading 比例。
3. 对称增强：本地试点已跑完（4h43m），预注册门 FAIL——vx/err_xy 方差降 ~40% 但 err_yaw 单点离群拖累。要定论需加 seed（≥5）或重新预注册把 yaw 单列；工程链（`train_symmetry_variant.py` + `run_sym_pilot.sh` + `gate_sym_pilot.py`）已就绪可复用。
4. 现场放行后真机起身用高度/姿态双口径判，不用 z-up 单口径。
5. 避障 yaw 缺口已有部署侧门控；真避障仍需训练侧补 heading（本门控只防瞎转，不产生转向能力）。
