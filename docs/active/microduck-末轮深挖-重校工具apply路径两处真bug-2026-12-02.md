# MicroDuck 末轮深挖 · 重校工具 apply 路径两处真 bug（2026-12-02）

_本轮目标：回答「还有值得深挖的东西吗」。做了聚焦盘点，结论：**有，而且是最值钱的一类**——不是再多读一页源码，而是发现上板第一动作的依赖工具里有两个会做错事的 bug。板仍离线，未连板、未写寄存器。_

## 1. 两条真 bug（均已修复 + 负对照验证）

### B1 · fold 基准 apply 时四颗特殊关节目标被残留变量覆盖

- 位置：`md_rezero_0x0b.py` apply 循环（旧 :210-212）。
- 现象：`target` 只在 dry-run 循环里赋值（`target = targets[pid]`），apply 循环直接复用了残留值。残留值是 dry-run 循环最后一次迭代的 `IDS[-1]=14` → `FOLD_TARGETS[14]=2048`。
- 后果：`--basis fold --apply` 会把**全部 15 颗**校成 2048；一手 README 要求的 `22/23=1025、12/13=3071` 四颗**根本没执行**。而 dry-run 打印的 plan 用的是第一个循环、完全正确——只看 dry-run 发现不了。
- 这正是「上板第一动作」：据此校完，offset 回读、TOML（全 2048）、五项判据全部建立在错误零位上，等于白校一次还要回滚。
- 修复：apply 循环内逐颗 `target = targets[pid]`；apply 报告的每颗 `row["target"]` 现在反映真实下发值，上板可逐颗核对。

### B2 · 校前扭矩状态恒被当成"开"，finally 会擅自给舵机上电

- 位置：同文件 `snapshot()`（旧 :142-154）与 `was_on = before[pid].get("torque") != 0`。
- 现象：`snapshot()` 只读取 pos(56)/offset(31)/lock(55)，从不读 reg40 扭矩开关 ⇒ `before[pid].get("torque")` 恒为 `None`；Python 里 `None != 0` 为 `True` ⇒ `was_on` 恒 True。
- 后果：`finally` 里 `if was_on: write_u8(REG_TORQUE, 1)` 无条件执行。现场为安全先卸力（关扭矩）再摆姿、校准时，工具会在收尾把扭矩重新加上——与操作者意图相反，是有安全风险的行为。
- 修复：`snapshot()` 补读 reg40 存入 `torque` 字段；`was_on = (tq_state != 0)`，且 `tq_state is None`（读不到）时直接 FAIL 停手，不假设状态。

## 2. 为什么旧自检 24 条全绿却漏掉

旧自检清一色是：协议帧格式、编解码、dry-run plan、以及**源码字面量守卫**（`"TORQUE_OFF_NOT_CONFIRMED" in src`、`"REG_TORQUE, 1" in src` 等）。这些守卫检查"某段文字在不在源码里"，抓不到"apply 循环里 target 有没有重新赋值""扭矩值是不是真的读上来"这类**控制流/状态语义**错误。命中项目铁律：只测内部不测真实路径 = 假绿；静态守卫不等于行为验证。

## 3. 修复方式：真跑 apply 路径的负对照

- 新增 `FakeTty`：模拟 READ/WRITE/CALIBRATE 的二进制应答（含幽灵 ID99 不应答），零真实串口、零硬件。
- `do_rezero(..., apply=True, require_hold=False, basis="fold")` 真跑完整 apply 循环，记录每颗实际下发的 0x0B 目标与扭矩写。
- 断言：①15 颗目标与 `FOLD_TARGETS` 逐颗一致（22/23=1025、12/13=3071）；②校前 torque=0 的关节 finally 不得写 torque=1；③负对照（22/12 不得为 2048）。
- **改坏验证**：把 `target = targets[pid]` 注掉 → `apply_fold_targets_per_joint` 与 `apply_fold_negative_control` 双双变红（25/27）；把 `was_on` 改回恒 True → `apply_no_unwanted_torque_on` 变红（26/27）；恢复 → 27/27 全绿。三条新判据确实能抓住这两个 bug。
- 自检 24→27/27；`selftest_all.sh` 工具判据 247→250，全量 `ALL_SELFTESTS_PASS` rc=0。

## 4. 其余盘点结论（诚实分层）

- **源码/配置层新增但优先级较低**（未改，留给上板后按需）：
  - `deploy/robotd.toml:36-40` 明写 `/etc/robot/robotd.toml` 首次安装后**永不覆盖**，板上取消注释的旧值会冻结并覆盖新 release 默认（示例 kP 120 vs 160）⇒ 推送后 F4 gain 若"没变"先查这个文件。
  - `deployment.rs:278-303` 合约校验 `input_dim=61 / output_dim=14 / obs_normalizer=baked_in_onnx`；站立来源是 walk 槽 `velstand` 的零 twist 指令，非 stand 槽。
  - `policies/stand/manifest.json`：`standup-teacher`、`entry_pose=fallen`、`teacher_only=true`、`deployment_verified=false` ⇒ 不要为站立验收去填 stand 槽。
  - `feetech_read_only.rs`（12 个 control48 文件里唯一从未被读过的）：`busStatus.build/mode/motor_writes_blocked/torque_at_start` 可观测面；`:623-664` 提示 BNO08x 开 gyro 融合时 host 四元数仍是芯片原始值，与策略实际用的融合姿态不同。
- **确实无新增 / 属重复**：`robotd is read-only` 拒绝命令（旧文档已写）、verify-imu 低头窗口、61D 观测布局、stand=none 结论本身、`sweep.jsonl`（只有评测指标无观测字段，零指令下 `speed_mps_median=-0.0075`、`upright_min=0.998` 仅 sim 旁证）、MJCF、工具台 md-console 口径。
- **monitor 与 obs 一致性这一问已到头**：`obs.rs:11-35` 的 61D 含 `previous_action[14]`、`joint_vel[14]`、command head/body，而 monitor 帧只有 `policy/safety/joints/targets`——离线无法重建 61D 观测。仓内只能证明合约自洽（`assert OBS_LEN==POLICY_OBS_LEN`），**板载运行时一致必须上板 `policy list` + deployment-contract.json 回读**，板离线无法闭合。

## 5. 状态

- 已改文件：`md_rezero_0x0b.py`（snapshot 补读 reg40；apply 逐颗取 target；扭矩状态不明停手；3 条真跑负对照），`selftest_all.sh`（250 判据），执行单 §5（修复说明 + 上板核对要求）。
- 板仍离线；未连板、未写寄存器、未重烧、未 git add；五项判据 UNVERIFIED，`ship_verdict=NOT_SHIPPABLE`。
- 上板第一动作仍是 fold 基准 0x0B 重校零位——现在这个工具是修好的。
