# 官方 65D/61D 布局与 heading 机制深入（2026-12-16）

## 缘起
用户发两篇公众号：Wander熵《拆解 Microduck 背后的技术》(10-20)、GitHubStore
《18 个开源机器人项目》(10-27)，问"有没有值得借鉴的"+随后"深入研究一下"
+"记得把源码拉下来"。按本地仓优先规矩，先把文章涉及的 pollen 官方源码拉成
可追溯快照，再对最有价值的方向（heading 缺口 / 65D 契约）做一手深入。

## 一手源码拉取
pollen 官方 4 仓稀疏浅克隆（`--depth 1 --filter=blob:none --sparse`）到
`microduck-software/.upstream/official-*-20261216`，全 Apache-2.0：
- `microduck_rl` develop `5cb94acc14fdaeca0e0e2b20e076b18761db0aaf`（43M/267 文件）
- `microduck` main `7ada5019dd130e936027dfdf7a367f7cc9b6bbac`（17M/267 文件）
- `duck_detector` `f1e65299882a8603a9649026299e757d5c6065e9`
- `microduck-gst-plugins` `a9a839f274fb20698d3abc2639a28d75421c5471`

踩坑：microduck 展开时一次 `fetch-pack early EOF` 断连，工作树只落 8 文件
（索引 623）；`sparse-checkout reapply` 反把规则清成全量模式，最终靠重设
`sparse-checkout set` 触发 blob 重拉补齐 267 文件。教训=稀疏克隆断连后
reapply 可能清规则，要重设 set 才重新拉 blob。

## 分层判定（判据 `md_official_layout_heading_20261216.py`，真判 `OFFICIAL_LAYOUT_HEADING_BORROW_OK`，27 锚 + 10/10 自检含 7 负对照）

- **L1 官方 65D 只因嘴，不是 heading**：`layout.py` 逐字 "Since the 2026-12
  model ... the mouth is a real actuated joint"；61D→65D 是把嘴插入每个关节块
  index 9 + 追加 mouth command（15 关节含嘴 → 65 obs / 15 act，`LAYOUT_NAME=
  "mouth-v1"`，`DEFAULT_MOUTH_OWNER="robot"`）。legacy 仍是 61D→14 act 无嘴。
- **L2 heading 缺口是官方通用设计，非本鸭 bug**：最新 65D 的
  `COMMAND_DIMS = (("twist",3),("head_pose",4),("body_pose",6),("mouth",1))`
  与 obs 分组（ang_vel/gravity/joint_pos/joint_vel/last_action + 命令）**都没有
  heading/yaw 误差项**。heading 只作为任务变体 `RelativeHeadingVelocityCommand`
  把误差塞进 cmd[2]（body frame，`heading_command=False` + `rel_heading_envs=0.0`
  + 内部处理 + `ang_vel_z` 作 clip），配套 `heading_tracking_reward =
  exp(-cmd[2]²/std²)`。→ 从设计侧坐实今日 ratio 0.881 偏航漂移是开环必然。
- **L3 本鸭 65D 派生正统同构**：`mr65d-src/src/mjlab_microduck/layout.py` 与官方
  `layout.py` diff 空（同为 mouth-v1 / MOUTH_OWNER robot / 同 COMMAND_DIMS）。
  本鸭 65D 实验不是野路子，走的就是官方正统布局。
- **L4 可借 / 禁照搬**：可借 `RelativeHeadingVelocityCommand` 配置口径与
  `heading_tracking_reward` 语义（直接服务排队中的航向 A/B）；禁照搬 std=0.5、
  嘴行程 -5..+30deg 等官方硬件线标定数值。

## 两篇文章结论
- 文章1《拆解 Microduck 背后的技术》：二手拆解官方线，obs61/act14/BAM 摩擦/
  齿轮间隙/技能切换/OTA 回滚/duck_detector 全部本地一手已覆盖，无新增增量；
  唯一价值=官方"身体位姿朝向偏移固定 0"佐证开环偏航根因，XL330/BAM/RK3566
  数值对 HD-1910 线禁照搬。
- 文章2《18 个开源机器人项目》：通用清单，18 项目本地零快照且与鸭子 lineage
  无关；唯一线索 SO-ARM100 用 Feetech STS3215（本鸭同厂），本地 666wsp 仓
  setup.log 已有 STS3215，无新东西。

## 六形态固化
台账 123→124（criteria 4037→4074）、CLI 65→66、MCP 44→45、门禁 §4.160(+37)
+ §4.61 锚 124、gate-consistency tools=124/anchor=124/findings=[]、
entry-contract 6/6、Skill 两文件、证据
`.workbuddy/evidence/official-layout-heading-20261216.json` +
`.workbuddy/evidence/official-repos-20261216/manifest.json`。

★踩坑（第四次同型）：逐字锚 `9     mouth` 误写成 `[9]     mouth`（关节编号无
方括号，obs slice 才用）致自检翻红，照抄真源后 10/10。再次证明逐字锚必须
来自真文件原文。

## 诚实边界
全程只读拉仓 + 逐字锚 + 判断；未改任何 plant/obs/训练配置；未加载策略、
未写板、未发 intent/torque、未 HOME/0x0B、未启动训练；航向 A/B 仍排队未产
gain/yaw 结论；`ship_verdict=NOT_SHIPPABLE` 不变。
