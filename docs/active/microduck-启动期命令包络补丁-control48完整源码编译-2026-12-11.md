# 启动期命令包络补丁：control.48 完整源码编译落地（2026-12-11）

> 承接 `microduck-OpenOstr与RDK-X5开源对照-接管无跳变与动作状态绑定-2026-12-11.md` 定位的真缺口
> `ARM_TAKEOVER_UNMITIGATED_JUMP`。本轮把"启动期命令包络"从思想变成**可编译的 control.48 补丁 + 单测 + 判据**。
> **补丁已落源码、交叉编译通过，但未刷板、未上力、未物理验收**；`ship_verdict=NOT_SHIPPABLE` 不变。

## 1. 用户拍板与执行边界

用户拍板："拉全量源码实改 + 先做软件侧"。据此：
- ✅ 做了：拉取 control.48 完整源码、打通交叉编译、实现补丁、Rust 单测、交叉编译、判据工具、门禁台账文档。
- ❌ 未做（物理前提不具备，人在场才能做）：刷机、上力、悬空/落地真机验证、0x0B 重校零位。

## 2. 源码来源纠正（关键）

此前判据锚的 `.upstream/control48-source-20261202/` 是**裁剪树**（11 个 gate 文件 + tree.json，
缺 20+ 个源文件），**不可编译**。此前文档写"control.48 源码不可得"是漏查——按
`docs/active/microduck-control48真源码核对-阈值同源与verify-imu分支-2026-12-02.md`：
- 仓库真名 `kissqy/Microduck-kissqy`（main 分支，公开），commit
  `0791fcd44f71c705dc8bb0fbcde405593b52d19b`（作者 fanhao375，2026-10-23）即 control.48。
- 本轮 codeload 按该 commit 整仓拉取 197MB → `.upstream/control48-full/`，完整可编译。
- **同源证明**：未改前的 `main.rs`(sha `736235d7…`)/`feetech.rs`(sha `d12f8cbb…`) 与裁剪树判据锚**逐字节一致**。

## 3. 根因与收益：查资料订正，不假绿

一手资料：
- 飞特官方 FT Servo wiki（HD-1910-C001）：Mode 0 = 0–360° 绝对位置、中位 2048、0.088°/pulse；
  多圈模式圈数掉电不保存。
- Microduck FD / 复刻踩坑清单：该固件只支持 **0x0B** 位置校准（不支持"写128"）；**关扭矩后读数被重力压低约 7°**，
  零位会校歪——这是样机零位偏移的一大来源。
- OpenOstrich `biped_safety.h:91` 一手注释："Only the onboard startup ramp uses the expanded drive bounds.
  Host ARM uses normal bounds." ⇒ 扩张包络只属启动 ramp，不泛化到常规 ARM。

**根因订正**：首帧 80.47° 跳变来自未校准零位使 neck 反馈 150.47°（稳态上限 70°），
`target_raw` 每 tick 硬钳到 70°。物理跳变推导：反馈角 = 物理角 + 零位偏移 δ，目标角用同一 δ 换算，
故钳位造成的物理跳变 = (70−δ)−(150−δ) = **80°，与 δ 无关** ⇒ 是真物理动作，
扩张包络能缩小它（不是纯心理安慰）。**但包络不修零位偏移**：0x0B 重校仍 BLOCKED（需人摆 fold 姿），
ramp 终点 HOME 在错零位下仍需真机悬空验证。补丁是**缓解，不是根治**。

## 4. 补丁内容（control.48 完整树，四文件）

| 文件 | 改动 | sha256 |
|---|---|---|
| `duck-control/src/io.rs` | `JointTargets` 加 `startup_envelope:bool` + `with_envelope()`，`new()` 默认 false | `e38a62a0…` |
| `duck-control/src/safety.rs` | `apply_envelope()/apply_inner()`，仅正常写路径带标志；**全局 `ACTUATOR_MIN/MAX=±π` 未放宽** | `667157ac…` |
| `duck-control/src/feetech.rs` | `target_raw_envelope()`：半行程扩张 `(max−min)/2`，但 raw 仍 clamp 到 `[0,4095]` 单圈、编码器可行域取交；+2 单测 | `a6a72aa8…` |
| `robotd/src/main.rs` | 仅 `policy_label=="homing"` 置 `startup_envelope=true`；walk/held/limp 保持稳态钳；`HOME_RAMP=2s` 未改 | `2abc9861…` |

**安全边界**：扩张只发生在 feetech 每关节机械限位层；safety 层绝对半圈钳、单圈编码器 0..4095、
NaN/未校准/无限位拒绝——全部保留。一次只解决 bring-up 首帧，不碰跌倒恢复。

## 5. 编译与单测证据（`build-evidence.json`）

- baseline（未改树）`cargo zigbuild --release aarch64-unknown-linux-gnu.2.31 -p robotd` **rc=0**。
- 补丁树 `cargo test -p duck-control startup_envelope`：**2 passed / 0 failed**。
  - `startup_envelope_widens_window_but_respects_single_turn`：半行程扩张、单圈硬约束、NaN/未校准拒绝。
  - `startup_envelope_shrinks_uncalibrated_zero_first_frame_jump`：复现 80.47° 缺陷，证明包络缩小首帧跳变。
- 补丁树交叉编译 **rc=0**：ELF aarch64 / glibc 2.30（≤ 2.31 floor）/ 7,139,024 bytes /
  sha256 `82dca5509a3b736817eb24f75d647ff578306747e413e049f8d3cba328b62117`。
- 交叉链：Rust 1.99.1 / cargo-zigbuild 0.24.1 / Zig 0.17.1 / sysroot（WSL2 `MicroDuckUbuntu`，均既有，未新装系统包）。
- 关键踩坑：`E:/WorkBuddy` 是 Junction，WSL 必须用真实路径 `/mnt/e/WorkBuddyData/WorkBuddy/...`；
  Git Bash 传 `/tmp/x.sh` 给 wsl 需 `MSYS2_ARG_CONV_EXCL='*'`，否则被转成 Windows 路径。

## 6. 判据与门禁

- 新工具 `md_startup_envelope_judge.py`：分层 PATCHED/MATH/NOT_PORTABLE/EVIDENCE/BOUNDARY/UNVERIFIED，
  真判 `ENVELOPE_PATCHED_NOT_FLASHED` 13 项（9 PASS / 0 FAIL / 2 WARN / 2 UNVERIFIED），源码锚 **7/7**。
  自检 **11/11**：抹补丁锚/抹同源锚/抹单圈硬约束/声称已刷机/编造 test 通过，五类负对照全红。
- 门禁新增 §4.78；台账 33→**34 工具**，判据 2083→**2095**；统一门禁应 `ALL_SELFTESTS_PASS rc=0`。

## 7. 未闭环 / 下一步（需人在场）

1. **刷机**：先全片备份板上原版 control.48 robotd，再写补丁二进制；本轮未做。
2. **重跑首帧审计**：刷机后录 homing 首帧，确认跳变从 80.47° 降到可接受。
3. **真机悬空/落地验证**：人扶机器人、悬空看 ramp 平顺性、落地看站立稳定——远程无法替代。
4. **根治**：0x0B 重校零位（人摆 fold 姿 + 拍板），包络只是校准前的缓解。
5. 证据时间戳噪声：提交前还原门禁改写的既有 evidence 文件。

全程零写板、零 intent、零 torque；`ship_verdict=NOT_SHIPPABLE` 不变。
