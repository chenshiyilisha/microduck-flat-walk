# btd 运行时组态 + 目标用户扫码链条：进程级实证（2026-12-04 21:28）

_本轮把两个一直停在「推断/模拟」层级的结论钉到板上事实：① btd.service 主进程是否真拿到 robot 组；② 扫码链条能否在目标用户 btd 下真跑通。全程只读，未改组、未重启服务、未写配置/寄存器。_

## 0. 为什么要查

- B2 上一轮结论：`btd` 在 `/etc/group` 里已在 `robot` 组，`usermod -aG robot btd` 幂等跳过（**未真正写入**）；`setpriv` 构造新组真连两 socket `CONNECT_OK`。但当时留了尾：「进程级需重启 btd.service 才生效，未重启」。这句话是保守推断，不是进程实证。
- B3 上一轮真机验证（取帧、net.status、import 路径）全部以 root/radxa 身份执行，而扫码进程设计上以 **btd 用户**运行。设计身份没跑过 ⇒ 链条在目标身份下是否可用仍是盲区。

两件事一次上板只读闭环。

## 1. 一手依据（组语义不能混）

- `configd/src/main.rs:112-131` 的 `may_mutate` 只认 `peer.uid()` 或 `peer.gid()`（**主组**），补充组不算；板上实跑参数是 `--allow-user btd`，所以这一侧靠 uid 即可。
- `mediad/src/frame.rs:34-36` 的 `GROUP="robot"` 是**文件系统权限**（socket 0660 group robot），看的是**补充组**；因此以 btd 用户取帧必须有 robot gid。
- Linux 进程组看 `/proc/<pid>/status` 的 `Groups:` 行——这是进程**启动时**拿到的组快照，与之后 `/etc/group` 的变动可能不一致。`setpriv` 手工塞组只能证明「给了组就能连」，不能证明「运行中的 btd 进程已持有组」。这正是上一轮推断的漏洞。

## 2. 板级实证（`evidence/rpc-capability-20261204/btd-runtime.json`）

### 2.1 进程组态 —— 不需要重启

| 字段 | 实测 |
|---|---|
| `systemctl show btd.service -p MainPID` | rc=0，`779` |
| `/proc/779/status` `Name` | `btd` |
| `/proc/779/status` `Groups` | `[103, 987, 989]` |
| `grp.getgrnam("robot").gr_gid` | `989` |
| `process_has_robot_group` | `true` |
| `id btd` | `uid=987(btd) gid=987(btd) groups=987(btd),989(robot)` |
| `systemctl cat btd.service` 中 `User=`/`Group=` 行 | 无（以 `/proc` 实测为准，不猜单元文件写法） |

**订正**：上一轮「进程级需重启 btd.service 才生效」**撤销**。运行中的 btd 进程本来就持有 robot gid 989；重启不仅没必要，还会白白打断 BLE。此前 `setpriv` 正对照与进程实际组态是两件事，不能互相替代——这是「模拟≠实证」的又一例。

### 2.2 目标用户 btd 下扫码链条 —— 真跑通

用 `os.initgroups("btd", pw_gid)` 取系统真实补充组（**不手工塞 robot**）后 `setgid/setuid`，`PYTHONPATH=/opt/robot/wifi-qr/libs`：

| 项 | 实测 |
|---|---|
| uid / groups | `987` / `[987, 989]`，`robot_group_present=true` |
| 8 项 import（numpy/PIL/zxingcpp + 5 模块） | 全 OK，`__file__` 全以 `/opt/robot/wifi-qr` 开头 |
| `net.status` | OK，`state=connected`，`ip4=192.168.50.216` |
| `media.frame` | OK，1280×720 UYVY，1,843,200 B，`rotate=90`，`header_ok=true` |
| 假 socket 负对照 | `REJECTED` / `IpcError` |
| 子进程 rc | 0 |

### 2.3 负对照 nobody —— 按预期被拒

`groups=[65534]`、`robot_group_present=false`；`net.status` 与 `media.frame` 双双 `IpcError: connect_failed`，假 socket 同样 `REJECTED`。负对照成立 ⇒ 上面的 PASS 不是「谁都能连」的假绿。

### 2.4 判定

`md_btd_runtime_judge.py --run btd-runtime.json` ⇒ **`BTD_RUNTIME_FULL_PASS`**（`PROCESS_GROUP_LIVE` + `CHAIN_PASS` + `negative_control=PASS`）。

## 3. 工具与门禁

- 板侧脚本：`.workbuddy/scripts/microduck-rpc-capability/md_btd_runtime_probe_board.py`（root 启动 → subprocess 两次降权 → 汇总一行 JSON；只读）。
- 判定器：同目录 `md_btd_runtime_judge.py`，selftest **10/10**（含 nobody 假绿、缺 proc_groups、主进程查询失败、import 来自 /tmp、假 socket 被接受、btd 无 robot 组六组负对照）。
- 统一门禁新增 §4.15（10 自检 + 1 真跑 = 11 判据），工具判据 **529 → 540**；`selftest_all.sh` rc=0 `ALL_SELFTESTS_PASS`。
- 复现：

```bash
PY="microduck-software/.venv-mjlab/Scripts/python.exe"
"$PY" .workbuddy/scripts/microduck-rpc-capability/md_board_runner.py \
  .workbuddy/scripts/microduck-rpc-capability/md_btd_runtime_probe_board.py \
  --out .workbuddy/evidence/rpc-capability-20261204/btd-runtime.json --timeout 300
"$PY" .workbuddy/scripts/microduck-rpc-capability/md_btd_runtime_judge.py \
  --run .workbuddy/evidence/rpc-capability-20261204/btd-runtime.json
```

## 4. 边界（不可越界宣称）

- **取帧 ≠ 解码**：本轮没摆二维码，解码端到端未在本轮验证；本地离线解码判据（真 QR 图→UYVY→zxingcpp）此前已 PASS，但不是板上摄像头拍的码。
- **未调 `net.connect`**：只跑只读 `net.status`；不会真的切换 WiFi。
- 未重启任何服务、未写组、未改固件/配置/寄存器/镜像。
- `ship_verdict=NOT_SHIPPABLE` 不变：整机舵机仍未接，HOME/五项/重校零位仍 BLOCKED；本轮只关闭了一个权限盲区，不改变整机交付结论。
