# Bimo(the-bimo-project) 借鉴判据 — 2026-12-11

## 结论先行

完整 clone `mekion/the-bimo-project`（v1.1.0, Apache-2.0）到本地
`.upstream/the-bimo-project-main`（用户 2026-12-11 提供路径），**逐文件**深挖
（非 WebFetch 猜层级）。做成两个离线判据工具，接入五层固化。

**核心发现：Bimo 与我方 MicroDuck 高度同构**（8×STS3215 / BNO08x / 4×ToF /
RL sim-to-real / 20Hz 闭环），其中三条是**独立一手佐证**，一条是**同构 bug**：

| 发现 | 一手出处 | 判定 | 对我方意义 |
|---|---|---|---|
| IMU 用 `SH2_GYRO_INTEGRATED_RV`（陀螺积分四元数），姿态+角速度同报告 | `MCU/micro_bimo_nn.ino:155,275`、`MCU/CHANGELOG.md:90-91` | INDEPENDENT_CONFIRM | 独立佐证 kissqy 结论：走路时不信芯片姿态，须陀螺积分 |
| 官方修 `cmd_actions` 无 clamp 每步累加漂出关节限（winding-up） | `CHANGELOG.md:27` | SAME_BUG_CLASS | 与我方 ONNX 无界(|action|max=278、14/14 越界)同构 ⇒ 每步 clamp 不是过度设计 |
| 全库无 deadman/E-Stop/watchdog，靠 servoMin/Max + WritePosEx 限 | 全库 grep 无命中 | INDEPENDENT_CONFIRM | 佐证我方 E-Stop 移除后「软件停止+人在场」是行业常见边界 |
| 执行器 sys-ID：带宽 3.113Hz / 齿隙 1.0-2.4° / 延迟~5ms / 扭矩 2.7-2.94Nm×24 | `IsaacLab/bimo/actuators/STS3215.py`、`bimo_task_env.py` | PORTABLE_IDEA | 建模思想可借，参数不可跨控制器照搬（STS3215@IsaacLab ≠ HD1910 P=5） |
| 坐稳取 10 帧均值标 roll/pitch 零偏 | `BimoAPI/bimo/bimo.py:update_imu_offsets` | PORTABLE_IDEA | 可作辅助零偏，但不能替代 0x0B/五项零位重校（BLOCKED） |

## 两个判据工具

1. `microduck-android-app/tools/verify_bimo_contrast_judge.py`
   - 真读本地源码（regex 解析），分层判定 5 项；主判 `BIMO_CONTRAST_OK`、selftest 6/6
   - 负对照：把陀螺积分说成芯片姿态、把 winding-up 判成"我方无风险"、把 Bimo sys-ID 参数直接当 HD1910 参数 ⇒ 必红
2. `microduck-android-app/tools/verify_bimo_cpg_judge.py`
   - 用 `ast.literal_eval` 真解析一手 `cpg.py` 的 104 个傅里叶系数 + `AMP_GAIN={0:1.7,1:1.7,2:1,3:1,4:2,5:2,6:1.5,7:1.5}`，K=6
   - 真算验证：双足镜像律（奇次谐波反号、偶次同号 = cos/sin 的 φ→φ+π 奇偶性）、周期性、ramp-up（omega 运行时可变）、amp_gain 只作用于谐波不改 a0
   - **关节发现**：肩关节 a0 左右差恰 `3.804532-(-2.195468)=6.0°`（整数）——是 per-robot 直线偏置（同 `CENTER_VALUE`），非 bug；"修平"丢直线修正（与 ankle_right frame gauge 同型）
   - 主判 `CPG_MATH_OK`、selftest 8/8；3 个负对照（翻奇次谐波符号 / gain 误用于 a0 / 肩 a0 修平）必红

## 门禁与固化

- 两工具声明 `--selftest`，被 `check_all_app_gates.py` 自动发现；App 门禁 32 项 ALL_PASS
- 台账 `sim-truth` 6 合 1 → **8 合 1**（triggers 加 Bimo/CPG/傅里叶步态/陀螺积分/winding-up/执行器系统辨识）；CLI selftest 21→23、MCP 16→18
- 🔴 踩坑复现：统一门禁 `selftest_all.sh:1391-1409` 硬编码 `21/21`/`16/16`/`+37`，CLI/MCP 自检数一变就 `TOOLBOX_GATE_FAIL`（rc 全 0 却判红）。四处同步为 `23/23`/`18/18`/`+41` 后 `ALL_SELFTESTS_PASS rc=0`。判据数 2020→**2024**
- Skill `microduck-toolbox` + `references/tools.md`、知识库 `MEMORY.md` 已同步

## 边界

- 全部判据**板离线零写**，只证源码数学/物理等价与工程实践，**不证真机**。
- Bimo 自身状态：RL sim-to-real 仅 forward walking，CPG 全向；CAD/电路/预训练权重仍 `coming soon`；无硬件 E-Stop。
- `ship_verdict=NOT_SHIPPABLE` 不变；`0x0B`/五项零位重校仍 BLOCKED（需人摆 fold 姿+写前拍板）。
- 借鉴 ≠ 照搬：参数/时间基准/字段/控制器 law 均须用我机数据重定。
