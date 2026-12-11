# MicroDuck gate 观测面深挖：busStatus 与 monitor 的字段边界

日期：2026-12-02
一手来源：`microduck-software/.upstream/kissqy-firmware/microduck-hd1910/firmware/`（kissqy control.43，HEAD `c32a65c`，api 40）
版本边界：板上是 fanhao control.48。**语义来自 control.43 一手源码；control.48 是否同构 UNVERIFIED**，上板只读回读确认。
借鉴边界：只读源码，未改任何上游仓库；源码层借鉴恒 0。

---

## 1. 本轮翻案：我们一直在看错的观测面

此前五项判据走 `robotctl monitor --json`，R17 gate 取证器吃手工 report。本轮逐字核对 wire 定义：

| 观测面 | 一手定义 | 含 gate 条件？ |
|---|---|---|
| `robotctl monitor --json` | `duck-ipc-proto/src/lib.rs:3735-3742`：`policy` / `safety` / `joints` / `targets` | **否**。只有 `safety.gravity`/`gain`/`fallen`，没有任何 gate 标志 |
| `robot.busStatus` | `robotd/src/raw_stream.rs:130-148`：`native` = `feetech_snapshot::Dynamic` + `metadata` | **是**，四个 Conditions 全在里面 |

⇒ 想判"到底是哪条 gate 拒绝"，吃 monitor 帧永远算不出来，只能读 `robot.busStatus`。

### 板上读 busStatus 的真实通道（不自造 CLI）

- `robotctl` **没有** busStatus 子命令（全树 grep 零命中）。
- fanhao Studio 一手 helper 走 Unix socket `/run/robotd.sock`，一行 JSON-RPC 2.0：
  `{"jsonrpc":"2.0","id":1,"method":"robot.busStatus","params":{}}`（`microduck-helper:119,255-270`）。
- 新工具 `md_capture_busstatus.py` 严格复用这三件事：socket 路径写死、方法名写死、无参。

---

## 2. 三条被纠正的语义（都会造成假判）

### 2.1 `home_phase` 不是"姿态到位"

`robotd/src/main.rs:3481`：

```rust
home_phase: bringup == Bringup::Ready && !in_limp_fall && !powered_off,
```

它是**启动阶段标志**，跟关节角/倾角无关。此前把它理解成"回 HOME 到位"是错的。
从 busStatus 映射只能用 `mode=="motion" && phase=="control"` 近似，取证器输出里已显式标注 `home_phase_source`。

### 2.2 `imu_mount_verified` 不会自动置位

`robotd/src/feetech_commissioning.rs:592-611`：只有显式 `verify-imu --confirmed` 才写 `imu_mount_verified = true` 并持久化；缺 `--confirmed` 直接拒绝。
`duck-control/src/feetech.rs:913-921`：`motion_enabled` 还要求 15 关节全 calibrated 且 min/max 已测。

样机镜像里这个字段是 `true`（fanhao `踩坑记录.md:183-186`），但那是**继承标记，不是本机物理事实**。本机已改 `imu_mount_quat`，仍需现场复核该标记。

### 2.3 `stable_samples` 的累加条件

`home_start.rs:143-155`：只有四个 Conditions **且** 关节误差 ≤5° **且** 倾角 ≤10° 全过才 `stable += 1`；任一失败清零；相邻好帧间隔 >80ms 也清零。
不是"看到 3 帧数据就算 3 帧"。取证器 `stable_from_rows()` 按此实现，并用坏帧/超时帧做负对照。

---

## 3. 一个会造成假绿的字段陷阱

`home_start.rs:100-109` 比较的目标是 `duck_control::deployment::home()` 的 **HOME 绝对角数组**，不是 `monitor.targets`（策略输出）。

- `deployment.rs:75-80`：`home()` 返回 export contract 里加载的 HOME；未安装时退回 `DEFAULT_POSITION`。
- `model.rs:284-288`：`DEFAULT_POSITION = [0, −0.0873, −0.4579, −0.0049, 0.453, 0.3491, 0.3491, 0, 0, 0, 0, 0.0873, 0.4579, 0.0049, −0.453]`（诊断口径）。
- 若误用 `monitor.targets` 当目标，策略目标恰好等于实测关节角时会给出"完美跟随"的假绿。

取证器已用负对照固定这个语义：`neg_monitor_targets_not_used` 构造 `targets=[0]*15` 而 `joints=HOME`，必须仍判 ready。上板若拿到 export contract 的 HOME，用 `--home-angles` 覆盖诊断默认值。

---

## 4. 本轮落地的工具

### `md_capture_busstatus.py`（新增，只读）
- SSH 指纹连接时锚定；口令 stdin 一次读入，不进 argv/文件/日志
- 板上 only `python3 -c` 发一行固定 JSON-RPC，无参、不 sudo、不写寄存器
- 输出逐帧 NDJSON + meta（墙钟/方法/指纹/有效帧数），默认 5 帧、间隔 0.15 s
- 自检 15/15，含方法/路径被改坏的负对照

### `md_gate_forensics.py --from-busstatus`（扩展）
- 一手字段映射：
  - `all_joints_fresh` ← `native.all_joints_fresh`
  - `imu_ready` ← `native.imu_ready && native.metadata.imu_mount_verified`
  - `torque_confirmed` ← `native.torque_state_confirmed == true && held_joint_ids 为空`
  - `positions` ← monitor.joints；`gravity` ← monitor.safety.gravity；`targets` ← HOME 绝对角
- **缺字段标 UNVERIFIED，不假判 PASS/FAIL**（CLI 实测 rc=3）
- 自检从 26 → 38，新增 12 条映射/稳定帧负对照
- CLI 双场景真跑：全字段 PASS rc=0；删 `imu_ready` → UNVERIFIED rc=3

---

## 5. 上板后的最小动作

```bash
# 1) 抓 gate 观测面（只读）
printf '%s\n' '<口令>' | MD_HOST=<板IP> $PY md_capture_busstatus.py \
    --samples 5 --out E:/tmp/md-busstatus.json
# 2) 抓同批 monitor 帧
printf '%s\n' '<口令>' | MD_HOST=<板IP> $PY md_capture_frames.py --seconds 12 \
    --out E:/tmp/md-frames.ndjson
# 3) 判到底是哪条 gate 拒绝
$PY md_gate_forensics.py --from-busstatus E:/tmp/md-busstatus.json \
    --monitor E:/tmp/md-frames.ndjson
```

仍先做 L0 零位重校（0x0B），不是刷固件；上面三条是**重校后**用来定位 gate 的只读工具。
`ship_verdict=NOT_SHIPPABLE` 不变；control.48 阈值与 HOME 来源仍需上板只读确认。
