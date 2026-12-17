# 零位重校命令卡：清空旧零位、写入新校准数据（2026-12-16）

> 用户决定：旧零位作废，直接重校，不回滚。本卡是一次完整 fold 重校链。
> `0x0B` 是覆盖写：新 offset 直接替换旧值，旧的自动作废 → 「清空」无需额外动作。
> **口令只走 stdin / MD_SSH_PASS，不写进本文件、不进 argv、不进日志。**

## 🔴 两条绕不过的硬前提（比回滚重要）

1. **新数据 = 鸭子当前物理姿态。** 若当前姿态是错的（前倾/仰躺/站姿），校出来的"新数据"就是把错误固化。
   必须用**官方折叠姿态**：趴平、膝折到踝贴住大腿舵机（零件顶住，机械接触定位、每次都一样）、
   髋 yaw/roll 摆正、踝 0°、脖子竖直、头平视正前、嘴闭上。**手摆，脚本不下发。**
2. **写板通道（2026-12-16 21:40 已打通）。** 免密 SSH 失败，但口令存于 `.workbuddy/credentials.local.md`，
   经非交互 askpass/stdin 通道可用。助手已建：
   - `.workbuddy/evidence/_ssh_helper/mdssh.sh`：非交互 SSH（口令从凭据文件读，经 SSH_ASKPASS，不进 argv/日志）。
   - `.workbuddy/evidence/_ssh_helper/mdsudo.sh`：远程 sudo -S（口令经 ssh stdin 传入，免交互）。
   用法：`./mdssh.sh "<远程命令>"` / `./mdsudo.sh "<远程sudo命令>"`。口令若变更只改凭据文件一处。

3. **官方校准防呆（2026-12-17 借鉴固化，双人复核项）。** 出自 makerobots OpenMD v2 标定页
   （见 `microduck-官方与社区教程借鉴固化-分层落地-2026-12-17.md` §3 G2）：
   - **试摆站姿后禁止设 0 位**：试摆站姿只按 `policy.home` 看对称/站稳，**不保存**；按完「试摆站姿」
     后再点「设 0 位 / 一键设 0 位」会把**站姿写成新零位**（历史踩坑的官方印证）。
   - **进入标定只上力矩、不写 0 位**：逐关节微调后再对该行设 0 位；不要把「上力矩走到中位」当成写零位。
   - 本地无 8090 网页标定，等价铁律：**当前姿态必须是官方折叠姿态才写 0x0B**，上力后的站姿绝不回写。

## 环境

```bash
PY="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
CD="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-stand-walk"
HOST=192.168.50.216
read -s PW; export MD_SSH_PASS="$PW"     # 口令不进 history
```

## 阶段 0 · 只读预检（写板前）

```bash
cd "$CD"
printf '%s\n' "$MD_SSH_PASS" | MD_HOST=$HOST $PY md_preflight_rezero.py
# 判读：指纹 MATCH True、VOLTAGE_GATE OK(≥7.2V)；指纹不符或低压 → 停手
```

## 阶段 1 · 安全网备份（约 3 秒，成功即删，不是保留旧数据）

```bash
printf '%s\n' "$MD_SSH_PASS" | sudo -S -p '' cp \
  /etc/robot/feetech-ft5/hd1910-calibration.toml \
  /etc/robot/feetech-ft5/hd1910-calibration.toml.pre-fresh-$(date +%Y%m%d-%H%M%S)
```
> 这是写坏/写一半断电时的急救绳。写板铁律，不可省；成功后可删。

## 阶段 2 · 停服 + 确认串口空闲

```bash
printf '%s\n' "$MD_SSH_PASS" | sudo -S -p '' systemctl stop robotd
fuser -v /dev/ttyS2 2>&1 || true       # 必须无输出
```

## 阶段 3 · 摆官方折叠姿态（人做，关键）

按硬前提 1 摆好。差 30° 以上先停：分清「舵盘装转半圈」(照常校) 还是「± 方向设反」(先核方向)。

## 阶段 4 · 0x0B 逐颗重校（覆盖写新数据）

```bash
$PY md_rezero_fold.py --dry-run                     # 零写，先看逐颗目标
$PY md_rezero_fold.py --apply --yes                 # 提示时输入 FOLD_READY
# 目标硬门禁：22/23=1025、12/13=3071、其余=2048，任一颗不对 → APPLIED_FOLD_MISMATCH 停手
# 自动备份 offset → /tmp/md-rezero-backup-<时间戳>.json
# 校后报告 → /tmp/md-rezero-applied-<时间戳>.json
```

## 阶段 5 · 断电 ≥10s 再上电 + 持久回读

```bash
$PY md_rezero_fold.py --verify-persist /tmp/md-rezero-applied-<时间戳>.json
# 15 颗 offset 逐颗比对，全 PASS 才算持久；回读 PASS ≠ 站立 PASS
```

## 阶段 6 · 重新生成 TOML 覆盖安装（新校准数据落地）

> **2026-12-16 实测结论：跳过后执行。** 若板载 TOML 的 15 关节 `zero_raw` 已全为 2048、
> direction=-1、calibrated=true（即已是 `--centered-at zero` 的 fold 口径），则 0x0B 只改了
> 舵机 EEPROM offset，软件侧无需再动。重新生成结果仍是全 2048，等于没改且徒增写坏风险。
> 先只读核对板载 TOML：`mdsudo.sh "grep zero_raw /etc/robot/feetech-ft5/hd1910-calibration.toml"`，
> 全 2048 即跳过本阶段。仅当 zero_raw 仍是旧 pose 反算值时才执行下列步骤。

```bash
$PY md_make_calib_toml.py --centered-at zero \
  --base E:/tmp/hd1910-calibration.prezero-<时间戳>.toml \
  --out E:/tmp/hd1910-calibration.fresh.toml --diff
printf '%s\n' "$MD_SSH_PASS" | $PY md_install_calib.py \
  --file E:/tmp/hd1910-calibration.fresh.toml --apply --yes --restart
# 写前备份、写后 sha256 回读逐字比对
```

## 阶段 7 · 成功后删安全网备份

```bash
printf '%s\n' "$MD_SSH_PASS" | sudo -S -p '' rm -f \
  /etc/robot/feetech-ft5/hd1910-calibration.toml.pre-fresh-*   # 路径按实际拼写核对
```

## 失败处置

```bash
$PY md_recover_plan.py \
  --calib-copy E:/tmp/hd1910-calibration.prezero-<时间戳>.toml \
  --offset-backup /tmp/md-rezero-backup-<时间戳>.json \
  --applied-report /tmp/md-rezero-applied-<时间戳>.json
# 只打印恢复命令，不自动执行
```

## 诚实边界

- 重校零点 = 让物理基准正确；**不等于**站立前倾自动消失（站立姿态还要按 HOME 表摆到头颈 1820 抬头）。
- `ship_verdict=NOT_SHIPPABLE`、`can_claim_stands=false` 不变。
- 全程证据留存：applied/backup json、verify-persist 输出、install sha 回读、现场折叠姿照片。
