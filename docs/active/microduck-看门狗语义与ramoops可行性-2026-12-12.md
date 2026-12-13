# MicroDuck 看门狗语义审计 + ramoops 崩溃现场可行性判据（2026-12-12）

> 360° 审计 A3/A4 落地。纯离线、零板写、零刷机、零 intent。
> 结论先行：**先查源码再下结论**——我方没有系统级 watchdog，但已有等价的"业务前进检测 + 故障锁存"；ramoops 全树无痕迹，只做可行性判据不写板。

---

## 1. 一句话结论

| 项 | 核实结论 | 判定 |
|---|---|---|
| A3 系统级硬件/软件 watchdog | 源码逐条核对：12 个 `.service` 无 `WatchdogSec=`，全树无 `sd_notify`/`/dev/watchdog`/`WDIOC` | `NOT_APPLICABLE`（无狗可喂，不伪造告警） |
| A3 业务前进检测 | `trunk_imu_i2c.rs:181 watchdog()` 是 IMU 数据流停滞检测器，带失败锁存与测试锚 | `PRESENT` |
| A3 芯片复位原因 | `bno08x.rs` 读 `reset_cause`（3=watchdog）并记录到 health，但未做"读-记-清"闭环 | `PARTIAL` |
| A4 pstore/ramoops | 全树无 `ramoops`/`CONFIG_PSTORE`/DTS 痕迹（仅 libc rlib 无关命中） | `NOT_FLASHED`（仅离线可行性判据） |

判据工具 `.workbuddy/scripts/microduck-stable-motion/md_watchdog_ramoops_judge.py`：真判 **39/39 `WATCHDOG_RAMOOPS_AUDIT_OK`**、自检 **13/13 ALL_PASS**。

---

## 2. A3 看门狗"喂狗权归属"语义审计

### 2.1 源码核实（先查再下结论，Absent≠证据）

在正确源码树 `.upstream/control48-full/Microduck-kissqy-.../microduck-hd1910/firmware/` 全树核对：

- **系统级 watchdog = Absent**：`find . -name '*.service'` 共 12 个单元，全部只有 `Restart=always/on-failure/no`，无一含 `WatchdogSec=`；`.rs` 全树无 `sd_notify`、`/dev/watchdog`、`WDIOC`。→ 结论 `NOT_APPLICABLE`，**不伪造"看门狗失效"告警**。
- **三处名为 watchdog 的实体，实为别的形态**：
  1. `robotd/src/trunk_imu_i2c.rs:181` `fn watchdog(step, now, last_sample, stall, what) -> Step` —— 数据流停滞检测器：
     ```rust
     if matches!(step, Step::Failed(_)) || now.saturating_duration_since(last_sample) <= stall {
         return step;
     }
     Step::Failed(format!("{what} for {} s", stall.as_secs_f64()))
     ```
     这是**"心跳须证明业务前进"**的正确实现：以"距最后样本的时间"为据，而非定时喂狗；失败置为 `Step::Failed` 锁存。注释明确"checked after the step, not inside it"，防止失败读早返回跳过检查。测试锚 `a_bno08x_answering_garbage_is_polled_then_reopened_at_its_stall` 证明答 garbage 的芯片会在 2s 停滞处被重开（曾因早返回跳过而"满速读垃圾"）。
  2. `duck-control/src/bno08x.rs:274` `reset_cause: u8`（1 上电 / 2 内部 / 3 watchdog / 4 外部 / 5 其他），在 `trunk_imu_i2c.rs:484` 记录到 health。读到但**未做"读→记→清"闭环**——属 `PARTIAL`。
  3. `console/service_data.py:33`、`scripts/provision-board.sh:259`：注释里的概念引用（"不替换 control-link watchdog"、macOS 无 `timeout(1)` 手写超时循环），非 watchdog 实现。

### 2.2 四维度语义（一手资料提炼，判据复刻 + 真值表）

| 维度 | 正确语义 | 失败典型 | 判据真值键 |
|---|---|---|---|
| 心跳语义 | 进度**序号/时间戳**在动作完成后更新，证明业务前进 | 定时中断无条件喂狗 = 假活 | `seq_advance_feed` / `seq_stall_no_feed` / `bool_flag_not_progress` |
| 故障锁存 | 故障**断言即停喂**，不被后续正常覆盖；仅受控清除 | 单次失败后状态被刷回 OK | `fault_latched_no_feed` / `supervisor_cannot_clear` / `controlled_clear_unlocks` |
| 喂狗权归属 | 仅监督器基于**已提交进度**喂狗，不替业务推进 | 监控者顺手推进序号伪造健康 | `no_watchdog_no_feed`（无狗→不做动作） |
| 窗口/超时 | `W>=T>=0x40`，按频率上下限算最早/最晚复位 | 跑飞恰好在"正确时刻"喂狗 | `window_too_early` / `window_in_range` / `window_too_late` |

oracle 来自一手工程文章与手册（见 §4）：把刷新放进定时中断只能证明中断在跑；采集任务卡死时中断仍喂狗，设备失去自恢复机会。正确模型是"业务层完成后更新进度 → 监督层唯一持刷新权、聚合全部正常才喂 → 驱动层只执行"。

### 2.3 负对照（证明判据非空绿）

自检阶段故意改坏必须按预期翻红：
- `stall_must_not_feed`：序号停滞仍喂 → 判红（假活漏报）
- `fault_not_auto_cleared`：监督器顺手清竟解锁 → 判红（锁存失效）
- `early_feed_rejected`：窗口允许过早喂 → 判红（跑飞漏报）
- 篡改源码锚（换成不存在字符串）→ `source_facts` 对应锚变 `False` → 翻红

**自检过程中真的抓出一个实现 bug**：初版 `fault_latch_clear_once(fault, seq, cleared_by_supervisor)` 里 `return not cleared_by_supervisor`，导致"监督器顺手清"反而返回未锁存（`False`），恰好是要防的锁存失效。已修正为"仅受控清除（seq 归零且非顺手）才解锁"，并重跑全绿。这印证负对照不是摆设。

---

## 3. A4 pstore/ramoops 崩溃现场可行性

### 3.1 现状

全树 grep（`.rs/.py/.sh/.toml/.service/.dts/.dtsi`）无 `ramoops` 命中；无 DTS `reserved-memory` 节点、无内核配置痕迹。项目现有的 `journald` 持久化只解决普通日志，panic/oops 现场仍随掉电丢失——而历史启动 15 舵机超时（rx_bytes=0）物理根因恰缺现场证据。判据结论 `NOT_FLASHED`：未写板、未改 DTS/bootloader/内核配置，只做离线可行性决策逻辑。

### 3.2 ramoops 五关（判据复刻）

| 关口 | 要求 | 失败后果 |
|---|---|---|
| 冷复位保留 | DRAM 在 reset 路径不掉电、bootloader 不擦该区 | 整板断电 / PMIC 切 DRAM 电 → 日志必空，须改 `pstore/blk` 后端 |
| 地址不冲突 | 避开 bootloader 清零区、CMA、`mem=` 裁剪、OP-TEE/remoteproc | "could not reserve memory" 或读出噪声 |
| 先归档再 unlink | `unlink` 即删 RAM 记录；先字节拷出+摘要再清 | 记录被覆盖、误判成"还是那次崩溃" |
| kernel 配置 | `CONFIG_PSTORE` + `CONFIG_PSTORE_RAM` 必开 | 后端不可用 |
| 看门狗场景 ECC | `ecc-size=<16>` 应对硬复位 RAM 位翻转 | 现场损坏不可恢复 |

`reset_type` 判据刻意设 `None`（UNVERIFIED）——我方从未现场测过复位类型，Absent≠证据，不替现场拍板。若将 `reset_type` 设为 `full_power_cycle`/`pmic_cut`，判据返回 `NOT_FEASIBLE`；若设 `UNVERIFIED`，判据返回 `None`（无法判定），均不假绿。

一手内核文档 `ramoops.html`（kernel.org，2026-12-12 拉取，sha256 `52e3d8804b003b7b26d0881c9ec2ff5c262a5790a0f3e67f7ac8c0100d69eb82`）落盘于 `.workbuddy/evidence/watchdog-ramoops-20261212/`，判据逐字核对 `ramoops`/`ECC`/`max_reason`/`pstore`/`reboot` 锚。文档示例地址（如 `0xb0000000`、`mem=128M`）均非我方推荐值，须逐板核对 DRAM 基址、OP-TEE/CMA 布局和 U-Boot 映射。

---

## 4. 一手来源（均 2026-12-12 查证）

| 主题 | 来源 | URL |
|---|---|---|
| 喂狗须证明业务前进 | 21ic | https://www.21ic.com/a/1014504.html |
| WdgM 条件喂狗/全正常才喂/异常停喂 | 电子工程专辑 | https://www.eet-china.com/mp/a520953.html |
| WatchdogSec/WATCHDOG=1/SIGABRT/StartLimit | freedesktop 手册 | https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html |
| WATCHDOG_USEC/PID 判定、半间隔通报 | systemd 源码手册 | https://github.com/systemd/systemd/blob/main/man/sd_watchdog_enabled.xml |
| 心跳按时但队列不动的故障演练 | Midnight（zyweb 转载） | https://www.zyweb.vip/zh-CN/2026/12/01/systemd-watchdog-worker-progress |
| ramoops 复位保留 RAM/ECC/max_reason/计数器清零 | kernel.org 内核文档 | https://www.kernel.org/doc/html/latest/admin-guide/ramoops.html |
| ecc-size/record-size/mem-type/max-reason 属性 | DT binding (ramoops.yaml) | https://git.linuxtv.org/syoung/media_tree.git/tree/Documentation/devicetree/bindings/reserved-memory/ramoops.yaml |
| 地址避开 bootloader 清零/CMA/可信固件+冷复位前提+归档 | 国际光电论坛 | https://www.oeforum.com/t/1094 |

---

## 5. 门禁与台账

- 新判据 `md_watchdog_ramoops_judge.py`：真判 39/39、自检 13/13（验证中抓出并修正一处锁存逻辑真 bug）。
- 门禁新增 §4.113（判据增量 selftest 13 + 真判 39 = 52）；§4.61 工具数硬编码 69→70。
- 台账 `tool-registry.json` 新增 `watchdog-ramoops` 条目，判据数 2578→2630。
- 证据 `.workbuddy/evidence/watchdog-ramoops-20261212.json`、一手文档 `.workbuddy/evidence/watchdog-ramoops-20261212/ramoops.html`。

---

## 6. 诚实边界（不假绿）

- 系统级 watchdog 在我方 `Absent` 是逐条 grep 后的 `NOT_APPLICABLE` 事实结论，**不是"缺失告警"**；业务层停滞检测 `PRESENT` ≠ 有硬件 watchdog。
- ramoops `NOT_FLASHED`：未写板、未改 DTS/bootloader/内核配置；`reset_type` 从未现场测过（`UNVERIFIED`），整板断电/PMIC 切 DRAM 电则 RAM 后端无效，须改 `pstore/blk`。
- 判据是 Python 复刻四维度语义 + 五关决策 + 源码锚/文档核对，**非真机故障注入、非真跑 systemd watchdog**；清标志路径、窗口参数需现场核实。
- 零板写、零刷机、零 intent、零扭矩、零站立；`ship_verdict = NOT_SHIPPABLE` 不变。
- 下一步若推进：A4 需先现场确认复位类型与 DRAM 保留承诺，再拍板是否写板（B-3）；A3 若要真上 watchdog，须按四维度审计喂狗权收敛到健康聚合点。
