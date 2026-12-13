# MicroDuck 具身智能 · 训练→部署最佳实践（2026-12-13）

*回应「多查查具身智能相关资料和具身智能训练相关资料，来完善这个鸭子」+「有问题查资料，走出一个最佳实践」。*
*方法：domain_search 多源调研（2 路，均 2026-12-13）+ 一手源码/真机只读核证 + 既有判据资产盘点。所有结论带一手来源 URL 与查证日期；查不到或推演的明确标注，不冒充一手定值。*

---

## 0. 一句话结论

**这台 RK3566 鸭子的具身智能，正确姿势是「GPU 训练 → ONNX → 板端纯推理」的一条已被产品验证的流水线；板上不做训练、不做 VLA、不做在线学习。** 真正能"完善这个鸭子"的杠杆不在"再开几个功能开关"（感知硬件已全部用上），而在两件事：**① 把训练→部署的版本/契约对齐做成硬门禁**（一手记载的真实事故：runtime 版本不匹配→鸭子站不起来）；**② 用"状态机守门 + 情感衰减 + 反应变体 + 无交互走神"的成熟行为层范式填上官方承认缺失的 autonomous 大脑**。本轮把 ① 做成了可执行判据工具并接入门禁，② 连同全部一手依据固化在本文作为后续实施 SSOT。

> 📌 **边界（规范 §7.4 / 铁律）**：本轮零刷机、零物理动作、零 intent。`client v37 vs firmware v40` 是 WARN 不是故障（一手 health 显示 healthy/50Hz）。真实重训需 GPU + 同仪器 ≥3 seed；站立/跟随/零位重校仍需现场拍板。`ship_verdict=NOT_SHIPPABLE` 不变。

---

## 1. 调研依据（一手来源 + 查证日期 2026-12-13）

| # | 主题 | 来源（一手/厂商/论文/仓库） | 关键结论 |
| - | ---- | ------------------------ | -------- |
| S1 | 训练→部署全链 | 掘金《从英伟达 GPU 到 RK3566 实机：Microduck 25cm 强化学习机器人部署手记》https://juejin.cn/post/7679068398576386084 | mjlab+MuJoCo Warp+PPO@4096envs，1–2h 收敛；域随机化含电压跌落/摩擦/延迟；导出 ONNX；RK3566 ONNX Runtime 20ms/tick；**runtime 1.20.1 < 策略要求 1.23.x → 控制线程不进循环、鸭子站不起来**，靠三版本绑定+健康检查+自动回滚解决 |
| S2 | 实机踩坑 | CSDN 地瓜机器人《强化学习模型部署到RK3566足式机器人》https://d-robotics.csdn.net/6af5542ae5f4ca4eff904d9c.html | 仿真 PID 实机全不对需重整定；策略输出一阶低通；三层安全（硬件急停+关节限位±60°+电流保护） |
| S3 | 量化校准 | CSDN《RK3566低成本边缘部署强化学习四足》https://blog.csdn.net/weixin_34221073/article/details/93240029 | 校准集必须用策略实际轨迹的观测分布，随机采样使 min-max 失准；`w8a8`+逐层量化；输出均值误差 ~0.02 rad 可接受 |
| S4 | 蒸馏+RL微调 | Rudin et al., *Parkour in the Wild*, IJRR / arXiv:2505.11164 https://www.alphaxiv.org/vi/abs/2505.11164 | 多专家 DAgger 蒸馏→RL 微调：成功率 40-60%→80-95%；CNN-LSTM-MLP 板载 50Hz；蒸馏起点比从零学快 |
| S5 | 高效 VLA / 算力门槛 | 《小模型 VLA 研究方向深度分析》https://github.com/sou350121/VLA-Handbook/blob/main/theory/vla-core/small_vla_models.md ；官方 npu-bringup.md | SmolVLA(210M)≈5 TOPS(FP16)；RK3588≈6 TOPS、RK3566≈0.8-1 TOPS；**大多数 VLA 本地跑不动**；分层（规划与执行解耦）是边缘唯一解 |
| S6 | 行为层 gap（一手仓库文档） | Pollen 官方 `autonomous_behavior.md`（本机源码树 `.upstream/.../firmware/docs/ideas/`）| 16 状态机 `autonomous.rs` 在 daemon 完全不存在=parity audit 最大 gap；感知输入（声/深度/voice-tag/ToF/beacon/duck detector）已就绪但无"大脑"消费 |
| S7 | 桌宠行为范式 | 《具身智能陪伴机器人路线图》（地瓜机器人）https://d-robotics.csdn.net/6af54415e5f4ca4eff90220e.html ；Reachy Mini Mood Engine https://huggingface.co/spaces/jrubiosainz/mood_engine | 3-5 种反应变体防腻；无交互走神 5-15min；情绪模型 PAD/VA + 衰减回 neutral + 微表情 3-8s；舵机抖动/独立供电工程细节 |
| S8 | 状态机守门范式 | OpenAnimal 桌宠系统设计 https://github.com/LiuYan-89937/OpenAnimal/raw/refs/heads/main/docs/desktop-pet-system-design.md | "用户定义能做什么、运行时决定现在允许做什么、模型只在合法候选里选下一步"；Arbiter 校验失败回退安全转移 |

**查证边界**：S1/S2/S3 是厂商/社区技术展示文与部署手记，训练时长、失帧率、误差数字未经独立复现，取"量级参考"不当设计指标；S7 各厂宣称识别率为自测口径，横向不可比。RKNN 算子支持每版本变化，需按 CHANGELOG 季度复核。

---

## 2. 真机一手事实（2026-12-13 只读，`robotctl health` + `find /opt/robot`）

| 项 | 实读值 | 判读 |
| -- | ------ | ---- |
| 控制环 | 50.0/50.0 Hz · 131299 ticks · 4 missed · last 12ms | 稳，满足 50Hz/20ms 硬实时 |
| 总线 / IMU / 电池 | bus ok / imu ready / 7.75V (72%) | 换电池后正常 |
| ONNX Runtime | `libonnxruntime.so.1.28.0`（≥策略要求 1.23.x）| ✅ 满足，规避 S1 事故模式 |
| policy manifest | `schema_version=2`, `model_api=1`, `obs_len=61`, `action_len=14`, `control_hz=50` | ✅ 与既有判据口径一致 |
| 版本一致性 | robotctl v37 vs robotd API v40（warning "not built together"）| ⚠️ WARN：一手 health 仍 healthy、50Hz，**不判死** |
| 固件 | robotd 0.15.1 "not a release"；configd/btd/tofd `1fa8438` | 与记忆基线同源 |
| 模型资产 | velstand/alpha_*/ball_*/roller.onnx + pet_detect.onnx + duck_detect.rknn + KWS int8.onnx | 感知/策略资产齐备 |

> 证据：`sim2real-deploy-readiness-20261213.json`、`board-health-recheck-20261213.json`。

---

## 3. 最佳实践（可复用规范）

### 3.1 训练端（在 GPU/训练机上，不在板上）

1. **训练栈**：mjlab + MuJoCo Warp + PPO，4096 并行环境；先训全状态"特权策略"再蒸馏成视觉策略（S1/调研）。
2. **域随机化是核心成本项**：摩擦、关节回差、执行器延迟、电压跌落、负载、传感器噪声逐项随机；用真实电机物理模型（反电动势/库仑/Stribeck 摩擦）替代理想 PD。
3. **奖励/判决门槛沿用本项目既有口径**（`md_training_leverage_judge.py`，非本轮新定）：
   - nRMSE ≤ 0.40（eval_tracking.py）
   - gain Δ ≥ 0.15 且 > 噪声底 0.05（mjlab TF32 跨次抖动）
   - ≥ 3 seed 才能进 recipe
   - gain 不得超过执行器天花板（gait 1.89Hz 处 0.4386，来自官方 BAM M6 stslaw）
4. **导出**：PyTorch→ONNX，**静态 shape**（`dynamic_axes=None`、`do_constant_folding=True`），避免部署端算子回退。
5. **升级路线**（按需，非当前瓶颈）：多专家蒸馏→RL 微调（S4）；或冻结 BC + 残差 off-policy RL（ResFiT）；真机数据用 IQL 做离线微调适配个体差异。**板端一律不跑反向传播。**

### 3.2 部署端（RK3566 板上）

1. **纯推理**：ONNX Runtime CPU 跑 MLP 1-3ms，远小于 20ms 控制周期；NPU 留给视觉检测（duck_detector.rknn）。
2. **★版本三元组对齐 = 硬门禁**（本轮落地）：ONNX Runtime 版本 ≥ 策略最低要求、manifest `schema_version`/`model_api` 与固件支持范围一致、client/firmware API 一致性分级。任一 BLOCKER 不满足 → NOT_READY。
   - 可执行守卫：`md_sim2real_deploy_readiness_judge.py`（8/8 自检，含 6 组负对照；真判 12/12 blocker 绿 + 1 WARN）。
3. **量化**（仅当策略下沉 NPU 时）：校准集必须用策略实际轨迹观测分布；`w8a8`+逐层量化；attn 输出层/动作头末层保留 FP16；用 `RKNN_LOG_LEVEL=4` 查逐层分配表防静默回退 CPU。
4. **三层安全不可省**：硬件急停 + 软件关节限位 + 电流保护；策略输出加一阶低通（α 工程初值 0.3-0.5，**待现场标定，非一手定值**）；IMU 滑动平均但别过重（相位延迟）。
5. **健康检查 + 自动回滚**：周期上报策略版本/runtime 版本/控制频率；异常回滚到上一稳定策略（S1 事故的最终解法）。

### 3.3 行为层（填 autonomous 大脑 gap，后续实施 SSOT）

- **架构**：状态机守门 + 模型只在合法候选选路（S8）。每条转移带 `cooldown/priority/interruptible/allowed_params`；本地 Arbiter 校验失败回退安全转移；模型输出结构化 JSON 而非自由文本。
- **情感层**：6 基础情绪 + 复合混合、衰减回 neutral、微表情 3-8s、人格预设调强度/速度（S7）。情绪→动作优先用"录制动作片段"而非程序化合成（Reachy 社区结论：读起来更有意图感）。
- **防腻**：同一触发 3-5 种变体随机；无交互 5-15min 随机走神。**⚠️ 自触发陷阱**：本机 mic 无播放期 mute、无 AEC（A6 审计），"声音→发声"类行为必须加 self-audio cooldown（工程初值 8s，待现场标定），否则自己跟自己叫。
- **单鸭现实**：依赖"场里有第二只 duck"的同伴识别/greet 在本机永远触发不了；用户已明确不做多机合唱 → 不实现，避免僵尸功能。

---

## 4. 本轮落地物

| 产物 | 内容 | 状态 |
| ---- | ---- | ---- |
| `md_sim2real_deploy_readiness_judge.py` | 训练→部署就绪度判据，BLOCKER/WARN 分级，6 组负对照 | 8/8 自检通过，真判落盘 |
| `sim2real-deploy-readiness-20261213.json` | 真判证据（12/12 blocker 绿，1 WARN） | 已落盘 |
| 本文 | 具身智能训练→部署最佳实践 SSOT | 本文件 |

> 门禁接入与台账同步：待 done（见本轮日志 §15:35）。

---

## 5. 诚实边界

- 判据不声明：已刷机、已站立、听感合格、真鸭已检出。它只证明"部署前的版本/契约/安全门槛在纸面上满足"。
- 训练数字（nrmse/gain/seeds）以基线事实代入，非本轮真机重训结果；真实重训需 GPU + 同仪器 ≥3 seed。
- 行为层（§3.3）是后续实施 SSOT，本轮未写固件、未刷机。
- client/firmware API 不匹配判 WARN 是本工具设计判据（依据一手 health 输出 warning 但 healthy），非一手定值。
- 物理动作、零位重校、站立/跟随仍现场拍板。`ship_verdict=NOT_SHIPPABLE` 不变。
