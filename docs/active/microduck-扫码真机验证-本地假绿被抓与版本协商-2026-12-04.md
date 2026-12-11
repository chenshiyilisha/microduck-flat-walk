# 扫码链条真机验证：本地假绿被抓 + api 版本协商修复（2026-12-04）

_状态：5 个扫码模块首次真机跑通，`WIFI_QR_BOARD_PASS`。全程只读（net.status / media.frame / hello），未写配置/寄存器/舵机/固件。_
_遗留：依赖在 `/tmp/md-qr/libs`（重启会丢），端到端扫码解码仍需物理摆二维码。_

## 1. 为什么做这件事

backlog B3 上一轮把依赖装上了板（`DEPS_READY`），但自己标注"隔离目录装好，待部署"——**扫码应用层实现到底能不能在真板跑，从未实证**。此前证据 provenance 全是 `LOCAL_FAKE_IPC_NOT_BOARD`：Windows 无 AF_UNIX，103 项判据全用 TCP loopback 假 server 对拍。本轮把 5 个真实模块原样上传真板、真实 import、真实调用，把"本地假绿"升级为"真板实证"。

## 2. 关键发现：本地假绿被真机抓到（本轮核心）

| 环节 | 本地假 server | 真板 | 结论 |
|---|---|---|---|
| hello `api_version` | 写死 **37**（ipc.py:212/246、run.py:108） | **40** | 不一致 |
| 扫码模块校验 | `hello.api_version != 37 → mismatch` | 真板 40 ⇒ 报错 | **真 bug：模块写死 37** |
| media.frame 取帧 | 假绿 PASS | 修复前 `api_version_mismatch`，修复后取到真帧 | 本地 103 绿掩盖了真机断链 |

- 一手版本常量：pollen v0.15.1 `lib.rs:426 API_VERSION=37`；control48 kissqy `lib.rs:437 API_VERSION=40`。
- 板上实证 `mediad-hello.json`：`api_version=40`、`daemon_version=0.15.1`、`revision=1fa8438-feetech-media-demand.1`（官方线，与 system.services 一致）。
- **修复没有把 37 改成 40**（那样到 37 的板又坏），而是改为**版本协商**：以板上 hello 返回值为准，校验落在已知集合 `{37,40}` 内，未知版本拒绝（防误解析帧）。daemon 的 hello 不校验客户端 params（`mediad/src/frame.rs` 只要 method==hello 就回自己的 `HelloResult`，一手确认）。
- 新增负对照：假 server 回 `api_version=999` 必须报 `api_version_unsupported`；同时加"板上 40 必须接受"的正对照——ipc selftest 11→13，wifi-qr 门禁 rc=0。

这就是项目铁律"本地假绿不算数、必须真机实证"的又一次实战：**两个都写死 37 的代码互相验证，永远不会发现真板是 40**。

## 3. 真机验证结果（`WIFI_QR_BOARD_PASS`）

证据 `wifi-qr-board-probe-v4.json`，判定器 `md_wifiqr_board_judge.py`（selftest 7/7 + CLI 真跑）：

| 检查项 | 结果 |
|---|---|
| 依赖路径 | `/tmp/md-qr/libs`，`dep_status=OK` |
| 5 模块 import（parse/decode/ipc/state/run） | 全 OK |
| net.status 真连 configd.sock | `state=connected`, `ip4=192.168.50.216`, `ssid=我家的WiFi`（与 RPC 能力面实证互证） |
| 负对照：假 socket | `IpcError: connect_failed` ⇒ REJECTED（证明探测有效） |
| media.frame 真帧 | 1280×720 UYVY、1,843,200 字节（=1280×720×2 校验通过）、rotate=90、时间戳新鲜 |
| 板上 hello api_version | 40（协商修复实证） |

## 4. 工具固化（省 token）

- `md_board_runner.py` 新增 `--push-dir DIR`：上传整个目录 `*.py` 到 `/tmp/<dirname>/`，同目录 import 成立（如 wifi-qr 5 模块）；`remote_layout()` 纯函数 + selftest 15→24（单文件向后兼容、多模块入口、5 核心模块齐全、负对照）。
- `md_wifi_qr_board_probe.py`：板侧只读探针（真实 import 5 模块 + net.status + 假 socket 负对照 + mediad hello + 取一帧只报 header 不回传图像）。
- `md_wifiqr_board_judge.py`：判定器，假 socket 假成功 ⇒ `EVIDENCE_INVALID`、依赖缺失/模块缺/net 断/帧不自洽 ⇒ `UNVERIFIED`，全过才 `WIFI_QR_BOARD_PASS`。
- `md_mediad_hello_board.py`：独立 hello 版本指纹探针。
- 统一门禁：`selftest_all.sh` §4.13，判据 **504→521**，rc=0。

## 5. 诚实边界

- **取到帧 ≠ 解出二维码**：本轮只验证取帧通道（1280×720 UYVY 真帧），画面里没有摆二维码，`decode` 链路未在真码上端到端验证。
- **依赖在 /tmp**：重启会丢，部署到固定路径（如 `/opt/robot/wifi-qr/libs` + PYTHONPATH）未做。
- **net.connect 未调**：写类（真改 WiFi 配置）本轮没碰，符合最小只读原则。
- `ship_verdict = NOT_SHIPPABLE` 不变（整机舵机未接、五项未过）。

## 6. 证据索引

- `pip-precheck.json` / `pip-pyz-try2.json`（B3 依赖）
- `mediad-hello.json`（板上 api=40 指纹）
- `wifi-qr-board-probe.json`（v1，修复前，media_frame mismatch）
- `wifi-qr-board-probe-v2.json`（v2，协商修复生效但 probe 字段名笔误）
- `wifi-qr-board-probe-v3.json`（v3，取帧成功）
- `wifi-qr-board-probe-v4.json`（v4，补 hello_api_version 字段，最终判定证据）
