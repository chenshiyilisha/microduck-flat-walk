# B/G 项板端只读门禁收敛（2026-12-25 20:47–20:52）

## 结论

「等训练」之外仍有可推进项：B 项探针的 4 条只读前置与 G 项 `gate_ok` 的 9 条一手条件，不依赖上力、不依赖 GPU，现已全部在板端量化收敛，并补上了此前漏掉的板端探针脚本部署。

## B 项：坐后倒 ID30 v3 探针

**新发现**：`probe_sit_backfall_id30.py` 此前并不在板端（`find /` 为空），而本地 Windows 因无 `AF_UNIX` 无法直接运行。现已部署至 `/usr/local/lib/md-perception-ring/probe_sit_backfall_id30.py`，sha256 `fa31d1415c5322f36b43f2500faab8d959ae5717fa5b55ea79c07951a2eb56ed` 与本地逐位一致；板端 `--selftest` **11/11 ALL_PASS**。

板端 `--check-gate` 实测（20:51）：

| 条件 | 实测 | 结果 |
|---|---|---|
| `tilt <= 25°` | 17.08°（`home_start_guard.ready=false`） | 通过 |
| ID30 五字段齐全 | `goal_raw=348 / position_raw=348 / load_raw=0 / goal_rad=position_rad=-2.607767`，`gap_raw=0`，`name=neck_pitch` | 通过 |
| `head_imu.stream` 真实 gz | `0.8313`（非 `busStatus.imu` 的恒 null/-1） | 通过 |
| `autonomous=off` | `the duck on its own is off` | 通过 |
| 在役 sitstand | `65d-43e1d3ea2418189e`（rise 0%） | `NO_APPROVED_SITSTAND_SHA` |

**6 条门禁收敛到仅剩 1 条 `NO_APPROVED_SITSTAND_SHA`**，由 `md_sitstand_approval.py` 签发门 + S4g 训练接管。注意 `busStatus.sitting=false` 与离线 `posture::classify=Seated` 属两套口径，探针门不依赖 `sitting` 字段。

## G 项：ToF 物理执行闭环

板端 `--plan-only` 为 10Hz 常驻循环（非一次性命令，45s 超时属预期），改用 1.5s 单次 `robot.state` 订阅 + 板端自身 `md_perception_decision_bridge.gate_ok` 纯函数取证：

- `normalized`：`autonomous=null / policy_enabled=true / homed=false / sitting=false / fallen=false / move_source=null / move_limited_by=["deadman"] / policy="held" / mode="walk"`。
- `gate_ok=false`，排除未采样的 `ring_*` 后**仅剩 `autonomous=false` 与 `homed=false`**；`fallen_unknown_or_true`、`pad_driving`、`head_imu_MOUNT_uncalibrated`（错误 119 的修正与 MOUNT 校准）均未触发。
- `autonomous=false` 是 `NOT_SHIPPABLE` 硬边界，永不放开；`homed=false` 与 A 项同源，须等 HD-1910 sitstand 定版上板。

## 固化与边界

- 新增 `md_board_gate_preflight.py`（7/7 自检，toolbox `board-gate-preflight`）：一键复现 B `--check-gate` + G `gate_ok` 并核验板端探针 sha256；零 RPC 写、零 `--run`、零板端文件改动。
- `md_unclosed_audit.py` B/G 项 blocker/close/cmd 同步更新；证据 `board_gate_preflight.json`。
- 板端电压与守护、训练排队不变；`autonomous=false` / `ship_verdict=NOT_SHIPPABLE` 不变。
