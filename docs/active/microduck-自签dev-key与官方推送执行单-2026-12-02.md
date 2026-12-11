# 自签 dev key 与官方推送执行单（2026-12-02）

_离线准备；`live_hardware_accessed=false`，`ship_verdict=NOT_SHIPPABLE` 不变。_
_命令出处：`.upstream/firmware-deep-dive-20261202/pollen-v0.15.1/docs/robot/dev-push.md`、
`install-dev.md`、`docs/design/updater-design.md`、`xtask/src/main.rs:128-150,469-533`。_
_本执行单只写“当 L2 被触发时怎么做”，当前不生成密钥、不连板、不刷入。_

## 0. 前置判定（不满足就不要往下走）

1. 当前 fanhao control.48 镜像已完成 fold 0x0B 重校 + 本机 TOML 安装，五项判据有明确结果；或
2. 重校后仍被 R17 gate 拒绝，且板上日志/字段能证明断点在 gate，而不是零位、policy 加载或新样本。
3. fork 起点锁 `daemon-v0.15.1@1fa84386f07884e27866411bc1ba166977bced95`，不是官方 `main`。
4. `/etc/robot/updater.toml` 的 `auto_apply = "off"`（fanhao `踩坑记录.md:348-350`），否则官方更新会把 fork 换掉。

## 1. 本机现状（已实测，别误判成“装不上”）

| 项 | 结果 |
|---|---|
| WSL2 `MicroDuckUbuntu` | rustc/cargo 1.99.1 可用；`cargo metadata --no-deps --offline` rc=0，23 个 workspace 包 |
| cargo 依赖下载 | **已打通**：`C:\Users\hejih\.wslconfig` 新建 `[wsl2] networkingMode=mirrored / autoProxy=true` 并 `wsl --shutdown` 后，WSL 自动获得 `http_proxy=http://127.0.0.1:7897`，`index.crates.io/config.json` 返回 200；`duck-control` 80/80、`duck-ipc-proto` 53/53 通过 |
| zig / cargo-zigbuild / Docker | WSL 内三者仍无 ⇒ 不能 `cargo board --bins` / `dev-push.sh`，但纯 Rust 测试与 `xtask keygen` 已可跑 |
| 命令入口校正 | 官方设计文档写 `cargo xtask keygen`，但 v0.15.1 根 `.cargo/config.toml:22-24` 只定义 `board` 别名；实测 `cargo xtask keygen --help` rc=101（no such command），正确写法是 `cargo run -q -p xtask -- keygen ...`（rc=0） |

## 2. 生成自己的 dev key（官方 xtask，不进仓库）

在 WSL 的源码 clone 根目录执行；`--out` 必须是仓库外路径，否则 `xtask` 会拒绝：

```bash
cd "$HOME/.../pollen-v0.15.1-full"
cargo run -q -p xtask -- keygen --kind dev --name md-local --out "$HOME/robot-keys"
```

实测入口：`cargo xtask keygen --help` → rc=101 `no such command: xtask`；
`cargo run -q -p xtask -- keygen --help` → rc=0 并打印 `--kind/--name/--out` 参数。
官方设计文档 `updater-design.md:305` 的 `cargo xtask keygen` 是概念写法，本仓库没有该 alias。

官方 `xtask/src/main.rs:498-500,526,529-533` 保证：

- 输出 `md-local.dev.pub` + `md-local.dev.key`；
- dev key **故意不加密**，私钥 mode `0600`；
- `.dev.pub` 这个文件名是 load-bearing：`KeyRing` 只在 `allow_dev_keys = true` 时才认它；
- 同名文件已存在会拒绝覆盖；路径在仓库内会拒绝写入。

**纪律**：私钥只在 `$HOME/robot-keys` 与内存环境变量里出现；不进 `.upstream/`、不进仓库、不回显、不写进任何文档。

## 3. 把公钥装到板上（dev board 两半缺一不可）

板当前离线；以下仅是触发时的命令模板，IP 用现有记录 `192.168.50.216`，上线后先跑 `md_board_discover.py` 复核。

```bash
scp "$HOME/robot-keys/md-local.dev.pub" microduck@192.168.50.216:~/
ssh microduck@192.168.50.216 '
  sudo cp ~/md-local.dev.pub /etc/robot/trusted_keys/md-local.dev.pub
  sudo sed -i "s/^allow_dev_keys.*/allow_dev_keys        = true/" /etc/robot/updater.toml
  sudo systemctl restart updaterd
'
```

出处：`install-dev.md:192-220`。注意两点：

- 文件名必须以 `.dev.pub` 结尾，否则会被当 release key 信任，dev gating 失效。
- `grep -c 'DEV BOARD' /var/lib/robot/provision.log` 是**官方 provision 流程**留下的标记；
  如果板不是走官方 `provision-board.sh` 装起来的，手动装 key 后这个数可能仍是 0。
  真实验收以 `--dry-run` 的签名校验和 `robotctl update apply --from` 的健康门禁为准，不拿 grep 当唯一判据。

## 4. 推送前只读检查

先用本轮新增的 `md_push_readiness.py`（配套 L1 工具）读回：

- `robotctl version` / `robotctl health`（运行版本 vs 已安装版本、API 版本）
- `/etc/robot/updater.toml` 的 `allow_dev_keys`
- `/etc/robot/trusted_keys/` 文件名清单
- `DEV BOARD` provision 标记（仅作旁证）

任何字段读不到就标 `UNVERIFIED`，不猜“应该开着”。

## 5. dry-run → 推送 → 回滚

```bash
export DUCK_BOARD=microduck@192.168.50.216
export DUCK_DEV_SECRET_KEY="$HOME/robot-keys/md-local.dev.key"

# 只验证签名/hash/兼容性/解包/单元完整性，不切 current、不重启 daemon
scripts/dev-push.sh --dry-run "$DUCK_BOARD"

# 真正推送：签名 → ~/duck-sideload → robotctl update apply --from → 健康门禁 → 自动回滚
scripts/dev-push.sh "$DUCK_BOARD"

ssh microduck@192.168.50.216 'robotctl health; robotctl version; journalctl -u updaterd -b | tail -30'
```

回滚是普通命令（`dev-push.md:114-120`）：

```bash
ssh microduck@192.168.50.216 'sudo robotctl update rollback daemon'
```

若板 API < 7（`apply --from` 需要，首见于 0.5.0；我们板版本 **UNVERIFIED**）：

```bash
scripts/dev-push.sh --bootstrap "$DUCK_BOARD"
```

`--bootstrap` 会停 `robotd` 并放弃这一次健康门禁；只在第一次用，之后回到普通 `dev-push.sh`。

## 6. 交叉编译与构建（当前缺工具链）

```bash
cargo board --bins                        # 只编译不刷板，需 zig + cargo-zigbuild
scripts/dev-push.sh --docker "$DUCK_BOARD" # 无 zig 时用 Docker（WSL 内也没有）
scripts/dev-push.sh --dry-run "$DUCK_BOARD" # 构建+签名+上传+预检，但不安装
```

`.cargo/config.toml:22-24` 明确 `cargo board` = `cargo zigbuild --release --target aarch64-unknown-linux-gnu.2.31`；
glibc 下限 2.31 是为了防止构建宿主 glibc 比板新导致“本地能链、板上死”。

sideload 目录**不能放 `/tmp` 或 `/var/tmp`**：`updaterd.service` 有 `PrivateTmp=yes`，daemon 看到的是自己的私有 `/tmp`（`dev-push.md:259-265`）。默认 `~/duck-sideload` 可用。

## 7. 不做什么

- 不生成私钥、不把私钥写入项目任何位置。
- 不在板离线时执行任何 SSH 命令。
- 不把官方 `main` 当作板上行为权威；R17 四条 gate 在官方源码零命中。
- 不把 `DEV BOARD` grep 数当唯一验收判据。
- 不在 L0 零位闭环前切 fork。

## 8. 状态

- 未生成密钥、未连板、未刷入、未改基线、未 `git add`。
- 五项判据仍全 FAIL；`ship_verdict=NOT_SHIPPABLE`。
