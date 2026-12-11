# MicroDuck 交叉编译环境打通与板载产物（2026-12-02）

_本文件只记录离线可验证事实。编译成功 ≠ 可刷板 ≠ 可交付；`ship_verdict=NOT_SHIPPABLE` 不变。_

## 1. 结论

上一轮留下的唯一技术缺口「WSL 不能产出 aarch64 板载 artifact」已闭合：

- 在 WSL2 `MicroDuckUbuntu` 用官方 `cargo board --bins` 从 `daemon-v0.15.1@1fa8438`
  完整源码编译出 **13 个 aarch64 板载可执行二进制**，`BOARD_BUILD_RC=0`。
- 编译链全部走官方一手脚本/工具，没有 sudo/apt 安装系统包，没有改仓库基线。
- **未签名、未刷板、未生成私钥、未连板**；产物只落盘在 gitignore 的缓存目录。

## 2. 工具链（全部来自一手，按安装顺序）

| 组件 | 版本 | 来源 / 安装方式 | 落点 |
|---|---|---|---|
| rustc / cargo | 1.99.1 | WSL 既有 | 系统 |
| aarch64 rust target | stable | `rustup target add aarch64-unknown-linux-gnu` | `~/.rustup` |
| cargo-zigbuild | 0.24.1 | `cargo install --locked cargo-zigbuild` | 独立 `CARGO_HOME/bin` |
| Zig | 0.17.1 | `https://ziglang.org/download/0.17.1/zig-x86_64-linux-0.17.1.tar.xz`，断点续传三段 | `~/.local/opt/zig-0.17.1` |
| aarch64 sysroot | Debian trixie arm64 | 官方 `scripts/cross-sysroot.sh`，解包 18 个 .deb，不安装 | `~/.local/opt/duck-aarch64-sysroot` |

关键坑（都按一手纠正，不是自己推的）：

1. `cargo board` 的 alias 是 `zigbuild --release --target aarch64-unknown-linux-gnu.2.31`
   （官方 `.cargo/config.toml:24`），不是普通 `cargo build`。glibc 2.31 用来钉住**构建主机**
   的 glibc 上限（官方 config 注释原文）。
2. 第一次编译失败在 `glib-sys 0.21.5`：缺 `glib-2.0.pc`。根因不是「装不上」，是
   `PKG_CONFIG_PATH=/usr/lib/aarch64-linux-gnu/pkgconfig` 指向了**不存在的**交叉 sysroot。
   官方自带 `scripts/cross-sysroot.sh` 就是解法，它会解包机器人自己 trixie 的 18 个 arm64 包，
   产出 7 个 pkg-config 模块（`gstreamer-*`、`gstreamer-webrtc-1.0`、`gstreamer-sdp-1.0`、`libudev`）
   并 `PKG_CONFIG_LIBDIR` **替换** host 搜索路径，避免误用 host 库（脚本 `L45-51` 原文）。
3. 官方脚本写 `sh scripts/cross-sysroot.sh`，但仓库 checkout 到 Windows 是 CRLF，
   `sh` 在 WSL 上报 `set: Illegal option -` 和 `$'\r': command not found`。
   解决：`tr -d '\r'` 成临时脚本再 `bash` 跑，**不改仓库文件**。
4. `| tail` 会吞 rc：第一次 `BOARD_BUILD_RC=0` 是 tail 的成功码，实际 build failed。
   重跑改为 `cargo board > /tmp/board-build.log 2>&1` 再取 `$?`，才是真 rc。

## 3. 可复现命令（WSL2）

```bash
# 一次性前置（已在本机完成）
rustup target add aarch64-unknown-linux-gnu
export CARGO_HOME="/mnt/e/WorkBuddy/2026-10-23-08-26-15/.upstream/firmware-deep-dive-20261202/.cargo-home-wsl"
cargo install --locked cargo-zigbuild
# Zig 0.17.1 tarball 解到 ~/.local/opt/zig-0.17.1

cd "/mnt/e/WorkBuddy/2026-10-23-08-26-15/.upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full"
export DUCK_SYSROOT="$HOME/.local/opt/duck-aarch64-sysroot"
tr -d '\r' < scripts/cross-sysroot.sh > /tmp/cross-sysroot-lf.sh
bash /tmp/cross-sysroot-lf.sh          # rc=0；--check 也 rc=0

# 每次编译
export PATH="$CARGO_HOME/bin:$HOME/.local/opt/zig-0.17.1:$PATH"
export CARGO_TARGET_DIR="/mnt/e/WorkBuddy/2026-10-23-08-26-15/.upstream/firmware-deep-dive-20261202/.cargo-target-wsl"
export PKG_CONFIG_SYSROOT_DIR="$DUCK_SYSROOT"
export PKG_CONFIG_LIBDIR="$DUCK_SYSROOT/usr/lib/aarch64-linux-gnu/pkgconfig:$DUCK_SYSROOT/usr/share/pkgconfig"
export PKG_CONFIG_ALLOW_CROSS=1
export RUSTFLAGS="-L $DUCK_SYSROOT/usr/lib/aarch64-linux-gnu"
cargo board --bins > /tmp/board-build.log 2>&1
echo "rc=$?"                            # 必须通过重定向取真 rc，不接 | tail
```

## 4. 产物与验证

输出目录：`.upstream/firmware-deep-dive-20261202/.cargo-target-wsl/aarch64-unknown-linux-gnu/release/`

| 二进制 | 大小 | 二进制 | 大小 |
|---|---:|---|---:|
| btd | 4,956,016 | padd | 3,371,904 |
| configd | 6,042,408 | robotctl | 4,349,080 |
| duck-bench | 2,149,544 | robotd | 5,638,120 |
| mediad | 10,917,320 | sounds | 1,152,704 |
| pet-detect | 1,418,000 | tofd | 3,431,200 |
| pet-features | 1,254,680 | updaterd | 10,493,176 |
| xtask | 1,735,512 | （共 13 个可执行二进制） | |

验证（不是只看 rc）：

- `file robotd`：`ELF 64-bit LSB pie executable, ARM aarch64, ... stripped`
- `readelf -h robotd`：`Machine: AArch64`, `Class: ELF64`
- `readelf -W --version-info robotd` 的 GLIBC 需求最高 **GLIBC_2.30** ≤ 钉住的 2.31 floor
- `btd/configd/mediad/padd/robotctl/robotd/tofd/updaterd` 逐个 `file` 均为 `ARM aarch64`

## 5. 这批产物能做什么、不能做什么

能做：

- 作为 L2 实验线的**可再生产物来源**：将来若真要 fork 改 daemon，有本地编译闭环，
  不再依赖「官方 CI 才有二进制」。
- 给 `dev-push.sh` / `xtask package` 提供真实的 aarch64 输入（不刷板也能打包验签流程）。
- 对比板载 control.48 与官方 v0.15.1 的 `strings` / 行为差异（同一性比对的实物基础）。

不能做（硬边界）：

- **不能替代 0x0B 重校零位**：样机 `zero_raw` 让策略观测 14 槽同时带常值偏移，刷任何二进制都救不了。
- **不能直接刷板**：板上 R17 四条私有 gate 在官方源码零命中，但在项目内 kissqy
  control.43 源码里可读（见 `microduck-R17私有gate源码级深挖-2026-12-02.md`）；
  刷官方会丢掉这些 gate，且板 API 版本 / 是否 dev board 仍 UNVERIFIED。
- **未签名**：私钥未生成、未回显、未进仓库；`dev-push.sh` 仍只做过只读核对。
- **未跑 `scripts/board-test.sh`**：它还要 Docker + binfmt 在 arm64 容器里跑二进制；
  WSL 无 Docker，本机也没有 qemu-aarch64，所以「产物能在板上跑」仍是 UNVERIFIED。
  已做的只是交叉链接 + 架构/glibc 静态验证。

## 6. 状态

- 基线锚点 `.upstream/studio-baseline/SOURCE_ANCHOR.md` 未改；fork HEAD 仍
  `1fa84386f07884e27866411bc1ba166977bced95`；未 `git add`。
- 工具链与产物全部落在 `.upstream/firmware-deep-dive-20261202/` 的 gitignore 缓存或 WSL `~/.local/opt`，
  不进版本库。
- 五项判据仍全 FAIL，`ship_verdict=NOT_SHIPPABLE`；上板第一动作仍是**换掉样机零位**。
