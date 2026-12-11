# 证据固化：重烧/重装不会修掉错误零位（2026-12-02）

_证据类型：一手安装脚本的**源码语义证据**。板仍离线，未连板、未写寄存器、未重烧、未 git add；板上实际安装脚本版本与行为仍 **UNVERIFIED**。`ship_verdict=NOT_SHIPPABLE`。_

## 1. 一句话结论

**重装只会在本机标定文件缺项时补缺，不会覆盖已经 `calibrated=true` 的本机关节零位。**
因此把当前样机零位（ID20=2281 等）写错后，**重烧 R1 / 重装 control.48 不会把它修回正确值**；
上板第一动作必须是 **fold 基准 0x0B 重校零位 + 写回本机 TOML + 回读确认**，不是重烧。

此前这条只有 fanhao `踩坑记录.md` 的口述；现在有一手安装链路源码实现。

## 2. 版本与来源锚（先说边界）

- 来源树：`microduck-software/.upstream/kissqy-firmware/microduck-hd1910/firmware/packaging/`
  （该树 README 自述 **Microduck 0.15.1 / HD1910 control.43 / R17 V167**）。
- 与 control48 权威树的关系：`duck-control/src/deployment.rs` **字节完全相同**；
  `duck-control/src/feetech.rs`、`robotd/src/main.rs` 因 fanhao 的 trunk-IMU 改动**不同**。
  安装脚本属于上游树，**不能据此宣称板上打包脚本同版**。
- 板上是否同版：需在线后只读抓 `/opt/robot/.../packaging/rebuild-config.py` 等文件 sha256 与下表比较，
  或抓 `robotctl health`/deployment-info 的版本信息。**在此之前，以下是源码语义，不是板载行为实测。**

| 文件（源树 packaging/ 下） | 字节 | sha256 |
|---|---:|---|
| `rebuild-config.py` | 5144 | `44a79b166f2104ed09da67e0fe7ba58f325a36c612df4b68d7ed8146b479fa35` |
| `calibration-config.py` | 4864 | `c7f003b85f727d5138c6acc3a3dacdcd986db432e3c7e7f52d26a7e777060491` |
| `service.sh` | 14975 | `23b5e4ad4e7906f4df4caccf905039941d29024cbb4dcf4c8a4db311db0e9f34` |
| `hd1910-calibration.robot.toml`（随包快照） | 2778 | `b736b91117826ac5eda703179baff2b3bf94bb8405c8d211ea1e24924353d191` |
| `hd1910-calibration.template.toml`（缺项兜底模板） | 4234 | `5f3083e48ffd21787d05d70d34eeeb928c07e30dea477204ce6c67cf9bb2fba6` |

## 3. 一手链路（逐行原文要点）

### 3.1 `rebuild-config.py:58-88 prepare_calibration()` — 优先级判定

函数 docstring 原文（`:59-65`）：

> `Installation only: restore known assembled robot values where no saved ones exist.`
> `Later restarts/failure recovery never reapply the model snapshot. Calibrated`
> `local joints (and their limits) always win, then saved local data, then the`
> `explicitly supplied robot snapshot. ...`

逐关节决策（`:70-80`）：

```python
current = source_data(path, 'calibration', base)     # 先取本机现有标定
saved = read_config(saved_path(path), 'calibration') or {}
seed = read_config(base/'hd1910-calibration.robot.toml', 'calibration')
data = copy.deepcopy(current)
has_local = any(r.get('calibrated') is True for r in current['joints'])
for i, row in enumerate(data['joints']):
    if row.get('calibrated') is True: continue        # 本机已标定 → 直接跳过，不覆盖
    candidate = saved_rows.get(row['name'], {})
    if candidate.get('calibrated') is not True: candidate = seed_rows[row['name']]
    if candidate['id'] != row['id']: raise ValueError('本机标定 ID 与随包装配记录不符：'+row['name'])
    data['joints'][i] = copy.deepcopy(candidate); restored.append(row['name'])
```

IMU 分支（`:81-87`）：只有 `not has_local` 或 `imu_mount_verified is not True` 时才改
`imu_mount_quat/imu_mount_verified`，来源同样是 `saved` 优先、`seed` 次之；
**只要发生补齐或 IMU 来源变更，就置 `data['motion_enabled']=False`**（防止拿未确认的姿态直接上电）。

### 3.2 `rebuild-config.py:39-50 source_data()` — 本机文件优先

候选顺序 `(path, saved_path(path), /etc/robot/robotd.toml, fallback)`，
`fallback` 是 `hd1910-calibration.template.toml`；只有走到 fallback 才把
`motion_enabled=False` 且所有关节 `calibrated=False`（`:45-47`）。
模块常量 `:9-11` 明确目标路径是 `/etc/robot/feetech-ft5/hd1910-calibration.toml`。

### 3.3 `service.sh:170-173` → `calibration-config.py:91-93 copy()` — 覆盖写

```bash
if [[ -f $temporary_dir/hd1910-calibration.toml ]]; then
    python3 "$install_dir/calibration-config.py" copy "$temporary_dir/hd1910-calibration.toml" --output "$calibration_path"
```

```python
raw = args.path.read_bytes()
atomic_write(args.output, raw)
atomic_write(args.output.with_name(args.output.stem + ".saved" + args.output.suffix), raw)
```

⇒ 安装阶段把 `prepare` 产物**覆盖写**到目标路径，同时写一份 `.saved` 备份；
这正是下一轮 `prepare_calibration()` 会优先读的 "Saved" 来源。错误零位因此会被反复保留。

## 4. 对我们这台板的直接推论

1. 样机零位指纹（ID20=2281 / ID21=2176 / ID33≈1588 / ID34=1372）若已是 `calibrated=true`，
   **重装不会换成任何"正确"值**：`prepare_calibration()` 在 `:76` 直接 `continue`。
2. 随包 `hd1910-calibration.robot.toml` 是 **duck-10e4**（2026-10-10），ID20=**2035**，
   与板上 ID20=2281 不同——不同鸭/不同版本，**不能拿来当本机判据**，也不能靠重烧把它刷进去。
3. 若某关节缺失，补进来的零位来自 `.saved` 或随包快照，并且会置 `motion_enabled=false`；
   这会让"看起来装好了"的板仍处于未放行运动的状态——**补齐 ≠ 校准完成**。
4. 因此 **重烧不是修复路径，只是回滚/换版本的路径**。真修复链路只有：
   fold 基准 0x0B 重校 → 生成本机 TOML → 写入并回读 sha256 → `calibration-status` 复核 15 关节
   `zero_raw/direction/calibrated` → 五项判据。

## 5. 可复跑的只读复核命令（不连板也可先核本地）

```bash
F="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.upstream/kissqy-firmware/microduck-hd1910/firmware/packaging"
sha256sum "$F/rebuild-config.py" "$F/calibration-config.py" "$F/service.sh" "$F/hd1910-calibration.robot.toml"
nl -ba "$F/rebuild-config.py" | sed -n '39,88p'
nl -ba "$F/calibration-config.py" | sed -n '84,94p'
nl -ba "$F/service.sh" | sed -n '160,174p'
```

板上在线后追加（只读）：取 `/opt/robot/.../packaging/rebuild-config.py` 的 sha256 与上表比较；
再跑 `md_capture_calibration.py` 抓 `calibration-status`，用 `md_calib_forensics.py` 判本机零位是否仍是样机指纹。
**若脚本 sha256 不一致，本节的"必然保留"结论降级为"该版本未验证"，不能据此放行。**

## 6. 与其他证据的关系

- fanhao `踩坑记录.md`：口述"重烧没用" → 本文件给出源码级实现路径（升级证据等级，但仍非板载实测）。
- `docs/active/microduck-深挖-include_str编译期引用盘点-2026-12-02.md` §3：随包 TOML 与 include 上下文。
- `docs/active/microduck-重校零位上板执行单-2026-12-02.md`：唯一修复主路径（fold 基准 0x0B 重校）。
- `docs/active/microduck-站立失败根因复盘-fanhao固件与样机标定-2026-12-02.md`：样机零位根因。
