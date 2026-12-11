# Deadman 意图归零 ≠ 物理静止；joint_range 不是可复现跌倒预警（2026-12-09）

## 结论先行

1. **`deadman` / `move.applied=[0,0,0]` 不能当「机器人不动」的证据。** 三段历史帧里 deadman 覆盖率都是 100%，但两段接触里程计显示 1.269 m / 3.230 m 位移与约 6.22 rad yaw 跨度。判断物理静止必须另看 `odom`。
2. **`move.limited_by` 里的 `joint_range` 不能升级成跌倒预警闸门。** 两个跌倒片段的提前量符号相反（+0.661 s vs −6.559 s），后一段是在 `fallen` 之后才出现 `joint_range`。`md_verify_five.diagnose()` 原本就标注 `COLLECTED_ONLY_NOT_PASS`；本轮把它升格为跨片段判据并给出**明确的否定结论**。
3. 真机是否「稳稳动起来」没有因此改变：当前 torque off / held，**物理门仍关**，`ship_verdict=NOT_SHIPPABLE`。

## 真证据（只读复算，未改板）

| 片段 | deadman 覆盖 | odom 位移 | joint_range 提前量 | fallen |
|---|---:|---:|---:|---:|
| `frames-standpolicy-30s.ndjson` | 269/269 | 1.269 m | +0.661 s | 106/269 |
| `md-monitor-post-enable.ndjson` | 108/108 | 3.230 m | **−6.559 s** | 34/108 |
| `md-monitor-pre-enable.ndjson` | 28/28 | 0.0002 m | 无 | 0/28 |

判定输出：`VERDICT PHYSICAL_SAFETY_CONTRADICTION PASS 2 FAIL 3 UNVERIFIED 0 can_claim_motion_stable=False`，证据 `.workbuddy/evidence/deadman-physical-20261209.json`。

## 一手依据与边界

- `robotd/src/main.rs`：contact odometry「ticked at the loop's own rate on the sample the loop already read」；「A coasted tick is skipped too — repeating a stale sample into the estimator would tell it the robot froze, which it did not」 ⇒ odom 独立于意图、跳过 stale 样本，可作物理旁证。
- `duck-ipc-proto/src/lib.rs` `OdomState`：Trunk position（metres）/ Heading（radians），无绝对参考，只承诺相对运动。
- 诚实边界：odom 是**估计量**，存在漂移；本工具只判「意图归零不能证明静止」，**不**把位移当精确轨迹，**不**宣称跌倒因果，**不**声称运动稳定。

## 固化形态

- 脚本：`.workbuddy/scripts/microduck-stable-motion/md_deadman_physical_judge.py`（selftest 9/9，4 组负对照；复用 `md_verify_five.diagnose()`，不复制提前量算法）。
- 台账：`microduck-toolbox` 新增 `deadman-physical`，工具 17→18；`--find deadman` 可定位。
- 门禁：`selftest_all.sh` §4.64（selftest 9 + 真三段证据 1），§4.61 工具数断言 17→18；全量 `ALL_SELFTESTS_PASS`，工具判据 1906→1916。
- Skill：`~/.workbuddy/skills/microduck-toolbox/SKILL.md` 与 `references/tools.md` 同步。
- CLI：`md_toolbox.py --describe deadman-physical` 给出一句话命令；MCP 仍是只读证据查询，不暴露写类操作。

## 以后怎么用

```bash
PY="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
J="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-stable-motion/md_deadman_physical_judge.py"
"$PY" -u "$J" --selftest
"$PY" -u "$J" --segment fall30=FRAMES1.ndjson --segment fall2=FRAMES2.ndjson --out OUT.json
```

新采一段站立/走路帧后重跑：若 `joint_range_precursor_reproducible` 仍为 FAIL，不要基于 `joint_range` 做安全触发；若 `deadman_not_still_*` 为 FAIL，说明记录的「已停」只是意图层事实。

## 下一步（不变）

真机物理门仍未开：①人摆 fold 姿做 0x0B 零位重校；②用户明确授权上力后低风险验证。未做前不把任何离线 PASS 当成「真机稳稳动起来」。
