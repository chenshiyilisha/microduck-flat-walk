# 循环深挖：系统服务全绿 + 发布溯源三重审计 + 重校前置（2026-12-05 16:00 轮）

_性质：延续 policy 槽修复轮。真改板 1 处（gamesir-xboxd 恢复），其余为只读实证 + 离线工具固化。_
_铁律不变：`UNVERIFIED≠PASS`、上游有≠板上有、`ship_verdict=NOT_SHIPPABLE` 不因局部 PASS 改变。_

## 1. 真改板：第二个同根因服务恢复

上一轮修好 robotd/padd 后，全板 `systemctl list-units --state=failed` 仍有一个失败单元
`gamesir-xboxd.service`（GameSir Nova 2 Lite 蓝牙→Xbox 输入桥）。journal 原文：
`robotd 第 3/4 步失败：/opt/robot/policies/releases/seed-v5/deployment-contract.json: No such file or directory`，
`ExecMainStatus=78/CONFIG`——**与 padd、robotd 完全同一个启动门根因**。

- 受控恢复：`md_startup_gate_restart_board.py`（泛化自 padd 版，unit 白名单 `padd/gamesir`），
  前置 `robot.health.healthy=true` + dry-run → `--restart`，2.3 s 内 `ActiveState=active`、`ExecMainStatus=0`。
- 复扫：`failed_services=[]`，robotd/padd/gamesir-xboxd/btd/configd/mediad/md-wifi-qr 七个关键单元全 active。
- **总线抖动定性**：journal 里 6 条 `bus read failed ... missing IDs [..] consecutive=1`，ID 每次不同
  （20/23、24/32、23/31、21/24/30、12/34）。连续 8 次采样 `all_joints_fresh=true`、`stale=[]`、
  `partial_samples_total=0`、每颗 `feedback_fresh=true` ⇒ **偶发单帧抖动，非持续退化**，不判 BLOCK。
- 固化：`md_system_health_judge.py`（14 真判据、selftest 5 负对照全红）；门禁 §4.22 +13。

## 2. 发布溯源三重审计（backlog 2.4 遗留项）

三重来自项目自己的真实 bundle 结构与历史教训，不发明格式：
1. **轮次↔hash**：`artifacts[*].rel_path/sha256` ↔ `provenance.per_artifact[rel_path].export_iteration/run`；
   文件在本地存在时必须重算 sha256（Pass17「记录 hash 没人重算」bitrot）。
2. **评测报告 hash**：`deploy_checks[*].json` 报告存在、onnx/toml 路径与 bundle 对齐；
   从报告自己的 `stages` 重派生顶层 verdict（Pass21/R5「打印 note 不是拦截」）。
3. **门槛/场景覆盖**：`full_stage_set` 覆盖当前 5 关、`skipped_stages` 与 stages 中 SKIP 一致；
   `eval` 每 policy 非空、`rehearsal` 每 policy=true；`verification_boundary.hardware_tested=false`
   （离线 PASS 不得当硬件 sign-off）。

工具 `.workbuddy/scripts/microduck-stand-walk/md_release_provenance_audit.py`：
selftest 7/7 负对照全红（hash 记录错/provenance 缺/报告 verdict 错/关卡少/onnx 路径错/eval 空/hardware_tested 真）；
**真 bundle `hd1910_kp8_deploy_bundle.json` 44 PASS / 0 FAIL / 0 SKIP**（sha 全部真重算，文件在本地存在）。
门禁 §4.23 +11。证据 `release-provenance-audit.json`。

## 3. 重校零位前置（新发现：黑匣子板上未装）

`md_rezero_preflight_board.py` 只读查全部写 0x0B 硬前置，真证据 `rezero-preflight.json`：
- ✅ 电压 7.48 V ≥7.2、healthy=true、15/15 fresh、50.016 Hz、imu ready、
  policy=false、torque=false、safeToRestart.safe=true、calibration.toml 存在且有 `.pre-rezero-20261202-190126` 备份。
- ❌ **黑匣子 `duck-rec.service`/`duck-journal.service` 均 inactive**；进一步诊断 `LoadState=not-found`，
  常规路径无 `duck_rec.py`/`duck_journal.py`，全盘 find 超时未找到 ⇒ **上游 README 有、当前板未装**。
- 受控尝试 `md_blackbox_enable_board.py` `--enable` 返回 `rc=1`/`BLACKBOX_NEEDS_REVIEW`，未改造系统服务（新增 unit 超出低风险授权，需用户拍板）。
- 判定器 `md_rezero_preflight_judge.py`：真证据 `REZERO_PREFLIGHT_NO_GO`（13 判据中 11 过，唯一缺口=黑匣子 2 项）；
  selftest 6 负对照全红，且门禁含「把黑匣子改 active 必须变 GO」的反向对照，防恒 NO_GO 假红。门禁 §4.24 +12。

**结论**：物理重校仍 BLOCKED，且现在多一条明确缺口——写 0x0B 前须先决定黑匣子如何处理
（装组件 / 接受无证据链重校并人工记录）。这属于用户决策，不擅自部署。

## 4. 诚实边界

- 本轮唯一真改板是 `gamesir-xboxd` 恢复（可逆：restart 前状态由 journal 记录）；其余为只读探针 + 离线工具。
- 系统服务全绿 ≠ 舵机可走：`policy_enabled=false`、`torque=false`、`homed=false`、
  `home_start_guard.ready=false`（max_err 133.5°）、零位仍样机指纹 2176/1372/1599。`ship_verdict=NOT_SHIPPABLE` 不变。
- 门禁最终 **677 工具判据**，`ALL_SELFTESTS_PASS`，真 `GATE_RC=0`。
