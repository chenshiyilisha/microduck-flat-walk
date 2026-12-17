# A6 autonomous 开关硬门 — B/C 双路线离线实现与产物（2026-12-17）

> 结论先行：用户"2 授权"（拍板清单第 2 项 A6/autonomous）+ "都做"。一手复查**订正**了 19:24 的机制描述，B/C 两条路都做到**离线产物级 + 编译/单测验证 + 回滚路径齐**，但**都未刷板/未部署**：板上 autod 服务实测全 ABSENT、物理门全 BLOCKED，B 今日收益为零且是核心固件+重启 robotd。刷板/部署/开开关/站立均为现场独立拍板。`ship_verdict=NOT_SHIPPABLE` 不变。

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
