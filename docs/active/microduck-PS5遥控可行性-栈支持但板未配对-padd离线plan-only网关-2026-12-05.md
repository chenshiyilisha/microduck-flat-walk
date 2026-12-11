# MicroDuck PS5 DualSense 遥控：栈支持但板未配对 + plan-only 网关（2026-12-05）

_用户新需求「加一个 PS5 遥控控制功能」。全程只读+一手查证，未改板、未配对、未发写意图、未启 torque。_
_结论：`PS5_BOARD_NOT_PAIRED` —— 软件栈原生支持 BT DualSense，但板上没有配对手柄且 padd.service 因舵机总线掉线 FAILED；物理门关，遥控网关只能出 plan-only。_

## 0 一手依据（源码代按板上 build 锚）

1. **官方栈原生支持 DualSense**：`pollen-v0.15.1-full/padd/src/main.rs` 明确「padd 是 intent client，gilrs 读手柄 → 转 intent → robotd.sock」，配对文档 `docs/robot/pair-a-gamepad.md:15` 写「On a DualSense: hold Create and PS together until the light bar flashes」，`sudo robotctl pad pair`。DualSense 不是要新写的驱动，是官方已支持的手柄类型。
2. **板上 gilrs 版本锚**：control48 padd `Cargo.toml`（GitHub blob `66ab958a246b596b63190c56992b6d93e1cf323d`，按 tree sha `0791fcd44f71...` 取）`gilrs = "0.11"`，与本地 cargo 副本 gilrs 0.11.2 同系列。Cargo.toml 注释一手写：「the same Xbox controller reports different codes over USB and Bluetooth」——正是 SDL 映射库要为两种 bus 各给一套映射的原因。
3. **gilrs SDL 映射库含 4 条 Linux PS5 Controller (054c:0ce6) 条目**，其中两条 `050000004c050000e60c...` 前缀（bus=5 Bluetooth）明确是 BT DualSense：
   ```
   050000004c050000e60c000000010000,PS5 Controller,a:b1,b:b2,...platform:Linux,
   050000004c050000e60c000000810000,PS5 Controller,a:b0,b:b1,...platform:Linux,
   ```
   两套不同按钮编号 = hid-playstation 驱动接管时一套、hid-generic 裸 BT 时另一套。**所以 `CONFIG_HID_PLAYSTATION` 不是 BT DualSense 可用性的硬前提**（内核 `hid-playstation.c` 一手：BT input report 0x31 需 CRC32 校验+专用解析，但映射库已为 hid-generic 在 BT 下另给映射；Radxa 论坛 29794 也实证未启用该模块时 hid-generic 仍识别 DualSense 为基本 Gamepad，只是触摸板/高级特性缺失）。
4. **按键→intent 映射逐条锚定 padd main() 事件循环**：Start 两段式（未 up→`robot.init`，再按→`robot.enable {on:false,toggle:true}`）、Y 头模式、B 姿态模式、A/X/LB/RB/DPadDown 可绑定 skill、Select 短按释放 `robot.relax` / 长按2s shutdown、DPadRight rebootMotors、DPadUp 3s setMode、双摇杆→robot.move/head、扳机→mouth/sound。死区 0.1，50 Hz。

## 1 板级只读实证（`ps5-pad-stack-probe.json`）

| 项 | 实测 | 判定 |
|---|---|---|
| 内核 | `6.1.115-vendor-rk35xx` | 现代内核 |
| `CONFIG_HID_PLAYSTATION` | `# ... is not set`，模块未加载 | disabled（不阻断基本按键，缺触摸板/IMU/触觉） |
| BlueZ | `bluetoothctl 5.82` | 在位 |
| `UserspaceHID` | `false`（走内核 hidp） | 已优化，BT 手柄低 CPU |
| `Privacy` | 配置注释掉（默认 off） | 若实际配对失败需按 pair-a-gamepad.md §Privacy 排查 |
| `Pairable` | `no` | 当前不可配对（官方 `pad pair` 会临时开） |
| 已配对设备 | 无（`bluetoothctl list` 只有控制器自身） | **无 PS5 手柄配对** |
| `/dev/input` | 只有 hdmi/power 键，无 Sony 节点 | **无 DS 设备节点** |
| `pad.status` | `pad none paired — run: sudo robotctl pad pair` | 官方配对路径存在 |
| `padd.service` | **FAILED status=78** | 启动门第2/4步全 15 舵机 Sync Read 超时（总线又掉线，与 15:36 全 fresh 状态不同） |

**踩坑**：BlueZ 5.82 已删除 `paired-devices` 命令，探针首版用它误判「无配对设备」；改用 `bluetoothctl list`。另 `has_dualsense()` 首版用裸 `wireless controller` 做判据，Xbox 也叫这个名字 → 负对照 `ds-no` 抓出假绿，改用 `dualsense/dualshock/sony interactive`。

## 2 固化工具（3 个，全部带负对照）

| 工具 | 作用 | 自检 |
|---|---|---|
| `md_ps5_pad_stack_probe_board.py` | 板侧只读栈探针（内核/BlueZ/配对/输入节点/padd） | 10/10（2 负对照） |
| `md_ps5_remote_feasibility_judge.py` | 多源分层判定：栈兼容 / 未配对 / padd 未就绪 / 就绪但走不了 | 6/6（4 负对照）；真证据 9 PASS ⇒ `PS5_BOARD_NOT_PAIRED` |
| `md_ps5_remote_gateway.py` | DualSense 按键/摇杆 → intent 映射 + 安全门裁决，默认 `DRY_RUN_NO_BOARD_WRITE` | 18/18（4 负对照） |
| `md_ps5_remote_judge.py` | 真计划安全判定（会动全 BLOCKED / harmless PLAN_ONLY / 无 toggle 升级） | 14/14（3 负对照） ⇒ `PS5_REMOTE_PLAN_SAFE` |

**安全关键（B22 反例约束）**：padd 第二段 Start 用 `robot.enable {on:false,toggle:true}`——control48 一手证明 guard 拒绝时 toggle 型会 `request_init()` 并回 accepted:true 对应物理动作。本网关**刻意不映射裸 toggle enable**，init/enable 两段式在物理门未开时一律 BLOCKED。

**真计划证据**（`ps5-remote-plan.json`，用 `ai-intent-surface.json` 真门控快照）：
```
Start/South/LeftTrigger/Select/left_y/right_x -> BLOCKED safety_gate_closed [torque_off, not_homed, policy_off]
DPadRight -> BLOCKED method_absent_on_board（板上 13 方法面无 robot.rebootMotors）
RightTrigger2 -> PLAN_ONLY harmless_intent_dryrun
```

## 3 门禁接入

`selftest_all.sh` §4.32：可行性判定器 selftest 6 + 真证据 9 + 网关 selftest 18 + plan judge 14 = **53 判据**，判据 929→**982**，全量 `ALL_SELFTESTS_PASS` rc=0。

## 4 未闭环 / 下一步（诚实边界）

1. **物理配对**（需用户拿 PS5 手柄）：手柄 Create+PS 进配对灯条闪 → `sudo robotctl pad pair`（aic8800 无线电若失败按 pair-a-gamepad.md 的 `--pause-btd-on-pair` / `--weird-ble`）；`robotctl pad status` 两行都验；`bluetoothctl list` 应出现 Sony 设备、`/dev/input` 应出现 DualSense 节点。
2. **padd.service 恢复**：当前 FAILED 根因是舵机总线 15 ID Sync Read 超时（非手柄）；总线恢复后 padd 才会 active。这是与 PS5 无关的前置。
3. **物理门**：零位仍样机指纹、homed=false、torque=false、policy=false ⇒ 即使配对成功，网关仍只出 plan-only，不会动。要真遥控必须先完成 fold 0x0B 重校→回 HOME→五项判据（需人摆姿）。
4. **触摸板/IMU/触觉**：`CONFIG_HID_PLAYSTATION` 未启用，这些高级特性不可用；基本按键/摇杆走 hid-generic 映射正常。若将来要 IMU 头部控制（padd Y），需要内核模块（重编内核，高风险，不在当前授权范围）。
5. **执行路径**：即使物理门开，plan→execute 仍须重新评估安全门 + deadman + 授权，本网关当前只编译计划不连板。

`ship_verdict=NOT_SHIPPABLE` 不变。
