# 取长补短：一等工件清单 + 符号矩阵可移植性深入（2026-12-16）

> 范式沿用昨晚两仓深挖：一手源码逐字锚 → 分层判定 → 证据 JSON → 六形态/门禁固化 → 诚实边界。
> 全程离线只读；零板写、零 intent、零 torque、零 HOME/0x0B、零刷机、零训练启动。`ship_verdict=NOT_SHIPPABLE`。

## 1. 取源与动机

用户先要"取长补短，完善本项目"，后追加"按昨晚研究方式深入"。从两仓深挖的可借方向 #1（模型工件一等公民）切入，再深入一层到符号/方向适配矩阵。取源全部本地 clone 一手源码：
- EasyDuck `models/manifest.json` + `docs/zh-CN/models.md` + `runtime/duck-control/src/obs.rs`（commit `abe5a59`）
- replica `踩坑记录.md` + 本项目 `tools/hd1910/audit_robotd_toml.py` R18
- 本项目血缘证据 `.workbuddy/evidence/deploy-rehearsal-hd1910-20261216/summary.json`

动机是今天刚发生的真实事故：`walk_std004_1250.onnx` 是 XL330 产物、MEMORY 早已钉死"对 HD1910 无效"，却在 08:xx 被误当本鸭飞特 HD1910 的站立行走验证。两仓深挖结论是"借一等工件范式"，本轮把它机械化防复发，并深入一层查清符号数值能不能借。

## 2. 判据一：模型工件血缘清单 `model-artifact-lineage-20261216`

真判 `ARTIFACT_LINEAGE_OK`；20 一手逐字锚，10/10 自检（含 7 负对照）。

**契约（取 EasyDuck manifest 11 字段逐字锚）**：sha256 / bytes / slots / upstream_commit / input.obs / output.actions / adapter_matrices / license_status / runtime_adapter / float32_le_sha256。

**一等工件清单**：绑定两件部署 ONNX，sha256/bytes 磁盘真算并重算防 bitrot，io 锚 61/14：
| 工件 | plant | servo | applicable_to_this_duck | license |
|---|---|---|---|---|
| `walk_std004_1250.onnx` | xl330 | XL330/Dynamixel | **false** | UNVERIFIED |
| `hd1910_resume_4096_to6000_1027_it5999.onnx` | hd1910_openmicroduck_m5 (kp32) | 飞特 HD-1910-C001 | true | PROJECT_TRAINED |

**★跨 plant 守卫（核心）**：XL330 工件标 `applicable_to_this_duck=true` 必红；HD1910 工件错标 p8 plant 必红。这正是 2026-12-16 真实事故的机械化防复发——把"XL330 读数不能报本鸭验证"从记忆铁律变成可执行断言。负对照另含 sha 篡改、io65D 串味、许可证缺失、抹契约/血缘锚。

## 3. 判据二：符号矩阵可移植性 `sign-matrix-portability-20261216`

真判 `SIGN_MATRIX_SCHEMA_BORROWABLE_VALUES_NOT_PORTABLE`；13 一手逐字锚，8/8 自检（含 5 负对照），三层判定：

| 层 | 一手事实 | 判定 |
|---|---|---|
| L1 EasyDuck 方向适配契约 | `J` 在 30/31 关节=−1 其余 +1、`S`=−1；位置乘 J/速度乘 J*S/上次动作乘 J/输出乘 J；obs.rs sign layer 双块同翻；manifest adapter_matrices 带 float32_le_sha256 | `DIRECTION_CONTRACT_BORROWABLE_AS_SCHEMA` |
| L2 本鸭血缘符号 | 飞特脚序 `1=Signal 2=Vcc 3=GND` 与 XL330 `1=GND 2=Vcc 3=Signal` 完全相反；HD-1910 位置计数方向 15 颗全反、全体反非个别 | `SIGN_VALUES_HARDWARE_LINE_BOUND_NOT_PORTABLE` |
| L3 本项目同构护栏 | `audit_robotd_toml.py` R18 已拦 joint_signs 长度/±1/静默截断 | `EQUIVALENT_GUARD_ALREADY_PRESENT` |

**核心结论**：方向适配的**契约形式**可借（一等工件字段 + obs/action 两侧同翻纪律 + 清单化溯源），但 `J`/`S` **符号数值**是各硬件线标定结果，禁照搬——EasyDuck `models.md:52` 一手明写"模型元数据中的默认姿态不能直接作为实物编码器零点，其他机器人需先完成自身标定"。上游 `S=−1` 直接套本鸭必红；本鸭须在自身零位重校后标定。R18 已覆盖同构护栏，不重复造轮子。

## 4. 固化与边界

- 判据：`.workbuddy/scripts/microduck-stable-motion/md_model_artifact_lineage_20261216.py`、`md_sign_matrix_portability_20261216.py`
- 证据：`.workbuddy/evidence/model-artifact-lineage-20261216.json`、`sign-matrix-portability-20261216.json`
- 六形态：台账 121→123（criteria 3986→4037）、CLI 63→65、MCP 42→44、门禁 §4.158(+27)/§4.159(+21)、Skill 两文件、本 SSOT；gate-consistency tools=123/anchor=123/findings=[]、entry-contract 6/6。
- ★踩坑：`SKILL.md` 用 `replace_all` 把数字 121→123 时，误把 ID `two-repos-deepdive-20261216` 改成了 `20261236`（ID 里含"121"子串）。已定位并修回。教训：批量数字替换必须排除 ID/哈希中的同形子串，改后全局 grep `20261236` 之类异常。
- 诚实：清单是台账声明非真机验证；符号数值属另一硬件线标定；换舵机必重训、零位未本机校准；本轮未改任何 joint_signs / 标定 / plant；零板写零 intent 零 torque 零训练启动，`ship_verdict=NOT_SHIPPABLE` 不变。
