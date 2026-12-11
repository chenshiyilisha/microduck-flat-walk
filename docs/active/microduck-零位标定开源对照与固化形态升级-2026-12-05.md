# MicroDuck 零位标定开源对照 + 固化形态升级（Skill/MCP）

日期：2026-12-05（20:57 起，用户「继续研究，多查开源资料取长补短，能固化的按规范固化成工具脚本/mcp/skill」）
边界：全程离线一手源 + 已落板证，**零板写、零意图、零物理动作**，`ship_verdict=NOT_SHIPPABLE` 不变。

## 一、零位标定/掉电位置保持开源对照（§4.38）

### 一手来源
1. **lerobot 官方** `src/lerobot/motors/motors_bus.py`（证据落盘 `lerobot-motors-bus-calibration.py`，sha256 头 `98d3deab…`）：
   - `MotorCalibration{id, drive_mode, homing_offset, range_min, range_max}`
   - `is_calibrated` 按 **motor name** 比对缓存与电机实测，**不比 id**；`range_min/max` 总比，`homing_offset/drive_mode` 仅电机有对应寄存器时比
   - 无校准 → `_normalize/_unnormalize` 抛 `RuntimeError`；`min==max` 抛 `ValueError`
   - `set_half_turn_homings` 写 Homing_Offset，sign-magnitude 寄存器 `[-2047,2047]` clamp，**留一步误差**（`one step off the exact half turn`）
   - `record_ranges_of_motion` 扭矩关闭人工搬动；Feetech 的 drive mode 在软件归一化时应用
2. **control48 一手** `duck-control/src/feetech.rs`：
   - `JointCalibration{zero_raw, direction, calibrated, min_rad, max_rad}`
   - `Calibration::validate()` 启动时结构校验：name+顺序、重复 ID、单圈边界、limits 必须覆盖 home
   - `target_raw()` 对未校准/非有限角直接拒绝；`calibration_complete` 逐 `j.calibrated`
   - `validate_bus_mount`：IMU 绑定协议不符要求 redo

### 关键诚实结论：表层同题，深层有真实差距
- **SAME（7）**：校准状态校验、按 name 非裸 ID、无校准拒绝写、限位非法拒绝、零点偏移存在、都需人摆姿、IMU 绑定守卫
- **ENHANCEMENT（3）**：lerobot `is_calibrated` **从电机 read_calibration 回读比对缓存**；我们 `calibration_complete` 只看配置里 `j.calibrated` 布尔位——**固件自己不回读比对零位**，所以样机指纹只能靠外部 preflight 工具抓。这是 ENHANCEMENT **不是缺失**（固件不持有指纹库，且板级工具已做）。另：sign-magnitude clamp 两边同源；drive mode 软件应用 vs direction 字段同构
- **OUR_STRENGTH（2）**：启动时 `validate()` 全量结构校验（单圈边界/覆盖 home/重复 ID）比 lerobot 缓存比对更早拦截；强制 15 关节官方 policy 顺序
- **BOARD（3）**：样机指纹三数 2176/1372/1599 出自**文档一手**（fanhao 踩坑记录，**不是板证 JSON 字段**）；板况 healthy=false 伴 degraded=true 一致；本审计零板写

### 最重要的证据类型订正
我曾把指纹三数当板证 JSON 字段去匹配 → 真证据 FAIL。按铁律 `Absent fields are not evidence` 查清：指纹是**文档历史结论**（且 1599 在文档里是近似值 1588±11），不是板证读数。判据改为**文档锚与板证锚分开传参**，判据名 `board_fingerprint_documented`，不伪装成板证。

### 固化
- `md_zero_calibration_judge.py`：16 真判据，自检 8/8（7 负对照全红），证据 `zero-calibration-audit.json` `ZERO_CALIBRATION_AUDIT_OK` 16 PASS
- 门禁 §4.38 +24，1084→**1108** rc=0

## 二、固化形态升级：Skill + MCP 评估

### Skill（已落地）：`opensource-contrast-audit`（用户级）
把 13 轮反复重复的「开源对照审计」工作流按 **Agent Skills 官方规范**固化为 Skill：
- `SKILL.md`：精简正文（7 步工作流 + 铁律 + 何时使用），description 用第三人称触发逻辑，`agent_created: true`
- `references/pitfalls.md`：10 条真踩过的坑（自匹配假绿、WebFetch 摘要非锚、json.dumps 空格、带引号 TOML 键、否定语境误判、变量反写、分层计数、指纹≠板证、rc 被吞、三值语义矛盾读数）
- `references/judge-template.md`：判定器标准骨架（check_all/selftest/CLI/门禁接入/验证清单）
- 官方 `init_skill.py` 初始化 + `quick_validate.py` 验证通过（`Skill is valid!`）

### MCP（结论先行：不硬做，已固化为判定器）
按 MCP 规范 2025-06-18 server/tools 一手 + 我们自己的 B22 反例判定：
- **写类 intent 绝不暴露为 MCP 工具**。规范原文：tools 是 **model-controlled**（模型可自动发现调用）；clients **MUST** 把 tool annotations 视为不可信；**SHOULD** 保留 human in the loop 可拒绝。再叠加我们已固化的 B22 反例：`robot.enable {toggle:true}` 在 guard 拒绝时仍走 `request_init()` → `set_torque(true)` → `Bringup::Homing` 物理动作。把写句柄包装成 MCP 等于给未来埋雷
- **只读能力面当前也不做**：无第二客户端动态发现需求（本地脚本 + runner 已覆盖），且物理门全关。若未来有需求，须独立 server + 白名单只读 + 人工确认，不复用写句柄
- 固化 `md_mcp_exposure_judge.py`：8 真判据，自检 5/5（4 负对照全红），证据 `mcp-exposure-audit.json` `MCP_EXPOSURE_DEFERRED_OK` 8 PASS；门禁 §4.39 +13，1108→**1121** rc=0
- 现有 `~/.workbuddy/mcp.json` 仅 3 个 DB/运维 server（dm8-hb/mssql-hb/qd-ops），本次未新增任何 MCP server

## 三、本轮教训
1. **构造必须逐字照抄真源**——本轮零位审计真证据先 2 FAIL（fold 在脚本不在 toml、指纹在文档不在 JSON）、MCP 审计真证据先 3 FAIL（HTML 换行分割、intent 中文 detail、门控字段在别的证据文件），全靠真证据跑才暴露，selftest 全绿是假象。这个教训已固化进 Skill 的 pitfalls。
2. **一次只判一个证据面的字段**——不要把文档结论当板证读数，也不要用一个证据文件承担它不拥有的字段。
3. **json.dumps 空格坑我自己又踩了一次**（MCP 门控 `"homed": false` vs 去空格匹配）——已修，并再次印证 pitfalls 第 3 条的必要性。

## 四、最终门禁
§4.38 +24、§4.39 +13，**1084→1121 判据**，全量 `ALL_SELFTESTS_PASS`、`GATE_RC=0`。物理门仍全关，`ship_verdict=NOT_SHIPPABLE` 不变。
