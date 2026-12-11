# MicroDuck 工具链深挖：写路径假绿、CLI 退出码与判据语义闭合（2026-12-03）

## 0. 边界

- 本轮是**离线工具链加固**，未连板、未写寄存器、未重烧、未改历史五项判据数值。
- `ship_verdict = NOT_SHIPPABLE` 不变；ToF 测距标定仍 `UNVERIFIED`；板子恢复在线后仍按执行单第一动作 fold 0x0B 重校零位。
- 结论只覆盖工具行为与离线负对照，不宣称真机站立/迈步已通过。

## 1. 触发与本轮审计范围

用户要求“继续深挖完善工具链”。对 `.workbuddy/scripts/microduck-stand-walk/` 做了只读审计，重点不是“断言是否写了”，而是：

1. 会写寄存器或改变板子状态的路径，负对照是否真的跑到写路径；
2. CLI 入口失败时外层能否看到非零退出码；
3. `COLLECTED_ONLY` / `UNVERIFIED` 是否被另一条链路误判成 PASS；
4. 门禁是否扫了真正承载判据的文件；
5. 自检条数是否运行时统计，而不是硬编码掩盖空自检。

共发现并修复 10 类问题，下面按风险排序。

## 2. 发现与修复

### 2.1 重校 `negative_control` 是字面量，fold 硬门禁为空

- 旧状态：`md_rezero_0x0b.py` 真有 ID99 PING 探针，但报告里 `"negative_control": "PASS"` 是无条件字面量；`md_rezero_fold.py:check_applied()` 却把这个字段当硬门禁。
- 修复：探针结果派生 `neg_ok`，报告写 `PASS/FAIL` 和 `negative_control_detail`（probe/answered/reply_hex）；fold 门禁遇到 `answered=True` 直接判 mismatch。
- 真跑负对照：新增 `GhostTty`（ID99 返回合法 PING 应答）跑 `do_rezero(apply=True)`，断言 `NEGATIVE_CONTROL_FAIL` 且 `calib_targets=[]`、`reg_writes=[]`。
- 自检：`md_rezero_0x0b.py` 37→40/40，`md_rezero_fold.py` 12→13/13。

### 2.2 摆姿工具负对照在写完 reg40 之后，且字段仍是字面量

- 旧状态：`md_pose_home_auto.py` 先读/写 reg40，之后才探 ID99；幽灵应答虽 abort，但已经改过板子状态。报告 `negative_control` 同样硬编码。
- 修复：幽灵探针移到任何寄存器写入之前；报告字段由探针派生；新增 FakeTty/GhostTty apply 真跑，断言幽灵应答时 `reg_writes=[]`，舵机不动时 `FAIL_NOT_SETTLED`。
- 自检：17→21/21。

### 2.3 MODE=4 工具 `--apply --verify-only` 静默不写

- 旧状态：`--verify-only` 不在互斥组，`--apply --verify-only` 合法但跳过写，随后仍打印 AFTER/VERDICT。
- 修复：纳入互斥组；主流程抽 `apply_mode4()`；FakeTty 真跑 unlock→写→回读→relock，并注入“写入后回读仍 0”变红。
- 自检：常量级 → 7/7；CLI 负对照 `--apply --verify-only` rc=2。

### 2.4 舵机 reboot 工具自身是假绿

- 旧状态：`md_servo_reboot_protocol.py` 正是为绕开 `reboot-motors accepted:true` 假绿而写，但 `--apply` 回读全 None 也 `return 0`。
- 修复：新增 `reboot_servos()`，区分 `sent` 与 `after` 回读；全 None 判 `REBOOT_UNCONFIRMED` 并 rc=3；FakeTty/DeadTty 真跑负对照。
- 自检：常量级 → 6/6。

### 2.5 回滚 CLI 吞掉内部 FAIL；goal 写序负对照是死代码

- 旧状态：`--rollback` 打印报告后无条件 `return 0`，`SKIP_NO_BACKUP`/`FAIL` 被吞；回滚自检看的是函数自报的 `goal_aligned_before_torque` 布尔，不核对真实写序。
- 修复：回滚 CLI 按结果 rc=0/3；自检改为从 FakeTty 的 `reg_writes` 逐颗断言 `REG_GOAL` 写在 `REG_TORQUE=1` 之前。

### 2.6 站立/迈步执行器失败时 rc=0，safe_off 失败还清标志

- 旧状态：单独跑 B 失败、stage_c 失败、ALL 阶段 C 失败都 `rc=0`；`safe_off()` 无论 rc 都清 `ENABLED_BY_US`，finally 不再重试。
- 修复：`ok_final` 汇总，B/C/ALL 失败最终 rc=6（A/B-ALL 保留 rc=4/5）；`safe_off()` 只有 rc=0 才清标志，失败打印 `SAFE_OFF_FAIL_KEEP_FLAG` 让 finally 重试。
- 门禁新增静态守卫，禁止这两处回退。

### 2.7 五项判据：坏帧与 feetech 设计豁免容易 downstream 误读

- 旧状态：3 好帧 + 3 坏帧（safety 非 dict）被丢弃后仍判 PASS；`--feetech-gain` 下 gain=None 输出裸 `verdict=PASS`，只看 verdict 的下游会把设计豁免当严格通过。
- 修复（**默认五项判据与 0.07 rad 不变**）：
  - 报告新增 `frame_integrity` 与 `evidence.parse_stats`（总行数、state 帧数、非 state 行数）；
  - 新增 `--strict-frames`：坏帧不再丢弃，总判定压为 `UNVERIFIED`；
  - `--feetech-gain` 仍输出 `verdict=PASS` 兼容历史调用方，但同时输出 `strict_verdict` 与 `verdict_basis=FEETECH_DESIGN_EXEMPTION`，报告明确不得当严格五项通过。
- 自检：25→27/27；CLI 真跑默认混合帧 PASS+完整性回数、strict 混合帧 UNVERIFIED、feetech 豁免字段可见。

### 2.8 缺字段被默认成 False，同一份数据两条链路结论相反

- 旧状态：`md_state_parse.py` 把缺失的 `fallen`/`picked_up` 默认成 `False`，于是“没采到”变成“没摔倒/没被提起”；但 `md_verify_five.py` 对缺字段判 UNVERIFIED。
- 修复：解析层保留 `None`；`judge_tilt()` 遇到任一缺失返回 UNVERIFIED 并回数 `missing_fallen/missing_picked`；stage C 不再把 `None` 当没摔倒。
- 自检：解析 8→10/10、判据 27→29/29、接线 14→15/15。

### 2.9 include 盘点传错 root 也能 AUDIT_OK

- 旧状态：`scan()` 对不存在的 root 直接 `continue`，`refs=[]/missing=0` ⇒ `AUDIT_OK`。
- 修复：收集 `bad_roots`，任一请求 root 不存在即 `ROOT_MISSING` rc=3；自检 `negative_empty_root` 改为 `negative_bad_root`。

### 2.10 门禁空守卫与硬编码条数

- 旧状态：旧假绿模式守卫只扫 `md_stand_walk.py`，但判据已抽到 `md_stand_judge.py`；写寄存器/协议工具未进自检循环；汇总固定写“299 工具判据”。
- 修复：守卫扫两个文件；新增 CLI rc、safe_off 标志、negative_control 派生、diagnose 隔离守卫；自检循环补入 `md_pose_home_auto`、`md_set_mode4`、`md_servo_reboot_protocol`、`md_make_policy_bundle`；增加结论行校验（打印 FAILED 却 rc=0 也算失败）；条数运行时累计。

## 3. 实跑证据

最终门禁：

```text
bash .workbuddy/scripts/microduck-stand-walk/selftest_all.sh
RC=0
ALL_SELFTESTS_PASS (10 解析 + 29 判据 + 15 接线 + 静态守卫 + 379 工具判据 + 回填清单 12 文件)
```

关键单工具自检：

```text
md_state_parse.py           SELFTEST 10/10 ALL_PASS
md_stand_judge.py           SELFTEST 29/29 ALL_PASS
md_stand_integration.py     INTEGRATION 15/15 ALL_PASS
md_rezero_0x0b.py           SELFCHECK 40/40 ALL_PASS
md_rezero_fold.py           FOLD_SELFCHECK 13/13 ALL_PASS
md_pose_home_auto.py        SELFCHECK 21/21 ALL_PASS
md_set_mode4.py             SELFCHECK 7/7 ALL_PASS
md_servo_reboot_protocol.py SELFCHECK 6/6 ALL_PASS
md_include_audit.py         SELFCHECK 8/8
md_verify_five.py           SELFCHECK 27/27 ALL_PASS
```

新增守卫/语义负对照（临时副本或 /tmp 证据，未改工作树基线）：

```text
guard_old_fake_green_red            PASS
guard_literal_negative_control_red  PASS
guard_diagnose_in_verdict_red       PASS
guard_failed_conclusion_red         PASS
set_mode4_apply_verify_only_refused PASS
cli_default_mixed_pass_with_report  PASS
cli_strict_mixed_unverified         PASS
feetech_exemption_fields_visible    PASS
```

说明：`guard_diagnose_in_verdict_red` 的 Python 复现最初用了跨行正则，把自检里“`verdict` 前后调用 diagnose”的正常代码误命中；改为与 shell 一致的逐行语义后，原文件不命中、注入 `rep.update(diagnose(frames))` 的副本命中。这是负对照脚本自身的口径修正，未改工具守卫实现。

## 4. 口径与不变量

- F5 `0.07 rad` 仍是项目既定判据（12-01 站立报告），不是一手源码常量；旧的不存在引用已作废，执行单已同步。
- F4 默认严格口径未变：gain=None 默认 FAIL；`--feetech-gain` 是显式设计豁免，新增 `strict_verdict`/`verdict_basis` 只是防误读。
- `COLLECTED_ONLY_NOT_PASS` 的 diagnose 仍不参与五项 verdict；门禁有 AST 式逐行范围守卫。
- `UNVERIFIED != PASS` 现在也贯穿站立/迈步旧链路：缺 fallen/picked_up 不再默认 False。
- 本轮没有上板、没有写寄存器、没有改基线零位，`ship_verdict` 不变。

## 5. 本轮修改文件

脚本：

- `.workbuddy/scripts/microduck-stand-walk/selftest_all.sh`
- `.workbuddy/scripts/microduck-stand-walk/md_state_parse.py`
- `.workbuddy/scripts/microduck-stand-walk/md_stand_judge.py`
- `.workbuddy/scripts/microduck-stand-walk/md_stand_integration.py`
- `.workbuddy/scripts/microduck-stand-walk/md_stand_walk.py`
- `.workbuddy/scripts/microduck-stand-walk/md_verify_five.py`
- `.workbuddy/scripts/microduck-stand-walk/md_rezero_0x0b.py`
- `.workbuddy/scripts/microduck-stand-walk/md_rezero_fold.py`
- `.workbuddy/scripts/microduck-stand-walk/md_pose_home_auto.py`
- `.workbuddy/scripts/microduck-stand-walk/md_set_mode4.py`
- `.workbuddy/scripts/microduck-stand-walk/md_servo_reboot_protocol.py`
- `.workbuddy/scripts/microduck-stand-walk/md_include_audit.py`

文档：

- `docs/active/microduck-重校零位上板执行单-2026-12-02.md`（阈值来源、自检条数、F4/坏帧口径）
- `docs/active/microduck-站立策略部署契约与上板恢复执行单-2026-12-02.md`（设计豁免与严格判据并列）
- 本文件。

## 6. 下一步

1. 板子恢复在线后先做只读核对，再按执行单第一动作 fold 0x0B 重校零位；
2. 上板 apply 时只用已加硬门禁的 `md_rezero_fold.py`，并核对报告里的 `negative_control_detail.answered=false`；
3. 五项判据抓帧建议加 `--strict-frames`，并同时看 `strict_verdict`/`verdict_basis`；
4. 仍须完成 12 秒/30 秒站立复测、ToF 测距摆靶标定，才可能改变 `NOT_SHIPPABLE`。
