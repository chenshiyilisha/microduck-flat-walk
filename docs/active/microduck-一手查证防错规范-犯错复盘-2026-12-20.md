# 一手查证防错规范 — 犯错复盘（2026-12-20）

> 触发：用户批评"怎么这么多次错误，建议从头再研究一下""把你犯的错误记进项目，免得再犯"。
> 这不是一次技术结论文档，是**方法论纠错**：把起身线连续翻案的病根固化成下次能拦住我的判据。
> 铁律 `UNVERIFIED≠PASS`、`仿真≠实机`、`ship_verdict=NOT_SHIPPABLE` 不变。全程只读源码+写文档，零上板。

---

## 0. 病根一句话

**不是"没查一手"，是"查了一手还用错方式查"**：望文生义、单源定论、跨树混引、仿真当实机、口径混用、先下结论后翻案。
结果：同一个 side_r 现象被我给出过"策略固有缺口"→"状态泄漏假象"→"plant 乘子口径表现"三种结论；stand 网络被我定性为"teacher 一次性"→"perpetual 持续保持"。用户要的不是又一次翻案，是不再翻案的机制。

---

## 1. 错误清单（每条：错误 → 为什么错 → 正确一手 → 防错动作）

### 错误 1：望文生义——`teacher_only` 当成"不能部署保持"
- **错误结论**（沿用数轮）："stand_test 是 teacher_only 一次性起身、非保持策略，长时保持有二次跌倒风险"，并据此反对双网络。
- **为什么错**：看到字段名 `teacher_only` 就推断语义，从没查固件里谁读它。
- **正确一手**（2026-12-20 查）：全仓 `grep -rn teacher_only --include=*.rs` 在 kissqy 固件树**只有一个命中**——`duck-control/src/deployment.rs:861` 的测试断言 `assert_eq!(v["teacher_only"], true)`。运行时代码从不读该字段 ⇒ 它不构成任何门控，`teacher_only=true` 的网络照样能被加载/选中/保持。
- **防错动作**：任何字段/开关下语义结论前，先 `grep -rn 字段名 --include=*.rs` 看**消费点**。只有定义、没有消费点 ⇒ 该字段对本结论无效，不得据此推理。

### 错误 2：拿 manifest description 当语义——stand "起身老师"推断成一次性
- **错误结论**：stand manifest description "联合训练的起身老师" + `entry_pose=fallen` ⇒ 推断"一次性 teacher、非保持策略"。
- **为什么错**：description 按一手定义就是 "Untrusted display text"（`duck-ipc-proto/lib.rs:2599` 注释），不能当语义；`entry_pose=fallen` 是初始姿态、不是运行时长。
- **正确一手**：`stand/manifest.json:13` `"kind": "perpetual"`；`duck-ipc-proto/src/lib.rs:2602-2605` 官方定义 "`perpetual` for one that holds until told otherwise... Absent for a perpetual one, which has no length of its own"。⇒ stand 是持续保持策略，`duration_s` 缺省正说明它不是一次性。
- **防错动作**：区分"描述性字段"（name/description，untrusted）与"语义字段"（kind/entry_pose/command/idle，被代码消费）。语义只能来自后者 + 其消费代码。

### 错误 3：跨树/跨版本混引——同一 `main.rs` 两个行号
- **错误结论**：一直引 `robotd/main.rs:2405-2410 standing_disabled 仅 roller 置位`，据此说 limp_fall 不影响 stand 槽。
- **为什么错**：2405-2410 是**旧树/旧版**的行号；板上实际源码树 `control48-full/Microduck-kissqy-*` 的对应代码在 `main.rs:2112`，且条件是 `mode==Roller || limp_fall`——多了 limp_fall。混引导致"limp_fall 挡不挡 stand 槽"判断差点出错（幸而 limp_fall 默认 false，结论侥幸没翻，但过程是错的）。
- **正确一手**：`main.rs:2112`（树上 `policy.rs` sha `fcd5265e…`、`main.rs` sha `8bf5662d…`）；`limp_fall` 默认 false（`robotd-params/src/lib.rs:1850` default impl，sha `c2c2a23d…`；板上 `robotd-profile.toml:27`/`robotd-selftrained.toml:28` 均 false）。
- **防错动作**：引用必须写"文件 + sha256 前16位 + 行号"三元组；官方树 `official-microduck-7ada501-*` 与板上树 `control48-full/Microduck-kissqy-*` 分开标，禁止裸行号。本次已对 6 个关键文件算 sha（见 §2）。

### 错误 4：仿真当实机 + 口径混用——side_r 失败姿态来回变
- **错误结论**：从"side_r 稳定失败"推出"VelStand 侧躺恢复能力缺口（策略固有缺陷）"，又据此设计生产路径。
- **为什么错**：把本板 plant 默认 `error_gain_ratio=1.0` 一个口径下的仿真现象，当成策略固有能力；且早期 plant 用 kp8 legacy、后期用 gain5 runtime、MuJoCo 3.14 vs 3.7 混用，失败姿态在 side_r/side_l 之间翻。
- **正确一手**：训练侧 `error_gain_ratio=1.321738701681577`（kissqy `deployment-contract.json` 的 `training_physics.actuators[0].parameter_file.data`，BAM `feetech/actuator.py:98-104` 乘进 duty），本板 plant json 不写该键→默认 1.0。项目 pin 环境（`.venv-mjlab`/MuJoCo 3.7）对照：ratio=1.0 时 single side_l 失败、dual_walkback side_r relapse；ratio=1.3217 时三配置全过。⇒ "缺口"是**该 plant 乘子口径下的表现，非策略固有**；只补了乘子，训练侧 kt/R/摩擦/max_velocity 仍不同，不得称已对齐训练物理。
- **防错动作**：每个仿真结论强制标三档（源码事实/仿真现象/实机事实）+ 口径标签（kp8 legacy / gain5 runtime、ratio 1.0 / 1.3217、MuJoCo 3.7 / 3.14）；不同口径结果不合并、不互推；禁止从单口径仿真下"策略固有能力"结论。

### 错误 5：先下结论后翻案——"30s 跌倒"错误归因
- **错误结论**：把"12s PASS/30s 跌倒"当成 a481 stand 网络的已知缺陷写入裁决理由。
- **为什么错**：没做引用溯源就把二手说法挂到当前对象上。
- **正确一手**：该说法一手出处是 2026-12-02 的 **alpha_stand（seed-v5 旧版）** 脏实验（`five-standpolicy-30s.json`：gain=None 269/269、maxerr 4.5732 rad、用户全程扶着）+ 十五轮审计 LIPM 教学二级佐证，**均非 a481 证据**；a481 仿真 20s/60s 均未复现二次跌倒。
- **防错动作**：任何"已知缺陷/已知行为"引用，先溯源到原始实验/源码，核对对象 sha 是否同一；对不上就标"引用错配、作废"，不得继承。

### 错误 7（从头重审新发现）：报错行号 / 字段消费层说错
- **错误引用 ①**：文档写 `control.rs:895 round(gain×ratio)`——重审读原文发现 895 是测试代码 `assert_ne!(first,next)`；真正增益公式在 `control.rs:683/694/705`，默认 ratio 在 `robotd-params/lib.rs:1826`/`control.rs:71`。**结论值（gain=5、ratio=0.8、round→4）对，行号错**。
- **错误引用 ②**：上一轮纠偏说"stand 因 `kind=perpetual` 被固件保持"——重审查消费链发现 `kind`/`teacher_only`/`duration_s` 在固件 `.rs` 里**只有定义、无运行时消费**（grep 全是 `ErrorKind`/`duration_since` 无关命中）。精确说法：stand 是"无自身时长的持续策略"（duration_s=null），但"持续保持"的执行者是 `will_stand` 每 tick 选 `Net::Stand`（`control.rs:602`），不是 kind 字段。
- **错误引用 ③**：BAM `actuator.py:55/:102` 引用不带 sha——存在 `build/lib/bam/feetech/actuator.py` 副本，行号变成 `:55/:90`。裸行号会指错文件。
- **防错动作**：结论值对了也要回读引用行号的原文确认（值对≠引用对）；讲"某字段让固件做 X"之前先 grep 该字段消费点，只有定义无消费就只能说"元数据/语义声明"、不能说"驱动行为"；同名文件多副本必须绑 sha。

### 错误 8（二次复查新发现）：只查代码层、漏查 distribution 层——拍板逆打包决策
- **错误结论**（初稿拍板）："双网络（a481d9f2 装 stand 槽）是官方设计内选项，板上单网络是缺槽退化态"——据此拍板装 stand 槽。
- **为什么错**：只锁了固件源码树（`policy.rs`/`control.rs` 的 `will_stand` 支持 stand 槽），**没锁 packaging/distribution 层**。把"代码层能力"当成"打包层采用决策"。
- **正确一手**（二次复查 2026-12-20 查）：`packaging/management-profile.json:152-166` 的 `retire_standalone_recovery` 明确退役 a481d9f2（stand_test）、`remove_catalog_manual_recovery:true`、LB/RB 迁到 kick；slot 列表（`:15-46`）无 stand；`stand="none"` 是有意配置。板上 walk 槽 `1cbf8730` 本就是"行走＋倒地联合"模型（`README.en.md:19` + walk `env.yaml:2558-2641` 恢复奖励链），恢复能力已在 walk 槽。a481d9f2 双语 README（`:5`）明写勿作 stand 槽零速保持，`deployment_verified:false`。⇒ 装 stand 槽是逆 distribution 决策，改判维持板上单网络联合模型。
- **防错动作**：拍板"该用哪个策略/槽/配置"前，必须查**两层**——①代码层（能力是否存在：`will_stand`/字段消费点）；②distribution/配置层（是否采用：`management-profile.json` 的 slot/retire、`*.toml` 实际值、模型自带 README 的用途声明）。"代码支持"≠"打包采用"≠"作者推荐"。任何一层说"不要这么用"就不得据此拍板采用。

### 错误 9（第三次复查新发现）：引了字段文本、没查消费链 + 漏读作者设计文档
- **触发**：用户"我不信，再查查"——对错误 8 的翻案结论仍不信任。
- **错误性质**：错误 8 的**结论方向对了**（维持单网络），但**理由链有两个洞**：①只引 `retire_standalone_recovery` 的 JSON 字段文本（`management-profile.json:152-166` 写了什么），**没查该字段有没有代码消费**——违反本规范错误 1 自己立的"字段必须查消费点"规矩，是同一病根复发；②完全没读作者**设计文档原话**（`joint-scale-design148.md:101`"自动 Stand 仍不绑定倒地老师，原地保持仍走 Walk"、`r17-settings-design.md:37/39/79`"联合 Walk 自身包含倒地恢复，不额外切换独立老师"/"a481 不进入本版运行载荷"/"v154 已退役"），放着最强的作者意图一手不用，靠模型 README 和字段文本下结论。
- **还有一个副错误**：台账 §1.5 第 84 行旧句"生产路径已拍板改为装 stand 槽（双网络）"在翻案后**没清理**，同一份文档两处结论打架——翻案登记只改了 §1.9-B，漏了全文一致性扫描。
- **正确一手（2026-12-20 第三次复查补查）**：`packaging/configure.py:240-246`（sha `530bc4da`）真执行 `policy['stand']='none'` + 删 `stand_test` 技能 + 迁 LB/RB，测试 `test_builtin_controls154.py:242` 断言锁定；作者设计文档三处原话（sha `3924ee4e`/`68c2ae2e`/`9f9b2814`）；`stand_test`（命名技能）≠ `Net::Stand`（policy 网络槽）分属两层；两份 profile 字节同 sha `e7b5c34b`。结论方向不变，证据强度升级。
- **防错动作**：①"字段文本"只是声明，必须追到消费代码（`configure.py`）+ 测试断言才算坐实；②判"作者意图/该不该这么用"，**设计文档（`docs/design/`、`console/docs/`）优先级高于模型 README 和 JSON 字段**——作者在那里写的是"为什么"，字段只写"是什么"；③翻案后必须全文 `grep` 旧结论关键词（如"拍板改为"）清理残留，防止同文档自相矛盾；④分层命名对象不能混用："命名技能（`[[policy.skill]]`）/policy 网络槽（`policy.stand`/`Net::Stand`）/管理动作槽（`actions[].slot`）"是三个不同层，引用必须点明是哪一层。

### 错误 10（自我质疑发现，最严重）：研究命题过时 + 记忆陈旧 + 仿真参数当运行时参数
- **触发**：用户"再深入查查有没有问题，自己质疑自己研究"——主动自查，不等用户质疑。
- **错误 A（命题过时，最严重）**：用户"单/双网络生产路径按你判断定"后，我直接进纸面源码+仿真争"要不要装 a481/stand 槽留空"，连做 4 轮。**没先问"板上现在装了什么、今天最新有效结论是哪份"**。事实：12-17 用户已授权写板把 a481d9f2 装进 `stand_test` skill 并真发过一次起身；12-20 上午板倒地 81 帧 held 零起身——**缺的是触发链不是策略**；今天更早的 `microduck-起身方案对照验证翻案-硬件差异与最优方案-2026-12-20.md` §0/§4 已写对结论。我后几轮答的是已解决的问题，最后"不装 a481"结论与板上事实冲突。
- **错误 B（仿真参数当运行时）**：多轮写"板上实际 error_gain_ratio 需读 toml"——该参数全树 `.rs`/`.toml` 零命中，只在 BAM 仿真 `actuator.py:55/102` 与训练元数据里，板上无此 runtime 字段，"板上读回"是伪命题。
- **错误 C（记忆陈旧）**：三份文档用长期记忆里的"板上 sha dc4594bf"当锚点——项目日志 `2026-12-14.md:141-142` 早已订正为 `db940b6a`（12-13 两次刷机后，build 4734cbb/control.44）；我引用的是压缩时停掉的旧值。
- **正确一手**：`2026-12-17.md:308-318`、`2026-12-20.md:34-38`、硬件差异文档 §0/§1/§4；`error_gain_ratio` grep 结果；`2026-12-14.md:141-142`。
- **防错动作**：①接"定生产路径/决策"类任务，第一步读当日 memory 日志 + docs/active 最新同主题文档，以**现场一手证据**定板上现状，先验证命题是否已被解决再研究；②说"某参数板上实际值需读回"前先 grep 固件 `.rs`/`.toml` 消费点，无消费点就不是运行时参数；③"板上当前 sha/build"只取最近一份日志/实测证据，禁长期记忆锚点；同源性用源文件 sha + strings + 回滚目录三重证，不用 build 字符串；④新开同主题研究前 `ls docs/active/*主题*` 按时间读最新 §0。

### 错误 11（第四次质疑发现，最严重）：把"上版结论"当最终，漏掉现场 N=10 实测 + 把仿真当真机
- **错误结论**（自我质疑文档 §2 第 2/3 条 + 硬件差异文档 §4）："头颈重校后起身未重测"→"最优=先重测再让 autod 自动触发 stand_test"。
- **为什么错**：①**12-19 已重测 N=10**（`stand-getup-10trial-20261219/formal_verdict.json`，只读采样、never_called 列明未碰写方法）：RTS 8/10=80%，但**连续站住仅 3/10=30%**、ROSE_THEN_FELL 5/10、NO_RISE 2/10——"未重测"是错的，且重测暴露出仿真没预测的 50% 二次跌倒率。②仿真 `sim_v2_a481_stand_sweep.json` 4/4 全 PASS（1.37–2.42s、final 3.8°、gz−0.998），真机只有 30% 保持——**sim-to-real gap 约 50 个百分点在"保持"维**，我拿"仿真 4/4 最强"直接翻译成"最优方案"跳过了它。③把 autod 当主起身是框架错误——官方三层（limp_fall 主起身 + StandUp 3s×3 重试 + Parked + autod watcher 兜底，`autonomous.md` §2:85-93 / `getup.rs` 头注释）是同一条链的三层；板上只有①且默认 OFF（`lib.rs:1850 limp_fall:false` vs 官方 `lib.rs:3500 true`/`main.rs:7640 assert "on by default"`），12-20 现场 81 帧零起身的根因是**开关没开**，不是"autod 没触发"。④同日 97-110 行已记 `bam_model` 状态泄漏假绿、旧 sweep 作废，我又拿 4/4 当最强证据——与错误 D 同型。
- **正确一手**：`stand-test-getup-rezero-retry-20261219.json`（重校后首次成功但夹带写意图调用不计样本）、`stand-getup-10trial-20261219/formal_verdict.json`（N=10 干净判决）、`sim_v2_a481_stand_sweep.json`（仿真 4/4）、`2026-12-20.md:42-44/62`（官方三层 + limp_fall 根因）、`2026-12-20.md:97-110`（泄漏翻案）。
- **防错动作**：①说"未重测/未实现"前，先 `ls .workbuddy/evidence/*主题*` 按时间扫证据目录，重测/刷板常有证据但没进记忆。②仿真 PASS 必须紧跟找同主题真机数据，无真机数据就明确写"仿真 100% ≠ 真机，gap 未知"，禁止把仿真最优直接叫"最优方案"。③判"起身/触发链"先分清官方三层各自身份（主/重试/兜底），板上实现了哪层、默认开没开，用 `.rs` 默认值 + 现场 config 双证。④每次引用仿真 sweep 前查同日是否有"状态泄漏/口径翻案"把它作废。

### 错误 12（"自己查资料决定"轮，决定性）：把"起身"和"起身并保持"混成一个问题，把协议差异误标成物理 sim-to-real gap
- **错误结论**：把真机 N=10 的 "held 30%" 读成"a481 网络保持能力差"，把仿真 4/4 vs 真机 30% 说成"~50pt sim-to-real gap（物理差异）"，并据此纠结 kp5→kp8 档位 / 姿态覆盖。
- **为什么错**：没逐次看轨迹、没读技能结束源码。①逐次拉 `summary.json`：起身后 tilt 稳定 2–5° 共 **8 次**（只有 02/03 全程没起），即**起身能力 80%**；跌倒 5 次全在 **duration=9s 技能到点、policy True→False 前后**。②源码 `main.rs:2730-2743`：stand_test 是 `home_recovery` 一次性技能，到点 `set_enabled(false)`+`hold=home()` 主动卸力回 HOME；`control.rs:519-535` 技能结束交回。③官方 `robotd-design.md:710/731`：起身后的持续保持靠 limp_fall 软着陆→交回 velstand 零命令站立，走的是站立网络，不是一次性 stand_test。⇒ 仿真测"stand 网络全程开(perpetual)"、真机测"一次性技能到点卸力"，**测试协议根本不同**，不是物理 gap。
- **正确一手**：`.workbuddy/evidence/stand-getup-10trial-20261219/summary.json`（逐次轨迹）、`main.rs:2730-2743`、`control.rs:519-535`、`firmware-integration-20261220/docs/design/robotd-design.md:710/731`。
- **防错动作**：①看到"成功率 X%"先拆成"子能力成功率"——起身/保持/长时是三件事，别混成一个数。②仿真 vs 真机数字打架时，**先对齐测试协议**（策略是否全程开、技能是否到点、是否卸力），协议不同就不叫 sim-to-real 物理 gap。③判"某网络保持能力"前先读该技能结束后切到什么状态（卸力/HOME/持续策略），源码 `skill_has_time`/`set_enabled`/`hold=` 三处必查。④起身链判断先分官方三层，板上 stand_test 走 home_recovery 卸力分支≠官方 handback→站立网络分支。

### 错误 13（"继续研究"轮）：给"开 limp_fall"方向时没查触发条件——官方三层全要求 driving
- **错误结论**："开 limp_fall + 交回 velstand 零命令站立就能解决现场倒地不起"。
- **为什么错**：没查 limp_fall/StandUp 的触发前提。①板上 `main.rs:3300` `eligible = was_driving && !safety.fallen()`——limp_fall 检测的是"正在摔倒"，不是"已躺地上"。②官方 StandUp 监控（`main.rs:3872` `!was_driving→watch.restart()`、`:4398` 启动条件）同样要求 policy driving。③现场 81 帧是 `policy=held`/torque-off/`fallen=true`/无人 driving——官方三层没有一层触发。④我说 autod 是"兜底"、limp_fall 是"主起身"，在"已躺地"场景顺序反了：对躺地鸭子，autod init+enable 获得 driving 是第一步。
- **正确一手**：板上 `main.rs:210-270`(LimpFall 定义/pose ramp)/`:3300-3337`(触发要 was_driving)/`:3370-3385`(Posing 交回 hold=home+reset)；官方 `firmware-integration-20261220/robotd/src/main.rs:3855-3935`(StandUp)/`:4398`(启动)；`sim_getup_official_pose.py:87-91`(静态起身初始条件=交回瞬间状态，这部分有仿真支撑)。
- **防错动作**：①判某机制能否解决现场状态时，先逐字读它的**触发条件**（eligible/guard），不要只看它"能做什么"。②"主/兜底"分层要带场景：动态摔倒 vs 已躺地是两个场景，顺序不同。③说"开开关就能解决"前核对现场状态是否满足开关的触发前提。

### 错误 14（第九轮"继续研究"）：推断"autod 接管能拿回 driving"没查它用什么 enable 参数——R17 门专卡这条
- **错误结论**："让 autod 在 fallen 时接管（robot.init+enable）获得 driving，limp_fall/StandUp 才有机会跑"——把接管当成一个必然成功的动作，没查它走哪条 enable 路径。
- **为什么错**：①autod getup watcher 启动条件 `official-autod-main/src/main.rs:921` `state.fallen && standing(&state.policy)`——**要求 policy 已 standing**，现场 `held` 下 watcher 根本不启动；`:932` policy∈{held,homing} 时 watcher 主动退出。②唯一能从 off 拉起的是 `stand_up`:648-675，用 `RobotEnable{on:true,toggle:false}`:662；R17 门 `main.rs:6176` `starting=on&&!was_enabled` 下，`toggle=false` 分支被拒时**直接 accepted:false、不 request_init**（`toggle=true` 才 request_init 回 HOME）；fallen 姿态下 HOME 门（`home_start.rs:29108e85`，`home_phase` 要 bringup Ready+tilt≤10°）不满足⇒被拒。③watcher 的 give back 也用 `on:true,toggle:false`:960/:986，同样被门拒。④"robot.init+enable"是我臆想的参数组合，源码里 autod 根本没这么调。
- **正确一手**：`home_start.rs:2` 注释"This never gates a policy that is already running (including official fall recovery)"（门只卡从关到开）+ IPC `main.rs:6194-6210`（toggle vs on 分支差异）+ `official-autod-main/src/main.rs:921/932/648-675/960/986`（watcher 启动条件 + stand_up/give back 参数）+ `main.rs:3667`（`home_recovery` skill 例外，与 init/enable 门是两套）。
- **防错动作**：①说"某组件能接管/触发"前，追到它实际发出的**具体 RPC 参数**（toggle 还是 on、init 还是 enable），别用中文概括代替。②门控要逐分支读：同一个门对不同参数（toggle/on）行为可能相反。③"刷了板没生效"先查代码路径在该状态下是否可达，别归因于"刷机失败/版本不对"。

### 错误 15（第十轮）：说"被门拒"没查调用时机——autod 在 fallen+held 下压根没有起身入口
- **错误结论**（第九轮 K）："autod stand_up 被 R17 门拒导致起身头无效"——把"手柄 Start 被拒"套到了 autod 身上。
- **为什么错**：①stand_up 只在 autonomous 开关边沿（`official-autod-main:827 was_on != Some(autonomous)`）触发；autonomous 持续 on、鸭子中途摔倒变 held ⇒ 边沿不再发生 ⇒ stand_up 不会再次调用。②getup watcher 启动要 `standing(policy)`（只认 walk|stand，`:601`），held 不满足；`:932` held/homing 时 watcher 退出。③主循环对 off 是"waiting (Start on the pad turns it on)"+continue（`:1000`），`off()` 注释明说 "never re-enables what somebody else disabled"。④其实 `RobotInit` 在 fallen 下放行（板上 `main.rs:6293` "init works whatever the robot is lying on"），但 autod 用的是 `RobotEnable`（要求 enabled 才进 Homing）而非 init。
- **正确一手**：`official-autod-main/src/main.rs:601-616`(standing/off 定义)/`:693/:827`(switched_on 边沿)/`:921/:932`(watcher guard)/`:1000-1004`(off 等待)/`:662`(stand_up 用 enable)；板上 `main.rs:6293`(RobotInit 放行)/`:3448`(enable 进 Homing 要 enabled)。
- **防错动作**：①判"某组件对状态 X 做了什么"必须先查它在 X 下**是否被调用**（调用时机/触发边沿/guard），再查它调用后是否被拒——顺序反了就把手柄路径误套到 autod。②区分状态标签的精确集合（standing=walk|stand、off=held|homing|limp_fall|limp_pose），别用"driving/没 driving"笼统代替。③找"现成能过门的入口"时逐个 RPC 比（init 放行 vs enable 被拒，同一 fallen 状态）。

### 错误 16（第十一轮执行）：查错 autod 源码树 + 差点改错配置文件——动手前必须 /proc 实证
- **错误倾向**：前面几轮读 `.upstream/official-autod-main`（官方原版）推断板上 autod 行为，但板上跑的是定制 v2 `c4ffb2b2`（`autod-switchsource-20261217/ws-main` 编译），两棵同 HEAD `e44a113` 但**文件内容不同**（定制树 `:1050/:1095` 有 RobotInit，官方树没有）。默认"同 HEAD=同内容"是错的。
- **第二个险情**：体检时读 `/etc/robot/robotd.toml`（28KB 带注释模板）判断 limp_fall 状态，但 robotd 实际加载的是 `/proc/<pid>/cmdline` 里的 `--params /etc/robot/feetech-ft5/robotd.toml`（2.5KB 精简配置）。改错文件=白改。
- **正确一手**：动手前 `tr "\0" " " < /proc/$pid/cmdline` 读进程真实 `--params`/`--config`；autod 二进制 sha 对刷机脚本 EXPECT_NEW；`robotctl configure --list` 只显示偏离默认键，不含未改的键（limp_fall 不在列表≠没生效，须看启动日志 `policy loaded ... limp_fall=true`）。
- **防错动作**：①查某组件行为前先用 `/proc/cmdline` + 二进制 sha 锁定"板上到底跑哪棵树/哪个配置"，别用目录名/HEAD 猜。②同 HEAD 不同内容要用文件级 sha 或关键行 diff 实证。③配置生效只认启动日志的字段值，不认 `configure --list`（它只列偏离项）也不认文件文本（可能没重启加载）。

### 错误 6：把"官方一手"当"可照搬"（这个前面已有适配铁律，本次再现）
- **错误倾向**：官方 `main.rs` 的双网络/StandUp 语义一度被当"板上就该这样"。
- **正确一手**：官方树全树无 hd1910/feetech 后端（`bus.rs` 硬绑 XL330），不能直接刷本板；板上是 kissqy 树。双网络语义两树同构（policy.rs `will_stand`/`resolve` 一致）可借，但参数/plant 必须本板重标。
- **防错动作**：引用官方一手后，必须过"适配性判据"（本板 plant 验证 + 消费链核对 + trait 接口无冲突），见已有适配铁律。

---

## 2. 版本锚点（本次锁定的 sha256 前16位，引用必须带）

| 文件 | sha256[:16] | 用途 |
|---|---|---|
| `official-microduck-7ada501-params/duck-control/src/policy.rs` | `cc3f64ebe8f52149` | 官方 will_stand/resolve 定义 |
| `official-microduck-7ada501-params/robotd/src/main.rs` | `e5b0fbb104203e21` | 官方 handback 语义 |
| `control48-full/Microduck-kissqy-*/firmware/duck-control/src/policy.rs` | `fcd5265e78286a73` | **板上** will_stand/resolve |
| `control48-full/Microduck-kissqy-*/firmware/robotd/src/main.rs` | `8bf5662db89056a2` | **板上** set_standing_disabled:2112 / handback:3377 |
| `control48-full/Microduck-kissqy-*/firmware/robotd-params/src/lib.rs` | `c2c2a23da3be9f8d` | limp_fall 默认 false:1850 |
| `control48-full/Microduck-kissqy-*/firmware/duck-ipc-proto/src/lib.rs` | `44bbc8e240fec773` | kind=perpetual 官方定义:2602-2605 |

> ~~板上实际运行二进制 sha `dc4594bf…`（记忆锚点）~~ **已订正（自我质疑）**：`dc4594bf` 是 12-12 wake-greet 版的陈旧锚点；12-13 又刷两次（proximity→audio-share），当前板上 robotd sha = `db940b6a…`、build `4734cbb/control.44`（`2026-12-14.md:141-142` 一手）。源码树 BUILD.json 声明的 v167 发布二进制 `da2bab23…`（`1fa8438/control.43`）与板上不同是**预期的**（板上是本地叠加刷机产物），同源性用源文件 sha（main.rs/intents.rs）+ 功能 strings + 回滚目录三重证，不用 build 字符串。

---

## 3. 下次研究前的强制检查清单（做成习惯，不是可选）

1. **字段语义**：我要用的字段，消费点在哪？（`grep -rn 字段 --include=*.rs`；只有定义无消费⇒对结论无效）
2. **描述 vs 语义**：我引的是 description/name（untrusted）还是 kind/command/idle（被消费）？
3. **版本绑定**：每个行号都带"文件+sha+行号"了吗？有没有跨官方树/板上树混引？
4. **口径标注**：每个数字/结论都标了"源码事实/仿真现象/实机事实"和口径（kp8/gain5、ratio 1.0/1.3217、MJ 3.7/3.14）吗？
4b. **口径隔离（2026-12-21 错误35 升格）**：对多源证据做排序/聚合/统计前，先按口径分组（plant kp5/kp8、姿态、版本、仪器、仿真/实机），**跨口径不混排**。工具默认只用本板口径产生推荐，乐观口径单列 excluded。本项目已在 plant 口径、暴露窗口径、姿态种子口径、活动/结论文径上反复栽跟头，此条为强制。
5. **引用溯源**：每个"已知缺陷/已知行为"都溯源到原始实验/源码、核对对象 sha 了吗？
6. **先查全再拍板**：拍板前跑过"消费链 + 同源性 + 门控现状 + 回滚路径"四查了吗？
7. **翻案即登记**：又翻案了？先把错误写进 §1 和 MEMORY 防错条，再改结论。
8. **代码层 vs distribution 层**：拍板"用哪个策略/槽/配置"前，两层都查了吗？①代码层能力（will_stand/字段消费点）②打包采用层（management-profile 的 slot/retire、*.toml 实际值、模型 README 用途声明）。"代码支持"≠"打包采用"≠"作者推荐"；任何一层说"不要这么用"就不得拍板采用。
9. **字段文本 → 消费代码 → 设计文档三连**：判"配置/字段意味着什么"时，①字段文本（写了什么）→②消费代码（`configure.py` 等真执行了吗）+ 测试断言锁定→③作者设计文档原话（`docs/design/`、`console/docs/` 的"为什么"）。三级缺一不可，设计文档优先级最高。
10. **分层对象点名**：`stand_test`（命名技能）、`policy.stand`/`Net::Stand`（policy 网络槽）、`actions[].slot`（管理动作槽）是三个不同层，引用必须点明层级，禁止笼统说"stand 槽"。
11. **翻案后全文一致性扫描**：翻案/改判后 `grep` 旧结论关键词（如"拍板改为"）扫全文，清理残留矛盾句——防同文档两处打架。
12. **命题先验证再研究**：接到"定路径/拍板/研究 X"任务，第一步读当日 memory 日志 + docs/active 最新同主题文档 §0，确认 X 在板上是否已解决/是否仍成立；用现场一手证据定"板上现状"，不从源码树推演现状。答过时命题 = 白做且可能与事实冲突。
13. **运行时参数判据**：说"板上某参数实际值需读回"前，先 `grep 参数名 --include=*.rs --include=*.toml` 固件树；无消费点 ⇒ 它是仿真/元数据参数，不是运行时参数，禁写"板上读回"。
14. **板上 sha 取实测不取记忆**："板上当前 sha/build"只引用最近一份当日日志/实测证据 JSON，禁长期记忆锚点；判同源性用源文件 sha + 功能 strings + 回滚目录三重证，不用 build 字符串单点。
15. **"未测/未实现"先扫证据目录**：写"尚未重测/还没做"前，`ls .workbuddy/evidence/*主题*` 按时间扫，重测/刷板常已有证据只是没进记忆（本次 N=10 实测躺在 evidence 目录里被我漏掉）。
16. **仿真 PASS ≠ 真机可用**：引仿真结果必须紧跟找同主题真机数据；无真机数据明确写"仿真 100%≠真机，gap 未知"，禁止把"仿真最优"直接叫"最优方案"。有 sim-to-real gap 时如实报 gap 数值，不用仿真掩盖。
17. **起身/触发链先分官方三层**：limp_fall（主起身）/ StandUp 重试+Parked / autod watcher（兜底）是同一条链三层，判"缺哪层"先查板上 `.rs` 默认值 + 现场 config 双证，禁止把 autod 当主起身或把"开关没开"说成"策略不行"。
18. **仿真 sweep 引用前查作废**：每次用某份 sweep 作 PASS 依据前，先扫同日日志有无"状态泄漏/口径翻案/plant 差异"把它作废（本次 4/4 就是泄漏翻案前的旧口径）。
19. **成功率先拆子能力 + 对齐测试协议**：看到"X% 成功"先拆成起身/保持/长时子能力，别混成一个数；仿真 vs 真机数字打架先对齐测试协议（策略是否全程开、技能是否到点卸力），协议不同≠物理 sim-to-real gap；判"网络保持能力"前先读技能结束后切到什么状态（`skill_has_time`/`set_enabled`/`hold=`）。
20. **机制触发条件先于能力**：判"某机制能否解决现场状态"先逐字读触发 guard（eligible/was_driving/!fallen），再看它做什么；"主/兜底"分层带场景（动态摔倒≠已躺地）；说"开开关就能解决"前核对现场状态满足触发前提。
21. **接管要追到具体 RPC 参数**：说"某组件能让 policy 接管/起身"前，追到它实际发出的具体调用（enable 的 toggle vs on、是否 request_init），别用"init+enable"这类中文概括；门控逐分支读，同一门对不同参数行为可能相反。
22. **"刷了没生效"先查路径可达性**：某功能刷了板却没效果，先查该代码路径在当前状态（held/fallen）下是否可达（启动 guard + enable 参数 + 门控），别先归因刷机失败或版本不对。
23. **"被门拒"前先查调用时机**：判某组件对状态 X 的行为，先查它在 X 下是否被调用（边沿触发/guard），再查调用后被拒与否；别把 A 路径（手柄 Start）的门拒套到 B 路径（autod）。
24. **状态标签用精确集合**：standing=walk|stand、off=held|homing|limp_fall|limp_pose——用精确字面集合判 guard，别用"driving/没 driving"笼统代替。
25. **动手前锁死目标**：写配置/刷机前先 `tr "\0" " " </proc/$pid/cmdline` 读真实 `--params`/`--config` 路径 + 二进制 sha 对刷机脚本，别用目录名/HEAD 猜（同 HEAD 可能不同内容）；配置生效只认启动日志字段值，不认 `configure --list`（只列偏离项）。
26. **低风险改动先摘、高风险改动等数据**：多方案时先做零刷机/可逆的那步（如开 limp_fall），拿到真机数据再决定高风险步（如改 watcher 自动上力）；别在零数据时叠高风险改动。"用数据说话"= 没有数据就不拍板高风险项。
27. **"卸力/上力"必须查 `set_torque()` 调用点**：判某状态是否断力，不许从 `set_enabled(false)` 或 `hold=home()` 望文生义——全树 grep `set_torque(false)` 逐处看是否在该路径上（本次查出的 6 处：关机/relax/reboot/LB 上力失败回滚，正常 LB 结束不在其中）。`enabled=false` ≠ 断电，`held` ≠ limp。
28. **"无工具链"先查非默认 PATH**：说"本机无 cargo/编译 UNVERIFIED"前，先 `find / -name cargo` 并查 `/root/.cargo/bin`（WSL 默认用户 PATH 常不含）；再用 `-p <crate>` 缩到目标包（不要 `--workspace` 被无关系统库依赖卡住）。编译失败必须做**未打补丁基线对照**，否则不能说"补丁引入失败"。
29. **写操作先查后写 + 副作用不重放**：发任何写 RPC（enable/do/init）前先读当前状态、已满足就 SKIP；写调用只发一次，超时/响应丢失记 UNKNOWN 不自动重放（"没收到回执"≠"没生效"）；读失败/非法参数不以"换条路径重试"降级。审计见 `rpc_write_guard.py --audit`，报 FAIL 先核对是否"刻意先写后观测"的动作链，用带理由的 `# guard-waiver:` 显式化，**禁止靠放大窗口/删检查凑绿**。

### 错误 29（第九轮）：把"事件发生的邻近时间"当"触发因果"——跌倒在技能运行中却算到点卸力头上
- **错误结论**（错误12 一手里写）："5 次跌倒全在 duration=9s 技能到点、policy True→False 前后"，长期据此把"到点卸力"当二次跌倒触发。
- **为什么错**：只看事件在时间上接近，没逐帧对齐 `policy_enabled` 与 tilt 的先后。逐帧数据（`.workbuddy/evidence/stand-getup-10trial-20261219/summary.json`）：5 次跌倒 tilt>45° 都在 t=4.55/6.07/5.57/7.59/6.59s 且 **policy_enabled=True**；True→False 统一在 t=9.1s（跌倒后 2–5s），是倒地后技能自然到点，不是触发。3 次站到 11.6s（>9s）仍直立 ⇒ 到点后照样站得住。
- **正确一手**：跌倒前 tilt 稳定 2–3°、突发倾倒（side_06 2.9°→68.1° 一帧），0.5s 采样 + on-site holder ⇒ 人手撤离 vs 策略瞬时失稳不可分辨，真因 UNVERIFIED。
- **防错动作**：判"X 触发 Y"必须逐帧看 X、Y 先后与 X 发生时系统的状态位，不许用"时间接近"代替因果；`policy_enabled=True→False` 这类到点转换要看它相对跌倒时刻在前还是在后。数据分辨率不够（0.5s）就标 UNVERIFIED，禁推演补细节。

### 错误 30（第十轮）：验证工具自身的判据没拿真数据回归 —— 真起身必然被误判人扶
- **错误结论**：`md_getup_verify.py` 用"站立前 tilt 降幅>30°/s ⇒ 人扶否决 PASS"当防假阳性判据，且此前一直当它是可信的起身判决仪器。
- **为什么错**：合成自检只测了"人扶缓慢下降"场景，没拿真起身轨迹回归。实测 N=10：8 次真起身全部有 40-95°/s 降幅（stand_test 从倒地扶正到直立，0.5s 采样必然陡降）⇒ 100% 假阴性。网络起身与人扶物理上都表现为 tilt 快速下降，单靠速率不可分辨。
- **正确一手**：起身网络证据（a481 sha / stand_test / home_recovery）升为唯一主判据，人扶假阳性靠"无网络证据"排除（人扶不会伪造模型 sha）；tilt 骤降降级为记录字段。修正版 sha `2cbe7486…`，自检 5 场景 + N=10 真实轨迹回归全对。
- **防错动作**：任何"排除假阳性"的判据，必须用**已知真阳性样本**做回归，确认不误杀真阳性；合成自检必须含"真阳性也带该特征"的用例。判据把某物理特征当否决项前，先问"真事件是否也有这个特征"。仪器本身的 bug 会让所有下游判决失效，优先级高于被验证对象。

31. **刷板目标必须看实际生效的 ExecStart，不能只看 unit 主文件**：本轮差点把补丁刷到 `/opt/robot/daemon/current/bin/robotd`——那是 unit 主文件里的路径，但 drop-in `/etc/systemd/system/robotd.service.d/zzzz-r17-0151.conf` 已把 ExecStart 覆盖成 `/opt/robot/fanhao/robotd`，`systemctl show robotd -p ExecStart` 才是唯一真相。
- **为什么危险**：按主文件路径刷，sha 验证全过、服务重启正常，但跑的还是旧二进制——"刷成功"是假象，且误伤了一个不参与运行的副本。
- **防错动作**：刷任何 systemd 管理的二进制前，① `systemctl cat <unit>` 看全部 drop-in ② `systemctl show <unit> -p ExecStart --value` 取最终路径 ③ `readlink -f /proc/<MainPID>/exe` 或 `ls -l /proc/<MainPID>/exe` 交叉核对（注意权限可能拒读，退回前两条）④ 刷前把当前运行二进制拉本地做逐字节回滚点（板上 /tmp 的旧副本可能已被清）。

32. **修法要针对现场失败点，不要"换个网络接管"绕过根因**：我把 limp_fall handback 修成"交回 stand_test 起身网络"（方案 A），连查五轮 index/门控/ABI/控制权都自洽——但从未验过"从 HOME 姿势喂起身网络"这个前提。本轮读 `main.rs:3274-3281` 才发现 limp_fall 的 600ms pose ramp **已经把机器人摆回 HOME**（起身是固件做的），现场 36°→95° 只因 `enabled` 没清、walk 接管；正解是清 `enabled` 让 held 保持 HOME（方案 B），不是引入 stand_test。
- **为什么错**：一直盯着"哪个网络能起身"，没问"这个场景还需不需要网络起身"。stand_test 训练/仿真初始姿态全是 tilt0=90° 倒地（`sim_v2_a481_stand_sweep.json`），从 HOME 喂它无任何证据；N=10 还显示该网络运行中 50% 跌倒。
- **防错动作**：①修法前先写清"现场失败发生在哪一环、那一环的职责是什么"，修那一环，不要引入新组件去覆盖它；②引入任何 NN/技能前，必须核对它的**训练/仿真初始分布是否覆盖当前现场姿态**，不覆盖就是 UNVERIFIED，不能因为"它是起身老师"就套用；③一个方案被连续多轮"验证通过"时，要主动回头质疑**前提**（场景/需求本身），而不是继续深化同一条路径的细节。

### 错误 33（2026-12-21 固化 RPC 写守卫）：审计工具自身先误报，再改工具迎合现状会掩盖真问题
- **触发**：用户「固化」——把 xiaozhiPro MCP 协议 §8 一手规则「响应丢失不代表没产生副作用、工具调用不能跨版本重放」固化成可执行工具。
- **错误倾向（当场拦住，未进入结论）**：初版审计器 `rpc_write_guard.py` 用 12 行/6 行窗口判"写前是否有读"，把 agent v3 的 `wait_ready`(L87/88) 和 `recover`(L151/152) 主动扶正链误判为 4 处盲写（FAIL_HIGH_RISK_BLIND）。这两处实际是「先卸力→发 stand_test→15s 观测循环逐帧 status() 回读」的刻意设计（第50轮一手：技能结束 driving 关，recover 必须显式重开），只是回读在窗口外。
- **两次纠错而非"调窗口凑 PASS"**：①先按真实语义扩窗口到 12 行 + 认 `status()` 为回读——recover 仍报盲写；②不继续放大窗口（那会让工具形同虚设），改为**显式豁免机制**：写前 `# guard-waiver: <理由>` 注释 + 写后有观测循环才记 `WAIVED_DOCUMENTED`，**无理由不认豁免**。在 agent v3 的 recover 处写明豁免理由（引用第50轮一手）。最终审计 PASS 6 调用 0 盲写，agent v3 回归 10/10 无回归。
- **一手来源**：`hougeai/xiaozhiPro` dev 分支 `docs/mcp-protocol_zh.md` §8 原话「工具调用不能跨版本、重连自动重放，响应丢失不代表没有产生副作用」「非法请求/上传失败/超时不是降级信号」；`device_state_machine.cc` 显式白名单转换表 + 非法转换拒绝（借思想，不搬 C/ESP-IDF 代码到 Rust 板）。
- **防错动作（已固化进工具）**：①W1 写前先查状态，已满足就 SKIP；②W2 写只发一次，超时记 UNKNOWN 不重放；③W3 读失败/非法参数不是盲写或换路径重试信号；④审计器报 FAIL 时先核对是不是"刻意先写后观测"的动作链，用带理由的豁免显式化，禁止靠放大窗口或删检查凑绿；⑤总控 dry-run 接入审计为 **INFO 级、非硬闸门**——工具误报不得阻断真流程。工具 `.workbuddy/evidence/_ssh_helper/rpc_write_guard.py`，selftest **11/11**，含"有理由豁免=WAIVED/无理由仍盲写"两条负对照。

### 错误 34（2026-12-21 AI 控制准入判定器）：把"活动准入"和"结论准入"混成一个 verdict
- **触发**：用户「继续把AI控制功能再深入研究一下」——固化 AI 控制准入判定器 `ai_control_admission.py` 时，selftest 8/9。
- **错误**：我给"贝叶斯优化自动调参（未真机验证）"写的测试期望是 `REJECT_UNVERIFIED`（拒绝），但判定逻辑按"环外功能无物理风险"判 `ADMIT_OUT_OF_LOOP`（放行）。第一反应差点改测试期望去迎合逻辑（或反过来把逻辑改成拒绝环外活动）。
- **为什么错**：这是项目反复栽的**口径混用**同型——"这个活动能不能跑"（环外 BO 调参，无物理风险，当然能跑）和"这个活动输出的结论能不能当真机数"（没真机验证，不能当）是**两个不同的判定对象**，我却塞进一个 verdict。跟 §4zt 暴露窗、§4zu 姿态种子两次翻案同源：一个字段承载两种语义。
- **正确一手**：一手证据（DiffTune 10 次试验、引导式 BO、SAASBO）只证明"环外调参活动值得做"；项目铁律"plant 偏乐观 / UNVERIFIED≠PASS"要求"未真机验证的结果不得当结论"。两者不矛盾，是两层。
- **防错动作（已固化进工具）**：①判定器把 verdict 与 action 拆成两层——verdict 只管活动准入（ADMIT_OUT_OF_LOOP），action 明确警告"未真机验证→禁止当结论或写入固件"；②selftest 拆成两条分别验（活动=ADMIT、结论警告串存在），10/10；③通用规则：**设计一个判定字段前先问"它判定的是动作还是结论"**，两种语义不许共用一个字段；④任何"能跑但结果不可信"的场景，verdict 放行 + action 警告，不要用一个 REJECT 掩盖两层。

### 错误 35（2026-12-21 离线参数寻优器首跑真实数据）：多目标排序未隔离 plant 口径，kp8 乐观 plant 假绿挤掉本板推荐
- **触发**：用户「把能落地的都落地」——落地环外 BO 调参方向，写 `offline_param_tuner.py` 从真实仿真证据表 `sim_kp5_candidate_matrix_20261220.json` 做多目标排序。
- **错误**：首跑真实数据，排序把 `noise10_kp8`（cover=1.0/tts_med=1.45s/score=8.548）排第一，推荐了它，把本板 kp5 的 `823g20k_kp5`（score=7.558）挤到第二。这与项目一手结论"kp8 plant 偏乐观、仿真假绿、本板真机口径是 kp5"直接冲突——工具再用乐观 plant 选策略，等于把已证伪的假绿重新迎回来。
- **为什么错**：证据表 6 个候选里有 5 个 kp5（本板口径）+ 1 个 kp8（旧乐观口径），我只按 score 排序，**没按 plant 口径分组**，跨口径混排。这正是项目反复栽的"口径混用"同型（§4zt/§4zu/错误34），只不过这次混的是 plant 口径而非姿态/暴露窗口径。
- **正确一手**：`sim_kp5_candidate_matrix_20261220.json` 的 `plant` 字段明写 `hd1910_official_m6_kp5.0` vs `kp8.0`；起身离线仿真报告 §3 明确"same noise10：kp8 1.41s vs kp5 7.08s，仿真偏乐观"；`plant_credibility.py` 量化四姿态比值中位 2.47×（face_down 单项 5.02×）。
- **防错动作（已固化进工具）**：①`rank_evidence()` 强制按 plant 口径分组，默认只用本板 `kp5_BOARD` 产生推荐，kp8 候选单列 `excluded` 并写明"乐观 plant 会假绿，禁与本板混排"；②`caliber=None` 默认隔离，显式覆盖须在日志写明；③selftest 加 3 条（推荐只在本板 kp5/kp8 被排除/口径字段写明），17/17；④配套 `plant_credibility.py` 把 kp5/kp8 偏差固化成信任折扣+分级，缺失配对判 INCONCLUSIVE 不硬算。⑤通用规则：**任何多源证据排序/聚合前，先按口径（plant/姿态/版本/仪器）分组，跨口径不混排**——这是本项目第 N 次栽在口径混用，升格为强制检查项。
- **另一处测试拍脑袋（同轮）**：合成 BO 函数最优点被我写死 0.7，但 sin 项把它推到 0.332，导致假 FAIL；plant 可信度分级写死 SEVERE，但四姿态比值中位 2.47 实为 MODERATE。两处都没改期望凑绿，而是改成"用网格扫描算真最优再比"和"断言分级与门槛一致"，并各加一条注释。教训：**测试的期望值必须来自一手计算，不能凭直觉写死**。

### 错误 36（2026-12-21 五方向落地自检）：两处"信号方向/窗口"拍脑袋，selftest 抓出后按一手修正
- **触发**：用户「把能做的都做了」——把五个研究方向做成可执行工具，其中方向②切 HOME 扰动回放、方向③防跌预测自检各抓出一次我自己的错。
- **错误 A（方向②maxerr 方向写反）**：我假设"切 HOME 时关节朝 HOME 收敛 → maxerr 下降"，把扰动判据写成 `maxerr_delta <= -3`。真实 planA 轨迹 t=49.45→50.05 是 tilt 6.8°→23.85°（+17.05°）、maxerr 7.38°→13.04°（**上升** +5.66°）——关节从 stand_test 姿态被拉向 HOME 的过渡中，机身先被扰动、误差瞬时增大，下一帧才收敛到 4.61°/guard=True。selftest 5/7 FAIL。
- **错误 B（方向③abs 抓错窗口）**：我用 `abs(相邻帧增量)` 抓"首个预跌跳变"，抓到的是 t=0→0.51 **起身阶段**的下降沿（maxerr -42°/tilt -33°），不是跌倒前兆，导致"maxerr 先于 tilt"判 False。真实跌倒前序列是直立后 t=1.51→2.02 maxerr +31.78°（tilt 才 +1.13°）、t=2.02→2.52 maxerr +62.49°（tilt +13.45°）——maxerr 确实先动，但必须限定 `upright_at 之后 + 正向跳变`。selftest 4/6 FAIL。
- **为什么错**：两处都是"凭直觉写信号判据"——没先看真实逐帧数据的方向与阶段，就把物理假设（收敛=下降、跳变=绝对值）当判据。这是错误35"测试期望拍脑袋"的同型，这次错在**判据本身**而非测试期望。
- **正确一手**：planA_verify_20261220.jsonl 第 44-53s 逐帧（切 HOME 帧 maxerr 上升）；limpfall_ntrial_20261220_partial.jsonl trial1 逐帧（直立后 maxerr 先于 tilt 跳变，fell_at=4.04/upright_at=1.01）。都先实测 delta 再定判据。
- **防错动作（已固化进工具）**：①方向②判据改成 tilt 跳变≥10° 为主、maxerr 显著变化 `|Δ|≥3°` 为辅证（不假设方向），源码注释写明一手方向；②方向③改成只在 `upright_at` 之后找**正向**跳变（maxerr/tilt 增加），源码注释写明 abs 抓起身下降沿是 bug；③两处 selftest 都用真实逐帧值断言（+17.05°、maxerr 3.53s 提前量），修实现不改一手断言；④通用规则：**写时序信号判据前，先打印真实逐帧 delta 序列，确认方向（升/降）与阶段（起身期/技能期/跌倒前），禁止用 abs 抹掉方向信息**。

### 错误 37（2026-12-21 板子上线实测预检）：电压读数源凭空假设空目录，真源是 robot.health RPC
- **触发**：用户「板子上线了」，准备跑上线即用的全自动验证总控 `run_full_validation.sh`。
- **错误**：12-21 我写预检时凭空假设电池电压在 `/sys/class/power_supply/*/voltage_now`（微伏→V），并规定读不到就 `BAT_V=NA` 拒绝刷机。板子一上线实测该目录是空的（`ls /sys/class/power_supply/` 总数为 0，无 voltage_now），预检会误判 `BAT_V=NA` 把整条验证链挡在外面——一个我自己写的假前置条件，差点让真机验证跑不起来。
- **为什么错**：写脚本时没上板确认读数源，把"Linux 通用电源节点"的经验当成本板事实，违反"字段/路径先查消费点"的一手铁律（与错误 35/36 的"拍脑袋"同型，这次错在**运行时数据源**）。
- **正确一手**：`robotctl health --json` 实测 `robot.battery.volts=8.02`（板子已充电，percent 89%）；等价 RPC `robot.health` 的 `result.battery.volts` 直接可读（不依赖 robotctl v37/robotd v40 版本警告）；`robot.busStatus` 只有 `nominal_voltage=7.4`（标称非实测）不能当电压。项目历史 12-20 日志也早写"无实时 sysfs 电压，用 voltage_scale_mult 作代理"——我写脚本时没翻这条。
- **防错动作（已改脚本）**：①`run_full_validation.sh` 预检电压源改为 `robot.health` RPC 的 `battery.volts`，`isinstance(int,float)` 判定，去掉空目录 glob；②注释写明"板上 /sys/class/power_supply/ 空目录（12-21 实测），唯一可靠源=robot.health RPC"；③通用规则：**写依赖板子状态/路径的预检前，先上板跑一次确认读数源真实存在，禁止把通用 Linux 经验当本板事实**；④刷机这类高风险动作的电压前置检查，读数源必须一手实测过。

### 错误 38（2026-12-21 板子上线真刷机）：三个上线脚本各有一个"离线想当然"假设，逐个真跑才暴露
- **触发**：错误 37 修好电压预检后跑 `run_full_validation.sh`，刷机/配置/负对照三处接连卡住。
- **错误 A（sudo 裸调）**：`flash_autorecover.sh`/`deploy_823g_stand.sh`/`run_negative_control.sh` 里我写裸 `sudo install/python3/systemctl`，但板上 sudo 非 NOPASSWD、SSH 非交互无终端 → `sudo: a terminal is required to read the password`。历史成功脚本 `flash-b-remote.sh` 早用 `printf "$PW" | sudo -S -p ''`，我写新脚本时没参照。
- **错误 B（stdin 竞争）**：第一次修法 `printf '%s\n' "$PW" | rssh 'read -r PW; ...'` 最小复现成功、但在多段 `&&` 链里 `read` 读空（ssh 认证/askpass 与管道 stdin 竞争）。改为 base64 口令做命令参数、远端内部 `printf | sudo -S`。
- **错误 C（toml section 写错）**：`enable_autorecover_config.py` 找 `[safety]`，板上实测是 `["safety"]`（带引号表头）→ `NO_SAFETY_SECTION`，配置没写入、robotd 没重启（固件虽替换但跑的还是老进程，直到手动修正）。我在 12-21 离线写脚本时凭 TOML 常规写法假设，没上板核对真实表头。
- **为什么错**：三个都是"离线写上线脚本时凭通用经验/常规写法假设，没上板真跑一遍"。这正是错误 37 的同型——离线 dry-run 只查语法/产物存在，查不出运行时环境差异（sudo 策略、stdin 行为、真实配置表头）。
- **正确一手**：板上 `sudo -S` + base64 口令参数（实测 SUDO_OK）；toml 表头 `["safety"]`（`grep -n '^\['` 实测）；systemd MainPID 的 `/proc/$pid/exe` sha 才是真实运行固件（`pgrep -f` 会自匹配 SSH 命令自身，抓到假 sha `ccbd5106`）。
- **防错动作（已改脚本）**：①三个脚本 sudo 全改 base64 参数 + `sudo -S`；②配置脚本 section 正则兼容 `["safety"]`/`[safety]`；③负对照 trap 的 make_cfg 同样兼容；④通用规则：**上线脚本必须在真实板子上逐段真跑验证，dry-run 不算；每个外部依赖（sudo 策略/配置键名/表头写法/进程识别）都要一手实测，禁止凭常规写法假设；核对运行固件用 systemd MainPID 的 /proc exe，不用 pgrep -f 自匹配**。

### 错误 39（2026-12-21 真机验证首跑）：agent 假设开机即 homed，忽略 R17 门死锁
- **触发**：错误 38 修好后跑全自动验证，两轮都在 T1 `NEED_MANUAL_RESET` 中止，n=1 无数据。
- **错误**：`md_auto_agent_v3.py` 的 `wait_ready()` 假设板子开机即 `homed=true/关节归位`，未 homed 时只用 `enable off + stand_test` 尝试扶正。真机实测：板子重启后 `homed=false`、`maxerr=131.5°`，`robot.enable on` 被 R17 门拒（"尚未完成回 HOME，或正在卸力/关机；请回 HOME、扶正"），`stand_test` 也拒（"卸力或回 HOME 途中，仅确认倒地后可按 LB 起身"）——形成"要 driving 需先回 HOME、要回 HOME 需 driving"的死锁，agent 40s 超时中止。
- **为什么错**：我写 agent 时凭"之前验证板子都是直立 ready"的经验外推，没考虑重启会丢 homed 态；且把"enable 在 guard 拒时自动 request_init→Homing"当通用事实（记忆里的说法），实测 `robot.enable` 在 R17 门拒时**不会**触发 Homing，只返回拒绝。
- **正确一手**：`robot.init {}` 被接受（accepted=true），触发 Homing——实测 homed false→true、maxerr 131.5→4.1°、tilt 收敛 4.0°、ready=true，约 10s；`robot.skills` 实测 built_in=[ground_pick,sit_toggle]、skills=[roulade,kick_left/right,roller_stand,stand_test]，`do init/homing/home` 全都因 "policy not driving" 被拒，唯独 RPC 方法 `robot.init` 能触发 Homing。
- **防错动作（已改 agent）**：①`status()` 加 `homed` 字段；②`wait_ready()` 检测 `homed=false` 时发 `robot.init {}` 触发 Homing 并等 10s 收敛，再判 ready；③selftest 10/10 通过、已上传板上；④通用规则：**验证脚本的前置假设（homed/ready/driving/电压）必须逐条用真机状态一手验证，不能凭"之前是这样"外推；遇到门控拒绝先读 reason 原文定位是哪道门，别猜动作链**。

### 错误 40（2026-12-21 真机验证 T1）：跌倒注入被 sitstand 起身门控拒，却把起身姿态变化当成跌倒
- **触发**：错误 39 修好后第三次跑总控，T1 终于注入成功跑起来，但抓到的 fall 数据有假。
- **错误**：agent `fall_inject()` 只管发 `robot.do sit_toggle` 然后抓 `fallen/tilt` 跳变，从不检查 `robot.do` 的回执。T1 实测 `ack=False`、`reason='手动起身正在运行；Start 可取消回 HOME'`——sit_toggle 根本没执行，但 agent 仍抓到 `fell=True/tilt61.5°/FACE_UP` 并写进 trial。这是 sitstand 自动起身过程的机身倾斜，被误判成跌倒注入成功。
- **为什么错**：我写 agent 时假设"发了 sit_toggle 就一定跌倒了"，没查回执、没考虑门控。这是错误 35/36/39 的同型——**凭假设跳过一手验证**；这次的后果更隐蔽：假跌倒会作为有效 trial 进入 RSR 分母，把验证结论带偏。
- **正确一手**：源码 main.rs sha8bf5662d `:5870` `home_recovery && skill!="stand_test"` → refused("手动起身正在运行")；`:5868` 未 driving → "press Start on the pad"；`:5872` 未 homed → "going to its home pose"。开机 seated_boot 或 robot.init 遇坐姿都会 `begin_boot_rise()` 走 sitstand（`:3457`/`:2628`），窗口约 rise1.5+ramp2.5=4s。T1 一手：reboot→seated boot→Homing→home_recovery=true→sit_toggle 被拒→假 fell。
- **防错动作（已固化）**：①agent v3.3 `fall_inject()` 检查 `accepted`，命中门控拒串返回 `verdict=CONTAMINATED`+`fell=false`，main 循环显式记作废、不进 judge；②`wait_ready()` 追加等 `home_recovery=false`（sitstand 结束）再注入；③fall 记录补落盘 `homed/home_recovery/ack/reason` 供离线复核；④新增 `fall_inject_validity.py`（9/9）判 CLEAN/CONTAMINATED/SUSPECT_FALL/UNVERIFIABLE，T1 真实数据判 CONTAMINATED；⑤judge_validation 作废 trial 不进 RSR 分母但单列 `invalid_excluded`；⑥通用规则：**任何"注入动作"必须验回执 accepted，失败即作废 trial 而非当作成功；抓取状态跳变前先确认动作真的执行了，禁止把自然过程变化当成注入效果**。

### 错误 41（2026-12-21 坐姿后倒查证）：两处过度归因——"老 checkpoint 缺加固"理由错 + "runtime head 范围是 bug"被反例证伪
- **触发**：用户现场观察"坐下颈部后仰导致后倒、别人项目不会这样"，我追查板上 sitstand 网络 `1c94934c` 的版本与配置。
- **错误 A（"老 checkpoint"标签不准确）**：我上轮说板上是"2026-10-01 老 checkpoint、加固是 10 月后加的所以缺加固"。一手纠正：官方加固版是 `vfhxgrum@2250`（commit `77ffadf`，branch `sitstand_no_fall_back`），板上是 `model_10000.pt`（revision `25791f0b`、iteration 10000、2026-10-01）——**两个独立训练 run，不是同 lineage 的新旧版**。但"缺加固"结论本身对：板上 `deployment-contract.json` 里 `seated_tip`/`seated_head_jerk`/`neck_strain_leaned` 全 0，训练 head 范围仅 ±0.05rad；官方加固版训练 head ±1.10rad、有抗后倒课程。
- **错误 B（"改 runtime head 范围"假设被自己查出的反例证伪）**：我发现固件 `deployment.rs:211` 把 head clamp 上限设为 `deployment-runtime.json` 的 ±1.1（非训练 contract 的 ±0.05），一度判定"这就是后倒根因、改成 ±0.05 即可零刷板根治"。继续查证推翻：**所有模型包（walk `1cbf8730`/stand `a481`/sitstand `1c94934c`）的 runtime 全是 ±1.1、contract 全是 ±0.05**——这是官方统一有意配置（给用户头部控制权限），不是 sitstand 的 bug。贸然改会破坏所有模型头部控制。
- **为什么错**：两处都是"抓到一个差异就立因果"——错误 A 用"老 checkpoint"标签代替 lineage 一手核对；错误 B 用"contract vs runtime 数值不同"直接立"配置 bug"结论，没先查这个差异是不是全局统一设计。同型于第 46/52 轮（少量点立因果→纳入全量证伪）。
- **正确一手**：`sitstand_policy.md:8-10/28-35/59-68/94` 官方 lineage + open item 原文；板上 contract 加固项 grep 全 0 + head ranges ±0.05；所有模型 runtime head 全 ±1.1（`deployment-runtime.json` 逐个核对）；固件 clamp 用 runtime（`deployment.rs:211 self.limits[offset+i]=(lo,hi)`）。
- **防错动作**：①结论改为"板上 sitstand 网络缺官方防后倒加固，遇 ±1.1 运行时 head 命令 OOD 后倒；根治需换加固网络 `vfhxgrum@2250`（wandb，本地/HF 均无），或部署层把 head 命令 clamp 到训练范围（需改固件+刷板）"；②通用规则：**看到一个配置差异先查它是不是全局统一设计（对所有同类对象再 grep 一遍），再立因果；"老/新版本"标签必须用 lineage/checkpoint sha 一手核对，不能用日期猜**。

### 错误 42（2026-12-21 真机验证 run4）：enable 死锁用 toggle:false 永远解不开，正确路径是 toggle:true
- **触发**：run4 总控 RC=0 但两轮 INCONCLUSIVE，agent 从没走到跌倒注入。
- **错误**：agent `enable_drive()` 用 `robot.enable {"on":true,"toggle":false}`。板子重启后 held 态、`home_start::Guard::refusal()` 返回"尚未完成回 HOME"，toggle:false 只拿到 `accepted=false`、不触发 Homing，循环卡死。我上轮已定位死锁，但修 agent 时一度想当然"toggle:true 触发 request_init"就去改，没先看源码确认分支条件。
- **正确一手**：源码 `main.rs:6192-6204`：`if starting && state.feetech { let reason = home_start.refusal(); if let Some(reason) { if p.toggle { intents.request_init(); return accepted=true "正在回 HOME，到位后再次按 Start"; } else { return accepted=false } } }`——toggle:true 在门控拒时确实走 request_init（上轮探测无意中验证过），但**前提是 `bus_startup_refusal()` 为空**（`:6188`）——总线启动未完成时 toggle 也无效。
- **防错动作（已改 agent v3.4）**：①`enable_drive()`：主路径 toggle:false，被拒后改 toggle:true 触发 request_init、等 9s+wait_ready 收敛、再 toggle:false 重试；②selftest 加第 12 条覆盖该分支（12/12 PASS）；③写操作审计 PASS（9 调用 0 盲写）；④通用规则：**修门控死锁必须先读源码确认触发条件（含前置门），不能只凭"某个参数应该行"就改；改动后自检要覆盖新分支本身**。

### 错误 43（2026-12-21 坐姿后倒深挖）：断言"加固版拿不到"未穷尽渠道，ONNX 其实本地+公开 HF 镜像都有
- **触发**：用户「继续，多查资料，按最优的来」，重查加固版可获取性。
- **错误结论**（第 76/77 轮，§9.8/9.9）："加固版 vfhxgrum@2250 commit 77ffadf 本地/HF/wandb 403 均拿不到 ⇒ 根治无门、只能等换网络或 clamp 拍板"。
- **为什么错**：把"wandb checkpoint（.pt）拿不到"错误外推成"加固策略拿不到"。**加固策略的部署物是 ONNX，不是 wandb .pt**——官方把加固版导出成 `alpha_sitstand.onnx` 放进公开 HF 仓库 policy set，manifest 白纸黑字 `commit 77ffadf / branch sitstand_no_fall_back / run vfhxgrum / checkpoint 2250`，描述明写 "From v6 it no longer tips over backward when the head moves abruptly while seated"（`huggingface.co/pollen-robotics/microduck-policies/raw/main/manifest.json` 2026-12-21 实测）。只试了 HF 直连（502）+ wandb API（403），没试 HF 镜像，也没查本地已有克隆。
- **正确一手**：①本地 `.upstream/DuckBuddy/policies/alpha_sitstand.onnx` 等三份 sha `c6c40e35e726eabd...` 早在盘（但 uDuck registry 标它是 base commit 2b25a48，与加固版不是一回事，勿混）；②`hf-mirror.com/pollen-robotics/microduck-policies/resolve/main/alpha_sitstand.onnx` 实测下载成功（793695B，sha `a6f102d9fd655782...`），即官方加固版 ONNX；③官方 `sitstand_policy.md:8-10/28-104` 一手记载加固 lineage + head 训练范围 ±1.10 + 手柄默认 2.5rad 超出训练范围是官方 open item（建议 robotd clamp）；④官方 `tests/test_sitstand_fallback.py` + `scripts/sitstand_bench.py` 给出后倒复现判据（tip kick −ω_y 1.5–3.25 rad/s、head jerk、leaned-back g_x<0）。
- **防错动作**：①"某物拿不到"必须区分**形态**（wandb .pt vs 导出 ONNX vs 镜像 vs 本地克隆）并逐一穷尽，禁把单一形态失败外推成全部；②官方公开 HF policy set 是部署物首选来源，先查 manifest 的 commit/branch/run 三元组再下结论；③"本地已有"也要查 sha + lineage 对不对，勿把 base 版当加固版；④用户"别人项目不会这样"的对照，优先拿官方已发布 artifact 实测，别停在静态仿真推断。

### 错误 44（2026-12-21 head clamp 查证）：断言"App 侧本就安全"是过度结论，只对默认档成立
- **触发**：第 79 轮做 head clamp，写完"App 侧 headRad 默认 0.5 且只发 pitch/yaw，本就安全，越界源只有 padd 手柄"。
- **为什么错**："默认安全"≠"始终安全"。App UI 有 `头部幅度 2.5 rad` 第三档（`MainActivity.kt:2799 HEAD_RAD_ITEMS`、`headRadIndex=2`），`DriveActivity.kt:710` 把它传给 `HeadController.headRad`，`map()` 里 `headPitch=-ny*headRad` 会到 ±2.5（超训练 pitch ±1.10），且 App 走 `robot.head` RPC（`JsonRpcHeadSink`）**不经过 padd 的 R17 clamp**。单测 `CoreSelfTest.kt:1228-1229` 明确断言 2.5 档可用。
- **正确一手（查全后收敛）**：①`robotd/src/main.rs:5193` `robot.head` RPC 直接 `intents.set_head()` 无 clamp，`control.rs:586-594` `Sit::Sitting`/`Sit::Rising` 分支 `let mut c = *command` **head slot 保持 live**（注释 "Head and body slots stay live"），只有 one-shot skill/ground_pick 强制 head 清零 ⇒ App 2.5 档在坐下/起身时**确实注入 sitstand 网络**，漏洞真实可达；②但**不下结论要改 App**——2.5 档是用户主动选的显式功能（默认 0.5 安全），且加固版 `seated_tip`（−ω_y 1.5–4.0rad/s + head jerk）正是为"坐姿头部突然动作"训练的，官方加固网络就是这条路径的兜底；改 App 会破坏 `CoreSelfTest.kt:1228-1229` 断言与 UI 认知（"真机门禁依赖这些子串"）。
- **防错动作**：①"X 安全"必须写成"X 默认档安全"，并主动查是否还有用户可切换的高风险档位（UI 候选列表/设置项/config）；②区分"默认行为"与"全部可达行为"，后者要枚举用户可选路径；③查到越界路径先判"是否有别的一层兜底"（这里是加固版网络 + 默认档），不急着改代码破坏既有测试/认知；④把残留风险转成**真机验证 case**（用户用 App 2.5 档坐下是否后倒），而非纸面推翻。

### 错误 45（2026-12-21 robotd head clamp 编译）：编译失败仍拿旧产物冒充新候选
- **触发**：第 81 轮写 `build_robotd_headclamp.sh` 叠加 head clamp 重编固件，第一次编译 BUILD_RC=101（源码基线 `auto_recover-20261220.patch` 与 b-v60 树的 proto 不兼容：`autonomous` 字段缺失、`imu.angular_velocity` 字段不存在等 5 个 E0063/E0425/E0609），但脚本没在编译失败处中止，继续 `cp "$BIN" "$OUT"`——而 `$BIN` 是 target 目录里**上一次编译（方案C）遗留的旧产物** sha `85a1aa8f`，被当成"head clamp 候选固件"打印出来，差点误导成可刷产物。
- **为什么错**：`cargo zigbuild` 失败不会删除旧的 target 产物，`cp` 照拷不误；只看"产物存在"不看"本次编译是否成功"。这是"存在≠本次产出"的典型静默 bug（同型于"accepted≠物理动作"）。
- **正确一手**：编译日志 `BUILD_RC=101` + 5 个编译错误；误拷产物 sha `85a1aa8f` 逐字节等于旧 `limpfall-earlyfinish-robotd-aarch64-20261220`（方案C），与本轮 head clamp 无关。已删除该误导产物；源码树 trap 恢复干净（三标记计数=0）。
- **防错动作**：①编译脚本必须 `grep -q "BUILD_RC=0" 日志 || exit`，编译失败硬中止，绝不 cp 旧产物；②cp 前校验产物 mtime 在本次编译之后，或先清空 target 对应产物；③产物打印前用 `strings` 校验本轮新标记（head clamp 标记）确实在二进制里——原脚本 this 步还因 Windows Git Bash 无 `strings` 命令静默跳过（schemeA=0 暴露），须改用 `grep -a` 或 wsl strings；④任何"产物就绪"结论必须绑定"本次编译 RC=0 + 新标记命中"双证，不能只看文件存在。
- **对拍板的影响**：本地源码快照互相不兼容，**无法可靠重编当前固件加 head clamp**；当前板上 `6a1550dc`（方案A+auto-recover）是唯一 PASS 起身固件，侧躺无法验证。固件 clamp 收敛为**阻塞项**：需现场从板取当前固件源码/对齐编译环境后重编+验证起身未回退，才能刷。零刷板、起身链未动。

### 错误 46（2026-12-21 固件重编）：编译脚本三处"假失败/假标记"——日志路径、BUILD_RC 落盘、strings 缺失
- **触发**：第 82 轮重写 `build_robotd_headclamp.sh`，把 auto-recover 从整树替换改成在 b-v60 基线移植三处新增，编译实际成功（BUILD_RC=0）但脚本连报 BUILD_FAILED。
- **三处错误**：①WSL 内 `tee` 用了 Git Bash 的 `/e/...` 路径，WSL 内不存在 → 完整日志没落盘、grep 报 MISS；②`echo BUILD_RC=${PIPESTATUS[0]}` 写在 WSL 外层、`tee` 之后，只进 tail 日志不进完整日志 → `grep -q "BUILD_RC=0" "$BUILD_LOG"` 永远不成立，误判 BUILD_FAILED 两次；③Git Bash 无 `strings` 命令，二进制标记检查静默变成 0（曾误以为 head clamp 没进产物，实际只是注释被编译器优化掉、运行期 warn 字符串才该查）。
- **为什么错**：把"脚本自检通过"当成"产物可用"，但自检本身跑在跨 WSL/Windows 双环境，路径与输出流没对齐；同型于错误 45（存在≠本次产出）——这里则是"RC 没落到被检查的文件≠编译失败"。
- **正确一手**：编译日志 `Finished release ... in 21.66s` + WSL 内 `tee -a` 写入的 `BUILD_RC=0`；候选二进制 Python 扫字节得 schemeA×3、auto-recover×3、head-clamp warn×1；板上 `--fake` 实跑把 2.5/-2.5/3.0/1.0 clamp 到训练范围内且 `robot.mode.autonomous=true`。
- **防错动作（已固化）**：①WSL 内路径必须写 `/mnt/e/...`，宿主路径写 `/e/...`，二者分开变量；②`BUILD_RC` 必须在 WSL 内 `tee -a` 到完整日志，宿主只读同一文件判定；③产物标记用 Python 读字节并硬失败（`BIN_MARKERS_RC!=0` 即退出），不依赖 Git Bash 没有的 `strings`；④head clamp 这类纯注释标记会被优化掉，必须留一条**运行期 warn 字符串**（只在真正 clamp 时打）作为二进制可检标记；⑤通用规则：**跨 WSL/Windows 脚本的日志路径与 RC 落盘位置必须逐环实测一次，不能靠"我用 tee 了"推定**。
- **对拍板的影响**：修正后 `BUILD_RC=0`、候选 `eb5b0a14...` 已落盘并 staged 到板上（未重启），不影响起身链；错误 45 的"阻塞项"结论被本轮推翻（见 §9.13）。

### 错误 47（2026-12-21 真机验证）：差点盲跑总控把候选固件刷回旧版
- **触发**：第 83 轮用户「可以跑真机了」，第一反应是直接跑 `run_full_validation.sh 10 20 --with-neg`（上轮给的标准下一步）。
- **为什么错**：读第 [2] 步才发现它会 `bash flash_autorecover.sh` 刷回旧固件 `6a1550dc`——而 20:30 板已重启激活候选 `eb5b0a14`（head clamp + 方案A + auto-recover 全在）。盲跑=亲手把刚验证的候选固件回退掉。
- **正确一手**：先读三份脚本（`run_full_validation.sh` / `flash_headclamp.sh` / `md_auto_agent_v3.py`）确认各自副作用；本轮改为直接传 agent v3 手动跑（agent 自动 `robot.init` + selftest 12/12，跳过刷固件），保住候选。
- **防错动作（已固化）**：①`run_full_validation.sh` 新增 `--keep-firmware` 开关，跳过第 [2] 步刷固件并回读运行进程 sha；②FINAL.txt 固件描述随开关分支；③新脚本 `verify_headclamp_real.py` 加入 dry-run 自检清单；④通用规则：**跑总控/批处理前先逐段读它的写操作，确认不会回退本轮刚验证的产物**——"标准下一步"不是免检通行证。dry-run RC=0 无回归。

---

## 4. 对当前拍板结论的影响

**当前状态（第四次质疑后）**：单/双网络纸面拍板全部作废——命题过时（a481 12-17 已装）、且真机 N=10 只 30% 保持与仿真 4/4 存在 ~50pt gap、官方三层起身缺的是 limp_fall 开关（板上 false/官方 true）非 autod 触发。有效结论见 `microduck-起身线自我质疑-研究命题过时与记忆陈旧-2026-12-20.md` §4 与 `microduck-起身方案对照验证翻案-硬件差异与最优方案-2026-12-20.md`（后者 §4 "先重测"前提已被 12-19 N=10 推翻）。任何生产路径变更（limp_fall 开关、官方三层移植、刷机）均需独立拍板，全程离线只读，`ship_verdict=NOT_SHIPPABLE`。

**边界**：全程离线、只读源码、零上板/零刷机；`ship_verdict=NOT_SHIPPABLE` 不变。

### 错误 48（2026-12-21 数据驱动方向）：用户提「记下成功动作照着做」——先查可行性再动手，不迎合
- **触发**：第85轮用户「不能把成功站起的动作数据记下来然后照着这个方向优化下去吗」。方向本身对（数据驱动优于盲试），但具体实现假设「摆关节到成功姿态」需先验证。
- **两条一手约束卡死该实现**：①源码 `duck-ipc-proto/src/lib.rs:591-596` 注释钉死「Clients send intents, never joint commands: robotd stays authoritative」——`robot.pose` 只写站立 z/roll/pitch 偏移、`robot.head` 只写头 4 轴，无任何写 15 关节的 RPC，客户端无法「照着重放关节角」。②`analyze_landing_pose.py` 跑本地 11 个落地关节样本（1 成功/10 失败）：5 个失败样本距成功姿态 L2 仅 0.157-0.322 rad（比成功还"近"）却全 NO_RISE ⇒ **姿态决定论 FALSIFIED**（与第52轮 N=10 证伪一致）。
- **正确做法**：不迎合用户字面方案硬做，先查源码可行性 + 跑数据检验；两条一手都否掉后如实告知，改推真正可行的层（训练/策略选择：用成功姿态分布做重训初始态或微调 stand 策略，需离线 GPU，非实时关节重放）。
- **防错动作（已固化）**：`analyze_landing_pose.py`（近邻失败样本判据，一条命令复核姿态决定论）接入总控 dry-run；以后凡「照着 X 做」类提议，先查①有没有写权限的 RPC/接口②历史数据是否支持 X 与结果有因果，两条都过再动手。迎合用户字面方案=违反 evidence-before-verdict。

### 错误 49（2026-12-21 漏查上游）：只查客户端 RPC 就否定「记成功动作照着做」，漏查固件层
- **触发**：用户提议「记下成功起身动作照着做」，我查 `duck-ipc-proto` 注释「clients send intents never joint commands」+ 姿态决定论 11 样本证伪，就判定此路不通（错误48）。用户提醒「多查查本地项目/网上资料」后，在 `.upstream/duckbert/firmware/duckbert_walk/standup_params.h` 发现**该方案的真实成功实现**：`standFI_face_resume` 把起身固化为 36 参数关节 waypoint 轨迹，固件层直接写关节，注释 stood 12/12。
- **为什么错**：否定一个方案前只查了「客户端能不能做」，没查「固件层能不能做」——固件层是权威、能写关节，客户端不能≠方案不可行。违反铁律「先查全再下结论」。同型于错误44（只查 App 默认不看 UI 可达档位）。
- **正确一手**：duckbert `standup_params.h:1-16`（36 参数轨迹、12/12）+ `duckbert_walk.ino:1721-1752,2649-2671`（固件 STAND 模式 smoothstep 插值写关节）；更重要的连带发现：DuckBuddy r16 出厂 stand 槽已换 `hd1910_standup_clearance_13995`（实机定版），本板仍在用老 823g `f8612a5f`。
- **防错动作（已固化）**：①否定方案前必须查「客户端层+固件层+训练层」三层，只查一层不得下「不可行」结论；②用户说「多查资料」时立刻查本地 `.upstream/` 全部相关仓库（本轮就是一查就翻出模型错配）；③凡「官方出厂默认」与「本板在用」不一致，先列为高优先疑点，不得继续在老配置上盲试。
- **对拍板的影响**：错误48 的「姿态决定论 FALSIFIED」仍成立（11 样本有效），但「实时照着摆关节走不通」结论收窄为「客户端层走不通，固件层可行」；行动优先级改为先换官方 standup clearance 模型（最短路径），固化轨迹为备选。

### 错误 50（2026-12-21 坐后倒排查）：两个"看起来对"的假设被一手证伪，都没动手改
- **假设一 gain 错配（否）**：见本板 toml `gain=5` vs 官方 r16 `gain=200` 差 40 倍，且官方坐站训练 Kp16、要求 standing_gain_ratio=1.0 → 差点判"增益不足致坐不稳"。查板上加固版 `deployment-contract.json` 一手明写 `kp_fw: 5.0`——该网络本就在 kp5 训练，本板 gain=5 正确。另外 11-09 文档"gain 是 XL330 口径 reg50=clamp(gain×position_kp/200)"是**另一条旧固件线**，本板 b-v60 `set_gain` 直接 write_position_p_gain(id,kp)（bus.rs:580）——跨树混引会得出瘫软的错误结论。未改配置。
- **假设二 官方模型错配（否）**：上一轮（§9.18）把"全 NO_RISE"归因为用老 stand 模型。本轮换官方实机定版 `973dcb32` 后 N=10 仍 NO_RISE 7/STOOD 0、深侧躺恢复更差（tilt 88→114）。⇒ 模型错配非起身失败主因，"适配>权威"再次应验。
- **假设三 reload 立即生效（否）**：部署脚本 reloadPolicies 后立即读 loaded_models 仍是旧 sha，误以为没生效；稍后复查才变新值——reload 是异步的。防错：reload 后 sleep 2 再读，或二次确认。
- **防错动作**：①跨版本/跨固件线的增益语义不可混引，必须查**本板当前固件**的 set_gain 实现 + **本模型**的 deployment-contract kp_fw；②"官方实机定版"≠本板可用，平台/固件不同必须本板 N=10 验证；③异步 reload 后需二次读确认；④坐后倒是真实现象（tilt 2→70），不因加固版已部署就假设已解决——真机验证缺失就是缺失。

### 错误 51（2026-12-22 离线重判）：探针自己关掉 driving，把「没坐下」误判成「坐后倒已修」
- **触发**：昨晚坐后倒 A/B v1 中 kp16_6998 的 `tipped=false` 被我判成 WINNER；随后 v2 确认实验 4 候选 ×3 次全部 `sat=0/tipped=0`，差点得出「候选都修好了」。
- **为什么错（两条一手）**：①v2 探针 `probe_sit_pose.py` 在 `enable_drive` 后调 `agent.wait_ready()`，其 guard-waiver（`md_auto_agent_v3.py:103-110`）会发 `stand_test`；固件 `robotd/src/main.rs`（sha `8bf5662d`）`:2730-2743` 规定 stand_test 一结束就 `set_enabled(false)`，`:5871-5875` 随即拒 `robot.do`：`the policy is not driving`。日志实测 `ENABLE (True)` 但 12/12 `ack=false`、`policies=['held']`，机器人根本没动。②坐姿权威字段是 `robot.policies.sitting`（`duck-ipc-proto/src/lib.rs` sha `44bbc8e2` `:2474-2482`），`busStatus`/`monitor` 都没有 `sitting`；旧探针 `any_sitting` 恒 false，既不能证坐下也不能证没坐下。
- **正确一手**：`ack=false` 的 trial 必须作废（`CONTAMINATED`）；「没观测到后倒」+「没观测到坐下」只能判 `UNVERIFIABLE`，不是 PASS。`rejudge_last_night_sit.py` 8/8 重判：m6_8997=TIPPED_VALID、kp16=NO_TIP_UNVERIFIABLE、v2 三轮全 ALL_CONTAMINATED。
- **防错动作（已固化）**：`probe_sit_pose_v3.py` 6/6——只用只读轮询等就绪、**绝不代发 stand_test**，每次采样读 `robot.policies.sitting`，`ack=false` 记 `CONTAMINATED`，单列 `UNVERIFIABLE`。泛化铁律：验证「动作是否发生」必须同时查①写操作回执②权威状态字段；探针不得代发会改变 driving 的技能（stand_test/init/enable），否则观测对象被自己破坏。

### 错误 52（2026-12-22 方向盘点）：把张量契约同构当成物理可迁移
- **触发**：给用户列"研究版图"时把"hl2915 九模型离线筛选"列为"低成本可直接做、筛完上板"，理由是逐文件 `onnx.load` 实测全部 obs[1,61]/act[1,14]、9 节点。
- **为什么错**：只查了张量维度，没查平台身份。hl2915 是**另一台机器人**——3S / HL-2915 舵机 / Kp16 / 头部占整机 37% 质量（`hl2915_constants.py:4-20,41`）；本板 hd1910 是 2S / STS3215 / Kp5。r16 是**双机型各自定版**策略集（`training/policies/README.md`），不是同一平台的候选池。源码原话 "drops into robotd unchanged" 只承诺**能加载**，不承诺行为相同；两平台部署 toml 的 `action_scale`/`standing_gain_ratio`/`head_deadband`/`heading_hold_gain` 全不同。
- **正确一手**：`hl2915_constants.py:4-6,11-20,41`、`training/policies/README.md` r16 双机型定版表、`deploy/opi-image/r16/walk-hd1910.toml` vs `walk-hl2915.toml`。
- **防错动作**：跨模型筛选前先回答"这是同一台机器人吗"——查①平台型号/舵机/电压 ②本板部署 toml ③训练 Kp。三样都相同才进候选池；否则只能作跨机型参考，`SCREEN_ONLY_NOT_PASS`。本次同平台未试模型浮现：`hd_stand_noise10_9997`（起身）、`hd_roulade_11497`（r16 出厂翻身）。工具 `compare_hl2915_cross.py` selftest 8/8。

### 错误 53（2026-12-22 加固版配方取证）：把「本地无 env.yaml」误当「不知道带没带加固」，差点据此推重训
- **触发**：Kpower 报告（同日）写「加固版 a6f102d9 训练配置本地只有 bundle 目录树、无 env.yaml ⇒ 不猜它带没带加固」，并把「若确认缺加固则按配方重训」列为下一步 2。
- **为什么错**：把「本地没有某个具体文件」和「拿不到一手」画了等号。实际加固版的完整训练配置不在 env.yaml 里，而在 HF bundle 的 `wandb_config.yaml`（2490 行）+ commit 内的代码。上一轮只看了 bundle 目录树元数据就止步，没枚举 repo 的 tree/`resolve` 具体文件。
- **正确一手（本轮拉取，sha16 本机实算）**：`pollen-robotics/microduck-training` bundle `bundles/microduck_sitstand/vfhxgrum_2250/`：`README.md`(4f6fe28e)、`bundle.json`(8a8fab1d)、`uncommitted.diff`(c29729f0，clean tree)、`wandb_config.yaml`(92c7441d)。`uncommitted.diff` 空 ⇒ 加固全在 commit `77ffadf`；wandb_config `:1841-1847` neck_strain_leaned w=-0.5、`:305-320` seated_tip ramp、`:291-303` seated_head_jerk、`:180-225` head_pose 最终 ±1.1/±1.1/±1.4/±0.31。**加固版确带全套加固**，与 Kpower 官方逐项一致。
- **翻案结论**：同 sha a6f102d9 真机仍后倒（第88轮 tilt 2.31→70.91°）⇒「缺加固致后倒」假设证伪；关闭「补加固重训」路线。配置事实 ≠ 实机效果，再证 `UNVERIFIED≠PASS`。
- **防错动作（已固化）**：①「本地无某文件」不得推「无一手」——先枚举 repo tree（`hf-mirror.com/api/models/<repo>/tree/main?recursive=true`）看有没有等价文件（wandb_config / uncommitted.diff / bundle.json）；②`uncommitted.diff` 为空=TRUE 说明改动已进 commit，不是「没有改动」；③翻案须同时陈列配置事实与实机事实，两者冲突时标真因未闭合、不升级因果。工具 `verify_hardened_recipe.py` 8/8（12/12 一手命中），报告 `docs/active/microduck-加固版配方一手取证与翻案-2026-12-22.md`。

### 错误 54（2026-12-22 ID30 探针）：把「绝对角度」当「命令−实际误差」，上线跑会给出错误判据
- **触发**：用户反馈"昨晚自起身调试还算比较成功"→查探针准备真机复验时发现 `probe_neck30_load.py` 的 docstring 说测 "target error"，但 `snap_bus()` 从不采 `target_rad`，`judge()` 里 `errs = abs(f["neck"]["30"]["pos_rad"])`——那是颈部绝对角度（坐姿本就非零），不是误差。
- **为什么错**：望文生义——注释说 error 就以为代码算的是 error，没回查"谁消费这个字段、怎么算的"。这正是铁律①"禁望文生义查谁消费"的又一次命中：绝对角度 0.8rad 可能是正常坐姿，却会被 `e > _ERR_RAD(0.15)` 判成 UNDERLOAD，把 ID30 后倒真因引向错误方向。
- **正确一手**：`snap_bus()` 采 `position_rad` + 多候选 key 的 `target_rad`；`judge()` 改 `err = |pos_rad − target_rad|`；缺 target 判 `ERR_UNAVAILABLE` 不硬算。selftest 8/8，新增两条负对照（大绝对角度但零误差不判 UNDERLOAD；无 target 降级）。
- **防错动作**：①注释声明的语义必须回查代码实际计算（docstring≠实现）；②误差类字段必须明确"两个量相减"，单量绝对值不能叫 error；③关键探针上线前跑负对照，尤其"看起来正常但没测成"的场景。工具 `probe_neck30_load.py` 8/8 入 gate_all（10/10）。
- **附带重判**：用户"比较成功"用 `extract_upright_from_contaminated.py`（4/4）落到昨晚日志——9/9 直立、4 trial 有 stand_test 证据，但 ack 全污染 + 无坐姿权威字段 ⇒ `UPRIGHT_STANDTEST_RAN`，不升级 PASS；5 trial 纯 held 没动=没测成。用户直觉有落点但不能当结论。报告 `docs/active/microduck-卡点疑点取长补短与昨晚姿态重判-2026-12-22.md`。

### 错误 55（2026-12-22 起身配方取证工具）：三个"看起来对"的取证写法差点给出假 FAIL
- **触发**：写 `verify_getup_recipe.py` 固化 Ardupilot 起身训练迭代史，初版 selftest 9 项里 3 项 FAIL。
- **为什么错**：①`−2 rad`/`−3` 的负号是 Unicode U+2212（`−`），我 keyword 写了 ASCII `-`，字面匹配假 miss——跨语言文档复制关键词必须核真实码点；②`dof_pos_limits` 从 mjlab 基础配置继承，sitstand 文件无字面量，grep 文件判"本机有没有这个 term"必然假 FAIL——这是"代码层≠distribution层"铁律的翻版（配置文件≠生效配置）；③工具跑系统 Python，构造 cfg 需 venv 的 torch/mjlab，直接 import 被 `except` 吞掉后假 FAIL——"异常被吞"看起来像"特性不存在"。
- **正确一手**：①keyword 用 `\u2212` 显式 Unicode 减号；②继承 term 用子进程调 venv Python 实际 `make_microduck_sitstand_env_cfg()` 构造后查 `cfg.rewards.get("dof_pos_limits")`，不 grep 源文件；③venv 解释器路径显式传 subprocess，超时/异常要能看到（不静默吞）。修后 9/9 PASS，10/10 一手链命中，gate_all 12/12 PASS。
- **防错动作**：①跨语言/跨编码文档取关键词先 `cat -A` 核码点，别信眼睛看到的减号；②判"某配置项是否存在"要问"谁注入它"——继承/CLI 覆盖/运行时 monkey-patch 都会让源文件 grep 失效，须构造生效对象；③`except Exception: pass` 是假阴性温床，探测类代码宁可让异常显式暴露或回传 `UNVERIFIED`，不可静默降级成"不存在"。报告 `docs/active/microduck-起身训练配方迭代史取长补短-2026-12-22.md`。
- **2026-12-22 重复命中（错误55同型）**：写 `verify_xgoduck_getup_recipe.py` 又把 `'final_weight':-1.5`（dict 键带引号）写成 `final_weight=-1.5`，14/15 假 FAIL。教训泛化：取证关键词必须**从原文 copy 精确片段**（含引号/冒号/空格），不要凭记忆写"等号形式"；与 Unicode 减号同属一类——**字面匹配的子串必须逐字符抄自一手，不手写**。修后 9/9、gate_all 13/13 PASS。

### 错误 56（2026-12-22 XgoDuck 候选落地）：验证工具预设「候选态属性」存在，默认路径上自己先炸
- **触发**：写 `verify_standup_tiltgate.py` 检查「默认路径零污染」时，首轮 selftest 抛 `AttributeError: 'NoneType' object has no attribute '__name__'`。
- **为什么错**：我自己写的 `getattr(func,"ungated_func",None).__name__` 假设 func 总有 `ungated_func` 属性——但那属性是候选 wrapper 才有的，默认路径的原始 `pose_l1_penalty` 根本没有。验证工具拿候选态的假设去检查默认态，结果是自己崩溃，不是被测对象有问题。这跟错误55「构造生效对象而非 grep 源文件」同族：**工具必须先能在两种状态下都跑通，才有资格判差异**。
- **正确一手**：改为 `getattr(getattr(func,"ungated_func",func),"__name__",None)`，回退到原始 func 自身。修后 selftest 12/12、JSON 12/12 PASS；默认 cfg `hip_home=[]`、门控 0 项、pose func 为原始名；候选 cfg 2 髋项 + 8 门控。
- **防错动作**：①凡写「A/B 两态对照」验证，A 态（默认/未启用）必须先单独跑通，再跑 B 态；②`getattr(x, attr, None).method()` 是反模式，回退值必须是同类型对象或显式判空；③工具自身 FAIL 时先分辨「被测对象 FAIL」还是「工具 FAIL」，不得把工具 bug 记成被测配置问题（本次差点误判候选落地失败）。

### 错误 57（2026-12-22 用户当面纠正）：把「配置差异」当「待补缺口」，用发现冒充进展
- **触发**：用户："每次都有真实缺口，不能一次性弄好吗"。回顾 20+ 份报告：每轮拿 XgoDuck/Ardupilot/Kpower/Ley-WL/dsh-lynx 的机制逐条对照本机配置，本机没有就记一条「真实缺口」，再开下一轮去补。
- **为什么错**：那是**配置差异清单，不是根因清单**。每一条从未跑过判据——加上去以后本板起身/坐后倒有没有变？板离线、无真机 A/B，答案永远是「不知道」。挖一个仓库多三条，越挖越乱，把不确定性摊薄当成进展交付。违反铁律「判决以部署侧数字为准」「UNVERIFIED≠PASS」。
- **正确做法（已收敛 `docs/active/microduck-终局收敛-缺口去重与一次性验证清单-2026-12-22.md`）**：缺口去重成四类——A 已实证（关闭）/B 已落地待 sim 判决（两条训跑完即封盘）/C 已证伪已覆盖（永久关闭，禁止再列）/D 真需真机（唯一剩余阻断项）。训练侧机制候选在 C/D 闭合前一律不判断是否缺口。
- **防错动作（已固化）**：①禁把「机制未被本机采用」写成「存在待补缺口」——必须附一条「加上后能改变哪个实测数字」的判据，否则只记差异不记缺口；②每轮结束先扫 C 类清单，命中即删；③板上线后一次性跑完 5 步验证清单、一次出 ship/not-ship 结论，禁止跑完第1条就回报「发现新疑点」再开一轮；④终局判据提前写死，不事后挪门柱。

### 错误 58（2026-12-22 跳跃策略验证）：把「仓库产物齐全 + README 漂亮数字」当成「可直接部署」
- **触发**：功能盘点把跳跃策略列为唯一"可加功能"，理由含"best_jump_policy.pt + policy.onnx 现成、README 带内率 50.8%"。用户"跑"后先做 parity 才发现问题。
- **为什么错**：没有一条判据验证过 ONNX 与 checkpoint 是同一个策略。实测 `check_onnx_parity.py` max_abs **8.45**（容差 1e-4），负对照 19.51 证明工具正常；逐张量比对 ONNX initializer vs checkpoint：mean diff 0.145、四层 weight diff 0.074–0.141、末层 bias diff 0.018——**ONNX 烘焙的是另一套权重**。同仪器彩排（策略项目自带 rollout/verdict）64 episode：中位跳跃高度 0cm、带内率 0%、腾空 0.030s，与 README 的 50.8% 完全不符。README 数字是 checkpoint 的，不是 ONNX 的。
- **正确一手**：parity JSON `jump_parity_20261222.json`、彩排 JSON `jump_rehearse_onnx_20261222.json`、报告 `docs/active/microduck-跳跃策略离线验证-ONNX与checkpoint不同步-2026-12-22.md`。
- **防错动作**：①任何"可加功能"的 ONNX 先过 parity（且负对照必须红）再谈部署，README 数字一律当"待验证声明"；②parity 失败时先分辨"导出 bug"vs"文件不同步"——比对 initializer 与 checkpoint 逐张量，不要直接判导出管线坏；③跨版本彩排工具链不匹配时（本轮 bam 三个版本 API 全不齐），改用策略项目自带同仪器评估脚本，不逐版本试错；④降级结论要写进功能盘点（跳跃从"可加"下调"不可加"）。

### 错误 59（2026-12-22 sitstand 离线判决）：仿真仪器不先看区分力，把"全过"当成果
- **触发**：sitstand 候选 model_1250 跑 `sim_sit_tip_probe` 坐后倒 4 档×4 seed 全部 fell=0/4、recovered=4/4，差点当"坐后倒已解决"上报。
- **为什么错**：同探针基线对照（`sim_sit_tip_compare_20261221.json`）显示 **board_model10000（已知失败版）也是 0/3 全过**——这个仿真仪器对所有策略都测不出坐后倒，**没有区分力**。"全过"是仪器无能，不是候选变好。真正有区分力的是 rise：official/base stood_up=True，失败版 board=False tilt81.69°，本次候选=False tilt9.80°（中途 ckpt 还没学会坐稳起立）。
- **正确一手**：`sit_tip_model1250.json` / `sit_rise_model1250.json` / `sim_sit_tip_compare_20261221.json`，报告 `docs/active/microduck-sitstand候选离线判决-坐后倒探针无区分力-起立未达标-2026-12-22.md`。
- **防错动作**：①任何仿真指标先跑**已知失败版负对照**——失败版也全过=仪器无区分力，该指标不得作判决依据（与 memory "仿真现象非实机"一致）；②判据语义必须先对齐任务——sitstand 是命令驱动坐↔站，不能套 eval_standup 的"从倒地起身 z-up>0.9"判据；③多个信号有张力时（坐后倒全过但起立 False）必须并列如实报，不能只挑好看的；④中途 ckpt 的 False 不作最终结论，等训完重判。

### 错误 60（2026-12-22 坐下再研究）：借来机制不看"本机是否已有等价物"和"症状是否同类"
- **触发**：坐式坞 `tilt_l1` 讲"Gaussian upright 在后倒区无梯度，要加线性 tilt"——看似正是本板坐后倒的解，差点列成新缺口去重训。
- **为什么错**：本机 `body_upright_linear`（mdp.py:825）早已实现（1−2(qx²+qy²)，非零点处梯度），且 sitstand 配置第 398 行已启用 w=2.5，注释原文标"sit run-2 fix / lie on your back trails upright rest by 4.5/step"——坐式坞解决的问题本机已解决过。另一条 qpos 限位罚（joint_pos_limit_proximity）作用对象是 hip 顶限位发热（18W），本板症状是 tilt 2→71° 后倒、用户假设 ID30 颈部，不是同一机制，且无真机数据证明本板后倒时有关节顶限位。
- **正确一手**：`.upstream/playground/hardware/microdock-v2/training/butt_walk.patch:191/652`、`.upstream/playground/src/mjlab_microduck/tasks/mdp.py:2093`、本机 `mdp.py:5152/825`、`microduck_sitstand_env_cfg.py:398`。报告 `docs/active/microduck-坐下再研究-本地项目坐姿机制去重与证伪-2026-12-22.md`。
- **防错动作**：①借鉴别的项目机制前，先在本机 `grep def <函数名>` 查有无等价物 + 查目标 cfg 是否已启用（这次 upright_linear 已启用）；②「症状同类」判定必须一手——坐式坞=hip 限位发热、本板=tilt 后倒，不是同一症状就不能用同一机制解释失败；③机制无真机判据时只记差异、不立因果、不开新训练（板离线尤其）；④这次的正确方向是**证伪/去重**而非新增缺口，避免重蹈错误57"用发现冒充进展"。

### 错误 61（2026-12-22 坐后倒判据翻案）：把"判决字段失效"当成"仪器无区分力"，没查探针采集了哪些字段
- **触发**：上一轮判 sitstand 候选时见 `fell=0/4`、`leaned_s=0` 对所有策略都全过，直接下结论"坐后倒仿真探针无区分力、测不出坐后倒"，并写进报告 §4 和错误59。
- **为什么错**：不是仪器无能，是两个判决字段设错量级——`fell=max_tilt>60°` 实测 mag=0（无扰动）就 48~53.5° 且加扰动不变（测的是坐下瞬态，60° 门从不触发）；`leaned_s=tilt>20°&gx<0` 而坐下稳定后 tilt 仅 0.4~3°（20° 门够不到）。探针**已采集但未用于判决**的 `gx_post_mean` 才是真判据：加固版 +0.031 / 失败版 −0.0229 / base −0.0394，跨档位跨 seed 线性分开零重叠。错误59 的"失败版也全过=无区分力"结论只对那两个坏字段成立，被我错误泛化到整个仪器。
- **正确一手**：`sim_sit_tip_probe.py:145-217`（run_one 两判据定义 + 第214行 gx_post_mean）、`sim_sit_tip_compare_20261221.json`（三策略 gx 分离）、`sit_tip_model1250.json`（候选 −0.0487）、补跑 `sit_tip_model1999.json`（最终 +0.0065）。报告 `docs/active/microduck-坐后倒判据翻案-gx_post_mean区分力-2026-12-22.md`，工具 `judge_sitback_gx.py`（9/9，已入门禁）。
- **防错动作**：①"指标无区分力/仪器失灵"的结论下之前，必须**枚举探针采集的全部字段**，逐个跑已知失败版负对照——可能只是判决字段选错，真信号在别的字段里；②负对照"失败版也全过"要指明是哪个指标全过，禁止从一个坏指标泛化到"整个仪器无能"；③门柱量级要先看正常态实测分布（本例 tilt 稳定态 0.4~3° 却设 20° 门，注定恒 0）；④翻案后旧报告/错误条目要标注作废，不能让错误结论继续被引用。**元教训：错误59 主张"先看区分力"方向对，但执行时只看了自己想看的字段——区分力要在所有采集字段上找，不是在判决字段上找。**

### 错误 75（2026-12-22 板上可做项盘点）：查板载服务望文生义猜 systemd unit 名
- **触发**：查摄像头/ToF daemon 时直接 `systemctl is-active media`，返回 `inactive`，据此以为"media 服务挂了、摄像头感知环不可用"，还准备去修。
- **为什么错**：板上根本没有 `media` 这个 unit——真名是 `mediad.service`（active running，PID 976，`/opt/robot/feetech-ft5-r5/mediad`），socket 在 `/run/mediad/media.sock`；同族 `tofd.service`→`/run/tofd/tof.sock`、`padd.service`→`/run/padd/pad.sock`。`systemctl is-active <猜的名字>` 对不存在的 unit 也返回 inactive，与"存在但没运行"不可区分，等于假阴性。
- **正确一手**：`systemctl list-units --type=service --all`（列出真实 unit 全名与状态）、`find /run /tmp -maxdepth 2 -name '*.sock'`、`pgrep -af 'media|tof|video'`。四项硬件 daemon（mediad/tofd/padd/robotd）全 active，`/dev/video0..9` 全在。
- **防错动作**：①判板载服务状态禁猜 unit 名，先 `list-units --all` 拿全名再 `is-active`；②`is-active` 返回 inactive 时必须再确认 unit 是否 loaded/存在，否则不能下"服务挂了"结论；③socket 路径以 `find /run -name '*.sock'` 为准，不套 `/run/{robotd,configd,media}.sock` 的记忆简写（实际是 `/run/mediad/media.sock`、`/run/tofd/tof.sock`）；④同族坑：autod idle 也不是故障——`robot.mode` 响应无 `autonomous` 字段是 `ModeResult.autonomous=false` 被 `skip_serializing_if="not"` 省略（handler main.rs:6120 确已填），必须回查序列化属性再判"协议缺字段"。

### 错误 76（2026-12-22 感知环常驻化）：把"单次采样超时"当成"摄像头故障"，以及 /run 目录权限假设
- **触发**：常驻环 `--once` 验收连续两轮 `camera: no frame arrived within the capture timeout`，差点判"摄像头在 v60 刷板后坏了"，并准备去改采集代码。
- **为什么错**：两层。①`/run` 属 root，非 root 守护进程不能 `mkdir /run/md-perception-ring`，改用 `/tmp/md-perception-ring`（可 `MD_RING_STATE_DIR` 覆盖）即可，无需引入 root 依赖；②mediad 的 `media.frame` 是按需供流（`capture.rs:134` 2s `wait_timeout_while` + `input-selector` 在 videotestsrc seed 与 v4l2src camera 之间切换），单次请求易撞冷启动超时，不是硬件坏。
- **正确一手**：`v4l2-ctl -d /dev/video0 --set-fmt-video=width=1280,height=720,pixelformat=UYVY --stream-mmap --stream-count=1 --stream-to=/tmp/frame_v4l2.raw` 直接抓到 1843200B（1280×720×2），硬件/驱动完全正常；常驻服务持续 demand 后 round 5/6/7 `ok=True cam=1/1 imu=2/2 tof=5/5 mic=ON errors=[]`，stop/start 后 round 1 再次冷启动超时随后自恢。
- **防错动作**：①判"硬件坏了"之前先用最底层工具（`v4l2-ctl` / `i2cdetect` / 原始 socket）排除硬件层，再查中间守护进程（mediad）的按需/冷启动机制；②按需供流型服务（`media.frame`、duck-detector）单次采样失败不能下结论，要用常驻或重试序列观察恢复；③守护进程运行时状态目录默认 `/tmp` 而非 `/run`，除非明确以 root 运行或用 systemd `RuntimeDirectory=`；④常驻循环对单路失败要记错并继续，不能因单轮失败退出，也不能伪绿。

### 错误 77（2026-12-22 head_imu 上板）：`mdsudo.sh` 只给串联命令的第一条提权
- **触发**：用 `./mdsudo.sh "printf ... >> /etc/robot/feetech-ft5/robotd.toml"` 追加配置，两次都报 `Permission denied`，尽管 `mdsudo.sh "cp -a ..."` 备份成功。
- **为什么错**：`mdsudo.sh` 末尾是 `sudo -S -p '' $*`，`$*` 原样展开后 `;` 或 `|` 之后的命令在**非 root** 的远程 shell 中执行；`printf ... >> file` 的重定向同样由非 root shell 打开文件。之前刷板时的 `install` 权限拒绝也是同一根因。
- **正确一手**：把整段命令包进 sudo 内的子 shell：`./mdsudo.sh "sh -c 'printf ... >> /etc/robot/feetech-ft5/robotd.toml'"`，用 `diff -u 备份 现文件` 核对写入结果。
- **防错动作**：经 `mdsudo.sh` 写文件/重定向/多命令串联，一律用单个 `sh -c '...'` 包住，或拆成多条独立 `mdsudo.sh` 调用；绝不把 `;`/`|`/`>>` 裸写在参数里。

### 错误 78（2026-12-22 head_imu 上板）：systemd `DeviceAllow=` 白名单挡住 root 进程的 i2c ioctl
- **触发**：`head_imu.stream` 握手返回 `accepted:true` 但 `unavailable:"no LSM6DSV16X answered: /dev/i2c-0 0x6b: Operation not permitted (os error 1)"`；误以为 robotd 运行账号不在 `i2c` 组。
- **为什么错**：robotd 本来就以 `User=root` 运行（无需加组），`radxa` 也已在 `i2c` 组；真因是 `robotd.service` 配了 `DeviceAllow=/dev/ttyS2 rw` 与 `DeviceAllow=char-alsa rw`，systemd 的设备白名单一旦非空即默认拒绝其他设备，root 进程也不豁免。
- **正确一手**：root 手动 `os.open("/dev/i2c-3")+fcntl.ioctl(I2C_SLAVE,0x6a)` 读到 `WHO_AM_I=70`，排除硬件和 Unix 权限；`systemctl cat robotd` 看到 `DeviceAllow=` 白名单；加可回滚 drop-in `/etc/systemd/system/robotd.service.d/head-imu.conf` 写 `DeviceAllow=/dev/i2c-3 rw`，`daemon-reload && restart` 后 reader 日志 `head IMU found: LSM6DSV16X ... at="/dev/i2c-3 0x6a"`。
- **防错动作**：root 进程报 EPERM 先查 systemd 沙箱（`systemctl cat` 的 `DeviceAllow`/`ProtectSystem`/`PrivateDevices`），不要凭"文件权限"猜；修法用 drop-in 而非改原 unit，保留回滚点。
