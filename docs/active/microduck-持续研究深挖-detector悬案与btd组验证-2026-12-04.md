# 持续研究深挖 #1：detector.check 悬案闭环 + btd 组权限实证（2026-12-04）

_触发：用户「自己深挖自己研究，然后更新完善，一直持续下去」+「授权可以修改板子」+「记下来，有问题记得上网查资料」。_
_全程：detector 部分只读；btd 部分用户授权但实测已是目标态（幂等，未真正写入）；未改固件/配置/寄存器。_

## 0. 结论速览

1. **detector.check 悬案闭环**：`DETECTOR_DAEMON_INACTIVE`——一手官方文档确认它归 `updaterd`（`/run/updaterd.sock`），板上只有 robotd/configd 两个 socket、无 updaterd.sock（`updaterd=inactive` 互证）。所以是"承载 daemon 没运行"，**不是方法不存在、也不只是问错 socket**。上一轮 `WRONG_SOCKET` 判定被进一步收紧。
2. **btd 组权限实证**：`ALREADY_IN_TARGET_STATE` + `BTD_SOCKET_ACCESS_PASS`——btd **改前就已在 robot 组**（`robot:x:989:radxa,btd`），我的 usermod 幂等跳过，没有真正写入；但真连验证 btd 可读两个 socket（`CONNECT_OK`），nobody 负对照全 `PermissionError`。⚠️ btd 进程是加组前启动的，**进程级拿到新组需重启 btd.service**（本轮未重启，避免影响 BLE）。
3. 新工具 `md_deepdive_judge.py` selftest 10/10，接入统一门禁 §4.12，判据 **488→498**，rc=0。

> **后续追加（同日晚，深挖 #3）**：B3 扫码依赖从 BLOCKED 翻案为 DONE——根因是官方 pypi 极慢 + runner 90s SSH 超时，不是包不兼容。解法 pip.pyz 单文件 + 清华镜像 + runner `--timeout 600` ⇒ numpy/Pillow/zxing-cpp 全装上、import 全 OK（`DEPS_READY`）。工具 `md_deps_install_board.py`、`judge_deps()`；runner 自检 13→15、deepdive 自检 10→14，统一门禁判据 **498→504**，rc=0。详见 backlog B3 与今日日志「深挖 #3」。全文判据数已随之更新。

## 1. detector.check 归属链（上网补一手）

上一轮本地源码树缺 updaterd 源码，按用户"上网查"要求补查：

- 官方 `pollen-robotics/microduck/docs/design/architecture.md` 服务表：`updaterd` 负责 "releases: verify, install, swap, health-gate, roll back"，监听 `/run/updaterd.sock`；`btd` 转发目标是 "robotd, configd, updaterd"。
- 本地 `duck-ipc-proto/src/lib.rs:758` `DETECTOR_CHECK="detector.check"`、只读 ungated（`:1271-1272`）；`btd/src/route.rs:795` 把它归 `Upstream::Updater`。
- 三方一致：**detector.check 归 updaterd**，不是 btd 自己服务，也不是 robotd/configd。

### 板上实证（证据 `detector-socket-probe.json`）

- `/run` 只有 `robotd.sock`(0660,gid 989) 和 `configd.sock`(0660,gid 989)，**无 updaterd.sock**。
- detector.check 在两 socket 都回 `-32601 "X is not served by robotd/configd"`；负对照假方法回 `unknown method`（证明探测有效）。
- 判定 `DETECTOR_DAEMON_INACTIVE`：daemon 未运行 ⇒ 无处路由。要用 detector.check 须先启用 updaterd（属服务变更，本轮未动）。

## 2. btd 组权限（写授权已给，但实测已是目标态）

### 改前基线（关键：避免邀功）

`before.id_btd = uid=987(btd) gid=987(btd) groups=987(btd),989(robot)`；`getent group robot = robot:x:989:radxa,btd`。

⇒ **btd 已在 robot 组**（board-recon 文档写"btd 补充组仅 btd"是更早快照，状态已变）。脚本幂等跳过 usermod（`SKIPPED_ALREADY_MEMBER`），**本轮没有真正写入系统组**。

### 真连验证（证据 `btd-socket-verify.json`）

写了一个独立验证脚本（脚本内 `os.setgroups/setgid/setuid` 降权，避免 setpriv 命令行拼接坑；主进程 subprocess 调自己两次保证只输出一行 JSON）：

| 用户 | media.sock | configd.sock |
|---|---|---|
| btd（在 robot 组） | `CONNECT_OK` | `CONNECT_OK` |
| nobody（负对照，不在 robot 组） | `PermissionError` | `PermissionError` |

⇒ `BTD_SOCKET_ACCESS_PASS`，扫码数据面权限已具备。

### 两个诚实边界

1. **没写入**：结论是"实测已是目标态"，不是"我改成功了"。回滚点 `usermod -G btd btd` 已记录但未用。
2. **进程级未生效**：Linux 进程的补充组在启动时固化。btd 进程若在加组前启动，它自己仍读不到 robot 组 socket；setpriv 验证的是"以 btd 身份新起进程"的权限。要让运行中的 btd 进程拿到新组须重启 `btd.service`——**会影响 BLE 配对，本轮未重启**，列为后续待办。

## 3. 工具与门禁

- 新板侧脚本：`md_detector_socket_board.py`（只读逐 socket 探测）、`md_btd_group_change_board.py`（幂等 usermod + 基线/回滚）、`md_btd_socket_verify_board.py`（降权真连 + 负对照）。
- 判定器 `md_deepdive_judge.py`：三判定（detector/btd_verify/btd_change）+ 负对照校验，selftest **10/10**；接入 `selftest_all.sh` §4.12，rc=0，判据 **488→498**。
- 证据：`.workbuddy/evidence/rpc-capability-20261204/{detector-socket-probe,btd-group-change,btd-socket-verify}.json`。
- 踩坑：第一版 verify 脚本用 fork 打印两行 JSON，runner 只认第一行 → 改 subprocess 汇总一行；setpriv 命令行内嵌 Python 单行 for+try 语法错 → 改脚本内降权。两处都真跑验证过。

## 4. 边界

- `ship_verdict=NOT_SHIPPABLE` 不变（整机舵机未接、五项未过）。
- 未重启 btd.service、未改 PIN/防火墙/固件/寄存器、未碰写类 robot.move/enable/net.connect。
- 后续：B3（联网 pip 装扫码依赖）、B4（家庭加固方案已出，待逐项确认）、B5（整机舵机物理接线）。
