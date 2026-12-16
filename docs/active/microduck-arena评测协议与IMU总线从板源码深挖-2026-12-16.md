# arena 评测协议与 IMU 总线从板源码深挖（2026-12-16）

> 触发：用户「把 arena 的评测协议再深挖一层；IMU 总线从板实现也往源码里挖一下」。
> 范式沿用 2026-12-15/16 深挖：一手源码落证（GitHub API contents / 本地 clone）→
> 逐字锚 selfcheck（直接读真文件）→ 分层判定 → 证据 JSON → 六形态/门禁固化 → 诚实边界。
> 全程离线只读；零板写、零 intent、零 torque、零寄存器写、零训练启动。
> `ship_verdict=NOT_SHIPPABLE` 不变。

## 1. arena 评测协议深挖（判据 `md_arena_eval_protocol_20261216.py`）

一手来源：`api.github.com/pollen-robotics/microduck-arena`，README sha `c8ab7254`、
`evaluate.py` `14fe0f77`、`golden.py` `94b36ffc`、`constants.py` `b42fb4e9`、
`sprint-2m.toml` `c9b3c822` —— 落证 `.workbuddy/evidence/arena-deepdive-20261216/`。
真判 `ARENA_EVAL_PROTOCOL_DEEPDIVE_OK`，53 逐字锚、10/10 自检（含 5 负对照）。

比 README「5 扰动 seed × 全速度扫频」深一层的七层事实：

1. **L1 两阶段协议**：`evaluate.py` 明写 "find the speed it is best at, then prove it over
   every seed"。Stage 1 用 `seeds[0]`（**固定非随机**，保证重跑选同一批 finalist）扫全部
   速度；Stage 2 只对 finalist 跑全 seed，且复用 scan 自身那次——每个 finalist 只多 4 跑不是 5。
2. **L2 事件配置**（`sprint-2m.toml`）：`seeds=[1,2,3,4,5]`、扫频 `lo=0.20/hi=1.20/step=0.05`
   （21 个速度点）、`finalists=3`、`time_limit_s=50`、`metric=mean_finish_time`、跌倒
   `fall_gravity_z=-0.5` 持续 `fall_hold_s=0.3`。
3. **L3 防刷细节**：未完赛按 `time_limit_s` 计入均值（不能靠"不跑完"刷低时间）；取
   `(score, vx)` 最小，平局择**更低 vx**（同样成绩少要求=更稳）；finalist 除最快完赛者外，
   **补齐"走得最远却未完赛"的速度**——源码注释记实测：参考鸭 18 个扫描速度只 1 个完赛，
   且那是 1/5  seed 的偶然，若只取完赛者会把偶然当成绩。
4. **L4 回放**：取 lower-median 完赛 seed（非最好），让回放展示典型行为；全未完赛用 seed[0]，
   "失败也要可观看"。
5. **L5 物理指纹**（`golden.py`，★最强借鉴）：MuJoCo 3.12.0→3.13.0 让参考鸭 18.2s→44.9s
   （同策略同码），故 `MUJOCO_VERSION="3.10.0"` 硬 pin；基准按平台分开
   `Darwin-arm64:(8.666,0.50)` / `Linux-x86_64:(9.392,0.45)`（BAM 舵机混沌到 arm64/x86 差 8.4%，
   v3 MJCF 舵机只差 0.37%）；`TOLERANCE=0.02` 只在**同平台内**适用；golden check 同时被
   测试套件与 Docker 构建调用——物理不复现则**构建失败**，好过静默错误的排行榜。
6. **L6 版本隔离**（`constants.py`）：`RUNNER_VERSION=5`，任何物理/赛道/观测动作路径/时间
   语义变化都 bump；v2=扫频取代单点、v3=MuJoCo3.10、v4=BAM XL330 舵机取代 MJCF position
   舵机、v5=完赛计时到 physics step(5ms)；**只在同版本内比较**。
7. **L7 借鉴边界**：可借方法（两阶段扫频+全 seed 验证、DNF 计上限防刷、lower-median 回放、
   物理指纹+版本门禁+构建期复测）；禁搬数值（21 点/0.20-1.20、5 seed、8.666/9.392s、
   BAM XL330 与 50Hz、2% 容差）——arena 用 BAM XL330，本鸭是 HD1910 线。

## 2. IMU 总线从板源码深挖（判据 `md_imu_bus_slave_20261216.py`）

一手来源：本地 `.upstream/avanx-imu/firmware/`（interfaces.md + table.c + scs.c + main.c）、
`.upstream/community-kit/firmware/v1/docs/imu_to_dxl_protocol.md`、
`.upstream/hd1910m/.../feetech.rs`（本鸭对照）。真判 `IMU_BUS_SLAVE_DEEPDIVE_OK`，
50 逐字锚、11/11 自检（含 5 负对照）。

★**三条 IMU 线分层，禁混**（这是本项目反复踩的坑）：
- `avanx-imu`：AT32F425 + LSM6DSV16X，飞特 SCS 从机，ID200/1Mbps，**ft1910 官方线**；
  现有 robotd 用 DXL2（含 0x8A fast sync read），本板只应答 SCS，主机须改 SCS SYNC READ。
- `community-kit v1`：GD32F303 + **双协议人格**（飞特 SCS/HLS + DXL2 0x8A），并联 15 颗
  HD-1910-C001，**国产执行器线**（本鸭同执行器血缘，但 IMU 从板是新增硬件）。
- 本鸭 `hd1910m` 本体：**BNO08x 走 I2C** + `imu_mount_wxyz` 安装四元数 +
  `reference_native` 参考滤波，**不是总线从板**。三层绝不可互抄。

七层协议事实：
1. **L1 从板定位**：把 20 字节 IMU 块发布成总线从站，主机一次总线同读姿态+全部舵机状态。
2. **L2 帧/电气**：`FF FF | ID | LEN | INST | PARAM | CS`，`LEN=参数+2`，
   `CS=~(ID+LEN+INST+PARAM)` 低 8 位；出厂 1Mbps/8N1/ID200，0xFE 广播非设备 ID；
   INST = PING 0x01 / READ 0x02 / WRITE 0x03（**只接受 addr5=ID、addr6=波特率**）/
   SYNC READ 0x82（广播 + ID 列表）。
3. **L3 控制表**：addr3 型号 `0x4955`（字节 `55 49`）、addr5 ID、addr6 波特率、
   addr124 起 20B IMU 块；主机每拍只读前 12B = 陀螺 i16（±500dps，17.50 mdps/LSB，
   主机换算 `rad/s=count·0.0175·π/180`）+ SFLP 四元数 xyz binary16（FIFO tag `0x13`
   6 字节原样拷贝），`w=sqrt(max(0,1−x²−y²−z²))` 由主机算；后 8B 加速度（±4g，
   0.122mg/LSB）+ 采样计数 + 状态仅诊断，控制环不读。
4. **L4 防假绿/防卡死**：SFLP 未输出时 6 字节全 0 = 主机沿用上一帧（且单位四元数 x=y=z=0
   也是全 0，主机无法区分，板子不写非零占位）；IMU ODR 120Hz > 主机 50Hz，使相邻 12B
   读数通常不同，避免被当成姿态卡住。
5. **L5 排队防撞**：SYNC READ 中本机在 ID 列表序号 k，k=0 组帧立即回，k>0 先等前 k 个
   完整应答或每槽 2ms 超时；源码 `arm_reply(self,data,n,(uint8_t)index)` 用 index 作等待槽。
6. **L6 白名单+持久化**：只认 addr5/6，越界 ID>253 / 波特率>11 忽略；ID/波特率写 Flash
   `0x0800FC00` 掉电保留；链接脚本限代码前 63KB，不碰配置页。
7. **L7 借鉴边界**：可借方法（IMU 做总线从站与舵机同帧读取、半精度四元数+w 主机重建、
   全 0 沿用上一帧防假绿、SYNC 排队防撞、地址白名单+越界忽略+掉电持久化）；禁搬数值
   （ID200/1Mbps、addr124/12B、17.50mdps/0.122mg、0x13/ODR120、Flash 地址/2ms/63KB、
   型号 0x4955/广播 0xFE）。本鸭 IMU 是 BNO08x I2C，加装从板属另一硬件决定，未在本次拍板。

## 3. 六形态接入与验证

- 台账：`arena-eval-protocol-20261216` + `imu-bus-slave-20261216` 两条，tools 125→127、
  criteria 4088→4109（+10 自检 +11 自检）。
- 门禁 `selftest_all.sh`：tools 断言 125→127；新增 §4.162（arena：selftest + 真判 grep
  verdict/stage1/fingerprint/RUNNER_VERSION/numbers_forbidden/NOT_SHIPPABLE）、§4.163
  （IMU：verdict/three_lines/protocol/bench_duck_not_bus_slave/numbers_forbidden/NOT_SHIPPABLE）。
- CLI 66/66、MCP 45/45 自检不变（框架自检自测框架，与工具条目数无关）；台账 --list 回 127 tools。
- Skill 两文件（SKILL.md 描述计数 125→127 + 触发词 + 两条工具说明；references/tools.md 两条表格行
  + 计数）；本 SSOT 文档。
- 证据：`.workbuddy/evidence/arena-deepdive-20261216/`（README/evaluate/golden/constants/
  sprint-2m.toml 落证 + tree.json + arena-eval-protocol-20261216.json）、
  `.workbuddy/evidence/imu-bus-slave-20261216.json`。

## 4. 踩坑与诚实边界

- ★逐字锚第四次/第五次同型：`five perturbation seeds`（我归纳）实际真源是跨行的
  `...over five` + `perturbed seeds`；`所以 IMU 必须排最后 [1,200]`（此前研究文档归纳）
  不在 avanx 原文。两处均照真源订正后方全绿——再次证明逐字锚必须来自真文件原文，
  归纳/转述一律不算锚。
- 本轮只读一手源码 + 逐字锚 + 判断；arena 协议与 IMU 从板都是**方法学深挖**，
  非本鸭已采用/已落地：本鸭 plant/obs/训练配置未改，未加载策略、未写板、未发
  intent/torque、未 HOME/0x0B、未启动训练。
- 航向 A/B 训练与训后 P3 门禁排队（Task#415）与本轮完全独立，未抢 GPU。
  `ship_verdict=NOT_SHIPPABLE`。
