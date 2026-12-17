# 零位重校后站立验证实证与死锁结论（2026-12-16 21:38–21:52）

> 本轮为纯实证记录。物理现状：**init 上力态**（`limp=false`、`policy=held`、`homed=true`、头颈错乱、有人手扶）。
> 未放宽任何安全门、未强制 enable、未写板、未走路。`ship_verdict=NOT_SHIPPABLE/NOT_SHIPPABLE` 沿用 `NOT_SHIPPABLE` 口径不变（NOT_SHIPPABLE → 维护原 `NOT_SHIPPABLE` 文案，见下）。

## 0. 一句话结论

fold 零点重校**成功且掉电持久**（15 颗 offset 全改、回读一致、reboot-motors 后仍 PASS），init 上力后关节误差降到 **2.1°**（机械基准正确）；但**头颈姿态错乱**（颈 −12.4° 低头、头 +60.8° 仰过头，官方要求都 +20°），导致松手倾角冲过 10°、`enable` 前置门拦截（`ABORT_PRE_GATE`），策略未接管。调头颈的意图在策略未接管时**空转无效**。形成死锁，待用户拍板下一步。

## 1. 时间线与实证

| 时刻 | 动作 | 结果 |
|---|---|---|
| 21:38 | `robot relax --yes` 卸力 | limp false→true，`RELAX_OK_LIMP`；证据 `relax-20261216-213848.json` |
| 21:42 | 停服只读读 15 关节 raw | 腿组到位；颈 id30=2184(+136 偏)、头 id31=2337(+289 偏)前倾；证据 `pose-raw-readonly-20261216-214239.json` |
| 21:44 | fold 0x0B 逐颗重校（用户知情选"按当前姿态校"） | 15 颗全 PASS、offset 全改、负对照 PASS、限速全恢复；报告 `/tmp/md-rezero-applied-20261216-214444.json` |
| 21:45 | 同电回读 + reboot-motors 真掉电回读 | 两次 `verdict=PASS`，offset EEPROM 掉电保持确认 |
| 21:46 | 核对板载 TOML | 15 关节 zero_raw 已全 2048（fold 正确口径）→ **跳过阶段6 重生成**，避免无意义写坏风险 |
| 21:50 | `robot init` 上力 | joint error 28°→**2.1°**，homed=true、ready=true、tilt=5.68° |
| 21:50 | 受控 enable 脚本（30s 采样） | 数秒后 tilt 升到 **10.72°**>10°、ready=false → `ABORT_PRE_GATE`，**未下发 enable**；证据 `enable-stand-rezero-20261216-215042.json` |
| 21:51 | 只读确认现状 | `policy=held`（策略未接管）、`fallen=false`、`limp=false`（init 上力保持）、倾角 2.3°~5.3° 波动（手扶） |
| 21:52 | 头颈意图实验 | 官方 `look --neck-pitch 0.349` 被接受并解算，但关节 raw 不变（空转）；证据 `head-gaze-experiment-20261216-2150.json` |

## 2. 关键数据与一手依据

- **官方站姿头颈目标**：`DuckBuddy-main/duck-control/src/model.rs:44-45` HOME `neck_pitch=head_pitch=+0.3491 rad`（+20° 抬头，raw≈1820）。
- **重校后 init 头颈实测**：id30=2189 → −12.4°（低头）、id31=1356 → +60.8°（仰过头）。两者方向相反、互相打架 → 重心前移、机身前倾的根因。
- **意图层无效的根因**：`policy=held` 时 `robot.look` 虽被 IK 解算并返回目标关节（`clamped=false`, `head_pitch=0.474`），但 `intents.set_head` 不下发到舵机。一手 `robotd/src/main.rs:3532`、`control.rs:39`（head low-pass）。
- **21:30 唯一实测站住 30s 的那次**（历史证据 `enable-stand-stream-2130.json`）：286 帧、`policy=walk`、`fallen=false`、pitch 2.66–3.36°，但为**手扶辅助**、判据仍记 `STAND_TILT_EXCEED_3DEG`/非自主。其能交上策略的前提正是手扶把倾角压进 10° 门。

## 3. 死锁机制（因果链）

```
头颈错乱(颈低头+头仰过头) → 重心前移 → 松手倾角冲过10°
   → enable前置门(tilt<10°)不满足 → 策略无法接管
   → 姿态无人闭环 → 无法自行站正 → 倾角持续超门
```

唯一被打通过的一次是**手扶瞬间把倾角压进门**再交策略。意图层（`look`）在未接管状态下改不动姿态，无法作为破解手段。

## 4. 诚实的边界

- ✅ 零点基准正确、掉电持久、init 关节到位。
- ❌ 站立姿态不稳、头颈错乱、策略未接管、无自平衡。
- `ship_verdict=NOT_SHIPPABLE`、`can_claim_stands=false` 不变。
- 重校修的是"零点基准"，**不修**"重心前倾"；站立前倾需姿态本身正确 + 策略闭环。

## 5. 下一步三选项（待用户拍板，均未执行）

1. **手扶下强制 enable**：改受控脚本放宽 tilt 前置门（仅记录不改判据），手扶压住倾角瞬间交策略，30s 采样 + fallen/45° 急停 + 异常自动收回。风险：接管初期可能晃动，须扶稳。这是 21:30 唯一实测站住 30s 的同款路径。
2. **relax 回安全态**：卸力回 limp，保持 fold 新零点，固化证据下次再战。
3. **保持现状**：维持 init 上力、head OFF、policy=held，不改。

当前物理状态即选项 3；选项 1/2 需用户明确授权。

## 6. 配套基础设施（本轮新增）

- 非交互 SSH/sudo 助手：`.workbuddy/evidence/_ssh_helper/mdssh.sh`、`mdsudo.sh`（口令从 `.workbuddy/credentials.local.md` 读，经 stdin，不进 argv/日志）。
- 命令卡口径更新：`docs/active/microduck-零位重校命令卡-清空旧数据-2026-12-16.md`（口令通道已打通；阶段6 TOML 已满足口径可跳过）。
- 全部证据在 `.workbuddy/evidence/_state_recheck_2014/`（`relax-*`、`pose-raw-readonly-*`、`rezero-fold-2144-verdict-20261216.json`、`enable-stand-rezero-20261216-215042.json`、`head-gaze-experiment-20261216-2150.json`）。
