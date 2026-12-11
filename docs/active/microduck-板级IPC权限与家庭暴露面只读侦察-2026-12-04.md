# MicroDuck 板级 IPC 权限与家庭暴露面只读侦察（2026-12-04 晚）

_状态：板子在线但整机未接；全程只读，未改用户/组、未改 service、未写寄存器/配置/固件。_
_证据：`.workbuddy/evidence/board-recon-20261204/board-recon.json`（provenance=`BOARD_READONLY_RECON`）。_
_铁律：`UNVERIFIED != PASS`、`COLLECTED != PASS`；`ship_verdict=NOT_SHIPPABLE` 不变。_

## 1. 一句话结论

扫码配网最后那道「权限点」现在有实测答案了：**不是改 `configd.service`，而是把 `btd` 加入 `robot` 补充组**。板上没有 `robot` 用户，只有 `robot` 组；`btd` 已被 `--allow-user btd` 放行可改配置，但读不到 `media.sock`/`configd.sock`（两者 `0660 group robot`）。这条改动需用户授权，本轮未执行。

同时发现家庭部署前必须处理的暴露面：`0.0.0.0:8443` 明文 ws 信令 + `0.0.0.0:8080` duck console HTTP + BLE 默认 PIN `000000`/just-works。

## 2. 以后怎么用（省 token）

```bash
PY="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
"$PY" -u ".workbuddy/scripts/microduck-board-recon/md_board_recon.py"            # 连接板子，一行结论 + 证据落盘
"$PY" -u ".workbuddy/scripts/microduck-board-recon/md_board_recon.py" --selftest # 16/16，脱板
"$PY" -u ".workbuddy/scripts/microduck-board-recon/md_board_recon.py" --judge-file F
```

默认精简输出：

```
[media] mode=0o660 group=robot
[config] allow_user=btd allow_group=-
[user] btd media_read=N configd_mutate=Y
[user] radxa media_read=Y configd_mutate=N
[deps] zxingcpp=N numpy=N PIL=N
[exposure] webrtc=LAN_EXPOSED_PLAINTEXT_WS http=LAN_EXPOSED_CONSOLE_HTTP ble_pairable=no ble_discoverable=no
[verdict] NEEDS_SERVICE_CHANGE  next=把 btd 加入 robot 补充组…
```

完整原始 facts 落盘，不进对话。口令从 `.workbuddy/credentials.local.md` 读入内存，不进 argv/日志/证据。

## 3. 权限矩阵实测

| 项 | 实测 |
|---|---|
| `/run/mediad/media.sock` | `0660`，owner `mediad`，group `robot` |
| `/run/configd.sock` | `0660`，owner `root`，group `robot` |
| configd 实跑参数 | `--allow-user btd`，**无** `--allow-group`；`User=root`、`Group=robot` |
| 用户 `robot` | **不存在**（只有 robot 组，gid=989） |
| 用户 `btd` | uid=987，主组 `btd`，补充组仅 `btd` |
| 用户 `radxa` | uid=1000，补充组含 `robot`、`video`、`dialout` 等 |
| `setpriv` 真连 | `radxa→media/config=CONNECT_OK`；`btd→media/config=PermissionError(EACCES)` |

**一手语义差（本轮最容易踩的坑）**：

- `.upstream/.../configd/src/main.rs:112-131`：`may_mutate` 只匹配 `peer.uid()` 或 `peer.gid()`，后者是**主 gid**；补充组里的 `robot` **不能**靠 `--allow-group robot` 生效。
- `.upstream/.../mediad/src/frame.rs:34-36`：`GROUP="robot"`，socket 文件系统权限走常规补充组。

因此两种组语义不能互换：给 btd 加**补充组** robot 解决的是「读 socket」；`net.connect` 的写权限仍由 `--allow-user btd` 的 uid 匹配提供，不需要动 configd.service。

## 4. 推荐的最小改动（未执行）

```
sudo usermod -aG robot btd      # 需用户明确授权；改完 btd 需重登/重启 btd.service 才拿到新组
```

改完后的预期（仍须真机复测，不能靠推导判 PASS）：

- btd 进程可读 `/run/mediad/media.sock` 和 `/run/configd.sock`；
- `net.connect` 继续以 uid=btd 通过 configd 的 `may_mutate`；
- 扫码进程以 btd 用户运行，沿用一次性授权/20s 窗口/失败退避状态机。

备选：以 `radxa` 跑扫码（已能读两 socket）但必须给 configd 加 `--allow-user radxa`——**不建议**，radxa 有 sudo。新建专用用户（主组 robot + configd 放行）更干净但改动面更大。

## 5. 部署前置（只读盘点）

- 板载 `python3`：`zxingcpp=N`、`numpy=N`、`PIL=N` ⇒ 真机扫码还差依赖安装（联网 pip，属写入，需授权）。
- 磁盘：根分区 57G，用 2.8G，余 55G；`/tmp` tmpfs 482M 余 480M，空间不是瓶颈。
- 运行单元：robotd / configd / btd / mediad / tofd 全 active；padd / gamesir-xboxd 仍因舵机总线无应答而 failed（已知）。
- 身份一致性：mediad revision `1fa8438-feetech-media-demand.1`；configd/tofd revision `1fa84386…`；robotd `/opt/robot/fanhao/robotd`——与既有版本三方互证一致。

## 6. 家庭暴露面（只读，未处理）

| 面 | 实测 | 风险 |
|---|---|---|
| `0.0.0.0:8443` | mediad 监听，明文 `ws://`，零鉴权 | 同 LAN 任意 peer 可 `startSession` 拿摄像头/建会话 |
| `0.0.0.0:8080` | duck console HTTP，curl 实读 200（88 KB 单页） | 页面自述「served over http, never https」；同 LAN 可打开控制台 |
| BLE | `Pairable:no / Discoverable:no`（空闲态正常） | 出厂 PIN `000000` 公开、just-works 加密非认证；安全性依赖每机唯一 PIN 的印刷义务 |

bench/调试可接受；home 上线前必须逐项处理。本轮**只审计，未改 PIN、未加防火墙、未关端口**。

## 7. 判据与回归

- 新工具自检 **16/16**（10 条权限负对照 + 4 条暴露面负对照 + 1 条 CLI `--judge-file` 真跑；计数含 baseline）。
- 负对照覆盖：去掉 allow-user、btd 无 robot 组、加回 robot 组、socket 组不匹配、mode 0600、补充组不算 allow-group、主组 robot 生效、socket 缺失→UNVERIFIED、8443 loopback/不监听、8080 loopback、BLE Pairable=yes。
- 统一门禁已接入，`ALL_SELFTESTS_PASS` rc=0，工具判据 **438→454**。
- 本轮未写任何寄存器/配置/固件/用户组；站立五项、零位重校、verify-imu、IMU I²C 切换、ToF 测距标定、扫码配网端到端仍 `BLOCKED/UNVERIFIED`。
