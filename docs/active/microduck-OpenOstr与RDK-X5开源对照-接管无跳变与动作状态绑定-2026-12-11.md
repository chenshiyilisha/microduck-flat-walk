# OpenOstr / RDK-X5 / Duckbert 开源对照：接管无跳变与动作状态绑定

日期：2026-12-11 晚（用户「继续查类似的开源机器人项目完善我的项目」）
方式：按用户立规**先把仓库完整拉到本地再挖掘**（`md_gh_fetch.py repo`，codeload），
三个仓分别 445 / 242 / 140 文件落地 `.upstream/`，逐文件读一手源码与失败记录。
全程**零写板、零 intent、零 torque、零物理动作**。

## 1 本轮查了什么

| 仓库 | 规模 | 一手入口 | 与本项目的关系 |
|---|---|---|---|
| `zenhall/OpenOstr` | 445 文件 | `firmware/src/biped_safety.{cpp,h}`、`gyro_bias.cpp`、`lsm6dsv16x.cpp` | 同为 15 关节小鸭、50Hz、LSM6DSV16X，但舵机是 9g EM-2030、主控 ESP32-S3、上位机 USB 会话 |
| `Xiaomiju-x/rdk-x5-microduck` | 242 文件 | `PITFALLS.md`、`neck_prefix_compensation_20260929.py`、`software/imu_diagnostics.py` | RDK X5 复刻，公开失败案例与有限窗口补偿实验，飞特 HD1910 线 |
| `thinking0things/duckbert` | 140 文件 | 6×SG90 + MPU6050 摇摆步态、浏览器校准页 | 低成本不同线，只可借「脚受力决定抬脚」的验证思想 |

## 2 核心发现：`biped_safety` 的接管四件套（思想可借，参数不可搬）

OpenOstrich 的安全层把「上位机接管」当作独立状态转换，一手证据：

- `biped_safety.cpp:170` ARM 时 `target_[j] = Has(active, j) ? pos_[j] : 0;`
  —— 驱动槽目标从**实测位置**起步，不从 HOME 起跳。
- `biped_safety.cpp:87-107` `startup_ramp` 时用 `DriveLo/DriveHi` 把命令范围**扩张半个行程**，
  `drive_out_of_range_mask` 按扩张后的包络检查，ARM 时不会因当前越限而拒绝或被瞬间硬钳。
- `biped_safety.cpp:36-51` `OnHello` 新会话清 `limits_set_`/drive/hold/action 版本，
  但 `kFault` latch **不被新会话洗掉**——新上位机不能继承旧标定，故障也不能被「换个客户端」掩盖。
- `biped_safety.cpp:204-217` 动作必须带 `ref_state_seq` 命中历史帧，且
  `Elapsed(now, ref_t) <= max_action_age_us`（该机 60000us），否则 `kRejectedUnknownRef/kRejectedStale`。
- `biped_safety.cpp:174/330` ARM 时快照 `gravity_at_arm_`，之后用点积与倾角阈值比较，不做 IMU 清零。
- `biped_safety.h:59-70` stall 故障**显式关闭**，理由写在一手注释里：软环站立稳态就偏 3–5°，
  策略超前目标 25–45°，4° 规则会误触发，且曾因此剥过齿轮。这是该机电机的标定事实，不是我方结论。

### 对照我方（诚实分层）

| 主题 | 分层 | 依据 |
|---|---|---|
| 从实测位起步 | **ALREADY** | `main.rs:1730-1742` `homing_target()` 用 `Bringup::Homing{from,...}` 当前位置线性插值 |
| 端点限位钳位 | **ALREADY** | `feetech.rs:1228-1246` `target_raw()` 每 tick 钳到实测 min/max、拒 NaN、拒跨圈 |
| 启动期扩张包络 | **MISSING** | control48 源码无 `startup_ramp`/扩展包络；稳态钳位无条件生效 |
| 首帧跳变 | **MISSING（有真证据）** | 既有审计真值：board_max_error=133.54°；`neck_pitch` 80.47°、`head_pitch` 63.54° 越限；`max_first_frame_clamp_deg=80.47` |
| 新会话不继承旧标定 | **UNVERIFIED** | 我方是单 robotd + intent client，未见该会话语义；Absent≠证据，不编造 |
| 动作绑定观测帧/过期拒收 | **UNVERIFIED** | 板上 intent 面证据只有方法存在性，未给 `ref_state_seq`/age 字段；规划层 B39 的 sha/asof 不是执行层绑定 |
| 60000us / 半行程 / 160 counts / 9g 软环 | **NOT_PORTABLE** | 该机 USB 桥+EM-2030 参数；我方 HD-1910-C001 + feetech_hls 500k + control48 50Hz 总线，照搬必错 |
| latch fault 不被新会话清 | **PORTABLE_IDEA** | 思想正确；我方是否已有等价机制待一手核，不在本轮下结论 |

**真缺口不是推断**：`toggle:true` 经 B22 一手反例已进入 `request_init → set_torque(true) → Homing`，
叠加上面的首帧硬钳，物理后果是头颈先大角度瞬跳（B24 静态重建）。本轮只固化判据，不改固件。

## 3 另外两仓：可取的思想，不重复造判据

- RDK-X5 `PITFALLS.md` §3/§4：同一组 `sent_targets` 才算「同参数」；sim `actual` 是执行器跟随后的
  结果，把它当目标等于二次经过执行器动态。对应我方 B20「obs[34:48] 必须反馈 raw 策略输出」与
  B43「落盘 8Hz ≠ 控制环 50Hz」，**ALREADY**，不重复记功。
  `neck_prefix_compensation_20260929.py` 的 50 帧静止基线中位数、有限 400 帧窗口、
  单向补偿+平滑回位+终点精确回到保存位，是可借鉴的「实验可复现性护栏」；我方 B41
  已判旧帧基线不洁净，真机 walk 帧仍 BLOCKED，本轮不把它的 0.375/4°/1° 当通用参数。
- Duckbert：靠摇摆方向与前脚受力交替抬脚 + 浏览器校准/驾驶页，是 6×SG90 另一条线。
  我方可借鉴的是「有动作≠脚离地」的验证口径，已由 B40 deadman 物理判据覆盖。

## 4 固化交付

- 新判据 `md_arm_takeover_judge.py`：16 项（11 PASS / 2 FAIL / 2 WARN / 1 UNVERIFIED），
  五类一手文件逐字节 sha256 + 逐字锚点核对 **5/5**；真判
  `ARM_TAKEOVER_UNMITIGATED_JUMP`，`ship_verdict=NOT_SHIPPABLE`。
- 负对照 10/10：照搬上游 60ms/半行程参数、抹掉 80.47° 首帧证据、声称物理已验收、
  编造 intent 状态绑定、抹掉源码锚，全部变红。
- 证据 `.workbuddy/evidence/arm-takeover-20261211.json`；门禁新增 §4.77（selftest 10 + 真判 1 = 11）；
  台账新增 `arm-takeover`（32→33 工具），判据总数 2072→**2083**，统一门禁 rc=0。
- 一手仓落 `.upstream/{OpenOstr,rdk-x5-microduck,duckbert}`，未提交进 git 大文件。

## 5 边界

本轮是源码对照 + 既有证据再判，**没有把上游能力当成我方已有**，也**没有把缺口写成已修**。
若要把 `MISSING` 变成已解决，需要：改 control48 固件引入启动期命令包络（用户拍板）、
重跑首帧跳变审计、真机悬空→落地验证；在此之前物理门全关，
`ship_verdict=NOT_SHIPPABLE` 不变。RDK-X5 颈补偿参数与 Duckbert 舵机参数一律不照搬。
