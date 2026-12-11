# policy 槽修复：healthy 变真，但可走仍 BLOCKED（2026-12-05 15:11–15:36）

_用户授权「自己启动循环深挖，把能做的都做了，授权可以修改硬件内的代码」。本轮**真正改了板内配置**，有备份、有回滚、有真证据；未启 policy、未写寄存器、未摆姿、未重校零位。_

## 1. 结论

- 生效配置 `/etc/robot/feetech-ft5/robotd.toml` 只改两个值：
  - `"walk"`：`seed-v5/alpha_stand.onnx` → `/opt/robot/feetech-ft5-r5/models/1cbf8730eadd75a5704332c9f3c10f60/policy.onnx`（VelStand，slot=walk，HD1910，contract v1）；
  - `"stand"`：`seed-v5/alpha_stand.onnx` → `"none"`（官方默认：VelStand 自带站立，stand 关闭）。
- 配置 sha `339f4cad…57eb55` → `9a00a14d…6074914d`；备份 `/etc/robot/feetech-ft5/robotd.toml.bak-20261205-policy-slot`。
- `systemctl restart robotd` 后：`robot.health.healthy=true`、`reason=null`；`robotctl health` rc=0 且打印 `robot healthy`；`policy list` 显示 walk=VelStand、stand=off。
- **可走仍未解**：`policy_enabled=false`、`torque_enabled=false`、`homed=false`、`home_start_guard.ready=false`（max_err 133.5°）、零位仍是样机指纹（contract zero_raw 命中 2176/1372/1599）。`ship_verdict=NOT_SHIPPABLE` 不变。

## 2. 一手依据（不是推断）

1. `kissqy/Microduck-kissqy@0791fcd…` 的 `robotd/src/selftrained_profile.rs::configure()`：
   - `Contract::load(paths.walk)`；`custom_only` 且 `enabled` 时，walk contract 缺失直接返回 Err；
   - 要求 `slot=="walk"`、`control.hz==50`，随后 `deployment::install(&c)` 并 `p.policy.gain = c.firmware_p as u16`。
   - 这解释了为什么 health reason 点名 `seed-v5/deployment-contract.json`：**加载器只看 walk 槽**。
2. 同仓 `deploy/robotd.toml:183-186`：`walk="velstand.onnx"`、`stand="none"`，注释明写 VelStand 零指令即站，老 alpha_stand 是另一套。
3. 同仓 `robotd/src/main.rs:523-545`：custom_only 下无 contract 的可选槽会被置 `none`，walk 不可加载则禁用 policy ⇒ stand 显式写 `none` 是消除 degraded 的正确做法。
4. `deployment.rs:147-161`：`Contract::load` 取同目录 contract+manifest，校验 sha/task；板上 VelStand 目录经 `md_deploy_contract_audit.py` 真跑 `CONTRACT_AUDIT_OK`。
5. **新订正（本轮）**：`duck-control/src/deployment.rs:29-71` 定义 `RuntimeExecutionProfile` 为「separately declared deployment override」；`robotd/src/control.rs` 中 walk 的 `uniform = contract.runtime_execution_profile.map(|p| (p.action_scale,p.head_lowpass,p.legs_lowpass))`，且 `base_scale` / `head_filter` / `legs_filter` 优先取它。⇒ **配置里的 `action_scale=0.7` 对 VelStand walk 不生效**；实际是 runtime profile `1.0 / 0.5 / 0.7`。不要把 0.7 当成安全降幅，也不要为了「对齐」去改它。
6. `deployment_verified=false` 在固件源码中没有任何消费者（全树仅 contract JSON 里出现），它是导出元数据不是运行闸门；真正未闭环的是零位与 HOME。

## 3. 改前→改后实证

| 证据 | 改前 | 改后 |
|---|---|---|
| `robotd-config-baseline.json` | sha 339f…、walk/stand 均 seed-v5 | — |
| `policy-slot-dryrun.json` / `policy-slot-apply.json` | — | `DRY_RUN_OK` / `APPLY_OK`，仅两行变更，sha 9a00… |
| `robotd-restart.json` | healthy=false、reason=`policy unavailable: seed-v5/...` | `RESTART_OK`，healthy=true、reason=null、policy_enabled=false、torque=false |
| `online-probe-pre-repair.json` / `online-probe-post-repair.json` | 15/15 fresh、gate BLOCKED | 仍 15/15 fresh；gate BLOCKED、zero 仍样机 |
| `cli-health-post-repair.json` | — | robotctl rc=0、`robot healthy`、walk=VelStand / stand=off |
| `robotd-toml-files.json` | — | `robotd.toml` 与 `robotd.saved.toml` sha 同为 9a00…（两份一致） |

`md_policy_slot_repair_judge.py` 将以上合并判定：`POLICY_SLOT_REPAIR_PASS`（24 判据），selftest 7/7 含 6 组负对照；改坏 apply/健康/门控/配置哈希/额外改动/模型路径都会变红。统一门禁 §4.21 +17，工具判据 624 → **641**（含 CLI 探针 2 + padd 探针 2+3 自检），全量 `ALL_SELFTESTS_PASS rc=0`。

**附带闭环**：`padd.service` 此前 `status=78/CONFIG`，journal 明确 `robotd 第 3/4 步失败：seed-v5/deployment-contract.json: No such file`——同一根因。robotd 修好后受控 `systemctl restart padd.service`：`ActiveState=active`、`ExecMainStatus=0`，journal `robotd 四步已完成；启动 padd`。证据 `padd-probe.json` / `padd-restart-dryrun.json` / `padd-restart.json`。

## 4. 回滚（已验证路径，未执行）

```
sudo cp -p /etc/robot/feetech-ft5/robotd.toml.bak-20261205-policy-slot /etc/robot/feetech-ft5/robotd.toml
sudo systemctl restart robotd
```
回滚后 healthy 会回到 false（原 reason），这是预期，不是故障。注意 `robotd.saved.toml` 也会随配置同步机制保持一致，回滚后应再核对两份 sha 相同。

## 5. 边界与下一步

- 本轮**没有**做 fold 0x0B 重校零位、没有 `robot.init`、没有 `robot.enable`、没有写任何舵机寄存器。物理上机器人仍卸力。
- 下一步仍需人把鸭子摆成 fold 基准姿 → `md_rezero_fold.py`（13/13）→ 断电 10s 回读 → 回 HOME 看 `max_error_deg≤2.63°` → 五项判据 → 才谈站立/行走。零位不解决，contract 声明的 HOME 不能当本机 HOME。
- 已固化工具：`md_robotd_config_probe_board.py`、`md_policy_slot_repair_board.py`（dry-run/apply + 3 负对照）、`md_robotd_restart_board.py`（safeToRestart 前置 + 2 负对照）、`md_cli_health_probe_board.py`、`md_robotd_saved_probe_board.py`、`md_policy_slot_repair_judge.py`。
- 踩坑：① 板上 TOML 键是带引号的 `"walk" = ...`，正则首版漏匹配，dry-run 真跑暴露后修；② `robotctl health` 输出是 `robot     healthy`（多空格），字面匹配假红，改正则归一；③ `NEW_STAND` 常量漏定义导致 selftest NameError，真跑暴露后修。
