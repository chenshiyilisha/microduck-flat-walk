# S4g：sitstand rise 发现期运动税延后单变量链（2026-12-25）

## 一手机制：rise 0% 为什么不是 S4f 能解决的

`microduck_sitstand_env_cfg.py:951-970` 的官方注释把 `rise_speed` 定义为 **standup attempt-tax**：「any motion-tax during discovery makes exploratory attempts net-negative and the skill is never found」；官方课程在 iter 1500 引入权重 5.0、iter 2500 引入 10.0。同文件 `:351-365` 的 `rise_bootstrap` 与 `rise_speed` 共享 `MAX_RISE_SPEED = 0.08 m/s`（`:156`），且注释明言起身需要「a brief dynamic burst to rock over the heels (vz > 0.08 for a few steps)」。

本板 HD-1910 从零训练预算为 2000 iter：S4e 虽然把 `rise_bootstrap` 提到 4.0，但 `max_vz=0.08` 使动态爆发段拿不到引导奖励，且 iter 1500 之后同一速度段又开始被 `rise_speed` 收税。S4e 同仪器 G5 结果 `rise standing at end 0% / fell 0% / max tilt p50 32.2°` 与此一致。**D 项 S4f 只改 `posture_stillness` 倾角门（15:35），预注册 7 门不含 rise 达标，不能作为 B 项签发的前置。**

## S4g 唯一变量

| 项 | 基线 S4e | 候选 S4g |
|---|---|---|
| `MICRODUCK_SITSTAND_RISE_SPEED_START_ITER` | 1500（默认） | **2000** |
| `rise_speed_weight` 阶段 | 0 / 36000 / 60000 | 0 / 48000 / 72000 |
| 2000 iter 训练内是否收起身速度税 | iter 1500 起收 5.0 | **全程 0** |
| `MAX_RISE_SPEED` / `rise_bootstrap` / `descent_speed` / `posture_stillness` | 不变 | **逐位不变** |

默认 1500 时官方 0 / 1500×24 / 2500×24 三阶段逐位复原；候选不碰任何惩罚上限与其他奖励项。训练命令与 S4e 仅 `experiment-name` 不同（1024×2000 / seed42 / 三个 S4e 开关一致 / 从零重训，无 `--agent.resume`）。

## 预注册 7 项 G5 门（与 `md_sitstand_approval.GATES` 逐项对齐）

| 门 | 阈值 | S4e 实测 |
|---|---|---|
| `rise standing at end %` | ≥ 70（绑定门） | 0 |
| `rise fell %` | ≤ 5 | 0 |
| `sit seated at end %` | ≥ 90 | 93 |
| `sit fell %` | ≤ 10 | 9 |
| `head_sit still seated %` | ≥ 95 | 99 |
| `head_stand fell %` | ≤ 5 | 1 |
| `tip recovered (tilt < 20 at end) %` | ≥ 80 | 87 |

全过才判 `IMPROVED_NO_REGRESSION` 并直接给出 `md_sitstand_approval.py --candidate ... --g5-log ... --board-check` 签发命令；任一不过即 `NO_IMPROVEMENT`，不得上板。

## 验证与边界

- `md_s4g_rise_discovery.py` **11/11 自检**；`md_s4f_stillness_train.py` **13/13**、`verify_hardened_recipe.py` **无回归**。
- 工具箱新增 `s4g-rise-discovery`（192 项唯一）；`md_unclosed_audit.py` B/D 项已分层写明 S4f 与 S4g 各自职责。
- 候选尚未训练、未上板、未做真机起身；`autonomous=false`、`ship_verdict=NOT_SHIPPABLE` 不变。GPU 排队顺序：C 项 S3v10 → D 项 S4f → S4g。
