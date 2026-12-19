# PS5 DualSense 遥控：放行准备包（2026-12-19）

## 0. 结论先行：代码齐、栈支持，卡在物理配对

用户"PS5 遥控也做"。一手核查：12-05 已完成完整调研 + 网关脚本，结论
`PS5_BOARD_NOT_PAIRED` 至今未变（12-18 板上仍 `pad none paired`）。
**不重写驱动、不刷板、不配对手柄、不发 intent**——本包是现场放行准备。

## 1. 代码就绪证据（本地一手）

| 组件 | 状态 | 证据 |
|---|---|---|
| 官方栈 | 原生支持 BT DualSense | `pollen-v0.15.1-full/padd/src/main.rs`：gilrs 读手柄→intent→robotd.sock；`pair-a-gamepad.md:15` DualSense Create+PS 进配对 |
| 映射库 | 4 条 PS5 Controller (054c:0ce6) 条目 | gilrs SDL 映射含 2 条 BT bus=5 前缀；hid-generic 裸 BT 也有映射 ⇒ `CONFIG_HID_PLAYSTATION` 非硬前提 |
| 网关脚本 | **18/18 自检通过**（本轮复跑） | `.workbuddy/scripts/microduck-stand-walk/md_ps5_remote_gateway.py`，4 负对照；`BUTTON_MAP` 全方法 + 安全门 |
| 板栈探针 | 10/10 | `md_ps5_pad_stack_probe_board.py`（BlueZ 5.82、UserspaceHID=false、内核 hidp） |
| 可行性判据 | 6/6，真证据 9 PASS ⇒ `PS5_BOARD_NOT_PAIRED` | `md_ps5_remote_feasibility_judge.py` |

**安全关键（B22 反例）**：padd 第二段 Start 用 `robot.enable {on:false,toggle:true}`——control48
一手证明 guard 拒绝时 toggle 型会 `request_init()` 并回 accepted:true 对应物理动作。网关**刻意不映射
裸 toggle enable**，init/enable 两段式在物理门未开时一律 BLOCKED。Select 短按=`robot.relax`
是**功能停止（非急停）**，双足断力有风险，已订正措辞（12-05 EStop 文档）。

## 2. 现场放行步骤（须人在场，按顺序）

1. **物理配对**：手柄 Create+PS 进配对灯条闪 → `sudo robotctl pad pair`
   （aic8800 无线电失败按 `pair-a-gamepad.md` 的 `--pause-btd-on-pair` / `--weird-ble`）；
   `robotctl pad status` 两行都验；`bluetoothctl list` 应出现 Sony 设备、`/dev/input` 出现 DualSense 节点。
2. **padd.service 恢复**：12-05 时 FAILED 根因是舵机总线 15 ID Sync Read 超时（非手柄）——
   总线恢复后 padd 才会 active。现场先确认总线 fresh，否则配对成功也没消费者。
3. **物理门**：零位 fold 0x0B 重校→回 HOME→五项判据（人摆姿）；homed=true、torque 按需、
   policy 状态确认。**手柄未配对时走路无速度来源**，配对+物理门两者齐才谈真遥控。
4. **走网关**：`md_ps5_remote_gateway.py --events <手柄事件.json> --gate <ai-intent-surface.json>`
   编译计划；物理门未开时输出 `PLAN_ONLY`（只编译不执行），桥接真实执行须另评估安全门 + deadman + 授权。

## 3. 按键→intent 映射（网关已固化，供现场核对）

Start 两段式（未 up→`robot.init`，再按→`robot.enable {on:false,toggle:true}`）、
Y 头模式、B 姿态模式、A/X/LB/RB/DPadDown 可绑定 skill、Select 短按 `robot.relax`（功能停止非急停）/
长按 2s shutdown、DPadRight rebootMotors、DPadUp 3s setMode、双摇杆→`robot.move`/`head`、
扳机→mouth/sound；死区 0.1，50 Hz。

## 4. 边界与风险

- 本包全程只读 + 文档，未刷板、未配对、未发写意图、未启 torque。
- `plan_only` 输出 ≠ 真遥控；真执行须重新评估安全门 + deadman + 授权。
- 双足断力风险：`relax` 是功能停止非急停；独立硬件 E-Stop 需用户拍板 + 硬件设计（未做）。
- 配对手柄会改变 autonomous 抢占可见性（A6：hello 带 `client` 字段被 v40 固件 -32602 拒，api=0 降级）——
  与自主决策放行共用现场窗口时须一起验。

## 5. 一手证据索引

- 主调研：`microduck-PS5遥控可行性-栈支持但板未配对-padd离线plan-only网关-2026-12-05.md`
- EStop 订正：`microduck-EStop故障域开源对照-软件停止非急停-双足断力风险-2026-12-05.md`
- 脚本：`md_ps5_remote_gateway.py`（18/18）、`md_ps5_pad_stack_probe_board.py`（10/10）、
  `md_ps5_remote_feasibility_judge.py`（6/6）
- 证据 JSON：`ps5-pad-stack-probe.json`、`ai-intent-surface.json`
