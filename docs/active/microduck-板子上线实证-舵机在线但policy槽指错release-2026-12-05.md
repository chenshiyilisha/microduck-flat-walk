# 板子上线实证：舵机总线在线，但 policy 槽指向错误 release（2026-12-05）

_状态：全程只读，未改板/配置/寄存器/policy 文件、未停服务、未启 policy。_
_触发：用户告知"板子上线了"，按项目铁律先上板只读实证，不预设舵机已接。_

## 1. 一句话结论

**舵机硬件瓶颈确实解除了**（15/15 关节 fresh、8.0–8.1V、无 missing），但
`robot.health.healthy=false` 的根因**不是舵机**，而是 **robotd.toml 的 `walk`/`stand` 槽指向了
没有 `deployment-contract.json` 的老 schema-2 策略集 `seed-v5`**；板上其实有 7 个带完整 v1 contract
的 control48 policy 目录（含 VelStand），却没被这两个槽位引用。
**"舵机上线" ≠ "可启 policy" ≠ "零位已本机校准"** —— 三件事必须分开判。

## 2. 只读证据链（全部落 `.workbuddy/evidence/rpc-capability-20261204/`）

| 证据 | 抓法 | 关键事实 |
|---|---|---|
| `online-probe.json` | `md_online_probe_board.py` 经通用 runner | busStatus/health/model/safeToRestart 只读 RPC |
| `policy-releases-probe.json` | `md_policy_releases_probe_board.py` | `/opt/robot/policies/releases/seed-v5` 有 11 onnx + manifest.json，**无 contract** |
| `policy-manifest-read.json` | `md_policy_manifest_read_board.py` | seed-v5 manifest 是 `schema_version:2` 多策略集，无 `onnx_sha256`/`task` 顶层字段、`servos:xl330` |
| `policy-dirs-probe.json` | `md_policy_dirs_probe_board.py` | `/opt/robot/feetech-ft5-r5/models/<sha>/` **7/7 带 v1 contract**，含 VelStand `1cbf8730…` |
| `velstand-contract-read.json` | `md_velstand_contract_read_board.py` | VelStand contract 绑定核验 + zero_raw 指纹 |
| `velstand-contract-full.json` | `md_dump_json_board.py --args '<path> label'` | 板上完整 contract 原文（486KB，供审计器真跑） |

## 3. 舵机上线实证（`online-probe.json`）

- `native.all_joints_fresh=true`、15/15 `feedback_fresh=true`、`consecutive_missing=0`、
  `stale_joint_ids=[]`、电压 7.9–8.1V（`nominal_voltage=7.4`）、temp 19–20℃。
- `imu_ready=true`、`imu_mount_verified=true`、`imu_source=bus`、`imu_bus.board=imu_to_dxl`。
- `control_loop` 49.99Hz、`bus.consecutive_errors=0`。
- 结论：**不再是 12-04 的"15 ID reg40 全超时"**。硬件瓶颈解除。

## 4. 三条 gate 仍然 BLOCKED（诚实边界）

1. **`healthy=false`**：`reason = policy unavailable:
   /opt/robot/policies/releases/seed-v5/deployment-contract.json: No such file or directory (os error 2)`。
   robotd.toml `[policy]` 里 `walk`/`stand` = `seed-v5/alpha_stand.onnx`。
2. **`home_start_guard.ready=false`**：`max_joint_error_deg=133.54`、`tilt_deg=1.29`、`homed=false`。
   `torque_enabled=false`（卸力安全态）。`safeToRestart.safe=true`。
3. **零位是样机值**：VelStand contract `hardware_calibration.data.joints[].zero_raw` 命中
   样机指纹 `{2281,2176,1372,1599}` 中的 3 个（2176/1372/1599）；当前物理 `position_raw`
   与 contract zero_raw **15/15 偏差 >10**（最大 neck_pitch −1763、head_pitch −1441）。
   ⇒ `deployment_verified=false` 名副其实，contract 声明的零位**不可当作本机物理零位**。

## 5. 根因：固件代 ≠ release 代（一手订正）

一手 `control48-source-.../firmware/duck-control/src/deployment.rs:148-161`：
`Contract::load(path)` 取 `path.parent()`，读同目录 `deployment-contract.json` + `manifest.json`，
并要求 `manifest.onnx_sha256 == sha256(onnx)` 且 `manifest.task == contract.task`。

- `seed-v5/manifest.json` 是 `schema_version:2` 的**多策略集**清单（11 个 policy），
  **没有** `onnx_sha256`/`task` 顶层字段、`servos:xl330` —— 它是老的 pollen-v0.15.1 打包格式，
  不是 `Contract::load()` 期望的单模型 export manifest。
- 板上 robotd build 是 `replica-imu-verify-control.48`，用 control48 加载器去读老 schema-2 release，
  必然 `No such file or directory`。
- 这是"上游有≠板上有"的新变体：**固件代 ≠ release 代**。类似 12-04 扫码的 api_version 37/40 错配。

## 6. VelStand 是自洽的合规 contract（审计实证）

`/opt/robot/feetech-ft5-r5/models/1cbf8730eadd75a5704332c9f3c10f60/`：
- manifest `onnx_sha256 == sha256(policy.onnx)`（true）、`task` 一致、`servos:hd1910`、`model_api:1`、`obs_len:61`/`action_len:14`。
- contract `schema=microduck-deployment-contract/v1`、`slot=walk`、`control_hz=50`、
  `target_firmware.version=0.15.1` rev `1fa8438…`（与板 build 同源）、
  `hardware_adapter_required="HD1910 + 本机IMU；官方XL330驱动不能直接驱动本机"`。
- 板上完整 contract 经已固化工具 `md_deploy_contract_audit.py` 真跑 ⇒ **`CONTRACT_AUDIT_OK`**。
- ⇒ 问题**不在 contract**，在 walk/stand 槽位指错目录。

## 7. 修复方案（未执行，需用户拍板）

**候选（中等风险，可回滚）**：把 robotd.toml `[policy]` 的 `walk`/`stand` 从
`seed-v5/alpha_stand.onnx` 改指 VelStand `1cbf8730…/policy.onnx`（其 contract 自带 slot=walk、HD1910 适配）。
- 回滚：改回原路径 + `systemctl restart robotd`。
- 前置仍需：① 人摆好折叠姿做 fold 0x0B 重校零位（解决"样机零位"）；② 再回 HOME、验五项。
- **不做**：本轮未改 toml、未重启 robotd、未启任何 policy。改指向只解决 `healthy=false`，
  不等于能站/能走；`deployment_verified=false` 仍是硬边界。

## 8. 固化产物

- 板侧只读探针：`md_online_probe_board.py`（selftest 9/9）、`md_policy_releases_probe_board.py`、
  `md_policy_manifest_read_board.py`、`md_policy_dirs_probe_board.py`、`md_velstand_contract_read_board.py`、
  通用 `md_dump_json_board.py`。
- 判定器 `md_online_state_judge.py`：区分 SERVO_BUS_ONLINE / POLICY_GATE_READY / ZERO_FINGERPRINT_SAMPLE
  三个维度，selftest 9/9（6 负对照），真证据判定 `SERVO_BUS_ONLINE` + gate `BLOCKED` + zero `SAMPLE`，
  点名 health_reason，**不把上线误判成可走**。
- 统一门禁新增 §4.20（9 自检 + 真证据 + 2 篡改 = 12 判据），判据 **612 → 624**，全量 rc=0。
- 踩坑：Git Bash 下 `--args` 传 `/opt/...` 被 MSYS 路径转换 mangling（`D:/Program Files/Git/opt/...`），
  需 `MSYS2_ARG_CONV_EXCL='*'` 绕过；板侧探针补 `import sys`。

## 9. 边界

- 全程**只读**：未改 toml/寄存器/配置/policy 文件，未停服务、未启 policy、未 sudo 写。
- 舵机上线是硬件事实；但 HOME/五项/站立/行走仍 BLOCKED（零位样机值 + 未回 HOME + policy 槽指错）。
- `ship_verdict=NOT_SHIPPABLE` **不变**。
