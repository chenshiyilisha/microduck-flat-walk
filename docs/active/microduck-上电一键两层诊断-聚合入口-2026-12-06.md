# MicroDuck 上电一键两层只读诊断（聚合入口）— 2026-12-06

## why
连续多轮上板排障暴露一个重复的 token 黑洞：每轮都要人工跑「网络层分层（ping/TCP/banner/负对照/假 IP）」+「总线层归因（rx_bytes/joints/ticks/healthy）」两套判定，且两判定器各自输出，没有统一入口回答"现在能不能写板 / 下一步测什么"。用户目标是把可固化的形态做成 CLI/Skill 以服务全自动 AI 控制、省 token，因此把两个已有纯判定器聚合成一个命令。

## 先查自己源码（不重复造）
- `md_onboard_runbook.py`：上线五项/ToF/WebRTC 验收编排，假设板已可连，**不含**网络层→总线层的快速两层诊断。
- `md_board_link_diagnose.diag()`：L0 TCP→L1 banner→L2 auth/hostkey→L3 service/bus，吃观测 JSON，纯函数。
- `md_bus_blackout_judge.diag()`：B0 network/SBC→B1 tty→B2 bus→B3 control，吃观测 JSON，纯函数。
- 结论：真缺口是**聚合层**，不是判定逻辑。新工具直接复用两个 `diag()`，判定逻辑单一来源。

## 板复探（本轮实测，18:02–18:05）
| 层 | 判据 | 结果 |
|---|---|---|
| 网络层 | outline 进程退出、`192.168.50.0/24` 走 WLAN、ping 2/2(3–45ms) | 真连通 |
| 网络层 | banner `SSH-2.0-OpenSSH_10.0p2 Debian-7`、假 IP 22 TimeoutError、9999 正确拒绝 | 非代理假 OPEN |
| 总线层 | `phase=waiting_for_bus`、`joints_len=0`、`rx_bytes=0`、`bad_checksums=0` | 整机静默 |
| 控制环 | `startup_failures=859`、`ticks=0`、`healthy=false/degraded=true`、`imu_ready=false` | 从开机就没拿到总线 |

结论：**网络层真恢复，总线层仍静默**（上轮未决项延续，同日间歇性通断），根因 UNVERIFIED（硬件/供电/接线域），需现场断电后量 HAT 输入电压 + DATA/GND 通断。

## 落地：md_board_quick_diag.py
- 吃两份观测 JSON（网络层 + 总线层），调用两个 `diag()`，输出统一 `verdict` + `can_write_low_risk_software` + 两层 next + `ship_verdict`。
- **零连板、零口令、零 intent、零物理动作**；`physical_gate_separate` 恒 True。
- 复用判定逻辑，不重新实现；缺字段/INCONCLUSIVE 一律不放行。

### 归类区分（本轮核心修正）
初版按 `link.verdict != OK ⇒ BOARD_NOT_READY_NETWORK`，真状态"网络通+总线静默"被误报成网络断。根因：board-link 的 **L3_SERVICE_BUS 也吃 bus_fresh**，总线不 fresh 时 L3 FAIL、link verdict 变 BROKEN，但这不是网络链路故障。
修法：`link.broken_layer==L3_SERVICE_BUS && bus.broken_layer==B2_BUS_NO_REPLY ⇒ BOARD_NOT_READY_BUS`；其余 link FAIL 才归 NETWORK。加双向负对照（真证据必归 BUS；banner 改假 OPEN 必归 NETWORK）。

### 过期观测修正
初版默认吃 13:20 代理假 OPEN 的旧观测，结论过期。换 18:05 新鲜观测（网络正常、假 IP 22 timeout、bus 不 fresh）作默认，selftest 加 `pos_real_classified_bus` 锚定正确归类。

## 验证
- 工具自检 `SELFTEST 7/7 ALL_PASS`（含归类分流双向负对照）。
- 真证据 `BOARD_QUICK_DIAG_OK verdict=BOARD_NOT_READY_BUS can_write=False link=BOARD_LINK_BROKEN bus=BUS_BLACKOUT n_pass=10 n_fail=0`。
- CLI 白名单 19→20，`--run board-quick-diag` rc=0；证据校验 `PASS 150 FAIL 0`（30+20×6）。
- 统一门禁 `GATE_RC=0`、`ALL_SELFTESTS_PASS`，工具判据 **1452→1475**（+6 CLI 证据 +17 聚合诊断）。

## 同步
`selftest_all.sh` §4.40/§4.47、`md_audit_cli.py` 白名单、`microduck-audit-cli` Skill 文档、`opensource-contrast-audit` pitfalls §17、`MEMORY.md` §4、当日日志。

## 边界
全程离线、零板写、零 intent；未上扭矩、未写寄存器、未碰 `0x0B`/HOME；`ship_verdict=NOT_SHIPPABLE` 不变。总线静默的现场测量（量电压/通断）需用户物理操作，工具只给 next 指令不代劳。
