# MicroDuck 三项物理动作 · 现场执行状态卡（2026-12-15）

> 用途：用户到场 + 板在线时，按本卡判定"现在能不能做、先做哪个、按什么顺序、用哪套工具"。
> 本卡只做**状态汇总与导航**；具体命令/回滚/前置门禁以引用的既有执行单为 SSOT，不在此重写。
> 本轮（2026-12-15）已做一手定端：板不可达、零写板；`ship_verdict=NOT_SHIPPABLE`。

> **⚠️ 2026-12-16 晚间订正（一手翻案，优先于下方历史快照）**：板当日重新上线、只读体检全绿
> （`health-20261216-reonline/`）；一手查证确认**本机零位早已按 fold 校好**（12-02 applied 报告 +
> 今日 offset 多数一致 + 折叠姿态核对判据二次订正后零 FAIL、全关节在硬门内，证据
> `calib-pose-verify-20261216/recheck-2/`），**无需再跑 0x0B、不要写 EEPROM**。
> 下方 §2 强制顺序"先 0x0B 零位重校"与 §0c"确认零位仍是样机/未重校"均为 12-15 历史快照，已过时。
> **新的现场顺序：①平地放手站稳 SOP（上力回 HOME）→ ②人扶+手柄摇杆走几步录帧 → ③低压听感。**
> 现场执行以 `docs/active/microduck-站立行走现场速查卡-2026-12-16.md` 为准。

## 0b. 状态更新 18:43（板已上线，待现场体检）
- 用户报"真机在线了，开始"（授权三项都做）。一手复核 **板确实在线**：`ping -n 4` 4/4 通、0% 丢包；22 端口返回**真实 SSH banner** `SSH-2.0-OpenSSH_10.0p2 Debian-7`（不是上次全空的透明 ACCEPT）；80/443/55555 真实拒绝 `10061`（不是上次的全 OPEN 假象）。SSH 服务在跑，publickey 认证被拒（需口令）。
- **但恢复门禁 §1 尚未完成**：SSH 指纹锚 `SHA256:lIO0pfUcWQx8R0AX7/...` 未验、`robotctl health` 未跑（需口令，口令由现场用户本地提供、不落盘）。**在只读体检通过前，三项仍不得上板写**。
- 环境修复：本机 paramiko 环境丢失，已建隔离 venv `.workbuddy/.venv-paramiko/` 装 paramiko 5.1.0（官方 pypi 源可达，默认源拿不到包），`md_health_probe.py` 可跑。
- 训练已按工作日 17:30 规则停止（停在 iter 3000），不占资源。
- 现场工具链已核齐：`md_health_probe / md_preflight_rezero / md_rezero_fold / md_rezero_offset_math_judge / md_board_runner / md_lowbat_trigger_probe_board / md_stand_walk / duck_rec_walk(在 evidence/onboard/) / md_upright_walk_judge` 全部就位。
- **AI 边界**：0x0B 断电回读会断 SSH、走路要人扶机推摇杆、降压要现场电源——三项物理动作**全部由现场人执行**；AI 只做只读体检判读、执行单导航、回收证据后的判据分析。零 intent 外泄。

## 0c. 只读体检结果 18:50（全绿，恢复门禁 §1 通过）
- 口令从 `.workbuddy/credentials.local.md`（gitignore 保护）内存读取，经 MD_SSH_PASS 传入脚本 pop 清除；**未进 argv/文件/日志/git**。用隔离 venv `.workbuddy/.venv-paramiko`（paramiko 5.1.0）。
- **HOSTKEY MATCH**（指纹锚命中，真板）。`robotctl health`：healthy、49.9/50 Hz、bus ok、imu ready、电池 **8.01 V(88%)**、13°C、`robot enable --off` 可控。摄像头 IMX219 在位、ToF 0x29 在位。→ §1 通用门禁满足（电压 8.01≥7.2）。
- 板侧只读在线探针 `md_online_probe_board.py`（zero write，证据 `online-probe-20261215-live.json`）：`homed=**False**`、`policy_enabled=False`、`torque_off_pending=False`、`held_joint_ids=[]`、native.imu_ready=True/imu_source=bus、all_joints_fresh=True、startup_pose_ready=True、calibration_complete=True。→ **确认零位仍是样机/未重校、torque off、无人扶机安全态**，③ 零位重校是正确起点。
- 证据：`health-probe-20261215-live.log`、`online-probe-20261215-live.json`、`prezero-preflight-20261215-live.log`。
- **版本漂移 blocker 已修（18:5x）**：先更正早前误判——一手验证 `robotctl health --json` **完全正常输出**，不是版本不匹配导致失效。真正根因两条：①真实 JSON 是 `{"robot":{"battery":{volts}}}` 嵌套结构，`judge_battery_json` 只读顶层 `data["battery"]` ⇒ 恒 UNKNOWN；②`main()` 用 `| head -60` 截断 JSON ⇒ unparseable。selfcheck 用顶层理想 fixture 假绿 9/9。修复：`judge_battery_json` 兼容顶层+robot 嵌套并用花括号配平提取（抗尾部噪声），去掉 head 截断，自检扩到 21/21（含嵌套低电/边界/非数/截断负对照）。真板验证：完整 JSON→OK(7.96V,src=robot)、截断→UNKNOWN（负对照对）；端到端 preflight VOLTAGE_GATE=OK，PRECONDITION_FAIL 消失。证据 `prezero-preflight-fixed-20261215.log` + `judge-battery-json-fix-20261215.json`。
- **另一独立发现（未处理，非本次范围）**：端到端 preflight verdict=`NOT_MATCHED`→`NO_SAMPLE_FINGERPRINT -> CHECK_MANUAL_CALIB`（rc=2），forensics 判 joint_count=15 但样机指纹未命中（板上标定已非样机 2281/2176/1372/1599）。这与电压判据无关；**现场做 ③ 0x0B 前须先人工核对 zero_raw 与实物**，不要盲目重校。物理动作读电压现可用 `--json` 文本两路，不再受 UNKNOWN 误判影响。
- **结论：三项物理动作从 BLOCKED 转为 READY-FOR-ON-SITE**，但全部需现场人执行（见 §2/§4）：先 ③ 0x0B（断电回读断 SSH，须本地）→ ② 走路（人扶+手柄给速）→ ① 低压（静止态降压）。AI 零写板、`ship_verdict=NOT_SHIPPABLE` 不变。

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
