# 刷机授权后一手核实：runtime 门控已在板运行 → 取消刷机（2026-12-11）

## 1. 请求与处置

用户消息被截断（"改固件、未植 runtime 门控、未机"），经确认是引用上一轮边界段三个"未"：**未改我方固件、未移植 runtime 门控、未刷机**。用户在授权选项里明确选了 **"授权改固件并刷机"**（物理门已拍板）。

按栈工流程：拍板 ≠ 盲改。刷机前必须先验证"我方是否真的缺这道门"这一前提。验证结果推翻前提 → 停下来报告 → 用户二次拍板选 **"取消刷机（推荐）"**。

## 2. 决定性一手证据：门控已内置且已在板运行

### 2.1 源码快照里已有等价、更精细的门控

`.upstream/control48-source-20261202/microduck-hd1910/firmware/robotd/src/main.rs`：

- `:1928 fn change_disturbs(driving, change, before, after) -> bool`
  - `let Some(driving) = driving else { return false }` — 没有正在驱动的网络就不打断；
  - `matches!(driving, Driving::Seated) → false` — 坐着切策略不站起；
  - `PolicyChange::Reload → true` — 只有 reload 恒打断；
  - 其余按 `before.walk != after.walk` 等逐槽比较：**只换"当前正在驱动的那一个网络"才回家再切**。
- 请求路径 `:2870-2960`：驱动网络被换 → `bringup = Homing`（先回家、torque 全程保持），不干扰则 `carry_over` 原地切；mode switch / policy change 各有 in-flight 互斥与 shutdown 拒绝。
- 日志锚：`:2796 going home before loading the other policies`、`:2926 policy change replaces the network driving`、`:2947 swapping in place`、`:2882 a policy change is already in flight`。
- 单测 `:8089-8139`：`change_disturbs(Walk)=true`、SitStand/Stand/None=false；整仓 reset 只通过驱动槽打扰；skill 列表变化打扰运行中的 skill。

根因注释（`:2748` 区）："swapping the network under a moving gait means the next tick is a different policy's idea of what the legs were doing" —— 与 ArduPilot `service_policy_switch()` 的"静止才切"是**同一个根因、同一个解法**，且我方实现更精细（按驱动网络区分、Seated 例外、carry_over）。

### 2.2 板上正在运行的固件已含这道门

只读上板探针 `md_firmware_version_probe_board.py`（证据 `firmware-version-20261211.json`）：

- 活进程 exe：`/opt/robot/fanhao/robotd`，sha256 `e5ff7fb429fd0dfb762eb4da1bcc5a26b48b6d2dfdae4bb4904213e37e022ed0`，stat `7275792 | 2026-11-30 22:42:30 +0800`；
- `strings` 命中 4/6 门控特征：`a policy change is already in flight`、`going home before loading the other policies`、`policy change replaces the network driving`、`swapping in place`；
- 未命中的 2 个（"go home before swapping"、"no gait to protect"）在源码里是**注释**，不编进二进制——Absent 因而不构成反证。
- 4 个命中逐一映射到源码行 2882/2796/2926/2947 → 板上二进制就是含 `change_disturbs` 门控的版本。

### 2.3 板端活状态正常（门控固件在跑且策略可用）

`gate-rpc-probe-20261211.json`，socket `/run/robotd.sock` 只读：

- `robot.policies`：`enabled=true, homed=false, mode=walk, sitting=false`；
- slots 4+ 正常加载（walk→`1cbf8730…/policy.onnx`、sitstand、ground_pick 等，均无 error）；
- `robot.mode` = `walk`。

## 3. 决策：取消刷机

再刷一遍这道门 = 用已知物理风险换零收益：

- 当前板仍有**启动期全舵机 reg40 Sync Read 无回波、单次等待约 1h58m**的 UNVERIFIED 物理问题（见 `microduck-启动等待error归因-全舵机reg40无回波-2026-12-06.md`）；
- 重刷要么原样（零收益），要么触发新的启动风险/变砖；
- 违反 `UNVERIFIED≠PASS` 与"不做无依据物理写"。

用户二次拍板选"取消刷机"。**本轮零板写**：未改固件、未编译刷机、未发 intent、未上扭矩、未碰 0x0B/HOME/寄存器/服务。`ship_verdict=NOT_SHIPPABLE`、物理门全关不变。

边界诚实记录：本轮只证"门控代码在板运行"，**未证走路中真实切换的物理行为**（那需要人在场的最小驱动实测，属物理门）。

## 4. 固化与验收

- 新只读上板探针：`md_firmware_version_probe_board.py`（本轮真跑）；
- 新判定器 `md_nn_mixer_port_decision_judge.py`：自检 **10/10**（7 负对照），真证据 `PORT_DECISION_JUDGE_OK PASS 25 FAIL 0 rootcause=NO_FLASH_NEEDED_GATE_ALREADY_ON_BOARD flash_needed=False`；
- 台账 36→**37**（`--find 刷机/移植门控/门控已在板` 命中），门禁新增 §4.81，工具判据 2120→**2131**，`GATE_RC=0`、`ALL_SELFTESTS_PASS`；
- 证据：`firmware-version-20261211.json`、`gate-rpc-probe-20261211.json`、`nn-mixer-port-decision.json`。

## 5. 通用教训

1. **授权刷机前先验前提**：用户授权"移植某能力"时，先一手确认"我方是否真的缺这个能力"。缺才移植，已有就不做无收益物理写。
2. **二进制 strings 是"能力在不在板上"的直接证据**：源码快照只能说"源码有"，板上运行的二进制命不命中特征字符串，才是"板上是否已部署"的判据；注释不在二进制里，未命中须回到源码分类，不能当反证。
3. **拍板 ≠ 盲执行**：物理门授权后若一手证据推翻前提，必须停下来二次确认，而不是"既然授权了就刷"。
