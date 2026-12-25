# E 项：翻身与头顶地起身分离判据（2026-12-25，离线量化）

## 结论

「翻身」与「头顶地起身」按一手姿态定义拆成两个独立阶段门。**同一 S3v9 学生策略**在 2.0s handoff、12s、256-env 同仪器下，先把仰躺翻成俯卧/侧倒即可把恢复率从 `0.00% / 56.25%` 提到 `96.88% / 93.75%`（俯卧）或 `53.12% / 78.12%`（侧倒）。因此 Stage-1 翻身门应先于 Stage-2 起身门，不把 face-up 直接交给起身策略，也不依赖本板不存在的头部地面接触传感器。

## 1. 一手姿态定义与可判据化

`mr65d-src-hd1910/src/mjlab_microduck/tasks/mdp.py:4354-4399`：

- face-down = `yaw ⊗ pitch(+90°)` → `[s·cy, -s·sy, s·cy, s·sy]`
- face-up = `yaw ⊗ pitch(-90°)` → `[s·cy, s·sy, -s·cy, s·sy]`
- on side = `yaw ⊗ roll(±90°)` → `[s·cy, ±s·cy, ±s·sy, s·sy]`

`robotd/src/posture.rs:27-34` 只用 `tilt = ∠(机体系 +Z, 世界 +Z)`，`LYING_TILT_DEG=45°`；俯卧与仰躺的 tilt 都约 90°，**单靠 tilt 无法区分**，必须看机体系 +X 的世界 Z 分量：

| 姿态 | tilt | 机体系 +X 世界 Z | 机体系 +Y 世界 Z |
|---|---|---|---|
| 仰躺 face-up | ≈90° | ≈ **+1**（朝上） | ≈0 |
| 俯卧 face-down | ≈90° | ≈ **−1**（朝下） | ≈0 |
| 侧倒 side | ≈90° | ≈0 | ≈ **±1** |
| 直立 | ≈0° | ≈0 | ≈0 |

## 2. 两阶段门（预注册，未训练/未上板）

- **Stage-1 翻身门**：起点 `tilt>45°` 且 `body +X 世界 Z ≥ +0.707`（仰躺）；成功 `tilt>45°` 且（`body +X 世界 Z ≤ 0` 或 `|body +Y 世界 Z| ≥ sin45°`）；建议超时 4.0s（未经真机标定）。**不依赖 `head_floor`**：本板训练 MJCF 只有左右脚 `contype=1`，头部无地面碰撞几何，照搬会静默恒假（`md_recovery_course.py` 已标 `contact_sensor_available=false`）。
- **Stage-2 起身门**：仅 Stage-1 通过后启用；达标沿用 `md_handoff_gate.py::upright`（`tilt<30°` 且 `z>0.08m`），评估家族为 `home/rj × face-down/side`。

## 3. 分离收益（`s3v9_handoff_gate.json`）

| 家族 | home rec% | rj rec% |
|---|---|---|
| face-up（起点） | 0.00 | 56.25 |
| face-down（翻后） | **96.88** | **93.75** |
| side（翻后） | 53.12 | 78.12 |
| 翻到俯卧增益 | +96.88pp | +37.50pp |
| 翻到侧倒增益 | +53.12pp | +21.87pp |

## 4. 姿态库与自检

`recovery_course_65d_hd1910.json`（14 bank×32）中 Stage-1 相关 back/right/left 三库各 32 姿态，其中 `bottom_head_shell` 贴地几何代理命中 20/3/6 个（仅几何代理，非接触传感器）。`md_roll_getup_split.py` **20/20 自检**：4 个 yaw × 5 姿态分类、yaw 不变性、直立负对照、增益为正、无 `head_floor` 依赖、姿态库计数与 `posture.rs` 阈值一致；已登记 toolbox `roll-getup-split`，`md_unclosed_audit.py` E 项同步指向。

边界：离线判据与量化取证；四方向晋升阈值仍 `UNVERIFIED_FOR_BOARD`，未训练、未上板，`autonomous=false` / `ship_verdict=NOT_SHIPPABLE` 不变。
