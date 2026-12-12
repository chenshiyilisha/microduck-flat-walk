# MicroDuck 低电量提示固件 + 简化代理下载器（2026-12-12）

> 铁律：`UNVERIFIED≠PASS`、`accepted≠物理动作`、负对照必红。
> 本轮 `ship_verdict=NOT_SHIPPABLE` 不变；真实低压触发与听感仍未验证。

## 1. 用户目标与边界

用户：“先加一个电量过低提示功能，再进行下一步提升”“有问题记得查资料”“授权可以刷机，没有限制”“板子上线了”“试试代理工具”“多查查开源方案”。

授权刷机只覆盖**替换 robotd 二进制**。本轮未发 intent、未上力、未碰 HOME / 0x0B / 寄存器写；未启用低电量坐下/断力保护。

## 2. 一手依据（来源与日期）

| 来源 | 本轮核到的关键点 | URL |
|---|---|---|
| M5Stack 官方 CoreS3 Power（2026-12-12） | `M5.Power.isCharging()` / `getBatteryVoltage()` / `getBatteryLevel()` / `getVBUSVoltage()` | https://docs.m5stack.com/en/arduino/m5cores3/power |
| M5Stack 官方 StackChan Battery（2026-12-12） | `getBatteryVoltage()` / `getBatteryCurrent()` | https://docs.m5stack.com/zh_CN/arduino/stackchan/battery |
| xiaozhi-esp32 低电弹窗实现 PR #1765（2026-12-12 核） | 只在 clock tick 且非全量刷新时检查，避免初始化电量未就绪误报；弹窗后用 `app.Schedule(...PlaySound(OGG_LOW_BATTERY))` | https://github.com/78/xiaozhi-esp32/pull/1765 |
| EasyDuck 低电量文档（2026-12-12） | `low_battery_sit=true` / `low_battery_voltage=6.2`；有效非零平滑电压才触发；一次提示音抢占；`>6.6V` 持续 3s 才解锁；EMA≈10s；扬声器验证仍需单独授权 | https://github.com/jlckfb/easyduck/blob/main/docs/en/low-battery.md |
| 本项目控制固件源码（2026-12-12） | `BATTERY_FULL_V=8.2`、`BATTERY_EMPTY_V=6.6`、`battery_percent()` 线性映射；已有 6.6V `battery_empty_shutdown` 保护（板级 false）；SoundTag `Alarm` 经 `intents.request_sound()` 入队 | `.upstream/control48-full/.../firmware/duck-control/src/model.rs`、`duck-ipc-proto/src/lib.rs`、`robotd/src/main.rs` |
| IDM / aria2 / Axel / GNU Wget 官方资料（2026-12-12） | dynamic segmentation / connection reuse / resume / proxy；HTTP(S)、Range 分段、checksum、RPC；多连接与多服务器；`-c` 断点续传依赖 Range，404/拒绝连接默认不重试 | https://www.internetdownloadmanager.com/idm.html 、https://aria2.github.io/manual/en/html/aria2c.html 、https://github.com/axel-download-accelerator/axel 、https://www.gnu.org/software/wget/manual/wget.html |

「上游有」≠「板上有」：M5Stack/xiaozhi 的 API 只用于确认量测与提示分层，本板跑的是 control48 Rust 树，不套 ESP32 代码。

## 3. 低电量提示补丁（只提示、不控制）

源文件：`main.rs`，写前备份 `main.rs.bak-lowbat-20261212`，原始 sha `2abc9861517cdf297ef917ad7ad85dddd0559840a9060da12fc561e339c3c94f`。

- 阈值从现有电量模型派生：
  - `LOW_BATTERY_WARN_V = 6.6 + 0.25*(8.2-6.6) = 7.00V`
  - `LOW_BATTERY_WARN_CLEAR_V = 6.6 + 0.35*(8.2-6.6) = 7.16V`
  - `LOW_BATTERY_WARN_COOLDOWN_S = 60`
- `LowBatteryWarnAction::{None,Emit,Clear}` + 纯函数 `low_battery_warn_step(volts, active, last_warn_s, now_s)`：
  - `volts<=0` / 非有限值 ⇒ `None`（control48 中 0 表示“从未读到”，不是没电）
  - `volts<=7.00` 且未激活且过冷却 ⇒ `Emit`
  - `7.00<volts<7.16` ⇒ 迟滞保持
  - `volts>=7.16` 且已激活 ⇒ `Clear`
- `RobotState` 新增 session-only `AtomicBool` / `AtomicU64`；在慢传感器 EMA 刷新后调用，只 `intents.request_sound(SoundParams{tag: Alarm, hold: None})`，主循环下一 tick 由既有 `voice.play()` 消费；不改 torque、policy、坐姿。
- 3 个单测：`derived_thresholds` / `fires_once_and_holds` / `unknown_voltage_no_op`，均通过。

交叉编译产物：ARM aarch64 release ELF，7,140,560 B，sha
`aeeb9abd53709cf6869dfbdbad5cfd10a1c488ac2a89316d90b84e1e7233de55`，
`strings` 命中 `low battery warning: queued one alarm` 与 `low battery warning cleared`。

## 4. 刷机与刷后核验（已授权，仍按纪律执行）

1. 编译前 Windows 侧按 `Cargo.lock` 下载 311 个缺失 crate 并逐个 sha256 校验后导入 WSL cargo 缓存（下载 311/311，失败 0）。
2. 板端先只读确认现役 `/opt/robot/fanhao/robotd`（pid 1043，sha `e5ff7fb4…`）。
3. 全量备份 `/opt/robot/fanhao`、`/opt/robot/feetech-ft5-r5`、`/etc/robot/feetech-ft5` ⇒ `BACKUP_OK`，manifest sha `8325793f…`。
4. 预检 `PRECHECK_OK`（`--verify-only` 也必须上传待刷字节，否则无法 hash 真正待刷内容）。
5. 受控替换：`systemctl stop robotd` → `install` 原子替换 → `systemctl start robotd` ⇒ `FLASH_OK`；回读 sha 与待刷 sha 逐字一致。
6. 板上缺 `file` 命令，apply 脚本改纯 Python ELF header 检查（class=2、e_machine=183）。

刷后证据 `.workbuddy/evidence/lowbat-postflash-verify-20261212.json`：

- `verdict=POSTFLASH_OK`、`sha_match=true`、两个低电字符串 + 旧 policy gate 字符串均在；
- 近 10 分钟 journal 低电误报 0；`ActiveState=active`；
- `health.result.healthy=true`、控制环 49.992Hz / 991 ticks、bus consecutive_errors=0；
- 当前电池 7.86V（78.8%）⇒ 低于 7.00V 的真实触发尚未发生，听感未验证。

**修掉的假阴性**：旧脚本判 `health.get("status")=="OK"`，但 `robot.health` 返回 JSON-RPC `{id,jsonrpc,result}`，该判断恒假。现改为 `result.healthy` + `ticks>0` + `bus.consecutive_errors==0`，并把 sha / `strings_rc` / `journal_rc` / `ActiveState` 全列入显式判据；离线自检 15/15，错误 sha 板上负对照 `POSTFLASH_UNVERIFIED` rc=4（证据 `lowbat-postflash-verify-neg-20261212.json`）。

## 5. 简化代理下载器（参考 IDM/aria2/Axel/wget）

入口 `.workbuddy/scripts/microduck-proxy-download/md_proxy_download.py`：

- 固定 chunk work queue + 多连接抢块；每片 sha256 校验后装配，最终 sha256 硬校验。
- **真实 Range 探针**：HEAD 声明 `Accept-Ranges: bytes` 不算，必须实发 `Range: bytes=0-0` 且收到 206 + 1 字节才认为可分段；本轮实测服务器返回 200 全文件 ⇒ 自动退化单连接（原假绿会得到 27270B 而非 9090B，已修）。
- 404 / 拒绝连接不重试；瞬时错误线性退避；`--proxy-from-clash` 只取 `mixed-port: 7890`，不记录节点/密钥，日志中代理脱敏。
- 自检 21/21；正面真跑 9090B sha `112b39ce…` `mode=SINGLE/range_usable=false`；负对照代理未监听 rc=4。
- 证据：`proxy-downloader-real-run-20261212.json`、`proxy-downloader-neg-20261212.json`。

## 6. 固化和门禁

- `tool-registry.json` 新增 `low-battery-verify`(board-read) / `low-battery-flash`(board-write) / `proxy-download`(offline-network)，共 **45 tools**。首次误填 `network-read` 不在 `md_toolbox.py::ACCESS_RANK` 枚举内，全量门禁 `TOOLBOX_GATE_FAIL self=3` 抓出，已改回合法枚举。
- `selftest_all.sh` §4.87（15+2=17）、§4.88（21+2=23），§4.61 台账计数改 45；`tool_criteria_current=2212`。
- **源码锚点合法变更**：启动包络与热保护两个判据按 `main.rs` sha `2abc9861…` 锚定同一文件；低电补丁后 sha 变 `92f92356…`，两判据 selftest 曾失败（`source_anchors_pass` 假红）。因包络/HOME_RAMP 与 thermal 遥测逐字锚点均仍在，已显式更新两判据的 `expect_sha256` 并在代码注释记录原因；2026-12-11 的历史证据文件保留旧 sha 不回写。
- 用户级 Skill `microduck-toolbox/SKILL.md` 与 `references/tools.md` 已同步；`ship_verdict` 不变。

## 7. 未闭环

- 真实低电压触发（需可控电源或放电到 ≤7.00V）和 `alarm` 听感验证。
- “下一步提升”尚未选定；训练侧已判定软件调参到物理天花板，不在本报告内重开。
- 热保护/HOME 五项/0x0B 重校、walking 非 limp 录帧等历史未闭环项状态不变。
