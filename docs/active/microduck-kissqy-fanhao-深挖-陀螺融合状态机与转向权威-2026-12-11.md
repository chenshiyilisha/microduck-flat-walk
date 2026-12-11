# kissqy/fanhao 深挖（2026-12-11）：融合状态机、判据延迟、转向权威

## 0 一手锚
- `fanhao375/microduck-replica/docs/HD1910-20261015-IMU乱跳根因与陀螺融合上机.md` 全文（本地 12-02 快照只吸收到 §2.2/§5.4，本轮补 §4/§5.5/§6）。
- 同仓 `tools/radxa/onboard-analysis/judge_block.py`、`duck_rec.py` 源码原文。
- `docs/HD1910-20261023-总线IMU自动识别.md`、GitHub releases 2026.12.2/12.3/12.8。
- 证据：`.workbuddy/evidence/kissqy-fanhao-deepdive-20261211.json`。

## 1 🔴 我们自己判据里的静默 bug（已修）
旧 `md_imu_gyro_consistency_judge.py` 有三个错：
1. 读 `imu.gravity`——上游 `duck_rec.py` 保留 `safety`，历史帧重力在 `safety.gravity`；`imu.gravity` 根本不存在，导致"全 UNVERIFIED_FIELD_MISSING"是**假象**。
2. 陀螺取 `w[i-1]`——上游 `judge_block.py`：发布路 `safety.gravity` 与 `imu.gyro` 都过三点中值，**配本帧陀螺**；影子路 `imu.fusion.fused` 没过中值，**配下一帧陀螺**。错帧在快转时会把真姿态误判成"撒谎"。
3. RPC 外层解错：`params.frames` 在本项目是摄像头子帧字典，不是状态本体；旧/新版都需按是否自带 `imu/safety/joints` 判断。

修复后：重力源 `safety.gravity > imu.gravity > imu.quat 反推`；`--path published|shadow` 显式对齐；只数 `policy=walk && !limp && !fallen` 且 `0.015<dt<0.030`；自检 6→10（新增错误对齐必红、RPC 解包、held 帧不冒充）。历史帧真判从 `UNVERIFIED_FIELD_MISSING` 变为 **`UNVERIFIED_RESOLUTION PASS1 FAIL0 UNVERIFIED2`（p95=120.48ms）**——字段其实是齐的，不够的是 50Hz 分辨率。这是诚实的结论变化，不是 PASS 升级。

## 2 判据自己也会骗人（已固化负对照）
上游 §5.5：录像里 `imu.gyro` 过三点中值晚一帧，`imu.fusion.fused` 没过；拿晚一帧角速度外推没延迟的姿态，摔倒时每秒 130~640° 能差出 >5°。改后规则：
- 台阶前后 ±2 帧融合判定含 `realign_long/realign_gap/fallback/follow` → **硬**，1 次就退回 chip；
- 只有 `accepted/rejected/slew` → 摔倒上升沿前 1.0s 内或上一帧倾角≥30° 豁免，其余每块 ≥3 次才退回；
- 静站窗：held、未 limp、|ω|<20°/s，10s 窗 θ 中位≤0.5°、P90≤1°。

我们已把"陀螺晚一帧 → published 假红、shadow 不红"做成自检负对照（`neg_gyro_delay_published_false_red` / `neg_gyro_delay_shadow_ok`）。

## 3 融合状态机参数（借鉴，不照搬）
`[trunk_imu] bno08x_fusion = "gyro"` 默认 `chip` 影子陪跑；θ<6° 信芯片、时间常数 0.66s；θ≥6° 不信、靠陀螺积分；连续不信 0.5s：静止一步对齐，运动中≤5°/s 缓慢拉回；只管倾斜不管航向；时间用报告序号×10ms 不用主机时间；陀螺断档（序号跳或主机时间>100ms）后等芯片平稳 0.5s。panic 被接住→融合 disabled→退回芯片姿态。上机：chip 直立 62s/推9s/摔3；gyro 直立 634s/推60s/推时0摔，芯片仍跳745次而模型只看到1次超5°（IMU 数据停0.1s后一帧追上）。**非轮流 A/B，用户现场定版，p=0.016 不作统计结论**。100Hz 原始日志约 37MB 未丢行，但门限还没用它重定。我们板是 LSM6DSV16X 总线 IMU（ID200）不是 BNO085，不能直接套参数。

## 4 新固化的转向权威判据
`md_turn_authority_judge.py`（selftest 8/8）：
- 一手数据：原地右转 58→15°/s、左转 84→19°/s、边走边转 61~79→−4~11°/s（含一次反向）；关节 std 比髋偏航 57~95%、髋横滚 31~56%、膝 48~55%、髋俯仰 45~67%；腿只摆一半、脚抬不起来，贴地又拧不动（**推测**）。上游明确"转向弱还没解决、推断与 IMU 改动无关"。
- 判据：`|实测 yaw rate|/|指令|` 中位 <0.5 → `TURN_AUTHORITY_WEAK`；目标/实际关节 std 比 <0.5 过半 → 关节欠跟踪；反号 → `TURN_DIRECTION_ANOMALY`。缺字段/低分辨率/零摇杆 → UNVERIFIED。
- 历史帧真判 `UNVERIFIED_RESOLUTION PASS1 FAIL0 UNVERIFIED4`：摇杆全零且 p95=120.3ms，**不能据此说我方转向弱或正常**。要真判必须录 50Hz 且带摇杆输入。

## 5 其他可借鉴但未上板
- 20261023c：`imu_protocol=auto|feetech|dxl2`；ScrapMeta DXL2 的 ID200 地址124/12字节块，身份 `d8 27 01`，陀螺小端 i16 17.5 mdps/LSB，四元数 xyz binary16 由主板重建 w；探测不改芯片固件/ID/波特率/EEPROM，**探测只确认协议与数据布局，不构成模块身份认证**。换协议会使旧标定失效，旧绑定按 Feetech 处理且不能直接授权 DXL2 上力。
- 20261104：站姿下重采 IMU 方向（模型关闭、HOME站稳、反馈新鲜、静止+前倾）、ID200 方向核验（直立残差+前倾方向通过才保存）、检查有效四元数/新鲜度/重复序号/计数连续性。
- 2026.12.8 release：装新主程序后会验能否带起走路模型，失败自动换回；重装/改标定后恢复旧驱动会被拒。这个"改坏自动回滚 + 回滚前置条件"是我们未来 0x0B 写板可以抄的治理模式，但当前零写板。

## 6 接入与状态
- 门禁 §4.70 由 7 改 11 判据（selftest 10 + 真帧 1）；新增 §4.72 转向权威 9 判据（selftest 8 + 真帧 1）。
- 台账 25→26 工具；Skill 地图同步。全量门禁 `ALL_SELFTESTS_PASS rc=0`（工具判据 2006）；日志 `.workbuddy/evidence/selftest-all-20261211.log`。
- 零写板、零 intent、零 torque。`ship_verdict=NOT_SHIPPABLE` 不变；物理门仍关（held/torque off/guard false/max_err≈133.6°）。

## 7 追加深挖（2026-12-11 第二轮）：跨芯片可移植性判据
用户"能做的都做了"——把不需要板/不需要拍板的部分做完。取一手原文核对后固化 `md_gyro_fusion_portability_judge.py`（脚本名 `...portability_judge.py`，selftest 9/9），真判 `NOT_DIRECTLY_PORTABLE`，证据 `.workbuddy/evidence/gyro-fusion-portability-20261211.json`。11 项分层：

| 项 | 级别 | 核心理由 |
|---|---|---|
| time_base | NOT_PORTABLE | 上游 fusion 的 `dt=step*0.01s` 依赖 BNO08x 每 10ms 一条报告序号；我方 bus 源 SflpDecoder 无该序号，落盘 p95≈120ms，照搬会算错 dt→姿态缓漂 |
| gate_constants | RECALIBRATE | 6°/0.66s/0.5s/5°·s⁻¹ 是 50Hz 回放初值，上游 §6.3 明说未用 100Hz 日志重定；我方芯片不同更不能直接套 |
| fusion_axis_and_source | NOT_PORTABLE | bus 源 LSM6DSV16X 的 SFLP 已板内融合估 bias；再叠 gyro_fusion 是重复纠偏（上游 README §0 明确总线板线不装） |
| imu_role | NOT_PORTABLE | 0x6A = D1 板载 U12，按安装规则永不作躯干源；躯干须 0x6B(SA0 高)，我板 i2c-3 实测无 0x6B；head 是 BMI088 |
| installer_build_gate | NOT_PORTABLE | install.sh 钉 control.43，板上 control.48 会被拒 |
| mount_recalib | NOT_PORTABLE | mount 按源分别标定；bus 的 [0.6171,…] 不能搬给 LSM，LSM 默认 [1,0,0,0]=identity-unknown |
| id200_layout | UNVERIFIED | 一手只给地址124/12字节、身份 d8 27 01、陀螺小端 i16 17.5mdps/LSB、四元数 xyz binary16 重建 w，**没给 12 字节内各字段偏移**；@136 8字节诊断未接入。编偏移=假证据 |
| source_vs_enabled | SOURCE_ONLY | fork 有 source=lsm6dsv16x/bno08x 两条 Rust 路径，板上生效仍是 bus ID200、无 [trunk_imu] 段 ⇒ NOT_ENABLED，真机 INCONCLUSIVE_LIVE |
| shadow_mode / config_key_write / probe_not_identity | PORTABLE | 与芯片无关的治理（默认 chip 影子、先注册键再写 JSON 禁 sed、探测≠身份认证），可借鉴但不宣称板上已实现 |

**结论边界**：思想（影子模式、出错回退 chip、先查数据自洽再调参）可移植；参数、时间基准、字段布局、地址、阈值强绑 BNO085，不可照搬。`source="lsm6dsv16x"` 从未上真机，gyro 模式下 BNO085 100Hz 时间戳这一前提在我方不成立 ⇒ 强行移植 = 静默漂移/重复纠偏。门禁新增 §4.73（selftest 9 + 真判 1 = 10 判据）；台账 26→27。零写板不变。
