# MicroDuck/flat-walk 长期记忆（2026-12-25 第12次压缩；备份 `MEMORY-full-20261225-12th.bak`）
SSOT=`docs/hardware/microduck-最优方案-价格硬件软件-2026-11-06.md`；全史=`docs/active/`+每日日志；错误 1–136 见 `docs/active/microduck-一手查证防错规范-犯错复盘-2026-12-20.md`。

## 常用入口
- ROOT=`E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15`；PY=`$ROOT/microduck-software/.venv-mjlab/Scripts/python.exe`
- `"$PY" -u "$ROOT/.workbuddy/scripts/microduck-toolbox/md_toolbox.py" --quick|--find KW|--describe ID`（178 条）
- 报告在 `docs/active/`；HIL 仓 `ref-Microduck-with-Jetson/`(38ff5686，禁套 BAM)

## 当前状态（2026-12-25 16:3x）
- **板态（2026-12-25 17:24）**：在线 `192.168.50.216`。身体面朝下卸力：tilt `97.48°`，`gravity gx≈+0.94`，`fallen=true`，`torque=false`，`homed=false`，ID30=`0.850 rad`，电压 `7.43 V`。坐→站未闭合。`autonomous=false`，`NOT_SHIPPABLE`。错误 136：tilt≈100° 不得写成侧躺，须看 gx。
- **坐姿卸力 ID30 头姿（17:18）**：16:47 卸力坐姿 ID30=`-1.575 rad`（raw 1021），贴低头止点；alpha MJCF 复算头相机离脚底约 3 mm。用户「往后仰」方向对（`neck_pitch` 负=低头，raw 越大越抬头）。卸力后无力矩，动作窗口在卸力前慢抬。官方 REST 颈 `0.957` 是 XL330 落点，本板 Feetech 跳过 rest；本板卸力坐姿落点与官方反向。当前面朝下未发 ID30。报告 `docs/active/microduck-坐姿卸力ID30后仰与头接地判决-2026-12-25.md`。
- **统一安全守护已上板（16:3x，错误132–135）**：单进程 `md_safety_guard.py`（`0a3dd00b…`，25/25）+ `md-safety-guard.service`（`1487f92c…`，PID 26372，1Hz IDLE）取代并停用 `md-low-battery-sit.service`。四源 OR 全读 `robot.health`：≤7.20V/3s、舵机 `max_c≥70℃/3s`、看门狗2s（age>200ms 或 errors≥3 或 stale≥3）、CPU≥95℃/3s；触发 `robot.sound{alarm}`+S4c 真蹲下+relax（6s 超时兜底），软级 7.50V/65℃/CPU≥85℃或 throttle≥3 → `soft_warning`(禁 `robot.init` 上力)+`peck`+`degrade`(意图环抽帧 15→5Hz，真机实测 15.50→5.67→15.50Hz)。部署固化 `md_safety_guard_deploy.py`。**电压/温度阈值仍属推断待可控电源与温升实测；充电识别无一手引脚依据故不做**。报告 `docs/active/microduck-统一安全守护-四源OR与真机降频闭环-2026-12-25.md`。
- **卸力待机已闭合（12-25，错误129/130）**：官方+fanhao/kissqy「先坐下再卸力」，禁裸 relax。`robot.rest` 两缺口（`enabled=false` 时 `can_sit` 拒→摔 85.39°；飞特不支持 `rebootMotors`），旧 sitstand `65d-8303fc`（XL330 权重套 65D 壳）不真下蹲；换入本板自训 S4c `43e1d3ea…` 后真机 N=1 通过。固化 `md_sit_relax_mode.py`（8/8，`--arm/--restore/--status`）、`md_safe_relax.py`（10/10，sha `2739a5a6…`，`snap()["voltage"]` 已改 health 电压源）、`md_auto_bringup.py`（11/11，含 seated_safe 与 `__main__` 守卫）。**未闭合**：从坐姿卸力侧倒姿态 `robot.init`+`auto_recover`/`stand_test` 无法自扶正（`--restore` 反向对照同样失败，错误130），属起身线。报告 `docs/active/microduck-卸力待机闭合-S4c真蹲下与sha预检-2026-12-25.md`。
- **官方栈线全通 + S2 起身根因闭合（12-25 17:26）**：S1 `1999`/S1b `3498`/S2 `9749`/S3 `1999`/S4 `1999` 全 rc=0，G4 65D/15 ONNX 四项 PASS。阶段2：S3V8/S4B（+4000 无效）rise 0%，旧 S2 `9749` 原生 6 家族 rise 全 0%。S4c（`rise_bootstrap 0.75→4.0`）sit 100%/tip 100%/z 98.8%、仅 tilt 31.3° 前倾（错误126）；S4d（`upright_while_tall 6.0`）净回归（错误127）；S4e（`composite_upright_std 0.40→0.25`）sit 93%/rise 0%/tilt 32.2°，单变量线关闭。**单变量放大样本量 2048×6000=12.288M（零奖励/课程改动）得 `model_5999.pt`，G4 四项 PASS，同仪器 6 家族 rise 90.6–100%（旧 0%），根因=样本量不足**（仿真侧）。v8 遮蔽下 15.6–96.9%（face-up 15.6%，下一单变量候选）。已后台启动 S3v9（`md_s3v9_optimal_teacher.py`，与 S3V8 同配方只换 teacher→`5999`，任务 `ANrixL`（错误137 GPU判据修正））。报告 `docs/active/microduck-S2大样本起身突破与S3v9重训-2026-12-25.md`。
- **两真机问题分开**：①翻身=stand_test face_up OOD + auto_recover 无仰躺分支；②头顶地起身过冲=A/B 降 `action_scale 1.0→0.8` 非干净对照且更差，已回滚 1.0。**错误128 翻案**：在役 stand 权重是 Ley-WL `f8612a5f`（12-21 由 clearance `973dcb32` 回滚），a481 仅备份；第三方穷尽后最优=`docs/active/microduck-查资料最优方案-第三方权重穷尽与65D反向起点课程-2026-12-25.md`。
- **MOUNT yaw 已闭合**：错误121=多批混用单一 old 撤销帧；四批合并 Kabsch `[0.786266,-0.009888,-0.616887,0.033745]`（cond 306、残差 4.29°/3.48°≤5°）刷板 `4d318e58…`，闸门 rank3 10/10。ID30/坐后倒：`neck_pitch(joints[5])` 判 OVERLOAD；v3 探针 sha 门现拦 XL330 在役 sitstand。

## 🔴 铁律
- **官方硬件≠本板（错误108–110）**：禁套 XL330/BMI088/61D·14D/v79/官方 App 通道/BAM；本板 HD-1910-C001 kp8、65D 含嘴、LSM6DSV16X、AIC3104，ID `{10-14,20-24,30-34}`；App hello 40/API 73。
- **官方=pollen-robotics，fanhao=血缘（错误111）**：control.69/API73 是 fanhao 血缘固件；总基准=fanhao 硬件（HD-1910+Radxa Zero 3W+HAT+`imu_to_dxl` ID200），先判 plant，65D/15D，适配走通再强化（错误80）。
- **几何边界**：可套官方 alpha MJCF 骨架，质量/惯量/动力学/IMU/MOUNT/姿态阈值/teacher 表须本板实测。
- **一手六条**：查消费点/≥2 独立一手/行号绑 sha/标口径/先查全/代码层≠distribution；`UNVERIFIED≠PASS`/负对照必红。高频坑：73 `Restart=always` 旧 inode 复活须 `kill -9` 回读 `/proc/<pid>/exe`；77 `mdsudo.sh` 须包 `sh -c`；90 `&&` 短路读旧证据 JSON；100 `enable --now` 不重启已 active 服务；132 `nominal_voltage` 是常量；133 常驻脚本必须自带主循环、自检须覆盖跨周期状态。
- **用户立规**：主动查资料；不拍板直接做但护栏不省；犯错即记；训练本机 4070+`.venv-mjlab`（禁提 4090D）；一问题一提交；固化成工具；禁明文凭据进自检/文档（错误118）。

## 环境锚点
- WSL2 `MicroDuckUbuntu` 专做 aarch64 编译（错误71）；`md_wsl_build.py --env|--build control69`；`wsl.exe -d MicroDuckUbuntu -- bash <LF脚本>`；`$()` 须落脚本（错误107）。
- 仓 `chenshiyilisha/microduck-flat-walk`；`.workbuddy` 须 `git add -f`；`/run/{robotd,configd,media,tofd,padd}.sock`；服务 `mediad/tofd/padd/robotd/autod/md-perception-intent/md-low-battery-sit.service`；凭据见用户级 `MEMORY.md`（`MD_SSH_PASS`）。白名单 13 仓，已清 52 项/5.27GB。

## 待办
①坐后倒 v3 探针（待 HD-1910 sitstand 定版）②板在线定版 HD-1910 sitstand 上板+起身 N≥10 ③PS5 配对（需人按 Create+PS）、App 活体、身体/空间层/pickup 物理门 ④`hYenOD` 2048×6000 大样本 StandUp ⑤S4f `posture_stillness` 倾角门 25/60→15/35 干净单变量（31.29° 静止门 0.9555→0.1464、坐姿 5° 仍 1.0；待 GPU 空出）⑥7.20V 低电触发可控电源降压验证、板充电 ⑦backlog `docs/active/`。
