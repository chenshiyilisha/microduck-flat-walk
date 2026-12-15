# 上力后腿被拉回中立 —— 根因定位与修复（2026-12-14）

## 结论（先读）

用户报"右腿又立起来了"。四寄存器只读证据 + 一手寄存器量程 + 本地确定性复核共同定位：

**真根因 = `md_rezero_0x0b.py` 三处写 goal（reg42）时误用了 `encode_mag()`（量程 ±2047，本只给 reg31 offset 用），而 reg42 goal 一手量程是 ±32767。fold 基准下右腿膝/踝目标 3071 被 clamp 成 2047（中立）；一上力（reg40=1）舵机就朝 2047 走，把右腿从中立折位拉直。左腿目标 1025 < 2047 未被裁，故保持 fold —— 完美解释"偏偏右腿"的左右不对称。**

- 修的是**目标位置**，不是零位：reg31 offset（EEPROM）全程保持 A3b 写入值，没丢。
- 推翻上一轮"舵机单独断电重上电导致 SRAM goal 回默认"的推断（见"被推翻的推断"）。
- `ship_verdict = NOT_SHIPPABLE` 不变；任何上力/摆姿/站立均为独立物理动作，需现场逐项拍板。

## 一手依据（来源 + 查证日期 2026-12-14）

| 结论 | 一手来源 | 要点 |
|---|---|---|
| reg42 goal 量程 ±32767、符号-幅值 BIT15 | `.upstream/fanhao-master-20261202/tools/FeeTech_HD1910M_Servo/src/registers.rs:150` | `addr:42, goal-pos, size 2, min -32767 max 32767, sign_bit Some(15)` |
| reg31 offset 量程 ±4095（编码限 ±2047） | 同上 `:138` + `servo-web/README.md 0.9.0` | `addr:31, pos-offset, min -4095 max 4095`；README 收窄到 ±2047 |
| reg40 torque / reg42 goal 是 SRAM（掉电丢失） | 同上 `:7-8,148,150` | `地址40~55 SRAM 控制，掉电丢失`；reg31 在 EPROM 区（掉电保存） |
| 上力前必须先把目标对准当前位置 | `servo-web/README.md 0.9.0` 第⑤条（经 `md_rezero_0x0b.py` 头部转述） | 否则展开腿后开扭矩会甩回折叠 |
| fold 目标：左腿 22/23=1025、右腿 12/13=3071 | `md_rezero_0x0b.py:58-59`（FOLD_TARGETS，一手 servo-web README） | 官方折叠基准 |

## 板上证据（只读，2026-12-14）

`evidence/who-torque-20261214-1950.json` 四寄存器快照（19:50，用户报"右腿又立起来"后）：

| ID | 关节 | goal | pos | torque | offset | 判读 |
|---|---|---|---|---|---|---|
| 22 | 左膝 | 1025 | 1027 | 1 | 1903 | goal=fold 1025 → 保持折位 ✓ |
| 23 | 左踝 | 1025 | 1009 | 1 | 2084 | 同上 ✓ |
| 12 | 右髋俯仰 | **2047** | 2046 | 1 | -1715 | goal=中立 → 朝中立走 |
| 13 | 右膝 | **2047** | 2048 | 1 | -1097 | goal=中立 → 右腿伸直 ✓ |
| 其余 11 颗 | — | 2047 | ~2048 | 1 | 保持 | 目标本就是 2048≈中立，无异常 |

`evidence/bootcheck-20261214-1952.json`：整板 uptime 起点 19:03:53、boot_id=6e2861 未变 → **非整板重启**。
`evidence/a3b-fold-reapply-20261214-1948.json`：A3b apply 时 15 颗 before.torque 全 0，脚本 finally 仅在 `was_on` 时上力 → A3b 自身没上力，torque=1 来自之后外部动作（来源仍 UNVERIFIED，但不影响根因判定）。

## 本地确定性复核（无板、可复现）

```
encode_mag(3071)      = 0x7ff = 2047   ← clamp，错误
encode_mag_full(3071) = 0xbff = 3071   ← 正确
encode_mag(1025)      = 1025           ← 左腿未超量程，故未受害
```

这正是"右腿中招、左腿幸免"的算术原因，不依赖任何未证实的掉电假设。

## 被推翻的推断（诚实记录）

上一轮（19:52）据"上电默认 reg40=0 / SRAM 掉电丢失"推断：舵机被单独断电重上电 → RAM goal 回默认 2047 → 拉直。**推翻理由**：
1. 左腿 goal 若为整片 SRAM 复位应回 2047，但实测保留 1025（apply 写入值）；
2. bootcheck 未重启；
3. 3071→2047 的 clamp 无需任何掉电即可完整解释全部四寄存器读数。
- 保留边界：torque=1 的触发源仍 UNVERIFIED（现场人或未知进程），与根因无关。

## 修复内容

1. `md_rezero_0x0b.py` 三处 `REG_GOAL` 写 `encode_mag` → `encode_mag_full`（301/314/380 行区），不动 reg31 offset 的合法 ±2047 编码。
2. core 自检 43/43，新增 3 条守卫：
   - `goal_full_range_no_clamp`：3071 不被裁；
   - `apply_goal_full_range_3071`：真跑 apply 断言 goal 写入值含 3071、不含 2047；
   - `goal_no_encode_mag_raw_guard`：静态禁裸 `encode_mag` 写 goal。
   - 篡改负对照：把 goal 改回 `encode_mag` → 两条守卫同时变红（41/43），恢复后 43/43。
3. 新增 `md_servo_goal_align.py`（13/13 自检，4 负对照）：在 torque OFF 时把每颗 goal 写成自身当前 pos(56)，使 goal≈pos；本工具**永不上力、零 offset/intent 写**，幽灵 ID99 / torque 仍 on / 位置读不到任一命中即零写中止。
4. 台账 `goal-align` 条目（100→101 工具，3385 判据），`selftest_all.sh` §4.61b 新门禁段 + §4.61 计数锚点 100→101；一致性审计 `REGISTRY_GATE_CONSISTENCY_OK PASS 8 FAIL 0 gate_anchor=101`。

## 现场恢复步骤（物理动作，需逐项拍板，远程不可代替）

当前板状态（19:50）：robotd inactive、ttyS2 空闲、15 颗 torque=1、右腿伸直。要让机器恢复 fold 且不再被拉回：

1. **卸力**（现场已授权过同型动作 19:45 版）→ 15 颗 torque=0。用手托住机器防瘫倒。
2. **人摆官方 fold**（右腿膝折到踝贴大腿舵机）——脚本不下发物理摆姿，必须人手。
3. **只读验姿**：`_tmp_pose_verify_board.py`，判 `POSE_FOLD_OK`（12/13≈3071、torque 全 0）。
4. **受控对准**（本次新增，写 reg42 goal，不上力）：`md_servo_goal_align.py --apply --yes`，确认每颗 goal=当前 pos、goal 3071 不被裁。
5. **受控上力**（独立物理动作，现场单独拍板）：torque=1 后立即只读复核 pos 未漂移（12/13 仍≈3071）——这一步才是"上力不再拉回"的真实验收。
6. 之后才继续既有零位重校后续（掉电≥10s 持久回读 / 装 TOML / 五项判据 / 站立 / 录帧）。

> 注意：本轮**未**在板上执行上述任何物理动作；源码修复与工具自检均为本地/离线，零板写、零 torque、零 intent。

## 边界

- `accepted ≠ 物理动作`：对准 PASS 不等于上力后姿态保持，必须靠步骤 5 的实测回读。
- 真人耳听低压告警、走路非 limp 录帧、HOME/0x0B 现场重校仍为现场 UNVERIFIED 项，不变。
- 本次零刷机、零 EEPROM 写、零 torque 写、零 intent；`ship_verdict = NOT_SHIPPABLE`。
