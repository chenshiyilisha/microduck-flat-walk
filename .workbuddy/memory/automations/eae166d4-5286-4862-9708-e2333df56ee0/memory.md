# 轮滑 formal 训练重启核查（automation eae166d4）

## 任务
轮滑 formal 训练 `microduck_roller_hd1910` / run `hd1910_roller_formal_1107_formal` 此前
iter 262/4000 因 CUDA/TDR 崩溃成僵尸，2026-11-07 ~13:46 被 kill 并从零重启（MUJOCO_ITERS=10
降迭代规避 TDR）。本自动化按序核查 7 项并报告，不做任何破坏性操作。

## 历次执行
### 2026-11-07 16:30 (首跑)
- 状态=训练中健康。
- 最新 run 目录：`logs/rsl_rl/microduck_roller_hd1910/2026-11-07_13-47-27_hd1910_roller_formal_1107_formal/`
  （旧 `2026-11-07_11-28-22_...` 保留诊断，未使用）。
- 进程存活：train_roller.sh(PID121) + train.exe(PID131) 均 alive。
- GPU：nvidia-smi GPU0(RTX4070) 显存 3567MiB / util 75%，python.exe(PID26808) 占卡。
- 日志：`Training with: device=cuda:0`，CUDA error 计数 0。
- checkpoint：最新 model_2800.pt，累计 29 个 → 进度 2800/4000 = 70%；
  elapsed 02:32:12，ETA 01:04:27（约 17:35 到 4000）。
- 判断：满足"进程在 + GPU 进程 + cuda:0/有迭代打印" → 健康运行。MUJOCO_ITERS=10 已越过
  原崩溃点 262。未跑评测（等自然到 4000 才走 §5 评测分支）。
- 项目记忆 `.workbuddy/memory/2026-11-07.md` 末尾已追加结论行。
