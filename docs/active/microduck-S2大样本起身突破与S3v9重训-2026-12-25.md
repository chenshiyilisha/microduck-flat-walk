# S2 大样本起身突破（12.3M env-steps）与 S3v9 新教师重训

_2026-12-25 17:3x。所有数字均为**本板 65D/15D + HD-1910 kp8 plant 的离线仿真现象**，非真机动作；
`autonomous=false`、`ship_verdict=NOT_SHIPPABLE` 不变。_

## 1. 起因与单变量

阶段2 判决（`microduck-阶段2判决与S4c起身引导单变量-2026-12-25.md` §8）把 S3V8/S4B 起身 0% 的根因指向 **S2 教师**：
- 旧 S2 教师 `official_s2_stand_teacher_65d_hd1910_9749.onnx` 在其**原生任务** `Mjlab-StandUp-Rough-MicroDuck` 的 6 家族 rise 探针全部 `rec=0%`；
- S4d/S4e 两次干净单变量（加性直立权重、收紧直立标准差）都未治 31° 前倾；
- 官方 StandUp 4096×9750 = 95.8M env-steps，本板 S2 1024×9750 = 9.98M，差 **9.6×**；第三方可用权重差 31–96×。

按 `microduck-查资料最优方案-第三方权重穷尽与65D反向起点课程-2026-12-25.md` §2/§3：
**不改奖励、不改课程、不续训旧 S2（已证收敛到躺平 attractor），只把样本量提到 ≥12M env-steps 从零重训**。

实际执行（后台任务 `hYenOD`）：
| 步骤 | 结果 |
|---|---|
| 4096×5 冒烟 | **FAIL**：Warp CUDA graph `device not ready`（8GB 显存下 4096 env graph 创建失败） |
| 2048×5 冒烟 | PASS（12 s） |
| `standup_65d_hd1910_optimal_2048x6000` | **2048 envs × 6000 iters × 24 steps/env = 12.288M env-steps，rc=0，04:20:07** |
| 终版 ckpt | `microduck-software/logs/rsl_rl/standup_65d_hd1910_optimal_2048x6000/2026-12-25_12-56-50_microduck_stand/model_5999.pt` |

训练配方与官方 S2 逐项一致：`Mjlab-StandUp-Rough-MicroDuck`、`--agent.seed 42 --env.seed 42`、
`--agent.num-steps-per-env 24`、`ground_state_mix` 课程 0.4→0.15、`face_up_prob 0→0.35@2500*24`、
`face_up_roll_max=±90°`、PR#54 动帧 BC 门。

## 2. G4 导出与四项门（全部 PASS）

`md_official_adapted_pipeline.py --export <run_dir> 5999 .workbuddy/evidence/standup_65d_hd1910_optimal_2048x6000_5999.onnx`
（新增显式实验别名 `standup_65d_hd1910_optimal_2048x6000 → Mjlab-StandUp-Rough-MicroDuck`，禁模糊前缀）：
- `md_rough_train_prep.py --check-run`：`kp_fw=8.0`、`onnx_io=[1,65]→[1,15]`、`PASS_65D_15`、`deployment_ready=true`、`reasons=[]`；
- `md_hd1910_teacher_gate.py`：`FOR_THIS_BOARD_HD1910 reasons=[]`；
- `md_65d_manifest.py --check-onnx`：`PASS`（`method=onnx_protobuf`，自包含无 `.onnx.data`）。

## 3. G5 同仪器 6 家族 rise 判决（核心结果）

工具 `md_standup_rise_probe.py`（StandUp-Rough 原生环境，HD-1910 kp8 backlash，192 envs，12 s，seed 0，cuda:0）。
判据一手 `velstand_bench.py:208-248`：
`_upright(s) = (tilt < 30°) & (z > 0.08 m)`，`rec = end_up`（**12 s 末态直立**，不是「曾达到直立」，已避错误 126 合取陷阱）。
两模型同命令、同仪器、同 seed 各跑一次：

| 家族 | 旧 S2 `9749` rec / never_rose | 新 S2 `5999` rec / never_rose | `t_rec` p50 / p90 (s) |
|---|---:|---:|---:|
| home face-down | 0.0% / 0.0% | **100.0%** / 0.0% | 0.44 / 0.94 |
| home face-up | 0.0% / 3.1% | **93.8%** / 6.2% | 2.00 / 4.99 |
| home side | 0.0% / 0.0% | **100.0%** / 0.0% | 0.56 / 0.81 |
| rj face-down | 0.0% / 0.0% | **96.9%** / 3.1% | 0.48 / 1.82 |
| rj face-up | 0.0% / 0.0% | **90.6%** / 9.4% | 1.40 / 3.47 |
| rj side | 0.0% / 0.0% | **100.0%** / 0.0% | 0.68 / 1.87 |

证据：`official_train_logs/g5_rise6_s2_9749_vs.log`、`g5_rise6_optimal_2048x6000.log`。

**结论**：S2 教师 0% 起身根因 = **样本量不足**，单变量放大到 12.3M 后闭合（仿真侧）。
最难家族仍是 face-up（90.6–93.8%、恢复中位数 1.4–2.0 s、p90 3.47–4.99 s），与课程 `face_up_prob=0.35` 一致。

### 3.1 v8 教师遮蔽负对照

S3V8 开启 `ENABLE_JOINT_MASKED_TEACHER = True`（`microduck_velstand_env_cfg.py:470/1047`，官方 `velstand_policy.md:234-248` 的 v8 适配）：
倾角 >75° 时把教师的关节 obs 置 HOME。对新 S2 5999 加 `--mask-joints`：

| 家族 | 新 S2 无遮蔽 | 新 S2 v8 遮蔽 |
|---|---:|---:|
| home face-down | 100.0% | 96.88% |
| home face-up | 93.8% | **15.62%**（never_rose 84.38%） |
| home side | 100.0% | 59.38% |
| rj face-down | 96.9% | 96.88% |
| rj face-up | 90.6% | 50.00% |
| rj side | 100.0% | 78.12% |

证据 `g5_rise6_optimal_2048x6000_masked.log`。遮蔽把旧教师从 0% 压死、把新教师从 90.6–100% 压到 15.6–96.9%，
**face-up 仍被遮蔽严重削弱**——这是 S3v9 若仍不达标时的下一单变量候选（关遮蔽），但本轮先保持与 S3V8 严格同配方。

### 3.2 训练曲线旁证（仅作趋势，不作判决）

`ground_state_mix=0.15` 同课程段平均 `Mean reward`：旧 S2 resume 4000–6000 为 34.63、6000–9750 为 36.18；
新 S2 2500–4000 为 48.24、4000–6000 为 40.26（课程 0.15 段）。判决以 §3 部署侧数字为准。

### 3.3 反例排除

`sitstand_bench.py --only=rise` 对新 S2 输出「standing at end 100% / fell 100% / max tilt 99.6°」——
这是错误 126 同款**合取陷阱**（该 bench 的 `SEATED_Z/STANDING_Z` 判据只测高度与倾角各自占比，
不保证末态同时直立），**不得据此宣称起身成功**。正确判据为 §3 的 `end_up = (tilt<30) & (z>0.08)`。

## 4. 下一步：S3v9 单变量替换教师（已启动后台）

固化脚本 `.workbuddy/evidence/_ssh_helper/md_s3v9_optimal_teacher.py`（8/8 自检；导出管线 29/29）：
- 与 `official_s3v8_velstand_65d_hd1910` **完全同配方**（1024 envs × 2000 iters、24 steps/env、seed 42、
  S1b `model_3498.pt` warm start、`ENABLE_JOINT_MASKED_TEACHER = True`）；
- **唯一变量**：`MICRODUCK_STAND_TEACHER_PATH` 从旧 S2 `model_9749.pt` 换成新 S2 `model_5999.pt`；
- 新实验名 `official_s3v9_optimal_teacher_65d_hd1910`（独立目录，不覆盖旧证据），先 64×5 冒烟再正式；
- 完成后自动 G4 导出 + G5 `velstand_bench.py --only rise`，与 `g5_bench_s3v8_rise.log` 同仪器对照。

首次启动 `q7oBnB` 被 `gpu_idle()` 的 `util<15%` 判据假阻断（**错误 137**：Cursor 编辑器常驻造成稳定 27% util / 124 MiB，无 python CUDA 进程）；改为显存 + compute 进程名判据后重启，后台任务 `ANrixL`，状态写 `.workbuddy/evidence/official_s3v9_optimal_teacher_state.json`。

## 5. 边界

- 本节全部为 **mjlab 仿真现象**，尚未上真机、未开 autonomy；板 `192.168.50.216` 17:24 电压已降至 7.43 V（接近 7.20 V 守护触发线，建议充电）。
- S3v9 未出结果前，S4 SitStand 与真机起身均不据本警告修改；`ship_verdict=NOT_SHIPPABLE`。
