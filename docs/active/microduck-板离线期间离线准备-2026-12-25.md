# 板离线期间的离线准备（2026-12-25 18:2x）

> 触发：板 `192.168.50.216` 17:54 SSH 超时（17:24 7.43 V → 耗尽掉电），18:2x `TCP:22` 仍 `OFFLINE`；S3v9 `ANrixL` 后台训练中（18:31 ETA `01:45:10`）。
> 本轮**零板写、零 GPU 占用、零 intent**，只把板回来后要用的工具与判据全部离线备好并自检全绿。
> 边界不变：`autonomous=false`、`ship_verdict=NOT_SHIPPABLE`。

## 1. 离线已备工具（全部 `--selftest` 全绿）

| 工具 | 自检 | 作用 | sha16 |
|---|---|---|---|
| `.workbuddy/evidence/_ssh_helper/md_power_blackbox.py` | 14/14 | 板端只读黑匣子：10 Hz `robot.subscribe` 姿态/关节 + 1 Hz `robot.health` EMA 电压/温度/看门狗，1 Hz fsync 写 `/var/log/md-power-blackbox/frames.jsonl` 和 `last_boot.json`，掉电无关机过程也能留最后点 | `8c1ac1b1` |
| `.workbuddy/evidence/_ssh_helper/md-power-blackbox.service` | unit 校验 | `User=root`（写 `/var/log`），`Restart=always`，`Wants=robotd.service` | `b42d51f1` |
| `.workbuddy/evidence/_ssh_helper/md_power_blackbox_deploy.py` | 1/1 | staged 上传→板端 `py_compile`+自检硬中止→备份→原子替换→unit install→显式 `restart`→sha 回读→`--once --dry-run`；失败回滚 | — |
| `.workbuddy/evidence/_ssh_helper/md_board_rejoin.py` | 12/12 | 板回来后一条命令只读体检：TCP22→autonomy off→`robotd` exe/disk sha=control.69 `4d318e58…`→8 服务→health 电压/温度→guard `IDLE`→MOUNT 闸门 `--check --json`→intent 日志→黑匣子 `last_boot`，全部 fail-closed，证据落 `board_rejoin_<ts>.json` | — |
| `.workbuddy/evidence/_ssh_helper/md_s3v9_verdict.py` | 7/7 | S3v9 训练完成后一键官方完整 v8 gate：S3V8 vs S3v9 同仪器 `velstand_bench --only rise` + `md_handoff_gate.py --handoff-s 2.0`，出 `s3v9_verdict.json`（仅仿真侧） | — |

命令：
```bash
PY=microduck-software/.venv-mjlab/Scripts/python.exe
H=.workbuddy/evidence/_ssh_helper
"$PY" $H/md_power_blackbox.py --selftest
"$PY" $H/md_power_blackbox_deploy.py --selftest
"$PY" $H/md_board_rejoin.py --selftest
"$PY" $H/md_s3v9_verdict.py --selftest
```

## 2. 关键一手事实：黑匣子能测什么、不能测什么

- 血缘 `replica/docs/HD1910-20261013-夜-掉电-舵机D与蹭地.md §2`：走路/起身电流冲击致整机掉电，新卡舵机端最后约 **3.9 V**；旧卡最后一次 health 点 **7.33 V**，0.5–1 s 采样且平滑，几十毫秒跌落看不到。对策＝高倍率电池或 10 A 电源、16–18 AWG 短粗线 + XT30/XT60、输入端并 **1000–2200 µF**、主板 USB-C 独立供电做 A/B 对照（HAT 有 LM5050 理想二极管）。
- 本板 control.69 一手：`ft1910/robotd/src/main.rs:105,114-119,2862,4031-4041` + `ft1910/duck-control/src/io.rs:84-86`——机器人**只有一路电池测量**（15 舵机平均供电电压），每 `RATE_WINDOW=1 s` 刷新一次，经 `BATTERY_EMA_ALPHA=0.1` 平滑（~10 s EMA），HAT 上无 fuel gauge。
- **因此黑匣子明确不能分辨几十 ms 塌压**。它记录的是「状态/关节/姿态 10 Hz + EMA 电压 1 Hz + 掉电前最后点」；要真正测毫秒跌落，须 robotd 侧 raw 电压导出（重编译刷板）或外部 ADC/示波器同时看 `BATT_IN / 5V_PRE_IDEAL / 主板 5V`。自检 `declares_ema_resolution_limit` 把该边界写死。

## 3. 板回来后的执行顺序（不自动执行）

1. **先恢复稳定供电**：插电/换 10 A 电源，按血缘 §2 检查短线与电容。未插电前不做降压试验——试验本身会诱发塌压。
2. **`"$PY" $H/md_board_rejoin.py`**：看 `READY` 还是 `FAIL_CLOSED`。若 `robotd_sha_match` 失败立即停；若 `mount_gate_ok=false` 且 `ROBOTD_RESTARTED`，先核对 `exe_sha==disk_sha==4d318e58…` 再 `md_mount_resign.py --apply`，并显式 `systemctl restart md-perception-intent.service`（错误100：`enable --now` 不重启 active 服务）。
3. **上黑匣子**：`"$PY" $H/md_power_blackbox_deploy.py --apply`，确认 `active`、sha 回读与 `--once --dry-run` 通过，之后每次上力/起身动作前后都能读 `last_boot.json` 与 `frames.jsonl`。
4. **受控动作序列**（当前均**未执行**）：`md_auto_bringup.py` 扶正 → S4c 真蹲下坐姿卸力 → HD-1910 sitstand 定版后起身 N≥10 与坐后倒 v3 探针；软预警期间 `md_auto_bringup.py` 禁上力。
5. **S3v9 判决**：训练 state 到 `PHASE_DONE` 后跑 `"$PY" $H/md_s3v9_verdict.py --run`；未定版前不刷 sitstand、不开 `autonomous`。

## 4. 供电对照试验卡（待稳定供电后逐组记录）

| 组 | 条件 | 采什么 | 判据 |
|---|---|---|---|
| A 基线 | 当前供电 + 黑匣子 | 静置 5 min 电压曲线、最低 EMA、最高电机温度 | 建立 7.20 V 触发线前基线 |
| B 负载 | 受控扶正 / 起身 N=1（守护在线） | 每秒 `frames.jsonl` + `last_boot.json`，看是否出现 `EMA_VOLTS_STEP_DROP`/`SAG` | 确认守护不误触发、不掉电 |
| C 降压 | 可控电源逐档 7.60→7.35→7.20→7.10 V，每档 ≥5 s | `md_safety_guard.json` 是否 3 s 去抖后 `SAFETY_LOCKED`、坐姿卸力 tilt/膝角、是否 `SAFETY_SIT_TIMEOUT` | 验证 7.20 V 阈值（当前仍是**推断**） |
| D 分离 | 主板 USB-C 独立供电（断电前先确认 HAT LM5050 设计） | 与 B 组同动作对比掉电是否消失 | 区分「主电源塌」与「HAT→主板 5 V 弱」 |

> CPU 热降级 `CPU_DEGRADE_C=85.0` 对齐血缘散热实测（无散热片 76.25→73.33 °C、被动热控 75/85 °C）的 75 °C 提前建议**未改进役脚本**，待板在线采真实温升曲线后单变量定；充电识别无一手引脚依据，继续不做。

## 5. 登记新错

错误 138：按 `sitstand_bench` 指标行格式解析 `velstand_bench --only rise` 表致自检先红；一手 `velstand_bench.py:288-299,341-342`（行=6 家族、列=策略、单元格内联 `rec=.. never_rose=..`），已写入 `docs/active/microduck-一手查证防错规范-犯错复盘-2026-12-20.md`。
