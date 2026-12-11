# 开源对照取长补短：EasyDuck 低电量 / PS5 重连 / ROS2 deadman / CBF-QP

日期：2026-12-05（循环深挖第十轮，用户新增「多查查开源资料，取长补短」）
范围：多源 WebFetch 一手开源文档 + control48 一手源码 + 板级只读探针；**零板写、零意图、零物理动作**。

## 1 查了什么（一手来源与日期）

| 源 | URL | 关键内容 |
|---|---|---|
| EasyDuck 低电量 | github.com/jlckfb/easyduck `docs/zh-CN/low-battery.md` | `[safety] low_battery_sit=true, low_battery_voltage=6.2`；≤6.2V（~10s EMA/~1Hz）→ 提示音抢占 + 坐下（≥2s、腿速<0.15rad/s、角误差<0.15rad 持续0.5s）→ 断力；6s 超时断力不声称坐下成功；断力确认后 >6.6V 持续 3s 才解锁；不自动上力、不关机 |
| EasyDuck 连接设置 | `docs/zh-CN/connection-setup.md` | PS+Create → pair/trust/connect 核对；`easyduck-gamepad-reconnect.timer` 开机重连；手动断开暂停本次开机重连 |
| EasyDuck IMU | `docs/zh-CN/imu-drivers.md` | LSM6DSV16X(0x6B/0x6A) + BNO085(0x4B/0x4A)；model 关联标定；150ms 新鲜度；>30min 连续采样验收 |
| ROS2 teleop_twist_joy | `raw.githubusercontent.com/ros2/teleop_twist_joy/rolling/config/ps5.config.yaml` | PS5：`enable_button=7`(L2)、`enable_turbo_button=5`(L1)；`require_enable_button=true` 默认 → 「按住才动」deadman |
| Acc-CBF-QP | arXiv 2607.14488 | RL 等效力矩 → 加速度空间 QP 投影 → 关节位置/速度/力矩/自碰撞 CBF；H1 400Hz 下 0.348ms；违规 10.04/s→0.80/s（-92%）；限制：QP 可行性前提、完美加速度跟踪假设、有界扰动只保证邻域 |

## 2 对照结论（分层，不可混同）

| 主题 | 分类 | 依据 |
|---|---|---|
| 低电量坐下断力-核心 | **SAME** | control48 `model.rs:122 BATTERY_EMPTY_V=6.6`、`main.rs:2973` 坐下断力序列、EMA ~10s；与 EasyDuck 同源同机制，无需重复造 |
| 低电量坐下断力-板级启用 | **DISABLED** | 板证 `[safety] limp_fall=false, battery_empty_shutdown=false`（本报告 1 号坑：板上 toml 用 `["safety"]` 带引号键，正则须兼容） |
| 6.2V 早触发 + 6.6V/3s 恢复滞回 | **MISSING** | EasyDuck 的 `low_battery_sit` / 触发电压 / 恢复计时是其独有增强；control48 只有单一 6.6V empty 门 |
| PS5 开机自动重连 timer | **MISSING** | 板证无 gamepad reconnect timer，只有 padd.service（FAILED）；但需 BLE 配对物理前提 |
| IMU 多型号 LSM/BNO | **N/A** | 板上 bus IMU 已闭环（B19）、无 0x6B（B6 硬件缺）；型号扩展属硬件不属代码差距 |
| deadman 按住才动 | **SAME** | ROS2 `require_enable_button` 与 padd Select-release-stop 语义不同但都实现了 deadman |
| 加速度级 CBF-QP 安全滤波 | **ENHANCEMENT** | control48 有 `target_raw` clamp + `validate` + Safety 唯一写句柄，无 CBF-QP；物理门未开时不适用 |

**关键诚实点**：一开始以为「我们缺低电量保护」，读 control48 一手后订正为「核心机制已有、板级显式关闭、EasyDuck 另有两项增强」。这正是「取长补短」必须分层的原因——把已有当缺失会误导，把缺失当已有会假绿。

## 3 板现状（本轮只读复探，比 PS5 轮更差）

- `robot.health`：`healthy=false`、`degraded=true`、`control_loop.ticks=0`、
  `bus.startup_failures=5594`（PS5 轮 5514，仍在累加）、15 个 ID 全 missing。
- padd.service 仍 FAILED。总线**完全掉线**，不是偶发 timeout。
- 判定器新增一致性守卫 `board_health_consistent`：`unhealthy` 与 `bus_all_15_missing` 必须同真同假，
  堵住本轮自身发现的一处变量名反写（曾输出 `healthy=true` + 15 ID 全缺的矛盾读数）。

## 4 固化交付

- 板侧只读探针 `md_opensource_gap_probe_board.py`（低电量/重连/IMU/health 现状）。
- 判定器 `md_opensource_gap_judge.py`：10 真判据（4 源码不变量 + 3 板证 + taxonomy + health 一致性 + 配置文档），
  selftest 5/5（4 负对照：删常量 / 删 shutdown 门 / toml 读失败 / safety 段解析失败全红）。
- 证据 `opensource-gap-probe.json`、`opensource-gap-audit.json`：
  `OPENSOURCE_GAP_AUDIT_OK`，10 PASS / 0 FAIL，五类 gap 齐全。
- 门禁 §4.34（selftest 5 + 真证据 10 = 15 判据），判据 997→**1012**，全量
  `ALL_SELFTESTS_PASS`，`GATE_RC=0`。

## 5 边界与下一步

- 本轮纯离线源码对照 + 只读探针；**未改板、未启用 `battery_empty_shutdown`、未配对手柄、未发任何写意图**。
- MISSING / DISABLED 项若要落地，均需用户拍板 + 物理前提：①总线恢复（当前全掉线）；
  ②低电量滞回需改板级配置并做坐下真机验收；③PS5 重连需先配对。
- `ship_verdict=NOT_SHIPPABLE` 不因本轮局部 PASS 改变。
