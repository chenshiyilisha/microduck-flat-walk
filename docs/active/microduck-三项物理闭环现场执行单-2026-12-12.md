# MicroDuck 三项物理闭环现场执行单（2026-12-12）

> 覆盖面：①低电压听感触发 ②走路非 limp 录帧 ③HOME/0x0B 零位重校。
> 本单是**执行顺序与判据索引**，不替代各工具文档。当前用户暂不做物理动作，
> 本文把三项的远程工具链备齐并验证；物理动作按本单在现场执行。
> `ship_verdict=NOT_SHIPPABLE` 不变；UNVERIFIED ≠ PASS，accepted ≠ 物理动作。

## 0. 现状基线（2026-12-12 16:30 只读实测）

- 板 192.168.50.216，16:00:04 重启，uptime 短；电压 **8.057 V / 91%**；
  控制环 49.99 Hz、NRestarts=0、IMU ready、总线 consecutive_errors=0。
- 低电补丁 sha `aeeb9abd…` 未变；低电状态机源码锚定 `92f92356…`（main.rs）。
- 零位仍是样机指纹 2281/2176/1372/1599，`homed=false`、torque off。
- 现有 `duck-rec-50hz-20261211.ndjson` 751 帧：`policy=held`、`deadman`、
  无 odom/gyro ⇒ **不是走路帧**，本轮已由 `md_upright_walk_judge` 真判 `NOT_UPRIGHT_WALK`。

## 1. 为什么三项都需要物理现场（一手依据）

| 任务 | 远程可做（已备齐） | 必须现场 |
|---|---|---|
| 低电压听感 | 板级触发探针、阈值派生、journal 事件捕获、判据 | 真实把电压降到 ≤7.00 V；人耳确认声音 |
| 走路非 limp 录帧 | 增强录帧器、直立行走判据、证据回放 | 上力+HOME（要人扶机防摔）；手柄摇杆推速度 |
| 0x0B 零位重校 | apply/rollback 脚本、数学闭环判据、预检 | 摆官方折叠姿态并输入 `FOLD_READY`；断电 10 s 回读 |

- RPC 方法面（`duck-ipc-proto/src/lib.rs:594` Call 枚举）**无任何电压注入/软件调压接口**，
  `battery.volts` 是电机总线 ADC 上报值（源码注释 "Reported, never judged"）。
  软件无法伪造低压触发。
- CLI（`robotctl`）**无速度下发命令**；速度来自手柄摇杆（`md_stand_walk.py` 一手确认）。
- 0x0B 写 EEPROM 需独占 `/dev/ttyS2`（先停 robotd）；断电回读时 SSH 断开属正常。

## 2. 强制顺序与依赖

```
[3] 0x0B 零位重校  →  [2] 站立/走路录帧  →  [1] 低电压听感（可独立，随时）
```

- **先重校零位**：当前是样机指纹，站姿/走路姿态由错误零位驱动，先录帧没有意义且更易摔。
- 低电压听感可独立做（只需降压，与上力/零位无耦合），但**必须在无人扶机、机器人静止时降压**，
  不要在走路中途降压。

## 3. 前置硬门禁（三项通用）

1. 电压 ≥7.2 V（U01：`md_preflight_rezero.py:judge_battery_json`，用 volts 不用 percent）。
   **注意**：低电听感这一项恰恰要主动降到 7.00 V 以下，故它**豁免**此门禁，
   但必须在断电/静止态做，不得在上力走路态降压。
2. `robotctl health`: healthy=true、50 Hz、imu ready、总线无 error。
3. 现场安全：机器人放在防滑平面、**人在旁手扶**（上力/走路项）、随时可 `robot enable --off`
   或 deadman 松手；可调电源限流、线短粗（≥0.75 mm²，见站立作业单 §①）。
4. 指纹锚 `SHA256:lIO0pfUcWQx8R0AX7/...` 不符即停。

## 4. 任务 3：0x0B 零位重校（先做）

工具链已完整，**不重写**：`md_preflight_rezero.py` → `md_rezero_fold.py` →
`md_rezero_offset_math_judge.py`。执行单见 `microduck-重校零位上板执行单-2026-12-02.md`。

1. 预检：`md_preflight_rezero.py` 应判 `EXPECTED_SAMPLE_CALIB -> NEED_REZERO`（rc=3）。
2. 备份 + 停 robotd + 独占串口；按一手顺序摆**官方折叠姿态**（趴平、膝贴大腿舵机、头颈摆正，
   22/23=1025、12/13=3071、其余 2048）。
3. `md_rezero_fold.py --apply --yes`，现场输入 `FOLD_READY`；逐颗 0x0B。
   判据看**偏移寄存器变没变**，不是 `pos==target`；幽灵 ID99 应答则零写入中止。
4. 数学闭环：`md_rezero_offset_math_judge.py` 验 `(offset_after−(pre−target)) mod 4096 == 0`，
   15/15 一致才 `OFFSET_MATH_CONSISTENT`。
5. **断电回读持久**：舵机断电 ≥10 s 再上电。`md_rezero_fold.py --verify-persist`。
   🔴 **此步会断 SSH**（板就是被断电对象）——由现场人在板重新上线后本地执行回读脚本，
   或等 SSH 恢复后远程执行；回读 PASS 只证 offset 掉电保持，不等于站立 PASS。
6. 回滚：失败用 `--rollback <backup>.json --yes`，符号-幅值恢复 reg31；
   `torque=0` 保持关、`torque=None` 拒绝上力，上力前 goal 对准当前读数。
7. 后续：重新生成 TOML `--centered-at zero` → 五项判据 → 站立 ≥30 s。

## 5. 任务 2：走路非 limp 录帧

根因已修：原 `duck_rec.py` 漏 odom/gyro，新增 `duck_rec_walk.py`（同目录）补齐字段；
判据 `md_upright_walk_judge.py`（自检 16/16）。

1. 前置：零位已重校、电压 ≥7.2 V、人在旁扶机。
2. 上力：`robotctl robot init` → `robot enable`（`md_stand_walk.py` 阶段 B），
   30 s 内倾角 ≤±3°、无 fallen/picked 才进下一步。
3. 录帧：把 `duck_rec_walk.py` 上传板 `/tmp/`，`sudo python3 duck_rec_walk.py 20 /tmp/walk.ndjson`，
   同时**人轻推手柄摇杆**给速度（CLI 无速度命令）；录帧期间保持手扶。
4. 判据：`md_upright_walk_judge.py --segment walk=/tmp/walk.ndjson`，回收后判：
   - `UPRIGHT_WALK_OK`：walk 帧 ≥50%、limp/fallen ≤2%、gravity 对齐 [0,0,-1]、关节在动、
     odom 位移 ≥5 cm、gyro 存在。
   - `NOT_UPRIGHT_WALK`：policy 非 walk 或 limp/fallen 为真（当前 751 帧即此）。
   - `UNVERIFIED`：缺 odom/gyro（补零不算）；**不能当 PASS**。
5. 收尾：`robot enable --off` 受控收回（不卸力、不摔机）。
6. 边界：`UPRIGHT_WALK_OK` 只证这段帧是直立走，**不证明运动稳定/不会摔**，
   `can_claim_motion_stable=False`、`ship_verdict=NOT_SHIPPABLE`。

## 6. 任务 1：低电压听感触发（可独立）

新增板级只读探针 `md_lowbat_trigger_probe_board.py`（自检 19/19，
经 `md_board_runner.py` 上传 sudo 执行）。阈值从 model.rs 常量派生
（`6.6+0.25*1.6=7.00` 触发、`6.6+0.35*1.6=7.16` 清除、60 s 冷却），不硬编码。

1. 条件：机器人**静止、无人扶机需求**（不下发速度）；可调电源从 8.0 V 缓慢下调。
2. 起探针：`md_board_runner.py md_lowbat_trigger_probe_board.py --args "--watch 180 --interval 0.5"`。
3. 现场把电压降到 ≤7.00 V，停留 >60 s，再回升到 ≥7.16 V，验证迟滞清除。
4. 判据：
   - `LOW_BAT_TRIGGER_OK`：emit≥1 + clear≥1 + emit 时电压 ≤7.00 + 从未达清除线则不绿 +
     冷却次数合理 + sha 匹配 + health OK + 无重启。
   - `NOT_TRIGGERED`：全程无 emit 且电压未下探（本轮 20 s 空闲实测即此，40 样本 7.96–8.06 V）。
   - `UNVERIFIED`：电压下探但无 emit / 有 emit 但从不下探 / 缺 sha 或 health——矛盾证据不翻绿。
5. **人耳确认**：探针只证固件把 `SoundTag::Alarm` 入队（journal emit marker），
   **不证喇叭真的响**。`can_claim_audible=False`；听感由现场人确认后另行记录。
6. 恢复：电压调回 8.0 V，确认 `low battery warning cleared` 出现。

## 7. 三个关键坑（本轮固化）

1. **录帧字段缺失**：`duck_rec.py` 漏 odom/gyro ⇒ 走路判据无从下手。已加 `duck_rec_walk.py`。
2. **断电回读断 SSH**：0x0B 持久性验证要断电 10 s，板就是 SSH 对象，必须由现场人执行回读。
3. **浮点阈值尾差**：`6.6+0.35*1.6=7.159999…`，阈值统一走 `derive_thresholds()` round(2)，
   否则自检误判（本轮已踩并修）。

## 8. 本轮工具与证据

- `md_upright_walk_judge.py`：16/16 自检；真判 751 帧 `NOT_UPRIGHT_WALK`
  （证据 `upright-walk-judge-real751-20261212.json`）。
- `md_lowbat_trigger_probe_board.py`：19/19 自检；板上 20 s 空闲真判 `NOT_TRIGGERED`
  （证据 `lowbat-trigger-probe-idle-20261212.json`）。
- `duck_rec_walk.py`：增强录帧器（keep 增加 odom/gyro/head）。
- 零位重校工具链（既有）：preflight → fold apply → offset_math → persist verify。
