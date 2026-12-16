# MicroDuck 站立行走准备就绪度判定（2026-12-16）

> 用户"接着做站立行走准备"。本轮产出：一个**离线就绪度判据**，把"准备"和"做成"彻底分开。
> 全程纯离线，零板写零 intent 零 torque 零 HOME 零 0x0B，不占 GPU（A/B 训练在跑）。
> `ship_verdict=NOT_SHIPPABLE` 不变。

> **⚠️ 2026-12-16 晚间订正（一手翻案，优先于本文 §1/§3 的旧快照）**：板当日重新上线并完成只读体检
> （healthy/8.045V/50Hz，证据 `health-20261216-reonline/`）；一手查证确认**本机 EEPROM 早已按 fold
> 校好**（12-02 applied 报告 + 今日 offset 多数一致 + 折叠 raw≈FOLD_TARGETS），**无需再跑 0x0B**。
> 故本文 §1"板当前不可达"、§3"R6 强制下一步 0x0B"是当日早间的历史快照，已过时：
> R6 已订正为"零位已校 ⇒ 必做前置=平地放手站稳 SOP（上力回 HOME），不写 EEPROM"，
> 新增外部输入 `--eeprom-fold-calibrated`（未提供则 UNVERIFIED，不猜）。自检 8/8、真判
> `READY_FOR_ON_SITE`（到场场景）通过，证据 `stand-walk-prep-20261216/`。
> **现场执行以 `docs/active/microduck-站立行走现场速查卡-2026-12-16.md` 为准。**

> **⚠️ 2026-12-16 19:30 收口（用户"做好准备"）**：
> 1. **证据口径回退已修**：全量门禁 `selftest_all.sh §4.161` 原调用就绪度判据时漏传
>    `--eeprom-fold-calibrated true`，每次重跑都把 `.workbuddy/evidence/stand-walk-readiness-20261216.json`
>    覆盖成 `UNVERIFIED + 0x0B 零位重校` 旧口径。已补传该参数并加防回退断言
>    （必须 `zero_write_needed=false`、`mandatory_order` 含"平地放手站稳SOP"、不得出现"0x0B 零位重校"）。
>    重跑后 R6=PASS、`zero_write_needed=false`、无 0x0B 残留；到场场景证据仍为
>    `stand-walk-prep-20261216/readiness-onsite-true.json`（`READY_FOR_ON_SITE`）。
> 2. **当前只读体检**（`health-20261216-1925-recheck/cli-health.json`，零写板）：
>    `healthy=true`、50.1Hz、bus ok、imu ready、robotd/configd/btd/padd/tofd 全 active。
>    **电压 7.66V(66%)**，较 18:32 的 8.06V(91%) 一小时降 0.4V——仍在 ≥7.2V 站立门槛内，
>    但已走低；站立/走路属大电流动作，到场先复测电压，低于 7.2V 先充电再做，不得以余量硬上。
> 3. 物理动作仍全部待现场人拍板，AI 零写板零 intent 零 torque 零 HOME 零 0x0B 不变。
> 4. **急停口径按一手 cheatsheet:543-546,571 补全**（速查卡 §4/§6）：没有 stop 键，第一手段是
>    松开摇杆/停 intent 让 deadman 停策略；受控退出 Start 按住 1.5s（脚本等价 `enable --off`）；
>    Select 松开 2–4s = `robot.rest`、按住 4s = 关机；`relax --yes` 会切电源使鸭倒下，仅在人扶住时用。
>    接管即摔优先查 IMU 零点而非模型。纯文档订正，不碰板。

## 1. 当前一手事实

- 板 `192.168.50.216` ping 3/3 全丢（100% 丢包），与 2026-12-15 13:5x 那次一致——**板当前不可达**。
- 三项物理动作（#273 头部/双腿安全门、#331 零位重校 HOME+0x0B、#332 走路非 limp 录帧）状态卡（12-15）为 READY-FOR-ON-SITE，但**全部需现场人执行**：0x0B 断电回读会断 SSH、走路要人扶机推摇杆、零位要人摆官方 fold 姿。远程不可做。
- 工具链健康：`md_stand_walk.py SELFTEST 30/30`、`md_calib_forensics.py --selfcheck 18/18` 全绿。
- 强制顺序仍有效：`3) 0x0B 零位重校 → 2) 走路录帧 → 1) 低压听感（可独立）`。

## 2. 本轮增量：就绪度判据

工具：`.workbuddy/scripts/microduck-stable-motion/md_stand_walk_readiness_20261216.py`

回答的问题不是"鸭子能不能站/走"（那是物理判据的事），而是"**在约人到现场之前，软件/工具/证据这一侧到底准备好没有，缺哪一项**"。

六项判据（全部从一手文件存在性 / 证据字段 / 快速自检真实退出码派生）：

| 项 | 判据 | 当前值 |
|---|---|---|
| R1 | SSOT 执行单齐备（状态卡/零位执行单/三项现场执行单/站立迈步作业单） | PASS 4/4 |
| R2 | 工具链就位（0x0B/fold/verify_five/标定取证/preflight/录帧/判定等 14 件） | PASS 14/14 |
| R3 | 判据自检健康（自包含重跑 md_stand_walk SELFTEST + calib_forensics selfcheck） | PASS |
| R4 | 状态卡与板可达外部输入一致（板可达性取当前只读探针，状态卡只作导航） | PASS |
| R5 | 证据新鲜度（最近板侧只读体检证据天数，默认 ≤2 天） | 见证据 |
| R6 | 零位状态诚实（homed=false / policy=false ⇒ 强制下一步 0x0B，不许跳过） | PASS |

- **自检 8/8 ALL_PASS**（含负对照：空根必 NOT_READY、`can_claim` 恒 false、板状态未知不冒充 READY、新鲜度 limit=-1 必 FAIL）。
- **真判 `OFFLINE_READY_BOARD_UNREACHABLE`**：软件/工具/证据侧就绪，但板不可达，不冒充 `READY_FOR_ON_SITE`。证据 `.workbuddy/evidence/stand-walk-readiness-20261216.json`。

## 3. 诚实边界（关键）

- `can_claim_physical / can_claim_zero_calibrated / can_claim_stands / can_claim_walks` **恒 false**。
- `READY_FOR_ON_SITE` 只说明软件侧就绪、可约人按执行单做；**通过 ≠ 零位已校 ≠ 站得稳 ≠ 走得动**。
- 板可达性、homed、policy_enabled、样机指纹是调用方从当前只读探针传入的外部事实；缺任一 ⇒ 对应项 UNVERIFIED，不假判 READY。
- 三项物理效果（避障/跟随/直立走/低压听感）仍全部 UNVERIFIED。
- 全程不碰训练、不抢 GPU；heading A/B 训练与训后 P3 门禁排队（Task#415 / `run_heading_ab_gate_20261216.sh`）按原计划独立进行。

## 4. 六形态接入

- 台账 `tool-registry.json`：tools 124→125，criteria 4074→4088，新增 `stand-walk-readiness-20261216`。
- 门禁 `selftest_all.sh`：tools 计数断言 124→125，新增 §4.161（selftest 8 + 真判 6 = 14）。
- CLI `md_toolbox.py` 66/66、MCP `mcp_server.py` 45/45 自检数不变（框架自检自测框架本身）。
- 用户级 Skill：`microduck-toolbox/SKILL.md`（描述计数 125、触发词、工具说明）与 `references/tools.md`（条目 + 计数）。
- SSOT：本文档。
