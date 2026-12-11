# 板在线 50Hz 真帧录制 + IMU 一致性判据分辨率门限订正（2026-12-11）

## 结论先行

- 板子 192.168.50.216 **真的在线**：ping 0% 丢包、SSH banner 正常（`SSH-2.0-OpenSSH_10.0p2`，上次离线时 banner 全空）。未改任何 VPN/路由/网络配置。
- 板侧只读探针 `healthy=true`：控制环 50.01Hz（missed=0、last_tick_age=9ms）、15/15 fresh、imu_ready、bus errors=0、电池 85%/7.96V、CPU 41℃ 无节流、`safeToRestart=true`。build=`replica-imu-verify-control.48`，cycle=28266。
- 录到**真 50Hz 原始帧**：751 帧/15s，p50=19.73ms、p95=20.66ms，全帧含 `safety.gravity`(权威)+`imu.gyro`+t。`policy=held`、`limp=true`、`applied=[0,0,0]`、`limited_by=[deadman]`——**静止帧**。
- 🔴 订正一个判据缺陷：`md_imu_gyro_consistency_judge.py` 自加的 `p95≤20ms` 分辨率门限无一手依据（上游 `judge_block.py:86` 只逐帧判 `0.015<dt<0.030`），50Hz 名义周期就是 20ms、jiffy 抖动使 p95 必然略超，把 750/750 全合格的真帧误判为 `UNVERIFIED_RESOLUTION`（该判没判）。改为 `dt∈[15,30]ms 的相邻帧对比例≥95%`，p95 仅保留诊断。
- 订正后真帧结论前进到 `UNVERIFIED_NO_UPRIGHT_WALK`（PASS2/FAIL0/UNVERIFIED1）：分辨率已达标，但静止帧无 `policy=walk && !limp && !fallen` 对，按上游口径不适用——**诚实不假绿**。要真判须让板子处于 walk 非 limp 状态录帧（涉及 torque+intent 写操作，需人扶/拍板，本次未做）。
- 历史 120ms 帧仍 `UNVERIFIED_RESOLUTION`（ratio=0），门禁真判断言不变；自检 10→12（+2 负对照）。`ship_verdict=NOT_SHIPPABLE` 不变。

## 一手依据（订正门限）

`fanhao375/microduck-replica@master tools/radxa/onboard-analysis/judge_block.py`（本地副本 `.upstream/fanhao_judge_block_master.py`，8637B）：
- L86 `dt = c['wall'] - p['wall']`，L86-87 `if not 0.015 < dt < 0.03 or not (up(c) and up(p)): continue`
- L19 `STEP_DEG = 5.0`
- L89 `e = step(p['safety']['gravity'], c['safety']['gravity'], c['imu']['gyro'], dt)`
- **无 p95 统计、无 ≤20ms 门限**——自加门限是本项目此前引入的过度约束。

## 改动清单

| 文件 | 改动 |
|---|---|
| `md_imu_gyro_consistency_judge.py` | `CAPTURE_P95_LIMIT_MS=20.0` → `CAPTURE_IN_RANGE_RATIO=0.95`；分辨率判据改比例口径、p95 仅诊断；自检 +2（jitter p95>20 仍可判 / 半数出区间必红） |
| `selftest_all.sh` | §4.70 断言 10/10→12/12、+11→+13；计数总数 →2060 |
| `tool-registry.json` | imu-gyro-consistency 条目 selftest/口径/note 更新；判据数 2058→2060 |

## 证据

- `.workbuddy/evidence/online-probe-20261211.json`（板侧只读总线探针）
- `.workbuddy/evidence/duck-rec-50hz-20261211.ndjson`（751 帧真 50Hz 原始帧）
- `.workbuddy/evidence/imu-gyro-50hz-real-20261211.json`（订正后真判：UNVERIFIED_NO_UPRIGHT_WALK）
- `docs/.../README` 无新增；门禁 `ALL_SELFTESTS_PASS rc=0`。

## 边界

全程只读订阅 + 离线判据，零 torque/intent/寄存器写、不改板配置、不改网络。未 homed（`home_start_guard.ready=false`、max_err 133.7°），HOME/0x0B 仍需人摆 fold 姿并拍板。真机走路的 IMU 一致性结论仍 BLOCKED。
