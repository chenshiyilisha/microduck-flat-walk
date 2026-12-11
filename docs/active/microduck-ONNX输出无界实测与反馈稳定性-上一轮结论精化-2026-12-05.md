# ONNX 输出无界实测与反馈稳定性：上一轮结论精化（2026-12-05 17:48）

_用户「继续研究，有问题就查资料」轮次。只读下载板上 policy.onnx + 离线 onnx/onnxruntime 实测，未改板/寄存器/policy。_
_判据纪律：`UNVERIFIED≠PASS`；上一轮「raw 反馈同源所以安全」的结论本轮被精化——同源成立，但「安全」是经验的非结构的。_

## 0 为什么要做这一轮

上一轮文档留了边界：「raw action 的 ONNX 图内界性须启 policy 后才有意义」。这个判断是**错的**——ONNX 是静态文件，不需要启 policy、不需要物理动作就能直接分析图结构与跑推理。本轮把这条盲区关掉。

## 1 只读下载与指纹闭环

- 工具 `md_fetch_onnx_board.py`（sftp get，指纹锚 MATCH，口令不进 argv/日志，路径白名单 32-hex 目录名）。
- 板上 `/opt/robot/feetech-ft5-r5/models/1cbf8730eadd75a5704332c9f3c10f60/policy.onnx` → 本地 795454 字节。
- sha256 = `1cbf8730eadd75a5704332c9f3c10f60bfa9412135b907831c9dbd731ce1795f`，**正好是目录名（前 32 位）的完整 sha**，与 manifest `manifest sha == onnx sha` 一手记录吻合。
- 踩坑：目录名是 sha **前 32 位**（白名单首版写 40 位被自己正确拒绝，这是防御生效）；paramiko 只在 venv-mjlab Python。

## 2 一手实证：这是 API1 feedforward MLP，输出无界

图结构（onnx 解析）：
```
input obs [1,61] → Sub/Div(obs_normalizer._mean + onnx::Div_24)
→ Gemm(61→512) → Elu → Gemm(512→256) → Elu → Gemm(256→128) → Elu → Gemm(128→14) → actions [1,14]
```
- 9 个节点：4×Gemm + 3×Elu + Sub + Div。**末节点是 Gemm 直出，没有 Tanh/Clip/Sigmoid** ⇒ 输出数学上无界。
- 无任何 LSTM 状态输入（无 h_in/c_in），是 **API1 feedforward**，与 contract `model_api=1` 一致。一手 `docs/recurrent-policies.md`：API1 feedforward `obs[1,61]→actions[1,14]`、"adds no sensors or action filtering"、normalization baked in；`policy.rs` 的 `state=None` 分支只喂 obs。
- 由于没有隐状态，**obs[34:48] 的 previous action 是这个策略唯一的"记忆"通道**（上一轮已证它与 infer 输出同源）。

onnxruntime 实测（CPU，seed42）：
| 输入 | 输出 abs_max |
|---|---|
| 标准正态 400 次 | max≈25.7，p99≈15 |
| 全 +10 | 27.18 |
| 全 +100 | 315.52（近似线性增长 ⇒ 无界坐实） |

## 3 反馈稳定性实验（关键，决定结论精化方向）

把输出回填到 obs[34:48]（模拟部署的 raw 反馈通道），迭代 200 步：
- **raw 反馈**：first 0.84 → last 1.24，max 1.24，**收敛不发散**。
- **clamped 反馈**（回填前 clip 到 [-1,1]）：first 1.09 → last 1.17，max 1.17，同样收敛。

结论：mozi_rl 2026-11-11 那种「raw 反馈正反馈到 1e10」**不是结构性必然**——它取决于具体网络权重。当前 VelStand 权重下 raw 反馈收敛到不动点。但这**不是结构性保证**：
- 输出无界（+100 输入 → 315）；
- 若将来换策略/权重、或 obs 落入训练分布外（真实噪声+延迟+掉压），raw 反馈是否仍收敛**无保证**；
- 唯一硬兜底是 `safety.rs:394` 每 tick clamp 到舵机行程（ACTUATOR_MIN/MAX）——但那是**执行侧**钳制，不回写 obs（上一轮已证 scale/lowpass 不回写），所以 raw 反馈通道本身**没有**结构性 bounded。

**对上一轮的精化**：上一轮说「同源所以不是 mozi 跑飞结构」——同源成立；但「安全」应改为「当前权重下经验收敛，非结构性保证，靠 execution clamp 兜底」。判定从隐含的"安全"改为 `ONNX_BOUND_UNBOUNDED_FEEDBACK_STABLE`（无界+反馈稳定两个事实分开标注，不合并成"安全"）。

## 4 固化工具与门禁

- `md_fetch_onnx_board.py`：只读下载，selftest 6/6（含 sha64 路径/遍历/其他文件名负对照）。
- `md_onnx_action_bound_audit.py`：图结构（obs61/act14/末算子分类/normalizer/API1 无状态）+ 实测界性（正常分布/极端线性增长）+ 反馈稳定性（raw/clamped 200 步发散门）。selftest 7/7 负对照 + 1 结构对照（末节点换 Tanh 必须判 STRUCTURAL）；真 ONNX 9 PASS / 1 WARN（WARN=输出无界事实标注）/ 0 FAIL。
- 证据 `onnx-action-bound-audit.json`、`velstand-policy.onnx`（只读副本）。
- 门禁 §4.28 +23（下载 selftest 6 + 审计 selftest 8 + 真 ONNX 9），判据 805→**828**。

## 5 边界与未闭环

- 本轮是**静态图 + 离线推理**，不是板上有 policy 运行时的行为；反馈实验是单步 obs 回填的简化模型，不等于真实 50Hz 闭环（真实闭环还有电机/IMU/延迟）。
- 实测 abs_max 25-31 是**喂标准正态 obs**的结果；真实 obs 经图内 normalizer 映射后的分布、以及训练分布边界，未在此复现——所以 abs_max 数值只是"输出无界"的证据，不是运行时实际幅值。
- 物理门仍全关（policy/torque/homed/guard false、零位样机指纹）；回 HOME + 五项 + 0x0B 重校仍需人摆 fold 姿。`ship_verdict=NOT_SHIPPABLE` 不变。
