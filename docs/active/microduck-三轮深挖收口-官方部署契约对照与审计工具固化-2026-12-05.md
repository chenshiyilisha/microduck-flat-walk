# 三轮深挖收口：官方部署契约对照 + 审计工具固化（2026-12-05）

_性质：一手源码/文档研究 + 离线工具固化。未改板、未改真证据、未写寄存器/配置。工具只借方法与判据，源码层借鉴为 0。_

## 1. 本轮做了什么

承接前几轮 mozi_rl 契约/配方/关节契约深挖，本轮三件事：① 补挖 mozi_rl 发布链剩余；② 找同类项目对照（结果是**本地已有的官方部署文档**比任何第三方都更权威）；③ 把验证过的判据固化成工具并接门禁。

## 2. 一手发现

### 2.1 mozi_rl 发布链剩余（补齐）
- `walk/export.py`：**导出即自检**——固定 seed 42 生成 128 组 obs，PyTorch↔ONNX parity `max|Δ|<1e-4` 不过直接拒；可选跟 reference ONNX 对齐也 `<1e-4`；导出前 `validate_metadata()` 逐字段比契约。对照 MicroDuck `check_onnx_parity.py`（max|Δ|=2.65e-06）是**事后人工跑**，mozi 是导出流程内强制。
- `walk/checkpoint.py`：`torch.load(..., weights_only=True)` + `strict=True` 加载；策略是 `(predict(obs) + mirror_action(predict(mirror(obs)))) * 0.5` 镜像对称；mirror 的 sign 向量 `(1,-1,-1,-1,-1,1,1,1,-1)*2` 是**硬编码在手的一手关节布局**，改顺序就错。
- `test_policy_publication.py` 揭示**发布器在旁支 `mozi_runtime` 仓库**（`parents[5]/"mozi_runtime"/"python"`）——这解释了为什么主仓找不到部署实现。`--dry-run` 测试里 `no_board()` mock 掉所有上板动作（一旦调用就 fail），离线验证绝不碰板，与 MicroDuck 纪律一致。

### 2.2 同类项目对照：最权威的是本地官方部署文档
WebSearch 命中的多是 microduck_rl 官方本身或博客转述。真正可靠的一手对照是**本地 `.upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full/docs/`** 的官方契约：

1. **`recurrent-policies.md` 的 raw action 语义**（最锋利的一条）：
   > "obs[34:48] 是上一次 raw 策略输出，不是缩放/滤波后的舵机位置；把后者反馈进去，数值宽度虽然仍是 14，含义却已经变了。这类错误不会被 ONNX 形状检查发现。"
   - 这与 mozi_rl `action_bound.py` 的真机跑飞事故（观测自己 raw action 未钳制 → 每步涨 10% 到 1e10）是**同一枚硬币的两面**：官方契约早在语义层写明，mozi 是没守住的实现层教训。
   - 部署契约 `walk/deployment-contract.json` 里确有 `action_filter.previous_action_observation = "raw_policy_output"` 字段——这条是可固化的精确抓手。

2. **`policy-manifest.md` 的闸门语义**：
   - "Absent fields are not evidence: a robot refuses a policy only on a claim that is present and wrong." ⇒ 语义字段缺失不作错判，存在且错误才红。
   - fetch 阶段真正拒绝的闸门只有 `obs_len/action_len/model_api/robot.model`；**`robot.servos`/`hw_rev`/`control_hz` 是 display 字段**。
   - **订正上一轮悬案**：manifest 写死 `"servos":"xl330"` 不是"闸门漏了 HD1910"，它本来就只是显示字段；但正因不是闸门，HD1910/XL330 错配确实不会被 manifest 拦住——`plant_fingerprint` 未入契约的风险是真实的，只是责任字段找错了。
   - LSTM 需 `model_api:2`；输入按**名字**匹配不假设顺序；warm-up 也拒非有限输出；内存只在"同 SHA-256 的 ONNX 热替换"时保留。

3. **真实 contract 字段普查**（5 个策略）：walk/stand/ground_pick/roulade 有 `action_filter.previous_action_observation=raw_policy_output`（44 keys），**sitstand 只有 17 keys 无该字段**——一手数据佐证"absent ≠ wrong"，审计器必须区分 ABSENT 与 SEMANTIC_BAD，不能一刀切要求必填。

## 3. 固化产物：`md_deploy_contract_audit.py`

把一手验证过的判据做成离线静态审计器（`.workbuddy/scripts/microduck-stand-walk/`）：

| 判据 | 一手依据 | 状态语义 |
|---|---|---|
| schema / 61-14 维度 / task 必填 | deployment.rs + md_make_policy_bundle | 缺失或错 = FAIL |
| `previous_action_observation` 必须 `raw_policy_output` | recurrent-policies.md | filtered/scaled = SEMANTIC_BAD；缺失 = ABSENT |
| `obs_normalizer=baked_in_onnx` | recurrent-policies.md:5 | 同上 |
| manifest fetch 闸门 obs/act/api/model | policy-manifest.md | 错 = FAIL |
| onnx_sha256 + task 绑定 | deployment.rs:147-159 | 错 = FAIL |
| `robot.servos` 明确标 INFO/display | policy-manifest.md | 不作闸门，诚实标注 |
| plant `kp_fw_matches_spec` | mozi sts3215.py + plant_id.py | False = FAIL |
| 关节软限位在硬止挡内 / roll 左右镜像 | mozi joint_limits.check() | 违者 FAIL |

验证：
- `--selftest` **9/9 ALL_PASS**（含 7 组负对照：filtered prev / dim 错 / fetch 闸门错 / plant 错配 / 软限位越界 / roll 镜像错；以及"absent 不误判"正对照）。
- 真 contract CLI 基线 `CONTRACT_AUDIT_OK`（5 PASS，5 SKIP=未提供 manifest/plant/joint 表）。
- 改坏必红：真 contract 把 prev 改成 `filtered_target`，CLI `rc=3`、`CONTRACT_AUDIT_FAIL`、`SEMANTIC_BAD`。
- 证据 `evidence/rpc-capability-20261204/deploy-contract-audit.json`。
- 统一门禁新增 **§4.19**（9 自检 + 真合同基线 + 篡改 = 11 判据），判据 **601 → 612**，全量 `ALL_SELFTESTS_PASS` rc=0。

### 踩坑（真跑才暴露）
1. 首版 selftest `joint_soft_ok` 用 `right_roll=(-95,25)` 与 `left=(-95,25)`，按一手镜像范本本就该是 `left=(-25,95)`——测试数据错。
2. 修正后仍 FAIL，暴露**工具真 bug**：镜像规则被错误套到所有 `right_*`，而一手 `joint_limits.check()` 只对 `"roll" in name` 要求镜像，pitch/knee/yaw 左右同值。已修为只查 roll，且要求至少有一个 roll 关节被检查（防"空检查假绿"）。

## 4. 诚实边界与下一步

- 本轮纯离线：未改板、未改真证据/配置；工具检查的是**声明一致性**，不是物理仿真或真机行为。
- 审计器的 `SKIP` 项（manifest/plant/joint 表）是因为当前 bundle 未提供这些输入——不代表这些维度已通过，只是无从检查。要真正闭合"策略契约审计器"的其余三重（轮次↔hash、评测报告 hash、门槛守卫/场景覆盖），需单独落工具。
- 所有阈值/布局（61/14、obs[34:48]、mirror sign 向量）来自 MicroDuck 官方契约与 mozi 一手，不是新发明。
- `ship_verdict=NOT_SHIPPABLE` 不变——舵机接线/重校零位、ToF 摆靶、摆码解码、sound 听感、mouth 物理动作都不是软件研究能关的。
