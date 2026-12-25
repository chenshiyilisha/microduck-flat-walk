# B 项 sitstand 定版 SHA 预注册签发门（2026-12-25）

## 结论

B 项门禁此前卡在 `NO_APPROVED_SITSTAND_SHA / SITSTAND_NOT_IN_SERVICE`，但「approved SHA 从哪来」没有可复现判据。现新增 `md_sitstand_approval.py`（12/12 自检），把 G5 同仪器指标、ONNX 维度、板端在役 SHA 与 `autonomous=off` 固化为 fail-closed 签发链。

**当前无任何 sitstand 策略可签发**：用最新 S4e ONNX（`official_s4_sitstand_65d_hd1910_5998.onnx`，sha16 `977333cdb65b89d1`）配同仪器 G5 日志实跑，唯一拒绝原因 `rise_standing_at_end=0.0 >= 70 (gate >= 70)`，输出 `NOT_APPROVED / approved_sha=null`。这与在役 `65d-43e1d3ea2418189e`（rise 0%）一致，说明 A/B 卡点并非缺 SHA 填写，而是策略尚未训出 rise 能力。

## 预注册 6 项 G5 物理门（在看任何 S4f 结果前固定）

| 门 | 阈值 | S4e 实测（g5_bench_s4e_sitstand.log） |
|---|---|---|
| `sit seated at end %` | ≥ 90 | 93 |
| `sit fell %` | ≤ 10 | 9 |
| `rise standing at end %` | ≥ 70 | **0（绑定门）** |
| `rise fell %` | ≤ 5 | 0 |
| `head_stand fell %` | ≤ 5 | 1 |
| `tip recovered (tilt < 20 at end) %` | ≥ 80 | 87 |

另加三条结构/在役门：ONNX I/O 必须严格 `[1, 65] → [1, 15]`（HD-1910 原生 65D obs / 15D action，排除 14 关节 replica 错配）；`--board-check` 时候选 sha256 前 16 位必须出现在 `/etc/robot/feetech-ft5/robotd.toml` 的 `sitstand` 槽；`robotctl autonomous` 必须为 `off`。全部满足才输出 `approved_sha` 与 `probe_sit_backfall_id30.py --check-gate --sitstand-model <sha>` 调用命令。

## 一手依据

- 板端 `robotd.toml:14`：`"sitstand" = "/opt/robot/feetech-ft5-r5/models/65d-43e1d3ea2418189e/policy.onnx"`；`robotctl autonomous` = `the duck on its own is off`。
- `probe_sit_backfall_id30.py:173-204`：`check_gate(approved_sha)` 检查 `NOT_UPRIGHT / ID30_FIELDS_MISSING / HEAD_IMU_GZ_UNAVAILABLE / NO_APPROVED_SITSTAND_SHA / SITSTAND_NOT_IN_SERVICE / AUTONOMOUS_NOT_OFF`；`run()` 在 `tipped` 时立即 `robot.enable off + robot.relax` 回滚。
- `sitstand_bench.py` 同仪器 256 env G5 表格格式；S4e 的 `rise max tilt deg p50/p90 = 32.2/33.9`，与 D 项 `posture_stillness` 倾角门同一病灶。

## 接入顺序

1. C 项 S3v10 释放 GPU → D 项 S4f 唯一变量训练 + 同仪器 G5；
2. 若 `rise standing at end % ≥ 70` 且 6 门全过，将定版 ONNX 上板并核对 `robotd.toml` sha16；
3. `md_sitstand_approval.py --candidate ... --g5-log ... --board-check` 签发 `approved_sha`；
4. `probe_sit_backfall_id30.py --check-gate --sitstand-model <sha>` → `--run N`，完成坐后倒 v3 探针与起身 N≥10。

## 换电池后板端补充取证

- 20:37 电压 `8.0585V / 90.87%` → 20:41:47 `7.9537V / 84.6%`；守护 `IDLE / warnings=[] / healthy=true / throttle_level=0`，`md-low-battery-sit` 无条目。
- 板端进程 `ELAPSED ≈ 05:29`（robotd/dbus-daemon/configd），说明换电池触发了一次上电重启；此前将 `md-low-battery-sit` 无记录解读为「守护未触发」需以此为准，不能据此推断低电守护路径失效。
- `autonomous=false`、`ship_verdict=NOT_SHIPPABLE` 不变；本工具零 RPC 写、零上板改动。
