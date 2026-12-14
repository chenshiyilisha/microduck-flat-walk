# MicroDuck / flat-walk — Xbotics 组织开源盘点与借鉴固化（2026-12-14）

## 1. 背景与边界

用户给 `github.com/Xbotics-Embodied-AI-club` 并要求「能借鉴的都借鉴，取长补短」。本轮做法：**一手盘点 + 审计借鉴认知 + 固化成可复用判据**，不 clone 对仓、不搬代码、不改在跑训练、零板写。用户此前已明确「用不到 ESP32」，当前项目主控是 Radxa Zero 3W（SSOT），因此对仓的 ESP32 固件/SDK 线只做边界标注，不落地。

一手源与查证日期：GitHub API `orgs/Xbotics-Embodied-AI-club/repos?per_page=100&sort=updated`、各仓 raw README / versions.toml / train_ppo.py / ppo.py / CHANGELOG.md，`RL_duck` README，`Xbotics-Embodied-Guide` README。查证日期 2026-12-14。事实落盘 `.workbuddy/evidence/xbotics-borrow-facts-20261214.json`。

## 2. 组织盘点（27 仓）

- API 返回 26 仓，组织页显示 "showing 10 of 27"——**计数口径差异，不据此判定缺仓**，两数都如实记入 facts。
- 与本项目强相关（HIGH）：
  - `Xbotics-MiniDuck-Course`（14★ / Apache-2.0）：同类鸭子，飞特 HD-1910，`2026-11-26-hd1910`，0.7927kg；训练栈 = 自写 PPO + Lightning，配置对齐上游 `microduck_rl` 的 rsl_rl 5.0.1；主控 ESP32。
  - `RL_duck`（52★ / 已归档）：与本项目**同源**（`pollen-robotics/microduck_rl`，pin commit），但自写 Lightning PPO 不走 rsl_rl——为的是让 REINFORCE→A2C→PPO 三份 diff 成为教材；默认 `Mjlab-Velocity-Flat-MicroDuck`，4096 env（作者称 8192 是甜点）。
- 中等相关（MEDIUM）：`MotrixLab-MicroDuck`（MotrixSim 引擎 + SKRL/RSLRL 双框架，另一条栈）。
- 低相关（LOW）：`Xbotics-Embodied-Guide`（1.7k★，CC BY 4.0，10 条 4–8 周路线含 Sim2Real，导航型资料）；`Motphys-Xbotics-Robot-Rl-Sim-Training-Camp`。

## 3. 五个可借鉴点（仅思路/判据，不搬代码）

| # | 借鉴点 | 一手依据 | 对当前项目的价值 |
|---|---|---|---|
| B1 | 竖直门控镜像损失 | `training/ppo/ppo.py` 的 `mirror_loss()`：`upright_min_cos` 门控 `-obs[:,5] >= 阈值`，35° 门限，目标侧 detach 不回传梯度 | 与当前 data-augmentation 路线互补：若 aug 判决不过，这是一条现成的对称性 A/B 备选；门控专为避开倒地起身 BC 冲突 |
| B2 | 硬件随机化清单 | README 15 行表 + CHANGELOG 称 12 项统一项（两口径并存） | 舵机零点 ±5°、陀螺仪角 ±6°、电压 5.8–6.1V、力气 0.9–1.35×、转速 0.75–1.3×、旷量 ±1°、摩擦惯量 ±10%、延迟 0–40ms/丢包 0–8%、陀螺延迟 0–20ms、鞋底摩擦 0.7–1.3、重心 ±2cm——对照当前 plant 覆盖度 |
| B3 | 按轮次选 checkpoint | README「训练来源与选用轮次」行：走路第 750、起身 1500、坐站 3500 | 出厂策略非取最后 iter；印证 eval 扫 5 milestone 的必要性 |
| B4 | 完整续训体系 | `train_ppo.py`：save250、checkpoint 5 字段、防覆盖（新 run 名）、warm-start、ONNX-init、transplant、critic-warmup100 | 与刚固化的 resume CLI 互补：防覆盖与 critic-warmup 是可借思想（当前 rsl_rl 原生，代码不直接搬） |
| B5 | 产物防覆盖约定 | `RL_duck` README：结果目录按 TASK 派生、同任务多次训练靠 `run_label()` 文件名、字体缺失硬报错（不静默回落系统字体） | 训练产物治理；字体硬校验思路可用于任何"渲染看着对但其实是错的"场景 |

交叉印证：对仓 `ppo.py` 的 `desired_kl=0.01`（README 的 0.02/0.005 是 2×/½ 触发阈值，代码自洽）与本项目 develop 65D velocity cfg 一致。

## 4. 不适用边界（诚实标注）

- 固件 `.bin` + 乐鑫 flash tool + 分区表、pyduck SDK、web_sim MuJoCo WASM：主控是 ESP32 + C 策略推理，当前项目 Radxa/RK3566 + Linux robotd，且用户明确用不到 ESP32。
- 6 动作整机部署线：当前仍是台架复刻线（SSOT 订正⑬）。
- 自写 Lightning PPO 代码本身：当前 develop 65D 是 rsl_rl 原生，只借思想不搬代码。

## 5. 固化（六层）

- **事实**：`.workbuddy/evidence/xbotics-borrow-facts-20261214.json`（一手锚，判据消费它、不硬编码二手数）。
- **判据脚本**：`.workbuddy/scripts/microduck-toolbox/md_xbotics_borrow_judge.py`——审计 B1–B5、不适用边界、交叉印证、诚实声明；selftest 33/33 + 9 负对照（篡改门控/随机化值/轮次/ckpt 字段/字体守卫/抹不适用边界/谎称已落地/ship 假绿/谎称 gain 已判）全红；审计 `XBOTICS_BORROW_AUDIT_OK 33/33`。
- **证据**：`.workbuddy/evidence/xbotics-borrow-judge-20261214.json`。
- **门禁**：`selftest_all.sh` 新增 §4.141（selftest 33 + 审计真判 1 = 34 判据）；§4.61 工具锚 99→100。
- **台账**：新增 `xbotics-borrow` 工具（99→100 工具 / 3351→3385 判据）。
- **Skill**：`microduck-toolbox` 描述/触发词、"Xbotics 开源借鉴"硬规则条目、`references/tools.md` 表格行同步。
- MCP 复用现有只读 server（登记台账即自动暴露，不新建）；知识库 = 本地 SSOT + 当日日志，不重复上传云端。

## 6. 诚实边界

本轮只固化"借鉴认知与判据"，**没有**把对仓代码并入本项目、没有改在跑的对称性试点、没有 clone 对仓、没有碰板。gainΔ / seed 方差判决仍未产出（训练 17:30 按用户定时任务停止）；base s11 续训腿 `NON_BIT_EXACT_ADAPTIVE_LR` 判决须披露。`ship_verdict=NOT_SHIPPABLE` 不变。
