# MicroDuck/flat-walk 长期记忆（2026-12-25 第11次压缩；备份 `MEMORY-full-20261225-11th.bak`）
SSOT=`docs/hardware/microduck-最优方案-价格硬件软件-2026-11-06.md`；全史=`docs/active/`+每日日志；错误 1–132 见 `docs/active/microduck-一手查证防错规范-犯错复盘-2026-12-20.md`。

## 常用入口
- ROOT=`E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15`；PY=`$ROOT/microduck-software/.venv-mjlab/Scripts/python.exe`
- `"$PY" -u "$ROOT/.workbuddy/scripts/microduck-toolbox/md_toolbox.py" --quick|--find KW|--describe ID`（178 条）
- 报告/适配卡在 `docs/active/`；HIL 仓 `ref-Microduck-with-Jetson/`(38ff5686，禁套 BAM)

## 当前状态（2026-12-25 12:2x）
- **官方栈线全通**：S1 `1999`/S1b `3498`/S2 `9749`/S3 `1999`/S4 `1999` 全 rc=0，G4 65D/15 ONNX 四项 PASS。阶段2 补跑：S3V8 `1999` rise 6类全 0%；S4B `5998` sit 96%/rise 0%（同配方+4000 无效）。决定性一手：`md_standup_rise_probe.py --mask-joints` 喂本板 S2 教师仍 0% ⇒ S3 起身根因在 S2 教师。S4c（`rise_bootstrap 0.75→4.0`）sit 100%/tip 100%/z 98.8%、仅 tilt 31.3° 前倾（非起不来而是站不正，错误126）；S4d（`upright_while_tall 1.5→6.0`）净回归 sit 13%/refused 58%（错误127）。S4e 以 S4c 干净基线仅改 `composite_upright_std 0.40→0.25` 已完成 `PHASE3_DONE`（G4/G5 PASS；sit 93%/rise 0%/max tilt 32.2° vs S4c 31.29°，收紧乘积 upright 标准差未治前倾，该单变量线关闭）。训练差三因=20×样本量差+物理参数未闭合+加性奖励妥协盆地（详见 `microduck-训练效果差资料查证与根因对照-2026-12-25.md`）。
- **板态**：12-25 11:5x 在线，`robotd` PID 9606 sha `4d318e58…`（goal_raw 固件），tilt `3.37°`/ready/homed/torque/`policy=held`/`autonomous=false`/`MOUNT_CALIBRATED=True`，15Hz intent plan-only 唯一原因 `autonomous=false`；`ship_verdict=NOT_SHIPPABLE`。板上错误113 三层修复+goal_raw 部署 62/62 `stale=[]`。
- **两真机问题分开**：①翻身=stand_test face_up OOD + auto_recover 无仰躺分支；②头顶地起身过冲=A/B 降 `stand_test action_scale 1.0→0.8` 非干净对照且更差，已保守回滚 1.0。**错误128 翻案**：在役 stand 权重是 Ley-WL `standup_hd1910_823g_20000` `f8612a5f`（12-21 21:42 由 clearance `973dcb32` 回滚而来，已在役真机实测），a481 仅备份；第三方权重路线已穷尽（a481/823g/clearance/witcheer/roll/sitstand 均不足），最优=`docs/active/microduck-查资料最优方案-第三方权重穷尽与65D反向起点课程-2026-12-25.md`：65D/HD-1910 StandUp 从零重训 ≥12M env-steps（后台 `hYenOD` 等 S4e 完 → 4096×5 或 2048×5 冒烟 → 4096×3000 或 2048×6000），课程/奖励不变只放大样本量；若冻结再依次单变量 `body_ang_vel -0.05→-0.025`、`action_rate_l2 终值 -1.0→-0.6`、真实失败姿态反向起点、原始头部目标平方误差。
- **MOUNT yaw 已闭合**：错误121=多批混用单一 old 撤销帧；四批合并 Kabsch `[0.786266,-0.009888,-0.616887,0.033745]`（cond 306、残差 4.29°/3.48°≤5°）刷板 `4d318e58…`，闸门 rank3 10/10。
- **ID30/坐后倒**：`neck_pitch(joints[5])` 判 OVERLOAD；动态头部 jerk→躯干后掀→后仰悬臂扭矩超限，静态 0.09198 Nm 不足解释 0.15 Nm；v3 探针 sha 门现拦 XL330 在役 sitstand。

## 🔴 铁律
- **官方硬件≠本板（错误108–110）**：禁套 XL330/BMI088/61D·14D/v79/官方 App 通道/BAM；本板 HD-1910-C001 kp8、65D 含嘴、LSM6DSV16X、AIC3104，ID `{10-14,20-24,30-34}`；App hello 40/API 73。
- **官方=pollen-robotics，fanhao=血缘（错误111）**：control.69/API73 是 fanhao 血缘固件；总基准=fanhao 硬件（HD-1910+Radxa Zero 3W+HAT+`imu_to_dxl` ID200），先判 plant，65D/15D，适配走通再强化（错误80）。
- **几何边界**：可套官方 alpha MJCF 骨架，质量/惯量/动力学/IMU/MOUNT/姿态阈值/teacher 表须本板实测。
- **一手六条**：查消费点/≥2 独立一手/行号绑 sha/标口径/先查全/代码层≠distribution；`UNVERIFIED≠PASS`/负对照必红。
- **用户立规**：主动查资料；不拍板直接做但护栏不省；犯错即记；训练本机 4070+`.venv-mjlab`（禁提 4090D）；一问题一提交；固化成工具；禁明文凭据进自检/文档（错误118）。

## 环境锚点
- WSL2 `MicroDuckUbuntu` 专做 aarch64 编译（错误71）；`md_wsl_build.py --env|--build control69`；`wsl.exe -d MicroDuckUbuntu -- bash <LF脚本>`；`$()` 须落脚本（错误107）。
- 仓 `chenshiyilisha/microduck-flat-walk`；`.workbuddy` 须 `git add -f`；`/run/{robotd,configd,media,tofd,padd}.sock`；服务 `mediad/tofd/padd/robotd/autod.service`；板凭据在用户级 `MEMORY.md`（`MD_SSH_PASS`）。白名单 13 仓，已清 52 项/5.27GB。

- **低电量坐姿卸力守护（12-25，错误132，离线未上板）**：板端 `[safety] battery_empty_shutdown=false`，耗尽直接欠压掉力；开官方 6.6V 关机也救不了 HOME 保持态（`can_sit` 拒）且无下蹲余量。按白名单 `jlckfb/easyduck` `low_battery.rs` 状态机写 `md_low_battery_sit.py`（11/11）+ `md-low-battery-sit.service`：实时电压只读 `robot.health.battery.volts`（`busStatus.nominal_voltage` 是 8.0V 常量，**错误132**），7.20V 连续3s 去抖→`--arm` S4c→真蹲下膝角≥0.60rad+policy=sit 持续0.5s→relax，6s 超时兜底断力，>7.40V 满3s 解锁仍断力，不关机。板 15:5x 离线（ping 不通，疑似耗尽关机），阈值推断待可控电源降压验证。报告 `docs/active/microduck-低电量坐姿卸力守护-易鸭状态机适配-2026-12-25.md`。
- **卸力待机已闭合（12-25，错误129/130）**：按官方 daemon 0.15.2 / control.69 v39 + fanhao/kissqy Select 长按 2s「先坐下再卸力」，禁裸 relax。本板 `robot.rest` 两缺口（`enabled=false` 时 `can_sit` 拒→站立摔 85.39°；飞特不支持 `rebootMotors`），旧 sitstand `65d-8303fc`（XL330 权重套 65D 壳）`sit_toggle` 只切 `policy="sit"` 膝角仍≈HOME。**换入本板自训 S4c 65D/HD-1910 `43e1d3ea…`（sim sit 100%）后真机 N=1 闭合**：膝 0.061/0.026→1.279/1.082 rad、tilt 26.87°→卸力后 10.17° 恒定 4.8 s、torque=false/fallen=false。固化 `md_sit_relax_mode.py`（8/8，sha `2cad3009…`，`--arm/--restore/--status`）与 `md_safe_relax.py`（9/9，sha `cbab93bb…`，新增 loaded sitstand sha 白名单预检），板端 sitstand 槽已 `--arm` 到 S4c；`md_auto_bringup.py` 回滚与 `relax_probe.sh` 已接入安全入口。**未闭合**：从「坐姿卸力侧倒」姿态 `robot.init`+`auto_recover`/`stand_test` 无法自扶正（换回旧权重同样失败，错误130），属起身线而非卸力线；板当前躺倒卸力安全态（tilt ~74°/torque=false），扶正后直接跑 `md_safe_relax.py` 即可。报告 `docs/active/microduck-卸力待机闭合-S4c真蹲下与sha预检-2026-12-25.md`。

## 待办
①坐后倒 v3 探针（待 HD-1910 sitstand 定版）②板在线定版 HD-1910 sitstand 上板+起身 N≥10 ③PS5 配对（需人按 Create+PS）、App 活体、身体/空间层/pickup 物理门 ④大样本 StandUp 队列 `hYenOD`（≥12M env-steps）⑤S4f `posture_stillness` 倾角门 25/60→15/35 干净单变量（31.29° 静止门 0.9555→0.1464、坐姿 5° 仍 1.0；待 GPU 空出）⑥backlog `docs/active/`。
