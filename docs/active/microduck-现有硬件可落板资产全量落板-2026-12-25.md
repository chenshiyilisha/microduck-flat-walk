# 现有硬件可落板资产全量落板（2026-12-25 板端实证）

_用户诉求：「把能落板的都落板」。以现有 RK3566 / 963Mi RAM 硬件为准，零硬件改动、零 intent、零物理动作、`autonomous=false`、`ship_verdict=NOT_SHIPPABLE`。_

## 0. 先纠口径（错误 159）

上一轮清单 `microduck-现有硬件可刷板具身智能清单-2026-12-25.md` 把「离线语音意图」列为待刷能力，实际 12-19 已落板完整 sherpa-onnx KWS dry_run 链路（`/opt/robot/kws/md-kws-worker` sha `845c3bf7…`、`keywords-l3.txt` 6 词、`kwsd.service`、`l3repo` 五依赖、`surface-gate.json` 真实读数）；当时只是 `kwsd`/`kws-worker` 处于 `disabled`。**「已落板 / 已启用 / 待标定」必须分三态计**，不能把 `disabled` 当作「未落板」。

## 1. 本轮真正上板并跑通的两项

### 1.1 L3 KWS 离线语音 dry_run 链路（从 disabled → active + 端到端打通）

| 环节 | 结果 |
|---|---|
| 真实门刷新 | `l3_surface_gate_probe_board.py` 只读采集 `robot.health` / `robot.busStatus` / `robot.policies` + 26 帧 `robotctl monitor` → `SURFACE_GATE_REAL_WRITTEN`（`safe_to_actuate=false` / `homed=false` / `torque_enabled=false` / `policy_enabled=false`） |
| 服务启用 | `kwsd.service` + `kws-worker.service` 均 `enabled` + `active`；`kws-worker` live dsnoop `aic3104` 与 `md-perception-ring --mic` 共存 |
| 授权部署链 | `l3_flash_host.py deploy` → `L3_DEPLOY_OK`（备份 `/home/radxa/l3-kws-preflash-20261225-211217.tar.gz`）；`l3_surface_gate_host.py` → `probe=SURFACE_GATE_REAL_WRITTEN`、`verify=L3_DRYRUN_LINK_OK` |
| 真 socket 端到端 | 以 worker 同用户 `radxa`（非 sudo root）向 `/run/kwsd/kws.sock` 注入 `KWS_HIT/走` → `KWSD_DRAFT_SAFE`，写证据到 `/tmp/l3-kwsd-consumer-draft-20261219.json`，`robotd` journal 零 intent 行 |
| 安全边界 | `ExecStart` 无 `--send-intent`；`surface-gate.json` 顶层与 `gate_after_probe` 6 字段严格一致（不放宽任何门）；真人命中 / 词表阈值 / 误唤醒率仍 `UNVERIFIED` |

落板过程中暴露并修复 4 个真缺陷（错误 160–163，详见复盘）：
- **160**：worker `User=radxa` 不在 `kwsd` 组，写不了 `0660 kwsd:kwsd` socket；`usermod -aG kwsd radxa` 后 `/proc/<pid>/status Groups` 含 `982`。
- **161**：`kwsd_consumer.py --listen` 把 `surface-gate.json` 原样传给 `bridge.run_stream` 触发 `KeyError: safe_to_actuate`；12-19 的 `l3_verify_board.py` 用 `gate_from_surface()` 展开掩盖了真路径。修法：门顶层镜像 `gate_after_probe` 6 字段 + 消费者加 `load_surface_gate()`（自检 15/15、草案判据 55/55）。
- **162**：`ProtectSystem=strict` 下消费者写 `/opt` 证据触发 EROFS；默认 `--out` 与 unit ExecStart 均改指 `/tmp`。
- **163**：板端已登记关键路径对 root 直写拒（`install`/`cat >`/`sed -i` 均 `Permission denied`），必须走既有授权部署链。
- 另：备份 `tar czf` 在 worker 占满单核时 >120s 超时，已停 worker 并把部署超时放宽到 600/700s。

### 1.2 ToF 8×8 只读避障判决探针 v2

- 部署 `/usr/local/lib/md-perception-ring/md_tof_avoidance_probe_v2.py`（sha `3d19dae5…`，644 root:root），自检 **8/8 ALL_PASS**。
- 板端实跑 `--probe --frames 8` → `TOF_AVOIDANCE_PROBE_V2_OK`：`STATUS_VALID=(5,9)`（非旧版错误的 0）、本地到达时间 `recv_ns` 判新鲜度 500ms、8 帧真实 ToF 全部 `status=5` 共 64 格有效、判决 8×`AVOID`（`NEAR_MM=300` / `FLOOR_BAND=2` 为工程初值，须现场标定）。
- 纯只读订阅 `/run/tofd/tof.sock`，零 intent / 零 torque / 零物理。

## 2. 已经刷上板、无需重复落板

`/opt/robot/detector/current/duck_detect.rknn`（3.85MB NPU 检测 + 10.5MB ONNX 兜底，2Hz 热限）、5 感官环 `md-perception-ring.service`、15Hz plan-only `md-perception-intent.service`、四源统一安全守护 `md-safety-guard.service`、黑匣子 `md-power-blackbox.service`、防变砖网 `md-boot-check`（`golden=4d318e58`、live `35dea892`、NRestarts=0）、`probe_sit_backfall_id30.py`（6 门收敛到仅 `NO_APPROVED_SITSTAND_SHA`）、L1/L2/L3 分层契约与 WorkBuddy gateway。

## 3. 明确不能落板 / 不能启用的（诚实边界）

| 项 | 原因 |
|---|---|
| L2 1343D ToF 导航 ONNX 权重 | `md_tof_nav_onnx.py` 管线已就位但明确「NO policy weights shipped / synthetic ONNX only for selftest」；缺按本板 65D walker 训练的真实权重，禁止合成权重冒充策略 |
| 65D/15D 定版运动策略 ONNX | 排队训练中：C 项 S3v10（21:17 ETA 1h29m）→ D 项 S4f → S4g；且 HD-1910 `kp_fw=8.0`/15 关节，官方/社区权重不可直接刷 |
| KWS 真发 intent / `autonomous` / 物理动作 | 硬边界 `NOT_SHIPPABLE`；`surface-gate` 全关；语音物理动作另需二次确认与 `state.policy` 状态回读 |
| 真人语音唤醒标定 | 词表阈值 `0.30–0.40` 为工程初值，真人命中 / 误唤醒率 `UNVERIFIED`，须真人喊话现场 SOP（用户硬件动不了，不强行推进） |
| PS5 配对 / App 活体 | 需人工按键 |

## 4. 板端影响核查

落板前后 8 个在役服务（`robotd`/`tofd`/`padd`/`mediad`/`md-perception-ring`/`md-perception-intent`/`md-safety-guard`/`md-power-blackbox`）全 `active` 且完全一致；`/etc/robot/robotd.toml` 与 `/opt/robot/daemon/current` sha 不变；防变砖网 `ok=true`；板端 7.67V、守护 `IDLE`、`posture=Seated`；`autonomous=false`、`ship_verdict=NOT_SHIPPABLE` 不变。

证据：`.workbuddy/evidence/l3-bringup-and-tof-20261225.json`、`.workbuddy/evidence/l3-flash-deploy-20261219.json`、`.workbuddy/evidence/l3-surface-gate-real-20261219.json`、`.workbuddy/evidence/l3-flash-draft-audit-20261219.json`。
