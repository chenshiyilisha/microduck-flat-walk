# MicroDuck HOME ramp 起点构型静态重建 + 限位首帧硬钳跳变（2026-12-05）

> 判据纪律：UNVERIFIED≠PASS；本节全部是**静态重建 + 一手源码 + 已落板证**，未上板写寄存器、未发意图、未启 torque。数值精确复现不等于物理已发生。

## 1 问题与上轮边界

B23 证明 `HOME_RAMP=2s`、`homing_target()` 是逐关节线性插值、无路径规划，且权威表存在。但留下一个未量化问题：**ramp 的起点构型（当前样机零位）本身是什么、是否已经在机械限位内？** 如果起点超限，`target_raw()` 会在**第一帧**硬钳，所谓「2 秒平滑 ramp」实际带一个瞬跳。

## 2 一手链（映射确立，非猜测）

| 环节 | 一手来源 | 内容 |
|---|---|---|
| raw→角度 | control48 `feetech.rs:1220 position_rad` | `(raw − zero_raw) × TAU/4096 × direction` |
| 写目标钳制 | `feetech.rs:1228 target_raw` | 先 `radians.clamp(min,max)` 再算 raw，返回 clamp 标志 |
| 固件 HOME | `model.rs:284 DEFAULT_POSITION` | 15 关节、含 ±0.45 rad 项 |
| 训练 HOME | mjlab `microduck_constants.py:85 HOME_FRAME` | 14 项与 DEFAULT_POSITION **逐项相同**，注释指 STAND keyframe；mouth 不在 policy |
| 板级标定 | `hd1910-calibration.local.toml` | 15 关节 zero_raw=2048、direction=−1、各有 min_rad/max_rad |
| 板级 raw | `rezero-preflight.json` `native.joints` | 15 关节 position_raw |
| 板级误差 | 同文件 `home_start_guard.max_joint_error_deg` | **133.542965°** |
| MJCF 独立佐证 | `robot_allcollisions.xml` | neck_pitch 上限 60°、head_pitch 上限 90° |

## 3 决定性验证：133.54° 被静态精确复现

用 `position_rad(raw)` 对 `DEFAULT_POSITION`（排除 mouth，与固件 `home_start.rs:114-118` 一致）逐关节求最大偏差：

- 计算值 **133.543°**，板级 **133.542965°**，差 < 0.0001°；
- 最大误差关节 = **head_pitch**（153.54° − HOME 20° = 133.54°），次为 neck_pitch 130.5°、left_hip_pitch 109.4°。

这证明：板级 guard 的误差读数正是用这套 zero_raw/direction/HOME 映射算出来的 ⇒ **从 raw 静态重建当前构型有效**，不是假设。

## 4 新发现：起点构型 2 关节已超机械限位

| 关节 | 当前角 | 权威表限位 | 超出 | 首帧硬钳跳变 |
|---|---|---|---|---|
| **neck_pitch** | 150.47° | [−90°, **70°**] | +80.47° | **80.47°** |
| **head_pitch** | 153.54° | [−90°, **90°**] | +63.54° | **63.54°** |

两处均由 MJCF `jnt_range` 独立佐证（neck 上限更严，只有 60°）。其余 13 关节（含 4 条腿的髋/膝/踝）均在限位内——所以**头部瞬跳是腿部穿地风险之外的一个独立危险**：若此时 `toggle:true` 触发 Init，`target_raw()` 第一帧就会把头颈从 ~150° 拖到 70/90°，不是 2 秒匀速 ramp 的起点。

注意：`command_clamps_total` 至今为 0 只说明 policy/ramp 没跑过；一旦跑，这两个关节就是首批会被 clamp 计数的对象。

## 5 对「穿地」的诚实边界

曾用 MuJoCo `scene_allcollisions.xml` + 手工 `geom_size[2]` 估算脚底，得出「HOME 姿态穿地 1.86cm」——**该结论已撤回**：脚底碰撞体是 mesh（type 7），`geom_size` 不是 AABB 半径；改用 STL 顶点直接变换出现左右不对称（与 STAND keyframe 的对称性矛盾），mesh 局部坐标系不能直接套 `geom_xmat`。MuJoCo 原生接触检测在 STAND/INIT keyframe 下均 `ncon=0`（脚离地，无接触）。因此**本轮不给穿地量化结论**，只保留两条硬事实：①起点 2 关节超限（权威表+MJCF 双源）；②ramp 无路径规划（B23 源码不变量）。穿地与否须在安全窗口用真机观测。

## 6 固化与验证

- 工具 `.workbuddy/scripts/microduck-stand-walk/md_home_ramp_kinematic_audit.py`：19 判据，分 5 层——数据完整 4、133.54 复现 2、限位超限+首帧跳变 5、HOME 双源一致 2、源码不变量 6。
- selftest **11/11 负对照全红**：改 raw 破坏复现、改板误差、放宽 toml 限位、改 HOME 数组、改 HOME_FRAME、删 clamp、删 validate、删 ramp 线性插值、往 ramp 注入 `collision`、删 MJCF range、少一个关节。
- 真证据 **19 PASS / 0 FAIL**：`home-ramp-kinematic-audit.json`，复核 133.543°、`neck 80.47°/head 63.54°` 跳变、MJCF 佐证 `[['neck_pitch',60.0],['head_pitch',90.0]]`。
- 门禁 §4.31 +30，判据 899→**929**，全量 `ALL_SELFTESTS_PASS` rc=0（见 `_fullgate6.log`）。

## 7 结论与边界

- **静态事实**：当前零位命中样机指纹，起点构型头部两关节超权威限位；若发 toggle Init，首帧必被 `target_raw()` 硬钳（最大 80.47° 瞬跳），且整条 ramp 无机械干涉检查。
- **不是物理事实**：未上电、未 ramp、未观测 clamp 实际触发； MuJoCo 静态几何对 mesh 脚底的换算不可靠，穿地结论撤回。
- **可走仍 BLOCKED**：policy/torque/homed/guard 未解锁、零位样机指纹。真正闭环仍需本人摆 fold 姿做 0x0B 重校 → 回 HOME → 五项判据。`ship_verdict=NOT_SHIPPABLE` 不变。
- **实操含义**：在 0x0B 重校前，任何 intent client 发 `robot.enable {toggle:true}` 都不应被视为「无害回 HOME」——它会先制造一次头部大角度瞬跳。
