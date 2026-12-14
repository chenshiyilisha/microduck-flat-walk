# 训练侧优化机会：对称性增强可行性一手审计（2026-12-14）

> 用户诉求：「再看看训练方面有什么可以优化完善的，查查具身智能训练相关的资料」。
> 方法：多源一手检索（上游 develop 源码 + rsl_rl main 源码 + 2026 论文 + 上游 AGENTS.md playbook）+ 本地训练侧判据/文档盘点 + 离线真验证。所有结论带一手来源与查证日期，分层标注 A（源码/实测）/ B（论文/二手），查不到写 UNVERIFIED。
> **全程离线：零板写、零 intent、零 torque、零重训、零刷机。** `ship_verdict=NOT_SHIPPABLE` 不变。

---

## 0. 一句话结论

训练侧**软件调参已在之前被自有判据证伪到物理天花板**（std/命令窗口/奖励形状/命令分布→gain 崩塌或执行器带宽卡死，见 `microduck-训练杠杆深研-2026-12-12.md`）；本轮查遍 2026 一手资料后，唯一**现成、未启用、且命中本项目「跨 seed gain 漂移 Δ~0.05 / 单 seed 阈值边界假象」痛点**的训练杠杆，是上游 `microduck_rl` 的 **bilateral symmetry augmentation（左右对称数据增强）**。
它已在源码实现、65D 表刚于 2026-12 迁移完成且**经本轮离线验证完全自洽**，但源码自承 `no env had symmetry enabled` ——是一段**从没人开启过的现成能力**。ICRA 2024 一手论文证明数据增强比 mirror loss 更有效、回报更高、seed 间波动更小。据此本轮做成**启用前可行性判据**（`md_training_symmetry_feasibility_judge.py`，7/7 自检 + 26/26 真判 + 全负对照翻红），并明确：**启用与重训需独立拍板，本轮不宣称任何提增益。**

---

## 1. 一手资料清单（查证日期 2026-12-14）

| # | 来源 | 类型 | 关键结论 | 档 |
|---|------|------|---------|----|
| S1 | `pollen-robotics/microduck_rl@develop` AGENTS.md（raw.githubusercontent.com 抓取） | 官方仓库 playbook | 36 条训练硬规则；smoke test 64env×5iter 抓 95% 配置错；obs 65D(51+13+1)/15 action；`zero_command_prob` 显式训零命令；rare command 要 explicit bucket；reward weight curriculum 是 step function；BAM friction 走 `friction_scale` 非 `dof_frictionloss`；fail 先 headless eval checkpoint 再改 reward | A |
| S2 | 同上 `src/mjlab_microduck/layout.py`（curl 留档 sha `2cc025c2…`） | 一手源码 | 65D actor obs = ang_vel3+gravity3+joint_pos15+joint_vel15+last_action15+twist3+head_pose4+body_pose6+mouth1；关节 0-4 左腿/5-8 颈头/9 mouth/10-14 右腿；`LAYOUT_NAME="mouth-v1"` | A |
| S3 | 同上 `src/mjlab_microduck/tasks/symmetry.py`（curl 留档 sha `4e9633dc…`） | 一手源码 | 2026-12 表迁到 65D（从 61D）；表由 layout.py 构建；mouth sagittal 固定不变号；`SYMMETRY_CFG={use_data_augmentation:False, use_mirror_loss:True, mirror_loss_coeff:0.5}`；源码注释 `dead code until now since no env had symmetry enabled` | A |
| S4 | `leggedrobotics/rsl_rl@main` `rsl_rl/algorithms/ppo.py`（raw 抓取） | 一手源码 | `symmetry_cfg` 必须在 `.algorithm`（`Symmetry(**symmetry_cfg)`）；recurrent 策略不支持（直接 raise）；`use_mirror_loss` 才把 symmetry_loss 加进梯度；`augment_batch`/`compute_loss` 由 Symmetry 类内部实现；即使 use_mirror_loss=False 仍计算 symmetry_loss 仅记账不入梯度 | A |
| S5 | Mittal et al. *Symmetry Considerations for Learning Task Symmetric Robot Policies*, arXiv:2403.04359 (ICRA 2024) | 一手论文 | PPO 中基于对称性的**数据增强比 mirror loss 更有效**：收敛更快、回报更高、不同 seed 间波动更小；ANYmal 爬箱 sim→real 成功 | B（论文，非本板实测） |
| S6 | Yu, Turk, Liu, *Learning Symmetric and Low-energy Locomotion*, SIGGRAPH 2018 | 一手论文 | 镜像损失项须放 loss 而非 reward（依赖 θ，放 reward 破坏 Policy Gradient Theorem 假设）；对称形态能学出对称低耗步态 | B |
| S7 | 本项目 `microduck-训练杠杆深研-2026-12-12.md` + `md_training_leverage_judge.py` | 本项目一手实测 | kp8 plant 上 std 收紧 0.3162→0.2236 使 gain 0.49→0.25（崩塌）；命令窗口 3–8→0.1–0.5s 使 gain 0.49→0.18（崩塌）；执行器 1.89Hz 处幅度增益 0.439 是 reward 改不动的硬上限 | A（本项目实测） |
| S8 | 本项目 `microduck-具身智能训练与部署最佳实践-2026-12-13.md` | 本项目 SSOT | 判决口径 nRMSE≤0.40 + gain Δ≥0.15且>噪声底0.05 + ≥3 seed；板端纯推理不做训练/VLA/在线学习；版本三元组对齐硬门禁 | A |

**边界**：S1–S4 为源码原文（A 档，逐字核对 + sha 留档）；S5/S6 为论文结论（B 档，"论文说有效"≠"我方板上有效"）；S7/S8 为本项目既有结论，本轮不推翻、不重复。上游 AGENTS.md 与 rsl_rl 版本迭代快，结论以本次抓取时点为准。

---

## 2. 为什么是「对称性增强」——与本项目痛点的精确对位

本项目已定位两个训练侧"假绿"顽疾（见 S7 / backlog 2.ae-2.af）：
1. **跨次 gain 漂移 Δ~0.05**（mjlab TF32 跨次抖动）——导致单次绝对 gain A/B 不可信，必须 ≥3 seed。
2. **单 seed 阈值边界假象**——body_depth 骑在阈值 0.20 上，seed11=COUPLING_LOSS 而 22/33=NO_LOSS，是抖动非物理翻案。

S5（ICRA 2024）的核心结论恰好是：**对称性数据增强能降低不同 seed 间波动**。这不是又开一个新功能，而是直接打在"我们为什么需要 ≥3 seed、为什么单 seed 会假绿"这个根因上。且上游实现现成（S3）、接口清晰（S4）、表已验证自洽（§3）。三条件同时满足的训练杠杆，这是唯一一个。

---

## 3. 离线真验证：65D 对称表自洽（本轮核心硬证据）

迁移高风险处不能靠推演。本轮用 Python 按 S2/S3 一手源码**复刻表并离线真跑 10 项自洽判据**（证据 `training-symmetry-feasibility-judge-20261214.json`）：

| 判据 | 结果 |
|------|------|
| OBS_LEN=65 | PASS |
| obs perm 是 0..64 全排列 | PASS |
| obs perm 对合（镜像两次回原值） | PASS |
| obs sign 对合 | PASS |
| sign 长度 65 | PASS |
| mouth obs(idx64) 固定且 sign=+1 | PASS |
| mouth joint(idx9) 固定且 sign=+1 | PASS |
| 左右腿关节块完整互换 | PASS |
| joint perm 对合 | PASS |
| joint sign 对合 | PASS |

**结论：上游刚迁移的 65D 表本身没有 bug。** 这排除了"表在新 layout 下已损坏、启用前先要修表"的担心，是"可试点"的前置硬证据。

**一个有价值的副产物**：负对照中发现翻转 mouth 的 sign（`obs_sign[64]=-1`）**不破坏对合性**——因为 mouth 是 sagittal 固定位（`perm[64]=64`），`sign·sign` 恒为 +1 无论符号取 ±1。所以判据没有用"翻转 mouth sign 必红"这种错误负对照，而是用"perm 交换破坏对合"+"双 sha 失配"+"源码锚删除"等真实能翻红的负对照（6 类，全红）。这体现了"负对照必须真的打在判据逻辑上"的纪律。

---

## 4. rsl_rl 接口契约（启用前必须知道的两个坑，S4 一手坐实）

1. **`symmetry_cfg` 必须挂在 `.algorithm`**，挂顶层 dataclass 会接受但不生效（PPO 只读 `algorithm.symmetry_cfg`）——本项目 sideline joy 实验早已踩过并记录，本轮由 rsl_rl main 源码再次坐实。
2. **`use_mirror_loss` 才控制梯度**：PPO 始终调用 `compute_loss`，但只有 `use_mirror_loss=True` 才把 loss 加进反向传播；数据增强由 `augment_batch` 内部按 `use_data_augmentation` 决定。S5（ICRA 2024）建议**先开 `use_data_augmentation=True / use_mirror_loss=False`**（拿双倍样本、避免镜像损失把左右平均成"都不抬"——本项目 joy 实验第九版已实测过这个失败模式）。
3. recurrent 策略不支持对称增强（直接 raise）——当前 65D velstand 是 MLP（ONNX 实测 4×Gemm+3×Elu），非 recurrent，满足前提。

---

## 5. 分层机会清单（按证据强度与代价排序）

| 层 | 机会 | 依据 | 状态 / 下一步 |
|----|------|------|--------------|
| 🟢 可离线、现成 | 对称增强启用前可行性审计 | S2/S3/S4 + §3 真验证 | **本轮已落地**：判据 7/7 + 26/26，接门禁台账 |
| 🟡 需拍板重训 | 试点 `use_data_augmentation=True / mirror_loss=False`，同仪器 ≥3 seed 对照测 gain Δ / seed 方差 | S5 + S7/S8 判决口径 | **未做**。需 GPU（4090D ¥1.88/h）、余额报备、同仪器 ≥3 seed；按 S7 当前 kp8 plant 前提，gain 仍可能被执行器天花板卡死，试点应同时测"seed 方差是否下降"而非只看 gain |
| 🟡 需拍板重训 | PACE 风格"先辨识执行器再随机化" / UAN 命令插值 | S7 已引 PACE/UAN；命令恒定保持是已知 gap | 未做；S7 翻案一已部分证伪"改命令分布能救 gain"，优先级低于对称增强 |
| 🔵 需物理/写板门 | 执行器带宽（slew limit 硬上限）、固件 P、换低齿隙执行器 | S7 实测 1.89Hz 幅度增益 0.439 | 需独立拍板，属写板/硬件门；不在本轮范围 |
| 🔵 需真机数据 | SLowRL 式 LoRA 真机安全微调（arXiv:2603.17092，rank-1 恢复性能、参数减 99%、近零摔倒） | 2026 论文，Unitree Go2 四足 | 只作**路线储备**：需真机 + recovery policy + 摔倒风险，物理门未开，不落地 |
| ⚪ 参考不照搬 | RoboGauge/MoE (arXiv:2602.00678, RSS 2026) sim-to-sim 指标选 checkpoint | 四足 Go2、Isaac Gym→MuJoCo | 思想可借（"上真机前用 sim-to-sim 分层压力测试选 checkpoint"），但需 MoE/地形感知，我方 25cm 无地形感知，不照搬 |
| ⚪ 已证伪不做 | std 收紧 / 命令窗口缩短 / 换命令分布 / 盲换 L1 奖励 | S7 实测 | 关闭，勿重复 |

---

## 6. 本轮落地物

| 产物 | 内容 | 状态 |
|------|------|------|
| `md_training_symmetry_feasibility_judge.py` | 启用前可行性判据：双 sha + 12 源码事实 + 10 表自洽 + 4 rsl_rl 契约 + 2 论文分层 | 7/7 自检（6 负对照全红）+ 26/26 真判 `TRAINING_SYMMETRY_FEASIBLE` |
| `training-symmetry-feasibility-judge-20261214.json` | 真判证据 | 已落盘 |
| `upstream/symmetry.py` + `upstream/layout.py` | 一手源码留档（sha `4e9633dc` / `2cc025c2`） | 已落盘 |
| 台账 + 门禁 + CLI/MCP/Skill | 台账 94→95 工具 / 3165→3198 判据；门禁 §4.136；Skill 工具表同步 | 全量门禁见日志 |

---

## 7. 诚实边界

- 本判据是**启用前审计**，不声明已启用对称增强、不声明提增益、不声明已重训。表自洽 ≠ 策略有效；论文有效 ≠ 本板有效。
- ICRA 2024 / SLowRL / RoboGauge 均为论文结论（B 档），平台是 ANYmal/Go2 四足，我方是 25cm 双足，**量级不可照搬**；试点收益须同仪器 ≥3 seed 真跑判定（nRMSE≤0.40 + gain Δ≥0.15 且 > 0.05 噪声底）。
- 当前 HD1910 kp8 plant 的执行器天花板（S7）仍可能卡死 gain；对称增强的主要可测收益是"降低 seed 方差"，不是"突破物理上限"。
- 试点重训需 GPU 余额报备、同仪器 ≥3 seed，属独立拍板；执行器/固件/写板/物理门均不在本轮范围。
- 板仍离线；零 intent / 零 torque / 零 HOME / 0x0B / 零寄存器 / 零板写，`ship_verdict=NOT_SHIPPABLE` 不变。
