# 深挖（又一轮）：回滚路径同型"擅自上扭矩" bug + 限速恢复缺失 + gate 80ms/排除嘴源码级闭合（2026-12-02）

_本轮未连板、未写任何寄存器、未提交。只改本地工具脚本 `md_rezero_0x0b.py` 与其执行单/自检。_

> 后续追加（14:15）：又挖出限速恢复整段缺失 + 41/46 寄存器语义反了 + 速度值被 offset 量程裁到 2047，详见 §4.5。

## 1. 为什么要再挖一轮

前几轮把 apply 路径的两个真 bug（target 残留、snapshot 不读 reg40）修掉并加了真跑负对照，
但**只覆盖了 apply 路径**。回滚是与之平行、且风险更高的写寄存器路径
（发生在校准失败、姿态可能没摆好、人已松开机器人的时刻），此前只有静态守卫，没有真跑负对照。
按铁律"涉及状态/控制流的工具必须真跑路径，dry-run 正确≠apply 正确"，回滚必须同样对待。

## 2. 新发现的真 bug：`do_rollback()` 无条件上扭矩 + goal 未对准

一手依据（fanhao `tools/servo-web/README.md` 0.9.0/0.15.0 版本记录，项目内基线）：
- 第⑤条：开扭矩前必须先把目标对准当前读数，否则展开腿后开扭矩会甩回折叠；
- apply 路径已按此实现（finally 写 `goal=当前读数`），但 rollback 路径漏了。

代码事实（`md_rezero_0x0b.py` 修复前）：
- `snapshot()` 第 167 行**已记录**每颗 reg40 扭矩状态 `torque`；
- `do_rollback()` 却完全不读它，末尾无条件 `write_u8(REG_TORQUE, 1)`；
- 恢复 offset 后直接上力，中间没有写 goal=当前读数。

后果：现场若为了安全先卸力（torque=0）再校准、失败后调回滚，回滚会把这些舵机重新上电，
且 goal 还停在旧值——与之前 apply 路径修掉的 bug 同型，但发生时机更危险。

## 3. 修复内容

`do_rollback()` 现在：
1. 读备份 `before[sid].torque`；
2. `torque is None` → `status=FAIL`，**拒绝上力**（不假设状态）；
3. `torque == 0` → 保持关，不上力；
4. `torque != 0` → 恢复上力，但**先** `query(REG_POS)` 并写 `REG_GOAL=当前读数`（符号-幅值编码）；
5. 回报新增 `torque_restored` / `goal_aligned_before_torque` 字段供日志核对。

## 4. 负对照实证（改坏必红）

新增 4 条**真跑 `do_rollback()`** 的断言（FakeTty，零真实串口）：
- `rollback_no_unwanted_torque_on`：备份 torque=0 → 15 颗都不得写 torque=1；
- `rollback_goal_aligned`：上力前必须写过 goal=当前读数；
- `rollback_restores_torque_on`：备份 torque=1 → 必须恢复上力；
- `rollback_unknown_torque_refuses`：备份 torque=None → 全 FAIL 且不上力。

回滚修复后 `--selfcheck` **34/34 ALL_PASS**；
故意把回滚里的 `if was_on: write torque=1` 改成无条件上力后，
`rollback_no_unwanted_torque_on` 立刻 **FAIL**、`SELFCHECK FAILED (33/34)`、rc=2，
随后已还原文件并复跑 34/34 全绿。这是"改坏必红"的实证，不是只见过绿色。

## 4.5 限速恢复缺失 + 41/46 语义反了 + 速度值被裁（14:15 追加）

第三条同型缺口来自一个很具体的线索：apply 的 plan 文本写「restore speed」，
但代码里从头到尾只有 `write_u8(...,10)` / `write_u16(...,200)` 的**限速**，没有恢复。查一手：

- `tools/servo-web/server.py:699`：`finally` 里 `release_speed([i])` —— 官方明确恢复限速；
- `server.py:263-264`：`release_speed()` 写 `41=0`（最大加速度）、`46=enc_sm(3000)`（满速），
  并特意注明**只写这两个、不碰 goal(42)**（旧版 41..47 连写会把已对准的 goal 覆盖回旧值）；
- `tools/FeeTech_HD1910M_Servo/src/registers.rs:149,152`：**41=acc（u8）、46=speed（u16，±32767）**；
- `registers.rs:36-44`：`Area::SramControl` = 掉电丢失。

我们脚本里的常量 `REG_SPEED, REG_ACCEL = 41, 46` **语义完全反了**。原限速代码
`write_u8(41,10)` + `write_u16(46,200)` 碰巧下发对了值，所以一直没暴露；
但一旦按错误命名去补恢复，就会写成 `46(速度)=0`（停转）——比不恢复更危险。
再修完命名后又发现 `encode_mag()` 把满速 3000 裁成 2047（它是给 reg31 offset 的 ±2047 量程用的，
一手 server 的 `enc_sm(3000)` 不限这个幅）。

三处已修：
1. 正名 `REG_ACC=41 / REG_SPEED=46`，全部引用点同步（含 plan 文本）；
2. `finally` 补 `write_u8(41,0)` + `write_u16(46, encode_mag_full(3000))`，不碰 goal(42)；
3. 新增 `encode_mag_full()`（±32767）专供速度恢复，`encode_mag()` 保留 ±2047 给 offset。

自检 34/34 → **37/37**，新增 3 条（`apply_speed_released` / `apply_speed_reported` /
`speed_encode_not_clamped`）。改坏实证：把 `encode_mag_full` 改回 `encode_mag` 后，
真跑的 `apply_speed_released` 变红、rc=2；但静态断言 `speed_encode_not_clamped` 仍是绿的
——又一次证明"静态守卫不够，必须真跑写路径"。已还原并复跑 37/37 全绿。

## 5. 顺带闭合的两条 UNVERIFIED（源码级，不是运行时）

记忆里长期挂着 "R17 gate 80ms/排除嘴仍编译常量级 UNVERIFIED"。本轮在一手 control.48 源码
（`.upstream/control48-source-20261202/microduck-hd1910/firmware/`）中逐条核到：

| 项 | 证据 | 状态 |
|---|---|---|
| 排除嘴 | `duck-control/src/model.rs:25` `MOUTH_INDEX: usize = 9`；`robotd/src/home_start.rs:120` `.filter(\|(i,_)\| *i != MOUTH_INDEX)`；`duck-control/src/deployment.rs:342,353` 同口径 | 源码级闭合 |
| 80ms 新鲜度 | `robotd/src/home_start.rs:12` `MAX_AGE: Duration = Duration::from_millis(80)` | 源码级闭合 |
| 3 帧稳定 | `home_start.rs:48-49`（前版文档已引 control.43；control.48 同名文件可读） | 源码级闭合 |

**边界不变**：这是**源码语义**闭合，板上 fanhao control.48 二进制是否与该源码 tree 逐字一致、
运行时是否真按此执行，仍是 `UNVERIFIED`，需上板用 `md_gate_forensics.py` / `md_confirm_gate_thresholds.py` 取证。
源码层借鉴仍为 0，本轮没有把任何 upstream 源码复制进交付产物。

## 6. 未闭合 / 边界

- 板仍离线，五项判据、板载零位指纹、运行时 obs 一致、推送身份切换全 `UNVERIFIED`；
- 未写寄存器、未重烧、未 `git add`；`ship_verdict=NOT_SHIPPABLE` 不变；
- 本轮修改仅限本地工具脚本与 docs，无硬件动作。
