# 三项物理闭环工具备齐：直立行走判据 + 低压触发捕获 + 现场执行单（2026-12-12）

> 用户请求：低电压听感触发、走路非 limp 录帧、HOME/0x0B 零位重校「都做」。
> 结构化确认后用户选择**暂无法做物理动作** ⇒ 本轮做远程可推进部分：把三项的
> 现场闭环工具链备齐、自检、真判验证、接门禁与台账，物理动作留待现场按执行单做。
> `ship_verdict=NOT_SHIPPABLE` 不变；零 intent、零上力、零 HOME/0x0B/寄存器写。

## 1. 一手查证：三项为什么都需要物理现场

- RPC 方法面（`duck-ipc-proto/src/lib.rs:594` Call 枚举）**无电压注入/软件调压接口**；
  `battery.volts` 来自电机总线 ADC（源码注释 "Reported, never judged"）。
  ⇒ 低电压听感只能现场真实降压（≤7.00 V），软件无法伪造触发。
- CLI `robotctl` 无速度下发命令；速度来自手柄摇杆（`md_stand_walk.py` 一手确认）。
  ⇒ 走路录帧必须现场人扶机 + 推摇杆。
- 0x0B 写 EEPROM 需独占 `/dev/ttyS2`（先停 robotd）、摆官方折叠姿态、输入 `FOLD_READY`；
  断电 10 s 回读时板（=SSH 对象）掉线属正常，须现场本地执行回读。
- 三项依赖：**先零位重校**（当前样机指纹 2281/2176/1372/1599、homed=false），
  再走路录帧；低电听感可独立（静止态降压）。

## 2. 走路非 limp 录帧：找到真根因并修

**根因不是缺判据，是缺字段**：一手 `RobotState`（`lib.rs:2651-2680`）明确有
`safety.limp/fallen/gravity`（:2748）、`odom.position/yaw`（:2729）、`gyro`（:2674），
但采集器 `duck_rec.py` 的 `keep` 列表**漏了 odom 与 gyro**。
现有 751 帧（`duck-rec-50hz-20261211.ndjson`）实为 `policy=held` + `deadman`、
无 odom/gyro ⇒ 之前 `UNVERIFIED_NO_UPRIGHT_WALK` 是对的，根本判不了走路。

本轮新增：
- `md_upright_walk_judge.py`（离线判据，16/16 自检）：
  - `UPRIGHT_WALK_OK`：walk 帧≥50% + limp/fallen≤2% + gravity 对齐 [0,0,-1]
    + 关节在动 + odom 位移≥5 cm + gyro 存在。
  - `NOT_UPRIGHT_WALK`：policy 非 walk / limp 或 fallen 为真（明确反证）。
  - `UNVERIFIED`：缺 odom 或 gyro（不补零造绿）、帧数不足、文件不可读。
  - 真判 751 帧：`NOT_UPRIGHT_WALK`（reasons=`policy_not_walk` + `limp_detected`），
    证据 `upright-walk-judge-real751-20261212.json`。
- `duck_rec_walk.py`（增强录帧器，同目录）：keep 增加 odom/gyro/head，供现场录可判的帧；
  原 `duck_rec.py` 逐字不动（保留上游锚）。
- 边界：`UPRIGHT_WALK_OK` 只证这段帧是直立走，`can_claim_motion_stable=False`，
  `ship_verdict=NOT_SHIPPABLE`，不证明运动稳定/不会摔。

## 3. 低电压听感触发：新增板级触发捕获探针

`md_lowbat_trigger_probe_board.py`（19/19 自检，经 `md_board_runner.py` sudo 执行）：
- 阈值从 `model.rs` 常量派生不硬编码：`6.6+0.25*1.6=7.00` 触发、
  `6.6+0.35*1.6=7.16` 清除、60 s 冷却；timing marker 复用 EMIT/CLEAR 文本。
- 轮询 `robot.health.battery.volts` + journal 抓 emit/clear 事件，记录电压轨迹。
- 判据三态：`LOW_BAT_TRIGGER_OK`（emit≥1+clear≥1+emit 时≤7.00+曾达清除线+
  冷却次数合理+sha 匹配+health OK）/ `NOT_TRIGGERED`（全程无 emit 且未下探）/
  `UNVERIFIED`（电压下探但无 emit、有 emit 但从不下探、缺 sha/health——矛盾证据不翻绿）。
- 板上 20 s 空闲实测：`NOT_TRIGGERED`，40 个样本 7.96–8.06 V，无 emit/clear，sha 匹配
  （证据 `lowbat-trigger-probe-idle-20261212.json`）。这是诚实的"未触发"，不是假绿 PASS。
- **踩坑并修**：`6.6+0.35*1.6=7.159999…` 浮点尾差导致自检误判；阈值统一走
  `derive_thresholds()` 的 round(2)，单一来源。
- 边界：`can_claim_audible=False`。探针只证固件把 `SoundTag::Alarm` 入队
  （journal emit marker），**不证喇叭真响**；听感由现场人耳确认后另记。

## 4. HOME/0x0B 零位重校：工具链已完整，不重写

`md_preflight_rezero.py` → `md_rezero_fold.py --apply --yes` →
`md_rezero_offset_math_judge.py` → `--verify-persist` 已在既有执行单
（`microduck-重校零位上板执行单-2026-12-02.md`）中闭环，含备份/回滚/幽灵 ID99
负对照/`(offset_after−(pre−target)) mod 4096==0` 数学闭环。本轮只做索引与顺序梳理。

## 5. 三合一现场执行单

`docs/active/microduck-三项物理闭环现场执行单-2026-12-12.md`：
强制顺序（0x0B 重校→走路录帧→低压听感，低压可独立）、通用硬门禁、
每项的前置/判据/回滚、三个关键坑（录帧字段缺失、断电回读断 SSH、浮点尾差）。

## 6. 门禁与台账

- 门禁新增 §4.94（直立行走判据，16 自检+1 真判=17）、
  §4.95（低压触发探针，19 自检+1 板级证据=20），共 +37 判据。
- 台账新增 `upright-walk-judge`（offline）、`low-battery-trigger-probe`（board-read），
  工具数 50→52、判据计数 2269→2306。
- 全量门禁结果见本轮记忆日志（后台运行完成后回填）。

## 7. 未闭环（需现场物理条件）

- 真实降压到 ≤7.00 V 触发 + 人耳听感确认。
- 上力 HOME + 人扶机 + 手柄推摇杆走一段，用 `duck_rec_walk.py` 录帧跑判据。
- 摆官方折叠姿态做 0x0B 重校、断电 10 s 回读、重新生成 TOML。
- 足端反力数据解 body_amp 抖动（需传感器）。
