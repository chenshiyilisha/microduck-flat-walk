# 起身现场重测准备包（a481d9f2 / stand_test，2026-12-19）

## 0. 为什么是重测不是重训

- 起身网络 `a481d9f2` 是 HD1910 sim plant 训出的独立 stand teacher
  （`training-request.json`：`kp_fw=5.0`、`training_firmware_p=5.0`、`teacher_only=true`），
  12-17 已装板 stand 槽（`firmware/policies/stand/policy.onnx` + `stand_test` skill）。
- 12-18 三次实测（侧躺 5s / 侧躺 9s / 仰躺）全部收敛到 `gz≈−0.55`（约 56°）卡住、
  撑不到直立 −1。时长/起点不是瓶颈。根因追到**头颈零位错乱**，12-17 晚已做 0x0B 重校
  （id30 raw2048 / id31 raw2048），头抬到 +20°、mje 116.76°→3.53°、走路一次成功。
- **重校后基准已干净，起身至今未重测** —— 这是明天第一优先。预期优于 −0.56，但未验证，不假判。
- 起身 60.9% 是 reset 四姿态混合口径现象（坐姿起点 100% 站起、stayed 96.9%），
  不是策略训练不足 ⇒ **无改 reward 重训依据**（12-18 一手证伪）。

## 1. 前置检查（任一不满足 → 不测，先补）

| 项 | 期望 | 怎么确认 |
|---|---|---|
| 电量 | ≥7.2V（越满越好；上次 7.34V/46% 偏低） | `health`，低则充电 |
| 头颈零位 | 已 0x0B 重校（id30/31 raw≈2048） | 复用 `md_headneck_walk_milestone_judge` 链证据 |
| 力矩 | 重测瞬间需上力（torque on） | `robot.enable` / RPC init |
| 姿态 | 侧躺或仰躺起点，手扶机 | 现场目视 |
| kp 档位 | 策略是 **kp5 档**（`kp_fw=5`），本鸭走 kp8 | 档位不匹配需重测确认，不假设可迁移 |
| 边界 | `teacher_only=true` ⇒ 只能倒地起身用，**不能当 stand 槽零速保持** | manifest 实读 |

## 2. 现场步骤（照做，须人在场扶机）

1. **扶机摆位**：侧躺（先测 5s duration，再 9s；后仰躺），手始终扶住防摔。
2. **触发起身**：`robot.do{skill:'stand_test'}`（duration 已 tune 到 9s、unwind_s=0.5、
   per-skill action_scale=1.0）。走 LB 倒地门 `recovery_refusal`（fallen=true 放行，不看 homed/直立）——
   这是真物理动作，非零 no-op。
3. **观测**：每试记录 `fallen` 标志、躯干 `gz` 是否到 −1（直立）、耗时。
4. **自采统计**：每姿态 ≥N 次（建议 N≥10 以便 SR 有意义），记录设定试验次数（分母）。
5. **止损**：任一试出现继续下坠/反向翻/异常抖动 → 立即停 skill、回 limp/held、扶正，记录。

## 3. 判据口径（部署验证核心，别算错）

| 指标 | 定义 | 常见错误 |
|---|---|---|
| **SR**（起身成功率） | 成功次数 / **设定试验次数** | 分母只用"恢复发生次数"会虚高（只挑成功样本） |
| **TTS**（到达直立耗时） | **只统计成功样本** | 把失败样本的 7s timeout 顶进去，均值 3.0s→4.33s（假慢） |
| **TTF**（首次稳定直立到二次跌倒） | 只统计"先站起又二倒"的样本 | 把"站 0.5s 又倒"算成功 |
| **连续直立判据** | `fallen=false` 持续 **≥1s** 才算起（对齐 autod `getup.rs` hold=1s） | 单帧 upright 是回弹，不算成功 |

- 恢复能力三态：RECOVERABLE / UNCERTAIN / INEVITABLE，转换要迟滞+截止时间；
  撞击后**锁定等检查**，不能无条件返回成功造成无限重启。
- 现有部署判据工具：`AutonomyDeployment.kt`（`REF_` 阈值 + 调用方传入 + null 不可判定），
  `check_autonomy_deployment.py` 8/8（7 条篡改负对照全过）。

## 4. 现场脚本（写板类，不进只读 MCP）

- `_ssh_helper/md_rezero_headneck.py`（重校，支持 `--rollback`）
- `md_tune_stand_duration.py`（duration 5→9）
- `md_install_stand_test.py`（装起身 skill）
- `md_rpc_probe.py`（`init/enable_on/move/stop/do_stand/head` 等触发）
- 触发词：头抬不起来 / 30 号舵号后仰 / 头颈零位 / 0x0B 重校 / stand_test 起身

## 5. 收口判据

- 重校后若 `gz` 明显优于 −0.56 且 SR 可接受：起身能力**现场确认**，但仍属
  `NOT_SHIPPABLE` 直到全部物理门 + 自主决策放行。
- 若仍卡 −0.55：记录"重校后起身未改善"，此时才有依据讨论**起身专门训练**
  （microban/HumanUP 两阶段），不是现在就训。
- **本包不替你做物理动作**：enable、上力、do_stand、扶机都须现场人执行；
  我只能准备文档与判据，不刷板、不下发 intent。

## 6. 一手证据索引

- P2 订正：`microduck-训练计划-不计时间成本-2026-12-19.md` §P2
- 头颈重校链：`microduck-头颈重校与首次走路成功-证据链归纳-2026-12-18.md`
- 三项深研：`microduck-三项能力真机部署深研-起身-决策-避障-2026-12-18.md` §2
- 判据：`microduck-三类失效预防预案-...-2026-12-16.md` §6
- 证据 JSON：`stand-test-getup-live-attempt-20261217.json`、`stand-test-getup-supine-attempt-20261217.json`、
  `stand-test-getup-tune9-attempt-20261217.json`、`autonomous-getup-deep-dive-20261218.json`
