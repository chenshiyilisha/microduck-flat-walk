# MicroDuck include_str!/include_bytes! 编译期引用盘点（2026-12-02）

_只读取证；板仍离线。本轮没有连板、没有写寄存器、没有重烧、没有 git add。_
_结论边界：源码语义证据 ≠ 板载行为证据；下文所有"不会烘焙进二进制"都只针对已核对的源码版本。_

## 1. 盘点口径

- 扫描范围：`.upstream/` 下所有 `.rs`，排除 `.cargo-home-wsl/`（crates.io 依赖）、`target/`、`.git/`。
- 全 `.upstream` 共 **26 处** `include_str!`/`include_bytes!` 引用；其中 2 处来自两份不完整快照
  (`pollen-main/robotctl/src/duck.rs:23` 缺 `assets/duck.bin`、`pollen-v0.15.1` 的部分拷贝），不是我们使用的权威树。
- 权威树取 `control48-source-20261202/microduck-hd1910/firmware` 与
  `firmware-deep-dive-20261202/pollen-v0.15.1-full`，共 **24 处**：原为 11 处本地存在、13 处在裁剪的 control48 树中缺失。
- 13 处引用对应 **12 个唯一文件**，全部可在完整源码树 `microduck-software/.upstream/kissqy-firmware/microduck-hd1910/firmware`
  按相同相对路径找到；**2026-12-02 已按原相对路径回填进 control48 树**，未改任何 `.rs`。
  回填清单 `INCLUDE_BACKFILL_MANIFEST.json` 记录 12 文件 sha256；审计工具不带交叉解析树实跑
  `24 refs / 24 present / 0 missing / AUDIT_OK`，清单校验 `MANIFEST_OK checked=12`。

## 2. 原缺失的 13 处全部是测试夹具，不会把样机零位烘焙进运行时

| 引用 | 位置 | 上下文性质 | 本地全树可解析 |
|---|---|---|---|
| `packaging/hd1910-calibration.robot.toml` | `feetech.rs:3124`、`robotd/src/main.rs:9192` | 都位于 `#[test] fn` 内（写临时文件后测校验/启动） | 是 |
| `duck-control/tests/fixtures/feedforward.onnx` | `robotd/src/main.rs:6333` | `#[test] setting_a_skill_keeps_what_the_call_left_out` | 是 |
| `test-data/walk-teacher14000` 与 `packaging/models/67ad…` 的 contract/runtime（4 处） | `deployment.rs:652,700,892,936` | `deployment.rs:648` 起 `#[cfg(test)] mod tests` | 是 |
| `policies/{walk,stand,sitstand,roulade,ground_pick}/deployment-contract.json` | `deployment.rs:659,847,965,1018,1019` | 同上 | 是 |
| `policies/walk/deployment-execution.json` | `deployment.rs:802` | 同上 | 是 |

**直接结论**：control48 裁剪树缺的是 `packaging/` 与 `policies/` 目录，不是源码缺失。
`#[cfg(test)]` 的 include 在 `cargo build --bins` 不进入二进制，因此**不会因为本地缺这些文件而把某只样机的
zero_raw 编译进 robotd**。上一轮"推送定制固件"路线不受这条影响。

## 3. 随包标定 TOML：新证据，且再次说明重烧不是解法

被 include 的 `packaging/hd1910-calibration.robot.toml` 首行原文：
`Current duck-10e4 calibration supplied by robot owner on 2026-10-10.`
`Installation retains an existing valid local calibration; fills only missing joints.`
解析其 15 关节：`motion_enabled=true`、`imu_mount_verified=true`、`imu_mount_quat=[0.037577263,0.701353391,-0.035866967,0.710918372]`，
ID20=**2035**、ID21=2176、ID33=1599、ID34=1372。

- 与板上样机指纹（ID20=**2281**、ID21=2176、ID33≈1588、ID34=1372）**只有 3/4 对得上，ID20 差 246 counts**。
  所以这份"duck-10e4"快照与 fanhao 镜像里的样机不是同一份逐字数据——**不同版本/不同鸭，不能混用做判据**；
  我们的 `SAMPLE_MARKERS` 仍以 fanhao 一手踩坑记录为准。
- 上一句注释不是空话，安装链路有一手实现：
  - `packaging/rebuild-config.py:58-87 prepare_calibration()`：`calibrated=true` 的本机关节优先保留，
     Saved 次之，只有缺项才从 `hd1910-calibration.robot.toml` 补齐；发生补齐或 IMU 来源变更时把 `motion_enabled=false`。
  - `packaging/service.sh:170-173` → `calibration-config.py:91-93 copy()`：写目标文件与 `.saved` 备份（覆盖式写）。
  ⇒ **重烧/重装会保留板上已标为 calibrated 的错误零位**，只会补齐缺项。这是"重烧 R1 镜像不是解法"的源码级证据
  （此前只有 fanhao `踩坑记录.md` 的口述证据）。完整逐行证据、脚本 sha256 锚、板上复核命令已固化进
  `docs/active/microduck-证据固化-重烧重装不会修掉错误零位-2026-12-02.md`。
- 版本边界：完整树 README 提到 control.43；`deployment.rs` 与 control48 裁剪树 `diff` **完全相同**，
  `feetech.rs` 因 fanhao 的 trunk-IMU 改动**不同**。上述安装链路来自上游树，板上二进制是否一致仍 **UNVERIFIED**。

## 4. 运行时 include（存在，但与五项判据无直接关系）

| 文件 | 引用 | 语义 |
|---|---|---|
| `mediad/src/web.rs:45-66` | `../webclient/index.html` | 服务页面编译期烘焙；注释明说是为避免 `ProtectSystem=strict` 下运行时读文件、避免"这机器人到底服务哪个页面"有两个答案 |
| `kinematics/src/lib.rs:36` | `../assets/alpha/robot_walk.xml` | Alpha 机器人 MJCF 烘焙进库；与本机 MicroDuck 站立验收无关 |
| `robotctl/src/duck.rs:23` | `../assets/duck.bin` | CLI 的 ASCII 图案 |
| `sounds/src/chorale/mod.rs:481,491,507` | `scores/*.duckscore`/`*.mid` | 音库素材 |

## 5. 落地与状态

- 工具 `md_include_audit.py`：`--root`（可多次）+ 可选 `--resolve-root` 交叉解析，输出 `AUDIT_OK / MISSING_REFS`；
  新增 `--verify-manifest <清单>` 校验回填文件存在性与 sha256（`MANIFEST_OK / MANIFEST_MISMATCH`）。
  自检 **5/5 → 8/8** 含负对照（缺引用必须变红、交叉解析/清单齐全变绿、篡改或缺失清单文件变红），
  真实两树实跑 `AUDIT_OK` rc=0，回填清单实跑 `MANIFEST_OK checked=12` rc=0；真实错-hash 清单负对照 rc=3。
- `selftest_all.sh` 纳入新工具判据 **269 → 274 → 277**，并新增回填清单 12 文件实文件校验（5/4 段）。
- 板仍离线；未连板、未写寄存器、未重烧、未 git add；五项判据 UNVERIFIED，`ship_verdict=NOT_SHIPPABLE`。
- 执行单主路径不变：fold 基准 0x0B 重校仍是上板第一动作；本节只加强了"重烧为何无效"的源码证据，
  并确认新加的 `md_config_freeze.py` / `md_runtime_consistency.py` 已编入执行单 §2.3/§8/§12。
