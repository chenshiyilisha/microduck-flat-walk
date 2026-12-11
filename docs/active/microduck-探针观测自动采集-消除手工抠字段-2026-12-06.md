# MicroDuck 探针观测自动采集 — 2026-12-06

## why
`md_board_quick_diag` 已经把网络层+总线层聚合成一条只读诊断，但它的两份观测 JSON 一直是**手工从探针 JSON 抠字段**写出来的（rx_bytes/ticks/healthy/startup_failures…）。这有两个反复踩的坑：① 手工抠字段易写错；② 用过期的 13:20 快照当当前观测（上一轮刚踩过"过期不隐藏"）。本轮把"探针 JSON → 观测 JSON"自动化，消除这个环节。

## 板复探（18:19 实测）
- 网络层真连通：ping 2/2 0 丢包、banner 真 `SSH-2.0-OpenSSH_10.0p2 Debian-7`、假 IP(192.168.50.254/10.255.255.1) 22 TimeoutError、9999 正确拒绝。
- 总线仍静默：`phase=waiting_for_bus`、`joints_len=0`、`rx_bytes=0`、`bad_checksums=0`、`healthy=false`、`ticks=0`、`imu_ready=false`。
- **新量化信号**：`startup_failures` 106→859→**1814** 持续攀升（三次快照），说明 robotd 反复重试启动、始终拿不到总线——把"总线静默持续性"从定性变成定量，根因仍 UNVERIFIED（硬件/供电/接线域），需现场断电量 HAT 输入电压 + DATA/GND 通断。

## 落地：md_board_obs_collect.py（离线、零板写、零口令）
- 从在线探针 JSON 自动提取：`rx_bytes`/`bad_checksums`/`joints_len`/`healthy`/`ticks`/`startup_failures`/`phase`/`imu_ready`/`all_joints_fresh`，以及 `captured_at_utc`（**取探针自身采集时间，不是运行时刻**，杜绝过期不隐藏）。
- 网络字段显式映射注入（不伪造）：`banner`→`ssh_banner_ok`、`ping_loss_pct==0`→`ping_ok`、`services_active`→`robotd_active`、tty 探针 `dev_ttyS2.rc==0`→`ttyS2_present`；无真实来源一律留 None（Absent≠evidence）。
- 输出两份观测 JSON 供一键诊断消费；`--audit-out` 输出合规证据（verdict/n_pass/n_fail/checks）。

## 三处真 bug（全由负对照自检抓到）
1. 探针字段 `collected_at_utc` 误写成 `captured_at_utc` ⇒ KeyError，自检立刻红。
2. board-link 观测字段 ≠ bus 判定器字段，初版直接同名搬运 ⇒ 四字段全 None ⇒ 串联诊断假红成 `BOARD_NOT_READY_NETWORK/BUS_LAYER_FAIL`。改成显式映射函数 + 双向负对照（假 banner 不得映射 True、无 tty 探针保持 None）。
3. 采集输出是观测 JSON，无 verdict/checks ⇒ CLI `--verify-evidence` FAIL。加独立 `--audit-out` 输出合规结构（复用 selftest checks 生成函数），CLI 证据指向它。

## 验证
- 采集器自检 `SELFTEST 14/14 ALL_PASS`；真采集 `rx=0 crc=0 joints=0 healthy=False ticks=0 startup_failures=1814`，`captured_at_utc=2026-12-06T10:19:58+00:00`（探针自身时间）。
- 串联一键诊断：`BOARD_QUICK_DIAG_OK verdict=BOARD_NOT_READY_BUS can_write=False link=BOARD_LINK_BROKEN bus=BUS_BLACKOUT n_pass=10 n_fail=0`。
- CLI 白名单 20→21，`--run board-obs-collect` rc=0；证据校验 `PASS 156 FAIL 0`（30+21×6）。
- 门禁 `GATE_RC=0`、`ALL_SELFTESTS_PASS`，判据 **1475→1509**（+6 CLI 证据 +28 采集器）。4.40 段开头加刷新证据步骤，保证从干净状态 verify 也能过。

## 同步
`selftest_all.sh` §4.40/§4.48、`md_audit_cli.py`、CLI Skill 文档、`opensource-contrast-audit` pitfalls §18、`MEMORY.md` §4（含 startup_failures 量化信号）、当日日志。

## 补充（18:47）溯源与缺失字段一致性修正
- 新鲜板证：上板只读探针 `online-probe-20261206-1835.json` 成功（`HOSTKEY MATCH`），`phase=waiting_for_bus`、`rx_bytes=0`、`bad_checksums=0`、`joints=[]`、`ticks=0`、`healthy=false`、`startup_failures=3007`（106→859→1814→3007，持续攀升）；网络层 ping 0 丢包、banner 真、假 IP 22 timeout、9999 拒绝。
- **真缺口 1**：`collect_bus()` 把 `source_probe` 硬编码为默认旧快照名；用新探针跑仍标旧名，属于「数据新、标签旧」的假溯源。**修法**：`collect_bus(probe, probe_name)` 由 `main()` 传 `Path(--probe).name`；负对照注入 `online-probe-CONTRACT-CONTROL.json` 断言不被默认名覆盖。
- **真缺口 2**：`joints` 缺失被 `else 0` 写成实测零，违反本工具自己的 Absent≠evidence；且不区分「缺失」与「确认为空列表」。**修法**：只有 `isinstance(joints, list)` 才 `len()`，缺失/None 留 None；新增空列表才是 0 的正向判据与缺失留 None 的负对照。
- **跨工具语义漂移**：自动采集器合规留 `any_joint_reply=None`，但 `md_bus_blackout_judge.run()` 的 `no_joint_reply` 判据写死 `is False`，使新鲜观测 `n_fail=1`（诊断结论仍对）。**修法**：与 `diag()` 对齐为 `is not True and joints_len==0 and rx_bytes==0`，加双向负对照（None 全绿、显式 True 必红）。
- 验证：采集器 `SELFTEST 16/16`、总线判定器 `SELFTEST 10/10`；新证据串联 `OBS_COLLECT_OK ... startup_failures=3007 source=online-probe-20261206-1835.json`、`BUS_BLACKOUT_JUDGE_OK ... n_pass=15 n_fail=0`、`BOARD_QUICK_DIAG_OK verdict=BOARD_NOT_READY_BUS can_write=False n_pass=10 n_fail=0`。CLI 自检 30/30、证据校验仍 `PASS 156 FAIL 0`（总数=30+21×6，与单项 n_pass 无关）。门禁 §4.46 23→25、§4.48 28→32，全量 **1509→1515**。

## 边界
全程离线、零板写、零 intent；未上扭矩/未写寄存器/未碰 `0x0B`/HOME；`ship_verdict=NOT_SHIPPABLE` 不变。总线静默的现场测量需用户物理操作（断电量电压/通断），工具只给 next 指令。本轮唯一板上动作仍为零：只做了只读 SSH 探针与本地/板上观测采集；未修串口、未重启服务、未改配置。
