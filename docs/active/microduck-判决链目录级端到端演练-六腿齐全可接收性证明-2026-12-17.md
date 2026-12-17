# 判决链目录级端到端演练 — 六腿齐全可接收性证明（2026-12-17）

## 背景与动机

#313 对称性补 seed 是约 16h 跨会话长任务（base s22 续 1000 → sym s22 → base s33 → sym s33，各 5000 iter）。整套流程的终点是：训练全跑完 → 六腿 result + summary 落盘 → `md_pilot_verdict_chain_judge.py --audit` 出方向判决。

风险：该工具的 selftest（10/10）**只覆盖纯函数**（`audit_result_contract` / `audit_summary_vs_results` / `build_verdict`），**从未覆盖 `_audit` 的目录级全流程**（glob 读真实 result 文件、summary 对接、rc 语义、`--out` 落盘）。若目录级契约有 bug，16h 训练跑完才会暴露——白跑。本轮用合成-but-合法的六腿数据，在临时目录跑真 `_audit`，坐实"链路能接住"。

## 做法

- 工具：`.workbuddy/scripts/microduck-training/md_verdict_chain_e2e_rehearsal.py`（gitignored 运维脚本，零板写/零 GPU/零训练）。
- 用 `tempfile` 隔离造 `result_ab3s1215_{base,sym}_s{11,22,33}.json`（字段齐全、formed 语义自洽：gain>0 + 有 ckpt + nrmse/best_period 有限）+ 一致 summary，通过 **subprocess 调真 CLI**（与守望脚本完全相同的调用方式），验证 5 个场景。
- 证据：`.workbuddy/evidence/deploy-prep-20261217/verdict-chain-e2e-rehearsal.json`。

## 结果（16/16 PASS）

| 场景 | 输入 | 期望 / 实测 |
|---|---|---|
| s1 六腿齐全 | 6 result + 一致 summary（sym gain 更高、方差更小） | **rc=0**，`build_verdict` 产出 `TRAINING_LEVER_ACCEPTED` / `VARIANCE_REDUCED` / `ship_verdict=NOT_SHIPPABLE`，`--out` 落盘，result/summary 契约均 OK |
| s2 缺一腿 | 少 sym s33 | rc=2 `SUMMARY_CONTRACT_BAD`，无方向判决（不假绿） |
| s3 空 summary | `{}` | rc=3 `SUMMARY_EMPTY_NOT_FORMED`，拒绝判决 |
| s4 summary 缺失 | 无 summary.json | rc=3 `SUMMARY_MISSING`，无 out |
| s5 gains 不一致 | summary.sym.gains 与 result 不符 | rc=2 `SUMMARY_CONTRACT_BAD`，无方向判决 |

## 结论与边界

- **核心结论**：目录级判决链在六腿齐全时能真正走通并产出方向判决（rc=0），16h 补训的成果**不会因链路断裂而白跑**。5 类失败模式全部正确拒绝，无假绿。
- 演练数据与场景注释一致：sym gain 更高且方差更小 → ACCEPTED / REDUCED 是合成数据的预期走向，**这是链路连通性验证，不是真实对称性结论**。
- 守望脚本触发判决的调用路径（无 `--freq-json`）正是 s1，已覆盖；`--freq-json`（执行器上限，可选）不在守望路径上。
- 环境变量映射已核对：补训脚本 `export EXP_SUFFIX` 后再赋值 `EXP_SUFFIX=${PILOT_SUFFIX:-1214}`，bash 保持导出属性 → `ab3s1215` 正确传给 python 子进程，result 文件名与 summary glob 的 suffix 一致，无串 suffix 风险。
- summary 写入是**全量 glob 重读**所有 `result_{suffix}_{arm}_s*.json` 后聚合，不是仅本轮 seed → 无"本轮覆盖丢历史腿"风险。
- `ship_verdict` 维持 **NOT_SHIPPABLE**：物理门（板离线 / A7 手柄配对 / A6 抓帧 / 走路强推）未过，本演练纯离线。
- 下次会话回来若补训已完：手动跑 `md_pilot_verdict_chain_judge.py --audit --evidence-dir .workbuddy/evidence/symmetry-pilot-20261214 --suffix ab3s1215 --out <verdict.json>`，链路已验证可接收。
