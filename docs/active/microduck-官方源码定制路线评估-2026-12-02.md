# 官方源码定制路线评估：能不能按官方的来定制（2026-12-02）

_离线评估；`live_hardware_accessed=false`，`ship_verdict=NOT_SHIPPABLE` 不变。_
_一手来源与证据等级见 `.upstream/firmware-deep-dive-20261202/README.md`；本文件只做决策与边界，不改基线、不刷板。_

## 0. 结论

**可以，而且比逆向 fanhao 更干净；但必须走“双线”，不能拿官方 main 直接覆盖现有镜像。**

- 官方 `pollen-robotics/microduck` 是同一台机器人的上游语义，不是旁系参考：
  `duck-control/src/model.rs:15-19` 的 `JOINT_IDS` 就是 `20-24/30-34/10-14`，
  `DEFAULT_POSITION` 与我们 HOME 角逐项一致。
- 但板载 R17 是叠在 `daemon-v0.15.1@1fa8438` 上的定制层（fanhao `踩坑记录.md:348-350`）。
  四条 R17 报错文本在两版官方源码里 grep 零命中 ⇒ **官方源码是语义权威，不是板上行为权威**。
- 推荐：**当前 fanhao control.48 镜像继续作为运行/回滚基线；另起 v0.15.1 fork 作为定制实验线。**
- 最重要：**定制不能替代本机重校零位。** 样机 zero_raw 会让策略观测的 14 个槽同时带常值偏移
  （`duck-control/src/obs.rs:356-383`），刷任何固件都救不了 OOD 输入。

---

## 1. 分四层定制，风险差一个数量级

| 层 | 可改什么 | 是否编译/刷机 | 风险 | 当前建议 |
|---|---|---|---|---|
| L0 配置层 | `robotd.toml`、`zero_raw`/`dir`/HOME、`imu_mount_quat`、policy manifest | 否 | 低 | **先做**，工具链已备齐 |
| L1 客户端层 | `robotctl`/`monitor`/Studio/NDJSON 工具、状态监测 | 否（改客户端） | 中 | 已按一手 wire 字段做完，继续补展示 |
| L2 daemon 层 | `robotd/src` 状态机、safety gate、gain；`duck-control/src` obs/control | 是：fork→编译→签名→SSH 安装 | 高 | 仅当 L0 后仍被 R17 gate 卡住才做 |
| L3 策略层 | ONNX policy / manifest / 训练配方 | 是（模型安装） | 很高 | 必须在 L0 闭环后再碰 |

L2 是用户说的“按官方定制”的真正含义；L0/L1 是现在离线就能推进的部分。

---

## 2. 官方原文给出的 L2 路径（不是推的）

出处：`docs/robot/dev-push.md`、`docs/robot/install-dev.md`（已抓到
`.upstream/firmware-deep-dive-20261202/pollen-v0.15.1/docs/robot/`）。

1. **一条命令闭环**：`scripts/dev-push.sh` 本机构建 → 打包 → 签名 → 复制到板上 `~/duck-sideload`
   → `robotctl update apply --from` → 等各 daemon 报新版本（`dev-push.md:1-7,74-95`）。
2. **验证不安装**：`scripts/dev-push.sh --dry-run <board>` 会走签名、hash、兼容性、解包和单元检查，
   但不切 `current`、不重启 daemon（`:177-186`）。
3. **只编译不刷板**：`cargo board --bins`（`:213-224`），`cargo board` 是带板载 target 与 glibc floor 的
   `cargo zigbuild`，定义在 `.cargo/config.toml`。
4. **回滚是普通命令**：`sudo robotctl update rollback daemon`（`:114-120`）；健康门禁失败会自动回滚。
5. **交叉编译二选一**：`cargo install cargo-zigbuild --locked` + `zig`，或者每次加 `--docker`（`:20-32`）。
6. **签名不是障碍，但必须是 dev board**：官方团队私钥在 `~/.duck-keys/team.dev.key`，我们没有。
   但板子是我们自己的，可以按 `install-dev.md:192-220` **生成自己的密钥对**：
   公钥装成 `/etc/robot/trusted_keys/<name>.dev.pub`，`/etc/robot/updater.toml` 里
   `allow_dev_keys = true`，重启 `updaterd`，然后 `DUCK_DEV_SECRET_KEY` 指向自己的私钥。
   私钥不进仓库、不上板；公钥只上板。
7. **sideload 目录不能放 `/tmp`/`/var/tmp`**：`updaterd.service` 有 `PrivateTmp=yes`，它会看自己的私有
   `/tmp`（`:259-265`）。这与我们“资料不放临时目录”的规矩正好同向。
8. **旧板 API 陷阱**：`apply --from` 需要 API v7（首见于 0.5.0），更老的板要先 `--bootstrap` 一次
   （`:226-237`）。我们板上 API 版本 **UNVERIFIED**，上板先读 `robotctl version`/`robotctl health`，不猜。
9. **版本号要锁死**：fanhao `踩坑记录.md:348-350` 已写明 R17 基座是 `daemon-v0.15.1@1fa8438`，
   官方 `install.sh` 默认装最新版会破坏一致性；fork 起点必须是这个 commit，不是 `main`，
   装完 `auto_apply` 保持 `"off"`。

---

## 3. 本机现状（已实测，不是“装不上”）

| 检查项 | 结果 |
|---|---|
| Windows host `rustc/cargo` | PATH 中无 |
| WSL2 `MicroDuckUbuntu` | `rustc 1.99.1 (58cf8f9c3 2026-10-13)`，`cargo 1.99.1 (5f94df478)`，x86_64 |
| WSL2 `zig` / `cargo zigbuild` / `docker` | Zig 0.17.1 + cargo-zigbuild 0.24.1 **已补齐**；Docker 仍无 |
| WSL2 aarch64 sysroot | 已用官方 `scripts/cross-sysroot.sh` 产出 Debian trixie arm64 sysroot，`--check` rc=0 |
| 板 | 离线；API 版本、是否 dev board、签名状态均 UNVERIFIED |

⇒ WSL2 里纯 Rust 单测（80/80 + 53/53）与 `cargo board --bins` 交叉编译均已跑通：
产出 13 个 aarch64 可执行二进制，`robotd` GLIBC 需求最高 2.30 ≤ 钉住的 2.31 floor。
**但这只是编译闭环，不是刷板闭环**：未签名、未连板、`scripts/board-test.sh` 因无 Docker/qemu
未跑（产物能在板上跑仍 UNVERIFIED）。详见
`docs/active/microduck-交叉编译环境打通与板载产物-2026-12-02.md`。

---

## 4. 换成官方行为会变什么（必须提前接受）

- `enable` 前置只有 **policy loaded + fresh sample**；`init` 不需要 policy。
  状态机 `Limp → Homing（2 s ramp）→ Ready`（`robotd-design.md:705-743`）。
- `fallen` 官方默认 **gates nothing**（末轮更正：旧表述里的 `[safety] fall_limp/fall_recover` 已删除；现行是 `[safety].limp_fall`，默认 false，见 `docs/design/robotd-design.md:542-544,553` 与 control48 `deploy/robotd.toml:284`）
  （`:536-544`、`cheatsheet.md:472-475`）。
- R17 的四条 gate 在官方源码零命中 ⇒ **刷官方后这些 gate 会消失**。
  这会让 `enable` 更容易，但同时也少了一层安全；若要保留，必须在 fork 里显式实现、
  写清阈值出处，并带负对照自检，不能“继承后假装一直都在”。
- `at the home pose` 是 bring-up 成功的日志（`robotd/src/main.rs:2770`），不是失败。
- `gain` 官方默认 200、站立 ratio 0.8 ⇒ 站立预期 ≈160（`control.rs:56-72,729-736`）。
- `init`/`relax` 是每 tick 取一次的请求，20 ms 内后到覆盖先到 ⇒ 命令间至少留 20 ms。
- 策略观测 14 槽是 `position − DEFAULT_POSITION`（`obs.rs:356-367`），零位错就是 OOD。

---

## 5. 推荐顺序（先救站立，再谈定制）

- **Step A｜现在（离线）**：不动 fanhao 基线。把 v0.15.1 完整源码 clone 到 `.upstream/` 锁 commit，
  在 WSL2 跑纯逻辑测试；写 fork README 记录“来源/版本/允许改什么”。不刷板。
- **Step B｜上板第一动作**：在当前 fanhao control.48 镜像上按执行单做 fold 基准 0x0B 重校、
  写本机 zero/dir/HOME/IMU、复核五项判据。**不要先刷固件。**
- **Step C｜仅当 B 之后仍被 R17 gate 卡住**：建 `md-official-v0.15.1` 分支，
  只移植已验证的最小差异（IMU mount、zero/dir/HOME；如决定保留 gate，再显式实现），
  生成自签 dev key → `--dry-run` → `dev-push` → `robotctl health`/`version` → 必要时 rollback。
- **Step D｜B 或 C 闭环后**：再定制 Studio 与策略。

---

## 6. 本轮离线准备完成情况（2026-12-02 10:30–10:40）

1. ✅ **完整源码已锁**：`.upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full/`
   `git rev-parse HEAD = 1fa84386f07884e27866411bc1ba166977bced95`，371 文件，
   `FORK_NOTE.md` 写清来源/允许/禁止。未改 fanhao 基线，未 `git add`。
2. ✅ **WSL 出网已打通，纯测试全绿**（10:50–10:58 续做）：新建 `C:\Users\hejih\.wslconfig`
   `[wsl2] networkingMode=mirrored / autoProxy=true`，`wsl --shutdown` 后 WSL 自动获得
   `http_proxy=http://127.0.0.1:7897`，`index.crates.io/config.json` 返回 200。
   `cargo test -p duck-control`：80 passed；`cargo test -p duck-ipc-proto --lib`：53 passed；
   两者 rc=0。仅改了用户级 WSL 配置（原文件不存在），未改系统 portproxy。
3. ✅ **自签 dev key 执行单已写并校正命令**：`docs/active/microduck-自签dev-key与官方推送执行单-2026-12-02.md`。
   **实际可执行命令是 `cargo run -q -p xtask -- keygen --kind dev --name md-local --out ~/robot-keys`**：
   官方设计文档 `updater-design.md:305` 写的 `cargo xtask keygen` 在本仓库没有 alias
   （根 `.cargo/config.toml:22-24` 只定义 `board`），实测 `cargo xtask keygen --help` rc=101，
   `cargo run -q -p xtask -- keygen --help` rc=0。
   `xtask/src/main.rs:128-150,469-533` 保证拒绝写进仓库、私钥 mode 0600、`.dev.pub` 是 gating 关键。
   私钥未生成、未回显、未进仓库。
4. ✅ **L1 只读就绪检查已加**：`.workbuddy/scripts/microduck-stand-walk/md_push_readiness.py`
   读 `robotctl version`/health、`allow_dev_keys`、`trusted_keys`、`DEV BOARD` 标记与 API 版本；
   默认只读、SSH 指纹锚定、16/16 自检含负对照，已纳入 `selftest_all.sh`。板离线，全部 UNVERIFIED。

## 7. 状态不变项

- 未连板、未写寄存器、未重烧、未 `git add`；`.upstream/studio-baseline/` 未改。
- 五项判据仍全 FAIL；真机站立/走路/校零/Noise/整机门禁仍 `UNVERIFIED`。
- `ship_verdict=NOT_SHIPPABLE`。下次上板第一动作仍是**换掉样机零位**，不是刷固件。
