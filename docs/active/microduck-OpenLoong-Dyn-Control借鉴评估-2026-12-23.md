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

## 3. 若采纳 A 的最小改动规格（单变量，暂未执行）

1. 落点：坐后倒 v3 探针写盘器 + `md_perception_ring_v3.py` 记录器（**不动 65D obs、不动 control.69、不动在跑训练**）。
2. 动作：定义每类帧的 `REQUIRED_FIELDS`（含 `ts_ns`、`age_s`、`valid`、`source`、`gate_ok`）；写盘前逐帧断言「字段齐全 + 类型正确 + `age_s <= TOF_MAX_AGE_S(0.25)`」；任一不满足 → 抛错并**不落盘**，避免半帧证据混入审计。
3. 判据：负对照（删字段 / 把 `age_s` 调到 0.30）必须写盘失败；正对照全字段有效帧通过。与既有 17/17 总控一起跑，不降判据数。
4. 价值：直接补强「坐后倒根因未闭合」与错误 90/93 的防复发护栏；代价约 1 个脚本 + 单测，零物理风险。

## 4. 边界

本评估为**离线源码事实核对**，未编译、未上板、未改任何在役脚本或训练底座。板 `192.168.50.216` 离线、物理门未开、HD-1910 重训暂停等用户指令，`ship_verdict=NOT_SHIPPABLE` 不变。
