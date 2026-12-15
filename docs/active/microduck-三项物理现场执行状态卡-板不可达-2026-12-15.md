# MicroDuck 三项物理动作 · 现场执行状态卡（2026-12-15）

> 用途：用户到场 + 板在线时，按本卡判定"现在能不能做、先做哪个、按什么顺序、用哪套工具"。
> 本卡只做**状态汇总与导航**；具体命令/回滚/前置门禁以引用的既有执行单为 SSOT，不在此重写。
> 本轮（2026-12-15）已做一手定端：板不可达、零写板；`ship_verdict=NOT_SHIPPABLE`。

## 0. 当前状态（一手，2026-12-15 13:5x）

| 检查 | 结果 | 一手依据 |
|---|---|---|
| 设备端可达性 | **不可达** | 192.168.50.216 的 22/80/443/55555 端口全部 TCP CONNECT_OK 但 banner 全空（透明 ACCEPT）；SSH 握手 `Error reading SSH protocol banner / WinError 10054` 被重置；本机对照端口 59999 正确拒绝(10035)⇒排除本机栈问题，是中间链路透明放行不转发 |
| ICMP ping | 100% 丢包 | `ping -n 2` 两发两丢 |
| GPU | 已恢复 | RTX 4070 Laptop 8GB，220MiB/0%，无 12-14 的 `GPU is lost`；已用于后台对称性重训 |
| torque / homed / 零位 | 未变（沿用 12-12 实测） | `homed=false`、torque off、样机零位指纹 2281/2176/1372/1599——**板不可达，本轮无法复测**，恢复后须先只读复核 |

**结论：三项物理动作当前全部 BLOCKED（设备端不可达），不是授权问题。**

## 1. 恢复条件（三项通用硬门禁）

1. 板重新在线：SSH 握手能拿到真实 banner（非全空）+ 指纹锚命中 `SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s`。
2. 只读体检：`robotctl health` 的 `healthy=true`、50Hz、imu_ready、电压读数一手复核（健康 rc=5=degraded JSON 非 CLI 失败）。
3. 现场安全：防滑平面、**人在旁手扶**（上力/走路项）、随时可 `robot enable --off`；低压项必须在无人扶机静止态做。
4. 口令一次性：只经 `MD_SSH_PASS` 环境变量传入，脚本 pop 后清除，不进 argv/日志/文件/git。

## 2. 强制顺序（不可颠倒）

```
[3] 0x0B 零位重校  →  [2] 走路非 limp 录帧  →  [1] 低压听感（可独立，随时）
```

- **先重校零位**：当前仍是样机指纹，错误零位下站姿/走路姿态无意义且更易摔。
- 低压听感可独立，但必须在静止无人扶机态降压（≤7.00V）。

## 3. 三项各自的 SSOT 执行单（现场直接照此做）

| 项 | 执行单 | 关键前置 / 坑 |
|---|---|---|
| ③ 0x0B 零位重校 | `docs/active/microduck-重校零位上板执行单-2026-12-02.md` + `microduck-三项物理闭环现场执行单-2026-12-12.md` §4 | 备份→停 robotd→摆官方折叠姿态→逐颗 0x0B→**断电≥10s 回读（会断 SSH，须现场本地执行）**；reg31/42/46 符号-幅值非补码；回滚时 torque=0 保持关、torque=None 拒绝上力、上力前 goal 对准当前读数 |
| ② 走路非 limp 录帧 | `microduck-三项物理闭环现场执行单-2026-12-12.md` §5 | 零位已重校 + 电压≥7.2V + 人在旁扶机；CLI 无速度命令，需**人推手柄摇杆**给速度；用 `duck_rec_walk.py`（补了 odom/gyro/head），`md_upright_walk_judge.py` 判 UPRIGHT_WALK |
| ① 低压听感触发 | `microduck-三项物理闭环现场执行单-2026-12-12.md` §6 | 静止无人扶机态降压≤7.00V；`md_lowbat_trigger_probe_board.py` 阈值 7.00/7.16/60s 从 model 常量派生；此前板 20s 空闲真判 `NOT_TRIGGERED`（7.96–8.06V） |
| 附：头部跟随 / 双腿驱动 | `docs/active/microduck-ToF决策层板上落地-2026-12-13.md` §8 | 现为决策层，`head_follow_allowed`/`drive_allowed` **恒 false**；执行层需用户到场 + 零位重校 + 站立 + torque on，drive 另需显式开关+急停+低速单独拍板；阈值 avoid0.20/follow0.60/fresh500 是工程初值须现场标定 |

## 4. 现场执行顺序（到场照做）

1. 先按 §1 恢复条件做只读体检；任一不过 → 停，记录 BLOCKED 原因。
2. 开黑匣子（掉电丢证据，0x0B 断电回读前必须开）。
3. 按 §2 顺序：先 ③ 零位重校（含断电回读），PASS 再做 ② 走路录帧，① 低压听感可穿插在静止态。
4. 每步用对应判据脚本判据，不凭姿态肉眼下结论；回读 PASS ≠ 站立 PASS，站立 PASS ≠ 可步行。
5. 任一步失败按执行单回滚路径恢复；全程零 intent 外泄、口令不落盘。

## 5. 诚实边界

- 本卡为**状态汇总+导航**，不产生任何物理结论；三项效果（避障/跟随/直立走/低压听感）全部 UNVERIFIED。
- 精确卡关节、torque 触发进程、自主站立仍 UNVERIFIED。
- 板恢复前，三项保持 BLOCKED；本卡不授权任何写板/上力/HOME/0x0B/寄存器动作。
- `ship_verdict=NOT_SHIPPABLE` 不变。
