# MicroDuck 唤醒问候（wake-greet）固件落地报告（2026-12-12）

_用户："继续下一步" → 明确授权"刷机固件改动" → 选"两级完整链" → 中途改"只刷能真验的部分" → 令"没验证的部分查资料把他验证了"（KWS 编译可行性已验证）→ 本次确认"刷最小可真验增量"。_

## 1 边界与决策

真机站立仍无法进行。全程：**零 intent 由 agent 发出、零上力、零物理门、零寄存器写、零站立**。唯一不可逆动作是真刷机，在用户明确授权 + 完整回滚点 + verify + 负对照全部就位后执行。

落地的是一个**纯软件增量**：客户端控制活动 → 静默 60 s 后再次活动 → 带 120 s 冷却播一次 `SoundTag::Greet`。触发完全被动观测已有控制流（不新发 intent），复用 F02 已验证的同一声音队列，不碰 torque/policy/运动。

## 2 关键纠错：F02 实际源码树

上一轮一度误看 `control48-source-20261202` 树（main.rs `736235d7…`）。本轮定位到 **F02 真正刷机用的树**：

- `.upstream/control48-full/Microduck-kissqy-0791fcd4…/microduck-hd1910/firmware/`（main.rs `b00ca812…`）
- 单 workspace 同时含 `robotd` + `pet-detect`，`cargo board` = zigbuild `--release --target aarch64-unknown-linux-gnu.2.31`（真 zig `/root/.local/opt/zig-0.17.1/zig`）。
- 板上现状只读核实：`/etc/robot/robotd.toml` 的 `[audio]` 全注释（默认 `enabled=true` / `greet=true`），greet 音库 `/var/lib/robot/sounds/greet/*.wav`（10 变体）真实存在 → `voice` 在板上创建、Greet 有真实声源，非死代码。
- `pet_detect` 未启用 → 故不接 `SoundEvent::Voice`（无生产者会成死代码）。触发改用板上真实存在的客户端 intent 活动流。

## 3 实现（F02 范式：纯函数 step + 主循环 update + 声音队列，不碰运动）

改动 2 个源文件：

- `robotd/src/intents.rs`（`ecf2313d…`）：新增 `last_control_us: AtomicU64` 活动戳 + `note_control_activity()` / `last_control_us()` / pub `now_us()`；在 `apply_intent`（控制类 intent 唯一漏斗）入口被动打戳。
- `robotd/src/main.rs`（`b00ca812…` → `6b6b2aa8…`）：
  - 常量 `WAKE_GREET_IDLE_US = 60 s`、`WAKE_GREET_COOLDOWN_US = 120 s`（派生/设计值，非耳调）。
  - `enum WakeGreetAction { None, Greet }`；`RobotState` 加 `wake_greet_active` / `wake_greet_last_seen_us` / `wake_greet_last_greet_us`。
  - 纯函数 `wake_greet_step(now, last_activity, seen, active, last_greet, idle, cooldown) -> (active, seen, greet, action)`：无活动 no-op；静默释放 latch；新活动且静默够长 + 冷却过 → Greet 一次并 latch；期间新活动被消费不重复触发。
  - `update_wake_greet()` 用 `intents.now_us()` 单一时钟（活动戳同源，避免 epoch 漂移），入 `SoundTag::Greet` 队列。
  - 主循环在 `update_imu_frozen_warning` 旁调用（每 1 s 窗口，响应足够）。
  - 6 个 Rust 单测（无活动/返回触发/burst 不重复/过早返回/静默释放/冷却抑制）。

备份：`main.rs.bak-pre-wakegreet-20261212`、`intents.rs.bak-pre-wakegreet-20261212`。

## 4 编译与零回归

- Rust 单测（WSL host）：wake-greet 6/6；全量 robotd **304 pass / 21 fail / 2 ignored**——21 failed 与 F02 时 baseline 完全一致（均为 feetech_recovery/control/roller/raw_stream 等无关项），零回归。
- aarch64 产物：`cargo board --bin robotd` rc=0，ELF aarch64（class 2 / machine 183），sha **`dc4594bf…`**，7161152 字节。
- 二进制三套标记全在：`wake greet: client returned after idle` + `imu frozen warning…` + `low battery warning…`（已刷的 F02/低电零回归）。
- 产物副本：`.workbuddy/evidence/wakegreet-firmware-20261212/robotd-wakegreet-aarch64`。

## 5 刷机三阶段（复用 F02 已验证流程，新脚本 md_wg_*）

| 阶段 | 证据 | 结果 |
|---|---|---|
| backup 全量备份 | `wg-flash-backup-20261212.json` | 回滚点 = 现役 F02 版 `2bf432be…`；三目录（fanhao/feetech-ft5-r5/etc-feetech-ft5）全 BACKED_UP + sha 校验 |
| verify 预检 | `wg-flash-verify-20261212.json` | `PRECHECK_OK`：备份完整 + 新 sha 匹配 + ELF aarch64 + 三套标记全在 |
| verify 负对照 | `wg-flash-verify-neg-20261212.json` | 篡改 sha → `PRECHECK_FAIL` / rc=4（拒刷） |
| flash 真刷 | `wg-flash-20261212.json` | **`FLASH_OK`**：回读 sha=`dc4594bf…`==expected、stop/install/start 全 rc=0、RPC healthy 50.6 Hz / 7.68 V / bus errors=0 / NRestarts=0 |
| 独立只读复核 | `wg-postflash-check-20261212.json` | `WAKEGREET_POSTFLASH_OK`：三套标记 + sha + health + 无误报 |

踩坑已修：verify 首跑 `KeyError: wg_markers`（apply 脚本 result key 写成 `wakegreet_markers`，检查处笔误）——verify 阶段捕获、未写板，修正后 PRECHECK_OK；新 apply 脚本曾误引用未定义 `new_sha_check()`，改回 `args.new_sha`。

## 6 源码 sha 同步（历史坑：改共用源码必须同步判据 expect_sha）

main.rs `b00ca812… → 6b6b2aa8…` 使 4 个源码锚定判据假红：`md_low_battery_warn_judge.py`、`md_feature_candidate_audit.py`、`md_startup_envelope_judge.py`、`md_thermal_guard_judge.py`。已逐一同步 expect_sha（低电/F02/包络/热保护锚点片段均未动，仅追加 wake-greet）；**历史证据不回写**。全量门禁恢复 rc=0。

## 7 固化

- 新判据 `md_wake_greet_judge.py`：selftest 8/8（负对照：burst 不误触发/无活动不误响/冷却抑制/错 sha 必红），真判 **WAKE_GREET_OK 37/37**，证据 `wake-greet-judge-20261212.json`；核对源码锚 + 纯函数行为 + 编译产物 + 刷前/刷中/刷后证据链。
- 门禁新增 **§4.111**（selftest 8 + 证据核对 10 = 18 判据），§4.61 硬编码 67→68；台账 **68 工具 / 2522 判据**（口径：门禁增量 = 台账增量 = 18）；一致性 `tools=68 criteria=2522 gate_anchor=68 findings=[]`；**全量门禁 rc=0 / ALL_SELFTESTS_PASS（2522 工具判据 + 回填清单 12 文件）**。
- 回滚路径：板上 `/home/radxa/microduck-wakegreet-backup-20261212/manifest.json`，回滚点 F02 版 `2bf432be…`。

## 8 诚实边界（不得翻绿的部分）

- **真实"离席 60 s 回来听到 greet"仍 UNVERIFIED**：本轮证明的是①代码在板、②sha 一致、③纯函数逻辑自洽单测、④idle 时无误报。真实听感需现场人耳（放 60 s 再用客户端操控）。
- KWS 语音唤醒未上板、未跑；"听懂/误唤醒率/功耗"仍需模型部署 + 现场人声验证。深待机 suspend 时 SoC 停摆，语音唤醒只在浅待机成立。
- 真机站立、HOME/0x0B 零位重校、低压听感触发、走路非 limp 录帧：全部未进行。
- `ship_verdict = NOT_SHIPPABLE` 不变。
