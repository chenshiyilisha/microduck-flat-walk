# MicroDuck 低电补丁刷后长期运行稳定性复核（板级只读探针）

日期：2026-12-12　｜　专家角色：栈工　｜　全程只读，零板写、零 intent、零 torque

## 1. 问题与定位

低电提示补丁于今日 14:19（CST）刷入板子（`/opt/robot/fanhao/robotd`，sha `aeeb9abd…`），
14:21 做过 `POSTFLASH_OK` 核验。但那只是**瞬时**健康（10 分钟窗），有三个真实空白没闭环：

1. 刷后长时间运行会不会崩、会不会重启风暴；
2. 低电提示会不会在正常电压下**误报**（10 分钟窗太短，抓不住偶发）；
3. 刷入的二进制会不会被其他进程覆盖。

这些都不需要物理拍板——是纯只读板级复核能答的。这就是本轮"继续"选的项。

## 2. 做法

新增板侧只读探针 `md_lowbat_longrun_probe_board.py`，经 `md_board_runner.py`（host key pin +
口令 stdin）上传并以 sudo 执行。采集：

- 二进制 sha256（核对是否仍为刷入值）
- `strings` 三个锚点（低电 emit/clear marker + 旧 policy gate marker）
- journal 90 分钟窗内 `low battery warning` 命中数（误报）与 `no answer from the motor bus`（观测，不纳入判据）
- `systemctl show robotd` 的 `ActiveState` / `NRestarts` / `ExecMainStartTimestamp`
- `ps` 的 robotd 进程运行时长（uptime_s）
- `robot.health` RPC 的 control_loop / battery / imu / motors

判定函数是**纯函数** `longrun_verdict(facts)`，所有判据显式列出，任一输入 UNVERIFIED 都不得翻绿。

## 3. 判据（11 项，全过才 OK）

| 判据 | 真值 |
|---|---|
| sha_match | true（`aeeb9abd…`） |
| strings_rc | 0 |
| emit_marker / clear_marker / gate_marker | 全 true |
| journal_rc | 0（读日志成功） |
| low_battery_warn_hits | 0（90 分钟无误报） |
| nrestarts | 0（无重启风暴） |
| active_state | true |
| health_ok | true（healthy + ticks>0 + bus 无错） |
| achieved_hz | 49.97（要求 40–60） |

离线自检 **17/17 PASS**，含 12 类负对照（sha 漂移、strings 失败、三个 marker 删除、
journal 失败、误报、重启风暴、inactive、health 坏、hz 缺失、hz 越界等），改坏任一输入必红。

## 4. 真跑结果

证据：`.workbuddy/evidence/lowbat-longrun-20261212.json`

- **verdict：`LONGRUN_OK`**
- 运行时长 **3106 秒 ≈ 51.8 分钟**，`ExecMainStartTimestamp = Sat 2026-12-12 14:19:09 CST`（与刷机时刻吻合）
- **NRestarts = 0**，ActiveState = active
- **低电误报 0 次**，总线 `no answer` 0 次（90 分钟窗、44 行日志）
- 控制环：achieved_hz **49.971**、ticks **155277**、missed 2、last_tick_age 4ms
- IMU ready=true、stale=0；电机最热 left_hip_yaw 18°C、均值 16°C；CPU 51.25°C、无 throttle
- 电压 **7.569V / 60.6%**（在 7.00V 触发线之上，未触发低电）
- 二进制 sha 仍为 `aeeb9abd…`，未被覆盖

负对照：错误 expected-sha 板上真跑 → `LONGRUN_UNVERIFIED`、runner rc=4
（`.workbuddy/evidence/lowbat-longrun-neg-20261212.json`）。

## 5. 诚实边界（不可越过）

- **当前电压仍高于 7.00V 触发线**。本轮 `LONGRUN_OK` 只证明"正常电压下低电提示不误响、服务长期稳定"，
  **不证明真实低电压会触发并出声**——真实低压听感仍 `UNVERIFIED`，需可控电源把电压降到阈值下验证。
- 全程只读：未发 intent、未上力、未碰 HOME/0x0B/寄存器写。
- `ship_verdict=NOT_SHIPPABLE` 不变。

## 6. 固化

- 新增第 50 个工具 `low-battery-longrun`（台账 board-read）。
- 门禁 §4.93：selftest 17 + 真证据 1 + 负对照 1 = **19 判据**；
  判据总数 2250 → **2269**。门禁核对真证据的 sha_match/nrestarts/误报/health_ok 不变量，防证据篡改假绿。
- Skill `microduck-toolbox` 的 SKILL.md 与 references/tools.md 已同步。
