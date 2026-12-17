# MicroDuck 一次连板照做 · 合并执行单（2026-12-17）

> **用途**：把散在 4 份文档里的 A6 抓帧 / A7 配对 / 走路 / 强推 合并成一份，连一次板从体检做到所有能做的门。
> **零连板写成**：全部命令路径/脚本/venv 已逐一核实存在；判据离线自检全绿；本单不含任何未核实路径。
> **铁律**：站立/走路/推/写 intent 需现场有人扶机 + 独立拍板；`ship_verdict=NOT_SHIPPABLE` 直到全门通过。
> **口令**：SSH 口令只经环境变量/askpass 传，**不写进任何命令、日志、本文档**（`Hejihai@…` 已固化在 `_ssh_helper/askpass.sh`，无需手输）。
> **强制顺序**（`physical-sequence-20261216` 判据锁定）：`0x0B 零位回读 → 走路 → 低压`；**零位已 fold 校好，禁止重跑 0x0B/写 EEPROM**。

## 0. 结论先行 + 本单能覆盖什么

连一次板，按顺序做这些（哪些能做取决于现场条件，任一硬门不过就停在那）：

| 门 | 本单章节 | 风险 | 能否本次做完 |
|---|---|---|---|
| 门0 只读体检 | §1 | 零 | ✅ 一定做 |
| A6 抓帧（只读补唯一真门） | §2 | 零 | ✅ 一定做 |
| A7 手柄配对 | §3 | 低（配置态） | ⚠️ 需现场有兼容手柄；无则走路阶段 C BLOCKED |
| 站立 SOP | §4 | 中（上力，人扶） | ✅ 人扶即可 |
| 走路 A/B/C + 定向推/强推 | §5 | 高（动态，人扶+拍板） | ⚠️ **手柄未配对则阶段 C 与走路 BLOCKED** |
| A1 头向探针 / A2 obs / A3 ToF | §6 | 中（intent/标定） | ⚠️ A1 需独立授权；A2/A3 只读/标定 |
| autod 移植 | §7 | 高 | ❌ 门1+2 全过才启动，本次通常不做 |

**关键依赖**：`robotctl pad status` 出现 `pad <name> paired` 且 `padd active` 是走路阶段 C 的硬前置；12-13 板证 `pad none paired`，若现场仍如此，走路/强推本次做不了，其余照做。

统一变量（每个 shell 开头设一次）：

```bash
ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
PYV="$ROOT/.workbuddy/.venv-paramiko/Scripts/python.exe"   # 连板脚本用（含 paramiko）
PYM="$ROOT/microduck-software/.venv-mjlab/Scripts/python.exe" # 离线判据用
SSH="$ROOT/.workbuddy/evidence/_ssh_helper/mdssh.sh"        # 非交互 SSH helper（askpass 自动口令）
```

---

## §1 门0 · 到板只读体检（零风险，不需拍板）

**做什么**：确认板在线、健康、电压够、手柄状态。任一不过→停，记 BLOCKED，不做物理动作。

**命令**：

```bash
cd "$ROOT"
ping -n 4 192.168.50.216
bash "$SSH" 'date "+%F %T"; systemctl is-active robotd tofd padd; robotctl health --json; robotctl pad status' 2>&1 | head -100
```

**预期**：ping 4/4；`robotd/tofd/padd active`；`healthy=true`、50Hz、bus ok、imu ready；电压 **≥7.2V**（12-16 实测 7.66V 且掉得快）；`pad <name> paired`。

**怎么验证 / 判据**：
- `robotctl health --json` **退出码非 0 直接 BLOCKED**（借鉴固化 G3，不看内容不二次解释）。
- 电压 <7.2V → 先充电，不用余量硬上大电流动作。
- `pad none paired` → 手柄未配，§5 走路 BLOCKED，转 §3 配对。
- 板 IP 曾变 `192.168.0.11`，ping 不通先确认现场 IP；SSH 不通先查 `Connection reset`（历史无线状态）。

---

## §2 A6 抓帧 · 补唯一真门（零风险，随时可做，只读）

**做什么**：抓一帧 `robot.subscribe` 推送，核 13 类字段齐全度——这是 A6 门从"方法错配"修正后剩下的**唯一真门**。

**命令**：

```bash
# 抓帧（只读白名单 robotctl monitor --json；口令经环境变量，不落盘）
printf '<板SSH口令>\n' | MD_SSH_PASS="$(cat)" MD_HOST=192.168.50.216 \
  "$PYM" "$ROOT/.workbuddy/scripts/microduck-live-monitor/md_record_robotd.py" \
  record --name a6-subscribe --seconds 8

# 喂判据（离线；从 ndjson 取首帧）
head -1 "$ROOT/.workbuddy/evidence/a6-subscribe/a6-subscribe.ndjson" > /tmp/a6_frame.json
"$PYM" -u "$ROOT/.workbuddy/scripts/microduck-stable-motion/md_a6_subscribe_contract_judge.py" \
  --frame /tmp/a6_frame.json \
  --out "$ROOT/.workbuddy/evidence/deploy-prep-20261217/a6-frame-verdict.json"
```

> 若 `md_record_robotd.py` 因指纹锚/paramiko 连不上：直接 SSH 上板 `timeout 8 robotctl monitor --json`，输出落盘任意 `.ndjson`，格式一致判据都吃。

**预期**：产物 `a6-subscribe.ndjson/.health.json/.meta.json` 三件。

**怎么验证 / 判读**（四档）：

| verdict | 含义 | 动作 |
|---|---|---|
| `A6_FIELDS_COMPLETE` | 13 类字段齐全，**A6 门通过** | 记证据，继续 §7 前置 |
| `A6_FIELDS_INCOMPLETE` | 看 `field_completeness.missing` | `autonomous/hearing/laser/soccer/source` 历史帧从未出现→若仍缺是**真缺**（固件不带字段），非误判 |
| `A6_PREMISE_MISMATCH_UNVERIFIED` | 没喂到帧 | 回上面抓帧 |
| `A6_STREAM_ABSENT_HARD_BLOCK` | 连流都没有 | 原硬门成立，回报 |

> 判据已加 `FIELD_ALIASES` 兼容真实帧三形态（`state.*` / `params.*` / monitor 顶层 `safety.*`+`move.*`），20/20 自检含 3 真实帧回归，不会把存在的 `limited_by` 误判缺失。
> 详版：`docs/active/microduck-A6现场抓帧操作卡-subscribe流字段核对-2026-12-17.md`

---

## §3 A7 手柄配对（仅门0 `pad none paired` 时做）

**做什么**：配一个兼容手柄给走路阶段 C 提供速度来源。**padd active ≠ 已配对**；配对归 `configd`（需 active）。

**命令**：

```bash
bash "$SSH" 'systemctl is-active configd; robotctl pad --help 2>&1 | head -40; robotctl pad status; ls /dev/input/event* 2>/dev/null' 2>&1 | head -80
```

**预期**：本地 fanhao 版 `robotctl` 先 `pad --help` 核对有无 `pair` 子命令（别照搬官方 CLI）。

**怎么验证**：
- 优先 **Xbox 兼容手柄**（官方教程路径），别赌 PS5 原生（本地 `CONFIG_HID_PLAYSTATION` 未编译）。
- Xbox BLE 需 **xpadneo** 驱动，否则「`Connected: yes` 但无 `/dev/input/event*`、padd 无输入」。
- 配对后双验：`robotctl pad status` 出现 `pad <name> paired` **且** `ls /dev/input/event*` 多出新节点。
- 配不上 → §5 走路阶段 C 记 BLOCKED，本单其余照做。

---

## §4 站立 SOP（人扶，物理上力）

**做什么**：平地放手站稳，交策略前把姿态摆到 `HOME_READY_NOT_ENABLED`。**不要重跑 0x0B、不要写 EEPROM**。

**命令**（真实脚本路径 `.workbuddy/evidence/_state_recheck_2014/md_flat_stand_sop.py`，venv 用 paramiko）：

```bash
SOP="$ROOT/.workbuddy/evidence/_state_recheck_2014/md_flat_stand_sop.py"
"$PYV" "$SOP" --stage pre                              # 只读预检
"$PYV" "$SOP" --stage relax --apply --yes               # 拍板:卸力(会瘫,人扶住)
"$PYV" "$SOP" --stage ground --confirm FLAT-HANDS-OFF   # 你做:放平地、手拿开等几秒
"$PYV" "$SOP" --stage init --apply --yes --ground-confirmed  # 拍板:上力到 HOME
"$PYV" "$SOP" --stage locate                            # 只读:算离 HOME 偏差
```

**预期**：`locate` 给 `HOME_READY_NOT_ENABLED`（mje≤5/tilt≤10/连续3帧）=可交策略；`MJE_BLOCK`/`TILT_BLOCK`=受控 relax 收回→回 `ground` 重放平地，**不加增益**。worst_id 历史指向左右髋 pitch。

**怎么验证**：步骤 2 必须"手拿开"等几秒；交策略站立另走工具独立拍板，本 SOP 内手扶 30s 只记 `HAND_ASSISTED_HELD_30S_NOT_AUTONOMOUS`（`autonomous_stand_pass=false`）。

---

## §5 走路 + 定向推/强推（高风险，人扶+拍板）

**做什么**：复用 `md_stand_walk.py` 阶段 A/B/C；定向推/强推执行器在板侧跑。**手柄未配对则阶段 C BLOCKED，不得宣称走路通过**。

**命令**：

```bash
WALK="$ROOT/.workbuddy/scripts/microduck-stand-walk/md_stand_walk.py"
PUSH="$ROOT/.workbuddy/scripts/microduck-stand-walk/md_directional_push.py"
JUDGE="$ROOT/.workbuddy/scripts/microduck-stand-walk/md_push_judge.py"
# 5a 走路就绪度（只读 8 项前置门）
"$PYV" "$ROOT/.workbuddy/scripts/microduck-stable-motion/md_stand_walk_readiness_20261216.py" --board-online true --eeprom-fold-calibrated true --json
# 5b 走路阶段 A（预检）→ B(init+tilt)→C(位移,人扶+手柄左摇杆给速度)
"$PYV" "$WALK" A
"$PYV" "$WALK" B
"$PYV" "$WALK" C      # ★ pad 未 paired 则跳过;速度只能手柄给,脚本不发车
# 5c 定向推:上传执行器+判据到板侧
scp "$JUDGE" "$PUSH" radxa@192.168.50.216:/tmp/
# 5d 四方向 light(各30s,推完立即松手)——逐条跑,一次一条
bash "$SSH" 'python3 -u /tmp/md_directional_push.py --direction front  --strength light --seconds 30 --run-id F1'
bash "$SSH" 'python3 -u /tmp/md_directional_push.py --direction back   --strength light --seconds 30 --run-id B1'
bash "$SSH" 'python3 -u /tmp/md_directional_push.py --direction left   --strength light --seconds 30 --run-id L1'
bash "$SSH" 'python3 -u /tmp/md_directional_push.py --direction right  --strength light --seconds 30 --run-id R1'
# 5e 强推 front/right(各35s,人扶在旁)
bash "$SSH" 'python3 -u /tmp/md_directional_push.py --direction front --strength strong --seconds 35 --run-id FS'
bash "$SSH" 'python3 -u /tmp/md_directional_push.py --direction right --strength strong --seconds 35 --run-id RS'
```

> 上面 5d/5e 用 `bash "$SSH" '...'` 在板侧执行（SSH helper 已带 askpass）；也可 SSH 上板后直接 `python3 -u /tmp/...`。逐条跑、每条读完 `judge.verdict` 再跑下一条；`EMERGENCY` 立即停止后续。

**预期 / 判据**：
- 走路：位移 ≥5cm、无 `fallen/picked_up`、倾角在门内；odom 恒 0 如实标 `UNVERIFIED` 不假判 PASS。
- 定向推：看 `judge.verdict`——`RECOVERY_PASS`=被推且自回基线；`NO_DISTURBANCE`+`dominant_axis`=推错/太小；`EMERGENCY`=自动收回停止。记录 `peak_sign` 现场核"前正/后负"。
- 强推：峰值 <12° 判 `STRENGTH_INSUFFICIENT`（推力不足，测试无效，不算 PASS）。
- 六 verdict：`RECOVERY_PASS/FAIL/NO_DISTURBANCE/STRENGTH_INSUFFICIENT/EMERGENCY/UNVERIFIED`；缺 gravity/fallen/limp 帧一律 `UNVERIFIED`。

**拍板点**：给速度、上力、推之前，现场确认有人扶机 + 电压够 + 路径无障碍。

---

## §6 A1/A2/A3（决定 autod 能否移植）

- **A1 头向物理探针**（写 intent，需独立授权）：held 态下发 `robot.head head_pitch=+0.2rad`，只读回看 id31 raw 增减；**正=raw 增=抬头**即确认 `--head-pitch-sign direct` 正确。probe 完恢复中立位。
- **A2 obs 基准核对**（只读）：比对 `velstand` ONNX `default_joint_pos` 与 0x0B 重校后真机零位（证据 `official-velstand-onnx-audit.json` + 真机同帧只读关节点位）。
- **A3 ToF 阈值重标**：头从 −20° 抬到 +20° 后视野变了；avoid 0.20/follow 0.60/fresh 500 是工程初值需现场重标。SOP 见 `microduck-ToF测距标定SOP与一手精度规格-2026-12-03.md`。

---

## §7 autod 移植（门1+2 全过才启动，本次通常不做）

- 前置：A6 `A6_FIELDS_COMPLETE`（或确认降级方案）+ A1 补偿已实现（产物 `autod-aarch64-release` sha `56214615…`，`--head-pitch-sign direct`）。
- 刷板：备份 → 原子刷 → 回读 sha → RPC 健康核验 → soak → 物理安全门（deadman/受控退出）。
- `robot.autonomous` 默认 off，**最后才开**。

---

## §8 急停 / 回滚（一手 cheatsheet 分级）

| 级别 | 场景 | 动作 |
|---|---|---|
| ①首选 | 姿态失控/接管即猛冲 | **松摇杆/停 intent**，人扶住（deadman） |
| ②受控退出 | 归位保持刚性 | **Start 按住 1.5s**；脚本等价 `robotctl robot enable --off` |
| ③rest | 过载恢复 | Select 松开停 2–4s |
| ④卸力(慎用) | 必须切电源 | `robotctl robot relax --yes`（会倒，人扶住） |
| ⑤关机 | 结束 | Select 按住 4s |

手柄 X 绑前滚翻，勿乱按字母键。**没有 stop 键**——第一手段永远是松摇杆/停 intent。

---

## §9 一次连板验证清单（逐条勾）

- [ ] §1 ping 4/4 + health 退出码 0 + 电压 ≥7.2V + padd active
- [ ] §2 A6 抓帧成功，`a6-frame-verdict.json` verdict 已读（COMPLETE/INCOMPLETE + missing 清单）
- [ ] §3 `pad <name> paired` + `/dev/input/event*` 新节点（无则走路 BLOCKED 已记录）
- [ ] §4 站立 SOP 到 `HOME_READY_NOT_ENABLED`，未碰 0x0B/EEPROM
- [ ] §5 走路 A 全绿 → B → C，位移 ≥5cm 无 fallen/picked_up（或诚实 UNVERIFIED）
- [ ] §5 四方向 light verdict 与 dominant_axis/peak_sign 记录齐全；强推 ≥12° 否则标无效
- [ ] §6 A1 头向（若授权）/ A2 obs / A3 ToF 记录
- [ ] 所有证据 JSON 落盘；`ship_verdict` 现状与未过门如实记

## §10 诚实边界

- 本单零连板写成，命令/脚本/venv 路径逐一核实存在；判据离线自检全绿。
- 站立/走路/推 PASS 采信现场"已完全松手/人扶"声明，传感器无接触直测。
- 抗扰 PASS 仅证"策略接管窗口内松手被推能自稳"，≠强推/持续推/断电被动站立。
- 阈值（12°/25°/3°等）为工程初值非一手，标"待现场标定"。
- **强制顺序不可颠倒**：0x0B 回读(已校,本次不重做) → 走路 → 低压；抢跑判据会判 VIOLATION。
- `ship_verdict=NOT_SHIPPABLE` 直到行走/强推/重复抗扰/A6/A7 全部现场通过并录证。

## 关联一手文档

- `microduck-真机上线验收执行单-一页照做版-2026-12-17.md`（门0/门1/门2 原始）
- `microduck-定向推强推行走-离线准备作业单-2026-12-17.md`（推/走路命令细节、阈值口径）
- `microduck-A6现场抓帧操作卡-subscribe流字段核对-2026-12-17.md`（A6 抓帧详版）
- `microduck-站立行走现场速查卡-2026-12-16.md`（站立 SOP 5 步、走路人扶、急停分级）
- `microduck-研究成果部署真机前调整清单-结合昨晚调试数据-2026-12-17.md`（6 项调整、强制顺序、A7）
- `final-readiness-verdict.json`（总判定，ship=NOT_SHIPPABLE）
