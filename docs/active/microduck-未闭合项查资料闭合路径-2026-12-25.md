# 未闭合项查资料闭合路径（2026-12-25 19:2x）

> 触发：用户「把未闭合的查资料研究一下，看如何闭合」。
> 范围：项目 `MEMORY.md` 待办 ①–⑦ + 上一轮「真机身体化」暴露的坐姿→直立 / 抬头探索硬门。
> 方法：官方文档 / 一手源码 / 血缘实测交叉印证；不凭猜测改阈值，不占 GPU，不写板。

## 1. 总判断

**9 项未闭合里，真正卡住「抬头探索外界」的不是头部控制协议，而是第一层姿态分类死区 + 供电余量，第二层才是 sitstand 定版权重。**

上一轮 `robot.enable {on:true}` 后 `policy=walk`、tilt 11.23°→42.72°，我最初归因为「在役 sitstand `43e1d3ea` rise 0% 把身子搞歪」。一手查证**推翻了这个归因**：`policy=walk` 是 `control.rs:860-895` 的 `Net::Walk` 标签，说明 `self.sit == Sit::Up`，**sitstand 网络根本没参与**。真正路径是 `posture.rs:59-105` 把上力后的姿态判为 `Unsure`（或 `Lying`）→ `main.rs:5388` `leave_seat()` → `Net::Walk` 接管蹲姿 → 后仰。这是本轮最重要翻案（错误 147）。

新固化只读审计 `md_unclosed_audit.py`（8/8 自检，含合成 HOME14/SEAT_POSITION/侧躺/Unsure 负对照），精确复刻 `posture.rs::classify` 与同一份 alpha MJCF，一条命令给出 9 项状态与当前分类。

## 2. 未闭合项闭合表

| # | 未闭合项 | 当前状态（一手实测） | 闭合判据与精确动作 | 层 |
|---|---|---|---|---|
| A | **坐姿→直立 / 抬头探索** | 卸力态 `posture::classify=Unsure`（height_ratio 0.5944、tilt 29.195°）；`hsg.ready=false`、max_joint_error 119.14°；在役 `sitstand=65d-43e1d3ea`（sim sit 100% / rise 0%） | ①稳定供电使 `robot.init` ramp 到 `SEAT_POSITION` 且**上力后复算** `height_ratio<0.5`（tilt≤45°）②HD-1910 65D sitstand 定版上板（rise+sit 双达标）③`robot.do sit_toggle` → 直立 HOME（`hsg.ready=true`）→ `calibrationHead` 抬头扫视 | 供电→分类→权重 |
| B | 起身 N≥10 / 坐后倒 v3(ID30) | v3 探针门 `NO_APPROVED_SITSTAND_SHA` / `SITSTAND_NOT_IN_SERVICE`；真机 N≥10 未做 | 定版 sitstand SHA 写入 `robotd.toml` → `probe_sit_backfall_id30.py --check-gate --sitstand-model <sha>` → `--run N`；起身 N≥10 等 C 项判决后的 walk 候选 | 权重 |
| C | S3v9 判决 | `S3V9_RUNNING`（teacher=`5999`），19:1x GPU 76% / 2863 MiB，ETA ~00:5x | `PHASE_DONE` → `md_s3v9_verdict.py --run`（同仪器 G5 + `--handoff-s 2.0`）；不足则单变量去/改 v8 遮蔽 | 训练 |
| D | S4f `posture_stillness` 25/60→15/35 | 源码梯度已证（25°–60° 给 31° 静态前倾 ~96% 峰值），候选未训练 | GPU 空后以环境变量单变量开关，1024×2000 从零重训 + 同仪器 G5 对照 | 训练 |
| E | 侧倒自扶正 / 仰躺翻身与头顶地起身分离 | `face_up` 为 OOD；`roll_hd1910_823g_10000` 是前滚翻非侧滚；fanhao 库无手写侧滚 | 先侧滚翻身至 `|gy|/norm ≥ sin45°` 或 face-down，再头顶地起身；`face_up_roll_max=±90°` 逆向课程或两阶段分开训（HUMANUP / struggle3 结构） | 训练 |
| F | 供电抗塌 / 阈值标定 / CPU 热降级 | 7.20/7.50 V 与 CPU 75/85 ℃ 仍**推断**；电压 7.79→7.73→7.67 V 持续下降；日志见 `bus read failed missing IDs [..]`；黑匣子 1 Hz EMA(~10 s) 抓不到几十 ms 塌压 | 硬件加固 + 外部 ADC/示波器 + 稳定供电后 A/B/C/D 降压标定；未标定前**不改在役阈值** | 硬件 |
| G | ToF 物理执行 | `gate_ok` 三条件 `autonomous=false / fallen_unknown_or_true / pad_driving` 仍关，plan-only fail-closed | 先闭合 A/B 使 fallen 可判、姿态可控，再按物理门 runbook 单变量放开 `--approve`（`NOT_SHIPPABLE` 下不启 autonomous） | 安全门 |
| H | boot-recovery-net 防变砖 | 刷板回滚全靠人工备份链 | 官方 `robot-boot-check.timer/service` + 谓词 + `golden` symlink + `robot-rescue` + `rescued` 循环保护，接入本板 flash 备份链 | 工程 |
| I | PS5 配对 / App 活体 / 物理门 | 需人按 Create+PS、物理确认 | `btmgmt bondable on → pair → trust → 立即 connect`；App 活体与物理门留人工 | 外部 |

## 3. A 项一手依据链（为什么先卡在分类而不是头舵机）

| 一手 | 事实 |
|---|---|
| `robotd/src/posture.rs:27-34,59-105` | `LYING_TILT_DEG=45`、`SEATED_BELOW=0.5`、`STANDING_ABOVE=0.8`；`height = -attitude.rotate(feet)[2]`，`feet` 为 alpha MJCF 双脚 site 均值，`trunk_height_m=0.12`（`kinematics/src/lib.rs:135`）。`Unsure` 刻意不交 rise，因为 rise 只从真座椅安全 |
| `robotd/src/main.rs:1076-1084` | 「a duck in its seat is held there by a latch … What ends a sit is `robot.do sit_toggle`, and a client cannot know which of the two to send without this」 |
| `robotd/src/main.rs:4062-4078,7837` | `sit_toggle` 仅在主循环 `snapshot.enabled && bringup==Ready` 时处理；`robot.do sit_toggle` 需要 `policies.sitstand.is_some()`（在役有） |
| `robotd/src/main.rs:5370-5392` | 策略接管瞬间复测 `posture::classify`：`Seated && has_sitstand` → `settle_then_rise()`；其他 verdict → `controller.leave_seat()` + gait 接管 |
| `robotd/src/control.rs:678-740,860-895` | `settle_then_rise()` 设 `sit=Sitting, auto_rise=true`；`step()` 依 `sit` 选 `Net::SitStand` 标签 `sit`/`rise`，`Sit::Up` 才选 `Net::Walk` 标签 `walk` |
| `robotd/src/main.rs:5436` | 17:15 固件 `HD1910_SEATED_BRINGUP_20261225`：坐姿起身交 sitstand，不走站立 HOME |
| `robotd/src/main.rs:7920-7955` | `robot.head` 只喂策略观测、不驱动头舵机；`robot.calibrationHead` 要 policy/autonomy off + 零 twist + 直立 HOME，TTL 1–2000 ms |
| `home_start.rs:107-165` | `ready` 需 home_phase + 关节全新鲜 + IMU 就绪 + 扭矩确认 + 最大关节误差 ≤5° + tilt ≤10° 连续 3 帧 |

**已实测复算**（`md_unclosed_audit.py --json`，19:2x 卸力态）：`height_ratio=0.5944 / tilt=29.195° / posture=Unsure`；合成 HOME14 复算 0.975≈97%（与 `posture.rs:15` 注释一致），SEAT_POSITION 复算 `<0.5 → Seated`，侧躺 → `Lying`。

**边界**：当前 `Unsure` 是**卸力态**读数，不能代表上力后；上一轮 `robot.init` 后 `max_joint_error=73.23°`、膝 1.273/−1.255 rad 已接近 `SEAT_POSITION` 的 ±1.35，但 `policy=walk` 证明上力 ramp 后分类仍未落 `Seated`。是否由稳定供电让关节到位即可落入 `Seated`，属**推断，待上力后复算验证**，不写成已闭合。

## 4. F 项供电闭合试验卡（血缘一手）

`replica/docs/HD1910-20261013-夜-掉电-舵机D与蹭地.md` §2 / §1.3、`HD1910-20261012-夜-IMU校准与首次迈步.md` §6、`HD1910-20261011-kissqy-walk上机实测.md:68-73` 与 `HD-1910训练前数据清单.md:32,127,164` 交叉一致：

1. **供电根因**：走路/起身 15 舵机同时发力，电流冲击致整机掉电，无关机过程；新卡舵机端最后读到约 3.9 V；PD 移动电源过流退回 5 V → 站不到位 → 重复 HOME 循环。robotd 电压 0.5–1 s 一点且平滑，**几十毫秒跌落看不到**（与本板 `md_power_blackbox` 的 1 Hz EMA 同源盲区）。
2. **硬件加固**：10 A 电源 + 16–18 AWG 短粗硅胶线 + XT30/XT60 + 电源输入端并 1000–2200 µF 电解电容；主板 USB-C 另接充电宝单独供电做「主电源塌 vs HAT 降压弱」对照（HAT 有 LM5050 理想二极管，设计允许）。
3. **观测**：示波器下降沿触发同时看 `BATT_IN / 5V_PRE_IDEAL / 主板 5V`；无示波器时用板端黑匣子记慢趋势，明确不判 ms 级塌压。
4. **阈值标定**：训练电压随机 7.4–8.0 V、压降下限 7.0 V（`HD-1910-M6参数来源.md:32`）；血缘实测 7.1 V 起步跌破 6.6 V 保护、7.7 V 带软起步最低 7.5 V 跑完。故在稳定供电下做 A(7.4 V)/B(7.2 V)/C(7.0 V)/D(6.6 V) 降压对照，确认 `md_safety_guard` 7.20 V 触发、7.50 V 软预警、CPU 75/85 ℃ 降级哪一级先起效；**标定前不动在役阈值**。

## 5. 边界与下一步顺序

- 不变：`autonomous=false`、零物理行走 intent、`ship_verdict=NOT_SHIPPABLE`。
- 当前板电压 7.67 V 仍在下降且偶发总线丢包，**不做物理姿态试探**；先稳定供电。
- 建议顺序：稳定供电 → `md_unclosed_audit.py` 复算 → S3v9 判决（`md_s3v9_verdict.py --run`）→ HD-1910 sitstand 定版上板 + 上力后 `posture::classify` 复算 + `sit_toggle` N≥10 → `calibrationHead` 抬头探索 → 供电 A/B/C/D 标定 → S4f / 侧滚分支 / boot-recovery-net。
