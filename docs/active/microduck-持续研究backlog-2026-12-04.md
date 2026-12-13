# MicroDuck 持续研究 backlog（2026-12-04 晚起）

_用途：用户「自己深挖自己研究，然后更新完善，一直持续下去」的抓手。每攻破一项就把状态从 `TODO` 改 `DONE` 并链接证据/文档。_
_授权状态：2026-12-04 20:31 用户明确「授权可以修改板子」。范围：低风险、可回滚、能闭环验证的板级改动。_
_铁律不变：`UNVERIFIED≠PASS`、`COLLECTED≠PASS`、写类必须真跑负对照、`ship_verdict=NOT_SHIPPABLE` 不因局部 PASS 改变。_

## 0. 优先级原则

1. **物理阻塞优先识别**：整机舵机未接（15 ID reg40 全超时）是硬瓶颈，重校零位/HOME/五项/verify-imu 全部 BLOCKED——软件授权解不了，只能用户接线。
2. **先低风险后高风险**：可回滚的系统组改动 > 只出方案的安全加固 > 物理接线。
3. **闭环才算数**：每个改动都要"改前基线 → 改 → 改后验证 → 证据落盘 → 文档/记忆更新"。

## 1. backlog 主表

| # | 盲区/任务 | 状态 | 可行性 | 一手/实证依据 | 下一步 |
|---|---|---|---|---|---|
| B1 | detector.check 归属悬案 | **DONE** | 只读 | 一手官方文档 `updaterd` 监听 `/run/updaterd.sock`；板上仅 robotd/configd 两 socket，无 updaterd ⇒ `DETECTOR_DAEMON_INACTIVE`（daemon 未运行，非方法不存在） | 结论见 `microduck-持续研究深挖-detector悬案与btd组验证-2026-12-04.md` |
| B2 | 扫码配网权限点 | **DONE（含进程级）** | 写授权已给 | btd 实测**已在 robot 组**（`robot:x:989:radxa,btd`），usermod 幂等跳过；真连验证 btd 两 socket `CONNECT_OK`、nobody 负对照 `PermissionError` ⇒ `ALREADY_IN_TARGET_STATE`+`BTD_SOCKET_ACCESS_PASS`。**进程级已实证**：btd.service 主进程 PID 779 `/proc/779/status` Groups=`[103,987,989]` 含 robot gid 989 ⇒ 原「需重启才生效」推断**撤销**，不必重启（重启会白打断 BLE） | `microduck-btd运行时组态与目标用户链条-进程级实证-2026-12-04.md` |
| B3 | 扫码 Python 依赖 + 应用层真机验证 + 固定化 | **DONE（全闭环；目标用户下亦实证）** | 已闭环 | ①真机：`WIFI_QR_BOARD_PASS`（5 模块 import + net.status 真连 + 假 socket 负对照 + media.frame 真帧 1280×720 UYVY 1.84MB rotate90，`wifi-qr-board-probe-v4.json`）；②假绿抓出并修：本地假 server/模块写死 api=37，真板 mediad=40（`mediad-hello.json`）⇒ 版本协商集合 {37,40}；③**固定化**：依赖+修复版模块部署到 `/opt/robot/wifi-qr`（非 /tmp），模拟重启隐藏 `/tmp/md-qr` 后 8 个模块/依赖全从固定路径加载、链条仍 PASS ⇒ `PERSIST_CHAIN_PASS`（`persist-verify.json`）。工具 runner `--push-dir`、`md_wifiqr_board_judge.py`、`md_persist_judge.py` | 端到端扫码解码仍需物理摆二维码；`/tmp/md-qr` 原件保留作回滚对照（可删）。**追加实证**：真实 btd 用户（initgroups 取系统组，不手工塞）下链条 import/net.status/media.frame/假 socket 负对照全过 ⇒ `BTD_RUNTIME_FULL_PASS`，nobody 负对照 connect_failed。见 `microduck-扫码依赖固定化-重启不丢实证-2026-12-04.md` 与 `microduck-btd运行时组态与目标用户链条-进程级实证-2026-12-04.md` |
| B4 | 家庭安全加固 | **B 已落地 / A BLOCKED / C 未动** | 混合 | B：`system.setPairingPin` 板上真有，btd 用户写成功+回读 is_default=false，nobody 负对照拒 ⇒ `PIN_CHANGE_VERIFIED`（明文仅会话告知）；A：板上无 iptables/nft ⇒ 工具缺失；一手 `remote-access-design.md` §3.2 `local auth=none` ⇒ 8443 明文是 LAN 设计意图 | A 若要走 systemd drop-in 需确认可信网段；C 未动。见 `microduck-软件侧收口-PIN更换与扫码常驻-2026-12-04.md` |
| B5 | 整机舵机接线+重校零位 | BLOCKED | 物理 | 15 ID reg40 全超时；板上 zero_raw 是 kissqy 样机值 | 用户接线后 fold 0x0B 重校（上板第一动作） |
| B6 | I²C module IMU（0x6B） | BLOCKED | 硬件缺失 | 板上 i2c-3 只有 0x18/0x29/0x6A，无 0x6B、无 BMI088 | 需外接 module IMU；bus IMU 环已闭合 |
| B7 | ToF 带盖/测距标定 | TODO | 需物理操作 | 定点 200→206/400→419/700→718mm，fit 已验 | 拆 liner / 清遮挡 / 摆白靶 |
| B8 | 值不值得继续追的能力面 | DONE | - | RPC 13 真有/1 无/1 悬案；sound/mouth 写类 PASS | 见 `microduck-RPC能力面板上实证-*.md`、`microduck-发声表情写类探测-*.md` |
| B9 | 门禁自身可信度（CLI 判定层是不是恒真） | **DONE** | 只读离线 | selftest 只测内部纯函数；CLI `--run` 只跑正对照 ⇒ 恒真判定器能骗过门禁。`md_gate_cli_audit.py` 自检 4/4（含恒真假绿负对照），真跑 8/8 判定器 + 21/21 篡改全红 ⇒ `CLI_AUDIT_ALL_RED` | 见 `microduck-门禁可信度审计-CLI改坏必红-2026-12-04.md`；门禁 §4.18 +33，判据 568→601 |
| B10 | 扫码触发源（App/BLE/按钮） | **NOT_IN_SCOPE** | 需改固件/产品 | 一手 `btd/src/route.rs` BLE 子集无「触发板载扫码」方法，要加须改路由表+重烧（高风险不可回滚）；App `PairScanActivity` 走手机摄像头独立链路，非板载取帧 | 守护显式入口已就绪；端到端解码仍待断网+摆真码+显式触发，非「没做完的软件任务」 |

## 2. 本轮推进顺序

B1（只读收尾）→ B2（写授权改动）→ B4（只出方案）→ 更新 backlog + 记忆 + 门禁。

### 2.1 追加轮（21:28）：B2/B3 遗留盲区闭环
- B2「进程级需重启」推断**撤销**：`/proc/779/status` Groups 实测含 989，运行中 btd 服务进程本就有 robot 组；无需重启，重启反而打断 BLE。
- B3 链条首次在**目标用户 btd** 下真跑：`uid=987 groups=[987,989]`，8 项 import 全来自固定路径、net.status/media.frame 真连、假 socket REJECTED；nobody 负对照双 connect_failed ⇒ `BTD_RUNTIME_FULL_PASS`。
- 新工具 `md_btd_runtime_probe_board.py` + `md_btd_runtime_judge.py`（10/10），门禁 §4.15，判据 529→540，rc=0。证据 `btd-runtime.json`。

### 2.2 软件侧收口（21:40–21:47，用户确认「都落地」）
- B4-B：PIN 由默认换成随机 6 位（明文仅会话告知，未落盘）；btd 写+回读验证+nobody 负对照；`md_pin_judge.py` 8/8 含明文落盘守卫；门禁 §4.16 540→549。
- 扫码常驻：新增 btd 用户 systemd 服务（显式触发 socket 0600），状态机门控实测已连时 `rejected/not_armed`，nobody 负对照拒；守护 9/9 + 判定器 8/8；门禁 §4.17 549→568。触发源（App/BLE/按钮）仍未接，取帧≠解码不变。
- B4-A：防火墙 BLOCKED（板上无 iptables/nft；systemd drop-in 需确认网段）。文档 `microduck-软件侧收口-PIN更换与扫码常驻-2026-12-04.md`。

### 2.3 门禁可信度审计（22:00，用户「继续研究完善」）
- 22 项任务全 completed、软件侧唯一挂项 B10 经一手确认 `NOT_IN_SCOPE`（BLE 触发须改固件重烧；App 走手机摄像头独立链路）⇒ 转向审计验证体系本身。
- B9 DONE：selftest 只测内部纯函数、CLI `--run` 只测正对照的盲区，用 `md_gate_cli_audit.py` 补上——改坏真证据走 CLI 必须变红。自检 4/4（含恒真假绿负对照），真跑 8/8 判定器 + 21/21 篡改全红，证据 `cli-audit.json`。门禁 §4.18 +33，判据 568→601，rc=0。
- 全程纯离线，未改板子/真证据。`ship_verdict=NOT_SHIPPABLE` 不变。

## 3. 证据与文档索引

- RPC 能力面：`docs/active/microduck-RPC能力面板上实证-上游有变板上有-2026-12-04.md`
- 发声表情：`docs/active/microduck-发声表情写类探测-accepted入队非物理动作-2026-12-04.md`
- 权限/暴露面：`docs/active/microduck-板级IPC权限与家庭暴露面只读侦察-2026-12-04.md`
- 上板变更清单：`docs/active/microduck-上板配置与寄存器变更清单-2026-12-04.md`
- btd 运行时组态/目标用户链条：`docs/active/microduck-btd运行时组态与目标用户链条-进程级实证-2026-12-04.md`
- 软件侧收口（PIN+扫码常驻）：`docs/active/microduck-软件侧收口-PIN更换与扫码常驻-2026-12-04.md`
- 门禁可信度审计：`docs/active/microduck-门禁可信度审计-CLI改坏必红-2026-12-04.md`
- 三轮深挖（12-05 上午）：`docs/active/microduck-三轮深挖-mozi真机层不存在与SysID关节契约一手核-2026-12-05.md`
- 三轮深挖收口+固化（12-05）：`docs/active/microduck-三轮深挖收口-官方部署契约对照与审计工具固化-2026-12-05.md`
- 板子上线实证（12-05）：`docs/active/microduck-板子上线实证-舵机在线但policy槽指错release-2026-12-05.md`

### 2.4 三轮深挖收口（12-05，用户「继续深挖+找对照+固化」）
- B11 DONE：mozi_rl 发布链补挖（export 即自检 parity<1e-4、发布器在旁支 mozi_runtime 仓库、dry-run mock 上板动作）；一手对照改用本地官方 `pollen-v0.15.1/docs/{recurrent-policies,policy-manifest}.md`（比第三方博客权威）。
- **订正**：manifest `robot.servos` 是 display 字段非 fetch 闸门（上轮悬案关闭）；obs[34:48] 必须反馈 raw 策略输出（非滤波后位置）；"absent≠wrong"⇒审计器区分 ABSENT/SEMANTIC_BAD。
- 固化 `md_deploy_contract_audit.py`（selftest 9/9 + 真合同基线 + 改坏必红），门禁 §4.19 +11，判据 601→612，rc=0。纯离线未改板。
- 剩余未完成："策略契约审计器"另三重（轮次↔hash、评测报告 hash、门槛/场景覆盖）未落工具；物理侧（舵机接线/重校零位、ToF 摆靶、摆码解码、sound 听感）非软件可关。ship_verdict NOT_SHIPPABLE 不变。

### 2.5 板子上线实证（12-05 15:00，用户「板子上线了」）
- **B12 DONE（只读实证）**：舵机总线真上线（15/15 fresh、7.9–8.1V、missing=0、imu_ready+mount_verified、50Hz、bus errors=0），12-04「reg40 全超时」瓶颈解除。但 `healthy=false` 根因**不是舵机**：robotd.toml walk/stand 指向老 schema-2 `seed-v5/alpha_stand.onnx`（无 deployment-contract.json），板上 `/opt/robot/feetech-ft5-r5/models/<sha>/` 7/7 带 v1 contract（VelStand `1cbf8730…` slot=walk HD1910，经审计器真跑 CONTRACT_AUDIT_OK）。一手 deployment.rs:148-161 定性为「固件代≠release 代」。
- **三 gate 仍 BLOCKED**：home_start_guard.ready=false(max_err 133.5°)、零位=样机指纹(命中 2176/1372/1599，current raw 15/15 偏差>10)、deployment_verified=false。修 toml 指向只解决 healthy、不等于能走，需用户拍板（回滚预案已列），本轮未执行。
- 固化：`md_online_state_judge.py`（selftest 9/9，6 负对照；真证据 SERVO_ONLINE+gate BLOCKED+zero SAMPLE，不误判可走）+ 6 个板侧只读探针，门禁 §4.20 +12，判据 612→624，rc=0。踩坑 MSYS `--args` 路径 mangling（需 `MSYS2_ARG_CONV_EXCL='*'`）。文档 `microduck-板子上线实证-舵机在线但policy槽指错release-2026-12-05.md`。全程只读未改板。

### 2.6 policy 槽修复（15:11–15:36，用户「授权可以修改硬件内的代码」）
- **B13 DONE（真改板）**：B12 的候选修法已执行。仅改 `/etc/robot/feetech-ft5/robotd.toml` 的 `"walk"`→VelStand `1cbf8730…/policy.onnx`、`"stand"`→`"none"`；配置 sha 339f…→9a00…，备份 `robotd.toml.bak-20261205-policy-slot`。受控 restart 后 `healthy=true`/reason=null，robotctl rc=0 `robot healthy`，policy list walk=VelStand/stand=off；`robotd.toml` 与 `robotd.saved.toml` sha 一致。**未启 policy、未写寄存器、未摆姿/重校零位。**
- 一手补挖：`selftrained_profile.rs::configure()` 只从 walk 槽加载 contract（解释 health reason 点名 seed-v5）；`deploy/robotd.toml` 官方默认 VelStand+stand=none；`main.rs:523-545` custom_only 会把无 contract 可选槽置 none；**新订正** walk 实际 action_scale/lowpass 由 contract `runtime_execution_profile` 覆盖（1.0/0.5/0.7），配置 0.7 对 walk 不生效；`deployment_verified` 源码无消费者，不是运行闸门。
- **三 gate 仍 BLOCKED**（home_ready=false/homed=false、zero 仍命中样机指纹、torque off），`ship_verdict=NOT_SHIPPABLE` 不变。下一步仍需人摆 fold 姿做 0x0B 重校+回 HOME+五项。
- **附带闭环**：`padd.service` 旧 `status=78/CONFIG`，journal 点名同一个 `seed-v5/deployment-contract.json` 启动门第 3/4 步失败；robotd 修好后受控 restart padd ⇒ `ActiveState=active`/`ExecMainStatus=0`/`robotd 四步已完成`。证据 `padd-probe.json`、`padd-restart.json`。
- 固化：`md_policy_slot_repair_board.py`（selftest 3/3 含 3 负对照、dry-run/apply 真跑）、`md_robotd_restart_board.py`（2 负对照）、`md_cli_health_probe_board.py`、`md_robotd_saved_probe_board.py`、`md_padd_probe_board.py`、`md_padd_restart_board.py`、`md_policy_slot_repair_judge.py`（24 真判据 + selftest 7/7 含 6 负对照）。门禁 §4.21 +17，判据 624→**641**，全量 rc=0。文档 `microduck-policy槽修复-healthy变真但可走仍BLOCKED-2026-12-05.md`。

### 2.7 循环深挖（16:00，用户「继续启动循环深挖，把能做的都做了」）
- **B14 DONE（真改板）**：`gamesir-xboxd.service` 是扫描出的唯一失败单元，journal 点名同一个 `seed-v5/deployment-contract.json` 启动门第 3/4 步失败（`status=78/CONFIG`）。泛化 `md_startup_gate_restart_board.py`（unit 白名单）受控重启后 `ActiveState=active`/`ExecMainStatus=0`；复扫 failed=[]，7 关键单元全 active。总线 6 条 `missing IDs consecutive=1` 经 8 次连续采样定性为偶发单帧抖动（全 fresh/stale=[]/partial=0），不判退化。
- **B15 DONE（三重审计闭环）**：backlog 2.4 遗留三重落地 `md_release_provenance_audit.py`（selftest 7/7 负对照全红；真 bundle 44 PASS/0 FAIL/0 SKIP，sha 真重算）——轮次↔hash、报告 verdict 从 stages 重派生、5 关覆盖+eval/rehearsal+hardware_tested 诚实边界。门禁 §4.23 +11。
- **B16 部分 DONE（重校前置）**：`md_rezero_preflight_judge.py` 真证据 `REZERO_PREFLIGHT_NO_GO`——11/13 过，唯一缺口＝黑匣子 `duck-rec`/`duck-journal` 板上 `LoadState=not-found`（上游有≠板上有），受控 enable rc=1 未改造系统。`ship_verdict` 不变。门禁 §4.24 +12。
- 门禁 641→**677**，全量 `ALL_SELFTESTS_PASS` rc=0。文档 `microduck-循环深挖-系统服务全绿与溯源三重审计-2026-12-05.md`。

### 2.8 AI 控制可行性 + plan-only 网关（16:36，用户「加个 AI 控制机器的功能，查查资料」）
- **B17 DONE（一手查证 + 离线原型，未改板）**：官方架构查清——AI/autod/远程客户端都是 `robotd` 的 intent client，只发 `robot.move/head/do/enable` 意图，`safety` 独占 `RobotIo` 写句柄，「Intents not motor writes」是结构性不变量，deadman 明确为 LLM stall 设计（`docs/design/{architecture,autonomous,robotd-design}.md`）。VLA 对照：GR00T/π0 走 System2 慢规划+System1 快控制，RK3566 1GB 跑不动 3B VLA ⇒ 只能云端慢规划+板载 policy 快执行。
- 板上实证：fanhao control48 **无 autod/netpadd/tofd**，仅 configd.sock+robotd.sock；`md_ai_intent_surface_probe_board.py`（selftest 11/11，非法参数法零动作）确认 **13 个意图方法真 dispatch**（move/head/look/stop/enable/init/relax/do/pose/mouth/sound/setMode/skills），`state`/`autonomous` 无。踩坑：无参方法忽略未知字段回 `accepted:true`，复查 online-probe 确认 `policy/torque/homed` 三态未变 ⇒ 安全门有效（accepted≠物理动作），探针加门控快照内置。
- 原型：`md_ai_control_gateway.py`（selftest 21/21，白名单+方法面+安全门+风险分级，默认 DRY_RUN）+ `md_ai_control_judge.py`（17 真判据+3 负对照）。真证据 `ai-control-plan.json`：会动意图（前进/左转/站起）全 BLOCKED，无害意图（发声/张嘴）PLAN_ONLY；防假绿负对照全红。门禁 §4.25 +52，判据 677→**729** rc=0。文档 `microduck-AI控制可行性-官方意图层与plan-only网关-2026-12-05.md`。
- **边界**：物理门未开（零位样机指纹/未 HOME/torque off/黑匣子未装）⇒ AI 只能规划不能执行；下一步物理闭环后再考虑 plan→execute（仍强制安全门+deadman+授权）。

### 2.9 黑匣子研究透 + verify-imu 按源闭环订正（17:00，用户「完全研究透，有问题就查资料」）
- **B18 DONE（一手查证+板级只读，未改板）**：黑匣子一手源码 fanhao375/microduck-replica @3029c9e 取回——`duck_rec.py` 纯只读订阅 `robot.subscribe` + 每秒 fsync、不发控制；service 写死 `User=duck`/`/home/duck`，kissqy 镜像是 radxa（README 明说要改路径）。板上实证：`robot.subscribe` PRESENT（-32602 expected hz，假方法 ABSENT 对照）、`SubscribeParams{hz:Option}` serde(default) 传空 `{}` 合法兼容、无 duck 用户/无 /home/duck、journald 未持久化（掉电真丢日志）、sock 660 root:robot ⇒ 判定 `BLACKBOX_ADAPT_NEEDED`（可装但需改 unit user/path+robot 组，**留用户拍板未装**）。修正上一轮"板上未装原因不明"⇒现原因路径全清楚。
- **B19 DONE（订正长期记忆）**：verify-imu **bus 源早已闭环、不必摆姿**——一手 `feetech.rs:1902` `imu_mount_verified()=verified&&(kind!=Bus||validate_bus_mount)`，`slot()` Bus=>None（不用 [imu_mounts.*] 段），bus 用顶层 `imu_mount_quat`/`imu_mount_verified`。板上顶层 verified=true+quat 单位四元数[0.6171,...]、source=bus、mount_verified=true、calibration_complete=true ⇒ `IMU_VERIFY_BUS_CLOSED`（9 真判据+3 负对照）。模块源 0x6B 硬件缺(B6)是另一回事；bus 闭环≠整机可走。MEMORY §7 旧「verify-imu BLOCKED」已订正。
- 固化：`md_blackbox_feasibility_board.py`/`judge.py`、`md_imu_verify_probe_board.py`/`judge.py`；证据 `blackbox-feasibility.json`、`imu-verify-probe.json`。门禁 §4.26 +38，判据 729→**767** rc=0。全程未改板。文档 `microduck-循环深挖-黑匣子可行性研究透与verify-imu按源闭环订正-2026-12-05.md`。

### 2.10 动作观测闭环+安全门一手核（17:23，用户「继续研究，有问题就查资料」）
- **B20 DONE（一手核+离线审计，未改板）**：核 mozi_rl 三条风险在 MicroDuck 的状态。①跑飞风险：一手 `obs.rs:14-20` 订正 previous action 在 **obs[34:48]**（旧记 [48:51] 错，那是 command vx/vy/vyaw）；`obs.rs:205` previous=last_action 直拷、`control.rs:551-553` last_action=infer 原始输出、`policy.rs:478-508` run 只查 finite 不做 tanh/clamp、`control.rs:561-622` scale/lowpass 不回写 ⇒ 观测与训练同源，**非 mozi 式「观测 raw/执行 clamp 分叉」跑飞结构**。②关节权威表：源码只有舵机行程 clamp（`safety.rs:394`），无 Poppy 式上位机零位表⇒坐实零位掉电丢风险。【2026-12-05 18:30 订正：此为 pollen v0.15.1 源码代误判；板上 control48 的 `feetech.rs:1228/1319` 有完整每关节 min_rad/max_rad 权威表，见 B23】③deadman 订正：`safety.rs:300-328` 只归零 twist/head 保留/500ms/stop 不是 limp⇒**不是整机急停，不能当授权替代品**（订正 AI 网关表述）。
- 复用板级真证据（未重复上板）：`velstand-contract-full.json`（prev_action=raw/clip null/scale=1.0/61-14）、`robotd-toml-files.json`（walk=1cbf8730…/stand=none/custom_only/active+saved sha 一致）。
- 训练侧 mjlab 一手坐实：`observations.py:80-83` last_action 默认返回 manager.action；`action_manager.py:169` `_action[:]=action`（raw，未 scale/clip）；`actions.py:156` clip 只在 processed 执行器分支；contract last_action params={} ⇒ 训练观测 raw，与部署 infer 原始输出严格同源。
- 固化 `md_action_obs_safety_audit.py`（契约 8+toml 7+源码不变量 7+mjlab 同源 5，selftest 10/10 负对照含源码 deadman+ mjlab last_action 改坏，真证据 28 PASS/0 FAIL/0 SKIP）。证据 `action-obs-safety-audit.json`。门禁 §4.27 +38，判据 767→**805** rc=0。文档 `microduck-动作观测闭环与安全门一手核-raw反馈同源与deadman订正-2026-12-05.md`。边界：契约/源码一致性≠物理行为验证；ONNX 界性/deadman 板测/clamp 触发须启 policy 后才有意义。ship_verdict NOT_SHIPPABLE 不变。

### 2.11 ONNX 输出无界实测与上一轮结论精化（17:48，用户「继续研究，有问题就查资料」）
- **B21 DONE（只读下载+离线实测，未改板）**：订正 2.10 边界判断——ONNX 静态文件可直接分析，不必启 policy。`md_fetch_onnx_board.py` 只读 sftp 下载板上 policy.onnx（sha=1cbf8730…=目录名前32位完整 sha，指纹锚 MATCH）；onnx 解析=**API1 feedforward MLP**（4×Gemm+3×Elu 无 Tanh/Clip，末层 Gemm 直出 actions）⇒输出数学无界；onnxruntime +10→±27、+100→±315、标准正态400次 abs_max≈25.7。raw 反馈 200 步收敛（first0.84→last1.24 不发散），mozi 跑飞非结构性必然但靠当前权重经验收敛；safety clamp 只钳执行不回写 obs⇒**上一轮「同源所以安全」精化为 `ONNX_BOUND_UNBOUNDED_FEEDBACK_STABLE`（同源成立、当前权重经验收敛、非结构保证靠 clamp 兜底）**。
- 固化 `md_onnx_action_bound_audit.py`（图结构+实测界性+反馈稳定性；selftest 7 负对照+1 结构对照；真 ONNX 9 PASS/1 WARN/0 FAIL）。证据 `onnx-action-bound-audit.json`、`velstand-policy.onnx`。门禁 §4.28 +23，805→**828** rc=0。文档 `microduck-ONNX输出无界实测与反馈稳定性-上一轮结论精化-2026-12-05.md`。边界：离线单步回填≠真实 50Hz 闭环；物理门仍关，ship_verdict NOT_SHIPPABLE 不变。

### 2.12 意图门 toggle 升级反例（18:05，用户「继续研究，有问题就查资料」）
- **B22 DONE（一手源码代订正+板证审计，未改板）**：`enable` 意图安全性核到 control48 一手。①**源码代铁律**：pollen v0.15.1 无 `home_start_guard`，其 enable 在 Limp+controller+sensors 下直接上 torque——拿它推板上会误判「零位未校准也能上 torque」；板上 build=`replica-imu-verify-control.48` ⇒ 必须用 `.upstream/control48-source-20261202/...`，后者有 R17 IPC 四重拒绝门（bus_startup_refusal / home_start.guard.refusal / imu_ready+errors / policy_error|walk_none）。②**accepted 反例**：guard 拒绝后 `{"on":true}` 直接 refused，但 `{"toggle":true}`（pad Start）`intents.request_init()` + 回 `accepted:true「正在回 HOME，策略保持关闭」`，下一 tick Init（仅 powered_off 门）`safety.set_torque(true)` + `Bringup::Homing` ramp——**accepted:true 在此确对应物理动作**，是「accepted≠物理动作」的有边界反例。板上 guard.ready=false(max_err 133.54°)、phase=control、fresh/imu ok ⇒ 升级前置成立；零位仍样机指纹，ramp 目标不可信。③当前无 AI 触达：网关 `stand_up` 非 toggle + actuation、白名单无 toggle/回 HOME 意图；板上 enable PRESENT ⇒ 通道级潜在路径。
- 固化 `md_intent_gate_escalation_audit.py`（源码13+板9+网关3；selftest 9/9 负对照含删 toggle 升级/删 guard/删 Init 上电/改 build/网关 toggle 化；真证据 25 PASS/0 FAIL/1 WARN）。证据 `intent-gate-escalation-audit.json`。门禁 §4.29 +34，828→**862** rc=0。文档 `microduck-意图门toggle升级反例-control48一手核与accepted语义订正-2026-12-05.md`。踩坑：docstring 安全警告含 `{"toggle":true}` 触发自匹配假绿⇒只在 INTENTS 块内扫描。未上板发 toggle（发即物理动作）；物理门仍关，ship_verdict NOT_SHIPPABLE 不变。

### 2.13 关节限位权威表订正 + HOME ramp 无路径规划（18:30，用户「继续研究，有问题就查资料」）
- **B23 DONE（一手源码代订正+板证审计，未改板）**：订正 B20②「无上位机权威表」——那是 pollen v0.15.1 `safety.rs:394` 源码代误判。control48 一手：①`feetech.rs:1228 target_raw()` 每次写目标 clamp 到实测 `[min_rad,max_rad]`、NaN 拒写、单圈 `[0,4095]` 校验、返回是否 clamp；②`feetech.rs:1319 validate()` 强制 15 关节/min<max finite/**HOME 落在限位内**/两端不跨编码器边界；③`feetech.rs:2192 apply()` 累计 `command_clamps_total`；④`feetech_commissioning.rs:425/970` 标定验证两端点、移动命令拒绝超限 raw。板级 `hd1910-calibration.local.toml` 15 关节各有 zero_raw/direction/limits、quat 单位、motion_enabled=false。板级 `command_clamps_total=0` = policy/ramp 未跑过（非限位无效）；`healthy=true` 蕴含 validate 已过。零位掉电丢风险未解除（12-02 0x0B applied 15/15 offset_changed，当前 raw 仍样机指纹），但机制按本源码代重述。
- **新风险点**：`main.rs:127 HOME_RAMP=2s`、`:1730 homing_target()` 逐关节线性插值、**无 collision/trajectory/path_plan 符号**；ramp 目标经 apply→target_raw 只钳端点不钳中间构型。端点合法≠路径安全；`max_joint_error_deg=133.54°` 的大角度 2s ramp 无机械干涉检查——正是 toggle 升级反例的物理后果。
- 固化 `md_joint_limit_authority_audit.py`（源码13含 ramp 无规划反向判据+toml7+板级7；selftest 10/10 负对照含删 clamp/删 HOME 检查/注入 collision/toml 14 关节/隐藏 clamps；真证据 27 PASS/0 FAIL/1 WARN）。证据 `joint-limit-authority-audit.json`。门禁 §4.30 +37，862→**899** rc=0。文档 `microduck-关节限位权威表订正-HOME-ramp无路径规划-2026-12-05.md`。踩坑：最小文本 `}` 缩进需 4 空格否则函数体正则截取失败；healthy 在另一份 CLI 证据⇒加 `--health-json`。未实跑 ramp，物理门仍关，ship_verdict NOT_SHIPPABLE 不变。

### 2.14 HOME ramp 起点构型静态重建 + 首帧硬钳跳变（18:55，用户「继续研究，有问题就查资料」）
- **B24 DONE（纯静态重建+已落板证，未改板）**：把 B23 未量化的「ramp 起点构型」钉死。一手映射 `feetech.rs:1220 position_rad=(raw−zero_raw)×TAU/4096×direction`；标定表 zero_raw=2048/dir=−1；固件 HOME `model.rs:284 DEFAULT_POSITION`；训练侧 `microduck_constants.py:85 HOME_FRAME` 14 项逐项相同（mouth 不在 policy）。**决定性验证**：用上述映射算最大误差 **133.543°**，与板级 `home_start_guard.max_joint_error_deg=133.542965` 差<0.0001°，worst=head_pitch ⇒静态重建有效。
- **新发现**：起点 2 关节已超权威机械限位——neck_pitch 150.47°>上限70°（首帧硬钳跳变 **80.47°**）、head_pitch 153.54°>上限90°（跳变 **63.54°**），MJCF `robot_allcollisions.xml` jnt_range 独立佐证（neck 上限仅60°）；其余 13 关节（含四腿）在限位内。若 intent client 发 `robot.enable {toggle:true}`→Init，`target_raw()` 首帧即硬钳⇒**不是 2s 平滑 ramp，头部先大角度瞬跳**（B22 升级反例的物理后果具象化）。
- **诚实撤回穿地量化**：手工 `geom_size[2]` 得 HOME 穿地1.86cm 是假象（脚底 mesh type7，size 非 AABB）；STL 顶点套 geom_xmat 左右不对称（与 STAND keyframe 对称矛盾）；MuJoCo 原生接触 STAND/INIT 均 ncon=0⇒不给穿地结论，须真机观测。
- 固化 `md_home_ramp_kinematic_audit.py`（19 判据分5层：完整4+复现2+超限5+HOME双源2+源码6；selftest 11/11 负对照全红；真证据 19 PASS/0 FAIL）。证据 `home-ramp-kinematic-audit.json`。门禁 §4.31 +30，899→**929** rc=0。文档 `microduck-HOME-ramp起点构型静态重建-限位首帧硬钳跳变-2026-12-05.md`。踩坑：少关节负对照触发 KeyError⇒加 cur 长度检查优雅判红。未上板写/未发意图/未启 torque，物理门仍关，ship_verdict NOT_SHIPPABLE 不变。

### 2.15 PS5 DualSense 遥控（19:10，用户新需求「加一个ps5遥控控制功能」）
- **B25 DONE（一手查证+只读板证+离线网关，未改板/未配对/未发写意图）**：官方栈原生支持 DualSense——padd 是 intent client（gilrs 读手柄转 intent→robotd.sock），`pair-a-gamepad.md:15` 明写 Create+PS 配对。板上 padd `Cargo.toml`（control48 blob 66ab958…）`gilrs=0.11`，映射库有 **4 条 Linux PS5 Controller 条目、其中 2 条 0500…（BT bus）** ⇒ `CONFIG_HID_PLAYSTATION` 非 BT 基本按键硬前提（hid-generic 有另一套映射；内核 hid-playstation.c 一手 0x31 report 需专用驱动，但那只影响触摸板/高级特性）。
- **板证（ps5-pad-stack-probe.json）**：内核 6.1.115、`CONFIG_HID_PLAYSTATION is not set`、BlueZ 5.82、`UserspaceHID=false`、`Pairable=no`、**无已配对手柄/无 DS 节点**；`padd.service` **FAILED**（status=78，启动门第2/4步全15舵机 Sync Read 超时——总线又掉线，非手柄问题）。判定 `PS5_BOARD_NOT_PAIRED`（栈兼容 9 PASS）。
- **固化 4 工具**：`md_ps5_pad_stack_probe_board.py`（selftest 10/10）、`md_ps5_remote_feasibility_judge.py`（6/6 含4负对照，分层判定）、`md_ps5_remote_gateway.py`（18/18，按键→intent 锚定 padd main() 事件循环，默认 DRY_RUN_NO_BOARD_WRITE，**不映射裸 toggle enable** 守 B22 反例）、`md_ps5_remote_judge.py`（14/14，真计划 `PS5_REMOTE_PLAN_SAFE`）。真计划：会动全 BLOCKED(safety_gate_closed)、rebootMotors BLOCKED(method_absent)、扳机声 PLAN_ONLY。
- 门禁 §4.32 +53，929→**982** rc=0。文档 `microduck-PS5遥控可行性-栈支持但板未配对-padd离线plan-only网关-2026-12-05.md`。踩坑：BlueZ 5.82 删 `paired-devices` 改 `list`；`has_dualsense` 用裸 `wireless controller` 误匹配 Xbox（负对照抓出）；judge 把「未配对板现状」误做必过判据致配对场景假红（改分层）；`no_toggle_enable` 负对照误扫 skill 名 `sit_toggle`（改只查 robot.enable 方法）。
- **下一步（需用户/物理）**：①拿 PS5 手柄 Create+PS→`sudo robotctl pad pair`→`robotctl pad status` 两行验；②padd.service 需总线恢复才 active；③物理门仍关（零位样机指纹/homed/torque/policy 全 false）⇒ 配对成功也只 plan-only，要真遥控须先 fold 0x0B 重校+回 HOME+五项（需人摆姿）；④触摸板/IMU 需重编内核（高风险不在授权范围）。ship_verdict NOT_SHIPPABLE 不变。

### 2.16 HOME ramp 自碰撞几何实证（19:35，用户「继续研究，有问题就查资料」）
- **B26 DONE（离线 MuJoCo 静态接触，未改板/未发意图/零物理动作）**：回答 B23/B24 留下的「端点合法≠路径安全到底有多大」。一手用 control48 映射重建起点 14 关节 + target_raw 硬钳 + 2s 逐关节线性 ramp，在 `robot_allcollisions.xml`（141 geom）逐帧 `mj_forward` 算接触，过滤 `allcollisions_contacts.xml` 明示的永久幻影对 neck_pitch/jaw_soft。
- **实证结果**：NAIVE（不钳）起点 t=0 **156** 个自接触（头颈与腿/下颌互穿）；FIRMWARE（硬钳后）t=0 **8** 个、t=0.05=1、t≥0.1 **全 0**；HOME 端点独立 0；两条轨迹 t=1 都收敛 0。⇒ 几何分量上「端点合法≠路径安全」风险很小（按固件真实行为第2帧即洁净），风险主要在**非几何分量**（动力学失衡/机械公差/舵机力矩/地面反力），本工具不覆盖须真机。
- **关键方法论事实**：自碰撞是刚体相对几何，与 base 整体位姿无关——z∈{0.08,0.12,0.20}×姿态{直立,绕X30°,绕Y45°} 共 9 组逐帧 ncon 序列完全一致 ⇒ 无需知道起点 base 姿态即可判定。
- 固化 `md_home_ramp_selfcollision_sim.py`（10 真判据 + selftest 5/5 含4负对照：合法起点/不钳/坏模型/缺关节名全红）。证据 `home-ramp-selfcollision-sim.json` `HOME_RAMP_SELFCOLLISION_SIM_OK` 10 PASS/0 FAIL。门禁 §4.33 +15，982→**997** rc=0。文档 `microduck-HOME-ramp自碰撞几何实证-静态接触非动力学-2026-12-05.md`。踩坑：负对照「缺关节名」初版只查数量不查名字致假绿⇒补 names_match；selftest home_raw 用 14 项 HOME14 索引 15 关节点名越界⇒显式区分 mouth。
- **边界**：mj_forward 静态接触几何≠动力学（无重力/执行器/时间推进），self_ncon≠真实碰撞力；只对当前 MJCF + 当前样机零位指纹成立，重校后须重跑。物理门仍关，`ship_verdict=NOT_SHIPPABLE` 不变。

### 2.17 开源对照取长补短（19:55，用户「多查查开源资料，取长补短」）
- **B27 DONE（多源 WebFetch 一手 + control48 一手 + 板级只读探针，未改板/未发意图）**：查 EasyDuck 低电量/连接/IMU 文档 + ROS2 teleop_twist_joy PS5 配置 + Acc-CBF-QP 论文，对照板级。**诚实订正**：初以为「缺低电量保护」，读 control48 一手后改为「核心已有（BATTERY_EMPTY_V=6.6+坐下断力+EMA）/板级显式关闭（`battery_empty_shutdown=false`）/EasyDuck 另有 6.2V 早触发+6.6V3s 恢复滞回增强」。
- **五类分层**：SAME（低电量核心、deadman 语义）、DISABLED（低电量板级启用）、MISSING（6.2V 滞回增强、PS5 开机重连 timer）、N/A（IMU 多型号——bus 已闭环/无 0x6B 硬件缺）、ENHANCEMENT（加速度级 CBF-QP，control48 有 clamp+validate+唯一写句柄无 QP；物理门未开不适用）。
- **板现状恶化**：`health healthy=false/degraded=true/ticks=0`、`startup_failures=5594`（PS5 轮 5514 仍累加）、15 ID 全 missing、padd FAILED ⇒ 总线完全掉线。判定器新增 `board_health_consistent` 守卫堵住自身一处变量名反写（曾输出 healthy=true + 15 ID 全缺矛盾读数）。
- 固化 `md_opensource_gap_probe_board.py` + `md_opensource_gap_judge.py`（10 真判据 + selftest 5/5 含4负对照全红）。证据 `opensource-gap-probe.json`/`opensource-gap-audit.json` `OPENSOURCE_GAP_AUDIT_OK` 10 PASS。门禁 §4.34 +15，997→**1012** rc=0。文档 `microduck-开源对照取长补短-EasyDuck低电量与PS5重连-2026-12-05.md`。踩坑：板上 toml 用 `["safety"]` 带引号键（正则须兼容）、health 判定变量名反写致矛盾读数（加一致性守卫）。物理门仍关，`ship_verdict=NOT_SHIPPABLE` 不变。

### 2.18 总线故障语义开源对照（20:05，用户「继续研究，多查查开源资料，取长补短」）
- **B28 DONE（离线一手源+板证对照，零板写/零意图）**：查 dynamixel_hardware issue #113（`read_error_tolerance=5`/`write_error_tolerance=5` 独立、`on_error`=torque off+disconnect、write guard 首读前不写、NaN/inf 整批拒绝、per-joint torque）、orca_core FeetechClient（RLock+`_flush_input_buffer()` 防迟到包、`hardware_error_bits` 五位解码+5s 节流+`take_hardware_alerts()`、connect purity）、ROS2 官方 lifecycle（4主+6过渡态、Inactive 不读不处理不应答）。对照 control48 同源源码，**核心几乎全有，不是缺功能**。
- **五类分层**：SAME 5（连续读失败升级 `max_consecutive_errors=10`、迟到应答 `complete_but_late`/`accepted_complete_but_late`、错误位检测 `status.error!=0`、首读前不写 `for_startup`+`adopt_torque_state`+`verify_torque`、健康二维分离）；DIFFERENT 1（开源 on_error 自主断力 vs 我们 unhealthy 仅回滚判定——双足跌倒自主断力有代价，须单独评估，不判缺失）；ENHANCEMENT 2（错误位五位解码+节流；写方向独立预算——稀疏快照未见，标 UNVERIFIED 非缺失）；OUR_STRENGTH 1（板级故障走 degraded 不污染 release 判据，可回馈上游）；BOARD 3（degraded=true⟺healthy=false 一致、reason 走 motor bus startup 分支、`startup_failures>0 + consecutive_errors=0 + ticks=0` 是启动门失败正当组合非矛盾）。
- 固化 `md_bus_fault_semantics_judge.py`（13 真判据 + selftest 5/5 含4负对照全红）。证据 `bus-fault-semantics-audit.json` `BUS_FAULT_SEMANTICS_AUDIT_OK` 13 PASS。门禁 §4.35 +18，1012→**1030** rc=0。文档 `microduck-总线故障语义开源对照-核心同构但处置与可观测性粒度不同-2026-12-05.md`。踩坑：`Audit.add()` 多传 True（9处）；板证 startup_failures 藏在 health.out JSON-RPC 字符串里（加 `health_fields()` 解析）；事实锚计数 15 写错（实 13）；负对照构造漏 JSON 冒号后空格致替换未生效（假负对照）。物理门仍关，`ship_verdict=NOT_SHIPPABLE` 不变。

### 2.19 E-Stop 故障域开源对照（20:16，用户「继续研究，多查查开源资料，取长补短」）
- **B29 DONE（离线一手源码+文献+板证，零板写/零意图）**：一手 estop-architecture（E-Stop 必须无 MCU/固件/OS/网络参与地切断能量；GPIO+ISR/固件 PWM disable 只是 functional stop；IEC 60204-1 Cat0/1/2）、Fictionlab（软件零 Twist 同 CPU/OS/网络可靠性；三类 watchdog 100-500ms/1-3s/硬件级；**watchdog 必须与监视对象不同故障域**）、Unitree H1-2 部署经验（独立进程安全层；按急停移除平衡控制→倒下，近人时摔倒可能比原故障更危险）、CMU/Siemens PRISM（人形直接断电可致灾难性失败；安全可停止性策略依赖；中立姿态非总是安全）。源码锚 control48 safety.rs blob `85d585a…`（按 tree sha 锚板上 build）。
- **核心结论**：`deadman`/`robot.stop`/`robot.relax` 是 functional stop 不是 E-Stop——**正确设计非缺陷**。SAME 8（deadman 仅零 twist 源码+测试、500ms、Limit 三变体、日志节流、唯一写句柄 borrow checker 强制、限位 clamp、NaN 整批拒绝）；DIFFERENT 3（set_torque 是总线写非硬件断电、源码无 relay/contactor、**双足断力风险有 PRISM+H1-2 文献支撑故不判缺失**）；ENHANCEMENT 3（stamp watchdog 同故障域、Safety<T> 在 robotd 进程内对照 H1-2 独立进程——架构差距非功能缺失，需硬件/用户拍板）；OUR_STRENGTH 3（deadman_armed 防误警、三计数独立、板故障 degraded 不污染 release）；BOARD 3。
- **真实订正**：判据跑真网关 FAIL——**我自己**曾在 `md_ps5_remote_gateway.py` 两处把 `robot.relax` 注释成「急停」；按一手结论那是 functional stop，已改为「功能停止（非急停）」；判据加否定语境白名单避免把自我澄清判红；订正后 PS5 网关自检仍 18/18。
- 固化 `md_estop_fault_domain_judge.py`（20 真判据 + selftest 6/6 含5负对照全红）。证据 `estop-fault-domain-audit.json` `ESTOP_FAULT_DOMAIN_AUDIT_OK` 20 PASS。门禁 §4.36 +26，1030→**1056** rc=0。文档 `microduck-EStop故障域开源对照-软件停止非急停-双足断力风险-2026-12-05.md`。踩坑：selftest 构造用简化措辞 `three independent events` 而真文是 `the three limits are independent events`（自匹配假绿，真证据才暴露）；PRISM 锚只 3 fact 致 base 假红；负对照 json.dumps 空格坑（加 assert 确认构造生效）；否定语境被关键词误判（加白名单）。物理门仍关，`ship_verdict=NOT_SHIPPABLE` 不变。

### 2.20 发布/回滚门禁开源对照（20:33，用户「继续研究，多查查开源资料，取长补短」）
- **B30 DONE（离线一手源码+官方文档+板证，零板写/零意图）**：一手 RAUC advanced/reference（`On boot, before starting the application, check that the current slot is 'sane'`⇒应用健康系统自判；`Mark()` good/bad/active；`boot-attempts` 默认 3、mark-good 重置计数器）、Gandeevan 2026-09-29（bootcount 只回滚会重启的坏镜像、挂起镜像 bootcount 停在 1⇒需 bootloader 阶段硬件 watchdog + `CONFIG_WATCHDOG_OPEN_TIMEOUT` 有限 + per-service WatchdogSec/sd_notify + bootcount 跨 reset 存活）、control48 updater-design.md blob `909cc662…`/updater.toml blob `62328f9d…`/main.rs health()/robotd.toml。
- **关键诚实点**：`degraded = describe(false,true,…)` 的 `healthy` 字段**同为 false**——「板况不回滚」靠 updater 读三值语义 `healthy commits, degraded commits, anything else reverts`，不是靠 healthy 单字段。板证 `healthy=false+degraded=true+reason=motor bus startup` 与源码一致非矛盾。分层 SAME 8 / KEY 2 / ENHANCEMENT 3（挂起镜像盲区+硬件 watchdog 项标 UNVERIFIED 非缺失）/ OUR_STRENGTH 4 / BOARD+AUDIT 4。
- 固化 `md_update_gate_rollback_judge.py`（21 真判据 + selftest 7/7 含6负对照全红）。证据 `update-gate-rollback-audit.json` `UPDATE_GATE_ROLLBACK_AUDIT_OK` 21 PASS。门禁 §4.37 +28，1056→**1084** rc=0。文档 `microduck-发布回滚门禁开源对照-三值语义与挂起镜像盲区-2026-12-05.md`。踩坑：**selftest 构造简化措辞致自匹配假绿**（真文 `*degraded* commits` 带星号/`hides a hardware\nfault` 跨行，构造简化版 selftest 全绿但真证据 6 FAIL）⇒构造逐字照抄真文+负对照替换串同步修+assert 确认生效；WebFetch 摘要非逐字引用（`EXCLUSIVE predicate` 真文没有）；layers 计数漏一组（加 sum==n_pass 自检）。物理门仍关，`ship_verdict=NOT_SHIPPABLE` 不变。

### 2.21 零位标定开源对照 + 固化形态升级 Skill/MCP（20:57，用户「继续研究，多查开源资料取长补短，能固化的按规范固化成工具脚本/mcp/skill」）
- **B31 DONE（离线一手源码+官方文档+已落板证，零板写/零意图/零物理动作）**：一手 lerobot `motors_bus.py`（sha 98d3deab…，is_calibrated 按 motor name 比对缓存与电机实测不比 id、无校准 RuntimeError、min==max ValueError、set_half_turn_homings sign-magnitude clamp 留一步误差、record_ranges_of_motion 扭矩关闭人工搬动）+ control48 `feetech.rs`（validate() 启动结构校验 name+顺序/重复ID/单圈边界/覆盖 home、target_raw 拒未校准、calibration_complete 逐 j.calibrated、validate_bus_mount IMU 协议不符 redo）。
- **关键诚实结论**：表层同题深层有真实差距。SAME 7 / ENHANCEMENT 3（**lerobot 从电机回读比对缓存，我们只看配置布尔位——固件不回读零位，样机指纹靠外部 preflight，判 ENHANCEMENT 非缺失**）/ OUR_STRENGTH 2（启动 validate 更早拦截、强制15关节顺序）/ BOARD 3。
- **证据类型订正**：样机指纹 2176/1372/1599 是**文档一手结论**（fanhao 踩坑记录，1599 实为 1588±11 近似），**不是板证 JSON 字段**（Absent fields are not evidence）；判据改为文档锚与板证锚分开传参 `board_fingerprint_documented`；fold 基准在 `md_rezero_fold.py` 脚本（FOLD_READY）不在校准 toml。
- 固化 `md_zero_calibration_judge.py`（16 真判据 + selftest 8/8 含7负对照全红）。证据 `zero-calibration-audit.json` `ZERO_CALIBRATION_AUDIT_OK` 16 PASS。门禁 §4.38 +24，1084→**1108** rc=0。文档 `microduck-零位标定开源对照与固化形态升级-2026-12-05.md`。
- **Skill 已落地**：按 Agent Skills 官方规范固化 `opensource-contrast-audit`（用户级，`~/.workbuddy/skills/`）——SKILL.md 精简正文（7步工作流+铁律+description 第三人称触发逻辑+agent_created:true）+ references/pitfalls.md（10条真踩坑）+ references/judge-template.md（判定器骨架）；官方 init_skill.py 初始化 + quick_validate.py 验证 `Skill is valid!`。
- **MCP 结论先行：不硬做**。一手 MCP spec 2025-06-18 server/tools（tools 是 model-controlled、annotations MUST 视为不可信、SHOULD 保留 human in the loop、Servers MUST 校验/限流/清洗）+ B22 toggle 反例（toggle=true → request_init → set_torque → Homing 物理动作）⇒ 写类 intent 绝不暴露 MCP；只读能力面无第二客户端动态发现需求也暂不做。固化 `md_mcp_exposure_judge.py`（8 真判据 + selftest 5/5 含4负对照全红），证据 `mcp-exposure-audit.json` `MCP_EXPOSURE_DEFERRED_OK` 8 PASS。门禁 §4.39 +13，1108→**1121** rc=0。现有 mcp.json 仅 3 个 DB/运维 server，未新增。
- **踩坑**：零位真证据先 2 FAIL（fold 在脚本不在 toml、指纹在文档不在 JSON）、MCP 真证据先 3 FAIL（HTML 换行分割 `<strong>MUST</strong> consider\ntool`、intent audit 是中文 detail 非 Rust 源码、门控字段在 ai-intent-surface.json 不在 online-probe）；json.dumps 空格坑自踩（去空格匹配 vs 带空格 needle）。全部靠真证据跑暴露，selftest 全绿是假象——已固化进 Skill pitfalls。物理门仍关，`ship_verdict=NOT_SHIPPABLE` 不变。

### 2.22 固化形态升级：只读审计 CLI + 操作 Skill + 省 token AI 控制面（21:32/21:56，用户先「继续固化形态升级…」后明确「目的是全自动 AI 控制，还能节省 token」）
- **B32 DONE（离线固化，零板写/零意图/零物理动作）**：把 13 份既有离线判定器收进 `.workbuddy/scripts/microduck-audit-cli/md_audit_cli.py`——白名单审计名、固定脚本/参数/证据路径、参数列表调用子进程（Python subprocess 官方规范）、真 rc、输出 JSON 必须在 evidence 下、无写意图 token/shell 元字符。支持 `--list/--selftest/--verify-evidence/--run/--run-all/--gate`。
- **对齐全自动 AI 控制 + 省 token**：新增 `--ai-context`，复用 `md_ai_control_gateway.py` 的 `gate_from_surface()/evaluate()`，只输出 `mode/gate_ok/blockers/allow/blocked/next/ship` 极简快照；B32 当时 361 chars / ~91 tokens（12-06 B34 已升级为 428 chars / ~107 tokens 的 v2，见 §2.23）。门开负对照仍 `PLAN_ONLY_NO_BOARD_WRITE`，且不出现 `robot.enable`/`set_torque`/`toggle:true`。「全自动」= 审计/裁决/上下文压缩自动，物理执行仍须独立安全层 + 硬件 E-Stop + 0x0B 重校 + HOME + 五项后另行拍板。
- **Skill 落地**：用户级 `~/.workbuddy/skills/microduck-audit-cli/`（`SKILL.md` + `references/commands.md`），按 Agent Skills 官方规范，`quick_validate.py` 验证 `Skill is valid!`。与 `opensource-contrast-audit` 分工：后者是研究流程，前者是操作/证据入口与 AI 控制快照入口。
- **MCP 仍 deferred**：依 MCP spec 2025-06-18（tools model-controlled、annotations 必须视为不可信、SHOULD always human in the loop、Servers MUST 校验/限流/清洗）+ B22 toggle 反例，写类 intent 不暴露，只读无第二客户端需求暂不做；未新增 mcp server，`mcp.json` 未改。MCP 若做，先只暴露 `--ai-context` 这类只读/规划工具。
- **真跑（B32 当时值）**：CLI selftest 17/17；证据校验 `AUDIT_CLI_CONTRACT_OK PASS 95 FAIL 0`（17 契约含 5 项 AI 上下文守卫 + 13×6 证据项）；`--ai-context` 361 chars / ~91 tokens 证据落盘；`--run mcp-exposure` 真跑 8 PASS；未知审计名 rc=2 且无裸 traceback。全量门禁 §4.40 +112，**1121→1233** `ALL_SELFTESTS_PASS` rc=0（12-06 B34 更新为 20/20、PASS 98、1239，见 §2.23）。
- **真门禁暴露的既有 bug**：从仓库外 CWD 跑，§4.32 `md_ps5_remote_judge.py` 默认 `../../evidence/ps5-remote-plan.json` 相对 CWD 致 `FileNotFoundError`。已改脚本相对 `EVID`，并加 CLI 契约守卫，修复后门禁 rc=0。教训：统一入口必须从任意 CWD 真跑，不能只在脚本目录跑。
- 证据 `.workbuddy/evidence/audit-cli-contract.json` + `.workbuddy/evidence/ai-context-plan-only.json`；文档 `microduck-固化形态升级-只读审计CLI与操作Skill-2026-12-05.md`。物理门仍关，`ship_verdict=NOT_SHIPPABLE` 不变。

### 2.23 AI 控制快照时效与动态 next（12-06，用户「继续深入研究，完善和优化」）
- **B34 DONE（纯离线，零板写/零意图）**：发现并修掉两个真实薄弱点——① `next` 原为硬编码三步，与 blockers 无关，若只剩 `all_joints_fresh=false` 会误导 AI 仍去做 fold 重校；② 快照无时效标注，AI 可能把 12-05 落盘的 `gate_ok:false` 当实时事实。
- **一手依据**：Anthropic《Building effective agents》（2024-12-19）原文 "During execution, it's crucial for the agents to gain 'ground truth' from the environment at each step… Agents can then pause for human feedback at checkpoints or when encountering blockers."。据此 `build_ai_context(surface, evidence_path=None)` v2 增 `asof`（证据 mtime，`2026-12-05`）+ `ground=offline_evidence`，`next` 由 blockers 推导：总线不 fresh → `wait bus fresh before any calibration`；门开 → `re-probe live board before any intent`；当前门关 → fold/HOME/five checks then re-probe。CLI 不连板，时效来自落盘时间而非实时探测。
- **板况实证**：192.168.50.216:22 TCP connect_ex 超时 `rc=10035`（WSAETIMEDOUT），板当前不可达 ⇒ 不接实时探测，旧快照更不能冒充实时。
- **真跑**：CLI selftest 17→20（增 offline ground、fresh 时 next 转向、门开要求 re-probe 三守卫，均带负对照）；证据校验 `AUDIT_CLI_CONTRACT_OK PASS 98 FAIL 0`；`--ai-context` 428 chars/~107 tokens（+16 token 换掉时效误判风险）；仓库外 CWD rc=0；Skill `Skill is valid!`、CLI py_compile OK。门禁 §4.40 +112→+118，**1233→1239** `ALL_SELFTESTS_PASS` rc=0。
- 物理门仍关，`ship_verdict=NOT_SHIPPABLE` 不变。

### 2.24 Agent 上下文/工具护栏多源开源对照（12-06，用户「多查查资料，取长补短」）
- **B35 DONE（纯离线，零板写）**：按 `opensource-contrast-audit` Skill 7 步流程，先 Grep 自己源码列已有（白名单/门控/时效/token 预算/写意图禁令），再查四个一手源并逐字落盘 `.workbuddy/evidence/agent-context-sources/`（HTML 原文 + 纯文本 + URL/日期/sha256）：Anthropic 上下文工程 2025-09-29、LangGraph Interrupts、MCP spec 2025-06-18 tools、OpenAI Guardrails（JS 骨架 ⇒ UNVERIFIED 不判缺失）。
- **分层判定**：AUDIT4/SAME8/DIFFERENT2/ENHANCEMENT2/OUR_STRENGTH3/BOARD3 = 22。SAME：最小高信号 token+预算、token-efficient 输出、timestamps+asof、关键动作前人在环+plan-only、model-controlled+写意图禁令、annotations 不可信+强制检查、human in loop+human pose、有限 attention budget。DIFFERENT：LangGraph 持久 checkpointer/`Command(resume=...)` 是框架设计非缺失；just-in-time 引用范式。ENHANCEMENT：快照无 evidence ref 可按需拉取；OpenAI UNVERIFIED。OUR_STRENGTH：写意图 token 禁令强于信任 annotations、动态 next 负对照、门开仍 dry-run。BOARD：门控离线证据/离线来源标注/Absent live 字段≠板可达性。
- **判定器与真跑**：`md_agent_context_safety_judge.py` 22 真判据 + selftest 10/10（9 负对照真变红）；真证据 `AGENT_CONTEXT_SAFETY_AUDIT_OK PASS 22 FAIL 0`。CLI 白名单 13→14，证据校验 `AUDIT_CLI_CONTRACT_OK PASS 104 FAIL 0`（20+14×6）。门禁 §4.40 +124/§4.41 +32，**1239→1277** rc=0。
- **真证据先 3 FAIL**（假绿暴露）：① Windows `read_text` CRLF→LF 归一致 4 源 sha 假红，改 `read_bytes()`；② MCP 两锚真源跨行 `MUST consider\ntool annotations...`/`there SHOULD always\nbe a human...`，selftest 写单行自匹配，改锚常量带 `\n` + 构造逐字照抄。两条已入 `opensource-contrast-audit/references/pitfalls.md` §11/§12。
- 证据 `.workbuddy/evidence/agent-context-safety-audit.json`；文档 `microduck-固化形态升级-只读审计CLI与操作Skill-2026-12-05.md` §12-06 追加。物理门仍关，`ship_verdict=NOT_SHIPPABLE` 不变。

### 2.25 板在线低风险写板：journald 持久化 + 探针 bug 修复（12-06，用户「板子在线了…该写板的写板」→ 选「仅低风险软件项」）
- **B36 DONE（一次真实写板 + 2 个真 bug 修复，全程零 intent/零 torque/零 0x0B）**：板 SSH 22 OPEN；纯只读探针确认 15/15 fresh、50.02Hz、8.03–8.05V、imu_ready+mount_verified、healthy=true、policy/homed/torque 全 false、7 服务全 active（含此前 FAILED 的 padd）。0x0B 前置除黑匣子外基本齐，但按授权不做。
- **两个既有 bug**：`md_blackbox_probe_board.py` 的 `run()` 不接受 timeout 却被调用处传 `timeout=60` 致崩溃→修 + 加 `--selftest-timeout`；黑匣子 unit/脚本板上 `LoadState=not-found`、find 空⇒enable 必失败，可行性"需适配安装"得实锤（未安装，不扩权）。
- **唯一写板**：板上已 `Storage=persistent`（10-robot.conf:26）但 `/var/log/journal` 缺失⇒日志落 /run 掉电丢。依 journald.conf(5)+systemd-tmpfiles(1) 幂等三步 `mkdir -p`+`systemd-tmpfiles --create --prefix`+`journalctl --flush`。回读 `JOURNALD_PERSIST_ENABLED`：2755 root:systemd-journal、4 个 .journal 落盘。回滚命令记录但不自动删证据。补上 0x0B 证据链前置（黑匣子服务仍未装）。
- **固化**：`md_journald_persist_{probe,apply,judge}_board.py`（探针 selftest 9/负4、应用 selftest 9/负5 默认 dry-run、判定器 15 真判据 selftest 5/负4）。CLI 白名单 14→15，证据校验 `PASS 110 FAIL 0`。门禁 §4.42 +20、§4.40 +130，全量 **1277→1303** `ALL_SELFTESTS_PASS` rc=0。
- **AI 快照校核**：`--ai-context` v2 离线标注与今日板证一致（fresh/三态/healthy/next 全吻合），不改来源标注、不新增"实时板况"子命令，避免误导 AI 以为可实时查板。物理门仍全关，`ship_verdict=NOT_SHIPPABLE`。
- 证据 `journald-persist-{probe,apply-dryrun,applied}-20261206.json` + `journald-persist-audit.json`；文档 `microduck-板在线低风险写板-journald持久化-2026-12-06.md`。瞬时 Sync Read 超时（IDs 20/23/24 consecutive=1）需持续观察。

### 2.26 栈工视角对照：AI 快照 v3 过期不隐藏（12-06，用户「多查查资料，从不同角度和方面…该写板的写板」）
- **B37 DONE（离线固化，零板写/零 intent）**：以栈工专家 Stack-chan/xiaozhi 桥接一手沉淀对照 MicroDuck。先 Grep 自己源码定缺口：判活阈值≥2×间隔、工具返回值用指令不用反问、一手源码优先——三项均已覆盖（SAME），**不重复造轮子**；真缺口＝AI 快照只有 asof、无显式年龄告警（栈工「过期不隐藏：静默返回旧数据比查不到更糟」+ Anthropic `timestamps provide important signals` 双向印证）。
- **落地**：`md_audit_cli.py` `build_ai_context` v2→v3，加 `age_days`/`freshness`（FRESH=<2天/STALE=≥2天/UNKNOWN），STALE 时 `next` 首步强制 `re-probe live board: snapshot is N days old`。`today` 可注入做 STALE/FRESH 双向负对照。快照 428→461 chars/107→116 tokens。
- **固化**：`md_stale_context_judge.py`（栈工四锚逐字落盘 `bridge-experience-sources/` + Anthropic 落盘 txt；selftest 8/8 含 7 负对照、真证据 `STALE_CONTEXT_JUDGE_OK PASS 15 FAIL 0`）。CLI 白名单 15→16，证据校验 `PASS 119 FAIL 0`。门禁 §4.40 改 +142、§4.43 +23，全量 **1303→1338** `ALL_SELFTESTS_PASS` rc=0。仓库外 CWD 真跑 rc=0，两 Skill valid。pitfalls §13/§14 回写。
- **本轮未写板（如实标注）**：TCP22 OPEN 但 sshd accept 后 banner 空、paramiko `WinError 10054` → sshd 层瞬时抖动，不可靠连板，不死磕；journald vacuum 官方默认 10%/15% cap 4G 已够（55G 盘）⇒"设计使然"不写。物理门全关，`ship_verdict=NOT_SHIPPABLE`。
- 证据 `stale-context-audit.json` + `ai-context-plan-only.json`（v3）+ `bridge-experience-sources/`；文档 `microduck-固化形态升级-只读审计CLI与操作Skill-2026-12-05.md` §栈工视角。

### 2.27 审计 CLI 真超时/调用审计 + AI 计划证据绑定与新鲜度（12-06，用户连续两轮「继续深入研究，完善和优化，该写板的写板」）
- **B38 DONE（离线固化，零板写/零 intent）**：先 Grep 自己源码，`consecutive_missing`/`stale_blocks`/`age_days`/`freshness`/动态 `next` 已覆盖栈工判活阈值与过期不隐藏 ⇒ SAME，不重复造。真缺口＝审计 CLI 子进程**无超时、无调用审计**。依 MCP 2025-06-18 Tools「Security Considerations」客户端 SHOULD implement timeouts / log tool usage（查证 2026-12-06；沙箱直连原文失败，未落逐字锚），新增 `timeout_seconds`/`run_subprocess`/`make_audit_record`/`write_audit_record`/`audit_log_path`；`--timeout` 默认 180s、非法 rc=2、真超时 rc=4；日志 `.workbuddy/evidence/audit-cli-invocations.jsonl` 只记 ts/name/phase/rc/timed_out/seconds/verdict，不记 argv/口令/板地址。selftest 23→30（7 项含慢命令真超时 rc=4）、证据 119→126、门禁 1338→1352。
- **B39 DONE（离线固化，零板写/零 intent）**：`md_ai_control_gateway.py` 的 `ai-control-plan.json` 原无 asof/证据指纹，旧计划事后重放无法判断是否仍对应当前门控。新增 `surface_fingerprint()`/`surface_asof()`/`surface_freshness()`，计划携带 `surface_sha256`/`surface_asof`/`surface_freshness`/`plan_ground`；新 `md_plan_freshness_judge.py` 验 sha+asof 绑定、FRESH 才 `safe_to_replay`、STALE 禁止重放，写 token 只查 PLAN_ONLY 行（BLOCKED 行 `robot.enable` 是解释非授权）。selftest 8/8（7 负对照）、真证据 `PLAN_FRESHNESS_OK PASS 15 FAIL 0`；CLI 白名单 16→17、证据 126→132；门禁 §4.40 +162、§4.44 +23，**1352→1381** rc=0。门禁用 `--today-from-plan` 防日期漂移，CLI 真跑用真实今天。
- **板复探（如实）**：12:14/12:36 连续用钉死 hostkey 的 runner 复探 journald 只读探针，`192.168.50.216:22` TCP OPEN 但 banner 空、paramiko `WinError 10054`；判 sshd 层未恢复，两轮均未写板。物理门全关，`ship_verdict=NOT_SHIPPABLE` 不变。
- 证据 `audit-cli-invocations.jsonl`/`audit-cli-contract.json`/`plan-freshness-audit.json`/重生的 `ai-control-plan.json`；文档 `microduck-审计CLI超时与调用审计-栈工对照-2026-12-06.md` 与本轮新报告。


### 2.x 追加（2026-12-09 20:35）Deadman 语义与预警可复现性
- **B40 DONE（纯离线，零写板）**：发现并固化两条否定结论——①三段历史帧 deadman 覆盖均 100%，但 odom 位移 1.269/3.230/0.0002 m ⇒ `deadman`/`applied=0` 不能当物理静止证据；②`joint_range` 提前量 +0.661s vs −6.559s 符号相反 ⇒ 不是可复现跌倒预警，禁止升级为闸门（`md_verify_five.diagnose` 早标 COLLECTED_ONLY_NOT_PASS，本轮只做跨片段判定不复制算法）。
- 新工具 `md_deadman_physical_judge.py`（selftest 9/9、4 组负对照），真判 `PHYSICAL_SAFETY_CONTRADICTION PASS 2 FAIL 3 UNVERIFIED 0`；证据 `deadman-physical-20261209.json`。台账 `deadman-physical`（17→18）、门禁 §4.64 +10、§4.61 断言同步、Skill 同步；全量门禁 rc=0，判据 1906→1916。
- 一手边界：robotd/main.rs contact odometry 跳过 coasted tick、lib.rs OdomState 为相对量；odom 是估计量，只判「意图归零≠静止」，不判精确位移/因果，不声称运动稳定。
- 文档 `microduck-Deadman意图归零非静止-跌倒预警不可复现-2026-12-09.md`。物理门（摆姿+0x0B、授权上力）仍关，`ship_verdict=NOT_SHIPPABLE` 不变。


### 2.y 追加（2026-12-09 20:45）跌倒 onset 样本基线洁净度
- **B41 DONE（纯离线，零写板）**：追 root cause 发现 B40 里 joint_range 提前量不可复现的根因是**样本录制起点不干净**——30s 段首帧 gz=-0.6417/track_err=0.2041，post-enable 首帧 gz=-0.9411/track_err=2.8836/vmax=5.68；提前量实为「跌倒后另一信号才出现」的时间差，不是跌倒前预警，标 NOT_ASSESSABLE。pre_enable 基线干净但无 fallen。
- 新工具 `md_fall_onset_baseline_judge.py`（selftest 10/10、6 负对照；复用 `md_verify_five.diagnose` 的 onset 不复制算法），真判 `ONSET_BASELINE_NOT_CLEAN PASS 2 FAIL 3 UNVERIFIED 0`，证据 `fall-onset-baseline-20261209.json`。台账 `fall-onset-baseline`（18→19，offline 12）、门禁 §4.65 +11、§4.61 断言同步、Skill 同步；全量门禁 rc=0，判据 1916→1927。
- 文档 `microduck-跌倒onset基线洁净度-提前量为何不可信-2026-12-09.md`。实操：今后谈跌倒预警必须从干净基线录帧（起始5帧 gz/track/vel 三阈值），否则提前量不可用。物理门（摆姿+0x0B、授权上力）仍关，`ship_verdict=NOT_SHIPPABLE` 不变。


### 2.z 追加（2026-12-09 20:55）控制环 deadline 预算闭环
- **B42 DONE（纯离线，零写板）**：现有 24 条安全网只验常量存在；新工具 `md_loop_deadline_budget_judge.py` 验组合关系并闭环启动期时间证据。🔴 `CONTROL_READBACK_DEADLINE_MS=10` + `(40,1)|(42,2)` 路由 + 15 IDs ⇒ 12-06 启动 218 条 reg40 timeout 的 `elapsed_us≈10220` 正是 10ms readback 预算+220µs 开销，**按设计的快速失败，不是 20ms 慢响应/总线拥塞**；物理根因（供电/DE/握手）仍 UNVERIFIED。
- 13 判据：telemetry20ms 占满 50Hz 周期、readback10ms=半周期、IMU50<holding80<sample100、HOME ramp2s≫holding、真证据中位落 [10,12]ms。selftest 9/9（5 负对照），真判 `DEADLINE_BUDGET_OK PASS 13 FAIL 0 UNVERIFIED 0`，证据 `loop-deadline-budget-20261209.json`。台账 `loop-deadline-budget`（19→20，offline 13）、门禁 §4.66 +10、§4.61 断言同步、Skill 同步；全量门禁 rc=0，判据 1927→1937。
- 文档 `microduck-控制环deadline预算-启动期10ms快速失败闭环-2026-12-09.md`。物理门（摆姿+0x0B、授权上力）仍关，`ship_verdict=NOT_SHIPPABLE` 不变。


### 2.aa 追加（2026-12-09 21:05）证据时间分辨率门禁
- **B43 DONE（纯离线，零写板）**：🔴 `loop.hz≈50` 是控制环自报，三段历史 NDJSON 实际落盘 8.397/8.398/9.818Hz（p95≈120ms）——一帧≈6 tick。此前 deadman/fall-onset/stability-series 隐含"一帧≈一 tick"，时间粒度粗 6 倍=采样混叠；提前量分辨率 ≥120ms，5 帧基线窗≈600ms（原注释误写 100ms，已修）。
- 新工具 `md_evidence_resolution_judge.py`（selftest 11/11、5 负对照）：分层报控制环 vs 落盘率；p95 对照 10/20/50/80/100ms 判 UNOBSERVABLE（证据看不见≠现象不存在）；`main.rs` t=帧组装/t_ns=传感器读 ⇒ 陈旧度抖动 fall30 81.942ms>IMU 50ms 预算标 UNVERIFIED。真判 `RESOLUTION_INSUFFICIENT_FOR_TICK_CLAIMS PASS 17 FAIL 3 UNVERIFIED 19`；证据 `evidence-resolution-20261209.json`。台账 `evidence-resolution`（20→21）、门禁 §4.67 +12、Skill 同步；全量门禁 rc=0，判据 1937→1949。
- 文档 `microduck-证据时间分辨率门禁-50Hz控制环8Hz落盘-2026-12-09.md`。实操：tick 级稳定/毫秒级预警必须录 50Hz 原始帧或用微秒事件日志（deadline 工具用后者不受影响）。物理门（摆姿+0x0B、授权上力）仍关，`ship_verdict=NOT_SHIPPABLE` 不变。


### 2.ab 追加（2026-12-09 21:20）0x0B 偏移数学闭环
- **B44 DONE（纯离线，零写板）**：物理门第一动作「摆 fold 姿+0x0B」的既有门禁 `APPLIED_FOLD_OK` 只验 offset_changed，**不验写进去的数值对不对**——真报告 15 颗全 offset_changed=True/already=False 却全 PASS。一手 `feetech.py:222`「0x0B 把现在位置读数改成 value、偏移舵机自己算自己存」⇒ 必要关系 `(offset_after-(pre-target)) mod 4096==0`。
- 新工具 `md_rezero_offset_math_judge.py`（selftest 15/15、7 负对照；复用 md_rezero_0x0b 的 IDS/FOLD_TARGETS）。🔴 首版误用 canonical `wrap_signed12` 判等值致 id=23 假红（off=2085≡diff=-2011 同余），改为 residue==0 同余判据；路径坑 `HERE.parent.parent`→`HERE.parents[2]`。真判 `OFFSET_MATH_CONSISTENT PASS 13 FAIL 0 UNVERIFIED 0`，15/15 同余自洽；pos_after==target 8/15 仅 INFO。证据 `rezero-offset-math-20261209.json`。台账 `rezero-offset-math`（21→22）、门禁 §4.68 +16、Skill 同步；全量门禁 rc=0，判据 1949→1965。
- 文档 `microduck-0x0B偏移数学闭环-抓offset_changed假绿-2026-12-09.md`。诚实边界：PASS 只证 12-02 写入自洽，不证摆姿正确、不证本机零位已校准（板仍样机指纹、max_err≈133.6°）。物理门（摆姿+0x0B、授权上力）仍关，`ship_verdict=NOT_SHIPPABLE` 不变。


### 2.ac 追加（2026-12-11 09:05）wuxianguanghe/kissqy 开源对照与 IMU 一致性
- **B45 DONE（纯离线，零写板）**：查 `Doomking/microduck-wuxianguanghe`（fanhao375 fork）→ 分层对照 14 PASS。核心 MISSING：本地 12-02 tree.json 早记 gait-analysis/duck_rec.py 路径但未下载，上游已有 50Hz subscribe 录制器 + 8 步态频域脚本；ENHANCEMENT 可吸收 FFT 抖动/跟踪滞后/步频/体检页接地指标；BOARD 上游自述站立走路未真机验证⇒不借结论。
- **B46 DONE（纯离线，零写板）**：深挖 kissqy 10-15 文档，固化"走两三步就摔"根因判据 `dg/dt=−ω×g`（>5°=物理不可能=姿态撒谎）。`md_imu_gyro_consistency_judge.py` selftest6/6（5负对照），三段历史帧缺 gravity/gyro⇒UNVERIFIED_FIELD_MISSING/FAIL0（Absent≠evidence），真判须 duck_rec 50Hz 原始帧。门禁 §4.69(+10)/§4.70(+7)、台账 22→24、判据 1965→1982，全量门禁 rc=0。
- 文档 `microduck-wuxianguanghe-kissqy借鉴-IMU姿态陀螺一致性-2026-12-11.md`。物理门（摆姿+0x0B、授权上力）仍关，`ship_verdict=NOT_SHIPPABLE` 不变；上游 gyro 模式成功是它板的证据，非我方。下一步若要真判 IMU 一致性：用 duck_rec.py 录 50Hz（含 gravity+gyro）再跑新工具。


### 2.ad 追加（2026-12-11 09:25）50Hz 原始帧录制尝试（板离线 BLOCKED）
- **B47 PARTIAL（板离线，零写板）**：用户要"先录 50Hz 原始帧把 IMU 一致性判据跑一遍"。真机录制 BLOCKED——`outline-tap0` 把 192.0.0.0/9 路由到 VPN 隧道 2.0.0.4，SSH banner 5 次全空（TCP 假 OPEN），用户确认板不在线。未假造帧。
- 新工具 `md_duck_rec_capture.py`（access=board-read，selftest 11/11）：复用凭据+hostkey 锚，sftp 上传 `duck_rec.py`（已核只读 subscribe）→录 N 秒→回传 NDJSON→统计帧/字段/p95。板一上线：`--secs 15 --out FRAMES.ndjson` 录制，再喂 `md_imu_gyro_consistency_judge.py --frames`。
- 历史帧全无 imu.gravity/gyro，判据 `UNVERIFIED_FIELD_MISSING PASS 0 FAIL 0 UNVERIFIED 3`（证据 imu-gyro-attempt-20261211.json）。台账 `duck-rec-capture`（24→25）、门禁 §4.71 +11、Skill 同步；全量门禁 rc=0，判据 1982→1993。文档 `microduck-50Hz原始帧录制尝试-outline劫持-2026-12-11.md`。
- 板上线前置：退出 Outline VPN 或给新可达 IP（勿让 tap0 劫持 192.0.0.0/9）；SSH banner 通过后再录。物理门（摆姿+0x0B、授权上力）仍关，`ship_verdict=NOT_SHIPPABLE` 不变。


### 2.ae 追加（2026-12-12）PATH_3 跨 seed 复现：单 seed 是阈值边界假象
- **B48 DONE（纯离线，零写板）**：用户「还有可提升的吗」→ 选补当日 PATH_3 第二步自承短板「单 seed 不证因果」。同仪器（ckpt model_7999/plant hd1910_kp8/sine1Hz/24env/12s/solver100×50，仅 seed 11/22/33 不同）复跑扩展 trace，三份均 600 帧、指纹一致（eval rc=1 是 path3 业务判定非采集失败）。新判据 `md_propulsion_multiseed_judge.py`（复用单 trace `diagnose()` 不复制算法，selftest 7/7 含 6 负对照，台账 propulsion-multiseed=47 工具，门禁 §4.90 +9），真判 `STRUCTURE_STABLE_VERDICT_BOUNDARY`：执行器跟随 motion_ratio 1.20–1.31、足端接触 0.49–0.59、相位滞后 41–48° 三 seed 全稳；只有 body_depth 0.134/0.235/0.270 骑在阈值 0.20 边界致 seed11=COUPLING_LOSS 而 22/33=NO_LOSS（根因 body_amp 抖动≈阈值间距）。**结论：单 seed 二分 verdict 是阈值边界假象、非物理翻案，不构成推翻「瓶颈在推进/步态侧」定性**。两坑已固化：verdict 分歧仅结构段稳+全 base 有效才标 BOUNDARY；NaN 使 diagnose 落回名义 NO_LOSS 故额外查 metric 有限数防冒充。异 plant 负对照 `UNVERIFIED_MIXED_INSTRUMENTS`。报告 `microduck-PATH3跨seed复现-单seed阈值边界非物理翻案-2026-12-12.md`。全量门禁 rc=0，2221→**2230** 判据。物理门仍关，`ship_verdict=NOT_SHIPPABLE` 不变。
- 下一提升点（未做）：body 耦合二分判据改带置信区间（≥3 seed 的 body_amp_ratio 分布做区间估计）；足端力/带载幅频数据解 body_amp 抖动物理来源（数据缺口，非纯离线可补）。

### 追加（2026-12-12）2.af body 耦合二分判据升级为区间判定（离线零板写）
用户"继续"，承接 2.ae 自承的下一提升点。新离线判据 `md_propulsion_interval_judge.py`（复用 `diagnose()` 不复制算法，台账 propulsion-interval=48 工具，门禁 §4.91 selftest 8 + 真判 1 + 异 plant 负对照 1 = 10，自检 8/8 含 7 类负对照 + 真 diagnose 集成）真判 `BODY_COUPLING_BORDERLINE/verified=false`：body_depth 观测区间 [0.134,0.270] 跨 BODY_DEPTH_MIN=0.20、95% t-CI [0.038,0.389] 更宽（n=3/df=2/t=4.303）统计上无法判定；但 body_amp_ratio 区间 [0.374,0.579]、CI 下界 0.177>0.10 门控 = 绝对幅值三 seed 稳定充分。方法论升级：主判据用观测区间（n=3 时 t-CI 保守只作上下文 ci95_t 字段），三档 DEFICIT/BORDERLINE/SUFFICIENT_CONFIRMED 仅 *_CONFIRMED 才 verified=true，BORDERLINE 绝不读成 PASS；先过绝对幅值门控再判归一化深度区间防尺度假绿。**核心定性（执行器带宽没问题/身体确实在动/瓶颈在推进耦合步频映射）不因升级动摇**，从判据层消除了阈值边界假象被误读为物理结论。异 plant 负对照 `UNVERIFIED_MIXED_INSTRUMENTS`。报告 `microduck-PATH3区间判定升级-单点二分到置信区间-2026-12-12.md`。全量门禁 rc=0，2230→**2240** 判据、48 工具。物理门仍关，`ship_verdict=NOT_SHIPPABLE` 不变。
- 下一提升点（未做，数据缺口）：解 body_amp 抖动（0.037–0.058）的物理来源需足端反力/带载幅频数据，当前 trace 没有，属物理采集前提非纯离线可补。

### 追加（2026-12-12）2.ag 低电状态机源码锚定判据（离线零板写）
用户"继续"，盘点出低电提示已刷机但统一门禁无状态机守卫。新判据 `md_low_battery_warn_judge.py`（台账 low-battery-warn-judge=49 工具，门禁 §4.92 selftest 9 + 真判 1 = 10，自检 9/9）三层：①源码锚定（main.rs sha 92f92356…/model.rs sha 98108bb1… + 18 关键分支文本）②阈值派生（6.6/8.2×0.25/0.35 复算 7.00/7.16 防硬编码）③Python 复刻状态机 14-case 真值表（触发/一次性/迟滞/清除/冷却门/冷却到期/未知电压）。真判 `LOW_BATTERY_WARN_OK`（18/18 锚点 + 14/14 行为）。诚实：行为层是 Python 复刻规格非 Rust 二进制，真实低压听感仍 UNVERIFIED（当前 7.86V）。负对照覆盖系数/删分支/Alarm 改 Coo/删单测/model 常量漂移/sha 漂移，三个 verdict 分支（OK/ANCHOR_FAIL/SPEC_FAIL）独立测到。证据 `low-battery-warn-judge-20261212.json`。报告 `microduck-低电状态机回归守卫-源码锚定判据-2026-12-12.md`。全量门禁 rc=0，2240→**2250** 判据、49 工具。物理门仍关，`ship_verdict=NOT_SHIPPABLE` 不变。
- 下一提升点（需物理/独立拍板）：真实低电压听感触发（可控电源）、走路非 limp 录帧、HOME/0x0B 重校、足端反力数据解 body_amp 抖动。

### 追加（2026-12-12）2.ah 低电补丁刷后长期运行稳定性复核（板级只读，零板写）
用户"继续"。前几轮已把纯离线判据做尽，本轮补真实空白：低电补丁刷机后只有瞬时 `POSTFLASH_OK`（10 分钟窗），未验证长期稳定、误报累积、二进制被覆盖。新板级只读探针 `md_lowbat_longrun_probe_board.py`（经 `md_board_runner.py` 上传 sudo 执行；台账 low-battery-longrun=50 工具/board-read；门禁 §4.93 selftest 17 + 真证据 1 + 负对照 1 = 19，自检 17/17 含 12 类负对照）。判定纯函数 `longrun_verdict()` 11 项判据显式列出，任一 UNVERIFIED 不得翻绿。真判 **`LONGRUN_OK`**：运行 3106s≈51.8min、`ExecMainStart=14:19:09 CST`（吻合刷机）、NRestarts=0、ActiveState=active、低电误报 0 / 总线 no-answer 0（90min 窗 44 行）、控制环 49.971Hz/ticks 155277/missed 2、IMU ready/no stale、电机最热 18°C、CPU 51.25°C 无 throttle、sha 仍 `aeeb9abd…` 未覆盖、电压 7.569V/60.6%。错 sha 负对照真跑判 `LONGRUN_UNVERIFIED` rc=4。**诚实边界：当前 7.569V 仍高于 7.00V 触发线，只证正常电压不误响 + 服务长期稳定，不证低压会响**（真实听感仍 UNVERIFIED，需可控电源）。全程只读：零 intent/上力/HOME/0x0B/寄存器写。报告 `microduck-低电刷后长期稳定性复核-只读探针-2026-12-12.md`。全量门禁 rc=0，2250→**2269** 判据、50 工具。`ship_verdict=NOT_SHIPPABLE` 不变。
- 真正剩余提升点（需物理/独立拍板，无纯离线空间）：低电压听感触发（可控电源降到 7.00V 下）、走路非 limp 录帧（补 UPRIGHT_WALK）、HOME/0x0B 零位重校（写板独立授权）、足端反力数据解 body_amp 抖动。

### 追加（2026-12-12）2.ai 三项物理闭环工具备齐（用户暂不做物理动作）
用户"低电压听感触发、走路非 limp 录帧、HOME/0x0B 零位重校都做"，结构化确认后选"暂无法做物理动作"⇒备齐远程工具链。①走路真根因:duck_rec.py漏 odom/gyro(现有751帧全 held+deadman判不了走),新 md_upright_walk_judge.py(16/16,真判751帧NOT_UPRIGHT_WALK)+duck_rec_walk.py补字段;一手RobotState(lib.rs:2651-2680)。②低压触发:md_lowbat_trigger_probe_board.py(19/19,board-read),阈值从model常量派生(7.00/7.16/60s),板上20s空闲真判NOT_TRIGGERED(40样本7.96-8.06V),can_claim_audible=False。③0x0B链已完整不重写。三合一执行单+报告落 docs/active。门禁§4.94(+17)+§4.95(+20)=+37,台账50→52工具/2269→2306判据。**踩坑:§4.61硬编码'50 tools'先致门禁红,改52修复(改台账条数必同步门禁硬编码)**。物理动作仍需现场:降压≤7V听感/上力扶机推摇杆录帧/摆折叠姿态0x0B+断电回读(SSH会断)。零板写,ship_verdict=NOT_SHIPPABLE。

### 追加（2026-12-12）2.aj 五轮自主优化：元审计与假绿防护（全离线零板写）
用户"自己推进研究...先做5轮"。①registry-gate-consistency:固化"改台账忘改门禁硬编码'N tools'"重复踩坑,7/7自检。②evidence-integrity:扫291 JSON/116 verdict抓假绿+计数矛盾,口径跳过业务分类键(如dr-effective)否则误报。③unbounded-nn-clamp:**纠正旧记忆**无界ONNX真正兜底是关节目标clamp到JOINT_LIMITS(DuckBuddy主树,非control48精简树)+NaN refuse写hold+deadman只清twist,Python复刻9判据。④boot-wait-attribution-boundary:防把*_JUDGE_OK误读成物理根因已定位,离线排除5项/不能判定1项(电源时序vs握手需示波器),physical=UNVERIFIED。⑤tool-graph-zombie:0僵尸/5回归盲区(hat-inventory/servo-diag/wifi-qr/sim-truth/stand-walk,有文档非死制品)。**实测轮2抓到轮5自己证据counts.WARN假矛盾,修为n_blindspots独立字段**。门禁§4.96-4.100+36判据,台账52→57工具/2306→2342判据。报告docs/active/microduck-五轮自主优化-元审计与假绿防护-2026-12-12.md。物理三项仍现场,ship_verdict=NOT_SHIPPABLE。

### 追加（2026-12-12）2.ak 开源机器人十轮借鉴审计（纯离线零板写）
用户"查开源机器人值得借鉴的,来10轮"。10合1判据md_opensource_robotics_10round_judge.py(12/12自检/真判OPENSOURCE_10ROUND_OK):OpenCat/LeRobot/BehaviorTree.CPP/Nav2/PX4/Isaac Lab/micro-ROS/MuJoCo Menagerie/Reachy Mini/rosbag2-MCAP,每项一手来源URL+日期2026-12-12+启示+边界,分层BORROW/BORROW_IF/REFERENCE/KNOWLEDGE/NOT_BORROWABLE。三条收敛线索:①录帧schema契约(LeRobot+rosbag2交叉印证漏odom/gyro根因,现duck_rec_walk.py方向已落地)②intent"拒绝即清请求"语义(B22根因,改网关须独立拍板)③软件调参天花板第三方旁证(Isaac Lab ADR/DR,降再训诱惑)。关键禁例:PX4 return/land断力不可搬双足(EStop教训)。门禁§4.101+13判据/台账58工具2355判据/§4.61硬编码58。报告docs/active/microduck-开源机器人十轮借鉴审计-2026-12-12.md。物理项仍现场,零板写,ship_verdict=NOT_SHIPPABLE。

### 追加（2026-12-12）2.al 候选功能举一反三审计（纯离线零板写）
用户"能加什么功能/举一反三/多查资料"。以低电范式(一手字段+现成通道+成熟状态机+阈值派生)筛候选,做成md_feature_candidate_audit.py(8/8自检/真判OK 45check)。8候选全NEEDS_APPROVAL:F01舵机过温/F02 IMU冻结(25读阈值源最完整,首选)/F03控制环掉速/F04总线启动失败/F05过流堵转/F06 SoC过热/F07开机完成+网络错误提示音/F08电量分级播报。一手lib.rs(HealthResult字段全'reported never judged')/bus.rs(STALE_RUN_WARN=25)/rest.rs+thermal.rs(上游有≠板上有,我方THERMAL_GAP未闭环);二手旁证xiaozhi-esp32 v1.4.4(系统音效+低电多语言+电量管理)。门禁§4.102+9判据/台账59工具2364判据/硬编码59,全量rc=0。报告docs/active/microduck-候选功能举一反三审计-2026-12-12.md。中立:可监测但可提示/动作全需拍板,零板写,ship_verdict=NOT_SHIPPABLE。

### 追加（2026-12-12）2.am 十五轮技术深挖借鉴审计（纯离线零板写）
用户"按这个节奏,来15轮"。偏底层技术机制(执行器保护/控制理论/实时性/可观测性/标准/总线硬件),一手官方datasheet+标准原文+仓库/论文,与十轮开源生态区分。15合1判据md_15round_tech_judge.py(18/18自检/真判TECH15ROUND_OK/15项/10可借/5参考/38check/0FAIL,6负对照全非OK)。15项对应真实痛点:①飞特STS3215过温70°C/过流2A→F01舵机过温(阈值不照搬)②MIT Cheetah MPC+WBIC足端反力一等公民→PATH_3缺力闭环③LIPM/ZMP/CapturePoint时间常数0.3s vs帧p50≈119ms→跌倒判据④DualSense HID evdev节点→PS5遥控(配对仍BLOCKED)⑤VL53L5CX直方图抗>60cm盖片串扰→ToF带盖有源可算⑥Zenoh消息带timestamp/source→IPC暴露面⑦PREEMPT_RT看worst-case cyclictest→时序缺口⑧W3C Trace Context解析失败即重建→freshness STALE禁重放同构⑨ISO10218-1:2025明文不适用消费服务机器人→EStop移除不能背书⑩Gazebo ODE pyramid/cone摩擦是同仪器可比隐藏变量→training不改plant⑪ROS2 QoS lifespan静默丢弃=STALE/deadline=deadman⑫TCA9548A 1-to-8 I²C mux+RESET(加件须拍板,不套TTL舵机)⑬U-Boot bootcount"读0无法区分新设备与真零"→NRestarts=0非铁证/Absent≠证据⑭AprilTag3→摆码解码对照⑮Madgwick/Fusion加速度拒绝+recovery→走路加速度污染姿态守卫。实判可借10/参考5/0项声称已落地(官方有≠板上有)。门禁§4.103(+19)/台账60工具2383判据/硬编码60,一致性tools=60 criteria=2383 findings=[],全量rc=0 ALL_SELFTESTS_PASS。报告docs/active/microduck-十五轮技术深挖借鉴审计-2026-12-12.md。下一步候选(需拍板):bootcount只读核查/DualSense只读输入探针/舵机过温(复用低电范式)。零板写零intent,ship_verdict=NOT_SHIPPABLE。

### 追加（2026-12-12）2.an「把能落地的落地」真落地（板级只读+离线判据，零刷机）
用户"把能落地的落地"。三层界定后做零副作用两项。①md_landing_board_probe.py(板级只读,landing-board-probe-20261212.json):真机10/10候选字段可读(battery/motors.max_c/hottest/imu.stale_blocks/bus/cpu_temp/ctrl_hz),bootcount本板读不到(fw_printenv缺失/mmc无mtd)诚实标UNVERIFIED_COUNTER_UNREADABLE不伪造PASS,DualSense未配对(无054c:0ce6)仍BLOCKED,自检11/11真判LANDING_BOARD_OK。②md_imu_frozen_warn_judge.py(离线F02预备判据,imu-frozen-warn-prep-20261212.json):bus.rs a3b7ea94…/lib.rs 74479b7c…源锚+8片段+50Hz×0.5s派生25读+12行真值表,自检8/8(修复负数no-op缺口)真判IMU_FROZEN_PREP_OK,kind=PREPARATORY_JUDGE_NOT_IMPLEMENTED(没改固件没刷机,复刻非Rust,真机发声UNVERIFIED)。门禁§4.104(+12)/§4.105(+9),硬编码60→62,台账62工具2404判据,一致性全绿,全量rc=0 ALL_SELFTESTS_PASS。踩坑:门禁核对真证据不依赖截断stdout(base log只print前2600字符切掉排序靠后verdict致假红)。报告docs/active/microduck-能落地的落地执行-2026-12-12.md。仍需拍板:F02发声(预备就绪)/F01过温(阈值实测)/其他提示/DualSense配对/物理三项。零intent零刷机零板写,ship_verdict=NOT_SHIPPABLE。

### 追加（2026-12-12）2.ao F02 IMU冻结发声固件真落地（授权刷机）
用户"授权F02发声落地"+"其他能落地的也落地"。三条件硬筛8候选仅F02满足,其余诚实不硬凑。低电版main.rs(92f92356→b00ca812)追加F02:常量25读(50Hz×0.5s=FROZEN_RUN)/500读冷却,纯函数imu_frozen_warn_step+update复用SoundTag::Alarm只入声音队列,3 Rust单测全过;回归F02版298passed/21failed vs baseline295/21⇒零回归(21既有)。WSL cargo board编译(坑:坏zig wrapper→用/root/.local/opt/zig-0.17.1/zig),binary sha2bf432be。刷机三阶段backup(回滚点aeeb9abd)→verify(PRECHECK_OK/错sha负对照FAIL)→flash(FLASH_OK回读sha一致+两标记+RPC healthy)。刷后md_f02_postflash_judge自检15/15真判F02_POSTFLASH_OK(修NRestarts字符串假红bug)。四源码判据sha同步b00ca812(lowbat/startup-envelope/thermal/feature-candidate;首次漏feature-candidate致§4.102假红)。门禁§4.106(+25)/硬编码63/台账63工具2429判据。诚实:真刷机但冻结会响仍UNVERIFIED(stale=0只证无误报+代码在板,需注入冻结样本/现场人耳),零intent零上力零寄存器,物理三项仍现场,ship_verdict=NOT_SHIPPABLE。报告docs/active/microduck-F02-IMU冻结发声固件落地-2026-12-12.md。

### 追加（2026-12-12）2.ap 待机开机+语音唤醒+最省电 平衡方案（两级唤醒）
用户诉求链:待机开机/选2-3-4/无物理开关/最省电/语音唤醒也要取平衡/多查资料/举一反三加规范。核心矛盾:最省电与语音唤醒物理互斥。平衡解=两级唤醒:一级SoundSentry RMS门控(板上现成pet-detect,安静零推理)+二级sherpa-onnx zh-en3M KWS(门控命中才跑),三模式ECO/BALANCED(推荐)/ALERT。板级只读:freeze mem支持/rtc808 wakealarm在/rk805 pwrkey无按钮/aic3104 mic在/onnxruntime1.28在/pet-detect.service inactive。一手:sherpa README(KWS+VAD+arm64+RK NPU)、kws模型sha68447f4f、openWakeWord模型CC BY-NC-SA、**KWS权重许可证UNRESOLVED(issue#3760悬而未决)不商用**。判据md_standby_wake_balance_judge.py源锚worker e4c50deb+lib fb8419b2全命中/11真值表/自检12真判OK/kind=NOT_FLASHED。门禁§4.107(+20)/硬编码64/台账64工具2449判据全绿。**举一反三固化进MEMORY.md操作准则6条**。零刷机零intent零站立,KWS听懂/许可证/深待机resume均UNVERIFIED,ship_verdict=NOT_SHIPPABLE。报告docs/active/microduck-待机开机与语音唤醒平衡方案-2026-12-12.md。

### 追加（2026-12-12）2.aq KWS 许可证澄清 + 模型下载（用户「先把能做的都做了,真机站立还无法进行」）
一手 API 复核纠正旧记忆：#3760 已于 2026-08-10 关闭并指向 #3802；作者 pkufool 2026-10-08 写明 "I updated the license in modelscope repo (Apache 2.0)."，维护者 csukuangfj 2026-10-26 确认 "So both KWS models mentioned in the PR title use Apache 2.0."；ModelScope API License='Apache License 2.0' + README front matter 一致；GitHub asset sha256=68447f4f…/size=32885699。结论：KWS 权重/仓库 Apache-2.0 已澄清；tokens.txt/en.phone 逐文件归属追问（#3802 末条 2026-12-12）仍 UNANSWERED 保留 caveat。GitHub release 直链经代理 502 失败，改用官方 ModelScope 同源 git 克隆 HEAD afc4a534… 129.23MiB 到 .workbuddy/evidence/kws-model-20261212/modelscope-zh-en-3M（含 ONNX/tokens.txt/g2p.dict）。新工具 md_kws_license_judge.py 自检 11/11（9 类负对照）+ 真判 KWS_LICENSE_CLEARED_APACHE2 18/18，原始 API 响应落 .workbuddy/evidence/kws-license-20261212/。同步更新 md_standby_wake_balance_judge.py 许可证字段并重生成证据。门禁 §4.108(+19)/硬编码 64→65/台账 64→65 工具 2449→2468 判据，全量 rc=0 ALL_SELFTESTS_PASS。诚实：模型到位≠声学唤醒可用，未上板跑 KWS/未测唤醒词误唤醒；深待机 SoC 停摆不能跑 KWS；站立/HOME/0x0B/低压听感/走路录帧全未做，零 intent 零刷机零板写，ship_verdict=NOT_SHIPPABLE。报告 docs/active/microduck-KWS许可证澄清与模型下载-2026-12-12.md。

### 追加（2026-12-12）2.ar「把能做的做了」KWS 模型完整性 + en.phone 前提更正（纯离线零板写）
用户再令"把能做的做了"(真机站立仍不可进行)。补上一轮缺口:只判了许可证+clone,没逐文件核对本地 clone 与官方清单。一手落盘 modelscope_filelist.json(API repo/files Recursive,26 条/22 blob sha256+size,sha779fb940…,直连)、keyword-spotter.cc(master 源码 sha91d3fce…,逐字 'never builds a BPE encoder...it does not need bpe_vocab' 跨行)。新判据 md_kws_model_integrity_judge.py:22/22 与官方一致(19 二进制原 sha MATCH + 3 文本 CRLF→LF 归一化 MATCH,Windows checkout 换行坑未误判损坏),自检 11/11(9 负对照)真判 KWS_MODEL_INTEGRITY_OK 12/12。**更正错误前提**:phone-based 模型(tokens=音素+g2p.dict),官方清单无 en.phone,KWS 只需 encoder/decoder/joiner/tokens.txt、不需 lexicon ⇒ 上轮"en.phone 归属 UNANSWERED 阻断落地"站不住;tokens.txt 单独归属 caveat 仅商用留档非落地前提。门禁 §4.109(+19)/硬编码 65→66/台账 66 工具 2487 判据,一致性 tools=66 criteria=2487 gate_anchor=66 findings=[],全量 rc=0 ALL_SELFTESTS_PASS。板 TCP+banner 探测 22 connect OK/banner SSH-2.0-OpenSSH_10.0p2(在线无劫持),但本环境无 paramiko venv+系统 python 无 paramiko ⇒ 板级只读探针未执行不强连不假造。诚实:完整性 PASS≠声学唤醒可用(未上板跑 KWS/未测唤醒词误唤醒功耗),站立/HOME/0x0B/低电听感/走路录帧全未做,零 intent 零刷机零板写,ship_verdict=NOT_SHIPPABLE。报告 docs/active/microduck-KWS许可证澄清与模型下载-2026-12-12.md §6。

### 追加（2026-12-12）2.as KWS worker 编译可行性查证（用户「没验证的部分查资料把他验证了」）
刷机探查中一度误判"缺 sherpa-onnx 库 + WSL 缺 cmake/ninja/protoc ⇒ KWS worker 不可编译，只能先刷状态机+Greet"。用户要求查一手资料验证掉。一手查证(crates.io API + 下载 crate 解包 build.rs + GitHub release API,2026-12-12,原始响应落 .workbuddy/evidence/sherpa-crate-probe/)推翻误判:sherpa-onnx v2.0.4 Rust crate 带 KeywordSpotter/KeywordSpotterConfig API(kws.rs keywords_file/keywords_buf),sys build.rs build-deps 只有 bzip2/tar/ureq/zip 无 cmake/protoc,自动从 release v2.0.4 拉预编译 sherpa-onnx-v2.0.4-linux-aarch64-static-lib.tar.bz2(sha c0bf26fb…/size 23947180/HTTP200)。实测 WSL cargo check --target aarch64-unknown-linux-gnu 成功(4m19s),17 个 .a(libsherpa-onnx-core/libonnxruntime 等)落 target/。新判据 md_kws_build_feasibility_judge.py 自检 9/9(7负对照)真判 KWS_BUILD_FEASIBLE 17/17,证据 kws-build-feasibility-20261212.json。门禁 §4.110(+17)/硬编码 66→67/台账 67 工具 2504 判据,一致性 tools67 criteria2504 gate_anchor67 findings[],全量 rc=0 ALL_SELFTESTS_PASS。**方法论**:ldconfig 查不到≠不可用(Absent≠不可能),现代 Rust crate build.rs 自带预编译库下载不必本地 cmake/protoc,遇缺依赖先查 build.rs+release 资产。**诚实**:可编译≠听懂唤醒词(未部署模型到板/未测唤醒词误唤醒功耗),未改固件未刷机零 intent 零上力。报告 docs/active/microduck-待机开机与语音唤醒平衡方案-2026-12-12.md §8。

### 追加（2026-12-12）2.at wake-greet 唤醒问候固件真刷机（用户授权刷机+选"刷最小可真验增量"）
定位 F02 实际源码树 = control48-full/Microduck-kissqy(main.rs b00ca812→6b6b2aa8,纠正上一轮误看的 control48-source-20261202)。板上 [audio] 全注释但默认 enabled/greet=true、greet 音库10变体在 → voice 真实存在非死代码;pet_detect 未启用故不接 Voice 触发(无生产者)。落地纯软件 wake-greet:Intents.last_control_us 被动打戳(apply_intent),静默60s后返回→120s冷却播一次 SoundTag::Greet,复用 F02 声音队列,不碰 torque/policy/上力/物理门。Rust 单测 6/6,全量 304pass/21fail(=F02 baseline,零回归);WSL cargo board aarch64 sha dc4594bf…/7161152B,三套标记(wake-greet+F02+低电)齐。刷机三阶段 backup(回滚点2bf432be F02版)→verify(PRECHECK_OK+篡改sha负对照 rc4)→flash(FLASH_OK,回读sha一致,RPC healthy 50.6Hz/7.68V/errors0/NRestarts0),独立只读复核 WAKEGREET_POSTFLASH_OK。源码sha同步4判据(b00ca812→6b6b2aa8,历史证据不回写)恢复全量门禁 rc0。新判据 md_wake_greet_judge.py selftest8/8真判 WAKE_GREET_OK37/37;门禁§4.111(+18)/硬编码67→68/台账68工具2522判据,一致性OK,全量 ALL_SELFTESTS_PASS。诚实:真实"离席60s回来听到greet"需现场人耳UNVERIFIED,零intent零上力零物理门零站立,ship_verdict=NOT_SHIPPABLE。报告 docs/active/microduck-wake-greet固件落地-2026-12-12.md。

### 追加（2026-12-12）2.au 360°完善/优化/强化机会审计（纯离线查资料，零板写）
用户"进行360度无死角查一下还有哪里可以完善优化强化,多查查资料"。四路多源检索(控制栈安全/步态、KWS低功耗误唤醒、OTA+看门狗+可观测性、桌面机标定/电源/热/交互)+交叉比对 backlog B1-B48 与当日23轮,剔除已做项(CBF/EStop/回滚门禁/零位对照/ONNX-clamp/deadman/bootcount/IMU一致性/时间分辨率/HOME ramp/deadline/KWS许可模型编译/三固件),只列真正空白。**四层22项**:🟢A可离线落地6(KWS声学判决门=迟滞双阈值+多帧投票+静音门控+二次确认+冷却,来源百度/21ic/Apple2018/Amazon两阶段;KWS验收四指标次24h口径JB/T14938-2025;看门狗喂狗权收敛健康聚合点语义;pstore/ramoops崩溃现场三坑;指令防火墙限速/突变/LOCKDOWN;AEC自反馈回声=wake-greet×未来KWS特有冲突);🟡B需拍板5(KWS worker部署+声学、待机状态机刷机、ramoops写板、热降频联动策略[二手引一手仓库标UNVERIFIED_LOCALLY]、AEC音频路由);🔵C现场物理5(IMU六面法+温补+Allan、舵机裸机粗校→装机精校工艺+验收门、低压听感、KWS误唤醒24h实测、人耳);⚪D知识/不适用6(DIAL-MPC算力不够、SROS2非我方架构、物理数字信任边界、低温禁唤醒、唤醒词长度、交互缓动)。最高价值3空白=KWS判决门逻辑/看门狗假活语义/ramoops现场。**本轮纯审计零刷机零写板零intent零新判据,物理门仍关,ship_verdict=NOT_SHIPPABLE**。报告 docs/active/microduck-360度完善优化强化机会审计-2026-12-12.md。下一步首选P0落地A1。

### 追加（2026-12-12）2.av A1 落地：KWS 声学判决门判据 + sherpa 内置判决链关键订正（纯离线零板写）
用户"继续做+再查空白查资料"。落地 360° 审计 A1。两轮一手检索带来**关键订正**:sherpa-onnx 的 KeywordSpotter 是**短语级解码**,自带判决链(keywords_threshold=0.25 作用在每 token 平均 softmax 后验、num_trailing_blanks=1 尾随 blank、1.5s 静音自动 Reset),KeywordResult **不返回置信度** ⇒ A1 原设想"在 sherpa 输出上叠概率阈值门"是重复判据且无分数可用。判据据此改为两层:L0(sherpa 内置,只核实源码锚/sha 不重造)+L1(应用层后处理:能量/静音门→5帧4票+迟滞hi0.85/lo0.55→二次确认200ms→冷却1500ms→播放期门控A6)。经 GitHub contents API 拉 4 一手源码(keyword-spotter.h/transducer-keyword-decoder.cc/keyword-spotter-transducer-impl.h/context-graph.cc)落 .workbuddy/evidence/kws-decision-gate-20261212/ 并算 sha(source_manifest.json)。新判据 md_kws_decision_gate_judge.py 真判 42/42 KWS_DECISION_GATE_OK、自检 14/14;负对照:篡改源码锚→翻红、二次确认退化到50%→误唤醒回12次/天、迟滞参数改坏→行为变。踩坑:keyword_result_has_score 误把 float 类型词当置信度字段(改只认字段名)、真值表多例只喂4帧但 win=5 须喂满(改5帧)。一手来源(均查证2026-12-12):百度开发者中心 article?id=10101492、21ic a/1017861+a/1014844、microWakeWord-rs tuning/cooldowns(冷却默认1s/Detector无冷却)、Orion WAKEWORD.md(能量门2×噪声底+RMS30)、IEEE Access doi 10.1109/ACCESS.2021.3139508。门禁 §4.112(+56)/§4.61 硬编码 68→69/台账 69 工具 2578 判据。诚实:纯 Python 状态机复刻+源码锚核对,非真跑 sherpa/真麦克风;阈值数字来自别人硬件须我方现场标定;KWS 未上板/未测误唤醒功耗;wake-greet 播报期自唤醒需AEC/播放期门控(A6)前置;零板写零刷机零 intent,ship_verdict=NOT_SHIPPABLE。报告 docs/active/microduck-KWS声学判决门判据-2026-12-12.md。

### 追加（2026-12-12）2.aw A3+A4 落地：看门狗语义审计 + ramoops 可行性（纯离线零板写）
用户"继续"。落地 360° 审计 A3/A4。**源码核实先于结论**(铁律:不伪造告警):我方**无系统级硬件 watchdog/systemd WatchdogSec//dev/watchdog**(12 个 .service 全无 WatchdogSec=、全树 grep 无 sd_notify/WDIOC)→ `NOT_APPLICABLE`(逐条核对事实,非"缺失告警");源码三处 watchdog 全是别的形态——`robotd/src/trunk_imu_i2c.rs:181 watchdog()` = IMU 数据流**停滞检测器**(以 now-last_sample>stall 判业务前进、失败锁存 Step::Failed、测试锚 a_bno08x_answering_garbage...2s 重开证明 garbage 芯片被重开),`bno08x.rs` = 芯片复位原因字段(读到 reset_cause 3=watchdog 并记录到 health 但未做读-记-清闭环),`service_data.py`/`provision-board.sh` = 注释概念引用。新判据 md_watchdog_ramoops_judge.py:复刻喂狗语义四维度(心跳=序号/时间戳非布尔、故障锁存断言即停喂不被覆盖、喂狗权仅监督者基于已提交进度、窗口 W>=T>=0x40 按频率算)+真值表+负对照(停滞不得喂/故障锁存/窗口过早拒绝/监督者不得顺手清/整板断电 NOT_FEASIBLE/无 kernel 配置 NOT_FEASIBLE);A4 ramoops 五关(冷复位保留/地址不冲突/先归档再 unlink/CONFIG_PSTORE+RAM/看门狗场景 ECC),kernel.org ramoops.html 经 curl 拉取落证据算 sha。真判 39/39 WATCHDOG_RAMOOPS_AUDIT_OK、自检 13/13;**自检抓出真 bug**:fault_latch_clear_once 里监督器顺手清曾反解锁(正是要防的锁存失效)→修正为仅受控清除(seq归零且非顺手)才解锁。踩坑:judge()/_build() 冗余占字段先精简再跑。一手来源(均查证 2026-12-12):21ic a/1014504、EET-China WdgM a520953、freedesktop systemd.service/sd_watchdog_enabled、Midnight 心跳演练 zyweb.vip、kernel.org ramoops.html、ramoops.yaml、oeforum t/1094。门禁 §4.113(+52)/§4.61 硬编码 69→70/台账 70 工具 2630 判据。诚实:系统级 watchdog Absent=NOT_APPLICABLE 非缺失告警;ramoops NOT_FLASHED(未写板/未改 DTS/bootloader/内核配置);reset_type 从未现场测过=UNVERIFIED 不翻绿(整板断电或 PMIC 切 DRAM 电则 RAM 后端无效须改 pstore/blk);清标志路径/窗口参数需现场核实;零板写零刷机零 intent,ship_verdict=NOT_SHIPPABLE。报告 docs/active/microduck-看门狗语义与ramoops可行性-2026-12-12.md。

### 追加（2026-12-12）2.ax A2+A5+A6 落地：KWS验收协议 + 指令防火墙覆盖 + AEC自唤醒（纯离线零板写）
用户"都做"+插话"有问题记得查资料"。落地 360° 审计剩余三项。**查资料纠偏/确认**:①审计报告写的 JB/T 14938-2025 我怀疑有误→两轮 WebSearch 官方平台(std.samr.gov.cn/hbba.sacinfo.org.cn/ndls.org.cn)确认标准真实存在(发布2025-05-09/实施2025-11-01/现行/备案100626-2025),但具体限值(静音≤1/中噪≤3/响应≤500ms)来自 antpedia 解读正文需购买→判据标"解读非正文"不假一手法。②A5 全树 grep 确认 SAME 已覆盖(clamp_command deployment.rs:133/no action replay 三channel/trip计数),ENHANCEMENT 未覆盖(令牌桶/突变Δu_max/LOCKDOWN),rate-limit 命中皆网络层1200req/60s或日志非关节层。③A6 板上证据(audio-config-probe-20261212.json)确认 voice/greet 默认开+mic常读("The mic is read whenever [audio] is on")+plughw:aic3104 播放拾音同codec+无AEC/无播放期门控痕迹→KWS未上板故非现网故障。三判据:md_kws_acceptance_judge.py(四指标联合+误唤醒次24h口径+三场景含自播回声+cooldown≥TTS尾音+统计充分性+标准号官方核实+限值标解读+二次确认,真判15/15自检6/6)、md_cmd_firewall_judge.py(令牌桶refill/突变|u_k-u_k-1|>Δu_max/LOCKDOWN失败即安全+开机锁定+显式解锁,真判22/22自检8/8)、md_aec_selfwake_judge.py(三层防护AEC参考通道/播放期抬阈值+近端存在性/半双工门控+trigger_level多帧投票+cooldown≥TTS尾音,真判16/16自检7/7)。负对照全红真验证:篡改限值来源标注/缺指标/百分比口径、篡改clamp锚/令牌枯竭/突变超限/故障锁定、篡改音频锚/无防护=RISK不假SAFE/冷却短于尾音。踩坑:A2 %格式化bug(99.9%被当格式符)已修;A6 JSON raw bytes转义反斜杠致锚不命中→改解析JSON取字符串值。一手来源(均2026-12-12):std.samr.gov.cn官方/JB/T14938-2025、TTAF043-2019、GB/T36464.2、Interspeech2018 HeySiri DET、21ic a/1017861、RoboShield v2 Discourse、RobotLens rate limiter、MAVLink replay-freshness、Synapticon SLS/SMS、GB11291.2手动重置、Amazon iAEC论文、US12033631B1、京东JoyInside、openWakeWord调优、腾讯五层过滤、HCI barge-in、HomeAssistant cooldown。门禁 §4.114(+21)/§4.115(+30)/§4.116(+23)/§4.61 硬编码70→73/台账73工具2704判据。诚实:家电口径桌面机器人参考非强制须重标;KWS未上板非真测声学;指令三缺失是实际未覆盖非判据失败上板须拍板;A6属前瞻设计约束非现网故障真AEC涉音频路由B-5须拍板;零板写零刷机零 intent,ship_verdict=NOT_SHIPPABLE。报告 docs/active/microduck-A2A5A6验收防火墙AEC-2026-12-12.md。

