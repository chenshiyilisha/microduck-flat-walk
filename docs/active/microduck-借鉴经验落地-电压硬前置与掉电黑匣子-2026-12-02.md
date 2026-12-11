# MicroDuck 借鉴经验落地：电压 / 黑匣子 / 手柄 / 多项目交叉防坑（2026-12-02）

> 用户 2026-12-02 立规：**「其他人的方案经验可以借鉴」**，并追加「不要只查 fanhao，其他热门项目也查查，
> 但以 fanhao 镜像固件为主」。本文件按 Studio 契约执行：**源码层借鉴恒 0**（不复制任何一行他人代码进我们的实现），
> 只借**方法 / 判据 / 数据**，每条都写「出处 + 落地 + 边界」。一手资料按要求归位到
> `.upstream/fanhao-master-20261202/` 与 `.upstream/community-experience-20261202/`（不再放 `/tmp`），
> `studio-baseline/` 锁定基线未改。抓取等级见后者 `一手资料摘录与出处.md`（字节级原文 vs WebFetch 提取分层标注）。

## 本轮新增（12-02 下午，多项目交叉）

| # | 借鉴的方法/判据 | 一手出处 | 我们的落地 | 边界（不可照搬的部分） |
|---|---|---|---|---|
| 6 | **校准基准优先「官方折叠」**（机械接触定位、可复现）而非站姿靠眼睛摆 | fanhao `tools/servo-web/README.md:15`：fold 推荐，膝折到踝贴大腿舵机「零件顶住，每次都一样」；头颈不按官方 FOLD 57°（不是接触点、靠眼睛摆不准） | `md_rezero_0x0b.py --basis fold`：逐颗目标 `22/23=1025、12/13=3071、其余2048`；TOML `--centered-at zero`；执行单 §0-A/§4/§5 改双路径，fold 为推荐 | fold 目标表基于 ±全 −1，与本项目方向一致才借；膝按官方 1.57 rad 算，实测接触角 89.6° ⇒ 零点差约 0.36°（4 步），现场需复核；只借基准方法，不复制校准代码 |
| 7 | **判据看「偏移寄存器变没变」，不是「读数等于目标」**——飞特不支持的操作照样回成功 | fanhao `tools/servo-web/README.md` 0.9.0 版本记录 + `server.py:650`：changed or abs(pre−target)≤2 | 重校脚本判 `offset_changed or already_at_target`；原 `pos==2048` 假绿判据已删，自检含负对照（偏移不变且 pre 远离目标 → FAIL） | 只借判据逻辑；一手的下垂自动补偿未搬（需 OFFSET_SIGN 探针），本脚本保守记录不自动补，超 3 步人工判断 |
| 8 | **符号-幅值编码，负数不能写补码**——补码会被当成约 −32700 撞限位 | fanhao `README.md` 0.9.0：reg31/42/46 改符号-幅值；`feetech.py:50-52 sign15` BIT15 方向位 | 新增 `encode_mag()`（−21→0x8015，幅值限 ±2047），回滚写 reg31 改用它；负对照自检证明补码 `−100&0xFFFF` 会解成 −32668 | 偏移量程 ±2047 才安全（手册 0~2047 正 / 2048~4095 负，超出编码理解不一致）；不改板上任何现有寄存器 |
| 9 | **关扭矩后回读确认真关了**；目标永远写当前读数；出错 finally 收尾加锁 | fanhao `server.py:640-697`：关扭矩回读 0、写目标=当前读数、finally 恢复扭矩+加锁+限速 | 重校脚本加安全网：`TORQUE_OFF_NOT_CONFIRMED` 中止；目标写 `encode_mag(new_pos)`；finally 写目标/复原扭矩/加锁/限速 | 一手「校准期间独占总线压低加速度」我们只做逐颗限速，不做全局锁（我们单进程串行，无并发轮询抢总线）；下垂补偿不搬 |
| 10 | **不能照搬作者标定，别用加大力度掩盖方向/装配错误** | kissqy `docs/MICRODUCK-FAQ.md`（11-26）：「每只机器人都要核对零位、方向、限位和 IMU 安装……不要用增大力度来掩盖方向或机械装配错误」 | 独立印证样机指纹根因；执行单 §0 保留「样机标定必须换」硬前置；力矩不加大 | kissqy 面向其 R3/control.127 镜像，我们主链 fanhao control.48；只借原则，不借其版本操作 |
| 11 | **失败实验保留 + 硬上限门禁（不用平均值掩盖峰值）+ 逐帧重放校验** | ros-claw/microduck `docs/duckverse/LAST_DUCK_STANDING.md`：DG-01 SIMULATION only，10/10 seeds、最大穿透 ≤3 mm、replay.json 逐帧重放 | 同型于我们「负对照/失败留档/UNVERIFIED≠PASS」纪律，作为五项判据的交叉印证；不改判据值 | **该项目纯仿真、无真机**，其数值（穿透 mm、dt 扫描）不适用于本机电控；只借验证方法 |
| 12 | **ssh-askpass 权限不足 ≠ 口令错** | kissqy FAQ「SSH 登录验证失败……常见原因是解压后缺少执行权限，不能直接说明密码错误」 | 作为 U01 联调排障条目记入未验证清单；我们自写 paramiko 脚本不依赖中控 ssh-askpass，故不构成真阻断 | 该项针对 kissqy 中控，我们的远程脚本路径不同；只借排障思路 |

| # | 借鉴的方法/判据 | 一手出处 | 我们的落地 | 边界（不可照搬的部分） |
|---|---|---|---|---|
| 1 | **电压必须单独判，不能信 `healthy=true`** | `duck-ipc-proto/src/lib.rs:3023-3035` 原文 "Reported, never judged"；`Battery{volts,percent}` 在 `:3173-3185`；阈值 7.2 V 来自本项目未验证清单 U01 | `md_preflight_rezero.py` 新增 `judge_battery_json()`：读 `battery.volts`，`LOW`/`UNKNOWN` 一律 rc=2 拒绝写 EEPROM；自检 9/9 含低电压、缺读数、JSON 噪声、7.19/7.2 边界 | 判据用 `volts` 不用 `percent`：percent 是 volts 的映射（`duck-control/src/model.rs:123-127`），两端重复实现会导致屏幕不一致；`Option=None` 表示"尚未读到"，不是 0 V |
| 2 | **电压不足 → 站不到位 → policy 拒绝 → 反复 HOME 大电流 → 掉电循环** | fanhao `docs/HD1910-20261012-夜-IMU校准与首次迈步.md` §供电（5 V 下力矩掉三四成、`robotd` 要求关节误差 ≤5° 倾斜 ≤10° 才接管） | 执行单 §2.2 写成 `VOLTAGE_GATE` 硬前置，写入前必须 `OK` | 这是 kissqy 旧镜像 + 移动电源 PD 诱骗线的历史记录；我们的供电是电池，机制适用、具体电压数字以本机实测为准 |
| 3 | **掉电丢日志 → 秒级写盘黑匣子，按开机编号索引** | fanhao `tools/radxa/onboard-analysis/README.md`：`duck_rec.py` 50 Hz、`duck_health_log.py` 0.5 Hz、`duck-rec.service`、`duck_journal.py`，文件名带 boot_id；主板无 RTC 按 `cut -c1-6 /proc/sys/kernel/random/boot_id` | 执行单 §2.2 加 `systemctl enable --now duck-rec duck-journal`，§12 证据清单加三类文件与 boot_id 索引 | 只借"秒级写盘 + boot_id 索引"的方法；服务文件/脚本不复制、不改板上已有 unit；是否可用需上板核 `systemctl is-enabled` |
| 4 | **手柄链路：网页/SSH 中转有延迟，实体或 UDP 手柄更稳；UDP 无鉴权** | fanhao `docs/HD1910-20261012-夜` §1–§2（网页按键一问一答排队、松手才动）；`docs/HD1910-20261013-官方更新与UDP手柄.md` §3.1（UDP 手柄局域网无鉴权、只信任网络用） | 作为 U09 迈步的现场前置写入待补清单：优先实体手柄，UDP 只在信任网络临时开；走路关 btd 降温后，BLE/App 项（U10）前要恢复 | **按键语义以本地 cheat sheet 为准**，不照搬旧笔记：Start 长按 1.5 s = HOME 刚性；Select 松开停 2–4 s = `robot.rest`（非普通卸力）；旧笔记"Select 卸力"已过时（`站立与迈步实测作业单 §148-150`） |
| 5 | **滤波 A/B 未做对照** | fanhao `HD1910-20261012-夜` §8：训练部署合同 `action_filter.enabled=false`（1/1/1），kissqy 运行时 0.9/0.5/0.7，没做对照 | 记为 U09 之后的待办，不预先改任何滤波参数；现场若出现站姿晃动/迈步发颤，再做 1/1/1 vs 0.9/0.5/0.7 对照 | 本地未找到我们当前部署合同的 `action_filter` 权威字段（grep 无命中），**不猜、不自造配置项**；上板读实际配置后再定 |

## 深挖追加（12-02 晚，官方源码层）

| # | 借鉴的方法/判据 | 一手出处 | 我们的落地 | 边界（不可照搬的部分） |
|---|---|---|---|---|
| 13 | **官方固件源码可得，但分两层**：fanhao 仓库无 robotd 源码；官方 `pollen-robotics/microduck@main` 与 R17 基座 `daemon-v0.15.1@1fa8438` 有完整源码；板载 R17 定制 gate 仍不可得 | 官方 tree API `truncated=false`：main 726 / v0.15.1 479 blobs；板载报错两版源码 grep 零命中 | 一手副本存 `.upstream/firmware-deep-dive-20261202/`；结论写 `microduck-深挖-官方固件源码与启动语义纠偏-2026-12-02.md` | 官方源码是**语义权威**不是**行为权威**：R17 定制层实测优先；源码层借鉴恒 0，不复制代码 |
| 14 | **`at the home pose` 是成功日志不是拒绝**；`enable` 需 policy loaded + fresh sample，`init` 不需要 policy | `robotd/src/main.rs:2770`（v0.15.1）`bringup = Bringup::Ready`；`docs/design/robotd-design.md:705-743` | 纠正根因文档 §4 #4；执行单 §8 改「enable 前置 vs 站立验收」两节 | 板上 R17 可能改过 gate；与官方语义冲突时记录冲突，不自行选边 |
| 15 | **fallen verdict 默认 gates nothing**；旧文档写的 `[safety] fall_limp` / `fall_recover` 已被删除，现行键是 `limp_fall`（默认 false） | `robotd-design.md:536-544,553`（明写 fall_limp/fall_recover both removed）；`docs/robot/cheatsheet.md:472-475`（**过期键名来源**）；control48 `deploy/robotd.toml:284` | F1 从 enable 前置降为观测判据；上板读 `[safety].limp_fall` 实际值，不再 grep 已删除键 | 是我们的误解，不是他人的方案；板上若确实配了 gate，以板载为准 |
| 16 | **请求会被覆盖，步间留 ≥1 tick**；`relax` 清 `enabled` | `robotd-design.md:745-749`（20 ms 内后到的请求覆盖先到的） | 执行单 §8 加「每步 ≥20 ms，不连发」 | 官方默认 50 Hz；若板上控制环频率不同，以实测 `achieved_hz` 为准 |
| 17 | **策略观测相对 HOME，14 槽同时偏移**；mouth 不进策略 | `duck-control/src/obs.rs:356-383`；`model.rs:28-31,39-55` | 把「样机 zero_raw 错误」从外观偏差升级为**策略输入分布外**的因果解释 | 只借因果链；官方 ID 表与 HOME 角和我们一致才成立，已逐项核对 |
| 18 | **0x0B 支持型号表**：HLS ≥3.43 不支持扭矩写 128，只认 0x0B；HD-1910 固件 3.46 表现与 HLS 行一致 | Feetech SCS 协议手册 §4.9（OpenELAB 转载，转载级）+ fanhao 实测 | 独立印证重校路径；`md_rezero_0x0b.py` 判据保持 `offset_changed or already_at_target` | 转载级来源 + HD-1910 是定制型号；最终以板载 offset 回读为准，不拿手册数字当判据 |
| 19 | **「请求角 ≠ 实物角，新机不可复用原型绝对 START」**；零位标定要有专用工作台 + 留痕 | `CanNyCat17/rdk-x5-microduck` README；`Animan-AI/DuckBuddy` README `tools/bringup` | 独立印证「样机标定必须换」；我们已有 md_* 工具台 + 失败留档 | RDK X5 走 D 相对轨迹、DuckBuddy 用 HL-2915/3S，均非我们主链；只借原则，不借数值/代码 |

## 本轮新增的软件产物

- `.workbuddy/scripts/microduck-stand-walk/md_preflight_rezero.py`：电压硬前置（9/9 自检）。
- `docs/active/microduck-重校零位上板执行单-2026-12-02.md`：§2.2 解释器/电压/黑匣子、§12 证据清单。
- `.upstream/fanhao-master-20261202/`：一手资料按原路径归位 + `README.md` 写明来源与借鉴纪律。

## 本轮抓到的自身问题（不是他人的错）

1. **裸 `python` 跑不了远程脚本**：系统 Python 无 paramiko（实测 `ModuleNotFoundError`），
   只有 `microduck-software/.venv-mjlab/Scripts/python.exe` 有。执行单 13 处 `python md_*`
   全部改成 `$PY md_*` 并在文档头定义；两脚本 docstring 同步。
2. **黑匣子和电压都是"看起来有、实际没闭环"**：站立判据有 `volt_ok`，但重校预检只读 health
   不判电压；证据清单列了 stdout，却没有掉电场景的落盘手段。
