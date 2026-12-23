# OpenLoong-Dyn-Control 借鉴评估（2026-12-23）

## 0. 结论

**只有 1 项值得真借鉴（遥测逐帧完整性 fail-closed 写盘）；其余 3 项是「印证本板已做对」，整套 MPC/WBC/PVT/步态控制对本板不适用，不移植。**

- 仓库：`loongOpen/OpenLoong-Dyn-Control`，Apache-2.0，C++，396★，默认分支 `main`，最后推送 2025-05-27（GitHub API 一手）；定位「基于 MPC 与 WBC 的 31 DoF 全尺寸仿人（青龙）运动控制框架」（`README-zh.md` blob `2ff2524728b20e55` 行 1-9）。
- 本地研究副本：`.workbuddy/evidence/repos/openloong-dyn-control/`（核心源码 52/52 文件，406,613 B；跳过 `third_party/` 17,296 项与 68 MB 演示 GIF/STL）。Git smart HTTP 被本地代理 502 阻断，改用 GitHub `git/blobs` API 按文件树下载；文件树快照 `openloong-tree.json`（18,061 条目，`truncated=false`），下载脚本 `fetch_openloong_core.py`。
- 下面所有「文件+blob sha 前16+行号」均绑定该树，禁跨树混引。

## 1. 为什么不移植它的控制算法

| 维度 | OpenLoong 青龙 | 本板 MicroDuck（fanhao 基准） | 判决 |
|---|---|---|---|
| 自由度 | 31 DoF（7+7 臂、2 头、3 腰、6+6 腿），`Tutorial.md` blob `902ac97e13316e40:66` | 14 DoF 鸭形，65D obs / 15D action | 索引/关节编号全不同 |
| 执行器 | `PVT_Ctr` 位置-速度-力矩三环 + 齿轮比 + 力矩低通（`common/PVT_ctrl.cpp` blob `71ad89d2dac00119:79-110`） | 飞特 HD-1910-C001 位置舵机，`kp_fw=8`，无力矩闭环、无 BAM | PVT/力矩控制无物理落点 |
| 足底反馈 | 足底力传感器 `fL/fR` + 估计 `FL_est/FR_est`（`common/data_bus.h` blob `0faac6c25f4aed5e:25-26,34`；`algorithm/gait_scheduler.cpp` blob `ec4bfdc4ba64e724:133,147` 用 `Fz>=280 N`） | 无足底力传感器，`imu_to_dxl` ID200 仅姿态 | GaitScheduler / 触地判据不可套 |
| 路线 | 模型基 MPC + 分层 WBC + QP（pinocchio + qpOASES，`CMakeLists.txt` 行 9-21） | 65D RL 策略 + 上层「state→决策→intent→命令块」 | 两套控制范式，非增量关系 |

按项目铁律（fanhao 为适配总基准、65D 统一、官方骨架+硬件差异适配后才算走通），**不能把青龙的 MPC/WBC 参数或结构塞进本板策略链**。

## 2. 值得借鉴 / 印证 / 不采纳的逐项判决

| 项 | 一手依据 | 对本板判决 |
|---|---|---|
| **A. 遥测逐帧完整性 fail-closed**（唯一建议采纳） | `common/data_logger.cpp` blob `2873968595350710:22-33,53-56,114-122`：`addIterm` 声明字段名与长度，`startNewLine` 清零并置 `isItemDataIn=false`，`finishLine` 发现任何声明项未记录即 `throw std::runtime_error("Failed to rec item.")`，否则才写一行；同时自动产出 `matlabReadDataScript.txt` 列映射 | **值得借鉴**：本板 `md_perception_ring_v3.py:456-459` 缺字段时写 `None`，由下游 `md_perception_decision_bridge.py` 兜底，但**写盘侧没有「声明 schema 必须逐帧齐全」的硬闸门**。坐后倒 v3 探针与真机黑盒尤其需要：声明帧字段→每帧逐项校验+`age_s<=TOF_MAX_AGE_S`→不齐则拒写并报错，杜绝错误 90/93 类「部分/陈旧 JSON 被当 PASS」 |
| **B. 单一 DataBus + 读-算-写分层** | `common/data_bus.h` blob `0faac6c25f4aed5e:15-160`；`README-zh.md` blob `2ff2524728b20e55:15-17`「应用总线进行模块间数据交互…读取-计算-写入」 | **印证已做对**：本板感知环 `state→decision→intent→robot.move/head/pose/mouth` 同构，无需改动 |
| **C. 任务优先级（安全/接触优先，头部最后）** | `algorithm/wbc_priority.cpp` blob `e811f8b537a14784:69-75,90-96`：walk `static_Contact > PosRot > SwingLeg`，stand `static_Contact > CoMXY_HipRPY > Pz > HandTrack > HeadRP` | **印证已做对**：本板 `gate_ok=false → zero_intents()`、`avoid` 抢占 gaze，优先级顺序一致 |
| **D. 名称绑定 + 缺失硬中止** | `sim_interface/MJ_interface.cpp` blob `906c5ef62f4ae772:24-40`：`mj_name2id` 查不到即 `std::terminate()`；`:46-50,61-87` 用 `sensor_adr[sensorId]`（`README-zh.md` blob `2ff2524728b20e55:27-29` 更新日志 2024.08.12 修过传感器 ID 提取错误） | **印证已做对**：本板静态扫描门禁（137 tools / 4385 判据）已覆盖 qpos 地址、sensor ID、错误 93 各项 |
| **E. 6 状态 Eul/W 卡尔曼 + 触地信赖域** | `algorithm/Eul_W_filter.cpp` blob `976068a177c8813e:20-63`；`algorithm/StateEst.cpp` blob `407125c7cd507118:179-212,215-330` | **不采纳**：本板已有 `md_head_imu_consistency.py`（`dg/dt=-ω×g` 物理率 + Rodrigues 6° 阈值，源自 fanhao BNO085 落脚跳变一手文档），比通用 Eul/W 滤波更贴本硬件；且触地信赖域依赖本板没有的足底力 |
| **F. QP 失败保持上周期解 + `qpStatus`/`nWSR` 遥测** | `algorithm/wbc_priority.cpp` blob `e811f8b537a14784:351-395`；`algorithm/mpc.cpp` blob `6d2ef2fddf3e6604:474-491` | **不采纳保持上周期**：本板 intent 带 TTL，陈旧解比零命令更危险，应继续 fail-closed；`qp_status`→桥状态遥测则已由感知环覆盖 |
| **G. `LPF_Fst` 一阶低通（`fc, Ts` 参数化）** | `math/LPF_fst.cpp` blob `280efa6360a516dc:17-35` | **不采纳**：`md_tof_floor_model.py`/`md_tof_nav_onnx.py` 已有显式时间窗与 TTL，无需再叠低通引入延迟 |
| **H. 楼梯场景 / 盲踩障碍 demo** | `demo/walk_wbc_staircase.cpp` blob `f31b395cb70727cc:25,45-54`；`README-zh.md` 行 7-9 | **不采纳**：本板多地形用 65D mjlab rough 加固 5/5 重训，非模型基步态规划 |

## 3. 已落地（2026-12-23 17:25，单变量；提交 `c2da4ed`）

1. 新增 `_ssh_helper/md_frame_completeness.py`（`--selftest` **15/15 ALL_PASS**，含 8 项负对照）：声明字段 + 类型/有限性 + `age_s<=0.25` + ToF 64 格与 `valid_count` 交叉校验；`FrameWriter.flush()` 全帧通过才原子落盘，任一半帧则整批拒写、不产生证据文件。`center_min_m=None` 显式标为 `nullable`（测量到的「无有效回波」≠ 缺字段）。
2. 接入 `md_perception_ring_v3.py`（`--selftest` **19/19→22/22 ALL_PASS`）：ToF 帧入列前过 `validate_frame`，半帧/陈旧帧记入 `errors` 并跳过，使 `R["ok"]=False`；保留此前同文件未提交的 nav_pad 指标增量。
3. 接入坐后倒板上探针 `probe_sit_backfall.py`：单文件自包含 `validate_results()`（skip/完整两类行各有声明字段 + 数值有限性），写 `/tmp/sit_backfall_result.json` 前校验，失败 `FRAME_COMPLETE FAIL` + RC=7 不落盘；离线函数正反对照 4/4 PASS。
4. 接入上线全链 `md_board_online_flash_all.py` CHECKS：**17/17 → 18/18 ALL_PASS**；`--online-ready` 离线仍 `BOARD_NOT_READY` RC=2 零写入、终版 ARM ELF sha `f0a67a03…` 不变。
5. 边界：未改 65D obs / control.69 / 训练底座 / 在跑训练；板离线、物理门未开，`ship_verdict=NOT_SHIPPABLE` 不变。

## 4. 65D 与训练底座要不要按这个思路补？——**不需要**

一手核对（65D+HD-1910 副本 `mr65d-src-hd1910`）：

| 层 | 失效模式 | 已有防护 | 判决 |
|---|---|---|---|
| 65D obs | 同一步 `mjData` 同步计算，无异步缺字段/帧龄 | `tasks/mdp.py:1186-1235` `robot_state_is_nan`：非有限 `joint_pos/vel`、`root_link_pos/quat/lin_vel/ang_vel`、接触力传感器即刻终止该 env 并 reset，防 NaN 进 obs 触发 rsl_rl `check_nan`；`_RewardManager.compute` `:35-43` 与 advantages/returns `:58-59` 做 `nan_to_num` | **不补**：无「缺字段/陈旧」状态；改 obs 契约违 65D 铁律 |
| 训练日志/导出 | 指标写盘、ONNX 输出 | `publish/manifest.py:366-369` 推理输出 `np.isfinite` 否则 `ManifestError`；`md_65d_manifest.py --check-onnx` 20/20 | **不补**：已有出口 fail-closed；训练热路径加冗余须按 AGENTS.md:2 重训，零收益 |

OpenLoong `DataLogger::finishLine` 针对的是**异步遥测写盘**（多个独立模块各自往 DataBus 填字段，易漏填/填旧值），对应本板**上层感知环 + 真机证据 JSON**，正是本次落地范围；与训练底座的同步仿真状态是两类失效模式，不混用。

## 5. 边界

本评估与落地均为**离线源码事实核对**，未编译、未上板、未改任何在役脚本或训练底座。板 `192.168.50.216` 离线、物理门未开、HD-1910 重训暂停等用户指令，`ship_verdict=NOT_SHIPPABLE` 不变。
