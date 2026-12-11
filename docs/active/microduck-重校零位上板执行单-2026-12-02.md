# MicroDuck 从当前状态到真正能跑起来 · 上板执行单（2026-12-02 预备）

_板子离线时写好的完整操作卡。本轮未连板、未写寄存器、未改标定、未翻任何状态。_
_根因与一手出处：`microduck-站立失败根因复盘-fanhao固件与样机标定-2026-12-02.md`。_
_所有脚本在 `.workbuddy/scripts/microduck-stand-walk/`，全部默认 dry-run、零写。_

> 🔴 **解释器**：远程脚本用 paramiko，**系统 Python 没有**（实测 `ModuleNotFoundError`），只有项目 `.venv-mjlab` 有。每次开终端先设：
> `PY="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"`
> 下面所有命令里的 `$PY` 都指它；裸 `python` 会挂。

## 0. 上板前必须记住的修正（写错就白忙一晚）

**0-A. 两条校准基准路径，优先折叠（12-02 新增一手依据）。** fanhao `tools/servo-web/README.md`
明写「官方折叠（头颈摆正）」是**推荐**基准：鸭子折好趴稳、膝折到踝贴大腿舵机（零件顶住，
**每次都一样**），不用悬空扶、靠机械接触定位；而「零位 2048」基准要扭矩开着用滑块调到腿伸直、
靠眼睛摆，头颈不按官方 FOLD 的 57°（那不是接触点，靠眼睛摆不准）。我们原执行单走的是「摆站姿→反算」，
属后一类。两条路都保留，现场按能否摆准折叠选：

| 路径 | 摆姿 | 0x0B 目标 | TOML | 脚本 | 适用 |
|---|---|---|---|---|---|
| **fold（推荐）** | 官方折叠趴桌上（机械接触定位） | 逐颗 `22/23=1025、12/13=3071、其余 2048` | `--centered-at zero` | `md_rezero_0x0b.py --basis fold` | 能摆准折叠、可复现 |
| pose（原路径） | 官方站姿（人托住） | 全 2048 | `--centered-at home` | `md_rezero_0x0b.py --basis pose` | 折叠摆不准时的退路 |

fold 目标表逐字来自一手 README（±全 −1 时 `22/23=1025、12/13=3071`，校完零点就是官方 2048）。
无论哪条路，**站姿 ≠ 零点**：pose 路若把 zero_raw 全填 2048，`robot init` 会把刚站好的腿再转 ±26°；
`zero_raw = round(2048 − HOME_rad × direction × 4096/2π)` 由生成器自动算。fold 路校完就是全 2048，不需要反算。

**0-B. 校准三条安全网（12-02 新挖的一手，之前脚本缺，已补）。** 出自
`tools/servo-web/README.md` 0.9.0/0.15.0 版本记录 + `server.py:623-710 calibrate_one`：
1. **判据看「偏移寄存器变没变」，不是「读数等于目标」**——飞特不支持的操作照样回成功（我们旧脚本判 `pos==2048` 会假绿）。
2. **关扭矩后回读确认真的关了**（`reg40` 回读必须 0）——这包丢了 0x0B 会在扭矩开着时执行，偏移一改就满速拉。
3. **reg31/42/46 是符号-幅值，不是补码**——负数写补码会被当成约 −32700 撞限位；我们旧回滚脚本用 `& 0xFFFF` 正是这个 bug，已修。
另：目标永远写**当前读数**、绝不写 target 值；出错也要 finally 里写目标+恢复扭矩+加锁；校准期间限速。
**本脚本已按上述实现，自检 40/40（含真跑 apply/rollback 路径、限速恢复、幽灵 ID99 写路径与回滚写序负对照；详见 §5 修复说明；条数以 `--selfcheck` 实跑输出为准）**。

**0-C. monitor 字段口径按一手，别猜。** `joints`/`targets` 是 `Vec<f64>` **弧度数组**（按 `JOINT_NAMES` 索引，15 个），
   不是 `{id,pos}` 对象；`safety.gain` 是 `Option<u16>`（`None`=首次写入前），不是数组。
   出处：`duck-ipc-proto/src/lib.rs:3234-3265,3328-3346`。跟踪误差阈值 **0.07 rad** 是
   **项目既定验收判据**（12-01 站立报告），**不是一手源码常量**；2026-12-03 核查：旧注释引用的
   `duck-control/examples/feetech_rl_bench.rs` 在三份 `.upstream` 源码树中均不存在，引用已作废。
   一手源码中相关门槛只有 `robotd/src/home_start.rs:9` 的 `MAX_JOINT_ERROR_DEG=5.0`（启动门禁，
   不是运行中跟随判据）；`monitor.rs:43` 的 0.20 rad 明写 "display scale, **not** a limit"，不能当判据。

**顺序**：上板预检 → 备份 → 停 robotd → 摆姿（fold 推荐 / pose 退路）→ 0x0B 逐颗重校 →
断电回读持久 → 写本机 TOML → 五项判据 → 站立 ≥30 s → 低速迈步 → BLE/App → 出货判据。

---

## 1. 上板前（离线已备好，现场只做核对）

| 产物 | 作用 |
|---|---|
| `md_board_discover.py` | IP 未知时只读发现：ping + 22/9999 正负对照 + SSH 指纹锚（11/11 自检，无需口令） |
| `md_calib_forensics.py --toml <抓回副本>` | 判样机指纹（9/9 自检） |
| `md_preflight_rezero.py` | SSH 指纹锚 + 只读抓标定 + 判指纹（预期 rc=3） |
| `md_pose_stand.py` | 15 颗摆官方站姿 raw（10/10） |
| `md_rezero_0x0b.py` | 0x0B 逐颗重校 + 备份 + 回滚 + 掉电持久复核（当前 40/40，含 apply/rollback、限速恢复、幽灵 ID99 与回滚写序负对照） |
| `md_rezero_fold.py` | fold 基准专用入口（基准写死 + FOLD_READY + apply 后逐颗 target 硬门禁，当前 13/13） |
| `md_config_freeze.py` | 只读抓 `/etc/robot/robotd.toml`，按 section 判未注释冻结键（10/10） |
| `md_runtime_consistency.py` | 只读抓 `policy list --json` 并与官方 manifest 比对：四态 + slot 路径 + fanhao hash 部署 manifest 判据（16/16，含两条改坏必红） |
| `md_make_calib_toml.py` | 按官方 HOME 反算 zero_raw 生成 TOML + 回读校验（18/18） |
| `md_install_calib.py` | 送 TOML 上板 + 备份 + sha 回读 + health（9/9） |
| `md_capture_frames.py` | SSH 抓 monitor NDJSON + sha256 + 帧数（8/8；timeout 124 容错） |
| `md_verify_five.py` | 五项判据 + 证据落盘（当前 27/27；新增坏帧完整性/非 state 行计数；`--strict-frames` 可选） |
| `md_recover_plan.py` | 失败时按顺序生成恢复命令（10/10） |

**镜像兜底**：见 `microduck-重烧镜像兜底预案-2026-12-02.md`。重烧 R1 镜像**不是解法**——已有一手安装链路源码证据：
`prepare_calibration()` 对 `calibrated=true` 的本机关节直接 `continue`，只补缺项；`service.sh → calibration-config.py copy()`
写目标并留 `.saved`。详见
`docs/active/microduck-证据固化-重烧重装不会修掉错误零位-2026-12-02.md`（含脚本 sha256 锚与板上复核命令）。
**证据是源码语义；板上打包脚本版本仍须在线后只读核对。**

## 2. 上板连接发现 + 只读预检

### 2.1 先发现主机（换热点 / IP 未知时必做）

```bash
cd E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-stand-walk
$PY md_board_discover.py
```

判读：`FOUND_AUTHENTIC` = 唯一候选 ping 通 + `22 OPEN` + `9999 CLOSED` + SSH 指纹命中锚点，
输出里 `detail` 就是 `MD_HOST`；`NONE_REACHABLE`(rc=5) = 先按未验证清单 U01 的 A/B/C 三条热点路线
人工处理（**不要**用 `netsh wlan show networks` 缓存判热点消失，清单 U01 明写它不能作证据）；
`FOUND_UNVERIFIED`/`AMBIGUOUS`(rc=6) = 指纹不匹配或候选不唯一，停手核对，不认证、不盲连。
本工具在 SSH 握手层取 host key，**不需要口令、不写 known_hosts**，口令仍只在 2.2 从 stdin 用一次。

### 2.2 只读预检

```bash
printf '%s\n' '<口令>' | MD_HOST=<2.1 的 detail> $PY md_preflight_rezero.py
```
预期：主机指纹 `MATCH True`、输出 `VOLTAGE_GATE {"status":"OK","volts":...}`、
`EXPECTED_SAMPLE_CALIB -> NEED_REZERO`（**rc=3 是预期**），
并落本地副本 `E:\tmp\hd1910-calibration.prezero-<时间戳>.toml`（回滚用，留好）。
指纹不匹配或 `NO_SAMPLE_FINGERPRINT` → 停手人工核对，不盲重校。

- 🔴 **`VOLTAGE_GATE` 是硬前置（rc=2 停）**：一手 `HealthResult.battery` 注释明写 "Reported, never judged"
  （`duck-ipc-proto/src/lib.rs:3023-3035`）——`healthy=true` **不代表电压够**。预检单独读
  `battery.volts ≥ 7.2 V`；`LOW`/`UNKNOWN` 都停。原因：电压不足 → 站不到位 → policy 拒绝接管 →
  反复 HOME 大电流 → 掉电循环（fanhao `HD1910-20261012-夜` §供电）。判据用 volts 不用 percent，
  因为 percent 只是 volts 的映射（`duck-control/src/model.rs:123-127`）。
  自检 9/9（`md_preflight_rezero.py --selfcheck`）已覆盖低电压/缺读数/JSON 噪声/边界。
- **开写前先开黑匣子**（fanhao `tools/radxa/onboard-analysis/README.md`，掉电丢证据）：
  ```bash
  printf '%s\n' '<口令>' | sudo -S -p '' systemctl enable --now duck-rec duck-journal
  ```
  `duck_rec.py` 50 Hz 状态每秒写盘、`duck_journal.py` 秒级抄系统日志；文件名带开机编号
  （主板无 RTC，按 `cut -c1-6 /proc/sys/kernel/random/boot_id` 找，不能按时间）。
  不启动就做 0x0B = 掉电后无证据链。
- 同步做 U01/U04：`robotctl health` 的 `healthy=true`、50 Hz、imu ready；
  全总线 15/15 应答 + ID253 不应答（见未验证清单 U04）。

### 2.3 配置冻结 + 策略合约基线（写 0x0B 之前的纯只读步骤）

一手：`deploy/robotd.toml:11-13,36-40`（未注释键跨 update/rollback 永久冻结）、
`obs.rs:1-58`（61D/14D 编译期断言）、`duck-ipc-proto/src/lib.rs:2410-2495`（`slot.path` 才是实际加载文件）。
两只工具的自检均 10/10 含负对照；抓取通道与工具台同源（固定指纹锚 + `radxa` 用户，口令只走 stdin）。

```bash
# (1) 板上 robotd.toml：只 cat，不改
printf '%s\n' '<口令>' | MD_HOST=<2.1 的 detail> $PY md_config_freeze.py \
  --out E:/tmp/board-robotd.toml
$PY md_config_freeze.py --diff E:/tmp/board-robotd.toml

# (2) 实际加载的策略：只跑 robotctl policy list --json
printf '%s\n' '<口令>' | MD_HOST=<2.1 的 detail> $PY md_runtime_consistency.py \
  --capture --out E:/tmp/board-policy-list.json
# fanhao hash 目录部署必须额外给板载 walk manifest（用它的一手 name/slot/task/sha 判 velstand）
printf '%s\n' '<口令>' | $PY ...  # 板载 cat .../models/<hash>/manifest.json > E:/tmp/board-walk-manifest.json
$PY md_runtime_consistency.py \
  --manifest E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/out/official_policies/manifest.json \
  --policy-list E:/tmp/board-policy-list.json \
  --deploy-manifest E:/tmp/board-walk-manifest.json
```

> 🔴 **12-02 真机订正**：板载 `robotctl policy list --json` 实测把结果包在 `{"policies":{...},"skills":{...}}`，
> 旧工具按顶层找字段 → 四态全 null → 假 `POLICY_MISMATCH`；且 fanhao 把 velstand 部署在 hash 目录、
> 文件名统一 `policy.onnx`，旧工具写死路径含 `velstand.onnx` 也判不过。已修：兼容 `policies` 包装层 +
> 改按板载 manifest 的 `name/slot/task/obs_len/action_len` 与 `onnx_sha256[:32]==目录名` 判（比按文件名更硬，
> 不是放宽）。自检 10→**16/16**，两条改坏必红实证（去掉解包 / sha 改回 64 位均变红 rc=3，还原 16/16）。
> 真机数据实跑：`POLICY_CONSISTENT` rc=0，`walk_deploy_detail=deploy_manifest_ok`；总门禁条数自 2026-12-03 起由 `selftest_all.sh` 运行时累计（当前 379），不得再以旧固定数 299 作为覆盖证明。

判读与处置：

- `FROZEN_OVERRIDES` = 板上有未注释键（如 `policy.gain=120`）。**这是现场冻结值，推送固件和 release 升级都改不了它**；
  只记录，不要为对齐默认值去改这个文件（它是 per-robot 配置）。§8 的 F4 不绿时先回来查这张表，别先怀疑推送失败。
  工具按 `[section].key` 解析：`hz` 同时在 `[control]=50`/`[duck_detector]=2.0`，`gain` 同时在 `[policy]=200`/`[media]=1.0`，全局扫 key 会误判。
- `POLICY_CONSISTENT` / `POLICY_DISABLED` / `POLICY_MISMATCH`(rc=3) / `UNVERIFIED` 四态。
  `POLICY_DISABLED` 是刻意 `enabled=false`，不是故障；`POLICY_MISMATCH` 要核对 `slot.path`/`origin`/`overridden`/`error`，
  在弄清前**不继续写 0x0B**。若 `robotctl` 在只读/commissioning 模式报 read-only，按 `UNVERIFIED` 记录，不硬判策略缺失。
- **边界**：monitor 帧没有 `joint_vel`/`previous_action`/command，工具对「策略实际吃到的 61D obs 是否与训练一致」
  恒标 `UNVERIFIED`；`CONTRACT_OK` 只证明仓内 manifest 与源码编译期断言自洽，**不是板载行为证据**。

## 3. 备份 + 停 daemon（写操作硬前置）

```bash
printf '%s\n' '<口令>' | sudo -S -p '' cp /etc/robot/feetech-ft5/hd1910-calibration.toml \
  /etc/robot/feetech-ft5/hd1910-calibration.toml.pre-rezero-$(date +%Y%m%d-%H%M%S)
printf '%s\n' '<口令>' | sudo -S -p '' systemctl stop robotd
fuser -v /dev/ttyS2 2>&1 || true        # 必须无输出
```
**摆姿和 0x0B 都直接占串口，必须在停 robotd 之后做**（旧执行单把停 daemon 放在摆姿之后，是错的）。

## 4. 摆姿（fold 推荐 / pose 退路）

**路径 A · fold（推荐）**：全部关扭矩，鸭子趴平桌，人按一手顺序摆官方折叠：
髋 yaw/roll 摆正（腿不外撇）→ 髋 pitch 用直角尺摆到与躯干垂直 → 踝 0°（脚板与小腿成直角）
→ 膝往里折到踝**刚好贴上大腿舵机**就停（别顶着使劲，零件接触=可复现基准）→ 直角尺复查髋
→ 脖子竖直、头平视正前、嘴闭上。**扭矩关着用手摆，脚本不下发**（fold 靠机械接触，不靠舵机 target）。
确认框里差 30° 以上的先停：分清「装舵盘转了半圈」（照常校）还是「± 设反了」（先核方向）。

**路径 B · pose（退路）**：折叠摆不准时才用，脚本下发站姿 raw（人必须托住）：

```bash
$PY md_pose_stand.py --port /dev/ttyS2 --dry-run
$PY md_pose_stand.py --port /dev/ttyS2 --apply --yes
```
raw 目标逐字来自 fanhao `poses/站-2026-09-20.json`（已核对全部 15 颗）：

| ID | raw | ID | raw | ID | raw |
|---:|---:|---:|---:|---:|---:|
| 20 | 2173 | 23 | 1852 | 32 | 2048 |
| 21 | 1958 | 24 | 1866 | 33 | 2046 |
| 22 | 2030 | 30 | 1568 | 34 | 2047 |
| 10 | 1996 | 13 | 2061 | 31 | 1793 |
| 11 | 2137 | 14 | 2202 | 12 | 1759 |

脚本逐颗写 goal(42) 并回读确认到位（容差 8 raw），ID99 幽灵负对照必须不应答。
**人必须托住**，脚掌着地、躯干竖直、腿伸直；脚本不能代劳。

## 5. 0x0B 逐颗重校（含三条安全网）

**路径 A · fold 专用脚本（推荐，基准写死）**：

```bash
$PY md_rezero_fold.py --dry-run                 # 零写，先看逐颗目标
$PY md_rezero_fold.py --apply --yes             # 人摆好折叠后输入 FOLD_READY
$PY md_rezero_fold.py --verify-persist /tmp/md-rezero-applied-<时间戳>.json
```

`md_rezero_fold.py` 复用底层 `md_rezero_0x0b.py` 已修好的执行器，但**不再给选错 basis 的机会**；
apply 后硬核对 `/tmp/md-rezero-applied-*.json` 每颗 `target`（22/23=1025、12/13=3071、
其余 2048），任何一颗不对就 `APPLIED_FOLD_MISMATCH` rc=3 停手，不进 TOML 步骤。
自检 12/12（含真跑 apply 路径的底层 30 条复用），改坏确认提示/目标即变红。

通用脚本仍可用（等价路径）：

```bash
# 路径 A fold（推荐）：逐颗校成 22/23=1025、12/13=3071、其余 2048
$PY md_rezero_0x0b.py --port /dev/ttyS2 --basis fold --dry-run
$PY md_rezero_0x0b.py --port /dev/ttyS2 --basis fold --apply --yes
# 路径 B pose（退路）：逐颗校成 2048
$PY md_rezero_0x0b.py --port /dev/ttyS2 --basis pose --dry-run
$PY md_rezero_0x0b.py --port /dev/ttyS2 --basis pose --apply --yes
```
> 🔴 **12-02 末轮修复 + 12-03 补强（上板前必读）**：`md_rezero_0x0b.py` 曾有两个只在 apply 路径显形的 bug，静态自检和 dry-run 都发现不了，已修并加了真跑 apply 的负对照；连同后续修复现为 40/40（条数以实跑为准）：
> ① `target` 变量只在 dry-run 循环赋值，apply 循环复用了残留值（IDS[-1]=14 的 2048）→ **fold 基准会把 15 颗全校成 2048，22/23=1025、12/13=3071 四颗根本没执行**；已改为逐颗 `target = targets[pid]`。
> ② `snapshot()` 不读 reg40，`before.get("torque")` 恒为 `None`，`None != 0` 恒 True → **finally 会把原本关扭矩的舵机重新上电**；已补读 reg40，读不到即 FAIL 停手。
> ③ fold 基准下确认提示仍写「官方站姿」→ 现场可能按错姿态；已改为按 basis 分派（`HOLD_PROMPT`），fold 专用脚本另用 `FOLD_READY` 确认。
> 上板 apply 后须核对 `/tmp/md-rezero-applied-*.json` 里每颗 `target` 字段：fold 路 22/23 必须是 1025、12/13 必须是 3071，否则就是又踩了这个坑。推荐直接用 `md_rezero_fold.py`，它把这条核对做成了硬门禁。
>
> 🔴 **12-02 又一轮修复（回滚路径 + 限速恢复，上板前必读）**：
> ① `do_rollback()` 曾与 apply 同型——`snapshot()` 已存 reg40 扭矩状态，回滚却完全不看，无条件 `write torque=1`；且恢复 offset 后没把 goal 对准当前读数。回滚恰在**校准失败、姿态可能没摆好**时执行，擅自上力比 apply 更危险。已修：备份里 `torque=0` 保持关、`torque=None` 直接 FAIL 拒绝上力、`torque=1` 才恢复上力，且上力前先写 `goal=当前读数`（一手 README 第⑤条）。
> ② 限速恢复整段缺失：一手 `server.py:699` finally `release_speed([i])`，我们漏了；且常量 `REG_SPEED=41/REG_ACCEL=46` **语义反了**（一手 `registers.rs:149,152`：41=加速度 u8，46=速度 u16）。已正名 `REG_ACC=41/REG_SPEED=46`，收尾写 `41=0` + `46=3000`（一手 `server.py:263-264`），并新增 `encode_mag_full()`（速度量程 ±32767，原 `encode_mag()` 是 offset 的 ±2047，会把 3000 裁成 2047）。这是 SRAM 寄存器（掉电丢失），但本次上电期间不恢复会让舵机一直慢速且无报错。
> 自检 30/30 → 37/37 → **40/40（12-03）**：新增 4 条真跑 rollback 负对照 + 3 条限速恢复断言；故意删 `if was_on`、故意把 `encode_mag_full` 改回 `encode_mag` 都会变红、rc=2（改坏必红实证）。静态守卫 `speed_encode_not_clamped` 单独不足以抓后者，靠真跑的 `apply_speed_released` 才抓到。12-03 又补：① `negative_control` 从字面量改为 ID99 探针派生，幽灵应答时零写入中止；② 回滚「goal 对准当前读数先于 torque=1」改为核对 FakeTty 真实写序，不再只看函数自报布尔。

每颗严格按一手 `server.py:623-710` 的顺序（`--selfcheck` 当前 40/40 含负对照）：
`限速(41=10,46=200) → 解锁(55=0) → 扭矩开着读 pre → 关扭矩(40=0) 并**回读确认真关** →
0x0B 校成目标 → 判「偏移寄存器变没变」（或 pre 本来就在目标 ±2）→ 目标写**当前读数** →
扭矩复原 → finally 写目标+加锁`。

- **判据不是 pos==target**（飞特不支持的操作照样回成功）；偏移没变且 pre 离目标 >2 步 → FAIL 停手。
- 关扭矩到回读不 sleep（颈部 0.62 步/ms，USB 一个来回 1~16 ms）；一手有下垂补偿，本脚本保守地**不自动补偏移**，只记录 pre/pos/offset，若发现下垂 >3 步需人工判断。
- 自动备份校前 offset/lock 到 `/tmp/md-rezero-backup-<时间戳>.json`，落盘校后报告 `/tmp/md-rezero-applied-<时间戳>.json`。
- 回滚 offset 用**符号-幅值编码**（不是补码，补码会被当成约 −32700 撞限位）。
- 回滚只恢复备份里 `torque=1` 的舵机；`torque=0` 保持关、`torque=None` 直接 FAIL 不上力；上力前先把 goal 对准当前读数（一手 README 0.9.0 第⑤条）。
失败 → 停手，按 §11 恢复，不继续下一颗。

## 6. 断电回读持久（新增，不能跳）

舵机断电 ≥10 s 再上电，然后：

```bash
$PY md_rezero_0x0b.py --port /dev/ttyS2 --verify-persist /tmp/md-rezero-applied-<时间戳>.json
```
15 颗 offset 逐颗比对，全 PASS 才算持久。一手依据：`registers.rs:159` reg55 默认 1=掉电不保存；
`feetech.py:222` 说 0x0B "偏移舵机自己算、自己存"，但一手也要求"校完回读位置和偏移，别信应答里的成功"。
**回读 PASS ≠ 掉电 PASS；掉电 PASS ≠ 站立 PASS。**

## 7. 生成并安装本机 TOML

```bash
# 路径 A fold → --centered-at zero（全 2048）；路径 B pose → --centered-at home（反算）
$PY md_make_calib_toml.py --centered-at zero \
  --base E:/tmp/hd1910-calibration.prezero-<时间戳>.toml \
  --out E:/tmp/hd1910-calibration.local.toml --diff
printf '%s\n' '<口令>' | $PY md_install_calib.py \
  --file E:/tmp/hd1910-calibration.local.toml          # 默认 dry-run
printf '%s\n' '<口令>' | $PY md_install_calib.py \
  --file E:/tmp/hd1910-calibration.local.toml --apply --yes --restart
```
生成内容：`--centered-at zero`（fold 路）15 颗 `zero_raw` 全 2048；`--centered-at home`（pose 路）
按官方 HOME 反算（如 ID22=1749、ID24=2343、ID30=2276、ID12=2347）。
`direction=-1`、`calibrated=true`、`min_rad/max_rad` 取自 `commit.py:44` 的 `LIMITS_DEG`，
`imu_mount_quat=[0.617113308,-0.595202723,0.331710076,-0.393539463]`（本机 21:27 配准值，现场复核）。
生成器按 `commit.py:290-318` 校验：`zero_raw∈0..4095`、限位包住 HOME、换算 raw 不跨单圈；
安装器写前备份、写后回读 sha256 逐字比对。

**`motion_enabled=false` 先保持。** 五项判据复核通过后，另生成 `--motion-enabled true` 版本，
用 `md_install_calib.py --apply --yes --restart --allow-motion` 明确开运动。

## 8. 五项判据（站立验收·观测；不是 enable 前置）

> 12-02 深挖更正：官方 `docs/design/robotd-design.md:536-544,722-733` 明确 —— fallen verdict **"gates nothing"**，
> `enable` 的前置只有 **policy loaded + fresh sample**；末轮更正：旧表述里的 `[safety] fall_limp` / `fall_recover` 在 control.48 与官方源码中均已删除，现行键是 `[safety].limp_fall`（默认 false）；只有板上显式配置了它才把 fallen 变成 gate（`docs/design/robotd-design.md:542-544,553`、control48 `deploy/robotd.toml:284`）。
> 因此 F1 从「不绿不开 enable」降为**站立结果观测判据**；上板后先读板上 `[safety]` 实际配置，不按假设判红。
> 另：`at the home pose` 是官方 bring-up 进入 `Ready` 的**成功日志**（`robotd/src/main.rs:2770`），不是拒绝。

```bash
printf '%s\n' '<口令>' | $PY md_capture_frames.py --seconds 12 --out E:/tmp/md-frames.ndjson
$PY md_verify_five.py E:/tmp/md-frames.ndjson --out E:/tmp/md-five-<时间戳>.json
```
F1 `fallen=false`（观测）；F2 `gz≈−1`；F3 `policy` 脱离 `held`；F4 `gain` 非空（v0.15.1 站立态预期 ≈160，板上以实测为准）；
F5 `max|joints−targets| ≤ 0.07 rad`（项目既定验收判据，不是 robotd gate，来源见 §0-C）。
任一 `UNVERIFIED` 就是未验证，不假判 PASS。
报告含帧文件 sha256、时间、证据路径、`parse_stats`（非 state 行数）、`frame_integrity`；`ship_verdict` 不因脚本输出而翻。
12-03 加固：`--strict-frames` 可让坏帧（safety 非 dict）不再丢弃，总判定压为 `UNVERIFIED`（默认保留历史口径）；
`--feetech-gain` 仍兼容历史调用方输出 `verdict=PASS`，但同时给出 `strict_verdict` 与 `verdict_basis=FEETECH_DESIGN_EXEMPTION`，
下游**不得**把设计豁免当严格五项通过。

**F4 复核口径**：`gain` 与预期不符时，先看 §2.3 的 `FROZEN_OVERRIDES` 报告——板上未注释的
`[policy].gain` 等键是永久冻结值，推送固件不会覆盖它；不要把「没变」直接判成推送失败。
重启 daemon 后重跑一次 §2.3(2)，确认 `slot.path` 没有被配置 override 改写；
`POLICY_MISMATCH` 时停止站立验收，先恢复策略槽位。

**enable 前置（独立于上表）**：policy 已加载 + 有新鲜样本；`fallen` 默认不 gate。
**命令时序**：`relax → init → enable` 每步之间 ≥20 ms（50 Hz 一个 tick）；20 ms 内后到的请求会覆盖先到的，
且 `relax` 会清掉 `enabled`（`robotd-design.md:745-749`）。不要在一条命令串里连发。

## 9. 站立 ≥30 s → 低速迈步

```bash
printf '%s\n' '<口令>' | MD_HOST=192.168.50.216 <venv-python> -u md_stand_walk.py B
```
倾角 ±3° 内小幅晃、无 fallen/picked_up；超阈自动 `enable --off`。
迈步：0.14 m/s 推 2.5–5 s；odom 恒 0 时脚本标 `UNVERIFIED`，位移用地上标记 + 视频量测。

## 10. BLE / App（U10–U11）

手机 adb 授权 → `adb install -r -g` → 配对 URI 的 `name` 必须等于实机广播名 →
hello→auth→READY + PIN 门 + 配网 IP 回填 → 重跑 59/59 + GATT 真板断言 + 真机截图。
细节见 `microduck-未验证项清单与下一步-2026-12-01.md` U10/U11。

## 11. 失败恢复

```bash
$PY md_recover_plan.py \
  --calib-copy E:/tmp/hd1910-calibration.prezero-<时间戳>.toml \
  --offset-backup /tmp/md-rezero-backup-<时间戳>.json \
  --applied-report /tmp/md-rezero-applied-<时间戳>.json
```
生成器按序输出：受控卸力 → 停 robotd → 持久复核 → 回滚 offset（unlock→写→restore lock）→
恢复标定 → 指纹复核 → 重启 daemon + health → 重走五项判据。只打印命令，不执行。

## 12. 证据留存清单

- `E:\tmp\hd1910-calibration.prezero-<时间戳>.toml`（预检抓回的样机标定原样）
- 板上 `hd1910-calibration.toml.pre-rezero-<时间戳>` / `.pre-install-<时间戳>`
- `/tmp/md-rezero-backup-<时间戳>.json`（校前 offset/lock）、`/tmp/md-rezero-applied-<时间戳>.json`（校后）
- 0x0B `--apply` 与 `--verify-persist` 的完整 stdout
- `md_install_calib.py` 的 sha256 回读输出、`robotctl health` 输出（含 `VOLTAGE_GATE`）
- `E:/tmp/board-robotd.toml` + `md_config_freeze.py --diff` 输出；`E:/tmp/board-policy-list.json` + `md_runtime_consistency.py` 输出
- 黑匣子：`duck-rec` 的 `run-*-b<boot_id前6位>.jsonl`、`duck-journal` 日志、对应 `health CSV`；
  按开机编号索引，不按文件时间（主板无 RTC）
- `md-frames.ndjson` + `md-five-<时间戳>.json`（五项判据 + sha）
- 现场照片（外部观测者：机器是否真直立）、站立/迈步视频

## 13. 纪律

- 任一写操作失败 → 先按 §11 恢复，不在失败态上叠加改动。
- 不做「把当前姿态写成 0」；不做跨单圈 magic number；不把重烧当解法。
- 判据不因「看起来站起来了」放宽；`live_hardware_accessed` / `ship_verdict` 由用户签收才改。
- 配置冻结是现场事实，不是待修故障：不为对齐 release 默认值去注释/修改 `/etc/robot/robotd.toml`。
