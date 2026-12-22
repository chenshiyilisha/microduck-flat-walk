# Isaac Sim 入门仓（SIL 判决方法论）借鉴调研

日期：2026-12-22
仓库：`isaac-sim/Getting-Started-With-Isaac-Sim`（NVIDIA 官方组织，Apache-2.0）
锁定 commit：`8123760c123e5fe0a9d725929faeb006b968a3a4`（main，updated 2026-12-09）
一手证据：GitHub API 逐文件取 tree/blob；本地 LFS clone 因大文件停掉（证据不受影响）。
用户诉求：`有没有值得借鉴参考的`。
结论一句话：**值得看，但看的是"判决方法论教科书"，不是技能/策略来源**——它的核心条目几乎逐条独立印证我们已定的铁律；新增可移植项很少，红线是它的 61D/XL330/PhysX 一律不套。

---

## 0. 这个仓库是什么、不是什么

- **是什么**：NVIDIA 官方 "Getting Started With Isaac Sim" 学习路径的配套代码仓。内容是 MicroDuck（Pollen Robotics 提供网格/URDF，Apache-2.0）的四个教学模块：
  1. `robot-import/`：URDF 导入 Isaac Sim、`build_my_microduck.py`、关节限位/相机/IMU、SimReady 打包；
  2. `authoring/`：仿真资产制作（球/房间/玩具、collider、soda can）；
  3. `sil/`：软件在环测试——把学到的 walking policy 通过 ROS 2 接到 Isaac Sim 里跑；
  4. `synthetic-data/`：感知合成数据（渲染、COCO、NuRec、Cosmos）。
- **不是什么**：不是策略仓。README 明写「Pre-trained ONNX model checkpoints and pre-rendered synthetic evaluation datasets are omitted from this initial release」——**没有可拿来部署的现成策略**，只有生成/训练脚本和判决脚本。
- **最贴合我们的模块**：`sil/`（尤其 `06-testing-the-policy-itself.md` + `walk_verdict.py` + `collect_envelope.py`）。这也是唯一有实质借鉴价值的模块。

## 1. 红线（先立，避免误读）

| 维度 | 本仓库 | 我们 | 处置 |
|---|---|---|---|
| 组织/性质 | NVIDIA 官方教学仓 + Pollen Robotics 网格 | 本项目（flat-walk / roulade 交付线） | 教学示范，非策略来源 |
| 舵机 | Pollen **XL330**，用 BAM（Rhoban）PD 模型复现 | 本板 **HD-1910**（C001，kp8 口径）；官方原厂才是 XL330 | 用户的硬件差异铁律：**机制借鉴，数值/增益/权重禁套** |
| 观测/动作 | **61D obs / 14D act**（3 ang + 3 grav + 14 pos + 14 vel + 14 prev act + 13 cmd） | 用户铁律：**以后都用 65D**（mouth-v1，含 mouth 槽） | 它停在 61D 是官方历史口径，**不是我们倒退的理由**；65D 继续保持 |
| 仿真器 | Isaac Sim **PhysX**（另有 Newton 对照） | MJLab + **MuJoCo Warp** | 摩擦/接触参数语义不同，扫描阈值不可搬 |
| 部署链 | ROS 2 `microduck_runner` 节点在 Sim 外 | 部署侧 ONNX + `infer_policy.py`/彩排工具 | 架构不同，只借判据不借代码 |

⚠️ 一个容易误读的点：它的 `duck_walk.onnx` 元数据（joint_names / default_joint_pos / observation_names / command_names）与我们老的 `walk_std004_1250.onnx` **几乎逐字相同**——说明我们老 61D 策略与官方同源。但按用户「以后都用 65D」铁律，这是历史基线，不是要对齐的目标。

## 2. 核心借鉴：判决方法论（逐条对照，几乎是独立交叉验证）

这是本次调研最值钱的部分。它的做法与我们踩坑后自己定的铁律高度同构——**等于有一份官方教科书独立确认我们做对了**。

| # | 它的做法（一手证据） | 我们的铁律/现状 | 判定 |
|---|---|---|---|
| 1 | **先定 pass rule 再看数**："If we choose the rule after seeing the numbers, we can make any result look good"；双轴 = 不摔倒 + 5s 后均速 ≥ 80% 指令（`walk_verdict.py:PASS_FRACTION=0.8`） | 项目规则 §2「判决双轴 err<0.97× 且 vx≥0.97×」、§7「有现成判据先跑判据」 | **同构印证**。阈值口径不同（它 80%/我们 97%），但"先定规则+双轴"完全一致 |
| 2 | **摔倒即截断、速度记 n/a**：`fell` 触发后 `speed` 只取到 fell 时刻；`why="fell"` 优先于 "too slow"（`walk_verdict.py:41-49`） | 项目规则 §11「摔倒即截断且 vx 记 n/a，触发步单独记 tilt_at_fall_deg」——我们曾因截断后存活偏差 0.5389 > 0.4632 踩坑 | **同构印证**，且是我们踩过的坑的官方版解法 |
| 3 | **信念 vs 真值**：`implied m`（指令×时间）vs `true m`（trace 的 x/y 位移）；明说 "The duck does not feel its feet slip... real hardware has no ground truth, so plan an outside measurement" | 项目规则 §2「error_vel_xy 单位依赖窗口」、§11「彩排≠评估两个仪器，只能同仪器内纵比」+ `proven_reach.py` 的 target/actual 配对 | **同构印证**。它把"策略感受不到误差"讲成了教科书语言 |
| 4 | **每次 walk 重启 runner**："A fresh runner every time is the point: it keeps its first timestamp and its last action"（`sweep_runner.sh:11-12`） | 项目规则 §2「配置冻结必须可测量，先问还有谁写它」 | **同构印证**——防止状态污染，我们的版本是查写者+`curriculum.pop` |
| 5 | **训练范围内外都要测**，且最黏的一面也不安全（1.3 在训练范围内但会摔）；结论带全条件（engine/floor/command/seeds/rule） | 项目规则 §2「清 rel_* 必须反射不能点名」、§8「判未达标要写参照指令值还是平台可达水平」 | **同构印证**——"结论必须带条件"这条我们也定过 |
| 6 | **跨引擎数字不可混用**：Newton 下 --friction 几乎不影响足部接触，同策略速度不同（`06-engine-table.md`） | 项目规则 §2「跨版本评估脚本数字不可混用（差 4.8% > CV）」 | **同构印证** |
| 7 | **envelope map**：7 floors × 4 speeds × 5 seeds = 140 walks，每格报通过数（`collect_envelope.py` + 结果 CSV） | 我们有 sweep 工具但以单点/速度扫描为主 | **略有新增价值**：grid 化 + 每格通过数的呈现方式可参考；但摩擦语义不同，且 140 walks × 30s 成本重，按成本纪律不做全网格 |
| 8 | **ONNX 元数据自描述**：`inspect_policy.py` 读 joint_names / default_joint_pos / observation_names / command_names / **vel_delay_steps** | 我们 ONNX 有前四项（逐字同源），**缺 vel_delay_steps** | **小差异**。它把延迟步数写进策略文件；我们的延迟口径是训练侧 lag 3-6，不是一回事。补元数据只是描述、不改行为，非必需 |

## 3. 一个值得核对（但本轮不改）的技术点

`sim_demo.py:387-389`：
```
if args.walk_test: # lockstep is deterministic: perturb the start pose (+-0.05 rad) so 5 takes are 5 samples
    Q0 = Q0 + np.random.default_rng(700 + args.seed).uniform(-0.05, 0.05, ndof)
```
即：**在确定性 lockstep 下，光换 seed 不扰动初始姿态，5 次 run 其实是同一个样本**。

对照我们 `eval_roulade.py:268-270`：`torch.manual_seed(seed)` + `wrapped.reset()`（RslRlVecEnvWrapper）。seed 是否真让 MJLab env 产生独立初态，取决于 env reset 是否消费 torch RNG——`reset()` 未显式传 seed，本轮**只读核对到这一层，不下结论**。按项目总纲「没有两个互相矛盾的来源就判不了真假」：这是**待核对项**，不是"我们的 seed 无效"的证据；若后续要查，验证问题是"同一 ckpt 不同 seed 的初始姿态到底动没动、量级对不对"，不是"结果对不对"。**本轮不改代码。**

## 4. 明确不借鉴

- ❌ 它的 61D 布局 / 13 维命令（twist 3 + head 4 + body 6）——用户铁律 65D；mouth 槽不能丢。
- ❌ 它的 XL330 + BAM PD 增益——本板 HD-1910，数值禁套。
- ❌ 它的 80%/60°/6cm/30s 等阈值——那是它那条策略 + PhysX 的判据，我们的阈值按自己平台定。
- ❌ ROS 2 runner 架构 / Isaac Sim USD 场景 / synthetic-data 管线——我们部署链是 ONNX + 彩排工具，模块不对应。
- ❌ 为对齐它去改训练配方——按纪律，训练侧改动必须走"改→重训"，且需先有官方基线 PASS。

## 5. 落地面判定

本次用户只问"有没有值得借鉴参考的"，**未授权落地**，故：零改代码、零启训、零刷板、零提交。

- **已做（我们早有，无需动）**：先定 pass rule、双轴判决、摔倒截断记 n/a、配置冻结查写者、跨版本仪器隔离、条件随结果报告——第 2 节 #1–#6。
- **候选（需用户拍板，且本轮不建议立即做）**：
  - envelope grid 化（#7）：成本重、摩擦语义不同，登记 backlog 即可。
  - `vel_delay_steps` 元数据（#8）：改导出侧描述，不改行为，价值低。
  - seed 独立性核对（§3）：只读验证，若发现 seed 未生效会影响所有多-seed 判决的可信度——**这是三项里唯一值得优先做的**，但也应先出核对方案再动手。
- **不进 backlog**：61D/13 命令、XL330/BAM 数值、ROS 2 架构。

## 6. 证据链

- 仓库元数据 / tree / commit：`gh api repos/isaac-sim/Getting-Started-With-Isaac-Sim`，commit `8123760c`。
- 判决源码：`course-files/sil/walk_verdict.py`（PASS_FRACTION=0.8 / LATE_START_S=5 / WALK_S=30；fell 截断；implied/true）；`collect_envelope.py`（CSV 字段）；`sweep_runner.sh`（fresh runner）；`sweep_sim.sh`（重试 3 次）。
- 文档：`docs/software-in-the-loop-testing-in-isaac-sim/06-testing-the-policy-itself.md`（先定规则/包络/条件/Newton 对照）；`03-walking-with-a-learned-policy.md`（61D 表、ONNX 元数据、30% tolerance、vel_delay 0/1 对照）；`10-conclusion.md`。
- 结果数据：`course-files/sil/results/envelope_runs.csv`、`friction_runs.csv`、`walk_speed_runs.csv`；`docs/_includes/tables/03-command-range.md`、`06-engine-table.md`。
- 我方现状：`microduck-software/tools/hd1910/eval_roulade.py:268-270`（seed 循环）；`microduck-software/tools/check_onnx_parity.py`（fixture parity）；`walk_std004_1250.onnx` 元数据（61D，与官方逐字同源）。
