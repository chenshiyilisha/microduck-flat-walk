# MicroDuck/flat-walk 长期记忆（全文 `MEMORY-full-20261224-10th.bak`）
SSOT=`docs/hardware/microduck-最优方案-价格硬件软件-2026-11-06.md`；全史=`docs/active/`+当日日志；错误 1–123 见犯错复盘清单。

## 常用入口
- ROOT=`E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15`；PY=`$ROOT/microduck-software/.venv-mjlab/Scripts/python.exe`
- `"$PY" -u "$ROOT/.workbuddy/scripts/microduck-toolbox/md_toolbox.py" --quick|--find KW|--describe ID`（178 条）
- 报告/适配卡在 `docs/active/`；HIL 仓 `ref-Microduck-with-Jetson/`(38ff5686，禁套 BAM)

## 状态（2026-12-25 03:3x）
- **官方栈线全通**：S1 `1999` / S1b `3498` / S2 `9749`（断点 5000→9750）/ S3 `1999`（VelStand，teacher=S2/anchor=S1b）/ S4 `1999`（SitStand 从零）全 rc=0；G4 65D/15 ONNX 四项 PASS（错误123：S3 导出须传 `s3_env`，链脚本 28/28 已修）。产物 `.workbuddy/evidence/official_s*.onnx`；`official_stack_chain_state.json`=`CHAIN_DONE`。
- **板态**：12-25 03:31 离线（PROBE_RC_NONZERO），零物理写。12-24 21:03 最后在线态：tilt `4.70°` / homed / torque / `policy=held` / `autonomous=false` / `ship_verdict=NOT_SHIPPABLE`，robotd `4d318e58…`；15Hz intent `reasons=["autonomous=false"]`。`pad none paired`，App debug UNVERIFIED。
- **板上已落地**：错误113 三层修复+goal_raw 固件（`goal_raw` 实测），deploy 62/62 `stale=[]`（报告 `microduck-板上线落地-错误113与goal_raw-2026-12-24.md`）；身体/空间层/pickup/PS5/duck-ai 只读卡全 `COLLECTED_ONLY_NOT_PASS`。
- **MOUNT yaw 已闭合**：错误121=多批用单一 old 撤销帧混用；按各批在役 MOUNT 撤销后四批合并 Kabsch `[0.786266,-0.009888,-0.616887,0.033745]`（cond 306、批间≤2.16°、残差 4.29°/3.48°≤5°）；`head_imu.rs`+6 处 f32 期望重算、WSL 编译测试全绿、刷板 `4d318e58…`；闸门 rank3 10/10、`yaw_observable=true`；head_imu 60 帧 58.78Hz。工具 `md_mount_yaw_pooled_solve.py`(8/8)，报告 `microduck-MOUNT-yaw四批合并闭合与扶正-2026-12-24.md`。扶正先查 `AUTO_RECOVER_MAX=2`（仅直立/重启清零）；起身 A 8/10、站住 3/10。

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
①坐后倒 v3 探针（`probe_sit_backfall_id30.py` 11/11，sha 门现拦 XL330）②板在线后定版 HD-1910 sitstand 上板+起身 N≥10 ③PS5 配对（需人按 Create+PS）、App 活体、身体/空间层/pickup 物理门 ④S2b DuckBuddy→FACE_UP 分层 ⑤backlog `docs/active/`。
