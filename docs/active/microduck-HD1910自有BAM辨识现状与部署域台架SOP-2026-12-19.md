# HD-1910 自有 BAM 辨识现状订正 + 部署域扫频/辨识/T5 台架 SOP

> 2026-12-19。起因：用户「HD-1910 自有 BAM 辨识先做，扫频和辨识一起做」。
> 结论先行：**自有 BAM 辨识早就做过且已完成**（2026-09-10，m5）；上一轮我说
> "自有 BAM 至今没辨识、只剩两条真机台架门"是错的——那是把社区 `hd1910m` 仓的
> `hd1910_identification.json` 的 `fit:null` 当成了全部事实，漏了本地更早的自有 m5 产物。
> 本文订正口径、锁定真正缺口、给出三项"拿来能跑"的准备态（默认 dry-run，零写板零训练）。

## 0. 一手指正：自有辨识已做（证据链）

一手文件：`.upstream/j_hd1910_calibration_params_hd1910_characterization.json`

| 项 | 实测事实 |
|---|---|
| 生成时间 | 2026-09-10 18:51:48 |
| 台架 | 摆锤，供电 5.0 V 稳压（"整机与台架统一 5.0V，辨识数据全程 5.0–5.2V"） |
| 数据集 | 72 条 = 2 杆长(10/15cm) × 3 砝码(50/100/150g) × 4 轨迹 × 3 次 |
| 划分 | 训练 48 / 独立验证 24（每族最后一次 rep） |
| 拟合 | 19 epoch CMA-ES，20000 trial；kt=0.692 实测、R=3.75、error_gain=0.163 钉死 |
| fitted 参数 | friction_base / friction_stribeck / armature / q_offset / command_delay / load_friction_* / dtheta_stribeck / alpha / friction_viscous |
| 验证 MAE | m1 0.0247 / m2 0.0233 / m3 0.0238 / m4 0.0245 / **m5 0.0206** / m6 0.0265 rad |
| 部署模型 | **m5**（"独立验证 MAE 最小 0.0206 rad=1.18°，且物理上最完整——方向分离的负载摩擦"） |
| 参数落地 | `tools/bam_params/hd1910/m5.json`（actuator=hd1910, model=m5, kt=0.692） |

旁证：`docs/reference/microduck-舵机与BAM验证.md` §7 原话——
"我们手里 OpenMicroDuck 的 m5 摆锤辨识（72 组试验）信息量更大"；
`tools/hd1910/bam_param_compare.md` 把 m5 列为三套 HD1910 参数之一（另两套是飞特官方 m6、陆吾 m6）。

**为什么上轮会误判**：社区 `microduck-hd1910m` 仓的 `config/hd1910_identification.json` 写
`status: "physical gains and drivetrain identification pending"`、`fit.* = null`，且它的
`cpu_hd1910_bam.py` 头部明写 "External HLS1910 M6 reference, not an identified HD1910M calibration"
（参数来自外部 `ReferenceDynamics/hd1910_rl` 的 `1910_m6.json`，kt=0.6238/R=4.91）。
那是**那个社区仓自己的**状态，不是本鸭；本鸭自有 m5 辨识早已完成。`validate_bam_testbench.py`
用的 `~/Rhoban/bam/params/xl330/m6_new.json` + `VIN=7.4` + `ERROR_GAIN` 分母 885 是 **XL330 口径**，
进一步说明社区那套验证不是本板辨识。

## 1. 真正的缺口（三项，用户拍板"都做"）

### 缺口 A｜部署电压域未验证
- m5 是 **5.0V** 稳压辨识；当前训练/部署是 **kp_fw=8 / vin 6.5–8.2V（2S）**（`plant_spec.py` 的 `HD1910_OFFICIAL_M6_KP8`）。
- **关键物理点（避免白重做）**：kt（反电动势常数）、R（电阻）、error_gain（固件占空比换算）是电机/固件常量，**不随供电电压变化**；随电压变的只有 `V/kt` 速度上限与 PWM 饱和点。
  ⇒ 部署域工作 = 在 6.5–8.2V 下**重跑扫频、验证 m5 的摩擦六项与饱和边界是否仍成立**，而不是重测 kt/R。
  MAE 与 0.0206 rad 同量级即算部署域仍成立；显著劣化才需要重拟合摩擦参数。

### 缺口 B｜原始 72 条数据不在仓库
- characterization 的 artifacts 指向 `hd1910_calibration/bench_*_processed`、`fit72/fit_m1..6_72.json`、
  脚本 `record_pendulum_bench.py` / `measure_kt_free_run.py` / `measure_hd1910_full.py`——全仓搜索**均不存在**（2026-12-19）。
- 采集脚本源头也不在公开树：`stage0_software_prep.md:534` "采购文曾写 `record_pendulum_bench.py`：公开树里未检索到同名文件"。
- ⇒ 部署域验证所需 log 必须**真机重新采集**（这是硬门，非改 cfg 可做）。

### 缺口 C｜T5 D 项硬件阶跃（m5 唯一明确 pending 硬件测试）
- 原文 `pending_tests[0]`："T5 D 项硬件扫频(kd=16/40/100 阶跃响应)——软件路已证明台架轨迹分辨不出 D，必须实测才能定 d_scale"。
- `d_scale=4.0` 是 **assumption**；72 条数据 D 强度扫频 MAE 极差仅 0.0014 rad，分辨不出。
- 静态回归 D 系数≈0.03，远弱于模型 1.63；当前 D=1.63 时关节速度 >0.61 rad/s 光 D 项就饱和占空比——对 RL 影响不小。
- ⇒ 必须 kd=16/40/100 阶跃实测，才能把 d_scale 从 assumption 升级为 measured。

## 2. 本地工具链（齐全，已核对）

| 角色 | 路径 | 状态 |
|---|---|---|
| 拟合 Optuna CMA-ES | `.upstream/bam-62bd8ce.../bam/fit.py` | 在；**依赖 optuna，本机 venv 缺失** |
| 摆锤动力学 | `.../bam/testbench.py`（Pendulum） | 在 |
| 扫频轨迹 | `.../bam/trajectory.py`（lift_and_drop / sin_time_square / up_and_down / sin_sin） | 在，4 条 |
| 采集 | `.../bam/feetech/record.py` | 在；**依赖 pypot，本机 venv 缺失**（rustypot/mujoco/numpy 已在） |
| HD1910 actuator 注册 | `.upstream/ftservo-bam/bam/actuators.py`（`hd1910`/`HD1910` → HD1910Actuator）+ 本机 `tools/bam_actuators.py` | 在 |
| 验证 | `.../scripts/validate_bam_testbench.py`（sim/real MAE） | 在，但 DATA_DIR/PARAMS_FILE 硬编码 XL330 路径，需按部署 log 改 |
| 社区对照（非本鸭） | `.upstream/hd1910m/.../hd1910_identification.json`（fit:null）、`cpu_hd1910_bam.py`（外部参考） | 在，仅作对照，**不可当本鸭辨识** |

## 3. 准备态脚本（默认 dry-run，零写板零训练）

| 命令 | 作用 |
|---|---|
| `PY tools/bam_identify/hd1910_bam_id.py check --json` | 只读前置：证据链/依赖/缺口/4 个真人硬门，fail-closed |
| `PY tools/bam_identify/hd1910_bam_id.py plan` | 输出 5 步可执行清单（采集 24 组矩阵 → CMA-ES → MAE 验证 → 回填 identification） |
| `PY tools/bam_identify/hd1910_bam_id.py selftest` | 离线自证：21/21 PASS |
| `PY tools/bam_identify/t5_d_step.py plan` | T5 kd=16/40/100 阶跃采集清单 |
| `PY tools/bam_identify/t5_d_step.py analyze --csv <人采集的 csv> --kd 16` | 离线分析阶跃（超调/占空比饱和），不替人下结论 |
| `PY tools/bam_identify/t5_d_step.py selftest` | 离线自证：8/8 PASS |
| `PY tools/bam_identify/recapture_72.py matrix --profile both` | 24 组×3 次=72 条矩阵（legacy/deploy 两遍，含 SI 单位与 48+24 划分） |
| `PY tools/bam_identify/recapture_72.py commands --profile legacy` | 逐条 record/process + 一次 fit 命令（不执行） |
| `PY tools/bam_identify/recapture_72.py selftest` | 离线自证：19/19 PASS |

重采 72 条 / 部署域 24 组矩阵的完整方案见
`docs/active/microduck-HD1910部署域24组采集矩阵与72条重采方案-2026-12-19.md`。

（`PY` = `microduck-software/.venv-mjlab/Scripts/python.exe`）

**两脚本都不做硬件 I/O、不写寄存器、不启训**；采集/写板/回填一律由人按 plan 现场执行。
当前 `check` 判定 `ready_for_bench=false`，blocking = 缺 optuna/pypot + 原始 72 条 log 不在仓库。

## 4. 真人执行 SOP（部署域扫频 + 辨识，合并一次上台）

1. **补依赖**：`optuna`（官方源，清华镜像无）、`pypot`；确认 rustypot/mujoco/numpy 已在。
2. **搭台架**：HD-1910 舵机上摆锤台架，2 杆长(10/15cm) × 3 砝码(50/100/150g)；
   稳压电源设部署域 6.5–8.2V 并逐条实测记录；确认采集串口。
3. **扫频采集**：按 `plan` 的 24 组矩阵跑 4 轨迹 × 3 次，`kp_fw=8`；`record.py` 导出的是 **raw** log
   （entries[position/speed/goal_position/torque_enable] + mass/length/kp/vin 元数据，单位 SI：mass=kg、length=m），
   必须再跑一步 `bam.process --raw <rawdir> --logdir <procdir> --dt 0.005` 重采样成 processed log 才能喂给 fit。
   逐条命令见新方案文档 `microduck-HD1910部署域24组采集矩阵与72条重采方案-2026-12-19.md` §4，
   或 `recapture_72.py commands --profile deploy`。
4. **CMA-ES 拟合**：`fit.py --actuator hd1910 --model m5 --trials 20000 --validation_kp 8`；
   actuator 注册来自 ftservo-bam 或本机 `tools/bam_actuators.py`（需 PYTHONPATH）。
5. **MAE 验证**：用 `fit.py` 自带验证输出（或改好的本板 validate）比对 m5 的 0.0206 rad——同量级 → 部署域仍成立，收工；
   显著劣化 → 判定摩擦参数随电压/负载漂移，重拟合后再验。
   注意 `bam-62bd8ce` 内**没有** `scripts/validate_bam_testbench.py`；社区那份是 XL330 口径（m6_new.json/VIN=7.4/分母885），
   不可直接拿来验 HD1910。详见新方案文档 §5。
6. **回填 identification**：仅在 MAE 达标 + 四证据一致后，把社区仓 `fit:null` 改为实测值；本脚本不写。
7. **T5 单独做**：kd=16/40/100 阶跃，采样 ≥1kHz，导出 CSV，`t5_d_step.py analyze` 看三组能否区分 D 强度。

## 5. 边界（不变）

- 全程只读/dry-run，**零训练启停、零写板、零 intent/torque**；`ship_verdict=NOT_SHIPPABLE` 不变。
- 三项都是**真机台架门**，AI 只能准备，最终采集/写板/判决必须人在现场做。
- plant 口径仍是 `detected=hd1910_kp8 / kp_fw=8.0`，跨 plant 不可冒用。
