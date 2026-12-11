# 站立 / 迈步实测作业单（2026-12-01 准备，待板子上线 + 充电后执行）

_目的：主程序已换 fanhao control.48、IMU ready、系统 healthy（软件层根因已修复），但站立/走路从未跑通。本单把「板子回来后按什么顺序、什么判据、怎么急停、怎么回滚」固化下来，避免临场凭记忆。_

> **当前阻塞**：板子不在线（2026-12-01 08:55，本机 `chinags_5G` 192.168.1.205；`192.168.50.216` / `192.168.0.11` / `microduck.local` 全不通）。最可能是过夜掉电（切换后电量 6.85V / 15%，逼近 6.6V 关断）。
>
> **铁律**：`UNVERIFIED != PASS`；站立/走路未实测前 `live_hardware_accessed=false`、`ship_verdict=NOT_SHIPPABLE` 不变。
>
> **命令来源**：本单的 robotctl 命令已从一手源码 `microduck-software/.upstream/ft1910/robotctl/src/main.rs` + `docs/robot/cheatsheet.md` 查实（不再是「待 help 核实」的猜测）；但**板上 robotctl 版本可能与源码副本不同**（`DuckBuddy-main` / `hd1910m` 副本就没有 `robot enable`）⇒ 阶段 A 仍要用 `robotctl robot --help` **复核命令是否存在**，复核通过才执行，不自造。

---

## 0.5 一键执行器（2026-12-01 板子离线期间备好）

**脚本已归档到项目内**（2026-12-01，防 `E:/tmp` 清理丢失）：`.workbuddy/scripts/microduck-stand-walk/`（下称 `$S`）。含 `md_stand_walk.py`（执行器）+ `md_state_parse.py`（NDJSON 解析单一权威）+ `md_stand_judge.py`（判据单一权威）+ `md_stand_integration.py`（接线级集成测试）+ `md_preflight_stand.py` / `md_capture_home.py` + `selftest_all.sh`（一键全自测）。**不 git add**（项目规矩：硬件调试脚本不入库）。`E:/tmp` 下同名文件是工作副本，以归档目录为准。

板子上线、充电、摆正后按阶段跑，脚本自带判据、急停和 finally 兜底：

```bash
PY="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
S="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-stand-walk"
cd "$S"
# 一键全自测（不连板，解析8 + 判据27 + 接线14 + 静态守卫，全含负对照）—— 每次跑真机前先过
bash selftest_all.sh
# 或单独跑解析+判据 CLI：
printf '' | "$PY" -u md_stand_walk.py SELFTEST
# 阶段 A 只读预检（自动判据，全绿才放行）
printf 'PASSWORD\n' | MD_HOST=<板子IP> "$PY" -u md_stand_walk.py A
# 阶段 B 站立（人扶着，init→enable→30s 倾角/fallen 监测，超阈自动 enable --off）
printf 'PASSWORD\n' | MD_HOST=<板子IP> "$PY" -u md_stand_walk.py B
# 阶段 C 迈步（你推手柄摇杆，脚本只采 odom 跨度+fallen，结束自动收回）
printf 'PASSWORD\n' | MD_HOST=<板子IP> "$PY" -u md_stand_walk.py C
```

- 口令走 stdin，不进 argv/不落盘；`MD_HOST` 覆盖 IP（默认 192.168.50.216）。
- 解析接口一手查实：`robotctl monitor --json` 输出原始 `robot.state` NDJSON（`safety.gravity[3]` / `fallen` / `odom.position[3]`），见 `duck-ipc-proto/src/lib.rs`。倾角用 `asin(g[0])`/`asin(g[1])`，与校零脚本同口径。
- 🔴 **CLI 没有下发速度的命令**（一手 `main.rs` RobotCommand 枚举 + cheatsheet）：走路速度来自手柄摇杆。阶段 C 脚本不发明 `--velocity`，只采样判据——所以 C 必须有人推摇杆。
- odom 曾恒 0（项目已知）：脚本检测全程不动就标 `UNVERIFIED`，不假判失败，需拍视频人工判。
- 命令存在性由阶段 A 的 `--help` 复核；自测 `ALL_SELFTESTS rc=0 ALL_PASS`（解析 8/8 + 判据 23/23，含负对照）、`A` 无口令 `NO_CREDENTIAL`、非法阶段 assert 均已过。

#### 🔴 判据假绿修正（2026-12-01 板子离线期间发现并修掉）

审阅 `md_stand_walk.py` 发现 5 处「看起来有判据、实际恒真」的假绿，已抽成 `md_stand_judge.py` 单一权威并加负对照（改坏必红）：

| 判据 | 旧代码（假绿） | 修正后 |
|---|---|---|
| B 站立倾角 | `max_tilt <= max(TILT_LIMIT, FALL_LIMIT)` → 用 45° 当限，**44° 也 PASS 且放行迈步** | `judge_tilt` strict 用 `tilt_limit=3°`；`fall_limit=45°` **只触发急停**，不再当通过线 |
| A IMU ready | `"imu ready" in text or "orientation frozen" not in text` → 后者几乎恒真 | 必须明确 `imu ready` 且无 `orientation frozen`/`imu fault` |
| A 串口独占 | `"robotd" in text or "python" not in text` → 后者几乎恒真 | `judge_serial`：必须出现 robotd 且无 python/fanhao/stty 等其它进程 |
| A policy list | `rc==0 or "read-only" not in text` → 后者几乎恒真 | `judge_policy`：rc==0 且无 read-only/denied/error |
| B 被拿起 | 完全没查 `picked_up` → 人提着鸭子也算站稳 | `judge_tilt` 把 `picked_up` 计入 `no_fall`，触发急停 |
| C 迈步前置 | 只看 `B_tilt_within` → B_no_fall 失败仍可能放行 | 现在 `B_tilt_within` **且** `B_no_fall` 都过才进 C |
| C 位移 | `disp>=MIN_DISP` 但 odom 恒0 时返回 False 混在 FAIL 里 | `judge_displacement` 明确 `UNVERIFIED`（恒0/缺读数），不冒充 FAIL 也不冒充 PASS |
| A no-readonly | `ps` 输出为空时 `'--read-only' not in ''` 恒真 → PASS | `judge_no_readonly_flag`：必须抓到 robotd 进程行且无只读标志 |

负对照实测：`judge_tilt(44°)` → `FAIL`（旧逻辑会 PASS）、`degraded`/`6.85V`/`orientation frozen`/`robotd+python`/`read-only`/`picked_up`/`odom 恒0`/`ps 空输出` 全部被正确拦下。判据模块 CLI `SELFTEST 27/27 ALL_PASS`。

**接线级集成测试**（`md_stand_integration.py`，2026-12-01 补）：直接 exec 加载真实 stage 函数源码（跳过 SSH 连接），注入 mock `run`/`sample_state`/`safe_off`，真跑 A/B/C 接线逻辑——这层纯函数 selftest 抓不到（上次 44° 假绿就藏在 stage 里）。14/14 ALL_PASS，含**元负对照**（故意把 `judge_tilt` 改回 45° 假绿 → 44° 被误放行，证明测试对假绿敏感）。一键跑法见 §0.5 的 `selftest_all.sh`。

---

## 0. 三个硬前置（缺一不做，按优先级）

| 前置 | 为什么是硬门槛 | 一手依据 |
|---|---|---|
| **① 充电到安全电压** | 站立是瞬时大电流。切换后 6.85V / 15%，逼近 6.6V 关断；PD 移动电源过流会退回 5V，舵机力矩掉三四成、主板可能重启 | `HD1910-20261012-夜` §3：可调电源 8.0V、限流最大、线短粗（≥0.75mm²）；NP-F550 满电 8.4V |
| **② 摆成着地姿态**（直立、腿踩实平地、脚底平贴、手拿开） | 关节误差 ≤5°、机身倾斜 ≤10° 才允许模型接管；膝盖被压弯 5–9° 会被拒；腿悬空形不成步态 | `HD1910-20261012-夜` §6「膝塌」，§4.6「脚底要 TPU 防滑」 |
| **③ IMU 模块固定牢、零点没被碰动** | 头号失控根因：IMU 装歪 8.5° ⇒ 模型一接管就往后猛救、0.4 秒摔到 87°。摔过/碰过线/换过线后必须复查零点（>1–2° 要重校） | `HD1910-20261012-夜` §4/§4.6；`superpowers/specs/2026-10-23-imu-coarse-stance-design.md` |

---

## 1. 阶段 A · 只读预检（不上力，机器悬空也能做）

_脚本：`E:/tmp/md_preflight_stand.py`（口令 stdin、指纹锚定、全程只读，已过语法校验）。板子 IP 变过，用 `MD_HOST=<ip>` 覆盖，默认 192.168.50.216。_

**每步判据**（全绿才进阶段 B）：

1. **链路**：ping 通 + SSH 指纹 == `SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s`（换过卡/重装系统指纹会变，先确认对端是目标板）。
2. **进程/模式**：`systemctl is-active robotd` = active；`ps` 里 ExecStart 指向 `/opt/robot/fanhao/robotd`、**无 `--commissioning` / `--read-only`**。
3. **健康**：`robotctl health` = **healthy**；bus ok / **imu ready**；loop 50.0/50.0 Hz · **0 missed**；供电电压读数 ≥7.2V（低于此先充电）。
4. **串口**：`fuser -v /dev/ttyS2` 显示 robotd 独占（防残留进程抢串口——见切换踩坑 §4）。
5. **策略**：`robotctl policy list` 能列出策略（commissioning 只读模式下会报 `robotd is read-only`，motion 下应正常）；确认 self-trained VelStand + 6 个 ONNX 可见。
6. **命令复核**（关键）：`robotctl robot --help` 里确认有 `init` / `enable` / `relax`、`robotctl policy --help` 里有 `load`。**没有就从这里停，改用板上实际命令**，不自造。
7. **日志**：近 2 分钟 journal 无新 `requires FT6`、无 `orientation frozen`、无 `startup_failures` 累加。

> 阶段 A 输出留档到当日日志；任何一项不绿 → 停，先解前置，不进 B。

---

## 2. 命令对照（一手查实，别再搞混）

_出处：`ft1910/robotctl/src/main.rs:473-576` + `ft1910/docs/robot/cheatsheet.md:437-454,543-546,571`。_

| 命令 | 作用 | 关键区别 |
|---|---|---|
| `sudo robotctl robot init` | 上电、约 2 秒斜坡到 HOME 站姿 | **没有任何平衡**——它只是把关节摆到站姿，摆完不靠策略维持 |
| `sudo robotctl robot enable` | **把机器人交给策略接管**（= 手柄 Start 按一下） | **这才是「让它站稳」的那一步**。`--off` 收回，`--toggle` 翻转 |
| `sudo robotctl robot relax --yes` | 切断关节电源、卸力 | **机器人会倒下**，只在家扶着时用；不是急停 |
| `sudo robotctl policy load <slot> <source>` | 加载策略到槽位 | 槽位：`walk / stand / sitstand / ground_pick / kick_left / kick_right / roulade`；需 root |
| `robotctl policy list` | 列出各槽位在跑什么 | — |
| `robotctl health [--json]` | 健康检查 | — |

> 🔴 **最容易搞错的一点**：`init` ≠ 站稳。`init` 只把腿摆到 HOME，不施加平衡；必须再 `robot enable` 把控制权交给策略，它才会自己站稳。**一手 cheatsheet 明写「init moves every joint」「enable hands the robot to its policy, which then holds it up」。**

---

## 3. 阶段 B · 站立（人扶着做，先 init 再 enable）

1. 机器摆正着地、**手扶住但不要持续托着**（避免像 31 头那样把重力矩顶掉、读数失真）。
2. 执行 `sudo robotctl robot init`。**判据**：不再报 `ID 200 requires FT6 firmware`；关节斜坡到 HOME；`robotctl health` 仍 healthy、imu ready。
3. 观察关节是否到位（膝盖不塌）、机身倾角读数是否接近 0（见 §0 前置③）。**判据**：关节误差 ≤5°、机身倾斜 ≤10°，**满足才做下一步 enable**（不满足就先摆正/等站稳，别硬接管）。
4. 执行 `sudo robotctl robot enable`（或手柄 Start 一下）交给策略。**接管后观察 ≥30 秒**：机身倾角应在 ±3° 内小幅晃（一手校准后实测 −0.9°～+2.6°），不出现一路到 60°～90° 的后仰/前扑。**判据**：30 秒不倒、无「接管即猛冲」。
5. 若接管即摔/猛冲 → **不是模型问题，优先查 IMU 零点**（§0 前置③）。用下面的校零工具三件套复查，偏差 >1–2° 重校 `imu_mount_quat`。

### 校零工具三件套（已确认在 `microduck-software/.upstream/replica/tools/radxa/onboard-analysis/`，构建副本在 `out/builds/microduck_main/tools/radxa/onboard-analysis/`）

1. **板上采HOME**：`python3 capture_home.py [输出文件]`（取近 100 帧 `policy=held`，默认 `home-capture.json`）。前提：`duck_rec.py` 正在录、站 HOME、平地、手拿开、静止 ≥3 秒。
2. **电脑算偏差**：`python sim_home_tilt.py <microduck_rl>/src/mjlab_microduck/robot/microduck/scene_backlash.xml home-capture.json`（需 mujoco + 官方 MJCF），输出「实测 − 应有」的 IMU 安装偏差。
3. **算新四元数**：`python imu_mount_fix.py <前倾偏差°> <右倾偏差°> [当前M的w x y z]`，输出新 `[w,x,y,z]`，写入 `hd1910-calibration.toml` 的 `["imu_mounts"."bno08x"].quat`（先备份、**卸力状态下**重启 robotd 才生效）。
4. **本地依赖已核实可用**（2026-12-01 实跑；上一版作业单此路径漏写 `microduck-software/` 前缀，已订正）：
   - 解释器：`microduck-software/.venv-mjlab/Scripts/python.exe`（mujoco 3.7.0 + numpy 2.5.4）。
   - MJCF：`microduck-software/.venv-mjlab/Lib/site-packages/mjlab_microduck/robot/microduck/scene_backlash.xml`。**2026-12-01 已把第 2 行 include 从 `robot_groundcontact_backlash.xml` 改为 `robot_allcollisions_backlash.xml`**（对齐 VelStand 训练模型；md5 由 `97117a3d…`→`8cc32bff…`）。改前备份在同目录 `scene_backlash.xml.bak-before-allcollisions-20261201`（md5 `97117a3d…`）。详见 `docs/active/microduck-MJCF两派碰撞模型验证与include对齐-2026-12-01.md`。
   - 🔴**校零用途对 include 不敏感**：改前/改后、`97117a3d` / `8cc32bff` 两派 `sim_home_tilt.py` 输出逐字节一致（smoke + neg 两种输入都 IDENTICAL）——因为脚本只读 STAND 关键帧 + 关节 + ankle body 正运动学，gravity 来自输入 JSON 而非碰撞模型。⇒ 校零结论不受本次 include 改动影响。
   - 🔴**碰撞仿真用途对 include 高度敏感**：改 include 后碰撞 geom 11→70、接触对峰值 2→4、接触力峰值 0.0048→1.93 N（400×）。这不是恒零假绿——是真实模型差异（venv allcollisions 是 45KB 全碰撞版，含 jaw/neck 幽灵接触排除；playground 的 allcollisions 只有 35KB，碰撞集等同 groundcontact）。
   - ⚠️ `third_party/microduck_rl/` 是**空的**（submodule 未初始化），校零工具不依赖它——脚本用 venv 里装好的包，不需要 init submodule。
   - 冒烟测试：`sim_home_tilt.py <MJCF> E:/tmp/home-capture-smoke.json` → 输出脚部 body、STAND 关键帧、姿态反推、偏差，rc=0。**负对照**：输入 gravity 改前倾 9.79° → 偏差同步 `+9.79°`（非恒零）。
   - ⇒ 校零第 2、3 步在本机即可算，不必上板；真实 `home-capture.json` 仍要等板子录。

---

## 4. 阶段 C · 迈步（站住之后再谈）

1. 确认策略已加载：`robotctl policy list`，必要时 `sudo robotctl policy load walk <onnx路径>`（命令/槽位见 §2）。
2. 低速起步：**0.14 m/s 推 2.5–5 秒**（一手首次迈步就是 0.14/0.21 m/s；两膝摆幅 21–39°、换腿 8–26 次、不倒）。
3. **判据用位移跨度，不看阅读数**：robotd 里程计可能恒为 0（一手记录明说没在算）⇒ 地上做标记、拍视频量前进距离，或用倾角+关节角间接判断换腿节奏。
4. 0.14 稳了再上 0.21 m/s；**脚底必须 TPU**，硬塑料打滑会原地踏步。
5. **现成的数据分析工具**（别临场自己写，同目录 `onboard-analysis/`）：
   - `duck_rec.py` 板录制 50 Hz 状态+电压温度到 `/home/duck/r17/rec/run-*.jsonl`（先确认它在跑）。
   - `walk_now.py [run-xxx.jsonl]`：打印最近一段 walk 的逐段倾角/角速度/腿目标偏离/跟踪误差/摇杆，末尾给前倾均值与倒地帧数——**站立/接管判据直接看它输出**。
   - `walk_report.py [分钟数]`：按推摇杆分段，给指令/持续/前进距离 odom/倾斜/是否交替迈步——**迈步判据用这个**。
   - ⚠️ 一手记录里 odom 里程计曾恒为 0，若 `walk_report` 的 `odom.position` 不动，退回地上标记+拍视频量位移，不靠读数。

---

## 5. 急停与回滚（每次实测前先复习）🔴 本节已按一手 cheatsheet 纠错

- **没有 stop 键**。一手 cheatsheet:571 原文：「There is no stop button: release the sticks and the robot stands, and `robotd`'s deadman stops it」⇒ **第一手段是松开摇杆/让 intents 停止**，deadman 会让 robotd 自己停。
- 🔴 **Select 不是「卸力」**（旧笔记 `HD1910-20261012-夜` §2 的简写已过时，以 cheatsheet 为准）：
  - 手柄 **Start 按住 1.5 秒** = HOME 姿势、电机保持刚性、策略关闭（**站姿受控退出的首选**）。
  - 手柄 **Select 松开时停在 2–4 秒** = `robot.rest`：扭矩关闭 + 舵机重启（不是普通卸力）。
  - 手柄 **Select 按住 4 秒** = `robot.shutdown` 关机。
  - 软件侧 `robotctl robot relax --yes` 才是「切断电源卸力」，**机器人会倒下**，必须有人扶着才用。
  - `robot.stop` 是 robotd 的 IPC 方法（只把速度归零、保持站立），**没有暴露为 robotctl 命令**，且 BLE 路由明确拒绝它 ⇒ 不依赖它。
- **回滚到 commissioning**：`cd /opt/robot/feetech-ft5-r5 && sudo bash service.sh disable`（11-30 已验证过的官方回滚路径；一手 `packaging/service.sh:273-285` 确认它只请求停扭矩 + 写 drop-in + restart，**不动标定文件**）。回读 `actual_mode` 应为 commissioning。
- **主程序回滚**（仅当怀疑 fanhao control.48 本身）：把 `backup-before-fanhao-switch-20261130-2240/zzzz-r17-0151.conf` 复制回 drop-in + `daemon-reload` + `restart`，回到 kissqy control.43（会重现 FT6 报错，属预期基线）。
- **遇阻全局停机**：任一关节堵转/异常电流/IMU 冻结 → **先 Start 长按 1.5 秒受控退出**；控制不住再 Select，人扶住防摔。

---

## 6. 明确还没验证（写在这里防止临场自造）

| 项 | 状态 |
|---|---|
| 板上 `robotctl` 是否含 `robot enable` / `policy load` | `UNVERIFIED` —— 一手源码有，但板上版本未知；阶段 A §6 help 复核 |
| `robotctl robot init` / `enable` 在 fanhao control.48 下是否通过 | `UNVERIFIED` —— 11-30 只在 kissqy 下测过 init（因 FT6 被拒） |
| 站 HOME 的 IMU 零点偏差（碰过线/摔过就可能变） | `UNVERIFIED` —— 阶段 B §3 读数 + 必要时 §5 校零三件套复查 |
| 站立 / 迈步本体 | `UNVERIFIED` —— 本作业单就是为收敛它 |
| 校零工具链本机可跑 | ✅ `VERIFIED`（2026-12-01 冒烟 + 负对照通过；include 改 allcollisions 后复测仍 PASS）——但只在合成输入上验证，**真实 `home-capture.json` 仍要等板子录** |
| MJCF include 对齐 VelStand 训练模型 | ✅ `DONE`（venv `scene_backlash.xml` include 改 `robot_allcollisions_backlash.xml`，备份留存；碰撞 geom 11→70 负对照通过）。⚠️ 真机站立/走路是否因此改善仍未验证 |

---

## 7. 一手依据（本文数字/判据出处）

- `microduck-software/.upstream/ft1910/robotctl/src/main.rs:473-576,884-926,991-1017`：robotctl 命令定义（init/enable/relax/policy/pad）。
- `microduck-software/.upstream/ft1910/docs/robot/cheatsheet.md:437-454,543-546,571`：init vs enable 区别、手柄按键、没有 stop 键。
- `microduck-software/.upstream/kissqy-firmware/microduck-hd1910/firmware/packaging/service.sh:249-285`：service.sh enable/disable 实际做法。
- `microduck-software/.upstream/replica/docs/HD1910-20261012-夜-IMU校准与首次迈步.md`：§3 供电、§4 IMU 偏差致摔、§6 膝塌与接管门槛、§7 首次迈步。
- `microduck-software/.upstream/replica/tools/radxa/onboard-analysis/{capture_home,sim_home_tilt,imu_mount_fix}.py`：校零工具用法（文件头 docstring）。
- `.workbuddy/memory/2026-11-30.md` §21:45–22:45、`docs/active/microduck-主程序切换fanhao-control48-2026-12-01.md`：切换证据链与回滚方法。
