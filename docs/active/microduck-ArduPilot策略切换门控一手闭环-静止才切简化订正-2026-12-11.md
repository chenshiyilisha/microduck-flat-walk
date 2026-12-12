# MicroDuck backlog 闭环：ArduPilot Neural Mixer「静止才切策略」runtime 门控一手闭环（2026-12-11）

> 承接上一轮 `microduck-DuckBuddy与ArduPilotNeuralMixer借鉴-舵机热保护缺口-2026-12-11.md` §5 未闭环第 2 条：
> 「Neural Mixer 的 runtime『静止才切策略』门控：待下一轮单独挖（需先补拉 ardupilot 子模块拿固件一手源码）」。
> 本轮补齐一手源码并固化判据，**该项 UNVERIFIED 消除**。全程离线只读、零写板、零 intent、零 torque，`ship_verdict=NOT_SHIPPABLE` 不变。

## 1. 一手缺口怎么补的
- 子模块指针：`.gitmodules` → `https://github.com/virtualrobotix/ardupilot.git@master`；
  API `contents/ardupilot` 返回 gitlink sha = **`5573ac78420d8cc22b5ed439cafc3acd29c75c59`**；
  该 commit `date=2026-11-24`、message `AP_NNMixer: Flying ArduDuck as NNM_ROBOT 23`（与 robot-id 主题互证）。
- codeload 通、api 通（raw 抖动）⇒ 走 GitHub contents API（base64）**定点取 7 个一手文件**，不整仓拉（ArduPilot 全仓巨大）：
  `AP_NNMixer.cpp/.h`、`AP_NNMixer_Policy.cpp/.h`、`AP_NNMixer_config.h`、`nnmixer_infer.c/.h`，落
  `.upstream/Ardupilot-Neural-Mixer/ardupilot/libs/AP_NNMixer/`。
- 一手 sha256 前 16：`AP_NNMixer.cpp=7a7f62ef84ae8102`、`AP_NNMixer_Policy.cpp=9b305716ba46c418`、
  `scripts/policy_switch_test.py=73a7d80722e8fa26`（作为源码锚写入判定器）。

## 2. 一手实现（逐字）
### 2.1 runtime 切换门控 `service_policy_switch()`（AP_NNMixer.cpp:470-590）
```
const bool disarmed = !hal.util->get_soft_armed();
const bool hold = (_hold_mode >= 0 && mode == uint8_t(_hold_mode)) || mode == kModeHold;
const bool skill_switch = _skill_state == STARTING || ENDING;
const bool live_switch = _chain == 1 && _skill_state == IDLE && _getup_state == IDLE;
const bool allowed = disarmed || hold || _force_switch || skill_switch || live_switch;
```
- `case LoadState::DONE_OK: if (!allowed) { return; }` —— **加载完成也要等 `allowed` 才 flip slot**，不只是"请求时"拦截；
- `:568 if (want == _loaded_policy_idx || want == _rejected_idx || !allowed) return;` —— 空闲时不请求。

### 2.2 robot-id guard（AP_NNMixer_Policy.cpp:136-235）
- `.robot.bin` 头 `NNMR` + 15 字节 robot_id（`data+4`）；`.nnm` 头 `NNM1` + 15 字节 rid（`data+4`）；
- **`strncmp(rid, topo.robot_id, 16) != 0 → return false`** —— 异机策略在解析时直接拒绝；
- 还校验 `obs_dim==topo.obs_dim && act_dim==topo.n_joints`，`flags&0x03==0x03`。

### 2.3 SITL 工具侧三断言（policy_switch_test.py:68-97）与固件一手一一对应
- `deferred in MANUAL`：走路中设 `NNM_POLICY=1`，`PPO_SLOT` 保持 0；
- `switch in HOLD`：`mode(4)` 静止后 slot 变 1、`PPO_FAIL=0`、`PGOZ<-0.9`；
- `reject other robot`：设异机策略 2 → 日志含 `rejected`、slot 不变、fail=0。

## 3. 关键订正：backlog 的「静止才切」是简化表述
一手比简化结论更精确——**默认链（`_chain=0`）走路中确实禁切**，但有 4 类受控例外：
| 例外 | 条件 | 含义 |
|---|---|---|
| `disarmed` | 未上电解锁 | 允许切 |
| `hold` | HOLD 静止模式 | 允许切（SITL 实证） |
| `_force_switch` | 起身状态机 | 跌倒/起身时强制切 |
| `skill_switch` / `live_switch` | 技能进出 / **XDuck 链 `_chain=1`** | 技能切换允许；XDuck 链明确**边走边切**（walk↔roller） |

所以正确表述是「**默认链静止才切 + 4 类受控例外**」，**不可**照搬成"任何情况都不许动中切"。这是分层判据与二手结论的差别。

## 4. 我方边界（严格分层）
- 我方已有：ONNX load-gate（shape/layout/mouth/family）、plan freshness（sha+asof/FRESH）、policy 槽 `walk→VelStand` 已修；
- 我方**没有**：runtime「走路中不切策略」门控；
- 本轮只固化**判据与一手证据**，不改 control48 固件、不照搬 ArduPilot 的 `NNM1`/robot-id/HOLD mode 参数（我方是 plan-only + safety clamp 体系）、不刷机、不做物理动作；
- 若要把这个思想落到我方（plan gate 走路中不重载 policy），属独立一笔实现任务，需先拍板——不在本轮闭环范围。

## 5. 固化与验收
- 一手源码 7 文件落 `.upstream/Ardupilot-Neural-Mixer/ardupilot/libs/AP_NNMixer/`；
- 新判据 `.workbuddy/scripts/microduck-stable-motion/md_nn_mixer_switch_gate_judge.py`：
  源码锚 12 项（子模块 commit/allowed 式/live_switch/DONE_OK/strncmp/NNM1/SITL 三断言 + 三 sha），
  门控状态机复刻 6 场景，自检 **9/9**（6 负对照：抹 commit/抹 allowed 式/抹 guard/抹 SITL/声称动中绝不可切/声称我方已移植），
  真判 `NN_MIXER_SWITCH_GATE_OK PASS 22 FAIL 0 rootcause=UPSTREAM_RUNTIME_GATE_ONEHAND_CONFIRMED`；
- 台账 35→**36**（新条目 `nn-mixer-switch-gate`，含 id+dir）；
- 门禁新增 §4.80（selftest 9 + 真判 1 = 10），工具判据 2110→**2120**，最终 `GATE_RC=0`、`ALL_SELFTESTS_PASS`；
- 证据 `.workbuddy/evidence/nn-mixer-switch-gate.json`。

## 6. 未闭环（本轮边界外，状态不变）
- **热保护落到我方**：状态机移植 + HD-1910 温度标定 + 接线 + 编译 + 刷机 + 温升实测——物理门 + 需拍板阈值来源，本轮不做；
- **0x0B 重校零位 / 真机悬空落地 / ToF 带盖 / AI plan-only**：既往物理门状态不变；
- `ship_verdict=NOT_SHIPPABLE` 不变。
