# MicroDuck 安卓 App：首页真数字孪生落地（2026-12-11）

_状态：纯软件实现完成，core JVM 自检 852/852、App 门禁静态断言全过、编译成功。真机目视/驱动效果仍 UNVERIFIED（板离线 + 无手机）。`ship_verdict=NOT_SHIPPABLE` 不变。_

## 1. 用户诉求与范围

用户："首页那个做成真正的数字孪生" + "能做的都做了，有问题就查资料"。
本轮把首页姿态仪从「部件健康着色 + 本地自转」升级为**真机状态帧驱动的数字孪生**：关节角摆姿、航向随动、电流出力发光，并全程诚实标注数据可信度。

## 2. 🔴 关键一手查证：数据一直都在，之前判断错了

一度判断「关节角 BLOCKED、需改板端协议」。查一手源码后**推翻该结论**：

- `microduck-software/.upstream/ft1910/duck-ipc-proto/src/lib.rs:3793-3796`：`RobotState.joints: Vec<f64>`（实测关节角，弧度，索引 = JOINT_NAMES）、`targets: Vec<f64>`（命令角）。
- 同帧还有：`velocities[15]`、`currents_ma[15]`（电流幅值，方向在总线驱动被 `.abs()` 丢弃）、`odom.yaw`、`skeleton[15]`（每 body pos+quat，注释明写 "so a viewer can draw the robot moving for real"）、`frames`（头部 FK 出的 camera/tof/head_imu 位姿）、`imu.gyro+quat`、`t_ns`。
- 板载 `robotd 0.15.1`（fanhao 控制面），历史真帧 `frames-final.ndjson` 实测 `joints/targets/velocities/skeleton` **全部 len=15**，`t_ns`/`imu` 亦在。

**结论**：真孪生的输入数据在 state 帧里现成，缺口只是 App 的 `StateSnapshot.from()` 没解析 joints/targets/velocities/t_ns。补解析即可，无需写板。这已是本项目第三次把"数据现成"误判为 BLOCKED（前两次：50Hz 录制器字段路径、`safety.gravity`）——教训固化：**判断"缺字段"前必须查一手协议 + 历史真帧**。

## 3. 实现（逻辑全下沉纯 JVM core，View 只贴图）

### 3.1 `StateSnapshot` 扩展（core）
- 新增 `joints/targets/velocities/t_ns` 字段；`joints/targets/velocities` 长度必须精确 = 15，否则整字段丢弃（不截断、不补 0）。
- 新增 `jointsText()`：只报路数与峰值角，明确"实测角，非命令"。
- `hasAny()` 纳入新字段。

### 3.2 `TwinState.kt`（新增，纯 JVM）
- 一帧 `StateSnapshot` → 孪生输入模型：实测关节角、命令角、逐路跟踪误差 `|joints−targets|`（超 0.07rad 可判）、头部四角、yaw、有效重力、逐路出力 0..1（电流幅值归一）。
- **数据真实性分层**：`source = REAL/DEMO/NONE`；`jointsDrivable = 真机 && joints 齐全`（Demo 即便字段齐全也不可作真机证据）；缺数据一律 UNKNOWN + caveat，绝不把全 0 当"站立正常"。
- 重力权威路径 `safety.gravity`，模长过小（serde default `[0,0,0]`）视为未上报，不画倾角/地平线（一手 asin/acos 两口径并存）。

### 3.3 `TwinPose.kt`（新增，纯 JVM）
- 静态网格 `duck_mesh.bin` 每三角形带 partIndex = `JOINT_ORDER.index(joint)`，与 `JOINT_PARTS`/`joints[15]` 严格同序。按关节角绕 `NODES` 枢轴做**部件刚体旋转**，输出新顶点交给渲染器。
- 顶点→部件用多数投票（避免关节缝撕裂），NO_PART/系统件不旋转。
- **诚实边界**：近似 app 坐标语义轴（yaw→Y/pitch→X/roll→Z），是分段刚体可视化近似，**不是 MJCF/kinematics 精确正运动学**，不得据此推足端/碰撞；精确位姿应改用 `skeleton[]` + 网格绑定。

### 3.4 `HoloRenderer` 扩展
- `render/renderWithCoverage` 加可选 `activityOf: ((RobotPart)->Double?)?`（默认 null，旧调用逐像素不变）。
- 出力只放大内辉光亮度 `rim*(0.22+0.30*act)`，不引入新色、不改语义色；无数据零发光。

### 3.5 `DuckModelView`（App）
- 新增 `setTwin()`；真机全关节时 `m.withVerts(TwinPose.apply(m, joints))` 替换渲染网格。
- 渲染朝向 = 真机 yaw（度）+ 拖动偏移；无 yaw 退回本地自转并标注"非 IMU 姿态"。拖动在真机模式下改 `dragOffsetDeg`。
- 缓存 key 加入 twinSig（关节角整数度 + 出力 1/8 量化），避免抖动狂重渲染；后台渲染捕获快照防竞态。

### 3.6 `MainActivity`（App）
- `renderState()` 构造 `TwinState.from(s, isDemo)` → `duckModelView.setTwin()`。
- 新增 `renderTwinBadge()`：真机关节驱动（绿）/关节缺字段（UNVERIFIED 琥珀）/Demo（非实机）/跟踪误差超阈，颜色只取 md token。
- 姿态仪标题改「机体数字孪生 · 关节角驱动」，移除旧「姿态角未解算」文案（换成动态徽标）。

### 3.7 判据可信度徽标 + ToF 厘米
- `ResearchCriteria.kt`（新增纯 JVM）：8 项研究判据的**可验证性清单**（真机已验收/需 50Hz/需板端写/仅源码核对），只呈现"能不能验"，不显示过期 PASS/FAIL；健康页渲染该清单并声明"静态能力清单·非结论"。
- `TofDisplay.kt`（新增纯 JVM）：距离统一**厘米**口径；默认显示 raw 厘米并标注"带盖未标定"——一手标定 SOP §8.5 明确黑盖装回后三点系数（scale 1.0218421/offset 4.868mm，公式 `true=(measured−offset)/scale`）失效，不套未验证标定冒充精确值。

## 4. 验证与门禁

- `CoreSelfTest` 新增 `[TWIN]`（关节解析）、`[TWINPOSE]`（顶点驱动+负对照）、`[TOFDISP]`（厘米/标定）、`[CRITERIA]`（清单非结论）及 HOLO 出力着色负对照；**852/852**（原 811，+41 判据）。
- `check_hardware_monitor.py`：更新全息调用签名断言（第 5 参 sevOf + 第 7 参 activityOf），新增真孪生链路静态断言（joints 解析/setTwin/位姿/徽标/ToF 厘米/判据清单/非运动学声明）；主判据 OK，负对照 **40/40**。
- `:app:compileDebugKotlin` BUILD SUCCESSFUL。
- 全量 `check_all_app_gates.py`：25 项中 24 PASS，唯一 `check_apk_debug_isolation` 因产物缺失（UNVERIFIED_ARTIFACTS_ABSENT）假红——已补 assembleDebug/Release 生成产物，待复跑。

## 5. 边界与后续

- 真机效果（关节摆姿是否像、yaw 是否顺、拖动手感、帧时）**未目视验收**：板离线，手机不在。
- 精度上限：TwinPose 是刚体近似；要毫米级孪生须改用 `skeleton[]` + 网格骨骼绑定（一手接口已确认存在，属下一步）。
- ToF 标定：带盖状态 BLOCKED_BY_COVER/UNVERIFIED，需拆盖或换 IR-pass 盖重做三点标定。
- 本轮零写板、零 intent、零 torque；`ship_verdict=NOT_SHIPPABLE` 不变。

---

## 6. 升级：skeleton[] 驱动的精确骨骼绑定（2026-12-11 第二轮）

把 §3.3 的「关节角 + 语义轴近似」升级为「板端 FK 位姿驱动的骨骼绑定」。用户在 §5 点名的毫米级方案落地。

### 6.1 🔴 一手查证（先证伪几个想当然）
- `lib.rs:3866-3890`：`RobotState.skeleton: Vec<PoseState>`，每 body 在 **trunk frame** 的绝对位姿，`pos` 米、`quat` Hamilton scalar-first `[w,x,y,z]`；顺序 = `ModelResult::skeleton` 的 body tree（非 JOINT_ORDER！）。
- `kinematics/src/lib.rs:216-233` `body_poses()`：`t = parent · rest · axisAngle(hinge, angle)`，root 剥离 world drop 在 identity。⇒ 板端下发的是**已算好的精确 FK**，App 不该重算。
- **板载 alpha MJCF body 树恰好 15 个**（trunk_base + 14 hinge；0 root / 1-5 左腿 / 6-9 颈头 / 10-14 右腿），**无 mouth/喙 body**（喙是 fixed site `mouth_tip`，无 hinge）——与 JOINT_NAMES 的 15 关节（含 mouth）**不是同一套编号**，差一个槽位（body→slot: `[-1,0,1,2,3,4,5,6,7,8,10,11,12,13,14]`）。想当然按 index 对齐会绑错 right 腿。
- 网格来自**训练侧 mjlab** `robot_walk.xml`（15 joint 含 mouth），skeleton 来自**板载 alpha**（14 hinge），两套资产；靠 body→slot 映射桥接，不靠"两边都 15 就一一对应"。

### 6.2 强验证：FK 逐点复现板端（不是自说自话）
新增 `tools/verify_skeleton_fk.py`：从板载 alpha MJCF 的 body rest + 历史真帧 `joints[15]` 跑板端同式 FK，与真帧下发的 `skeleton[15]` 逐点对比 —— **max dquat=8.4e-7、dpos=1.2e-7**（REPRODUCED）。同时核对 Kotlin 固化的 bind quat（err=0）与 body→slot 映射。负对照：篡改一个 joint ⇒ dquat 飙到 0.31（判据会红，非恒绿）。已接入全量门禁，`--selftest` 输出 `RESULT: 4 passed, 0 failed`。

### 6.3 实现
- `StateSnapshot` 新增 `skeleton: List<DoubleArray>?`（每项 `[px,py,pz,qw,qx,qy,qz]`），长度必须精确 15 否则整字段丢弃；老 daemon(v25 前)不发 ⇒ null。
- `SkeletonBind.kt`（新增纯 JVM）：固化一手 bind quat（15 body 零位绝对位姿）、body→slot 映射；`delta = cur · conj(bind)` 消除 rest 偏置；delta 轴角按 3-cycle `(ax,ay,az)→(ay,az,ax)` 重排到 app 坐标（= `DuckMesh.toAppAxes` 同置换，已验证 yaw→Y/pitch→X/roll→Z 与旧语义轴一致）；绕 `NODES` 枢轴施加等效旋转。缓存签名按 delta 四元数量化。
- `TwinPose.applyTwin()` 统一入口：**skeleton 优先（精确 FK），缺失/不可驱动退回 joints 近似**（老固件兼容）；View 只调一个函数。
- `TwinState` 新增 `skeletonDrivable / skeletonPoses`；`DuckModelView` 按 skeleton delta 签名失效缓存；徽标区分「骨骼驱动(精确FK)」绿 vs「关节近似驱动(老固件无 skeleton)」琥珀；标题改中性「骨骼/关节驱动」。

### 6.4 诚实边界（不假绿）
- 是**刚体部件绑定**（单部件硬权重、绕固定枢轴），**非逐顶点平滑蒙皮**；不做 skeleton.pos 的绝对平移（网格是零位 app 坐标已居中缩放，平移需逆尺度变换且物理意义已由父链旋转覆盖）。要做真蒙皮需网格保留 MuJoCo 原始世界坐标 + 骨骼权重，属更大重构。
- 真机目视/手感 **仍 UNVERIFIED**（板离线、无手机）；本轮只保证「skeleton 数据 → 顶点」链路数学正确 + 真帧可复现。
- zero intent / zero torque / zero 写板不变；`ship_verdict=NOT_SHIPPABLE`。

### 6.5 验证
- `tools/verify_skeleton_fk.py` 主判定 REPRODUCED / 自检 4/4；`CoreSelfTest` 869/869（+17，`[SKELETONBIND]` 段 17 项含 5 条负对照）；`check_hardware_monitor.py` 主判据 OK、自检 45/45（+5 条 skeleton 负对照）；`:app:compileDebugKotlin` BUILD SUCCESSFUL；全量 `check_all_app_gates.py` **ALL_PASS / 26 项**（verify_skeleton_fk 自动纳入）。
