# wuxianguanghe / kissqy 开源对照与 IMU 姿态-陀螺一致性借鉴（2026-12-11）

## 仓库性质（一手 API 核实）
- `Doomking/microduck-wuxianguanghe`：0★/0 fork，是 `fanhao375/microduck-replica`（1922★/337 fork）的个人 fork，同步至上游 `c7214f4`（2026-12-10）。fork 自己只改 4 处文档/教程（vx 群二维码、教程区换自录视频、docs/index 修正）。**真正的新东西在上游 fanhao375，不在 fork 里。**
- 一手锚：fork commits API、compare API（ahead 414 / behind 3）、tree.json（2504 文件，truncated=false）、release v2026.12.8 body。全部逐字 curl/API 落盘于 `.workbuddy/evidence/wuxianguanghe-contrast-20261211/`。

## 值得借鉴的分层结论（md_wuxianguanghe_contrast_judge.py，14 PASS/0 FAIL）
| 层 | 结论 |
|---|---|
| SAME | 上游 `duck_rec.py` 用 `robot.subscribe` 录 50Hz；我方 evidence-resolution 已识别"控制环 50Hz / 落盘 8.4Hz"分层——需求同构，工具已造，不重复 |
| MISSING | 本地 12-02 `tree.json` **已记录** `gait-analysis/*`、`duck_rec.py` 路径，但实体文件没下载 → 我们前几轮"重新发现 8.4Hz 落盘"其实上游早有 50Hz 录制器 + 8 个步态频域脚本（FFT 抖动 >4Hz 占比、互相关滞后 ms、步频、撑地高度/俯仰、HOME 左右脚掌差、滚俯耦合） |
| ENHANCEMENT | 可吸收：目标抖动 FFT 频段能量、跟踪滞后 ms、左右膝差步频、体检页"前后左右倾/每脚撑地时长/蹬距"、装后自动跑走路验证失败即回滚 |
| OUR_STRENGTH | 每工具带负对照 selftest + `UNVERIFIED≠PASS`/`Absent≠evidence` 铁律，上游脚本纯分析无门禁 |
| BOARD | 上游 release 自述"站立、走路、起身**没有在真鸭子上全面验证**"⇒借鉴指标≠借结论，不改 ship_verdict |

## kissqy / fanhao 上机记录里最硬的一条：IMU 姿态-陀螺物理一致性
一手文档 `HD1910-20261015-IMU乱跳根因与陀螺融合上机.md`（本地 12-02 同代快照 sha `8ee4fe173c551600`）：
- **根因**：BNO085 芯片自己算的姿态在落脚时 20ms 跳 20~60°，同刻陀螺只转 1~2°；模型看到重力方向跟着跳＝突然被告知"你在倒"，一纠正就真倒。芯片陀螺本身是好的。
- **判据（§2.2）**：`dg/dt = −ω × g`，用本帧陀螺把上帧重力外推 20ms，与本帧重力夹角 >5° 即"物理不可能，一定有一个在撒谎"。
- **证据**：chip 模式 walk 直立 62s（推 9s）摔 3 次；gyro 模式直立 634s（推 60s）推时 0 摔（非轮流 A/B，用户现场决定，p=0.016 不作结论）。
- **弯路更正**：硅胶脚底"绊脚"、舵机"要重训"、"IMU 晚 54/64ms"均是误判已撤回——真实是 IMU 乱跳被硬脚底/硬 D 放大。

固化 `md_imu_gyro_consistency_judge.py`（selftest 6/6、5 组负对照）：离线复算 ω×g 一致性，p95≤20ms 才判 tick 级；**三段历史 monitor 帧无 `imu.gravity/gyro` ⇒ 全 `UNVERIFIED_FIELD_MISSING`、FAIL 0**（Absent≠evidence，不假绿）。要真判必须用 `duck_rec.py` 录 50Hz 原始帧。

## 接入与状态
- 门禁 §4.69（对照审计 +10）、§4.70（IMU 一致性 +7）；工具台账 `wuxianguanghe-contrast`、`imu-gyro-consistency`（22→24 工具）；Skill 同步。
- 全量门禁 `ALL_SELFTESTS_PASS rc=0`，判据 1965→1982。
- 零写板、零 intent、未提交。物理门仍关（torque off / held / guard false，max_err≈133.6°），`ship_verdict=NOT_SHIPPABLE` 不变。上游 gyro 模式成功是**它那块板**的证据，不能当成我方已能稳走。
