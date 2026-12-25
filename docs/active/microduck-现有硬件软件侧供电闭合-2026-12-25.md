# 现有硬件条件下的软件侧供电闭合（2026-12-25 20:0x）

**结论**：硬件不动（不改线束、不加电容、不接示波器）的前提下，F 项按**软件侧口径闭合**为 `CLOSED_SOFTWARE`；物理瞬态塌压仍 `UNMEASURED`，不宣称硬件问题已解决。同时修正了一个实测假阳性：`WARN_V=7.50` 常亮导致自动扶正被永久阻断。

## 1. 在役三层软件约束（一手核对 + 板端回读）

| 层 | 在役机制 | 一手依据 | 板端实测（20:00） |
|---|---|---|---|
| L1 固件限流 | 飞特 D0 `torque_limit=1000`（寄存器 48..50），relax 后保留 | `duck-control/src/feetech.rs` `gain_mode=hd1910_model_contract_p_restore_on_relax_native_d_torque_limit_preserved` | `native_current_available=false`：只有固件上限，**无逐拍电流遥测** |
| L2 动作缩放 | `action_scale=0.7`；`voltage_adapt=true, nominal_voltage=7.4`，`scale_mult = 7.4 / battery_v.clamp(6.0, 9.5)` | `robotd/src/main.rs:5504-5505`、`robotd/src/control.rs:763,994-995`、`robotd-params/src/lib.rs:3430-3431,6601-6602` | `voltage_scale_mult=1.000850965667815`，与公式复算逐位一致 |
| L3 守护卸载 | 四源 OR（低电/电机热/总线看门狗/CPU 热）→ 软预警 + S4c 坐姿卸力 + `robot.relax` | `md_safety_guard.py` | `verdict=IDLE`、`warnings=[]`、`soft_warning=false` |

**关键纠偏（错误 153）**：`voltage_adapt` 是**电压补偿**，不是降额/抗塌保护。由 `runtime_scale = base_scale * scale_mult` 可见电压越低动作倍率越大（7.38709 V → 1.00174759，6.0 V → 1.2333），目的是补偿低压力矩损失。不能把它当限流保护引用。

## 2. `WARN_V` 实测校准（7.50 → 7.30 V）

- 黑匣子 256 帧静置 EMA 分布：min **7.3871** / max **7.4482** / mean **7.4221** V；旧 `WARN_V=7.50` 高于全部观测值，导致 `EMA_VOLTS_SOFT` **256/256 常亮**。
- `md_safety_guard.py:22` 明示 `soft_warning=true` 阻断 `md_auto_bringup.py` 上力 ⇒ 旧阈值把自动扶正永久关死。
- 校准为 `WARN_V=7.30`：硬门 7.20 上方留 **0.10 V** 缓冲，静置 min 下方留 **0.0871 V** 余量；硬触发 `TRIGGER_V=7.20`、恢复 `RECOVER_V=7.40` **不动**。
- `md_safety_guard.py` 自检 **26/26 ALL_PASS**；`md_safety_guard_deploy.py --apply` 备份 `/tmp/md-safety-backup-20261225-200011`，sha `556fa9e2…` 逐位回读，新 PID 14332 日志 `warnings: [] / soft_warning: false`。

## 3. 证据上限（必须留着）

- 1 Hz `α=0.1` EMA（窗口 ~10 s）对 50 ms / 2 V 塌压：命中采样概率 **5%**、最大 EMA 下探 **0.2 V**、恢复 τ=**10 s**。黑匣子不能作塌压判据。
- 路径阻抗（电池内阻 + 线束 + 接头 + HAT）仍 `UNMEASURED`；不动硬件则无法测下降沿，此项**永远保留为未测上限**，不得写成「已解决」。
- 20:00 板端电压 7.356–7.378 V（`~47%`），距 7.20 V 硬门约 0.16–0.18 V；守护在役且未上力，不做大电流物理试探。

## 4. 零硬件改动下的 9 项状态

| 项 | 状态 | 说明 |
|---|---|---|
| A 坐姿→直立/抬头 | BLOCKED | `home_start_guard.ready=false`（tilt 30.75°、max_joint_error 133.996°）；`WARN_V` 校准已解除软预警对上力的阻断，但仍需姿态与 sitstand 定版 |
| B 起身 N≥10 / 坐后倒 v3 | BLOCKED | 在役 `43e1d3ea` rise 0%，待 S3v9 后定版 |
| C S3v9 判决 | RUNNING | teacher=5999，GPU 72% |
| D S4f 倾角门 | BLOCKED | 等 GPU 空 |
| E 侧倒/仰躺 | BLOCKED | 448 姿态库已落；本板 MJCF 头部无碰撞几何且飞特 CAD 未实测，不补虚假接触几何 |
| **F 供电软件侧** | **CLOSED_SOFTWARE** | 本报告；物理塌压仍 UNMEASURED |
| G ToF 物理执行 | BLOCKED | 三关刻意 fail-closed |
| **H boot-recovery-net** | **CLOSED** | 上板 timer + golden + breadcrumb |
| I PS5/App/物理门 | BLOCKED | 需人工按键，纯软件不可闭合 |

## 5. 工具与自检

- 新增 `md_power_soft_profile.py`（13/13，已登记 toolbox `power-soft-profile`）：`--board-read` 只读复算三层约束与公式，`--selftest` 含「补偿非降额」「静置不误报」「板端倍率逐位对表」断言。
- `md_unclosed_audit.py`（8/8）F 项判定改为 `WARN_V==7.30` + `voltage_adapt/action_scale/native` 回读 + `volts>7.20` 才给 `CLOSED_SOFTWARE`。
- 错误 153/154 入复盘清单；`autonomous=false`、`ship_verdict=NOT_SHIPPABLE` 不变。
