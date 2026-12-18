# 仿真深跑：起身判据假绿发现（2026-12-18）

## 一句话结论

用户要求"继续研究 + 仿真跑一遍看有没有问题"。真跑了 4 组仿真，**抓到一个真问题**：
`eval_standup.py` 用 trunk **朝向**（z-up）判坐→站任务，坐姿也竖直 ⇒ 报 100% "成功"，
但用 trunk **高度**（真正的坐→站量）重判只有 **60.9%**——**假绿 37.5 个百分点**。
新写 `eval_standup_height.py` 正确仪器并纳入门禁（全量 52/52 ALL_PASS）。

## 跑了什么（都真跑，纯离线，零物理动作）

| # | 仿真 | 结果 | 判定 |
|---|---|---|---|
| S1 | `eval_standup.py` 坐→站 model_3999.pt，64env×3seed×6s | z-up 成功 100%、摔 0%、max_zup 1.0 | 原判据报绿 |
| S2 | `eval_standup_height.py` 同 checkpoint 高度口径重判 | z-up 96.9% vs **高度 60.9%**，gap 37.5pp | **抓到假绿** |
| S3 | `rehearse_hd1910.py --plant m5` 本鸭 walk ONNX，cmd0/cmd0.4×6s | cmd0 vx=0.0001 不摔；cmd0.4 vx=0.3444 不摔、tilt 7.3° | 与 12-16 基线一致，无回归 |
| S4 | `cargo test -p autod --lib`（WSL2/GNU）决策/避障/起身看门狗单测 | 40 passed / 0 failed | 复现 12-16 结论 |

## 核心发现 F1：`eval_standup.py` 判据假绿

### 证据（一手源码 file:line）
- `microduck_standup_env_cfg.py:1-8`：任务定义就是 **sitting → standing**，trunk z 从 ≈0.06 升到 ≈0.115。
- `microduck_standup_env_cfg.py:88/92`：`SIT_Z=0.060`、`STAND_Z=0.115`（SOURCE_FIRSTHAND）。
- `microduck_standup_env_cfg.py:701-737`：reset 是**四姿态混合**——face_down 20% / face_up 0%（课程后期引入）/ sitting 40% / **standing 40%**。
- `eval_standup.py:174-205`：成功 = `max z_up>0.9` + `final z_up>0.85` + 无 fall reset，**全程只读 `body_link_quat_w`，从不读 `body_link_pos_w` 高度**。

### 为什么会假绿
坐姿和站姿的 trunk **都是竖直的**，z_up≈1.0。`z_up>0.9` 测的是"朝向没倒"，不是"站起来了"。
所以鸭子全程坐着不动也能拿 100% 成功。实测对照：

| 口径 | 成功率 | 说明 |
|---|---|---|
| 原 z-up（朝向） | 96.9% [96.1, 97.7] | 坐姿也竖直 ⇒ 虚高 |
| 高度（正确） | **60.9%** [57.8, 61.7] | started 低位 + rose + stayed 三门 |
| 假绿差 | **37.5pp** | `ZUP_JUDGE_OVERSTATES` |

高度轨迹：起点 0.0743m → 峰值 0.1209m → 终态 0.1157m（自校准站立高度 0.1181m，与 STAND_Z=0.115 吻合）。

### 口径边界（诚实说清）
- `started_seated=64.1%` 不是判据缺陷——reset 里 40% 本来就是 **standing 起点**（一开始就站着，不算"起身"），高度判据按设计把这部分排除；另外 face_down 起点高度 ≈0.044m 也满足 started 低位。
- 高度判据测的是"**从低位起来并保持**"，不是"终态直立"；这与 autod `getup.rs` 的 up-for-a-while 精神一致（单帧直立不算）。
- 这是**评测仪器问题**，不是策略退化：策略本身 rose=100%、stayed=96.9%，起了但没稳住/起点状态的组合才是 60.9%。

### 影响
此前任何用 `eval_standup.py success≈100%` 支撑的"起身能力"结论都不能采信。
真机起身验证必须用高度/姿态双口径，不能用 z-up 单口径。

## 新工具 `eval_standup_height.py`

- 读 `body_link_pos_w[:, trunk_idx, 2]` 高度（不是 quat）。
- 85 分位自校准站立高度（复用 `eval_ground_pick.py:255-260` 口径，避免硬编码阈值）。
- `REF_` 前缀阈值由调用方传入：`start_tol=0.020` / `rise_frac=0.90` / `stay_frac=0.90`。
- 双口径并排输出 + `false_green_gap` 机器可读字段。
- `--selftest` 11/11（含 2 条篡改负对照：改回 z-up 判据、去掉自校准改硬编码，都必须被抓）。
- 已登记 `line_labels.json` 的 `TRAINING` 线（coverage gap=0），全量门禁 **52/52 ALL_PASS**（从 51 涨到 52，动态发现生效）。

## 三个已知边界（非本轮新问题）

1. **yawΔ=-149°**：cmd0.4 彩排航向不受控。12-16 `yaw-diagnosis.json` 已记录——策略 obs 61D 里**没有 yaw 误差项**，无法感知自己偏航。这对避障是硬伤：航向不受控就没法可靠转向。要真避障需先补 heading。
2. **跨 plant 不可比**：S1/S2 同 plant(kp8)、S3 按训练 plant m5 彩排，三者不同仪器，读数不可纵比。
3. **仿真 ≠ 真机**：`ship_verdict=NOT_SHIPPABLE` 不变。起身/0x0B/走路/低压四项现场物理闭环仍卡在扶机放行，本轮零物理动作。

## 工具链坑（已定位，非代码问题）
- Windows cargo 的 MSVC linker 报 `link: extra operand`（环境变量 `link` 冲突），改用 WSL2 + GNU linker 复跑成功——与 12-16 同法。
- 新增 `--selftest` 工具触发 `line_contract.py` / `check_contract_status.py` 的 coverage gap 门禁；按单一真源在 `line_labels.json` 登记后恢复全绿，未降低判据。

## 证据
- `.workbuddy/evidence/sim-deep-20261218/verdict.json`（总判定 + 4 组仿真 + F1 证据链）
- `standup-full.json` / `standup-height-full.json` / `rehearse-cmd0-m5.json` / `rehearse-cmd04-m5.json`
- 新工具 `microduck-software/tools/hd1910/eval_standup_height.py`

## 下一步
1. 用高度口径 sweep 其它 standup checkpoint，看 60.9% 是否随迭代提升（外层 sweep 纪律，别信最后一步）。
2. 现场放行后真机起身用高度/姿态双口径判，不用 z-up 单口径。
3. 避障的 yaw 缺口是已知硬伤，要真避障先解决航向受控。
