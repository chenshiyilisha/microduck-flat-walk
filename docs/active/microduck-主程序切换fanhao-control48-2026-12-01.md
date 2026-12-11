# 主板 robotd 切换到 fanhao control.48 · 完整过程记录（2026-11-30 夜 / 2026-12-01 整理）

_范围：从「用户说用的就是 fanhao 方案」到「主程序换成 fanhao control.48、IMU ready、系统 healthy」这一整段。包含根因判定、最小试探、正式切换、两次踩坑与修正、回滚方法、当前边界。_

> **站位铁律不变**：本次只做到「软件层根因修复」——主程序认 IMU、`robotctl health` 健康。**没有证明站立/走路**（需显式 init + 着地姿态 + 策略实跑 + 电池）。`UNVERIFIED != PASS`、`COLLECTED != PASS`、`ship_verdict=NOT_SHIPPABLE`。
>
> 准绳见 `.workbuddy/memory/MEMORY.md` 准则 1/4/12/13/14；当日逐条落盘在 `.workbuddy/memory/2026-11-30.md` §21:45–22:45。

---

## 一、为什么换：根因是「IMU 与主程序错配」

| 角色 | 实际是什么 | 主程序要求什么 |
|---|---|---|
| 板载 IMU（DXL ID 200） | fanhao 方案 `imu_to_dxl`，型号 `0x4D44`（DM），`@56` 返回 15 字节活姿态数据 | — |
| 原主板 robotd | kissqy 官方 **control.43**（`1fa8438`），startup_gate 硬要求 ID200 是 **FT6** 身份（`06 00 00 00 f2`） | FT6 身份，否则 `ID 200 requires FT6 firmware`，`attempt` 一直累加 |
| fanhao robotd | **control.48**（`replica-imu-verify-control.48`，runtime `0791fcd…`），`[bus] imu_protocol="auto"`（默认）自动识别 FT6 **和兼容 imu_to_dxl 的 Feetech 固件 56/15 数据块** | 认这块 IMU ✅ |

- 一手依据：`.upstream/replica/docs/HD1910-20261023-总线IMU自动识别.md` 明写 `auto` 支持范围。
- 结论：**11-20/11-21 我们刷的是 kissqy 官方 control.43，把原本配套的 fanhao 服务端换成了只认 FT6 的官方版**——所以之前「给 IMU 刷 FT6」是错配方向（且无 ST-LINK 刷不了）。正解是换回 fanhao 主程序（路线 A）。

---

## 二、结论速览（切换后实测状态）

| 项 | 结果 |
|---|---|
| ExecStart 二进制 | `/opt/robot/feetech-ft5-r5/robotd` → **`/opt/robot/fanhao/robotd`** |
| 版本 | kissqy control.43 → **fanhao control.48**（`replica-imu-verify-control.48`） |
| startup step1–4 | 全 success；step2 **「硬件初始化与第一份有效反馈完成」**（= IMU 就绪），step3 策略加载，step4 50 Hz 循环 |
| `robotctl health` | **healthy**；bus ok / **imu ready**；50.0 of 50.0 Hz · **0 missed** |
| 20 s 稳定性复核 | 4068 ticks **0 missed**，FT6 报错 **0 次**，串口 `/dev/ttyS2` 独占 PID 21635 |
| 配置 / 模型 / 标定 | **全部沿用现有**，未换、未重标；标定 md5 `a00f6986…` 前后一致 |
| 二进制 SHA256 | `e5ff7fb429fd0dfb762eb4da1bcc5a26b48b6d2dfdae4bb4904213e37e022ed0`（7,275,792 B） |
| 口令 | 仅进程内 stdin 一次，**未落盘、未进 argv / 日志 / 文档 / git** |

---

## 三、过程（按顺序，每阶段带判据）

### 阶段 0 · 前置：最小试探（只读，先证明 fanhao 认 IMU）

_详见 `.workbuddy/memory/2026-11-30.md` §22:30–22:35；脚本 `E:/tmp/md_fanhao_minprobe.py` + `fanhao_probe.toml`。_

- 临时目录 `/tmp/fanhao_robotd_native` + 最小临时配置 `[bus] port=/dev/ttyS2, protocol=feetech, imu_protocol=auto` + `--read-only`（帮助明写「阻止所有电机写入和意图」）+ 独立 socket `/run/fanhao-probe.sock`，观察 14 s，`try/finally` 恢复原 robotd。
- **决定性结果**：读真实总线 **750 cycles / 750 success / failures=0 / imu_faults=0 / hz≈50**，ids 含 200，全程无 FT6 身份报错。
- 站位：只证明**只读层**认 IMU，不等于运动可用；正式切换是下一步。

### 阶段 A · 只读兼容性验证（推翻「配置/策略不兼容」顾虑）

_脚本 `E:/tmp/md_probe_compat.py`。全部只读或 `--fake`（不碰真实总线）。_

先前担心两套体系不同（fanhao 用 `/etc/robot/robotd.toml` + `/opt/robot/policies/current`/seed-v5；当前用 `/etc/robot/feetech-ft5/robotd.toml` + `models/<sha>/policy.onnx` + `hd1910-calibration.toml`）。**实测推翻**：

- fanhao robotd 用**现有的** `/etc/robot/feetech-ft5/robotd.toml` + `--fake`，startup 4 步全 PASS；
- 加载**现有 self-trained HD1910 模型**（`task=Mjlab-VelStand-Rough-Backlash-MicroDuck firmware_p=5`）+ 全部 **6 个 ONNX 策略**；
- `ORT_DYLIB_PATH` 沿用现有 onnxruntime 即可。
- ⇒ **不用换配置、不用换模型、不用重新标定，只需换二进制**。

定位覆盖 ExecStart 的 drop-in：`/etc/systemd/system/robotd.service.d/zzzz-r17-0151.conf`。

### 阶段 B · 备份 + 部署二进制

_脚本 `E:/tmp/md_fanhao_switch.py`（阶段 B 部分）。_

1. 备份到 `/var/lib/robot/feetech-ft5/r5/backup-before-fanhao-switch-20261130-2240/`：drop-in `zzzz-r17-0151.conf`、标定 `hd1910-calibration.toml`、`release_identity.py`、`systemctl cat robotd > systemctl-cat-before.txt`。
2. 部署二进制：`sudo cp /tmp/fanhao_robotd_native /opt/robot/fanhao/robotd` + `chmod 755` + `chown root:root` + `sha256sum` 校验（板上与本地 hash 一致 `e5ff7fb4…`）+ `fanhao robotd deployment-info` 打印 `replica-imu-verify-control.48`。

### 阶段 C · 改 drop-in + 重启 + 验证（含一次假红回滚）

_脚本 `E:/tmp/md_fanhao_switch.py` → 修正后 `E:/tmp/md_fanhao_switch2.py`。_

- **唯一改动**：drop-in 的 ExecStart 二进制路径换成 `/opt/robot/fanhao/robotd`，其余参数/配置/标定/模型/env 原样；改后校验 ExecStart 有效行数 = 1。
- `systemctl daemon-reload && systemctl restart robotd`，观察 step1–4 + `robotctl health`。
- **第一次其实成功**（PID 21261：step1–4 全 success、health healthy / imu ready），但验证判据 `journalctl --since '-40s' | grep FT6` 抓到了**切换前旧 PID 19837 在 22:42:14 的残留 `attempt=510` 日志**，误判 `FT6_ERROR_PRESENT` → 自动回滚（回滚本身干净）。
- **修正判据**：只看新 PID 的日志（`grep 'robotd[<新PID>]'`）+ 以 `robotctl health` 为准，禁止时间窗裸 grep。重切（最终 PID 21635）通过验证。

### 阶段 D · 稳定性复核

- 等 20 s 后再取：进程 active、4068 ticks 0 missed、bus ok、imu ready、FT6 报错 0 次、`fuser -v /dev/ttyS2` 显示 fanhao robotd 独占、标定 md5 未变。
- 附带发现：`battery 6.85V (15%)`，接近 6.6V 关断阈值——**运动实测前先充电**。

---

## 四、踩坑清单（防复发）

| # | 坑 | 后果 | 正确做法 |
|---|---|---|---|
| 1 | SSH 指纹「不匹配」虚惊 | 差点误判对端不是目标板 | paramiko `get_fingerprint()` 是 22 字符短格式（另一算法）；用 `base64(sha256(rk.asbytes()))` 得标准 ssh-keygen 口径 `SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s` 才与锚点同口径。另用 hostname/版本/PID/备份目录等多路独立证据交叉确认 |
| 2 | `Channel.exec_command()` 传 `timeout=` | 步骤 0 直接抛错（那是 `SSHClient.exec_command` 的参数） | 用 `ch.exec_command(cmd)` 不带 timeout，自己 `recv` 循环读 |
| 3 | 临时配置缺 `bus.protocol=feetech` | robotd 配置阶段退出：`--read-only requires bus.protocol=feetech` | 最小配置必须写全 `port` + `protocol` + `imu_protocol` |
| 4 | `pkill -x fanhao_robotd_native` 杀不掉 | Linux `comm` 限 15 字符截成 `fanhao_robotd_n`；setsid 后 reparent 到 PID1，残留占 `/dev/ttyS2`，恢复的 robotd 卡 `Unable to acquire exclusive lock on serial port` | 按 `/proc/<pid>/cmdline` 匹配整条命令行取 PID 再 `kill -9`；**恢复判据必须加 `fuser -v /dev/ttyS2` + 读 step2 日志，不能只看 `systemctl is-active`**（active 也可能抢不到串口） |
| 5 | SFTP 用 radxa 写 `/opt/robot/fanhao` | EACCES（root 目录） | 板上 `/tmp` 已有同 hash 二进制，改 `sudo cp` 部署 |
| 6 | **时间窗裸 grep 判新进程成败** 🔴 | 假红触发误回滚（本次最大坑） | 按新 PID 过滤日志 + 以 `robotctl health` 为准；切换前旧进程的历史日志要排除 |
| 7 | Python 字符串拼接漏 `+` / sed drop-in 后没校验 | 脚本语法/改动静默出错 | 跑前 `compile(..., 'exec')`；改 drop-in 后核对 ExecStart 有效行数 = 1 |
| 8 | 只测内部函数不测 CLI / 管道 `| tail` 吞 rc | 假绿或假红 | 关键动作真跑 CLI；`set -o pipefail`；判据独立于 rc（产物 + hash + 日志 + 负对照） |

---

## 五、现场状态与回滚方法

- 备份目录：`/var/lib/robot/feetech-ft5/r5/backup-before-fanhao-switch-20261130-2240/`（含 drop-in / 标定 / release_identity / `systemctl-cat-before.txt`）。最小试探日志归档在同族 `backup-before-fanhao-20261130-2155/fanhao-minprobe-readonly.log`。
- **回滚到 kissqy**：把备份的 `zzzz-r17-0151.conf` 复制回 `/etc/systemd/system/robotd.service.d/`，`systemctl daemon-reload && systemctl restart robotd`，确认回到基线（step2 报 `ID 200 requires FT6 firmware`）+ `fuser -v /dev/ttyS2` 无残留。
- 无关既有问题（非本次引入）：`robotctl v37 vs API v43` 版本警告、`padd failed`、kissqy updaterd 只收 `daemon` channel 而 fanhao 包是 `software` channel（验签公钥 `C659B022422F1A7B` 已导入，但 channel 不兼容，没能走 updater 路线，最终直接换二进制）。

---

## 六、边界与下一步

- 已修复：软件层根因（主程序认 IMU、系统 healthy、50 Hz 0 missed）。
- **未证明**：站立、走路、着地姿态、策略实跑；`live_hardware_accessed` 仍不成立。
- **下一步前置**：① 充电（当前 15%）；② 把机器摆成着地姿态；③ 显式 init + 观察 step/health；④ 再谈站立/走路实测。
- `ship_verdict = NOT_SHIPPABLE` 不变。
