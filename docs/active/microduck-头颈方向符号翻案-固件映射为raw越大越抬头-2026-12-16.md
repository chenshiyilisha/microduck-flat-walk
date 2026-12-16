# 头颈方向符号翻案：固件映射是"raw 越大 = 越抬头"

日期：2026-12-16 22:15
触发：用户连续目测纠正"方向不对"，并追问"是不是舵机装反了，实际应该是后仰？"

## 结论（一句话）

**舵机没装反、配置没错，是我（AI）的换算脚本符号写反了。** 固件真实规则是
`raw 越大 = 关节角越正 = 越抬头`；用户目测认可的 raw 2293/2280 正是官方站姿 +20° 真值。

## 一手证据（三条，互相印证）

1. **固件官方站姿**（`duck-control/src/model.rs`）:
   `neck_pitch = 0.3491 rad`、`head_pitch = 0.3491 rad`（= +20°），
   注释明确 "Must match HOME_FRAME in the training env"。

2. **固件角度↔raw 映射**（`duck-control/src/bus.rs`）:
   ```
   sensors.positions[joint] = (2.0 * PI * raw / 4096.0) - PI;
   ```
   即 `deg = (raw - 2048) * 360 / 4096`（**无负号**）。代入：
   - `+0.3491 rad → raw 2276`（官方 +20° 的 raw 真值）
   - raw 2293 → +21.53°；raw 2280 → +20.39°；raw 1820 → −20.04°。

3. **现场目测**：用户反复纠正方向，最终认可颈 2293 / 头 2280；
   与官方真值 2276 仅差 17 步（≈1.5°），完全一致。

## 错误链复盘

- 我的脚本（md_lift_neck / md_adjust_headneck 等）用了反向公式
  `deg=(raw−2048)*360/4096*(-1)`，把 raw 1820 标成"+20°抬头"、把 2293 标成"−21°低头"。
- 于是我一开始把头摆到 1820（固件眼里是 −20° 前倾），并把每一次"往后转"的方向都叫反。
- 用户以实物为准持续纠正，才把头颈推回 2293/2280（真正的抬头位）。

## 决策

- **不改** calibration.toml 的 `direction=-1`：本仓库内该字段无任何消费点
  （固件换算 round-trip 自检不含 direction；`calibration.toml` 未被固件读取）。
  改它无效且冒破坏一致性的风险。
- **不改** 舵机 EEPROM offset：零点已由 21:44 fold 重校确认。
- "站立加 20°"无需额外动作：固件下发 +20° 本就是 raw≈2276，与当前摆位同向同位。
- 后续所有脚本/文档中的角度换算一律改用固件公式（无负号），
  旧脚本中的 `(-1)` 属历史错误，不得再作为判据。

## 当前物理状态（供接续）

- 颈 id30 raw=2293、头 id31 raw=2280，torque=1（上力保持）。
- 四肢 13 关节 torque=0（卸力，用户自行摆校准位）。
- robotd 保持停止，供目测；恢复后 limp 默认会使 head 下垂（一手已知），需注意。
- 证据：`_state_recheck_2014/adjust-headneck-back40-20261216.json`
  （raw 2293/2280），以及方向翻案一手引文见上。

---

## 【22:28 实测订正】上节"不改 direction"结论作废

上节"决策"段认定"不改 direction、固件下发+20°本就是 raw 2276"——**该结论被 22:08–22:28 的实测证伪，现作废**。

**新的一手证据链**（写 goal 的权威路径，非读数 round-trip）：
- 真正运行的固件是 `/opt/robot/fanhao/robotd`（不是本仓库 DuckBuddy 源码），启动参数
  `--params /etc/robot/feetech-ft5/robotd.toml`，其中 `feetech_calibration = .../hd1910-calibration.toml`。
- fanhao 固件写 goal 的换算：`raw = zero_raw + sign × rad × 4096/(2π)`（对应 DuckBuddy `feetech.rs::rad_to_counts`）。
- HOME `neck/head_pitch = +0.3491 rad`；`direction(sign) = -1` → `raw = 2048 − 228 = 1820`（**物理前倾**）；
  `sign = +1` → `raw = 2048 + 228 = 2276`（物理后仰）。
- 实测：init 后 headneck goal=1820（前倾），用户目测"还是前倾位"——证实 sign=-1 是错的。

**修正动作（22:25，可回滚）**：
- 只改 `neck_pitch(id30)` / `head_pitch(id31)` 的 `direction: -1 → +1`，其余 13 关节不动。
- 备份：`hd1910-calibration.toml.pre-headneck-dir-20261216-222508`。
- 验证：改后 init，headneck goal 从 1820 → **2276**、pos 2281/2285 = 用户目测认可的后仰位。
- 结论翻转：`direction` 字段就是 fanhao 用来补偿舵机装反的（源码注释：
  "+1 where a positive encoder step is a positive joint angle, −1 where the servo is mounted the other way round"）。
  本鸭头颈正是装反，必须改 +1。上节"该字段无消费点"的判断源于查错仓库（DuckBuddy 非运行固件），作废。

**站立结果（22:28，手扶）**：dirfix 后首次 enable，前置门 ALL=True（tilt 1.27°），
283 帧 policy=walk、fallen=0、max_tilt **2.07°**，**首次通过严格 3° 门**（改前手扶是 2.66–3.36° 超标）。
判定仍保守为 `HAND_ASSISTED_HELD_30S_NOT_AUTONOMOUS`（用户全程手扶，不升级为自主站立）。策略已收回。
证据：`_state_recheck_2014/direction-fix-stand-verdict-20261216.json`、
`enable-stand-directionfix-20261216-222809.json`。

**保留正确的部分**：上节"错误链复盘"里对旧脚本 `(-1)` 符号错误的定性——
误把 raw 1820 当抬头——依然成立；错的是"不改 direction"的处置结论。
