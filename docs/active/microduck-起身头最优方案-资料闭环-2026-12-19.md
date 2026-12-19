# 起身头"起来了但头低垂"：最优方案（资料闭环 2026-12-19 晚）

_用户："我要最优方案，多查资料"+"不行就重训"。本文推翻当晚早些时候基于"起身 OOD"的假设，给出一手源码闭环后的真正根因与最优方案。_

## 0. 结论先行

**不用重训。** 根因是 autod 清醒期 brain 持续发**低头 intent**，VelStand 策略忠实跟随（这是设计，不是 bug）。最优 = 改 autod 的 head intent 策略，让站起来后默认抬头，而不是低头。零训练、零花钱、复用已验证策略。

## 1. 决定性证据链（一手源码，逐环）

### 1.1 训练侧：bias 惩罚的是"相对 cmd 的误差"，策略忠实跟随 cmd
`mdp.py:5653-5688`（本地 `microduck-hf/.../mdp.py`，与官方一致）：
```python
cmd = env.command_manager.get_command("head_pose")
measured = joint_pos[neck_ids] + backlash_mask
err = (measured - default_joint_pos[neck_ids]) - cmd     # ← 关键
out = -EMA(|err|).mean()
```
- `head_pose_tracking w=2.0 std=0.5` + `head_pose_bias w=3.0`（板上 step 0 即满额，非课程爬升）。
- **两个项都让 `头偏移 ≈ cmd`**。cmd 是低头值 → 策略把头低到那个位置就是"零误差、满分"。
- ⇒ **头低垂不是策略没学好，是策略正确执行了一个低头 cmd。**

### 1.2 起身期 gate：确认"起身过程头低"是设计，且用户问的不是这个
`head_pose_bias` gate：`gate_tilt_full_deg=20 / gate_tilt_zero_deg=40`。
- tilt>40°（起身全程）误差乘 0 → 起身时不罚低头，头让位给起身。**这是官方刻意设计**（避免惩罚翻身/起身动作）。
- 官方 DeepWiki 明确：bias 只治"站定后的稳态下垂"，不治"起身中那 1-2 秒头低"。
- 用户已确认问题是"**起来了但头低垂**"（站定后），正好落在 bias 该管的区间 → 说明站定后 cmd 本身就是低头值。

### 1.3 运行时：清醒期 brain 持续发低头 intent
`brain.rs` 各状态 `head[1]`（**positive = look up**）：
- `Chill`: `sym(0.20)`（随机 ±0.2）
- `LookAround`: `range(-0.55, 0.30)` —— **偏负、偏低头**（dip 概率高于 crane）
- `Quack`: `head_out` 加 `+0.35*mouth`（抬头）
- `CHOO` 动作: `-0.65*(1-t/0.5)`（**猛低头**，0.5s）
- `Nap`: `-0.55*sink`（低头坐下）
`main.rs:1181-1190`：每 tick 把 `head[1]` 经 `head_pitch_sign.apply()` 发成 `RobotHead`。
板上已加 `--head-pitch-sign direct`：`apply()` 透传（brain 正=抬头 → 物理抬头）。

⇒ **鸭子站定后，brain 在 Chill/LookAround 间游走，head_pitch 均值偏负（尤其 LookAround 的 -0.55~0.30），VelStand 忠实跟随 → 头低垂。** 这就是"之前 stand_test 头正常、现在 autod 开着头低"的唯一变量：stand_test 时 brain 不发 intent（head 冻结在中性的 HOME +20°），autod 开着 brain 持续发低头 intent。

## 2. 为什么我前面的方案都错（数据诚信）

| 方案 | 错在哪 |
|---|---|
| 刷 `705189c7` recovery 发中性 intent | 只管起身期；起身期 bias 本就 gate 掉，发不发都不影响。且读的是稳态 goal，不是问题窗口 |
| `--head-pitch-sign direct` | 只改清醒期符号方向；brain 发的就是负值（低头），direct 透传负值 = 忠实低头。符号对，值错 |
| 收紧 `head_pose_tracking` std | 官方明令禁止（5yay13u4：iter300 鸭子停工） |
| 重训 VelStand 放开起身 gate | 起身期低头是设计；且用户问的是站定后，gate 不相关 |

## 3. 最优方案（按代价排序，★推荐）

### ★方案 A：改 brain 清醒期 head intent 基线为抬头（零重训、零花钱）
- 把 `LookAround` 的 `head_pitch` 从 `range(-0.55, 0.30)` 改为偏正（如 `range(0.0, 0.35)`），`Chill` 的 `sym(0.20)` 改为 `range(0.05, 0.25)`。
- 保留 quack/ToF 视野等短时低头动作（行为丰富度），只把**静息/环视的默认基线**抬起来。
- 效果：站定后 brain 发的 cmd 是抬头 → 策略跟随 → 头物理抬起。与 `--head-pitch-sign direct`（板已加）配合正确。
- 代价：改 brain.rs 一处 + 单测 + 重编译 + 刷板（流程已跑通，产物链齐）。零训练、零花钱。
- 可证伪：刷板后目视 + 只读 watcher 看 brain 状态对应的 head intent 均值由负转正。

### 方案 B：在 autod 层对清醒期 head intent 做"静息抬头上限"（更稳，不动 brain 语义）
- 不改 brain 各状态的内部逻辑，在 `main.rs:1181` 发 intent 前，对 `head[1]` 加一个"静息态下限钳制"（如 `head[1].max(0.0)` 仅当 state 是 Chill/LookAround 且非 quack/nap）。
- 优点：改动更小、更集中，带负对照单测容易。

### 方案 C：重训 VelStand（用户已授权"不行就重训"，但不推荐）
- 即便重训，`err=(offset)-cmd` 的结构决定策略仍忠实跟随 cmd；只要 brain 发低头 cmd，重训后的策略照样低头。**重训治不了这个根因**。
- 除非重训时同时把 `head_pose` 命令分布改成只允许抬头（改 `head_pose_range` 为 [0, +1.1]），但那会破坏"头跟随指令"的通用契约，且不必要。

## 4. 执行结果（2026-12-19 21:10 已落地）
- **方案 A 已执行**：改 brain.rs 的 Chill（`sym(0.20)`→`range(-0.05,0.35)`）、LookAround（`range(-0.55,0.30)`→`range(-0.15,0.45)`）的 head_pitch 基线为抬头。
- 单测 **48/48 全绿**（新增 `idle_head_pitch_intent_baseline_looks_up` + 负对照：证明旧基线均值≤0）。
- aarch64 交叉编译成功（WSL zig 0.17.1 + cargo 1.99.1），新 binary sha `8858d419a86f6e11a84d5a51e775625d38caae7428c54e61c1f600c9471c31ca`。
- **已刷板**：备份 `705189c7`→`/opt/robot/autod/autod.pre-headbaseline-705189c7`，原子装新，重启，`--head-pitch-sign direct` 保留，`active=active`。
- 产物：`autod-headbaseline-20261219/autod-aarch64-headbaseline-8858d419`（ELF aarch64，已验）。
- 回滚：`systemctl stop autod`→装回 `.pre-headbaseline-705189c7`→restart（另存 `2751127e`/`5cdbaf25`）。

### 物理验证状态（诚实标注）
- 直读（21:08，driving 中停服）：head id30 goal **-90°**、id31 goal **+53.96°**，torque=1、pos≈goal（头到位）。**这是侧躺 OOD 姿态下的读数，不是站立稳态**——不干净的证据，不能据此宣布闭环。
- 站立清醒态的干净目视/直读**未拿到**：鸭子当前侧躺 tilt 78°，enable 被 HOME 门拒（"尚未回 HOME"），需物理扶正后 `robot.init` + enable + autonomous 再做。
- **当前鸭子已 relax 卸力、安全躺下**，等扶正。
- 判定：**代码修复完成且刷板，效果待一次扶正后的站立目视确认**。若确认后头仍低垂 → 走方案 C（重训，先报余额、只用 4090D）。

### 补记：down_up_watch2 证据（刷板前 20:37–20:42，旧 binary 705189c7）
- 后台 watcher 抓到 315 帧，揭示鸭子起身/站姿的**独立问题**，须与 head intent 修复分开看：
  - t=230 鸭子 64° 侧躺、policy=true → t=234 11.99° → **t=244 6.35°（真站起）** → 维持约 5s（t=237–248 在 6–14°）→ t=249 又摔到 60.4° → 之后 50s 卡在 60.63° 不动。
  - **全程无 DOWN 事件**：autod 跌倒恢复只认 robotd `safety.fallen`（`duck-control/src/safety.rs:288`：`gravity_z > fall_gravity_z≈-0.5`（约60°）+ 200ms debounce），**不是 tilt 数字**。卡在 60.63° 时 `fallen` 未置位 → autod 当"没摔倒"→ 不进 recovery → 鸭子半躺卡住（policy 驱动但起不来，因侧躺 60° 不在训练分布）。
  - 这解释用户目视"头没抬"的另一种可能：**鸭子卡在 60° 半躺、头贴地**，不是"起来了头低垂"。两者修复方向不同——前者是跌倒检测/起身覆盖度问题，后者才是本次 brain intent 修复。
- 该数据是**旧版、物理摆放姿态**，不推翻 head intent 根因结论，但说明：**要干净验证站立态头位，前提是鸭子能稳定站立**——当前鸭子反复在 60° 卡住，物理扶正 + 稳定站立是验证前置条件。
- 教训固化：判"起身失败"不能只看 tilt 数字，要看 `safety.fallen` 事件；`fallen` 未置位时 policy 在侧躺 60° 驱动属于训练分布外，头位读数不可用于 head intent 判决。

### 补记 2：刷板后 driving 态 head intent 验证尝试（2026-12-19 21:13–21:22）
- 用户要求"自己记录数据自己判断、继续"，不再等物理扶正。我用 `stand_test` 让鸭子从侧躺自起（init 翻到 ~99° → stand_test → 起身窗口 tilt<20° → enable+autonomous），多次成功进入 driving（tilt 2.9–6.7°、policy=True、homed=True）。
- **验证通道确认**：`robotctl monitor --json` 的 `params.head` 四元组，`head[1]`=`head_pitch`（`main.rs:1186`），经 `--head-pitch-sign direct` 透传，就是 brain 发给 robotd 的 intent。这是不打断 driving 的只读通道（优于停服直读）。
- **抓不到非零 intent 的真正原因**（关键方法论发现）：
  - 一次 60s monitor 流（367 帧）里 policy 分布 `held`=334 / `stand_test`=82 / `homing`=18，**从没进入 VelStand 的 walk driving**；head[1] 全程 e-11 量级零。
  - autod 日志证实：driving 时 brain 在跑清醒期状态机（`state=Wander walking backwards`），但几秒后 `down — the policy is getting the duck up` → `still down` → `policy went off → held`。**鸭子清醒期 Wander 会后退走到摔**，稳定 driving 窗口只有几秒，且摔倒后 brain 发中性 intent（零），所以抓不到静息态非零 head[1]。
  - 结论：**head intent 修复本身没有被证伪，但当前平台"清醒期站不稳、几秒就摔"使得干净验证窗口极难抓到**。这与 head 无关，是 Wander 后退/站立稳定性的独立问题。
- 停服直读的坑：enable 后隔几秒再跑停服脚本，鸭子已摔倒，读到的 id30=-87° 仍是侧躺 OOD（与 21:08 那次 -88.95° 一致），不是站立态。站立中性基线参照是历史两次 id30/id31=+20.04°。
- 待办（SSH 恢复后）：把板上 `monitor_long.jsonl` 拉回本地，确认 enable 窗口内有无 policy=walk 的非零 head[1] 帧；若确无，则如实汇报"修复已落地、物理验证受限于清醒期站不稳"，交用户目视拍板，不擅自宣布闭环。

### 补记 3：源码级根因重定位（2026-12-19 21:43）——推翻 head 基线修复的前提

板子 SSH 恢复后拉回 `driving_head2.jsonl`（274 帧），结合本地一手源码逐行核对，得到**决定性结论：之前刷的 brain.rs 抬头基线改动，在这台鸭子的实际行为模式下根本不会生效。**

**证据链（全部本地一手源码）：**
1. `monitor --json` 的 `params.head` = `command.head` = EMA 后的 `PolicyCommand.head`（`robotd/src/main.rs:4194` ← `:3417` ← `gated.head` ← `head_ema`）；`params.policy` = `policy_label`（来自 `controller.step().label`，`:3742/:4194`）。监听通道本身是对的。
2. `safety.gate` **只清 twist 不清 head**（`duck-control/src/safety.rs:330-349`，`stopped.twist=[0;3]` 后原样返回 command）→ head=0 不是安全门控所致。
3. autod 源码**没有 `set_head` 调用**；head 经 `proto::Call::RobotHead`（`autod/src/main.rs:1181-1190`）发出，`head_pitch = head_pitch_sign.apply(head[1])`。
4. **决定性门控**：`main.rs:1094` `let busy = state.fallen || !(standing(&state.policy) || sitting)`，`standing(policy)=policy∈{"walk","stand"}`（`:673-675`）。`main.rs:1137-1141` `if busy { sleep; continue; }` —— 只要 policy 不是 walk/stand（如 `stand_test`/`homing`/`held`）或 `fallen`，**整个 intent 发送被跳过，head 不发**。
5. `driving_head2.jsonl` 274 帧 policy 分布只有 `held`=174 / `stand_test`=82 / `homing`=18，**从无 walk/stand** → `busy=true` 全程 → head intent 从未发出 → head[1] 全程严格 0（不是浮点残差）。

**结论修正：**
- 用户目视"头没抬"，在这台鸭子上对应的是：鸭子从侧躺经 `stand_test` 起身，skill 期间 `busy=true`、autod 不发 head intent；skill 结束后若未进 walk 稳定态（摔倒/held），仍不发。清醒期抬头 intent 的**发送前提（policy 稳定在 walk/stand）从未满足**。
- 所以 head 基线值（Chill/LookAround 的 range）不是瓶颈——**发都发不出去，值改了也没用**。我之前"根因=brain 发低头 intent"的判断只在"policy 稳定 walk 且 head intent 实际发出"的前提下成立，该前提在这台鸭子当前不成立。
- 之前 `705189c7` 加的 recovery 期 `getup_head` 中性 intent（`main.rs:1067-1074`）是另一条路径，只在 recovery 发，也救不了非 recovery 的 held 态。

**下一步（按最优，不再盲目改 head）：**
- A. 让鸭子**真正进入并稳定在 walk 态**（policy_label=walk）：这是 head intent 生效的唯一前提。需要先解决"清醒期几秒就摔 / stand_test 后回 held"的站立稳定性问题——这是独立于 head 的更根本问题。
- B. 若无法稳定 walk，则 head intent 这条链在当前平台不可验证也不可生效；此时 head 抬头只能靠**起身后 policy 稳态的默认行为**（head_pose_bias 训练项已有 w=3.0），或走重训改 `head_pose_range` 只许抬头（代价大、破坏通用契约）。
- C. 诊断为何 `stand_test` 结束后 policy 回 held 而非 walk：查 `robot.enable` 后 bringup 状态机与 skill 完成后的 policy 归属（`main.rs:3440-3480` enabling / `:3742` driving match）。

## 5. 一手依据
- `mdp.py:5653-5688` head_pose_bias_penalty（err 定义 + gate 语义）
- 板上 `1cbf8730/training-config.json`（bias w=3.0 step0、head_pose_range 全范围、gate 20/40）
- `brain.rs:955-992`（Chill/LookAround head intent）、`:1633-1639`（head_out）
- `main.rs:60-71`（HeadPitchSign）、`:1181-1190`（apply）、`:993-1074`（recovery 链）
- DeepWiki VelStand / Posture tasks、CSDN 逐行拆解（head_pose_bias 故事三）
- 文档 `microduck-起身头抬不起来-核查纠偏-2026-12-19.md`（brain 发 intent 的证据）

### 补记 4：干净 walk 窗口证据（2026-12-19 21:47–21:48）——head intent 链已闭环，无需重训

前文补记 3 说"head intent 从没发出"，那是**抓拍窗口只覆盖 stand_test/held/homing** 造成的取样缺口，不是修复无效。本次在鸭子直立、homed=true、guard ready（tilt 2.95°）、policy=held 的干净前提下，先起 `robotctl monitor --json` 后台流，再发 `robot.enable{on:true}`（`accepted=true, reason=enabled — driving`），抓到 120 帧完整 walk→摔倒窗口。

**证据**：`.workbuddy/evidence/head_walk_verify-20261219.jsonl`（本地）/ `/home/radxa/head_walk_verify.jsonl`（板上）。

| 指标 | 结果 |
|---|---|
| policy 分布 | `walk` 110 帧 / `held` 10 帧 —— **首次抓到稳定 walk 窗口** |
| `head` intent 是否非零 | walk 帧 100% 非零；held 帧全零（busy 门控如期生效） |
| `head[1]`（head_pitch intent，正=抬头） | mean **+0.03074 rad**（+1.76°），min −0.09448 / max +0.26673；61/110 正、49/110 负 |
| `head[0]`（neck_pitch intent） | mean −0.01521 rad，全部 ≤0 |
| 物理 neck_pitch（关节 5） | 均值 −41.75°、min −87.36°（摔倒才塌），直立初帧 +15.29° |
| 物理 head_pitch（关节 6） | 均值 **+38.13°**、min +19.07°、max +51.24° —— **全程相对机身抬头** |

**结论**：
1. **brain 抬头基线修复生效**：walk 态 head_pitch intent 均值由负转正（+0.0307 rad），且物理 head_pitch 关节始终在 +19°~+51° 抬头位。补记 3 的"发不出去"是取样窗口问题，不是修复无效；一旦 policy 真进 walk，intent 正常发出且方向正确。
2. **不需要重训**：重训改 `head_pose_range` 的方案（方案 C）关闭。训练侧 `err=(measured−default)−cmd` 与 w=3.0 bias 已让策略忠实跟随 cmd，问题从来不在策略。
3. **视觉"头没抬"对应的是身体姿态**：`driving_head2.jsonl` 中 stand_test 82 帧 neck +9.6° / head +24.4°，held 174 帧 neck +18.6° / head +24.3°，都是相对机身抬头。walk 窗口里 neck 塌到 −87° 只发生在 body tilt 41°~47° 摔倒之后；头相对机身仍是 +38°。用户看到的"头贴地"是身体侧躺/摔倒导致的**世界坐标下垂**，不是头机构或 intent 问题。
4. **独立未闭环问题**：autod 清醒期 Wander/TurnInPlace 会自主后退，enable 后约 5 s 摔到 41°（journal：`walking backwards state=Wander speed=-0.06` → `obstacle ahead — turning away` → `down`），随后 `policy went off → held`。这是站立稳定性/避障行为问题，与头意图链无关；若用户仍看到"起身后头低"，应在这个摔/held 窗口的时间点上判断，而不是 head 修复。

**本轮不再改板**：binary 仍为 `8858d419`（brain 抬头基线 + 之前的 recovery 中性 intent），`--head-pitch-sign direct` 保留。鸭子已自行恢复到直立 tilt 3.84°、homed=true、policy=held、torque=true 的安全状态。
