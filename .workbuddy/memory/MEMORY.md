# MicroDuck/flat-walk 长期记忆（全文 `MEMORY-full-20261224-10th.bak`）
SSOT=`docs/hardware/microduck-最优方案-价格硬件软件-2026-11-06.md`；全史=`docs/active/`+当日日志；错误 1–121 见犯错复盘清单。

## 常用入口
- ROOT=`E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15`；PY=`$ROOT/microduck-software/.venv-mjlab/Scripts/python.exe`
- `"$PY" -u "$ROOT/.workbuddy/scripts/microduck-toolbox/md_toolbox.py" --quick|--find KW|--describe ID`（178 条）
- 报告/适配卡在 `docs/active/`；HIL 仓 `ref-Microduck-with-Jetson/`(38ff5686，禁套 BAM)

## 状态（2026-12-24 20:5x）
- **训练**：S1 `1999`/S1b `3498` G4 全过；S2 断点续训 5000→9750 在跑（~21:30 完），`md_official_stack_chain.py`(26/26) 自动接 S3/S4。S3 适配 `95971d8`（env 教师/anchor、禁 XL330、yaw remap OFF、Patch 5 重置）。错误 112。
- **板态**：在线 `192.168.50.216`。扶正 `homed/ready/torque=true`、`policy=held`、`tilt 4.70°`、`autonomous=false`（`NOT_SHIPPABLE`）。robotd `4d318e58…`（PID48213，`/proc` exe sha 回读 OK），robotctl `303c3437`/autod `f7457026` 锚未变。
- **板上已落地**：错误113 三层修复+goal_raw 固件（`busStatus.native.joints[5].goal_raw` 实测），deploy 62/62 `stale=[]`；报告 `microduck-板上线落地-错误113与goal_raw-2026-12-24.md`。只读卡（身体/空间层/pickup/PS5/duck-ai）全 `COLLECTED_ONLY_NOT_PASS`；hello 40→73、PS5 未配对、App debug UNVERIFIED。
- **MOUNT yaw 已闭合**：错误121=多批用单一 old 撤销帧混用；按各批采数时在役 MOUNT 撤销后四批合并 Kabsch `[0.786266,-0.009888,-0.616887,0.033745]`（cond 306.08、批间≤2.16°、max 残差 4.29°/3.48°≤5°）。`head_imu.rs`+6 处 f32 单测期望重算、WSL 编译测试全绿、刷板回读 `4d318e58…`；闸门 rank3 证明 10/10、板 `--check ok=true`、`yaw_observable=true`；15Hz intent `reasons=["autonomous=false"]` 单条；head_imu 60 帧 58.78Hz。工具 `md_mount_yaw_pooled_solve.py`(8/8)，报告 `microduck-MOUNT-yaw四批合并闭合与扶正-2026-12-24.md`。扶正注意 `AUTO_RECOVER_MAX=2`（仅直立/重启清零）；起身 A 8/10、站住 3/10，sitstand `65d-8303fc`(XL330)。

## 🔴 铁律
- **官方硬件≠本板（错误 108–110）**：禁套 XL330/BMI088/61D·14D/v79/官方 App 通道/BAM；本板 HD-1910-C001 kp8、65D 含嘴、LSM6DSV16X、AIC3104，ID `{10-14,20-24,30-34}`；App hello 40/API 73；`:7788` PC relay。
- **官方=pollen-robotics，fanhao=血缘（错误 111）**：官方只指 `pollen-robotics/microduck`+`microduck_rl`；control.69/API73 是 fanhao 血缘固件。
- **总基准=fanhao 血缘**：HD-1910+Radxa Zero 3W+HAT+`imu_to_dxl` ID200；先判 plant；固件走 fanhao control 线；65D/15D；先适配走通再强化（错误 80）。官方为基础+9 仓交叉，只适配 plant/distribution，门禁不省。
- **几何边界**：可套官方 alpha MJCF 骨架，质量/惯量/动力学/IMU/MOUNT/姿态阈值/teacher 表须本板实测。
- **一手六条**：查消费点/≥2 独立一手/行号绑 sha/标口径/先查全/代码层≠distribution；`UNVERIFIED≠PASS`/负对照必红。
- **用户立规**：主动查资料；不拍板直接做但护栏不省；犯错即记；训练本机 4070+`.venv-mjlab`（禁提 4090D）；一问题一提交；固化成工具；禁明文凭据进自检/文档（错误 118）。

## 环境锚点
- WSL2 `MicroDuckUbuntu` 专做 aarch64 编译（错误 71）；`md_wsl_build.py --env|--build control69`；`wsl.exe -d MicroDuckUbuntu -- bash <LF脚本>`；`$()` 须落脚本（错误 107）。
- 仓 `chenshiyilisha/microduck-flat-walk`；`.workbuddy` 须 `git add -f`；`/run/{robotd,configd,media,tofd,padd}.sock`；服务 `mediad/tofd/padd/robotd/autod.service`；板凭据在用户级 `MEMORY.md`（`MD_SSH_PASS`）。

## 待办
①坐后倒 v3 探针（需 enable+sit_toggle，未开）②起身 N≥10（待定版 HD-1910 sitstand）③身体/空间层/pickup/PS5 只读已采，物理门未开 ④S2→S3→S4 后台链式 ⑤S2b DuckBuddy→FACE_UP 分层 ⑥backlog `docs/active/`。
