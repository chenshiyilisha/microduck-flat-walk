# 扫码依赖固定化：重启不丢实证（2026-12-04）

_状态：`PERSIST_CHAIN_PASS`。依赖+修复版模块固定到 `/opt/robot/wifi-qr`（非 /tmp），模拟重启清空 /tmp 后链条仍全通。_
_承接：`microduck-扫码真机验证-本地假绿被抓与版本协商-2026-12-04.md`（B3 真机 PASS 后，"重启会丢"是最后一个遗留项）。_

## 1. 为什么要固定化

上一轮扫码链条真机跑通了，但依赖在 `/tmp/md-qr/libs`——**重启会丢**，等于白装。用户明确要求"让扫码链条重启不丢"。本轮做持久化 + 用"模拟重启清空 /tmp"的方法闭环验证，不真重启板子（避免打断 WebRTC/BLE 等其它服务）。

## 2. 侦察发现：已有预置部署目录（关键）

只读侦察（`persist-recon.json` / `persist-baseline.json` / `persist-venv-check.json` / `persist-venv-detail.json`）：

- `/opt/robot/wifi-qr` **已存在**（owner=btd, group=robot, mode 0755），里有 5 个扫码模块 + `verify_board.py`（现成板侧验收脚本）+ 一个 `.venv`。
- 但这个 `.venv` 是**空壳**：`site_packages_count=0`，numpy/PIL/zxingcpp 全 `ModuleNotFoundError`——之前某轮建了 venv 没装依赖，从没跑通过。
- 里面的 5 个模块是**旧 bug 版**：`md_wifi_qr_ipc.py` size=11372、`SUPPORTED_API_VERSIONS` 不存在、`hello.api_version != 37` 写死校验仍在（即上一轮抓出的假绿 bug）。本地修复版是 13416 字节。

⇒ 正确做法不是另起炉灶，而是**修复这个已有预置部署**：依赖装进固定路径，模块更新为修复版。

## 3. 路径选择依据

| 候选 | owner:group | mode | 结论 |
|---|---|---|---|
| `/opt/robot/wifi-qr` | btd:robot | 0755 | ✅ 非 /tmp、robot 组可读、已有部署结构、owner=btd 与"btd 跑扫码"设计一致 |
| `/home/radxa` | radxa:radxa | 0700 | ❌ 仅 radxa，btd 读不到 |
| `/etc/robot` | root:root | 0755 | ❌ 配置目录不宜放依赖 |
| `/var/lib` | root:root | 0755 | 可用但无现成结构 |

选定 `/opt/robot/wifi-qr`：`libs/` 放依赖，模块就地更新，运行需 `PYTHONPATH=/opt/robot/wifi-qr/libs`。

## 4. 部署动作（`persist-deploy.json`，`PERSIST_DEPLOY_OK`）

低风险可回滚：
1. **备份**旧 5 模块到 `/opt/robot/wifi-qr/.bak-20261204-211619/`（改前基线）。
2. **复制**（非重装、不吃网络）`/tmp/md-qr/libs`（88MB/1584 文件）→ `/opt/robot/wifi-qr/libs`；`/tmp/md-qr` 原件保留作对照。
3. **覆盖**本地修复版 5 模块（含版本协商）到固定路径。
4. `chgrp -R robot` + `chmod -R g+rX`（robot 组可读）。
5. 改后校验：`VER_OK 2.5.5 13.0.0 True`（依赖可 import + 修复版模块带 `SUPPORTED_API_VERSIONS`）。
6. 回滚：删 `libs/` + 从 `.bak-<stamp>/` 恢复模块（证据里写了 rollback 串）。

sudo 执行（目标 owner=btd，radxa 无写权限）；口令 stdin + 指纹锚（runner）。

## 5. 闭环验证：模拟重启清空 /tmp（`persist-verify.json`，`PERSIST_CHAIN_PASS`）

不满足于"复制过去看着对"，用**模拟重启**做实证：

1. 把 `/tmp/md-qr` **重命名**为 `/tmp/md-qr.__persist_test__`（等价于重启清空 /tmp 依赖）。
2. 验证脚本 `sys.path` 主动剔除所有 `/tmp` 项，只留 `/opt/robot/wifi-qr` + `libs`。
3. 真实 import 8 项（numpy/PIL/zxingcpp + 5 模块），**逐项记录 `__file__`**——全部 `from_base=true`（如 `/opt/robot/wifi-qr/libs/numpy/__init__.py`、`/opt/robot/wifi-qr/md_wifi_qr_ipc.py`），证明不碰 /tmp。
4. 链条：net.status 真连（192.168.50.216）、media.frame 真帧 1280×720 UYVY 1.84MB header 自洽、假 socket 负对照 REJECTED、`has_supported_set=true`（修复版）。
5. `finally` **恢复** `/tmp/md-qr`（`tmp_restored=true`，可回滚）。

判定器 `md_persist_judge.py`（selftest 7/7 + CLI 真跑 `PERSIST_CHAIN_PASS`）：tmp 没隐藏/没恢复、任何模块不从固定路径加载、bug 旧版模块、负对照假成功、帧 header 不自洽 ⇒ 一律拒绝。接统一门禁 §4.14，判据 **521→529**，rc=0。

## 6. 诚实边界

- **取帧 ≠ 解码**：验证了固定路径链条能取真帧，画面里没摆二维码，decode 端到端未验证。
- `/tmp/md-qr` 原件仍在（作回滚对照），确认稳定后可删；空 `.venv` 未用（保留原状不破坏预置结构）。
- `net.connect`（真改 WiFi 配置）本轮没碰；全程除固定化写入外，验证阶段只读。
- `ship_verdict = NOT_SHIPPABLE` 不变（整机舵机未接、五项未过）。

## 7. 运行方式（固定路径）

```
PYTHONPATH=/opt/robot/wifi-qr/libs python3 /opt/robot/wifi-qr/md_wifi_qr_run.py --status
```

## 8. 证据索引

- `persist-recon.json` / `persist-baseline.json` / `persist-venv-check.json` / `persist-venv-detail.json`（侦察）
- `persist-deploy.json`（部署 + 回滚串）
- `persist-verify.json`（模拟重启闭环，最终判定证据）
