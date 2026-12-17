# A6 autonomous 开关硬门 — B/C 双路线实现与板上执行（2026-12-17）

> 结论先行：用户"2 授权"（拍板清单第 2 项 A6/autonomous）+ "都做"。一手复查**订正**了 19:24 的机制描述。B/C 先做到离线产物级 + 编译/单测验证 + 回滚路径齐；同日用户再次"都做"后，**B 补丁已刷上板并板上验证**（robotd sha `9435cb3a…`，autonomous 三处只读探针全过、零物理动作），**C 产物已持久化到板** `/opt/robot/autod/`（sha `5cdbaf25…`，前台 idle 短跑验证通过，未 enable/未启动）。开 autonomous 开关/站立/走路实测/零位重校仍是现场独立拍板。`ship_verdict=NOT_SHIPPABLE` 不变。详见第 7 节。

## 1. 机制订正（一手，非推演）

19:24 证据 `a6-fivefields-degradation-assessment.json` 把 autod 的 autonomous 开关来源记为 state 帧 / `robot.autonomous` 方法 / `/etc/robot` 键三处全 ABSENT——**其中 `robot.autonomous` 是写开关的方法，不是 autod 读开关的来源，查错了对象**。

一手消费链（autod 编译树 `autod-build-20261216/ws-main/autod/src/main.rs`）：
- **启动门**：`wait_until_on()`（~264 行）走 `proto::Call::RobotMode`，取 `ModeResult.autonomous`；false 则每秒重问、永不 subscribe。
- **运行门**：tick loop（`was_on` 状态机 ~856-902 行 + 709 行）读 `state.autonomous`（subscribe 流帧 `Latest.autonomous`）。

板上只读实测（SSH askpass、零 intent/寄存器/torque）：
- `robot.mode` **PRESENT**，返回 `{"mode":"walk"}`、**无 autonomous 字段**；假方法负对照 -32601 有效。证据 `robot-mode-switch-source-probe-20261217.json`。
- 板上同源固件树（control48-full/Microduck-kissqy，`robotd/src/main.rs:6079`）的 `ModeResult` 只有 mode+roller_action；`duck-ipc-proto/src/lib.rs:2400` 同。即 v40 前代差 —— `robot.mode` 回包缺 autonomous，autod 读 false 永不启动。
- 订正证据 `autonomous-switch-source-correction-20261217.json`（append/supersede，不覆盖 19:24 原件）。

**结论方向不变**（硬门仍成立），但机制与 B/C 范围都变了：B 不是"只补 robot.autonomous 方法"，而是把老固件升到 v60 autonomous 语义。

## 2. 四项前提（B 路线刷板前铁律，全齐）

| 前提 | 一手证据 |
|---|---|
| 同源性 | 本地 `audio-share-firmware-20261213/robotd-audio-share-aarch64` sha `db940b6a…` **逐字节 =** 板上 `/opt/robot/fanhao/robotd`（systemd ExecStart 实指此路径）；其 source-snapshot `robotd-main.rs` sha `8bf5662d…` = control48-full/Microduck-kissqy 树 main.rs ⇒ 唯一正确基线 |
| 消费链 | autod 启动门+运行门两处读开关（§1） |
| 门控现状 | 板在线 ping 通；health rc0 / 49.99Hz / 8.08V；torque off / homed=false 卸力态 |
| 回滚路径 | 基线产物 `db940b6a…`（本地留存）；板上 `/home/radxa/microduck-{f02,lowbat,wakegreet}-backup-20261212/` 等多份 tar.gz |

## 3. C 路线 — 改 autod 开关源（推荐，不动板）

- 工作树 `.workbuddy/evidence/autod-switchsource-20261217/ws-main`（从 `autod-build-20261216/ws-main` 复制全部 workspace 成员；原树与基线产物 `56214615…` 不动）。
- 改动（`autod/src/main.rs` 4 处）：① `Args` 加 `--autonomous-source`（enum `Board` 默认 / `LocalForce` opt-in）；② `AutonomousSource::effective(board)` 纯函数（Board 透传 / LocalForce 恒 true）；③ `wait_until_on(...,source)` LocalForce 跳过板检查直接返回 on + `AUTONOMY FORCED LOCAL` 醒目 WARN；④ `subscribe(...,source)` 把 source 传入闭包，`Latest.autonomous = source.effective(state.autonomous)` 一处统一生效于 tick loop 全链路。
- 安全设计：默认 Board 与历史产物**逐字节语义一致**；LocalForce 必须显式 CLI opt-in，绝不静默绕过；非法值拒绝。
- 验证：x86 `cargo test -p autod` **45/45**（原 43 + 新增 `autonomous_source_effective` / `autonomous_source_cli_parse` 含负对照）；aarch64 zigbuild Finished 29.83s。产物 sha `5cdbaf253f9d117b70fd0ca7756b876f154b3672b699620d1a88283bb2bf78aa`，3734872 B，ELF64/AArch64(machine=183)，含 `--autonomous-source`/`local-force` 字符串。回滚 = 换回 `56214615…`。
- 边界：板上 autod 服务/二进制实测全 ABSENT（`systemctl list-units`/文件系统），autod 从未部署；现场生效须先部署 autod 守护进程 + 全部物理门。

## 4. B 路线 — 给 robotd 补 v60 autonomous 语义（刷板，风险最高）

- 工作树 `.workbuddy/evidence/b-v60-patch-20261217/firmware`（control48-full/Microduck-kissqy 源码树 tar 排除 target 的隔离副本 93M，原树不动）。
- 范围收敛：只补 **autonomous 主开关三处**；不加 soccer/hearing/laser/source（老固件无数据源，autod 已 `#[serde(default)]` 降级）。
- `duck-ipc-proto/src/lib.rs`：`method::ROBOT_AUTONOMOUS` 常量、`Call::RobotAutonomous(AutonomyParams)` 变体、method/from_method/params/权限分组四处 match、`ModeResult.autonomous` + `RobotState.autonomous` 字段、`AutonomyParams{active}` 结构。
- `robotd/src/main.rs`：内部 `RobotState` 加 `autonomous: AtomicBool`（初始化 false）；`robot.mode` dispatch 填 autonomous；state 帧填 autonomous；`RobotAutonomous` dispatch = store(active) + 关断时 `intents.stop()` 清 twist，**不碰 torque/policy/HOME**。
- 验证：`cargo check -p duck-ipc-proto -p robotd` Finished 25.59s（match 穷尽/字段全过）；aarch64 zigbuild Finished 50.27s。产物 sha `9435cb3a3cfefbcf81fa6ffbe2acbb42ebf2b52feba57cb6c6cb4bdf93a0f2d7`，7090864 B，ELF64/AArch64，含 `robot.autonomous`/`AutonomyParams` 字符串。回滚 = 基线 `db940b6a…`。
- 刷板命令（现场授权后照做）：scp 覆盖 `/opt/robot/fanhao/robotd` → `systemctl restart robotd` → 回读 sha `9435cb3a…` + health rc0 + `robot.mode` 见 `autonomous:false` + `robot.autonomous` 非法参探针 `-32602`（PRESENT）+ state 帧见 autonomous；失败即 scp 回 `db940b6a…` 重启。

## 5. 为何此刻都不刷/不部署（一手依据）

1. 板上 autod 服务/二进制实测全 ABSENT ⇒ B 补丁的 autonomous 字段今天**无任何板上消费者**，无法闭环验证。
2. 物理门全 BLOCKED：torque off / homed false / pad none paired（走路阶段 C 无速度来源）/ 走路未测 / 零位未本机校 ⇒ 即使刷 B + 开开关，autod `switched_on` 触发站立是物理动作拍板项。
3. 刷 B 是核心固件替换 + 重启 robotd；编译过 ≠ 板上行为正确。C 已完整解决 autod 启动（LocalForce），刷 B 今日收益为零、风险最高。
4. 默认 `autonomous=false`，刷 B 不改变现有行为（robot.mode 多一个 false 字段、state 多一个 false 字段、新方法未调用），可安全留作现场拍板。

## 6. 边界与拍板点

- 全程只读 SSH 探测 + 本地源码编译；零 intent / 零寄存器写 / 零 torque / 零刷机 / 零改板上文件。
- 编译过 ≠ 板上行为正确 ≠ autod 自主决策可用 ≠ 已部署。
- 现场拍板点（按序）：① 是否部署 autod 守护进程（C 产物 + `--head-pitch-sign direct` + 可选 `--autonomous-source local-force`）② 是否刷 B 核心固件 ③ 是否下发 `robot.autonomous` 开开关（触发站立）④ 走路阶段 C 手柄配对 + 实测 ⑤ 零位本机重校。`ship_verdict=NOT_SHIPPABLE` 维持。
- 证据总账：`.workbuddy/evidence/deploy-prep-20261217/bc-route-verdict-20261217.json`。

## 7. 同日板上实际执行（2026-12-17 20:26–20:36，用户二次"都做"）

> 前 6 节记录的是"产物级、未刷板"。用户再次"都做"后，按刷机授权（2026-12-13 已解除、板在线直接做）推进到板上落地；物理门（站立/开关/走路/零位）仍未动。

**动手前前提（Phase0，全齐，证据 `phase0-preflight-20261217.json`）**：板在线 2/2；运行 robotd sha `db940b6a…` = 本地回滚基线逐字节吻合；服务 active、50Hz/errors0/7.5V；`robot.mode` 无 autonomous、`robot.autonomous` 方法 -32601；当前 limp=True/fallen=True/policy=held（卸力态、零活跃物理动作）；板上无 autod；scp 上传通道可用。板上另存基线新鲜备份 `/home/radxa/robotd-baseline-db940b6a-20261217-202849.bak`（sha 吻合）。注意：板上 audio-share 备份 tar 内 robotd 是刷机前旧版 `17c83802…`，**回滚到当前基线须用本地 `db940b6a…` 产物**，不能用那个 tar。

**B 已刷板 + 板上验证（Phase1，证据 `b-flash-board-verdict-20261217.json`）**：
- sudo install 原子替换 `/opt/robot/fanhao/robotd` → sha `9435cb3a…`，`systemctl restart robotd`，服务 20:31:46 重启、healthy=true/50Hz/errors0。
- 三处 autonomous 只读探针**全过**：① `robot.autonomous {active:false}` 返回 accepted（dispatch PRESENT；**注意：此为写 AtomicBool=false + stop twist，非纯只读，已如实记录**）② 置 true → `robot.mode` 出现 `"autonomous":true`、state 帧 `autonomous:true`，且 limp 仍 True/policy 仍 held（零物理动作）③ 立即复位 false → 字段消失、limp True/held（**无 autonomous=true 残留**）。
- 字段带 `skip_serializing_if="not"`（v60 "absent while off" 设计），false 时不显示字段；autod 侧 `#[serde(default)]` 缺字段即 false，行为等价，非 bug。
- 为什么 `robot.autonomous` 从 -32601 变 PRESENT：旧固件无此 dispatch，B 补丁补上。全程未经 safety/policy/物理动作消费者（autonomous 仅 2 读点：state 帧 + robot.mode；1 写点：dispatch store only）。

**C 已持久化 + idle 验证（Phase2，证据 `c-autod-board-deploy-20261217.json`）**：
- 产物 `/opt/robot/autod/autod` sha `5cdbaf25…` + `autod.service.template`（参考模板，**未 cp 到 /etc/systemd/system、未 enable、未 start**）+ `README.md`（安全边界）。
- 前台 idle 短跑（board 默认模式、6s timeout）rc=124 正常终止、非崩溃；日志：hello 被 v40 固件以 -32602 拒（api=0 降级警告、non-fatal）、停在 "the duck on its own is off — idle"、零 intent；板全程 limp/held/50Hz/errors0；无遗留 autod 进程；临时 state_dir/日志已清理。
- **关键版本代差（一手）**：autod `API_VERSION=78` vs 板 robotd `API_VERSION=40`；板 `HelloParams` 带 `#[serde(deny_unknown_fields)]` 且只有 api_version，autod 发的 `client` 字段必被 -32602 拒；autod `.ok()` 吞掉后 api=0，仅影响 head_alpha/takeover 可见性，不 fatal、不误动作。
- 板上**缺 tofd/mapd socket**（`/run/tofd/tof.sock`、`/run/mapd/map.sock` 均 ABSENT）：autod 避障/建图能力残缺，降级为纯里程计。启用常驻会制造"假就绪" ⇒ 按 Phase2 边界只持久化产物+文档化命令，启用与 autonomous-source 选择留现场拍板。
- 现场启用命令： `sudo cp /opt/robot/autod/autod.service.template /etc/systemd/system/autod.service && sudo systemctl daemon-reload && sudo systemctl enable --now autod`；默认 board 模式跟随 robot.mode.autonomous（当前 false → idle）。`local-force` 绕过板开关，**物理门未满足前禁用**。

**仍 BLOCKED（现场独立拍板）**：下发 robot.autonomous 开开关（触发站立，摔机风险）／手柄配对 + 走路实测／零位本机重校。本次全程零 intent 下发（除 B 探针的 autonomous=false/true→false 状态位写入，均无 torque/policy/HOME 变更）、零寄存器写、零 torque 变更、零 HOME/0x0B。`ship_verdict=NOT_SHIPPABLE` 维持。
