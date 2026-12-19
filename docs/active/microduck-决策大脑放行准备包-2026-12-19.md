# 决策大脑：代码就绪确认 + 现场放行准备包（2026-12-19）

## 0. 结论先行：不用移植，卡在放行

用户要求"决策大脑组件移植 + 物理门放行"。一手核查订正：**移植在代码层面已完成，
无需重做**。真正缺的是现场放行（enable 常驻 + socket + 物理门）。

`ship_verdict=NOT_SHIPPABLE` 不变；本包是准备文档，不刷板、不 enable、不下发开开关。

## 1. 口径订正：大脑不是"不存在"，是独立进程 + idle

12-16 判据 `md_autonomy_readiness_judge_20261216.py` 的 `BRAIN_MISSING`
说的是"**daemon 里**没有 autonomous.rs"——这是官方设计使然：大脑是以**独立 autod 进程**
运行的 intent client（`brain.rs:1-8` 注释："An intent client like padd, and no more privileged…
Pure decision-making: it never touches a socket"），不是嵌进 robotd。该判据口径**仍成立**，
不改判据真值（改=事后翻绿红线）。

"自主决策不可用"的真因不是缺代码，而是 §3 三项现场缺口。

## 2. 代码就绪证据（本地一手，非推演）

| 组件 | 状态 | 证据 |
|---|---|---|
| 大脑源码 | 完整 | `.upstream/official-autod-main/src/brain.rs` 2778 行，`pub enum State` 16 状态、`Brain::step()`、`impl Brain`；同目录 `getup.rs`/`main.rs`(50KB)/`map.rs`/`obstacle.rs` |
| B 补丁（robotd v60 autonomous 语义） | **已刷板并验证** | robotd sha `9435cb3a…`，autonomous 三处探针全过（`b-flash-board-verdict-20261217.json`）；回滚基线 `db940b6a…` |
| C 产物（autod 二进制） | **已持久化到板** | `/opt/robot/autod/autod` sha `5cdbaf25…` + service.template + README（`c-autod-board-deploy-20261217.json`）；前台 idle 短跑 rc=124 正常终止、零 intent |
| 板上 autod 实读（12-18） | active+enabled 但 **idle** | `/opt/robot/autod/autod --autonomous-source board`，build 0.24.2，日志"the duck on its own is off — idle" |

判据工具自检：readiness 7/7、state-feasibility 13/13 ALL_PASS（本包未改工具）。

## 3. 真正卡的三项现场缺口（按序，硬依赖）

| # | 缺口 | 性质 | 现场动作 |
|---|---|---|---|
| 1 | autod 未 enable 常驻 | 软件部署（不需刷板） | `sudo cp /opt/robot/autod/autod.service.template /etc/systemd/system/autod.service && sudo systemctl daemon-reload && sudo systemctl enable --now autod`；默认 board 模式跟随 robot.mode.autonomous（当前 false→idle） |
| 2 | tofd/mapd socket 缺失 | 硬件/通道 | `/run/tofd/tof.sock`、`/run/mapd/map.sock` 板上实测 ABSENT；autod 避障/建图降级为纯里程计。启用常驻会制造"假就绪" ⇒ 须先恢复 tofd/mapd，或明确接受"纯里程计"降级 |
| 3 | 物理门全 BLOCKED | 现场人拍板 | torque off / homed false / pad none paired / 走路未测 / 零位本机重校；开 autonomous 会触发站立（摔机风险） |

## 4. 现场放行顺序（照做级，须人在场扶机）

1. **前置**：物理门全开（homed、上力、零位本机重校、手柄配对、走路实测非 limp）——见起身重测包。
2. **启用 autod 常驻**（缺口 1 命令）；board 默认模式保持 idle，先确认服务 active、无崩溃。
3. **恢复感知通道**（缺口 2）：确认 tofd/mapd socket 存在且 fresh；否则记录"纯里程计降级"，不宣称避障可用。
4. **下发开开关**（缺口 3，摔机风险）：`robot.autonomous {active:true}` → autod 从 idle 转 switched_on 触发站立；**扶机**，验证站立不摔。
5. **验证换树**：给 odometry goal，确认 cancel + 新 goal 能切换；电量/失联分级降级实测。
6. **任一步摔机/异常**：立即 `robot.autonomous {active:false}` + `systemctl stop autod`，回读 limp/held 态，记录。

## 5. 关键风险与边界

- **版本代差**：autod `API_VERSION=78` vs 板 robotd `API_VERSION=40`；hello 带 `client` 字段被 -32602 拒（api=0 降级，non-fatal，仅影响 head_alpha/takeover 可见性，不误动作）。
- **`local-force` 禁用**：绕过板开关（`--autonomous-source local-force`）在物理门未满足前**禁止**使用，会静默跳过板 autonomous 检查。
- 编译过 ≠ 板上行为正确 ≠ autod 自主决策可用 ≠ 已部署。
- 本包全程只读核查 + 文档，未刷板、未 enable、未下发开开关、零物理动作。
- `can_claim_autonomous` 恒 false 直到现场放行完成；`ship_verdict=NOT_SHIPPABLE` 不变。

## 6. 一手证据索引

- A6 文档：`microduck-A6-autonomous开关硬门-BC双路线-2026-12-17.md`（§7 板上实际执行）
- 三项能力深研：`microduck-三项能力真机部署深研-起身-决策-避障-2026-12-18.md`（§1 板上实读）
- 失效预案：`microduck-三类失效预防预案-站不起来站不稳走路摔倒-2026-12-16.md`（§6）
- 证据 JSON：`b-flash-board-verdict-20261217.json`、`c-autod-board-deploy-20261217.json`、
  `phase0-preflight-20261217.json`、`bc-route-verdict-20261217.json`
