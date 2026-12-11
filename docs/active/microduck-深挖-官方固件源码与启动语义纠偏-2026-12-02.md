# 深挖：官方固件源码可得性与启动语义纠偏（2026-12-02）

_离线取证；`live_hardware_accessed=false`，`ship_verdict=NOT_SHIPPABLE` 不变。_
_一手副本与证据等级见 `.upstream/firmware-deep-dive-20261202/README.md`。源码层借鉴恒 0：只读语义，不复制代码。_

## 0. 先说结论

一条旧结论要改，两条现场判据要改：

1. **「robotd 固件源码不可得」只对 fanhao 仓库成立，对官方仓库不成立。** 官方 `pollen-robotics/microduck` 有完整 `robotd/src`（19 文件）和 `duck-control/src`（11 文件）；fanhao 记录的 R17 基座 `daemon-v0.15.1@1fa8438` 90 个源码文件已原样抓到项目内。上面 6 条 fanhao 板载报错在两版官方源码里 **grep 全无命中**，它们属于 R17 定制层——**12-02 深挖纠偏：这四条 gate 的源码一直在项目内 `microduck-software/.upstream/kissqy-firmware/`（control.43），此前是漏搜，不是不可得。** 详见 `docs/active/microduck-R17私有gate源码级深挖-2026-12-02.md`。
2. **`at the home pose` 不是拒绝，是成功日志。** 官方 `robotd/src/main.rs:2770`：`tracing::warn!("at the home pose; the policy has the robot"); bringup = Bringup::Ready;`。昨晚把它和 `R17 policy start refused` 理解成「两套判据打架」是误读：前者是官方 bring-up 进入 Ready，后者是定制层另一道 gate。
3. **`fallen=false` 不是官方 enable 前置。** 官方 `docs/design/robotd-design.md:536-544` 明写 fall verdict **"gates nothing"**；`docs/robot/cheatsheet.md:472-475` 里的 `[safety] fall_limp` / `fall_recover` 是**过期键名**——同份 design doc:542-544 明说两者都已删除，control48 现行键为 `[safety].limp_fall`（默认 false，`deploy/robotd.toml:284`）。我们执行单 §8 把它写成「不绿不开 enable」的前置，是错的；它应保留为**站立结果的观测判据**。板上 R17 是否改回 gate，必须上板读 `[safety].limp_fall` 等实际键后再定，不猜。

---

## 1. 证据分层（哪一层能回答什么）

| 层 | 精确来源 | 能回答 | 不能回答 |
|---|---|---|---|
| 官方 main | `pollen-robotics/microduck@main`，726 blobs | 当前 bring-up / policy / IPC 设计 | 板上 R17 定制 gate |
| 官方 v0.15.1 | `daemon-v0.15.1@1fa84386f07884e27866411bc1ba166977bced95`，479 blobs | **与板上 R17 同源基座**的命令语义 | HD-1910 校准、样机标定 |
| HD1910M 适配 | 项目内 `microduck-software/.upstream/hd1910m/.../feetech_rl_bench.rs` | `0.07 rad` 阈值出处 | robotd 的 enable gate（它是 bench 工具） |
| R17 定制层 | 板载二进制 strings + 实测报错 | `policy start refused` 等 | 源码、阈值、改动范围 |
| 飞特协议 | SCS 协议手册 §4.9（OpenELAB 转载，标注转载） | 0x0B 支持型号表 | HD-1910 定制固件的具体行为 |

**关键同一性证据**：官方 `duck-control/src/model.rs:15-19` 的 `JOINT_IDS` 就是
`[20,21,22,23,24, 30,31,32,33,34, 10,11,12,13,14]`，与我们配置的 15 颗完全一致；
`:39-55` 的 `DEFAULT_POSITION` 与我们的 HOME 角逐项一致（髋 pitch ∓0.4579、踝 ±0.4530、颈头 +0.3491 rad）。
所以官方源码**就是同一台机器人的上游语义**，不是旁系参考；Bring-up 结论可迁移。

---

## 2. 逐条发现

### F1 `enable` 与 `init` 不是一回事（决定现场命令顺序）

`docs/design/robotd-design.md:705-743`：

```
Limp ──enable (policy loaded, a fresh sample)──▶ Homing (torque on, 2 s ramp) ──▶ Ready ──▶ policy drives
```

- `enable` 的两道前置是 **a loaded policy** 和 **a fresh sample**（`:724-727`），**不是姿态、不是 fallen**。
- `init` 不需要 policy（`:742`）：`init` / `relax` 是同两个状态转换的**直接请求**，由 robotd 服务（不需要停 daemon）。
- 官方 cheatsheet `:510`：手柄 Start 第一次 = 上力 + 2 s ramp 到 home 后 hold，第二次 = policy 接管，之后切换。
- 我们执行单 `relax → init → enable` 的顺序方向正确；`enable` 被拒时应查 **policy 是否加载 + 是否有新样本**，而不是继续调姿态。

### F2 请求会被覆盖，间隔必须 ≥1 tick

`robotd-design.md:745-749`：`init`/`relax` 是「每 tick 取一次的请求」，不是持续标志；
20 ms 内后到的请求覆盖先到的；`relax` 会清掉 `enabled`。
→ **落地**：上板每一步之间至少留 20 ms（50 Hz 一个 tick）；不要在同一条命令串里连发 `init` 与 `enable`。

### F3 `at the home pose` 的语义纠正

`robotd/src/main.rs:2770-2772`（v0.15.1）：日志后紧接 `bringup = Bringup::Ready`，
`State::homed` 定义见 `:656`："Torque is on and the joints are at the home pose, so the policy can drive."
→ 这条日志出现说明 **ramp 已完成、扭矩已上、policy 可驱动**；若此时 `policy` 仍是 `held`，
断点在**定制层 gate 或 policy 加载**，不在「站姿不到位」这一层。

### F4 三层姿态判据必须分开，不能混用

| 层 | 判据 | 出处 | 性质 |
|---|---|---|---|
| HD1910M bench | `max|joints−target| ≤ 0.07 rad`（≈4.0°），5 s 内满足；否则 `pose_not_reached` → `policy not enabled` | `feetech_rl_bench.rs:208-254` | **bench 工具**，不是 robotd gate |
| kissqy R17 | 每关节 ≤5°、倾斜 ≤10°、连续 3 帧、稳定 3 帧、80ms 新鲜度、排除嘴 | **一手源码 `home_start.rs:5-7,100-158`（control.43）** + fanhao `踩坑记录.md:400` | 语义可读，control.48 是否同阈值 UNVERIFIED |
| 官方 v0.15.1 | 无姿态 gate，只有 policy loaded + fresh sample | `robotd-design.md:722-733` | 源码级 |

我们的 `md_verify_five.py` 用 0.07 rad 做**验收判据**是对的；但把它当 `enable` 前置会与官方语义冲突。
→ **落地**：执行单 §8 改名为「站立验收判据（观测）」，enable 前置独立成节。

### F5 `gain` 的可核对数值

`duck-control/src/control.rs:56-72`：`gain: u16` 默认 200，`standing_gain_ratio = 0.8`；
站立态算出 160（`:729-736` 测试断言 `standing_gain == 160`）；`gain_limp` 默认 50（`:1061-1070`）。
`monitor` 的 `safety.gain` 是 `Option<u16>`，`None` = 首次写入前。
→ **落地**：F4「gain 非空」通过后，站立态预期落在 160 附近（v0.15.1 默认值）；板上若不同，
说明 R17 改过 tuning，记录实测、不按官方值判红。

### F6 零位错的深层后果：策略观测整体偏移

`duck-control/src/obs.rs:356-367`：策略观测的 14 个关节槽是 `position − DEFAULT_POSITION`
（"joint positions are relative to the home pose"），mouth 被排除（`:369-383`）。
→ 样机 `zero_raw` 套到本机，不只是「偏差 >5°」的外观问题，而是 **14 个观测槽同时带常值偏移**，
策略拿到训练中从未见过的输入——这是 `policy start refused` 更本质的解释。零位必须换，无法靠调姿态绕过。

### F7 0x0B 的厂商协议旁证（转载级）

Feetech SCS 协议手册 §4.9：0x0B 位置校准指令，无参数 = 校成中位；
支持表写明 SMS ≤2.54 / STS ≥3.10 支持扭矩写 128，**HLS ≥3.43 不支持扭矩写 128，只支持 0x0B**。
HD-1910 固件 3.46 的表现与 HLS 行一致 → 与我们「扭矩写 128 回成功但 offset 不变」的实测吻合。
→ **边界**：来源是 OpenELAB 转载的协议手册（转载级），且 HD-1910 是定制型号，
最终仍以板载实测 offset 是否变化为准；判据不变（`offset_changed or already_at_target`）。

### F8 多项目独立印证（只借方法/反例）

- `CanNyCat17/rdk-x5-microduck` README：**「请求角度不等于实物实际角度，新机不能直接复用原型的绝对 START」**——
  独立印证「不能用样机标定/样机 raw」，但该项目走 D 相对轨迹、不是我们的 robotd 主链，只借原则。
- `Animan-AI/DuckBuddy` README：`tools/bringup` 用网页工作台做舵机 ID / 零位 / 整机自检；
  并写明 **HLS 舵机目标电流或运行速度为 0 时不会动**。我们是 HD-1910（目标速度恒写 0，见其适配层），
  型号不同、数值不可照搬；只借「零位标定要有专用工作台 + 自检留痕」的方法。

---

## 3. 对既有文档的修正（保留原文，追加更正）

1. `microduck-站立失败根因复盘-...-2026-12-02.md` §4 第 4 条：
   原文「两套判据打架，以后者准」→ 更正为「官方 bring-up 成功日志 + R17 定制层 gate 拒绝，属不同层」。
2. 同文 §5「fanhao 仓库里没有 robotd 源码」结论本身正确，但范围要限定：
   追加「官方仓库有完整源码；R17 定制 gate 源码后续在项目内 kissqy-firmware 找到，见 12-02 gate 深挖文档」。
3. `microduck-重校零位上板执行单-...-2026-12-02.md` §8：
   `fallen=false` 从 enable 前置降为观测判据；补 F1/F2/F3 的现场操作约束。

## 4. 状态不变项

- 未连板、未写寄存器、未重烧、未 `git add`；基线 `studio-baseline/` 未改。
- 五项判据仍全 FAIL；真机站立/走路/校零/Noise/整机门禁仍 `UNVERIFIED`。
- `ship_verdict=NOT_SHIPPABLE`；下次上板第一动作仍是换掉样机标定，然后按官方状态机 `relax → init → enable`（每步 ≥20 ms）。
