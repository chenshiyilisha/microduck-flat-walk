# 技能补训排期方案 · 同源栈决策与排队（2026-12-17）

> 用户指令链：「用本地栈补训技能」（OpenMD 只作能力清单参考，不是要用它）→「把能借鉴的都借鉴了」
> →「继续」。本文把补训这件事的**离线准备工作**做到位：同源栈决策、任务 ID 对照、排队脚本、
> 前置门。**本轮零训练启动、零连板、零板写**；正式训练要等 s22 腾出 GPU 且用户现场拍板同源栈。

## 0. 一句话结论

**补训能规划的都规划好了，但今天不启动任何训练。** 两个硬阻塞决定它不能立刻跑：
① GPU 上 s22 还在跑（11:49 实测 3857MiB/39%，最新 `model_1000.pt`，远未到 5000）；
② r16_skills 配方**未注入任何本地栈**，而"注入到哪套栈"是必须先拍板的同源决策（见 §2）。

## 1. 关键事实盘点（本轮一手核对）

| 事实 | 证据 | 含义 |
|---|---|---|
| s22 仍在训练 | GPU 3857MiB/39%；`sympilot_base_s22_ab3s1215` 最新 `model_1000.pt` | 补训必须排队，不能抢卡 |
| r16_skills 未注入 | venv `site-packages/mjlab_microduck/tasks/` 无 `r16_skills/`；无 hd1910/hl2915 常量 | 要用先跑 `install_into_mjlab.py` 注入到独立克隆 |
| 本地 venv 是老栈 | 22 个 task_id，无 HD1910-M6 技能任务 | 与 DuckBuddy HD1910 M6 配方**不是同一套** |
| 注入目标克隆现成 | `.upstream/microduck_rl-develop`(22)、`official-20261216`(20)、`hd1910m/microduck_rl`(28) 均 CLEAN 未注入 | 可挑一个作隔离注入目标，不动 s22 用的 `mr65d-src` |
| 10 份定版 ONNX 已在本地 | `DuckBuddy/training/policies/` 全套 HD1910/HL2915 ONNX | 补训目标产物可对照，不必盲目训 |
| 导出契约 | README §3：`obs[1,61] → actions[1,14]` | 与真机 14 轴接口一致，是同源判断的一环 |
| 训练入口齐备 | `.venv-mjlab/Scripts/train.exe`、`install_into_mjlab.py --dry-run` | 具备离线预演条件 |

## 2. 同源栈决策（补训前必须先拍板，本文只给建议不替你决定）

补训最大的坑是"用错栈训出来部署不上"。三条候选路线：

| 路线 | 做法 | 优点 | 风险 |
|---|---|---|---|
| **A. DuckBuddy 注入栈（推荐评估）** | 在 CLEAN 克隆上跑 `install_into_mjlab.py`，得到 HD1910 M6 全套 10 技能任务，复用定版 ONNX 配方 | 与真机执行器同源（commit 25791f0）、有 10 份定版 ONNX 对照、任务 ID 明确 | 需新增注入栈；整机质量/HOME/几何仍需真机契约核对 |
| B. 现有 venv 老栈 | 直接用 `Mjlab-Velocity-Flat-MicroDuck` 等老任务补训 | 零注入、s22 同源 | 没有 sitstand/roulade/ground-pick 等技能任务，补不了全套 |
| C. mr65d-src（s22 栈） | 在 65D 栈上加技能任务 | 与 s22 同源 | 无 r16_skills，金属齿轮 65D 与 HD1910 2S 执行器不同 |

**建议**：走 A，但先在隔离克隆上 `--dry-run` 预演注入、核对 10 个任务 ID 能注册成功，再决定是否正式注入。
这仍属离线准备，不碰 s22、不启动训练。

## 3. 补训任务 ID 对照（HD-1910 2S，来自 DuckBuddy training/README.md）

| 动作 | 任务 ID | 定版 ONNX | iter 参考 |
|---|---|---|---|
| 行走 walk | `Mjlab-Velocity-Flat-Backlash-WideFriction-V6LP-Sym-YawDrift-LinMid-LateralWindow-M6-P5-HD1910-MicroDuck` | `hd1910_walk_m6_lateral_9497.onnx` | 9497 |
| 避碰起身 stand | `Mjlab-hd1910-StandUp-FootClearance-MicroDuck`（限幅版 `…M6-P5810-StandUp-Limited…`） | `hd1910_standup_clearance_13995.onnx` | 13995 |
| 坐站 sitstand | `Mjlab-HD1910-M6-sitstand-MicroDuck` | `hd1910_m6_sitstand_8997.onnx` | 8997 |
| 低头叼取 ground_pick | `Mjlab-HD1910-M6-ground-pick-MicroDuck` | `hd1910_m6_ground-pick_8497.onnx` | 8497 |
| 前滚翻 roulade | `Mjlab-HD1910-M6-roulade-MicroDuck` | `hd1910_m6_roulade_11497.onnx` | 11497 |

> 注意：上表任务 ID 是 **`replace()` 动态注册**的（见借鉴固化文档 §3 G4），静态 grep 搜不到完整字面量；
> 验证注册要用 `list_tasks()` 而非文本搜索。**11:53 全盘 grep 实证**：该长 ID 的字面量在整个工作区
> 只出现在 2 份 `training/README.md`（现仓 + 社区扫描快照），**任何源码 `.py` 里都没有**——坐实
> "动态注册、静态搜不到"；三套栈 task 数实测 `mr65d-src`=20 / `microduck_rl-develop`=22 / `hd1910m`=28，
> 与本方案 §1 盘点一致。

## 4. 排队脚本（本轮新增，默认 dry-run）

脚本：`.workbuddy/scripts/microduck-training/run_skill_retrain_queue_20261217.sh`

- **默认**：`bash …sh` → 只打印排期计划 + 环境预检（GPU/ckpt/注入状态），**零训练启动**。
- **预演注入**：`--inject-dry-run <clone>` → 调 install_into_mjlab.py --dry-run，只打印不落盘。
- **预演训练命令**：每个任务打印等价 `train.exe <TASK_ID> …` 命令行，不执行。
- **防抢卡**：任何会启动训练的模式前先检测 GPU 占用/s22 进程，占用则拒绝。
- **正式训练**（需显式 `--go` + 指定 clone）：复用 s22 那套 resume-safe 逻辑
  （best_ckpt / RESUME 剩余 iter / 跳过完成），**本轮不提供该路径的实测通过保证**。

## 5. 前置门（正式训练前逐条过）

1. **GPU**：s22 完成或停止，`nvidia-smi` 显存回落；不抢卡。
2. **同源栈拍板**：用户选定路线 A/B/C 之一（本文建议 A，但需现场确认）。
3. **注入验证**（路线 A）：隔离克隆 `--dry-run` 后正式注入，`list_tasks()` 能看到 10 个 DuckBuddy 任务。
4. **冒烟**：按 README `64 envs / 5 iters` 跑通一个任务再放量。
5. **导出契约**：`obs[1,61]→actions[1,14]` 与真机核对；无 manifest/SHA 的 ONNX 先补校验。
6. **真机契约**：整机质量/HOME/几何与本机 fanhao 板核对——**离线无法闭环，必须真机在场**。

## 5.5 路线 A 注入命令卡（11:56 新增）

路线 A 的"隔离克隆注入 + 10 任务注册验证"已做成可预演命令卡：
`docs/active/microduck-路线A注入命令卡-隔离克隆预演-2026-12-17.md` + 脚本
`.workbuddy/scripts/microduck-training/preview_routeA_inject_20261217.sh`（默认 preview）。
核心决定：注入源选 **pollen 官方 clean 克隆** `official-microduck_rl-20261216`（另外两个 fork 均 dirty ~25 文件，
不可作回滚基点），并先 `cp -r` 成 throwaway 副本再注入，回滚=删副本，官方克隆/s22 栈/venv 全不动。
注入 `--dry-run` 已实测 rc=0、零落盘；正式注入/冒烟仍是待执行项。

## 6. 诚实边界

- 本轮是**离线排期准备**，不是训练本身：未注入、未训练、未导出、未连板、未刷机。
- 补训出的模型**不等于可上线**：走路/强推/A1-A7 硬门仍要真机过；`ship_verdict=NOT_SHIPPABLE` 不变。
- 任务 ID / iter 来自 DuckBuddy README（社区栈），正式训练前必须以 `list_tasks()` 实测为准。
