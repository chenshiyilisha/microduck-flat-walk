# MicroDuck 三项物理动作强制顺序复核判据化（2026-12-16）

> 用户"先做准备工作"（选定方向=站立行走准备）。本轮把执行单里反复强调却**从未判据化**的
> 「强制顺序 / 跳步 / 前置依赖」做成离线可复核判据。全程离线只读、零板写，
> `ship_verdict=NOT_SHIPPABLE` 不变。

## 1. 缺口（一手）

- 执行单 `microduck-三项物理闭环现场执行单-2026-12-12.md` §2 与状态卡 §2 反复强调：
  `[3] 0x0B 零位重校 → [2] 站立/走路录帧 → [1] 低电压听感（可独立，随时）`，
  并明写"先重校零位……**先录帧没有意义且更易摔**"、"**每步用对应判据脚本判据，不凭姿态肉眼下结论**"、
  "回读 PASS ≠ 站立 PASS，站立 PASS ≠ 可步行"。
- 但三项此前**只有各自的单项判据**：
  - 0x0B：`md_rezero_offset_math_judge.py` → `OFFSET_MATH_CONSISTENT`
  - 走路：`md_upright_walk_judge.py` → `UPRIGHT_WALK_OK`
  - 低压：`md_lowbat_trigger_probe_board.py` → `LOW_BAT_TRIGGER_OK`
  **没有任何判据复核跨项的"顺序对不对 / 有没有跳步 / 前置满不满足"**。
  `md_onboard_runbook.py`（板上线只读编排）、`md_recover_plan.py`（恢复命令生成器）都不覆盖此。
- 项目在 heading A/B 队列踩过"抢跑"的亏（2026-12-16 09:06 误把查询命令当试点进程，
  已隔离 `.ABORTED_EARLY` 并重排）——现场三项若跳步同构：**单项全绿但整体无效**。

## 2. 新判据 `md_physical_sequence_judge.py`

吃三项单项判据的 verdict + 完成时间戳，连同 0x0B 前的关键前置事实（zero 指纹、电压、homed）。
只做**离线可复核的顺序/前置逻辑**，不碰板、不宣称物理结论。

| 判据 | 内容 |
|---|---|
| S1 | 三项 verdict + 三时间戳在位（缺 → UNVERIFIED，不假绿） |
| S2 | 0x0B 回读 PASS 时刻 ≤ 走路录帧时刻；倒置或缺合法回读就录帧 → VIOLATION |
| S3 | 走路前置：零位非样机 2281/2176 指纹 且 电压 ≥7.2V（否则 VIOLATION） |
| S4 | 低压在静止态、不与走路重叠：`mode=independent` 豁免；否则 60s 内重叠 → VIOLATION |
| S5 | 诚实分级：回读 PASS ≠ 站立 PASS、站立 PASS ≠ 可步行；`can_claim_*` 恒 false |

判决：`PHYSICAL_SEQUENCE_COMPLIANT` / `PHYSICAL_SEQUENCE_VIOLATION` / `UNVERIFIED`。

## 3. 一手锚（selfcheck 真读源文件验证，抹锚即 FAIL）

9 个逐字锚全部命中真源文件：
- 执行单：`:34` 顺序式、`:37` "先录帧没有意义且更易摔"、`:38` "必须在无人扶机、机器人静止时降压"、
  `:43` "电压 ≥7.2 V"、`:75` "前置：零位已重校、电压 ≥7.2 V、人在旁扶机"、`:68` "重新生成 TOML"
- 状态卡：`:65` "每步用对应判据脚本判据，不凭姿态肉眼下结论"、`:65` "回读 PASS ≠ 站立 PASS，站立 PASS ≠ 可步行"、
  `:42` "强制顺序（不可颠倒）"

**踩坑**：初版 `_repo_root()` 写成 `parents[4]`，多上溯一层导致 9 个锚全部读不到、全部 FAIL 翻红
（连带两个 UNVERIFIED 负对照被 FAIL 掩盖）；对照模板"`for _ in range(4): p=p.parent`"=`parents[3]` 修正后方全绿。
延续"逐字锚必须真读源文件、路径层级要核准"的一贯教训。

## 4. 自检 / 真判 / 证据

- 自检 **10/10 ALL_PASS**，含 9 负对照：顺序倒置、样机指纹、低电压、低压与走路重叠、
  缺 verdict、缺时间戳、抹一手锚翻红、非 dict、`can_claim` 恒 false。
- 干净真判 `PHYSICAL_SEQUENCE_COMPLIANT` **19/19**。
- 证据 `.workbuddy/evidence/physical-sequence-20261216/`：4 份合成 demo（clean/reorder/
  sample-fp/lowbat-overlap）+ 输入 schema，全部标 `input_source=SYNTHETIC_DEMO_NO_BOARD`
  ——板不可达、无现场实测，**不冒充现场三项已做**。

## 5. 诚实边界

- `can_claim_rezero_done / stands / walks / sequence_shippable` 恒 false。
- 通过只说明"回收证据自洽、顺序合规"，**不等于**零位已物理校正 / 站得稳 / 走得动 / 低压听感真实。
- 真正站/走仍要板在线 + 人到齐，按执行单顺序现场做（0x0B → 走路 → 低压）；本判据是回收证据后的离线逻辑复核。

## 6. 六形态接入

台账 128→129 tools / 4122→4141 criteria；门禁 `selftest_all.sh` tools 断言 128→129 + 新增 **§4.165**；
CLI 66/66、MCP 45/45 自检不变；Skill `SKILL.md` + `references/tools.md` 同步；本 SSOT 文档。

全程离线、零板写零 intent 零 torque 零 HOME 零 0x0B，不抢 heading A/B 训练 GPU，
`ship_verdict=NOT_SHIPPABLE` 不变。
