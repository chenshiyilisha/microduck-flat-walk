# MicroDuck 带身体上线 · 四项物理闭环准备卡（2026-12-18 19:0x）

> 用途：板带完整身体重新上线（换了网络），用户拍板"都做"，但现场尚未扶机/未握手柄 ⇒
> 本卡只做**准备**：每条命令已逐一核实存在、路径已验证、工具链自检全绿。
> **物理动作一条都没执行**；待用户现场就位、逐条放行。
> 铁律：`UNVERIFIED != PASS`、`accepted != 物理动作`、`ship_verdict=NOT_SHIPPABLE`。
> 强制顺序（`physical-sequence-20261216` 判据锁定）：**0x0B 零位回读（已校，本次不重做）→ 起身/站立 → 走路 → 低压**。

---

## 0. 本轮实测基线（2026-12-18 19:02–19:06，一手只读）

| 项 | 读数 | 来源 |
|---|---|---|
| 板地址 | `192.168.50.216`（主机 `.106`，同 `192.168.50.0/24`） | ipconfig + ping 4/4 |
| 网络变化 | 换了网络：现连 `我家的WiFi`、IP 回到 `.50.216`；旧的 `.254`/`10.42.0.100` 全不通 | BLE `net.status` 一手 |
| 身份锚 | `SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s` **逐字匹配** | paramiko get_remote_server_key |
| 健康 | `robotctl health` **rc=0**、`healthy=true`、50.03Hz、bus errors=0 | health.json |
| 身体 | **15 舵机在线**（温度有读数）、`imu.ready=true`、`stale_blocks=0` | health.json |
| 电压 | 8.016 V / 88.5%（≥7.2V 门，够做大电流动作） | health.json |
| 服务 | robotd/configd/btd/padd/tofd/mediad **active**；updaterd inactive（镜像故意手动，设计如此） | systemctl |
| 策略槽 | walk / sitstand / ground_pick / kick_left / kick_right / roulade（6 槽，config 设） | policy.txt |
| 技能 | roulade / kick_left / kick_right / roller_stand(5s) / stand_test(9s) / ground_pick / sit_toggle | policy.txt |
| 手柄 | **`pad none paired`** —— 未配对 ⇒ 走路阶段 C（手柄给速度）**BLOCKED** | pad status |
| 当前姿态 | `policy=held`、`fallen=true`、`limp=true`、`gravity=[-0.878,-0.478,0.009]` ⇒ **侧躺瘫软、未上力**（起身测试起点） | monitor 首帧 |
| 版本 | robotctl/robotd/configd 0.15.1；robotd API v40 vs robotctl v37 不匹配 warning（已知，不影响读） | version |
| 证据 | `.workbuddy/evidence/board-online-reinspect-20261218/`（health.json / policy.txt / system.txt） | 本轮落盘 |

**结论**：板与身体状态比 12-18 上午"无身体窗口"时好得多，具备做物理闭环的硬件条件。
唯一硬阻塞 = **手柄未配对**（仅卡走路给速度，不卡起身/0x0B/低压）。

---

## 1. 共同前置（每次物理动作前都要过）

```bash
ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
PYV="$ROOT/.workbuddy/.venv-paramiko/Scripts/python.exe"     # 连板脚本（含 paramiko）
PYM="$ROOT/microduck-software/.venv-mjlab/Scripts/python.exe" # 离线判据
SSH="$ROOT/.workbuddy/evidence/_ssh_helper/mdssh.sh"          # askpass 自动口令
# 本轮直接用只读执行器（口令从凭据文件内存读，不进 argv）：
READ="$ROOT/.workbuddy/scripts/microduck-ble-provision/md_ssh_exec.py 192.168.50.216"
```

- [ ] ping `192.168.50.216` 通；`"$(basename $PYV)" md_ssh_exec.py 192.168.50.216 'robotctl health --json'` rc=0
- [ ] 电压 ≥7.2V（现在 8.016V）
- [ ] **现场有人扶机、防滑平面、路径无障碍**（起身/走路项）；随时可 `robot enable --off`
- [ ] 指纹锚匹配（上面已核；换网络后重核一次更稳）
- [ ] 急停记牢：**没有 stop 键**，第一手段 = 松摇杆/停 intent；受控退出 = `robot enable --off`（或手柄 Start 按住 1.5s）；`relax` 会倒，只在扶住时用

---

## 2. 任务 A：起身重测 stand_test（中风险，人扶）

> 目标：验证头颈重校后从躺倒/坐姿起身的能力。技能 `stand_test` 跑 9s。
> 前置：**人扶住**（当前是侧躺瘫软态）、电压够、`policy=held`。

### A-0 站立准备度只读预检（我可做，零风险）
```bash
"$PYV" "$ROOT/.workbuddy/scripts/microduck-stable-motion/md_stand_walk_readiness_20261216.py" \
  --board-online true --eeprom-fold-calibrated true --json
```
本轮实测：`R5` 证据新鲜度 FAIL（最新证据 3 天 > 2 天限）、`R6` UNVERIFIED——正常，现场重采证据即刷新。

### A-1 平地放手站稳 SOP（物理，逐条放行）
脚本 `md_flat_stand_sop.py` 已在 `.workbuddy/evidence/_state_recheck_2014/`，自检 20/20。
**不要重跑 0x0B、不要写 EEPROM**（零位已 fold 校好）。

| 步 | 命令 | 谁做 | 预期 |
|---|---|---|---|
| pre | `"$PYV" .../md_flat_stand_sop.py --stage pre` | 我，只读 | 过门禁（robotd active+电压≥7.2+healthy+imu.ready） |
| relax | `"$PYV" .../md_flat_stand_sop.py --stage relax --apply --yes` | **你拍板**，卸力 | 会瘫，**先扶住** |
| ground | `"$PYV" .../md_flat_stand_sop.py --stage ground --confirm FLAT-HANDS-OFF` | **你做** | 放平地、手拿开等几秒 |
| init | `"$PYV" .../md_flat_stand_sop.py --stage init --apply --yes --ground-confirmed` | **你拍板**，上力 | 推到 HOME，等 3s settle |
| locate | `"$PYV" .../md_flat_stand_sop.py --stage locate` | 我，只读 | `HOME_READY_NOT_ENABLED`(mje≤5/tilt≤10/连续3帧)=可交策略 |

### A-2 交策略 + 跑起身技能（物理，扶住）
```bash
# 交策略（等价于手柄 Start，policy 站起来）
"$PYV" md_ssh_exec.py 192.168.50.216 'robotctl robot enable'
# 读回确认站立（应 policy=walk/stand、fallen=false、limp=false、gravity≈[0,0,-1]）
"$PYV" md_ssh_exec.py 192.168.50.216 'robotctl monitor --json 2>/dev/null | head -c 1200'
# 跑起身技能（躺/坐姿起身，9s）
"$PYV" md_ssh_exec.py 192.168.50.216 'robotctl robot do stand_test --json'
```
**判定**：技能返回 accepted ≠ 起身成功；必须读回 monitor 的 `fallen=false`、`gravity` 竖直、倾角在门内。
**收尾**：`"$(basename $PYV)" md_ssh_exec.py 192.168.50.216 'robotctl robot enable --off'`（受控收回，不卸力）。

---

## 3. 任务 B：0x0B 断电持久性验证（低风险，需现场物理断电）

> 目标：验证头颈重校的零位 offset 掉电后是否保持。**只读验证，不是重校**——执行单明令禁止重跑 0x0B/写 EEPROM。
> 硬约束：**断电时 SSH 会断**，回读必须由现场人在板重上线后执行。

### B-1 预检（只读）
```bash
"$PYV" "$ROOT/.workbuddy/scripts/microduck-stand-walk/md_preflight_rezero.py"   # 应判已校状态，不 NEED_REZERO
```

### B-2 现场断电 → 重上电
- **你现场做**：舵机断电 ≥10s 再上电（人扶住，鸭子会瘫倒）；板 SSH 断开属正常。
- 等板重新上线、SSH 恢复（IP 可能变，先 BLE `net.status` 或 ping 确认）。

### B-3 回读持久性（板重上线后执行，只读）
```bash
APPLIED="$ROOT/.workbuddy/evidence/deploy-prep-20261217/headneck-rezero-0x0b-applied-20261217.json"
"$PYV" "$ROOT/.workbuddy/scripts/microduck-stand-walk/md_rezero_fold.py" --verify-persist "$APPLIED"
# 数学闭环（可选复核）
"$PYM" "$ROOT/.workbuddy/scripts/microduck-stable-motion/md_rezero_offset_math_judge.py" --help
```
**判定**：`--verify-persist` 报 offset 掉电保持 = PASS；只证 offset 保持，**不等于站立 PASS**。

---

## 4. 任务 C：走路位移闭环 odom 证据（高风险，人扶 + 手柄）

> **硬阻塞**：`pad none paired`。走路速度只能手柄摇杆给（CLI 无速度命令）。
> 未完成 §4.1 配对前，阶段 C 一律 BLOCKED，不得宣称走路通过。

### C-1 手柄配对（配置态，需现场把手柄进配对模式）
```bash
"$PYV" md_ssh_exec.py 192.168.50.216 'sudo robotctl pad pair'   # Xbox: 短按 Xbox 键开机→按顶部 Sync 至灯快闪
# 双验：
"$PYV" md_ssh_exec.py 192.168.50.216 'robotctl pad status; ls /dev/input/event*'
```
预期：`pad <name> paired` 且 `/dev/input/event*` 多出新节点。Xbox BLE 需 xpadneo 驱动。

### C-2 走路就绪度 + 阶段 A/B（只读预检 → 上力倾角）
```bash
WALK="$ROOT/.workbuddy/scripts/microduck-stand-walk/md_stand_walk.py"
"$PYV" "$ROOT/.workbuddy/scripts/microduck-stable-motion/md_stand_walk_readiness_20261216.py" --board-online true --eeprom-fold-calibrated true --json
"$PYV" "$WALK" A    # 预检
"$PYV" "$WALK" B    # init + 倾角/无摔
```

### C-3 阶段 C：人扶 + 手柄低速给速度 + 录帧
```bash
"$PYV" "$WALK" C    # 脚本不发速度，只采 odom 跨度 + fallen
# 录帧（上传增强录帧器，含 odom/gyro/head）
scp "$ROOT/.workbuddy/evidence/wuxianguanghe-contrast-20261211/onboard/duck_rec_walk.py" radxa@192.168.50.216:/tmp/
"$PYV" md_ssh_exec.py 192.168.50.216 'sudo python3 /tmp/duck_rec_walk.py 20 /tmp/walk.ndjson'
```
现场：人扶在旁，**低速轻推左摇杆前进**约 8s（录帧 20s），随时松手（deadman）。

### C-4 判据（离线）
```bash
"$PYM" "$ROOT/.workbuddy/scripts/microduck-stable-motion/md_upright_walk_judge.py" --segment walk=/tmp/walk.ndjson
```
**判定**：`UPRIGHT_WALK_OK` 需 walk 帧≥50%、limp/fallen≤2%、gravity 对齐 [0,0,-1]、odom 位移≥5cm、gyro 存在。
缺 odom/gyro = `UNVERIFIED`（补零不算，不假判 PASS）。
**边界**：`UPRIGHT_WALK_OK` 只证这段帧是直立走，不证稳定/不会摔；`can_claim_motion_stable=false`。
收尾：`robot enable --off`。

---

## 5. 任务 D：低压听感触发（独立，静止无人扶机态）

> 可在起身/走路之外独立做；**必须静止、无人扶机、不上力**时降压。

```bash
# 上传探针 + 起监听（阈值 7.00 触发 / 7.16 清除 / 60s 冷却，从 model 常量派生）
scp "$ROOT/.workbuddy/scripts/microduck-low-battery/md_lowbat_trigger_probe_board.py" radxa@192.168.50.216:/tmp/
# 现场用可调电源从 8.0V 缓慢降到 ≤7.00V，停留 >60s，再回升 ≥7.16V
"$PYV" md_ssh_exec.py 192.168.50.216 'sudo python3 /tmp/md_lowbat_trigger_probe_board.py --watch 180 --interval 0.5'
```
**判定**：`LOW_BAT_TRIGGER_OK` 需 emit≥1+clear≥1+触发时电压≤7.00+冷却合理+sha 匹配。
探针只证 `SoundTag::Alarm` 入队（journal marker），**不证喇叭真响**——听感由现场人耳确认另记（`can_claim_audible=false`）。
恢复：电压调回 8.0V，确认 `low battery warning cleared`。

---

## 6. 工具链自检状态（本轮已跑，全绿）

| 工具 | 自检 | 结果 |
|---|---|---|
| md_upright_walk_judge.py | 16/16 | ALL_PASS |
| md_lowbat_trigger_probe_board.py | 21/21 | PASS |
| md_stand_walk.py（位置参数 SELFTEST） | 30/30 | ALL_PASS |
| md_stand_walk_readiness（只读真判） | R5 FAIL / R6 UNVERIFIED | 符合预期（证据 3 天旧，现场重采刷新） |

---

## 7. 待用户现场拍板的顺序建议

1. **A 起身**（人扶，手柄不需要）——最能验证头颈重校成果，风险中等。
2. **B 0x0B 断电持久**（现场断电+回读）——只读验证，风险低，但断电 SSH 断需你本地配合。
3. **C 走路**——先配手柄，否则 BLOCKED；风险最高，最后做。
4. **D 低压**——可随时插空，静止态做，需可调电源。

每一步你说"放行 X"我再执行远程部分；物理动作（上力/断电/推摇杆/调压）由你现场执行。
**本卡写成时零物理动作、零 intent、零 torque、零 HOME、零 0x0B、零写板。**

---

## 关联一手文档
- `microduck-一次连板照做合并执行单-2026-12-17.md`（A6/A7/站立/走路/急停全链）
- `microduck-站立行走现场速查卡-2026-12-16.md`（站立 SOP 5 步、急停分级）
- `microduck-三项物理闭环现场执行单-2026-12-12.md`（三项工具链与判据）
- `microduck-头颈重校与首次走路成功-证据链归纳-2026-12-18.md`（0x0B applied 与走路成功证据）
