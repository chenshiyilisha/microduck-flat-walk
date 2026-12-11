# MicroDuck 关节限位权威表订正 + HOME ramp 无路径规划

日期：2026-12-05（第七轮循环深挖）
触发：用户「继续研究，有问题就查资料」
边界：control48 一手源码 + 已落板级证据，未改板、未发写意图。
判定：`JOINT_LIMIT_AUTHORITY_PRESENT_HOMEPATH_UNPLANNED`。

---

## 1. 订正：上一轮「无上位机权威表」是源码代误判

上一轮 B20 基于 `.upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full/duck-control/src/safety.rs` 的 `value.clamp(ACTUATOR_MIN, ACTUATOR_MAX)` 得出「源码只有舵机行程 clamp，无 Poppy 式上位机零位/限位表，坐实零位掉电丢风险」。

本轮核 control48（板上 build `replica-imu-verify-control.48` 对应源码代）发现**完整每关节物理限位权威表**：

| 位置 | 一手证据 |
|---|---|
| `duck-control/src/feetech.rs:1228 target_raw()` | 注释「Clamp to measured mechanical limits, never wrap a single-turn joint across its hard stop」；`radians.clamp(min, max)`、非有限拒写、单圈 `[0,4095]` 校验、返回 `bounded != radians` |
| `duck-control/src/feetech.rs:1319 validate()` | 15 关节齐全、`min<max` finite、`HOME 必须落在 [min,max]`、两端 raw 不跨编码器边界；任一不满足拒绝加载 |
| `duck-control/src/feetech.rs:2192 apply()` | 每目标经 `target_raw()`，累计 `command_clamps_total` |
| `robotd/src/feetech_commissioning.rs:425/970` | 标定时验证两端点；移动命令拒绝「exceeds this joint's saved physical limits」 |
| 板级 `hd1910-calibration.local.toml` | 15 关节各有 `zero_raw/direction/calibrated/min_rad/max_rad`，`imu_mount_quat` 单位四元数、`motion_enabled=false` |

板级 `command_clamps_total=0`（`rezero-preflight.json`）表示 policy/ramp 未启、限位从未被触发，**不是限位无效**。板级 `healthy=true`（`cli-health-post-repair.json`）蕴含固件 `validate()` 已接受该限位表与 HOME。

结论：权威表在 control48 存在且写入路径强制钳制；「零位掉电丢」风险仍未解除，但其机制须按本源码代重述——12-02 的 0x0B `md-rezero-applied` 15/15 `offset_changed=true`，而当前关节反馈 raw 仍命中样机指纹（2020/2068/1102/1027/…），说明 EEPROM 零位与软件权威表的对齐尚未在掉电后保持。

## 2. 新风险点：HOME ramp 只钳端点，不规划中间构型

`robotd/src/main.rs`：
- `HOME_RAMP = Duration::from_secs(2)`（第 127 行）；
- `Bringup::homing_target()`（第 1730 行）：
  ```rust
  *slot = from[i] + (deployment::home()[i] - from[i]) * t;
  ```
  逐关节**线性插值**，无任何 collision / trajectory / path_plan 符号；
- ramp 目标经 `safety.apply()` → `target_raw()`，后者只把**每个目标**钳到该关节 `[min_rad, max_rad]`，不检查多关节组合出的中间构型是否撞地/自碰。

即：端点合法性（validate 保证 HOME 在限位内）≠ 路径安全性。`max_joint_error_deg=133.54°` 意味着从当前 fold 姿到 HOME 是一次大角度 2 秒 ramp；限位表无法替代机械干涉检查。

这也是上一轮 toggle 升级反例的物理后果：AI 若发 `enable(toggle)` 触发 Init，走的就是这条**无路径规划**的 ramp。

## 3. 固化与验证

- 新工具 `md_joint_limit_authority_audit.py`：源码不变量 13（含「ramp 无路径规划」反向判据）+ toml 结构 7 + 板级 7。
- selftest **10/10 负对照全红**：删 clamp、删 NaN 门、删 validate HOME 检查、删 clamp 计数、往 ramp 注入 collision 检查、toml 关节数改 14、限位交叉、direction 改 0、build 改错、隐藏 clamps 字段。
- 真证据 **27 PASS / 0 FAIL / 1 WARN**（WARN 为历史结论订正标注）。证据 `joint-limit-authority-audit.json`。
- 接入门禁 §4.30（+37），判据 862 → **899**。
- 踩坑：最小测试文本的 `}` 缩进需与真实函数体一致（4 空格），否则函数体正则截取失败；`healthy` 字段在另一份 CLI 健康证据里，新增 `--health-json` 参数接入而非硬编码。

## 4. 边界

- 权威表存在 ≠ 零位已校准；`command_clamps_total=0` 是「没跑过」，不是「钳制有效」。
- ramp 无路径规划是静态源码事实，未实跑；物理门仍全关，`ship_verdict=NOT_SHIPPABLE` 不变。
- 0x0B 重校仍需人摆 fold 姿；重校后应在安全窗口做一次受控 Init，观察 `command_clamps_total` 是否增长、各关节 raw 是否落在权威表预期内——这才是限位有效性的实证。
