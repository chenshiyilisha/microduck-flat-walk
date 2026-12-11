# 官方 daemon ONNX load-gate 元数据契约（2026-12 develop/main）——旧结论订正 + 可执行判据

_2026-12-11。工具 `.workbuddy/scripts/microduck-stable-motion/md_onnx_loadgate_judge.py`（自检 16/16，含 12 条负对照）。证据 `.workbuddy/evidence/onnx-loadgate-20261211.json`。接入统一门禁 §4.74（+17 判据，总数 2030→2047）。_

## 结论先行

1. **旧结论过时了，必须订正。** `docs/active/microduck-policy-bundle链.md`（2026-11-06）写「官方 `open()` 完全不读 `metadata_props`；`Sha256::digest` 只记录不比较」。这对**当时的 main 快照**成立，但 2026-12 的 `pollen-robotics/microduck@main` + `microduck_rl@develop` 已经改成：**load 时读两类 ONNX 元数据并在不一致时 fail loud**。继续拿旧结论判「缺 metadata 无所谓」会踩坑。
2. **新契约两手**：`layout`（布局名，同名宽度变更要改名）、`mouth`（嘴舵归属 robot/policy）。两者都只在非空时才产生判决——**缺失/空按宽度判，放行**（`Absence is not evidence` 的镜像）。所以 legacy 61→14 无标签策略仍被新 daemon 接受。
3. **我方 16 个策略逐个真判**：13 个接受（全部 61→14 Legacy、无 layout/mouth 标签 ⇒ 新 daemon 放行），3 个拒绝（`sym_599_with_meta`=63→14 对称镜像探针、`walk56` 与 `policy.onnx`=56→14 手写 bundle，形状都不合法）。**没有假红**。
4. 这是**静态 load-gate 契约**判据：证明「新 daemon 会不会在 load 时拒」，不证明 ORT `open_warm` 零观测推理成功，更不证明真机物理动作。`ship_verdict` 恒为 `NOT_SHIPPABLE`。

## 一手来源（逐字查证，非转述）

| 文件 | 分支 | 关键内容 |
|---|---|---|
| `duck-control/src/policy.rs` | microduck@main | `family_of()`；`metadata("layout")` 非空且 ≠ `family.layout()` → `shape_error`；`MouthOwner::parse` / policy-on-no-mouth → `shape_error` |
| `duck-control/src/obs.rs` | microduck@main | `Family::{Legacy,Mouth}`；`layout()`: Legacy=`"legacy"`、Mouth=`"mouth-v1"`；`from_shape(61,14)/(65,15)`；`MouthOwner::parse`: `""`/`"robot"`→Robot, `"policy"`→Policy, else None |
| `duck-control/src/model.rs` | microduck@main | `NUM_JOINTS=15`、`MOUTH_INDEX=9`、`DEFAULT_POSITION[15]`、`MOUTH_CLOSED=-5°`、`MOUTH_OPEN=30°`、`KNEE_HOMING_OFFSET=-512` (ID 13/23) |
| `src/mjlab_microduck/layout.py` | microduck_rl@develop | `LAYOUT_NAME="mouth-v1"`、`OBS_LEN=65`、`LEGACY_OBS_LEN=61`、`MOUTH_OWNERS=("robot","policy")`、`LEGACY_OBS` |
| `src/mjlab_microduck/publish/manifest.py` | microduck_rl@develop | `SHAPES=((65,15),(61,14))`、`MODEL_API=3`、`MOUTH_MODEL_API=3`、`LEGACY_MODEL_API=1`、`check_onnx()` |

## 判据表

| 判据 | 一手规则 | 我方工具实现 |
|---|---|---|
| Family 形状 | `from_shape`: 只有 (61,14)=Legacy / (65,15)=Mouth；混合(65→14/61→15/其它) REFUSE | `family_of()` 双宽度联合查表 |
| layout 元数据 | 非空且 ≠ `family.layout()` → REFUSE；空/缺失按宽度 | `judge_graph`: layout∈{None,""} 放行，`==expected` 放行，否则 FAIL |
| mouth 元数据 | `parse(""/"robot")=Robot`、`"policy"=Policy`、其它=None→REFUSE；`policy` 且 `!has_mouth`→REFUSE | `parse_mouth()` + family 能力对照 |
| shape 静态 | rank=2、batch∈{1,-1}、float32、(1,1) 张量数、输入名 `obs` | 沿用 `verify_official_loader` 静态口径 |
| model_api（manifest 层） | 65→15 需 ≥3；>3 REFUSE；缺失不判 | `manifest_check` 可选开关 |

## 与「19 款开源人形」清单的交叉（用户 2026-12-11 给的文章）

文章 `mp.weixin.qq.com/s/UUwUAcKdVrlo-N60Oar3Xg`（GitHubStore，2026-11-02）列 19 款可自制人形。**舵机型号必须先分层，不许混借**：

- **没有一款用飞特 HD-1910**（本仓拍板型号）。Open Duck Mini 用 `xc330/xl330-M288-T`、Microban 用 XL330×19、ROBOTIS MINI 用 XL-320、其余多为 MG90S/SG90 ⇒ **舵机/总线/执行器参数一律不可直接借鉴**，官方 XL330 线与我方 HD-1910 复刻线（feetech_hls / 500k / ID1-15）是两条线（SSOT §8/订正⑧）。
- **软件方法论可借**：Open Duck Mini 的 `Isaac Gym→Sim2Sim(MuJoCo)→Sim2Real` 三段、AWD 训练框架、**Rhoban BAM 执行器辨识（与我方 BAM plant 同源）**、Onshape→MuJoCo (`prepare_robot.md`)、BC bootstrap、RL clamped-target 资源。这些都落在已固化的 sim-truth / BAM / rollout 判据族里，本轮不重复造工具。
- **我方已比它完整**：50Hz ONNX 策略 + 安全网 clamp + skeleton 数字孪生 + 多源负对照门禁，是文章里大多数教育玩具级项目不具备的。

## 边界与未闭环

- 工具只读本地 ONNX，需要 `onnx`（`.venv-mjlab` 有 1.23.2）；不写板、不发 intent。
- `layout="mouth-v1"` 只在 65→15 合法；我方目前全是 legacy 61→14，**没有 mouth 家族策略**，故 mouth owner 判据对我方是「防御性」的（防止将来误插 65→15 标签策略）。
- 新 daemon 的 `open_warm` 零观测推理、`commit_from_file` session 能否真开，静态判据不覆盖。
- 真机目视/手感、ToF 带盖标定、0x0B 零位重校、50Hz 真帧仍 BLOCKED；`ship_verdict=NOT_SHIPPABLE` 不变。
