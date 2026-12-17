# MicroDuck 真机上线验收 · 一页照做版（2026-12-17）

> 目的：真机从离线恢复后，按本单从"到板体检"一路做到"autod 移植门判定"，每一步都有确切命令、判据、拍板点、回滚。
> 状态：真机写此单时仍离线（SSH 22 `Connection reset`）。**本单零连板写成，全部工具离线自检已绿。**
> 铁律：站立/走路/写 intent 需现场有人扶机 + 独立拍板；`ship_verdict=NOT_SHIPPABLE` 直到全门通过。
> 一手依据：`microduck-站立行走现场速查卡-2026-12-16.md`、`microduck-研究成果部署真机前调整清单-…2026-12-17.md` §8/§9、
> `docs/robot/cheatsheet.md:543-546,571`、`duck-ipc-proto/src/lib.rs:3928-3935`（gravity 轴语义）。

---

## 门 0 · 到板只读体检（零风险，不需拍板）

```bash
cd E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15
ping -n 4 192.168.50.216
bash .workbuddy/evidence/_ssh_helper/mdssh.sh 'date "+%F %T"; systemctl is-active robotd tofd padd; robotctl health --json; robotctl pad status' 2>&1 | head -100
```

**判据**（任一不过 → 停，记 BLOCKED，不做任何物理动作）：
- ping 4/4；`healthy=true`、50Hz、bus ok、imu ready；robotd/tofd active。
- **health 退出码即门（12-17 借鉴固化 G3）**：`robotctl health --json` **退出码非 0 直接 BLOCKED**，
  不看 JSON 内容、不做二次解释（官方 `robotctl health` 契约：不健康/不可达即非零，专门用来 gate 脚本）。
- **电压 ≥7.2V**（12-16 实测 7.66V，掉得快）——**<7.2V 先充电**，别用余量硬上大电流动作。
- **手柄链路（12-17 万无一失总检新增硬门）**：`robotctl pad status` 必须出现 `pad <name> paired` 且 `padd active`。12-13 板证是 `pad none paired`（padd active 但无任何手柄配对，`/dev/input` 只有 hdmi/power 系统节点）⇒ 走路阶段 C 无速度来源，直接 BLOCKED；先按 `docs/active/microduck-PS5遥控可行性-栈支持但板未配对-padd离线plan-only网关-2026-12-05.md` §4 配对一个手柄（PS5 DualSense 或现有兼容手柄）再进门 1 的 1d/1e。
  - **配对路径（12-17 借鉴固化 G1）**：优先用 **Xbox 兼容手柄**（官方教程飞智沙漠狐/Xbox 兼容），
    别赌 PS5 原生（本地 `CONFIG_HID_PLAYSTATION` 未编译）。Xbox BLE 需 **xpadneo** 驱动，否则
    「`Connected: yes` 但无 `/dev/input/event*`、padd 无输入」；配对后双验 `pad status` + `ls /dev/input/event*` 新增节点。
    配对归 `configd`（需 `systemctl is-active configd` active），**padd active ≠ 已配对**。
    本地是 fanhao 版 `robotctl`，先 `robotctl pad --help` 核对有无 `pair` 子命令，别照搬官方 CLI。
    详见 `microduck-官方与社区教程借鉴固化-分层落地-2026-12-17.md` §3 G1。

---

## 门 1 · 走路收尾（A4：站立已过、走路未测）

> 站立已 hands-off 30s 通过 + 轻推抗扰回基线。**走路一次没测过**，这是上 autod 前的必过门。
> 现成脚本 `md_stand_walk.py`（离线 SELFTEST 30/30），分阶段 A（前置门）/B（init+tilt）/C（走路位移）。
> **速度只能手柄左摇杆给，脚本不发车**；无 stop 键——先松摇杆/停 intent，受控退出 Start 按住 1.5s。

```bash
PY=".workbuddy/.venv-paramiko/Scripts/python.exe"
# 1a 到板只读就绪度（8 项前置门）
"$PY" .workbuddy/scripts/microduck-stable-motion/md_stand_walk_readiness_20261216.py --board-online true --eeprom-fold-calibrated true --json
# 1b 站立 SOP（平地放手站稳，唯一现场第一步）——见速查卡 §3，人扶机
# 1c 走路脚本阶段 A/B（离线走查 + init/tilt 门，不发车）
"$PY" .workbuddy/scripts/microduck-stand-walk/md_stand_walk.py A
"$PY" .workbuddy/scripts/microduck-stand-walk/md_stand_walk.py B
# ★ 硬前置：阶段 C 位移只能由手柄左摇杆给速度，脚本不发车。门0的 pad status 未过则 1d 不做，
#   绝不改用脚本/intent 补速度。手柄链路离线判据：md_gamepad_link_judge.py（9/9 自检）。
# 1d 阶段 C：人扶 + 手柄左摇杆给速度，走几步，脚本采 odom
"$PY" .workbuddy/scripts/microduck-stand-walk/md_stand_walk.py C
# 1e 定向推抗扰（四方向 light，推完立即松手）——执行器真跑需现场拍板
"$PY" .workbuddy/scripts/microduck-stand-walk/md_directional_push.py --plan --direction front --strength light   # 先零动作看计划
```

**判据**：位移 ≥5cm、无 fallen/picked_up、倾角在门内；四方向推后回基线；odom 恒 0 如实标 UNVERIFIED，不假判 PASS。**门0 `pad none paired` ⇒ 阶段 C BLOCKED（无速度来源），不得宣称走路通过或进入 autod 门。**
**拍板点**：给速度、定向推真跑前，现场确认有人扶机 + 电压够 + 路径无障碍。
**回滚**：受控退出 Start 按住 1.5s 或脚本侧 `sudo robotctl robot enable --off`；`relax --yes` 只在人扶住时用（会倒）。

---

## 门 2 · A6 subscribe 帧字段核对 + A1 头向复核 + A2/A3（决定 autod 能否移植）

### 2a · A6：`robot.subscribe` 推送帧字段齐全度（**唯一真门，只读**）

> **重要订正（2026-12-17 A6 方法学复核，优先于旧口径）**：旧版本段把 `robot.state` 方法缺失
> 当"决定性硬门"是**前提错配**——一手复核证实 autod **根本不调用 `robot.state` 方法**，它订阅
> `robot.subscribe` 长连接流、在通知帧里用 `as_state()` 解析 state；`robot.subscribe` 板上**实证
> PRESENT**（12-06 `-32602 expected hz`）。`robot.state` 方法 ABSENT 只是少了一个没人用的主动查询
> 入口，**不构成阻塞，也不要去补它的 dispatch**。详见 `microduck-A6硬门方法学复核-…2026-12-17.md`。

真正待验的是 **subscribe 推送帧的字段齐全度**（从未抓帧），按现场抓帧操作卡三步：

```bash
PY="microduck-software/.venv-mjlab/Scripts/python.exe"
# 步骤1 抓帧（只读，8s）：timeout 8 robotctl monitor --json 落盘 ndjson
python .workbuddy/scripts/microduck-live-monitor/md_record_robotd.py record --name a6-subscribe --seconds 8
# 步骤2 取第一帧喂判据（state.*/params.*/monitor顶层 三种实证形态都能识别）
head -1 .workbuddy/evidence/a6-subscribe/a6-subscribe.ndjson > /tmp/a6_frame.json
"$PY" -u .workbuddy/scripts/microduck-stable-motion/md_a6_subscribe_contract_judge.py --frame /tmp/a6_frame.json
```

**判据**（详见 `microduck-A6现场抓帧操作卡-…2026-12-17.md`）：
- `A6_FIELDS_COMPLETE` → A6 门过（autod 输入契约齐全）。
- `A6_FIELDS_INCOMPLETE` → 看 `field_completeness.missing`，真缺字段才需补固件；注意三种帧形态别名，别把"帧形态未识别"误判成真缺。
- `A6_PREMISE_MISMATCH_UNVERIFIED` → 没抓到帧，回步骤1。
- 离线真判当前 = `A6_PREMISE_MISMATCH_UNVERIFIED`（未抓帧），**ship_verdict 仍 NOT_SHIPPABLE**。抓帧前不得宣称 A6 通过。

### 2b · A1：头向物理复核（held 态，只回看 raw 不写 EEPROM）

> 源码链已闭合（本鸭 intent 正=抬头，autod 历史负=抬头）。上线后用一次只读探针确认物理方向，坐实补偿方向。
> 方法：held 态下发 `robot.head head_pitch=+0.2rad`，回看 id31 raw 增减；**正=raw 增=抬头**即确认。

**判据**：id31 raw 随 +0.2rad 增大 → 与源码一致，`--head-pitch-sign direct` 正确。
**拍板点**：下发 head intent 属写 intent，需独立授权；probe 完恢复中立位。

### 2c · A2：起身 policy obs 零位基准核对（只读）

- 比对 `velstand` ONNX 的 `default_joint_pos` 与昨晚 0x0B 重校后的真机零位，确认 obs 归一化基准未偏。
- 现成证据：`official-velstand-onnx-audit.json`；真机侧只读关节点位同帧比对。

### 2d · A3：ToF 视野阈值现场重标

- 头从 −20° 抬到 +20° 后 ToF 视野变了；avoid 0.20 / follow 0.60 / fresh 500 是工程初值，需现场重标。
- 现成 SOP：`microduck-ToF测距标定SOP与一手精度规格-2026-12-03.md`、`microduck-ToF帧真值刷新与下游仿真-2026-12-16.md`。

---

## 门 3 · autod 移植（门 1+2 全过后才启动）

- A6 有解 + A1 补偿已实现（产物 `autod-aarch64-release` sha `56214615…`，`--head-pitch-sign direct`）。
- 刷板：备份 → 原子刷 → 回读 sha → RPC 健康核验 → soak → 物理安全门（deadman/受控退出）。
- `robot.autonomous` 默认 off，最后才开。

---

## 现在就能做（真机离线期间，已完成，此处备查）

| 准备项 | 状态 | 证据 |
|---|---|---|
| aarch64 autod 产物（含 A1 补偿） | ✅ 已编译固化，sha `56214615…` | `deploy-prep-20261217/autod-aarch64-release` |
| A1 符号补偿源码 + 单测 | ✅ 43/43 passed | `a1-sign-compensation-verdict.json` |
| autod 全量行为仿真 | ✅ 43 passed / 0 failed（9:4x 复跑一致） | `cargo test -p autod` |
| RPC 能力面探针 | ✅ 15/15 自检 | `md_rpc_capability.py --selftest` |
| autonomous-state 可行性判据 | ✅ 13/13 自检 | `md_autonomous_state_feasibility_judge.py --selftest` |
| 站立行走就绪度 | ✅ ALL_PASS 自检 | `md_stand_walk_readiness_20261216.py --selftest` |
| 定向推判据 | ✅ 16/16 自检 | `md_push_judge.py --selftest` |
| 走路手柄链路判据 | ✅ 9/9 自检；12-13 板证真判 `GAMEPAD_NONE_PAIRED`（阶段C硬门未过） | `deploy-prep-20261217/gamepad-link-verdict.json` |
| 一页执行单 | ✅ 本文档 | 本文件 |

**结论：离线判据/工具/固件已就绪，但现场硬门未全过——12-13 板证 `pad none paired`，走路阶段 C 当前 BLOCKED。球在真机那边：门 0 先复验/配对手柄，再从门 0 照做；未配对前不得宣称走路通过或进入 autod 门。**
