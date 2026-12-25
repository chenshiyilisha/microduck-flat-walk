# MicroDuck/flat-walk 长期记忆（2026-12-25 第13次压缩；备份 `MEMORY-full-20261225-13th.bak`）
SSOT=`docs/hardware/microduck-最优方案-价格硬件软件-2026-11-06.md`；全史=`docs/active/`+每日日志；错误 1–142 见 `docs/active/microduck-一手查证防错规范-犯错复盘-2026-12-20.md`。

## 常用入口
- ROOT=`E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15`；PY=`$ROOT/microduck-software/.venv-mjlab/Scripts/python.exe`
- `"$PY" -u "$ROOT/.workbuddy/scripts/microduck-toolbox/md_toolbox.py" --quick|--find KW|--describe ID`（178 条）；报告在 `docs/active/`；HIL 仓 `ref-Microduck-with-Jetson/`(38ff5686，禁套 BAM)

## 当前状态（2026-12-25 18:5x）
- **板态（18:39 回归，13/13 READY）**：`ExecStart=/opt/robot/fanhao/robotd`，PID 1037，在役 exe/disk sha `35dea892f8a2…`（17:15 control.69 重编译刷板，本地 ELF 同 sha）。扶正 13.53s `AUTO_BRINGUP_OK`（tilt 3.69°）→ `md_safe_relax.py` 3.53s `SAFE_RELAX_OK`（坐姿 27.50°→relax 后 11.23°/torque=false/fallen=false）；现坐姿卸力待机 7.79V(75%)/CPU 70℃/50Hz，**仍须插电**。MOUNT 证据按 VERIFIED_REBUILD 重绑 `35dea892`+`pid_start=1623`（四元数未改，直立 HOME 独立残差 2.3321°≤5°），提权重启 `md-perception-intent` PID 24754，`GATE_BLOCKED` 仅剩 `autonomous=false`。黑匣子 `md-power-blackbox.service` active PID 14950（265 帧）。`ship_verdict=NOT_SHIPPABLE`。报告 `docs/active/microduck-板回归就绪与MOUNT重签闭环-2026-12-25.md`；错误139–142 已入复盘。
- **离线准备（18:2x）**：`md_power_blackbox.py`(14/14)+unit+deploy（只读黑匣子，10Hz 姿态+1Hz EMA 电压，1Hz fsync 留掉电最后点；一手 `robotd/src/main.rs:105,114-119,2862,4031-4041`+`io.rs:84-86` 确认无法分辨几十 ms 塌压）、`md_board_rejoin.py`(12/12，板回来一条命令只读体检 fail-closed)、`md_s3v9_verdict.py`(7/7，S3v9 后同仪器 G5+handoff gate)。错误138：`velstand_bench` 表是行=6 家族/列=策略/单元格内联 `rec=..`，非 `sitstand_bench` 指标行。报告 `docs/active/microduck-板离线期间离线准备-2026-12-25.md`。
- **统一安全守护（16:3x，错误132–135）**：单进程 `md_safety_guard.py`(`0a3dd00b…`,25/25)+`md-safety-guard.service` 取代并停用 `md-low-battery-sit.service`。四源 OR 读 `robot.health`：≤7.20V/3s、`max_c≥70℃/3s`、看门狗2s、CPU≥95℃/3s → `robot.sound{alarm}`+S4c 真蹲下+relax(6s兜底)；软级 7.50V/65℃/CPU≥85℃或throttle≥3 → `soft_warning`(禁 `robot.init`)+`peck`+`degrade`(15→5Hz，真机实测)；部署 `md_safety_guard_deploy.py`。**电压/温度阈值属推断，待可控电源/温升实测；无充电引脚依据故不做充电识别**。报告 `docs/active/microduck-统一安全守护-四源OR与真机降频闭环-2026-12-25.md`。
- **坐姿卸力已闭合（错误129/130）**：官方+fanhao/kissqy「先坐下再卸力」，禁裸 relax；`robot.rest` 两缺口（enabled=false 时 can_sit 拒、飞特不支持 rebootMotors），换本板 S4c `43e1d3ea…` 真机 N=1 通过。固化 `md_sit_relax_mode.py`/`md_safe_relax.py`(health 电压源)/`md_auto_bringup.py`（含 seated_safe、`__main__` 守卫）。**未闭合**：坐姿卸力侧倒后 `robot.init`+`auto_recover`/`stand_test` 无法自扶正（错误130）。ID30 头姿 `neck_pitch(joints[5])` 负=低头，卸力落点贴低头止点 `-1.575rad`，见 `docs/active/microduck-坐姿卸力ID30后仰与头接地判决-2026-12-25.md`。
- **官方栈线与 S2 起身突破（17:26）**：S1 `1999`/S1b `3498`/S2 `9749`/S3 `1999`/S4 `1999` 全 rc=0，G4 四项 PASS。S3V8/S4B/S4c/S4d/S4e rise 均 0%（S4c 仅 tilt 31.3° 前倾，错误126/127）。**单变量放大样本量 2048×6000=12.288M 得 `model_5999.pt`，6 家族 rise 90.6–100%（旧 0%），根因=样本量不足**（仿真）。v8 遮蔽负对照 15.6–96.9%（face-up 15.6%，下一单变量候选）。S3v9 与 S3V8 同配方只换 teacher→`5999`，后台 `ANrixL` 训练中（错误137 GPU 判据修正）。报告 `docs/active/microduck-S2大样本起身突破与S3v9重训-2026-12-25.md`。
- **MOUNT yaw 已闭合（错误121）**：四批合并 Kabsch `[0.786266,-0.009888,-0.616887,0.033745]`（cond306、残差4.29°/3.48°≤5°）刷板 `4d318e58…`，闸门 rank3 10/10；坐后倒 v3 探针 sha 门拦 XL330 在役 sitstand。错误128 翻案：在役 stand=`f8612a5f`(Ley-WL)，a481 仅备份；第三方穷尽见 `docs/active/microduck-查资料最优方案-第三方权重穷尽与65D反向起点课程-2026-12-25.md`。

## 🔴 铁律
- **官方硬件≠本板（错误108–110）**：禁套 XL330/BMI088/61D·14D/v79/官方 App/BAM；本板 HD-1910-C001 kp8、65D 含嘴、LSM6DSV16X、AIC3104、ID `{10-14,20-24,30-34}`；App hello 40/API 73。
- **官方=pollen-robotics，fanhao=血缘（错误111）**：control.69/API73 属 fanhao 血缘；总基准=fanhao 硬件（HD-1910+Radxa Zero 3W+HAT+`imu_to_dxl` ID200），先判 plant、65D/15D，适配走通再强化（错误80）。
- **几何边界**：可套官方 alpha MJCF 骨架，质量/惯量/动力学/IMU/MOUNT/姿态阈值/teacher 表须本板实测。
- **一手六条**：查消费点/≥2 独立一手/行号绑 sha/标口径/先查全/代码层≠distribution；`UNVERIFIED≠PASS`/负对照必红。高频坑：73 `Restart=always` 旧 inode 须 `kill -9` 回读 `/proc/<pid>/exe`；77 `mdsudo.sh` 包 `sh -c`；90 `&&` 短路读旧 JSON；100 `enable --now` 不重启 active；132 `nominal_voltage` 是常量；133 常驻脚本自带主循环且自检覆盖跨周期状态；137 GPU 空闲看显存+compute 进程名非瞬时 util；139 血缘先读 `ExecStart` 禁硬编码 daemon 路径；140 多行 JSON 用 `raw_decode` 禁逐行+`head -c` 截断；141 刷板后 MOUNT 重签须 VERIFIED_REBUILD 三道硬门（exe==disk==本地 ELF==EXPECTED_SHA、head_imu.rs 常量一致、直立残差≤5°）+ 提权重启 intent；142 `head_imu.stream` accel 已是 `to_head(MOUNT)` 后的 head 系向量，残差禁二次变换。
- **用户立规**：主动查资料；不拍板直接做但护栏不省；犯错即记；训练本机 4070+`.venv-mjlab`（禁提 4090D）；一问题一提交；固化成工具；禁明文凭据进自检/文档（错误118）。

## 环境锚点
- WSL2 `MicroDuckUbuntu` 专做 aarch64 编译（错误71）；`md_wsl_build.py --env|--build control69`；`wsl.exe -d MicroDuckUbuntu -- bash <LF脚本>`；`$()` 须落脚本（错误107）。
- 仓 `chenshiyilisha/microduck-flat-walk`；`.workbuddy` 须 `git add -f`；`/run/{robotd,configd,media,tofd,padd}.sock`；服务 `mediad/tofd/padd/robotd/autod/md-perception-intent/md-safety-guard.service`；凭据见用户级 `MEMORY.md`（`MD_SSH_PASS`）。白名单 13 仓，已清 52 项/5.27GB。

## 待办
①板插电/稳定供电 → 供电 A/B/C/D 对照 + 可控电源 7.20V 降压与 CPU 75/85℃ 阈值实测（阈值仍推断） ②S3v9 完成后 `md_s3v9_verdict.py`（ETA ~20:09），若仍不足则单变量去/改 v8 遮蔽 ③HD-1910 sitstand 定版上板+起身 N≥10、坐后倒 v3 探针 ④S4f `posture_stillness` 倾角门 25/60→15/35 干净单变量（待 GPU 空）⑤侧倒自扶正分支 ⑥PS5 配对（需人按 Create+PS）、App 活体、物理门 ⑦backlog `docs/active/`。
