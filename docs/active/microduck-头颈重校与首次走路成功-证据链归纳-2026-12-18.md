# MicroDuck 头颈零位重校 → 本机首次走路成功（证据链归纳）

> 生成：2026-12-18 08:3x。用途：把 12-17 晚散在 5 份 evidence JSON + 当日日志 + SKILL prose 的一条完整因果链，归纳成一篇 SSOT 一手文档，AI 查"头抬不起来/走路为什么摔倒/走成功了吗/30 号舵机"直接读这一篇，不用翻日志或 90KB SKILL。
> 铁律：`UNVERIFIED≠PASS` / `accepted≠物理动作` / `船级判定 NOT_SHIPPABLE`。本轮**物理动作全部现场扶机、用户逐项拍板**；判据/文档/台账固化本身离线只读。
> 归类：这是**里程碑归纳文档**，不是新增判据。判据本体见 `.workbuddy/scripts/microduck-toolbox/md_headneck_walk_milestone_judge.py`（台账 id `headneck-walk-milestone`）。

## 0. 一句话结论

本机**首次真正走起来了**。根因不是常见的"头颈 direction 装反"——而是**头颈零位/offset 历史错乱**（id30 offset 878、id31 offset 1678，非 0x0B 重校后的 ~0），导致 HOME +20° 的目标角算错、头物理下垂抬不起来；policy 观测到错误的头姿，起身和走路都收敛到同一 `gz≈−0.55`（约 56°）无法扶正。对 id30/31 单独 0x0B 重校到 raw2048(=0°) 后，头平滑抬到 +20°、mje 116.76°→3.53°，走路一次成功（enable 不倒、vx=0.15 迈步、stop 回正）。

## 1. 证据链（四份一手 JSON，顺序即因果）

| # | 证据（`.workbuddy/evidence/deploy-prep-20261217/`） | 一手事实 | verdict |
|---|---|---|---|
| 1 | `head-servo-register-truth-20261217.json` | 停 robotd 独占串口直读：id30 pos 1910–1989(−12~−5°)、goal 2276(+20°)、**offset 878**；id31 pos 1830–2013、**offset 1678**；torque=0。而 `busStatus` 报 id30 raw2310(+23°)——**stale/held 目标，非物理位置，不可作零位判据** | 曝光零位错乱；`why_NO_BLIND_APPLY`：按下垂 pos 1910 算"前扳 20°"会得到 raw1682(−32°) 过度低头 |
| 2 | `headneck-rezero-0x0b-applied-20261217.json` | `md_rezero_headneck.py`（只校 id30/31，复用 `md_rezero_0x0b` core，不碰其他 13 关节）：原子 stop→torque-off 回读→负控(ID99 无应答)→0x0B 校成 2048→goal 写回当前位置防猛甩→start。before off 878/1678 → **after off 692/1460**，pos 1862/1830→**2048** | `APPLY_PASS` |
| 3 | `headneck-rezero-verify-pass-20261217.json` | 现场扶机 `robot.init`：头颈 raw 2048→2179(+11.5°)→2256→**2268(+19.3°)** / id31→**2288(+21.1°)**，平滑无打滑；mje **116.76→3.53°**、ready True、姿态 g[+0.08,+0.05,−1.00] ok held | `HEAD_LIFT_FIXED` |
| 4 | `walk-success-after-head-rezero-20261217.json` | 同基准 `enable_on`→policy=walk **不倒**（对比重校前 1s 就掉到 −0.57）→`move vx=0.15` 正常步态摆动 gz −0.86/−0.96、ok→`stop` 回正 g[−0.01,−0.04,−1.00]。healthy 50Hz、bus ok、电 7.34V(46%) | `WALK_SUCCESS`（milestone） |

提交：`7c8162e`（0x0B apply）→ `540e621`（verify）→ `a13406f`（walk milestone）。

## 2. 关键一手换算与踩坑（给 AI 直接答）

- **方向契约**：`raw = zero_raw + direction × angle × 4096/360`；头颈 direction=+1，raw 增大=抬头；HOME +20° 对应 raw≈2276。抬头 +20° = +228 步，往前低头 = raw 减小。源码一手 `feetech_commissioning.rs:375`。
- **direction 改反假设已证伪**：`headneck-direction-verdict-20261217.json` 用 `busStatus` 换算 id30/31 rad 与契约 +20° 自洽，direction=+1 正确，不需回滚。真正问题是 offset/零位错乱，不是符号。
- **busStatus 对头位置不可信**：报的是 stale/held 目标（raw2310）而非物理位置（直读 1910–1989）。头基准必须停服独占串口直读 `REG_POS/GOAL/OFFSET/TORQUE`。
- **串口独占**：robotd `Restart=always`/`RestartUSec=2s`，运行中探测会 corrupt 其 bus（曾见 `Sync Read checksum error missing IDs 24/32/33`）。所有直读/重校必须在原子 stop→read/apply→start 窗口内完成。
- **HOLDING 与 sudo 口令竞争**：`--hold-confirm HOLDING` 用参数传，stdin 留给 `sudo -S`；早期用 stdin 管道导致脚本读到口令、错误堆栈泄露口令、APPLY 未执行（未写 EEPROM）。口令不进 argv/log。
- **0x0B 后 mje=116° 是预期中间态**：头颈从 +20° goal 变 0°、其他 13 关节未动、未上力；不要误判失败，torque-on + init ramp 后收敛到 3.53°。

## 3. 起身（stand_test）为什么没站起——独立支线，别和走路混

- 装了同源独立起身网络 `firmware/policies/stand/policy.onnx`（sha a481d9f2，manifest standup-teacher/entry_pose=fallen/target_fw=0.15.1），加 `stand_test` skill（duration 先 5s 后 9s、unwind_s=0.5、per-skill action_scale=1.0），`robot.do{skill:'stand_test'}` 走 LB 倒地门 `recovery_refusal`（fallen=true 放行，不看 homed/直立）真实驱动身体——**缺口闭环、真物理动作，非零 no-op**。
- 但三次实测（侧躺 5s / 侧躺 9s / 仰躺）都收敛到同一 `gz≈−0.55`（~56°）平台，duration 9s 后整整 8 秒卡住 ⇒ **时长不是瓶颈、起点姿态不是瓶颈**，起身网络稳态平衡点撑不到直立 −1。
- 当时归因为"起点超网络覆盖 / 头基准坏的下游后果"。头颈重校后**基准已干净，起身尚未重测**——这是明天第一优先（预期优于 −0.56，但未验证，不假判）。

## 4. 仍未闭环（诚实边界）

- **0x0B 断电持久性未验**：目前只证"daemon 重启后保持"，未做断电 10s 回读 offset（EEPROM durability）。
- **走路位移/步态质量未测**：无 odom 读，现场目测"走了多远"待用户确认；有一次瞬时 fallen 越阈（22:22:35 gz=−0.155）随即恢复，非旧持续挣扎循环。
- **手柄 deadman 未闭环**：`pad none paired`；走路速度是 RPC 给的（`robot.move`），手柄路径未验。
- **起身重测未做**：见 §3。
- **电量 7.34V(46%)** 偏低，继续真机前建议充电。
- **训练 #313/#520 补 seed**：用户明确"先做真机，训练明天做"，本轮未启动，GPU 空闲。
- 因此 `ship_verdict=NOT_SHIPPABLE` 维持。

## 5. 判据与 AI 省 token 入口

- 判据：`md_headneck_walk_milestone_judge.py --selftest`（9/9）与真判（无参数打印 verdict），核对四份 JSON 的链完整/数值自洽/顺序/诚实边界，7 个改坏负对照全红。
- CLI/MCP：`md_toolbox.py --find "头颈 重校 走路" --json` → `--describe headneck-walk-milestone --brief`（台账新条目）。
- 现场脚本（写板类，不进只读 MCP）：`_ssh_helper/md_rezero_headneck.py`（重校，支持 `--rollback`）、`md_tune_stand_duration.py`（duration 5→9）、`md_install_stand_test.py`（装起身 skill）、`md_rpc_probe.py`（`init/enable_on/move/stop/do_stand/head` 等触发）。
- 触发词：头抬不起来 / 30 号舵机后仰 / 头颈零位 / 0x0B 重校 / 走路为什么摔倒 / 走几步试试 / 走成功了吗 / 能走多远 / stand_test 起身。
