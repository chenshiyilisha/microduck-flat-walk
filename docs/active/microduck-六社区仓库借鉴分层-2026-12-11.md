# 六个社区仓库/工具借鉴分层判定（2026-12-11）

_工具 `.workbuddy/scripts/microduck-stable-motion/md_community_repos_contrast_judge.py`（自检 10/10，含 6 条负对照）。证据 `.workbuddy/evidence/community-repos-contrast-20261211.json`。_

## 用户给的六个对象

`LuwuDynamics/xgoduck_hardware`、`joyandai/openmicroduck`、`MHDuck/microduck`、`mjy2002/microduck-maker`（MicroDuck Maker）、Microduck Training Studio（kissqy R1.5.27 / Liangjin5437）、LuwuDynamics 组织。另有微信清单 19 款开源人形（GitHubStore 2026-11-02）作背景。

## 🔴 先纠一个当场错误（用户 2026-12-11 纠正）

我最初把 Microban 说成"跟我们舵机型号一致"——**错**。SSOT §8/订正⑧ 钉死：本项目 = **飞特 HD-1910-C001 / feetech_hls / 500k / ID1-15**；官方 pollen 线 = Dynamixel XL330-M288-T。两条线。**任何 XL330 的针序/电压/电流环/BAM 参数不可照搬**。微信清单 19 款无一用 HD-1910（Open Duck Mini=xc330/xl330-M288-T、ROBOTIS MINI=XL-320、余多 MG90S/SG90）⇒ 舵机层全部不可借。

## 分层结论（一手 README/源码逐项判定）

| 对象 | 层 | 舵机/IMU 线 | 判定 |
|---|---|---|---|
| **OpenMicroDuck** (joyandai) | SAME_LINE | HD-1910-C001×15 + Radxa ZERO 3W + LSM6DSV16X 总线 ID200 | 最强同线互证：9 自训练 ONNX(含2教师)、V2 散热风扇/1mm 铝合金承力板/橡胶鞋底/可打印轮滑鞋。独立验证"换舵机必重训、官方 ONNX 不能即插即用"。结构改进思想可借，参数本机重测。 |
| **MicroDuck Maker** (mjy2002) | SAME_LINE | 飞特 HD-1910 专用 | 逐关节零位标定 3D 工作台、servo-debug、15 舵机编号装配对照、零位支架 STL、颈部连接板 KiCad。**但 0x0B 重校 BLOCKED 卡在"需人摆姿"物理前提，工具解不了，不解除 BLOCKED**。 |
| **MHDuck/microduck** | DIFF_LINE | HD1910 + **I²C BNO085**(/dev/i2c-3 @0x4B) | 舵机同线但 IMU 是独立 I²C 线程，**不是总线 ID200 契约**，不能互抄。fall 60°/0.2s、零位写 EEPROM、一键校准"零位2048摆直"与我方已知一致=互证。 |
| **xgoduck_hardware** (LuwuDynamics) | ALREADY | Arduino Uno Q + HLS1910(自有 ID) | 11-11 已深挖 docs 五份 + ROADMAP；11-30 新推送为 V2.3 3MF 结构。硬件不同线(Arduino≠Radxa)，参数不可借，无新增判据。 |
| **LuwuDynamics 组织** | ALREADY | 多产品线 | 11-11 已盘 25 仓清单 + 6 高价值仓文件树；鸭线外(骑行车/四足/机器狗/Robot OS)与本项无关。 |
| **Training Studio** (两套) | PRODUCT | kissqy=HD1910 / replica=双模型目录 | 队列训练/齿隙配方/标定导入/GPU监控/demo模式/预训练模型目录 = **产品工作台功能**，属 App 方向参考非判据。本仓 Studio 借鉴 13 条已落地、待补清零，不重复造。 |

## 禁借例（负对照固化）

1. **XL330 参数表**（OpenMicroDuck docs/servo.md 给了完整对照）：XL330 = 18g/288:1/3.7-6.0V/1Mbps/DXL2.0/针序 1=GND；我方 HD1910 = 20×34×23/320:1/4-8.4V/1Mbps/飞特包/**针序相反 1=Signal,3=GND**。照搬必错（SSOT 早已记录交叉 pin1↔pin3）。
2. **DXL2 addr124/12B 字段偏移**：本仓 `md_gyro_fusion_portability_judge` 标 `id200_layout=UNVERIFIED`（一手未给 12 字节内偏移）。OpenMicroDuck 给的 `0x4D44 / addr56-15B` 偏移（陀螺@0/2/4 int16 17.5mdps/LSB、四元数 xyz@6/8/10 binary16、w 重建、全0=保留上一帧、`0x8000` 才是单位姿态、状态位@69、加速度@136 0.122mg/LSB）属**另一块**，不能填进 DXL2 的空格。Absent≠证据。

## 可借但要落地的两点（本轮不改，记录待办）

- **IMU 0x4D44 块语义补充**：全0四元数=沿用上一帧（不是直立）、`0x8000` 负零才是单位姿态、状态位 4 种、加速度@136。本仓 `verify_imu_chain.py` / `check_imu_bridge.py` 已覆盖 binary16 解码，但文档层缺"全0≠直立"这条防假绿语义。记入知识库，**不新造工具**（已有工具链覆盖，且板离线无法验真）。
- **V2 结构改进**（风扇/钣金/脚贴/轮滑鞋）：结构层，改质量分布⇒必须重训+重测，不是纯软件可借。

## 边界

一手 README/源码对照分层，**不证真机、不解除任何 BLOCKED**：0x0B 零位重校、ToF 带盖标定、50Hz 真帧、目视手感全部不变。`ship_verdict=NOT_SHIPPABLE`。
