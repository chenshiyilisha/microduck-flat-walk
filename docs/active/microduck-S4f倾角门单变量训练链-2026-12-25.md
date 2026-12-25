# S4f `posture_stillness` 倾角门：单变量训练与同仪器 G5 判决链（2026-12-25）

## 结论（离线就位，未训练）

- D 项候选开关 `MICRODUCK_S4F_STILLNESS_TILT=15.0:35.0` 此前仅有数值取证（`md_s4f_stillness_gate.py` 13/13）。本次补齐一键执行链 `md_s4f_stillness_train.py`（13/13 自检），**唯一变量**相对 S4e 为 `MICRODUCK_S4F_STILLNESS_TILT`，其余配方逐位不变；尚未运行训练，结论仍为未训练 / `NOT_SHIPPABLE`。
- 因 C 项 S3v10（官方 v8 成对配方）占用 GPU，训练预计仍需约 2 小时，D 项按审计排队，不抢占 GPU、不做板端写。

## 1. 单变量契约（相对 S4e 基线）

| 维度 | S4e 基线（`official_s4e_composite_upright_65d_hd1910`） | S4f 候选 |
|---|---|---|
| env / iters / seed | 1024 × 2000 / 42（从零，无 `--agent.resume`） | 同 |
| `MICRODUCK_SITSTAND_RISE_BOOTSTRAP_WEIGHT` | 4.0 | 4.0 |
| `MICRODUCK_SITSTAND_UPRIGHT_WHILE_TALL_WEIGHT` | 1.5 | 1.5 |
| `MICRODUCK_SITSTAND_COMPOSITE_UPRIGHT_STD` | 0.25 | 0.25 |
| `MICRODUCK_S4F_STILLNESS_TILT` | 未设（默认 `25.0:60.0`） | `15.0:35.0` |
| 任务 / 仪器 | `Mjlab-SitStand-Flat-MicroDuck` / `sitstand_bench.py`（256 envs） | 同 |

自检 `s4e_recipe_preserved_plus_one_switch` + `single_variable_env` + `single_variable_argv` 断言除该变量与实验名外 argv/env 全等；`md_official_adapted_pipeline.py::EXP_TASK_ALIASES` 新增该实验名显式映射，禁止模糊前缀匹配。

## 2. 数值依据（复刻 `mdp.py::posture_stillness` cos smoothstep）

| 倾角 | 25/60（S4e） | 15/35（S4f） |
|---|---|---|
| 5° 坐姿 | 1.0000 | 1.0000（不伤坐姿） |
| 25° | 1.0000 | 0.6391 |
| 31.29° 静止前倾峰值 | 0.9555 | 0.1464（↓84.7%） |
| 35° | 0.8817 | 0.0000 |

## 3. 预注册 fail-closed 判决（`s4f_verdict.json`）

S4e 同仪器基线（`g5_bench_s4e_sitstand.log`，`official_s4e_composite_upright_65d_hd1910_1999.onnx`）：`sit fell=9%`、`head_sit still seated=99%`、`tip recovered=87%`、`rise max tilt p50/p90=32.2/33.9°`、`head_stand max tilt p50/p90=32.2/34.3°`、`rise standing at end=0%`。

S4f 必须**同时**满足 7 项才判 `IMPROVED_NO_REGRESSION`，否则 `NO_IMPROVEMENT`：

1. `sit fell <= 9%`
2. `head_sit still seated >= 95%`
3. `tip recovered (tilt < 20 at end) >= 80%`
4. `rise max tilt p50 < 32.2°`
5. `head_stand max tilt p50 < 32.2°`
6. `rise fell == 0%`
7. `head_stand fell <= 1%`

边界：S4e 与本候选的 `rise standing at end` 均 0%，本项只验证「前倾静止奖励峰值削减且不伤坐姿/抗推」，**不宣称起身闭合**；纯仿真侧，零板端写，`autonomous=false` / `ship_verdict=NOT_SHIPPABLE` 不变。

## 4. 执行顺序（GPU 空闲后）

```bash
python .workbuddy/evidence/_ssh_helper/md_s4f_stillness_train.py --selftest
python .workbuddy/evidence/_ssh_helper/md_s4f_stillness_train.py
# 若训练完成但 G4/G5 中断：--resume-g4 从 model_1999.pt 续跑判决，不重训
```

工具已登记 `s4f-stillness-train`；`md_unclosed_audit.py` D 项 `close`/`cmd` 同步指向该链（8/8 自检），工具注册表 189 项唯一性校验通过。
