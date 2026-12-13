# MicroDuck F02 IMU 冻结发声固件落地执行报告（2026-12-12）

## 任务来源

用户："授权 F02 发声落地" + "其他能落地的也落地"。

承接《候选功能举一反三审计》（F02 为一手判据源最完整项）与《把能落地的落地》（F02 预备判据已就绪）。本轮在**明确刷机授权**下，把 F02 从预备判据真正实现进固件、编译、刷板并核验。

## 授权边界与"其他能落地"的筛选

F02 已获明确刷机授权。"其他能落地的也落地"按项目纪律以三条件硬筛（字段在板可读 + 一手阈值源 + 无误报/无打扰），逐项过一遍后**只有 F02 满足**，其余 7 项均不能一起落地，这是诚实结论，不硬凑：

| 候选 | 字段在板 | 一手阈值源 | 结论 |
|---|---|---|---|
| F01 舵机过温 | max_c 可读 | 仅飞特 70°C 自保护；我方 2S 早提醒阈值无一手源，需带载实测 | 不落地 |
| F03 控制环掉速 | 可读 | healthy 已含该判据，重复提示打扰 | 不落地 |
| F04 总线启动失败 | startup_failures 可读 | reg40 根因 UNVERIFIED，误报代价高 | 不落地 |
| F05 舵机过流 | health 未发布逐关节 currents_ma | 阈值需带载实测 | 不落地 |
| F06 SoC 过热 | cpu_temp_c 可读 | 上游 soc.rs 只记日志、无一手告警阈值常量 | 不落地 |
| F07/F08 声音/分级 | — | 声音语义需人耳确认、增加打扰 | 不落地 |
| **F02 IMU 冻结** | consecutive_stale_blocks 可读 | FROZEN_RUN=25（50Hz×0.5s）、500 读复报节奏 | **本次落地** |

## 实现（main.rs，sha `92f92356…` → `b00ca812…`）

在低电补丁版源码上追加，纯增量、不动任何既有逻辑：

- 常量 `IMU_FROZEN_WARN_RUN = 50/2 = 25`（派生自 50Hz 控制环 × 0.5s = 上游 FROZEN_RUN）、`IMU_FROZEN_WARN_COOLDOWN_READS = 500`（上游复报节奏）。
- `RobotState` 加 `imu_frozen_warning_active`（latch）+ `imu_frozen_last_warn_run`（时间戳）两个 Atomic。
- 纯函数 `imu_frozen_warn_step(stale_run, active, last) → (active, last, action)`：首次冻结发一次、未恢复不重复、恢复即清除、500 读冷却后可再发；与已登记的 F02 预备判据 SPEC 同构。
- `update_imu_frozen_warning()` 复用现成 `SoundTag::Alarm` 声音队列——**只入声音队列，不坐下、不断力、不动 torque/policy/motion**。
- 3 个 Rust 单测（阈值派生 / latch+hysteresis / 未冻结 no-op）全过。

### 回归验证（关键）

- 单独 F02 单测：3 passed / 0 failed。
- 全量单测 F02 版：**298 passed / 21 failed**；baseline（低电版 sha `92f92356…`）**295 passed / 21 failed**。失败数完全一致、F02 版多的正是 3 个新单测 ⇒ **21 个失败是 baseline 既有（环境/时序相关），F02 改动零回归**。
- 21 个失败项全是 `feetech_recovery_tests::*`/`raw_stream::tests::*`/`stability_tests::*` 等，与 IMU 冻结提示无关。

## 编译

WSL2 `MicroDuckUbuntu`，`cargo board --bin robotd`（zigbuild + `.2.31` glibc pin）：

- 编译环境坑：`/root/.local/bin/zig` 是转发到 Windows 的坏 wrapper（`zig version` 返回 usage 而非 semver）；真 zig 是 `/root/.local/opt/zig-0.17.1/zig`（0.17.1），显式置前 PATH 后编译成功。
- 产物 aarch64 ELF（class 2 / machine 183）：**sha `2bf432be…`**，7159024 字节；二进制内 F02 与低电两套标记都在。
- 副本落 `.workbuddy/evidence/f02-firmware-20261212/robotd-f02-aarch64`。

## 刷机（三阶段，每阶段落证据）

| 阶段 | 证据 | 结果 |
|---|---|---|
| backup 全量备份 | `f02-backup-20261212.json` | 回滚点 = 现役低电版 `aeeb9abd…`；三目录（fanhao/feetech-ft5-r5/feetech-ft5）全 BACKED_UP + sha 校验通过 |
| verify 预检 | `f02-flash-verify-20261212.json` | `PRECHECK_OK`：备份完整 + 新 sha 匹配 + ELF aarch64 + F02/低电两标记齐全 |
| verify 负对照 | `f02-flash-verify-neg-20261212.json` | 错 sha → `PRECHECK_FAIL` / rc=4（篡改 sha 拒刷） |
| flash 真刷 | `f02-flash-20261212.json` | **`FLASH_OK`**：回读 sha=`2bf432be…` == expected、F02 标记已装、stop/install/start 全 rc=0、RPC healthy 50Hz |

## 刷后核验

`md_f02_postflash_judge.py`（自检 15/15 + 板级真判），证据 `f02-postflash-judge-20261212.json`：

- 真判 **`F02_POSTFLASH_OK`**：sha 匹配、F02 emit/clear 两标记 + 低电 emit 标记全在、`NRestarts=0`、服务 active、`health_ok`、控制环 ~50Hz、IMU ready。
- 修一个真实 bug：systemctl 的 `NRestarts` 解析出字符串 `"0"`，判据用整数 `== 0` 导致假红；collect 里转 int 并加字符串负对照，自检从 14 → 15/15。
- **当前 IMU 未冻结**（`consecutive_stale_blocks=0`），F02 告警正确静默、`f02_false_alarm_hits=0` —— 这是"无误报"证据。

## 固化与验证

- 门禁新增 **§4.106**（刷后判据 selftest 15 + 证据核对 10 = **25** 判据），§4.61 硬编码 **62→63**。
- 台账 **62→63 工具**、**2404→2429 判据**；`f02-postflash-judge` 已登记。
- **四个源码判据 sha 同步**（改共用源码必须同步的历史坑）：`md_low_battery_warn_judge.py`（`b00ca812…`，`LOW_BATTERY_WARN_OK` 18/18 锚点 + 14/14 行为）、`md_startup_envelope_judge.py`（`SOURCE_OK 7/7`）、`md_thermal_guard_judge.py`（`SOURCE_OK 5/5`）、`md_feature_candidate_audit.py`（45/45）——证明 F02 追加对低电/包络/热保护/候选审计零回归。**历史证据不回写**。踩坑：第一次全量门禁正是漏了 `md_feature_candidate_audit.py` 的 main.rs 锚（导致 §4.102 假红），同步后恢复。
- 一致性判据 `tools=63 criteria=2429 gate_anchor=63 findings=[]`；全量门禁 **rc=0 / ALL_SELFTESTS_PASS**（10 解析 + 29 判据 + 15 接线 + 静态守卫 + **2429 工具判据** + 回填 12 文件），§4.106 通过，无 FAIL。

## 诚实边界（最重要）

- **本轮真刷机了**，但"F02 发声会响"仍 **UNVERIFIED**：当前 IMU 未冻结，只证明了①代码在板、②sha 一致、③逻辑自洽（Rust 单测 + SPEC 复刻）、④正常状态无误报。真实冻结时的声音需要**注入冻结样本或现场人耳确认**，本轮未做（也不该在无冻结条件下假绿）。
- 全程未发 intent、未上力、未动 HOME/0x0B/寄存器、未切策略。
- 回滚路径已备：板上 `/home/radxa/microduck-f02-backup-20261212/manifest.json`，回滚点为低电版 `aeeb9abd…`。
- 物理三项（低压听感、走路非 limp 录帧、0x0B 零位重校）仍待现场；`ship_verdict=NOT_SHIPPABLE`。

## 交付物

- 源码：`.../microduck-hd1910/firmware/robotd/src/main.rs`（sha `b00ca812…`；备份 `.bak-pre-f02-20261212` = `92f92356…`）
- 固件：`.workbuddy/evidence/f02-firmware-20261212/robotd-f02-aarch64`（sha `2bf432be…`）
- 工具：`md_f02_flash.py` / `md_f02_backup_board.py` / `md_f02_apply_board.py` / `md_f02_postflash_judge.py`（均在 `microduck-low-battery/`）
- 证据：f02-backup / f02-flash-verify / f02-flash-verify-neg / f02-flash / f02-postflash-judge（均 `20261212.json`）
