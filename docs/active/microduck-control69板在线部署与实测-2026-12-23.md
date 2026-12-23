# control.69 板在线部署与实测（2026-12-23 18:40–19:02）

> 口径：源码事实 / 实机事实 / 判据边界分列；板 `192.168.50.216` 本轮在线，训练后台续跑中。翻案即登记。

## 1. 触发与训练状态

- 用户指令：「把训练任务挂到后台，板子上线了，该部署的部署，该测试的测试，全自动控制，不要让我插手」。
- **训练已挂后台并确认推进**：从 `model_2500.pt` 同配方续跑（增量 15100，总目标 17600），日志 `.workbuddy/evidence/sitstand_65d_hd1910_retrain/resume_from_2500_20261223_1840.log`，新 run `microduck-software/logs/rsl_rl/sitstand_65d_hd1910_retrain/2026-12-23_18-41-22_microduck_sitstand/`。19:00 实测 `Learning iteration 2996/17600`、GPU 55% / 4107 MiB、`model_2750.pt` + `model_3000.pt` + ONNX 已落盘（`save_interval: 250`）。
- 补正：续训会新建 run 目录，不能只在旧 run `2026-12-23_14-47-01_microduck_sitstand` 下找新 checkpoint（曾误判「无新 ckpt」）。

## 2. 板在线预检失效根因与修复（错误 94，登记防再犯）

板实测 `ping` 3 ms 通、SSH 通，但原预检误报 `BOARD_NOT_READY`，逐一手定位出 5 处 Windows/协议适配 bug，**全部是门禁失效而非放宽门禁**：

| # | 症状 | 一手根因 | 修复 |
|---|---|---|---|
| 1 | `md_board_online_runbook.py` 判 `BOARD_OFFLINE` `"ping failed / loss"` | Windows 中文 `ping` 输出为 GBK/MBCS，脚本 `decode("utf-8","replace")` 把「丢失 = 0」变乱码 | 严格 UTF-8 失败后回退 `mbcs/gbk/cp936`，并加 `returncode` 判据 |
| 2 | 同脚本 `ssh failed: [WinError 193]` | `subprocess.run([MDSSH, cmd])` 在 Windows 直接 exec `.sh` | 改 `["bash", MDSSH, cmd]` |
| 3 | `md_control69_flash.py` 判 `EXECSTART_UNPARSEABLE` | systemd 返回结构化 `{ path=/opt/robot/fanhao/robotd ; argv[]=... }`，`parse_exec_start` 只取首 token `path=/opt/...` | 正则 `(?:^|[;{\s])path=(\S+)` 提取，自检补 `execstart_systemd_path` |
| 4 | `pid` 空导致 `UNKNOWN_NO_EXE_SHA` | `pgrep -f '^/opt/robot/fanhao/robotd$'` 不匹配带 argv 的真实进程 | 改 `systemctl show robotd -p MainPID --value`（`collect_preflight` 与 `build_restart_script` 两处） |
| 5 | `do_apply` `AttributeError: 'ChannelFile' object has no attribute 'strip'` | `c.exec_command` 返回的 ChannelFile 未 `.read()` 就传 `parse_sha256_line` | 补 `.read().decode("utf-8","replace")` |

另修一处**安全门禁假阴性**：`autonomous` 原用 `robotctl state`（fanhao v60 无此子命令，恒 false），改为 `robotctl autonomous | grep -q 'is off'`，采集失败按 `ON` 拒绝（fail-closed）。

`md_board_online_flash_all.py` 内调用 `md_control69_flash.py` 统一改用 `MJLAB_PY`（`.venv-mjlab/Scripts/python.exe` 才有 paramiko）。自检 18/18 → **19/19 ALL_PASS**；`--preflight` = `BOARD_READY` / `guard_ok=True` / `autonomous=False`。

## 3. 部署结果（实机事实，全部备份 + 回读 sha）

| 组件 | 刷前 sha | 刷后 sha | 运行进程回读 |
|---|---|---|---|
| `robotd` `/opt/robot/fanhao/robotd` | `1ab0d676…`（fanhao 原版 build `4734cbb`） | `f0a67a03c0132b39209bad8e23b92a41bce0518203339e3ea663ecd9d108c83f`（8991152 B） | `/proc/28699/exe` = `f0a67a03…` ✅ `FLASH_APPLIED_OK` |
| `robotctl` `/opt/robot/daemon/current/bin/robotctl` | `640c0216…`（v60，4501744 B） | `303c343797e3401f38f7fcbbdcfa2c6ce8f8cd62246e8e3d7e460172e5b37661`（6459648 B） | `/usr/local/bin/robotctl` 软链跟随，`version` 显示 0.23.2、不再报 robotd API 告警 |
| `autod` `/opt/robot/autod/autod` | `c4ffb2b2…`（API 78） | `f745702632326e5a909959a08834b5863a35f305b5d8997502c48a3e70ffa70f`（3870144 B，API 73） | `/proc/34878/exe` = `f7457026…` ✅ `active` |
| `autod.service` ExecStart | 含 `--autonomous-source board --head-pitch-sign direct` | `/opt/robot/autod/autod --socket /run/robotd.sock --config /etc/robot/feetech-ft5/robotd.toml` | 两禁止参数已移除；`robotctl autonomous` 只读返回 `the duck on its own is off` |

- 备份：本地 `.workbuddy/evidence/control69-flash-backups/`（`robotd.before-control69-20261223-185042`、`robotctl/autod/autod.service.before-control69-20261223-185547`）与板端同名 `.bak-control69-*`；部署脚本 `_ssh_helper/md_control69_clients.py`（8/8 自检、只读 preflight、autonomous fail-closed、sha 不匹配自动回滚）。
- 物理门实测在读状态后确认：侧躺 `tilt_deg=86.05°`、`policy_enabled=False`、`homed=False`、`active_model=None`、`autonomous=false`，故 `robotd`/`autod` 重启无物理起身风险；全程未执行 `robotctl autonomous on`、未发任何代理物理 intent。

## 4. 板上只读实测（plan-only，零物理动作）

1. **S1 head_imu.stream 60 帧实测**：上传 `_ssh_helper/verify_head_imu_stream.py`，实收 60 帧、span 0.9925 s、**59.44 Hz**（seq/t_ns 均推进，`verdict=PASS`）；证据 `.workbuddy/evidence/head_imu_frames_20261223.json`。
2. **S3 头 IMU 一致性判据**：`md_head_imu_consistency.py --check` 返回 `FAIL`（59 对中 5 对通过，53 对 `rate_ratio > 0.4`，1 对 `invalid_dt`）。但实测 `|accel|` 9.7136–9.7217 m/s²、Rodrigues 角差最大 **0.0281°**（远小于 6° 乱跳阈值）⇒ **没有 IMU 乱跳**；失败是静止低角速度下 `rate_ratio = ‖observed−expected‖/max(‖expected‖,‖observed‖,1e-3)` 被噪声底噪主导（判据适用边界），另有 1 对时间戳非严格单调。**不放宽判据、不判 PASS**，标 `UNVERIFIED_FOR_STATIC`，待扶正后带姿态动态复测。
3. **ToF 实况**：`probe_tofd_live.sh` 实测 `VL53L5CX` 8×8 @15 Hz（3 s 46 帧）、status `{5}`、距离 25–44 mm（板侧躺贴地近距），`tofd` 0.15.1 正常出帧。
4. **感知环 + 逐帧完整性闸门**：板端实跑 `md_perception_ring_v3.py --camera 0 --tof 3 --imu 0 --json`（`RING_RC=0`），3 帧均 `freshness=fresh`、全字段齐全通过 `md_frame_completeness.validate_frame`；`valid_count=0`、`center_min_m=null` 是全无效回波的显式 nullable；`decision=AVOID`（中心四列排底两行 <0.20 m 官方刹车护栏生效）。证据 `.workbuddy/evidence/board_ring_state_20261223.json`。
5. **感知决策桥 plan-only A/B**：以真实 `robot.busStatus` / `robot.policies` / `robot.mode` + 真实 ToF 环状态驱动，`gate_ok=False`，原因 `['autonomous=false','homed=false','fallen_unknown_or_true','pad_driving','head_imu_MOUNT_uncalibrated']`；`active_gaze=True` 与 `--no-active-gaze` 两路均输出零命令 `robot.move{vx:0,vy:0,vyaw:0}` + `robot.mouth{open:0}`，fail-closed 生效。

## 5. 边界（UNVERIFIED ≠ PASS）

- **MOUNT 两姿态标定 / S2、坐后倒 v3 探针 / S5–S8 物理门后动作**：板侧躺 86.05°、无人扶正、未上力，无法自动闭合；不伪造水平/90°数据。
- `robotctl version` 尚有一条 `configd speaks API v37 and this robotctl speaks v73` 告警——`configd` 不在 control.69 三件套内，未刷，属已知非阻塞差异。
- 板上 65D `sitstand` 槽仍是 XL330 中途导出 `65d-8303fc`（`deployment_verified:false`），须等 HD-1910 重训定版后按 `md_policy_swap_guard.py` 换装。
- `ship_verdict = NOT_SHIPPABLE` 不变；训练后台运行，非用户指令不中断。

## 6. 19:08 补部署：常驻感知环升级 + 板端全套调试（实机事实）

上节 18:59 把新版 `md_perception_ring_v3.py`（含逐帧完整性闸门 + 官方 nav_pad 8×8 指标）只上传到 `/tmp` 验证，板上的 `md-perception-ring.service` 常驻进程仍跑 12-22 旧版 `a56b0644…`——**属"未真正部署到板"的缺口，本轮已闭合**。

- 新增固化脚本 `_ssh_helper/md_perception_board_deploy.py`（本地自检 23/23、板上预检、备份→暂存→板端 `py_compile` + 单测硬中止→原子替换→重启服务→sha 回读 + journal 2 轮 `ok=True` + state.json 新字段回读，失败自动回滚）。
- 常驻目录 `/usr/local/lib/md-perception-ring/` 升级 10 个文件（5 主件 + 5 依赖）：`md_perception_ring_v3.py aa5ee002…`、`md_frame_completeness.py 9adf08ed…`、`md_perception_decision_bridge.py 93570db8…`、`verify_head_imu_stream.py 12a7eee4…`、`probe_sit_backfall.py 4bca684e…`、`md_active_perception_l1.py 6c4c987c…`、`md_active_perception_stack.py c07e3d39…`、`md_tof_nav_onnx.py 35eae20f…`、`md_head_exit_guard.py 54ddeb43…`、`md_tof_floor_model.py 3a6b0358…`。备份 `backup-20261223-190918`；新 PID `49181`，`RING_DAEMON round=1,2 ok=True cam=1/1 imu=2/2 tof=5/5 mic=ON errors=[]`。
- `state.json` 已有新字段 `age_s / ranges_mm / valid / valid_count / center_min_m`，证明逐帧完整性闸门与官方 ToF 8×8 口径已在常驻环生效；`state_ok=true`、`state_errors=[]`。
- **板端单测（python3 3.13，纯标准库）**：`md_frame_completeness 15/15`、`md_perception_ring_v3 22/22`、`md_perception_decision_bridge 68/68`、`md_active_perception_l1 14/14` 全绿；`md_tof_nav_onnx 12/14`、`md_active_perception_stack 16/18` 的 4 项失败全是板上无 `onnx`/`onnxruntime` + 未提供 `model.rs`（环境边界，非部署缺陷）。同 6 套在 host `.venv-mjlab` 为 17/17、14/14、22/22、68/68 ALL_PASS。
- **S7 plan-only 复测（19:09 真实三帧 + 常驻 state.json）**：证据 `board_s7_state/policies/mode/busStatus/ring_20261223.json` 与 `board_s7_active_20261223.json`、`board_s7_fixed_20261223.json`。两路均 `verdict=GATE_BLOCKED`、6 条原因（`autonomous=false / policy_enabled=false / homed=false / fallen_unknown_or_true / pad_driving / head_imu_MOUNT_uncalibrated`），`rpc_frames` 仅 `robot.move{0,0,0}` + `robot.mouth{open:0}`；`tof_metrics.reason=tof_no_valid_cells`（64 格全无有效回波，fail-closed 正确）且 `total_age_s=1.037 > 0.25`。
- **工程边界**：常驻环 5 s/轮，而避障判据要求 `TOF_MAX_AGE_S=0.25`；因此常驻 `state.json` 只适合作证据采集与 plan-only，实时避障须由 ≥15 Hz 的直连 `tofd` 消费链完成，不能用 5 s 落盘状态驱动移动。

更新后真实部署清单：control.69 三件套 ✅、常驻感知环与决策桥全套 ✅；仍未部署/未调试的是 MOUNT 两姿态标定（S2）、坐后倒 v3 真机探针、S5–S8 物理门后动作与 HD-1910 定版 `sitstand` ONNX（训练中，当前 3161/17600）。`ship_verdict=NOT_SHIPPABLE` 不变。

## 7. 19:20-19:27 翻案：零人手自动扶正已跑通（回答「怎么还要手动扶正」）

用户质疑「怎么还要手动扶正，不是有全自动控制调试吗」。**核对一手后翻案：上轮「需人工扶正」是沿用旧边界，程序化自动扶正链本就在板上，且已跑通。**

- **源码事实**：`b-control69-65d-20261223/robotd/src/main.rs:5445-5483`，`[safety] auto_recover`（板上 `robotd.toml:28 = true`）在 `safety.fallen()`、`!driving`、`!snapshot.enabled`、`bringup == Bringup::Ready`、`!home_recovery`、`limp_fall == Idle`、陀螺静止（‖ω‖<0.5）、尝试 < `AUTO_RECOVER_MAX=2`、冷却 ≥3 s 时自动 `request_home_skill(stand_test)`。卡点只是重启后 `bringup=Limp`（未上力）使 `Ready` 门槛不满足；`robot.init` 无 tilt 门（不同于 `robot.enable`），一次 `robot.init` 上力 `HOME_RAMP=2s` 即进入 Ready，固件自动链随即接管。
- **实机事实（try1，证据 `md_auto_bringup_try1_20261223.json`）**：0.43 s `robot.init` accepted → 2.13 s `auto-recover: fallen and still, requesting stand_test attempt=1` → 4.58 s `fallen=false` → 8.34 s 二次跌倒 → 11.24 s `auto-recover attempt=1` → 11.41 s `fallen=false` → 22.01 s 起 `tilt 4.8° / ready=true / homed=true / torque=true / home_recovery=false` 稳定至 45 s。首试因我误把 `policy_enabled=true` 写进成功判据而在 45 s 超时后发了 `robot.relax` 回滚（已登记为判据错误，非链失败）。
- **实机事实（try2，证据 `md_auto_bringup_try2_20261223.json`）**：修正判据为「直立 ≤10° + `ready` + `homed` + `torque` + `!home_recovery`」后，**13.44 s `AUTO_BRINGUP_OK`**，2.12 s `auto-recover` 触发 `stand_test`、2.47 s `fallen=false`，末态 `tilt 4.87° / ready=true / homed=true / torque=true / voltage 7.4V`，零人手、零 `robot.enable`/`robot.do`/`autonomous` 调用。
- **口径边界（勿混）**：这是「扶正到直立 HOME 保持态」，末态 `policy_enabled=False`；**不等于起身站住或行走**，起身保持率仍须等 HD-1910 定版策略（当前 `sitstand` 槽仍是 XL330 `65d-8303fc`）。
- **直立上力态调试**：S3 复测 60 帧 `59.74 Hz`、Rodrigues 角差最大 `0.0276°`、`|a| 9.941–9.947`，判定仍 `FAIL`（静止低角速度下 `rate_ratio` 噪声底噪主导），与侧躺态结论一致，印证 `UNVERIFIED_FOR_STATIC` 且不判硬件故障；`md_policy_swap_guard` 直立态下 `robot.policies` 省略 `sitting` 字段，守卫返回 `REFUSE_UNKNOWN`（fail-closed 正确，当前也无定版 ONNX 可换）。
- **固化**：新增 `_ssh_helper/md_auto_bringup.py`（7/7 守卫自检：仅一次 `robot.init` + `robot.relax` 回滚，AST 断言禁 `robot.enable`/`robot.do`/`autonomous`/`move`），纳入 `md_perception_board_deploy.py`（11 文件、25/25 自检、备份 `backup-20261223-192538`、新 PID 68514 2 轮 `ok=True`、物理姿态仍 `tilt 4.92°/ready/homed/torque`）。
- **剩余需两次姿态/策略定版项**：MOUNT 两姿态标定需要两近正交静态重力向量（直立一姿态已有；下次侧躺→自动扶正过程同步采 `head_imu` 即可一次闭合，无需人工扶正，只需初始放倒姿态）；坐后倒 v3 与起身 N≥10 待 HD-1910 定版后按受控流程执行。`ship_verdict=NOT_SHIPPABLE` 不变。
