# 板在线低风险写板：journald 持久化 + 探针 bug 修复（2026-12-06）

## 背景与授权边界

用户："板子在线了，继续深入研究，完善和优化，该写板的写板"。
确认授权档位：**仅低风险软件项**——不碰舵机寄存器、不发 intent、不做 0x0B/HOME。
全程零 intent、零 torque、零 policy 改动。

## 板级只读实况（写板前）

| 事实 | 值 | 来源 |
|---|---|---|
| SSH | TCP 22 OPEN（0.10s） | 本地 socket 探测 |
| 总线 | 15/15 fresh、50.02Hz、8.03–8.05V、bus errors=0 | `online-probe-live-20261206.json` |
| IMU | ready + mount_verified | 同上 |
| 门控 | policy/homed/torque 全 false；home_start_guard.ready=false | 同上 |
| 健康 | healthy=true；safeToRestart.safe=true | 同上 |
| 服务 | 7 服务全 active（含此前 FAILED 的 padd） | `system-health-live-20261206.json` |
| 瞬时抖动 | 11:16:46 一条 Sync Read 超时（IDs 20/23/24 consecutive=1） | journal |
| 0x0B 前置 | 电压/fresh/imu/torque 关/备份齐全；**黑匣子服务缺** | `rezero-preflight-live-20261206.json` |

结论：总线真实在线且稳定，但物理门全关；0x0B/HOME 需人摆 fold 姿，本轮不做。

## 修复的两个真 bug（既有）

1. `md_blackbox_probe_board.py`：`run()` 不接受 `timeout` 但 `scripts` 调用处传了 `timeout=60`，导致探针崩溃、`RUNNER_NO_JSON`。已加 `timeout` 参数（默认 20）并加 `--selftest-timeout` 守卫生效。
2. 实锤黑匣子不可直接 enable：`duck-rec.service` / `duck-journal.service` 在板上 `LoadState=not-found`，`duck_rec.py`/`duck_journal.py` 均不存在。可行性判定"需适配 radxa 用户/路径后安装"得到板证确认。本轮不安装（超出授权）。

## 唯一真实写板：journald 持久化

**问题**：板上已显式 `Storage=persistent`（`/etc/systemd/journald.conf.d/10-robot.conf:26`），但 `/var/log/journal` 目录不存在，日志实际写在 `/run/log/journal`（内存），掉电即丢——黑匣子的证据链前置存在缺口。

**一手依据**：
- `journald.conf(5)`：`persistent` 数据写到 `/var/log/journal`（"created if needed"）；journald 初始用 volatile，直到 `journalctl --flush`（或 SIGUSR1）才切到 persistent。
- `systemd-tmpfiles(1)`：`--create` 设置 `z` 条目的 owner/mode；板上 `/usr/lib/tmpfiles.d/systemd.conf:26`：`z /var/log/journal 2755 root systemd-journal - -`。

**前置确认**（`journald-persist-probe-20261206.json`）：磁盘 55G 可用、`systemd-journal` 组含 radxa、flush 服务 active、tmpfiles 规则存在、`--dry-run` 空操作。

**执行**（幂等三步，全在白名单内，默认 dry-run、`--apply` 才写）：
```
mkdir -p /var/log/journal
systemd-tmpfiles --create --prefix /var/log/journal
journalctl --flush
```

**回读**（`journald-persist-applied-20261206.json`）：
- `result=JOURNALD_PERSIST_ENABLED`，三步 rc 全 0
- `/var/log/journal`：`drwxr-sr-x+ 2755 root systemd-journal`
- 4 个 `.journal` 文件已落盘（含 `system.journal`）
- 回滚命令已记录：`journalctl --vacuum-files=0 && rmdir /var/log/journal`，但**不自动删除证据**（需用户拍板）

影响：日志从"掉电即丢"变为"持久化"，补上 0x0B 写前的证据链前置（但黑匣子服务仍未安装）。

## 固化产物与门禁

| 产物 | 作用 | 自检 |
|---|---|---|
| `md_journald_persist_probe_board.py` | 板侧只读前置探针 | selftest 9 / 负对照 4 |
| `md_journald_persist_apply_board.py` | 受控应用（dry-run 默认、白名单、前置不满足 REFUSE） | selftest 9 / 负对照 5 |
| `md_journald_persist_judge.py` | 离线判定写板真证据 | 15 真判据 / selftest 5 / 负对照 4 |
| CLI 白名单 `journald-persist` | `--run journald-persist` 真跑 | `JOURNALD_PERSIST_OK PASS 15 FAIL 0` |

- 证据校验：`AUDIT_CLI_CONTRACT_OK PASS 110 FAIL 0`（CLI 自检 20 + 15 审计 ×6）
- 门禁：新增 §4.42（+20）、§4.40 由 +124 改 +130；全量 **1277 → 1303** 判据，`ALL_SELFTESTS_PASS`，`GATE_RC=0`
- Skill：`microduck-audit-cli`（15 项白名单）与 `opensource-contrast-audit` 均 `Skill is valid!`

## AI 控制面校核（未改动）

`--ai-context`（v2，离线诚实标注 `ground=offline_evidence`、`asof=2026-12-05`）输出与今日纯只读板证完全一致：fresh=true、policy/homed/torque=false、healthy=true、gate_ok=false、`next` 不含"wait bus fresh"。快照结论仍有效，但其离线来源标注保持不变——**未**新增"实时板况"子命令，避免给 AI 造成"板实况可实时查"的错觉；物理门仍需独立安全层 + 硬件 E-Stop + 0x0B 重校 + HOME + 五项后另行拍板。

## 边界与未闭环

- 物理门全关不变，`ship_verdict=NOT_SHIPPABLE`。
- 未安装黑匣子服务（需用户拍板适配 radxa 用户/路径）；0x0B 重校 + HOME + 五项需人摆 fold 姿。
- ToF 带盖、摆码解码、0x6B IMU 模块、家庭防火墙 A、硬件 E-Stop / watchdog / bootcount 跨 reset 仍未闭环。
- 瞬时 Sync Read 超时需持续观察（本轮单次 consecutive=1，非持续掉线）。
